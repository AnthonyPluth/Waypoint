from __future__ import annotations

import re
from datetime import UTC, datetime

from ... import validate
from ...domain import flightalerts, flightstatus
from ...providers import flightstatus as service
from ...storage import db
from ...storage import settings_keys as sk
from .. import jobs
from ..common import ApiError, row_id
from ..contract import AeroDataBoxBody, AeroDataBoxSettings, FlightAwareBody, FlightAwareSettings, FlightStatusList, Ok
from .trips import NO_SEGMENT, viewer


MAX_LIMIT = 100_000
KEY = re.compile(r"[A-Za-z0-9_.~+/=-]{8,200}")
_v = validate.Validator(ApiError, too_long="The {label} is too long (at most {limit} characters)")


def _now() -> datetime:
    return datetime.now(UTC)


def api_flight_statuses(conn, _q, _b) -> FlightStatusList:
    return flightstatus.overview(conn, viewer(conn), _now())


def api_flight_status_refresh(conn, _q, _b, segment_id) -> FlightStatusList:
    who, number = viewer(conn), row_id(segment_id, NO_SEGMENT)
    try:
        found = flightstatus.refresh(conn, who, number, _now(), lambda: jobs.push_sender(conn))
    except (flightstatus.NotAFlight, service.NotConfigured) as e:
        raise ApiError(str(e)) from None
    except service.FlightStatusError as e:
        raise ApiError(str(e), 502) from None
    if found is None:
        raise ApiError(NO_SEGMENT, 404)
    return found


def api_flight_arrived(conn, _q, body, segment_id) -> Ok:
    if body:
        raise ApiError("This takes no fields.")
    who, number = viewer(conn), row_id(segment_id, NO_SEGMENT)
    try:
        found = flightstatus.arrived(conn, who, number, _now(), lambda: jobs.push_sender(conn))
    except flightstatus.ArrivalRefused as e:
        raise ApiError(str(e), 409) from None
    if not found:
        raise ApiError(NO_SEGMENT, 404)
    return {"ok": True}


def api_flightaware(conn, _q, _b) -> FlightAwareSettings:
    return flightstatus.flightaware_settings(conn, _now())


def _key(value, label: str, source: str, setting: str) -> str:
    if sk.supplied(setting):
        raise ApiError(f"This key is set on the server ({sk.SUPPLIED_BY[setting]}), so it can’t be changed or removed here. "
                       "Change it on the server, then restart Waypoint.", 409)
    if not isinstance(value, str):
        raise ApiError(f"Send “{label}” as text")
    value = value.strip()
    if value and not KEY.fullmatch(value):
        raise ApiError(f"That doesn’t look like {source}: it is letters, digits and a few symbols, with no spaces")
    return value


def api_flightaware_save(conn, _q, body: FlightAwareBody) -> FlightAwareSettings:
    key, cap = body.get("key"), body.get("limit")
    if key is not None:
        key = _key(key, "key", "a FlightAware AeroAPI key", sk.FLIGHTAWARE_KEY)
    if cap is not None:
        cap = _v.integer(cap, "monthly limit", 1, MAX_LIMIT)
    flightstatus.save_flightaware(conn, key, cap)
    return flightstatus.flightaware_settings(conn, _now())


def api_aerodatabox(conn, _q, _b) -> AeroDataBoxSettings:
    return flightstatus.aerodatabox_settings(conn, _now())


def api_aerodatabox_save(conn, _q, body: AeroDataBoxBody) -> AeroDataBoxSettings:
    key, alerts_key, cap = body.get("key"), body.get("alerts_key"), body.get("limit")
    if key is not None:
        key = _key(key, "key", "an AeroDataBox (RapidAPI) key", sk.AERODATABOX_KEY)
    if alerts_key is not None:
        alerts_key = _key(alerts_key, "alerts_key", "an API.Market key", sk.AERODATABOX_ALERTS_KEY)
    if cap is not None:
        cap = _v.integer(cap, "monthly limit", 1, MAX_LIMIT)
    old = None
    if alerts_key is not None:
        db.lock_setting(conn, sk.AERODATABOX_ALERTS_KEY)
        old = flightstatus.aerodatabox_alerts_key(conn)
    flightstatus.save_aerodatabox(conn, key, alerts_key, cap)
    if alerts_key is not None and alerts_key != (old or ""):
        flightalerts.retire(conn, _now(), old)
    return flightstatus.aerodatabox_settings(conn, _now())
