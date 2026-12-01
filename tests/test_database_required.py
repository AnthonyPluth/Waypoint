import os
import tempfile
import unittest
from unittest import mock

from waypoint.server import serve
from waypoint.storage import db


class DatabaseRequiredTests(unittest.TestCase):

    def setUp(self):
        self.data = tempfile.TemporaryDirectory()
        self.addCleanup(self.data.cleanup)
        self.env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
        self.env["WAYPOINT_DATA"] = self.data.name

    def refused(self, **extra):
        with mock.patch.dict(os.environ, {**self.env, **extra}, clear=True), self.assertRaises(SystemExit) as caught:
            serve()
        return str(caught.exception)

    def test_without_database_url_the_server_says_postgres_is_required(self):
        message = self.refused()
        self.assertIn("DATABASE_URL isn't set", message)
        self.assertIn("Postgres", message)
        self.assertIn("no longer supports SQLite", message)
        self.assertIn(db.DOCS, message)

    def test_an_old_sqlite_file_is_named_and_left_alone(self):
        old = os.path.join(self.data.name, db.LEGACY_FILE)
        with open(old, "wb") as f:
            f.write(b"SQLite format 3\x00")
        message = self.refused()
        self.assertIn(old, message)
        self.assertIn("won't touch it", message)
        with open(old, "rb") as f:
            self.assertEqual(f.read(), b"SQLite format 3\x00")
        self.assertEqual(os.listdir(self.data.name), [db.LEGACY_FILE])

    def test_a_sqlite_address_is_refused(self):
        message = self.refused(DATABASE_URL="sqlite:///waypoint.db")
        self.assertIn("isn't a Postgres address", message)

    def test_postgres_addresses_pass(self):
        for url in ("postgresql://u:p@h:5432/d", "postgres://u:p@h/d", "postgresql+psycopg://u:p@h/d"):
            with self.subTest(url=url), mock.patch.dict(os.environ, {**self.env, "DATABASE_URL": url}, clear=True):
                self.assertEqual(db.check_config(), [])

    def test_the_backup_commands_refuse_too(self):
        with mock.patch.dict(os.environ, self.env, clear=True), self.assertRaises(SystemExit):
            db.engine()

    def test_the_database_is_described_without_its_password(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://waypoint:secret@db:5432/trips"}):
            self.assertEqual(db.describe(), "Postgres db:5432/trips")
