import json
import os
import threading
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from sqlalchemy import select

from tests.privacy import no_leaks
from tests.shared import ServerCase, fetch
from tests.test_flightstatus import FLIGHT, OUT, Household, fixture, status
from waypoint import monitoring, oidc
from waypoint.domain import flightalerts, flightkeys, flightnotify, flightstatus, reminders
from waypoint.providers import flightstatus as service
from waypoint.server import flight_hook
from waypoint.storage import db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import FlightAlert, FlightStatus, PushDevice, Segment, Setting

API_KEY = "made-up-rapidapi-key-7d41c9aa"
REPLACEMENT = "made-up-replacement-key"
PUBLIC = "https://waypoint.example.com"
MARKET_PATH = "/api/v1/aedbx/aerodatabox"
FIRST_DAY = datetime(2026, 11, 20, 6, 0, tzinfo=UTC)
ON_TIME, DELAYED, DEPARTED, LANDED = status("on_time"), status("delayed_gate_change"), status("departed"), status("landed")
SUB_ID = "0b6f5cde-4f0e-4a39-a2f5-6a0f1d6c1c11"


def body_of(*names: str, balance: int | None = None, number: str = "EX 101", **changes):
    flights = []
    for name in names:
        flight = json.loads(json.dumps(fixture(name)))[0]
        flight["number"] = number
        flights.append(flight)
    return {"flights": flights, **({"balance": {"creditsRemaining": balance}} if balance is not None else {})}


def with_belt(name: str, belt: str, desk: str | None = None):
    flight = json.loads(json.dumps(fixture(name)))[0]
    flight["arrival"]["baggageBelt"] = belt
    if desk:
        flight["departure"]["checkInDesk"] = desk
    return [flight]


class FakeMarket(HTTPServer):

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_any(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                self.server.calls.append((self.command, self.path, body, {k.lower(): v for k, v in self.headers.items()}))
                asked = (self.command, self.path.split("?")[0].rsplit("/", 1)[-1])
                code, answer = self.server.answers.get((*asked, self.headers.get("x-rapidapi-key") or self.headers.get("x-api-market-key")), self.server.answers.get(asked, (200, {})))
                if self.command == "POST" and "webhook" in self.path:
                    code, answer = self.server.answers.get("subscribe", (200, {"id": SUB_ID}))
                if self.command == "POST" and "refill" in self.path:
                    self.server.credits += body["credits"]
                    answer = {"creditsRemaining": self.server.credits}
                if self.command == "GET" and "balance" in self.path:
                    answer = {"creditsRemaining": self.server.credits}
                raw = json.dumps(answer).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_DELETE = handle_any
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls: list[tuple] = []
        self.credits = 0
        self.answers: dict = {}

    def made(self, method: str) -> list[tuple]:
        return [c for c in self.calls if c[0] == method]


def serve_market(case) -> FakeMarket:
    fake = FakeMarket()
    threading.Thread(target=fake.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    case.addCleanup(fake.server_close)
    case.addCleanup(fake.shutdown)
    patches = [mock.patch.dict(os.environ, {"WAYPOINT_PUBLIC_URL": PUBLIC}),
               mock.patch.object(service, "HOSTS", service.Hosts(base=f"http://127.0.0.1:{fake.server_port}", market=f"http://127.0.0.1:{fake.server_port}{MARKET_PATH}", allow_http=True)),
               mock.patch.object(flightalerts, "PACE", 0)]
    for p in patches:
        p.start()
        case.addCleanup(p.stop)
    flightalerts._warned.clear()
    flightalerts.fresh_start()
    case.addCleanup(flightalerts.fresh_start)
    return fake


def ending(now) -> flightalerts._Canceller:
    return flightalerts._Canceller(service.unsubscribe, [API_KEY], now)


class Messages(unittest.TestCase):

    def test_a_gate_change_says_from_and_to(self):
        self.assertEqual(flightnotify.changes("AA102", replace(ON_TIME, dep_gate="B14"), replace(ON_TIME, dep_gate="C3")), ["AA 102 gate changed: B14 → C3"])

    def test_a_terminal_change_and_a_new_arrival_gate(self):
        lines = flightnotify.changes("EX101", ON_TIME, replace(ON_TIME, dep_terminal="8", arr_gate="A4"))
        self.assertEqual(lines, ["EX 101 terminal changed: 7 → 8", "EX 101 arrives at gate A4"])

    def test_the_first_baggage_claim_and_a_change_of_belt(self):
        self.assertEqual(flightnotify.changes("AA102", LANDED, replace(LANDED, arr_baggage="7")), ["Baggage claim for AA 102: belt 7"])
        self.assertEqual(flightnotify.changes("AA102", replace(LANDED, arr_baggage="7"), replace(LANDED, arr_baggage="9")),
                         ["Baggage claim for AA 102 changed: belt 7 → 9"])
        self.assertEqual(flightnotify.changes("AA102", replace(LANDED, arr_baggage="7"), replace(LANDED, arr_baggage="7")), [])

    def test_the_first_sighting_announces_no_gate_but_does_announce_a_claim_or_a_cancellation(self):
        self.assertEqual(flightnotify.changes("EX101", None, ON_TIME), [])
        self.assertEqual(flightnotify.changes("EX101", None, replace(LANDED, arr_baggage="3"))[-1], "Baggage claim for EX 101: belt 3")
        self.assertEqual(flightnotify.changes("EX101", None, status("cancelled")), ["EX 101 cancelled"])

    def test_becoming_delayed_moving_by_15_minutes_and_being_back_on_time(self):
        self.assertEqual(flightnotify.changes("EX101", ON_TIME, replace(DELAYED, dep_gate="B22", arr_gate=None)),
                         ["EX 101 delayed: now departs JFK at 19:50"])
        later = replace(DELAYED, dep_estimated="2026-11-20T20:10")
        self.assertEqual(flightnotify.changes("EX101", DELAYED, later), ["EX 101 now departs JFK at 20:10 (was 19:50)"])
        self.assertEqual(flightnotify.changes("EX101", DELAYED, replace(DELAYED, dep_estimated="2026-11-20T20:00")), [])
        self.assertEqual(flightnotify.changes("EX101", replace(DELAYED, dep_gate="B22", arr_gate=None), replace(ON_TIME)), ["EX 101 back on time"])

    def test_departed_landed_cancelled_and_diverted(self):
        self.assertEqual(flightnotify.changes("EX101", ON_TIME, DEPARTED)[0], "EX 101 departed JFK")
        self.assertEqual(flightnotify.changes("EX101", DEPARTED, LANDED)[0], "EX 101 landed at LHR")
        self.assertEqual(flightnotify.changes("EX101", ON_TIME, status("cancelled"))[0], "EX 101 cancelled")
        self.assertEqual(flightnotify.changes("EX101", DEPARTED, status("diverted"))[0], "EX 101 diverted")

    def test_the_arrival_estimate_moving_after_departure_is_announced(self):
        later = replace(DEPARTED, arr_estimated="2026-11-21T07:40")
        self.assertEqual(flightnotify.changes("EX101", DEPARTED, later), ["EX 101 now arrives at LHR at 07:40 (was 07:05)"])

    def test_a_long_list_is_cut_to_four_lines(self):
        message = flightnotify.message([f"line {i}" for i in range(7)], "flight-12", 4, "JFK → LHR")
        self.assertEqual((message["title"], message["body"].count("\n"), message["body"].endswith("and 3 more")), ("line 0", 3, True))

    def test_nothing_in_a_message_is_a_loyalty_or_other_person_field(self):
        text = json.dumps(flightnotify.changes("EX101", ON_TIME, replace(LANDED, arr_baggage="7")))
        for word in ("loyalty", "confirmation", "seat", "passport"):
            self.assertNotIn(word, text.lower())


class ParseTests(unittest.TestCase):

    def test_the_baggage_belt_and_the_check_in_desk_are_parsed(self):
        found = service.parse(with_belt("landed", "7", "C12-14"))
        assert found
        self.assertEqual((found.arr_baggage, found.dep_check_in), ("7", "C12-14"))
        self.assertIsNone(status("landed").arr_baggage)

    def test_a_delivery_has_a_number_a_day_a_status_and_the_balance(self):
        got = service.parse_delivery(body_of("on_time", "landed", balance=42, number="ex 101"))
        self.assertEqual([(d.number, d.day, d.status.state, d.balance) for d in got], [("EX101", "2026-11-20", "scheduled", 42), ("EX101", "2026-11-20", "landed", 42)])

    def test_anything_that_is_not_a_delivery_is_nothing(self):
        for junk in (None, [], {}, {"flights": "x"}, {"flights": [None, 4, {"number": "EX101"}]}, {"flights": [{"status": "Arrived"}]}):
            with self.subTest(junk=junk):
                self.assertEqual(service.parse_delivery(junk), [])

    def test_a_balance_that_is_not_a_whole_number_is_ignored(self):
        body = body_of("on_time")
        body["balance"] = {"creditsRemaining": True}
        self.assertIsNone(service.parse_delivery(body)[0].balance)


class AlertsClient(Household):

    def setUp(self):
        super().setUp()
        self.market = serve_market(self)
        db.set_setting(self.c, sk.AERODATABOX_KEY, API_KEY)
        self.c.commit()

    def test_every_alert_request_goes_to_rapidapi_with_the_flight_status_key_and_nothing_else(self):
        hook = f"{PUBLIC}/hooks/flight-status/abc"
        self.assertEqual(service.subscribe(API_KEY, "EX101", hook), SUB_ID)
        service.credits_left(API_KEY)
        service.refill(API_KEY, 10)
        service.unsubscribe(API_KEY, SUB_ID)
        self.assertEqual([c[:3] for c in self.market.calls], [
            ("POST", "/subscriptions/webhook/FlightByNumber/EX101?useCredits=true", {"url": hook, "maxDeliveryRetries": 0}),
            ("GET", "/subscriptions/balance", None),
            ("POST", "/subscriptions/balance/refill", {"credits": 10}),
            ("DELETE", f"/subscriptions/webhook/{SUB_ID}", None)])
        plain = {"host", "accept", "accept-encoding", "connection", "content-type", "content-length", "user-agent"}
        for call in self.market.calls:
            self.assertEqual({k: v for k, v in call[3].items() if k not in plain},
                             {"x-rapidapi-key": API_KEY, "x-rapidapi-host": "aerodatabox.p.rapidapi.com"})
        self.assertEqual(service.Hosts().base, "https://aerodatabox.p.rapidapi.com")

    def test_deleting_a_subscription_that_is_already_gone_is_fine_and_other_failures_are_not(self):
        self.assertTrue(service.unsubscribe(API_KEY, SUB_ID))
        self.market.answers[("DELETE", SUB_ID)] = (404, {})
        self.assertFalse(service.unsubscribe(API_KEY, SUB_ID))
        self.market.answers[("DELETE", SUB_ID)] = (500, {})
        with self.assertRaises(service.Unavailable):
            service.unsubscribe(API_KEY, SUB_ID)
        self.assertFalse(service.unsubscribe(API_KEY, "not an id/../x"))
        self.assertEqual(len(self.market.made("DELETE")), 3)

    def test_the_balance_and_a_refill(self):
        self.market.credits = 3
        self.assertEqual(service.credits_left(API_KEY), 3)
        self.assertEqual(service.refill(API_KEY, 10), 13)
        self.assertEqual(self.market.made("POST")[0][2], {"credits": 10})

    def test_a_balance_that_cant_be_read_or_a_refused_request_points_at_an_outdated_plan(self):
        for code in (401, 403):
            self.market.answers[("GET", "balance")] = (code, {})
            with self.subTest(code), self.assertRaisesRegex(service.Refused, "don’t work with this key.*plan from before 2026.*subscribe again"):
                service.credits_left(API_KEY)
        for code in (400, 404, 500, 503):
            self.market.answers[("GET", "balance")] = (code, {})
            with self.subTest(code), self.assertRaisesRegex(service.Refused, "had a problem. If it keeps happening.*may be from before 2026.*subscribe again"):
                service.credits_left(API_KEY)
        self.market.answers["subscribe"] = (403, {})
        with self.assertRaisesRegex(service.Refused, "plan from before 2026"):
            service.subscribe(API_KEY, "EX101", PUBLIC)
        self.market.answers["subscribe"] = (500, {})
        with self.assertRaisesRegex(service.Unavailable, "may be from before 2026"):
            service.subscribe(API_KEY, "EX101", PUBLIC)

    def test_a_rate_limit_or_an_unreachable_service_says_nothing_about_the_plan(self):
        self.market.answers[("GET", "balance")] = (429, {})
        with self.assertRaises(service.RateLimited):
            service.credits_left(API_KEY)
        with mock.patch.object(service.tls, "urlopen", side_effect=OSError("down")), self.assertRaises(service.Unreachable) as caught:
            service.credits_left(API_KEY)
        self.assertNotIn("plan", str(caught.exception))

    def test_without_a_key_nothing_is_asked(self):
        for missing in (None, ""):
            with self.assertRaises(service.NotConfigured):
                service.subscribe(missing, "EX101", PUBLIC)
        self.assertEqual(self.market.calls, [])

    def test_the_key_never_reaches_the_log_or_an_error(self):
        self.market.answers[("GET", "balance")] = (500, {})
        with no_leaks(self, API_KEY, sent_ok=True), self.assertRaises(service.Refused) as caught:
            service.credits_left(API_KEY)
        self.assertNotIn(API_KEY, str(caught.exception))


class Alerts(Household):

    def setUp(self):
        super().setUp()
        self.market = serve_market(self)
        db.set_setting(self.c, sk.AERODATABOX_KEY, API_KEY)
        self.c.commit()
        self.market.credits = 50
        self.book(self.jane)
        self.c.orm.add(PushDevice(owner_sub="u-jane", endpoint="https://push.example.com/jane", p256dh="k", auth="a", created=1.0))
        self.c.commit()
        self.told: list[tuple[str, dict]] = []
        self.send = lambda device, message: self.told.append((device.endpoint, message))

    def sender(self):
        return self.send

    def alert(self) -> FlightAlert | None:
        self.c.orm.expire_all()
        return self.c.orm.get(FlightAlert, ("EX101", "2026-11-20"))

    def deliver(self, body, now=FIRST_DAY):
        return flightalerts.ingest(self.c, body, now, self.sender)



class Lifecycle(Alerts):

    def test_it_subscribes_on_the_local_day_of_departure_and_not_before(self):
        eve = datetime(2026, 11, 20, 4, 30, tzinfo=UTC)
        self.assertEqual(flightalerts.run(self.c, eve), 0)
        self.assertEqual(self.market.made("POST"), [])
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY), 1)
        subscribed = [c for c in self.market.made("POST") if "webhook" in c[1]]
        self.assertEqual(len(subscribed), 1)
        row = self.alert()
        assert row
        self.assertEqual((row.subscription_id, row.ended_at), (SUB_ID, None))
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5)), 0)
        self.assertEqual(len([c for c in self.market.made("POST") if "webhook" in c[1]]), 1)

    def test_the_url_it_gives_is_the_public_address_and_the_stored_secret(self):
        flightalerts.run(self.c, FIRST_DAY)
        given = next(c for c in self.market.made("POST") if "webhook" in c[1])[2]["url"]
        self.assertEqual(given, f"{PUBLIC}/hooks/flight-status/{db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN)}")
        self.assertGreaterEqual(len(given.rsplit("/", 1)[1]), 40)
        raw = self.c.execute(select(Setting.value).where(Setting.key == sk.FLIGHT_ALERT_TOKEN)).scalar()
        self.assertTrue(raw.startswith("enc:v1:"))
        self.assertNotIn(given.rsplit("/", 1)[1], raw)

    def test_without_a_reachable_https_address_nothing_is_subscribed_and_nothing_is_asked(self):
        for public in ("", "http://waypoint.example.com", "https://waypoint.lan", "https://192.168.1.20"):
            with self.subTest(public=public), mock.patch.dict(os.environ, {"WAYPOINT_PUBLIC_URL": public}):
                self.assertEqual(flightalerts.run(self.c, FIRST_DAY), 0)
        self.assertEqual(self.market.calls, [])
        self.assertIsNone(self.alert())

    def test_without_the_aerodatabox_key_it_does_nothing(self):
        db.set_setting(self.c, sk.AERODATABOX_KEY, None)
        self.c.commit()
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY), 0)
        self.assertEqual(self.market.calls, [])

    def test_a_cancelled_booking_and_a_trip_with_nobody_on_it_are_not_subscribed(self):
        self.c.orm.scalars(select(Segment)).first().status = "cancelled"
        self.c.commit()
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY), 0)
        self.assertEqual(self.market.calls, [])

    def test_two_bookings_of_one_flight_on_one_day_share_one_subscription(self):
        self.book(self.sam)
        flightalerts.run(self.c, FIRST_DAY)
        self.assertEqual(len([c for c in self.market.made("POST") if "webhook" in c[1]]), 1)

    def test_the_same_number_on_another_day_reuses_the_subscription_and_deleting_waits_for_the_last(self):
        self.book(self.jane, {**OUT, "start_local": "2026-11-21T19:00", "end_local": "2026-11-22T07:10"})
        late = datetime(2026, 11, 21, 6, 0, tzinfo=UTC)
        flightalerts.run(self.c, FIRST_DAY)
        flightalerts.run(self.c, late)
        self.assertEqual(len([c for c in self.market.made("POST") if "webhook" in c[1]]), 1)
        self.assertEqual(len(flightalerts._active(self.c)), 2)
        first = self.c.orm.get(FlightAlert, ("EX101", "2026-11-20"))
        assert first
        self.assertTrue(flightalerts._end(self.c, first, late, ending(late)))
        self.assertEqual(self.market.made("DELETE"), [])
        second = self.c.orm.get(FlightAlert, ("EX101", "2026-11-21"))
        assert second
        self.assertTrue(flightalerts._end(self.c, second, late, ending(late)))
        self.assertEqual([c[1] for c in self.market.made("DELETE")], [f"/subscriptions/webhook/{SUB_ID}"])

    def test_it_ends_30_minutes_after_the_gate_arrival_and_not_before(self):
        flightalerts.run(self.c, FIRST_DAY)
        self.deliver(body_of("landed"))
        gate = datetime(2026, 11, 21, 7, 5, tzinfo=UTC)
        flightalerts.run(self.c, gate + timedelta(minutes=29))
        self.assertEqual(self.market.made("DELETE"), [])
        flightalerts.run(self.c, gate + timedelta(minutes=30))
        self.assertEqual([c[1] for c in self.market.made("DELETE")], [f"/subscriptions/webhook/{SUB_ID}"])
        row = self.alert()
        assert row
        self.assertIsNotNone(row.ended_at)
        flightalerts.run(self.c, gate + timedelta(hours=1))
        self.assertEqual(len(self.market.made("DELETE")), 1)
        self.assertEqual(len([c for c in self.market.made("POST") if "webhook" in c[1]]), 1)

    def test_without_a_gate_time_it_counts_from_the_landing(self):
        flightalerts.run(self.c, FIRST_DAY)
        landed = replace(LANDED, arr_estimated=None)
        self.deliver({"flights": [self._item(landed)]})
        runway = datetime(2026, 11, 21, 7, 3, tzinfo=UTC)
        flightalerts.run(self.c, runway + timedelta(minutes=29))
        self.assertEqual(self.market.made("DELETE"), [])
        flightalerts.run(self.c, runway + timedelta(minutes=30))
        self.assertEqual(len(self.market.made("DELETE")), 1)

    def _item(self, found: service.Status):
        item = json.loads(json.dumps(fixture("landed")))[0]
        if found.arr_estimated is None:
            del item["arrival"]["revisedTime"]
        return item

    def test_with_neither_time_a_safety_cap_ends_it(self):
        flightalerts.run(self.c, FIRST_DAY)
        arrives = datetime(2026, 11, 21, 7, 10, tzinfo=UTC)
        flightalerts.run(self.c, arrives + timedelta(hours=3, minutes=29))
        self.assertEqual(self.market.made("DELETE"), [])
        flightalerts.run(self.c, arrives + timedelta(hours=3, minutes=31))
        self.assertEqual(len(self.market.made("DELETE")), 1)

    def ends_at_once(self, name):
        flightalerts.run(self.c, FIRST_DAY)
        self.deliver(body_of(name))
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=10))
        self.assertEqual(len(self.market.made("DELETE")), 1)

    def test_a_cancellation_ends_it_at_once(self):
        self.ends_at_once("cancelled")

    def test_a_diversion_ends_it_at_once(self):
        self.ends_at_once("diverted")

    def test_a_booking_that_goes_ends_its_subscription(self):
        flightalerts.run(self.c, FIRST_DAY)
        self.c.orm.scalars(select(Segment)).first().status = "cancelled"
        self.c.commit()
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5))
        self.assertEqual(len(self.market.made("DELETE")), 1)

    def test_a_booking_that_goes_for_a_round_and_returns_the_same_day_is_subscribed_again(self):
        from waypoint.storage.models import Segment
        flightalerts.run(self.c, FIRST_DAY)
        seg = self.c.orm.scalars(select(Segment)).first()
        seg.status = "cancelled"
        self.c.commit()
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5))
        self.assertEqual(len(self.market.made("DELETE")), 1)
        seg.status = "confirmed"
        self.c.commit()
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=10))
        self.assertEqual(len([c for c in self.market.made("POST") if "webhook" in c[1]]), 2)
        row = self.alert()
        assert row
        self.assertIsNone(row.ended_at)

    def test_an_old_row_with_a_live_subscription_is_kept_until_it_is_deleted_and_an_ended_one_goes(self):
        flightalerts.run(self.c, FIRST_DAY)
        later = FIRST_DAY + timedelta(days=flightstatus.CHECK_KEEP_DAYS + 3)
        flightstatus.purge(self.c, later)
        self.assertIsNotNone(self.alert())
        flightalerts.run(self.c, later)
        self.assertEqual(len(self.market.made("DELETE")), 1)
        flightstatus.purge(self.c, later)
        self.assertIsNone(self.alert())

    def test_a_delete_that_fails_is_tried_again_and_the_subscription_stays_on_record(self):
        flightalerts.run(self.c, FIRST_DAY)
        self.deliver(body_of("cancelled"))
        self.market.answers[("DELETE", SUB_ID)] = (500, {})
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=10))
        row = self.alert()
        assert row
        self.assertIsNone(row.ended_at)
        self.market.answers.clear()
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=20))
        row = self.alert()
        assert row
        self.assertIsNotNone(row.ended_at)

    def test_a_failed_subscription_leaves_no_record_and_is_tried_on_the_next_round(self):
        self.market.answers["subscribe"] = (500, {})
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY), 0)
        self.assertIsNone(self.alert())
        self.market.answers.clear()
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5)), 1)

    def test_the_scheduler_round_runs_the_alerts_after_the_checks_and_survives_their_failure(self):
        from waypoint.server import jobs
        with mock.patch.object(flightalerts, "run", return_value=0) as run, mock.patch.object(flightstatus, "run_due", return_value=0):
            jobs.check_flights()
        self.assertIsNotNone(run.call_args.args[1].tzinfo)
        with mock.patch.object(flightalerts, "run", side_effect=RuntimeError("boom")), mock.patch.object(flightstatus, "run_due", return_value=0):
            jobs.check_flights()


class KeyRemoved(Alerts):

    def subscribed(self):
        flightalerts.run(self.c, FIRST_DAY)
        row = self.alert()
        assert row and row.ended_at is None
        return db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN)

    def start(self, key, conn=None):
        with mock.patch.dict(os.environ, {sk.SUPPLIED_BY[sk.AERODATABOX_KEY]: key}):
            flightkeys.take_supplied(conn or self.c, FIRST_DAY)

    def test_replacing_the_saved_key_cancels_the_subscriptions_with_it_first(self):
        self.subscribed()
        self.start(REPLACEMENT)
        (_, path, _, headers), = self.market.made("DELETE")
        self.assertEqual((path, headers["x-rapidapi-key"]), (f"/subscriptions/webhook/{SUB_ID}", API_KEY))
        self.assertIsNotNone(self.alert().ended_at)
        self.assertIsNone(flightstatus.aerodatabox_key(self.c))

    def test_retiring_a_key_commits_nothing_so_the_settings_lock_is_held_until_the_end(self):
        self.subscribed()
        with mock.patch.object(self.c, "commit") as commit:
            flightalerts.retire(self.c, FIRST_DAY, API_KEY)
        commit.assert_not_called()
        self.assertIsNotNone(self.alert().ended_at)

    def test_credits_are_not_bought_with_a_key_that_was_replaced_meanwhile(self):
        self.subscribed()
        db.set_setting(self.c, sk.AERODATABOX_KEY, REPLACEMENT)
        self.c.commit()
        before = len(self.market.made("POST"))
        self.assertFalse(flightalerts.ensure_credits(self.c, FIRST_DAY, API_KEY))
        self.assertEqual(len(self.market.made("POST")), before)

    def test_a_subscription_that_cant_be_cancelled_is_recorded_and_its_secret_address_replaced(self):
        old = self.subscribed()
        self.market.answers[("DELETE", SUB_ID)] = (500, {})
        self.start(REPLACEMENT)
        self.assertIsNotNone(self.alert().ended_at)
        self.assertFalse(flightalerts.token_ok(self.c, old))

    def test_a_key_replaced_during_a_subscribe_waits_and_then_cancels_that_subscription(self):
        outcome = []
        real = service.subscribe

        def replacing():
            with db.session(self.path) as conn:
                self.start(REPLACEMENT, conn)

        def slow(key, number, hook_url):
            starter = threading.Thread(target=replacing)
            starter.start()
            starter.join(1.0)
            outcome.append(starter)
            return real(key, number, hook_url)
        with mock.patch.object(service, "subscribe", side_effect=slow):
            flightalerts.run(self.c, FIRST_DAY)
        outcome[0].join(10)
        self.assertFalse(outcome[0].is_alive())
        self.assertIsNotNone(self.alert().ended_at)
        self.assertEqual([c[3]["x-rapidapi-key"] for c in self.market.made("DELETE")], [API_KEY])
        self.assertIsNone(flightstatus.aerodatabox_key(self.c))

    def test_once_the_key_is_moved_and_its_variable_removed_nothing_is_subscribed_and_deliveries_are_ignored(self):
        old = self.subscribed()
        self.start(API_KEY)
        self.assertIsNone(self.alert().ended_at)
        self.start("")
        self.assertIsNotNone(self.alert().ended_at)
        self.assertFalse(flightalerts.token_ok(self.c, old))
        self.market.calls.clear()
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5)), 0)
        self.assertEqual(self.market.calls, [])
        self.assertEqual(self.deliver(body_of("delayed_gate_change")), 0)
        self.assertIsNone(flightstatus.last_seen(self.c, FLIGHT, FIRST_DAY))
        self.assertEqual(self.told, [])


class Troubles(Alerts):

    def rounds(self, *minutes) -> list[str]:
        with mock.patch.object(monitoring, "log") as log:
            for m in minutes:
                flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=m))
        return [str(c.args[0]) for c in log.call_args_list]

    def test_a_refusal_never_pauses_or_breaks_the_scheduled_checks_on_the_same_key(self):
        for code in (401, 403, 404, 429, 500):
            for asked in (("GET", "balance"), "subscribe"):
                with self.subTest(code=code, asked=asked):
                    flightalerts.fresh_start()
                    db.set_setting(self.c, sk.FLIGHT_ALERT_CREDITS, None)
                    self.market.answers = {asked: (code, {})}
                    self.rounds(0)
                    self.assertIsNone(flightstatus.usage(self.c, FIRST_DAY).paused)
                    self.assertIsNone(self.alert())
        with mock.patch.object(service, "fetch", return_value=ON_TIME) as asked:
            flightstatus._check(self.c, FLIGHT, FIRST_DAY, self.sender)
        self.assertEqual(asked.call_args.args[0], API_KEY)

    def test_an_outdated_plan_is_logged_once_and_asked_about_again_only_after_an_hour(self):
        self.market.answers[("GET", "balance")] = (403, {})
        lines = self.rounds(0, 5, 10, 55)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], "plan from before 2026.*subscribe again.*scheduled checks carry on")
        self.assertEqual(len(self.market.calls), 1)
        self.assertEqual(self.rounds(60, 65, 120), [])
        self.assertEqual(len(self.market.calls), 3)
        self.market.answers.clear()
        self.assertEqual(self.rounds(180), [])
        self.assertIsNotNone(self.alert())

    def test_a_short_outage_of_the_balance_isnt_called_an_outdated_plan_and_still_rests_for_an_hour(self):
        self.market.answers[("GET", "balance")] = (503, {})
        lines = self.rounds(0, 5, 55)
        self.assertEqual((len(lines), len(self.market.calls)), (1, 1))
        self.assertRegex(lines[0], "had a problem. If it keeps happening")
        self.assertNotIn("don’t work with this key", lines[0])

    def test_a_problem_is_logged_once_and_tried_again_on_the_next_round(self):
        self.market.answers["subscribe"] = (500, {})
        self.assertEqual(len(self.rounds(0, 5, 10)), 1)
        self.market.answers.clear()
        self.assertEqual(self.rounds(15), [])
        self.assertIsNotNone(self.alert())

    def test_a_rate_limited_request_is_tried_once_more_a_moment_later(self):
        real, turns = service._ask, []

        def limited(*args):
            turns.append(args[4])
            if len(turns) % 2:
                raise service.RateLimited("too fast")
            return real(*args)
        with mock.patch.object(service, "_ask", side_effect=limited), mock.patch.object(flightalerts.time, "sleep") as slept:
            self.assertEqual(self.rounds(0), [])
        self.assertIsNotNone(self.alert())
        self.assertEqual(slept.call_count, 2)

    def test_the_demos_made_up_key_asks_and_logs_nothing(self):
        db.set_setting(self.c, sk.AERODATABOX_KEY, service.DEMO_KEY)
        self.c.commit()
        self.assertEqual((self.rounds(0), self.market.calls), ([], []))

    def test_nothing_of_the_trip_or_its_people_is_in_an_alert_request(self):
        seg = self.c.orm.scalars(select(Segment)).first()
        seg.confirmation = "CANARY-CODE-55"
        self.c.commit()
        self.market.credits = 0
        with no_leaks(self, "CANARY-CODE-55", "Jane Doe", "u-jane@example.com"):
            flightalerts.run(self.c, FIRST_DAY)
        self.assertEqual([c[0] for c in self.market.calls], ["GET", "POST", "POST"])


class Credits(Alerts):


    def test_with_credits_in_hand_nothing_is_bought(self):
        flightalerts.run(self.c, FIRST_DAY)
        self.assertEqual([c for c in self.market.made("POST") if "refill" in c[1]], [])
        self.assertEqual(flightstatus.usage(self.c, FIRST_DAY).used, 0)

    def test_low_credits_are_refilled_and_the_units_count_against_the_monthly_budget(self):
        self.market.credits = 2
        flightalerts.run(self.c, FIRST_DAY)
        self.assertEqual([c[2] for c in self.market.made("POST") if "refill" in c[1]], [{"credits": 10}])
        self.assertEqual(flightstatus.usage(self.c, FIRST_DAY).used, 10)

    def test_a_refill_never_goes_past_the_monthly_limit(self):
        self.market.credits = 0
        self.set_used(395)
        flightalerts.run(self.c, FIRST_DAY)
        self.assertEqual([c[2] for c in self.market.made("POST") if "refill" in c[1]], [])
        self.assertEqual(flightstatus.usage(self.c, FIRST_DAY).used, 395)
        self.assertIsNone(self.alert())

    def test_at_90_percent_no_credits_are_bought_but_a_subscription_with_credits_goes_ahead(self):
        self.set_used(380)
        self.market.credits = 3
        flightalerts.run(self.c, FIRST_DAY)
        self.assertEqual([c for c in self.market.made("POST") if "refill" in c[1]], [])
        self.assertIsNotNone(self.alert())

    def test_the_balance_in_a_delivery_is_remembered_and_the_next_round_trusts_it_for_an_hour(self):
        flightalerts.run(self.c, FIRST_DAY)
        self.deliver(body_of("on_time", balance=1), FIRST_DAY + timedelta(minutes=1))
        self.market.calls.clear()
        flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=2))
        self.assertEqual([c[1].split("/")[-1] for c in self.market.calls], ["refill"])
        self.assertEqual(flightstatus.usage(self.c, FIRST_DAY).used, 10)


class Ingest(Alerts):

    def test_a_delivery_is_stored_like_a_polled_status_with_no_second_fetch(self):
        self.deliver(body_of("delayed_gate_change"))
        self.assertEqual(self.market.calls, [])
        shown = flightstatus.overview(self.c, self.jane, FIRST_DAY)["statuses"]
        self.assertEqual([(s["state"], s["dep_gate"]) for s in shown], [("delayed", "B24")])

    def test_a_claim_after_landing_is_stored_and_shown(self):
        self.deliver(body_of("landed"))
        self.deliver({"flights": with_belt("landed", "7")}, FIRST_DAY + timedelta(minutes=1))
        shown = flightstatus.overview(self.c, self.jane, FIRST_DAY)["statuses"]
        self.assertEqual([s["arr_baggage"] for s in shown], ["7"])
        self.c.orm.expire_all()
        self.assertEqual(self.c.orm.get(FlightStatus, ("EX101", "2026-11-20")).arr_baggage, "7")

    def test_items_for_another_day_or_origin_or_flight_are_ignored(self):
        other_day = body_of("landed")
        other_day["flights"][0]["departure"]["scheduledTime"]["local"] = "2026-11-27 19:00-05:00"
        other_origin = body_of("landed")
        other_origin["flights"][0]["departure"]["airport"]["iata"] = "EWR"
        self.assertEqual(self.deliver(other_day), 0)
        self.assertEqual(self.deliver(other_origin), 0)
        self.assertEqual(self.deliver(body_of("landed", number="EX 999")), 0)
        self.assertEqual(self.c.orm.scalars(select(FlightStatus)).all(), [])

    def test_a_flight_that_has_two_legs_takes_the_one_from_the_booked_airport(self):
        body = {"flights": json.loads(json.dumps(fixture("two_legs")))}
        self.assertEqual(self.deliver(body), 1)
        found = flightstatus.overview(self.c, self.jane, FIRST_DAY)["statuses"]
        self.assertEqual({s["origin"] for s in found}, {"JFK"})

    def test_a_change_is_told_once_whether_a_poll_or_an_alert_brought_it(self):
        self.deliver(body_of("on_time"))
        self.deliver(body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=1))
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.told[0][1]["title"], "EX 101 delayed: now departs JFK at 19:50")
        self.assertIn("EX 101 gate changed: B22 → B24", self.told[0][1]["body"])
        self.deliver(body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=2))
        with mock.patch.object(service, "fetch", return_value=DELAYED):
            flightstatus._check(self.c, FLIGHT, FIRST_DAY + timedelta(minutes=3), self.sender)
        self.assertEqual(len(self.told), 1)

    def test_a_poll_then_an_alert_with_a_new_belt_tells_only_the_belt(self):
        with mock.patch.object(service, "fetch", return_value=LANDED):
            flightstatus._check(self.c, FLIGHT, FIRST_DAY, self.sender)
        self.assertEqual(len(self.told), 1)
        self.told.clear()
        self.deliver({"flights": with_belt("landed", "7")}, FIRST_DAY + timedelta(minutes=1))
        self.assertEqual([m["title"] for _e, m in self.told], ["Baggage claim for EX 101: belt 7"])

    def test_a_push_that_fails_loses_nothing_and_the_hook_still_answers_2xx(self):
        def broken(device, message):
            raise RuntimeError("push down")
        self.deliver(body_of("on_time"))
        flightalerts.ingest(self.c, body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=1), lambda: broken)
        shown = flightstatus.overview(self.c, self.jane, FIRST_DAY + timedelta(minutes=5))["statuses"]
        self.assertEqual([s["state"] for s in shown], ["delayed"])
        self.deliver(body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=2))
        self.assertEqual(self.told, [])

    def test_a_change_found_by_pressing_refresh_is_told_like_any_other(self):
        with mock.patch.object(service, "fetch", return_value=ON_TIME):
            flightstatus.refresh(self.c, self.jane, self.c.orm.scalars(select(Segment)).first().id, FIRST_DAY, self.sender)
        self.assertEqual(self.told, [])
        with mock.patch.object(service, "fetch", return_value=DELAYED):
            flightstatus.refresh(self.c, self.jane, self.c.orm.scalars(select(Segment)).first().id, FIRST_DAY + timedelta(minutes=30), self.sender)
        self.assertEqual(len(self.told), 1)
        self.assertTrue(self.told[0][1]["title"].startswith("EX 101 delayed"))

    def test_the_baseline_survives_a_restart(self):
        self.deliver(body_of("on_time"))
        flightstatus.drop_held()
        self.deliver(body_of("on_time"), FIRST_DAY + timedelta(minutes=1))
        self.assertEqual(self.told, [])
        self.deliver(body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=2))
        self.assertEqual(len(self.told), 1)

    def test_only_people_on_the_flight_who_want_reminders_hear_about_it(self):
        self.c.orm.add(PushDevice(owner_sub="u-sam", endpoint="https://push.example.com/sam", p256dh="k", auth="a", created=1.0))
        self.c.commit()
        self.deliver(body_of("on_time"))
        self.deliver(body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=1))
        self.assertEqual({e for e, _m in self.told}, {"https://push.example.com/jane"})
        self.told.clear()
        reminders.set_prefs(self.c, "u-jane", {"check_in": False, "day_of": False, "review": True})
        self.c.commit()
        self.deliver(body_of("departed"), FIRST_DAY + timedelta(minutes=2))
        self.assertEqual(self.told, [])

    def test_the_message_opens_the_trip_and_carries_a_tag_that_replaces_the_last(self):
        self.deliver(body_of("on_time"))
        self.deliver(body_of("departed"), FIRST_DAY + timedelta(minutes=1))
        message = self.told[0][1]
        self.assertRegex(message["tag"], r"flight-\d+")
        self.assertTrue(message["url"].startswith("/#trip/"))

    def test_nothing_private_goes_to_the_log_or_a_message(self):
        canary = "CANARY-LOYALTY-4471982"
        with no_leaks(self, canary, API_KEY, sent_ok=True):
            self.deliver(body_of("on_time"))
            self.deliver(body_of("delayed_gate_change"), FIRST_DAY + timedelta(minutes=1))
        self.assertNotIn(canary, json.dumps(self.told))
        self.assertNotIn(API_KEY, json.dumps(self.told))


class Hook(ServerCase):
    env = {"WAYPOINT_PUBLIC_URL": PUBLIC}

    def secret(self) -> str:
        with db.session() as conn:
            return flightalerts.token(conn)

    def post(self, path: str, data: bytes | None = b"{}", method="POST"):
        status, _headers, raw = fetch(self.base, method, path, data, {"Content-Type": "application/json"})
        return status, raw

    def test_a_wrong_or_missing_token_is_the_same_404_as_an_unknown_page(self):
        good = self.secret()
        unknown = fetch(self.base, "GET", "/feed/abcdefghijklmnopqrstuv.ics")
        for path in (f"{flightalerts.HOOK_PREFIX}wrong-token-wrong-token", flightalerts.HOOK_PREFIX, f"{flightalerts.HOOK_PREFIX}{good}x",
                     f"{flightalerts.HOOK_PREFIX}short", f"{flightalerts.HOOK_PREFIX}{good}/more"):
            with self.subTest(path=path):
                got = self.post(path)
                self.assertEqual(got[0], 404)
                self.assertEqual(got[1], b"Not found")
        self.assertEqual((unknown[0], unknown[2]), (404, b"Not found"))

    def test_only_a_post_to_the_right_address_is_taken(self):
        path = f"{flightalerts.HOOK_PREFIX}{self.secret()}"
        for method in ("GET", "PUT", "DELETE"):
            with self.subTest(method=method):
                self.assertEqual(self.post(path, None if method == "GET" else b"{}", method)[0], 404)
        self.assertEqual(self.post(path)[0], 204)

    def test_it_needs_no_sign_in_even_when_sign_in_is_on(self):
        path = f"{flightalerts.HOOK_PREFIX}{self.secret()}"
        with mock.patch.object(oidc, "enabled", return_value=True):
            self.assertEqual(self.post(path)[0], 204)
            self.assertEqual(self.post("/api/flight-status", None, "GET")[0], 401)

    def test_a_delivery_whose_push_fails_still_answers_204(self):
        path = f"{flightalerts.HOOK_PREFIX}{self.secret()}"
        with mock.patch.object(flightstatus, "_announce", side_effect=RuntimeError("push down")), \
                mock.patch.object(flightalerts.flightstatus, "watching", return_value=[FLIGHT]):
            self.assertEqual(self.post(path, json.dumps(body_of("delayed_gate_change")).encode())[0], 204)

    def test_a_body_that_is_too_big_or_not_json_is_refused(self):
        path = f"{flightalerts.HOOK_PREFIX}{self.secret()}"
        self.assertEqual(self.post(path, b"x" * (flight_hook.MAX_BODY + 1))[0], 413)
        self.assertEqual(self.post(path, b"not json")[0], 400)
        self.assertEqual(self.post(path, b"[1, 2]")[0], 204)

    def test_a_delivery_is_handed_to_the_alerts(self):
        path = f"{flightalerts.HOOK_PREFIX}{self.secret()}"
        with mock.patch.object(flightalerts, "ingest", return_value=1) as taken:
            self.assertEqual(self.post(path, json.dumps(body_of("landed")).encode())[0], 204)
        self.assertEqual(taken.call_args.args[1], body_of("landed"))

    def test_the_secret_stays_out_of_the_log(self):
        secret = self.secret()
        with no_leaks(self, secret, sent_ok=True):
            self.post(f"{flightalerts.HOOK_PREFIX}{secret}")
            self.post(f"{flightalerts.HOOK_PREFIX}{secret}-nope")

    def test_the_token_is_made_once_and_kept_encrypted_and_compared_by_value(self):
        with db.session() as conn:
            first = flightalerts.token(conn)
            self.assertEqual(flightalerts.token(conn), first)
            self.assertTrue(flightalerts.token_ok(conn, first))
            self.assertFalse(flightalerts.token_ok(conn, first[:-1] + ("A" if first[-1] != "A" else "B")))
            self.assertFalse(flightalerts.token_ok(conn, ""))
            stored = conn.execute(select(Setting.value).where(Setting.key == sk.FLIGHT_ALERT_TOKEN)).scalar()
            self.assertTrue(stored.startswith("enc:v1:"))
            self.assertNotIn(first, stored)


if __name__ == "__main__":
    unittest.main()
