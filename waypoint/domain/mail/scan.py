from __future__ import annotations

import contextlib
import itertools
import json
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, NamedTuple

from sqlalchemy import Engine, delete, select, update

from ... import dates, monitoring
from ...providers import gmail, mailimages
from ...storage import db, gate_codes, stored_mail
from ...storage.models import Mailbox, ReviewItem, ScannedMessage
from ...storage.stored_mail import Content
from .. import airports, people, trips, visibility
from ..visibility import Viewer
from . import ai, applemodel, autoask, extract, followup, gatecode, glance, ingest, newer, nothing_new, query, review, triage
from .booking import Passenger

State = Literal["done", "failed", "not_started", "busy"]
BOOKING, UNREADABLE, SKIPPED, FOLLOW_UP = "booking", "unreadable", "skipped", "follow-up"
IGNORED = review.IGNORED
BUDGET = 1200
MIN_SETTLE = 10
_clock = time.monotonic
MAX_CHAIN = 12
LOCAL = "local"
OVERLAP_DAYS = 2
TOKEN_LIFE = 2400
FAILED_GENERALLY = "Something went wrong while reading this mailbox. Waypoint will try again; the details are in its log."
NO_PERSON = "Waypoint doesn’t know who this mailbox’s owner is yet. They sign in once, then it scans."
GONE = "That mailbox isn’t connected."


@dataclass(frozen=True)
class Result:
    state: State
    error: str | None = None
    messages: int = 0
    bookings: int = 0
    review: int = 0
    found: int = 0
    skipped: int = 0
    capped: bool = False


@dataclass(frozen=True)
class Summary:
    found: int
    read: int
    bookings: int
    review: int
    skipped: int
    capped: bool
    labels_dropped: int = 0
    triaged: int = 0
    total: int = 0
    not_travel: int = 0
    followups: int = 0
    with_facts: int = 0
    attached: int = 0
    ai_asked: int = 0
    dismissed_known: int = 0
    dismissed_older: int = 0


_running: set[int] = set()
_lock = threading.Lock()
_filing = threading.Lock()
_notices: dict[int, str] = {}
_reading: dict[int, str] = {}


def running(mailbox_id: int) -> bool:
    with _lock:
        return mailbox_id in _running


def notice(mailbox_id: int) -> str | None:
    with _lock:
        return _notices.get(mailbox_id)


def reading_again(mailbox_id: int) -> str | None:
    with _lock:
        return _reading.get(mailbox_id)


def scan(mailbox_id: int, now: float, today: date, again: bool = False, backfill: bool = False, sender: str | None = None) -> Result:
    with _lock:
        if mailbox_id in _running:
            return Result("busy")
        _running.add(mailbox_id)
        if sender:
            _reading[mailbox_id] = sender
    try:
        result = _scan(mailbox_id, now, today, again, backfill)
    finally:
        with _lock:
            _running.discard(mailbox_id)
            _reading.pop(mailbox_id, None)
    with _lock:
        if result.state == "not_started" and result.error == GONE:
            _notices.pop(mailbox_id, None)
        elif result.state == "not_started" and result.error:
            _notices[mailbox_id] = result.error
        elif result.state != "busy":
            _notices.pop(mailbox_id, None)
    return result


def encode(found: Summary) -> str:
    return json.dumps({"found": found.found, "read": found.read, "bookings": found.bookings, "review": found.review,
                       "skipped": found.skipped, "capped": found.capped, "labels_dropped": found.labels_dropped,
                       "triaged": found.triaged, "total": found.total, "not_travel": found.not_travel,
                       "followups": found.followups, "with_facts": found.with_facts, "attached": found.attached,
                       "ai_asked": found.ai_asked,
                       "dismissed_known": found.dismissed_known, "dismissed_older": found.dismissed_older}, separators=(",", ":"))


def decode(text: str | None) -> Summary | None:
    try:
        raw = json.loads(text) if text else None
    except ValueError:
        return None
    counts = ("found", "read", "bookings", "review", "skipped")
    if not isinstance(raw, dict) or not all(isinstance(raw.get(k), int) and not isinstance(raw.get(k), bool) for k in counts) \
            or not isinstance(raw.get("capped"), bool):
        return None
    extra = [raw.get(k, 0) for k in ("labels_dropped", "triaged", "total", "not_travel", "followups", "with_facts", "attached", "ai_asked",
                                           "dismissed_known", "dismissed_older")]
    return Summary(raw["found"], raw["read"], raw["bookings"], raw["review"], raw["skipped"], raw["capped"],
                   *(n if isinstance(n, int) and not isinstance(n, bool) else 0 for n in extra))


def decode_labels(text: str | None) -> list[str]:
    try:
        raw = json.loads(text) if text else []
    except ValueError:
        return []
    return [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []


def encode_labels(ids: list[str]) -> str | None:
    return json.dumps(list(dict.fromkeys(ids)), separators=(",", ":")) if ids else None


def summary(mailbox_id: int) -> Summary | None:
    with db.session() as conn:
        return decode(conn.execute(select(Mailbox.scan_summary).where(Mailbox.id == mailbox_id)).scalar())


def remember(mailbox_id: int, found: Summary) -> None:
    with db.session() as conn:
        conn.execute(update(Mailbox).where(Mailbox.id == mailbox_id).values(scan_summary=encode(found)))


class _Disconnected(Exception):
    pass


@contextlib.contextmanager
def _writing(mailbox_id: int) -> Iterator[db.Connection]:
    with db.session() as conn:
        held = select(Mailbox.id).where(Mailbox.id == mailbox_id).with_for_update(read=True, key_share=True)
        if conn.execute(held).scalar() is None:
            raise _Disconnected
        yield conn


@contextlib.contextmanager
def paused() -> Iterator[None]:
    with _filing:
        yield


def forget(mailbox_id: int) -> None:
    with _lock:
        _notices.pop(mailbox_id, None)


def mailbox_of(conn: db.Connection, owner: str) -> int | None:
    found = conn.execute(select(Mailbox.id).where(Mailbox.owner_sub == owner, Mailbox.status != gmail.RECONNECT).order_by(Mailbox.id).limit(1)).scalar()
    return None if found is None else int(found)


def _viewer(owner: str, conn: db.Connection) -> Viewer | None:
    if owner == LOCAL:
        return Viewer(None, household=True)
    person = people.person_for_sub(conn, owner)
    return Viewer(person) if person is not None else None


def _since(last_scan: float | None, today: date) -> date:
    if last_scan is None:
        return dates.add_months(today, -query.LOOKBACK_MONTHS)
    return datetime.fromtimestamp(last_scan, UTC).date() - timedelta(days=OVERLAP_DAYS)


def _unread(mailbox_id: int, pages: Iterable[list[str]], filtering: bool, tally: Counter[str]) -> Iterator[str]:
    for page in pages:
        tally["found"] += len(page)
        seen: set[str] = set()
        for start in range(0, len(page) if filtering else 0, gmail.SEARCH_PAGE):
            with db.session() as conn:
                seen.update(conn.execute(select(ScannedMessage.message_id).where(
                    ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.message_id.in_(page[start:start + gmail.SEARCH_PAGE]))).scalars())
        fresh = [m for m in page if m not in seen]
        tally["pending"] += len(fresh)
        yield from fresh


def _ignores(ignored: list[str], domain: str | None) -> bool:
    return bool(domain) and any(domain == d or (domain or "").endswith("." + d) for d in ignored)


def _record(conn: db.Connection, mailbox_id: int, message_id: str, outcome: str, now: float, sender_domain: str | None = None,
            segment_id: int | None = None) -> None:
    db.insert_ignore(conn, ScannedMessage, {"mailbox_id": mailbox_id, "message_id": message_id, "outcome": outcome,
                                            "scanned": now, "sender_domain": sender_domain, "segment_id": segment_id},
                     key=["mailbox_id", "message_id"])


def keep_message(mailbox_id: int, message_id: str, raw: dict[str, Any], segments: list[int], now: float) -> Content:
    content, images = extract.keep(raw, mailimages.Fetcher())
    with _writing(mailbox_id) as conn:
        stored_mail.put(conn, mailbox_id, message_id, content, now, images)
        for segment_id in segments:
            stored_mail.link(conn, segment_id, mailbox_id, message_id)
    return content


def _keep_quietly(mailbox_id: int, message_id: str, raw: dict[str, Any], segments: list[int], now: float, started: float | None = None,
                  parked: int = 0) -> None:
    try:
        keep_message(mailbox_id, message_id, raw, segments, now)
        _settle_message(mailbox_id, message_id, segments, now, started, parked)
    except Exception as e:
        if db.is_busy(e) or isinstance(e, _Disconnected):
            raise
        monitoring.report(e, values=False)


def _retire_quietly(mailbox_id: int, message_id: str, sender_domain: str | None, refreshed: list[Refreshed]) -> None:
    try:
        with _writing(mailbox_id) as conn:
            for segment_id, received in dict.fromkeys(refreshed):
                stored_mail.drop_older(conn, segment_id, mailbox_id, sender_domain, received, message_id)
    except Exception as e:
        if db.is_busy(e) or isinstance(e, _Disconnected):
            raise
        monitoring.report(e, values=False)


def keep_code(mailbox_id: int, segment_id: int, raw: dict[str, Any], now: float, started: float | None = None) -> None:
    with db.session() as conn:
        if not gate_codes.is_parking(conn, segment_id):
            return
    content, images = extract.keep(raw, mailimages.Fetcher())
    with _writing(mailbox_id) as conn:
        opened = gate_codes.offer(conn, segment_id, mailbox_id, images, content["received"], now)
    left = _time_left(started)
    if opened and (left is None or left >= MIN_SETTLE):
        gatecode.settle_pictures(segment_id, mailbox_id, [images[n] for n in gate_codes.qualifying(images)], content["received"], now, left)


def _keep_code_quietly(mailbox_id: int, segment_id: int, raw: dict[str, Any], now: float, started: float | None = None) -> None:
    try:
        keep_code(mailbox_id, segment_id, raw, now, started)
    except Exception as e:
        if db.is_busy(e) or isinstance(e, _Disconnected):
            raise
        monitoring.report(e, values=False)


Refreshed = tuple[int, str]


def _file_booking(conn: db.Connection, viewer: Viewer, booking: extract.Booking, message: extract.Message, again: bool, backfill: bool,
                  touched: list[int], held: list[ingest.Held], now: float,
                  refreshed: list[Refreshed] | None) -> Literal["added", "updated", "unchanged", "ambiguous", "attached"] | None:
    found = None if backfill else ingest.fields(conn, booking)
    decision = None if found is None else newer.decide(conn, viewer, found, message.received, booking.status == "cancelled")
    if decision is None or found is None:
        return ingest.file_booking(conn, viewer, booking, again, touched, backfill, held)
    if decision.action == "older":
        return "unchanged"
    if decision.action == "undated":
        return ingest.file_booking(conn, viewer, booking, again, touched, True, held)
    news: trips.EmailNews = {"updated": [], "disagreed": []}
    try:
        outcome = trips.merge_email_segment(conn, viewer, found, again, touched, into=decision.segment_id, news=news)
    except trips.Invalid:
        return None
    trips.note_email_news(conn, decision.segment_id, news, now)
    if refreshed is not None and message.received:
        refreshed.append((decision.segment_id, message.received))
    return outcome


def _shows_a_booking(message: extract.Message) -> bool:
    return message.broken or message.revises or message.found.named or message.found.notice


def _file(conn: db.Connection, mailbox_id: int, viewer: Viewer, message_id: str, message: extract.Message,
          ignored: list[str], now: float, why: Counter[str] | None = None, again: bool = False,
          backfill: bool = False, strong: bool = True, follow: list[followup.Followed] | None = None,
          joined: list[int] | None = None, gaps: list[str] | None = None,
          refreshed: list[Refreshed] | None = None, ask: bool = True, promotional: bool = False,
          lacking: list[extract.Booking] | None = None) -> tuple[int, int, list[int] | None, str | None]:
    if promotional:
        strong = _shows_a_booking(message)
    why = Counter() if why is None else why
    if again:
        conn.execute(delete(ScannedMessage).where(ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.message_id == message_id))
    if _ignores(ignored, message.sender_domain):
        _record(conn, mailbox_id, message_id, IGNORED, now, message.sender_domain)
        return 0, 0, None, None
    conn.execute(delete(ReviewItem).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id,
                                         ReviewItem.reason == "generic"))
    made, failed = 0, 0
    touched: list[int] = []
    held: list[ingest.Held] = []
    lacks: list[str] = []
    read: list[ai.Suggestion] = []
    for booking in message.bookings:
        before = len(touched)
        filed = _file_booking(conn, viewer, booking, message, again, backfill, touched, held, now, refreshed)
        if filed is None:
            failed += 1
            if lacking is not None:
                lacking.append(booking)
            lacks.append(ingest.explain(conn, booking))
            why[lacks[-1]] += 1
            if lacks[-1] == ingest.NO_ZONE and ingest.only_the_zone_is_missing(booking):
                read.append(ingest.suggestion(conn, booking))
        elif filed == "attached":
            if joined is not None:
                joined.append(1)
        elif filed not in ("unchanged", "ambiguous"):
            made += 1
        if (gaps is not None and message_id not in gaps and filed in ("added", "updated", "unchanged", "attached")
                and ingest.segments_lack_details(conn, touched[before:])):
            gaps.append(message_id)
    usable = len(message.bookings) - failed
    queued = 0
    if failed or message.unread or not usable:
        attached = followup.attach(conn, viewer, message)
        if attached is None and not strong and not message.bookings and not message.unread and not message.markup:
            return made, 0, None, SKIPPED
        if attached is not None:
            if follow is not None:
                follow.append(attached)
            return made, 0, None, FOLLOW_UP
        why.update(message.gaps)
        if not message.bookings and not message.unread:
            why["no structured booking data" if not message.other_markup else "structured data, but no reservation"] += 1
        reason: review.Reason = "broken" if message.broken else "incomplete" if message.markup or message.bookings else "no_markup"
        review.add(conn, mailbox_id, message_id, message.sender_domain, message.received, reason, now, held,
                   reference=message.found.reference, gap=glance.gap_of(lacks + list(message.gaps)) if reason == "incomplete" else None,
                   parking=_parking_in(message.bookings))
        if read:
            review.set_read_suggestions(conn, mailbox_id, message_id, read)
        if ask and not usable and (strong or message.markup or message.bookings) and autoask.active(conn):
            autoask.wait(conn, mailbox_id, message_id)
        queued = 1
    elif held:
        review.add(conn, mailbox_id, message_id, message.sender_domain, message.received, "match", now, held, parking=_parking_in(message.bookings))
        queued = 1
    return made, queued, list(dict.fromkeys(touched)) if queued or touched else None, BOOKING if usable else UNREADABLE


SUGGESTION_FAILED = ai.ASK_FAILED


def _again(owner: str, item_id: int) -> tuple[int, str, dict[str, Any]]:
    with db.session() as conn:
        found = review.locate(conn, owner, item_id)
        if found is None:
            raise KeyError(item_id)
        token = gmail.access_token(conn, found[0], time.time())
    return found[0], found[1], gmail.fetch(token, found[1])


def preview(owner: str, item_id: int) -> Content:
    mailbox_id, message_id, raw = _again(owner, item_id)
    return keep_message(mailbox_id, message_id, raw, [], time.time())


class Read(NamedTuple):
    suggestions: list[ai.Suggestion]
    error: str | None
    failed: bool
    parking: int = 0
    signals: nothing_new.Signals | None = None


def _read(cfg: ai.Config, text: str, timeout: float | None = None, subject: str = "", revises: bool = False) -> Read:
    try:
        reading = ai.suggest(cfg, text, timeout)
        return Read(reading.bookings, reading.error, False, max(reading.parking, _parking_in(reading.bookings)),
                    nothing_new.signals(text, subject, revises))
    except ai.AiError as e:
        return Read([], str(e), str(e) != ai.NO_BOOKING and not e.retried)
    except Exception as e:
        monitoring.report(e, values=False)
        return Read([], SUGGESTION_FAILED, True)


def _time_left(started: float | None) -> float | None:
    return None if started is None else BUDGET - (_clock() - started)


def _parking_in(entries: Iterable[Any]) -> int:
    return sum(1 for e in entries if (e.get("kind") if isinstance(e, dict) else e.kind) == "parking")


def _settle_message(mailbox_id: int, message_id: str, segments: Iterable[int], now: float, started: float | None = None, parked: int = 0) -> None:
    with db.session() as conn:
        parking = [n for n in dict.fromkeys(segments) if gate_codes.is_parking(conn, n)]
    left = _time_left(started)
    if len(parking) == 1 and parked <= 1 and (left is None or left >= MIN_SETTLE):
        gatecode.settle(parking[0], mailbox_id, message_id, now, left)


def _ai_fields(conn: db.Connection, s: ai.Suggestion) -> trips.SegmentIn | None:
    kind = s.get("kind")
    if not kind or not all(s.get(key) for key in ("confirmation", "origin", "start_local", "end_local")):
        return None
    if kind in ("flight", "train", "car") and not s.get("destination"):
        return None
    first, last = s.get("start_zone"), s.get("end_zone")
    if kind == "flight":
        if not s.get("flight_number"):
            return None
        a, b = airports.lookup(conn, s["origin"]), airports.lookup(conn, s["destination"])
        first, last = a["zone"] if a else None, b["zone"] if b else None
    if not first or not (last or kind in ("hotel", "parking")):
        return None
    fields: trips.SegmentIn = {"kind": kind, "status": "confirmed", "provider": s.get("provider"), "confirmation": s["confirmation"],
                              "origin": s["origin"], "destination": s.get("destination"), "start_local": s["start_local"],
                              "end_local": s["end_local"], "start_zone": first, "end_zone": last or first,
                              "details": {k: s[k] for k in ("address", "phone", "room", "ship", "deck", "flight_number", "cabin") if s.get(k)}}
    if travelers := s.get("travelers"):
        fields["travelers"] = [{**person, "seat": traveler["seat"]} for person, traveler in
                               zip(ingest.travelers(conn, tuple(Passenger(t["name"]) for t in travelers)), travelers, strict=True)]
    if s.get("price_minor") is not None and s.get("price_currency"):
        fields["price"] = {"amount_minor": s["price_minor"], "currency": s["price_currency"]}
    try:
        trips.check(conn, fields)
        trips.check_price(fields.get("price"))
    except trips.Invalid:
        return None
    return fields


class Filed(NamedTuple):
    added: int = 0
    cleared: int = 0
    segments: tuple[int, ...] = ()
    known: nothing_new.Reason | None = None


def _file_ai(conn: db.Connection, mailbox_id: int, message_id: str, suggestions: list[ai.Suggestion], error: str | None,
             auto: bool | None, now: float, parking: int = 0,
             signals: nothing_new.Signals | None = None, dismiss_known: bool = False, sender: str | None = None,
             hold: Sequence[ai.Suggestion] = ()) -> Filed:
    row = conn.execute(select(ReviewItem.id, ReviewItem.sender_domain, ReviewItem.received, ReviewItem.matches, Mailbox.owner_sub)
                       .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                       .where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id).with_for_update(of=ReviewItem)).fetchone()
    viewer = _viewer(row["owner_sub"], conn) if row else None
    if row is None or viewer is None or row["matches"]:
        return Filed()
    review.raise_parking(conn, mailbox_id, message_id, parking)
    if (dismiss_known and suggestions and error is None and not parking and signals is not None and not signals.change
            and nothing_new.covers(signals, suggestions)):
        found = [nothing_new.matched(conn, viewer, s, _ai_fields(conn, s), row["received"], signals, sender) for s in suggestions]
        if all(found):
            reasons = [f[0] for f in found if f]
            kept = list(dict.fromkeys(f[1] for f in found if f))
            review.dismiss(conn, row["owner_sub"], row["id"], (viewer, kept), only_this=True)
            conn.execute(update(ScannedMessage).where(ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.message_id == message_id)
                         .values(outcome=BOOKING, scanned=now, segment_id=kept[0]))
            return Filed(cleared=1, segments=tuple(kept), known="older_copy" if all(r == "older_copy" for r in reasons) else "already_known")
    pending: list[ai.Suggestion] = list(hold)
    touched: list[int] = []
    held: list[ingest.Held] = []
    added = 0
    for suggestion in suggestions:
        fields = _ai_fields(conn, suggestion)
        if fields is None:
            pending.append(suggestion)
            continue
        candidates: list[int] = []
        decision = newer.decide(conn, viewer, fields, row["received"], False, cancelled=True)
        try:
            if decision is not None and decision.action == "older":
                target = visibility.visible_segment(conn, viewer, decision.segment_id)
                if target is not None and nothing_new.adds_nothing(conn, target, suggestion):
                    touched.append(target.id)
                else:
                    pending.append(suggestion)
                continue
            undated = decision is not None and decision.action == "undated"
            outcome = trips.merge_email_segment(conn, viewer, fields, touched=touched, candidates=candidates, fill_only=undated,
                                                into=decision.segment_id if decision is not None and undated else None)
        except trips.Invalid:
            pending.append(suggestion)
            continue
        if outcome == "ambiguous":
            held.append((fields, candidates))
        elif outcome != "unchanged":
            added += 1
    for segment_id in touched:
        stored_mail.link(conn, segment_id, mailbox_id, message_id)
    if held:
        matches = json.dumps([{"id": n, "booking": b, "candidates": c} for n, (b, c) in enumerate(held, 1)], separators=(",", ":"))
        conn.execute(update(ReviewItem).where(ReviewItem.id == row["id"]).values(reason="incomplete" if pending or error else "match", matches=matches))
    if pending or error or held or not suggestions:
        review.set_suggestions(conn, mailbox_id, message_id, pending, error, auto=auto)
        return Filed(added, segments=tuple(touched))
    else:
        review.dismiss(conn, row["owner_sub"], row["id"], (viewer, touched))
        conn.execute(update(ScannedMessage).where(ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.message_id == message_id)
                     .values(outcome=BOOKING, scanned=now, segment_id=touched[0] if touched else None))
        return Filed(added, 1, segments=tuple(touched))


def _fill_gaps(mailbox_id: int, token: Callable[[], str], started: float, viewer: Viewer, message_ids: list[str]) -> int:
    asked = 0
    for message_id in message_ids:
        with db.session() as conn:
            cfg = ai.mail_config(conn)
            if cfg is None:
                return asked
        left = BUDGET - (_clock() - started)
        if left <= 0:
            return asked
        try:
            raw = gmail.fetch(token(), message_id)
        except gmail.GmailError:
            continue
        asked += 1
        read = _read(cfg, extract.plain_text(raw), left)
        if not read.suggestions:
            continue
        with _writing(mailbox_id) as conn:
            for suggestion in read.suggestions:
                fields = _ai_fields(conn, suggestion)
                if fields is None:
                    continue
                fields.pop("travelers", None)
                try:
                    same = trips.find_same_reservation(conn, viewer, fields, sure=True)
                    if same is not None:
                        trips.merge_email_segment(conn, viewer, fields, fill_only=True, into=same.id)
                except trips.Invalid:
                    continue
    return asked


def _would_send(token: Callable[[], str], message_id: str, reason: str, sure: bool = False) -> bool | None:
    try:
        if reason != "no_markup":
            message = extract.read(gmail.fetch(token(), message_id))
            if message.markup or message.bookings:
                return True
        head = extract.head(gmail.fetch_head(token(), message_id))
        if sure or triage.strong(head):
            return True
        return triage.dismissible(head) and _shows_a_booking(extract.read(gmail.fetch(token(), message_id)))
    except gmail.MessageGone:
        return False
    except gmail.GmailError:
        return None


def _requeue(mailbox_id: int, token: Callable[[], str], started: float, forced: set[str], again: bool) -> None:
    with db.session() as conn:
        if not autoask.active(conn):
            return
        held = autoask.stranded(conn, mailbox_id, UNREADABLE)
    for message_id, reason in held:
        if BUDGET - (_clock() - started) <= 0:
            return
        eligible = _would_send(token, message_id, reason, again or message_id in forced)
        if eligible is None:
            continue
        with db.session() as conn:
            (autoask.queue if eligible else autoask.exempt)(conn, mailbox_id, message_id)


def _ask_waiting(mailbox_id: int, token: Callable[[], str], started: float, known: Counter[str] | None = None) -> tuple[int, int, int]:
    asked = made = cleared = 0
    known = Counter() if known is None else known
    passed: set[str] = set()
    while True:
        with db.session() as conn:
            cfg = ai.mail_config(conn)
            if cfg is None:
                return asked, made, cleared
            message_id = autoask.next_waiting(conn, mailbox_id, passed)
        if message_id is None:
            return asked, made, cleared
        passed.add(message_id)
        try:
            raw = gmail.fetch(token(), message_id)
        except gmail.MessageGone:
            with db.session() as conn:
                autoask.stop_waiting(conn, mailbox_id, message_id)
                autoask.exempt(conn, mailbox_id, message_id)
            continue
        except gmail.GmailError:
            continue
        left = BUDGET - (_clock() - started)
        if left <= 0:
            return asked, made, cleared
        asked += 1
        with db.session() as conn:
            kept = stored_mail.get(conn, mailbox_id, message_id)
        if kept is None:
            _keep_quietly(mailbox_id, message_id, raw, [], time.time(), started)
        subject, revises = extract.guard(raw)
        read = _read(cfg, extract.plain_text(raw), left, subject, revises)
        with _filing, _writing(mailbox_id) as conn:
            before = autoask.tries_of(conn, mailbox_id, message_id)
            fixed = review.fixed_suggestions(conn, mailbox_id, message_id)
            said, held = review.keeping_fixed(fixed, read.suggestions)
            answered = bool(read.suggestions)
            filed = _file_ai(conn, mailbox_id, message_id, said, read.error, None if read.failed or (fixed and not answered) else True, time.time(),
                             read.parking, signals=read.signals, dismiss_known=answered and not fixed, sender=extract.own_sender(raw), hold=held)
            made, cleared = made + filed.added, cleared + filed.cleared
            if filed.known:
                known[filed.known] += 1
            if read.failed:
                autoask.failed(conn, mailbox_id, message_id)
            else:
                autoask.stop_waiting(conn, mailbox_id, message_id)
                if not read.suggestions and read.error not in (None, ai.NO_BOOKING):
                    autoask.spent(conn, mailbox_id, message_id, before)
        _settle_message(mailbox_id, message_id, filed.segments, time.time(), started, read.parking)


def _fail(mailbox_id: int, text: str, partial: tuple[int, int, int]) -> Result:
    with db.session() as conn:
        conn.execute(update(Mailbox).where(Mailbox.id == mailbox_id).values(scan_error=text))
    return Result("failed", text, *partial)


def _rematch(mailbox_id: int, viewer: Viewer, today: date) -> None:
    try:
        with _filing, _writing(mailbox_id) as conn:
            trips.rematch_nearby(conn, viewer, today)
    except Exception as e:
        if db.is_busy(e) or isinstance(e, _Disconnected):
            raise
        monitoring.report(e, values=False)


def _scan(mailbox_id: int, now: float, today: date, again: bool = False, backfill: bool = False) -> Result:
    with db.session() as conn:
        row = conn.execute(select(Mailbox.owner_sub, Mailbox.address, Mailbox.history_id, Mailbox.last_scan, Mailbox.scan_labels)
                           .where(Mailbox.id == mailbox_id)).fetchone()
        if row is None:
            return Result("not_started", GONE)
        viewer = _viewer(row["owner_sub"], conn)
        if viewer is None:
            return Result("not_started", NO_PERSON)
        try:
            token = gmail.access_token(conn, mailbox_id, now)
        except gmail.GmailError as e:
            return Result("not_started", str(e))
        ignored = review.ignored(conn, mailbox_id)
    history, last_scan = row["history_id"], row["last_scan"]
    read = made = queued = skipped = dropped = handled = not_travel = followups = with_facts = attached = asked_by_ai = 0
    known: Counter[str] = Counter()
    gaps: list[str] = []
    with db.session() as conn:
        filling = not again and not backfill and autoask.active(conn)
    started = _clock()
    forced: set[str] = set()
    strong = True
    tally: Counter[str] = Counter()
    capped = False
    why: Counter[str] = Counter()
    issued = time.monotonic()

    def current() -> str:
        nonlocal token, issued
        if time.monotonic() - issued > TOKEN_LIFE:
            with db.session() as conn:
                token = gmail.access_token(conn, mailbox_id, time.time())
            issued = time.monotonic()
        return token

    try:
        if again:
            arrived = None
            with db.session() as conn:
                found = list(conn.execute(select(ScannedMessage.message_id).where(
                    ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.outcome == BOOKING).order_by(ScannedMessage.message_id)).scalars())
            pages: Iterable[list[str]] = [found]
        else:
            arrived = None if backfill else gmail.history_id(token)
            term = query.build(None if backfill else _since(last_scan, today), ignored)
            found = []
            pages = gmail.search_pages(current, term) if backfill else [found]
            if not backfill:
                found += gmail.search(token, term)
                if history and last_scan is not None:
                    try:
                        added = gmail.added_since(token, history)
                        found[:] = [m for m in found if m in added]
                    except gmail.HistoryExpired:
                        pass
            picked = decode_labels(row["scan_labels"])
            if picked:
                alive = {label["id"] for label in gmail.labels(token, counts=False)}
                kept = [label for label in picked if label in alive]
                dropped = len(picked) - len(kept)
                if dropped:
                    with db.session() as conn:
                        conn.execute(update(Mailbox).where(Mailbox.id == mailbox_id).values(scan_labels=encode_labels(kept)))
                labelled = list(dict.fromkeys(m for label in kept for m in gmail.search(token, "", label)))
                forced = set(labelled)
                if backfill:
                    pages = itertools.chain(([m for m in page if m not in forced] for page in pages), [labelled])
                else:
                    already = set(found)
                    found += [m for m in labelled if m not in already]
            if forced:
                with db.session() as conn:
                    conn.execute(delete(ScannedMessage).where(ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.outcome == SKIPPED,
                                                              ScannedMessage.message_id.in_(forced)))
            with db.session() as conn:
                legacy = list(conn.execute(select(ReviewItem.message_id).where(ReviewItem.mailbox_id == mailbox_id,
                                   ReviewItem.reason == "generic", ReviewItem.sender_domain.not_in(ignored))).scalars())
                if legacy:
                    conn.execute(delete(ScannedMessage).where(ScannedMessage.mailbox_id == mailbox_id,
                                                              ScannedMessage.message_id.in_(legacy)))
            if legacy:
                forced.update(legacy)
                pages = itertools.chain(pages, [legacy])
        for message_id in _unread(mailbox_id, pages, not again, tally):
            if handled and _clock() - started > BUDGET:
                capped = True
                break
            token = current()
            strong, promotional = True, False
            if not again and message_id not in forced:
                try:
                    head = extract.head(gmail.fetch_head(token, message_id))
                    verdict = triage.decide(head)
                    strong, promotional = triage.strong(head), triage.dismissible(head)
                except gmail.MessageGone:
                    with _writing(mailbox_id) as conn:
                        _record(conn, mailbox_id, message_id, IGNORED, now)
                    continue
                if verdict == "skip":
                    with _writing(mailbox_id) as conn:
                        _record(conn, mailbox_id, message_id, SKIPPED, now)
                    skipped += 1
                    not_travel += triage.shopping(head)
                    handled += 1
                    continue
            try:
                raw = gmail.fetch(token, message_id)
                message = extract.read(raw)
            except gmail.MessageGone:
                if not again:
                    with _writing(mailbox_id) as conn:
                        _record(conn, mailbox_id, message_id, IGNORED, now)
                continue
            followed: list[followup.Followed] = []
            joined: list[int] = []
            refreshed: list[Refreshed] = []
            try:
                with _filing, _writing(mailbox_id) as conn:
                    a, b, wanted, outcome = _file(conn, mailbox_id, viewer, message_id, message, ignored, now, why, again, backfill, strong, followed, joined, gaps if filling else None, refreshed, promotional=promotional)
            except Exception as e:
                if db.is_busy(e) or isinstance(e, _Disconnected):
                    raise
                monitoring.report(e, values=False)
                with _writing(mailbox_id) as conn:
                    review.add(conn, mailbox_id, message_id, message.sender_domain, message.received, "incomplete", now,
                               parking=_parking_in(message.bookings))
                a, b, wanted, outcome = 0, 1, [], UNREADABLE
            if wanted is not None:
                _keep_quietly(mailbox_id, message_id, raw, wanted, now, started, _parking_in(message.bookings))
            if refreshed:
                _retire_quietly(mailbox_id, message_id, message.sender_domain, refreshed)
            if followed:
                _keep_code_quietly(mailbox_id, followed[0].segment_id, raw, now, started)
            if outcome is not None:
                with _writing(mailbox_id) as conn:
                    _record(conn, mailbox_id, message_id, outcome, now, segment_id=followed[0].segment_id if followed else None)
            if outcome == SKIPPED:
                skipped, not_travel, handled = skipped + 1, not_travel + 1, handled + 1
                continue
            if followed:
                followups, with_facts = followups + 1, with_facts + followed[0].new_facts
            attached += bool(joined) and not a
            read, made, queued, handled = read + 1, made + a, queued + b, handled + 1
        if not capped:
            _requeue(mailbox_id, current, started, forced, again)
            asked_by_ai, ai_made, ai_cleared = _ask_waiting(mailbox_id, current, started, known)
            asked_by_ai += _fill_gaps(mailbox_id, current, started, viewer, gaps)
            made, queued = made + ai_made, max(0, queued - ai_cleared)
        _rematch(mailbox_id, viewer, today)
        if not again and not backfill:
            with db.session() as conn:
                conn.execute(update(Mailbox).where(Mailbox.id == mailbox_id).values(
                    scan_error=None, **({} if capped else {"last_scan": now, **({"history_id": arrived} if arrived else {})})))
    except _Disconnected:
        return Result("not_started", GONE)
    except gmail.GmailError as e:
        return _fail(mailbox_id, str(e), (read, made, queued))
    except Exception as e:
        monitoring.report(e, values=False)
        return _fail(mailbox_id, FAILED_GENERALLY, (read, made, queued))
    if not again and not backfill:
        remember(mailbox_id, Summary(tally["pending"], read, made, queued, skipped, capped, dropped, tally["found"] - tally["pending"] + handled, tally["found"], not_travel, followups, with_facts, attached,
                                     asked_by_ai, known["already_known"], known["older_copy"]))
    monitoring.log(f"{'Read a mailbox’s bookings again' if again else 'Looked back through a mailbox' if backfill else 'Scanned a mailbox'}: {tally['pending']} message(s) found, "
                   f"{read} read, {made} booking(s) added or changed, {queued} to review, {f'{followups} follow-up(s) attached ({with_facts} with details not applied), ' if followups else ''}{f'{attached} email(s) attached to an existing booking, ' if attached else ''}{f'{asked_by_ai} sent to the AI, ' if asked_by_ai else ''}{f'{sum(known.values())} attached as nothing new ({known["already_known"]} × already known, {known["older_copy"]} × older copy), ' if known else ''}{skipped} skipped ({not_travel} as not travel){', more waiting' if capped else ''}.")
    if why:
        monitoring.log("What stopped messages being read: " + "; ".join(f"{n} × {what}" for what, n in sorted(why.items())) + ".")
    return Result("done", None, read, made, queued, tally["pending"], skipped, capped)


class OnPhone(NamedTuple):
    waiting: review.Waiting | None
    in_parts: bool
    email: Content
    images: list[stored_mail.Image]
    segments: tuple[int, ...] = ()


class SharedResult(NamedTuple):
    bookings: int
    review: int
    attached: bool
    on_phone: OnPhone | None = None


def file_shared(mailbox_id: int, message_id: str, raw: dict[str, Any], message: extract.Message, now: float) -> SharedResult | None:
    if db.on_phone():
        return _share_on_phone(message_id, raw, message, now)
    try:
        return _file_shared(mailbox_id, message_id, raw, message, now)
    except _Disconnected:
        return None


class _NeedsApplesModel(Exception):
    pass


class ClosedOnPhone(Exception):
    pass


@contextlib.contextmanager
def _while_open(opened: Engine) -> Iterator[None]:
    try:
        if not db.is_phones(opened):
            raise ClosedOnPhone
        yield
    except Exception:
        if db.is_phones(opened):
            raise
        raise ClosedOnPhone from None


def _ask_apples_model(raw: dict[str, Any]) -> applemodel.Reading:
    return applemodel.read(extract.plain_text(raw))


def _share_on_phone(message_id: str, raw: dict[str, Any], message: extract.Message, now: float) -> SharedResult | None:
    opened = db.engine()
    email = extract.keep(raw)
    try:
        return _file_on_phone(opened, message_id, email, message, now, None)
    except _NeedsApplesModel:
        reading = _ask_apples_model(raw)
    if reading.found_nothing and not (message.bookings or message.unread or message.markup):
        monitoring.log("Read a shared message: no booking in it.")
        return SharedResult(0, 0, False, OnPhone(None, reading.in_parts, *email))
    return _file_on_phone(opened, message_id, email, message, now, reading)


def _file_on_phone(opened: Engine, message_id: str, email: tuple[Content, list[stored_mail.Image]], message: extract.Message, now: float,
                   reading: applemodel.Reading | None) -> SharedResult | None:
    content, images = email
    in_parts = reading is not None and reading.in_parts
    followed: list[followup.Followed] = []
    lacking: list[extract.Booking] = []
    with _while_open(opened), _filing, db.session() as conn:
        mailbox_id, viewer = mailbox_of(conn, LOCAL), _viewer(LOCAL, conn)
        if mailbox_id is None or viewer is None:
            return None
        already = review.waiting(conn, mailbox_id, message_id)
        if already is not None:
            return SharedResult(0, 0, False, OnPhone(already, in_parts, content, images))
        made, queued, wanted, outcome = _file(conn, mailbox_id, viewer, message_id, message, [], now, follow=followed, ask=False, lacking=lacking)
        if outcome == UNREADABLE and reading is None:
            raise _NeedsApplesModel
        if queued and (lacking or reading is not None):
            _suggest_on_phone(conn, mailbox_id, message_id, [ingest.with_gaps(conn, b) for b in lacking], reading)
        waiting = review.waiting(conn, mailbox_id, message_id)
        _note_unkept(conn, mailbox_id, message_id, content, images, now, waiting, wanted)
        if followed:
            _keep_the_one_code(conn, followed[0].segment_id, mailbox_id, content, images, now)
        if not db.commit_on_phone(conn, opened):
            raise ClosedOnPhone
    monitoring.log(f"Read a shared message: {made} booking(s) added or changed, {queued} to review.")
    return SharedResult(made, queued, bool(followed), OnPhone(waiting, in_parts, content, images, tuple(f.segment_id for f in followed) or tuple(wanted or ())))


def _suggest_on_phone(conn: db.Connection, mailbox_id: int, message_id: str, fixed: list[ai.Suggestion], reading: applemodel.Reading | None) -> None:
    said, beside = review.keeping_fixed(fixed, reading.bookings if reading else [])
    problem = None if reading is None else ai.NO_BOOKING if reading.found_nothing else reading.problem
    review.set_suggestions(conn, mailbox_id, message_id, applemodel.with_one_day_each(said, fixed) + beside, problem,
                           auto=True if reading and reading.bookings else None)


def _only_code(images: list[stored_mail.Image]) -> list[stored_mail.Image]:
    fits = gate_codes.qualifying(images)
    return [images[fits[0]]] if len(fits) == 1 else []


def _keep_the_one_code(conn: db.Connection, segment_id: int, mailbox_id: int, content: Content, images: list[stored_mail.Image], now: float) -> None:
    gate_codes.offer(conn, segment_id, mailbox_id, _only_code(images), content["received"], now)


def _note_unkept(conn: db.Connection, mailbox_id: int, message_id: str, content: Content, images: list[stored_mail.Image], now: float,
                 waiting: review.Waiting | None, segments: list[int] | None) -> None:
    if segments is None:
        return
    parking = waiting is not None and "parking" in waiting.kinds
    stored_mail.note(conn, mailbox_id, message_id, content["sender_domain"], content["received"], now, _only_code(images) if parking else [])
    for segment_id in segments:
        stored_mail.link(conn, segment_id, mailbox_id, message_id)
        _keep_the_one_code(conn, segment_id, mailbox_id, content, images, now)


def _file_shared(mailbox_id: int, message_id: str, raw: dict[str, Any], message: extract.Message, now: float) -> SharedResult | None:
    followed: list[followup.Followed] = []
    with _filing, _writing(mailbox_id) as conn:
        owner = conn.execute(select(Mailbox.owner_sub).where(Mailbox.id == mailbox_id)).scalar()
        viewer = None if owner is None else _viewer(owner, conn)
        if viewer is None:
            return None
        if conn.execute(select(ReviewItem.id).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id)).scalar() is not None:
            return SharedResult(0, 0, False)
        made, queued, wanted, _outcome = _file(conn, mailbox_id, viewer, message_id, message, [], now, follow=followed, ask=False)
    if wanted is not None:
        keep_message(mailbox_id, message_id, raw, wanted, now)
    if followed:
        _keep_code_quietly(mailbox_id, followed[0].segment_id, raw, now)
    monitoring.log(f"Read a shared message: {made} booking(s) added or changed, {queued} to review.")
    return SharedResult(made, queued, bool(followed))


def run(mailbox_id: int, today: date, again: bool = False, backfill: bool = False, sender: str | None = None) -> Result:
    result = scan(mailbox_id, time.time(), today, again, backfill, sender)
    chained = 0
    while result.state == "done" and result.capped and not again and chained < MAX_CHAIN:
        chained += 1
        result = scan(mailbox_id, time.time(), today, False, backfill, sender)
    return result


def scan_all(today: date, scanned: list[int] | None = None) -> list[Result]:
    with db.session() as conn:
        ids = list(conn.execute(select(Mailbox.id).where(Mailbox.status != gmail.RECONNECT).order_by(Mailbox.id)).scalars())
    covered = [] if scanned is None else scanned
    results = []
    for i in ids:
        covered.append(i)
        result = run(i, today)
        if result.state == "busy":
            covered.remove(i)
        results.append(result)
    return results
