import unittest
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


from tests.test_trips import Household
from waypoint.domain import nearby, trips
from waypoint.storage.models import Segment


def flight(origin, destination, start, end, number):
    return {"kind": "flight", "origin": origin, "destination": destination, "start_local": start, "end_local": end,
            "details": {"flight_number": number}}


OUT = flight("MSP", "LGA", "2026-12-07T08:05", "2026-12-07T11:30", "DL1234")
BACK = flight("LGA", "MSP", "2026-12-11T14:00", "2026-12-11T16:30", "DL1235")
PARKING = {"kind": "parking", "origin": "Terminal 1 Car Lot", "provider": "MSP Airport Parking", "confirmation": "P1", "start_local": "2026-12-07T05:00",
           "end_local": "2026-12-11T19:00", "start_zone": "America/Chicago",
           "details": {"address": "Terminal 1, 4300 Glumack Drive, St. Paul MN"}}
TODAY = date(2026, 12, 6)


class Nearby(Household):
    def parked(self, who, fields=PARKING):
        got = trips.add_segment(self.c, who, dict(fields), None, source="email")
        assert got is not None
        return got

    def own_trip(self, who, name, *legs):
        trip = trips.create_trip(self.c, who, {"name": name})["id"]
        for leg in legs:
            self.add(who, leg, trip, self.on(who.person_id))
        return trip

    def segment(self, segment_id):
        self.c.orm.expire_all()
        found = self.c.orm.get(Segment, segment_id)
        assert found is not None
        return found


class MatchTests(Nearby):
    def test_a_lot_at_the_departure_airport_three_hours_before_the_flight_joins_the_trip(self):
        trip = self.add(self.jane, OUT, None, self.on(self.jane.person_id))["trip_id"]
        self.add(self.jane, BACK, None, self.on(self.jane.person_id))
        self.assertEqual(self.parked(self.jane)["trip_id"], trip)

    def test_a_hand_made_trip_is_matched_too(self):
        trip = self.own_trip(self.jane, "Christmas", OUT, BACK)
        self.assertEqual(self.parked(self.jane)["trip_id"], trip)

    def test_a_lot_just_after_the_last_arrival_joins_it(self):
        trip = self.own_trip(self.jane, "Short", OUT)
        lot = {**PARKING, "start_local": "2026-12-07T11:30", "end_local": "2026-12-07T14:00"}
        self.assertEqual(self.parked(self.jane, lot)["trip_id"], trip)

    def test_a_lot_at_another_airport_is_not_matched(self):
        trip = self.own_trip(self.jane, "Christmas", OUT, BACK)
        elsewhere = {**PARKING, "origin": "ORD Economy Lot", "provider": "ORD Parking", "details": {"address": "10000 W Balmoral Ave, Chicago IL"}}
        self.assertNotEqual(self.parked(self.jane, elsewhere)["trip_id"], trip)

    def test_a_lot_far_from_the_trip_in_time_is_not_matched(self):
        trip = self.own_trip(self.jane, "Christmas", OUT)
        later = {**PARKING, "start_local": "2026-12-20T05:00", "end_local": "2026-12-22T19:00"}
        self.assertNotEqual(self.parked(self.jane, later)["trip_id"], trip)

    def test_two_equally_close_trips_are_ambiguous(self):
        one = self.own_trip(self.jane, "One", OUT)
        two = self.own_trip(self.jane, "Two", {**OUT, "details": {"flight_number": "DL9"}})
        self.assertNotIn(self.parked(self.jane)["trip_id"], (one, two))

    def test_a_trip_the_booker_is_not_on_is_never_matched(self):
        trip = self.own_trip(self.jane, "Jane's", OUT, BACK)
        self.assertNotEqual(self.parked(self.sam)["trip_id"], trip)


class StationTests(Nearby):
    def test_a_train_only_trip_is_not_held_to_an_airport(self):
        ride = {"kind": "train", "origin": "CHI", "destination": "MKE", "start_local": "2026-12-07T08:05", "end_local": "2026-12-07T09:30",
                "start_zone": "America/Chicago", "end_zone": "America/Chicago", "provider": "Example Rail"}
        trip = self.own_trip(self.jane, "By rail", ride)
        self.assertEqual(self.parked(self.jane)["trip_id"], trip)


class ChooseTests(unittest.TestCase):
    def test_the_nearer_trip_wins_and_ties_give_nothing(self):
        def at(hour):
            return datetime(2026, 12, 7, hour, tzinfo=UTC)
        near = nearby.Option(1, nearby.Span(at(8), at(12)), frozenset({"MSP"}))
        far = nearby.Option(2, nearby.Span(at(10), at(20)), frozenset({"MSP"}))
        lot = nearby.Span(at(5), at(7))
        self.assertEqual(nearby.choose([near, far], lot, frozenset({"MSP"})), 1)
        self.assertIsNone(nearby.choose([near, nearby.Option(3, near.span, frozenset({"MSP"}))], lot, frozenset({"MSP"})))
        self.assertEqual(nearby.choose([near], lot, frozenset()), 1)
        self.assertIsNone(nearby.choose([near], nearby.Span(at(0), at(1)), frozenset()))
        self.assertEqual(nearby.choose([near, nearby.Option(4, near.span, frozenset({"ORD"}))], lot, frozenset({"MSP"})), 1)


class ClockChangeTests(unittest.TestCase):
    def span(self, zone, start, end):
        tz = ZoneInfo(zone)
        return nearby.Span(datetime.fromisoformat(start).replace(tzinfo=tz), datetime.fromisoformat(end).replace(tzinfo=tz))

    def test_the_gap_is_elapsed_time_across_the_fall_back(self):
        trip = nearby.Option(1, self.span("America/New_York", "2026-10-31T20:00", "2026-11-01T00:30"), frozenset())
        booking = self.span("America/New_York", "2026-11-01T06:30", "2026-11-01T09:00")
        self.assertEqual(nearby.gap_hours(trip.span, booking), 7.0)
        self.assertIsNone(nearby.choose([trip], booking, frozenset()))

    def test_the_gap_is_elapsed_time_across_the_spring_forward(self):
        trip = nearby.Option(1, self.span("America/New_York", "2026-03-07T20:00", "2026-03-08T01:30"), frozenset())
        booking = self.span("America/New_York", "2026-03-08T07:45", "2026-03-08T09:00")
        self.assertEqual(nearby.gap_hours(trip.span, booking), 5.25)
        self.assertEqual(nearby.choose([trip], booking, frozenset()), 1)


class RematchTests(Nearby):
    def test_a_booking_left_on_its_own_is_matched_on_the_next_pass_and_the_empty_trip_goes(self):
        parked = self.parked(self.jane)
        trip = self.own_trip(self.jane, "Christmas", OUT)
        self.assertNotEqual(parked["trip_id"], trip)
        self.assertEqual(trips.rematch_nearby(self.c, self.jane, TODAY), [parked["id"]])
        self.assertEqual(self.segment(parked["id"]).trip_id, trip)
        self.assertIsNone(trips.get(self.c, self.jane, parked["trip_id"]))
        self.assertEqual(trips.rematch_nearby(self.c, self.jane, TODAY), [])
        self.assertTrue(trips.get(self.c, self.jane, trip))

    def test_a_booking_the_user_unlinked_is_left_alone(self):
        trip = self.own_trip(self.jane, "Christmas", OUT, BACK)
        parked = self.parked(self.jane)
        self.assertEqual(parked["trip_id"], trip)
        trips.move_segment(self.c, self.jane, parked["id"], None)
        self.assertEqual(trips.rematch_nearby(self.c, self.jane, TODAY), [])
        seg = self.segment(parked["id"])
        self.assertNotEqual(seg.trip_id, trip)
        self.assertIn("trip", trips.decode_locked(seg.locked_fields))

    def test_a_booking_the_user_placed_is_left_alone(self):
        parked = self.parked(self.jane)
        other = trips.create_trip(self.c, self.jane, {"name": "Elsewhere"})["id"]
        trips.move_segment(self.c, self.jane, parked["id"], other)
        self.own_trip(self.jane, "Christmas", OUT, BACK)
        self.assertEqual(trips.rematch_nearby(self.c, self.jane, TODAY), [])
        self.assertEqual(self.segment(parked["id"]).trip_id, other)

    def test_a_past_booking_is_not_touched(self):
        self.parked(self.jane)
        self.own_trip(self.jane, "Christmas", OUT, BACK)
        self.assertEqual(trips.rematch_nearby(self.c, self.jane, date(2027, 1, 1)), [])

    def test_a_trip_that_would_show_the_booking_to_someone_new_is_not_used(self):
        parked = self.parked(self.jane)
        trip = trips.create_trip(self.c, self.jane, {"name": "Shared", "people": [self.sam.person_id]}, confirmed=True)["id"]
        self.add(self.jane, OUT, trip, self.on(self.jane.person_id, self.sam.person_id))
        self.assertEqual(trips.rematch_nearby(self.c, self.jane, TODAY), [])
        self.assertNotEqual(self.segment(parked["id"]).trip_id, trip)
        self.assertIsNone(trips.get_segment(self.c, self.sam, parked["id"]))

if __name__ == "__main__":
    unittest.main()
