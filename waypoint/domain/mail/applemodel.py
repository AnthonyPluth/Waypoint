from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from ... import monitoring
from . import ai

Reader = Callable[[str], str]

NOT_HERE = "Apple’s model isn’t available on this iPhone, so this email wasn’t read."
BUSY = "Apple’s model is busy or over its limit, so this email wasn’t read."
TOO_SLOW = "Apple’s model took too long, so this email wasn’t read."
UNREAD = "Apple’s model couldn’t read this email."
REASONS = {"unavailable": NOT_HERE, "limited": BUSY, "slow": TOO_SLOW, "unreadable": UNREAD}


@dataclass(frozen=True)
class Reading:
    bookings: list[ai.Suggestion] = field(default_factory=list)
    problem: str | None = None
    in_parts: bool = False

    @property
    def found_nothing(self) -> bool:
        return not self.bookings and self.problem is None


MOMENTS: tuple[tuple[Literal["start_local", "end_local"], Literal["start_date", "end_date"]], ...] = (
    ("start_local", "start_date"), ("end_local", "end_date"))


def with_one_day_each(said: list[ai.Suggestion], fixed: list[ai.Suggestion]) -> list[ai.Suggestion]:
    out: list[ai.Suggestion] = []
    for suggestion in said:
        one = suggestion.copy()
        for clock, day in MOMENTS:
            if not (one.get(clock) and one.get(day)):
                continue
            if one[clock][:10] != one[day] and any(f.get(day) == one[day] for f in fixed):
                one[clock] = ""
            else:
                del one[day]
        out.append(one)
    return out


_reader: Reader | None = None


def use(reader: Reader | None) -> None:
    global _reader
    _reader = reader


def read(text: str) -> Reading:
    reader = _reader
    if reader is None:
        return Reading(problem=NOT_HERE)
    if not text.strip():
        return Reading(problem=UNREAD)
    try:
        answer = json.loads(reader(text))
    except Exception as e:
        monitoring.report(e, values=False)
        return Reading(problem=UNREAD)
    return _checked(answer, text)


def _checked(answer: object, text: str) -> Reading:
    if not isinstance(answer, dict):
        return Reading(problem=UNREAD)
    if "reason" in answer:
        return Reading(problem=REASONS.get(str(answer["reason"]), UNREAD))
    listed, lost = answer.get("bookings"), answer.get("left_out", 0)
    if not isinstance(listed, list) or not all(isinstance(each, dict) for each in listed) or type(lost) is not int or lost < 0:
        return Reading(problem=UNREAD)
    found = ai.with_gaps(listed, text, lost)
    return Reading(found.bookings, found.error, answer.get("in_parts") is True)
