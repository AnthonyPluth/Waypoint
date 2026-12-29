from __future__ import annotations

from datetime import datetime

from .. import monitoring
from ..storage import db, secretbox
from ..storage import settings_keys as sk
from . import flightalerts, flightstatus

SOURCES: dict[str, flightstatus.SourceName] = {sk.FLIGHTAWARE_KEY: flightstatus.FLIGHTAWARE, sk.AERODATABOX_KEY: flightstatus.AERODATABOX}
MARKS = {sk.FLIGHTAWARE_KEY: sk.FLIGHTAWARE_KEY_MARK, sk.AERODATABOX_KEY: sk.AERODATABOX_KEY_MARK,
         sk.AERODATABOX_ALERTS_KEY: sk.AERODATABOX_ALERTS_KEY_MARK}


def take_supplied(conn: db.Connection, now: datetime) -> None:
    for setting in MARKS:
        try:
            _take(conn, setting, now)
            conn.commit()
        except Exception as e:
            conn.rollback()
            monitoring.report(e, values=False)


def _take(conn: db.Connection, setting: str, now: datetime) -> None:
    given, mark = sk.supplied(setting), db.get_setting(conn, MARKS[setting])
    if given is None and mark is None:
        return
    db.lock_setting(conn, setting)
    saved = (db.get_setting(conn, setting) or "").strip() or None
    in_use = given or saved or ""
    changed = in_use != saved if mark is None else not secretbox.same_fingerprint(setting, in_use, mark)
    if given is not None:
        db.set_setting(conn, setting, None)
    db.set_setting(conn, MARKS[setting], secretbox.fingerprint(setting, given) if given else None)
    if changed and setting in SOURCES:
        flightstatus.forget_key_pause(conn, SOURCES[setting])
    elif changed:
        flightalerts.retire(conn, now, saved, given)
    if given and saved:
        monitoring.log(f"{sk.SUPPLIED_BY[setting]} is set, so the copy of that key saved in Settings was deleted.")
