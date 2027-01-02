import base64
import gzip
import hashlib
import json
import os
import re
import unicodedata
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from sqlalchemy import insert, select

from tests.phone_app import KEY, PhoneError
from tests.privacy import no_leaks
from tests.shared import DbCase, own_database, serve, fetch
from tests.test_phone import on_disk, rows
from tests.test_phone_restore import ANOTHER_KEY, AWKWARD, NAME, NUMBER, RestoreCase, copies, everything, fill, held, packed, unpacked
from waypoint.server.api import backups
from waypoint.storage import backup, db, lockedkey, secretbox
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import LoyaltyId, Mailbox, Person, Segment, SegmentCode, StoredMessage

PASSWORD = "canary horse 🐴 battery’s staple"
SERVER_KEY = "a-made-up-key-of-a-server-for-the-password-tests"
KEPT = "CANARY-KEPT-EMAIL-TEXT"
GATE = "CANARY-GATE-CODE-PICTURE"
ONLY_ABOUT_THE_PASSWORD = {"about_password": True}


def said(password: str) -> bytes:
    return b"waypoint-password " + urllib.parse.quote(password, safe="").encode() + b"\n"


def key_of(secret: str) -> bytes:
    return secretbox._from_passphrase(secret)


def in_the_clear(raw: bytes, secret: str) -> dict[str, list]:
    data, box = unpacked(raw), secretbox.Fernet(key_of(secret))
    for saved in data["tables"].values():
        saved["rows"] = [[box.decrypt(cell.removeprefix(secretbox.PREFIX).encode()).decode() if secretbox.is_encrypted(cell) else cell for cell in row] for row in saved["rows"]]
    return held(packed(data))


def sealed_places(raw: bytes) -> set[str]:
    return {f"{name}.{column}" for name, saved in unpacked(raw)["tables"].items()
            for row in saved["rows"] for column, cell in zip(saved["columns"], row, strict=True) if secretbox.is_encrypted(cell)}


class EntryTests(unittest.TestCase):
    def setUp(self):
        self.keyed(KEY)
        self.entry = {lockedkey.ENTRY: lockedkey.lock(PASSWORD)}

    def keyed(self, secret: str) -> None:
        keyed = mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": secret})
        keyed.start()
        self.addCleanup(keyed.stop)

    def changed(self, **to) -> dict:
        return {lockedkey.ENTRY: {**self.entry[lockedkey.ENTRY], **to}}

    def refused(self, data: dict, password: str) -> str:
        with self.assertRaises(lockedkey.LockedError) as refused:
            lockedkey.unlock(data, password)
        for private in (password, key_of(KEY).decode()):
            if private.strip():
                self.assertNotIn(private, f"{refused.exception!r} {refused.exception.__cause__!r}")
        return str(refused.exception)

    def test_the_entry_says_how_it_was_locked_and_holds_neither_the_password_nor_the_key(self):
        entry = self.entry[lockedkey.ENTRY]
        self.assertEqual({name: entry[name] for name in ("version", "kdf", "n", "r", "p")}, {"version": 1, "kdf": "scrypt", "n": 65536, "r": 8, "p": 2})
        self.assertEqual(set(entry), {"version", "kdf", "n", "r", "p", "salt", "wrapped", "check"})
        text = json.dumps(entry, ensure_ascii=False)
        for private in (PASSWORD, KEY, key_of(KEY).decode(), base64.b64encode(PASSWORD.encode()).decode()):
            self.assertNotIn(private, text)
        again = lockedkey.lock(PASSWORD)
        for name in ("salt", "wrapped", "check"):
            self.assertNotEqual(entry[name], again[name])
        box = secretbox.Fernet(base64.urlsafe_b64encode(hashlib.scrypt(PASSWORD.encode(), salt=base64.b64decode(entry["salt"]), n=65536, r=8, p=2, maxmem=2 ** 27, dklen=32)))
        self.assertEqual(box.decrypt(entry["wrapped"].encode()), key_of(KEY))

    def test_a_key_that_already_opens_it_needs_no_password_and_another_does(self):
        self.assertFalse(lockedkey.needs_password({}))
        self.assertFalse(lockedkey.needs_password(self.entry))
        self.assertIsNone(lockedkey.unlock(self.entry, "anything at all"))
        self.keyed(ANOTHER_KEY)
        self.assertTrue(lockedkey.needs_password(self.entry))
        self.assertIsNone(lockedkey.unlock({}, PASSWORD))
        self.assertNotIn(key_of(KEY).decode(), repr(lockedkey.unlock(self.entry, PASSWORD)))

    def test_awkward_passwords_open_what_they_locked_and_nothing_near_them_does(self):
        composed, apart = unicodedata.normalize("NFC", "Zoë’s Ångström"), unicodedata.normalize("NFD", "Zoë’s Ångström")
        self.assertNotEqual(composed, apart)
        same = [("  spaces at both ends  ",) * 2, ("👩‍👩‍👧‍👦🇳🇱👍🏽🐶",) * 2, (composed, apart), (apart, composed), ("line\nbreak\r\0tab\t",) * 2, ("%2F%00+&=\"'\\",) * 2, ("x" * 200,) * 2]
        near = [("  spaces at both ends  ", "spaces at both ends"), ("Password one", "password one"), ("x" * 200, "x" * 199), ("with a space", "with\u00a0a space")]
        locked = {}
        for password, _ in same + near:
            self.keyed(KEY)
            locked[password] = {lockedkey.ENTRY: lockedkey.lock(password)}
        self.keyed(ANOTHER_KEY)
        for password, given in same:
            with self.subTest(password=password, given=given):
                self.assertIsNotNone(lockedkey.unlock(locked[password], given))
        for password, given in near:
            with self.subTest(password=password, given=given):
                self.assertEqual(self.refused(locked[password], given), lockedkey.WRONG)

    def test_a_password_is_8_to_200_characters_however_they_are_made(self):
        for password, says in (("", lockedkey.SHORT), ("1234567", lockedkey.SHORT), ("e\u0301" * 7, lockedkey.SHORT), ("🐶" * 7, lockedkey.SHORT), ("x" * 201, lockedkey.LONG), ("eight or \ud800", lockedkey.UNUSABLE)):
            with self.subTest(password=password), self.assertRaises(ValueError) as refused:
                lockedkey.lock(password)
            self.assertEqual((str(refused.exception), refused.exception.__cause__), (says, None))
        for password in ("12345678", "🐶" * 8, "e\u0301" * 200):
            lockedkey.lock(password)

    def test_a_wrong_or_empty_password_opens_nothing(self):
        self.keyed(ANOTHER_KEY)
        for password in ("", " ", PASSWORD + " ", PASSWORD.upper(), "x" * 100_000, "\ud800"):
            with self.subTest(password=password[:20]):
                self.assertEqual(self.refused(self.entry, password), lockedkey.WRONG)

    def test_an_entry_somebody_changed_opens_nothing(self):
        entry = self.entry[lockedkey.ENTRY]
        wrapped, check = entry["wrapped"], entry["check"]
        flipped = wrapped[:60] + ("A" if wrapped[60] != "A" else "B") + wrapped[61:]
        other = secretbox.Fernet(secretbox.Fernet.generate_key()).encrypt(b"waypoint-locked-key").decode()
        self.keyed(ANOTHER_KEY)
        for data, says in ((self.changed(wrapped=flipped), lockedkey.WRONG), (self.changed(wrapped=""), lockedkey.WRONG), (self.changed(salt=base64.b64encode(b"another salt 16b").decode()), lockedkey.WRONG),
                           (self.changed(n=2 ** 15), lockedkey.WRONG), (self.changed(p=1), lockedkey.WRONG),
                           (self.changed(check=None), lockedkey.DAMAGED), (self.changed(check="enc:v1:" + other), lockedkey.DAMAGED), (self.changed(check=check[:-9]), lockedkey.DAMAGED),
                           (self.changed(check="enc:v1:\ud800"), lockedkey.DAMAGED), (self.changed(check="waypoint-locked-key"), lockedkey.DAMAGED),
                           (self.changed(version=2), lockedkey.NEWER), (self.changed(version=2, kdf="argon2id", n=None), lockedkey.NEWER)):
            with self.subTest(data=data):
                self.assertTrue(lockedkey.needs_password(data))
                self.assertEqual(self.refused(data, PASSWORD), says)

    def test_a_wrapped_text_that_is_no_key_is_damaged(self):
        with mock.patch.object(secretbox, "primary_key", return_value=b"not a key"):
            entry = {lockedkey.ENTRY: lockedkey.lock(PASSWORD)}
        self.keyed(ANOTHER_KEY)
        self.assertEqual(self.refused(entry, PASSWORD), lockedkey.DAMAGED)

    def test_parameters_out_of_bounds_never_reach_scrypt(self):
        self.keyed(ANOTHER_KEY)
        extreme = [{"n": n} for n in (0, 1, -2 ** 16, 2 ** 13, 2 ** 18, 2 ** 30, 2 ** 70, 65537, 65536.0, "65536", True, None, [65536])]
        extreme += [{"r": r} for r in (0, 1, 7, 9, 2 ** 20, -8, "8", None)]
        extreme += [{"p": p} for p in (0, -1, 5, 2 ** 20, 2.0, True, "2", None)]
        extreme += [{"salt": salt} for salt in ("", "AAAA", "A" * 200, "not base64 !!!!!!!!!!!!!!", "é" * 24, None, 7, "A" * 10_000_000)]
        extreme += [{"wrapped": wrapped} for wrapped in (None, 7, ["a"], "A" * 1001, "é" * 100)]
        extreme += [{"kdf": kdf} for kdf in ("md5", None, 1)] + [{"version": version} for version in (0, -1, None, "1", True, 1.0)]
        with mock.patch.object(hashlib, "scrypt", side_effect=AssertionError("scrypt was asked")) as asked:
            for how in extreme:
                with self.subTest(how=str(how)[:60]):
                    self.assertEqual(self.refused(self.changed(**how), PASSWORD), lockedkey.DAMAGED)
            for entry in ("text", 7, [], {}, True, ["version"]):
                with self.subTest(entry=entry):
                    self.assertTrue(lockedkey.needs_password({lockedkey.ENTRY: entry}))
                    self.assertEqual(self.refused({lockedkey.ENTRY: entry}, PASSWORD), lockedkey.DAMAGED)
        self.assertEqual(asked.call_count, 0)

    def test_the_most_a_file_can_ask_for_stays_within_its_memory(self):
        with mock.patch.multiple(lockedkey, N=2 ** 17, P=4):
            entry = {lockedkey.ENTRY: lockedkey.lock(PASSWORD)}
        self.keyed(ANOTHER_KEY)
        self.assertIsNotNone(lockedkey.unlock(entry, PASSWORD))
        self.assertLessEqual(lockedkey.MOST_MEMORY, 136 * 2 ** 20)


class LockedCase(RestoreCase):
    def locked(self, app, password: str = PASSWORD) -> bytes:
        name, raw = app.ask("make_backup", password)
        self.assertRegex(name, r"^waypoint-backup-\d{4}-\d\d-\d\d\.json\.gz$")
        return base64.b64decode(raw)

    def filled_phone(self):
        old = self.new_phone()
        person = self.ok(old, "POST", "/api/people", {"display_name": NAME})["id"]
        self.ok(old, "POST", "/api/loyalty", {"person_id": person, "kind": "airline", "program": "Other", "number": NUMBER})
        self.ok(old, "POST", "/api/trips", {"name": "Kept"})
        return old

    def number_on(self, app) -> str:
        [entry] = self.ok(app, "GET", "/api/loyalty")["loyalty"]
        return self.ok(app, "POST", f"/api/loyalty/{entry['id']}/reveal", {})["number"]


class PhoneToPhoneTests(LockedCase):
    def test_the_numbers_come_back_on_another_phone_with_the_password_and_are_locked_with_its_own_key(self):
        raw = self.locked(self.filled_phone())
        new = self.new_phone(key=ANOTHER_KEY)
        status, inspected = self.send(new, "/api/backup/inspect", raw)
        self.assertEqual((status, inspected["needs_password"]), (200, True))
        done = self.restored(new, said(PASSWORD) + raw)
        self.assertEqual((done["unreadable_secrets"], self.number_on(new), self.trip_names(new)), ([], NUMBER, ["Kept"]))
        self.assertEqual(in_the_clear(self.backup_of(new), ANOTHER_KEY), in_the_clear(raw, KEY))
        self.shut(new)
        again = self.opened(new.folder, key=ANOTHER_KEY)
        self.assertEqual(self.number_on(again), NUMBER)
        third = self.new_phone(key=SERVER_KEY)
        self.restored(third, said("another password") + self.locked(again, "another password"))
        self.assertEqual(self.number_on(third), NUMBER)

    def test_the_phone_that_made_it_and_a_file_without_a_password_ask_for_none(self):
        old = self.filled_phone()
        raw = self.locked(old)
        for file in (raw, self.backup_of(old)):
            _, inspected = self.send(old, "/api/backup/inspect", file)
            self.assertEqual(set(inspected), {"created", "source", "counts", "current", "database"})
            self.restored(old, file)
            self.assertEqual(self.number_on(old), NUMBER)
        self.restored(old, said("not the password") + raw)
        self.assertEqual(self.number_on(old), NUMBER)
        _, inspected = self.send(self.new_phone(key=ANOTHER_KEY), "/api/backup/inspect", self.backup_of(old))
        self.assertNotIn("needs_password", inspected)

    def test_a_password_that_does_not_open_it_says_so_and_changes_nothing(self):
        old = self.filled_phone()
        raw = self.locked(old)
        entry = unpacked(raw)[lockedkey.ENTRY]
        new = self.new_phone(key=ANOTHER_KEY)
        self.ok(new, "POST", "/api/trips", {"name": AWKWARD})
        before = everything(new.folder)
        for start, file, says in ((said("not the password"), raw, lockedkey.WRONG), (said(""), raw, lockedkey.WRONG), (b"waypoint-password %ff%fe\n", raw, lockedkey.WRONG),
                                  (said(PASSWORD), packed({**unpacked(raw), lockedkey.ENTRY: {**entry, "n": 2 ** 40}}), lockedkey.DAMAGED),
                                  (said(PASSWORD), packed({**unpacked(raw), lockedkey.ENTRY: {**entry, "version": 9}}), lockedkey.NEWER)):
            with self.subTest(start=start, says=says):
                self.assertEqual(self.send(new, "/api/restore", start + file), (400, {"error": says, **ONLY_ABOUT_THE_PASSWORD}))
                self.assertEqual((everything(new.folder) == before, copies(new.folder)), (True, []))
        for start in (b"waypoint-password without an end", b"waypoint-password " + b"x" * 9000 + b"\n", said(PASSWORD)):
            self.assertEqual(self.send(new, "/api/restore", start), (400, {"error": backups.NO_FILE}))
        self.assertEqual(self.send(new, "/api/restore", said(PASSWORD) + b"hello"), (400, {"error": "That file isn't a Waypoint backup."}))
        self.assertEqual(self.trip_names(new), [AWKWARD])

    def test_without_the_password_the_trips_come_back_and_the_numbers_are_named(self):
        old = self.filled_phone()
        raw = self.locked(old)
        new = self.new_phone(key=ANOTHER_KEY)
        done = self.restored(new, raw)
        self.assertEqual((done["unreadable_secrets"], self.trip_names(new)), ([backup.LOYALTY], ["Kept"]))
        self.assertEqual(rows(new.folder, "SELECT number FROM loyalty_ids"), rows(old.folder, "SELECT number FROM loyalty_ids"))
        self.restored(new, said(PASSWORD) + raw)
        self.assertEqual(self.number_on(new), NUMBER)

    def test_a_failure_at_any_point_with_a_password_leaves_everything_as_it_was(self):
        old = self.filled_phone()
        raw = self.locked(old)
        new = self.new_phone(key=ANOTHER_KEY)
        self.ok(new, "POST", "/api/trips", {"name": AWKWARD})
        before = everything(new.folder)
        for place, nth, how in (("waypoint.storage.lockedkey:unlock", 1, "raise"), ("waypoint.storage.secretbox:seal", 1, "raise"), ("waypoint.storage.backup:_reseal", 1, "raise"),
                                ("waypoint.storage.db:Connection.execute", 60, "raise"), ("waypoint.storage.backup:unreadable_secrets", 1, "raise"), ("waypoint.storage.db:Connection.commit", 1, "raise"),
                                ("waypoint.storage.backup:_reseal", 1, "die"), ("waypoint.storage.backup:restore", 1, "after")):
            with self.subTest(place=place, how=how):
                new.ask("break_once", place, nth, how)
                if how == "raise":
                    self.assertEqual(self.send(new, "/api/restore", said(PASSWORD) + raw)[0], 500)
                    self.assertEqual(copies(new.folder), [])
                else:
                    with self.assertRaisesRegex(AssertionError, "the phone's process ended"):
                        self.send(new, "/api/restore", said(PASSWORD) + raw)
                    new.close()
                    new = self.opened(new.folder, key=ANOTHER_KEY)
                self.assertEqual({**everything(new.folder), "sqlite_sequence": before["sqlite_sequence"]}, before)
        self.restored(new, said(PASSWORD) + raw)
        self.assertEqual(self.number_on(new), NUMBER)

    def test_neither_the_password_nor_a_key_is_said_or_left_on_the_phone(self):
        old = self.filled_phone()
        raw = self.locked(old)
        with self.assertRaises(PhoneError) as refused:
            old.ask("make_backup", "canary7")
        new = self.new_phone(key=ANOTHER_KEY)
        self.send(new, "/api/restore", said(PASSWORD + "!") + raw)
        new.ask("break_once", "waypoint.storage.secretbox:seal", 1, "raise")
        self.send(new, "/api/restore", said(PASSWORD) + raw)
        self.restored(new, said(PASSWORD) + raw)
        self.assertEqual((old.ask("sockets"), new.ask("sockets"), new.ask("threads")), ([], [], ["MainThread"]))
        quoted = urllib.parse.quote(PASSWORD, safe="")
        private = (PASSWORD, quoted, quoted[:20], "canary7", KEY, key_of(KEY).decode(), ANOTHER_KEY, key_of(ANOTHER_KEY).decode(), NUMBER, NAME)
        text = f"{refused.exception} {self.shut(old)} {self.shut(new)}"
        for each in private:
            self.assertNotIn(each, text)
        for each in private[:-1]:
            self.assertNotIn(each.encode(), on_disk(new.folder))
            self.assertNotIn(each.encode(), on_disk(old.folder))
            self.assertNotIn(each.encode(), gzip.decompress(raw))
        for name in copies(new.folder):
            self.assertNotIn(lockedkey.ENTRY, unpacked(Path(new.folder, name).read_bytes()))


class ServerAndPhoneTests(LockedCase, DbCase):
    def setUp(self):
        self.keyed(KEY)
        DbCase.setUp(self)

    def keyed(self, secret: str) -> None:
        keyed = mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": secret})
        keyed.start()
        self.addCleanup(keyed.stop)

    def phone_with_everything(self):
        fill(self.c)
        for setting in sorted(sk.SECRETS):
            db.set_setting(self.c, setting, f"made-up {setting}")
        person = self.c.execute(select(Person.id).limit(1)).scalar()
        self.c.execute(insert(LoyaltyId).values(person_id=person, kind="airline", program="Other", number=secretbox.encrypt(NUMBER)))
        message = self.c.execute(select(StoredMessage.id).limit(1)).scalar()
        self.c.execute(StoredMessage.__table__.update().where(StoredMessage.id == message).values(content=secretbox.encrypt(json.dumps({"text": KEPT})), subject=secretbox.encrypt(KEPT)))
        segment = self.c.execute(select(Segment.id).where(Segment.id.not_in(select(SegmentCode.segment_id))).limit(1)).scalar()
        mailbox = self.c.execute(select(Mailbox.id).limit(1)).scalar()
        self.c.execute(insert(SegmentCode).values(segment_id=segment, mailbox_id=mailbox, content=secretbox.encrypt(GATE), day="2027-01-02", created=1.0))
        self.c.commit()
        app = self.new_phone()
        self.assertEqual(self.restored(app, backup.dump(self.c))["unreadable_secrets"], [])
        return app

    def test_every_sealed_value_comes_back_on_a_phone_and_on_a_server_with_keys_of_their_own(self):
        raw = self.locked(self.phone_with_everything())
        every = {f"{name}.{column}" for name, columns in secretbox.SECRET_COLUMNS.items() if name not in backup.SKIP for column in columns} | {"settings.value"}
        self.assertEqual(sealed_places(raw), every)
        new = self.new_phone(key=ANOTHER_KEY)
        self.assertEqual(self.restored(new, said(PASSWORD) + raw)["unreadable_secrets"], [])
        self.assertEqual(in_the_clear(self.backup_of(new), ANOTHER_KEY), in_the_clear(raw, KEY))
        self.keyed(SERVER_KEY)
        done = backups.api_restore(db.session, {}, said(PASSWORD) + raw)
        self.assertEqual((done["ok"], done["unreadable_secrets"]), (True, []))
        self.c.rollback()
        after = in_the_clear(backup.dump(self.c), SERVER_KEY)
        self.assertEqual(after, in_the_clear(raw, KEY))
        self.assertIn(NUMBER, [entry["number"] for entry in after["loyalty_ids"]])

    def test_an_older_file_with_a_password_is_brought_up_to_date_with_its_numbers(self):
        data = unpacked(self.locked(self.filled_phone()))
        data["revision"] = "0055"
        new = self.new_phone(key=ANOTHER_KEY)
        self.assertEqual(self.restored(new, said(PASSWORD) + packed(data))["unreadable_secrets"], [])
        self.assertEqual(self.number_on(new), NUMBER)

    def test_a_servers_backup_is_as_it_was_and_so_is_every_reply_about_it(self):
        fill(self.c)
        self.c.commit()
        data = unpacked(backup.dump(self.c))
        self.assertEqual(list(data), ["format", "version", "revision", "created", "source", "tables"])
        raw = packed(data)
        with mock.patch.object(hashlib, "scrypt", wraps=hashlib.scrypt) as derived:
            inspected = backups.api_backup_inspect(db.session, {}, raw)
            self.assertEqual(list(inspected), ["created", "source", "counts", "current", "database"])
            restored = backups.api_restore(db.session, {}, raw)
        self.assertEqual(list(restored), ["ok", "created", "source", "counts", "safety_copy", "unreadable_secrets"])
        self.assertNotIn(65536, [asked.kwargs["n"] for asked in derived.call_args_list])


class OverHttpTests(LockedCase):
    def setUp(self):
        self.path = own_database(self, WAYPOINT_SECRET_KEY=SERVER_KEY)
        self.base = serve(self)

    def post(self, path: str, body: bytes) -> tuple[int, dict]:
        status, _, raw = fetch(self.base, "POST", path, body, {"X-Waypoint": "1"})
        return status, json.loads(raw)

    def test_a_server_takes_a_phones_file_with_its_password_and_says_it_nowhere(self):
        raw = self.locked(self.filled_phone())
        with no_leaks(self, PASSWORD, urllib.parse.quote(PASSWORD, safe=""), KEY, key_of(KEY).decode(), SERVER_KEY, key_of(SERVER_KEY).decode(), NUMBER, database=self.path):
            status, inspected = self.post("/api/backup/inspect", raw)
            self.assertEqual((status, inspected["needs_password"]), (200, True))
            self.assertEqual(self.post("/api/restore", said(PASSWORD + "?") + raw), (400, {"error": lockedkey.WRONG, **ONLY_ABOUT_THE_PASSWORD}))
            with mock.patch.object(backup, "unreadable_secrets", side_effect=RuntimeError("a made-up problem")):
                self.assertEqual(self.post("/api/restore", said(PASSWORD) + raw)[0], 500)
            with db.session() as conn:
                self.assertEqual(backup.counts(conn)["total"], 0)
            status, done = self.post("/api/restore", raw)
            self.assertEqual((status, done["unreadable_secrets"]), (200, [backup.LOYALTY]))
            status, done = self.post("/api/restore", said(PASSWORD) + raw)
            self.assertEqual((status, done["unreadable_secrets"]), (200, []))
        with db.session() as conn:
            self.assertEqual(secretbox.decrypt(conn.execute(select(LoyaltyId.number)).scalar()), NUMBER)
        self.assertIsNone(re.search(rb"locked_key", gzip.decompress(Path(done["safety_copy"]).read_bytes())))
