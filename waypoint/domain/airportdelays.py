from __future__ import annotations

import threading
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TypedDict

from sqlalchemy import select

from .. import monitoring
from ..providers import faa
from ..providers import flightstatus as service
from ..storage import db
from ..storage.models import Segment
from . import airports, flightstatus, visibility
from .visibility import Viewer

ASK_EVERY = timedelta(minutes=10)
KEEP = timedelta(minutes=30)
BEFORE = timedelta(hours=6)
NEAR = timedelta(days=3)
UNITED_STATES = frozenset({"US", "PR", "VI", "GU", "AS", "MP", "UM"})
LEAVING: tuple[faa.Kind, ...] = ("ground_stop", "ground_delay", "departures")
LANDING: tuple[faa.Kind, ...] = ("ground_stop", "ground_delay", "arrivals")


class AirportDelay(TypedDict):
    airport: str
    kind: faa.Kind
    reason: str | None
    until: str | None
    average: int | None
    shortest: int | None
    longest: int | None
    trend: faa.Trend | None


class FlightDelays(TypedDict):
    segment_id: int
    as_of: str
    delays: list[AirportDelay]


class AirportDelayList(TypedDict):
    flights: list[FlightDelays]


@dataclass(frozen=True)
class _Answer:
    delays: tuple[faa.Delay, ...]
    as_of: datetime


_lock = threading.Lock()
_asked: datetime | None = None
_answer: _Answer | None = None


def forget() -> None:
    global _asked, _answer
    with _lock:
        _asked = _answer = None


def _within(at: datetime, now: datetime, span: timedelta) -> bool:
    return timedelta(0) <= now - at < span


def _current(now: datetime) -> _Answer | None:
    global _answer
    with _lock:
        if _answer is not None and not _within(_answer.as_of, now, KEEP):
            _answer = None
        return _answer


def _may_ask(now: datetime) -> bool:
    return _asked is None or not _within(_asked, now, ASK_EVERY)


def _claim(now: datetime) -> bool:
    global _asked
    with _lock:
        if not _may_ask(now):
            return False
        _asked = now
        return True


def _keep(report: faa.Report, now: datetime) -> None:
    global _answer
    with _lock:
        _answer = _Answer(report.delays, min(report.updated or now, now))


def _live(conn: db.Connection) -> bool:
    return any(key not in (None, service.DEMO_KEY) for key in (flightstatus.flightaware_key(conn), flightstatus.aerodatabox_key(conn)))


def _days(now: datetime) -> tuple[str, str]:
    today: date = now.astimezone().date()
    return (today - NEAR).isoformat(), (today + NEAR).isoformat()


def _in_window(conn: db.Connection, segs: Sequence[Segment], now: datetime) -> Iterator[Segment]:
    states = {status["segment_id"]: status["state"] for status in flightstatus._statuses(conn, segs, now)}
    for seg in segs:
        flight, state = flightstatus.flight_of(seg), states.get(seg.id)
        if flight is None or state in flightstatus.OVER:
            continue
        departs, arrives = flightstatus.expected(flight, flightstatus.last_seen(conn, flight, now) if state else None)
        if departs - BEFORE <= now <= arrives + flightstatus.LATE:
            yield seg


def _us_airport(conn: db.Connection, code: str | None) -> str | None:
    found = airports.lookup(conn, code) if code else None
    return found["code"] if found and found["country"] in UNITED_STATES else None


def _watching(conn: db.Connection, now: datetime) -> bool:
    first, last = _days(now)
    near = conn.orm.scalars(select(Segment).where(Segment.kind == "flight", Segment.start_local >= first, Segment.start_local < last)
                            .order_by(Segment.id)).all()
    return any(_us_airport(conn, code) for seg in _in_window(conn, near, now) for code in (seg.origin, seg.destination))


def run(conn: db.Connection, now: datetime) -> bool:
    _current(now)
    if not _may_ask(now) or not _live(conn) or not _watching(conn, now) or not _claim(now):
        return False
    try:
        report = faa.fetch()
    except faa.Unavailable as e:
        monitoring.log(f"Airport delays: the FAA's list couldn't be read ({e}); Waypoint tries again in 10 minutes.", "warning")
        return True
    _keep(report, now)
    return True


def _out(delay: faa.Delay) -> AirportDelay:
    return {"airport": delay.airport, "kind": delay.kind, "reason": delay.reason, "until": delay.until, "average": delay.average,
            "shortest": delay.shortest, "longest": delay.longest, "trend": delay.trend}


def _at(conn: db.Connection, answer: _Answer, code: str | None, kinds: tuple[faa.Kind, ...]) -> list[faa.Delay]:
    airport = _us_airport(conn, code)
    return [delay for kind in kinds for delay in answer.delays if airport and (delay.airport, delay.kind) == (airport, kind)]


def overview(conn: db.Connection, viewer: Viewer, now: datetime) -> AirportDelayList:
    answer = _current(now)
    if answer is None or not flightstatus.configured(conn):
        return {"flights": []}
    first, last = _days(now)
    near = [seg for seg in visibility.visible_segments(conn, viewer) if seg.kind == "flight" and first <= seg.start_local < last]
    flights: list[FlightDelays] = []
    for seg in _in_window(conn, near, now):
        found = dict.fromkeys([*_at(conn, answer, seg.origin, LEAVING), *_at(conn, answer, seg.destination, LANDING)])
        if found:
            flights.append({"segment_id": seg.id, "as_of": answer.as_of.isoformat(timespec="seconds"), "delays": [_out(delay) for delay in found]})
    return {"flights": flights}
