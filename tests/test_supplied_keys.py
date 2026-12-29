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
from tests.test_flight_alerts import API_KEY, FIRST_DAY, MARKET_PATH, SUB_ID, Alerts
from tests.test_flightstatus import DEPARTS, FLIGHT
from tests.test_trips import RouteCase
from waypoint import monitoring
from waypoint.domain import flightalerts, flightkeys, flightstatus
from waypoint.providers import aeroapi
from waypoint.providers import flightstatus as service
from waypoint.server import handler, jobs
from waypoint.storage import backup, db, secretbox
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import FlightAlert, Setting

FLIGHTAWARE_ENV, AERODATABOX_ENV = "WAYPOINT_FLIGHTAWARE_KEY", "WAYPOINT_AERODATABOX_KEY"
NAMES = {sk.FLIGHTAWARE_KEY: FLIGHTAWARE_ENV, sk.AERODATABOX_KEY: AERODATABOX_ENV}
READ = {sk.FLIGHTAWARE_KEY: flightstatus.flightaware_key, sk.AERODATABOX_KEY: flightstatus.aerodatabox_key}
SAVED = {sk.FLIGHTAWARE_KEY: "made-up-saved-aeroapi-41c0", sk.AERODATABOX_KEY: "made-up-saved-rapidapi-52d1"}
GIVEN = {sk.FLIGHTAWARE_KEY: "made-up-given-aeroapi-74f3", sk.AERODATABOX_KEY: "made-up-given-rapidapi-85a4"}
OTHER = "made-up-another-key-a7c6"
STALE = "made-up-stale-rapidapi-b8d7"
MARKET_KEY = "made-up-saved-market-63e2"
MOVE_AERODATABOX = ("Flight status uses a key saved in Waypoint by an earlier version. Set WAYPOINT_AERODATABOX_KEY to that key on the server and restart: "
                    "Waypoint then deletes its saved copy.")
PAUSES = {sk.FLIGHTAWARE_KEY: sk.FLIGHTAWARE_PAUSED, sk.AERODATABOX_KEY: sk.FLIGHT_STATUS_PAUSED}
MARKS = flightkeys.MARKS
PATHS = {sk.FLIGHTAWARE_KEY: "/api/flightaware-settings", sk.AERODATABOX_KEY: "/api/aerodatabox-settings"}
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

    def test_a_supplied_key_turns_its_source_on(self):
        for settings, sources in (((sk.FLIGHTAWARE_KEY,), ["flightaware"]), ((sk.AERODATABOX_KEY,), ["aerodatabox"]),
                                  ((sk.FLIGHTAWARE_KEY, sk.AERODATABOX_KEY), ["aerodatabox", "flightaware"])):
            with self.subTest(settings), environment(**given(*settings)):
                self.assertEqual(flightstatus.configured_sources(self.c), sources)

    def test_the_supplied_key_is_what_each_service_is_asked_with(self):
        self.save()
        with environment(**given()), mock.patch.object(aeroapi, "fetch") as aero, mock.patch.object(service, "fetch") as box:
            flightstatus._ask(self.c, "flightaware", FLIGHT, DEPARTS - timedelta(hours=3))
            flightstatus._ask(self.c, "aerodatabox", FLIGHT, DEPARTS - timedelta(hours=3))
        self.assertEqual((aero.call_args.args[0], box.call_args.args[0]), (GIVEN[sk.FLIGHTAWARE_KEY], GIVEN[sk.AERODATABOX_KEY]))

    def test_a_stale_rapidapi_key_is_never_used_or_saved(self):
        stale = {"RAPIDAPI_KEY": STALE, "AERODATABOX_API_MARKET_KEY": STALE}
        self.start(**stale)
        with environment(**stale):
            self.assertIsNone(flightstatus.aerodatabox_key(self.c))
        self.save()
        self.start(**stale)
        with environment(**stale):
            self.assertEqual(flightstatus.aerodatabox_key(self.c), SAVED[sk.AERODATABOX_KEY])
        with environment(**stale, **given()):
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, GIVEN)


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
        self.assertEqual(flightstatus.aerodatabox_key(self.c), SAVED[sk.AERODATABOX_KEY])

    def test_with_no_variable_a_saved_key_keeps_working_and_a_start_changes_nothing(self):
        self.save()
        for setting in PAUSES:
            self.pause(setting)
        before = self.c.execute(select(Setting.key, Setting.value).order_by(Setting.key)).fetchall()
        with environment():
            flightkeys.take_supplied(self.c, NOW)
            self.assertEqual({s: read(self.c) for s, read in READ.items()}, SAVED)
            self.assertEqual(flightstatus.configured_sources(self.c), ["aerodatabox", "flightaware"])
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

    def test_a_key_the_server_no_longer_supplies_is_off(self):
        self.start(**given())
        self.start()
        with environment():
            self.assertEqual(flightstatus.configured_sources(self.c), [])
        self.assertEqual([self.raw(m) for m in MARKS.values()], [None, None])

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
        self.assertIsNone(self.raw(sk.FLIGHTAWARE_KEY))
        self.assertEqual(db.get_setting(self.c, sk.AERODATABOX_KEY), SAVED[sk.AERODATABOX_KEY])
        self.assertIsNone(self.raw(sk.AERODATABOX_KEY_MARK))
        self.start(**given())
        self.assertIsNone(self.raw(sk.AERODATABOX_KEY))


class KeysToMove(Supplied):

    def logged(self, **env) -> list[str]:
        with mock.patch.object(monitoring, "log") as log:
            self.start(**env)
        return [str(c.args[0]) for c in log.call_args_list]

    def test_each_start_names_the_variable_of_each_saved_key_in_use_and_never_the_key(self):
        self.save()
        for _ in range(2):
            with no_leaks(self, *SAVED.values(), database=self.path):
                self.start()
            lines = self.logged()
            self.assertEqual(len(lines), 2)
            for line, name in zip(lines, NAMES.values(), strict=True):
                self.assertIn(name, line)
                self.assertIn("saved in Waypoint", line)
                self.assertFalse([k for k in SAVED.values() if k in line])

    def test_a_key_whose_variable_is_set_isnt_named(self):
        self.save()
        first = self.logged(**given(sk.FLIGHTAWARE_KEY))
        self.assertEqual([FLIGHTAWARE_ENV in line for line in first], [True, False])
        self.assertIn("was deleted", first[0])
        self.assertIn(AERODATABOX_ENV, first[1])
        self.logged(**given())
        self.assertEqual(self.logged(**given()), [])

    def test_no_key_and_the_demos_made_up_one_are_not_mentioned(self):
        self.assertEqual(self.logged(), [])
        db.set_setting(self.c, sk.AERODATABOX_KEY, service.DEMO_KEY)
        self.assertEqual(self.logged(), [])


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


class AlertsAtStart(Alerts):

    def raw(self, key) -> str | None:
        return self.c.execute(select(Setting.value).where(Setting.key == key)).scalar()

    def start(self, **env) -> str:
        with environment(**env), mock.patch.object(monitoring, "log") as log:
            flightkeys.take_supplied(self.c, FIRST_DAY)
        return " ".join(str(c.args[0]) for c in log.call_args_list)

    def token(self) -> str | None:
        return db.get_setting(self.c, sk.FLIGHT_ALERT_TOKEN)

    def subscribed(self) -> str:
        flightalerts.run(self.c, FIRST_DAY)
        row, token = self.alert(), self.token()
        assert row and row.ended_at is None and token
        self.assertEqual(row.made_through, flightalerts.RAPIDAPI)
        self.market.calls.clear()
        return token

    def cancelled(self) -> list[tuple[str, str]]:
        return [("api.market" if c[1].startswith(MARKET_PATH) else "rapidapi", c[3].get("x-rapidapi-key") or c[3]["x-api-market-key"])
                for c in self.market.made("DELETE")]

    def cancelled_with(self) -> list[str]:
        self.assertEqual({where for where, _ in self.cancelled()} - {"rapidapi"}, set())
        return [key for _, key in self.cancelled()]

    def ended(self) -> bool:
        row = self.alert()
        assert row
        return row.ended_at is not None


class AlertsUnderAnOldKey(AlertsAtStart):

    def test_moving_the_same_key_out_of_waypoint_keeps_the_alerts(self):
        token = self.subscribed()
        self.start(**{AERODATABOX_ENV: API_KEY})
        self.start(**{AERODATABOX_ENV: API_KEY})
        self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([], False, token))
        self.assertIsNone(self.raw(sk.AERODATABOX_KEY))

    def test_a_changed_key_ends_its_refused_pause_and_cancels_the_alerts_with_the_saved_one_alone(self):
        token = self.subscribed()
        db.set_setting(self.c, sk.FLIGHT_STATUS_PAUSED, json.dumps({"until": 4102444800, "reason": "key"}))
        self.start(**{AERODATABOX_ENV: OTHER})
        self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([API_KEY], True, token))
        self.assertIsNone(flightstatus.usage(self.c, FIRST_DAY).paused)
        self.assertIsNone(db.get_setting(self.c, sk.FLIGHT_ALERT_CREDITS))
        self.assertIsNone(self.raw(sk.AERODATABOX_KEY))

    def test_a_restored_copy_that_didnt_make_the_alerts_doesnt_leave_them_running(self):
        self.start(**{AERODATABOX_ENV: API_KEY})
        with environment(**{AERODATABOX_ENV: API_KEY}):
            self.subscribed()
        db.set_setting(self.c, sk.AERODATABOX_KEY, OTHER)
        db.set_setting(self.c, sk.AERODATABOX_KEY_MARK, None)
        token = self.token()
        self.market.answers[("DELETE", SUB_ID, OTHER)] = (404, {})
        self.start(**{AERODATABOX_ENV: API_KEY})
        self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([OTHER, API_KEY], True, token))

    def test_a_new_key_that_cant_see_the_alerts_doesnt_hide_that_the_old_one_couldnt_cancel_them(self):
        for code in (403, 500):
            with self.subTest(code):
                db.set_setting(self.c, sk.AERODATABOX_KEY, API_KEY)
                db.set_setting(self.c, sk.AERODATABOX_KEY_MARK, None)
                self.market.answers.clear()
                self.subscribed()
                self.market.answers.update({("DELETE", SUB_ID, API_KEY): (code, {}), ("DELETE", SUB_ID, OTHER): (404, {})})
                logged = self.start(**{AERODATABOX_ENV: OTHER})
                self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([API_KEY, OTHER], True, None))
                self.assertIn("couldn’t be cancelled", logged)

    def test_alerts_already_gone_for_every_key_keep_the_secret_address(self):
        token = self.subscribed()
        self.market.answers[("DELETE", SUB_ID)] = (404, {})
        self.start(**{AERODATABOX_ENV: OTHER})
        self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([API_KEY, OTHER], True, token))

    def test_when_the_old_key_is_gone_the_new_one_is_tried_and_the_secret_address_is_replaced_either_way(self):
        for answer in ({}, {("DELETE", SUB_ID): (403, {})}):
            with self.subTest(answer=answer):
                db.set_setting(self.c, sk.AERODATABOX_KEY, None)
                self.start(**{AERODATABOX_ENV: API_KEY})
                with environment(**{AERODATABOX_ENV: API_KEY}):
                    token = self.subscribed()
                self.market.answers = dict(answer)
                with no_leaks(self, API_KEY, OTHER, token, sent_ok=True):
                    self.start(**{AERODATABOX_ENV: OTHER})
                self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([OTHER], True, None))
                self.assertIsNone(db.get_setting(self.c, sk.FLIGHT_ALERT_CREDITS))
                self.market.answers.clear()
                self.start()

    def test_when_the_variable_goes_the_alerts_are_ended_without_asking_anyone(self):
        self.start(**{AERODATABOX_ENV: API_KEY})
        with environment(**{AERODATABOX_ENV: API_KEY}):
            self.subscribed()
        self.start()
        self.assertEqual((self.market.calls, self.ended(), self.token()), ([], True, None))

    def test_when_a_restored_key_takes_over_from_a_removed_variable_it_isnt_taken_for_the_one_that_made_them(self):
        self.start(**{AERODATABOX_ENV: API_KEY})
        with environment(**{AERODATABOX_ENV: API_KEY}):
            self.subscribed()
        db.set_setting(self.c, sk.AERODATABOX_KEY, OTHER)
        self.market.answers[("DELETE", SUB_ID, OTHER)] = (404, {})
        logged = self.start()
        self.assertEqual((self.cancelled_with(), self.ended(), self.token()), ([OTHER], True, None))
        self.assertIn("a key Waypoint no longer has", logged)

    def test_after_a_change_the_next_round_subscribes_with_the_new_key(self):
        self.subscribed()
        self.start(**{AERODATABOX_ENV: OTHER})
        self.market.calls.clear()
        with environment(**{AERODATABOX_ENV: OTHER}):
            flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5))
        self.assertTrue(self.market.made("POST"))
        self.assertEqual({c[3]["x-rapidapi-key"] for c in self.market.calls}, {OTHER})
        self.assertFalse(self.ended())

    def test_the_settings_lock_is_held_while_the_alerts_are_retired(self):
        self.subscribed()
        with mock.patch.object(db, "lock_setting", wraps=db.lock_setting) as lock:
            self.start(**{AERODATABOX_ENV: OTHER})
        self.assertIn(sk.AERODATABOX_KEY, [c.args[1] for c in lock.call_args_list])

    def test_an_unreachable_service_is_asked_once_however_many_alerts_there_are(self):
        self.subscribed()
        for n in range(3):
            self.c.orm.add(FlightAlert(flight_number=f"EX20{n}", date="2026-11-20", subscription_id=SUB_ID[:-1] + str(n + 2), made_through=flightalerts.RAPIDAPI))
        self.c.commit()
        with mock.patch.object(service.tls, "urlopen", side_effect=OSError("down")) as asked:
            self.start(**{AERODATABOX_ENV: OTHER})
        self.assertEqual(asked.call_count, 2)
        self.assertEqual((flightalerts._active(self.c), self.token()), ([], None))


class LeavingApiMarket(AlertsAtStart):

    def older(self, *idents) -> str:
        db.set_setting(self.c, sk.RETIRED_MARKET_KEY, MARKET_KEY)
        db.set_setting(self.c, sk.FLIGHT_ALERT_CREDITS, json.dumps({"left": 40, "at": FIRST_DAY.timestamp()}))
        for n, ident in enumerate(idents):
            self.c.orm.add(FlightAlert(flight_number=f"EX30{n}", date="2026-11-20", subscription_id=ident, subscribed_at=1.0, made_through=flightalerts.MARKET))
        self.c.commit()
        return flightalerts.token(self.c)

    def left(self) -> tuple:
        self.c.orm.expire_all()
        return (self.raw(sk.RETIRED_MARKET_KEY), self.token(), db.get_setting(self.c, sk.FLIGHT_ALERT_CREDITS), flightalerts._active(self.c, flightalerts.MARKET))

    def test_the_saved_key_cancels_its_alerts_at_api_market_once_and_is_deleted(self):
        token = self.older(SUB_ID, SUB_ID)
        with no_leaks(self, MARKET_KEY, API_KEY, token, sent_ok=True):
            logged = self.start()
        (method, path, body, headers), = self.market.calls
        self.assertEqual((method, path, body, headers["x-api-market-key"]), ("DELETE", f"{MARKET_PATH}/subscriptions/webhook/{SUB_ID}", None, MARKET_KEY))
        self.assertNotIn("x-rapidapi-key", headers)
        self.assertEqual(self.left(), (None, None, None, []))
        self.assertIn("API.Market key saved earlier was deleted; 2 subscription(s)", logged)
        self.market.calls.clear()
        self.assertEqual((self.start(), self.market.calls), (MOVE_AERODATABOX, []))
        self.assertEqual(service.Hosts().market, "https://prod.api.market/api/v1/aedbx/aerodatabox")

    def test_a_failure_neither_keeps_the_key_nor_blocks_the_start(self):
        second = SUB_ID[:-1] + "2"
        for code in (401, 429, 500):
            with self.subTest(code):
                self.older(SUB_ID, second)
                self.market.answers = {("DELETE", SUB_ID): (code, {}), ("DELETE", second): (code, {})}
                logged = self.start()
                self.assertEqual(self.left(), (None, None, None, []))
                self.assertIn("2 subscription(s) couldn’t be cancelled at API.Market", logged)
                self.c.orm.query(FlightAlert).delete()
        self.older(SUB_ID, second)
        with mock.patch.object(service.tls, "urlopen", side_effect=OSError("down")) as asked:
            self.start()
        self.assertEqual((asked.call_count, self.left()), (1, (None, None, None, [])))

    def test_a_key_that_cant_be_decrypted_or_is_already_gone_still_ends_its_alerts(self):
        for stored in ("enc:v1:gone", None):
            with self.subTest(stored):
                self.older(SUB_ID)
                self.c.execute(Setting.__table__.update().where(Setting.key == sk.RETIRED_MARKET_KEY).values(value=stored))
                self.c.commit()
                logged = self.start()
                self.assertEqual((self.left(), self.market.calls), ((None, None, None, []), []))
                self.assertIn("1 subscription(s) couldn’t be cancelled at API.Market", logged)
                self.c.orm.query(FlightAlert).delete()

    def test_a_restored_backup_that_brings_the_key_back_gets_the_same_and_rapidapis_alerts_never_go_to_api_market(self):
        self.older()
        old = json.loads(json.dumps(backup.export(self.c), default=str))
        self.start()
        self.subscribed()
        backup.restore(self.c, old)
        self.assertTrue(self.raw(sk.RETIRED_MARKET_KEY))
        self.market.calls.clear()
        self.start()
        self.assertEqual(self.cancelled(), [("rapidapi", API_KEY)])
        self.assertEqual(self.left(), (None, None, None, []))
        self.market.calls.clear()
        self.assertEqual(flightalerts.run(self.c, FIRST_DAY + timedelta(minutes=5)), 1)
        self.assertFalse(self.ended())

    def test_the_scheduled_round_leaves_api_markets_alerts_alone(self):
        self.older(SUB_ID)
        flightalerts.run(self.c, FIRST_DAY + timedelta(days=3))
        self.assertEqual(self.market.made("DELETE"), [])
        self.assertEqual(len(self.left()[3]), 1)

    def test_a_restore_doesnt_ask_for_the_retired_key(self):
        self.c.execute(Setting.__table__.insert().values(key=sk.RETIRED_MARKET_KEY, value="enc:v1:gone"))
        self.assertEqual(backup.unreadable_secrets(self.c), [])


class Settings(RouteCase):

    def setUp(self):
        super().setUp()
        with db.session() as conn:
            for key in (*NAMES, *MARKS.values(), *PAUSES.values(), sk.RETIRED_MARKET_KEY, sk.AERODATABOX_LIMIT, sk.FLIGHTAWARE_LIMIT, sk.FLIGHT_STATUS_ENV_ADOPTED):
                db.set_setting(conn, key, None)

    def rows(self) -> list[tuple]:
        with db.session() as conn:
            return [tuple(r) for r in conn.execute(select(Setting.key, Setting.value).order_by(Setting.key)).fetchall()]

    def test_the_replies_say_only_whether_there_is_a_key_and_never_what_it_is(self):
        with db.session() as conn:
            db.set_setting(conn, sk.AERODATABOX_KEY, SAVED[sk.AERODATABOX_KEY])
        with environment(**given(sk.FLIGHTAWARE_KEY)), no_leaks(self, *GIVEN.values(), *SAVED.values()):
            replies = [self.ok("ben", "GET", path) for path in PATHS.values()]
        self.assertEqual([r["has_key"] for r in replies], [True, True])
        for reply in replies:
            self.assertEqual(set(reply), {"has_key", "limit", "used", "month", "paused"})
        with environment():
            self.assertEqual(self.ok("ana", "GET", PATHS[sk.FLIGHTAWARE_KEY])["has_key"], False)
        for plain in (*GIVEN.values(), *SAVED.values()):
            self.assertNotIn(plain, json.dumps(replies))

    def test_nothing_in_the_api_can_store_or_delete_a_key(self):
        with db.session() as conn:
            for setting, saved in SAVED.items():
                db.set_setting(conn, setting, saved)
        for setting, path in PATHS.items():
            for field in ("key", "alerts_key", "remove_saved_key"):
                for value in (OTHER, "", None, "two words", True):
                    for env in ({}, given()):
                        before = self.rows()
                        with self.subTest(path=path, field=field, value=value, env=bool(env)), environment(**env), no_leaks(self, OTHER):
                            status, got = self.call("ana", "POST", path, {field: value, "limit": 33})
                            self.assertEqual(status, 400, got)
                            self.assertIn(NAMES[setting], got["error"])
                        self.assertEqual(self.rows(), before)

    def test_the_monthly_limit_is_still_saved_beside_a_supplied_key(self):
        with environment(**given()):
            for path in PATHS.values():
                got = self.ok("ana", "POST", path, {"limit": 55})
                self.assertEqual((got["limit"], got["has_key"]), (55, True))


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
        self.assertEqual(len(set(first)), 2)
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
