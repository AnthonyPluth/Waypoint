from __future__ import annotations

import hmac
import json
import secrets
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import monitoring, oidc
from ..providers import flightstatus as service
from ..storage import db
from ..storage import settings_keys as sk
from ..storage.models import FlightAlert, Segment, SegmentTraveler
from . import flightstatus, reminders, trippeople, trips

HOOK_PREFIX = "/hooks/flight-status/"
AFTER_GATE = timedelta(minutes=30)
SAFETY_CAP = timedelta(hours=3)
LOW_CREDITS = 5
REFILL_CREDITS = 10
BALANCE_FRESH = timedelta(hours=1)
WINDOW_DAYS = 2
NEVER = datetime.min.replace(tzinfo=UTC)
RAPIDAPI = "rapidapi"
MARKET = "api.market"
REST = timedelta(hours=1)
PACE = 1.1

_warned: set[str] = set()
_troubles: set[str] = set()
_rest: list[datetime] = []


@dataclass(frozen=True)
class Watched:
    flight: flightstatus.Flight
    zone: str


def token(conn: db.Connection) -> str:
    stored = db.get_setting(conn, sk.FLIGHT_ALERT_TOKEN)
    if stored:
        return stored
    made = secrets.token_urlsafe(32)
    db.set_setting(conn, sk.FLIGHT_ALERT_TOKEN, made)
    conn.commit()
    return made


def token_ok(conn: db.Connection, given: str) -> bool:
    stored = db.get_setting(conn, sk.FLIGHT_ALERT_TOKEN) or ""
    return bool(stored) and hmac.compare_digest(given.encode(), stored.encode())


def reachable_base() -> str | None:
    public: str = oidc.config()["public_url"]
    parts = urllib.parse.urlsplit(public)
    if parts.scheme != "https" or not parts.hostname or oidc.local_host(parts.hostname):
        return None
    return public


def hook_url(conn: db.Connection) -> str | None:
    base = reachable_base()
    return f"{base}{HOOK_PREFIX}{token(conn)}" if base else None


def _say_once(why: str, level: str = "warning") -> None:
    if why not in _warned:
        _warned.add(why)
        monitoring.log(why, level)


def _trouble(e: service.FlightStatusError, now: datetime) -> None:
    if isinstance(e, service.Refused):
        _rest[:] = [now + REST]
    if str(e) not in _troubles:
        _troubles.add(str(e))
        monitoring.log(f"Flight alerts: {e}", "warning")


def _resting(now: datetime) -> bool:
    return any(timedelta(0) < until - now <= REST for until in _rest)


def fresh_start() -> None:
    _troubles.clear()
    _rest.clear()


def _paced[T](ask: Callable[[], T]) -> T:
    try:
        return ask()
    except service.RateLimited:
        time.sleep(PACE)
        return ask()


def _moment(local: str | None, zone: str | None) -> datetime | None:
    if not (local and zone):
        return None
    try:
        return trips.instant(local, zone)
    except (ValueError, KeyError):
        return None


def ends_at(flight: flightstatus.Flight, seen: service.Status | None) -> datetime:
    cap = flightstatus.expected(flight, seen)[1] + AFTER_GATE + SAFETY_CAP
    if seen is None:
        return cap
    if seen.state in (service.CANCELLED, service.DIVERTED):
        return NEVER
    if seen.state == service.LANDED:
        arrived = _moment(seen.arr_estimated, seen.arr_zone) or _moment(seen.arr_actual, seen.arr_zone)
        if arrived:
            return arrived + AFTER_GATE
    return cap


def _has_people(conn: db.Connection, seg: Segment) -> bool:
    if trippeople.of(conn, [seg.trip_id])[seg.trip_id]:
        return True
    return conn.execute(select(SegmentTraveler.id).where(SegmentTraveler.segment_id == seg.id)).fetchone() is not None


def _candidates(conn: db.Connection, now: datetime) -> dict[tuple[str, str], Watched]:
    today = now.astimezone().date()
    near = conn.orm.scalars(select(Segment).where(
        Segment.kind == "flight", Segment.start_local >= (today - timedelta(days=WINDOW_DAYS)).isoformat(),
        Segment.start_local < (today + timedelta(days=WINDOW_DAYS + 1)).isoformat()).order_by(Segment.id)).all()
    found: dict[tuple[str, str], Watched] = {}
    for seg in near:
        flight = flightstatus.flight_of(seg)
        if flight and (flight.number, flight.day) not in found and _has_people(conn, seg):
            found[flight.number, flight.day] = Watched(flight, seg.start_zone)
    return found


def _departure_day_began(watched: Watched, now: datetime) -> bool:
    try:
        return now.astimezone(ZoneInfo(watched.zone)).date().isoformat() >= watched.flight.day
    except (KeyError, ValueError):
        return False


def _balance(conn: db.Connection, now: datetime, left: int) -> None:
    db.set_setting(conn, sk.FLIGHT_ALERT_CREDITS, json.dumps({"left": left, "at": now.timestamp()}))


def _known_balance(conn: db.Connection, now: datetime) -> int | None:
    try:
        saved = json.loads(db.get_setting(conn, sk.FLIGHT_ALERT_CREDITS) or "null")
        age = now - datetime.fromtimestamp(float(saved["at"]), UTC)
        left = int(saved["left"])
    except (ValueError, TypeError, KeyError, OverflowError, OSError):
        return None
    return left if age < BALANCE_FRESH else None


def ensure_credits(conn: db.Connection, now: datetime, key: str | None) -> bool:
    db.lock_setting(conn, sk.AERODATABOX_KEY)
    if flightstatus.aerodatabox_key(conn) != key:
        conn.rollback()
        return False
    left = _known_balance(conn, now)
    if left is None:
        left = _paced(partial(service.credits_left, key))
        _balance(conn, now, left)
    if left < LOW_CREDITS:
        spent = flightstatus.usage(conn, now)
        room = spent.limit - spent.used
        if spent.reduced or room < 1:
            conn.commit()
            return left > 0
        bought = min(REFILL_CREDITS, room)
        left = _paced(partial(service.refill, key, bought))
        flightstatus.spend(conn, now, bought)
        _balance(conn, now, left)
    conn.commit()
    return left >= LOW_CREDITS or left > 0


def _active(conn: db.Connection, through: str = RAPIDAPI) -> list[FlightAlert]:
    return [r for r in conn.orm.scalars(select(FlightAlert).where(
        FlightAlert.subscription_id.is_not(None), FlightAlert.made_through == through)).all() if r.ended_at is None]


@dataclass
class _Canceller:
    ask: Callable[[str, str], bool]
    keys: list[str]
    now: datetime
    gave_up: bool = field(default=False)

    def cancel(self, subscription: str) -> bool:
        failed = self.gave_up or not self.keys
        for key in list(self.keys):
            try:
                if _paced(partial(self.ask, key, subscription)):
                    return True
            except service.FlightStatusError as e:
                _trouble(e, self.now)
                failed = True
                if isinstance(e, (service.Refused, service.Unreachable)):
                    self.keys.remove(key)
                    self.gave_up = True
        return not failed


def _end(conn: db.Connection, row: FlightAlert, now: datetime, canceller: _Canceller, commit: bool = True) -> bool:
    shared = any(o.subscription_id == row.subscription_id and (o.flight_number, o.date) != (row.flight_number, row.date) for o in _active(conn))
    if row.subscription_id and not shared and not canceller.cancel(row.subscription_id):
        return False
    row.ended_at = now.timestamp()
    if commit:
        conn.commit()
    return True


def retire(conn: db.Connection, now: datetime, old_key: str | None, new_key: str | None = None) -> None:
    live = _active(conn)
    canceller = _Canceller(service.unsubscribe, [key for key in (old_key, new_key) if key], now)
    for row in live:
        _end(conn, row, now, canceller, commit=False)
    conn.orm.flush()
    stranded = _active(conn)
    for row in stranded:
        row.ended_at = now.timestamp()
    if live and old_key is None:
        monitoring.log(f"Flight alerts: {len(live)} subscription(s) were made with a key Waypoint no longer has; they were ended and their secret address was replaced so Waypoint ignores them.", "warning")
        db.set_setting(conn, sk.FLIGHT_ALERT_TOKEN, None)
    elif stranded:
        monitoring.log(f"Flight alerts: {len(stranded)} subscription(s) couldn’t be cancelled with the old key; their secret address was replaced so Waypoint ignores them.", "warning")
        db.set_setting(conn, sk.FLIGHT_ALERT_TOKEN, None)
    db.set_setting(conn, sk.FLIGHT_ALERT_CREDITS, None)
    fresh_start()


def leave_market(conn: db.Connection, now: datetime, market_key: str | None) -> None:
    live = _active(conn, MARKET)
    canceller = _Canceller(service.cancel_at_market, [market_key] if market_key else [], now)
    left = [ident for ident in dict.fromkeys(row.subscription_id for row in live) if ident and not canceller.cancel(ident)]
    for row in live:
        row.ended_at = now.timestamp()
    retire(conn, now, flightstatus.aerodatabox_key(conn))
    db.set_setting(conn, sk.FLIGHT_ALERT_TOKEN, None)
    monitoring.log("Flight alerts: they use the AeroDataBox key now, so the API.Market key saved earlier was deleted"
                   + (f"; {len(live)} subscription(s) made with it were ended" if live else "") + ".")
    if left:
        monitoring.log(f"Flight alerts: {len(left)} subscription(s) couldn’t be cancelled at API.Market. Waypoint ignores them, but they can use up credits there: delete them in that account.", "warning")


def _shared_subscription(conn: db.Connection, number: str) -> str | None:
    return next((r.subscription_id for r in _active(conn) if r.flight_number == number and r.subscription_id), None)


def run(conn: db.Connection, now: datetime) -> int:
    api_key = flightstatus.aerodatabox_key(conn)
    if api_key is None or api_key == service.DEMO_KEY:
        return 0
    base = reachable_base()
    if base is None:
        _say_once("Flight alerts need WAYPOINT_PUBLIC_URL set to an https:// address reachable from the internet; until then Waypoint only checks flight status on a schedule.", "info")
    if _resting(now):
        return 0
    watched = _candidates(conn, now)
    changed = 0
    canceller = _Canceller(service.unsubscribe, [api_key], now)
    for row in _active(conn):
        mine = watched.get((row.flight_number, row.date))
        seen = flightstatus.last_seen(conn, mine.flight, now) if mine else None
        if (mine is None or now >= ends_at(mine.flight, seen)) and _end(conn, row, now, canceller):
            changed += 1
    if base is None:
        return changed
    started = {(r.flight_number, r.date) for r in _active(conn)}
    try:
        for key, mine in watched.items():
            if key in started or not _departure_day_began(mine, now) or now >= ends_at(mine.flight, flightstatus.last_seen(conn, mine.flight, now)):
                continue
            if not ensure_credits(conn, now, api_key):
                if flightstatus.aerodatabox_key(conn) != api_key:
                    break
                _say_once("Flight alerts are out of credits and this month's flight status budget leaves no room to buy more; the scheduled checks carry on.")
                break
            hook = f"{base}{HOOK_PREFIX}{token(conn)}"
            db.lock_setting(conn, sk.AERODATABOX_KEY)
            if flightstatus.aerodatabox_key(conn) != api_key:
                conn.rollback()
                break
            number = mine.flight.number
            ident = _shared_subscription(conn, number) or _paced(partial(service.subscribe, api_key, number, hook))
            db.upsert(conn, FlightAlert, {"flight_number": key[0], "date": key[1], "subscription_id": ident, "subscribed_at": now.timestamp(),
                                          "ended_at": None, "made_through": RAPIDAPI}, key=["flight_number", "date"])
            conn.commit()
            _troubles.clear()
            changed += 1
        if _active(conn):
            ensure_credits(conn, now, api_key)
    except service.FlightStatusError as e:
        conn.commit()
        _trouble(e, now)
    return changed


def ingest(conn: db.Connection, body: Any, now: datetime, sender_for: Callable[[], reminders.Send]) -> int:
    if flightstatus.aerodatabox_key(conn) is None:
        return 0
    found = service.parse_delivery(body)
    if not found:
        return 0
    flights = flightstatus.watching(conn, now)
    taken = 0
    for item in found:
        for flight in flights:
            if flight.number == item.number and flight.day == item.day and (not flight.origin or flight.origin.upper() == (item.status.origin or "").upper()):
                flightstatus.record(conn, flight, item.status, now, sender_for)
                taken += 1
                break
    left = next((i.balance for i in found if i.balance is not None), None)
    if left is not None:
        _balance(conn, now, left)
        conn.commit()
    return taken
