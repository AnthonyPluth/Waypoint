from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from ... import geo
from ...storage import db
from ...storage.models import Segment
from .. import airports, loyalty, people, place_zones, trips
from ..visibility import Viewer
from . import ai, extract


def _zone(conn: db.Connection, b: extract.Booking, code: str | None, place: extract.Place) -> str | None:
    if b.kind == "cruise":
        return b.start_zone if code == b.origin else b.end_zone
    declared = b.start_zone if code == b.origin else b.end_zone
    if declared and b.kind in ("car", "train"):
        return declared
    if b.kind == "flight":
        known = airports.lookup(conn, code) if code else None
        return known["zone"] if known else None
    return (airports.zone_for_place(conn, place.city, place.country)
            or (place_zones.zone_for_address(conn, dict(b.details).get("address")) if b.kind in ("hotel", "parking") else None))


def travelers(conn: db.Connection, passengers: tuple[extract.Passenger, ...]) -> list[trips.TravelerIn]:
    found: list[trips.TravelerIn] = []
    for p in passengers:
        pid = loyalty.person_for_number(conn, p.member_number) if p.member_number else None
        if pid is None:
            pid = people.match_name(conn, p.name)
        one: trips.TravelerIn = {"person_id": pid, "name": None if pid is not None else p.name}
        if p.seat:
            one["seat"] = p.seat
        found.append(one)
    return found


class Ambiguous(Exception):
    pass


def _plausible(minutes: float, km: float) -> bool:
    return km / 950 * 60 + 20 <= minutes <= km / 600 * 60 + 75


def _times(conn: db.Connection, b: extract.Booking, start_zone: str, end_zone: str) -> tuple[str, str, bool] | None:
    start, end = extract.written_clock(b.start), extract.written_clock(b.end)
    if start is None or end is None:
        return None
    moved = extract.wall_clock(b.start, start_zone), extract.wall_clock(b.end, end_zone)
    if moved == (start, end) or not (extract.has_offset(b.start) or extract.has_offset(b.end)):
        return start, end, False
    if None not in moved and any(extract.real_offset(t) and m == w for t, m, w in ((b.start, moved[0], start), (b.end, moved[1], end))):
        return moved[0] or "", moved[1] or "", False
    seen = extract.reading(b, start_zone, end_zone)
    if seen == "written":
        return start, end, False
    if seen == "moved" and moved[0] and moved[1]:
        return moved[0], moved[1], False
    if b.kind != "flight" or None in moved or not (extract.has_offset(b.start) and extract.has_offset(b.end)):
        raise Ambiguous()
    origin, destination = airports.coords(conn, b.origin or ""), airports.coords(conn, b.destination or "")
    if origin is None or destination is None:
        raise Ambiguous()
    km = geo.distance_km(origin, destination)

    def minutes(first: str, last: str) -> float:
        return (trips.instant(last, end_zone) - trips.instant(first, start_zone)).total_seconds() / 60
    as_written, as_moved = _plausible(minutes(start, end), km), _plausible(minutes(moved[0] or "", moved[1] or ""), km)
    if as_written == as_moved:
        raise Ambiguous()
    guessed = extract.utc_marked(b.start) or extract.utc_marked(b.end)
    return (start, end, guessed) if as_written else (moved[0] or "", moved[1] or "", guessed)


def fields(conn: db.Connection, b: extract.Booking) -> trips.SegmentIn | None:
    start_zone, end_zone = _zone(conn, b, b.origin, b.start_place), _zone(conn, b, b.destination, b.end_place)
    if not start_zone or not end_zone:
        return None
    try:
        times = _times(conn, b, start_zone, end_zone)
    except Ambiguous:
        return None
    if times is None:
        return None
    start, end, guessed = times
    out: trips.SegmentIn = {"kind": b.kind, "status": b.status, "confirmation": b.confirmation, "provider": b.provider,
                            "start_local": start, "start_zone": start_zone, "end_local": end, "end_zone": end_zone,
                            "origin": b.origin, "destination": b.destination or (b.origin if b.kind == "car" else None),
                            "details": {k: v for k, v in b.details if k in trips.DETAIL_KEYS}, "manage_url": b.manage_url,
                            "check_times": guessed}
    if b.passengers:
        out["travelers"] = travelers(conn, b.passengers)
    if b.price is not None:
        out["price"] = {"amount_minor": b.price.amount_minor, "currency": b.price.currency}
    if b.ports:
        out["itinerary"] = [{"name": p.name, "zone": p.zone, "arrive_local": p.arrive_local, "depart_local": p.depart_local} for p in b.ports]
    return out


EXTRAS = {"flight": ("flight_number", "cabin"), "hotel": ("address", "phone"), "car": ("address", "phone"), "train": ("address",),
          "cruise": ("ship", "room", "deck"), "parking": ("address",)}


def segments_lack_details(conn: db.Connection, segment_ids: list[int]) -> bool:
    for segment_id in segment_ids:
        seg = conn.orm.get(Segment, segment_id)
        if seg is None:
            continue
        have = trips.decode_details(seg.details)
        if seg.price_minor is None or any(not have.get(k) for k in EXTRAS.get(seg.kind, ())):
            return True
    return False


def suggestion(conn: db.Connection, b: extract.Booking) -> ai.Suggestion:
    out: ai.Suggestion = {"kind": b.kind, "start_local": b.start, "end_local": b.end, "origin": b.origin or "", "sources": dict(b.generic), "parsed": True}
    if b.provider:
        out["provider"] = b.provider
    if b.confirmation:
        out["confirmation"] = b.confirmation
    if b.destination or (b.kind == "car" and b.origin):
        out["destination"] = b.destination or b.origin or ""
    if address := dict(b.details).get("address"):
        out["address"] = address
    if phone := dict(b.details).get("phone"):
        out["phone"] = phone
    if b.kind == "flight" and (number := dict(b.details).get("flight_number")):
        out["flight_number"] = number
    if ship := dict(b.details).get("ship"):
        out["ship"] = ship
    if b.price is not None:
        out["price_minor"], out["price_currency"] = b.price.amount_minor, b.price.currency
    if zone := _zone(conn, b, b.origin, b.start_place):
        out["start_zone"] = zone
    if b.kind in ("car", "train", "cruise") and (end_zone := _zone(conn, b, b.destination, b.end_place)) and end_zone != out.get("start_zone"):
        out["end_zone"] = end_zone
    return out


def _clock_or_day(written: str) -> tuple[str, str]:
    if extract.utc_marked(written):
        return "", ""
    clock = extract.written_clock(written)
    if clock is not None:
        return clock, ""
    try:
        return "", date.fromisoformat(written.strip()).isoformat()
    except ValueError:
        return "", ""


def with_gaps(conn: db.Connection, b: extract.Booking) -> ai.Suggestion:
    out = suggestion(conn, b)
    (out["start_local"], first), (out["end_local"], last) = _clock_or_day(b.start), _clock_or_day(b.end)
    if first:
        out["start_date"] = first
    if last:
        out["end_date"] = last
    return out


NO_ZONE = "place's time zone unknown"
LOCAL_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?")
SUGGESTED_KINDS = ("hotel", "parking")


def only_the_zone_is_missing(b: extract.Booking) -> bool:
    if b.kind not in SUGGESTED_KINDS or b.status != "confirmed" or not (LOCAL_TIME.fullmatch(b.start) and LOCAL_TIME.fullmatch(b.end)):
        return False
    try:
        return datetime.fromisoformat(b.end) > datetime.fromisoformat(b.start)
    except ValueError:
        return False


def explain(conn: db.Connection, b: extract.Booking) -> str:
    if not _zone(conn, b, b.origin, b.start_place) or not _zone(conn, b, b.destination, b.end_place):
        return "unknown airport" if b.kind == "flight" else NO_ZONE
    try:
        if _times(conn, b, _zone(conn, b, b.origin, b.start_place) or "", _zone(conn, b, b.destination, b.end_place) or "") is None:
            return "time isn't a date and time"
    except Ambiguous:
        return "time offset doesn't match its place"
    return "rejected as a segment"


Held = tuple[trips.SegmentIn, list[int]]


def file_booking(conn: db.Connection, viewer: Viewer, b: extract.Booking, again: bool = False,
                 touched: list[int] | None = None, fill_only: bool = False,
                 held: list[Held] | None = None) -> Literal["added", "updated", "unchanged", "ambiguous", "attached"] | None:
    found = fields(conn, b)
    if found is None:
        return None
    candidates: list[int] | None = [] if held is not None else None
    try:
        if not again and trips.attach_to_same_booking(conn, viewer, found, touched):
            return "attached"
        outcome = trips.merge_email_segment(conn, viewer, found, again, touched, fill_only, candidates)
        if outcome == "ambiguous" and held is not None and candidates is not None:
            held.append((found, candidates))
        return outcome
    except trips.Invalid:
        return None
