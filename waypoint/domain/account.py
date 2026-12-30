from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TypedDict

from sqlalchemy import delete, func, or_, select, update

from .. import oidc
from ..providers import gmail
from ..storage import db, photo_sources, stored_mail
from ..storage import settings_keys as sk
from ..storage.models import (AirportLounges, AppDevice, AuthSession, BrandLogo, CalendarFeed, FlightAlert, FlightArrival, FlightCheck, FlightStatus,
                              LoungeCorrection, Mailbox, MailboxPending, NtfyDestination, OAuthConsent, OAuthGrant, Person, PhotoSource, PushDevice,
                              ReminderPrefs, ReminderSent, Segment, SegmentRecipient, SegmentTraveler, Setting, Trip, TripExclusion, TripPerson, User)
from . import people, photogrants, trippeople, trips, visibility
from .visibility import Viewer

LOCK_WAIT = "15s"
KEYED_BY_SUB = (AuthSession.sub, OAuthGrant.sub, PushDevice.owner_sub, AppDevice.owner_sub, NtfyDestination.owner_sub, ReminderPrefs.owner_sub,
                ReminderSent.owner_sub, CalendarFeed.owner_sub)
TRAVEL_CACHES = (LoungeCorrection, AirportLounges, FlightStatus, FlightCheck, FlightArrival, BrandLogo)


class Changed(Exception):
    pass


class DeletedTrip(TypedDict):
    id: int
    name: str


class Preview(TypedDict):
    last_member: bool
    deleted_trips: list[DeletedTrip]
    kept_trips: int
    deleted_bookings: int
    snapshot: str


@dataclass(frozen=True)
class Plan:
    person_id: int | None
    last_member: bool
    deleted: tuple[int, ...] = ()
    kept: tuple[int, ...] = ()
    bookings: tuple[int, ...] = ()
    shared: tuple[int, ...] = ()
    named_on: tuple[int, ...] = ()
    travelers: tuple[int, ...] = ()


@dataclass(frozen=True)
class Deleted:
    last_member: bool
    trips: int
    kept: int
    mail: gmail.Released = field(repr=False)


@dataclass
class _Trip:
    booked_by: int | None
    people: set[int]
    excluded: set[int]
    bookings: list[Segment]


def _nobody_else(conn: db.Connection, sub: str, now: float) -> bool:
    others = (select(User.sub).where(User.sub != sub), select(AuthSession.sub).where(AuthSession.sub != sub, AuthSession.expires > now))
    return all(conn.execute(q.limit(1)).fetchone() is None for q in others)


def _printed(conn: db.Connection, me: int) -> list[SegmentTraveler]:
    unlinked = conn.orm.scalars(select(SegmentTraveler).where(SegmentTraveler.person_id.is_(None), SegmentTraveler.name.is_not(None))
                                .order_by(SegmentTraveler.id)).all()
    named = {name: people.match_name(conn, name) for name in {t.name for t in unlinked if t.name}}
    return [t for t in unlinked if t.name and named[t.name] == me]


def _own_rows(conn: db.Connection, me: int | None) -> list[SegmentTraveler]:
    if me is None:
        return []
    return [*conn.orm.scalars(select(SegmentTraveler).where(SegmentTraveler.person_id == me).order_by(SegmentTraveler.id)).all(), *_printed(conn, me)]


def _tied_trips(conn: db.Connection, me: int | None, own: Collection[SegmentTraveler]) -> list[int]:
    if me is None:
        return []
    tied = (select(Trip.id).where(Trip.booked_by == me), select(TripPerson.trip_id).where(TripPerson.person_id == me),
            select(TripExclusion.trip_id).where(TripExclusion.person_id == me), select(Segment.trip_id).where(Segment.booked_by == me),
            select(Segment.trip_id).join(SegmentRecipient, SegmentRecipient.segment_id == Segment.id).where(SegmentRecipient.person_id == me),
            select(Segment.trip_id).where(Segment.id.in_([t.segment_id for t in own])))
    return sorted({int(trip_id) for q in tied for trip_id in conn.execute(q).scalars()})


def _loaded(conn: db.Connection, trip_ids: list[int]) -> dict[int, _Trip]:
    aboard, out = trippeople.of(conn, trip_ids), trippeople.excluded_from(conn, trip_ids)
    found = {t.id: _Trip(t.booked_by, set(aboard[t.id]), out[t.id], [])
             for t in conn.orm.scalars(select(Trip).where(Trip.id.in_(trip_ids)).order_by(Trip.id)).all()}
    for seg in conn.orm.scalars(select(Segment).where(Segment.trip_id.in_(trip_ids)).order_by(Segment.id)).all():
        found[seg.trip_id].bookings.append(seg)
    return found


def _ties(conn: db.Connection, bookings: Iterable[Segment]) -> dict[int, set[int]]:
    by_id = {s.id: {s.booked_by} if s.booked_by is not None else set() for s in bookings}
    travelling = select(SegmentTraveler.segment_id, SegmentTraveler.person_id).where(SegmentTraveler.segment_id.in_(by_id), SegmentTraveler.person_id.is_not(None))
    received = select(SegmentRecipient.segment_id, SegmentRecipient.person_id).where(SegmentRecipient.segment_id.in_(by_id))
    for q in (travelling, received):
        for segment_id, person_id in conn.execute(q).fetchall():
            by_id[segment_id].add(person_id)
    for segment_id, person_id in trippeople.cuts_on(conn, by_id):
        by_id[segment_id].discard(person_id)
    return by_id


def _plan(conn: db.Connection, sub: str, now: float) -> Plan:
    me = people.person_for_sub(conn, sub)
    if _nobody_else(conn, sub, now):
        return Plan(me, True, deleted=tuple(conn.execute(select(Trip.id).order_by(Trip.id)).scalars()))
    own = _own_rows(conn, me)
    loaded = _loaded(conn, _tied_trips(conn, me, own))
    every = [seg for trip in loaded.values() for seg in trip.bookings]
    ties = _ties(conn, every)
    rows = conn.execute(select(SegmentTraveler.segment_id, SegmentTraveler.id).where(SegmentTraveler.segment_id.in_([s.id for s in every]))).fetchall()
    mine = {t.id for t in own}
    with_me = {t.segment_id for t in own}
    with_others = {segment_id for segment_id, traveler_id in rows if traveler_id not in mine}
    members = set(conn.execute(select(Person.id).where(Person.user_sub.is_not(None), Person.user_sub != sub)).scalars())
    seen = {t.id for t in visibility.visible_trips(conn, Viewer(me))}
    deleted: list[int] = []
    kept: list[int] = []
    bookings: list[int] = []
    shared: list[int] = []
    named_on: list[int] = []
    for trip_id, trip in loaded.items():
        others = trip.people - {me}
        named = {s.id for s in trip.bookings if (me in trip.people if s.travelers_from_trip else s.id in with_me)}
        if trip_id not in seen:
            kept.append(trip_id)
            named_on.extend(s.id for s in trip.bookings if s.id in named)
            continue
        alone = {s.id for s in trip.bookings if s.id in named and not (others if s.travelers_from_trip else s.id in with_others)}
        going = {s.id for s in trip.bookings if s.id in alone and s.kind not in trips.SHARED_KINDS}
        staying = [s for s in trip.bookings if s.id not in going]
        seeing = {trip.booked_by, *others, *(p for s in staying for p in ties[s.id])} - trip.excluded
        if not (seeing & members and (staying or others)):
            deleted.append(trip_id)
            continue
        kept.append(trip_id)
        bookings.extend(sorted(going))
        shared.extend(s.id for s in staying if s.id in alone and not s.travelers_from_trip)
        named_on.extend(s.id for s in staying if s.id in named)
    return Plan(me, False, tuple(deleted), tuple(kept), tuple(bookings), tuple(shared), tuple(named_on), tuple(sorted(mine)))


def _shown(conn: db.Connection, plan: Plan) -> Preview:
    seen = visibility.visible_trips(conn, Viewer(plan.person_id))
    listed = trips.shown_trips(conn, Viewer(plan.person_id), seen)
    gone = set(plan.deleted)
    kept = {t.id for t in listed if t.id not in gone}
    leaving = conn.execute(select(func.count(Segment.id)).where(Segment.id.in_(plan.bookings), Segment.trip_id.in_(kept), Segment.status != "cancelled")).scalar()
    named: list[DeletedTrip] = [{"id": t.id, "name": t.name} for t in listed if t.id in gone]
    said = (plan.last_member, [(t["id"], t["name"]) for t in named], sorted(kept), int(leaving))
    return {"last_member": plan.last_member, "deleted_trips": named, "kept_trips": len(kept), "deleted_bookings": int(leaving),
            "snapshot": hashlib.sha256(repr(said).encode()).hexdigest()[:32]}


def preview(conn: db.Connection, sub: str, now: float | None = None) -> Preview:
    return _shown(conn, _plan(conn, sub, time.time() if now is None else now))


def _owners(conn: db.Connection, sub: str, last_member: bool) -> list[str]:
    if not last_member:
        return [sub]
    signed_in = select(User.sub).where(User.sub != sub)
    columns = (*KEYED_BY_SUB, Mailbox.owner_sub, MailboxPending.owner_sub, PhotoSource.owner_sub)
    found = {str(owner) for column in columns for owner in conn.execute(select(column).where(column.is_not(None), column.not_in(signed_in)).distinct()).scalars()}
    return sorted(found | {sub})


def _going(conn: db.Connection, sub: str, last_member: bool) -> list[int]:
    guests = or_(Person.user_sub == sub, Person.user_sub.is_(None)) if last_member else Person.user_sub == sub
    return list(conn.execute(select(Person.id).where(guests).order_by(Person.id)).scalars())


def _lock(conn: db.Connection, sub: str, now: float) -> list[int]:
    conn.execute(select(func.set_config("lock_timeout", LOCK_WAIT, True)))
    own_row = select(User.sub).where(User.sub == sub).with_for_update()
    if conn.execute(own_row).fetchone() is None:
        conn.execute(own_row).fetchall()
    last_member = _nobody_else(conn, sub, now)
    gmail.hold(conn, _owners(conn, sub, last_member))
    photogrants.lock_home(conn)
    last_member = _nobody_else(conn, sub, now)
    going = _going(conn, sub, last_member)
    cared_for, shared_on = photogrants.in_care_of(conn, sub)
    for person_id in sorted({*cared_for, *going}):
        if person_id in going:
            conn.execute(select(Person.id).where(Person.id == person_id).with_for_update()).fetchall()
        else:
            people.lock(conn, person_id)
    libraries = photo_sources.lock_all_of(conn, going, _owners(conn, sub, last_member))
    found = _plan(conn, sub, now)
    photogrants.lock_trips(conn, [*found.deleted, *found.kept, *shared_on])
    conn.orm.expire_all()
    return libraries


def _forget_sign_in(conn: db.Connection, owners: Sequence[str]) -> None:
    for column in KEYED_BY_SUB:
        conn.execute(delete(column.class_).where(column.in_(owners)))
    waiting = conn.execute(select(OAuthConsent.token_hash, OAuthConsent.params)).fetchall()
    conn.execute(delete(OAuthConsent).where(OAuthConsent.token_hash.in_([token_hash for token_hash, params in waiting if json.loads(params).get("sub") in owners])))


def _without_seat(details: Mapping[str, str], mine: set[str], others: Collection[str | None]) -> dict[str, str]:
    said = [part.strip() for part in (details.get("seat") or "").split(",") if part.strip()]
    left = [part for part in said if part.upper() not in mine and (part.upper() in others or None in others)]
    if left == said and (said or not mine):
        return dict(details)
    without = {k: v for k, v in details.items() if k not in ("seat", "seat_position")}
    return {**without, "seat": ", ".join(left)} if left else without


def _seats(conn: db.Connection, plan: Plan) -> tuple[dict[int, set[str]], dict[int, set[str | None]]]:
    mine: dict[int, set[str]] = {}
    others: dict[int, set[str | None]] = {}
    rows = conn.execute(select(SegmentTraveler.id, SegmentTraveler.segment_id, SegmentTraveler.seat).where(SegmentTraveler.segment_id.in_(plan.named_on))).fetchall()
    for traveler_id, segment_id, seat in rows:
        if traveler_id not in plan.travelers:
            others.setdefault(segment_id, set()).add(seat.upper() if seat else None)
        elif seat:
            mine.setdefault(segment_id, set()).add(seat.upper())
    return mine, others


def _take_off(conn: db.Connection, plan: Plan) -> None:
    mine, others = _seats(conn, plan)
    conn.execute(delete(SegmentTraveler).where(SegmentTraveler.id.in_(plan.travelers)))
    conn.execute(delete(FlightArrival).where(FlightArrival.segment_id.in_(select(Segment.id).where(Segment.trip_id.in_(plan.deleted)))))
    conn.execute(delete(FlightArrival).where(FlightArrival.segment_id.in_(plan.bookings)))
    conn.execute(delete(Segment).where(Segment.id.in_(plan.bookings)))
    conn.execute(update(Segment).where(Segment.id.in_(plan.shared)).values(travelers_from_trip=True))
    for seg in conn.orm.scalars(select(Segment).where(Segment.id.in_(plan.named_on)).order_by(Segment.id)).all():
        if not seg.travelers_from_trip:
            details = trips.decode_details(seg.details)
            left = _without_seat(details, mine.get(seg.id, set()), others.get(seg.id, set()))
            if left != details:
                seg.details = json.dumps(left, ensure_ascii=False) if left else None
        seg.locked_fields = json.dumps(sorted({*trips.decode_locked(seg.locked_fields), "travelers"}))
    conn.orm.flush()


def _delete_trips(conn: db.Connection, trip_ids: Collection[int]) -> None:
    for trip_id in trip_ids:
        photogrants.trip_deleted(conn, trip_id)
        conn.execute(delete(Trip).where(Trip.id == trip_id))


def _empty_household(conn: db.Connection) -> None:
    for table in TRAVEL_CACHES:
        conn.execute(delete(table))
    conn.execute(delete(FlightAlert).where(FlightAlert.subscription_id.is_(None)))
    conn.execute(delete(Setting).where(Setting.key.in_(sorted(sk.HOUSEHOLD))))


def delete_account(conn: db.Connection, sub: str, snapshot: str, now: float | None = None) -> Deleted:
    stamp = time.time() if now is None else now
    libraries = _lock(conn, sub, stamp)
    oidc.require_account(conn, sub)
    plan = _plan(conn, sub, stamp)
    if _shown(conn, plan)["snapshot"] != snapshot:
        raise Changed()
    owners, going = _owners(conn, sub, plan.last_member), _going(conn, sub, plan.last_member)
    before = photogrants.snapshot(conn, plan.kept)
    _forget_sign_in(conn, owners)
    mail = gmail.release(conn, owners)
    photo_sources.remove_all(conn, libraries)
    photogrants.release(conn, sub)
    _take_off(conn, plan)
    conn.execute(delete(Person).where(Person.id.in_(going)))
    conn.execute(delete(User).where(User.sub == sub))
    conn.orm.expire_all()
    _delete_trips(conn, plan.deleted)
    for trip in conn.orm.scalars(select(Trip).where(Trip.id.in_(plan.kept)).order_by(Trip.id)).all():
        trips.refresh(conn, trip)
    photogrants.trips_changed(conn, plan.kept, before, stamp)
    stored_mail.prune(conn)
    if plan.last_member:
        _empty_household(conn)
    return Deleted(plan.last_member, len(plan.deleted), len(plan.kept), mail)
