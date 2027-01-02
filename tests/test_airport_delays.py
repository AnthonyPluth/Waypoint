import contextlib
import io
import threading
import unittest
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from sqlalchemy import delete

from tests.privacy import no_leaks
from tests.shared import DbCase
from tests.test_trips import RouteCase
from waypoint import oidc, tls
from waypoint.domain import airportdelays, flightstatus, loyalty, people, trips
from waypoint.domain.visibility import Viewer
from waypoint.providers import faa
from waypoint.providers import flightstatus as service
from waypoint.server import jobs, mcp_access, mcp_http
from waypoint.server.api import airportdelays as route
from waypoint.storage import db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import FlightArrival, FlightStatus

DOCUMENT = (Path(__file__).parent / "fixtures" / "faa" / "delays.xml").read_bytes()
UPDATED = datetime(2026, 11, 20, 20, 5, 12, tzinfo=UTC)
NOW = datetime(2026, 11, 20, 20, 6, tzinfo=UTC)
DEPARTS = datetime(2026, 11, 21, 0, 0, tzinfo=UTC)
ARRIVES = datetime(2026, 11, 21, 7, 10, tzinfo=UTC)
KEY = "made-up-flight-key-5d2c77f0"
DAY = "2026-11-20"
OUT = {"kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": "2026-11-20T19:00", "end_local": "2026-11-21T07:10",
       "details": {"flight_number": "EX 101"}}
ABROAD = {"kind": "flight", "origin": "LHR", "destination": "CDG", "start_local": "2026-11-20T21:00", "end_local": "2026-11-20T23:20",
          "details": {"flight_number": "EX 303"}}
HOME = {"kind": "flight", "origin": "LHR", "destination": "JFK", "start_local": "2026-11-20T17:00", "end_local": "2026-11-20T20:10",
        "details": {"flight_number": "EX 202"}}
ISLANDS = {"kind": "flight", "origin": "NRT", "destination": "GUM", "start_local": "2026-11-21T09:30", "end_local": "2026-11-21T14:15",
           "details": {"flight_number": "EX 404"}}
JFK_STOP = {"airport": "JFK", "kind": "ground_stop", "reason": "low ceilings", "until": "9:45 pm EST", "average": None, "shortest": None, "longest": None, "trend": None}
JFK_HELD = {"airport": "JFK", "kind": "ground_delay", "reason": "wind", "until": None, "average": 62, "shortest": None, "longest": 180, "trend": None}
JFK_LEAVING = {"airport": "JFK", "kind": "departures", "reason": "traffic volume", "until": None, "average": None, "shortest": 16, "longest": 30, "trend": "better"}
JFK_LANDING = {"airport": "JFK", "kind": "arrivals", "reason": "traffic volume", "until": None, "average": None, "shortest": 31, "longest": 45, "trend": "worse"}


class FakeFaa(HTTPServer):

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.server.calls.append({"line": self.requestline, "headers": dict(self.headers), "body": self.rfile.read(length)})   # type: ignore[attr-defined]
                code, raw, extra = self.server.reply   # type: ignore[attr-defined]
                self.send_response(code)
                for name, value in {"Content-Type": "application/xml", "Content-Length": str(len(raw)), **extra}.items():
                    self.send_header(name, value)
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(raw)
            do_GET = do_POST = do_HEAD = answer
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls: list[dict] = []
        self.reply: tuple[int, bytes, dict[str, str]] = (200, DOCUMENT, {})


def started(case) -> FakeFaa:
    fake = FakeFaa()
    threading.Thread(target=fake.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    case.addCleanup(fake.server_close)
    case.addCleanup(fake.shutdown)
    return fake


def serve_faa(case) -> FakeFaa:
    fake = started(case)
    patch = mock.patch.object(faa, "SOURCE", faa.Source(f"http://127.0.0.1:{fake.server_port}/api/airport-status-information", allow_http=True))
    patch.start()
    case.addCleanup(patch.stop)
    return fake


def document(body: str, head: str = "") -> bytes:
    return f"{head}<AIRPORT_STATUS_INFORMATION>{body}</AIRPORT_STATUS_INFORMATION>".encode()


def stop(**fields: str) -> bytes:
    inside = "".join(f"<{name}>{value}</{name}>" for name, value in fields.items())
    return document(f"<Delay_type><Ground_Stop_List><Program>{inside}</Program></Ground_Stop_List></Delay_type>")


def held(**fields: str) -> bytes:
    inside = "".join(f"<{name}>{value}</{name}>" for name, value in fields.items())
    return document(f"<Delay_type><Ground_Delay_List><Ground_Delay>{inside}</Ground_Delay></Ground_Delay_List></Delay_type>")


def general(way: str, inside: str) -> bytes:
    return document("<Delay_type><Arrival_Departure_Delay_List><Delay><ARPT>MIA</ARPT>"
                    f"<Arrival_Departure {way}>{inside}</Arrival_Departure></Delay></Arrival_Departure_Delay_List></Delay_type>")


class ParseTests(unittest.TestCase):
    def test_each_kind_of_delay_is_read_and_flows_and_closures_are_left_out(self):
        found = faa.parse(DOCUMENT)
        self.assertEqual(found.updated, UPDATED)
        self.assertEqual(found.delays, (
            faa.Delay("ATL", "ground_stop", "thunderstorms", until="12:30 pm EST"),
            faa.Delay("JFK", "ground_stop", "low ceilings", until="9:45 pm EST"),
            faa.Delay("SAN", "ground_delay", "airport volume", average=37, longest=71),
            faa.Delay("JFK", "ground_delay", "wind", average=62, longest=180),
            faa.Delay("MIA", "departures", "thunderstorms", shortest=46, longest=60, trend="worse"),
            faa.Delay("JFK", "departures", "traffic volume", shortest=16, longest=30, trend="better"),
            faa.Delay("JFK", "arrivals", "traffic volume", shortest=31, longest=45, trend="worse")))

    def test_an_empty_list_has_no_delays(self):
        self.assertEqual(faa.parse(document("")), faa.Report((), None))

    def test_every_field_but_the_airport_is_optional_and_a_malformed_one_is_dropped(self):
        bare = faa.Delay("ATL", "ground_stop")
        for fields in ({}, {"End_Time": "soon"}, {"End_Time": "25:30 pm EST"}, {"End_Time": "12:30 pm &lt;b&gt;"}, {"Reason": "&lt;script&gt;"},
                       {"Reason": "x" * 61}, {"Reason": "y" * 121}, {"Reason": "other"}, {"Reason": "ZDV"}, {"Reason": "  "}):
            with self.subTest(fields=fields):
                self.assertEqual(faa.parse(stop(ARPT="ATL", **fields)).delays, (bare,))
        for fields in ({}, {"Avg": "a while"}, {"Avg": "-5 minutes"}, {"Avg": "0 minutes"}, {"Avg": "2 hours", "Max": "1 hour"}):
            with self.subTest(fields=fields):
                self.assertEqual(faa.parse(held(ARPT="SAN", **fields)).delays, (faa.Delay("SAN", "ground_delay"),))
        self.assertEqual(faa.parse(general('Type="Arrival"', "<Min>?</Min><Trend>Sideways</Trend>")).delays, (faa.Delay("MIA", "arrivals"),))

    def test_an_entry_with_no_airport_or_no_direction_is_dropped(self):
        for raw in (stop(Reason="wind"), stop(ARPT="atl"), stop(ARPT="1G4"), stop(ARPT="ATLX"), held(Avg="37 minutes"), general("", "<Min>46 minutes</Min>"),
                    general('Type="Sideways"', "<Min>46 minutes</Min>")):
            with self.subTest(raw=raw):
                self.assertEqual(faa.parse(raw).delays, ())

    def test_the_faas_codes_are_read_as_plain_words(self):
        for said, plain in (("WX:Thunderstorms", "thunderstorms"), ("TM Initiatives:STOP:WX", "weather"), ("VOL:Volume", "traffic volume"),
                            ("RWY:Runway construction", "runway construction"), ("EQ", "equipment"), ("VIP Movement", "VIP movement"), ("snow or ice.", "snow or ice")):
            with self.subTest(said=said):
                self.assertEqual(faa.parse(stop(ARPT="ATL", Reason=said)).delays, (faa.Delay("ATL", "ground_stop", plain),))

    def test_a_document_with_a_dtd_or_an_entity_is_refused_before_it_is_parsed(self):
        bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]>'
        for raw in (document("", bomb), document("", "<!DOCTYPE AIRPORT_STATUS_INFORMATION SYSTEM 'http://192.0.2.1/x.dtd'>"), document("", "<!doctype x>"),
                    document("<!ENTITY a 'b'>"), document("", bomb).decode().encode("utf-16")):
            with self.subTest(raw=raw[:40]), mock.patch.object(faa.ET, "fromstring", side_effect=AssertionError("parsed")), self.assertRaises(faa.Unavailable):
                faa.parse(raw)

    def test_a_document_that_isnt_the_list_is_refused(self):
        for raw in (b"", b"oops", b"<html></html>", b"<AIRPORT_STATUS_INFORMATION>", b"\xff\xfe\x00", b'{"delays": []}'):
            with self.subTest(raw=raw), self.assertRaises(faa.Unavailable):
                faa.parse(raw)

    def test_a_declared_encoding_cant_change_how_the_text_is_read(self):
        self.assertEqual(faa.parse(document("", '<?xml version="1.0" encoding="UTF-16"?>')), faa.Report((), None))


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.fake = serve_faa(self)

    def test_it_asks_the_faas_host_over_https_for_the_one_address_and_sends_nothing_else(self):
        with mock.patch.object(faa, "SOURCE", faa.Source()), mock.patch.object(tls, "urlopen", side_effect=OSError) as opened, self.assertRaises(faa.Unavailable):
            faa.fetch()
        (req, _timeout), options = opened.call_args
        self.assertEqual((req.full_url, req.get_method(), req.data, req.header_items()),
                         ("https://nasstatus.faa.gov/api/airport-status-information", "GET", None, [("User-agent", "Mozilla/5.0")]))
        self.assertFalse(options["allow_http"])

    def test_what_arrives_is_a_plain_get(self):
        self.assertEqual(faa.fetch().updated, UPDATED)
        [call] = self.fake.calls
        self.assertEqual((call["line"], call["body"]), ("GET /api/airport-status-information HTTP/1.1", b""))
        self.assertEqual(sorted(call["headers"]), ["Accept-Encoding", "Connection", "Host", "User-Agent"])
        self.assertEqual(call["headers"]["User-Agent"], "Mozilla/5.0")

    def test_a_redirect_is_never_followed(self):
        other = started(self)
        for code in (301, 302, 303, 307, 308):
            self.fake.reply = (code, b"", {"Location": f"http://127.0.0.1:{other.server_port}/elsewhere"})
            with self.subTest(code=code), self.assertRaises(faa.Unavailable):
                faa.fetch()
        self.assertEqual((len(self.fake.calls), other.calls), (5, []))

    def test_an_oversized_answer_an_error_or_an_unreachable_service_is_unavailable(self):
        padding = b" " * (faa.MAX_BYTES - len(DOCUMENT))
        self.fake.reply = (200, DOCUMENT + padding, {})
        self.assertEqual(len(faa.fetch().delays), 7)
        for reply in ((200, DOCUMENT + padding + b" ", {}), (500, DOCUMENT, {}), (403, b"", {}), (204, b"", {})):
            self.fake.reply = reply
            with self.subTest(code=reply[0]), self.assertRaises(faa.Unavailable):
                faa.fetch()
        with mock.patch.object(tls, "urlopen", side_effect=TimeoutError), self.assertRaises(faa.Unavailable):
            faa.fetch()


class Household(DbCase):
    def setUp(self):
        super().setUp()
        for forget in (flightstatus.drop_held, airportdelays.forget):
            forget()
            self.addCleanup(forget)
        self.fake = serve_faa(self)
        db.set_setting(self.c, sk.AERODATABOX_KEY, KEY)
        oidc.remember_user(self.c, "u-jane", "u-jane@example.com", "Jane Doe", None)
        oidc.remember_user(self.c, "u-sam", "u-sam@example.com", "Sam Doe", None)
        self.jane, self.sam = (Viewer(people.person_for_sub(self.c, sub)) for sub in ("u-jane", "u-sam"))
        self.c.commit()

    def book(self, fields=OUT, who=None, **extra):
        who = who or self.jane
        got = trips.add_segment(self.c, who, {**fields, "travelers": [{"person_id": who.person_id, "name": None}], **extra})
        assert got
        self.c.commit()
        return got

    def asks(self, now: datetime = NOW) -> int:
        before = len(self.fake.calls)
        airportdelays.run(self.c, now)
        return len(self.fake.calls) - before

    def says(self, state: str, **fields) -> None:
        found = service.Status(state=state, origin="JFK", destination="LHR", dep_zone="America/New_York", arr_zone="Europe/London", **fields)
        flightstatus.hold("EX101", DAY, found, NOW - timedelta(days=1), ARRIVES + timedelta(days=2))

    def shown(self, who=None, now: datetime = NOW) -> list[tuple[int, list[tuple[str, str]]]]:
        flights = airportdelays.overview(self.c, who or self.jane, now)["flights"]
        return [(flight["segment_id"], [(delay["airport"], delay["kind"]) for delay in flight["delays"]]) for flight in flights]


class AskingTests(Household):
    def test_it_is_asked_once_in_10_minutes_however_often_the_job_runs_and_however_many_flights_there_are(self):
        self.book()
        self.book(who=self.sam)
        self.book(HOME)
        asked = [minute for minute in range(0, 61) if self.asks(NOW + timedelta(minutes=minute))]
        self.assertEqual(asked, [0, 10, 20, 30, 40, 50, 60])

    def test_opening_the_page_never_asks(self):
        self.book()
        airportdelays.overview(self.c, self.jane, NOW)
        self.assertEqual(self.fake.calls, [])

    def test_nothing_is_asked_while_live_status_is_off_or_in_the_demo(self):
        self.book()
        for key in (None, service.DEMO_KEY):
            for setting in (sk.AERODATABOX_KEY, sk.FLIGHTAWARE_KEY):
                db.set_setting(self.c, setting, key)
            self.assertEqual(self.asks(), 0, key)
        db.set_setting(self.c, sk.FLIGHTAWARE_KEY, KEY)
        self.assertEqual(self.asks(), 1)

    def test_nothing_is_asked_by_the_app_without_a_server(self):
        self.book()
        with mock.patch.object(db, "on_phone", return_value=True):
            self.assertEqual(self.asks(), 0)
        self.assertEqual(self.asks(), 1)

    def test_nothing_is_asked_with_no_flight_or_none_that_touches_the_united_states(self):
        self.assertEqual(self.asks(), 0)
        self.book(ABROAD)
        self.assertEqual(self.asks(), 0)
        self.book(ISLANDS)
        self.assertEqual(self.asks(datetime(2026, 11, 21, 1, 0, tzinfo=UTC)), 1)

    def test_it_is_asked_from_6_hours_before_the_flight_until_6_hours_after_it_should_have_landed(self):
        self.book()
        for at, times in ((DEPARTS - timedelta(hours=6, minutes=1), 0), (DEPARTS - timedelta(hours=6), 1), (DEPARTS + timedelta(hours=3), 1),
                          (ARRIVES + flightstatus.LATE, 1), (ARRIVES + flightstatus.LATE + timedelta(minutes=20), 0)):
            with self.subTest(at=at):
                self.assertEqual(self.asks(at), times)

    def test_the_6_hours_are_counted_from_the_time_the_flight_is_expected_to_leave(self):
        self.book()
        self.says("delayed", dep_scheduled=f"{DAY}T19:00", dep_estimated="2026-11-21T01:00")
        self.assertEqual(self.asks(NOW), 0)
        self.assertEqual(self.asks(NOW + timedelta(hours=4)), 1)

    def test_nothing_is_asked_once_the_flight_has_landed_or_was_cancelled_or_diverted(self):
        self.book()
        for state in ("landed", "cancelled", "diverted"):
            self.says(state)
            self.assertEqual(self.asks(), 0, state)
        self.says("departed")
        self.assertEqual(self.asks(), 1)

    def test_nothing_is_asked_once_a_phone_has_seen_it_land(self):
        seg = self.book()
        db.insert_ignore(self.c, FlightArrival, {"segment_id": seg["id"], "flight_number": "EX101", "date": DAY, "seen_at": NOW.timestamp()}, key=["segment_id"])
        self.assertEqual(self.asks(), 0)
        self.c.execute(delete(FlightArrival))
        self.assertEqual(self.asks(), 1)

    def test_a_flight_live_status_cant_watch_is_never_asked_for(self):
        self.book(OUT | {"details": {}})
        self.book(OUT | {"status": "cancelled"})
        self.assertEqual(self.asks(), 0)

    def test_a_failure_logs_one_fixed_line_and_is_tried_10_minutes_later(self):
        self.book()
        self.fake.reply = (503, b"CANARY-BODY-7731", {})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            asked = [minute for minute in (0, 5, 10) if self.asks(NOW + timedelta(minutes=minute))]
        lines = (out.getvalue() + err.getvalue()).strip().splitlines()
        self.assertEqual((asked, len(lines)), ([0, 10], 2))
        for line in lines:
            self.assertIn("Airport delays: the FAA's list couldn't be read (the service refused); Waypoint tries again in 10 minutes.", line)
        self.assertEqual(self.shown(now=NOW + timedelta(minutes=10)), [])

    def test_the_scheduler_round_runs_it_and_reports_a_failure_without_its_text(self):
        secret = "CANARY-ROW-4410"
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(flightstatus, "run_due", return_value=0), mock.patch.object(airportdelays, "run", side_effect=RuntimeError(secret)) as run, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            jobs.check_flights()
        (_, now), _ = run.call_args
        self.assertIsNotNone(now.tzinfo)
        self.assertNotIn(secret, out.getvalue() + err.getvalue())
        self.assertIn("RuntimeError", err.getvalue())

    def test_nothing_about_a_trip_is_sent_logged_or_stored(self):
        canaries = ("Zebedee Canaryson", "ZX81QW99", "ZQ 9087X", "EXMILES-99120044")
        guest = people.add_guest(self.c, {"display_name": canaries[0], "first_name": None, "legal_name": None, "aliases": []})
        loyalty.add(self.c, {"person_id": guest["id"], "kind": "airline", "program": "Example Miles", "number": canaries[3], "expiry": None, "notes": None})
        trips.add_segment(self.c, self.jane, {**OUT, "confirmation": canaries[1], "details": {"flight_number": canaries[2]},
                                              "travelers": [{"person_id": guest["id"], "name": None}, {"person_id": self.jane.person_id, "name": None}]})
        self.c.commit()
        with no_leaks(self, *canaries):
            self.assertEqual(self.asks(), 1)
            self.fake.reply = (500, b"", {})
            self.assertEqual(self.asks(NOW + timedelta(minutes=10)), 1)
        for call in self.fake.calls:
            sent = f"{call['line']} {call['headers']} {call['body']!r}"
            self.assertEqual([word for word in ("9087", "JFK", "LHR", "2026") if word in sent], [])
        self.assertEqual(self.c.orm.query(FlightStatus).count(), 0)


class ShowingTests(Household):
    def test_a_flights_departure_and_arrival_airports_each_show_what_affects_it(self):
        out, home = self.book(), self.book(HOME)
        self.asks()
        found = airportdelays.overview(self.c, self.jane, NOW)["flights"]
        self.assertEqual(found, [
            {"segment_id": out["id"], "as_of": "2026-11-20T20:05:12+00:00", "delays": [JFK_STOP, JFK_HELD, JFK_LEAVING]},
            {"segment_id": home["id"], "as_of": "2026-11-20T20:05:12+00:00", "delays": [JFK_STOP, JFK_HELD, JFK_LANDING]}])

    def test_a_delay_at_both_ends_of_a_flight_is_said_once(self):
        loop = self.book(OUT | {"destination": "JFK", "end_local": "2026-11-20T21:00"})
        self.asks()
        self.assertEqual(self.shown(), [(loop["id"], [("JFK", "ground_stop"), ("JFK", "ground_delay"), ("JFK", "departures"), ("JFK", "arrivals")])])

    def test_someone_who_cant_see_the_flight_gets_nothing_about_it(self):
        self.book()
        self.asks()
        self.assertEqual(len(self.shown()), 1)
        self.assertEqual(airportdelays.overview(self.c, self.sam, NOW), {"flights": []})
        self.assertEqual(airportdelays.overview(self.c, Viewer(None), NOW), {"flights": []})

    def test_an_airport_abroad_never_matches_the_faas_code(self):
        self.book(ABROAD)
        self.book()
        self.fake.reply = (200, stop(ARPT="LHR"), {})
        self.assertEqual(self.asks(), 1)
        self.assertEqual(self.shown(), [])

    def test_a_flight_outside_the_window_or_that_has_landed_shows_nothing(self):
        self.book()
        later = self.book(OUT | {"start_local": "2026-11-21T19:00", "end_local": "2026-11-22T07:10"})
        self.asks()
        self.assertNotIn(later["id"], [segment_id for segment_id, _ in self.shown()])
        self.says("landed")
        self.assertEqual(self.shown(), [])

    def test_an_answer_is_shown_for_30_minutes_from_the_faas_own_time_while_later_requests_fail(self):
        self.book()
        self.asks()
        self.fake.reply = (500, b"", {})
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.asks(NOW + timedelta(minutes=10)), 1)
        self.assertEqual(len(self.shown(now=UPDATED + timedelta(minutes=29, seconds=59))), 1)
        self.assertEqual(self.shown(now=UPDATED + timedelta(minutes=30)), [])
        self.assertIsNone(airportdelays._answer)

    def test_a_list_the_faa_stopped_updating_is_never_shown(self):
        self.book()
        self.fake.reply = (200, DOCUMENT.replace(b"20:05:12", b"19:30:00"), {})
        self.assertEqual(self.asks(), 1)
        self.assertEqual(self.shown(), [])

    def test_a_list_with_no_time_or_one_ahead_of_the_servers_counts_from_when_it_was_asked_for(self):
        self.book()
        for minute, said in enumerate((b"soon", b"Fri Nov 20 23:59:00 2026 GMT")):
            airportdelays.forget()
            self.fake.reply = (200, DOCUMENT.replace(b"Fri Nov 20 20:05:12 2026 GMT", said), {})
            at = NOW + timedelta(minutes=minute)
            self.asks(at)
            self.assertEqual(airportdelays.overview(self.c, self.jane, at)["flights"][0]["as_of"], at.isoformat(timespec="seconds"))

    def test_turning_live_status_off_shows_nothing(self):
        self.book()
        self.asks()
        db.set_setting(self.c, sk.AERODATABOX_KEY, None)
        self.assertEqual(self.shown(), [])


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


class RouteTests(RouteCase):
    def setUp(self):
        super().setUp()
        airportdelays.forget()
        self.addCleanup(airportdelays.forget)
        self.fake = serve_faa(self)
        clock = mock.patch.object(route, "datetime", Clock)
        clock.start()
        self.addCleanup(clock.stop)
        self.mine = self.book("ana", OUT, travelers=[{"person_id": self.person["ana"]}])
        with db.session() as conn:
            db.set_setting(conn, sk.AERODATABOX_KEY, KEY)
            airportdelays.run(conn, NOW)

    def test_each_person_gets_the_delays_of_the_flights_they_can_see(self):
        self.assertEqual(self.ok("ana", "GET", "/api/airport-delays"),
                         {"flights": [{"segment_id": self.mine["id"], "as_of": "2026-11-20T20:05:12+00:00", "delays": [JFK_STOP, JFK_HELD, JFK_LEAVING]}]})
        for stranger in ("ben", "cy"):
            self.assertEqual(self.ok(stranger, "GET", "/api/airport-delays"), {"flights": []})
        self.assertEqual(len(self.fake.calls), 1)

    def test_an_assistant_is_refused(self):
        self.assertTrue(mcp_access.blocked("/api/airport-delays"))
        self.assertIsNone(mcp_http.needs("GET", "/api/airport-delays"))


if __name__ == "__main__":
    unittest.main()
