import json
import os
import random
import time
from unittest import mock

from sqlalchemy import func, insert, select, update

from tests.privacy import found_in_database, no_leaks
from tests.test_gate_codes import png
from tests.test_photos_api import grant_row, photo_row, source_row
from tests.test_trips import BACK, HOTEL, OUT, Household
from waypoint import oidc
from waypoint.domain import account, people, photogrants, reminders, trippeople, trips, visibility
from waypoint.domain.mail import ai
from waypoint.domain.visibility import Viewer
from waypoint.providers import gmail
from waypoint.storage import db, gate_codes, schema, secretbox, settings_keys, stored_mail
from waypoint.storage.models import (AppDevice, AuthSession, CalendarFeed, FlightAlert, FlightArrival, FlightStatus, LoungeCorrection, LoyaltyId, Mailbox,
                                     MailboxPending, NtfyDestination, OAuthClient, OAuthCode, OAuthConsent, OAuthGrant, OAuthToken, Person, Photo,
                                     PhotoExclusion, PhotoGrant, PhotoSharingPrefs, PhotoSource, PushDevice, ReminderPrefs, ReminderSent, ReviewItem,
                                     ScannedMessage, Segment, SegmentCode, SegmentExclusion, SegmentRecipient, SegmentTraveler, Setting, StoredMessage, Trip,
                                     TripExclusion, TripPerson, User)

ELSEWHERE = {"start_local": "2026-10-01T19:00", "end_local": "2026-10-02T07:10"}
LATER = {"start_local": "2026-11-01T19:00", "end_local": "2026-11-02T07:10"}
PARKING = {"kind": "parking", "origin": "Kerbside Lot", "destination": None, "start_local": "2026-06-01T15:00", "end_local": "2026-06-08T16:00",
           "start_zone": "America/New_York", "end_zone": "America/New_York"}
PICTURE = {"type": "image/png", "data": png(300, 300, b"CANARY-GATE-CODE-4T7R")}
NOT_A_PERSON = {"photos.decided_by", "oauth_tokens.replaced_by", "segment_codes.opened_by"}


def personal_columns() -> list:
    found = []
    for table in schema.metadata.sorted_tables:
        for column in table.columns:
            points_at = {key.target_fullname for key in column.foreign_keys}
            named = column.name in ("sub", "person_id") or column.name.endswith(("_sub", "_by"))
            if (points_at & {"people.id", "users.sub"} or named) and f"{table.name}.{column.name}" not in NOT_A_PERSON:
                found.append(column)
    return found


class Deletion(Household):
    def setUp(self):
        super().setUp()
        self.jid, self.sid = self.jane.person_id, self.sam.person_id

    def delete(self, sub="u-jane"):
        seen = account.preview(self.c, sub)
        done = account.delete_account(self.c, sub, seen["snapshot"])
        self.c.commit()
        self.c.orm.expire_all()
        return done

    def third(self, name="Ada Roe"):
        oidc.remember_user(self.c, "u-ada", "u-ada@example.com", name, None)
        return Viewer(people.person_for_sub(self.c, "u-ada"))

    def all_trips(self):
        return set(self.c.execute(select(Trip.id)).scalars())

    def segments(self):
        return set(self.c.execute(select(Segment.id)).scalars())

    def aboard(self, trip_id):
        return trippeople.of(self.c, [trip_id])[trip_id]

    def travelers(self, segment_id):
        rows = self.c.execute(select(SegmentTraveler.person_id, SegmentTraveler.name, SegmentTraveler.seat).where(SegmentTraveler.segment_id == segment_id)
                              .order_by(SegmentTraveler.id)).fetchall()
        return [tuple(r) for r in rows]

    def share_trip(self, trip_id, *ids):
        trips.edit_trip(self.c, self.jane, trip_id, {"people": [*self.aboard(trip_id), *ids]}, True)

    def mailbox(self, sub, address="ana@gmail.example", token="refresh-token-of-a-mailbox"):
        return int(self.c.execute(insert(Mailbox).values(owner_sub=sub, address=address, token=secretbox.encrypt(token), status="connected",
                                                         created=1.0)).lastrowid)

    def stored(self, box, message_id, *segment_ids):
        stored_mail.put(self.c, box, message_id, {"subject": "Your itinerary", "sender_domain": "air.example", "received": "2026-05-01",
                                                  "text": "An itinerary", "html": None, "truncated": False}, 1.0, ())
        for segment_id in segment_ids:
            stored_mail.link(self.c, segment_id, box, message_id)


class TripTests(Deletion):
    def test_a_trip_no_other_member_can_see_is_deleted_with_its_bookings_even_with_a_guest_on_it(self):
        flight = self.add(self.jane, OUT, None, self.on(self.jid, self.mia))
        self.add(self.jane, HOTEL, flight["trip_id"], self.on(self.jid))
        seen = account.preview(self.c, "u-jane")
        self.assertEqual((seen["last_member"], [t["id"] for t in seen["deleted_trips"]], seen["kept_trips"], seen["deleted_bookings"]),
                         (False, [flight["trip_id"]], 0, 0))
        done = self.delete()
        self.assertEqual((done.last_member, done.trips, done.kept), (False, 1, 0))
        self.assertEqual((self.all_trips(), self.segments()), (set(), set()))
        self.assertEqual({p["id"] for p in people.everyone(self.c)}, {self.sid, self.mia, self.joan})

    def test_a_trip_another_member_is_on_stays_without_the_person(self):
        both = self.add(self.jane, {**OUT, "details": {"flight_number": "EX 101", "seat": "12A", "seat_position": "window"}}, None,
                        [{"person_id": self.jid, "name": None, "seat": "12A"}, {"person_id": self.sid, "name": None, "seat": "12B"}])
        trip = both["trip_id"]
        alone = self.add(self.jane, BACK, trip, self.on(self.jid))
        hotel = self.add(self.jane, HOTEL, trip, self.on(self.jid, self.sid))
        seen = account.preview(self.c, "u-jane")
        self.assertEqual((seen["deleted_trips"], seen["kept_trips"], seen["deleted_bookings"]), ([], 1, 1))
        self.delete()
        self.assertEqual((self.all_trips(), self.segments()), ({trip}, {both["id"], hotel["id"]}))
        self.assertNotIn(alone["id"], self.segments())
        self.assertEqual(self.aboard(trip), [self.sid])
        self.assertEqual(self.travelers(both["id"]), [(self.sid, None, "12B")])
        got = trips.get(self.c, self.sam, trip)
        self.assertEqual([s["id"] for s in got["segments"]], [both["id"], hotel["id"]])
        self.assertEqual(got["segments"][0]["details"], {"flight_number": "EX 101"})
        self.assertEqual((self.c.orm.get(Trip, trip).booked_by, self.c.orm.get(Segment, both["id"]).booked_by), (None, None))
        self.assertEqual((got["start_date"], got["end_date"]), ("2026-06-01", "2026-06-08"))

    def test_the_kept_trips_dates_follow_the_bookings_that_stay(self):
        flight = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        self.add(self.jane, {**BACK, "start_local": "2026-06-20T11:00", "end_local": "2026-06-20T14:05"}, flight["trip_id"], self.on(self.jid))
        self.assertEqual(self.c.orm.get(Trip, flight["trip_id"]).end_date, "2026-06-20")
        self.delete()
        self.assertEqual(self.c.orm.get(Trip, flight["trip_id"]).end_date, "2026-06-02")

    def test_a_trip_another_member_sees_only_as_booker_or_only_as_recipient_stays(self):
        booked = self.add(self.sam, OUT, None, self.on(self.jid, self.mia))
        trips.edit_trip(self.c, self.sam, booked["trip_id"], {"people": [self.jid, self.mia]}, True)
        received = self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid, self.mia))
        self.c.execute(insert(SegmentRecipient).values(segment_id=received["id"], person_id=self.sid))
        self.assertNotIn(self.sid, self.aboard(booked["trip_id"]))
        self.assertNotIn(self.sid, self.aboard(received["trip_id"]))
        self.delete()
        self.assertEqual(self.all_trips(), {booked["trip_id"], received["trip_id"]})
        self.assertEqual({t.id for t in visibility.visible_trips(self.c, self.sam)}, self.all_trips())
        self.assertEqual([self.travelers(s) for s in sorted(self.segments())], [[(self.mia, None, None)]] * 2)

    def test_a_trip_the_other_member_saw_only_through_the_persons_own_flight_goes_with_it(self):
        mine = self.add(self.jane, OUT, None, self.on(self.jid))
        self.c.execute(insert(SegmentRecipient).values(segment_id=mine["id"], person_id=self.sid))
        self.assertEqual([t.id for t in visibility.visible_trips(self.c, self.sam)], [mine["trip_id"]])
        self.assertEqual([t["id"] for t in account.preview(self.c, "u-jane")["deleted_trips"]], [mine["trip_id"]])
        self.delete()
        self.assertEqual(self.all_trips(), set())

    def test_a_trip_another_member_was_taken_off_or_cut_from_is_not_kept_for_them(self):
        taken = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        trips.edit_segment(self.c, self.jane, taken["id"], {"travelers": self.on(self.jid)})
        trips.edit_trip(self.c, self.jane, taken["trip_id"], {"people": [self.jid]}, True)
        self.assertEqual(trippeople.excluded(self.c, taken["trip_id"]), {self.sid})
        cut = self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid, self.mia))
        self.c.execute(insert(SegmentRecipient).values(segment_id=cut["id"], person_id=self.sid))
        self.c.execute(insert(SegmentExclusion).values(segment_id=cut["id"], person_id=self.sid))
        self.assertEqual(visibility.visible_trips(self.c, self.sam), [])
        self.delete()
        self.assertEqual(self.all_trips(), set())

    def test_a_trip_a_member_whose_access_lapsed_can_see_is_kept(self):
        flight = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        with mock.patch.dict("os.environ", {"OIDC_ISSUER": "https://idp.example.com", "OIDC_CLIENT_ID": "waypoint", "OIDC_ALLOWED_EMAILS": "u-jane@example.com"}):
            self.assertTrue(oidc.access_lapsed(self.c, "u-sam", "u-sam@example.com"))
            self.assertFalse(account.preview(self.c, "u-jane")["last_member"])
            self.delete()
        self.assertEqual(self.all_trips(), {flight["trip_id"]})

    def test_a_stay_that_named_only_the_person_stays_for_the_trips_people(self):
        flight = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        stay = self.add(self.jane, HOTEL, flight["trip_id"], self.on(self.jid))
        self.c.execute(update(Segment).where(Segment.id == stay["id"]).values(travelers_from_trip=False))
        self.c.execute(insert(SegmentTraveler).values(segment_id=stay["id"], person_id=self.jid, name=None, seat=None))
        self.c.orm.expire_all()
        row = self.c.orm.get(Segment, stay["id"])
        self.assertEqual((row.travelers_from_trip, self.travelers(stay["id"])), (False, [(self.jid, None, None)]))
        self.delete()
        row = self.c.orm.get(Segment, stay["id"])
        self.assertEqual((row.travelers_from_trip, self.travelers(stay["id"])), (True, []))
        [shown] = [s for s in trips.get(self.c, self.sam, flight["trip_id"])["segments"] if s["id"] == stay["id"]]
        self.assertEqual([t["person_id"] for t in shown["travelers"]], [self.sid])

    def test_a_flight_that_follows_the_trips_people_goes_only_when_nobody_else_is_on_the_trip(self):
        shared = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        solo = self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid))
        hotel = self.add(self.sam, {**HOTEL, "start_local": "2026-10-02T15:00", "end_local": "2026-10-05T10:00"}, None, self.on(self.sid, self.jid))
        self.c.execute(update(Segment).where(Segment.id.in_([shared["id"], solo["id"]])).values(travelers_from_trip=True))
        self.c.execute(SegmentTraveler.__table__.delete().where(SegmentTraveler.segment_id.in_([shared["id"], solo["id"]])))
        self.c.orm.expire_all()
        self.delete()
        self.assertIn(shared["id"], self.segments())
        self.assertNotIn(solo["id"], self.segments())
        self.assertIn(hotel["id"], self.segments())

    def test_a_printed_name_that_is_only_theirs_goes_as_if_it_were_linked(self):
        flight = self.add(self.jane, OUT, None, [{"person_id": self.sid, "name": None}, {"person_id": self.jid, "name": None}])
        printed = self.add(self.jane, BACK, flight["trip_id"], self.on(self.sid))
        alone = self.add(self.jane, {**BACK, "start_local": "2026-06-08T18:00", "end_local": "2026-06-08T21:05"}, flight["trip_id"], self.on(self.sid))
        rows = [(printed["id"], "DOE/JANE MS", "4C"), (printed["id"], "Rob Example", "4D"), (alone["id"], "Jane Doe", None)]
        self.c.execute(SegmentTraveler.__table__.delete().where(SegmentTraveler.segment_id.in_([printed["id"], alone["id"]])))
        for segment_id, name, seat in rows:
            self.c.execute(insert(SegmentTraveler).values(segment_id=segment_id, person_id=None, name=name, seat=seat))
        self.assertEqual(people.match_name(self.c, "DOE/JANE MS"), self.jid)
        self.delete()
        self.assertEqual(self.segments(), {flight["id"], printed["id"]})
        self.assertEqual(self.travelers(printed["id"]), [(None, "Rob Example", "4D")])

    def printed_on(self, segment_id, *rows):
        self.c.execute(SegmentTraveler.__table__.delete().where(SegmentTraveler.segment_id == segment_id))
        for person_id, name, seat in rows:
            self.c.execute(insert(SegmentTraveler).values(segment_id=segment_id, person_id=person_id, name=name, seat=seat))
        self.c.orm.expire_all()

    def test_a_booking_that_prints_only_their_name_on_a_trip_they_cant_see_stays_without_it(self):
        flight = self.add(self.sam, {**OUT, "details": {"flight_number": "EX 101", "seat": "4C", "seat_position": "window"}}, None, self.on(self.sid))
        stay = self.add(self.sam, HOTEL, flight["trip_id"], self.on(self.sid))
        people.add_alias(self.c, self.jid, "DOE/J MARIE")
        self.c.execute(update(Segment).where(Segment.id == stay["id"]).values(travelers_from_trip=False))
        self.printed_on(flight["id"], (None, "DOE/J MARIE", "4C"))
        self.printed_on(stay["id"], (None, "DOE/J MARIE", None))
        self.c.execute(TripPerson.__table__.delete().where(TripPerson.trip_id == flight["trip_id"]))
        self.assertEqual(people.match_name(self.c, "DOE/J MARIE"), self.jid)
        self.assertEqual(visibility.visible_trips(self.c, self.jane), [])
        seen = account.preview(self.c, "u-jane")
        self.assertEqual((seen["deleted_trips"], seen["kept_trips"], seen["deleted_bookings"]), ([], 0, 0))
        self.delete()
        self.assertEqual((self.all_trips(), self.segments()), ({flight["trip_id"]}, {flight["id"], stay["id"]}))
        self.assertEqual((self.travelers(flight["id"]), self.travelers(stay["id"])), ([], []))
        [shown] = trips.listing(self.c, self.sam)
        self.assertEqual([s["id"] for s in shown["segments"]], [flight["id"], stay["id"]])
        self.assertEqual(shown["segments"][0]["details"], {"flight_number": "EX 101"})
        self.assertFalse(self.c.orm.get(Segment, stay["id"]).travelers_from_trip)

    def test_a_trip_they_were_taken_off_keeps_every_booking_that_still_names_them(self):
        flight = self.add(self.sam, OUT, None, self.on(self.sid))
        trip = flight["trip_id"]
        self.printed_on(flight["id"], (self.jid, None, "4C"))
        self.c.execute(update(Segment).where(Segment.id == flight["id"]).values(booked_by=self.jid))
        self.c.execute(insert(SegmentRecipient).values(segment_id=flight["id"], person_id=self.jid))
        self.c.execute(TripPerson.__table__.delete().where(TripPerson.trip_id == trip))
        self.c.execute(insert(TripExclusion).values(trip_id=trip, person_id=self.jid))
        self.c.orm.expire_all()
        self.assertEqual(visibility.visible_trips(self.c, self.jane), [])
        self.assertEqual(account.preview(self.c, "u-jane")["deleted_trips"], [])
        self.delete()
        self.assertEqual((self.all_trips(), self.segments(), self.travelers(flight["id"])), ({trip}, {flight["id"]}, []))
        self.assertEqual([t["id"] for t in trips.listing(self.c, self.sam)], [trip])
        self.assertIsNone(self.c.orm.get(Segment, flight["id"]).booked_by)
        for table in (SegmentRecipient, TripExclusion):
            self.assertEqual(self.c.execute(select(func.count()).select_from(table)).scalar(), 0)

    def test_a_cancelled_trip_that_goes_unnamed_is_one_waypoint_shows_nobody(self):
        shared = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        self.add(self.jane, {**BACK, "status": "cancelled"}, shared["trip_id"], self.on(self.jid))
        gone = self.add(self.jane, {**OUT, **LATER, "status": "cancelled"}, None, self.on(self.jid))
        self.assertNotIn(gone["trip_id"], {t["id"] for v in (self.jane, self.sam) for t in trips.listing(self.c, v)})
        seen = account.preview(self.c, "u-jane")
        self.assertEqual((seen["deleted_trips"], seen["kept_trips"], seen["deleted_bookings"]), ([], 1, 0))
        self.delete()
        self.assertEqual((self.all_trips(), self.segments()), ({shared["trip_id"]}, {shared["id"]}))

    def test_a_printed_name_two_people_share_is_left(self):
        self.c.commit()
        ada = self.third("Jane Doe")
        flight = self.add(self.jane, OUT, None, self.on(self.jid, ada.person_id))
        self.c.execute(insert(SegmentTraveler).values(segment_id=flight["id"], person_id=None, name="Jane Doe", seat=None))
        self.assertIsNone(people.match_name(self.c, "Jane Doe"))
        self.delete()
        self.assertEqual(self.travelers(flight["id"]), [(ada.person_id, None, None), (None, "Jane Doe", None)])

    def test_a_kept_trip_left_with_no_bookings_and_no_people_is_deleted(self):
        booked = self.add(self.sam, OUT, None, self.on(self.jid))
        trips.edit_trip(self.c, self.sam, booked["trip_id"], {"people": [self.jid]}, True)
        self.assertEqual(self.c.orm.get(Trip, booked["trip_id"]).booked_by, self.sid)
        with_people = trips.create_trip(self.c, self.jane, {"name": "Someday", "people": [self.jid, self.sid]}, True)
        self.delete()
        self.assertEqual(self.all_trips(), {with_people["id"]})

    def test_being_taken_off_a_trip_leaves_no_record_and_the_trip_alone(self):
        flight = self.add(self.sam, OUT, None, self.on(self.sid, self.jid))
        trips.edit_segment(self.c, self.sam, flight["id"], {"travelers": self.on(self.sid)})
        trips.edit_trip(self.c, self.sam, flight["trip_id"], {"people": [self.sid]}, True)
        self.assertEqual(trippeople.excluded(self.c, flight["trip_id"]), {self.jid})
        seen = account.preview(self.c, "u-jane")
        self.assertEqual((seen["deleted_trips"], seen["kept_trips"], seen["deleted_bookings"]), ([], 0, 0))
        self.delete()
        self.assertEqual(self.c.execute(select(func.count(TripExclusion.id))).scalar(), 0)
        self.assertEqual([t["id"] for t in trips.listing(self.c, self.sam)], [flight["trip_id"]])

    def test_a_later_email_for_a_kept_booking_doesnt_bring_the_name_back(self):
        fields = {**OUT, "confirmation": "QZXW7413", "provider": "Example Air", "details": {"flight_number": "EX 101"}}
        flight = self.add(self.jane, fields, None, self.on(self.jid, self.sid))
        self.delete()
        printed = [{"person_id": None, "name": "Jane Doe"}, {"person_id": None, "name": "Sam Doe"}]
        trips.merge_email_segment(self.c, self.sam, {**fields, "details": {"flight_number": "EX 101", "terminal": "4"}, "travelers": printed})
        self.assertEqual(self.travelers(flight["id"]), [(self.sid, None, None)])
        self.assertEqual(trips.decode_details(self.c.orm.get(Segment, flight["id"]).details)["terminal"], "4")

    def test_a_seat_written_on_the_booking_goes_when_it_can_only_be_theirs(self):
        cases = [("12A", "12A", "12B", None), ("12A, 12B", "12A", "12B", "12B"), ("12A", None, "12B", None), ("12A", None, None, "12A"),
                 ("14F", "12A", None, "14F"), ("12b", "12A", "12B", "12b")]
        for n, (written, mine, theirs, left) in enumerate(cases):
            with self.subTest(written=written, mine=mine, theirs=theirs):
                others = {theirs}
                got = account._without_seat({"seat": written, "terminal": "4"}, {mine} if mine else set(), others)
                self.assertEqual((got.get("seat"), got["terminal"]), (left, "4"), n)
        self.assertEqual(account._without_seat({"seat_position": "window"}, {"12A"}, {"12B"}), {})
        self.assertEqual(account._without_seat({"seat_position": "window"}, set(), {"12B"}), {"seat_position": "window"})

    def test_the_confirmation_must_match_what_the_preview_showed(self):
        self.add(self.jane, OUT, None, self.on(self.jid))
        seen = account.preview(self.c, "u-jane")
        late = self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid))
        self.c.commit()
        with self.assertRaises(account.Changed):
            account.delete_account(self.c, "u-jane", seen["snapshot"])
        self.c.rollback()
        self.assertIn(late["trip_id"], self.all_trips())
        self.assertIsNotNone(people.person_for_sub(self.c, "u-jane"))

    def test_the_preview_changes_nothing_and_names_only_trips_the_person_sees(self):
        hidden = self.add(self.sam, OUT, None, self.on(self.sid, self.jid))
        trips.edit_segment(self.c, self.sam, hidden["id"], {"travelers": self.on(self.sid)})
        trips.edit_trip(self.c, self.sam, hidden["trip_id"], {"people": [self.sid], "name": "Canary Surprise Party"}, True)
        mine = self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid))
        self.c.commit()
        seen = account.preview(self.c, "u-jane")
        self.assertEqual(self.c.orm.dirty, self.c.orm.dirty.__class__())
        self.assertEqual([t["id"] for t in seen["deleted_trips"]], [mine["trip_id"]])
        self.assertNotIn("Canary Surprise Party", json.dumps(seen))
        self.assertEqual(self.all_trips(), {hidden["trip_id"], mine["trip_id"]})

    def test_every_kept_trip_is_one_another_member_still_sees_and_nobody_loses_anything_else(self):
        self.third()
        self.c.commit()
        ids = {"jane": self.jid, "sam": self.sid, "ada": people.person_for_sub(self.c, "u-ada"), "mia": self.mia, "joan": self.joan}
        everyone = list(ids.values())
        for seed in range(6):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                self.c.rollback()
                self.random_household(rng, everyone)
                others = [Viewer(ids["sam"]), Viewer(ids["ada"])]
                before = {v.person_id: {t.id for t in visibility.visible_trips(self.c, v)} for v in others}
                hers = {t.id for t in visibility.visible_trips(self.c, self.jane)}
                listed = {t["id"] for t in trips.listing(self.c, self.jane)}
                shown_to_someone = listed | {t["id"] for v in others for t in trips.listing(self.c, v)}
                every, bookings = self.all_trips(), {s.id: (s.trip_id, s.status) for s in self.c.orm.scalars(select(Segment)).all()}
                reach = {trip_id: self.reach(trip_id, others) for trip_id in hers | {t for v in before.values() for t in v}}
                unseen_names = [t for t in self.c.orm.scalars(select(SegmentTraveler)).all()
                                if self.who(t.person_id, t.name) == self.jid and bookings[t.segment_id][0] not in hers]
                self.assertGreater(len(unseen_names), 2)
                seen = account.preview(self.c, "u-jane")
                account.delete_account(self.c, "u-jane", seen["snapshot"])
                self.c.orm.expire_all()
                after = {v.person_id: {t.id for t in visibility.visible_trips(self.c, v)} for v in others}
                kept, left = self.all_trips(), self.segments()
                for viewer in others:
                    self.assertLessEqual(after[viewer.person_id], before[viewer.person_id])
                self.assertEqual(kept & set(reach), {t for t, stays in reach.items() if stays})
                self.assertGreater(len(kept & set(reach)), 3)
                self.assertGreater(len(set(reach) - kept), 3)
                self.assertEqual({t for v in after.values() for t in v}, kept & set(reach))
                gone = every - kept
                lost = [(trip_id, status) for segment_id, (trip_id, status) in bookings.items() if segment_id not in left]
                self.assertLessEqual(gone | {trip_id for trip_id, _ in lost}, hers)
                self.assertEqual({t["id"] for t in seen["deleted_trips"]}, gone & listed)
                self.assertEqual((gone - listed) & shown_to_someone, set())
                self.assertEqual(seen["kept_trips"], len(listed - gone))
                self.assertEqual(seen["deleted_bookings"], sum(1 for trip_id, status in lost if trip_id in kept and status != "cancelled"))
                self.assertEqual([t.name for t in self.c.orm.scalars(select(SegmentTraveler)).all() if t.name == "DOE/JANE MS"], [])

    def random_household(self, rng, everyone):
        self.c.execute(Trip.__table__.delete())
        for n in range(80):
            booker = rng.choice([*everyone, None])
            trip = int(self.c.execute(insert(Trip).values(name=f"Trip {n}", booked_by=booker, auto=rng.random() < 0.5)).lastrowid)
            named = set(rng.sample(everyone, rng.randint(0, 2)))
            for k in range(rng.randint(0, 3)):
                kind = rng.choice(["flight", "train", "hotel", "car"])
                follows = rng.random() < 0.3
                status = "cancelled" if rng.random() < 0.2 else "confirmed"
                segment = int(self.c.execute(insert(Segment).values(trip_id=trip, kind=kind, start_local=f"2026-06-0{k + 1}T10:00", end_local=f"2026-06-0{k + 1}T12:00",
                                                                    start_zone="UTC", end_zone="UTC", status=status, source="manual", check_times=False,
                                                                    booked_by=rng.choice([*everyone, None, None]), travelers_from_trip=follows)).lastrowid)
                aboard = [] if follows else rng.sample(everyone, rng.randint(0, 2))
                named |= set(aboard)
                printed = [] if follows else [name for name in ("DOE/JANE MS", "Rob Example") if rng.random() < 0.2]
                for person, name in [*((p, None) for p in aboard), *((None, name) for name in printed)]:
                    self.c.execute(insert(SegmentTraveler).values(segment_id=segment, person_id=person, name=name, seat=None))
                if rng.random() < 0.3:
                    self.c.execute(insert(SegmentRecipient).values(segment_id=segment, person_id=rng.choice(everyone)))
                if rng.random() < 0.2:
                    self.c.execute(insert(SegmentExclusion).values(segment_id=segment, person_id=rng.choice(everyone)))
            for person in everyone:
                if rng.random() < 0.15:
                    self.c.execute(insert(TripExclusion).values(trip_id=trip, person_id=person))
                elif person in named:
                    self.c.execute(insert(TripPerson).values(trip_id=trip, person_id=person))
        self.c.orm.expire_all()

    def who(self, person_id, name):
        return person_id if person_id is not None else self.jid if name == "DOE/JANE MS" else name

    def reach(self, trip_id, others):
        if visibility.visible_trip(self.c, self.jane, trip_id) is None:
            return True
        point = self.c.orm.begin_nested()
        try:
            left = [p for p in self.aboard(trip_id) if p != self.jid]
            for seg in self.c.orm.scalars(select(Segment).where(Segment.trip_id == trip_id)).all():
                named = {self.who(t["person_id"], t["name"]) for t in trips.effective_travelers(self.c, seg)}
                if named == {self.jid} and seg.kind not in trips.SHARED_KINDS:
                    self.c.orm.delete(seg)
            self.c.orm.flush()
            empty = not left and self.c.execute(select(func.count(Segment.id)).where(Segment.trip_id == trip_id)).scalar() == 0
            return not empty and any(visibility.visible_trip(self.c, v, trip_id) is not None for v in others)
        finally:
            point.rollback()
            self.c.orm.expire_all()


class EverythingElseTests(Deletion):
    def test_every_column_that_can_name_a_person_is_covered(self):
        sub, trip = "u-jane", self.add(self.sam, OUT, None, self.on(self.sid, self.jid))
        self.seed(sub, self.jid, trip["trip_id"], trip["id"])
        self.c.commit()
        columns = personal_columns()
        missing = [f"{c.table.name}.{c.name}" for c in columns if not self.holding(c, sub, self.jid)]
        self.assertEqual(missing, [], "a new column can name a person: seed it here, make waypoint/domain/account.py delete or clear it, "
                                      "or list it in NOT_A_PERSON when it never does")
        self.delete()
        left = [f"{c.table.name}.{c.name}" for c in columns if self.holding(c, sub, self.jid)]
        self.assertEqual(left, [])
        self.assertEqual(found_in_database(self.path, ("u-jane", "Jane Doe")), [])
        self.assertEqual(self.all_trips(), {trip["trip_id"], self.elsewhere})
        for table in (Mailbox, ReviewItem, StoredMessage, ScannedMessage, OAuthCode, OAuthToken, OAuthConsent, AuthSession, LoyaltyId):
            self.assertEqual(self.c.execute(select(func.count()).select_from(table)).scalar(), 0, table.__name__)

    def test_the_columns_left_out_never_hold_a_person(self):
        known = {f"{t.name}.{c.name}" for t in schema.metadata.sorted_tables for c in t.columns}
        self.assertLessEqual(NOT_A_PERSON, known)

    def holding(self, column, sub, person_id) -> int:
        value = person_id if column.type.python_type is int else sub
        return int(self.c.execute(select(func.count()).select_from(column.table).where(column == value)).scalar())

    def seed(self, sub, person_id, trip_id, segment_id):
        add = self.c.execute
        add(update(Trip).where(Trip.id == trip_id).values(booked_by=person_id))
        add(update(Segment).where(Segment.id == segment_id).values(booked_by=person_id))
        add(insert(SegmentRecipient).values(segment_id=segment_id, person_id=person_id))
        elsewhere = self.add(self.sam, {**OUT, **ELSEWHERE}, None, self.on(self.sid))
        add(insert(TripExclusion).values(trip_id=elsewhere["trip_id"], person_id=person_id))
        add(insert(SegmentExclusion).values(segment_id=elsewhere["id"], person_id=person_id))
        self.elsewhere = elsewhere["trip_id"]
        add(insert(LoyaltyId).values(person_id=person_id, kind="airline", program="Example Miles", number=secretbox.encrypt("88120937")))
        add(insert(OAuthClient).values(id="wpc_test", name="An assistant", redirect_uris="[]", auth_method="none", created=1.0))
        grant = int(add(insert(OAuthGrant).values(client_id="wpc_test", sub=sub, email="u-jane@example.com", scope="read", resource="https://w/mcp", created=1.0)).lastrowid)
        add(insert(OAuthCode).values(code_hash="code", client_id="wpc_test", grant_id=grant, redirect_uri="x", code_challenge="x", resource="x", created=1.0))
        add(insert(OAuthToken).values(token_hash="tok", kind="access", grant_id=grant, created=1.0, expires=9e9))
        add(insert(OAuthConsent).values(token_hash="ask", params=json.dumps({"sub": sub, "scope": "read"}), created=1.0))
        add(insert(AuthSession).values(token_hash="web", sub=sub, email="u-jane@example.com", name="Jane Doe", created=1.0, expires=9e9))
        add(insert(AuthSession).values(token_hash="app", sub=sub, email="u-jane@example.com", name="Jane Doe", created=1.0, expires=9e9, grant_id=grant))
        self.box = self.mailbox(sub)
        self.stored(self.box, "m1", segment_id)
        add(insert(ReviewItem).values(mailbox_id=self.box, message_id="m2", sender_domain="air.example", reason="broken", created=1.0))
        self.stored(self.box, "m2")
        add(insert(ScannedMessage).values(mailbox_id=self.box, message_id="m1", outcome="booking", scanned=1.0))
        add(insert(MailboxPending).values(state="s", owner_sub=sub, verifier="v", created=1.0))
        add(insert(PushDevice).values(owner_sub=sub, endpoint="https://push.example.com/1", p256dh="k", auth="a", created=1.0))
        add(insert(AppDevice).values(owner_sub=sub, token="ab" * 32, environment="production", created=1.0))
        add(insert(NtfyDestination).values(owner_sub=sub, server="https://ntfy.sh", topic=secretbox.encrypt("topic"), created=1.0))
        add(insert(ReminderPrefs).values(owner_sub=sub, check_in=True, day_of=True))
        add(insert(ReminderSent).values(owner_sub=sub, kind="review", ref="1/m2", sent=1.0))
        add(insert(CalendarFeed).values(owner_sub=sub, key_hash="feed", created=1.0))
        mine, mias = source_row(person_id, sub), source_row(self.mia, sub)
        sams = source_row(self.sid, "u-sam")
        self.c.orm.add_all([mine, mias, sams])
        self.c.orm.flush()
        self.libraries = {"mine": mine.id, "mias": mias.id, "sams": sams.id}
        for library in self.libraries.values():
            self.c.orm.add(photo_row(library, trip_id, "2026-06-02T12:00"))
            db.set_setting(self.c, f"{settings_keys.PHOTOS_LAST_RELIST}:{library}", "1")
        self.c.orm.add_all([grant_row(person_id, trip_id, "trip", None, sub), grant_row(self.sid, trip_id, "trip", None, "u-sam"),
                            PhotoExclusion(person_id=person_id, asset_id="asset", trip_id=trip_id, created=1.0),
                            PhotoSharingPrefs(person_id=person_id, default_scope="only_me", share_all=True, set_by=sub, share_all_since=1.0, steward_sub=None),
                            PhotoSharingPrefs(person_id=self.mia, default_scope="only_me", share_all=True, set_by=sub, share_all_since=1.0, steward_sub=sub)])
        self.c.orm.flush()

    def test_other_peoples_photos_grants_and_settings_stay(self):
        trip = self.add(self.sam, OUT, None, self.on(self.sid, self.jid, self.mia))
        self.seed("u-jane", self.jid, trip["trip_id"], trip["id"])
        self.c.orm.add_all([grant_row(self.mia, trip["trip_id"], "trip", None, "u-jane"), grant_row(self.joan, trip["trip_id"], "only_me", 5.0, "u-jane")])
        self.c.orm.flush()
        self.delete()
        self.assertEqual(self.c.execute(select(PhotoSource.id)).scalars(), [self.libraries["sams"]])
        self.assertEqual(self.c.execute(select(Photo.source_id)).scalars(), [self.libraries["sams"]])
        self.assertEqual([(g.person_id, g.granted_by) for g in self.c.orm.scalars(select(PhotoGrant)).all()], [(self.sid, "u-sam")])
        self.assertEqual(self.c.execute(select(func.count()).select_from(PhotoExclusion)).scalar(), 0)
        prefs = self.c.orm.get(PhotoSharingPrefs, self.mia)
        self.assertEqual((prefs.share_all, prefs.share_all_since, prefs.set_by, prefs.steward_sub), (False, None, None, None))
        self.assertIsNone(self.c.orm.get(PhotoSharingPrefs, self.jid))
        kept = [k for k in self.c.execute(select(Setting.key)).scalars() if k.startswith(settings_keys.PHOTOS_LAST_RELIST)]
        self.assertEqual(kept, [f"{settings_keys.PHOTOS_LAST_RELIST}:{self.libraries['sams']}"])

    def test_the_emails_and_gate_code_from_their_mailbox_go_and_the_other_members_stay(self):
        lot = self.add(self.jane, PARKING, self.add(self.jane, OUT, None, self.on(self.jid, self.sid))["trip_id"])
        theirs, sams = self.mailbox("u-jane"), self.mailbox("u-sam", "sam@gmail.example", "token-of-sams-mailbox")
        self.stored(theirs, "m1", lot["id"])
        self.stored(sams, "m2", lot["id"])
        self.assertTrue(gate_codes.offer(self.c, lot["id"], theirs, [PICTURE], "2026-05-01", 1.0))
        done = self.delete()
        self.assertEqual((done.mail.mailbox_ids, done.mail.tokens), ((theirs,), ("refresh-token-of-a-mailbox",)))
        self.assertNotIn("refresh-token", repr(done))
        self.assertEqual(self.c.execute(select(StoredMessage.message_id)).scalars(), ["m2"])
        self.assertEqual(self.c.execute(select(func.count()).select_from(SegmentCode)).scalar(), 0)
        self.assertEqual(self.c.execute(select(Mailbox.id)).scalars(), [sams])

    def test_an_email_of_the_other_member_kept_only_for_a_deleted_booking_goes_with_it(self):
        both = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        alone = self.add(self.jane, BACK, both["trip_id"], self.on(self.jid))
        self.stored(self.mailbox("u-sam"), "m2", alone["id"])
        self.delete()
        self.assertEqual(self.c.execute(select(func.count()).select_from(StoredMessage)).scalar(), 0)

    def test_what_a_phone_said_about_their_flights_goes_and_the_others_stay(self):
        both = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        alone = self.add(self.jane, BACK, both["trip_id"], self.on(self.jid))
        mine = self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid))
        for seg in (both, alone, mine):
            self.c.execute(insert(FlightArrival).values(segment_id=seg["id"], flight_number="EX101", date="2026-06-01", seen_at=1.0))
        self.delete()
        self.assertEqual(self.c.execute(select(FlightArrival.segment_id)).scalars(), [both["id"]])

    def test_the_other_members_things_are_untouched(self):
        self.c.execute(insert(AuthSession).values(token_hash="sams", sub="u-sam", email="u-sam@example.com", name="Sam Doe", created=1.0, expires=9e9))
        reminders.new_feed_key(self.c, "u-sam", 1.0)
        reminders.set_prefs(self.c, "u-sam", {"check_in": False, "day_of": True, "review": True})
        self.c.execute(insert(LoyaltyId).values(person_id=self.sid, kind="airline", program="Example Miles", number=secretbox.encrypt("55500011")))
        box = self.mailbox("u-sam")
        solo = self.add(self.sam, {**OUT, **LATER}, None, self.on(self.sid))
        db.set_setting(self.c, settings_keys.HOME, "{}")
        db.set_setting(self.c, settings_keys.SHOW_COSTS, "1")
        before = trips.get(self.c, self.sam, solo["trip_id"])
        self.delete()
        self.assertEqual(trips.get(self.c, self.sam, solo["trip_id"]), before)
        self.assertEqual(self.c.execute(select(AuthSession.token_hash)).scalars(), ["sams"])
        self.assertTrue(reminders.feed_on(self.c, "u-sam"))
        self.assertFalse(reminders.prefs(self.c, "u-sam")["check_in"])
        self.assertEqual(self.c.execute(select(Mailbox.id)).scalars(), [box])
        self.assertEqual(self.c.execute(select(LoyaltyId.person_id)).scalars(), [self.sid])
        self.assertEqual((db.get_setting(self.c, settings_keys.HOME), db.get_setting(self.c, settings_keys.SHOW_COSTS)), ("{}", "1"))

    def test_signing_in_again_makes_a_new_empty_account(self):
        shared = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        self.delete()
        oidc.remember_user(self.c, "u-jane", "u-jane@example.com", "Jane Doe", None)
        again = Viewer(people.person_for_sub(self.c, "u-jane"))
        self.assertNotIn(again.person_id, (None, self.jid))
        self.assertEqual(trips.listing(self.c, again), [])
        self.assertIsNone(visibility.visible_trip(self.c, again, shared["trip_id"]))
        self.assertEqual(account.preview(self.c, "u-jane")["kept_trips"], 0)


class LastMemberTests(Deletion):
    def setUp(self):
        super().setUp()
        self.delete("u-sam")

    def test_deleting_the_last_account_deletes_the_household(self):
        flight = self.add(self.jane, {**OUT, "details": {"flight_number": "EX 101"}}, None, self.on(self.jid, self.mia))
        orphan = int(self.c.execute(insert(Trip).values(name="Left over from before", auto=False)).lastrowid)
        self.c.execute(insert(LoyaltyId).values(person_id=self.mia, kind="airline", program="Example Miles", number=secretbox.encrypt("55500011")))
        stray = self.mailbox("local", "old@gmail.example", "token-from-before-sign-in")
        self.c.execute(insert(FlightStatus).values(flight_number="EX101", date="2026-06-01", state="landed", fetched_at=1.0))
        self.c.execute(insert(FlightArrival).values(segment_id=999, flight_number="EX101", date="2026-06-01", seen_at=1.0))
        self.c.execute(insert(LoungeCorrection).values(iata="ORD", name_key="club", terminal_key="1", networks="[]"))
        self.c.execute(insert(FlightAlert).values([{"flight_number": "EX101", "date": "2026-06-01", "subscription_id": "sub-1", "subscribed_at": 1.0},
                                                   {"flight_number": "EX102", "date": "2026-06-01", "subscription_id": None, "subscribed_at": None}]))
        for key in sorted(settings_keys.HOUSEHOLD | settings_keys.SERVER):
            db.set_setting(self.c, key, f"value of {key}")
        self.c.commit()
        seen = account.preview(self.c, "u-jane")
        self.assertEqual((seen["last_member"], [t["id"] for t in seen["deleted_trips"]], seen["kept_trips"]), (True, [flight["trip_id"]], 0))
        done = self.delete()
        self.assertEqual((done.last_member, done.trips, done.mail.mailbox_ids), (True, 2, (stray,)))
        self.assertNotIn(orphan, self.all_trips())
        for table in (Trip, Segment, Person, User, LoyaltyId, Mailbox, FlightStatus, FlightArrival, LoungeCorrection):
            self.assertEqual(self.c.execute(select(func.count()).select_from(table)).scalar(), 0, table.__name__)
        self.assertEqual(set(self.c.execute(select(Setting.key)).scalars()), settings_keys.SERVER)
        self.assertEqual(self.c.execute(select(FlightAlert.subscription_id)).scalars(), ["sub-1"])
        self.assertEqual(found_in_database(self.path, ("Mia Doe", "Grandma Joan", "Jane Doe", "u-jane")), [])

    def test_a_saved_ollama_or_searxng_address_goes_and_one_set_on_the_server_stays(self):
        saved = {settings_keys.AI_OLLAMA_URL: "http://ollama-saved.example", settings_keys.AI_OLLAMA_MODEL: "saved-model",
                 settings_keys.LOUNGES_SEARXNG_URL: "http://searxng-saved.example"}
        for setting, value in saved.items():
            db.set_setting(self.c, setting, value)
        with mock.patch.dict(os.environ, dict.fromkeys(map(settings_keys.SUPPLIED_BY.__getitem__, saved), "")):
            self.assertEqual({setting: ai.on_server(self.c, setting).value for setting in saved}, saved)
            self.delete()
            self.assertEqual({setting: ai.on_server(self.c, setting).value for setting in saved}, dict.fromkeys(saved))
            self.assertIsNone(ai.mail_config(self.c))
        with mock.patch.dict(os.environ, {"WAYPOINT_OLLAMA_URL": "http://ollama-given.example", "WAYPOINT_OLLAMA_MODEL": "given-model"}):
            self.assertEqual(ai.mail_config(self.c), ai.Config("given-model", "http://ollama-given.example"))

    def test_the_next_sign_in_starts_with_an_empty_waypoint(self):
        self.add(self.jane, OUT, None, self.on(self.jid, self.mia))
        self.delete()
        oidc.remember_user(self.c, "u-new", "u-new@example.com", "New Person", None)
        me = Viewer(people.person_for_sub(self.c, "u-new"))
        self.assertEqual((trips.listing(self.c, me), [p["display_name"] for p in people.everyone(self.c)]), ([], ["New Person"]))

    def test_someone_signed_in_before_their_record_was_kept_still_counts_as_another_member(self):
        self.c.execute(insert(AuthSession).values(token_hash="old", sub="u-old", email="u-old@example.com", name="Old", created=1.0, expires=time.time() + 600))
        self.assertFalse(account.preview(self.c, "u-jane")["last_member"])
        self.c.execute(update(AuthSession).values(expires=1.0))
        self.assertTrue(account.preview(self.c, "u-jane")["last_member"])

    def test_someone_who_signs_in_meanwhile_keeps_their_account(self):
        self.add(self.jane, OUT, None, self.on(self.jid))
        self.c.commit()
        seen, real = account.preview(self.c, "u-jane"), account._take_off

        def signs_in(conn, plan):
            with db.session(self.path) as other:
                oidc.remember_user(other, "u-new", "u-new@example.com", "New Person", None)
                other.execute(insert(AuthSession).values(token_hash="new", sub="u-new", email="u-new@example.com", name="New Person", created=1.0, expires=9e9))
            real(conn, plan)

        with mock.patch.object(account, "_take_off", signs_in):
            account.delete_account(self.c, "u-jane", seen["snapshot"])
        self.c.commit()
        self.assertEqual(self.c.execute(select(User.sub)).scalars(), ["u-new"])
        self.assertEqual([p["display_name"] for p in people.everyone(self.c)], ["New Person"])
        self.assertEqual(self.all_trips(), set())


class AllOrNothingTests(Deletion):
    def test_a_failure_halfway_leaves_everything_as_it_was(self):
        flight = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        self.add(self.jane, {**OUT, **ELSEWHERE}, None, self.on(self.jid))
        box = self.mailbox("u-jane")
        self.c.commit()
        seen = account.preview(self.c, "u-jane")
        rows = self.counted()
        for step in ("_forget_sign_in", "_take_off", "_delete_trips"):
            with self.subTest(step=step), mock.patch.object(account, step, side_effect=RuntimeError("halfway")):
                with self.assertRaises(RuntimeError), db.session(self.path) as conn:
                    account.delete_account(conn, "u-jane", seen["snapshot"])
                self.c.orm.expire_all()
                self.assertEqual(self.counted(), rows)
        with mock.patch.object(stored_mail, "prune", side_effect=RuntimeError("late")), self.assertRaises(RuntimeError), db.session(self.path) as conn:
            account.delete_account(conn, "u-jane", seen["snapshot"])
        self.c.orm.expire_all()
        self.assertEqual(self.counted(), rows)
        self.assertEqual(self.travelers(flight["id"]), [(self.jid, None, None), (self.sid, None, None)])
        self.assertEqual(self.c.execute(select(Mailbox.id)).scalars(), [box])

    def counted(self):
        return {t.name: self.c.execute(select(func.count()).select_from(t)).scalar() for t in schema.metadata.sorted_tables if t.name != "settings"}

    def test_a_trip_someone_is_changing_makes_the_deletion_give_up_and_delete_nothing(self):
        flight = self.add(self.jane, OUT, None, self.on(self.jid, self.sid))
        self.c.commit()
        seen = account.preview(self.c, "u-jane")
        self.c.commit()
        with mock.patch.object(account, "LOCK_WAIT", "150ms"), db.session(self.path) as busy:
            photogrants.lock_trips(busy, [flight["trip_id"]])
            with self.assertRaises(Exception) as caught, db.session(self.path) as conn:
                account.delete_account(conn, "u-jane", seen["snapshot"])
            self.assertTrue(db.is_busy(caught.exception))
        self.assertIsNotNone(people.person_for_sub(self.c, "u-jane"))
        self.assertEqual(self.aboard(flight["trip_id"]), [self.jid, self.sid])

    def test_the_wait_for_a_lock_ends_with_the_deletion(self):
        self.delete()
        self.assertEqual(self.c.execute(select(func.current_setting("lock_timeout"))).scalar(), "0")


class RecreatingNothingTests(Deletion):
    env = {"OIDC_ISSUER": "https://idp.example.com", "OIDC_CLIENT_ID": "waypoint", "OIDC_ALLOWED_EMAILS": "u-jane@example.com,u-sam@example.com"}

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict("os.environ", self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_account_exists_until_it_is_deleted(self):
        self.assertTrue(all(oidc.has_account(self.c, sub) for sub in ("u-jane", "u-sam", None, "local")))
        self.delete()
        self.assertEqual([oidc.has_account(self.c, sub) for sub in ("u-jane", "u-sam", None, "local")], [False, True, True, True])
        with self.assertRaises(oidc.AccountGone):
            oidc.require_account(self.c, "u-jane")
        with mock.patch.dict("os.environ", {"OIDC_ISSUER": ""}):
            self.assertTrue(oidc.has_account(self.c, "u-jane"))

    def test_a_second_deletion_of_the_same_account_finds_nobody_and_touches_nothing(self):
        self.add(self.sam, OUT, None, self.on(self.sid))
        seen = account.preview(self.c, "u-jane")
        self.delete()
        with self.assertRaises(oidc.AccountGone):
            account.delete_account(self.c, "u-jane", seen["snapshot"])
        self.c.rollback()
        self.assertEqual(len(self.all_trips()), 1)

    def test_a_reminder_run_under_way_records_nothing_for_them(self):
        self.delete()
        with no_leaks(self, "u-jane@example.com"):
            reminders._record(self.c, "u-jane", "review", "1/m1", 1.0)
            reminders._record(self.c, "u-sam", "review", "1/m1", 1.0)
        self.assertEqual(self.c.execute(select(ReminderSent.owner_sub)).scalars(), ["u-sam"])

    def test_a_gmail_connection_that_finishes_afterwards_is_refused_and_revoked(self):
        self.c.execute(insert(MailboxPending).values(state="state-1", owner_sub="u-jane", verifier="v", created=time.time()))
        revoked = []

        def post(url, data):
            if url == gmail.HOSTS.revoke:
                revoked.append(data["token"])
                return {}
            return {"refresh_token": "canary-refresh-token", "access_token": "a", "scope": gmail.SCOPE}

        def profile(_url, _token):
            self.delete()
            return {"emailAddress": "jane@gmail.example", "historyId": "1"}

        with mock.patch.dict("os.environ", {"GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "secret"}), mock.patch.object(gmail, "_post", post), \
                mock.patch.object(gmail, "_get", profile), self.assertRaises(gmail.Refused):
            gmail.finish(self.c, "u-jane", {"state": "state-1", "code": "c"}, "https://w/callback")
        self.assertEqual(revoked, ["canary-refresh-token"])
        self.assertEqual(self.c.execute(select(func.count()).select_from(Mailbox)).scalar(), 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
