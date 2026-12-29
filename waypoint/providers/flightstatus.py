from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import tls
from .flightdata import (
    CANCELLED as CANCELLED,
    DELAYED as DELAYED,
    DELAYED_AFTER_MINUTES as DELAYED_AFTER_MINUTES,
    DEPARTED as DEPARTED,
    DIVERTED as DIVERTED,
    FLIGHT_NUMBER as FLIGHT_NUMBER,
    LANDED as LANDED,
    SCHEDULED as SCHEDULED,
    short_text as short_text,
    STATES as STATES,
    UNKNOWN as UNKNOWN,
    FlightStatusError as FlightStatusError,
    Gone as Gone,
    NotConfigured as NotConfigured,
    RateLimited as RateLimited,
    Refused as Refused,
    Status as Status,
    Unavailable as Unavailable,
    Unreachable as Unreachable,
    normalize as normalize,
    sendable as sendable,
)

HOST = "aerodatabox.p.rapidapi.com"
MARKET_BASE = "https://prod.api.market/api/v1/aedbx/aerodatabox"
TIMEOUT = 15
ALERT_RETRIES = 0

STATE_OF = {"expected": SCHEDULED, "checkin": SCHEDULED, "boarding": SCHEDULED, "gateclosed": SCHEDULED,
            "delayed": DELAYED, "departed": DEPARTED, "enroute": DEPARTED, "approaching": DEPARTED, "arrived": LANDED,
            "canceled": CANCELLED, "cancelled": CANCELLED, "canceleduncertain": CANCELLED, "diverted": DIVERTED}

SUBSCRIPTION_ID = re.compile(r"[0-9a-fA-F-]{32,40}")
DEMO_KEY = "demo-not-a-token"
KEY_REFUSED = "RapidAPI didn’t accept the AeroDataBox key (check WAYPOINT_AERODATABOX_KEY on the server, and that the key is subscribed to AeroDataBox)."
OLD_PLAN = "unsubscribe from AeroDataBox on RapidAPI and subscribe again to get the current one"
ALERTS_REFUSED = f"AeroDataBox’s flight alerts don’t work with this key. The usual reason is a plan from before 2026: {OLD_PLAN}. The scheduled checks carry on."
ALERTS_PROBLEM = f"The flight alert service had a problem. If it keeps happening, the plan may be from before 2026: {OLD_PLAN}. The scheduled checks carry on."
MARKET_REFUSED = "API.Market didn’t accept its old alerts key."
LOCAL = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d)")


@dataclass(frozen=True)
class Hosts:
    base: str = f"https://{HOST}"
    market: str = MARKET_BASE
    allow_http: bool = False


HOSTS = Hosts()


def _local(block: Any, name: str) -> str | None:
    t = block.get(name) if isinstance(block, dict) else None
    m = LOCAL.match(t.get("local") or "") if isinstance(t, dict) and isinstance(t.get("local"), str) else None
    return f"{m.group(1)}T{m.group(2)}" if m else None


def _side(block: Any) -> dict[str, str | None]:
    block = block if isinstance(block, dict) else {}
    airport = block.get("airport") if isinstance(block.get("airport"), dict) else {}
    return {"airport": short_text(airport.get("iata"), 3), "zone": short_text(airport.get("timeZone"), 64),
            "scheduled": _local(block, "scheduledTime"), "estimated": _local(block, "revisedTime") or _local(block, "predictedTime"),
            "actual": _local(block, "runwayTime"), "terminal": short_text(block.get("terminal"), 10), "gate": short_text(block.get("gate"), 10),
            "baggage": short_text(block.get("baggageBelt"), 10), "check_in": short_text(block.get("checkInDesk"), 20)}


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
                  arr_terminal=arr["terminal"], arr_gate=arr["gate"], aircraft=short_text(aircraft.get("model"), 60),
                  arr_baggage=arr["baggage"], dep_check_in=dep["check_in"])


def parse(body: Any, origin: str | None = None) -> Status | None:
    flights = body if isinstance(body, list) else [body] if isinstance(body, dict) and body else []
    found = [s for f in flights if (s := parse_flight(f))]
    if origin:
        found = [s for s in found if s.origin == origin.upper()]
    return found[0] if found else None


def fetch(key: str | None, number: str, day: str, origin: str | None = None) -> Status | None:
    if not key:
        raise NotConfigured("AeroDataBox isn’t set up: set WAYPOINT_AERODATABOX_KEY on the server.")
    if key == DEMO_KEY:
        raise Unavailable("This is the demo’s made-up AeroDataBox key; nothing is sent.")
    if not sendable(key):
        raise Refused(KEY_REFUSED)
    if not FLIGHT_NUMBER.fullmatch(number) or not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
        raise Unavailable("That isn’t a flight number and date Waypoint can ask about.")
    req = urllib.request.Request(f"{HOSTS.base}/flights/number/{number}/{day}", headers={
        "X-RapidAPI-Key": key, "X-RapidAPI-Host": HOST, "Accept": "application/json", "User-Agent": "Waypoint/0.1"})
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


def _ask(who: str, base: str, headers: dict[str, str], method: str, path: str, refused: str, body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers={
        **headers, "Accept": "application/json", "Content-Type": "application/json", "User-Agent": "Waypoint/0.1"})
    try:
        with tls.urlopen(req, timeout=TIMEOUT, allow_http=HOSTS.allow_http) as r:
            raw = r.read(1_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            code = e.code
        if code == 429:
            raise RateLimited(f"{who} says Waypoint has made too many flight alert requests.") from None
        if code in (401, 403):
            raise Refused(refused) from None
        if code == 404:
            raise Gone(ALERTS_PROBLEM) from None
        raise Unavailable(ALERTS_PROBLEM) from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Unreachable("Couldn’t reach the flight alert service.") from None
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise Unavailable("The flight alert service answered with something Waypoint can’t read.") from None


def _alerts(key: str | None, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    if not key:
        raise NotConfigured("Flight alerts aren’t set up: set WAYPOINT_AERODATABOX_KEY on the server.")
    if key == DEMO_KEY:
        raise Unavailable("This is the demo’s made-up AeroDataBox key; nothing is sent.")
    if not sendable(key):
        raise Refused(KEY_REFUSED)
    return _ask("RapidAPI", HOSTS.base, {"X-RapidAPI-Key": key, "X-RapidAPI-Host": HOST}, method, path, ALERTS_REFUSED, body)


def subscribe(key: str | None, number: str, hook_url: str) -> str:
    if not FLIGHT_NUMBER.fullmatch(number):
        raise Unavailable("That isn’t a flight number Waypoint can subscribe to.")
    made = _alerts(key, "POST", f"/subscriptions/webhook/FlightByNumber/{number}?useCredits=true",
                   {"url": hook_url, "maxDeliveryRetries": ALERT_RETRIES})
    ident = made.get("id") if isinstance(made, dict) else None
    if not isinstance(ident, str) or not SUBSCRIPTION_ID.fullmatch(ident):
        raise Unavailable("The flight alert service didn’t say which subscription it made.")
    return ident


def unsubscribe(key: str | None, subscription_id: str) -> bool:
    if not SUBSCRIPTION_ID.fullmatch(subscription_id):
        return False
    try:
        _alerts(key, "DELETE", f"/subscriptions/webhook/{subscription_id}")
    except Gone:
        return False
    return True


def cancel_at_market(key: str, subscription_id: str) -> bool:
    if not SUBSCRIPTION_ID.fullmatch(subscription_id):
        return False
    if not sendable(key):
        raise Refused(MARKET_REFUSED)
    try:
        _ask("API.Market", HOSTS.market, {"x-api-market-key": key}, "DELETE", f"/subscriptions/webhook/{subscription_id}", MARKET_REFUSED)
    except Gone:
        return False
    return True


def credits_left(key: str | None) -> int:
    try:
        found = _alerts(key, "GET", "/subscriptions/balance")
    except (RateLimited, Unreachable):
        raise
    except Unavailable:
        raise Refused(ALERTS_REFUSED) from None
    left = found.get("creditsRemaining") if isinstance(found, dict) else None
    if not isinstance(left, int) or isinstance(left, bool):
        raise Unavailable("The flight alert service didn’t say how many credits are left.")
    return left


def refill(key: str | None, credits: int) -> int:
    found = _alerts(key, "POST", "/subscriptions/balance/refill", {"credits": credits})
    left = found.get("creditsRemaining") if isinstance(found, dict) else None
    return left if isinstance(left, int) and not isinstance(left, bool) else credits
