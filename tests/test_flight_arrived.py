import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest import mock

from sqlalchemy import select

from tests.privacy import no_leaks
from tests.test_flightstatus import ARRIVES, DEPARTS, FLIGHT, KEY, LANDED, OUT, Household, fixture, status
from tests.test_trips import RouteCase
from waypoint.domain import flightstatus, people, trips
from waypoint.domain.visibility import Viewer
from waypoint.providers import flightstatus as service
from waypoint.server import jobs
from waypoint.storage import db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import FlightAlert, FlightArrival, FlightStatus, Segment

HALF = DEPARTS + (ARRIVES - DEPARTS) / 2
OPENS = HALF
CLOSES = ARRIVES + flightstatus.LATE
SEEN = ARRIVES - timedelta(minutes=40)


class ArrivedCase(Household):
    def setUp(self):
        super().setUp()
        self.seg = self.book(self.jane, OUT, travelers=[self.jane.person_id, self.sam.person_id])

    def arrive(self, now: datetime = SEEN, who: Viewer | None = None, seg: int | None = None, sender_for=None):
        return flightstatus.arrived(self.c, who or self.jane, seg or self.seg["id"], now, sender_for)

    def rows(self) -> list[FlightArrival]:
        self.c.orm.expire_all()
        return list(self.c.orm.scalars(select(FlightArrival)).all())

    def shown(self, now: datetime = SEEN, who: Viewer | None = None) -> list[flightstatus.StatusOut]:
        return flightstatus.overview(self.c, who or self.jane, now)["statuses"]

    def checks_made(self) -> int:
        return len(self.fake.calls)


class WindowTests(ArrivedCase):
    def test_a_flight_in_its_window_is_accepted_and_only_a_time_is_stored(self):
        self.assertTrue(self.arrive())
        (row,) = self.rows()
        self.assertEqual((row.flight_number, row.date, row.seen_at), ("EX101", "2026-11-20", SEEN.timestamp()))
        self.assertEqual(sorted(c.name for c in FlightArrival.__table__.columns), ["date", "flight_number", "seen_at", "segment_id"])

    def test_the_window_runs_from_half_the_scheduled_flight_time_to_six_hours_after_booked_arrival(self):
        self.assertEqual((OPENS, CLOSES), (datetime(2026, 11, 21, 3, 35, tzinfo=UTC), datetime(2026, 11, 21, 13, 10, tzinfo=UTC)))
        for now in (OPENS - timedelta(seconds=1), DEPARTS, DEPARTS - timedelta(hours=2), CLOSES + timedelta(seconds=1), ARRIVES + timedelta(days=2)):
            with self.subTest(now=now), self.assertRaises(flightstatus.ArrivalRefused):
                self.arrive(now)
        self.assertEqual((self.rows(), self.checks_made()), ([], 0))
        for now in (OPENS, ARRIVES, CLOSES):
            with self.subTest(now=now):
                self.assertTrue(self.arrive(now))

    def test_a_late_departure_moves_the_start_of_the_window(self):
        late = replace(status("on_time"), state="delayed", dep_estimated="2026-11-20T21:00", dep_zone="America/New_York")
        flightstatus.hold("EX101", "2026-11-20", late, SEEN - timedelta(hours=2), SEEN + timedelta(hours=12))
        with self.assertRaises(flightstatus.ArrivalRefused):
            self.arrive(OPENS + timedelta(hours=1, minutes=59))
        self.assertTrue(self.arrive(OPENS + timedelta(hours=2)))

    def test_a_cancelled_booking_or_a_cancelled_or_diverted_flight_is_refused(self):
        for state in ("cancelled", "diverted"):
            flightstatus.record(self.c, FLIGHT, status(state), SEEN - timedelta(hours=1))
            with self.subTest(state=state), self.assertRaises(flightstatus.ArrivalRefused):
                self.arrive()
            self.c.execute(FlightStatus.__table__.delete())
            self.c.commit()
        trips.edit_segment(self.c, self.jane, self.seg["id"], {"status": "cancelled"})
        with self.assertRaises(flightstatus.ArrivalRefused):
            self.arrive()
        self.assertEqual(self.rows(), [])

    def test_only_a_flight_with_a_number_and_a_time_is_accepted(self):
        hotel = self.book(self.jane, {"kind": "hotel", "origin": "Harbour Hotel", "start_local": "2026-11-21T01:00", "end_local": "2026-11-22T10:00",
                                      "start_zone": "Europe/London", "end_zone": "Europe/London"})
        bare = self.book(self.jane, {**OUT, "details": {}})
        for seg in (hotel, bare):
            with self.subTest(kind=seg["kind"]), self.assertRaises(flightstatus.ArrivalRefused):
                self.arrive(seg=seg["id"])
        self.assertEqual(self.rows(), [])

    def test_without_a_key_nothing_is_accepted(self):
        self.remove_key()
        with self.assertRaises(flightstatus.ArrivalRefused):
            self.arrive()
        self.assertEqual(self.rows(), [])


class LegTests(ArrivedCase):
    def test_a_landing_marks_only_the_leg_it_was_sent_for_when_the_flight_number_and_day_are_shared(self):
        onward = self.book(self.jane, {**OUT, "origin": "LHR", "destination": "DUB", "start_local": "2026-11-20T23:00", "end_local": "2026-11-20T23:50",
                                       "start_zone": "America/Los_Angeles", "end_zone": "America/Los_Angeles"})
        self.assertTrue(self.arrive())
        (row,) = self.rows()
        self.assertEqual((row.segment_id, row.flight_number, row.date), (self.seg["id"], "EX101", "2026-11-20"))
        self.assertEqual([(s["segment_id"], s["state"], s.get("seen_by_phone")) for s in self.shown()], [(self.seg["id"], "landed", True)])
        self.assertNotIn(onward["id"], [s["segment_id"] for s in self.shown()])
        self.assertFalse(flightstatus.boarding_or_departed(self.c, self.c.orm.get(Segment, onward["id"]), SEEN))


class OtherLegFinalTests(ArrivedCase):
    def test_another_legs_final_status_neither_refuses_nor_swallows_the_signal(self):
        onward = self.book(self.jane, {**OUT, "origin": "LHR", "destination": "DUB", "start_local": "2026-11-20T23:00", "end_local": "2026-11-20T23:50",
                                       "start_zone": "America/Los_Angeles", "end_zone": "America/Los_Angeles"})
        for state in ("landed", "cancelled"):
            flightstatus.record(self.c, FLIGHT, status(state), SEEN - timedelta(hours=1))
            with self.subTest(state=state):
                self.assertTrue(self.arrive(datetime(2026, 11, 21, 7, 40, tzinfo=UTC), seg=onward["id"]))
                self.assertEqual([r.segment_id for r in self.rows()], [onward["id"]])
            self.c.execute(FlightArrival.__table__.delete())
            self.c.execute(FlightStatus.__table__.delete())
            self.c.commit()


class EditedFlightTests(ArrivedCase):
    def test_a_fact_for_a_flight_number_the_booking_no_longer_has_is_not_shown_and_a_new_one_is_taken(self):
        self.assertTrue(self.arrive())
        trips.edit_segment(self.c, self.jane, self.seg["id"], {"details": {"flight_number": "EX 202"}})
        self.assertEqual(self.shown(), [])
        self.assertTrue(self.arrive())
        (row,) = self.rows()
        self.assertEqual((row.segment_id, row.flight_number), (self.seg["id"], "EX202"))
        self.assertEqual([(s["state"], s.get("seen_by_phone")) for s in self.shown()], [("landed", True)])


class WhoCanSendTests(ArrivedCase):
    def test_a_stranger_gets_what_a_missing_segment_gets_and_nothing_is_stored_or_asked(self):
        stranger = Viewer(people.add_guest(self.c, {"display_name": "Joan Roe", "first_name": None, "legal_name": None, "aliases": []})["id"])
        for who, seg in ((stranger, self.seg["id"]), (Viewer(None), self.seg["id"]), (self.jane, 99999)):
            self.assertFalse(self.arrive(who=who, seg=seg))
        self.assertEqual((self.rows(), self.checks_made()), ([], 0))

    def test_a_member_of_the_trip_who_is_not_on_the_flight_is_refused_and_nothing_is_stored_or_asked(self):
        booked = self.book(self.jane, {**OUT, "details": {"flight_number": "EX 202"}}, travelers=[self.jane.person_id])
        trips.add_segment(self.c, self.jane, {"kind": "hotel", "origin": "Harbour Hotel", "start_local": "2026-11-21T15:00", "end_local": "2026-11-22T10:00",
                                              "start_zone": "Europe/London", "end_zone": "Europe/London", "trip_id": booked["trip_id"],
                                              "travelers": [{"person_id": self.sam.person_id, "name": None}]})
        with self.assertRaises(flightstatus.ArrivalRefused):
            self.arrive(who=self.sam, seg=booked["id"])
        self.assertEqual((self.rows(), self.checks_made()), ([], 0))
        self.assertTrue(self.arrive(who=self.jane, seg=booked["id"]))

    def test_anyone_travelling_on_the_flight_can_send_it_and_sees_the_flight_landed(self):
        self.assertTrue(self.arrive(who=self.sam))
        for who in (self.jane, self.sam):
            self.assertEqual([(s["state"], s.get("seen_by_phone")) for s in self.shown(who=who)], [("landed", True)])
        stranger = Viewer(people.add_guest(self.c, {"display_name": "Joan Roe", "first_name": None, "legal_name": None, "aliases": []})["id"])
        self.assertEqual(self.shown(who=stranger), [])

    def test_who_sent_it_is_not_stored(self):
        self.arrive(who=self.sam)
        self.assertEqual([(c.name) for c in FlightArrival.__table__.columns if "person" in c.name or "user" in c.name or "sub" in c.name], [])
        self.assertEqual(self.rows()[0].seen_at, SEEN.timestamp())


class WhatItShowsTests(ArrivedCase):
    def test_the_flight_reads_as_landed_with_no_estimate_and_no_invented_landing_time(self):
        self.fake.answer = (200, fixture("departed"))
        self.arrive()
        (s,) = self.shown()
        self.assertEqual((s["state"], s["seen_by_phone"], s["arr_estimated"], s["arr_actual"]), ("landed", True, None, None))
        self.assertEqual(s["fetched_at"], SEEN.isoformat(timespec="seconds"))
        self.assertEqual(s["dep_actual"], status("departed").dep_actual)

    def test_with_no_status_held_it_reads_landed_from_the_booking_alone(self):
        self.fake.answer = (200, [])
        self.arrive()
        (s,) = self.shown()
        self.assertEqual((s["state"], s["origin"], s["destination"], s["arr_scheduled"], s["arr_actual"], s["arr_estimated"], s["delay_minutes"]),
                         ("landed", "JFK", "LHR", self.seg["end_local"], None, None, None))

    def test_a_real_status_of_landed_replaces_it(self):
        self.arrive()
        flightstatus.record(self.c, FLIGHT, LANDED, SEEN + timedelta(minutes=5))
        (s,) = self.shown(SEEN + timedelta(minutes=6))
        self.assertEqual((s["state"], s.get("seen_by_phone"), s["arr_actual"]), ("landed", None, LANDED.arr_actual))

    def test_a_real_cancelled_or_diverted_status_replaces_it(self):
        self.arrive()
        for state in ("cancelled", "diverted"):
            flightstatus.record(self.c, FLIGHT, status(state), SEEN + timedelta(minutes=5))
            (s,) = self.shown(SEEN + timedelta(minutes=6))
            self.assertEqual((s["state"], s.get("seen_by_phone")), (state, None), state)

    def test_a_real_status_that_is_not_over_does_not_undo_it(self):
        self.arrive()
        self.hold(status("departed"), SEEN + timedelta(minutes=1))
        (s,) = self.shown(SEEN + timedelta(minutes=2))
        self.assertEqual((s["state"], s["seen_by_phone"]), ("landed", True))

    def test_the_departure_lounges_hide_because_the_flight_reads_as_left(self):
        self.hold(replace(status("on_time"), dep_gate="B22"), SEEN - timedelta(minutes=5))
        self.arrive()
        self.assertTrue(flightstatus.boarding_or_departed(self.c, self.c.orm.get(Segment, self.seg["id"]), SEEN))

    def test_the_fact_is_gone_from_every_read_once_the_key_is_removed(self):
        self.arrive()
        self.remove_key()
        self.assertEqual(self.shown(), [])


class AskedAndPushedTests(ArrivedCase):
    def test_one_status_check_is_made_through_the_normal_path_and_counted(self):
        self.fake.answer = (200, fixture("departed"))
        self.arrive()
        self.assertEqual((self.checks_made(), self.used(SEEN)), (1, 1))
        self.assertEqual(self.held(), "departed")
        self.arrive()
        self.arrive(SEEN + timedelta(minutes=3))
        self.assertEqual((self.checks_made(), self.used(SEEN)), (1, 1))

    def test_a_check_that_fails_still_keeps_the_fact(self):
        self.fake.answer = (500, {})
        self.assertTrue(self.arrive())
        self.assertEqual((len(self.rows()), self.checks_made()), (1, 1))
        (s,) = self.shown()
        self.assertEqual((s["state"], s["seen_by_phone"]), ("landed", True))

    def test_the_monthly_limit_a_pause_and_reduced_mode_all_apply(self):
        for used in (400, 360):
            with self.subTest(used=used):
                self.set_used(used)
                self.assertTrue(self.arrive())
                self.assertEqual((self.checks_made(), self.used(SEEN)), (0, used))
                self.c.execute(FlightArrival.__table__.delete())
                self.c.commit()
        self.set_used(1)
        db.set_setting(self.c, sk.FLIGHT_STATUS_PAUSED, json.dumps({"until": (SEEN + timedelta(hours=1)).timestamp(), "reason": "rate"}))
        self.c.commit()
        self.assertTrue(self.arrive())
        self.assertEqual(self.checks_made(), 0)

    def test_the_phone_signal_sends_no_push_and_the_landed_push_still_comes_once_with_the_real_status(self):
        self.fake.answer = (200, fixture("departed"))
        with mock.patch.object(flightstatus, "_announce", return_value=0) as announced:
            self.arrive(sender_for=lambda: mock.Mock())
            before, found = announced.call_args.args[2:4]
            self.assertEqual((before, found.state), (None, "departed"))
            self.assertEqual(flightstatus.last_seen(self.c, FLIGHT, SEEN).state, "departed")
            flightstatus.record(self.c, FLIGHT, LANDED, SEEN + timedelta(minutes=5), lambda: mock.Mock())
            before, found = announced.call_args.args[2:4]
            self.assertEqual((before.state, found.state), ("departed", "landed"))
            self.assertEqual(announced.call_count, 2)

    def test_with_no_check_made_nothing_is_announced_at_all(self):
        self.set_used(400)
        with mock.patch.object(flightstatus, "_announce", return_value=0) as announced:
            self.arrive(sender_for=lambda: mock.Mock())
        announced.assert_not_called()

    def test_the_landed_retry_runs_after_the_real_status_as_it_does_after_any_landing(self):
        self.arrive()
        with mock.patch("waypoint.domain.loungealerts.landed", return_value=0) as told:
            flightstatus.retry_landed(self.c, SEEN)
            self.assertEqual(told.call_count, 0)
            flightstatus.record(self.c, FLIGHT, LANDED, SEEN)
            told.assert_called_once()
            flightstatus.retry_landed(self.c, SEEN + timedelta(minutes=30))
            self.assertEqual(told.call_count, 2)


class IdempotentAndPurgedTests(ArrivedCase):
    def test_repeating_it_changes_nothing(self):
        self.arrive(SEEN)
        first = self.rows()[0].seen_at
        for minutes in (1, 30):
            self.assertTrue(self.arrive(SEEN + timedelta(minutes=minutes)))
        self.assertEqual([r.seen_at for r in self.rows()], [first])

    def test_after_a_real_landing_it_is_accepted_and_stores_nothing(self):
        flightstatus.record(self.c, FLIGHT, LANDED, SEEN)
        self.assertTrue(self.arrive(SEEN + timedelta(minutes=1)))
        self.assertEqual(self.rows(), [])

    def test_it_is_purged_with_the_flights_other_check_records(self):
        self.arrive()
        flightstatus.purge(self.c, datetime(2026, 11, 19 + flightstatus.CHECK_KEEP_DAYS, 12, 0, tzinfo=UTC))
        self.assertEqual(len(self.rows()), 1)
        flightstatus.purge(self.c, datetime(2026, 11, 20 + flightstatus.CHECK_KEEP_DAYS, 12, 0, tzinfo=UTC))
        self.assertEqual(self.rows(), [])

    def test_it_is_not_part_of_a_backup(self):
        from waypoint.storage import backup
        self.assertNotIn("flight_arrivals", backup.tables())

    def test_a_stored_fact_leaks_nothing_beyond_a_time(self):
        with no_leaks(self, KEY, sent_ok=True):
            self.arrive()
        self.assertEqual(sorted(vars(self.rows()[0]).keys() - {"_sa_instance_state"}), ["date", "flight_number", "seen_at", "segment_id"])


class ArrivedRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        with db.session() as conn:
            flightstatus.save_aerodatabox(conn, KEY, None, None)
            conn.execute(FlightArrival.__table__.delete())
            conn.execute(FlightStatus.__table__.delete())
            conn.execute(FlightAlert.__table__.delete())
            flightstatus.drop_held()
            self.addCleanup(flightstatus.drop_held)
            for k in (sk.FLIGHT_STATUS_CALLS, sk.FLIGHT_STATUS_MONTH, sk.FLIGHT_STATUS_PAUSED):
                db.set_setting(conn, k, None)
        now = datetime.now(UTC)
        left = (now - timedelta(hours=5)).replace(second=0, microsecond=0)
        lands = left + timedelta(hours=6)
        self.fields = {"kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": left.strftime("%Y-%m-%dT%H:%M"),
                       "end_local": lands.strftime("%Y-%m-%dT%H:%M"), "start_zone": "UTC", "end_zone": "UTC", "provider": "Example Air",
                       "details": {"flight_number": "EX 101"}}
        self.mine = self.book("ana", self.fields, travelers=[{"person_id": self.person["ana"]}])
        self.fetch = mock.patch.object(service, "fetch", return_value=status("departed"))
        self.fetched = self.fetch.start()
        self.addCleanup(self.fetch.stop)

    def path(self, seg: int | None = None) -> str:
        return f"/api/flight-status/{seg or self.mine['id']}/arrived"

    def test_no_logged_line_names_the_route(self):
        from waypoint import monitoring
        with mock.patch.object(monitoring, "log") as logged:
            self.ok("ana", "POST", self.path(), {})
            self.ok("ana", "GET", "/api/flight-status")
        lines = [str(c.args[0]) for c in logged.call_args_list]
        self.assertTrue(any("GET /api/flight-status" in line for line in lines), lines)
        self.assertEqual([line for line in lines if "arrived" in line or f"/{self.mine['id']}/" in line], [])

    def test_the_signal_is_accepted_the_flight_reads_landed_and_it_is_asked_once(self):
        self.assertEqual(self.ok("ana", "POST", self.path(), {}), {"ok": True})
        self.assertEqual(self.ok("ana", "POST", self.path(), {}), {"ok": True})
        self.fetched.assert_called_once()
        (s,) = self.ok("ana", "GET", "/api/flight-status")["statuses"]
        self.assertEqual((s["segment_id"], s["state"], s["seen_by_phone"], s["arr_estimated"]), (self.mine["id"], "landed", True, None))

    def test_a_stranger_gets_the_404_of_a_segment_that_isnt_there(self):
        gone = self.call("ben", "POST", self.path(99999), {})
        self.assertEqual(self.call("ben", "POST", self.path(), {}), (404, {"error": "No such segment"}))
        self.assertEqual(gone, (404, {"error": "No such segment"}))
        self.assertEqual(self.call("ana", "POST", "/api/flight-status/abc/arrived", {})[0], 404)
        self.fetched.assert_not_called()
        self.assertEqual(self.ok("ana", "GET", "/api/flight-status")["statuses"], [])

    def test_outside_the_window_it_is_a_409_and_nothing_is_stored(self):
        soon = {**self.fields, "start_local": (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
                "end_local": (datetime.now(UTC) + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M"), "details": {"flight_number": "EX 202"}}
        early = self.book("ana", soon, trip_id=self.mine["trip_id"])
        status_code, err = self.call("ana", "POST", self.path(early["id"]), {})
        self.assertEqual(status_code, 409)
        self.assertIn("yet", err["error"])
        old = {**self.fields, "start_local": (datetime.now(UTC) - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M"),
               "end_local": (datetime.now(UTC) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M"), "details": {"flight_number": "EX 303"}}
        late = self.book("ana", old, trip_id=self.mine["trip_id"])
        self.assertEqual(self.call("ana", "POST", self.path(late["id"]), {})[0], 409)
        self.fetched.assert_not_called()
        with db.session() as conn:
            self.assertEqual(list(conn.orm.scalars(select(FlightArrival)).all()), [])

    def test_a_cancelled_flight_is_a_409(self):
        self.ok("ana", "POST", f"/api/segments/{self.mine['id']}", {"status": "cancelled"})
        self.assertEqual(self.call("ana", "POST", self.path(), {})[0], 409)
        self.fetched.assert_not_called()

    def test_the_body_carries_nothing(self):
        for body in ({"latitude": 41.9, "longitude": -87.9}, {"segment_id": self.mine["id"]}, {"seen_at": "2026-11-21T07:00:00Z"}):
            status_code, err = self.call("ana", "POST", self.path(), body)
            self.assertEqual((status_code, err), (400, {"error": "This takes no fields."}), body)
        self.fetched.assert_not_called()
        self.assertEqual(self.ok("ana", "GET", "/api/flight-status")["statuses"], [])

    def test_an_assistant_cannot_send_it(self):
        from waypoint.server import mcp_access
        self.assertTrue(mcp_access.blocked("/api/flight-status/{id}/arrived"))

    def test_a_service_failure_does_not_undo_the_fact(self):
        self.fetched.side_effect = service.Unavailable("Couldn’t reach the flight status service.")
        self.assertEqual(self.ok("ana", "POST", self.path(), {}), {"ok": True})
        (s,) = self.ok("ana", "GET", "/api/flight-status")["statuses"]
        self.assertEqual(s["state"], "landed")
        with no_leaks(self, KEY, sent_ok=True):
            self.ok("ana", "POST", self.path(), {})

    def test_the_push_sender_is_not_asked_for_by_the_signal_alone(self):
        with mock.patch.object(jobs, "push_sender") as sender:
            self.ok("ana", "POST", self.path(), {})
        sender.assert_not_called()


if __name__ == "__main__":
    unittest.main()
