import contextlib
import json
import os
import time
import unittest
from datetime import UTC, date, datetime, timedelta
from unittest import mock

from sqlalchemy import delete, select

from tests.privacy import no_leaks
from tests.test_app_push import OTHER, TOKEN, Apple
from tests.test_reminders import LOYALTY_CANARY
from tests.test_lounges import lounge, turn_on
from waypoint import tls
from waypoint.server import jobs
from waypoint.storage import db
from waypoint.domain import app_push, flightstatus, loungealerts, lounges, loyalty, ntfy_push, offline, reminders, trips
from waypoint.providers import apns, ntfy
from waypoint.providers import flightstatus as service
from waypoint.storage.models import AirportLounges, ReminderSent, Segment

LATER_FLIGHT = {"kind": "flight", "origin": "LHR", "destination": "CDG", "start_local": "2026-11-21T10:00",
                "end_local": "2026-11-21T12:00", "details": {"flight_number": "EX 202"}}
LANDED = service.Status(state=service.LANDED, origin="JFK", destination="LHR")
LANDED_AT = datetime(2026, 11, 21, 7, 15, tzinfo=UTC)


class Alerts(Apple):

    def setUp(self):
        super().setUp()
        self.next = self.add(self.jane, LATER_FLIGHT, self.out["trip_id"], self.on(self.jane.person_id))
        turn_on(self.c)
        lounges._save(self.c, "LHR", time.time(), [lounge("Club Aspire", "5", networks=("Priority Pass",)),
                                                   lounge("Admirals Club", "3"), lounge("Plaza Premium", "2", networks=()),
                                                   lounge("Sky Lounge", None, networks=())], [])
        self.c.commit()
        self.flight = flightstatus.flight_of(self.c.orm.get(Segment, self.out["id"]))

    def land(self, status=LANDED, when=LANDED_AT):
        flightstatus.record(self.c, self.flight, status, when)

    def pushes(self):
        return [(c.args[1], c.args[3], json.loads(c.kwargs["content"])) for c in self.push.call_args_list]


class LandedTests(Alerts):

    def test_landing_pushes_the_connecting_airports_lounges_once_to_the_phone_that_can_see_the_flight(self):
        self.phone()
        self.phone("u-sam", OTHER)
        self.land()
        self.assertEqual(len(self.pushes()), 1)
        token, tag, content = self.pushes()[0]
        self.assertEqual((token, tag), (TOKEN, f"lounge-{self.next['id']}"))
        self.assertEqual(content["aps"]["alert"]["title"], "Lounges at LHR")
        self.assertEqual(content["aps"]["alert"]["body"], "EX 202: Admirals Club (3), Club Aspire (5), Plaza Premium (2), 1 more")
        self.assertEqual((content["segmentId"], content["tripId"], content["lounge"]), (self.next["id"], self.next["trip_id"], True))

    def test_a_household_correction_changes_which_lounges_are_listed_first_in_the_alert(self):
        self.phone()
        lounges.correct(self.c, "LHR", "Sky Lounge", None, ["Admirals Club"])
        self.c.commit()
        self.land()
        self.assertEqual(self.pushes()[0][2]["aps"]["alert"]["body"], "EX 202: Admirals Club (3), Sky Lounge, Club Aspire (5), 1 more")

    def test_the_same_landing_reported_again_sends_nothing_more(self):
        self.phone()
        self.land()
        self.land(when=datetime(2026, 11, 21, 7, 40, tzinfo=UTC))
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 0)
        self.assertEqual(len(self.pushes()), 1)
        sent = self.c.execute(select(ReminderSent.ref).where(ReminderSent.kind == "lounge")).scalars()
        self.assertEqual(list(sent), [str(self.next["id"])])

    def test_a_lounge_alert_never_goes_through_ntfy(self):
        with mock.patch.object(ntfy, "send") as sent:
            ntfy_push.save(self.c, "u-jane", "https://ntfy.sh", "made-up-topic", None, True, 1.0)
            sent.reset_mock()
            self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 0)
            self.phone()
            self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 1)
        sent.assert_not_called()

    def test_only_a_landing_sends_one(self):
        self.phone()
        for state in (service.SCHEDULED, service.DELAYED, service.DEPARTED, service.CANCELLED, service.DIVERTED):
            self.assertEqual(loungealerts.landed(self.c, self.flight, service.Status(state=state), LANDED_AT), 0, state)
        self.push.assert_not_called()

    def test_the_lounge_alerts_switch_applies(self):
        self.phone()
        self.assertTrue(reminders.lounge_on(self.c, "u-jane"))
        self.assertFalse(reminders.set_lounge(self.c, "u-jane", False))
        self.land()
        self.push.assert_not_called()
        reminders.set_lounge(self.c, "u-jane", True)
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 1)

    def test_the_other_reminder_choices_are_left_as_they_were(self):
        reminders.set_prefs(self.c, "u-jane", {"check_in": False, "day_of": True, "review": False})
        reminders.set_lounge(self.c, "u-jane", False)
        self.assertEqual(reminders.prefs(self.c, "u-jane"), {"check_in": False, "day_of": True, "review": False})
        reminders.set_prefs(self.c, "u-jane", {"check_in": True, "day_of": True, "review": False})
        self.assertFalse(reminders.lounge_on(self.c, "u-jane"))

    def test_nothing_is_sent_without_a_connection_a_lounge_list_or_push(self):
        self.phone()
        lounges._save(self.c, "LHR", time.time(), [], [])
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 0)
        lounges._save(self.c, "LHR", time.time(), [lounge()], [])
        with mock.patch.dict("os.environ", {app_push.KEY_FILE_ENV: ""}):
            self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 0)
        self.push.assert_not_called()
        alone = self.add(self.jane, {**LATER_FLIGHT, "origin": "MAN", "start_local": "2026-11-21T09:00", "details": {"flight_number": "EX 303"}},
                         self.out["trip_id"], self.on(self.jane.person_id))
        self.assertIsNone(lounges.connecting(self.c, self.c.orm.get(Segment, alone["id"])))

    def test_a_next_flight_more_than_a_day_later_is_not_a_connection(self):
        self.phone()
        later = self.c.orm.get(Segment, self.next["id"])
        later.start_local, later.end_local = "2026-11-23T10:00", "2026-11-23T12:00"
        self.c.commit()
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 0)

    def test_a_failed_push_is_tried_again_at_the_next_report(self):
        self.phone()
        self.push.side_effect = RuntimeError("couldn't reach Apple's push service")
        with mock.patch("waypoint.monitoring.report"):
            self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 0)
        self.push.side_effect = None
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 1)

    def test_the_push_to_apple_carries_no_code_name_or_loyalty_number(self):
        code, name = "CANARY-CONF-93Q7X", "CANARY TRAVELLER LINDQVIST"
        program = loyalty.PROGRAMS["airline"][0]
        loyalty.add(self.c, {"person_id": self.jane.person_id, "kind": "airline", "program": program, "number": LOYALTY_CANARY,
                             "expiry": None, "notes": None})
        travelers = [{"person_id": None, "name": name}, {"person_id": self.jane.person_id, "name": None}]
        trips.edit_segment(self.c, self.jane, self.next["id"], {"confirmation": code, "travelers": travelers})
        self.c.commit()
        self.phone()
        self.pushed.stop()
        with mock.patch.object(tls, "post_http2", return_value=(200, b"")) as posted:
            with no_leaks(self, code, name, "LINDQVIST", LOYALTY_CANARY):
                self.land()
        posted.assert_called_once()
        url, headers, content = posted.call_args.args[:3]
        sent = json.loads(content)
        self.assertEqual(set(sent), {"aps", "segmentId", "tripId", "lounge"})
        self.assertEqual(set(sent["aps"]), {"alert", "sound"})
        self.assertEqual(set(sent["aps"]["alert"]), {"title", "body"})
        self.assertEqual(set(headers), {"authorization", "apns-topic", "apns-push-type", "apns-priority", "apns-expiration",
                                        "apns-collapse-id", "content-type"})
        self.assertEqual(headers["apns-collapse-id"], f"lounge-{self.next['id']}")
        self.assertEqual(url, f"{apns.HOSTS['production']}/3/device/{TOKEN}")

    def test_a_push_that_failed_at_landing_is_tried_again_for_three_hours_whatever_the_flight_checks_are_doing(self):
        self.phone()
        later = self.c.orm.get(Segment, self.next["id"])
        later.start_local, later.end_local = "2026-11-21T20:00", "2026-11-21T22:00"
        self.c.commit()
        self.push.side_effect = RuntimeError("couldn't reach Apple's push service")
        with mock.patch("waypoint.monitoring.report"):
            self.land()
        self.assertEqual(self.c.execute(select(ReminderSent.id).where(ReminderSent.kind == "lounge")).fetchall(), [])
        flightstatus._pause(self.c, LANDED_AT, "rate")
        self.assertFalse(flightstatus.configured(self.c))
        with mock.patch("waypoint.monitoring.report"):
            flightstatus.retry_landed(self.c, LANDED_AT + timedelta(minutes=20))
        self.assertEqual(self.push.call_count, 2)
        self.push.side_effect = None
        flightstatus.retry_landed(self.c, LANDED_AT + timedelta(hours=4))
        self.assertEqual(self.push.call_count, 2)
        self.assertEqual(self.c.execute(select(ReminderSent.id).where(ReminderSent.kind == "lounge")).fetchall(), [])
        flightstatus.retry_landed(self.c, LANDED_AT + timedelta(minutes=40))
        self.assertEqual(self.push.call_count, 3)
        sent = self.c.execute(select(ReminderSent.ref).where(ReminderSent.kind == "lounge")).scalars()
        self.assertEqual(list(sent), [str(self.next["id"])])

    def test_the_retry_runs_from_the_flight_check_job_with_no_status_key(self):
        self.phone()
        self.push.side_effect = RuntimeError("down")
        with mock.patch("waypoint.monitoring.report"):
            self.land()
        self.push.side_effect = None
        self.assertEqual(flightstatus.run_due(self.c, LANDED_AT + timedelta(minutes=20)), 0)
        self.assertEqual(self.push.call_count, 1)
        with mock.patch.object(jobs, "datetime") as clock, mock.patch.object(db, "session") as session:
            clock.now.return_value = LANDED_AT + timedelta(minutes=20)
            session.return_value.__enter__.return_value = self.c
            jobs.check_flights()
        self.assertEqual(self.push.call_count, 2)

    def test_a_connection_that_has_already_left_gets_no_late_push(self):
        self.phone()
        later = self.c.orm.get(Segment, self.next["id"])
        later.start_zone = later.end_zone = "UTC"
        self.c.commit()
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, datetime(2026, 11, 21, 10, 30, tzinfo=UTC)), 0)
        self.push.assert_not_called()
        self.assertEqual(loungealerts.landed(self.c, self.flight, LANDED, LANDED_AT), 1)

    def test_the_push_expires_when_the_connecting_flight_leaves_and_only_then(self):
        self.phone()
        later = self.c.orm.get(Segment, self.next["id"])
        later.start_zone = later.end_zone = "Europe/London"
        self.c.commit()
        self.land()
        self.assertEqual(self.push.call_args.kwargs["expires"], datetime(2026, 11, 21, 10, 0, tzinfo=UTC).timestamp())

    def test_a_broken_hook_never_stops_the_status_being_recorded(self):
        with mock.patch.object(loungealerts, "landed", side_effect=RuntimeError("boom")), mock.patch("waypoint.monitoring.report") as report:
            self.land()
        report.assert_called_once()
        self.assertIsNotNone(flightstatus.last_seen(self.c, self.flight, LANDED_AT))


@contextlib.contextmanager
def server_zone(zone):
    try:
        with mock.patch.dict(os.environ, {"TZ": zone}):
            time.tzset()
            yield
    finally:
        time.tzset()


class PhoneCopyTests(Alerts):
    TODAY = date(2026, 11, 20)

    def trips_of(self, **kw):
        return offline.projection(self.c, self.jane, self.TODAY, **kw)["trips"]

    def test_the_copy_for_the_app_lists_each_flights_lounges_and_says_which_is_a_connection(self):
        [trip] = self.trips_of(with_lounges=True)
        self.assertEqual([(e["segment_id"], e["iata"], e["connection"]) for e in trip["lounges"]], [(self.next["id"], "LHR", True)])
        self.assertEqual(trip["lounges"][0]["lounges"][0], {"name": "Admirals Club", "terminal": "3"})
        self.assertIn("LHR", [a["code"] for a in trip["airports"]])

    def test_the_copy_for_the_app_lists_corrected_lounges_the_way_the_page_does(self):
        lounges.correct(self.c, "LHR", "Plaza Premium", "2", ["Admirals Club"])
        self.c.commit()
        [trip] = self.trips_of(with_lounges=True)
        self.assertEqual([e["name"] for e in trip["lounges"][0]["lounges"]], ["Admirals Club", "Plaza Premium", "Club Aspire", "Sky Lounge"])
        self.assertEqual(set(trip["lounges"][0]["lounges"][0]), {"name", "terminal"})

    def test_a_departure_with_no_inbound_flight_is_not_a_connection(self):
        lounges._save(self.c, "JFK", time.time(), [lounge("Sky Club", "4")], [])
        self.c.commit()
        [trip] = self.trips_of(with_lounges=True)
        self.assertEqual([(e["iata"], e["connection"]) for e in trip["lounges"]], [("JFK", False), ("LHR", True)])

    def test_the_copy_has_no_lounges_unless_asked_or_when_lounges_are_off(self):
        [trip] = self.trips_of()
        self.assertNotIn("lounges", trip)
        self.c.execute(delete(AirportLounges))
        self.c.commit()
        [trip] = self.trips_of(with_lounges=True)
        self.assertEqual(trip["lounges"], [])

    def test_a_flight_that_has_not_left_in_its_own_zone_is_still_listed_when_the_servers_date_has_moved_on(self):
        later = self.c.orm.get(Segment, self.next["id"])
        later.start_local, later.end_local = "2026-11-21T20:00", "2026-11-21T22:00"
        later.start_zone = later.end_zone = "America/Los_Angeles"
        self.c.commit()
        with server_zone("UTC"):
            listed = loungealerts.for_phone(self.c, [self.out["trip_id"]], date(2026, 11, 22))
            self.assertEqual([e["segment_id"] for e in listed], [self.next["id"]])
            later.start_local = "2026-11-21T10:00"
            self.c.commit()
            self.assertEqual(loungealerts.for_phone(self.c, [self.out["trip_id"]], date(2026, 11, 22)), [])

    def test_an_untimed_flight_is_listed_for_its_whole_day_whatever_its_zone(self):
        later = self.c.orm.get(Segment, self.next["id"])
        later.start_local, later.end_local = "2026-11-22T00:00", "2026-11-22T00:00"
        later.start_zone = later.end_zone = "Europe/London"
        later.details = json.dumps({**trips.decode_details(later.details), trips.TIME_UNKNOWN: "yes"})
        self.c.commit()
        with server_zone("America/New_York"):
            listed = loungealerts.for_phone(self.c, [self.out["trip_id"]], date(2026, 11, 22))
        self.assertEqual([e["segment_id"] for e in listed], [self.next["id"]])
        self.assertEqual(loungealerts.for_phone(self.c, [self.out["trip_id"]], date(2026, 11, 23)), [])

    def test_a_past_flights_lounges_are_not_sent(self):
        [trip] = offline.projection(self.c, self.jane, date(2026, 11, 21), with_lounges=True)["trips"]
        self.assertEqual([e["segment_id"] for e in trip["lounges"]], [self.next["id"]])
        self.assertEqual(loungealerts.for_phone(self.c, [self.out["trip_id"]], date(2026, 11, 22)), [])


class PushTests(Apple):

    def test_the_push_carries_its_own_words_and_the_ids_and_is_collapsed_by_the_alerts_tag(self):
        self.pushed.stop()
        creds = app_push.credentials()
        content = apns.alert_body("Lounges at LHR", "EX 202: Admirals Club (3)", {"segmentId": 5, "tripId": 2, "lounge": True})
        with mock.patch.object(apns, "post", return_value=(200, b"")) as posted:
            apns.push(creds, TOKEN, "production", "lounge-5", content=content)
            apns.push(creds, TOKEN, "production")
        self.assertEqual(posted.call_args_list[0].args[1]["apns-collapse-id"], "lounge-5")
        self.assertEqual(json.loads(posted.call_args_list[0].args[2]),
                         {"aps": {"alert": {"title": "Lounges at LHR", "body": "EX 202: Admirals Club (3)"}, "sound": "default"},
                          "segmentId": 5, "tripId": 2, "lounge": True})
        self.assertEqual(json.loads(posted.call_args_list[1].args[2])["aps"]["alert"]["body"], "Open Waypoint to see an update.")
        self.pushed.start()

    def test_the_expiration_header_is_capped_at_the_given_instant_and_never_beyond_the_usual_day(self):
        self.pushed.stop()
        creds = app_push.credentials()
        soon = time.time() + 3600
        with mock.patch.object(apns, "post", return_value=(200, b"")) as posted:
            apns.push(creds, TOKEN, "production", "lounge-5", expires=soon)
            apns.push(creds, TOKEN, "production", "lounge-5", expires=time.time() + 10 * apns.TTL)
            apns.push(creds, TOKEN, "production", "lounge-5")
        self.assertEqual(posted.call_args_list[0].args[1]["apns-expiration"], str(int(soon)))
        for call in posted.call_args_list[1:]:
            self.assertAlmostEqual(int(call.args[1]["apns-expiration"]), time.time() + apns.TTL, delta=60)
        self.pushed.start()

    def test_an_alert_goes_only_to_the_owners_phones_and_an_unusable_tag_sends_nothing(self):
        self.phone()
        self.phone("u-sam", OTHER)
        self.assertEqual(app_push.alert(self.c, "u-jane", "lounge-5", {"title": "t", "body": "b"}, {"segmentId": 5}), (1, 1))
        self.assertEqual(self.push.call_args.args[1], TOKEN)
        self.assertEqual(app_push.alert(self.c, "u-jane", "bad tag!", {"title": "t", "body": "b"}, {}), (0, 0))
        self.assertEqual(self.push.call_count, 1)


if __name__ == "__main__":
    unittest.main()
