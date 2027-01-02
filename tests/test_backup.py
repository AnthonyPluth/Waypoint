import gzip
import json
import os
import urllib.parse
import uuid
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from unittest import mock

import psycopg
import psycopg.errors
from psycopg import sql
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import OperationalError

from waypoint.storage import backup, db, lockedkey, secretbox
from waypoint import server
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import (AuthSession, LoyaltyId, Mailbox, Person, Photo, PhotoExclusion, PhotoGrant, PhotoSharingPrefs, PhotoSource, PhotoTripSync, ReviewItem,
                                     Segment, SegmentExclusion, SegmentTraveler, Setting, Trip, TripExclusion, TripPerson, User)
from waypoint.domain import visibility
from waypoint.domain.visibility import Viewer
from tests.shared import add_database, fetch, own_database, serve

db_session = db.session


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.a = own_database(self)
        self.dir = os.path.dirname(self.a)
        self.b = add_database(self, os.path.join(self.dir, "b.db"))

    def fill(self, path):
        c = db.connect(path)
        c.execute(insert(User), [{"sub": f"s{i}", "email": f"person{i}@example.com", "name": f"Person {i}",
                                  "first_name": f"P{i}", "last_seen": 1000.0 + i} for i in range(5)])
        db.set_setting(c, sk.VAPID_PRIVATE_KEY, "a-made-up-signing-key")
        db.set_setting(c, sk.LAST_BACKUP, "2026-09-01T07:00:00")
        c.execute(insert(AuthSession).values(token_hash="h", sub="s0", created=0, expires=9e9))
        c.commit()
        return c

    def test_round_trip(self):
        src = self.fill(self.a)
        raw = backup.dump(src)
        data = backup.load(raw)
        self.assertEqual(data["format"], "waypoint-backup")
        self.assertNotIn("auth_sessions", data["tables"])
        self.assertNotIn("auth_pending", data["tables"])
        stored = dict(data["tables"]["settings"]["rows"])
        self.assertTrue(stored[sk.VAPID_PRIVATE_KEY].startswith("enc:v1:"))
        dst = db.connect(self.b)
        dst.execute(insert(User).values(sub="old", email="old@example.com"))
        counts = backup.restore(dst, data)
        dst.commit()
        self.assertEqual(counts["users"], 5)
        self.assertEqual(sorted(r[0] for r in dst.execute(select(User.sub))), [f"s{i}" for i in range(5)])
        self.assertEqual(db.get_setting(dst, sk.VAPID_PRIVATE_KEY), "a-made-up-signing-key")
        self.assertEqual(dst.execute(select(func.count()).select_from(AuthSession)).scalar(), 0)
        src.close(); dst.close()

    def awkward(self, c):
        c.execute(insert(User).values(sub="a:1|’", email="o'brien+tag@example.com", name="Ünïcödé 🐶 %s :name \\ back\nslash",
                                      first_name="", last_seen=-0.0))
        c.execute(insert(User).values(sub="z", email=None, name="Line one\nline two\ttab " + "x" * 5000, last_seen=1e-9))
        c.execute(insert(Person).values(display_name="Zoë O’Brien-Ünï 🐶", first_name="", legal_name="  Zoë  \"Z\" O'Brien\n",
                                        aliases='["O\'BRIEN/ZOE MS", "OBRIEN/ZOE🐶 MS", ""]', user_sub="a:1|’"))
        c.execute(insert(Person).values(display_name="Grandpa Ño %s \\ 50%", first_name=None, legal_name=None, aliases=None))
        c.execute(insert(Setting).values(key="%_LIKE_%", value='{"json": "inside", "n": 0.1}'))
        c.execute(insert(Setting).values(key="empty", value=""))
        db.set_setting(c, sk.VAPID_PRIVATE_KEY, "secret ’ 🐶")

    def rows_of(self, c):
        return {t: sorted(map(tuple, p["rows"]), key=repr) for t, p in backup.export(c)["tables"].items()}

    def test_a_restore_ends_every_connected_assistant(self):
        from waypoint.storage.models import OAuthClient, OAuthGrant, OAuthToken
        src = self.fill(self.a)
        data = backup.load(backup.dump(src))
        self.assertEqual([t for t in data["tables"] if t.startswith("oauth_")], [])
        dst = db.connect(self.b)
        dst.execute(insert(OAuthClient).values(id="wpc_x", redirect_uris="[]", auth_method="none", created=1.0))
        dst.execute(insert(OAuthGrant).values(id=1, client_id="wpc_x", sub="old", scope="read write", resource="http://h/mcp", created=1.0))
        dst.execute(insert(OAuthToken).values(token_hash="t", kind="access", grant_id=1, created=1.0, expires=9e12))
        dst.commit()
        backup.restore(dst, data)
        dst.commit()
        for model in (OAuthClient, OAuthGrant, OAuthToken):
            self.assertEqual(dst.execute(select(func.count()).select_from(model)).scalar(), 0, model.__name__)
        src.close(); dst.close()

    def test_round_trip_keeps_awkward_values(self):
        src = db.connect(self.a)
        self.awkward(src)
        src.commit()
        data = backup.load(backup.dump(src))
        self.assertEqual(data["revision"], backup.head())
        dst = db.connect(self.b)
        backup.restore(dst, data)
        dst.commit()
        exported = self.rows_of(dst)
        want = self.rows_of(src)
        for rows in (exported, want):
            rows["settings"] = [(k, secretbox_plain(v) if k == sk.VAPID_PRIVATE_KEY else v) for k, v in rows["settings"]]
        self.assertEqual(exported, want)
        self.assertEqual(db.get_setting(dst, sk.VAPID_PRIVATE_KEY), "secret ’ 🐶")
        src.close(); dst.close()

    def trip_with_people(self, c):
        c.execute(insert(Person).values(id=11, display_name="Pat Example"))
        c.execute(insert(Person).values(id=12, display_name="Quinn Example"))
        c.execute(insert(Trip).values(id=5, name="Trip", auto=False))
        c.execute(insert(Segment).values(id=9, trip_id=5, kind="hotel", status="confirmed", start_local="2026-11-01T15:00", start_zone="Europe/London",
                                         end_local="2026-11-02T10:00", end_zone="Europe/London", source="manual"))
        c.execute(insert(SegmentTraveler).values(segment_id=9, person_id=11))

    def test_a_trips_people_come_back_with_it(self):
        src = db.connect(self.a)
        self.trip_with_people(src)
        src.execute(insert(TripPerson), [{"trip_id": 5, "person_id": 11}, {"trip_id": 5, "person_id": 12}])
        src.execute(update(Segment).where(Segment.id == 9).values(travelers_from_trip=False))
        src.commit()
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(backup.dump(src)))
        dst.commit()
        self.assertEqual(sorted((t.trip_id, t.person_id) for t in dst.orm.scalars(select(TripPerson))), [(5, 11), (5, 12)])
        src.close(); dst.close()

    def test_who_was_taken_off_a_trip_or_its_bookings_comes_back_with_it_and_still_sees_nothing(self):
        src = db.connect(self.a)
        self.trip_with_people(src)
        src.execute(insert(TripPerson), [{"trip_id": 5, "person_id": 11}])
        src.execute(update(Segment).where(Segment.id == 9).values(travelers_from_trip=False, booked_by=12))
        src.execute(insert(Trip).values(id=6, name="Other", auto=False))
        src.execute(insert(Segment).values(id=10, trip_id=6, kind="hotel", status="confirmed", start_local="2026-12-01T15:00", start_zone="Europe/London",
                                           end_local="2026-12-02T10:00", end_zone="Europe/London", source="manual", booked_by=12))
        src.execute(insert(TripExclusion).values(trip_id=5, person_id=12))
        src.execute(insert(SegmentExclusion).values(segment_id=10, person_id=12))
        src.commit()
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(backup.dump(src)))
        dst.commit()
        self.assertEqual([(r.trip_id, r.person_id) for r in dst.orm.scalars(select(TripExclusion))], [(5, 12)])
        self.assertEqual([(r.segment_id, r.person_id) for r in dst.orm.scalars(select(SegmentExclusion))], [(10, 12)])
        self.assertIsNone(visibility.visible_trip(dst, Viewer(12), 5))
        self.assertIsNone(visibility.visible_trip(dst, Viewer(12), 6))
        self.assertEqual(visibility.visible_segments(dst, Viewer(12)), [])
        self.assertIsNotNone(visibility.visible_trip(dst, Viewer(11), 5))
        src.close(); dst.close()

    def test_a_trips_costs_come_back_with_it(self):
        src = db.connect(self.a)
        self.trip_with_people(src)
        src.execute(update(Segment).where(Segment.id == 9).values(price_minor=124000, price_currency="EUR", price_source="manual"))
        src.commit()
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(backup.dump(src)))
        dst.commit()
        self.assertEqual([tuple(r) for r in dst.execute(select(Segment.price_minor, Segment.price_currency, Segment.price_source))],
                         [(124000, "EUR", "manual")])
        src.close(); dst.close()

    def test_when_a_trip_was_marked_done_comes_back_with_it(self):
        src = db.connect(self.a)
        self.trip_with_people(src)
        src.execute(update(Trip).where(Trip.id == 5).values(done_at=1700000000.25))
        src.commit()
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(backup.dump(src)))
        dst.commit()
        self.assertEqual([t.done_at for t in dst.orm.scalars(select(Trip))], [1700000000.25])
        src.close(); dst.close()

    def test_the_automatic_ai_state_comes_back_with_it(self):
        src = db.connect(self.a)
        src.execute(insert(Mailbox).values(id=3, owner_sub="u", address="a@x.example", token="t", status="connected"))
        src.execute(insert(ReviewItem).values(id=4, mailbox_id=3, message_id="m", sender_domain="x.example", reason="no_markup", created=1.0,
                                              auto_state="waiting", auto_tries=2))
        src.commit()
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(backup.dump(src)))
        dst.commit()
        self.assertEqual([tuple(r) for r in dst.execute(select(ReviewItem.auto_state, ReviewItem.auto_tries))], [("waiting", 2)])
        src.close(); dst.close()

    def test_people_come_back_exactly_with_their_links(self):
        src = db.connect(self.a)
        self.awkward(src)
        src.commit()
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(backup.dump(src)))
        dst.commit()
        want = sorted((p.display_name, p.first_name, p.legal_name, p.aliases, p.user_sub) for p in src.orm.scalars(select(Person)))
        got = sorted((p.display_name, p.first_name, p.legal_name, p.aliases, p.user_sub) for p in dst.orm.scalars(select(Person)))
        self.assertEqual(len(want), 2)
        self.assertEqual(got, want)
        src.close(); dst.close()

    def loyalty_rows(self, c):
        return sorted((m.person_id, m.kind, m.program, secretbox.decrypt(m.number), m.expiry, m.notes)
                      for m in c.orm.scalars(select(LoyaltyId)))

    def test_loyalty_numbers_come_back_exact_and_stay_encrypted_in_the_file(self):
        src = db.connect(self.a)
        pid = 40
        src.execute(insert(Person).values(id=pid, display_name="Zoë"))
        for number in ("DEMO ’1234 🐶 %s", "0000012345", "x" * 64):
            src.execute(insert(LoyaltyId).values(person_id=pid, kind="airline", program="Other", number=secretbox.encrypt(number),
                                                 expiry=None, notes="n\nl \\ '"))
        src.commit()
        raw = backup.dump(src)
        self.assertNotIn(b"0000012345", raw)
        data = backup.load(raw)
        stored = data["tables"]["loyalty_ids"]
        i = stored["columns"].index("number")
        self.assertTrue(all(r[i].startswith("enc:v1:") for r in stored["rows"]))
        dst = db.connect(self.b)
        backup.restore(dst, data)
        dst.commit()
        self.assertEqual(self.loyalty_rows(dst), self.loyalty_rows(src))
        self.assertEqual(len(self.loyalty_rows(dst)), 3)
        self.assertEqual(backup.unreadable_secrets(dst), [])
        src.close(); dst.close()

    def test_photo_sources_photos_and_syncs_come_back_exact_with_the_key_still_encrypted(self):
        src = db.connect(self.a)
        src.execute(insert(Person).values(id=41, display_name="Zoë"))
        src.execute(insert(Trip).values(id=7, name="Trip ’ 🐶", auto=True))
        key = secretbox.encrypt("made-up-immich-key ’ 🐶 %s")
        src.execute(insert(PhotoSource).values(id=3, person_id=41, owner_sub="a:1|’", url="https://photos.example.com:2283", immich_user_id="u-1",
                                               api_key=key, label="Zoë’s\nlibrary", status="refused", last_sync=-0.0, last_error=None, created=1e-9))
        src.execute(insert(Photo).values(id=9, source_id=3, asset_id="asset-%_1", asset_updated="2026-01-02T03:04:05.678Z", kind="video",
                                         taken_utc="2026-01-02T03:04:05.000Z", taken_local="2026-01-01T22:04", taken_offset=-300,
                                         latitude=-12.3456789, longitude=0.0, location_source="inferred", state="Ñ", country="",
                                         trip_id=7, match="far", distance_km=412.5, decided_by="owner", seen=1700000000.5))
        src.execute(insert(PhotoTripSync).values(source_id=3, trip_id=7, window_start="2026-01-01T00:00:00Z", window_end="2026-01-09T00:00:00Z",
                                                 cursor="2026-01-05T00:00:00Z", resume_after="2026-01-04T00:00:00.000Z", inputs="abc", fetch_started=None, synced=2.5))
        src.execute(insert(PhotoGrant).values(person_id=41, trip_id=7, scope="trip", revoked=1700000001.25, changed=1700000001.25, granted_by="a:1|’"))
        src.execute(insert(PhotoExclusion).values(person_id=41, asset_id="asset-%_1", trip_id=7, created=-1e-9))
        src.execute(insert(PhotoSharingPrefs).values(person_id=41, default_scope="trip", share_all=True, set_by="a:1|’", share_all_since=1700000002.5, steward_sub="b:2|’"))
        src.commit()
        raw = backup.dump(src)
        self.assertNotIn(b"made-up-immich-key", raw)
        data = backup.load(raw)
        stored = data["tables"]["photo_sources"]
        self.assertTrue(stored["rows"][0][stored["columns"].index("api_key")].startswith("enc:v1:"))
        dst = db.connect(self.b)
        backup.restore(dst, data)
        dst.commit()
        for model in (PhotoSource, Photo, PhotoTripSync, PhotoGrant, PhotoExclusion, PhotoSharingPrefs):
            self.assertEqual(sorted(map(tuple, dst.execute(select(model)))), sorted(map(tuple, src.execute(select(model)))), model.__name__)
        self.assertEqual(dst.execute(select(PhotoSource.api_key)).scalar(), key)
        self.assertEqual(dst.execute(select(PhotoGrant.revoked, PhotoGrant.granted_by)).fetchone(), (1700000001.25, "a:1|’"))
        self.assertEqual(dst.execute(select(PhotoSharingPrefs.share_all, PhotoSharingPrefs.set_by, PhotoSharingPrefs.share_all_since, PhotoSharingPrefs.steward_sub)).fetchone(),
                         (True, "a:1|’", 1700000002.5, "b:2|’"))
        src.close(); dst.close()

    def test_a_cruise_membership_comes_back_exact_and_encrypted(self):
        src = db.connect(self.a)
        src.execute(insert(Person).values(id=41, display_name="Zoë"))
        src.execute(insert(LoyaltyId).values(person_id=41, kind="cruise", program="Disney Castaway Club",
                                             number=secretbox.encrypt("CRUISE-BACKUP-0042"), expiry=None, notes=None))
        src.commit()
        raw = backup.dump(src)
        self.assertNotIn(b"CRUISE-BACKUP-0042", raw)
        dst = db.connect(self.b)
        backup.restore(dst, backup.load(raw))
        dst.commit()
        self.assertEqual(self.loyalty_rows(dst), [(41, "cruise", "Disney Castaway Club", "CRUISE-BACKUP-0042", None, None)])
        src.close(); dst.close()

    def test_restoring_under_another_key_names_the_loyalty_numbers(self):
        src = db.connect(self.a)
        pid = 40
        src.execute(insert(Person).values(id=pid, display_name="Zoë"))
        src.execute(insert(LoyaltyId).values(person_id=pid, kind="hotel", program="Other", number=secretbox.encrypt("DEMO123456")))
        src.commit()
        data = backup.load(backup.dump(src))
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": "another-key-" + "k" * 30}):
            dst = db.connect(self.b)
            backup.restore(dst, data)
            dst.commit()
            unreadable = backup.unreadable_secrets(dst)
        self.assertEqual(unreadable, [backup.LOYALTY])
        self.assertIn("loyalty numbers", backup.unreadable_summary(unreadable))
        src.close(); dst.close()

    def test_the_current_key_re_encrypts_numbers_saved_under_an_old_one(self):
        old = "old-key-" + "o" * 32
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": old}):
            c = db.connect(self.a)
            pid = 40
            c.execute(insert(Person).values(id=pid, display_name="Zoë"))
            c.execute(insert(LoyaltyId).values(person_id=pid, kind="car", program="Other", number=secretbox.encrypt("DEMO777")))
            c.commit()
            c.close()
        new = "new-key-" + "n" * 32
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": new, "WAYPOINT_SECRET_KEY_OLD": old}):
            c = db.connect(self.a)
            self.assertEqual(secretbox.encrypt_stored(c), 1)
            c.commit()
            c.close()
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": new}):
            c = db.connect(self.a)
            self.assertEqual(self.loyalty_rows(c)[0][3], "DEMO777")
            c.close()

    def test_a_backup_from_a_newer_version_is_refused(self):
        src = self.fill(self.a)
        data = backup.load(backup.dump(src))
        for change in ({"revision": "0999"}, {"version": backup.VERSION + 1}):
            with self.subTest(change=change):
                newer = {**data, **change}
                with self.assertRaisesRegex(ValueError, "newer version of Waypoint"):
                    backup.load(gzip.compress(json.dumps(newer).encode()))
        dst = db.connect(self.b)
        dst.execute(insert(User).values(sub="kept"))
        with self.assertRaisesRegex(ValueError, "newer version of Waypoint"):
            backup.restore(dst, {**data, "revision": "0999"})
        self.assertEqual([r[0] for r in dst.execute(select(User.sub))], ["kept"])
        for bad in (5, ["0001"], None):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "isn't a Waypoint backup"):
                backup.load(json.dumps({**data, "revision": bad}).encode())
        src.close(); dst.close()

    def test_a_backup_from_before_the_migrations_were_squashed_is_refused_with_its_own_message_and_changes_nothing(self):
        src = self.fill(self.a)
        data = backup.load(backup.dump(src))
        directory = os.path.join(self.dir, "copies")
        os.mkdir(directory)
        dst = db.connect(self.b)
        dst.execute(insert(User).values(sub="kept", email="kept@example.com"))
        dst.commit()
        before = self.rows_of(dst)
        for rev in ("0001", "0029", "0033"):
            old = {**data, "revision": rev}
            with self.subTest(revision=rev):
                with self.assertRaisesRegex(ValueError, "before Waypoint's database migrations were squashed into one") as raised:
                    backup.load(gzip.compress(json.dumps(old).encode()))
                self.assertIn("last release before the squash", str(raised.exception))
                self.assertNotIn("newer", str(raised.exception))
                with self.assertRaisesRegex(ValueError, "squashed"):
                    backup.restore(dst, old)
                with self.assertRaisesRegex(ValueError, "squashed"):
                    backup.restore_all(old, directory=directory)
                dst.rollback()
                self.assertEqual(self.rows_of(dst), before)
                self.assertEqual(os.listdir(directory), [])
        src.close(); dst.close()

    def test_a_backup_made_at_the_baseline_is_brought_up_to_a_later_migration_on_restore(self):
        from tests.test_migrations import with_next_migration
        src = self.fill(self.a)
        raw = backup.dump(src)
        previous = backup.head()
        probe = with_next_migration(self)
        data = backup.load(raw)
        self.assertEqual((data["revision"], backup.head()), (previous, probe))
        dst = db.connect(self.b)
        dst.execute(insert(User).values(sub="old", email="old@example.com"))
        backup.restore(dst, data)
        dst.commit()
        self.assertEqual(self.rows_of(dst)["users"], self.rows_of(src)["users"])
        self.assertEqual(dst.sa.exec_driver_sql("SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'waypoint_restore_%%'").scalar(), 0)
        src.close(); dst.close()

    def test_a_backup_from_before_ai_was_local_only_comes_back_without_the_hosted_settings_and_with_no_address_or_model_that_were_switched_off(self):
        src = self.fill(self.a)
        raw = backup.dump(src)
        src.close()
        for mode, address in (("off", None), ("openrouter", None), (None, None), ("local", "http://ollama.example:11434")):
            with self.subTest(mode=mode):
                data = backup.load(raw)
                data["revision"] = "0048"
                prefs = data["tables"]["reminder_prefs"]
                keep = [i for i, c in enumerate(prefs["columns"]) if c != "lounge"]
                prefs["columns"], prefs["rows"] = [prefs["columns"][i] for i in keep], [[r[i] for i in keep] for r in prefs["rows"]]
                cols = data["tables"]["settings"]["columns"]
                old = {"ai_ollama_url": "http://ollama.example:11434", "ai_ollama_model": "llama3", "ai_openrouter_model": "m/x",
                       "ai_openrouter_key": "enc:v1:x", "ai_auto": "2", **({"ai_mode": mode} if mode else {})}
                rows = [r for r in data["tables"]["settings"]["rows"] if not str(r[cols.index("key")]).startswith("ai_")]
                data["tables"]["settings"]["rows"] = rows + [[k if c == "key" else v if c == "value" else None for c in cols] for k, v in old.items()]
                dst = db.connect(self.b)
                backup.restore(dst, data)
                dst.commit()
                got = {k: v for k, v in dst.execute(select(Setting.key, Setting.value)).fetchall() if k.startswith("ai_")}
                self.assertEqual(got, {"ai_ollama_model": "llama3", "ai_ollama_url": address} if address else {})
                dst.close()

    def test_a_backup_without_a_revision_is_refused(self):
        src = self.fill(self.a)
        data = backup.load(backup.dump(src))
        del data["revision"]
        with self.assertRaisesRegex(ValueError, "isn't a Waypoint backup"):
            backup.load(json.dumps(data).encode())
        src.close()

    def test_rejects_other_files(self):
        for raw in (b"hello", gzip.compress(b'{"format": "something-else"}'),
                    json.dumps({"format": "waypoint-backup", "version": 99, "tables": {}}).encode(),
                    json.dumps({"format": "runway-backup", "version": 2, "revision": "0001", "tables": {}}).encode()):
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                backup.load(raw)

    def test_a_column_from_the_future_is_left_out(self):
        src = self.fill(self.a)
        data = backup.load(backup.dump(src))
        t = data["tables"]["users"]
        t["columns"].append("column_from_the_future"); [r.append(1) for r in t["rows"]]
        dst = db.connect(self.b)
        backup.restore(dst, data)
        self.assertEqual(dst.execute(select(func.count()).select_from(User)).scalar(), 5)
        src.close(); dst.close()

    def test_a_column_only_the_database_has_travels(self):
        src = self.fill(self.a)
        src.sa.exec_driver_sql("ALTER TABLE users ADD COLUMN legacy_note TEXT")
        src.sa.exec_driver_sql("UPDATE users SET legacy_note='kept' WHERE sub='s0'")
        data = backup.load(backup.dump(src))
        self.assertIn("legacy_note", data["tables"]["users"]["columns"])
        dst = db.connect(self.b)
        dst.sa.exec_driver_sql("ALTER TABLE users ADD COLUMN legacy_note TEXT")
        backup.restore(dst, data)
        self.assertEqual(dst.sa.exec_driver_sql("SELECT sub, legacy_note FROM users WHERE sub='s0'").fetchall(), [("s0", "kept")])
        src.close(); dst.close()

    def test_restore_all_holds_off_background_jobs(self):
        lock = threading.Lock()
        with mock.patch.object(db, "session", lambda p=None: db_session(p or self.b)):
            data = backup.load(backup.dump(self.fill(self.a)))
            with lock, self.assertRaises(backup.Busy):
                backup.restore_all(data, locks=(threading.Lock(), lock), directory=self.dir)
            with db.session() as c:
                self.assertEqual(c.execute(select(func.count()).select_from(User)).scalar(), 0)
            done = backup.restore_all(data, locks=(lock,), directory=self.dir)
            self.assertFalse(lock.locked())
            self.assertEqual((done["counts"]["users"], done["safety_copy"], done["unreadable_secrets"]),
                             (5, None, []))

    def test_every_secret_has_a_label(self):
        self.assertEqual(set(backup.SECRET_LABELS), set(sk.SECRETS) - {sk.RETIRED_MARKET_KEY})
        self.assertEqual(backup.unreadable_summary([sk.VAPID_PRIVATE_KEY]), backup.SECRET_LABELS[sk.VAPID_PRIVATE_KEY])
        self.assertEqual(backup.unreadable_summary([]), "")

    def test_preview_says_what_a_backup_holds(self):
        src = self.fill(self.a)
        data = backup.load(backup.dump(src))
        data["tables"]["table_from_the_future"] = {"columns": ["x"], "rows": [[1], [2]]}
        p = backup.preview(data)
        self.assertEqual((p["source"], p["version"]), ("postgres", backup.VERSION))
        self.assertEqual((p["revision"], p["created"]), (backup.head(), data["created"]))
        self.assertEqual({k: p["counts"][k] for k in backup.SUMMARY}, {"users": 5})
        self.assertEqual(p["counts"]["total"], sum(len(t["rows"]) for n, t in data["tables"].items() if n != "table_from_the_future"))
        self.assertEqual(backup.counts(src), p["counts"])
        self.assertEqual(backup.counts(db.connect(self.b))["users"], 0)
        src.close()

    def test_safety_copy_keeps_what_was_here(self):
        out = os.path.join(self.dir, "copies")
        os.mkdir(out)
        empty = db.connect(self.b)
        self.assertIsNone(backup.safety_copy(empty, out))
        self.assertEqual(os.listdir(out), [])
        src = self.fill(self.a)
        path = backup.safety_copy(src, out)
        assert path is not None
        self.assertEqual(os.path.dirname(path), out)
        self.assertRegex(os.path.basename(path), r"^waypoint-before-restore-\d{4}-\d\d-\d\d-\d{6}\.json\.gz$")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, "rb") as f:
            kept = backup.load(f.read())
        self.assertEqual(len(kept["tables"]["users"]["rows"]), 5)
        backup.restore(empty, kept)
        self.assertEqual(empty.execute(select(func.count()).select_from(User)).fetchone()[0], 5)
        src.close(); empty.close()


def secretbox_plain(value):
    from waypoint.storage import secretbox
    return secretbox.decrypt(value)


class BackupServerTests(unittest.TestCase):
    HEADERS = {"X-Waypoint": "1", "Content-Type": "application/octet-stream"}

    def setUp(self):
        self.data = os.path.dirname(own_database(self))
        self.base = serve(self, server.Server)

    def post(self, path, body):
        status, _, raw = fetch(self.base, "POST", path, body, self.HEADERS, timeout=10)
        return status, json.loads(raw)

    def get(self, path, method="GET"):
        status, _, raw = fetch(self.base, method, path, timeout=10)
        return status, raw

    def test_downloading_a_backup_records_when(self):
        self.assertIsNone(json.loads(self.get("/api/state")[1])["last_backup"])
        self.assertEqual(self.get("/api/backup", "HEAD")[0], 200)
        self.assertIsNone(json.loads(self.get("/api/state")[1])["last_backup"])
        before = datetime.now().replace(microsecond=0)
        code, raw = self.get("/api/backup")
        self.assertEqual(code, 200)
        self.assertIn("tables", backup.load(raw))
        stamp = None
        for _ in range(50):
            with db.session() as c:
                stamp = db.get_setting(c, sk.LAST_BACKUP)
            if stamp:
                break
            time.sleep(0.05)
        self.assertLessEqual(before, datetime.fromisoformat(stamp))
        got = json.loads(self.get("/api/state")[1])["last_backup"]
        self.assertTrue(got.startswith(stamp))
        self.assertEqual(datetime.fromisoformat(got).replace(tzinfo=None), datetime.fromisoformat(stamp))

    def test_inspect_then_restore_keeps_a_copy(self):
        with db.session() as c:
            c.execute(insert(User).values(sub="test:bk", email="bk@example.com"))
        with db.session() as c:
            raw, here = backup.dump(c), backup.counts(c)
        code, got = self.post("/api/backup/inspect", raw)
        self.assertEqual(code, 200)
        self.assertEqual(got["counts"], here)
        self.assertEqual(got["current"], here)
        self.assertEqual(got["database"], "postgres")
        self.assertEqual(self.post("/api/backup/inspect", b"hello"), (400, {"error": "That file isn't a Waypoint backup."}))
        self.assertEqual(self.post("/api/backup/inspect", b""), (400, {"error": "Choose a backup file (up to 200 MB)."}))
        self.assertFalse([f for f in os.listdir(self.data) if f.startswith("waypoint-before-restore-")])

        with db.session() as c:
            c.execute(update(User).where(User.sub == "test:bk").values(email="changed@example.com"))
        code, got = self.post("/api/restore", raw)
        self.assertEqual(code, 200)
        self.assertEqual((got["ok"], got["counts"]["users"], got["unreadable_secrets"]), (True, 1, []))
        path = got["safety_copy"]
        self.assertEqual(os.path.dirname(path), self.data)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, "rb") as f:
            self.assertEqual(backup.preview(backup.load(f.read()))["counts"], here)
        with db.session() as c:
            self.assertEqual(c.execute(select(User.email).where(User.sub == "test:bk")).scalar(), "bk@example.com")


    def test_a_restore_that_fails_says_why_and_changes_nothing(self):
        with db.session() as c:
            c.execute(insert(User).values(sub="test:kept", email="kept@example.com"))
            raw = backup.dump(c)
        self.assertEqual(self.post("/api/restore", b""), (400, {"error": "Choose a backup file (up to 200 MB)."}))
        self.assertEqual(self.post("/api/restore", b"hello"), (400, {"error": "That file isn't a Waypoint backup."}))
        busy = OperationalError("UPDATE settings SET value=?", {}, psycopg.errors.LockNotAvailable("could not obtain lock"))
        for raised, status, says in ((ValueError("That backup can't be read."), 400, "That backup can't be read."),
                                     (OSError(28, "No space left on device"), 500, "Couldn’t save a copy of what’s here first (No space left on device), so nothing was restored."),
                                     (busy, 503, "Waypoint is busy saving something else. Try the restore again in a few seconds.")):
            with self.subTest(raised=raised), mock.patch.object(backup, "restore_all", side_effect=raised):
                self.assertEqual(self.post("/api/restore", raw), (status, {"error": says}))
        with mock.patch.object(backup, "restore_all", side_effect=RuntimeError("a bug")):
            status, body = self.post("/api/restore", raw)
        self.assertEqual(status, 500)
        self.assertNotIn("a bug", body["error"])
        with db.session() as c:
            self.assertEqual(c.execute(select(User.email).where(User.sub == "test:kept")).scalar(), "kept@example.com")


class RestoreCommandTests(unittest.TestCase):

    def schema_url(self, name):
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        self.addCleanup(self.drop_schema, name)
        parts = urllib.parse.urlsplit(os.environ["DATABASE_URL"])
        query = urllib.parse.urlencode({"options": f"-csearch_path={name}"})
        return urllib.parse.urlunsplit(parts._replace(query=query))

    def drop_schema(self, name):
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
            c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))

    def run_py(self, data_dir, *args, stdin=None):
        env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
        env.update(WAYPOINT_DATA=data_dir, WAYPOINT_SECRET_KEY="k" * 40, DATABASE_URL=self.urls[data_dir])
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run([sys.executable, os.path.join(root, "run.py"), *args], env=env, input=stdin, capture_output=True,
                              text=True, timeout=120, cwd=root)

    def test_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            os.mkdir(src); os.mkdir(dst)
            tag = uuid.uuid4().hex[:8]
            self.urls = {src: self.schema_url(f"cli_{tag}_src"), dst: self.schema_url(f"cli_{tag}_dst")}
            made = self.run_py(src, "demo")
            self.assertEqual(made.returncode, 0, made.stderr)
            out = os.path.join(tmp, "b.json.gz")
            self.assertEqual(self.run_py(src, "backup", out).returncode, 0)
            with open(out, "rb") as f:
                data = backup.load(f.read())
            data["tables"]["users"]["rows"].append(["s-cli", "cli@example.com", "Cli Example", "Cli", 1.0])
            full = os.path.join(tmp, "full.json.gz")
            with open(full, "wb") as f:
                f.write(gzip.compress(json.dumps(data, default=str).encode()))

            r = self.run_py(dst, "restore", full, stdin="no\n")
            self.assertEqual(r.returncode, 1)
            self.assertIn("Nothing changed.", r.stderr)
            self.assertIn("Stop Waypoint first", r.stdout)

            r = self.run_py(dst, "restore", full, "--yes")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Restored", r.stdout)
            self.assertNotIn("A copy of what was here", r.stdout)

            r = self.run_py(dst, "restore", full, "--yes")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("A copy of what was here before is at " + dst, r.stdout)
            self.assertTrue([f for f in os.listdir(dst) if f.startswith("waypoint-before-restore-")])
            self.assertNotIn("can't be read", r.stdout)

            data["tables"]["settings"]["rows"].append([sk.VAPID_PRIVATE_KEY, "enc:v1:not-this-key-sekrit"])
            locked = os.path.join(tmp, "locked.json.gz")
            with open(locked, "wb") as f:
                f.write(gzip.compress(json.dumps(data, default=str).encode()))
            r = self.run_py(dst, "restore", locked, "--yes")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("These can't be read with this Waypoint's secret key: "
                          f"{backup.SECRET_LABELS[sk.VAPID_PRIVATE_KEY]}.", r.stdout)
            self.assertNotIn("sekrit", r.stdout + r.stderr)
            self.assertNotIn(sk.VAPID_PRIVATE_KEY, r.stdout)
            self.assertNotIn("password", r.stdout)

            with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": "p" * 40}):
                data[lockedkey.ENTRY] = lockedkey.lock("a made-up password")
            with open(locked, "wb") as f:
                f.write(gzip.compress(json.dumps(data, default=str).encode()))
            r = self.run_py(dst, "restore", locked, "--yes")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("locked with a password, which this command doesn't ask for", r.stdout)
            self.assertNotIn("WAYPOINT_SECRET_KEY_OLD", r.stdout)

            data["revision"] = "0999"
            with open(full, "wb") as f:
                f.write(gzip.compress(json.dumps(data, default=str).encode()))
            r = self.run_py(dst, "restore", full, "--yes")
            self.assertEqual(r.returncode, 1)
            self.assertIn("newer version of Waypoint", r.stderr)


if __name__ == "__main__":
    unittest.main()
