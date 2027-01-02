from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from datetime import date, datetime, time, timedelta
from typing import Any, NotRequired, TypedDict

from sqlalchemy import delete, select, update

from ..storage import db
from ..storage.models import ReminderSent
from . import reminders, trips

KINDS = ("check_in", "day_of")
MANY_TRIPS = "#upcoming"


class Planned(TypedDict):
    id: str
    ref: str
    title: str
    body: str
    page: str
    comes: float
    local: NotRequired[str]


def _planned(kind: str, ref: str, message: Mapping[str, Any], comes: float) -> Planned:
    return {"id": message["tag"], "ref": f"{kind} {ref}", "title": message["title"], "body": message["body"], "page": message["url"].removeprefix("/") or MANY_TRIPS, "comes": comes}


def _check_ins(mine: list[trips.TripOut], clock: datetime) -> Iterator[Planned]:
    now = clock.timestamp()
    for ref, seg, leaves in reminders.check_ins(mine):
        if now < leaves.timestamp():
            yield _planned("check_in", ref, reminders.check_in_message(seg), max(now, (leaves - reminders.CHECK_IN_AHEAD).timestamp()))


def _days(mine: list[trips.TripOut], clock: datetime) -> Iterator[Planned]:
    now, today = clock.timestamp(), clock.date().isoformat()
    ahead = [t for t in mine if any(s["start_local"][:10] >= today for s in t["segments"])]
    for day in sorted({s["start_local"][:10] for t in ahead for s in t["segments"] if s["start_local"][:10] >= today}):
        starting = reminders.starting_on(ahead, day)
        if not starting:
            continue
        message = reminders.day_of_message(starting, day)
        if day == today and clock.hour >= reminders.DAY_OF_HOUR:
            yield _planned("day_of", day, message, now)
        else:
            morning = datetime.combine(date.fromisoformat(day), time(reminders.DAY_OF_HOUR))
            yield {**_planned("day_of", day, message, morning.replace(tzinfo=clock.tzinfo).timestamp()), "local": morning.isoformat(timespec="minutes")}


def _handed(conn: db.Connection) -> dict[str, float]:
    found = conn.execute(select(ReminderSent.kind, ReminderSent.ref, ReminderSent.sent).where(ReminderSent.owner_sub == reminders.LOCAL_OWNER, ReminderSent.kind.in_(KINDS)))
    return {f"{kind} {ref}": sent for kind, ref, sent in found}


def plan(conn: db.Connection, clock: datetime, waiting: Collection[str], room: int) -> list[Planned]:
    chosen = reminders.prefs(conn, reminders.LOCAL_OWNER)
    if not (chosen["check_in"] or chosen["day_of"]):
        return []
    mine = trips.listing(conn, reminders.viewer_for(conn, reminders.LOCAL_OWNER))
    coming = [*(_check_ins(mine, clock) if chosen["check_in"] else ()), *(_days(mine, clock) if chosen["day_of"] else ())]
    now, handed = clock.timestamp(), _handed(conn)

    def came(planned: Planned) -> bool:
        return planned["ref"] in handed and planned["ref"] not in waiting and min(planned["comes"], handed[planned["ref"]]) <= now
    left = sorted((each for each in coming if not came(each)), key=lambda each: (each["comes"], each["id"]))
    return left[:max(room, 0)]


def keep_handed(conn: db.Connection, clock: datetime, handed: Mapping[str, float]) -> None:
    now, last_morning = clock.timestamp(), (clock - timedelta(hours=reminders.DAY_OF_HOUR)).date().isoformat()
    thought_to_come = (ReminderSent.owner_sub == reminders.LOCAL_OWNER, ReminderSent.sent > now)
    conn.execute(update(ReminderSent).where(*thought_to_come, ReminderSent.kind == "day_of", ReminderSent.ref <= last_morning).values(sent=now))
    conn.execute(delete(ReminderSent).where(*thought_to_come, ReminderSent.kind.in_(KINDS)))
    rows = [{"owner_sub": reminders.LOCAL_OWNER, "kind": kind, "ref": ref, "sent": comes} for (kind, _, ref), comes in ((each.partition(" "), comes) for each, comes in handed.items())]
    db.upsert(conn, ReminderSent, rows, key=["owner_sub", "kind", "ref"])
