from __future__ import annotations

from datetime import UTC, datetime

from ... import validate
from ...domain import flightkeys, flightstatus
from ...providers import flightstatus as service
from ...storage import settings_keys as sk
from .. import jobs
from ..common import ApiError, row_id
from ..contract import AeroDataBoxBody, AeroDataBoxSettings, FlightAwareBody, FlightAwareSettings, FlightStatusList, Ok
from .trips import NO_SEGMENT, viewer


MAX_LIMIT = 100_000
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


def _save(conn, body: FlightAwareBody | AeroDataBoxBody, setting: str) -> None:
    if any(field in body for field in ("key", "alerts_key")):
        raise ApiError(f"Waypoint doesn’t take flight status keys here any more: set {sk.SUPPLIED_BY[setting]} on the server, then restart Waypoint.")
    remove, cap = body.get("remove_saved_key", False), body.get("limit")
    if not isinstance(remove, bool):
        raise ApiError("Send “remove_saved_key” as true or false")
    if cap is not None:
        cap = _v.integer(cap, "monthly limit", 1, MAX_LIMIT, required=True)
        flightstatus.set_limit(conn, flightkeys.SOURCES[setting], cap)
    if remove:
        flightkeys.remove_saved(conn, setting, _now())


def api_flightaware_save(conn, _q, body: FlightAwareBody) -> FlightAwareSettings:
    _save(conn, body, sk.FLIGHTAWARE_KEY)
    return flightstatus.flightaware_settings(conn, _now())


def api_aerodatabox(conn, _q, _b) -> AeroDataBoxSettings:
    return flightstatus.aerodatabox_settings(conn, _now())


def api_aerodatabox_save(conn, _q, body: AeroDataBoxBody) -> AeroDataBoxSettings:
    _save(conn, body, sk.AERODATABOX_KEY)
    return flightstatus.aerodatabox_settings(conn, _now())
