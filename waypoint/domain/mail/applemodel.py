from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from ... import monitoring
from . import ai

Reader = Callable[[str], str]

NOT_HERE = "Apple’s model isn’t available on this iPhone, so this email wasn’t read."
BUSY = "Apple’s model is busy or over its limit, so this email wasn’t read."
TOO_SLOW = "Apple’s model took too long, so this email wasn’t read."
UNREAD = "Apple’s model couldn’t read this email."
REASONS = {"unavailable": NOT_HERE, "limited": BUSY, "slow": TOO_SLOW, "unreadable": UNREAD}
TAKEN_FOR = {
    "cancellation": "Apple’s model took this email for a cancellation. Check that a booking still stands before you add it.",
    "advertisement": "Apple’s model took this email for an advertisement. Check that a booking is really yours before you add it.",
    "statement": "Apple’s model took this email for an account statement. Check that a booking is yours and still to come before you add it.",
}


@dataclass(frozen=True)
class Reading:
    bookings: list[ai.Suggestion] = field(default_factory=list)
    problem: str | None = None
    in_parts: bool = False

    @property
    def found_nothing(self) -> bool:
        return not self.bookings and self.problem is None


class Told(NamedTuple):
    says: str | None
    left_out: int
    try_again: bool


COUNTED = re.compile(r"(?:Only (\d+)|None) of the AI’s (\d+) bookings could be used\.")


def told(problem: str | None) -> Told:
    says = problem or ""
    counted = COUNTED.search(says)
    left_out = int(counted[2]) - int(counted[1] or 0) if counted else int(ai.BAD_REPLY in says or ai.TOO_LONG in says)
    for sentence in (counted[0] if counted else "", ai.BAD_REPLY, ai.TOO_LONG, ai.NO_BOOKING):
        says = says.replace(sentence, "")
    return Told(" ".join(says.split()) or None, left_out, problem != NOT_HERE)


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
    taken = answer.get("taken_for", [])
    if not isinstance(taken, list) or not all(isinstance(word, str) and word in TAKEN_FOR for word in taken):
        return Reading(problem=UNREAD)
    found = ai.with_gaps(listed, text, lost)
    says = [found.error] if found.error else []
    if found.bookings or found.error:
        says = [sentence for word, sentence in TAKEN_FOR.items() if word in taken] + says
    return Reading(found.bookings, " ".join(says) or None, answer.get("in_parts") is True)
