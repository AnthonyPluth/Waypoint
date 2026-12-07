from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import tls

HOST = "aerodatabox.p.rapidapi.com"
MARKET_BASE = "https://prod.api.market/api/v1/aedbx/aerodatabox"
MARKET_KEY_ENV = "AERODATABOX_API_MARKET_KEY"
TIMEOUT = 15
ALERT_RETRIES = 0
DELAYED_AFTER_MINUTES = 15

SCHEDULED, DELAYED, DEPARTED, LANDED, CANCELLED, DIVERTED, UNKNOWN = (
    "scheduled", "delayed", "departed", "landed", "cancelled", "diverted", "unknown")
STATES = (SCHEDULED, DELAYED, DEPARTED, LANDED, CANCELLED, DIVERTED, UNKNOWN)

STATE_OF = {"expected": SCHEDULED, "checkin": SCHEDULED, "boarding": SCHEDULED, "gateclosed": SCHEDULED,
            "delayed": DELAYED, "departed": DEPARTED, "enroute": DEPARTED, "approaching": DEPARTED, "arrived": LANDED,
            "canceled": CANCELLED, "cancelled": CANCELLED, "canceleduncertain": CANCELLED, "diverted": DIVERTED}

FLIGHT_NUMBER = re.compile(r"[A-Z0-9]{2}\d{1,4}[A-Z]?")
SUBSCRIPTION_ID = re.compile(r"[0-9a-fA-F-]{32,40}")
LOCAL = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d)")


@dataclass(frozen=True)
class Hosts:
    base: str = f"https://{HOST}"
    market: str = MARKET_BASE
    allow_http: bool = False


HOSTS = Hosts()


class FlightStatusError(Exception):
    pass


class NotConfigured(FlightStatusError):
    pass


class RateLimited(FlightStatusError):
    pass


class Refused(FlightStatusError):
    pass


class Unavailable(FlightStatusError):
    pass


@dataclass(frozen=True)
class Status:
    state: str
    origin: str | None = None
    destination: str | None = None
    dep_scheduled: str | None = None
    dep_estimated: str | None = None
    dep_actual: str | None = None
    dep_zone: str | None = None
    dep_terminal: str | None = None
    dep_gate: str | None = None
    arr_scheduled: str | None = None
    arr_estimated: str | None = None
    arr_actual: str | None = None
    arr_zone: str | None = None
    arr_terminal: str | None = None
    arr_gate: str | None = None
    aircraft: str | None = None
    arr_baggage: str | None = None
    dep_check_in: str | None = None


def key() -> str | None:
    return (os.environ.get("RAPIDAPI_KEY") or "").strip() or None


def configured() -> bool:
    return key() is not None


def market_key() -> str | None:
    return (os.environ.get(MARKET_KEY_ENV) or "").strip() or None


def alerts_configured() -> bool:
    return market_key() is not None


def normalize(number: str | None) -> str | None:
    n = re.sub(r"[\s-]", "", number or "").upper()
    return n if FLIGHT_NUMBER.fullmatch(n) else None


def _text(value: Any, limit: int = 20) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


def _local(block: Any, name: str) -> str | None:
    t = block.get(name) if isinstance(block, dict) else None
    m = LOCAL.match(t.get("local") or "") if isinstance(t, dict) and isinstance(t.get("local"), str) else None
    return f"{m.group(1)}T{m.group(2)}" if m else None


def _side(block: Any) -> dict[str, str | None]:
    block = block if isinstance(block, dict) else {}
    airport = block.get("airport") if isinstance(block.get("airport"), dict) else {}
    return {"airport": _text(airport.get("iata"), 3), "zone": _text(airport.get("timeZone"), 64),
            "scheduled": _local(block, "scheduledTime"), "estimated": _local(block, "revisedTime") or _local(block, "predictedTime"),
            "actual": _local(block, "runwayTime"), "terminal": _text(block.get("terminal"), 10), "gate": _text(block.get("gate"), 10),
            "baggage": _text(block.get("baggageBelt"), 10), "check_in": _text(block.get("checkInDesk"), 20)}


def _happened(side: dict[str, str | None], trusted: bool) -> dict[str, str | None]:
    if trusted or not side["actual"]:
        return side
    return {**side, "estimated": side["estimated"] or side["actual"], "actual": None}


def minutes_later(later: str, earlier: str) -> int:
    return round((datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds() / 60)


def parse_flight(flight: Any) -> Status | None:
    if not isinstance(flight, dict) or not (flight.get("status") or flight.get("departure") or flight.get("arrival")):
        return None
    dep, arr = _side(flight.get("departure")), _side(flight.get("arrival"))
    aircraft: dict[str, Any] = flight["aircraft"] if isinstance(flight.get("aircraft"), dict) else {}
    raw = flight.get("status")
    state = STATE_OF.get(raw.replace(" ", "").lower(), UNKNOWN) if isinstance(raw, str) else UNKNOWN
    dep = _happened(dep, state in (DEPARTED, LANDED, DIVERTED))
    arr = _happened(arr, state == LANDED)
    expected = dep["actual"] or dep["estimated"]
    if state == SCHEDULED and expected and dep["scheduled"] and minutes_later(expected, dep["scheduled"]) >= DELAYED_AFTER_MINUTES:
        state = DELAYED
    return Status(state=state, origin=dep["airport"], destination=arr["airport"],
                  dep_scheduled=dep["scheduled"], dep_estimated=dep["estimated"], dep_actual=dep["actual"], dep_zone=dep["zone"],
                  dep_terminal=dep["terminal"], dep_gate=dep["gate"],
                  arr_scheduled=arr["scheduled"], arr_estimated=arr["estimated"], arr_actual=arr["actual"], arr_zone=arr["zone"],
                  arr_terminal=arr["terminal"], arr_gate=arr["gate"], aircraft=_text(aircraft.get("model"), 60),
                  arr_baggage=arr["baggage"], dep_check_in=dep["check_in"])


def parse(body: Any, origin: str | None = None) -> Status | None:
    flights = body if isinstance(body, list) else [body] if isinstance(body, dict) and body else []
    found = [s for f in flights if (s := parse_flight(f))]
    if origin:
        found = [s for s in found if s.origin == origin.upper()]
    return found[0] if found else None


def fetch(number: str, day: str, origin: str | None = None) -> Status | None:
    k = key()
    if not k:
        raise NotConfigured("Flight status isn’t set up: RAPIDAPI_KEY isn’t set.")
    if not FLIGHT_NUMBER.fullmatch(number) or not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
        raise Unavailable("That isn’t a flight number and date Waypoint can ask about.")
    req = urllib.request.Request(f"{HOSTS.base}/flights/number/{number}/{day}", headers={
        "X-RapidAPI-Key": k, "X-RapidAPI-Host": HOST, "Accept": "application/json", "User-Agent": "Waypoint/0.1"})
    try:
        with tls.urlopen(req, timeout=TIMEOUT, allow_http=HOSTS.allow_http) as r:
            raw = r.read(1_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            code = e.code
        if code == 204 or code == 404:
            return None
        if code == 429:
            raise RateLimited("RapidAPI says Waypoint has made too many flight status requests.") from None
        if code in (401, 403):
            raise Refused("RapidAPI didn’t accept RAPIDAPI_KEY (check it, and that it’s subscribed to AeroDataBox).") from None
        raise Unavailable("The flight status service had a problem.") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Unavailable("Couldn’t reach the flight status service.") from None
    if not raw.strip():
        return None
    try:
        body = json.loads(raw)
    except ValueError:
        raise Unavailable("The flight status service answered with something Waypoint can’t read.") from None
    return parse(body, origin)


@dataclass(frozen=True)
class Delivery:
    number: str
    day: str
    status: Status
    balance: int | None


def parse_delivery(body: Any) -> list[Delivery]:
    if not isinstance(body, dict) or not isinstance(body.get("flights"), list):
        return []
    found: list[Delivery] = []
    for item in body["flights"][:20]:
        status = parse_flight(item)
        number = normalize(item.get("number") if isinstance(item, dict) and isinstance(item.get("number"), str) else None)
        if status and number and status.dep_scheduled:
            found.append(Delivery(number, status.dep_scheduled[:10], status, None))
    remaining = body.get("balance")
    credits = remaining.get("creditsRemaining") if isinstance(remaining, dict) else None
    left = credits if isinstance(credits, int) and not isinstance(credits, bool) else None
    return [Delivery(d.number, d.day, d.status, left) for d in found]


def _market(method: str, path: str, body: dict[str, Any] | None = None, gone_ok: bool = False) -> Any:
    k = market_key()
    if not k:
        raise NotConfigured(f"Flight alerts aren’t set up: {MARKET_KEY_ENV} isn’t set.")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{HOSTS.market}{path}", data=data, method=method, headers={
        "x-api-market-key": k, "Accept": "application/json", "Content-Type": "application/json", "User-Agent": "Waypoint/0.1"})
    try:
        with tls.urlopen(req, timeout=TIMEOUT, allow_http=HOSTS.allow_http) as r:
            raw = r.read(1_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            code = e.code
        if code == 404 and gone_ok:
            return None
        if code == 429:
            raise RateLimited("API.Market says Waypoint has made too many flight alert requests.") from None
        if code in (401, 403):
            raise Refused(f"API.Market didn’t accept {MARKET_KEY_ENV} (check it, and that it’s subscribed to AeroDataBox).") from None
        raise Unavailable("The flight alert service had a problem.") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Unavailable("Couldn’t reach the flight alert service.") from None
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise Unavailable("The flight alert service answered with something Waypoint can’t read.") from None


def subscribe(number: str, hook_url: str) -> str:
    if not FLIGHT_NUMBER.fullmatch(number):
        raise Unavailable("That isn’t a flight number Waypoint can subscribe to.")
    made = _market("POST", f"/subscriptions/webhook/FlightByNumber/{number}?useCredits=true",
                   {"url": hook_url, "maxDeliveryRetries": ALERT_RETRIES})
    ident = made.get("id") if isinstance(made, dict) else None
    if not isinstance(ident, str) or not SUBSCRIPTION_ID.fullmatch(ident):
        raise Unavailable("The flight alert service didn’t say which subscription it made.")
    return ident


def unsubscribe(subscription_id: str) -> None:
    if not SUBSCRIPTION_ID.fullmatch(subscription_id):
        return
    _market("DELETE", f"/subscriptions/webhook/{subscription_id}", gone_ok=True)


def credits_left() -> int:
    found = _market("GET", "/subscriptions/balance")
    left = found.get("creditsRemaining") if isinstance(found, dict) else None
    if not isinstance(left, int) or isinstance(left, bool):
        raise Unavailable("The flight alert service didn’t say how many credits are left.")
    return left


def refill(credits: int) -> int:
    found = _market("POST", "/subscriptions/balance/refill", {"credits": credits})
    left = found.get("creditsRemaining") if isinstance(found, dict) else None
    return left if isinstance(left, int) and not isinstance(left, bool) else credits
