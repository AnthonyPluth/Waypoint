from __future__ import annotations

from datetime import date, datetime, time
from typing import TypedDict

from sqlalchemy import select

from .. import oidc
from ..providers import flightstatus as service
from ..storage import db
from ..storage.models import ReminderSent, Segment
from . import app_push, flightnotify, flightstatus, lounges, reminders, trips, visibility

SHOWN = 3
KIND = "lounge"


class PhoneLounge(TypedDict):
    name: str
    terminal: str | None


class PhoneAirport(TypedDict):
    segment_id: int
    iata: str
    connection: bool
    lounges: list[PhoneLounge]


def _listed(conn: db.Connection, iata: str) -> list[PhoneLounge]:
    have = lounges.stored(conn, iata)
    if have is None:
        return []
    chosen = lounges.household(conn)
    ranked = sorted(have.lounges, key=lambda each: lounges.order_key(each, lounges.access_via(each, chosen), None, None))
    return [{"name": each["name"], "terminal": each["terminal"]} for each in ranked]


def line(found: list[PhoneLounge]) -> str:
    shown = [f"{each['name']} ({each['terminal']})" if each["terminal"] else each["name"] for each in found[:SHOWN]]
    if len(found) > SHOWN:
        shown.append(f"{len(found) - SHOWN} more")
    return ", ".join(shown)


def _already_left(seg: Segment, today: date) -> bool:
    if seg.start_zone and not trips.untimed(trips.decode_details(seg.details)):
        try:
            return trips.instant(seg.start_local, seg.start_zone) < datetime.combine(today, time.min).astimezone()
        except (ValueError, KeyError):
            pass
    return seg.start_local[:10] < today.isoformat()


def for_phone(conn: db.Connection, trip_ids: list[int], today: date) -> list[PhoneAirport]:
    if lounges.ready(conn) is None:
        return []
    found: list[PhoneAirport] = []
    for seg in conn.orm.scalars(select(Segment).where(Segment.trip_id.in_(trip_ids), Segment.kind == "flight", Segment.status != "cancelled")
                                .order_by(Segment.start_local, Segment.id)).all():
        iata = (seg.origin or "").strip().upper()
        if not lounges.IATA.fullmatch(iata) or _already_left(seg, today):
            continue
        if (listed := _listed(conn, iata)):
            found.append({"segment_id": seg.id, "iata": iata, "connection": lounges.inbound(conn, seg) is not None, "lounges": listed})
    return found


def message(iata: str, found: list[PhoneLounge], number: str) -> dict[str, str]:
    compact = "".join(number.split())
    where = f"{flightnotify.label(compact)}: " if len(compact) > 2 else ""
    return {"title": f"Lounges at {iata}", "body": f"{where}{line(found)}"}


def _departed(seg: Segment, now: datetime) -> bool:
    if not seg.start_zone:
        return False
    try:
        return trips.instant(seg.start_local, seg.start_zone) <= now
    except (ValueError, KeyError):
        return False


def _leaves_at(seg: Segment) -> float | None:
    if not seg.start_zone:
        return None
    try:
        return trips.instant(seg.start_local, seg.start_zone).timestamp()
    except (ValueError, KeyError):
        return None


def landed(conn: db.Connection, flight: flightstatus.Flight, found: service.Status, now: datetime) -> int:
    if found.state != service.LANDED or not app_push.enabled() or lounges.ready(conn) is None:
        return 0
    sent = 0
    for owner in sorted(app_push.owners(conn)):
        if not reminders.lounge_on(conn, owner) or reminders.lapsed(conn, owner, now.timestamp()):
            continue
        viewer = reminders.viewer_for(conn, owner)
        for seg in visibility.visible_segments(conn, viewer):
            if seg.kind != "flight" or seg.status == "cancelled" or not flightstatus._same_flight(seg, flight):
                continue
            nxt = lounges.connecting(conn, seg)
            if nxt is None or visibility.visible_segment(conn, viewer, nxt.id) is None:
                continue
            if _departed(nxt, now):
                continue
            ref = str(nxt.id)
            iata = (nxt.origin or "").strip().upper()
            listed = _listed(conn, iata)
            already = conn.execute(select(ReminderSent.id).where(ReminderSent.owner_sub == owner, ReminderSent.kind == KIND,
                                                                 ReminderSent.ref == ref)).fetchone() is not None
            if already or not listed or not oidc.has_account(conn, owner):
                continue
            number = str(trips.decode_details(nxt.details).get("flight_number") or "")
            reached, tried = app_push.alert(conn, owner, f"lounge-{nxt.id}", message(iata, listed, number),
                                            {"segmentId": nxt.id, "tripId": nxt.trip_id, "lounge": True},
                                            expires=_leaves_at(nxt))
            if reached or tried == 0:
                db.insert_ignore(conn, ReminderSent, {"owner_sub": owner, "kind": KIND, "ref": ref, "sent": now.timestamp()},
                                 key=["owner_sub", "kind", "ref"])
                sent += 1
    return sent
