from __future__ import annotations

import re
from datetime import UTC, datetime

from ... import validate
from ...domain import flightstatus
from ...providers import flightstatus as service
from .. import jobs
from ..common import ApiError, row_id
from ..contract import FlightAwareBody, FlightAwareSettings, FlightStatusList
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


def api_flightaware(conn, _q, _b) -> FlightAwareSettings:
    return flightstatus.flightaware_settings(conn, _now())


def api_flightaware_save(conn, _q, body: FlightAwareBody) -> FlightAwareSettings:
    key, cap = body.get("key"), body.get("limit")
    if key is not None:
        if not isinstance(key, str):
            raise ApiError("Send “key” as text")
        key = key.strip()
        if key and not KEY.fullmatch(key):
            raise ApiError("That doesn’t look like a FlightAware AeroAPI key: it is letters, digits and a few symbols, with no spaces")
    if cap is not None:
        cap = _v.integer(cap, "monthly limit", 1, MAX_LIMIT)
    flightstatus.save_flightaware(conn, key, cap)
    return flightstatus.flightaware_settings(conn, _now())
