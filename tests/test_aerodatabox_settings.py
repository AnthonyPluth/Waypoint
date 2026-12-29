import json
import os
import unittest
from datetime import UTC, datetime
from unittest import mock

from sqlalchemy import select

from tests.privacy import no_leaks
from tests.shared import DbCase
from tests.test_trips import RouteCase
from waypoint import monitoring
from waypoint.domain import demo, flightstatus
from waypoint.server import mcp_access
from waypoint.storage import db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import Setting

KEY = "made-up-rapidapi-key-5e2b90d7"
MARKET = "made-up-market-key-3a8c14f6"
OTHER = "made-up-other-key-9f10c2b8"
ENV_NAMES = ("RAPIDAPI_KEY", "AERODATABOX_API_MARKET_KEY", "WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT")
SETTINGS = (sk.AERODATABOX_KEY, sk.AERODATABOX_ALERTS_KEY, sk.AERODATABOX_LIMIT, sk.FLIGHT_STATUS_CALLS, sk.FLIGHT_STATUS_MONTH,
            sk.FLIGHT_STATUS_PAUSED, sk.FLIGHT_STATUS_ENV_ADOPTED, sk.FLIGHT_ALERT_CREDITS)


class SettingsRoutes(RouteCase):

    def setUp(self):
        super().setUp()
        with db.session() as conn:
            for k in SETTINGS:
                db.set_setting(conn, k, None)

    def stored(self, key=sk.AERODATABOX_KEY):
        with db.session() as conn:
            return conn.execute(select(Setting.value).where(Setting.key == key)).scalar()

    def test_the_settings_say_whether_a_key_is_set_and_never_what_it_is(self):
        got = self.ok("ana", "GET", "/api/aerodatabox-settings")
        self.assertEqual((got["has_key"], got["has_alerts_key"], got["limit"], got["used"], got["paused"]), (False, False, 400, 0, None))
        self.assertRegex(got["month"], r"^\d{4}-\d\d$")
        with no_leaks(self, KEY, MARKET):
            saved = self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": f"  {KEY}  ", "alerts_key": MARKET})
            again = self.ok("ben", "GET", "/api/aerodatabox-settings")
        self.assertEqual((saved["has_key"], saved["has_alerts_key"], again["has_key"], again["has_alerts_key"]), (True, True, True, True))
        self.assertNotIn(KEY, json.dumps([saved, again]))
        self.assertNotIn(MARKET, json.dumps([saved, again]))
        self.assertEqual(set(saved), {"has_key", "key_from_environment", "has_alerts_key", "alerts_key_from_environment", "limit", "used", "month", "paused"})
        with db.session() as conn:
            self.assertEqual((db.get_setting(conn, sk.AERODATABOX_KEY), db.get_setting(conn, sk.AERODATABOX_ALERTS_KEY)), (KEY, MARKET))
        for key, plain in ((sk.AERODATABOX_KEY, KEY), (sk.AERODATABOX_ALERTS_KEY, MARKET)):
            self.assertTrue(self.stored(key))
            self.assertNotIn(plain, self.stored(key))

    def test_saving_a_limit_alone_keeps_the_keys_and_saving_a_key_alone_keeps_the_limit_and_the_other_key(self):
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": KEY, "alerts_key": MARKET})
        self.assertEqual(self.ok("ana", "POST", "/api/aerodatabox-settings", {"limit": 250})["limit"], 250)
        got = self.ok("ana", "GET", "/api/aerodatabox-settings")
        self.assertEqual((got["has_key"], got["has_alerts_key"]), (True, True))
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": OTHER})
        got = self.ok("ana", "GET", "/api/aerodatabox-settings")
        self.assertEqual((got["limit"], got["has_alerts_key"]), (250, True))
        with db.session() as conn:
            self.assertEqual(db.get_setting(conn, sk.AERODATABOX_ALERTS_KEY), MARKET)

    def test_an_empty_key_removes_it_and_the_source_is_off(self):
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": KEY, "alerts_key": MARKET})
        with db.session() as conn:
            self.assertEqual(flightstatus.configured_sources(conn), ["aerodatabox"])
        got = self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": ""})
        self.assertEqual((got["has_key"], got["has_alerts_key"]), (False, True))
        self.assertIsNone(self.stored())
        with db.session() as conn:
            self.assertEqual(flightstatus.configured_sources(conn), [])
        flights = self.ok("ana", "GET", "/api/flight-status")
        self.assertEqual((flights["enabled"], flights["sources"]), (False, []))
        self.assertEqual(self.ok("ana", "POST", "/api/aerodatabox-settings", {"alerts_key": ""})["has_alerts_key"], False)
        self.assertIsNone(self.stored(sk.AERODATABOX_ALERTS_KEY))

    def test_a_key_makes_flight_status_enabled_with_its_source_and_limit_listed(self):
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": KEY, "limit": 40})
        flights = self.ok("ben", "GET", "/api/flight-status")
        self.assertEqual((flights["enabled"], flights["used"], flights["limit"]), (True, 0, 40))
        self.assertEqual(flights["sources"], [{"name": "aerodatabox", "used": 0, "limit": 40, "paused": None}])

    def test_a_key_or_limit_that_isnt_one_is_a_400_that_never_repeats_the_key(self):
        bad = ["two words", "x" * 201, "short", "key;rm", "a\nb" + "c" * 10, 5, True, ["k"]]
        with no_leaks(self, *[b for b in bad if isinstance(b, str) and len(b) >= 8]):
            for field in ("key", "alerts_key"):
                for value in bad:
                    status, err = self.call("ana", "POST", "/api/aerodatabox-settings", {field: value})
                    self.assertEqual(status, 400, (field, value))
                    self.assertNotIn("two words", json.dumps(err))
        for limit in (0, -1, 100001, "lots", True, 2.5):
            self.assertEqual(self.call("ana", "POST", "/api/aerodatabox-settings", {"limit": limit})[0], 400, limit)
        got = self.ok("ana", "GET", "/api/aerodatabox-settings")
        self.assertEqual((got["has_key"], got["has_alerts_key"], got["limit"]), (False, False, 400))

    def test_saving_a_new_key_clears_a_refused_pause_and_keeps_a_rate_pause(self):
        with db.session() as conn:
            db.set_setting(conn, sk.FLIGHT_STATUS_PAUSED, json.dumps({"until": 4102444800, "reason": "key"}))
        self.assertEqual(self.ok("ana", "GET", "/api/aerodatabox-settings")["paused"]["reason"], "key")   # type: ignore[index]
        self.assertIsNone(self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": KEY})["paused"])
        with db.session() as conn:
            db.set_setting(conn, sk.FLIGHT_STATUS_PAUSED, json.dumps({"until": 4102444800, "reason": "rate"}))
        self.assertEqual(self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": OTHER})["paused"]["reason"], "rate")   # type: ignore[index]

    def test_saving_only_a_limit_or_the_alerts_key_leaves_a_refused_pause(self):
        with db.session() as conn:
            db.set_setting(conn, sk.FLIGHT_STATUS_PAUSED, json.dumps({"until": 4102444800, "reason": "key"}))
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"limit": 90, "alerts_key": MARKET})
        self.assertEqual(self.ok("ana", "GET", "/api/aerodatabox-settings")["paused"]["reason"], "key")   # type: ignore[index]

    def test_a_new_alerts_key_forgets_the_credits_counted_under_the_old_one(self):
        with db.session() as conn:
            db.set_setting(conn, sk.FLIGHT_ALERT_CREDITS, json.dumps({"left": 3, "at": 1.0}))
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"key": KEY})
        with db.session() as conn:
            self.assertIsNotNone(db.get_setting(conn, sk.FLIGHT_ALERT_CREDITS))
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"alerts_key": MARKET})
        with db.session() as conn:
            self.assertIsNone(db.get_setting(conn, sk.FLIGHT_ALERT_CREDITS))

    def test_the_settings_are_out_of_reach_of_assistants(self):
        self.assertTrue(mcp_access.blocked("/api/aerodatabox-settings"))
        self.assertNotIn("/api/aerodatabox-settings", mcp_access.READABLE)

    def test_usage_is_the_months_calls_of_this_source(self):
        with db.session() as conn:
            now = datetime.now(UTC)
            flightstatus.spend(conn, now, 4, "aerodatabox")
            flightstatus.spend(conn, now, 9, "flightaware")
        self.assertEqual(self.ok("ana", "GET", "/api/aerodatabox-settings")["used"], 4)

    def test_a_stranger_without_a_session_gets_nothing(self):
        for method in ("GET", "POST"):
            status, _ = self.req(method, "/api/aerodatabox-settings", {} if method == "POST" else None)
            self.assertIn(status, (401, 403))


class Adoption(DbCase):

    def adopt(self, **env):
        with mock.patch.dict(os.environ, {name: "" for name in ENV_NAMES}), mock.patch.dict(os.environ, env):
            flightstatus.adopt_environment(self.c)

    def test_a_key_in_the_environment_is_stored_once_encrypted_and_works(self):
        self.adopt(RAPIDAPI_KEY=f" {KEY} ", AERODATABOX_API_MARKET_KEY=MARKET, WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="120")
        self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.aerodatabox_alerts_key(self.c), flightstatus.limit(self.c)), (KEY, MARKET, 120))
        self.assertEqual(flightstatus.configured_sources(self.c), ["aerodatabox"])
        for key, plain in ((sk.AERODATABOX_KEY, KEY), (sk.AERODATABOX_ALERTS_KEY, MARKET)):
            raw = self.c.execute(select(Setting.value).where(Setting.key == key)).scalar()
            self.assertTrue(raw.startswith("enc:v1:"))
            self.assertNotIn(plain, raw)

    def test_after_that_the_environment_is_ignored(self):
        self.adopt(RAPIDAPI_KEY=KEY, WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="120")
        flightstatus.save_aerodatabox(self.c, "", None, 50)
        self.adopt(RAPIDAPI_KEY=OTHER, AERODATABOX_API_MARKET_KEY=MARKET, WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="999")
        self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.aerodatabox_alerts_key(self.c), flightstatus.limit(self.c)), (None, None, 50))
        self.assertEqual(flightstatus.configured_sources(self.c), [])

    def test_a_key_already_stored_is_never_replaced_by_the_environment(self):
        flightstatus.save_aerodatabox(self.c, KEY, MARKET, 70)
        self.adopt(RAPIDAPI_KEY=OTHER, AERODATABOX_API_MARKET_KEY=OTHER, WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="999")
        self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.aerodatabox_alerts_key(self.c), flightstatus.limit(self.c)), (KEY, MARKET, 70))

    def test_with_nothing_in_the_environment_nothing_is_stored_and_the_default_limit_stays(self):
        self.adopt()
        self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.aerodatabox_alerts_key(self.c), flightstatus.limit(self.c)), (None, None, 400))
        self.assertEqual(flightstatus.configured_sources(self.c), [])

    def test_a_limit_that_isnt_a_whole_number_above_zero_is_not_adopted(self):
        for given in ("abc", "0", "-3", "2.5"):
            with self.subTest(given=given):
                db.set_setting(self.c, sk.FLIGHT_STATUS_ENV_ADOPTED, None)
                self.adopt(WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT=given)
                self.assertEqual(flightstatus.limit(self.c), 400)

    def test_the_key_never_reaches_the_log(self):
        with no_leaks(self, KEY, MARKET, database=self.path):
            self.adopt(RAPIDAPI_KEY=KEY, AERODATABOX_API_MARKET_KEY=MARKET)
        self.assertNotIn(KEY, monitoring.scrub(f"x-rapidapi-key: {KEY}"))
        self.assertNotIn(MARKET, monitoring.scrub(f"x-api-market-key: {MARKET}"))

    def test_starting_the_server_adopts_the_environment_once(self):
        from waypoint.server import handler
        with mock.patch.object(handler, "Server"), mock.patch.object(handler.jobs, "start"), mock.patch.object(handler.db, "init"), \
                mock.patch.object(handler.db, "session", lambda real=db.session: real(self.path)), \
                mock.patch.object(handler.monitoring, "log"), \
                mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": "k" * 32, "RAPIDAPI_KEY": KEY}):
            handler.serve()
            self.assertEqual(flightstatus.aerodatabox_key(self.c), KEY)

    def test_the_demo_has_a_made_up_key_so_its_flight_status_shows(self):
        demo.seed(self.c)
        self.assertEqual(flightstatus.aerodatabox_key(self.c), demo.DEMO_KEY)
        self.assertEqual(flightstatus.configured_sources(self.c), ["aerodatabox"])


if __name__ == "__main__":
    unittest.main()
