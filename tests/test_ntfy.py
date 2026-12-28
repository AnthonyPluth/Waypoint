import contextlib
import io
import json
import os
import socket
import threading
import time
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from sqlalchemy import delete, select, update

from tests import test_reminders as base
from tests.privacy import found_in_database, no_leaks
from tests.test_flightstatus import status
from waypoint import monitoring, tls
from waypoint.domain import flightstatus, loyalty, ntfy_push, reminders, trips
from waypoint.domain.mail import review
from waypoint.providers import ntfy
from waypoint.storage import backup, db, secretbox
from waypoint.storage.models import NtfyDestination, ReminderSent

TOPIC = "canary-topic-ntfy-7H2k"
TOKEN = "tk_canary9f8e7d6c5b4a"
OTHER_TOKEN = "tk_canaryothertoken0123"
CODE = "CANARYCODE77"
TRAVELLER = "Canaria Voyager"
LOYALTY = "CANARY-LOYALTY-5550123"
CANARIES = (TOPIC, TOKEN, CODE, TRAVELLER, LOYALTY)
PUBLIC = "https://trips.example.com"
CHECK_IN = datetime(2026, 11, 20, 0, 1, tzinfo=UTC)
ACCEPTED = {"id": "madeUpId1234", "time": 1790000000, "event": "message", "topic": TOPIC}
PLAIN = ("Waypoint", "Open Waypoint to see an update.")


class FakeNtfy(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, case):
        super().__init__(("127.0.0.1", 0), Answer)
        self.asked: list[dict] = []
        self.status, self.reply, self.headers = 200, json.dumps(ACCEPTED).encode(), {}
        self.hold = 0.0
        self.ended = threading.Event()
        self.address = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        for undo in (self.server_close, self.shutdown, self.ended.set):
            case.addCleanup(undo)

    def handle_error(self, request, client_address):
        pass

    @property
    def alerts(self):
        return [json.loads(request["body"]) for request in self.asked]


class Answer(BaseHTTPRequestHandler):
    server: FakeNtfy

    def log_message(self, *_):
        pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked.append({"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
        self.server.ended.wait(self.server.hold)
        self.send_response(self.server.status)
        for name, value in {"Content-Length": str(len(self.server.reply)), **self.server.headers}.items():
            self.send_header(name, value)
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(self.server.reply)

    do_GET = do_POST = do_PUT = answer


def stalled_address(case) -> str:
    server = socket.create_server(("127.0.0.1", 0))
    case.addCleanup(server.close)
    return f"http://127.0.0.1:{server.getsockname()[1]}"


def closed_address() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    server.server_close()
    return f"http://127.0.0.1:{server.server_port}"


class AddressTests(unittest.TestCase):

    def test_ntfy_sh_and_household_addresses_are_kept_in_one_spelling(self):
        for text, kept in (("https://ntfy.sh", "https://ntfy.sh"), ("https://ntfy.sh/", "https://ntfy.sh"), ("HTTPS://Ntfy.SH:443/", "https://ntfy.sh"),
                           ("http://ntfy.lan", "http://ntfy.lan"), ("http://ntfy.local:8080/", "http://ntfy.local:8080"), ("http://nas:80", "http://nas"),
                           ("http://192.168.1.20:2586", "http://192.168.1.20:2586"), ("http://[fd00::12]:8080", "http://[fd00::12]:8080"),
                           ("https://home.example/Alerts/", "https://home.example/Alerts"), ("https://ntfy.sh:80", "https://ntfy.sh:80")):
            with self.subTest(text=text):
                self.assertEqual(ntfy.clean_server(text), kept)

    def test_what_is_not_a_plain_web_address_is_refused(self):
        for text in ("", "ntfy.sh", "ftp://ntfy.sh", "https://", "https://user:pw@ntfy.sh", "https://@ntfy.sh", "https://ntfy.sh/?auth=x", "https://ntfy.sh/?",
                     "https://ntfy.sh/#top", "https://ntfy.sh/#", "https://ntfy sh", "https://ntfy.sh\\x", "https://ntfy.sh:99999", "https://ntfy.sh:0",
                     "https://[::1", "https://ntfy.sh/ü", "https://ntfy.sh/" + "a" * 200, None, 5):
            with self.subTest(text=text):
                self.assertIsNone(ntfy.clean_server(text))


class RequestTests(unittest.TestCase):

    def setUp(self):
        self.ntfy = FakeNtfy(self)

    def send(self, title="Waypoint", text="Hello", click=None, token=None, server=None, within=5.0):
        ntfy.send(ntfy.Destination(server or self.ntfy.address, TOPIC, token), title, text, click, within=within)

    def kind(self, **given):
        with self.assertRaises(ntfy.NtfyError) as caught:
            self.send(**given)
        self.assertIsNone(caught.exception.__cause__)
        self.assertFalse([c for c in (TOPIC, TOKEN, self.ntfy.address) if c in str(caught.exception)])
        return caught.exception.kind

    def test_it_posts_the_topic_title_and_text_as_json_to_the_servers_root(self):
        self.send("Today", "19:00 Flight EX 101 JFK → LHR\nand 1 more", f"{PUBLIC}/#trip/4", TOKEN)
        [asked] = self.ntfy.asked
        self.assertEqual((asked["method"], asked["path"]), ("POST", "/"))
        self.assertEqual(json.loads(asked["body"]), {"topic": TOPIC, "title": "Today", "message": "19:00 Flight EX 101 JFK → LHR\nand 1 more", "click": f"{PUBLIC}/#trip/4"})
        self.assertEqual({k: v for k, v in asked["headers"].items() if k not in ("host", "content-length", "connection", "accept-encoding")},
                         {"content-type": "application/json", "accept": "application/json", "user-agent": "Waypoint", "authorization": f"Bearer {TOKEN}"})

    def test_without_a_token_or_a_click_address_neither_is_sent(self):
        self.send()
        self.assertEqual(self.ntfy.alerts, [{"topic": TOPIC, "title": "Waypoint", "message": "Hello"}])
        self.assertNotIn("authorization", self.ntfy.asked[0]["headers"])

    def test_a_path_prefix_is_kept(self):
        self.send(server=f"{self.ntfy.address}/alerts/")
        self.assertEqual(self.ntfy.asked[0]["path"], "/alerts/")

    def test_long_words_are_cut_to_ntfys_limits_between_characters(self):
        self.send("→" * 1000, "é" * 5000)
        [alert] = self.ntfy.alerts
        self.assertEqual(alert["title"], "→" * 341)
        self.assertEqual(alert["message"], "é" * 2048)
        self.assertLessEqual(len(self.ntfy.asked[0]["body"]), 2 * ntfy.TEXT_BYTES)

    def test_what_ntfy_answers_is_one_of_four_kinds(self):
        for code, kind in ((401, "refused"), (403, "refused"), (429, "limited"), (400, "failed"), (404, "failed"), (413, "failed"), (500, "failed"), (507, "failed")):
            self.ntfy.status = code
            with self.subTest(code=code):
                self.assertEqual(self.kind(token=TOKEN), kind)

    def test_a_server_that_is_not_ntfy_did_not_accept_it(self):
        for reply in (b"<html>Welcome</html>", b"", b"[]", b"{}", b'{"event": "message"}', b'{"id": "x", "event": "open"}', b"\xff\xfe"):
            self.ntfy.reply = reply
            with self.subTest(reply=reply):
                self.assertEqual(self.kind(), "failed")

    def test_only_the_start_of_a_reply_is_read(self):
        self.ntfy.reply = json.dumps(ACCEPTED).encode() + b" " * ntfy.MAX_REPLY * 4
        self.send()
        self.ntfy.reply = b" " * ntfy.MAX_REPLY + json.dumps(ACCEPTED).encode()
        self.assertEqual(self.kind(), "failed")

    def test_a_server_that_does_not_answer_is_unreachable(self):
        self.assertEqual(self.kind(server=closed_address()), "unreachable")
        started = time.monotonic()
        self.assertEqual(self.kind(server=stalled_address(self), within=0.2), "unreachable")
        self.assertLess(time.monotonic() - started, 3)

    def test_a_redirect_is_never_followed(self):
        elsewhere = FakeNtfy(self)
        for code in (301, 302, 303, 307, 308):
            self.ntfy.status, self.ntfy.headers = code, {"Location": f"{elsewhere.address}/"}
            with self.subTest(code=code):
                self.assertEqual(self.kind(token=TOKEN), "failed")
        self.assertEqual((len(self.ntfy.asked), elsewhere.asked), (5, []))

    def test_a_made_up_address_and_a_bad_destination_send_nothing(self):
        with mock.patch.object(tls, "urlopen") as opened:
            for server in ("https://ntfy.invalid", "http://invalid", "https://NTFY.Invalid."):
                self.assertEqual(self.kind(server=server), "unreachable")
            self.assertEqual(self.kind(server="https://user:pw@ntfy.sh"), "failed")
            self.assertEqual(self.kind(token="two words"), "failed")
            with self.assertRaises(ntfy.NtfyError):
                ntfy.send(ntfy.Destination(self.ntfy.address, "not a topic"), "Waypoint", "Hello", within=5.0)
        opened.assert_not_called()

    def test_a_destination_never_shows_itself(self):
        self.assertEqual(repr(ntfy.Destination(self.ntfy.address, TOPIC, TOKEN)), "Destination()")


class NtfyCase(base.Reminders):

    def setUp(self):
        super().setUp()
        self.ntfy = FakeNtfy(self)
        public = mock.patch.dict(os.environ, {"WAYPOINT_PUBLIC_URL": PUBLIC})
        public.start()
        self.addCleanup(public.stop)

    def set_up(self, owner="u-jane", topic=TOPIC, token=TOKEN, details=False, server=None):
        made = ntfy_push.save(self.c, owner, server or self.ntfy.address, topic, token, details, time.time())
        self.ntfy.asked.clear()
        return made

    def sees(self, owner="u-jane"):
        found = ntfy_push.view(self.c, owner)
        assert found is not None
        return found

    def check_in(self, hour=3):
        return self.due(CHECK_IN, hour=hour)

    def row(self, owner="u-jane"):
        return self.c.execute(select(NtfyDestination.server, NtfyDestination.topic, NtfyDestination.token, NtfyDestination.problem)
                              .where(NtfyDestination.owner_sub == owner)).fetchone()


class SavingTests(NtfyCase):

    def test_saving_sends_a_fixed_test_alert_and_keeps_the_destination(self):
        made = ntfy_push.save(self.c, "u-jane", f"{self.ntfy.address}/", TOPIC, TOKEN, True, 5.0)
        self.assertEqual(self.ntfy.alerts, [{"topic": TOPIC, "title": "Waypoint", "message": ntfy_push.TEST_TEXT}])
        self.assertEqual(self.ntfy.asked[0]["headers"]["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(made, {"server": self.ntfy.address, "topic": TOPIC, "has_token": True, "details": True, "problem": None})
        self.assertEqual(self.sees(), made)

    def test_the_topic_and_the_token_are_never_in_the_database_in_the_clear(self):
        with no_leaks(self, TOPIC, TOKEN, database=self.path, sent_ok=True):
            self.set_up()
            self.c.commit()
        row = self.row()
        self.assertTrue(secretbox.is_encrypted(row["topic"]) and secretbox.is_encrypted(row["token"]))

    def test_a_test_alert_that_fails_saves_nothing_and_says_which_of_the_four_it_was(self):
        for code, kind in ((403, "refused"), (429, "limited"), (500, "failed")):
            self.ntfy.status = code
            with self.subTest(code=code), self.assertRaises(ntfy_push.Invalid) as caught:
                self.set_up()
            self.assertEqual(str(caught.exception), ntfy_push.REFUSALS[kind])
            self.assertIsNone(ntfy_push.view(self.c, "u-jane"))
        with self.assertRaises(ntfy_push.Invalid) as caught:
            self.set_up(server=closed_address())
        self.assertEqual(str(caught.exception), ntfy_push.REFUSALS["unreachable"])
        self.assertIsNone(ntfy_push.view(self.c, "u-jane"))
        self.assertEqual(len(set(ntfy_push.REFUSALS.values())), 4)

    def test_a_failed_test_leaves_the_destination_there_was(self):
        self.set_up()
        self.ntfy.status = 500
        with self.assertRaises(ntfy_push.Invalid):
            ntfy_push.save(self.c, "u-jane", self.ntfy.address, "another-topic", None, True, 9.0)
        self.assertEqual(self.sees(), {"server": self.ntfy.address, "topic": TOPIC, "has_token": True, "details": False, "problem": None})

    def test_what_is_not_an_address_a_topic_or_a_token_is_refused_before_anything_is_sent(self):
        for server, topic, token in (("ntfy.sh", TOPIC, None), (self.ntfy.address, "has space", None), (self.ntfy.address, "a" * 65, None), (self.ntfy.address, "ümlaut", None),
                                     (self.ntfy.address, f"{TOPIC}\n", None), (self.ntfy.address, TOPIC, "two words"), (self.ntfy.address, TOPIC, "bad\r\nX-Header: 1")):
            with self.subTest(topic=topic), self.assertRaises(ntfy_push.Invalid) as caught:
                ntfy_push.save(self.c, "u-jane", server, topic, token, False, 1.0)
            self.assertIn(str(caught.exception), (ntfy_push.BAD_SERVER, ntfy_push.BAD_TOPIC, ntfy_push.BAD_TOKEN))
        self.assertEqual(self.ntfy.asked, [])

    def test_a_saved_token_is_kept_while_the_address_is_the_same(self):
        self.set_up()
        made = ntfy_push.save(self.c, "u-jane", f"{self.ntfy.address}/", "another-topic", None, True, 9.0)
        self.assertEqual((made["topic"], made["has_token"]), ("another-topic", True))
        self.assertEqual(self.ntfy.asked[0]["headers"]["authorization"], f"Bearer {TOKEN}")
        self.check_in()
        self.assertEqual(self.ntfy.asked[1]["headers"]["authorization"], f"Bearer {TOKEN}")

    def test_a_changed_address_never_receives_the_saved_token(self):
        self.set_up()
        elsewhere = FakeNtfy(self)
        with self.assertRaises(ntfy_push.Invalid) as caught:
            ntfy_push.save(self.c, "u-jane", elsewhere.address, TOPIC, None, False, 9.0)
        self.assertEqual(str(caught.exception), ntfy_push.TOKEN_AGAIN)
        with self.assertRaises(ntfy_push.Invalid):
            ntfy_push.save(self.c, "u-jane", f"{self.ntfy.address}/other", TOPIC, None, False, 9.0)
        self.assertEqual((elsewhere.asked, self.ntfy.asked), ([], []))
        self.assertEqual(self.sees()["server"], self.ntfy.address)
        ntfy_push.save(self.c, "u-jane", elsewhere.address, TOPIC, OTHER_TOKEN, False, 9.0)
        self.check_in()
        self.assertEqual([a["headers"]["authorization"] for a in elsewhere.asked], [f"Bearer {OTHER_TOKEN}"] * 2)
        self.assertEqual(self.ntfy.asked, [])

    def test_a_saved_token_can_be_removed_and_then_the_address_changed(self):
        self.set_up()
        elsewhere = FakeNtfy(self)
        made = ntfy_push.save(self.c, "u-jane", elsewhere.address, TOPIC, "", False, 9.0)
        self.assertFalse(made["has_token"])
        self.assertIsNone(self.row()["token"])
        self.assertNotIn("authorization", elsewhere.asked[0]["headers"])
        self.assertEqual(ntfy_push.save(self.c, "u-jane", self.ntfy.address, TOPIC, None, False, 9.0)["has_token"], False)

    def test_each_member_has_their_own_and_at_most_one(self):
        self.set_up("u-jane")
        self.assertIsNone(ntfy_push.view(self.c, "u-sam"))
        self.set_up("u-sam", topic="sams-own-topic", token=None)
        self.set_up("u-jane", topic="janes-second-topic")
        self.assertEqual((self.sees("u-jane")["topic"], self.sees("u-sam")["topic"]), ("janes-second-topic", "sams-own-topic"))
        self.assertEqual(ntfy_push.owners(self.c), {"u-jane", "u-sam"})
        self.assertTrue(ntfy_push.remove(self.c, "u-jane"))
        self.assertFalse(ntfy_push.remove(self.c, "u-jane"))
        self.assertEqual(ntfy_push.owners(self.c), {"u-sam"})


class SentTests(NtfyCase):

    def test_with_details_off_an_alert_only_says_to_open_waypoint(self):
        self.set_up()
        self.assertEqual(self.check_in(hour=8), 2)
        self.assertEqual(self.ntfy.alerts, [{"topic": TOPIC, "title": PLAIN[0], "message": PLAIN[1], "click": PUBLIC}] * 2)

    def test_with_details_on_an_alert_has_the_web_pushs_words_and_opens_the_trip(self):
        self.device()
        self.set_up(details=True)
        self.assertEqual(self.check_in(hour=8), 2)
        click = f"{PUBLIC}/#trip/{self.out['trip_id']}"
        self.assertEqual(self.ntfy.alerts, [
            {"topic": TOPIC, "title": "Check-in opens", "message": "Flight EX 101 JFK → LHR leaves Fri 20 Nov at 19:00.", "click": click},
            {"topic": TOPIC, "title": "Today", "message": "19:00 Flight EX 101 JFK → LHR", "click": click}])
        self.assertEqual([(a["title"], a["message"]) for a in self.ntfy.alerts], [(m["title"], m["body"]) for _id, m in self.sent])

    def test_without_a_usable_public_address_there_is_no_click_address(self):
        for public in ("", "trips.example.com", "https://user:secret@trips.example.com"):
            for details in (False, True):
                self.c.execute(delete(ReminderSent))
                with mock.patch.dict(os.environ, {"WAYPOINT_PUBLIC_URL": public}):
                    self.set_up(details=details)
                    self.check_in()
                with self.subTest(public=public, details=details):
                    self.assertEqual(set(self.ntfy.alerts[0]), {"topic", "title", "message"})

    def test_no_secret_code_name_or_number_leaves_or_is_logged(self):
        program = loyalty.PROGRAMS["airline"][0]
        loyalty.add(self.c, {"person_id": self.jane.person_id, "kind": "airline", "program": program, "number": LOYALTY, "expiry": None, "notes": None})
        trips.edit_segment(self.c, self.jane, self.out["id"], {"confirmation": CODE, "travelers": [{"person_id": self.jane.person_id, "name": None}, {"person_id": None, "name": TRAVELLER}]})
        for details in (False, True):
            self.c.execute(delete(ReminderSent))
            with no_leaks(self, *CANARIES, sent_ok=True):
                self.set_up(details=details)
                self.assertEqual(self.check_in(hour=8), 2)
                sent = [json.dumps(alert, ensure_ascii=False) for alert in self.ntfy.alerts]
                self.ntfy.status = 403
                self.c.execute(delete(ReminderSent))
                self.assertEqual(self.check_in(hour=8), 0)
                self.ntfy.status = 200
            self.assertEqual(len(sent), 2)
            for each in sent:
                self.assertFalse([c for c in (TOKEN, CODE, TRAVELLER, LOYALTY, "check-in-", "day-of-") if c in each], each)
        self.c.commit()
        self.assertEqual(found_in_database(self.path, (TOPIC, TOKEN)), [])


class EveryKindTests(NtfyCase):

    def words(self):
        found = [(a["title"], a["message"]) for a in self.ntfy.alerts]
        self.ntfy.asked.clear()
        return found

    def test_someone_with_only_ntfy_gets_check_in_and_the_day_of_summary_once(self):
        self.set_up(details=True)
        self.assertIn("u-jane", reminders.owners(self.c))
        self.assertEqual(self.check_in(hour=8), 2)
        self.assertEqual([title for title, _text in self.words()], ["Check-in opens", "Today"])
        self.assertEqual(self.check_in(hour=8), 0)
        self.assertEqual(self.words(), [])

    def test_someone_with_only_ntfy_hears_that_a_flights_times_changed(self):
        self.set_up(details=True)
        since = CHECK_IN.timestamp() - 60
        trips.note_email_news(self.c, self.out["id"], {"updated": ["start_local"], "disagreed": []}, CHECK_IN.timestamp())
        self.assertEqual(reminders.times_due(self.c, since, CHECK_IN + timedelta(minutes=1), lambda: self.send), 1)
        self.assertEqual(self.words(), [("Flight times changed", "Flight EX 101 JFK → LHR now leaves Fri 20 Nov at 19:00.")])

    def test_someone_with_only_ntfy_gets_the_review_count(self):
        self.set_up(details=True)
        with mock.patch.object(review, "arrived", side_effect=lambda conn, owner, *_: ["1/m-a", "1/m-b"] if owner == "u-jane" else []):
            self.assertEqual(reminders.review_due(self.c, 0.0, time.time(), self.send, [1]), 1)
        self.assertEqual(self.ntfy.alerts[0]["click"], f"{PUBLIC}/#review")
        self.assertEqual(self.words(), [("Booking emails to review", "2 booking emails need your review")])

    def test_someone_with_only_ntfy_gets_flight_alerts(self):
        self.set_up(details=True)
        flight = flightstatus.Flight("EX101", "2026-11-20", "JFK", datetime(2026, 11, 21, tzinfo=UTC), datetime(2026, 11, 21, 7, 10, tzinfo=UTC))
        on_time = status("on_time")
        told = flightstatus._announce(self.c, flight, on_time, replace(on_time, dep_gate="C3"), CHECK_IN, lambda: self.send)
        self.assertEqual(told, 1)
        self.assertEqual(self.ntfy.alerts[0]["click"], f"{PUBLIC}/#trip/{self.out['trip_id']}")
        [(title, _text)] = self.words()
        self.assertIn("EX 101", title)
        self.assertIn("C3", title)

    def test_the_members_own_choices_apply(self):
        self.set_up()
        reminders.set_prefs(self.c, "u-jane", {"check_in": False, "day_of": False, "review": False})
        self.assertEqual(self.check_in(hour=8), 0)
        with mock.patch.object(review, "arrived", return_value=["1/m-a"]):
            self.assertEqual(reminders.review_due(self.c, 0.0, time.time(), self.send, [1]), 0)
        self.assertEqual(self.ntfy.asked, [])

    def test_everyone_is_told_about_their_own_trips_only(self):
        self.set_up("u-jane", details=True)
        self.set_up("u-sam", topic="sams-own-topic", details=True)
        self.due(base.LATER, hour=8)
        by_topic = {alert["topic"]: alert["message"] for alert in self.ntfy.alerts}
        self.assertIn("EX 101", by_topic[TOPIC])
        self.assertIn("EX 7 ", by_topic["sams-own-topic"])
        self.assertNotIn("EX 7 ", by_topic[TOPIC])
        self.assertNotIn("EX 101", by_topic["sams-own-topic"])


class FailureTests(NtfyCase):

    def test_when_ntfy_is_the_only_way_a_failed_alert_is_tried_again(self):
        self.set_up()
        self.ntfy.status = 500
        with mock.patch.object(monitoring, "report") as report:
            self.assertEqual(self.check_in(), 0)
        self.assertEqual(report.call_args.kwargs, {"values": False})
        self.assertEqual(self.c.execute(select(ReminderSent.id)).fetchall(), [])
        self.ntfy.status = 200
        self.assertEqual(self.check_in(), 1)
        self.assertEqual(self.check_in(), 0)
        self.assertEqual(len(self.ntfy.asked), 2)

    def test_when_the_browser_got_it_a_failed_ntfy_alert_is_not_sent_again(self):
        self.device()
        self.set_up()
        self.ntfy.status = 500
        with mock.patch.object(monitoring, "report"):
            self.assertEqual(self.check_in(), 1)
            self.assertEqual(self.check_in(), 0)
        self.assertEqual((len(self.sent), len(self.ntfy.asked)), (1, 1))

    def test_when_the_browser_push_fails_ntfy_still_counts(self):
        self.device()
        self.set_up()
        with mock.patch.object(monitoring, "report"):
            self.assertEqual(self.due(CHECK_IN, hour=3, send=mock.Mock(side_effect=RuntimeError("down"))), 1)
        self.assertEqual(len(self.ntfy.asked), 1)

    def test_a_failing_ntfy_does_not_keep_the_next_person_waiting(self):
        self.set_up("u-jane", topic="janes-broken-topic")
        self.c.execute(update(NtfyDestination).where(NtfyDestination.owner_sub == "u-jane").values(server=closed_address()))
        self.set_up("u-sam")
        with mock.patch.object(monitoring, "report"):
            self.assertEqual(self.due(base.LATER, hour=8), 1)
        self.assertEqual([a["topic"] for a in self.ntfy.alerts], [TOPIC])
        self.assertEqual((self.sees("u-jane")["problem"], self.sees("u-sam")["problem"]), ("unreachable", None))

    def test_a_server_that_never_answers_holds_nobody_for_long(self):
        self.set_up("u-jane", topic="janes-stalled-topic")
        self.c.execute(update(NtfyDestination).where(NtfyDestination.owner_sub == "u-jane").values(server=stalled_address(self)))
        self.set_up("u-sam")
        started = time.monotonic()
        with mock.patch.object(monitoring, "report"), mock.patch.object(ntfy_push, "ALERT_SECONDS", 0.3):
            self.assertEqual(self.due(base.LATER, hour=8), 1)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([a["topic"] for a in self.ntfy.alerts], [TOPIC])
        self.assertEqual((self.sees("u-jane")["problem"], self.sees("u-sam")["problem"]), ("unreachable", None))

    def test_an_alert_gets_5_seconds_and_the_test_alert_15(self):
        with mock.patch.object(tls, "urlopen", wraps=tls.urlopen) as opened:
            started = time.monotonic()
            ntfy_push.save(self.c, "u-jane", self.ntfy.address, TOPIC, None, False, 1.0)
            self.assertAlmostEqual(opened.call_args.kwargs["deadline"] - started, 15, delta=2)
            started = time.monotonic()
            self.assertEqual(self.check_in(), 1)
            self.assertAlmostEqual(opened.call_args.kwargs["deadline"] - started, 5, delta=2)

    def test_why_the_last_alert_failed_is_remembered_until_one_gets_through(self):
        self.set_up()
        with mock.patch.object(monitoring, "report"):
            for code, kind in ((401, "refused"), (429, "limited"), (500, "failed")):
                self.ntfy.status = code
                self.check_in()
                self.assertEqual(self.sees()["problem"], kind)
            with mock.patch.object(ntfy, "send", side_effect=RuntimeError("a bug")):
                self.assertEqual(self.check_in(), 0)
            self.assertEqual(self.sees()["problem"], "failed")
        self.ntfy.status = 200
        self.assertEqual(self.check_in(), 1)
        self.assertIsNone(self.sees()["problem"])

    def test_saving_again_clears_the_problem_and_an_older_failure_does_not_bring_it_back(self):
        self.set_up()
        sealed = self.row()["topic"]
        ntfy_push.ntfy_destinations.mark(self.c, "u-jane", sealed, "refused")
        self.assertEqual(self.sees()["problem"], "refused")
        self.set_up()
        self.assertIsNone(self.sees()["problem"])
        ntfy_push.ntfy_destinations.mark(self.c, "u-jane", sealed, "refused")
        self.assertIsNone(self.sees()["problem"])


class LostKeyTests(NtfyCase):
    NEW_KEY = "a-brand-new-key-abcdefghijklmnopqrstuvwxyz"

    def test_a_destination_that_cannot_be_unlocked_says_so_and_sends_nothing(self):
        self.set_up(details=True)
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": self.NEW_KEY}):
            self.assertEqual(self.sees(), {"server": self.ntfy.address, "topic": None, "has_token": True, "details": True, "problem": "locked"})
            self.assertEqual(self.check_in(), 0)
            with self.assertRaises(ntfy_push.Invalid) as caught:
                ntfy_push.save(self.c, "u-jane", self.ntfy.address, TOPIC, None, True, 9.0)
            self.assertEqual(str(caught.exception), ntfy_push.TOKEN_LOST)
            self.assertEqual(self.ntfy.asked, [])
            self.assertEqual(self.set_up(token=OTHER_TOKEN)["problem"], None)
            self.assertEqual(self.check_in(), 1)

    def test_a_new_secret_key_reseals_both_and_a_lost_one_is_only_warned_about(self):
        self.set_up()
        before = self.row()
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": self.NEW_KEY, "WAYPOINT_SECRET_KEY_OLD": os.environ["WAYPOINT_SECRET_KEY"]}):
            self.assertEqual(secretbox.encrypt_stored(self.c), 1)
            self.assertEqual(secretbox.encrypt_stored(self.c), 0)
        self.assertFalse({self.row()["topic"], self.row()["token"]} & {before["topic"], before["token"]})
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": self.NEW_KEY}):
            self.assertEqual(self.sees()["topic"], TOPIC)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(secretbox.encrypt_stored(self.c), 0)
        self.assertIn("ntfy topic or access token can't be decrypted", printed.getvalue())


class LapseTests(NtfyCase):
    ALLOWED = {"OIDC_ISSUER": "https://idp.example.com", "OIDC_CLIENT_ID": "waypoint", "OIDC_ALLOWED_EMAILS": "u-jane@example.com"}

    def test_it_ends_when_its_owner_can_no_longer_sign_in(self):
        self.set_up("u-jane")
        self.set_up("u-sam", topic="sams-own-topic")
        with mock.patch.dict(os.environ, self.ALLOWED):
            self.assertEqual(reminders.end_lapsed(self.c), 1)
        self.assertEqual(ntfy_push.owners(self.c), {"u-jane"})

    def test_nothing_is_sent_to_a_lapsed_owner(self):
        self.set_up("u-sam")
        with mock.patch.dict(os.environ, self.ALLOWED):
            self.assertEqual(self.due(base.LATER, hour=8), 0)
        self.assertEqual(self.ntfy.asked, [])
        self.assertEqual(ntfy_push.owners(self.c), set())


    def test_changed_flight_times_are_not_sent_to_a_lapsed_owner_by_ntfy_or_the_browser(self):
        self.set_up("u-jane", details=True)
        self.device("u-jane")
        trips.note_email_news(self.c, self.out["id"], {"updated": ["start_local"], "disagreed": []}, CHECK_IN.timestamp())
        with mock.patch.dict(os.environ, {**self.ALLOWED, "OIDC_ALLOWED_EMAILS": "u-sam@example.com"}):
            self.assertEqual(reminders.times_due(self.c, CHECK_IN.timestamp() - 60, CHECK_IN + timedelta(minutes=1), lambda: self.send), 0)
        self.assertEqual((self.ntfy.asked, self.sent), ([], []))
        self.assertEqual(reminders.owners(self.c), set())


class BackupTests(NtfyCase):

    def test_it_is_not_in_a_backup_and_a_restore_leaves_it_alone(self):
        self.set_up()
        self.c.commit()
        data = backup.export(self.c)
        self.assertNotIn("ntfy_destinations", data["tables"])
        self.assertNotIn(self.row()["topic"], json.dumps(data, default=str))
        backup.restore(self.c, data)
        self.assertEqual(self.sees()["topic"], TOPIC)


class RouteTests(base.RouteCase):

    def setUp(self):
        super().setUp()
        with db.session() as conn:
            conn.execute(delete(NtfyDestination))
        self.ntfy = FakeNtfy(self)

    def body(self, **change):
        return {"server": self.ntfy.address, "topic": TOPIC, "details": False, "token": TOKEN, **change}

    def saved(self, who):
        return self.call(who, "GET", "/api/reminders")[1]["ntfy"]

    def test_a_member_sets_it_up_sees_it_and_turns_it_off_and_nobody_else_can(self):
        self.assertIsNone(self.saved("ana"))
        made = {"server": self.ntfy.address, "topic": TOPIC, "has_token": True, "details": False, "problem": None}
        self.assertEqual(self.call("ana", "POST", "/api/reminders/ntfy", self.body()), (200, made))
        self.assertEqual(self.saved("ana"), made)
        self.assertIsNone(self.saved("ben"))
        self.assertEqual(self.call("ben", "DELETE", "/api/reminders/ntfy"), (200, {"ok": True}))
        self.assertEqual(self.saved("ana"), made)
        self.assertEqual(self.call("ana", "DELETE", "/api/reminders/ntfy"), (200, {"ok": True}))
        self.assertIsNone(self.saved("ana"))

    def test_the_token_is_never_in_a_reply_and_is_kept_when_it_is_left_out(self):
        self.assertNotIn(TOKEN, json.dumps(self.call("ana", "POST", "/api/reminders/ntfy", self.body())[1]))
        kept = self.body(topic=f"  {TOPIC}-2 ", details=True)
        del kept["token"]
        status, made = self.call("ana", "POST", "/api/reminders/ntfy", kept)
        self.assertEqual((status, made["topic"], made["has_token"], made["details"]), (200, f"{TOPIC}-2", True, True))
        self.assertNotIn(TOKEN, json.dumps(self.call("ana", "GET", "/api/reminders")[1]))
        self.assertFalse(self.call("ana", "POST", "/api/reminders/ntfy", self.body(token=""))[1]["has_token"])

    def test_a_refusal_quotes_neither_the_topic_the_token_nor_what_ntfy_said(self):
        self.ntfy.status, self.ntfy.reply = 403, b'{"code": 40301, "error": "CANARY-REPLY forbidden"}'
        with no_leaks(self, TOPIC, TOKEN, "CANARY-REPLY", sent_ok=True):
            status, got = self.call("ana", "POST", "/api/reminders/ntfy", self.body())
        self.assertEqual((status, got["error"]), (400, ntfy_push.REFUSALS["refused"]))
        self.assertIsNone(self.saved("ana"))
        for wrong in ({"server": "CANARY-SERVER"}, {"topic": "CANARY TOPIC"}, {"topic": "CANARY" * 20}, {"token": "CANARY TOKEN"}, {"token": "CANARY" * 50}, {"server": ""}, {"topic": ""},
                      {"server": 5}, {"topic": None}, {"token": None}, {"details": "yes"}, {"details": None}):
            status, got = self.call("ana", "POST", "/api/reminders/ntfy", self.body(**wrong))
            with self.subTest(wrong=wrong):
                self.assertEqual(status, 400)
                self.assertNotIn("CANARY", got["error"])
        self.assertEqual(len(self.ntfy.asked), 1)

    def test_a_lapsed_members_destination_ends_when_anyone_opens_settings(self):
        self.call("ben", "POST", "/api/reminders/ntfy", self.body())
        with mock.patch.dict(os.environ, {"OIDC_ALLOWED_EMAILS": "ana@example.com"}):
            self.assertEqual(self.call("ana", "GET", "/api/reminders")[0], 200)
        with db.session() as conn:
            self.assertEqual(ntfy_push.owners(conn), set())


if __name__ == "__main__":
    unittest.main()
