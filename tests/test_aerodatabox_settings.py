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
OTHER = "made-up-other-key-9f10c2b8"
ENV_NAMES = ("RAPIDAPI_KEY", "AERODATABOX_API_MARKET_KEY", "WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT")
SETTINGS = (sk.AERODATABOX_KEY, sk.AERODATABOX_LIMIT, sk.FLIGHT_STATUS_CALLS, sk.FLIGHT_STATUS_MONTH,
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

    def save(self):
        with db.session() as conn:
            db.set_setting(conn, sk.AERODATABOX_KEY, KEY)

    def test_the_settings_say_whether_a_key_is_set_and_never_what_it_is(self):
        got = self.ok("ana", "GET", "/api/aerodatabox-settings")
        self.assertEqual((got["has_key"], got["limit"], got["used"], got["paused"]), (False, 400, 0, None))
        self.assertRegex(got["month"], r"^\d{4}-\d\d$")
        self.save()
        with no_leaks(self, KEY):
            again = self.ok("ben", "GET", "/api/aerodatabox-settings")
        self.assertEqual((again["has_key"], again["key_from_environment"]), (True, False))
        self.assertNotIn(KEY, json.dumps(again))
        self.assertEqual(set(again), {"has_key", "key_from_environment", "limit", "used", "month", "paused"})
        self.assertNotIn(KEY, self.stored())

    def test_a_saved_key_makes_flight_status_enabled_with_its_source_and_limit_until_it_is_deleted(self):
        self.save()
        self.ok("ana", "POST", "/api/aerodatabox-settings", {"limit": 40})
        flights = self.ok("ben", "GET", "/api/flight-status")
        self.assertEqual((flights["enabled"], flights["used"], flights["limit"]), (True, 0, 40))
        self.assertEqual(flights["sources"], [{"name": "aerodatabox", "used": 0, "limit": 40, "paused": None}])
        got = self.ok("ana", "POST", "/api/aerodatabox-settings", {"remove_saved_key": True})
        self.assertEqual((got["has_key"], got["limit"]), (False, 40))
        self.assertIsNone(self.stored())
        flights = self.ok("ana", "GET", "/api/flight-status")
        self.assertEqual((flights["enabled"], flights["sources"]), (False, []))

    def test_a_limit_or_a_removal_that_isnt_one_is_a_400_and_deletes_nothing(self):
        self.save()
        for body in (*({"limit": n} for n in (0, -1, 100001, "lots", True, 2.5)), *({"remove_saved_key": v} for v in ("", "yes", 1, None))):
            self.assertEqual(self.call("ana", "POST", "/api/aerodatabox-settings", body)[0], 400, body)
        got = self.ok("ana", "POST", "/api/aerodatabox-settings", {"remove_saved_key": False})
        self.assertEqual((got["has_key"], got["limit"]), (True, 400))

    def test_deleting_the_key_clears_a_refused_pause_and_keeps_a_rate_pause_and_a_limit_leaves_both(self):
        self.save()
        for reason, after in (("key", None), ("rate", "rate")):
            with db.session() as conn:
                db.set_setting(conn, sk.FLIGHT_STATUS_PAUSED, json.dumps({"until": 4102444800, "reason": reason}))
            kept = self.ok("ana", "POST", "/api/aerodatabox-settings", {"limit": 90})["paused"]
            self.assertEqual(kept["reason"], reason)
            got = self.ok("ana", "POST", "/api/aerodatabox-settings", {"remove_saved_key": True})["paused"]
            self.assertEqual(got and got["reason"], after)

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

    def test_the_monthly_limit_is_adopted_once(self):
        self.adopt(WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="120")
        self.assertEqual(flightstatus.limit(self.c), 120)
        db.set_setting(self.c, sk.AERODATABOX_LIMIT, None)
        self.adopt(WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="999")
        self.assertEqual(flightstatus.limit(self.c), 400)

    def test_a_limit_already_saved_is_never_replaced_by_the_environment(self):
        flightstatus.set_limit(self.c, "aerodatabox", 70)
        self.adopt(WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT="999")
        self.assertEqual(flightstatus.limit(self.c), 70)

    def test_the_retired_variables_keys_are_never_stored_and_a_stale_rapidapi_key_only_logs_its_new_name(self):
        for _ in range(2):
            with no_leaks(self, KEY, OTHER, database=self.path), mock.patch.object(monitoring, "log") as log:
                self.adopt(RAPIDAPI_KEY=f" {KEY} ", AERODATABOX_API_MARKET_KEY=OTHER)
            (line, *_), = [c.args for c in log.call_args_list]
            self.assertIn("RAPIDAPI_KEY is no longer read", line)
            self.assertIn("WAYPOINT_AERODATABOX_KEY", line)
            self.assertNotIn(KEY, line)
        self.assertEqual(flightstatus.configured_sources(self.c), [])
        self.assertEqual([db.get_setting(self.c, k) for k in (sk.AERODATABOX_KEY, sk.RETIRED_MARKET_KEY)], [None, None])

    def test_a_stale_rapidapi_key_is_not_mentioned_while_there_is_a_key(self):
        with mock.patch.object(monitoring, "log") as log:
            self.adopt(RAPIDAPI_KEY=OTHER, WAYPOINT_AERODATABOX_KEY=KEY)
            self.adopt()
            db.set_setting(self.c, sk.AERODATABOX_KEY, KEY)
            self.adopt(RAPIDAPI_KEY=OTHER, WAYPOINT_AERODATABOX_KEY="")
        log.assert_not_called()
        self.assertEqual(flightstatus.aerodatabox_key(self.c), KEY)

    def test_the_log_hides_a_key_in_either_services_header(self):
        for header in ("x-rapidapi-key", "x-api-market-key"):
            self.assertNotIn(KEY, monitoring.scrub(f"{header}: {KEY}"))

    def test_a_limit_that_isnt_a_whole_number_above_zero_is_not_adopted(self):
        for given in ("abc", "0", "-3", "2.5"):
            with self.subTest(given=given):
                db.set_setting(self.c, sk.FLIGHT_STATUS_ENV_ADOPTED, None)
                self.adopt(WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT=given)
                self.assertEqual(flightstatus.limit(self.c), 400)

    def test_starting_the_server_adopts_the_limit(self):
        from waypoint.server import handler
        with mock.patch.object(handler, "Server"), mock.patch.object(handler.jobs, "start"), mock.patch.object(handler.db, "init"), \
                mock.patch.object(handler.db, "session", lambda real=db.session: real(self.path)), \
                mock.patch.object(handler.monitoring, "log"), \
                mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": "k" * 32, "RAPIDAPI_KEY": KEY, "WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT": "120"}):
            handler.serve()
            self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.limit(self.c)), (None, 120))

    def test_the_demo_has_a_made_up_key_so_its_flight_status_shows(self):
        demo.seed(self.c)
        self.assertEqual(flightstatus.aerodatabox_key(self.c), demo.DEMO_KEY)
        self.assertEqual(flightstatus.configured_sources(self.c), ["aerodatabox"])

    def test_the_demo_saves_no_key_when_the_server_supplies_one(self):
        with mock.patch.dict(os.environ, {"WAYPOINT_AERODATABOX_KEY": demo.DEMO_KEY}):
            demo.seed(self.c)
        self.assertIsNone(db.get_setting(self.c, sk.AERODATABOX_KEY))


if __name__ == "__main__":
    unittest.main()
