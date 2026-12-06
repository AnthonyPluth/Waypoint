from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from ..storage import reference
from . import airports

NEARBY_HOURS = 6.0
AIRPORT_KM = 20.0
NEARBY_KINDS = frozenset({"parking", "hotel", "car"})
NOT_AIRPORTS = frozenset({"THE", "CAR", "LOT", "INN", "AND", "FOR", "USA", "ATM", "RV", "VIP", "PAY", "FEE", "NEW", "OLD", "ONE", "TWO"})
CODE_WORD = re.compile(r"\b[A-Z]{3}\b")


@dataclass(frozen=True)
class Span:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class Option:
    trip_id: int
    span: Span
    airports: frozenset[str]


def gap_hours(a: Span, b: Span) -> float:
    a_start, a_end, b_start, b_end = (t.astimezone(UTC) for t in (a.start, a.end, b.start, b.end))
    if a_end < b_start:
        return (b_start - a_end).total_seconds() / 3600
    if b_end < a_start:
        return (a_start - b_end).total_seconds() / 3600
    return 0.0


def places_near(texts: Iterable[str | None], point: tuple[float, float] | None) -> frozenset[str]:
    found = {word for text in texts if text for word in CODE_WORD.findall(text) if word not in NOT_AIRPORTS and word in reference.airport_points()}
    if point is not None:
        found.update(code for code, there in reference.airport_points().items() if airports.distance_km(point, there) <= AIRPORT_KM)
    return frozenset(found)


def choose(options: Sequence[Option], span: Span, here: frozenset[str], window: float = NEARBY_HOURS) -> int | None:
    close = [(gap_hours(o.span, span), o) for o in options]
    close = [(gap, o) for gap, o in close if gap <= window]
    if here:
        close = [(gap, o) for gap, o in close if not o.airports or o.airports & here]
        if any(o.airports & here for _, o in close):
            close = [(gap, o) for gap, o in close if o.airports & here]
    if not close:
        return None
    close.sort(key=lambda c: (c[0], c[1].trip_id))
    if len(close) > 1 and close[1][0] - close[0][0] < 1 / 60:
        return None
    return close[0][1].trip_id
