from __future__ import annotations

import re

from .. import seatmaps

SEAT_WORD = re.compile(r"(?<![A-Za-z0-9])(\d{1,3}\s?[A-Za-z])\s*[(\[,:–-]?\s*(window|aisle|middle)\b\)?", re.IGNORECASE)
AIRCRAFT_TEXT = re.compile(r"(?<![A-Za-z])(?:boeing|airbus|embraer|bombardier)\s+[A-Za-z0-9][A-Za-z0-9-]*(?:\s+(?:neo|max|ceo))?",
                           re.IGNORECASE)


def seat_with_position(text: str | None) -> tuple[str | None, str | None]:
    kept = " ".join((text or "").split())
    found = SEAT_WORD.search(kept)
    if found is None:
        return kept or None, None
    return re.sub(r"\s+", "", found[1]).upper(), found[2].casefold()


def aircraft_in(text: str | None) -> str | None:
    found = AIRCRAFT_TEXT.search(text or "")
    return seatmaps.family(found[0]) if found else None


SEAT_PREFIX = re.compile(r"^\s*seats?\s*(?:number|no\.?|#)?\s*[:#]?\s*", re.IGNORECASE)
STRICT_SEAT = re.compile(r"\d{1,3}[A-Z]")
CABIN_LIMIT = 50


def strict_seat(text: str | None) -> str | None:
    """A seat as a row and a letter ("14C"), or None: free text is never a seat."""
    kept = re.sub(r"\s+", "", SEAT_PREFIX.sub("", text or "")).upper()
    return kept if STRICT_SEAT.fullmatch(kept) else None


def seat_and_position(text: str | None) -> tuple[str | None, str | None]:
    seat, position = seat_with_position(SEAT_PREFIX.sub("", text or ""))
    seat = strict_seat(seat)
    return seat, position if seat else None


def clean_cabin(text: str | None) -> str | None:
    kept = " ".join((text or "").split())
    return kept if kept and len(kept) <= CABIN_LIMIT else None
