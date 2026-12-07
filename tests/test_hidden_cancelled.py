import json
import unittest
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, insert, select

from tests.privacy import no_leaks
from tests.test_trips import BACK, HOTEL, OUT, Household, RouteCase
from waypoint.domain import offline, reminders, trips
from waypoint.domain.mail import review
from waypoint.server import mcp_access, mcp_http, mcp_server
from waypoint.storage import db, secretbox, stored_mail
from waypoint.storage.models import FlightStatus, Mailbox, Segment, SegmentTraveler, Trip

NOW = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
CANARY = "CANCELLED-CANARY-Q7M2"
NUMBERED = {**OUT, "confirmation": "ZZ4PQ1", "details": {"flight_number": "EX 101"}}


def segment_ids(trip):
    return sorted(s["id"] for s in trip["segments"])


class HiddenInTheDomain(Household):
    def setUp(self):
        super().setUp()
        self.out = self.add(self.jane, OUT, travelers=self.on(self.jane.person_id))
        self.back = self.add(self.jane, {**BACK, "status": "changed"}, self.out["trip_id"])
        self.stay = self.add(self.jane, {**HOTEL, "status": "cancelled", "confirmation": CANARY}, self.out["trip_id"])
        self.trip_id = self.out["trip_id"]

    def cancel(self, *segs):
        for seg in segs:
            trips.edit_segment(self.c, self.jane, seg["id"], {"status": "cancelled"})

    def stored(self):
        return {s.id: s.status for s in self.c.orm.scalars(select(Segment)).all()}

    def test_a_cancelled_booking_is_left_out_of_the_trip_the_list_and_its_own_page(self):
        trip = trips.get(self.c, self.jane, self.trip_id)
        assert trip
        self.assertEqual(segment_ids(trip), sorted([self.out["id"], self.back["id"]]))
        [listed] = trips.listing(self.c, self.jane)
        self.assertEqual(segment_ids(listed), segment_ids(trip))
        self.assertIsNone(trips.get_segment(self.c, self.jane, self.stay["id"]))
        self.assertIsNotNone(trips.get_segment(self.c, self.jane, self.back["id"]))
        self.assertEqual(trip["costs"]["bookings"], 2)

    def test_the_cancelled_booking_stays_stored_and_comes_back_when_it_is_no_longer_cancelled(self):
        self.assertEqual(self.stored()[self.stay["id"]], "cancelled")
        trips.edit_segment(self.c, self.jane, self.stay["id"], {"status": "changed"})
        trip = trips.get(self.c, self.jane, self.trip_id)
        assert trip
        self.assertIn(self.stay["id"], segment_ids(trip))

    def test_a_flight_the_airline_cancelled_stays_while_its_booking_is_confirmed(self):
        flight = self.add(self.jane, NUMBERED, self.trip_id)
        self.c.orm.add(FlightStatus(flight_number="EX101", date="2026-06-01", state="cancelled", fetched_at=1.0))
        self.c.orm.flush()
        trip = trips.get(self.c, self.jane, self.trip_id)
        assert trip
        self.assertIn(flight["id"], segment_ids(trip))
        self.assertEqual(next(s for s in trip["segments"] if s["id"] == flight["id"])["status"], "confirmed")

    def test_a_trip_whose_every_booking_is_cancelled_is_left_out_but_kept(self):
        self.cancel(self.out, self.back)
        self.assertEqual(trips.listing(self.c, self.jane), [])
        self.assertIsNone(trips.get(self.c, self.jane, self.trip_id))
        self.assertIsNotNone(self.c.orm.get(Trip, self.trip_id))
        self.assertEqual(self.c.execute(select(func.count()).select_from(Segment)).scalar(), 3)
        trips.edit_segment(self.c, self.jane, self.out["id"], {"status": "confirmed"})
        [back] = trips.listing(self.c, self.jane)
        self.assertEqual(segment_ids(back), [self.out["id"]])

    def test_a_trip_with_notes_stays_when_every_booking_is_cancelled(self):
        trips.edit_trip(self.c, self.jane, self.trip_id, {"notes": "Pack the blue bag"})
        self.cancel(self.out, self.back)
        [kept] = trips.listing(self.c, self.jane)
        self.assertEqual((kept["notes"], kept["segments"]), ("Pack the blue bag", []))
        self.assertIsNotNone(trips.get(self.c, self.jane, self.trip_id))

    def test_a_trip_made_by_hand_or_given_a_destination_stays_when_every_booking_is_cancelled(self):
        mine = trips.create_trip(self.c, self.jane, {"name": "Cabin weekend"})
        inside = self.add(self.jane, {**OUT, "start_local": "2026-08-01T09:00", "end_local": "2026-08-02T07:10"}, mine["id"])
        self.cancel(inside)
        named = self.add(self.jane, {**OUT, "start_local": "2026-09-01T09:00", "end_local": "2026-09-02T07:10", "confirmation": "NAMED1"})
        trips.edit_trip(self.c, self.jane, named["trip_id"], {"destination": "Lisbon"})
        self.cancel(named)
        shown = {t["id"]: t["segments"] for t in trips.listing(self.c, self.jane)}
        self.assertEqual(shown[mine["id"]], [])
        self.assertEqual(shown[named["trip_id"]], [])
        self.assertNotIn(self.trip_id, [t for t, segs in shown.items() if not segs])

    def test_a_trip_with_no_bookings_at_all_is_still_listed(self):
        empty = trips.create_trip(self.c, self.jane, {"name": "Someday"})
        self.assertIn(empty["id"], [t["id"] for t in trips.listing(self.c, self.jane)])

    def test_the_calendar_feed_has_no_event_for_a_cancelled_booking_or_a_trip_of_them(self):
        owner = "u-jane"
        feed = reminders.feed_text(self.c, owner, NOW)
        self.assertEqual(feed.count("BEGIN:VEVENT"), 2)
        self.assertNotIn(CANARY, feed)
        self.assertNotIn("STATUS:CANCELLED", feed)
        self.cancel(self.out, self.back)
        feed = reminders.feed_text(self.c, owner, NOW)
        self.assertEqual(feed.count("BEGIN:VEVENT"), 0)

    def test_the_saved_copy_leaves_out_a_cancelled_booking_and_a_trip_of_them(self):
        today = date.today()
        trip = trips.create_trip(self.c, self.jane, {"name": "Now"})
        trip_id = trip["id"]
        start = today.isoformat()
        end = (today + timedelta(days=2)).isoformat()
        live = self.add(self.jane, {**OUT, "start_local": f"{start}T19:00", "end_local": f"{end}T07:10", "confirmation": "LIVE01"}, trip_id)
        gone = self.add(self.jane, {**HOTEL, "start_local": f"{start}T15:00", "end_local": f"{end}T10:00", "status": "cancelled", "confirmation": CANARY}, trip_id)
        only = self.add(self.jane, {**OUT, "start_local": f"{start}T08:00", "end_local": f"{end}T07:10", "status": "cancelled", "confirmation": "ONLY01"})
        saved = offline.projection(self.c, self.jane, today)["trips"]
        self.assertEqual([s["trip"]["id"] for s in saved], [trip_id])
        self.assertEqual(segment_ids(saved[0]["trip"]), [live["id"]])
        self.assertNotIn(gone["id"], segment_ids(saved[0]["trip"]))
        self.assertNotIn(only["trip_id"], offline.saved_trip_ids(self.c, self.jane, today))
        with no_leaks(self, CANARY):
            self.assertNotIn(CANARY, json.dumps(saved))

    def test_a_traveller_only_named_on_a_cancelled_booking_is_not_asked_about(self):
        pat = [{"person_id": None, "name": "Pat Example"}]
        gone = self.add(self.jane, {**BACK, "start_local": "2026-06-09T11:00", "end_local": "2026-06-09T14:05", "status": "cancelled", "confirmation": "PATGONE"}, self.trip_id, pat)
        self.assertEqual([(t.name, s["id"]) for t, s in trips.unmatched(self.c, self.jane)], [])
        self.assertEqual(trips.unmatched_count(self.c, self.jane), 0)
        trips.edit_segment(self.c, self.jane, gone["id"], {"status": "confirmed"})
        self.assertEqual([(t.name, s["id"]) for t, s in trips.unmatched(self.c, self.jane)], [("Pat Example", gone["id"])])
        self.assertEqual(trips.unmatched_count(self.c, self.jane), 1)

    def test_a_person_whose_only_flight_is_cancelled_can_be_taken_off_the_trip(self):
        trips.edit_segment(self.c, self.jane, self.stay["id"], {"status": "confirmed"})
        self.cancel(self.out, self.back)
        trips.edit_trip(self.c, self.jane, self.trip_id, {"people": [self.jane.person_id, self.sam.person_id]}, True)
        trips.edit_trip(self.c, self.jane, self.trip_id, {"people": [self.sam.person_id]})
        self.assertNotIn(self.jane.person_id, trips.trippeople.of(self.c, [self.trip_id])[self.trip_id])
        rows = self.c.execute(select(func.count()).select_from(SegmentTraveler).where(SegmentTraveler.segment_id.in_([self.out["id"], self.back["id"]]))).scalar()
        self.assertEqual(rows, 0)

    def keep_email(self, message_id, *segment_ids):
        box = self.c.orm.scalar(select(Mailbox.id)) or self.c.execute(
            insert(Mailbox).values(owner_sub="u-jane", address="jane@gmail.example", token=secretbox.encrypt("t"), status="connected", created=1.0)).lastrowid
        stored_mail.put(self.c, int(box), message_id, {"subject": "s", "sender_domain": "air.example", "received": "2026-05-01",
                                                      "text": "t", "html": None, "truncated": False}, 1.0)
        for segment_id in segment_ids:
            stored_mail.link(self.c, segment_id, int(box), message_id)

    def test_emails_kept_only_for_cancelled_bookings_still_count_and_can_be_cleared(self):
        self.keep_email("only-cancelled", self.stay["id"])
        self.keep_email("shared", self.out["id"], self.stay["id"])
        trip = trips.get(self.c, self.jane, self.trip_id)
        assert trip
        self.assertEqual((trip["emails"], trip["can_clear_emails"]), (2, True))
        self.assertEqual(segment_ids(trip), sorted([self.out["id"], self.back["id"]]))
        self.assertEqual(trips.clear_emails(self.c, self.jane, self.trip_id, date(2026, 12, 1), 1.0), 2)

    def test_a_cancelled_booking_is_not_offered_as_a_match_for_an_email(self):
        from tests.test_review_glance import GlanceTests
        box = GlanceTests.box(self, "u-jane", "jane@gmail.example", share=False)
        booking = {"kind": "hotel", "provider": None, "confirmation": "NEW1", "origin": "Harbour Hotel", "destination": None,
                   "start_local": "2026-06-02T15:00", "end_local": "2026-06-08T10:00"}
        review.add(self.c, box, "m1", "x.example", "2026-05-01", "match", 1.0, [(booking, [self.stay["id"], self.back["id"]])])
        [match] = review.matches(self.c, "u-jane", self.jane)
        self.assertEqual([c["segment_id"] for c in match["candidates"]], [self.back["id"]])


class HiddenOverTheApi(RouteCase):
    def setUp(self):
        super().setUp()
        self.out = self.book("ana", OUT)
        self.back = self.book("ana", {**BACK, "status": "changed"}, trip_id=self.out["trip_id"])
        self.stay = self.book("ana", {**HOTEL, "status": "cancelled", "confirmation": CANARY}, trip_id=self.out["trip_id"])
        self.trip_id = self.out["trip_id"]

    def ids(self, trip):
        return sorted(s["id"] for s in trip["segments"])

    def test_the_trip_list_the_trip_and_the_booking_leave_out_a_cancelled_booking(self):
        [listed] = self.ok("ana", "GET", "/api/trips")["trips"]
        trip = self.ok("ana", "GET", f"/api/trips/{self.trip_id}")
        want = sorted([self.out["id"], self.back["id"]])
        self.assertEqual((self.ids(listed), self.ids(trip)), (want, want))
        self.assertEqual(self.call("ana", "GET", f"/api/segments/{self.stay['id']}")[0], 404)
        self.assertEqual(self.call("ana", "GET", f"/api/segments/{self.back['id']}")[0], 200)
        self.assertNotIn(CANARY, json.dumps([listed, trip]))

    def test_a_trip_of_cancelled_bookings_is_not_listed_and_its_page_is_not_found(self):
        for seg in (self.out, self.back):
            self.ok("ana", "POST", f"/api/segments/{seg['id']}", {"status": "cancelled"})
        self.assertEqual(self.ok("ana", "GET", "/api/trips")["trips"], [])
        self.assertEqual(self.call("ana", "GET", f"/api/trips/{self.trip_id}")[0], 404)
        with db.session() as conn:
            self.assertEqual(conn.execute(select(func.count()).select_from(Segment)).scalar(), 3)

    def test_the_saved_copy_has_no_cancelled_booking(self):
        today = date.today()
        start, end = today.isoformat(), (today + timedelta(days=2)).isoformat()
        made = self.ok("ana", "POST", "/api/trips", {"name": "Now", "start_date": start, "end_date": end})
        live = self.book("ana", {**OUT, "start_local": f"{start}T19:00", "end_local": f"{end}T07:10", "confirmation": "LIVE01"}, trip_id=made["id"])
        self.book("ana", {**HOTEL, "start_local": f"{start}T15:00", "end_local": f"{end}T10:00", "status": "cancelled", "confirmation": CANARY}, trip_id=made["id"])
        copy = self.ok("ana", "GET", "/api/offline")
        [saved] = [t for t in copy["trips"] if t["trip"]["id"] == made["id"]]
        self.assertEqual(self.ids(saved["trip"]), [live["id"]])
        self.assertNotIn(CANARY, json.dumps(copy))

    def fetch(self):
        return mcp_http.fetch_for(mcp_access.Access(frozenset({mcp_access.READ}), None, "sub-ana", "ana@example.com"))

    def tool(self, name, args=None):
        return json.loads(mcp_server.call_tool(name, args or {}, self.fetch()))

    def test_the_assistant_tools_do_not_return_a_cancelled_booking(self):
        got = self.tool("get_trip", {"trip_id": self.trip_id})
        self.assertEqual(self.ids(got), sorted([self.out["id"], self.back["id"]]))
        listed = self.tool("list_trips")["trips"]
        self.assertEqual(listed[0]["segments"], {"flight": 2})
        soon = self.tool("upcoming", {"from": "2026-05-01", "days": 90})["segments"]
        self.assertEqual(sorted(s["id"] for s in soon), sorted([self.out["id"], self.back["id"]]))
        self.assertNotIn(CANARY, json.dumps([got, listed, soon]))

    def test_the_assistant_does_not_see_a_trip_of_cancelled_bookings(self):
        for seg in (self.out, self.back, self.stay):
            self.ok("ana", "POST", f"/api/segments/{seg['id']}", {"status": "cancelled"})
        self.assertEqual(self.tool("list_trips")["trips"], [])
        self.assertEqual(self.tool("upcoming", {"from": "2026-05-01", "days": 90})["segments"], [])
        self.assertRaises(mcp_server.ToolError, mcp_server.call_tool, "get_trip", {"trip_id": self.trip_id}, self.fetch())


if __name__ == "__main__":
    unittest.main()
