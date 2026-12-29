from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from functools import partial

from sqlalchemy import select

from .. import monitoring
from ..storage import db, secretbox
from ..storage import settings_keys as sk
from ..storage.models import FlightAlert, Setting
from . import flightalerts, flightstatus

SOURCES: dict[str, flightstatus.SourceName] = {sk.FLIGHTAWARE_KEY: flightstatus.FLIGHTAWARE, sk.AERODATABOX_KEY: flightstatus.AERODATABOX}
MARKS = {sk.FLIGHTAWARE_KEY: sk.FLIGHTAWARE_KEY_MARK, sk.AERODATABOX_KEY: sk.AERODATABOX_KEY_MARK}


def take_supplied(conn: db.Connection, now: datetime) -> None:
    for setting in SOURCES:
        _attempt(conn, partial(_take, conn, setting, now))
    _attempt(conn, partial(_leave_market, conn, now))


def _attempt(conn: db.Connection, step: Callable[[], None]) -> None:
    try:
        step()
        conn.commit()
    except Exception as e:
        conn.rollback()
        monitoring.report(e, values=False)


def _saved(conn: db.Connection, setting: str) -> str | None:
    return (db.get_setting(conn, setting) or "").strip() or None


def _changed(conn: db.Connection, setting: str, now: datetime, old: str | None, new: str | None) -> None:
    flightstatus.forget_key_pause(conn, SOURCES[setting])
    if setting == sk.AERODATABOX_KEY:
        flightalerts.retire(conn, now, old, new)


def _take(conn: db.Connection, setting: str, now: datetime) -> None:
    given, mark = sk.supplied(setting), db.get_setting(conn, MARKS[setting])
    if given is None and mark is None:
        return
    db.lock_setting(conn, setting)
    saved = _saved(conn, setting)
    in_use = given or saved
    old = saved if mark is None or secretbox.same_fingerprint(setting, saved or "", mark) else None
    changed = in_use != saved if mark is None else not secretbox.same_fingerprint(setting, in_use or "", mark)
    if given is not None:
        db.set_setting(conn, setting, None)
    db.set_setting(conn, MARKS[setting], secretbox.fingerprint(setting, given) if given else None)
    if changed:
        _changed(conn, setting, now, old, in_use)
    if given and saved:
        monitoring.log(f"{sk.SUPPLIED_BY[setting]} is set, so the copy of that key saved in Waypoint was deleted.")


def remove_saved(conn: db.Connection, setting: str, now: datetime) -> None:
    db.lock_setting(conn, setting)
    saved = _saved(conn, setting)
    db.set_setting(conn, setting, None)
    if sk.supplied(setting) is None:
        _changed(conn, setting, now, saved, None)


def _leave_market(conn: db.Connection, now: datetime) -> None:
    stored = conn.execute(select(Setting.value).where(Setting.key == sk.RETIRED_MARKET_KEY)).scalar()
    live = conn.execute(select(FlightAlert.subscription_id).where(
        FlightAlert.subscription_id.is_not(None), FlightAlert.ended_at.is_(None), FlightAlert.made_through == flightalerts.MARKET)).fetchone()
    if not stored and live is None:
        return
    db.lock_setting(conn, sk.AERODATABOX_KEY)
    flightalerts.leave_market(conn, now, _saved(conn, sk.RETIRED_MARKET_KEY))
    db.set_setting(conn, sk.RETIRED_MARKET_KEY, None)
