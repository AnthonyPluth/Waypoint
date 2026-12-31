import base64
import json
import os
import re
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from sqlalchemy import create_engine

from tests.phone_app import KEY, NOT_ON_A_PHONE, Phone, PhoneError
from tests.shared import scratch_dir
from tests.test_mail_scan import eml
from tests.test_web_app import PAGE, built_app
from waypoint.server import phone, serve
from waypoint.server.api import backups
from waypoint.storage import db, phone_database

SHARE = "/api/review/share"
BODY = "CANARY-BODY-FLIGHT-JSONLD-7Q2X"
CODE = "QX7M2K"
NUMBER = "CANARY5550123"
TEXT = "CANARY-SHARED-NOTE-8R3W a hotel in Lisbon, no times yet"
FILE = phone_database.FILE


def on_disk(folder) -> bytes:
    return b"".join(each.read_bytes() for each in sorted(Path(folder).rglob("*")) if each.is_file())


def rows(folder, query: str) -> list[tuple]:
    with closing(sqlite3.connect(os.path.join(folder, FILE))) as dbapi_conn:
        return dbapi_conn.execute(query).fetchall()


class PhoneCase(unittest.TestCase):
    def opened(self, folder, **how) -> Phone:
        started = Phone(folder, **how)
        self.addCleanup(self.shut, started)
        return started

    def shut(self, started: Phone) -> str:
        if started.process.poll() is not None:
            return ""
        return started.close()

    def ok(self, app: Phone, method: str, path: str, body=None):
        status, reply = app.req(method, path, body)
        self.assertEqual(status, 200, (method, path, reply))
        return reply


class PagesTests(PhoneCase):
    @classmethod
    def setUpClass(cls):
        cls.shell = os.path.join(scratch_dir(cls), "static")
        built_app(cls.shell)
        cls.folder = scratch_dir(cls)
        cls.app = Phone(cls.folder, PHONE_SHELL=cls.shell)
        cls.addClassCleanup(cls.app.close)
        cls.app.ask("seed_demo")

    def get(self, path: str):
        return self.ok(self.app, "GET", path)

    def test_the_web_app_itself_is_served(self):
        status, headers, page = self.app.handle("GET", "/", {"Accept": "text/html"})
        self.assertEqual((status, headers["content-type"]), (200, "text/html"))
        nonce = re.search(r"'nonce-([^']+)'", headers["content-security-policy"])
        self.assertIsNotNone(nonce)
        self.assertEqual(page, PAGE.replace(b"<script ", f'<script nonce="{nonce[1]}" '.encode()))
        self.assertEqual(self.app.handle("GET", "/assets/index-abc.js")[::2], (200, b"console.log(1)"))

    def test_upcoming_and_trips_open(self):
        state = self.get("/api/state")
        self.assertEqual((state["user"]["local"], state["mapkit"], state["person_id"]), (True, False, None))
        trips = self.get("/api/trips")["trips"]
        self.assertGreater(len(trips), 3)
        self.assertTrue(any(trip["segments"] for trip in trips))
        self.assertTrue(self.get("/api/flight-status")["statuses"])
        self.assertIn(self.get("/api/distance-unit")["distance_unit"], ("mi", "km"))
        some = [trip["id"] for trip in trips][:4]
        summaries = self.get("/api/trip-summaries?" + "&".join(f"trip={each}" for each in some))
        self.assertEqual(len(summaries["summaries"]), len(some))

    def test_one_trip_opens_with_its_bookings_places_and_emails(self):
        [first, *_] = [trip for trip in self.get("/api/trips")["trips"] if any(each["kind"] == "flight" for each in trip["segments"])]
        trip = self.get(f"/api/trips/{first['id']}")
        self.assertEqual((trip["name"], len(trip["segments"])), (first["name"], len(first["segments"])))
        self.assertTrue(self.get(f"/api/trips/{first['id']}/places")["airports"])
        self.assertIn("distance", json.dumps(self.get(f"/api/trips/{first['id']}/summary")))
        self.assertTrue(self.get("/api/people")["people"])
        self.assertTrue(self.get("/api/loyalty")["loyalty"])
        for each in trip["segments"]:
            self.get(f"/api/segments/{each['id']}/emails")
            self.get(f"/api/segments/{each['id']}/lounges")

    def test_stats_open(self):
        stats = self.get("/api/stats")
        self.assertGreater(stats["flights"]["count"], 0)
        self.assertTrue(stats["places"]["countries"])
        self.get(f"/api/stats?year={stats['years'][0]}")

    def test_settings_open_with_nothing_the_phone_cannot_do_switched_on(self):
        reminders = self.get("/api/reminders")
        self.assertEqual((reminders["public_key"], reminders["devices"]), ("", []))
        for path in ("mailboxes", "people", "ai", "home", "lounge-settings", "mcp-settings", "distance-unit", "aerodatabox-settings", "flightaware-settings"):
            with self.subTest(path=path):
                self.assertTrue(self.get(f"/api/{path}"))
        self.assertEqual(self.get("/api/mapkit/token"), {"enabled": False})
        self.assertEqual(self.app.req("GET", "/api/photo-sources")[0], 404)

    def test_a_browser_cannot_be_signed_up_for_notifications(self):
        public = "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM"
        device = {"endpoint": "https://web.push.apple.com/a-made-up-address", "p256dh": public, "auth": "tBHItJI5svbpez7KI4CCXg"}
        self.assertEqual(self.app.req("POST", "/api/reminders/devices", device), (400, {"error": "That subscription’s keys aren’t valid."}))
        self.assertEqual(rows(self.folder, "SELECT count(*) FROM push_devices"), [(0,)])

    def test_a_flights_status_is_asked_for_and_told_without_browser_notifications(self):
        first = self.get("/api/flight-status")["statuses"][0]
        status, reply = self.app.req("POST", f"/api/flight-status/{first['segment_id']}")
        self.assertIn(status, (200, 502), reply)
        with self.assertRaisesRegex(PhoneError, "this Waypoint can't send browser notifications"):
            self.app.ask("push_to_a_browser")

    def test_the_place_shared_emails_are_filed_under_is_not_shown_as_a_mailbox(self):
        self.assertEqual(len(rows(self.folder, "SELECT id FROM mailboxes WHERE status = 'phone'")), 1)
        shown = [each["address"] for each in self.get("/api/mailboxes")["mailboxes"]]
        self.assertEqual([(each,) for each in shown], rows(self.folder, "SELECT address FROM mailboxes WHERE owner_sub = 'local' AND status <> 'phone' ORDER BY id"))
        self.assertGreater(len(shown), 0)

    def test_review_opens(self):
        items = self.get("/api/review")["items"]
        self.assertTrue(items)
        self.assertTrue(self.get(f"/api/review/{items[0]['id']}/preview"))

    def test_the_copy_for_offline_and_the_backup_can_be_made(self):
        self.assertTrue(self.get("/api/offline")["trips"])
        status, headers, saved = self.app.handle("GET", "/api/backup")
        self.assertEqual((status, bool(saved)), (200, True))
        self.assertIn("attachment", headers["content-disposition"])

    def test_the_servers_checks_on_where_a_request_comes_from_still_hold(self):
        ours = {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}
        body = json.dumps({"name": "Refused"}).encode()
        for headers in ({"Origin": ours["Origin"]}, {**ours, "Origin": "https://elsewhere.example"}, {**ours, "Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.app.handle("POST", "/api/trips", headers, body)[0], 403)
        self.assertNotIn("Refused", [trip["name"] for trip in self.get("/api/trips")["trips"]])

    def test_the_caller_cannot_change_the_host_the_length_or_the_framing(self):
        sent = {"Host": "elsewhere.example", "Content-Length": "9999", "Transfer-Encoding": "chunked", "Connection": "keep-alive", "Expect": "100-continue"}
        self.assertEqual(self.app.req("GET", "/api/state", headers=sent)[0], 200)
        self.assertEqual(self.app.req("POST", "/api/distance-unit", {"distance_unit": "km"}, sent), (200, {"distance_unit": "km"}))

    def test_a_request_that_would_carry_another_is_refused(self):
        for method, target, headers in (("GET", "/api/state\r\nX: 1", {}), ("GET\r\n", "/", {}), ("GET", "/", {"A": "b\r\nX-Waypoint: 1"}),
                                        ("GET", "/", {"A\n": "b"}), ("GET", "/\0", {}), ("GET", "/\u2019", {})):
            with self.subTest(target=target, headers=headers):
                self.assertEqual(self.app.handle(method, target, headers)[0], 400)

    def test_an_unknown_address_answers_as_a_server_does(self):
        self.assertEqual(self.app.req("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.app.req("GET", "/api/trips/999999")[0], 404)

    def test_requests_at_the_same_time_all_answer(self):
        headers = {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}
        added = [("POST", "/api/trips", headers, base64.b64encode(json.dumps({"name": f"Together {n}"}).encode()).decode()) for n in range(12)]
        read = [("GET", path, {}, "") for path in ("/api/trips", "/api/stats", "/api/review", "/api/people")] * 3
        self.assertEqual([status for status, _, _ in self.app.ask("at_once", [*added, *read])], [200] * 24)
        names = [trip["name"] for trip in self.get("/api/trips")["trips"]]
        self.assertEqual(sorted(name for name in names if name.startswith("Together")), sorted(f"Together {n}" for n in range(12)))

    def test_cities_are_matched_as_postgres_matches_them(self):
        [first] = rows(self.folder, "SELECT count(*) FROM airports WHERE city = 'Ålesund'")
        self.assertGreater(first[0], 0)
        trip = self.ok(self.app, "POST", "/api/trips", {"name": "North"})
        self.ok(self.app, "POST", "/api/segments", {"kind": "hotel", "trip_id": trip["id"], "start_local": "2025-06-01T15:00", "end_local": "2025-06-03T11:00",
                                                   "provider": "Example Hotel", "details": {"address": "Storgata 1, Ålesund"}})
        [stay] = self.get(f"/api/trips/{trip['id']}")["segments"]
        self.assertEqual(stay["start_zone"], "Europe/Oslo")

    def test_nothing_opens_a_socket_or_starts_a_thread_or_needs_a_compiled_package(self):
        self.get("/api/state")
        self.assertEqual(self.app.ask("sockets"), [])
        self.assertEqual(self.app.ask("threads"), ["MainThread"])
        self.assertEqual(set(self.app.ask("loaded")) & set(NOT_ON_A_PHONE), set())


class KeptTests(PhoneCase):
    def setUp(self):
        self.folder = scratch_dir(self)

    def test_a_trip_and_its_booking_are_there_after_a_restart(self):
        first = self.opened(self.folder)
        self.assertEqual(self.ok(first, "GET", "/api/trips")["trips"], [])
        trip = self.ok(first, "POST", "/api/trips", {"name": "A week away"})
        booking = self.ok(first, "POST", "/api/segments", {
            "kind": "flight", "trip_id": trip["id"], "origin": "JFK", "destination": "LHR", "start_local": "2027-03-01T19:00", "end_local": "2027-03-02T07:10",
            "provider": "Example Air", "confirmation": "MADEUP", "details": {"flight_number": "EX101"}, "price": {"amount_minor": 41250, "currency": "USD"}})
        before = self.ok(first, "GET", f"/api/trips/{trip['id']}")
        self.assertEqual(self.shut(first).count("Traceback"), 0)
        second = self.opened(self.folder)
        self.assertEqual(self.ok(second, "GET", f"/api/trips/{trip['id']}"), before)
        [kept] = before["segments"]
        self.assertEqual((kept["id"], kept["start_zone"], kept["end_zone"], kept["confirmation"]), (booking["id"], "America/New_York", "Europe/London", "MADEUP"))
        self.assertEqual(second.req("DELETE", f"/api/trips/{trip['id']}")[0], 200)
        self.assertEqual((self.ok(second, "GET", "/api/trips")["trips"], rows(self.folder, "SELECT id FROM segments")), ([], []))

    def test_a_loyalty_number_is_sealed_in_the_file_and_reads_back(self):
        first = self.opened(self.folder)
        person = self.ok(first, "POST", "/api/people", {"display_name": "Jo Example"})
        added = self.ok(first, "POST", "/api/loyalty", {"person_id": person["id"], "kind": "hotel", "program": "Marriott Bonvoy", "number": NUMBER})
        self.assertNotIn(NUMBER, json.dumps(self.ok(first, "GET", "/api/loyalty")))
        self.assertNotIn(NUMBER.encode(), on_disk(self.folder))
        self.assertNotIn(NUMBER, self.shut(first))
        [[stored]] = rows(self.folder, "SELECT number FROM loyalty_ids")
        self.assertNotIn(NUMBER, stored)
        second = self.opened(self.folder)
        self.assertEqual(self.ok(second, "POST", f"/api/loyalty/{added['id']}/reveal"), {"number": NUMBER})
        self.assertNotIn(NUMBER.encode(), on_disk(self.folder))

    def test_another_key_reads_nothing_and_leaves_the_number_as_it_was(self):
        first = self.opened(self.folder)
        person = self.ok(first, "POST", "/api/people", {"display_name": "Jo Example"})
        added = self.ok(first, "POST", "/api/loyalty", {"person_id": person["id"], "kind": "hotel", "program": "Marriott Bonvoy", "number": NUMBER})
        self.shut(first)
        before = rows(self.folder, "SELECT number FROM loyalty_ids")
        other = self.opened(self.folder, key="another-made-up-key-for-the-phone-tests")
        status, reply = other.req("POST", f"/api/loyalty/{added['id']}/reveal")
        self.assertNotEqual(status, 200)
        self.assertNotIn(NUMBER, json.dumps(reply))
        self.assertEqual(rows(self.folder, "SELECT number FROM loyalty_ids"), before)


class SharedMailTests(PhoneCase):
    def setUp(self):
        self.folder = scratch_dir(self)
        self.app = self.opened(self.folder)

    def share(self, name: str, data: bytes):
        return self.ok(self.app, "POST", SHARE, {"kind": "file", "name": name, "file": base64.b64encode(data).decode()})

    def kept(self) -> int:
        return rows(self.folder, "SELECT count(*) FROM stored_messages")[0][0]

    def test_a_booking_email_becomes_the_booking_and_is_not_kept(self):
        self.ok(self.app, "POST", "/api/people", {"display_name": "Jane Doe"})
        done = self.share("Booking.eml", eml("flight_jsonld"))
        self.assertEqual((done["ok"], done["bookings"], done["review"]), (True, 1, 0))
        [trip] = self.ok(self.app, "GET", "/api/trips")["trips"]
        [flight] = trip["segments"]
        self.assertEqual((flight["kind"], flight["origin"], flight["destination"], flight["confirmation"]), ("flight", "JFK", "LHR", CODE))
        self.assertIn(BODY, done["on_phone"]["email"]["text"])
        self.assertEqual((flight["has_email"], self.ok(self.app, "GET", f"/api/segments/{flight['id']}/emails")), (False, {"emails": []}))
        self.assertEqual(self.kept(), 1)
        self.assertNotIn(BODY.encode(), on_disk(self.folder))
        self.assertEqual(self.app.ask("sockets"), [])
        self.assertEqual(self.app.req("DELETE", f"/api/segments/{flight['id']}")[0], 200)
        self.assertEqual(self.kept(), 0)
        said = self.shut(self.app)
        for private in (BODY, CODE, "Jane Doe"):
            self.assertNotIn(private, said)

    def test_a_note_without_a_booking_waits_in_review_until_it_is_dismissed(self):
        self.ok(self.app, "POST", "/api/people", {"display_name": "Jane Doe"})
        done = self.ok(self.app, "POST", SHARE, {"kind": "text", "text": TEXT})
        self.assertEqual((done["bookings"], done["review"], self.kept()), (0, 1, 1))
        [item] = self.ok(self.app, "GET", "/api/review")["items"]
        self.assertEqual(item["reason"], "no_markup")
        self.assertNotIn(TEXT.encode(), on_disk(self.folder))
        self.ok(self.app, "DELETE", f"/api/review/{item['id']}")
        self.assertEqual((self.ok(self.app, "GET", "/api/review")["items"], self.kept()), ([], 0))
        self.assertNotIn(TEXT, self.shut(self.app))

    def test_what_apples_model_finds_waits_in_review_without_the_email(self):
        self.ok(self.app, "POST", "/api/people", {"display_name": "Jane Doe"})
        found = {"kind": "hotel", "origin": "Harbour Hotel", "start_local": "2027-03-04T15:00", "confirmation": "HB4471X"}
        self.app.ask("read_as", {"bookings": [found]})
        text = f"{TEXT} Harbour Hotel HB4471X"
        done = self.ok(self.app, "POST", SHARE, {"kind": "text", "text": text})
        self.assertEqual((done["bookings"], done["review"], len(self.app.ask("given"))), (0, 1, 1))
        [item] = self.ok(self.app, "GET", "/api/review")["items"]
        self.assertEqual(item["suggestions"], [{**found, "end_local": ""}])
        self.assertEqual(self.ok(self.app, "GET", "/api/trips")["trips"], [])
        self.assertNotIn(TEXT.encode(), on_disk(self.folder))
        self.assertEqual(self.app.ask("sockets"), [])
        self.assertNotIn(TEXT, self.shut(self.app))

    def test_what_a_server_refuses_is_refused_with_the_same_words(self):
        status, reply = self.app.req("POST", SHARE, {"kind": "file", "name": "ticket.pdf", "file": base64.b64encode(b"%PDF-1.4").decode()})
        self.assertEqual((status, "Waypoint can read a shared email" in reply["error"], self.kept()), (400, True, 0))


class StartTests(PhoneCase):
    def setUp(self):
        self.folder = os.path.join(scratch_dir(self), "Waypoint")

    def test_nothing_is_answered_before_it_starts(self):
        app = self.opened(self.folder, start=False)
        with self.assertRaisesRegex(PhoneError, phone.NOT_STARTED):
            app.handle("GET", "/api/state")
        with self.assertRaisesRegex(PhoneError, phone.NOT_STARTED):
            app.ask("seed_demo")
        self.assertFalse(os.path.exists(self.folder))

    def test_starting_again_changes_nothing_and_another_folder_or_key_is_refused(self):
        app = self.opened(self.folder)
        self.ok(app, "POST", "/api/trips", {"name": "Kept"})
        app.ask("start", self.folder, KEY)
        for folder, key in ((self.folder + "-two", KEY), (self.folder, "another-made-up-key-for-the-phone-tests")):
            with self.assertRaisesRegex(PhoneError, phone.ANOTHER):
                app.ask("start", folder, key)
        self.assertEqual([trip["name"] for trip in self.ok(app, "GET", "/api/trips")["trips"]], ["Kept"])
        self.assertFalse(os.path.exists(self.folder + "-two"))
        self.assertEqual(os.stat(self.folder).st_mode & 0o777, 0o700)

    def test_a_missing_or_weak_key_is_refused_before_anything_is_written(self):
        app = self.opened(self.folder, start=False)
        for key in ("", "short"):
            with self.subTest(key=key), self.assertRaisesRegex(PhoneError, "^ValueError"):
                app.ask("start", self.folder, key)
        self.assertFalse(os.path.exists(os.path.join(self.folder, FILE)))
        app.ask("start", self.folder, KEY)
        self.assertEqual(self.ok(app, "GET", "/api/trips")["trips"], [])

    def test_a_folder_that_cannot_be_used_is_an_error_and_can_be_tried_again(self):
        blocked = os.path.join(scratch_dir(self), "a-file")
        Path(blocked).write_text("not a folder")
        app = self.opened(self.folder, start=False)
        with self.assertRaises(PhoneError):
            app.ask("start", blocked, KEY)
        app.ask("start", self.folder, KEY)
        self.assertEqual(self.ok(app, "GET", "/api/trips")["trips"], [])

    def test_a_start_that_fails_after_the_database_opened_leaves_nothing_open_and_can_be_tried_again(self):
        app = self.opened(self.folder, start=False, PHONE_FAILS_ONCE="1")
        with self.assertRaisesRegex(PhoneError, "a made-up problem"):
            app.ask("start", self.folder, KEY)
        self.assertFalse(app.ask("on_phone"))
        with self.assertRaisesRegex(PhoneError, phone.NOT_STARTED):
            app.handle("GET", "/api/state")
        app.ask("start", self.folder, KEY)
        self.assertTrue(app.ask("on_phone"))
        self.assertEqual(self.ok(app, "GET", "/api/trips")["trips"], [])

    def test_after_a_stop_nothing_answers_and_another_folder_and_key_can_be_opened(self):
        app = self.opened(self.folder)
        self.ok(app, "POST", "/api/trips", {"name": "Before the stop"})
        app.ask("stop")
        self.assertFalse(app.ask("on_phone"))
        for what in (lambda: app.handle("GET", "/api/state"), lambda: app.ask("seed_demo")):
            with self.assertRaisesRegex(PhoneError, phone.NOT_STARTED):
                what()
        shutil.rmtree(self.folder)
        app.ask("stop")
        app.ask("start", self.folder, "another-made-up-key-for-the-phone-tests")
        self.assertEqual(self.ok(app, "GET", "/api/trips")["trips"], [])
        self.ok(app, "POST", "/api/trips", {"name": "After the stop"})
        self.assertNotIn(b"Before the stop", on_disk(self.folder))

    def test_the_made_up_trips_are_added_once(self):
        app = self.opened(self.folder)
        mine = self.ok(app, "POST", "/api/trips", {"name": "Mine"})
        self.assertTrue(app.ask("seed_demo"))
        trips = self.ok(app, "GET", "/api/trips")["trips"]
        self.assertGreater(len(trips), 5)
        self.assertIn(mine["id"], [trip["id"] for trip in trips])
        self.assertFalse(app.ask("seed_demo"))
        self.assertEqual(self.ok(app, "GET", "/api/trips")["trips"], trips)

    def test_a_new_database_needs_room_and_a_saved_one_opens_without_it(self):
        app = self.opened(self.folder, start=False)
        os.makedirs(self.folder)
        self.assertTrue(app.ask("has_room", self.folder))
        self.assertEqual(app.ask("room_with", phone.ROOM - 1, self.folder), [False, [self.folder]])
        self.assertEqual(app.ask("room_with", phone.ROOM, self.folder), [True, [self.folder]])
        app.ask("start", self.folder, KEY)
        self.assertEqual(app.ask("room_with", 0, self.folder), [True, []])

    def test_a_file_that_is_not_waypoints_is_left_alone(self):
        os.makedirs(self.folder)
        with closing(sqlite3.connect(os.path.join(self.folder, FILE))) as dbapi_conn:
            dbapi_conn.execute("CREATE TABLE other (a TEXT)")
            dbapi_conn.commit()
        with self.assertRaisesRegex(PhoneError, "isn't one Waypoint made"):
            self.opened(self.folder, start=False).ask("start", self.folder, KEY)
        self.assertEqual(rows(self.folder, "SELECT name FROM sqlite_master"), [("other",)])

    def test_with_no_cipher_a_secret_is_refused_never_written_in_the_clear(self):
        app = self.opened(self.folder, PHONE_WITHOUT_A_CIPHER="1")
        person = self.ok(app, "POST", "/api/people", {"display_name": "Jo Example"})
        status, reply = app.req("POST", "/api/loyalty", {"person_id": person["id"], "kind": "hotel", "program": "Marriott Bonvoy", "number": NUMBER})
        self.assertEqual((status, NUMBER in json.dumps(reply)), (500, False))
        self.assertEqual(rows(self.folder, "SELECT count(*) FROM loyalty_ids"), [(0,)])
        status, _ = app.req("POST", SHARE, {"kind": "text", "text": TEXT})
        self.assertEqual((status, rows(self.folder, "SELECT count(*) FROM stored_messages")), (500, [(0,)]))
        for private in (NUMBER.encode(), TEXT.encode()):
            self.assertNotIn(private, on_disk(self.folder))

    def test_a_reference_to_a_missing_row_is_refused(self):
        app = self.opened(self.folder)
        self.assertEqual(app.req("POST", "/api/loyalty", {"person_id": 999, "kind": "hotel", "program": "Marriott Bonvoy", "number": NUMBER})[0], 404)
        with closing(sqlite3.connect(os.path.join(self.folder, FILE))) as dbapi_conn:
            dbapi_conn.execute("PRAGMA foreign_keys = ON")
            with self.assertRaises(sqlite3.IntegrityError):
                dbapi_conn.execute("INSERT INTO segment_travelers (segment_id, person_id, name) VALUES (999, 999, 'Nobody')")
            with self.assertRaises(sqlite3.IntegrityError):
                dbapi_conn.execute("INSERT INTO trips (name, auto, done_at) VALUES ('Typed', 0, 'not a number')")

    def test_a_restore_is_refused_and_changes_nothing(self):
        app = self.opened(self.folder)
        self.ok(app, "POST", "/api/trips", {"name": "Kept"})
        saved = app.handle("GET", "/api/backup")[2]
        self.ok(app, "POST", "/api/trips", {"name": "Later"})
        files = set(os.listdir(self.folder))
        for path in ("/api/backup/inspect", "/api/restore"):
            with self.subTest(path):
                status, _, reply = app.handle("POST", path, {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}, saved)
                self.assertEqual((status, json.loads(reply)["error"]), (501, backups.NOT_ON_THE_PHONE))
        self.assertEqual(set(os.listdir(self.folder)), files)
        self.assertEqual(sorted(trip["name"] for trip in self.ok(app, "GET", "/api/trips")["trips"]), ["Kept", "Later"])


LATER = """import sqlalchemy as sa
from alembic import op

revision = '9001'
down_revision = '{head}'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('trips', sa.Column('mood', sa.Text(), nullable=True))
    with op.batch_alter_table('segments') as batch:
        batch.alter_column('provider', new_column_name='company')
{more}

def downgrade() -> None:
    pass
"""


class UpgradeTests(PhoneCase):
    def setUp(self):
        self.folder = scratch_dir(self)
        self.migrations = os.path.join(scratch_dir(self), "migrations")
        shutil.copytree(os.path.join(os.path.dirname(db.__file__), "migrations"), self.migrations, ignore=shutil.ignore_patterns("__pycache__"))
        app = self.opened(self.folder)
        trip = self.ok(app, "POST", "/api/trips", {"name": "Before"})
        self.ok(app, "POST", "/api/segments", {"kind": "flight", "trip_id": trip["id"], "origin": "JFK", "destination": "LHR", "provider": "Example Air",
                                               "start_local": "2027-03-01T19:00", "end_local": "2027-03-02T07:10"})
        self.shut(app)
        [[self.head]] = rows(self.folder, "SELECT version_num FROM alembic_version")

    def later(self, more: str = "") -> None:
        Path(self.migrations, "versions", "9001_later.py").write_text(LATER.format(head=self.head, more=more), encoding="utf-8")

    def test_a_later_version_of_the_app_upgrades_what_is_there(self):
        self.later()
        self.opened(self.folder, PHONE_MIGRATIONS=self.migrations)
        self.assertEqual(rows(self.folder, "SELECT version_num FROM alembic_version"), [("9001",)])
        self.assertEqual(rows(self.folder, "SELECT name, mood FROM trips"), [("Before", None)])
        self.assertEqual(rows(self.folder, "SELECT company, trip_id FROM segments"), [("Example Air", 1)])

    def test_an_upgrade_that_fails_leaves_the_database_as_it_was(self):
        for more in ("    raise RuntimeError('a made-up problem')\n", "    op.execute(sa.text('UPDATE segments SET trip_id = 999'))\n"):
            with self.subTest(more=more):
                self.later(more)
                with self.assertRaises(PhoneError):
                    self.opened(self.folder, start=False, PHONE_MIGRATIONS=self.migrations).ask("start", self.folder, KEY)
                self.assertEqual(rows(self.folder, "SELECT version_num FROM alembic_version"), [(self.head,)])
                self.assertEqual(rows(self.folder, "SELECT provider, trip_id FROM segments"), [("Example Air", 1)])


class ServerStaysOnPostgresTests(unittest.TestCase):
    def setUp(self):
        self.data = scratch_dir(self)
        self.env = {**{name: value for name, value in os.environ.items() if name != "DATABASE_URL"}, "WAYPOINT_DATA": self.data}

    def test_a_server_refuses_a_sqlite_address_with_the_words_it_always_had(self):
        for url in ("sqlite://", "sqlite:////data/waypoint.sqlite3", "sqlite+pysqlite:////data/waypoint.sqlite3", "file:/data/waypoint.sqlite3"):
            with self.subTest(url=url), mock.patch.dict(os.environ, {**self.env, "DATABASE_URL": url}, clear=True):
                with self.assertRaises(SystemExit) as refused:
                    serve()
                self.assertIn("DATABASE_URL isn't a Postgres address", str(refused.exception))
                with self.assertRaises(SystemExit):
                    db.engine()
        self.assertEqual(os.listdir(self.data), [])

    def test_a_process_on_the_phones_database_never_serves(self):
        found = create_engine("sqlite://")
        with mock.patch.dict(os.environ, {**self.env, "DATABASE_URL": "postgresql://u:p@h/d"}, clear=True), mock.patch.dict(db._engines, clear=True):
            db.use_phone(found)
            self.addCleanup(db.leave_phone)
            with self.assertRaises(SystemExit) as refused:
                serve()
            db.leave_phone()
        self.assertEqual(str(refused.exception), db.PHONE_ONLY)
        self.assertFalse(db.on_phone())

    def test_a_server_process_cannot_be_switched_to_the_phones_database(self):
        with mock.patch.dict(db._engines, {("postgresql+psycopg://h/d", None): mock.Mock()}, clear=True):
            with self.assertRaisesRegex(RuntimeError, db.SERVER_ONLY):
                phone_database.open_in(self.data)
        self.assertFalse(db.on_phone())


if __name__ == "__main__":
    unittest.main()
