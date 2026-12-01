from __future__ import annotations

from typing import Any

from ..providers import flightstatus as service

MOVED_BY_MINUTES = 15
MAX_LINES = 4


def label(number: str) -> str:
    return f"{number[:2]} {number[2:]}"


def _clock(local: str) -> str:
    return local[11:16]



def _state_line(name: str, before: service.Status | None, after: service.Status) -> str | None:
    was = before.state if before else service.SCHEDULED
    if after.state == was:
        return None
    if after.state == service.CANCELLED:
        return f"{name} cancelled"
    if after.state == service.DIVERTED:
        return f"{name} diverted"
    if after.state == service.DEPARTED:
        return f"{name} departed {after.origin}" if after.origin else f"{name} departed"
    if after.state == service.LANDED:
        return f"{name} landed at {after.destination}" if after.destination else f"{name} landed"
    if after.state == service.DELAYED and was == service.SCHEDULED:
        when = after.dep_actual or after.dep_estimated
        return f"{name} delayed: now departs {after.origin or 'on'} at {_clock(when)}" if when and after.origin else f"{name} delayed"
    if after.state == service.SCHEDULED and was == service.DELAYED:
        return f"{name} back on time"
    return None


def _moved(name: str, before: service.Status, after: service.Status) -> str | None:
    pairs = []
    if after.state in (service.SCHEDULED, service.DELAYED) and before.state in (service.SCHEDULED, service.DELAYED):
        pairs.append(("departs", after.origin, before.dep_actual or before.dep_estimated or before.dep_scheduled,
                      after.dep_actual or after.dep_estimated or after.dep_scheduled))
    if after.state == service.DEPARTED and before.state == service.DEPARTED:
        pairs.append(("arrives at", after.destination, before.arr_actual or before.arr_estimated or before.arr_scheduled,
                      after.arr_actual or after.arr_estimated or after.arr_scheduled))
    for verb, place, old, new in pairs:
        if old and new and abs(service.minutes_later(new, old)) >= MOVED_BY_MINUTES:
            where = f" {place}" if place else ""
            return f"{name} now {verb}{where} at {_clock(new)} (was {_clock(old)})"
    return None


def _place_line(name: str, what: str, old: str | None, new: str | None, assigned: str, known: bool) -> str | None:
    if not new or new == old:
        return None
    if old:
        return f"{name} {what} changed: {old} → {new}"
    return assigned.format(name=name, value=new) if known else None


def changes(number: str, before: service.Status | None, after: service.Status) -> list[str]:
    name = label(number)
    known, was = before is not None, before or service.Status(state=service.SCHEDULED)
    lines = [_state_line(name, before, after)]
    if before is not None:
        lines.append(_moved(name, before, after) if not lines[0] else None)
    lines += [
        _place_line(name, "terminal", was.dep_terminal, after.dep_terminal, "{name} departs from terminal {value}", known),
        _place_line(name, "gate", was.dep_gate, after.dep_gate, "{name} departs from gate {value}", known),
        _place_line(name, "arrival terminal", was.arr_terminal, after.arr_terminal, "{name} arrives at terminal {value}", known),
        _place_line(name, "arrival gate", was.arr_gate, after.arr_gate, "{name} arrives at gate {value}", known)]
    if after.arr_baggage and after.arr_baggage != was.arr_baggage:
        lines.append(f"Baggage claim for {name} changed: belt {was.arr_baggage} → {after.arr_baggage}" if was.arr_baggage
                     else f"Baggage claim for {name}: belt {after.arr_baggage}")
    return [line for line in lines if line]


def message(lines: list[str], tag: str, trip_id: int, route: str) -> dict[str, Any]:
    shown = lines[:MAX_LINES]
    rest = shown[1:]
    if len(lines) > MAX_LINES:
        rest.append(f"and {len(lines) - MAX_LINES} more")
    return {"title": shown[0], "body": "\n".join(rest) or route, "tag": tag, "url": f"/#trip/{trip_id}"}
