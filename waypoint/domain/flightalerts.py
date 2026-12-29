from __future__ import annotations

import hmac
import json
import secrets
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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

_warned: set[str] = set()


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


def _warn_once(why: str) -> None:
    if why not in _warned:
        _warned.add(why)
        monitoring.log(why, "warning")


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
    db.lock_setting(conn, sk.AERODATABOX_ALERTS_KEY)
    if flightstatus.aerodatabox_alerts_key(conn) != key:
        conn.rollback()
        return False
    left = _known_balance(conn, now)
    if left is None:
        left = service.credits_left(key)
        _balance(conn, now, left)
    if left < LOW_CREDITS:
        spent = flightstatus.usage(conn, now)
        room = spent.limit - spent.used
        if spent.reduced or room < 1:
            conn.commit()
            return left > 0
        bought = min(REFILL_CREDITS, room)
        left = service.refill(key, bought)
        flightstatus.spend(conn, now, bought)
        _balance(conn, now, left)
    conn.commit()
    return left >= LOW_CREDITS or left > 0


def _active(conn: db.Connection) -> list[FlightAlert]:
    return [r for r in conn.orm.scalars(select(FlightAlert).where(FlightAlert.subscription_id.is_not(None))).all() if r.ended_at is None]


def _cancel(keys: tuple[str, ...], subscription: str) -> bool:
    failed = False
    for key in keys:
        try:
            if service.unsubscribe(key, subscription):
                return True
        except service.FlightStatusError as e:
            monitoring.log(f"Flight alerts: {e}", "warning")
            failed = True
    return not failed


def _end(conn: db.Connection, row: FlightAlert, now: datetime, *keys: str, commit: bool = True) -> bool:
    shared = any(o.subscription_id == row.subscription_id and (o.flight_number, o.date) != (row.flight_number, row.date) for o in _active(conn))
    if row.subscription_id and not shared and not _cancel(keys, row.subscription_id):
        return False
    row.ended_at = now.timestamp()
    if commit:
        conn.commit()
    return True


def retire(conn: db.Connection, now: datetime, old_key: str | None, new_key: str | None = None) -> None:
    live, keys = _active(conn), [key for key in (old_key, new_key) if key]
    for row in live if keys else []:
        _end(conn, row, now, *keys, commit=False)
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


def _shared_subscription(conn: db.Connection, number: str) -> str | None:
    return next((r.subscription_id for r in _active(conn) if r.flight_number == number and r.subscription_id), None)


def run(conn: db.Connection, now: datetime) -> int:
    alerts_key = flightstatus.aerodatabox_alerts_key(conn)
    if alerts_key is None:
        return 0
    base = reachable_base()
    if base is None:
        _warn_once("Flight alerts need WAYPOINT_PUBLIC_URL set to an https:// address reachable from the internet; until then Waypoint only checks flight status on a schedule.")
    watched = _candidates(conn, now)
    changed = 0
    for row in _active(conn):
        mine = watched.get((row.flight_number, row.date))
        seen = flightstatus.last_seen(conn, mine.flight, now) if mine else None
        if (mine is None or now >= ends_at(mine.flight, seen)) and _end(conn, row, now, alerts_key):
            changed += 1
    if base is None:
        return changed
    started = {(r.flight_number, r.date) for r in _active(conn)}
    try:
        for key, mine in watched.items():
            if key in started or not _departure_day_began(mine, now) or now >= ends_at(mine.flight, flightstatus.last_seen(conn, mine.flight, now)):
                continue
            if not ensure_credits(conn, now, alerts_key):
                if flightstatus.aerodatabox_alerts_key(conn) != alerts_key:
                    break
                _warn_once("Flight alerts are out of credits and this month's flight status budget leaves no room to buy more; the scheduled checks carry on.")
                break
            hook = f"{base}{HOOK_PREFIX}{token(conn)}"
            db.lock_setting(conn, sk.AERODATABOX_ALERTS_KEY)
            if flightstatus.aerodatabox_alerts_key(conn) != alerts_key:
                conn.rollback()
                break
            ident = _shared_subscription(conn, mine.flight.number) or service.subscribe(alerts_key, mine.flight.number, hook)
            db.upsert(conn, FlightAlert, {"flight_number": key[0], "date": key[1], "subscription_id": ident, "subscribed_at": now.timestamp(),
                                          "ended_at": None}, key=["flight_number", "date"])
            conn.commit()
            changed += 1
        if _active(conn):
            ensure_credits(conn, now, alerts_key)
    except service.FlightStatusError as e:
        monitoring.log(f"Flight alerts: {e}", "warning")
    return changed


def ingest(conn: db.Connection, body: Any, now: datetime, sender_for: Callable[[], reminders.Send]) -> int:
    if flightstatus.aerodatabox_alerts_key(conn) is None:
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
