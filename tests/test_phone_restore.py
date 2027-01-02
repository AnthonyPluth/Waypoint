import base64
import gzip
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from alembic import command
from sqlalchemy import MetaData, column, func, insert, select
from sqlalchemy import table as named

from tests.phone_app import KEY, Phone, PhoneError
from tests.privacy import no_leaks
from tests.shared import TODAY, DbCase, add_database, database_path, scratch_dir
from tests.test_mail_scan import eml
from tests.test_phone import BODY, CODE, FILE, SHARE, PhoneCase, on_disk, rows
from waypoint.domain import demo
from waypoint.domain.mail import scan, shared
from waypoint.providers import gmail
from waypoint.server.api import backups
from waypoint.storage import backup, db, schema, secretbox
from waypoint.storage.models import LoyaltyId, Mailbox, Person, Photo, PhotoSource, Segment, Trip, TripPerson, User

OURS = {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}
ANOTHER_KEY = "another-made-up-keychain-key-for-the-phone-tests"
NUMBER = "CANARY-NUMBER-7731"
NAME = "Canary Traveller Quill"
AWKWARD = "Zoë’s “trip” 🐶 %s %% \\ \n\t'\"; DROP TABLE trips; --  \u2028 ﷽ İ ẞ"


def everything(folder) -> dict[str, list[tuple]]:
    with closing(sqlite3.connect(os.path.join(folder, FILE))) as dbapi_conn:
        names = [name for [name] in dbapi_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: sorted(dbapi_conn.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr) for name in names}


def copies(folder) -> list[str]:
    return sorted(name for name in os.listdir(folder) if not name.startswith(FILE))


def unpacked(raw: bytes) -> dict:
    return json.loads(gzip.decompress(raw))


def packed(data: dict) -> bytes:
    return gzip.compress(json.dumps(data).encode())


def held(raw: bytes) -> dict[str, list]:
    out = {}
    for name, saved in unpacked(raw)["tables"].items():
        found = [dict(zip(saved["columns"], row, strict=True)) for row in saved["rows"]]
        out[name] = sorted((row for row in found if row.get("address") != shared.PHONE), key=lambda row: json.dumps(row, sort_keys=True, default=str))
    return out


class RestoreCase(PhoneCase):
    maxDiff = 4000

    def new_phone(self, **how) -> Phone:
        return self.opened(scratch_dir(self), **how)

    def backup_of(self, app: Phone) -> bytes:
        status, _, raw = app.handle("GET", "/api/backup")
        self.assertEqual(status, 200)
        return raw

    def send(self, app: Phone, path: str, raw: bytes) -> tuple[int, dict]:
        status, _, reply = app.handle("POST", path, OURS, raw)
        return status, json.loads(reply)

    def restored(self, app: Phone, raw: bytes) -> dict:
        status, reply = self.send(app, "/api/restore", raw)
        self.assertEqual((status, reply.get("ok")), (200, True), reply)
        return reply

    def trip_names(self, app: Phone) -> list[str]:
        return sorted(trip["name"] for trip in self.ok(app, "GET", "/api/trips")["trips"])


class PhoneToPhoneTests(RestoreCase):
    def test_everything_comes_back_on_another_phone_with_the_same_key(self):
        old = self.new_phone()
        old.ask("seed_demo")
        raw = self.backup_of(old)
        new = self.new_phone()
        self.ok(new, "POST", "/api/trips", {"name": "Only on the new one"})
        status, inspected = self.send(new, "/api/backup/inspect", raw)
        self.assertEqual((status, inspected["source"], inspected["database"]), (200, "postgres", "postgres"))
        self.assertEqual(inspected["counts"], {"users": 2, "total": sum(len(saved["rows"]) for saved in unpacked(raw)["tables"].values())})
        done = self.restored(new, raw)
        self.assertEqual((done["unreadable_secrets"], done["counts"]["trips"]), ([], len(unpacked(raw)["tables"]["trips"]["rows"])))
        self.assertEqual(held(self.backup_of(new)), held(raw))
        self.assertNotIn("Only on the new one", self.trip_names(new))
        self.assertEqual(rows(new.folder, "PRAGMA foreign_key_check"), [])
        self.assertEqual((new.ask("sockets"), new.ask("threads")), ([], ["MainThread"]))

    def test_the_same_person_is_there_and_every_page_opens_after_a_restore(self):
        app = self.new_phone()
        app.ask("seed_demo")
        raw = self.backup_of(app)
        before = self.ok(app, "GET", "/api/state")["user"]
        self.restored(app, raw)
        self.assertEqual((before, self.ok(app, "GET", "/api/state")["user"]), ({"name": None, "email": None, "local": True},) * 2)
        for path in ("/api/trips", "/api/flight-status", "/api/people", "/api/stats", "/api/review", "/api/mailboxes", "/api/offline", "/api/loyalty", "/api/reminders"):
            with self.subTest(path):
                self.ok(app, "GET", path)
        self.assertTrue(self.ok(app, "POST", "/api/trips", {"name": "After"})["id"])

    def test_new_rows_continue_after_the_highest_number_of_the_backup(self):
        old = self.new_phone()
        for name in ("One", "Two", "Three"):
            self.ok(old, "POST", "/api/trips", {"name": name})
        self.ok(old, "DELETE", "/api/trips/2")
        raw = self.backup_of(old)
        new = self.new_phone()
        for n in range(9):
            self.ok(new, "POST", "/api/trips", {"name": f"Before {n}"})
        self.restored(new, raw)
        self.assertEqual(self.ok(new, "POST", "/api/trips", {"name": "Four"})["id"], 4)
        self.assertEqual(self.trip_names(new), ["Four", "One", "Three"])
        empty = self.new_phone()
        self.restored(new, self.backup_of(empty))
        self.assertEqual(self.ok(new, "POST", "/api/trips", {"name": "First"})["id"], 1)

    def test_an_email_shared_after_a_restore_is_still_read_and_kept(self):
        app = self.new_phone()
        data = unpacked(self.backup_of(app))
        data["tables"]["mailboxes"]["rows"] = []
        self.restored(app, packed(data))
        self.ok(app, "POST", "/api/people", {"display_name": "Jane Doe"})
        done = self.ok(app, "POST", SHARE, {"kind": "file", "name": "Booking.eml", "file": base64.b64encode(eml("flight_jsonld")).decode()})
        self.assertEqual((done["ok"], done["bookings"]), (True, 1))
        self.assertEqual(self.ok(app, "GET", "/api/mailboxes")["mailboxes"], [])

    def test_a_backup_made_with_another_key_brings_everything_else_back_and_names_what_cannot_be_read(self):
        old = self.new_phone()
        person = self.ok(old, "POST", "/api/people", {"display_name": NAME})["id"]
        self.ok(old, "POST", "/api/loyalty", {"person_id": person, "kind": "airline", "program": "Other", "number": NUMBER})
        self.ok(old, "POST", "/api/trips", {"name": "Kept"})
        sealed = rows(old.folder, "SELECT number FROM loyalty_ids")
        new = self.new_phone(key=ANOTHER_KEY)
        done = self.restored(new, self.backup_of(old))
        self.assertEqual(done["unreadable_secrets"], [backup.LOYALTY])
        self.assertEqual((self.trip_names(new), rows(new.folder, "SELECT number FROM loyalty_ids")), (["Kept"], sealed))
        self.ok(new, "GET", "/api/loyalty")
        self.shut(new)
        again = self.opened(new.folder, key=ANOTHER_KEY)
        self.assertEqual((self.trip_names(again), rows(new.folder, "SELECT number FROM loyalty_ids")), (["Kept"], sealed))
        self.assertNotIn(NUMBER.encode(), on_disk(new.folder))

    def test_requests_that_arrive_during_a_restore_all_answer(self):
        app = self.new_phone()
        app.ask("seed_demo")
        raw = base64.b64encode(self.backup_of(app)).decode()
        asked = [["GET", "/api/trips", {}, ""], ["POST", "/api/restore", OURS, raw], ["GET", "/api/state", {}, ""], ["GET", "/api/people", {}, ""]] * 3
        self.assertEqual([status for status, _, _ in app.ask("at_once", asked)], [200] * len(asked))

    def test_nothing_private_is_said_or_left_in_the_clear(self):
        old = self.new_phone()
        person = self.ok(old, "POST", "/api/people", {"display_name": "Jane Doe"})["id"]
        self.ok(old, "POST", "/api/loyalty", {"person_id": person, "kind": "airline", "program": "Other", "number": NUMBER})
        self.ok(old, "POST", SHARE, {"kind": "file", "name": "Booking.eml", "file": base64.b64encode(eml("flight_jsonld")).decode()})
        raw = self.backup_of(old)
        self.assertNotIn(NUMBER.encode(), gzip.decompress(raw))
        self.assertNotIn(BODY.encode(), gzip.decompress(raw))
        new = self.new_phone()
        self.restored(new, raw)
        self.restored(new, raw)
        data = unpacked(raw)
        data["tables"]["segments"]["rows"][0][data["tables"]["segments"]["columns"].index("trip_id")] = 999
        self.restored(new, packed(data))
        data["tables"]["people"]["columns"][0] = "display_name"
        self.assertEqual(self.send(new, "/api/restore", packed(data))[0], 500)
        [copy, *_] = [name for name in copies(new.folder)]
        for private in (NUMBER, BODY):
            self.assertNotIn(private.encode(), on_disk(new.folder))
            self.assertNotIn(private.encode(), gzip.decompress(Path(new.folder, copy).read_bytes()))
        self.assertEqual((old.ask("sockets"), new.ask("sockets")), ([], []))
        said = self.shut(old) + self.shut(new)
        self.assertIn("left out 1 row of segments", said)
        for private in (NUMBER, BODY, CODE, "Jane Doe", new.folder):
            self.assertNotIn(private, said)


class RefusedTests(RestoreCase):
    def setUp(self):
        self.app = self.new_phone()
        self.ok(self.app, "POST", "/api/trips", {"name": "Kept"})
        self.data = unpacked(self.backup_of(self.app))
        self.before = everything(self.app.folder)

    def test_what_a_server_refuses_is_refused_in_its_words_and_changes_nothing(self):
        cases = ((b"", backups.NO_FILE), (b"hello", "That file isn't a Waypoint backup."), (packed({"format": "another"}), "That file isn't a Waypoint backup."),
                 (packed({**self.data, "revision": "0999"}), backup.NEWER), (packed({**self.data, "version": backup.VERSION + 1}), backup.NEWER),
                 (packed({**self.data, "revision": "0033"}), backup.SQUASHED), (gzip.compress(bytes(backup.MAX_UNPACKED + 1)), "That backup is too large to restore."),
                 (packed(self.data)[:-20], "That file isn't a Waypoint backup."))
        for raw, words in cases:
            for path in ("/api/backup/inspect", "/api/restore"):
                with self.subTest(words=words, path=path):
                    self.assertEqual(self.send(self.app, path, raw), (400, {"error": words}))
        self.assertEqual((everything(self.app.folder), copies(self.app.folder)), (self.before, []))

    def test_a_file_over_the_limit_is_refused_without_being_read(self):
        status, reply = self.send(self.app, "/api/restore", bytes(backups.MAX_RESTORE_BODY + 1))
        self.assertEqual((status, reply["error"]), (413, "That request is too large."))
        self.assertEqual((everything(self.app.folder), copies(self.app.folder)), (self.before, []))

    def test_references_to_what_the_backup_lacks_are_left_out_as_on_a_server(self):
        trips, people = self.data["tables"]["trip_people"], self.data["tables"]["trips"]
        trips["rows"] = [[{"trip_id": 1, "person_id": 77}.get(name) for name in trips["columns"]]]
        people["rows"][0][people["columns"].index("booked_by")] = 78
        self.restored(self.app, packed(self.data))
        self.assertEqual(rows(self.app.folder, "SELECT name, booked_by FROM trips"), [("Kept", None)])
        self.assertEqual((rows(self.app.folder, "SELECT * FROM trip_people"), rows(self.app.folder, "PRAGMA foreign_key_check")), ([], []))

    def test_a_text_that_postgres_could_not_take_is_refused_here_too(self):
        status, _ = self.app.req("POST", "/api/trips", {"name": "A\0B"})
        self.assertEqual((status, everything(self.app.folder)), (500, self.before))


class FailureTests(RestoreCase):
    WRITES = "waypoint.storage.db:Connection.execute"
    PLACES = ((WRITES, 40), (WRITES, 75), (WRITES, 90), (WRITES, 100), (WRITES, 125), ("waypoint.storage.backup:dump", 1), ("waypoint.storage.backup:_put_off_reference_checks", 1),
              ("waypoint.storage.backup:_check_references", 1), ("waypoint.storage.backup:unreadable_secrets", 1), ("waypoint.domain.mail.shared:keep_on_phone", 1),
              ("waypoint.storage.backup:_finish_phone_copy", 1), ("waypoint.storage.db:Connection.commit", 1))
    AFTER = (("waypoint.storage.backup:_start_phone_copy", 1), ("waypoint.storage.backup:restore", 1), ("waypoint.storage.backup:_finish_phone_copy", 1))

    def setUp(self):
        self.app = self.new_phone()
        self.app.ask("seed_demo")
        self.ok(self.app, "POST", "/api/trips", {"name": AWKWARD})
        other = self.new_phone()
        other.ask("seed_demo")
        self.ok(other, "POST", "/api/trips", {"name": "From the other phone"})
        self.raw = self.backup_of(other)
        self.before = everything(self.app.folder)

    def older(self) -> bytes:
        return packed({**unpacked(self.raw), "revision": "0034", "tables": {"trips": {"columns": ["id", "name", "auto"], "rows": [[7, "From long ago", 0]]}}})

    def test_a_failure_at_any_point_leaves_everything_as_it_was(self):
        for place, nth in self.PLACES:
            with self.subTest(place=place, nth=nth):
                self.app.ask("break_once", place, nth, "raise")
                status, reply = self.send(self.app, "/api/restore", self.raw)
                self.assertEqual(status, 500, reply)
                self.assertIn("Something went wrong on Waypoint's side", reply["error"])
                self.assertEqual((everything(self.app.folder) == self.before, copies(self.app.folder)), (True, []))
        for place, nth in (("waypoint.storage.backup:_migrate", 1), ("waypoint.storage.backup:_migrate", 2), ("waypoint.storage.backup:_check_references", 1)):
            with self.subTest(place=place, nth=nth, older=True):
                self.app.ask("break_once", place, nth, "raise")
                self.assertEqual(self.send(self.app, "/api/restore", self.older())[0], 500)
                self.assertEqual((everything(self.app.folder) == self.before, copies(self.app.folder)), (True, []))
        self.restored(self.app, self.older())
        self.assertEqual((self.trip_names(self.app), len(copies(self.app.folder))), (["From long ago"], 1))

    def test_a_copy_that_cannot_be_saved_means_nothing_is_restored(self):
        self.app.ask("no_room_for_a_copy")
        status, reply = self.send(self.app, "/api/restore", self.raw)
        self.assertEqual((status, reply["error"]), (500, "Couldn’t save a copy of what’s here first (No space left on device), so nothing was restored."))
        self.assertEqual((everything(self.app.folder) == self.before, copies(self.app.folder)), (True, []))

    def test_an_app_that_ends_midway_opens_again_with_everything_as_it_was_and_nothing_left_over(self):
        for how, places in (("die", self.PLACES), ("after", self.AFTER)):
            for place, nth in places:
                with self.subTest(how=how, place=place, nth=nth):
                    self.app.ask("break_once", place, nth, how)
                    with self.assertRaisesRegex(AssertionError, "the phone's process ended"):
                        self.send(self.app, "/api/restore", self.raw)
                    self.app.close()
                    left = [name for name in copies(self.app.folder) if name != backup.UNFINISHED_COPY]
                    for name in left:
                        self.assertIn(AWKWARD, [trip["name"] for trip in held(Path(self.app.folder, name).read_bytes())["trips"]])
                        os.remove(os.path.join(self.app.folder, name))
                    self.app = self.opened(self.app.folder)
                    there = {**everything(self.app.folder), "sqlite_sequence": self.before["sqlite_sequence"]}
                    self.assertEqual((there == self.before, copies(self.app.folder)), (True, []))

    def test_an_app_that_ends_just_after_the_restore_opens_with_what_was_restored_and_the_copy(self):
        self.app.ask("break_once", "waypoint.storage.db:Connection.commit", 1, "after")
        with self.assertRaisesRegex(AssertionError, "the phone's process ended"):
            self.send(self.app, "/api/restore", self.raw)
        self.app.close()
        self.app = self.opened(self.app.folder)
        [copy] = copies(self.app.folder)
        self.assertNotIn(AWKWARD, self.trip_names(self.app))
        self.assertIn("From the other phone", self.trip_names(self.app))
        self.restored(self.app, Path(self.app.folder, copy).read_bytes())
        self.assertIn(AWKWARD, self.trip_names(self.app))


class SafetyCopyTests(RestoreCase):
    def setUp(self):
        self.app = self.new_phone()
        self.raw = self.backup_of(self.app)

    def test_a_copy_of_what_was_here_brings_it_back(self):
        self.ok(self.app, "POST", "/api/trips", {"name": AWKWARD})
        before = held(self.backup_of(self.app))
        done = self.restored(self.app, self.raw)
        self.assertEqual((self.trip_names(self.app), copies(self.app.folder)), ([], [os.path.basename(done["safety_copy"])]))
        self.assertEqual(os.stat(done["safety_copy"]).st_mode & 0o777, 0o600)
        self.restored(self.app, Path(done["safety_copy"]).read_bytes())
        self.assertEqual(held(self.backup_of(self.app)), before)

    def test_only_the_three_newest_copies_are_kept(self):
        for n in range(5):
            self.ok(self.app, "POST", "/api/trips", {"name": f"Trip {n}"})
            self.restored(self.app, self.raw)
        found = [held(Path(self.app.folder, name).read_bytes())["trips"] for name in copies(self.app.folder)]
        self.assertEqual(sorted(trip["name"] for [trip] in found), ["Trip 2", "Trip 3", "Trip 4"])

    def test_a_restore_that_starts_while_another_tidies_up_keeps_its_own_copy(self):
        self.ok(self.app, "POST", "/api/trips", {"name": AWKWARD})
        raw = self.backup_of(self.app)
        statuses = self.app.ask("restored_while_another_tidies", ["POST", "/api/restore", OURS, base64.b64encode(raw).decode()])
        self.assertEqual((statuses, self.trip_names(self.app)), ([200, 200], [AWKWARD]))
        found = copies(self.app.folder)
        self.assertEqual((len(found), backup.UNFINISHED_COPY in found), (2, False), found)

    def test_the_next_start_removes_an_unfinished_copy_and_any_past_the_newest_three(self):
        names = [f"{backup.BEFORE_RESTORE}-2027-01-0{day}-120000.json.gz" for day in range(1, 6)]
        for age, name in enumerate(reversed(names)):
            path = Path(self.app.folder, name)
            path.write_bytes(self.raw)
            os.utime(path, (1_800_000_000 - age, 1_800_000_000 - age))
        Path(self.app.folder, backup.UNFINISHED_COPY).write_bytes(self.raw[:30])
        Path(self.app.folder, "something-else").write_bytes(b"not ours")
        self.shut(self.app)
        self.opened(self.app.folder)
        self.assertEqual(copies(self.app.folder), ["something-else", *names[2:]])


class SavedTests(RestoreCase):
    def test_the_last_backup_is_the_one_that_was_saved_not_one_that_was_only_made(self):
        app = self.new_phone()

        def last():
            return self.ok(app, "GET", "/api/state")["last_backup"]
        app.ask("make_backup", "a made-up password")
        self.backup_of(app)
        self.assertIsNone(last())
        app.ask("backup_saved")
        when = last()
        self.assertIsNotNone(when)
        app.ask("make_backup", "a made-up password")
        self.backup_of(app)
        self.assertEqual(last(), when)

    def test_something_else_can_be_written_while_the_password_locks_the_key_and_the_file_is_packed(self):
        self.assertEqual(self.new_phone().ask("written_while_it_saves", "a made-up password"), ["_box", "compress"])

    def test_nothing_is_saved_before_it_starts(self):
        app = self.new_phone(start=False)
        for what in (("make_backup", "a made-up password"), ("backup_saved",)):
            with self.assertRaises(PhoneError):
                app.ask(*what)


def fill(conn) -> None:
    demo.seed(conn)
    conn.execute(insert(User).values(sub="a:1|’", email="ana@example.com", name=AWKWARD, last_seen=1e-9))
    conn.execute(insert(Person).values(id=901, display_name=AWKWARD, user_sub="a:1|’"))
    conn.execute(insert(Trip).values(id=902, name=AWKWARD, auto=True, notes="", done_at=-1.5))
    conn.execute(insert(TripPerson).values(trip_id=902, person_id=901))
    conn.execute(insert(LoyaltyId).values(person_id=901, kind="airline", program="Other", number=secretbox.encrypt(AWKWARD), expiry=None, notes=AWKWARD))
    conn.execute(insert(PhotoSource).values(id=903, person_id=901, owner_sub="a:1|’", url="https://photos.example.com:2283", immich_user_id="u-1",
                                            api_key=secretbox.encrypt("made-up-key"), label=AWKWARD, status="refused", last_sync=0.1 + 0.2, last_error=None, created=1.7976931348623157e308))
    conn.execute(insert(Photo).values(id=2**30, source_id=903, asset_id="asset-%_1", asset_updated="2026-01-02T03:04:05.678Z", kind="video",
                                      taken_utc="2026-01-02T03:04:05.000Z", taken_local="2026-01-01T22:04", taken_offset=-300, latitude=-12.345678901234567, longitude=0.0,
                                      location_source="inferred", state="Ñ", country="", trip_id=902, match="far", distance_km=412.5, decided_by="owner", seen=1700000000.5))
    db.set_setting(conn, "awkward", AWKWARD)


class ServerAndPhoneTests(RestoreCase, DbCase):
    def setUp(self):
        keyed = mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": KEY})
        keyed.start()
        self.addCleanup(keyed.stop)
        DbCase.setUp(self)

    def another_server(self, name: str):
        c = db.connect(add_database(self, os.path.join(os.path.dirname(self.path), name)))
        self.addCleanup(c.close)
        return c

    def server_backup(self) -> bytes:
        fill(self.c)
        self.c.commit()
        return backup.dump(self.c)

    def next_ids(self, app: Phone, conn) -> None:
        for name in sorted(schema.AUTO_ID):
            made = schema.metadata.tables[name]
            [[there]] = rows(app.folder, f"SELECT coalesce((SELECT seq FROM sqlite_sequence WHERE name = '{name}'), 0)")
            [[highest]] = rows(app.folder, f"SELECT coalesce(max(id), 0) FROM {name}")
            self.assertEqual((name, there), (name, highest))
            self.assertLessEqual(there - (conn.execute(select(func.max(made.c.id))).scalar() or 0), 1 if name == "mailboxes" else 0)

    def test_a_servers_backup_comes_back_whole_on_a_phone(self):
        raw = self.server_backup()
        app = self.new_phone()
        done = self.restored(app, raw)
        self.assertEqual(done["unreadable_secrets"], [])
        self.assertEqual(held(self.backup_of(app)), held(raw))
        self.assertEqual({name: count for name, count in done["counts"].items() if count}, {name: len(kept) for name, kept in held(raw).items() if kept})
        self.next_ids(app, self.c)
        self.assertIn(AWKWARD, self.trip_names(app))
        self.assertIn(AWKWARD, [person["display_name"] for person in self.ok(app, "GET", "/api/people")["people"]])

    def test_a_phones_backup_comes_back_whole_on_a_server(self):
        app = self.new_phone()
        self.restored(app, self.server_backup())
        raw = self.backup_of(app)
        server = self.another_server("other.db")
        server.execute(insert(User).values(sub="old", email="old@example.com"))
        backup.restore(server, backup.load(raw))
        server.commit()
        self.assertEqual(held(backup.dump(server)), held(raw))
        self.assertEqual(backup.unreadable_secrets(server), [])
        self.next_ids(app, server)
        made = server.execute(insert(Trip).values(name="Next", auto=False))
        self.assertEqual(made.lastrowid, server.execute(select(func.max(Trip.id))).scalar())

    def test_a_phones_own_mailbox_is_never_asked_for_at_google_by_a_server(self):
        app = self.new_phone()
        self.ok(app, "POST", "/api/people", {"display_name": "Jane Doe"})
        self.ok(app, "POST", SHARE, {"kind": "file", "name": "Booking.eml", "file": base64.b64encode(eml("flight_jsonld")).decode()})
        backup.restore(self.c, backup.load(self.backup_of(app)))
        self.c.commit()
        [box] = self.c.execute(select(Mailbox.id, Mailbox.address, Mailbox.status)).fetchall()
        self.assertEqual(tuple(box)[1:], (shared.PHONE, gmail.ON_PHONE))
        google = {"GOOGLE_CLIENT_ID": "made-up-client", "GOOGLE_CLIENT_SECRET": "made-up-secret"}
        with no_leaks(self, BODY, NUMBER, database=self.path), mock.patch.dict(os.environ, google), mock.patch.object(gmail, "_post") as asked:
            self.assertTrue(gmail.configured())
            [result] = scan.scan_all(TODAY)
        self.assertEqual(asked.call_count, 0)
        self.assertEqual(result.state, "not_started")
        self.assertEqual(self.c.execute(select(Mailbox.status, Mailbox.last_error, Mailbox.scan_error)).fetchall(), [(gmail.ON_PHONE, None, None)])
        self.assertEqual(self.c.execute(select(func.count()).select_from(Segment)).scalar(), 1)

    def older_backup(self, revision: str) -> bytes:
        path = database_path(self, f"at-{revision}.db")
        now = backup.export(self.c)["tables"]
        with db.engine(path).begin() as conn:
            command.upgrade(db.alembic_config(conn), revision)
            then = MetaData()
            then.reflect(conn)
            for made in reversed(then.sorted_tables):
                if made.name != "alembic_version":
                    conn.execute(made.delete())
            for made in then.sorted_tables:
                saved = now.get(made.name)
                if not saved or not saved["rows"]:
                    continue
                cols = [name for name in saved["columns"] if name in made.c]
                conn.execute(insert(named(made.name, *(column(name) for name in cols))),
                             [{name: value for name, value in zip(saved["columns"], row, strict=True) if name in cols} for row in saved["rows"]])
        with db.session(path) as old:
            return backup.dump(old)

    def test_an_older_backup_is_brought_up_to_date_on_a_phone_exactly_as_on_a_server(self):
        self.server_backup()
        app = self.new_phone()
        for n, revision in enumerate(("0034", "0048", "0055")):
            with self.subTest(revision=revision):
                raw = self.older_backup(revision)
                self.assertEqual(unpacked(raw)["revision"], revision)
                server = self.another_server(f"from-{n}.db")
                backup.restore(server, backup.load(raw))
                server.commit()
                self.restored(app, raw)
                self.assertEqual(held(self.backup_of(app)), held(backup.dump(server)))
                self.assertEqual(unpacked(self.backup_of(app))["revision"], backup.head())
                self.assertTrue(self.trip_names(app))


if __name__ == "__main__":
    unittest.main()
