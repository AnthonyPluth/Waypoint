from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

DELAYED_AFTER_MINUTES = 15

SCHEDULED, DELAYED, DEPARTED, LANDED, CANCELLED, DIVERTED, UNKNOWN = (
    "scheduled", "delayed", "departed", "landed", "cancelled", "diverted", "unknown")
STATES = (SCHEDULED, DELAYED, DEPARTED, LANDED, CANCELLED, DIVERTED, UNKNOWN)

FLIGHT_NUMBER = re.compile(r"[A-Z0-9]{2}\d{1,4}[A-Z]?")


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


class Gone(Unavailable):
    pass


class Unreachable(Unavailable):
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


def sendable(key: str) -> bool:
    return key.isascii() and key.isprintable()


def normalize(number: str | None) -> str | None:
    n = re.sub(r"[\s-]", "", number or "").upper()
    return n if FLIGHT_NUMBER.fullmatch(n) else None


def short_text(value: Any, limit: int = 20) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None
