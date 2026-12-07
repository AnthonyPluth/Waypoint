import json
import os
import threading
import unittest
import urllib.error
import urllib.parse
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from sqlalchemy import select

from tests.privacy import no_leaks
from tests.test_flightstatus import ARRIVES, DEPARTS, FLIGHT, OUT, Household
from tests.test_trips import RouteCase
from waypoint import monitoring
from waypoint.domain import flightstatus, loyalty, people
from waypoint.providers import aeroapi
from waypoint.providers import flightstatus as service
from waypoint.server import mcp_access
from waypoint.storage import db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import FlightStatus, Setting

FIXTURES = Path(__file__).parent / "fixtures" / "aeroapi"
KEY = "made-up-aeroapi-key-7c1e44a9"
DAY = "2026-11-20"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def parse(name: str, origin: str | None = "JFK", day: str = DAY) -> service.Status | None:
    return aeroapi.parse(fixture(name), day, DEPARTS, origin)


class FakeAero(HTTPServer):

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.server.calls.append({"path": self.path, "headers": dict(self.headers)})   # type: ignore[attr-defined]
                code, body = self.server.answer   # type: ignore[attr-defined]
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls: list[dict] = []
        self.answer: tuple[int, object] = (200, fixture("scheduled"))


def serve_aero(case) -> FakeAero:
    fake = FakeAero()
    threading.Thread(target=fake.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    case.addCleanup(fake.server_close)
    case.addCleanup(fake.shutdown)
    patch = mock.patch.object(aeroapi, "HOSTS", aeroapi.Hosts(base=f"http://127.0.0.1:{fake.server_port}/aeroapi", allow_http=True))
    patch.start()
    case.addCleanup(patch.stop)
    return fake


class ParseTests(unittest.TestCase):
    def test_a_flight_with_gates_terminals_and_the_aircraft_in_the_airports_wall_clock_times(self):
        self.assertEqual(parse("scheduled"), service.Status(
            state="scheduled", origin="JFK", destination="LHR", dep_scheduled="2026-11-20T19:00", dep_estimated="2026-11-20T19:00",
            dep_zone="America/New_York", dep_terminal="7", dep_gate="B22", arr_scheduled="2026-11-21T07:10", arr_estimated="2026-11-21T07:10",
            arr_zone="Europe/London", arr_terminal="5", arr_gate="A10", aircraft="B77W"))

    def test_a_flight_expected_15_minutes_late_is_delayed(self):
        late = parse("delayed")
        assert late
        self.assertEqual((late.state, late.dep_estimated, late.dep_gate, late.arr_estimated), ("delayed", "2026-11-20T19:50", "B24", "2026-11-21T08:05"))
        body = fixture("scheduled")
        body["flights"][0]["estimated_out"] = "2026-11-21T00:14:00Z"
        self.assertEqual(aeroapi.parse(body, DAY, DEPARTS, "JFK").state, "scheduled")   # type: ignore[union-attr]
        body["flights"][0]["estimated_out"] = "2026-11-21T00:15:00Z"
        self.assertEqual(aeroapi.parse(body, DAY, DEPARTS, "JFK").state, "delayed")   # type: ignore[union-attr]

    def test_departed_has_an_actual_time_and_scheduled_never_does(self):
        departed = parse("departed")
        assert departed
        self.assertEqual((departed.state, departed.dep_actual, departed.arr_actual, departed.arr_estimated), ("departed", "2026-11-20T19:12", None, "2026-11-21T07:05"))
        scheduled = parse("scheduled")
        assert scheduled
        self.assertEqual((scheduled.dep_actual, scheduled.arr_actual), (None, None))

    def test_landed_has_the_gate_arrival_and_the_baggage_claim(self):
        landed = parse("landed")
        assert landed
        self.assertEqual((landed.state, landed.arr_actual, landed.arr_gate, landed.arr_baggage), ("landed", "2026-11-21T07:03", "A12", "7"))

    def test_cancelled_and_diverted_win_over_the_times(self):
        self.assertEqual(parse("cancelled").state, "cancelled")   # type: ignore[union-attr]
        diverted = parse("diverted")
        assert diverted
        self.assertEqual((diverted.state, diverted.dep_actual), ("diverted", "2026-11-20T19:12"))

    def test_the_runway_times_stand_in_when_there_are_no_gate_times(self):
        s = parse("runway_times_only")
        assert s
        self.assertEqual((s.dep_scheduled, s.arr_scheduled, s.dep_gate, s.state), ("2026-11-20T19:20", "2026-11-21T06:55", None, "scheduled"))
        body = fixture("scheduled")
        body["flights"][0]["actual_off"] = "2026-11-21T00:31:00Z"
        found = aeroapi.parse(body, DAY, DEPARTS, "JFK")
        assert found
        self.assertEqual((found.state, found.dep_actual), ("departed", "2026-11-20T19:31"))

    def test_with_several_flights_for_the_ident_the_booked_airport_and_day_pick_one(self):
        there = parse("two_flights", "JFK")
        assert there
        self.assertEqual((there.origin, there.destination, there.dep_gate), ("JFK", "LHR", "B22"))
        second = aeroapi.parse(fixture("two_flights"), "2026-11-21", DEPARTS + timedelta(hours=9), "lhr")
        assert second
        self.assertEqual((second.origin, second.destination, second.dep_gate, second.arr_zone), ("LHR", "DUB", "C4", "Europe/Dublin"))
        self.assertIsNone(aeroapi.parse(fixture("two_flights"), DAY, DEPARTS, "AKL"))
        self.assertIsNone(aeroapi.parse(fixture("two_flights"), "2026-11-25", DEPARTS, "JFK"))
        self.assertEqual(aeroapi.parse(fixture("two_flights"), DAY, DEPARTS).origin, "JFK")   # type: ignore[union-attr]

    def test_an_unknown_flight_or_nonsense_has_no_status(self):
        for body in (fixture("unknown_flight"), None, {}, "oops", 7, [], {"flights": None}, {"flights": [None, "x", {}, {"origin": 4}]}):
            with self.subTest(body=body):
                self.assertIsNone(aeroapi.parse(body, DAY, DEPARTS, "JFK"))

    def test_odd_fields_are_left_out_and_never_break_it(self):
        body = fixture("scheduled")
        flight = body["flights"][0]
        flight.update(scheduled_out="soon", estimated_out=5, scheduled_off=None, gate_origin=["B1"], terminal_origin="  ", aircraft_type="x" * 90)
        flight["origin"]["timezone"] = "Nowhere/Land"
        found = aeroapi.parse(body, DAY, DEPARTS, None)
        assert found
        self.assertEqual((found.dep_scheduled, found.dep_zone, found.dep_gate, found.dep_terminal, found.aircraft), (None, None, None, None, "x" * 60))


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.fake = serve_aero(self)
        self.now = DEPARTS - timedelta(hours=24)

    def fetch(self, **kw):
        return aeroapi.fetch(kw.pop("key", KEY), kw.pop("number", "EX101"), kw.pop("day", DAY), DEPARTS, self.now, kw.pop("origin", "JFK"))

    def test_it_asks_for_the_flight_number_in_a_window_around_the_departure_and_sends_only_the_key(self):
        found = self.fetch()
        assert found
        self.assertEqual(found.dep_gate, "B22")
        (call,) = self.fake.calls
        path = urllib.parse.urlsplit(call["path"])
        self.assertEqual(path.path, "/aeroapi/flights/EX101")
        self.assertEqual(dict(urllib.parse.parse_qsl(path.query)),
                         {"ident_type": "designator", "start": "2026-11-20T12:00:00Z", "end": "2026-11-21T12:00:00Z"})
        sent = {k.lower(): v for k, v in call["headers"].items()}
        self.assertEqual(sent["x-apikey"], KEY)
        self.assertEqual(set(sent) - {"host", "accept", "user-agent", "connection", "accept-encoding"}, {"x-apikey"})

    def test_it_asks_flightawares_host_over_https_by_default(self):
        self.assertEqual(aeroapi.Hosts(), aeroapi.Hosts(base="https://aeroapi.flightaware.com/aeroapi", allow_http=False))
        self.assertEqual(aeroapi.HOST, "aeroapi.flightaware.com")

    def test_the_window_is_two_days_ahead_less_the_half_day_around_the_departure_and_five_minutes(self):
        edge = DEPARTS - timedelta(days=2) + aeroapi.SPAN + aeroapi.MARGIN
        self.assertTrue(aeroapi.answerable(DEPARTS, edge))
        self.assertFalse(aeroapi.answerable(DEPARTS, edge - timedelta(minutes=1)))
        self.assertTrue(aeroapi.answerable(DEPARTS, DEPARTS + timedelta(days=9)))
        self.assertFalse(aeroapi.answerable(DEPARTS, DEPARTS + timedelta(days=11)))
        with self.assertRaises(service.Unavailable):
            aeroapi.fetch(KEY, "EX101", DAY, DEPARTS, edge - timedelta(minutes=1), "JFK")
        self.assertEqual(self.fake.calls, [])

    def test_nothing_is_asked_without_a_key_or_for_something_that_isnt_a_flight(self):
        for key in (None, ""):
            with self.assertRaises(service.NotConfigured):
                self.fetch(key=key)
        for number, day in (("EX101/../x", DAY), ("EX101", "2026-11-20/x"), ("ex101", DAY), ("EX101", "tomorrow")):
            with self.assertRaises(service.Unavailable):
                self.fetch(number=number, day=day)
        self.assertEqual(self.fake.calls, [])

    def test_an_unknown_flight_is_none_and_the_other_answers_are_errors(self):
        for code, body in ((200, {"flights": []}), (404, {"title": "Not found"})):
            self.fake.answer = (code, body)
            self.assertIsNone(self.fetch(), (code, body))
        for code, error in ((429, service.RateLimited), (401, service.Refused), (403, service.Refused), (400, service.Unavailable),
                            (500, service.Unavailable), (503, service.Unavailable)):
            self.fake.answer = (code, {"title": "no", "detail": "no"})
            with self.assertRaises(error, msg=code):
                self.fetch()

    def test_an_answer_it_cant_read_or_a_service_it_cant_reach_is_unavailable(self):
        with mock.patch.object(aeroapi.tls, "urlopen") as op:
            op.return_value.__enter__.return_value.read.return_value = b"<html>"
            with self.assertRaises(service.Unavailable):
                self.fetch()
            op.return_value.__enter__.return_value.read.return_value = b"  "
            self.assertIsNone(self.fetch())
            op.side_effect = urllib.error.URLError("no route")
            with self.assertRaises(service.Unavailable):
                self.fetch()
            op.side_effect = TimeoutError()
            with self.assertRaises(service.Unavailable):
                self.fetch()

    def test_the_key_is_never_in_the_log_or_an_error_message(self):
        with no_leaks(self, KEY, sent_ok=True):
            for code, error in ((429, service.RateLimited), (401, service.Refused), (500, service.Unavailable)):
                self.fake.answer = (code, {"detail": f"bad key {KEY}", "key": KEY})
                with self.assertRaises(error) as caught:
                    self.fetch()
                self.assertNotIn(KEY, str(caught.exception))
                self.assertNotIn(KEY, repr(caught.exception.__cause__))
                monitoring.report(caught.exception)
            with mock.patch.object(aeroapi.tls, "urlopen", side_effect=urllib.error.URLError(f"failed for x-apikey: {KEY}")):
                with self.assertRaises(service.Unavailable) as caught:
                    self.fetch()
                self.assertNotIn(KEY, str(caught.exception))
        for text in (f"request failed: x-apikey: {KEY}", f"{{'x-apikey': '{KEY}'}}", f"X-ApiKey={KEY}"):
            self.assertNotIn(KEY, monitoring.scrub(text), text)


class Sources(Household):
    def setUp(self):
        super().setUp()
        self.aero = serve_aero(self)
        flightstatus.save_flightaware(self.c, KEY, None)
        self.c.commit()
        self.book(self.jane)
        self.inside = DEPARTS - timedelta(hours=24)
        self.outside = DEPARTS - timedelta(days=4)

    def only_flightaware(self):
        patch = mock.patch.dict(os.environ, {"RAPIDAPI_KEY": ""})
        patch.start()
        self.addCleanup(patch.stop)

    def spent(self, source, now=None):
        return flightstatus.usage(self.c, now or self.inside, source).used

    def test_inside_the_window_flightaware_answers_and_aerodatabox_is_not_asked(self):
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((len(self.aero.calls), len(self.fake.calls)), (1, 0))
        self.assertEqual(self.held(), "scheduled")
        self.assertEqual(flightstatus._held[("EX101", DAY)][0].dep_gate, "B22")
        self.assertEqual((self.spent("flightaware"), self.spent("aerodatabox")), (1, 0))

    def test_outside_the_window_aerodatabox_answers_and_flightaware_is_not_asked(self):
        self.assertEqual(flightstatus.run_due(self.c, self.outside), 1)
        self.assertEqual((len(self.aero.calls), len(self.fake.calls)), (0, 1))
        self.assertEqual((self.spent("flightaware", self.outside), self.spent("aerodatabox", self.outside)), (0, 1))

    def test_a_flight_flightaware_doesnt_know_is_asked_of_aerodatabox(self):
        self.aero.answer = (200, fixture("unknown_flight"))
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((len(self.aero.calls), len(self.fake.calls)), (1, 1))
        self.assertEqual(self.held(), "delayed")
        self.assertEqual((self.spent("flightaware"), self.spent("aerodatabox")), (1, 1))

    def falls_back(self, code):
        self.aero.answer = (code, {"title": "no"})
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((len(self.aero.calls), len(self.fake.calls)), (1, 1))
        self.assertEqual(self.held(), "delayed")
        self.assertFalse(flightstatus._last_failed(FLIGHT))

    def test_a_server_error_falls_back_to_aerodatabox_and_isnt_a_failed_check(self):
        self.falls_back(500)
        self.assertIsNone(flightstatus.usage(self.c, self.inside, "flightaware").paused)

    def test_a_rate_limit_falls_back_to_aerodatabox_and_pauses_flightaware(self):
        self.falls_back(429)
        self.assertEqual(flightstatus.usage(self.c, self.inside, "flightaware").paused.reason, "rate")   # type: ignore[union-attr]

    def test_a_refused_key_falls_back_to_aerodatabox_and_pauses_flightaware(self):
        self.falls_back(401)
        self.assertEqual(flightstatus.usage(self.c, self.inside, "flightaware").paused.reason, "key")   # type: ignore[union-attr]

    def test_when_both_fail_the_check_is_failed_with_the_last_error(self):
        self.aero.answer = (500, {})
        self.fake.answer = (429, {})
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertTrue(flightstatus._last_failed(FLIGHT))
        self.assertEqual(self.held(), None)
        self.assertEqual(flightstatus.usage(self.c, self.inside, "aerodatabox").paused.reason, "rate")   # type: ignore[union-attr]
        self.assertIsNone(flightstatus.usage(self.c, self.inside, "flightaware").paused)

    def test_only_flightaware_set_up_asks_nothing_outside_its_window(self):
        self.only_flightaware()
        self.assertEqual(flightstatus.run_due(self.c, self.outside), 0)
        self.assertEqual((self.aero.calls, self.fake.calls), ([], []))
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((len(self.aero.calls), self.fake.calls), (1, []))

    def test_only_flightaware_failing_is_a_failure_with_nothing_to_fall_back_to(self):
        self.only_flightaware()
        self.aero.answer = (500, {})
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertTrue(flightstatus._last_failed(FLIGHT))
        self.assertEqual(self.fake.calls, [])

    def test_only_aerodatabox_set_up_never_asks_flightaware(self):
        flightstatus.save_flightaware(self.c, "", None)
        self.c.commit()
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((self.aero.calls, len(self.fake.calls)), ([], 1))
        self.assertEqual([s["name"] for s in flightstatus._overview(self.c, self.inside, [])["sources"]], ["aerodatabox"])

    def test_neither_set_up_is_off(self):
        self.only_flightaware()
        flightstatus.save_flightaware(self.c, "", None)
        self.c.commit()
        self.assertFalse(flightstatus.configured(self.c))
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 0)
        overview = flightstatus._overview(self.c, self.inside, [])
        self.assertEqual((overview["enabled"], overview["sources"], overview["statuses"]), (False, [], []))

    def test_each_source_has_its_own_count_and_limit(self):
        flightstatus.save_flightaware(self.c, None, 3)
        self.c.commit()
        flightstatus.run_due(self.c, self.inside)
        overview = flightstatus._overview(self.c, self.inside, [])
        self.assertEqual([(s["name"], s["used"], s["limit"]) for s in overview["sources"]], [("aerodatabox", 0, 400), ("flightaware", 1, 3)])
        self.assertEqual((overview["used"], overview["limit"]), (0, 400))

    def test_the_default_limit_is_100_and_a_bad_stored_one_is_the_default(self):
        self.assertEqual(flightstatus.flightaware_limit(self.c), 100)
        for junk in ("0", "-4", "lots", ""):
            db.set_setting(self.c, sk.FLIGHTAWARE_LIMIT, junk)
            self.assertEqual(flightstatus.flightaware_limit(self.c), 100, junk)

    def test_the_limit_pauses_flightaware_alone_and_aerodatabox_carries_on(self):
        flightstatus.save_flightaware(self.c, None, 1)
        flightstatus.spend(self.c, self.inside, 1, "flightaware")
        paused = flightstatus.usage(self.c, self.inside, "flightaware").paused
        assert paused
        self.assertEqual(paused.reason, "limit")
        self.assertIsNone(flightstatus.usage(self.c, self.inside, "aerodatabox").paused)
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((self.aero.calls, len(self.fake.calls)), ([], 1))
        self.assertEqual(flightstatus._overview(self.c, self.inside, [])["paused"], None)

    def test_a_source_near_its_limit_keeps_only_the_one_hour_check_and_the_other_source_answers_the_rest(self):
        flightstatus.save_flightaware(self.c, None, 100)
        flightstatus.spend(self.c, self.inside, 90, "flightaware")
        self.assertTrue(flightstatus.usage(self.c, self.inside, "flightaware").reduced)
        self.assertFalse(flightstatus.usage(self.c, self.inside, "aerodatabox").reduced)
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((self.aero.calls, len(self.fake.calls)), ([], 1))
        self.assertEqual((self.spent("flightaware"), self.spent("aerodatabox")), (90, 1))
        flightstatus.drop_held()
        self.assertEqual(flightstatus.run_due(self.c, self.when("1h")), 1)
        self.assertEqual(len(self.aero.calls), 1)

    def test_a_source_near_its_limit_isnt_the_fallback_except_for_the_one_hour_check(self):
        flightstatus.spend(self.c, self.inside, 360, "aerodatabox")
        self.assertTrue(flightstatus.usage(self.c, self.inside, "aerodatabox").reduced)
        self.aero.answer = (500, {})
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
        self.assertEqual((len(self.aero.calls), self.fake.calls), (1, []))
        self.assertEqual(self.spent("aerodatabox"), 360)
        self.assertTrue(flightstatus._last_failed(FLIGHT))
        self.assertEqual(flightstatus.run_due(self.c, self.when("1h")), 1)
        self.assertEqual((len(self.aero.calls), len(self.fake.calls)), (2, 1))
        self.assertEqual(self.held(), "delayed")
        self.assertEqual(self.spent("aerodatabox", self.when("1h")), 361)

    def test_when_every_source_is_paused_the_overview_says_so_and_nothing_is_asked(self):
        flightstatus.save_flightaware(self.c, None, 1)
        flightstatus.spend(self.c, self.inside, 1, "flightaware")
        flightstatus.spend(self.c, self.inside, flightstatus.limit(), "aerodatabox")
        self.assertEqual(flightstatus.run_due(self.c, self.inside), 0)
        self.assertEqual((self.aero.calls, self.fake.calls), ([], []))
        self.assertEqual(flightstatus._overview(self.c, self.inside, [])["paused"]["reason"], "limit")   # type: ignore[index]

    def test_a_rate_limit_pauses_flightaware_for_an_hour(self):
        self.aero.answer = (429, {})
        flightstatus.run_due(self.c, self.inside)
        self.assertEqual(flightstatus._plan(self.c, FLIGHT, self.inside + timedelta(minutes=20)), ["aerodatabox"])
        self.assertEqual(flightstatus._plan(self.c, FLIGHT, self.inside + timedelta(minutes=61)), ["flightaware", "aerodatabox"])

    def test_a_new_key_clears_a_refused_pause_and_only_that(self):
        self.aero.answer = (401, {})
        flightstatus.run_due(self.c, self.inside)
        self.assertEqual(flightstatus.usage(self.c, self.inside, "flightaware").paused.reason, "key")   # type: ignore[union-attr]
        flightstatus.save_flightaware(self.c, KEY + "2", None)
        self.assertIsNone(flightstatus.usage(self.c, self.inside, "flightaware").paused)
        flightstatus._pause(self.c, self.inside, "rate", "flightaware")
        flightstatus.save_flightaware(self.c, KEY + "3", None)
        self.assertEqual(flightstatus.usage(self.c, self.inside, "flightaware").paused.reason, "rate")   # type: ignore[union-attr]

    def test_a_refresh_asks_flightaware_inside_its_window_and_counts_there(self):
        seg = self.c.orm.scalars(select(flightstatus.Segment)).first()
        assert seg
        got = flightstatus.refresh(self.c, self.jane, seg.id, self.inside)
        assert got
        self.assertEqual([s["dep_gate"] for s in got["statuses"]], ["B22"])
        self.assertEqual([(s["name"], s["used"]) for s in got["sources"]], [("aerodatabox", 0), ("flightaware", 1)])
        self.assertEqual(len(self.fake.calls), 0)

    def test_a_refresh_with_only_flightaware_outside_its_window_asks_nothing_and_isnt_an_error(self):
        self.only_flightaware()
        seg = self.c.orm.scalars(select(flightstatus.Segment)).first()
        assert seg
        got = flightstatus.refresh(self.c, self.jane, seg.id, self.outside)
        assert got
        self.assertEqual((got["statuses"], self.aero.calls, self.fake.calls), ([], [], []))

    def test_a_landed_answer_from_flightaware_is_kept_with_its_baggage_claim(self):
        self.aero.answer = (200, fixture("landed"))
        flightstatus.run_due(self.c, ARRIVES + timedelta(minutes=30))
        self.c.orm.expire_all()
        row = self.c.orm.get(FlightStatus, ("EX101", DAY))
        assert row
        self.assertEqual((row.state, row.arr_baggage, row.arr_gate), ("landed", "7", "A12"))

    def test_a_status_check_sends_only_the_flight_number_and_a_time_window(self):
        canaries = ("CANARY-TRAVELLER-Q7ZX", "CANARY-CONFIRM-48213", "CANARY-LOYALTY-99887766")
        guest = people.add_guest(self.c, {"display_name": canaries[0], "first_name": "Canary", "legal_name": canaries[0], "aliases": [canaries[0]]})
        loyalty.add(self.c, {"person_id": guest["id"], "kind": "airline", "program": "Example Miles", "number": canaries[2], "expiry": None, "notes": None})
        seg = self.book(self.jane, {**OUT, "confirmation": canaries[1], "travelers": []}, travelers=[self.jane.person_id, guest["id"]])
        self.c.commit()
        with no_leaks(self, *canaries):
            self.assertEqual(flightstatus.run_due(self.c, self.inside), 1)
            flightstatus.refresh(self.c, self.jane, seg["id"], self.inside + timedelta(hours=1))
        self.assertTrue(self.aero.calls)
        for call in self.aero.calls:
            path = urllib.parse.urlsplit(call["path"])
            self.assertEqual(path.path, "/aeroapi/flights/EX101")
            self.assertEqual(set(dict(urllib.parse.parse_qsl(path.query))), {"ident_type", "start", "end"})
            self.assertEqual({k.lower() for k in call["headers"]} - {"host", "accept", "user-agent", "connection", "accept-encoding"}, {"x-apikey"})

    def test_the_key_never_reaches_the_log_the_database_in_the_clear_or_the_other_service(self):
        self.aero.answer = (401, {"detail": KEY})
        with no_leaks(self, KEY, database=self.path, sent_ok=True):
            flightstatus.run_due(self.c, self.inside)
        for call in self.fake.calls:
            self.assertNotIn(KEY, json.dumps(call))
        raw = self.c.execute(select(Setting.value).where(Setting.key == sk.FLIGHTAWARE_KEY)).scalar()
        self.assertTrue(raw)
        self.assertNotIn(KEY, raw)
        self.assertEqual(flightstatus.flightaware_key(self.c), KEY)


class SettingsRoutes(RouteCase):
    env = {**RouteCase.env, "RAPIDAPI_KEY": ""}

    def setUp(self):
        super().setUp()
        with db.session() as conn:
            for k in (sk.FLIGHTAWARE_KEY, sk.FLIGHTAWARE_LIMIT, sk.FLIGHTAWARE_CALLS, sk.FLIGHTAWARE_MONTH, sk.FLIGHTAWARE_PAUSED):
                db.set_setting(conn, k, None)

    def stored(self):
        with db.session() as conn:
            return conn.execute(select(Setting.value).where(Setting.key == sk.FLIGHTAWARE_KEY)).scalar()

    def test_the_settings_say_whether_a_key_is_set_and_never_what_it_is(self):
        got = self.ok("ana", "GET", "/api/flightaware-settings")
        self.assertEqual((got["has_key"], got["limit"], got["used"], got["paused"]), (False, 100, 0, None))
        self.assertRegex(got["month"], r"^\d{4}-\d\d$")
        with no_leaks(self, KEY):
            saved = self.ok("ana", "POST", "/api/flightaware-settings", {"key": f"  {KEY}  "})
            again = self.ok("ben", "GET", "/api/flightaware-settings")
        self.assertEqual((saved["has_key"], again["has_key"]), (True, True))
        self.assertNotIn(KEY, json.dumps([saved, again]))
        self.assertEqual(set(saved), {"has_key", "limit", "used", "month", "paused"})
        with db.session() as conn:
            self.assertEqual(db.get_setting(conn, sk.FLIGHTAWARE_KEY), KEY)
        self.assertTrue(self.stored())
        self.assertNotIn(KEY, self.stored())

    def test_saving_a_limit_alone_keeps_the_key_and_saving_a_key_alone_keeps_the_limit(self):
        self.ok("ana", "POST", "/api/flightaware-settings", {"key": KEY})
        self.assertEqual(self.ok("ana", "POST", "/api/flightaware-settings", {"limit": 250})["limit"], 250)
        self.assertEqual(self.ok("ana", "GET", "/api/flightaware-settings")["has_key"], True)
        self.ok("ana", "POST", "/api/flightaware-settings", {"key": KEY + "2"})
        self.assertEqual(self.ok("ana", "GET", "/api/flightaware-settings")["limit"], 250)

    def test_an_empty_key_removes_it_and_the_source_is_off(self):
        self.ok("ana", "POST", "/api/flightaware-settings", {"key": KEY})
        with db.session() as conn:
            self.assertEqual(flightstatus.configured_sources(conn), ["flightaware"])
        got = self.ok("ana", "POST", "/api/flightaware-settings", {"key": ""})
        self.assertEqual(got["has_key"], False)
        self.assertIsNone(self.stored())
        with db.session() as conn:
            self.assertEqual(flightstatus.configured_sources(conn), [])
        flights = self.ok("ana", "GET", "/api/flight-status")
        self.assertEqual((flights["enabled"], flights["sources"]), (False, []))

    def test_a_key_makes_flight_status_enabled_with_its_source_listed(self):
        self.ok("ana", "POST", "/api/flightaware-settings", {"key": KEY, "limit": 40})
        flights = self.ok("ben", "GET", "/api/flight-status")
        self.assertEqual((flights["enabled"], flights["used"], flights["limit"]), (True, 0, 40))
        self.assertEqual(flights["sources"], [{"name": "flightaware", "used": 0, "limit": 40, "paused": None}])

    def test_a_key_or_limit_that_isnt_one_is_a_400_that_never_repeats_the_key(self):
        bad = ["two words", "x" * 201, "short", "key;rm", "a\nb" + "c" * 10, 5, True, ["k"]]
        with no_leaks(self, *[b for b in bad if isinstance(b, str) and len(b) >= 8]):
            for key in bad:
                status, err = self.call("ana", "POST", "/api/flightaware-settings", {"key": key})
                self.assertEqual(status, 400, key)
                self.assertNotIn("two words", json.dumps(err))
        for limit in (0, -1, 100001, "lots", True, 2.5):
            self.assertEqual(self.call("ana", "POST", "/api/flightaware-settings", {"limit": limit})[0], 400, limit)
        self.assertEqual(self.ok("ana", "GET", "/api/flightaware-settings")["has_key"], False)
        self.assertEqual(self.ok("ana", "GET", "/api/flightaware-settings")["limit"], 100)

    def test_saving_a_new_key_clears_a_refused_pause(self):
        with db.session() as conn:
            db.set_setting(conn, sk.FLIGHTAWARE_PAUSED, json.dumps({"until": 4102444800, "reason": "key"}))
        self.assertEqual(self.ok("ana", "GET", "/api/flightaware-settings")["paused"]["reason"], "key")   # type: ignore[index]
        self.assertIsNone(self.ok("ana", "POST", "/api/flightaware-settings", {"key": KEY})["paused"])

    def test_the_settings_are_out_of_reach_of_assistants(self):
        for path in ("/api/flightaware-settings",):
            self.assertTrue(mcp_access.blocked(path))
        self.assertNotIn("/api/flightaware-settings", mcp_access.READABLE)

    def test_usage_is_the_months_calls_of_this_source(self):
        with db.session() as conn:
            now = datetime.now(UTC)
            flightstatus.spend(conn, now, 4, "flightaware")
            flightstatus.spend(conn, now, 9, "aerodatabox")
        self.ok("ana", "POST", "/api/flightaware-settings", {"key": KEY})
        got = self.ok("ana", "GET", "/api/flightaware-settings")
        self.assertEqual(got["used"], 4)


if __name__ == "__main__":
    unittest.main()
