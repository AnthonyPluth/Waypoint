from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any, Literal, NamedTuple, TypedDict, cast

from sqlalchemy import and_, delete, or_, select, update

from ...storage import db, stored_mail
from ...storage.models import IgnoredSender, Mailbox, Person, ReviewItem, ScannedMessage, SegmentMessage, StoredMessage, TrustedSender
from .. import trips, visibility
from ..visibility import Viewer
from . import ai, query, triage
from .gatecode import Linked, parking_linked

Reason = Literal["no_markup", "incomplete", "broken", "match", "generic"]
UNKNOWN_SENDER = ""
IGNORED = "ignored"
GROUPED: tuple[Reason, ...] = ("no_markup", "incomplete", "broken")
HOLDING: tuple[Reason, ...] = ("incomplete", "match")


class OtherOut(TypedDict):
    id: int
    subject: str | None
    has_email: bool
    received: str | None


class ItemOut(TypedDict):
    id: int
    address: str
    owner: str
    mine: bool
    sender_domain: str
    known_sender: bool
    holds_bookings: bool
    subject: str | None
    has_email: bool
    received: str | None
    reason: Reason
    suggestions: list[ai.Suggestion]
    suggestion_error: str | None
    auto_read: bool
    count: int
    others: list[OtherOut]


def add(conn: db.Connection, mailbox_id: int, message_id: str, sender_domain: str | None, received: str | None,
        reason: Reason, now: float, held: list[tuple[trips.SegmentIn, list[int]]] | None = None, gap: str | None = None,
        reference: str | None = None, parking: int | None = None) -> None:
    matches = json.dumps([{"id": n, "booking": b, "candidates": c} for n, (b, c) in enumerate(held, 1)], separators=(",", ":")) if held else None
    db.insert_ignore(conn, ReviewItem, {"mailbox_id": mailbox_id, "message_id": message_id,
                                        "sender_domain": sender_domain or UNKNOWN_SENDER,
                                        "received": received, "reason": reason, "created": now, "matches": matches, "gap": gap,
                                        "reference": stored_mail.reference_key(reference) if reference and reason in GROUPED and not held else None,
                                        "parking": parking or None},
                     key=["mailbox_id", "message_id"])


def raise_parking(conn: db.Connection, mailbox_id: int, message_id: str, parking: int) -> None:
    if parking > 0:
        conn.execute(update(ReviewItem).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id,
                                              or_(ReviewItem.parking.is_(None), ReviewItem.parking < parking)).values(parking=parking))


def set_suggestions(conn: db.Connection, mailbox_id: int, message_id: str, suggestions: list[ai.Suggestion],
                    error: str | None, auto: bool | None = None) -> None:
    kept = {} if auto is None else {"auto_state": "read" if auto and suggestions else None, "auto_tries": 0}
    conn.execute(update(ReviewItem).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id)
                 .values(suggestion=json.dumps(suggestions) if suggestions else None, suggestion_error=error, **kept))


def set_read_suggestions(conn: db.Connection, mailbox_id: int, message_id: str, suggestions: list[ai.Suggestion]) -> None:
    held = conn.execute(select(ReviewItem.suggestion).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id)).scalar()
    if all(x.get("parsed") for x in suggestions_of(held)):
        set_suggestions(conn, mailbox_id, message_id, suggestions, None)


def fixed_suggestions(conn: db.Connection, mailbox_id: int, message_id: str) -> list[ai.Suggestion]:
    held = suggestions_of(conn.execute(select(ReviewItem.suggestion).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id)).scalar())
    return held if all(x.get("parsed") for x in held) else []


NOT_VALUES = ("sources", "parsed", "alternative")


def _same_reservation(fixed: ai.Suggestion, said: ai.Suggestion) -> bool:
    if fixed.get("kind") != said.get("kind"):
        return False
    first, second = fixed.get("confirmation"), said.get("confirmation")
    return not (first and second and first.upper() != second.upper())


def keeping_fixed(fixed: list[ai.Suggestion], said: list[ai.Suggestion]) -> tuple[list[ai.Suggestion], list[ai.Suggestion]]:
    out: list[ai.Suggestion] = []
    held: list[ai.Suggestion] = []
    paired: set[int] = set()
    for suggestion in said:
        options = [n for n, p in enumerate(fixed) if _same_reservation(p, suggestion)]
        sure = len(options) == 1 and sum(1 for other in said if _same_reservation(fixed[options[0]], other)) == 1
        merged: dict[str, Any] = dict(suggestion)
        if sure:
            paired.add(options[0])
            for key, value in fixed[options[0]].items():
                if value and key not in NOT_VALUES:
                    merged[key] = value
        found = cast(ai.Suggestion, merged)
        if sure or not any(p.get("kind") == suggestion.get("kind") for p in fixed):
            out.append(found)
        else:
            held.append(found)
    return out, _marked(fixed, said, held, [p for n, p in enumerate(fixed) if n not in paired])


def _marked(fixed: list[ai.Suggestion], said: list[ai.Suggestion], held: list[ai.Suggestion], left: list[ai.Suggestion]) -> list[ai.Suggestion]:
    out = held + left
    number = 0
    for kind in dict.fromkeys(x.get("kind") for x in held):
        theirs = [n for n, x in enumerate(held) if x.get("kind") == kind]
        ours = [n for n, x in enumerate(left) if x.get("kind") == kind]
        if len(theirs) == 1 and len(ours) == 1 and sum(1 for x in fixed if x.get("kind") == kind) == 1 and sum(1 for x in said if x.get("kind") == kind) == 1:
            number += 1
            out[theirs[0]] = cast(ai.Suggestion, {**held[theirs[0]], "alternative": number})
            out[len(held) + ours[0]] = cast(ai.Suggestion, {**left[ours[0]], "alternative": number})
    return out


class Waiting(NamedTuple):
    id: int
    suggestions: list[ai.Suggestion]
    problem: str | None
    kinds: frozenset[str]
    matches: int = 0


def waiting(conn: db.Connection, mailbox_id: int, message_id: str) -> Waiting | None:
    row = conn.execute(select(ReviewItem.id, ReviewItem.suggestion, ReviewItem.suggestion_error, ReviewItem.matches)
                       .where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.message_id == message_id)).fetchone()
    if row is None:
        return None
    suggested = suggestions_of(row["suggestion"])
    entries = entries_of(row)
    kinds = [s.get("kind") for s in suggested] + [e["booking"].get("kind") for e in entries]
    return Waiting(int(row["id"]), suggested, row["suggestion_error"], frozenset(str(k) for k in kinds if k), len(entries))


def suggestions_of(stored: str | None) -> list[ai.Suggestion]:
    if not stored:
        return []
    found = json.loads(stored)
    return found if isinstance(found, list) else [found]


def _seen_by(owner: str) -> Any:
    return or_(Mailbox.owner_sub == owner, Mailbox.share_review.is_(True))


def _group_key(row: Any, alone: int) -> tuple[Any, ...]:
    if row["reference"] is None or row["reason"] not in GROUPED or row["matches"] is not None:
        return ("alone", alone)
    return (row["mailbox_id"], row["sender_domain"], row["reference"])


def listing(conn: db.Connection, owner: str) -> list[ItemOut]:
    rows = conn.execute(select(ReviewItem.id, ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.sender_domain,
                               ReviewItem.received, ReviewItem.reason, Mailbox.address, Mailbox.owner_sub, Person.display_name,
                               ReviewItem.suggestion, ReviewItem.suggestion_error, ReviewItem.matches, ReviewItem.reference,
                               ReviewItem.auto_state)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                        .outerjoin(Person, Person.user_sub == Mailbox.owner_sub).where(_seen_by(owner), ReviewItem.reason != "match")
                        .order_by(ReviewItem.received.is_(None), ReviewItem.received.desc(), ReviewItem.id.desc())).fetchall()
    subjects = stored_mail.subjects(conn, (r["mailbox_id"] for r in rows))
    groups: dict[tuple[Any, ...], list[Any]] = {}
    for n, r in enumerate(rows):
        groups.setdefault(_group_key(r, n), []).append(r)
    return [{"id": r["id"], "address": r["address"], "owner": r["display_name"] or r["address"], "mine": r["owner_sub"] == owner,
             "sender_domain": r["sender_domain"], "known_sender": triage.sender_in(r["sender_domain"], query.SENDERS), "holds_bookings": r["matches"] is not None, "subject": subjects.get((r["mailbox_id"], r["message_id"])),
             "has_email": (r["mailbox_id"], r["message_id"]) in subjects,
             "received": r["received"], "reason": r["reason"],
             "suggestions": suggestions_of(r["suggestion"]), "suggestion_error": r["suggestion_error"],
             "auto_read": r["auto_state"] == "read" and bool(r["suggestion"]),
             "count": len(members),
             "others": [{"id": o["id"], "subject": subjects.get((o["mailbox_id"], o["message_id"])),
                         "has_email": (o["mailbox_id"], o["message_id"]) in subjects, "received": o["received"]} for o in members[1:]]}
            for members in groups.values() for r in members[:1]]


def pending(conn: db.Connection, owner: str) -> list[Any]:
    return list(conn.execute(select(ReviewItem.id, ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.sender_domain, ReviewItem.received,
                                    ReviewItem.reason, ReviewItem.suggestion, ReviewItem.matches, Mailbox.owner_sub)
                             .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id).where(_seen_by(owner))).fetchall())


def visible(conn: db.Connection, owner: str, item_id: int) -> Any:
    return conn.execute(select(ReviewItem.id, ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.sender_domain, ReviewItem.received,
                               ReviewItem.reason, ReviewItem.suggestion, ReviewItem.suggestion_error, ReviewItem.matches, ReviewItem.parking, Mailbox.owner_sub)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id).where(ReviewItem.id == item_id, _seen_by(owner))).fetchone()


def arrived(conn: db.Connection, owner: str, since: float, mailbox_ids: Collection[int]) -> list[str]:
    if not mailbox_ids:
        return []
    rows = conn.execute(select(ReviewItem.mailbox_id, ReviewItem.message_id).join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                        .where(_seen_by(owner), ReviewItem.created >= since, ReviewItem.mailbox_id.in_(sorted(mailbox_ids)),
                               or_(ReviewItem.reason.in_(HOLDING), ReviewItem.suggestion.is_not(None))).order_by(ReviewItem.id)).fetchall()
    return [f"{r['mailbox_id']}/{r['message_id']}" for r in rows]


def count(conn: db.Connection, owner: str) -> int:
    rows = conn.execute(select(ReviewItem.mailbox_id, ReviewItem.sender_domain, ReviewItem.reference, ReviewItem.reason, ReviewItem.matches)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id).where(_seen_by(owner))).fetchall()
    return len({_group_key(r, n) for n, r in enumerate(rows)})


def _mine(conn: db.Connection, owner: str, item_id: int) -> dict[str, Any] | None:
    row = conn.execute(select(ReviewItem.id, ReviewItem.mailbox_id, ReviewItem.sender_domain)
                       .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                       .where(ReviewItem.id == item_id, Mailbox.owner_sub == owner)).fetchone()
    return dict(row) if row is not None else None


def locate(conn: db.Connection, owner: str, item_id: int) -> tuple[int, str] | None:
    row = conn.execute(select(ReviewItem.mailbox_id, ReviewItem.message_id).join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                       .where(ReviewItem.id == item_id, Mailbox.owner_sub == owner)).fetchone()
    return (int(row["mailbox_id"]), str(row["message_id"])) if row is not None else None


def _seen_message(conn: db.Connection, owner: str, item_id: int) -> tuple[int, str] | None:
    row = conn.execute(select(ReviewItem.mailbox_id, ReviewItem.message_id).join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                       .where(ReviewItem.id == item_id, _seen_by(owner))).fetchone()
    return None if row is None else (int(row["mailbox_id"]), str(row["message_id"]))


def stored_email(conn: db.Connection, owner: str, item_id: int) -> tuple[bool, stored_mail.Content | None]:
    found = _seen_message(conn, owner, item_id)
    return (False, None) if found is None else (True, stored_mail.get(conn, *found))


def stored_image(conn: db.Connection, owner: str, item_id: int, index: int) -> stored_mail.Image | None:
    found = _seen_message(conn, owner, item_id)
    return None if found is None else stored_mail.image_of(conn, *found, index)


def parking_held(row: Any) -> int:
    kinds = [e["booking"].get("kind") for e in json.loads(row["matches"])] if row["matches"] else []
    kinds += [s.get("kind") for s in suggestions_of(row["suggestion"])]
    return max(sum(1 for k in kinds if k == "parking"), int(row["parking"] or 0))


def linked(conn: db.Connection, row: Any, segments: Collection[int], target: int | None = None) -> Linked:
    box, message = int(row["mailbox_id"]), str(row["message_id"])
    return Linked(box, message, tuple(dict.fromkeys(segments)), max(parking_held(row), parking_linked(conn, box, message)), target)


def lock(conn: db.Connection, item_id: int) -> None:
    conn.execute(select(ReviewItem.id).where(ReviewItem.id == item_id).with_for_update()).fetchone()


def unlinked(conn: db.Connection, segments: Collection[int], mailbox_id: int, message_id: str) -> list[int]:
    ids = sorted(set(segments))
    had = set(conn.execute(select(SegmentMessage.segment_id).join(StoredMessage, StoredMessage.id == SegmentMessage.stored_message_id)
                           .where(StoredMessage.mailbox_id == mailbox_id, StoredMessage.message_id == message_id,
                                  SegmentMessage.segment_id.in_(ids))).scalars()) if ids else set()
    return [n for n in dict.fromkeys(segments) if n not in had]


def _link_made(conn: db.Connection, row: Any, bookings: tuple[Viewer, list[int]] | None) -> list[int]:
    made = [n for n in bookings[1] if visibility.visible_segment(conn, bookings[0], n) is not None] if bookings is not None else []
    for n in made:
        stored_mail.link(conn, n, int(row["mailbox_id"]), str(row["message_id"]))
    return made


def dismiss(conn: db.Connection, owner: str, item_id: int, bookings: tuple[Viewer, list[int]] | None = None, trust: bool = False,
            only_this: bool = False, keep_matches: bool = False) -> Linked | None:
    lock(conn, item_id)
    seen = conn.execute(select(ReviewItem.id, ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.reason, ReviewItem.sender_domain,
                               ReviewItem.reference, ReviewItem.matches, ReviewItem.suggestion, ReviewItem.parking)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                        .where(ReviewItem.id == item_id, _seen_by(owner))).fetchone()
    if seen is None:
        return None
    made = _link_made(conn, seen, bookings)
    if trust and made and seen["reason"] == "generic" and seen["sender_domain"] != UNKNOWN_SENDER:
        db.insert_ignore(conn, TrustedSender, {"mailbox_id": seen["mailbox_id"], "domain": seen["sender_domain"]}, key=["mailbox_id", "domain"])
    if keep_matches and seen["matches"] is not None:
        conn.execute(update(ReviewItem).where(ReviewItem.id == item_id).values(reason="match", suggestion=None, suggestion_error=None, gap=None))
        return linked(conn, seen, made)
    same = [ReviewItem.id == item_id]
    if not only_this and _group_key(seen, 0)[0] != "alone":
        same.append(and_(ReviewItem.mailbox_id == seen["mailbox_id"], ReviewItem.sender_domain == seen["sender_domain"],
                         ReviewItem.reference == seen["reference"], ReviewItem.reason.in_(GROUPED), ReviewItem.matches.is_(None)))
    conn.execute(delete(ReviewItem).where(or_(*same)))
    stored_mail.prune(conn)
    return linked(conn, seen, made)


def drop_suggestions(conn: db.Connection, owner: str, item_id: int, picks: list[int], bookings: tuple[Viewer, list[int]] | None = None) -> Linked | None:
    lock(conn, item_id)
    row = visible(conn, owner, item_id)
    if row is None:
        return None
    stored = suggestions_of(row["suggestion"])
    if not all(1 <= n <= len(stored) for n in picks):
        return None
    made = _link_made(conn, row, bookings)
    if picks:
        set_suggestions(conn, int(row["mailbox_id"]), str(row["message_id"]), [x for n, x in enumerate(stored, 1) if n not in picks], row["suggestion_error"])
    return linked(conn, row, made)


def ignore_sender(conn: db.Connection, owner: str, item_id: int) -> int | None:
    row = _mine(conn, owner, item_id)
    if row is None or row["sender_domain"] == UNKNOWN_SENDER:
        return None
    db.insert_ignore(conn, IgnoredSender, {"mailbox_id": row["mailbox_id"], "domain": row["sender_domain"]},
                     key=["mailbox_id", "domain"])
    waiting = select(ReviewItem.message_id).where(ReviewItem.mailbox_id == row["mailbox_id"], ReviewItem.sender_domain == row["sender_domain"])
    conn.execute(update(ScannedMessage).where(ScannedMessage.mailbox_id == row["mailbox_id"], ScannedMessage.message_id.in_(waiting))
                 .values(outcome=IGNORED, sender_domain=row["sender_domain"]))
    left = int(conn.execute(delete(ReviewItem).where(ReviewItem.mailbox_id == row["mailbox_id"],
                                                     ReviewItem.sender_domain == row["sender_domain"],
                                                     ReviewItem.matches.is_(None))).rowcount)
    stored_mail.prune(conn)
    return left


def sender_to_ignore(conn: db.Connection, owner: str, item_id: int) -> tuple[int, str] | None:
    row = _mine(conn, owner, item_id)
    if row is None or row["sender_domain"] == UNKNOWN_SENDER:
        return None
    return int(row["mailbox_id"]), str(row["sender_domain"])


def stop_ignoring(conn: db.Connection, mailbox_id: int, domain: str) -> bool:
    removed = conn.execute(delete(IgnoredSender).where(IgnoredSender.mailbox_id == mailbox_id, IgnoredSender.domain == domain)).rowcount
    if not removed:
        return False
    conn.execute(delete(ScannedMessage).where(
        ScannedMessage.mailbox_id == mailbox_id, ScannedMessage.outcome == IGNORED,
        or_(ScannedMessage.sender_domain.is_(None), ScannedMessage.sender_domain == domain,
            ScannedMessage.sender_domain.endswith("." + domain, autoescape=True))))
    return True


def trusted(conn: db.Connection, mailbox_id: int, domain: str | None) -> bool:
    if not domain:
        return False
    known = conn.execute(select(TrustedSender.domain).where(TrustedSender.mailbox_id == mailbox_id)).scalars()
    return any(domain == d or domain.endswith("." + d) for d in known)


def asked(conn: db.Connection, mailbox_id: int, domain: str | None) -> bool:
    return conn.execute(select(ReviewItem.id).where(ReviewItem.mailbox_id == mailbox_id, ReviewItem.reason == "generic",
                                                    ReviewItem.sender_domain == (domain or UNKNOWN_SENDER))).fetchone() is not None


def add_generic(conn: db.Connection, mailbox_id: int, message_id: str, sender_domain: str | None, received: str | None,
                suggestions: list[ai.Suggestion], now: float, error: str | None = None) -> None:
    add(conn, mailbox_id, message_id, sender_domain, received, "generic", now)
    set_suggestions(conn, mailbox_id, message_id, suggestions, error)


def ignored(conn: db.Connection, mailbox_id: int) -> list[str]:
    return list(conn.execute(select(IgnoredSender.domain).where(IgnoredSender.mailbox_id == mailbox_id).order_by(IgnoredSender.domain)).scalars())


class CandidateOut(TypedDict):
    segment_id: int
    trip_id: int
    trip_name: str
    kind: str
    provider: str | None
    origin: str | None
    destination: str | None
    start_local: str
    end_local: str


class BookingOut(TypedDict):
    kind: str
    provider: str | None
    confirmation: str | None
    origin: str | None
    destination: str | None
    start_local: str
    end_local: str


class MatchOut(TypedDict):
    item_id: int
    entry: int
    subject: str | None
    received: str | None
    mine: bool
    booking: BookingOut
    candidates: list[CandidateOut]


def matches(conn: db.Connection, owner: str, viewer: Viewer) -> list[MatchOut]:
    rows = conn.execute(select(ReviewItem.id, ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.received, ReviewItem.matches,
                               Mailbox.owner_sub)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                        .where(_seen_by(owner), ReviewItem.matches.is_not(None))
                        .order_by(ReviewItem.received.is_(None), ReviewItem.received.desc(), ReviewItem.id.desc())).fetchall()
    if not rows:
        return []
    subjects = stored_mail.subjects(conn, (r["mailbox_id"] for r in rows))
    seen = {s.id: s for s in visibility.visible_segments(conn, viewer) if s.status != "cancelled"}
    names = {t.id: t.name for t in visibility.visible_trips(conn, viewer)}
    out: list[MatchOut] = []
    for r in rows:
        for i, entry in enumerate(json.loads(r["matches"]), 1):
            entry = {"id": i, **entry}
            b = entry["booking"]
            out.append({
                "item_id": r["id"], "entry": entry["id"], "subject": subjects.get((r["mailbox_id"], r["message_id"])), "received": r["received"],
                "mine": r["owner_sub"] == owner,
                "booking": {"kind": b["kind"], "provider": b.get("provider"), "confirmation": b.get("confirmation"),
                            "origin": b.get("origin"), "destination": b.get("destination"),
                            "start_local": b["start_local"], "end_local": b["end_local"]},
                "candidates": [{"segment_id": s.id, "trip_id": s.trip_id, "trip_name": names.get(s.trip_id, ""), "kind": s.kind,
                                "provider": s.provider, "origin": s.origin, "destination": s.destination,
                                "start_local": s.start_local, "end_local": s.end_local}
                               for s in (seen.get(c) for c in entry["candidates"]) if s is not None]})
    return out


def _held(conn: db.Connection, owner: str, item_id: int) -> Any:
    lock(conn, item_id)
    return conn.execute(select(ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.reason, ReviewItem.matches, ReviewItem.suggestion, ReviewItem.parking)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                        .where(ReviewItem.id == item_id, _seen_by(owner), ReviewItem.matches.is_not(None))).fetchone()


def _entries(row: Any) -> list[dict[str, Any]]:
    return [{"id": i, **e} for i, e in enumerate(json.loads(row["matches"]), 1)]


def _leave(conn: db.Connection, item_id: int, reason: str, left: list[dict[str, Any]]) -> None:
    if left:
        conn.execute(update(ReviewItem).where(ReviewItem.id == item_id).values(matches=json.dumps(left, separators=(",", ":"))))
    elif reason == "match":
        conn.execute(delete(ReviewItem).where(ReviewItem.id == item_id))
    else:
        conn.execute(update(ReviewItem).where(ReviewItem.id == item_id).values(matches=None))
    stored_mail.prune(conn)


def entries_of(row: Any) -> list[dict[str, Any]]:
    return _entries(row) if row["matches"] else []


def finish_entry(conn: db.Connection, row: Any, entry_id: int, segment_id: int) -> Linked:
    fresh = unlinked(conn, [segment_id], int(row["mailbox_id"]), str(row["message_id"]))
    stored_mail.link(conn, segment_id, int(row["mailbox_id"]), str(row["message_id"]))
    _leave(conn, int(row["id"]), row["reason"], [e for e in _entries(row) if e["id"] != entry_id])
    return linked(conn, row, fresh, segment_id)


def settle(conn: db.Connection, owner: str, viewer: Viewer, item_id: int, entry_id: int, segment_id: int | None,
           trip_id: int | None = None, any_visible: bool = False, assistant: bool = False) -> Linked | None:
    row = _held(conn, owner, item_id)
    if row is None:
        return None
    entries = _entries(row)
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry is None:
        return None
    if segment_id is None:
        added = trips.add_segment(conn, viewer, entry["booking"], trip_id, source="email", assistant=assistant)
        if added is None:
            raise trips.Invalid("The booking couldn’t be added")
        target = added["id"]
    else:
        if not any_visible and segment_id not in entry["candidates"]:
            raise trips.Invalid("That isn’t one of the bookings it could be")
        trips.merge_email_segment(conn, viewer, entry["booking"], into=segment_id, assistant=assistant)
        target = segment_id
    fresh = unlinked(conn, [int(target)], int(row["mailbox_id"]), str(row["message_id"]))
    stored_mail.link(conn, target, int(row["mailbox_id"]), str(row["message_id"]))
    _leave(conn, item_id, row["reason"], [e for e in entries if e["id"] != entry_id])
    return linked(conn, row, fresh, int(target))


def same_booking(conn: db.Connection, owner: str, viewer: Viewer, item_id: int, fields: trips.SegmentIn) -> tuple[bool, CandidateOut | None]:
    if _seen_message(conn, owner, item_id) is None:
        return False, None
    found = trips.find_same_reservation(conn, viewer, fields)
    if found is None:
        return True, None
    trip = visibility.visible_trip(conn, viewer, found.trip_id)
    return True, {"segment_id": found.id, "trip_id": found.trip_id, "trip_name": trip.name if trip else "", "kind": found.kind,
                  "provider": found.provider, "origin": found.origin, "destination": found.destination,
                  "start_local": found.start_local, "end_local": found.end_local}


def attach(conn: db.Connection, owner: str, viewer: Viewer, item_id: int, fields: trips.SegmentIn) -> Linked | None:
    lock(conn, item_id)
    seen = conn.execute(select(ReviewItem.mailbox_id, ReviewItem.message_id, ReviewItem.matches, ReviewItem.suggestion, ReviewItem.parking)
                        .join(Mailbox, Mailbox.id == ReviewItem.mailbox_id)
                        .where(ReviewItem.id == item_id, _seen_by(owner))).fetchone()
    if seen is None:
        return None
    found = trips.find_same_reservation(conn, viewer, fields)
    if found is None:
        raise trips.Invalid("That is no longer the same as a booking you can see")
    trips.merge_email_segment(conn, viewer, fields, fill_only=True, into=found.id)
    stored_mail.link(conn, found.id, int(seen["mailbox_id"]), str(seen["message_id"]))
    return linked(conn, seen, [], int(found.id))


def drop(conn: db.Connection, owner: str, item_id: int, entry_id: int) -> bool:
    row = _held(conn, owner, item_id)
    if row is None:
        return False
    entries = _entries(row)
    if not any(e["id"] == entry_id for e in entries):
        return False
    _leave(conn, item_id, row["reason"], [e for e in entries if e["id"] != entry_id])
    return True
