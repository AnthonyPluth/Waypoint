import base64
import json
import os
import re
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from sqlalchemy import select

from tests.privacy import found_in_database, no_leaks
from tests.shared import DbCase
from tests.test_flight_alerts import FIRST_DAY, MARKET_KEY, SUB_ID, Alerts
from tests.test_flightstatus import DEPARTS, FLIGHT
from tests.test_trips import RouteCase
from waypoint import monitoring
from waypoint.domain import flightkeys, flightstatus
from waypoint.providers import aeroapi
from waypoint.providers import flightstatus as service
from waypoint.server import handler, jobs
from waypoint.storage import backup, db, secretbox
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import Setting

FLIGHTAWARE_ENV, AERODATABOX_ENV, ALERTS_ENV = "WAYPOINT_FLIGHTAWARE_KEY", "WAYPOINT_AERODATABOX_KEY", "WAYPOINT_AERODATABOX_ALERTS_KEY"
NAMES = {sk.FLIGHTAWARE_KEY: FLIGHTAWARE_ENV, sk.AERODATABOX_KEY: AERODATABOX_ENV, sk.AERODATABOX_ALERTS_KEY: ALERTS_ENV}
READ = {sk.FLIGHTAWARE_KEY: flightstatus.flightaware_key, sk.AERODATABOX_KEY: flightstatus.aerodatabox_key,
        sk.AERODATABOX_ALERTS_KEY: flightstatus.aerodatabox_alerts_key}
SAVED = {sk.FLIGHTAWARE_KEY: "made-up-saved-aeroapi-41c0", sk.AERODATABOX_KEY: "made-up-saved-rapidapi-52d1", sk.AERODATABOX_ALERTS_KEY: "made-up-saved-market-63e2"}
GIVEN = {sk.FLIGHTAWARE_KEY: "made-up-given-aeroapi-74f3", sk.AERODATABOX_KEY: "made-up-given-rapidapi-85a4", sk.AERODATABOX_ALERTS_KEY: "made-up-given-market-96b5"}
OTHER = "made-up-another-key-a7c6"
STALE = "made-up-stale-rapidapi-b8d7"
PAUSES = {sk.FLIGHTAWARE_KEY: sk.FLIGHTAWARE_PAUSED, sk.AERODATABOX_KEY: sk.FLIGHT_STATUS_PAUSED}
MARKS = {sk.FLIGHTAWARE_KEY: sk.FLIGHTAWARE_KEY_MARK, sk.AERODATABOX_KEY: sk.AERODATABOX_KEY_MARK, sk.AERODATABOX_ALERTS_KEY: sk.AERODATABOX_ALERTS_KEY_MARK}
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CLEARED = {name: "" for name in (*NAMES.values(), "RAPIDAPI_KEY", "AERODATABOX_API_MARKET_KEY", "WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT",
                                 "WAYPOINT_SECRET_KEY_OLD")}


def environment(**env):
    return mock.patch.dict(os.environ, {**CLEARED, **env})


def given(*settings) -> dict[str, str]:
    return {NAMES[s]: GIVEN[s] for s in settings or NAMES}


class Supplied(DbCase):

    def save(self, *settings):
        for setting in settings or SAVED:
            db.set_setting(self.c, setting, SAVED[setting])
        self.c.commit()

    def raw(self, key) -> str | None:
        return self.c.execute(select(Setting.value).where(Setting.key == key)).scalar()

    def start(self, **env):
        with environment(**env):
            flightstatus.adopt_environment(self.c)
            flightkeys.take_supplied(self.c, NOW)

    def pause(self, setting, reason="key"):
        db.set_setting(self.c, PAUSES[setting], json.dumps({"until": 4102444800, "reason": reason}))
        self.c.commit()

    def paused(self, setting) -> str | None:
        found = flightstatus.usage(self.c, NOW, flightkeys.SOURCES[setting]).paused
        return found.reason if found else None


class Precedence(Supplied):

    def test_a_variable_wins_over_the_saved_key_for_each_key(self):
        self.save()
        for setting, name in NAMES.items():
            with self.subTest(name), environment(**{name: f"  {GIVEN[setting]}\n"}):
                self.assertEqual({s: read(self.c) for s, read in READ.items()}, {**SAVED, setting: GIVEN[setting]})

    def test_an_empty_variable_counts_as_unset(self):
        self.save()
        with environment(**{name: "  " for name in NAMES.values()}):
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, SAVED)
        with environment():
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, SAVED)

    def test_a_supplied_key_turns_its_source_on_and_the_alerts_key_turns_on_none(self):
        for settings, sources in (((sk.FLIGHTAWARE_KEY,), ["flightaware"]), ((sk.AERODATABOX_KEY,), ["aerodatabox"]),
                                  ((sk.FLIGHTAWARE_KEY, sk.AERODATABOX_KEY), ["aerodatabox", "flightaware"]), ((sk.AERODATABOX_ALERTS_KEY,), [])):
            with self.subTest(settings), environment(**given(*settings)):
                self.assertEqual(flightstatus.configured_sources(self.c), sources)
                self.assertEqual(flightstatus.configured(self.c), bool(sources))

    def test_the_supplied_key_is_what_each_service_is_asked_with(self):
        self.save()
        with environment(**given()), mock.patch.object(aeroapi, "fetch") as aero, mock.patch.object(service, "fetch") as box:
            flightstatus._ask(self.c, "flightaware", FLIGHT, DEPARTS - timedelta(hours=3))
            flightstatus._ask(self.c, "aerodatabox", FLIGHT, DEPARTS - timedelta(hours=3))
        self.assertEqual((aero.call_args.args[0], box.call_args.args[0]), (GIVEN[sk.FLIGHTAWARE_KEY], GIVEN[sk.AERODATABOX_KEY]))

    def test_a_stale_rapidapi_key_never_overrides_a_saved_or_a_supplied_key(self):
        stale = {"RAPIDAPI_KEY": STALE, "AERODATABOX_API_MARKET_KEY": STALE}
        self.save()
        self.start(**stale)
        with environment(**stale):
            self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.aerodatabox_alerts_key(self.c)),
                             (SAVED[sk.AERODATABOX_KEY], SAVED[sk.AERODATABOX_ALERTS_KEY]))
        with environment(**stale, **given()):
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, GIVEN)

    def test_a_retired_variable_is_not_saved_while_the_new_one_is_set(self):
        self.start(RAPIDAPI_KEY=STALE, AERODATABOX_API_MARKET_KEY=STALE, **given(sk.AERODATABOX_KEY))
        self.assertIsNone(self.raw(sk.AERODATABOX_KEY))
        self.assertEqual(db.get_setting(self.c, sk.AERODATABOX_ALERTS_KEY), STALE)
        self.start(RAPIDAPI_KEY=STALE)
        self.assertIsNone(flightstatus.aerodatabox_key(self.c))


class AtStart(Supplied):

    def test_the_saved_copy_is_deleted_and_is_in_no_new_backup(self):
        self.save()
        self.start(**given())
        for setting in NAMES:
            self.assertIsNone(self.raw(setting), setting)
        rows = {r[0]: r[1] for r in backup.export(self.c)["tables"]["settings"]["rows"]}
        self.assertEqual({rows.get(s) for s in NAMES}, {None})
        with environment(**given()):
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, GIVEN)

    def test_only_the_supplied_keys_copy_is_deleted(self):
        self.save()
        self.start(**given(sk.FLIGHTAWARE_KEY))
        self.assertIsNone(self.raw(sk.FLIGHTAWARE_KEY))
        self.assertEqual((flightstatus.aerodatabox_key(self.c), flightstatus.aerodatabox_alerts_key(self.c)),
                         (SAVED[sk.AERODATABOX_KEY], SAVED[sk.AERODATABOX_ALERTS_KEY]))

    def test_with_no_variable_a_start_changes_nothing(self):
        self.save()
        for setting in PAUSES:
            self.pause(setting)
        before = self.c.execute(select(Setting.key, Setting.value).order_by(Setting.key)).fetchall()
        with environment():
            flightkeys.take_supplied(self.c, NOW)
        self.assertEqual(self.c.execute(select(Setting.key, Setting.value).order_by(Setting.key)).fetchall(), before)

    def test_a_restored_backup_brings_a_key_back_that_never_wins_and_goes_at_the_next_start(self):
        self.save()
        old = backup.export(self.c)
        self.start(**given())
        backup.restore(self.c, json.loads(json.dumps(old, default=str)))
        self.assertTrue(self.raw(sk.FLIGHTAWARE_KEY))
        with environment(**given()):
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, GIVEN)
        self.start(**given())
        self.assertEqual({self.raw(s) for s in NAMES}, {None})

    def test_a_restore_doesnt_ask_for_an_unreadable_key_that_the_server_supplies(self):
        db.set_setting(self.c, sk.FLIGHTAWARE_KEY, "enc:v1:gone")
        db.set_setting(self.c, sk.AERODATABOX_KEY, "enc:v1:gone")
        with environment(**given(sk.FLIGHTAWARE_KEY)):
            self.assertEqual(backup.unreadable_secrets(self.c), [sk.AERODATABOX_KEY])
        with environment():
            self.assertEqual(backup.unreadable_secrets(self.c), [sk.AERODATABOX_KEY, sk.FLIGHTAWARE_KEY])

    def test_a_key_the_server_no_longer_supplies_is_off_and_can_be_saved_again(self):
        self.start(**given())
        self.start()
        with environment():
            self.assertEqual(flightstatus.configured_sources(self.c), [])
        self.assertEqual([self.raw(m) for m in MARKS.values()], [None, None, None])

    def test_starting_the_server_takes_the_supplied_keys(self):
        self.save()
        with mock.patch.object(handler, "Server"), mock.patch.object(handler.jobs, "start"), mock.patch.object(handler.db, "init"), \
                mock.patch.object(handler.db, "session", lambda real=db.session: real(self.path)), mock.patch.object(handler.monitoring, "log"), \
                environment(**given(sk.FLIGHTAWARE_KEY), RAPIDAPI_KEY=STALE):
            handler.serve()
        self.assertIsNone(self.raw(sk.FLIGHTAWARE_KEY))
        self.assertEqual(db.get_setting(self.c, sk.AERODATABOX_KEY), SAVED[sk.AERODATABOX_KEY])

    def test_a_problem_with_one_key_leaves_it_for_the_next_start_and_waypoint_starts(self):
        self.save()
        with mock.patch.object(flightkeys.flightalerts, "retire", side_effect=RuntimeError("boom")), no_leaks(self, *SAVED.values(), *GIVEN.values()):
            self.start(**given())
        self.assertIsNone(self.raw(sk.AERODATABOX_KEY))
        self.assertEqual(db.get_setting(self.c, sk.AERODATABOX_ALERTS_KEY), SAVED[sk.AERODATABOX_ALERTS_KEY])
        self.assertIsNone(self.raw(sk.AERODATABOX_ALERTS_KEY_MARK))
        self.start(**given())
        self.assertIsNone(self.raw(sk.AERODATABOX_ALERTS_KEY))


class RefusedKeyPause(Supplied):

    def test_a_restart_with_the_same_key_keeps_the_pause(self):
        for setting in PAUSES:
            with self.subTest(setting):
                self.start(**given(setting))
                self.pause(setting)
                self.start(**given(setting))
                self.start(**given(setting))
                self.assertEqual(self.paused(setting), "key")

    def test_the_jobs_start_keeps_a_supplied_keys_pause_and_ends_a_saved_ones_as_before(self):
        import threading
        stop = threading.Event()
        stop.set()
        with mock.patch.object(jobs.db, "session", lambda real=db.session: real(self.path)), mock.patch.object(jobs.threading, "Thread"), \
                mock.patch.object(jobs.photoqueue, "enable"):
            self.pause(sk.AERODATABOX_KEY)
            with environment(**given(sk.AERODATABOX_KEY)):
                jobs.start(stop)
            self.assertEqual(self.paused(sk.AERODATABOX_KEY), "key")
            with environment():
                jobs.start(stop)
            self.assertIsNone(self.paused(sk.AERODATABOX_KEY))

    def test_moving_the_same_key_out_of_settings_keeps_the_pause(self):
        for setting in PAUSES:
            with self.subTest(setting):
                db.set_setting(self.c, setting, GIVEN[setting])
                self.pause(setting)
                self.start(**given(setting))
                self.assertEqual(self.paused(setting), "key")

    def test_a_changed_key_ends_it_and_only_its_own(self):
        for setting, other in ((sk.FLIGHTAWARE_KEY, sk.AERODATABOX_KEY), (sk.AERODATABOX_KEY, sk.FLIGHTAWARE_KEY)):
            with self.subTest(setting):
                self.start(**given(*PAUSES))
                self.pause(setting)
                self.pause(other)
                self.start(**{**given(*PAUSES), NAMES[setting]: OTHER})
                self.assertEqual((self.paused(setting), self.paused(other)), (None, "key"))

    def test_a_key_that_replaces_a_different_saved_one_ends_it(self):
        self.save()
        for setting in PAUSES:
            self.pause(setting)
        self.start(**given())
        self.assertEqual([self.paused(s) for s in PAUSES], [None, None])

    def test_a_rate_limit_pause_outlives_a_changed_key(self):
        self.start(**given(sk.FLIGHTAWARE_KEY))
        self.pause(sk.FLIGHTAWARE_KEY, "rate")
        self.start(**{FLIGHTAWARE_ENV: OTHER})
        self.assertEqual(self.paused(sk.FLIGHTAWARE_KEY), "rate")

    def test_a_new_secret_key_with_the_old_one_given_doesnt_look_like_a_new_flight_key(self):
        first, second = "f" * 40, "s" * 40
        self.start(WAYPOINT_SECRET_KEY=first, **given(sk.FLIGHTAWARE_KEY))
        self.pause(sk.FLIGHTAWARE_KEY)
        self.start(WAYPOINT_SECRET_KEY=second, WAYPOINT_SECRET_KEY_OLD=first, **given(sk.FLIGHTAWARE_KEY))
        self.assertEqual(self.paused(sk.FLIGHTAWARE_KEY), "key")
        self.start(WAYPOINT_SECRET_KEY=second, **given(sk.FLIGHTAWARE_KEY))
        self.assertEqual(self.paused(sk.FLIGHTAWARE_KEY), "key")


class AlertsUnderAnOldKey(Alerts):

    def raw(self, key) -> str | None:
        return self.c.execute(select(Setting.value).where(Setting.key == key)).scalar()

    def start(self, **env):
        with environment(**env):
            flightkeys.take_supplied(self.c, FIRST_DAY)

    def subscribed(self) -> str:
        flightalerts_run(self.c)
        row = self.alert()
        assert row and row.ended_at is None
        self.market.calls.clear()
        token = db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN)
        assert token
        return token

    def cancelled_with(self) -> list[str]:
        return [c[3]["x-api-market-key"] for c in self.market.made("DELETE")]

    def ended(self) -> bool:
        row = self.alert()
        assert row
        return row.ended_at is not None

    def test_moving_the_same_alerts_key_out_of_settings_keeps_the_alerts(self):
        token = self.subscribed()
        self.start(**{ALERTS_ENV: MARKET_KEY})
        self.start(**{ALERTS_ENV: MARKET_KEY})
        self.assertEqual((self.cancelled_with(), self.ended(), db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN)), ([], False, token))
        self.assertIsNone(self.raw(sk.AERODATABOX_ALERTS_KEY))

    def test_a_supplied_key_that_replaces_a_saved_one_cancels_the_alerts_with_the_saved_one_alone(self):
        token = self.subscribed()
        self.start(**{ALERTS_ENV: OTHER})
        self.assertEqual((self.cancelled_with(), self.ended()), ([MARKET_KEY], True))
        self.assertEqual(db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN), token)
        self.assertIsNone(db.get_setting(self.c, sk.FLIGHT_ALERT_CREDITS))
        self.assertIsNone(self.raw(sk.AERODATABOX_ALERTS_KEY))

    def test_a_restored_copy_that_didnt_make_the_alerts_doesnt_leave_them_running(self):
        self.start(**{ALERTS_ENV: MARKET_KEY})
        with environment(**{ALERTS_ENV: MARKET_KEY}):
            self.subscribed()
        db.set_setting(self.c, sk.AERODATABOX_ALERTS_KEY, OTHER)
        db.set_setting(self.c, sk.AERODATABOX_ALERTS_KEY_MARK, None)
        token = db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN)
        self.market.answers[("DELETE", SUB_ID, OTHER)] = (404, {})
        self.start(**{ALERTS_ENV: MARKET_KEY})
        self.assertEqual((self.cancelled_with(), self.ended()), ([OTHER, MARKET_KEY], True))
        self.assertEqual(db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN), token)

    def test_a_new_key_that_cant_see_the_alerts_doesnt_hide_that_the_old_one_couldnt_cancel_them(self):
        for code in (403, 500):
            with self.subTest(code):
                db.set_setting(self.c, sk.AERODATABOX_ALERTS_KEY, MARKET_KEY)
                db.set_setting(self.c, sk.AERODATABOX_ALERTS_KEY_MARK, None)
                self.market.answers.clear()
                self.subscribed()
                self.market.answers.update({("DELETE", SUB_ID, MARKET_KEY): (code, {}), ("DELETE", SUB_ID, OTHER): (404, {})})
                with mock.patch.object(monitoring, "log") as log:
                    self.start(**{ALERTS_ENV: OTHER})
                self.assertEqual((self.cancelled_with(), self.ended()), ([MARKET_KEY, OTHER], True))
                self.assertIsNone(self.raw(sk.FLIGHT_ALERT_TOKEN))
                self.assertIn("couldn’t be cancelled", " ".join(str(c.args[0]) for c in log.call_args_list))

    def test_alerts_already_gone_for_every_key_keep_the_secret_address(self):
        token = self.subscribed()
        self.market.answers[("DELETE", SUB_ID)] = (404, {})
        self.start(**{ALERTS_ENV: OTHER})
        self.assertEqual((self.cancelled_with(), self.ended()), ([MARKET_KEY, OTHER], True))
        self.assertEqual(db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN), token)

    def test_when_the_old_key_is_gone_the_new_one_is_tried_and_the_secret_address_is_replaced_either_way(self):
        for answer in ({}, {("DELETE", SUB_ID): (403, {})}):
            with self.subTest(answer=answer):
                db.set_setting(self.c, sk.AERODATABOX_ALERTS_KEY, None)
                self.start(**{ALERTS_ENV: MARKET_KEY})
                with environment(**{ALERTS_ENV: MARKET_KEY}):
                    token = self.subscribed()
                self.market.answers = dict(answer)
                with no_leaks(self, MARKET_KEY, OTHER, token, sent_ok=True):
                    self.start(**{ALERTS_ENV: OTHER})
                self.assertEqual((self.cancelled_with(), self.ended()), ([OTHER], True))
                self.assertIsNone(self.raw(sk.FLIGHT_ALERT_TOKEN))
                self.assertIsNone(db.get_setting(self.c, sk.FLIGHT_ALERT_CREDITS))
                self.market.answers.clear()
                self.start()

    def test_when_the_variable_goes_the_alerts_are_ended_without_asking_anyone(self):
        self.start(**{ALERTS_ENV: MARKET_KEY})
        with environment(**{ALERTS_ENV: MARKET_KEY}):
            self.subscribed()
        self.start()
        self.assertEqual((self.market.calls, self.ended()), ([], True))
        self.assertIsNone(self.raw(sk.FLIGHT_ALERT_TOKEN))
        with environment():
            self.assertIsNone(flightstatus.aerodatabox_alerts_key(self.c))

    def test_after_a_change_the_next_round_subscribes_with_the_new_key(self):
        self.subscribed()
        self.start(**{ALERTS_ENV: OTHER})
        self.market.calls.clear()
        with environment(**{ALERTS_ENV: OTHER}):
            flightalerts_run(self.c, FIRST_DAY + timedelta(minutes=5))
        self.assertTrue(self.market.made("POST"))
        self.assertEqual({c[3]["x-api-market-key"] for c in self.market.calls}, {OTHER})
        self.assertFalse(self.ended())

    def test_the_settings_lock_is_held_while_the_alerts_are_retired(self):
        self.subscribed()
        with mock.patch.object(db, "lock_setting", wraps=db.lock_setting) as lock:
            self.start(**{ALERTS_ENV: OTHER})
        self.assertIn(sk.AERODATABOX_ALERTS_KEY, [c.args[1] for c in lock.call_args_list])


def flightalerts_run(conn, now=FIRST_DAY) -> int:
    from waypoint.domain import flightalerts
    return flightalerts.run(conn, now)


class Settings(RouteCase):

    def setUp(self):
        super().setUp()
        with db.session() as conn:
            for key in (*NAMES, *MARKS.values(), *PAUSES.values(), sk.AERODATABOX_LIMIT, sk.FLIGHTAWARE_LIMIT, sk.FLIGHT_STATUS_ENV_ADOPTED):
                db.set_setting(conn, key, None)

    def test_the_replies_say_which_keys_the_server_supplies_and_never_what_they_are(self):
        with environment(), no_leaks(self, *GIVEN.values()):
            aero, box = self.ok("ana", "GET", "/api/flightaware-settings"), self.ok("ana", "GET", "/api/aerodatabox-settings")
        self.assertEqual((aero["has_key"], aero["key_from_environment"]), (False, False))
        self.assertEqual((box["has_key"], box["key_from_environment"], box["has_alerts_key"], box["alerts_key_from_environment"]), (False,) * 4)
        with environment(**given(sk.FLIGHTAWARE_KEY, sk.AERODATABOX_ALERTS_KEY)), no_leaks(self, *GIVEN.values()):
            aero, box = self.ok("ben", "GET", "/api/flightaware-settings"), self.ok("ben", "GET", "/api/aerodatabox-settings")
        self.assertEqual((aero["has_key"], aero["key_from_environment"]), (True, True))
        self.assertEqual((box["has_key"], box["key_from_environment"], box["has_alerts_key"], box["alerts_key_from_environment"]), (False, False, True, True))
        for plain in GIVEN.values():
            self.assertNotIn(plain, json.dumps([aero, box]))
        self.assertNotIn("infisical", json.dumps([aero, box]).lower())

    def test_saving_or_removing_a_supplied_key_is_refused_and_nothing_is_stored(self):
        cases = ((sk.FLIGHTAWARE_KEY, "/api/flightaware-settings", "key"), (sk.AERODATABOX_KEY, "/api/aerodatabox-settings", "key"),
                 (sk.AERODATABOX_ALERTS_KEY, "/api/aerodatabox-settings", "alerts_key"))
        for setting, path, field in cases:
            for value in (OTHER, "", "two words"):
                with self.subTest(setting=setting, value=value), environment(**given(setting)), no_leaks(self, OTHER, GIVEN[setting]):
                    status, got = self.call("ana", "POST", path, {field: value, "limit": 33})
                    self.assertEqual(status, 409, got)
                    self.assertIn(NAMES[setting], got["error"])
                    self.assertNotIn(GIVEN[setting], got["error"])
                    self.assertNotEqual(self.ok("ana", "GET", path)["limit"], 33)
                with db.session() as conn:
                    self.assertIsNone(db.get_setting(conn, setting))

    def test_the_monthly_limit_is_still_saved_beside_a_supplied_key(self):
        with environment(**given()):
            for path in ("/api/flightaware-settings", "/api/aerodatabox-settings"):
                got = self.ok("ana", "POST", path, {"limit": 55})
                self.assertEqual((got["limit"], got["has_key"], got["key_from_environment"]), (55, True, True))

    def test_a_key_the_server_doesnt_supply_can_still_be_saved_beside_one_it_does(self):
        with environment(**given(sk.AERODATABOX_KEY)):
            got = self.ok("ana", "POST", "/api/aerodatabox-settings", {"alerts_key": OTHER})
        self.assertEqual((got["has_alerts_key"], got["alerts_key_from_environment"], got["key_from_environment"]), (True, False, True))


class NeverShown(Supplied):

    def test_a_supplied_key_is_in_no_log_and_no_column(self):
        self.save()
        with no_leaks(self, *GIVEN.values(), *SAVED.values(), database=self.path):
            self.start(**given())
            self.start(**{**given(), FLIGHTAWARE_ENV: OTHER})
            self.start()
        self.assertEqual(found_in_database(self.path, (OTHER,)), [])

    def test_what_is_kept_to_notice_a_change_is_a_keyed_hash(self):
        self.start(WAYPOINT_SECRET_KEY="f" * 40, **given())
        first = [self.raw(m) for m in MARKS.values()]
        for mark in first:
            self.assertRegex(mark or "", re.compile(r"^[0-9a-f]{64}$"))
        self.assertEqual(len(set(first)), 3)
        self.start(WAYPOINT_SECRET_KEY="s" * 40, **given())
        self.assertFalse(set(first) & {self.raw(m) for m in MARKS.values()})

    def test_the_log_hides_each_supplied_key(self):
        for name in NAMES.values():
            with self.subTest(name), environment(**{name: OTHER}):
                self.assertNotIn(OTHER, monitoring.scrub(f"the key was {OTHER} today"))

    def test_a_key_that_cant_be_sent_counts_as_refused_and_is_never_repeated(self):
        for bad in ("made-up-key\nX-Other: 1", "made-up-kéy-c9e8", "made-up-\udcff-key-d0f9"):
            for ask in (lambda bad=bad: service.fetch(bad, "EX101", "2026-11-20"), lambda bad=bad: service.credits_left(bad),
                        lambda bad=bad: aeroapi.fetch(bad, "EX101", "2026-11-20", DEPARTS, DEPARTS - timedelta(hours=3))):
                with self.subTest(bad=ascii(bad)), self.assertRaises(service.Refused) as caught:
                    ask()
                self.assertNotIn("made-up", str(caught.exception))
                self.assertIn("on the server", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)


class Fingerprints(unittest.TestCase):

    def test_it_matches_only_the_same_value_for_the_same_purpose(self):
        with mock.patch.dict(os.environ, {"WAYPOINT_SECRET_KEY": "k" * 40, "WAYPOINT_SECRET_KEY_OLD": ""}):
            mark = secretbox.fingerprint("one", "value")
            self.assertTrue(secretbox.same_fingerprint("one", "value", mark))
            self.assertFalse(secretbox.same_fingerprint("one", "other", mark))
            self.assertFalse(secretbox.same_fingerprint("two", "value", mark))
            self.assertNotIn(base64.b64encode(b"value").decode(), mark)


if __name__ == "__main__":
    unittest.main()
