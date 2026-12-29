from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, fields, replace
from datetime import UTC, datetime, time, timedelta
from typing import Literal, NotRequired, TypedDict, cast

from sqlalchemy import delete, select
from sqlalchemy import or_ as sa_or

from .. import dates, monitoring
from ..providers import aeroapi
from ..providers import flightstatus as service
from ..storage import db
from ..storage import settings_keys as sk
from ..storage.models import FlightAlert, FlightArrival, FlightCheck, FlightStatus, Segment, SegmentTraveler
from . import flightnotify, reminders, seatmaps, trips, visibility
from .visibility import Viewer

DEFAULT_LIMIT = 400
FLIGHTAWARE_DEFAULT_LIMIT = 100
SourceName = Literal["aerodatabox", "flightaware"]
AERODATABOX: SourceName = "aerodatabox"
FLIGHTAWARE: SourceName = "flightaware"
BUDGETS: dict[SourceName, tuple[str, str, str]] = {
    AERODATABOX: (sk.FLIGHT_STATUS_MONTH, sk.FLIGHT_STATUS_CALLS, sk.FLIGHT_STATUS_PAUSED),
    FLIGHTAWARE: (sk.FLIGHTAWARE_MONTH, sk.FLIGHTAWARE_CALLS, sk.FLIGHTAWARE_PAUSED),
}
REDUCED_FROM = 0.9
WEEK_AHEAD = timedelta(days=7)
FIRST_ANNOUNCED = timedelta(hours=24)
WATCH_DAYS_AHEAD = 9
SEEN_AT = "fetched_at_seen"
HELD_BACK = (service.CANCELLED, service.DIVERTED)
CHECKS = (("7d", WEEK_AHEAD), ("24h", FIRST_ANNOUNCED), ("3h", timedelta(hours=3)), ("1h", timedelta(hours=1)),
          ("20m", timedelta(minutes=20)))
ONE_HOUR = "1h"
AHEAD_OF_DELAY = (("1h late", timedelta(hours=1)), ("20m late", timedelta(minutes=20)))
REFRESH_AFTER = timedelta(minutes=15)
LATE = timedelta(hours=6)
OVERDUE_EVERY = timedelta(minutes=15)
OVERDUE_FAST_FOR = timedelta(hours=2)
OVERDUE_SLOW_EVERY = timedelta(hours=1)
MOST_LATE = timedelta(days=1)
PAUSE = timedelta(hours=1)
CHECK_KEEP_DAYS = 7
LANDED_RETRY_FOR = timedelta(hours=3)
OVER = (service.LANDED, service.CANCELLED, service.DIVERTED)
BOARDING_BEFORE = timedelta(minutes=40)
STATUS_STALE_AFTER = timedelta(hours=3)
PHONE_ARRIVAL_AFTER = 0.5

Reason = Literal["limit", "rate", "key"]
Shown = Literal["scheduled", "delayed", "departed", "landed", "cancelled", "diverted"]

_lock = threading.Lock()
_record_lock = threading.RLock()
_held_lock = threading.Lock()
_held: dict[tuple[str, str], tuple[service.Status, datetime, datetime]] = {}
_failed: set[tuple[str, str]] = set()


class NotAFlight(ValueError):
    pass


class ArrivalRefused(ValueError):
    pass


@dataclass(frozen=True)
class Flight:
    number: str
    day: str
    origin: str | None
    departs: datetime
    arrives: datetime


@dataclass(frozen=True)
class Pause:
    until: datetime
    reason: Reason


@dataclass(frozen=True)
class Usage:
    source: SourceName
    month: str
    used: int
    limit: int
    paused: Pause | None

    @property
    def reduced(self) -> bool:
        return self.used >= self.limit * REDUCED_FROM


class StatusOut(TypedDict):
    segment_id: int
    state: Shown
    origin: str | None
    destination: str | None
    dep_scheduled: str | None
    dep_estimated: str | None
    dep_actual: str | None
    dep_zone: str
    dep_terminal: str | None
    dep_gate: str | None
    arr_scheduled: str | None
    arr_estimated: str | None
    arr_actual: str | None
    arr_zone: str
    arr_terminal: str | None
    arr_gate: str | None
    arr_baggage: str | None
    dep_check_in: str | None
    delay_minutes: int | None
    fetched_at: str
    seen_by_phone: NotRequired[bool]


class PauseOut(TypedDict):
    until: str
    reason: Reason


class SourceOut(TypedDict):
    name: SourceName
    used: int
    limit: int
    paused: PauseOut | None


class Overview(TypedDict):
    enabled: bool
    month: str
    used: int
    limit: int
    paused: PauseOut | None
    sources: list[SourceOut]
    statuses: list[StatusOut]


def _at(local: str | None, zone: str | None) -> datetime | None:
    if not (local and zone):
        return None
    try:
        return trips.instant(local, zone)
    except (ValueError, KeyError):
        return None


def _later(booked: datetime, said: datetime | None) -> datetime:
    return min(max(booked, said or booked), booked + MOST_LATE)


def expected(flight: Flight, seen: service.Status | None = None) -> tuple[datetime, datetime]:
    if seen is None:
        return flight.departs, flight.arrives
    return (_later(flight.departs, _at(seen.dep_actual or seen.dep_estimated, seen.dep_zone)),
            _later(flight.arrives, _at(seen.arr_actual or seen.arr_estimated, seen.arr_zone)))


def _left(state: str | None, seen: service.Status | None, now: datetime) -> bool:
    if state == service.DEPARTED:
        return True
    left = _at(seen.dep_actual, seen.dep_zone) if seen else None
    return left is not None and left <= now


def checkpoints(flight: Flight, seen: service.Status | None = None) -> list[tuple[datetime, str]]:
    departs, arrives = expected(flight, seen)
    points = [(flight.departs - before, name) for name, before in CHECKS]
    if departs - flight.departs >= timedelta(minutes=service.DELAYED_AFTER_MINUTES):
        points += [(departs - before, name) for name, before in AHEAD_OF_DELAY if departs - before > flight.departs - CHECKS[-1][1]]
    return sorted([*points, (arrives, "arrival")])


def due(flight: Flight, now: datetime, last: datetime | None, state: str | None, reduced: bool = False,
        seen: service.Status | None = None, failed: bool = False) -> bool:
    departs, arrives = expected(flight, seen)
    if state in OVER or now > arrives + LATE:
        return False
    passed = [at for at, name in checkpoints(flight, seen) if at <= now and (name == ONE_HOUR or not reduced)]
    if passed and (last is None or last < passed[-1]):
        return True
    since = arrives if now >= arrives else departs if now >= departs and not _left(state, seen, now) else None
    if reduced or failed or seen is None or since is None:
        return False
    every = OVERDUE_EVERY if now - since < OVERDUE_FAST_FOR else OVERDUE_SLOW_EVERY
    return last is None or now - last >= every


def _limit_of(stored: str | None, default: int) -> int:
    text = (stored or "").strip()
    return int(text) if text.isdigit() and int(text) > 0 else default


def limit(conn: db.Connection) -> int:
    return _limit_of(db.get_setting(conn, sk.AERODATABOX_LIMIT), DEFAULT_LIMIT)


def flightaware_limit(conn: db.Connection) -> int:
    return _limit_of(db.get_setting(conn, sk.FLIGHTAWARE_LIMIT), FLIGHTAWARE_DEFAULT_LIMIT)


def _keys(conn: db.Connection, *settings: str) -> dict[str, str | None]:
    found = {setting: sk.supplied(setting) for setting in settings}
    saved = db.get_settings(conn, [setting for setting, key in found.items() if key is None])
    return found | {setting: (key or "").strip() or None for setting, key in saved.items()}


def flightaware_key(conn: db.Connection) -> str | None:
    return _keys(conn, sk.FLIGHTAWARE_KEY)[sk.FLIGHTAWARE_KEY]


def aerodatabox_key(conn: db.Connection) -> str | None:
    return _keys(conn, sk.AERODATABOX_KEY)[sk.AERODATABOX_KEY]


def aerodatabox_alerts_key(conn: db.Connection) -> str | None:
    return _keys(conn, sk.AERODATABOX_ALERTS_KEY)[sk.AERODATABOX_ALERTS_KEY]


def configured_sources(conn: db.Connection) -> list[SourceName]:
    keys = _keys(conn, sk.AERODATABOX_KEY, sk.FLIGHTAWARE_KEY)
    return [name for name, key in ((AERODATABOX, sk.AERODATABOX_KEY), (FLIGHTAWARE, sk.FLIGHTAWARE_KEY)) if keys[key]]


def configured(conn: db.Connection) -> bool:
    return bool(configured_sources(conn))


def _month(now: datetime) -> str:
    return dates.month_key(now.astimezone().date())


def _calls_of(month: str, stored_month: str | None, stored_calls: str | None) -> int:
    if stored_month != month:
        return 0
    text = stored_calls or ""
    return int(text) if text.isdigit() else 0


def _calls(conn: db.Connection, month: str, source: SourceName = "aerodatabox") -> int:
    when, calls, _ = BUDGETS[source]
    stored = db.get_settings(conn, [when, calls])
    return _calls_of(month, stored[when], stored[calls])


def _pause_of(raw: str | None, now: datetime) -> Pause | None:
    try:
        saved = json.loads(raw or "null")
        until, reason = datetime.fromtimestamp(float(saved["until"]), UTC), saved["reason"]
    except (ValueError, TypeError, KeyError, OverflowError, OSError):
        return None
    return Pause(until, reason) if until > now and reason in ("rate", "key") else None


def usage(conn: db.Connection, now: datetime, source: SourceName = "aerodatabox") -> Usage:
    month = _month(now)
    when, calls, paused = BUDGETS[source]
    limit_key = sk.FLIGHTAWARE_LIMIT if source == FLIGHTAWARE else sk.AERODATABOX_LIMIT
    stored = db.get_settings(conn, [limit_key, when, calls, paused])
    cap = _limit_of(stored[limit_key], FLIGHTAWARE_DEFAULT_LIMIT if source == FLIGHTAWARE else DEFAULT_LIMIT)
    used = _calls_of(month, stored[when], stored[calls])
    if used >= cap:
        first = datetime.combine(dates.key_start(dates.next_month_key(month)), time.min).astimezone()
        return Usage(source, month, used, cap, Pause(first, "limit"))
    return Usage(source, month, used, cap, _pause_of(stored[paused], now))


def spend(conn: db.Connection, now: datetime, units: int = 1, source: SourceName = "aerodatabox") -> None:
    when, calls, _ = BUDGETS[source]
    with _lock:
        month = _month(now)
        db.set_setting(conn, calls, str(_calls(conn, month, source) + units))
        db.set_setting(conn, when, month)
        conn.commit()


def forget_key_pause(conn: db.Connection, source: SourceName = "aerodatabox") -> None:
    paused = BUDGETS[source][2]
    try:
        refused = json.loads(db.get_setting(conn, paused) or "null")["reason"] == "key"
    except (ValueError, TypeError, KeyError):
        refused = False
    if refused:
        db.set_setting(conn, paused, None)


def _pause(conn: db.Connection, now: datetime, reason: Reason, source: SourceName = "aerodatabox") -> None:
    db.set_setting(conn, BUDGETS[source][2], json.dumps({"until": (now + PAUSE).timestamp(), "reason": reason}))
    conn.commit()


def _flight(seg: Segment) -> Flight | None:
    if seg.kind != "flight" or seg.status == "cancelled":
        return None
    details = trips.decode_details(seg.details)
    if trips.untimed(details):
        return None
    raw = details.get("flight_number")
    number = service.normalize(trips.flight_key(raw) or raw)
    if not number:
        return None
    return Flight(number, seg.start_local[:10], seg.origin, trips.instant(seg.start_local, seg.start_zone),
                  trips.instant(seg.end_local, seg.end_zone))


def flight_of(seg: Segment) -> Flight | None:
    return _flight(seg)


def watching(conn: db.Connection, now: datetime) -> list[Flight]:
    today = now.astimezone().date()
    near = conn.orm.scalars(select(Segment).where(
        Segment.kind == "flight", Segment.start_local >= (today - timedelta(days=2)).isoformat(),
        Segment.start_local < (today + timedelta(days=WATCH_DAYS_AHEAD)).isoformat()).order_by(Segment.id)).all()
    found: dict[tuple[str, str], Flight] = {}
    for seg in near:
        if (f := _flight(seg)) and (f.number, f.day) not in found:
            found[f.number, f.day] = f
    return sorted(found.values(), key=lambda f: f.departs)


def _final(conn: db.Connection, number: str, day: str) -> FlightStatus | None:
    return conn.orm.get(FlightStatus, (number, day))


def _known(row: FlightStatus) -> service.Status:
    return service.Status(state=row.state, **{f.name: getattr(row, f.name, None) for f in fields(service.Status) if f.name != "state"})


def _fetched(row: FlightStatus) -> datetime:
    return datetime.fromtimestamp(row.fetched_at, UTC)


def hold(number: str, day: str, found: service.Status, fetched: datetime, until: datetime) -> None:
    with _held_lock:
        for key in [k for k, (_, _, end) in _held.items() if end <= fetched]:
            del _held[key]
        _held[number, day] = (found, fetched, until)


def drop_held(number: str | None = None, day: str | None = None) -> None:
    with _held_lock:
        if number is None or day is None:
            _held.clear()
            _failed.clear()
        else:
            _held.pop((number, day), None)


def _note_failure(flight: Flight, failed: bool) -> None:
    with _held_lock:
        if failed:
            _failed.add((flight.number, flight.day))
        else:
            _failed.discard((flight.number, flight.day))


def _last_failed(flight: Flight) -> bool:
    with _held_lock:
        return (flight.number, flight.day) in _failed


def _fresh(number: str, day: str, now: datetime) -> tuple[service.Status, datetime] | None:
    with _held_lock:
        entry = _held.get((number, day))
    return (entry[0], entry[1]) if entry and entry[1] <= now < entry[2] else None


def _persisted(conn: db.Connection, flight: Flight, now: datetime) -> tuple[service.Status, datetime] | None:
    if now > flight.arrives + LATE:
        return None
    row = conn.orm.get(FlightAlert, (flight.number, flight.day))
    if not (row and row.seen):
        return None
    try:
        saved = json.loads(row.seen)
        at = saved.get(SEEN_AT)
        fetched = datetime.fromtimestamp(float(at), UTC) if at is not None else datetime.fromtimestamp(0, UTC)
        return service.Status(**{f.name: saved.get(f.name) for f in fields(service.Status)}), fetched
    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
        return None


def _answered(conn: db.Connection, number: str, day: str, now: datetime) -> bool:
    if _final(conn, number, day) is not None:
        return True
    held = _fresh(number, day, now)
    return held is not None and now - held[1] < REFRESH_AFTER


def _last_call(conn: db.Connection, flight: Flight, row: FlightStatus | None) -> datetime | None:
    checked = conn.orm.get(FlightCheck, (flight.number, flight.day))
    stamps = [t for t in (checked.checked_at if checked else None, row.fetched_at if row else None) if t]
    return datetime.fromtimestamp(max(stamps), UTC) if stamps else None


def _touch(conn: db.Connection, flight: Flight, now: datetime) -> None:
    db.upsert(conn, FlightCheck, {"flight_number": flight.number, "date": flight.day, "checked_at": now.timestamp()},
              key=["flight_number", "date"])


def _store(conn: db.Connection, flight: Flight, found: service.Status | None, now: datetime) -> None:
    _touch(conn, flight, now)
    if found is not None and found.state in OVER:
        values = {"flight_number": flight.number, "date": flight.day, "fetched_at": now.timestamp(),
                  **{f.name: getattr(found, f.name) for f in fields(service.Status) if f.name != "aircraft"}}
        db.upsert(conn, FlightStatus, values, key=["flight_number", "date"])
        drop_held(flight.number, flight.day)
    elif found is not None and found.state != service.UNKNOWN:
        hold(flight.number, flight.day, found, now, max(now + REFRESH_AFTER, expected(flight, found)[1] + LATE))
    else:
        drop_held(flight.number, flight.day)


def _note_aircraft(conn: db.Connection, flight: Flight, found: service.Status | None) -> None:
    family = seatmaps.family(found.aircraft) if found else None
    if not family:
        return
    for seg in conn.orm.scalars(select(Segment).where(Segment.kind == "flight", Segment.start_local.like(f"{flight.day}%"))).all():
        mine = _flight(seg)
        if mine is None or mine.number != flight.number or (flight.origin and (seg.origin or "").upper() != flight.origin.upper()):
            continue
        details = trips.decode_details(seg.details)
        if details.get("aircraft") or "details" in trips.decode_locked(seg.locked_fields):
            continue
        seg.details = json.dumps({**details, "aircraft": family}, ensure_ascii=False)


def purge(conn: db.Connection, now: datetime) -> None:
    gone = (now.astimezone().date() - timedelta(days=CHECK_KEEP_DAYS)).isoformat()
    conn.execute(delete(FlightAlert).where(FlightAlert.date <= gone, sa_or(FlightAlert.subscription_id.is_(None), FlightAlert.ended_at.is_not(None))))
    with _held_lock:
        _failed.difference_update({key for key in _failed if key[1] <= gone})
    conn.execute(delete(FlightCheck).where(FlightCheck.date <= gone))
    conn.execute(delete(FlightArrival).where(FlightArrival.date <= gone))


def last_seen(conn: db.Connection, flight: Flight, now: datetime) -> service.Status | None:
    row = conn.orm.get(FlightAlert, (flight.number, flight.day))
    if row and row.seen:
        try:
            saved = json.loads(row.seen)
            return service.Status(**{f.name: saved.get(f.name) for f in fields(service.Status)})
        except (ValueError, TypeError, AttributeError):
            return None
    final = _final(conn, flight.number, flight.day)
    if final is not None:
        return _known(final)
    held = _fresh(flight.number, flight.day, now)
    return held[0] if held else None


def _remember(conn: db.Connection, flight: Flight, found: service.Status, fetched: datetime) -> None:
    db.upsert(conn, FlightAlert, {"flight_number": flight.number, "date": flight.day,
                                  "seen": json.dumps({**asdict(found), SEEN_AT: fetched.timestamp()})},
              key=["flight_number", "date"])


def _same_flight(seg: Segment, flight: Flight) -> bool:
    mine = _flight(seg)
    return (mine is not None and mine.number == flight.number and mine.day == flight.day
            and (not flight.origin or (seg.origin or "").upper() == flight.origin.upper()))


def _announce(conn: db.Connection, flight: Flight, before: service.Status | None, found: service.Status, now: datetime,
              sender_for: Callable[[], reminders.Send]) -> int:
    lines = flightnotify.changes(flight.number, before, found)
    if not lines:
        return 0
    sent, send = 0, None
    for owner in sorted(reminders.owners(conn)):
        chosen = reminders.prefs(conn, owner)
        if not (chosen["check_in"] or chosen["day_of"]) or reminders.lapsed(conn, owner, now.timestamp()):
            continue
        seg = next((s for s in visibility.visible_segments(conn, reminders.viewer_for(conn, owner)) if _same_flight(s, flight)), None)
        if seg is None:
            continue
        send = send or sender_for()
        route = " → ".join(p for p in (found.origin or seg.origin, found.destination or seg.destination) if p)
        tell = flightnotify.message(lines, f"flight-{seg.id}", seg.trip_id, route)
        if reminders.notify(conn, owner, tell, send):
            sent += 1
    return sent


def record(conn: db.Connection, flight: Flight, found: service.Status | None, now: datetime,
           sender_for: Callable[[], reminders.Send] | None = None, early: bool = False) -> None:
    with _record_lock:
        before = last_seen(conn, flight, now)
        _store(conn, flight, found, now)
        _note_aircraft(conn, flight, found)
        told = found is not None and found.state != service.UNKNOWN
        if told and found is not None:
            pending = early and found.state in HELD_BACK
            _remember(conn, flight, (before or service.Status(state=service.SCHEDULED)) if pending else found, now)
        conn.commit()
        if told and found is not None and sender_for is not None:
            try:
                _announce(conn, flight, before, found, now, sender_for)
                conn.commit()
            except Exception as e:
                conn.rollback()
                monitoring.report(e, values=False)
        if found is not None and found.state == service.LANDED:
            _tell_landed(conn, flight, found, now)


def _tell_landed(conn: db.Connection, flight: Flight, found: service.Status, now: datetime) -> None:
    from . import loungealerts
    try:
        loungealerts.landed(conn, flight, found, now)
        conn.commit()
    except Exception as e:
        conn.rollback()
        monitoring.report(e, values=False)


def _plan(conn: db.Connection, flight: Flight, now: datetime, usages: dict[SourceName, Usage] | None = None) -> list[SourceName]:
    configured = usages.keys() if usages is not None else configured_sources(conn)
    wanted: list[SourceName] = []
    if FLIGHTAWARE in configured and aeroapi.answerable(flight.departs, now):
        wanted.append("flightaware")
    if AERODATABOX in configured:
        wanted.append("aerodatabox")
    return [name for name in wanted if not (usages[name] if usages is not None else usage(conn, now, name)).paused]


def _ask(conn: db.Connection, source: SourceName, flight: Flight, now: datetime) -> service.Status | None:
    if source == FLIGHTAWARE:
        return aeroapi.fetch(flightaware_key(conn), flight.number, flight.day, flight.departs, now, flight.origin)
    return service.fetch(aerodatabox_key(conn), flight.number, flight.day, flight.origin)


def _check(conn: db.Connection, flight: Flight, now: datetime,
           sender_for: Callable[[], reminders.Send] | None = None, sources: list[SourceName] | None = None) -> None:
    sources = _plan(conn, flight, now) if sources is None else sources
    if not sources:
        return
    early = now < flight.departs - FIRST_ANNOUNCED
    if early:
        sender_for = None
    found: service.Status | None = None
    failure: service.FlightStatusError | None = None
    for source in sources:
        spend(conn, now, 1, source)
        try:
            found, failure = _ask(conn, source, flight, now), None
        except service.FlightStatusError as e:
            found, failure = None, e
            if isinstance(e, service.RateLimited):
                _pause(conn, now, "rate", source)
            elif isinstance(e, service.Refused):
                _pause(conn, now, "key", source)
        if found is not None:
            break
    if failure is not None:
        _note_failure(flight, True)
        _touch(conn, flight, now)
        conn.commit()
        raise failure
    _note_failure(flight, False)
    record(conn, flight, found, now, sender_for, early)


def retry_landed(conn: db.Connection, now: datetime) -> None:
    since = (now - LANDED_RETRY_FOR).timestamp()
    rows = conn.orm.scalars(select(FlightStatus).where(FlightStatus.state == service.LANDED, FlightStatus.fetched_at >= since)).all()
    for row in rows:
        _tell_landed(conn, Flight(number=row.flight_number, day=row.date, origin=row.origin, departs=now, arrives=now), _known(row), now)


def announce_pending(conn: db.Connection, flight: Flight, now: datetime,
                     sender_for: Callable[[], reminders.Send]) -> None:
    row = _final(conn, flight.number, flight.day)
    if row is None or row.state not in HELD_BACK or not flight.departs - FIRST_ANNOUNCED <= now < flight.arrives:
        return
    before = last_seen(conn, flight, now)
    if before is not None and before.state == row.state:
        return
    found = _known(row)
    with _record_lock:
        try:
            _announce(conn, flight, before, found, now, sender_for)
            _remember(conn, flight, found, _fetched(row))
            conn.commit()
        except Exception as e:
            conn.rollback()
            monitoring.report(e, values=False)


def run_due(conn: db.Connection, now: datetime, sender_for: Callable[[], reminders.Send] | None = None) -> int:
    keys = configured_sources(conn)
    if not keys:
        return 0
    purge(conn, now)
    made = 0
    flights = watching(conn, now)
    if sender_for is not None:
        for flight in flights:
            announce_pending(conn, flight, now, sender_for)
    for flight in flights:
        usages = {name: usage(conn, now, name) for name in keys}
        if all(u.paused for u in usages.values()):
            break
        row = _final(conn, flight.number, flight.day)
        seen = None if row else _fresh(flight.number, flight.day, now)
        state = row.state if row else seen[0].state if seen else None
        last, failed = _last_call(conn, flight, row), _last_failed(flight)
        sources = [name for name in _plan(conn, flight, now, usages)
                   if due(flight, now, last, state, usages[name].reduced, seen[0] if seen else None, failed)]
        if not sources:
            continue
        try:
            _check(conn, flight, now, sender_for, sources)
            made += 1
        except service.FlightStatusError as e:
            made += 1
            monitoring.log(f"Flight status: {e}", "warning")
    return made


def _delay(found: service.Status) -> int | None:
    expected = found.dep_actual or found.dep_estimated
    if not (expected and found.dep_scheduled):
        return None
    late = service.minutes_later(expected, found.dep_scheduled)
    return late if late > 0 else None


def _out(seg: Segment, found: service.Status, fetched: datetime, seen_by_phone: bool = False) -> StatusOut:
    out: StatusOut = {"segment_id": seg.id, "state": cast(Shown, found.state), "origin": found.origin, "destination": found.destination,
            "dep_scheduled": found.dep_scheduled, "dep_estimated": found.dep_estimated, "dep_actual": found.dep_actual,
            "dep_zone": found.dep_zone or seg.start_zone, "dep_terminal": found.dep_terminal, "dep_gate": found.dep_gate,
            "arr_scheduled": found.arr_scheduled, "arr_estimated": found.arr_estimated, "arr_actual": found.arr_actual,
            "arr_zone": found.arr_zone or seg.end_zone, "arr_terminal": found.arr_terminal, "arr_gate": found.arr_gate,
            "arr_baggage": found.arr_baggage, "dep_check_in": found.dep_check_in,
            "delay_minutes": _delay(found), "fetched_at": fetched.isoformat(timespec="seconds")}
    if seen_by_phone:
        out["seen_by_phone"] = True
    return out


def _landed_by_phone(seg: Segment, earlier: service.Status | None) -> service.Status:
    if earlier is not None:
        return replace(earlier, state=service.LANDED, arr_estimated=None, arr_actual=None)
    return service.Status(state=service.LANDED, origin=seg.origin, destination=seg.destination, dep_scheduled=seg.start_local,
                          dep_zone=seg.start_zone, arr_scheduled=seg.end_local, arr_zone=seg.end_zone)


def _statuses(conn: db.Connection, segs: Sequence[Segment], now: datetime) -> list[StatusOut]:
    flights = {s.id: f for s in segs if (f := _flight(s))}
    if not flights:
        return []
    days = {f.day for f in flights.values()}
    finals = {(r.flight_number, r.date): r for r in conn.orm.scalars(select(FlightStatus).where(FlightStatus.date.in_(days))).all()}
    phones = {r.segment_id: r for r in conn.orm.scalars(select(FlightArrival).where(FlightArrival.date.in_(days))).all()}
    found: list[StatusOut] = []
    for seg in segs:
        f = flights.get(seg.id)
        if f is None:
            continue
        row = finals.get((f.number, f.day))
        answer = (_known(row), _fetched(row)) if row else _fresh(f.number, f.day, now) or _persisted(conn, f, now)
        if answer and not (answer[0].state != service.UNKNOWN and (not (answer[0].origin and f.origin) or (answer[0].origin or "").upper() == f.origin.upper())):
            answer = None
        phone = phones.get(seg.id)
        if phone is not None and (phone.flight_number, phone.date) != (f.number, f.day):
            phone = None
        if phone is not None and not (answer and answer[0].state in OVER):
            found.append(_out(seg, _landed_by_phone(seg, answer[0] if answer else None), datetime.fromtimestamp(phone.seen_at, UTC), True))
        elif answer:
            found.append(_out(seg, *answer))
    return found


class FlightAwareSettings(TypedDict):
    has_key: bool
    key_from_environment: bool
    limit: int
    used: int
    month: str
    paused: PauseOut | None


class AeroDataBoxSettings(TypedDict):
    has_key: bool
    key_from_environment: bool
    has_alerts_key: bool
    alerts_key_from_environment: bool
    limit: int
    used: int
    month: str
    paused: PauseOut | None


def flightaware_settings(conn: db.Connection, now: datetime) -> FlightAwareSettings:
    spent = usage(conn, now, FLIGHTAWARE)
    return {"has_key": flightaware_key(conn) is not None, "key_from_environment": sk.supplied(sk.FLIGHTAWARE_KEY) is not None,
            "limit": spent.limit, "used": spent.used, "month": spent.month, "paused": _pause_out(spent.paused)}


def aerodatabox_settings(conn: db.Connection, now: datetime) -> AeroDataBoxSettings:
    spent = usage(conn, now, AERODATABOX)
    return {"has_key": aerodatabox_key(conn) is not None, "key_from_environment": sk.supplied(sk.AERODATABOX_KEY) is not None,
            "has_alerts_key": aerodatabox_alerts_key(conn) is not None,
            "alerts_key_from_environment": sk.supplied(sk.AERODATABOX_ALERTS_KEY) is not None,
            "limit": spent.limit, "used": spent.used, "month": spent.month, "paused": _pause_out(spent.paused)}


def save_flightaware(conn: db.Connection, key: str | None, cap: int | None) -> None:
    if key is not None:
        db.set_setting(conn, sk.FLIGHTAWARE_KEY, key or None)
        forget_key_pause(conn, FLIGHTAWARE)
    if cap is not None:
        db.set_setting(conn, sk.FLIGHTAWARE_LIMIT, str(cap))


def save_aerodatabox(conn: db.Connection, key: str | None, alerts_key: str | None, cap: int | None) -> None:
    if key is not None:
        db.set_setting(conn, sk.AERODATABOX_KEY, key or None)
        forget_key_pause(conn, AERODATABOX)
    if alerts_key is not None:
        db.set_setting(conn, sk.AERODATABOX_ALERTS_KEY, alerts_key or None)
    if cap is not None:
        db.set_setting(conn, sk.AERODATABOX_LIMIT, str(cap))


def adopt_environment(conn: db.Connection) -> None:
    if db.get_setting(conn, sk.FLIGHT_STATUS_ENV_ADOPTED):
        return
    env = {name: (os.environ.get(name) or "").strip() for name in ("RAPIDAPI_KEY", "AERODATABOX_API_MARKET_KEY", "WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT")}
    if env["RAPIDAPI_KEY"] and aerodatabox_key(conn) is None:
        db.set_setting(conn, sk.AERODATABOX_KEY, env["RAPIDAPI_KEY"])
    if env["AERODATABOX_API_MARKET_KEY"] and aerodatabox_alerts_key(conn) is None:
        db.set_setting(conn, sk.AERODATABOX_ALERTS_KEY, env["AERODATABOX_API_MARKET_KEY"])
    if env["WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT"].isdigit() and int(env["WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT"]) > 0 \
            and db.get_setting(conn, sk.AERODATABOX_LIMIT) is None:
        db.set_setting(conn, sk.AERODATABOX_LIMIT, env["WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT"])
    db.set_setting(conn, sk.FLIGHT_STATUS_ENV_ADOPTED, "1")
    conn.commit()


def _pause_out(pause: Pause | None) -> PauseOut | None:
    return {"until": pause.until.isoformat(timespec="seconds"), "reason": pause.reason} if pause else None


def _overview(conn: db.Connection, now: datetime, statuses: list[StatusOut]) -> Overview:
    names = configured_sources(conn)
    spent = [usage(conn, now, name) for name in names]
    first = spent[0] if spent else usage(conn, now)
    stopped = bool(spent) and all(u.paused for u in spent)
    return {"enabled": bool(names), "month": first.month, "used": first.used, "limit": first.limit,
            "paused": _pause_out(first.paused) if stopped else None,
            "sources": [{"name": u.source, "used": u.used, "limit": u.limit, "paused": _pause_out(u.paused)} for u in spent],
            "statuses": statuses if names else []}


def departure_place(conn: db.Connection, seg: Segment, now: datetime) -> tuple[str | None, str | None]:
    if not configured(conn):
        return None, None
    found = _statuses(conn, [seg], now)
    return (found[0]["dep_terminal"], found[0]["dep_gate"]) if found else (None, None)


def boarding_or_departed(conn: db.Connection, seg: Segment, now: datetime) -> bool:
    booked = None if trips.untimed(trips.decode_details(seg.details)) else _at(seg.start_local, seg.start_zone)
    found = _statuses(conn, [seg], now) if configured(conn) else []
    seen = found[0] if found else None
    if seen is not None and seen["state"] in HELD_BACK:
        return False
    fetched = datetime.fromisoformat(seen["fetched_at"]) if seen else None
    if seen is None or fetched is None or (seen["state"] not in OVER and now - fetched > STATUS_STALE_AFTER):
        return booked is not None and booked <= now
    if seen["state"] in (service.DEPARTED, service.LANDED):
        return True
    leaves = _at(seen["dep_actual"] or seen["dep_estimated"] or seen["dep_scheduled"], seen["dep_zone"]) or booked
    if leaves is None:
        return False
    return now >= leaves - (BOARDING_BEFORE if seen["dep_gate"] else timedelta(0))


def overview(conn: db.Connection, viewer: Viewer, now: datetime) -> Overview:
    return _overview(conn, now, _statuses(conn, visibility.visible_segments(conn, viewer), now))


def refresh(conn: db.Connection, viewer: Viewer, segment_id: int, now: datetime,
            sender_for: Callable[[], reminders.Send] | None = None) -> Overview | None:
    seg = visibility.visible_segment(conn, viewer, segment_id)
    if seg is None:
        return None
    flight = _flight(seg)
    if flight is None:
        raise NotAFlight("Live status is for flights that have a flight number.")
    if not configured(conn):
        raise service.NotConfigured("Flight status isn’t set up: save a FlightAware or AeroDataBox key in Settings.")
    if not _answered(conn, flight.number, flight.day, now):
        _check(conn, flight, now, sender_for)
    return _overview(conn, now, _statuses(conn, [seg], now))


def phone_window(flight: Flight, seen: service.Status | None) -> tuple[datetime, datetime]:
    leaves = expected(flight, seen)[0]
    return leaves + (flight.arrives - flight.departs) * PHONE_ARRIVAL_AFTER, flight.arrives + LATE


def arrived(conn: db.Connection, viewer: Viewer, segment_id: int, now: datetime,
            sender_for: Callable[[], reminders.Send] | None = None) -> bool:
    seg = visibility.visible_segment(conn, viewer, segment_id)
    if seg is None:
        return False
    if viewer.person_id is None or conn.orm.scalars(select(SegmentTraveler.id).where(
            SegmentTraveler.segment_id == seg.id, SegmentTraveler.person_id == viewer.person_id)).first() is None:
        raise ArrivalRefused("Only someone travelling on the flight can mark it as arrived.")
    flight = _flight(seg)
    if flight is None:
        raise ArrivalRefused("Only a flight that has a number and a time, and isn’t cancelled, can be marked as arrived.")
    if not configured(conn):
        raise ArrivalRefused("Live flight status isn’t set up, so there is no flight state to change.")
    final = _final(conn, flight.number, flight.day)
    if final is not None and final.origin and flight.origin and final.origin.upper() != flight.origin.upper():
        final = None
    if final is not None and final.state in HELD_BACK:
        raise ArrivalRefused("The flight was cancelled or diverted.")
    opens, closes = phone_window(flight, last_seen(conn, flight, now))
    if not opens <= now <= closes:
        raise ArrivalRefused("That flight can’t have arrived yet." if now < opens else "That flight’s arrival window has closed.")
    earlier = conn.orm.get(FlightArrival, seg.id)
    if earlier is not None and (earlier.flight_number, earlier.date) != (flight.number, flight.day):
        conn.execute(delete(FlightArrival).where(FlightArrival.segment_id == seg.id))
        earlier = None
    if final is not None or earlier is not None:
        return True
    db.insert_ignore(conn, FlightArrival, {"segment_id": seg.id, "flight_number": flight.number, "date": flight.day, "seen_at": now.timestamp()},
                     key=["segment_id"])
    conn.commit()
    sources = [name for name in _plan(conn, flight, now) if not usage(conn, now, name).reduced]
    if sources:
        try:
            _check(conn, flight, now, sender_for, sources)
        except service.FlightStatusError as e:
            monitoring.log(f"Flight status: {e}", "warning")
    return True
