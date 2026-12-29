from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .. import tls
from .flightdata import (CANCELLED, DELAYED, DELAYED_AFTER_MINUTES, DEPARTED, DIVERTED, FLIGHT_NUMBER, LANDED, SCHEDULED, NotConfigured, RateLimited,
                         Refused, Status, Unavailable, sendable, short_text)

HOST = "aeroapi.flightaware.com"
TIMEOUT = 15
AHEAD = timedelta(days=2)
BEHIND = timedelta(days=10)
SPAN = timedelta(hours=12)
MARGIN = timedelta(minutes=5)
KEY_REFUSED = "FlightAware didn’t accept the key (check WAYPOINT_FLIGHTAWARE_KEY on the server, and that the key can use AeroAPI)."
INSTANT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


@dataclass(frozen=True)
class Hosts:
    base: str = f"https://{HOST}/aeroapi"
    allow_http: bool = False


HOSTS = Hosts()


def answerable(departs: datetime, now: datetime) -> bool:
    return departs - SPAN >= now - BEHIND and departs + SPAN <= now + AHEAD - MARGIN


def _instant(value: Any) -> datetime | None:
    if not isinstance(value, str) or not INSTANT.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _zone(airport: Any) -> str | None:
    name = short_text(airport.get("timezone"), 64) if isinstance(airport, dict) else None
    try:
        return name if name and ZoneInfo(name) else None
    except (ValueError, OSError, KeyError):
        return None


def _local(at: datetime | None, zone: str | None) -> str | None:
    return at.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%dT%H:%M") if at and zone else None


def _times(flight: dict[str, Any], gate: str, runway: str, zone: str | None) -> dict[str, str | None]:
    at = {name: _instant(flight.get(f"{name}_{gate}")) for name in ("scheduled", "estimated", "actual")}
    if at["scheduled"] is None:
        at = {name: _instant(flight.get(f"{name}_{runway}")) for name in ("scheduled", "estimated", "actual")}
    at["actual"] = at["actual"] or _instant(flight.get(f"actual_{gate}")) or _instant(flight.get(f"actual_{runway}"))
    return {name: _local(when, zone) for name, when in at.items()}


def _late(flight: dict[str, Any]) -> bool:
    expected = _instant(flight.get("estimated_out")) or _instant(flight.get("estimated_off"))
    booked = _instant(flight.get("scheduled_out")) or _instant(flight.get("scheduled_off"))
    return bool(expected and booked and (expected - booked) >= timedelta(minutes=DELAYED_AFTER_MINUTES))


def parse_flight(flight: Any) -> Status | None:
    if not isinstance(flight, dict):
        return None
    origin, destination = flight.get("origin"), flight.get("destination")
    if not (isinstance(origin, dict) or isinstance(destination, dict)):
        return None
    dep_zone, arr_zone = _zone(origin), _zone(destination)
    dep, arr = _times(flight, "out", "off", dep_zone), _times(flight, "in", "on", arr_zone)
    if flight.get("cancelled") is True:
        state = CANCELLED
    elif flight.get("diverted") is True:
        state = DIVERTED
    elif arr["actual"]:
        state = LANDED
    elif dep["actual"]:
        state = DEPARTED
    elif _late(flight):
        state = DELAYED
    else:
        state = SCHEDULED
    return Status(state=state, origin=short_text(origin.get("code_iata"), 3) if isinstance(origin, dict) else None,
                  destination=short_text(destination.get("code_iata"), 3) if isinstance(destination, dict) else None,
                  dep_scheduled=dep["scheduled"], dep_estimated=dep["estimated"], dep_actual=dep["actual"], dep_zone=dep_zone,
                  dep_terminal=short_text(flight.get("terminal_origin"), 10), dep_gate=short_text(flight.get("gate_origin"), 10),
                  arr_scheduled=arr["scheduled"], arr_estimated=arr["estimated"], arr_actual=arr["actual"], arr_zone=arr_zone,
                  arr_terminal=short_text(flight.get("terminal_destination"), 10), arr_gate=short_text(flight.get("gate_destination"), 10),
                  aircraft=short_text(flight.get("aircraft_type"), 60), arr_baggage=short_text(flight.get("baggage_claim"), 10))


def _distance(flight: Any, departs: datetime) -> timedelta:
    booked = _instant(flight.get("scheduled_out")) or _instant(flight.get("scheduled_off")) if isinstance(flight, dict) else None
    return abs(booked - departs) if booked else timedelta.max


def parse(body: Any, day: str, departs: datetime, origin: str | None = None) -> Status | None:
    flights = body.get("flights") if isinstance(body, dict) else None
    found: list[tuple[timedelta, Status]] = []
    for flight in flights if isinstance(flights, list) else []:
        status = parse_flight(flight)
        if status is None or (origin and status.origin != origin.upper()):
            continue
        if status.dep_scheduled and status.dep_scheduled[:10] != day:
            continue
        found.append((_distance(flight, departs), status))
    return min(found, key=lambda pair: pair[0])[1] if found else None


def fetch(key: str | None, number: str, day: str, departs: datetime, now: datetime, origin: str | None = None) -> Status | None:
    if not key:
        raise NotConfigured("Flight status isn’t set up: no FlightAware key is saved.")
    if not sendable(key):
        raise Refused(KEY_REFUSED)
    if not FLIGHT_NUMBER.fullmatch(number) or not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
        raise Unavailable("That isn’t a flight number and date Waypoint can ask about.")
    if not answerable(departs, now):
        raise Unavailable("FlightAware can’t answer for that time yet.")
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    query = urllib.parse.urlencode({"ident_type": "designator", "start": (departs - SPAN).astimezone(UTC).strftime(stamp),
                                    "end": (departs + SPAN).astimezone(UTC).strftime(stamp)})
    req = urllib.request.Request(f"{HOSTS.base}/flights/{number}?{query}", headers={
        "x-apikey": key, "Accept": "application/json", "User-Agent": "Waypoint/0.1"})
    try:
        with tls.urlopen(req, timeout=TIMEOUT, allow_http=HOSTS.allow_http) as r:
            raw = r.read(1_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            code = e.code
        if code == 404:
            return None
        if code == 429:
            raise RateLimited("FlightAware says Waypoint has made too many flight status requests.") from None
        if code in (401, 403):
            raise Refused(KEY_REFUSED) from None
        raise Unavailable("The flight status service had a problem.") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Unavailable("Couldn’t reach the flight status service.") from None
    if not raw.strip():
        return None
    try:
        body = json.loads(raw)
    except ValueError:
        raise Unavailable("The flight status service answered with something Waypoint can’t read.") from None
    return parse(body, day, departs, origin)
