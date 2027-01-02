from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET   # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml -- parse refuses a document with a DTD or an entity before this reads it
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from .. import tls

HOST = "nasstatus.faa.gov"
TIMEOUT = 15
DEADLINE = 30
MAX_BYTES = 1_000_000
ROOT = "AIRPORT_STATUS_INFORMATION"

Kind = Literal["ground_stop", "ground_delay", "departures", "arrivals"]
Trend = Literal["worse", "better"]

AIRPORT = re.compile(r"[A-Z]{3}")
CLOCK = re.compile(r"(1[0-2]|[1-9]):[0-5]\d [ap]m [A-Z]{2,4}")
SPAN = re.compile(r"(?:(\d{1,2}) hours?)?(?: and )?(?:(\d{1,2}) minutes?)?")
REASON = re.compile(r"[A-Za-z0-9 ,.'&()/:-]{1,120}")
CODE = re.compile(r"[A-Z0-9]{1,4}")
MAX_REASON = 60
CODES = {"vol": "traffic volume", "volume": "traffic volume", "wx": "weather", "rwy": "runway", "eq": "equipment", "equip": "equipment",
         "vip movement": "VIP movement", "other": None}
DIRECTIONS: dict[str, Kind] = {"Arrival": "arrivals", "Departure": "departures"}
TRENDS: dict[str, Trend] = {"Increasing": "worse", "Decreasing": "better"}


class Unavailable(Exception):
    pass


@dataclass(frozen=True)
class Source:
    address: str = f"https://{HOST}/api/airport-status-information"
    allow_http: bool = False


SOURCE = Source()


@dataclass(frozen=True)
class Delay:
    airport: str
    kind: Kind
    reason: str | None = None
    until: str | None = None
    average: int | None = None
    shortest: int | None = None
    longest: int | None = None
    trend: Trend | None = None


@dataclass(frozen=True)
class Report:
    delays: tuple[Delay, ...]
    updated: datetime | None


def _text(entry: ET.Element, name: str) -> str:
    return " ".join((entry.findtext(name) or "").split())


def _airport(entry: ET.Element) -> str | None:
    code = _text(entry, "ARPT")
    return code if AIRPORT.fullmatch(code) else None


def _reason(entry: ET.Element) -> str | None:
    said = _text(entry, "Reason")
    if not REASON.fullmatch(said):
        return None
    last = re.split(r":| / ", said)[-1].strip(" .")
    plain = last.lower()
    if plain in CODES:
        return CODES[plain]
    return None if not plain or len(plain) > MAX_REASON or CODE.fullmatch(last) else plain


def _clock(entry: ET.Element, name: str) -> str | None:
    said = _text(entry, name).rstrip(".")
    return said if CLOCK.fullmatch(said) else None


def _minutes(entry: ET.Element, name: str) -> int | None:
    found = SPAN.fullmatch(_text(entry, name))
    return (int(found[1] or 0) * 60 + int(found[2] or 0)) or None if found else None


def _range(low: int | None, high: int | None) -> tuple[int | None, int | None]:
    return (None, None) if low and high and low > high else (low, high)


def _updated(root: ET.Element) -> datetime | None:
    try:
        return datetime.strptime(_text(root, "Update_Time"), "%a %b %d %H:%M:%S %Y GMT").replace(tzinfo=UTC)
    except ValueError:
        return None


def _ground_stops(root: ET.Element) -> list[Delay]:
    return [Delay(airport, "ground_stop", _reason(entry), until=_clock(entry, "End_Time"))
            for entry in root.iterfind("Delay_type/Ground_Stop_List/Program") if (airport := _airport(entry))]


def _ground_delays(root: ET.Element) -> list[Delay]:
    found = []
    for entry in root.iterfind("Delay_type/Ground_Delay_List/Ground_Delay"):
        if airport := _airport(entry):
            average, longest = _range(_minutes(entry, "Avg"), _minutes(entry, "Max"))
            found.append(Delay(airport, "ground_delay", _reason(entry), average=average, longest=longest))
    return found


def _general_delays(root: ET.Element) -> list[Delay]:
    found = []
    for entry in root.iterfind("Delay_type/Arrival_Departure_Delay_List/Delay"):
        if airport := _airport(entry):
            for way in entry.iterfind("Arrival_Departure"):
                if kind := DIRECTIONS.get(way.get("Type") or ""):
                    shortest, longest = _range(_minutes(way, "Min"), _minutes(way, "Max"))
                    found.append(Delay(airport, kind, _reason(entry), shortest=shortest, longest=longest, trend=TRENDS.get(_text(way, "Trend"))))
    return found


def parse(raw: bytes) -> Report:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Unavailable("it isn't text") from None
    declared = text.lower()
    if "<!doctype" in declared or "<!entity" in declared:
        raise Unavailable("it declares a document type")
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, ValueError):
        raise Unavailable("it isn't XML") from None
    if root.tag != ROOT:
        raise Unavailable("it isn't the airport status list")
    return Report((*_ground_stops(root), *_ground_delays(root), *_general_delays(root)), _updated(root))


def fetch() -> Report:
    req = urllib.request.Request(SOURCE.address, method="GET", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with tls.urlopen(req, TIMEOUT, allow_http=SOURCE.allow_http, handlers=(tls.NoRedirects(),), deadline=time.monotonic() + DEADLINE) as resp:
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        e.close()
        raise Unavailable("the service refused") from None
    except tls.NETWORK_ERRORS:
        raise Unavailable("the service can't be reached") from None
    if len(raw) > MAX_BYTES:
        raise Unavailable("the answer is too large")
    return parse(raw)
