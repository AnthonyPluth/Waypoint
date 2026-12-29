import json
import os
import unittest
from unittest import mock

from sqlalchemy import select

from tests.privacy import no_leaks
from tests.shared import DbCase
from tests.test_trips import RouteCase
from waypoint import monitoring
from waypoint.domain import demo, lounges, ownservers
from waypoint.domain.mail import ai, autoask
from waypoint.server import handler, jobs, routes
from waypoint.storage import backup, db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import Setting

NAMES = {sk.AI_OLLAMA_URL: "WAYPOINT_OLLAMA_URL", sk.AI_OLLAMA_MODEL: "WAYPOINT_OLLAMA_MODEL", sk.LOUNGES_SEARXNG_URL: "WAYPOINT_SEARXNG_URL"}
URL_ENV, MODEL_ENV, SEARXNG_ENV = NAMES.values()
SAVED = {sk.AI_OLLAMA_URL: "http://ollama-saved-31c0.example:11434", sk.AI_OLLAMA_MODEL: "model-saved-42d1", sk.LOUNGES_SEARXNG_URL: "http://searxng-saved-53e2.example:8080"}
GIVEN = {sk.AI_OLLAMA_URL: "http://ollama-given-64f3.example:11434", sk.AI_OLLAMA_MODEL: "model-given-75a4", sk.LOUNGES_SEARXNG_URL: "http://searxng-given-86b5.example:8080"}
BAD_ADDRESSES = ("ollama-bad-97c6.example:11434", "ftp://ollama-bad-97c6.example", "http://ollama-bad-97c6.example/?key=1", "http://ollama-bad-97c6.example/#home",
                 "http://someone:hunter2-97c6@ollama-bad-97c6.example", "http://ollama-bad-97c6.example:99999", '"http://ollama-bad-97c6.example"',
                 "http://ollama-bad-97c6 .example", "http://ollama-bad-97c6.example/a\tb", "http://ollama-bad-97c6.example/" + "a" * 200)
BAD_MODELS = ("model-bad 97c6", '"model-bad-97c6"', "model-bad-97c6" + "x" * 100)
BAD = {sk.AI_OLLAMA_URL: BAD_ADDRESSES, sk.AI_OLLAMA_MODEL: BAD_MODELS, sk.LOUNGES_SEARXNG_URL: BAD_ADDRESSES}
CANARIES = (*SAVED.values(), *GIVEN.values(), "-saved-", "-given-", "ollama-bad", "model-bad", "hunter2-")


def environment(**env):
    return mock.patch.dict(os.environ, {**dict.fromkeys(NAMES.values(), ""), **env})


def given(*settings) -> dict[str, str]:
    return {NAMES[s]: GIVEN[s] for s in settings or NAMES}


def in_use(conn) -> dict[str, str | None]:
    return {setting: ai.on_server(conn, setting).value for setting in NAMES}


class Servers(DbCase):

    def save(self, *settings):
        for setting in settings or SAVED:
            db.set_setting(self.c, setting, SAVED[setting])
        self.c.commit()

    def raw(self, *settings) -> dict[str, str | None]:
        found = dict(self.c.execute(select(Setting.key, Setting.value).where(Setting.key.in_(list(NAMES)))).fetchall())
        return {s: found.get(s) for s in settings or NAMES}

    def start(self, **env) -> list[str]:
        with environment(**env), mock.patch.object(monitoring, "log") as log:
            ownservers.take_supplied(self.c)
        return [str(c.args[0]) for c in log.call_args_list]


class Precedence(Servers):

    def test_a_variable_wins_over_the_saved_value_for_each_setting(self):
        self.save()
        for setting, name in NAMES.items():
            with self.subTest(name), environment(**{name: f"  {GIVEN[setting]}\n"}):
                self.assertEqual(in_use(self.c), {**SAVED, setting: GIVEN[setting]})

    def test_the_mail_scan_and_the_lounges_get_what_is_in_use(self):
        self.save()
        for env, model, url, searxng in (({}, SAVED[sk.AI_OLLAMA_MODEL], SAVED[sk.AI_OLLAMA_URL], SAVED[sk.LOUNGES_SEARXNG_URL]),
                                         (given(), GIVEN[sk.AI_OLLAMA_MODEL], GIVEN[sk.AI_OLLAMA_URL], GIVEN[sk.LOUNGES_SEARXNG_URL]),
                                         (given(sk.AI_OLLAMA_URL), SAVED[sk.AI_OLLAMA_MODEL], GIVEN[sk.AI_OLLAMA_URL], SAVED[sk.LOUNGES_SEARXNG_URL])):
            with self.subTest(env), environment(**env):
                self.assertEqual(ai.mail_config(self.c), ai.Config(model, url))
                self.assertEqual(lounges.ready(self.c), (ai.Config(model, url), searxng))
                self.assertTrue(autoask.active(self.c))

    def test_variables_alone_turn_it_on_and_a_trailing_slash_is_dropped(self):
        with environment(**{**given(), URL_ENV: GIVEN[sk.AI_OLLAMA_URL] + "/", SEARXNG_ENV: GIVEN[sk.LOUNGES_SEARXNG_URL] + "/"}):
            self.assertEqual(in_use(self.c), GIVEN)
            self.assertTrue(lounges.settings(self.c)["enabled"])

    def test_an_empty_or_blank_variable_counts_as_unset(self):
        for blank in ("", "   ", "\n"):
            with self.subTest(repr(blank)), environment(**dict.fromkeys(NAMES.values(), blank)):
                self.assertEqual(in_use(self.c), dict.fromkeys(NAMES))
                self.assertIsNone(ai.mail_config(self.c))
        self.save()
        for blank in ("", "   ", "\n"):
            with self.subTest(repr(blank)), environment(**dict.fromkeys(NAMES.values(), blank)):
                self.assertEqual(in_use(self.c), SAVED)

    def test_an_address_without_a_model_or_a_model_without_an_address_is_off_and_the_other_one_is_named(self):
        for present, absent in ((sk.AI_OLLAMA_URL, MODEL_ENV), (sk.AI_OLLAMA_MODEL, URL_ENV)):
            with self.subTest(present), environment(**given(present, sk.LOUNGES_SEARXNG_URL)):
                self.assertIsNone(ai.mail_config(self.c))
                self.assertIsNone(lounges.ready(self.c))
                self.assertEqual(ownservers.gaps(self.c, ownservers.AI), {"missing": [absent], "invalid": []})
                self.assertEqual(lounges.settings(self.c)["missing"], [absent])

    def test_with_nothing_set_every_variable_is_named(self):
        with environment():
            self.assertEqual(ownservers.gaps(self.c, ownservers.AI), {"missing": [URL_ENV, MODEL_ENV], "invalid": []})
            self.assertEqual(ownservers.gaps(self.c, ownservers.LOUNGES), {"missing": [URL_ENV, MODEL_ENV, SEARXNG_ENV], "invalid": []})
        self.save()
        with environment():
            self.assertEqual(ownservers.gaps(self.c, ownservers.LOUNGES), {"missing": [], "invalid": []})


class Invalid(Servers):

    def test_an_unusable_variable_never_falls_back_to_the_saved_value(self):
        self.save()
        for setting, values in BAD.items():
            for value in values:
                with self.subTest(NAMES[setting], value=value[:40]), environment(**{NAMES[setting]: value}):
                    self.assertEqual(in_use(self.c), {**SAVED, setting: None})
                    self.assertIsNone(lounges.ready(self.c))
                    self.assertEqual(ai.mail_config(self.c) is None, setting != sk.LOUNGES_SEARXNG_URL)

    def test_it_is_named_with_what_is_wrong_and_without_its_value(self):
        self.save()
        for setting, values in BAD.items():
            for value in values:
                with self.subTest(NAMES[setting], value=value[:40]), environment(**{NAMES[setting]: value}):
                    found = ownservers.gaps(self.c, ownservers.LOUNGES)
                    self.assertEqual(found["missing"], [])
                    [one] = found["invalid"]
                    self.assertEqual(one["variable"], NAMES[setting])
                    limit, _, rule = ai.RULES[setting]
                    self.assertEqual(one["problem"], f"is too long (at most {limit} characters)" if len(value) > limit else rule)
                    self.assertFalse([c for c in CANARIES if c in one["problem"]])

    def test_every_start_says_so_keeps_the_saved_copy_and_never_prints_a_value(self):
        self.save()
        for setting, values in BAD.items():
            for value in values:
                with self.subTest(NAMES[setting], value=value[:40]):
                    for _ in range(2):
                        with no_leaks(self, *CANARIES[:6], "ollama-bad", "model-bad", "hunter2-97c6"), environment(**{NAMES[setting]: value}):
                            ownservers.take_supplied(self.c)
                        lines = [line for line in self.start(**{NAMES[setting]: value}) if line.startswith("Warning: ")]
                        self.assertEqual(len(lines), 1, lines)
                        self.assertIn(f"off: {NAMES[setting]} ", lines[0])
                        self.assertIn("is kept but not used", lines[0])
                        self.assertIn("airport lounges are" if setting == sk.LOUNGES_SEARXNG_URL else "AI is", lines[0])
                    self.assertEqual(self.raw(), SAVED)

    def test_with_nothing_saved_the_line_says_nothing_about_a_copy(self):
        [line] = self.start(**{URL_ENV: BAD_ADDRESSES[0]})
        self.assertEqual(line, "Warning: AI is off: WAYPOINT_OLLAMA_URL must be a web address, such as http://ollama.local:11434, with no sign-in in it. "
                               "Correct it on the server and restart.")

    def test_one_missing_and_one_unusable_are_both_named(self):
        with environment(**{URL_ENV: BAD_ADDRESSES[0]}):
            found = ownservers.gaps(self.c, ownservers.AI)
        self.assertEqual((found["missing"], [i["variable"] for i in found["invalid"]]), ([MODEL_ENV], [URL_ENV]))


class AtStart(Servers):

    def test_the_saved_copy_is_deleted_once_and_the_log_says_so_without_the_value(self):
        self.save()
        with no_leaks(self, *CANARIES[:6]), environment(**given()):
            ownservers.take_supplied(self.c)
        self.assertEqual(self.raw(), dict.fromkeys(NAMES))
        self.save()
        self.assertEqual(self.start(**given()), [f"{NAMES[s]} is set, so the {ownservers.NAMES[s]} saved in Waypoint was deleted." for s in NAMES])
        self.assertEqual(self.start(**given()), [])
        rows = {r[0]: r[1] for r in backup.export(self.c)["tables"]["settings"]["rows"]}
        self.assertEqual({rows.get(s) for s in NAMES}, {None})
        with environment(**given()):
            self.assertEqual(in_use(self.c), GIVEN)

    def test_only_the_copy_of_the_variable_that_is_set_is_deleted(self):
        for setting in NAMES:
            with self.subTest(setting):
                self.save()
                lines = self.start(**given(setting))
                self.assertEqual(self.raw(), {**SAVED, setting: None})
                self.assertEqual([name for name in NAMES.values() for line in lines if name in line and "was deleted" in line], [NAMES[setting]])

    def test_each_start_names_the_variable_of_each_saved_value_in_use_and_changes_nothing(self):
        self.save()
        for _ in range(2):
            with no_leaks(self, *CANARIES[:6]), environment():
                ownservers.take_supplied(self.c)
            self.assertEqual(self.start(), [
                f"Waypoint uses the {ownservers.NAMES[s]} saved in it by an earlier version. Set {NAMES[s]} to it on the server and restart: "
                "Waypoint then deletes its saved copy." for s in NAMES])
            self.assertEqual(self.raw(), SAVED)
            with environment():
                self.assertEqual(in_use(self.c), SAVED)

    def test_a_saved_value_that_nothing_uses_is_not_mentioned(self):
        self.save(sk.AI_OLLAMA_MODEL, sk.LOUNGES_SEARXNG_URL)
        self.assertEqual(self.start(), [])
        self.save(sk.AI_OLLAMA_URL)
        db.set_setting(self.c, sk.LOUNGES_SEARXNG_URL, None)
        self.assertEqual([name for line in self.start() for name in NAMES.values() if name in line], [URL_ENV, MODEL_ENV])

    def test_ai_is_turned_off_for_good_by_setting_the_variables_and_then_removing_them(self):
        self.save()
        self.start(**given())
        self.assertEqual(self.start(), [])
        with environment():
            self.assertIsNone(ai.mail_config(self.c))
            self.assertFalse(lounges.settings(self.c)["enabled"])

    def test_a_restored_backup_brings_copies_back_that_never_win_and_go_at_the_next_start(self):
        self.save()
        old = json.loads(json.dumps(backup.export(self.c), default=str))
        self.start(**given())
        backup.restore(self.c, old)
        self.assertEqual(self.raw(), SAVED)
        with environment(**given()):
            self.assertEqual(in_use(self.c), GIVEN)
        with environment(**{URL_ENV: BAD_ADDRESSES[0]}):
            self.assertIsNone(ai.mail_config(self.c))
        with environment():
            self.assertEqual(in_use(self.c), SAVED)
        self.start(**given())
        self.assertEqual(self.raw(), dict.fromkeys(NAMES))

    def test_starting_the_server_deletes_the_copies(self):
        self.save()
        with mock.patch.object(handler, "Server"), mock.patch.object(handler.jobs, "start"), mock.patch.object(handler.db, "init"), \
                mock.patch.object(handler.db, "session", lambda real=db.session: real(self.path)), mock.patch.object(handler.monitoring, "log"), \
                environment(**given(sk.AI_OLLAMA_URL)):
            handler.serve()
        self.assertEqual(self.raw(), {**SAVED, sk.AI_OLLAMA_URL: None})

    def test_a_problem_with_one_leaves_it_for_the_next_start_and_the_others_go_on(self):
        self.save()
        real = db.set_setting

        def failing(conn, key, value):
            if key == sk.AI_OLLAMA_URL:
                raise RuntimeError(f"boom {SAVED[key]}")
            real(conn, key, value)
        with mock.patch.object(ownservers.db, "set_setting", failing), no_leaks(self, *CANARIES[:6]), environment(**given()):
            ownservers.take_supplied(self.c)
        self.assertEqual(self.raw(), {**dict.fromkeys(NAMES), sk.AI_OLLAMA_URL: SAVED[sk.AI_OLLAMA_URL]})
        self.start(**given())
        self.assertEqual(self.raw(), dict.fromkeys(NAMES))


class Demo(Servers):

    def test_the_demos_made_up_values_work_and_are_not_mentioned(self):
        with environment():
            demo._lounges(self.c)
            self.c.commit()
            self.assertEqual(in_use(self.c), ownservers.DEMO)
            self.assertTrue(lounges.settings(self.c)["enabled"])
            self.assertEqual(ai.mail_config(self.c), ai.Config("demo-model", "http://ollama.home.invalid"))
        self.assertEqual(self.start(), [])
        self.assertEqual(self.raw(), ownservers.DEMO)

    def test_the_servers_variables_win_over_them(self):
        demo._lounges(self.c)
        self.c.commit()
        with environment(**given()):
            self.assertEqual(in_use(self.c), GIVEN)


class Scrubbed(unittest.TestCase):

    def test_an_address_or_a_model_that_reaches_the_log_is_blanked(self):
        for setting, name in NAMES.items():
            for value in (GIVEN[setting], GIVEN[setting] + "/"):
                with self.subTest(name), mock.patch.dict(os.environ, {name: value}):
                    self.assertEqual(monitoring.scrub(f"could not reach {GIVEN[setting]} just now"), "could not reach [Filtered] just now")


class SettingsRoutes(RouteCase):

    def setUp(self):
        super().setUp()
        self.reset()
        self.addCleanup(self.reset)

    def reset(self):
        with db.session() as conn:
            for key in (*NAMES, sk.LOUNGES_NETWORKS):
                db.set_setting(conn, key, None)

    def test_the_ai_settings_say_on_with_the_model_or_what_to_set_or_what_is_wrong(self):
        for env, reply in (({}, {"model": None, "missing": [URL_ENV, MODEL_ENV], "invalid": []}),
                           (given(sk.AI_OLLAMA_URL), {"model": None, "missing": [MODEL_ENV], "invalid": []}),
                           (given(sk.AI_OLLAMA_MODEL), {"model": None, "missing": [URL_ENV], "invalid": []}),
                           (given(), {"model": GIVEN[sk.AI_OLLAMA_MODEL], "missing": [], "invalid": []}),
                           ({**given(), URL_ENV: BAD_ADDRESSES[4]},
                            {"model": None, "missing": [], "invalid": [{"variable": URL_ENV, "problem": "must be a web address, such as http://ollama.local:11434, with no sign-in in it"}]}),
                           ({**given(), MODEL_ENV: BAD_MODELS[0]},
                            {"model": None, "missing": [], "invalid": [{"variable": MODEL_ENV, "problem": "must be a model’s name, such as llama3.1, with no spaces or quotes"}]})):
            with self.subTest(env), environment(**env):
                self.assertEqual(self.ok("ana", "GET", "/api/ai"), reply)
                self.assertIs(self.ok("ana", "GET", "/api/state")["ai"], reply["model"] is not None)

    def test_a_value_saved_by_an_earlier_version_reads_as_on_and_its_address_is_never_in_a_reply(self):
        with db.session() as conn:
            for setting, value in SAVED.items():
                db.set_setting(conn, setting, value)
        with environment():
            self.assertEqual(self.ok("ana", "GET", "/api/ai"), {"model": SAVED[sk.AI_OLLAMA_MODEL], "missing": [], "invalid": []})
            got = self.ok("ana", "GET", "/api/lounge-settings")
        self.assertEqual(got, {"enabled": True, "missing": [], "invalid": [], "known": list(lounges.NETWORKS), "networks": []})

    def test_nothing_in_the_api_can_save_an_address_or_a_model(self):
        self.assertEqual([m for m, path, *_ in routes.ROUTES if path == "/api/ai"], ["GET"])
        status, _ = self.call("ana", "POST", "/api/ai", {"ollama_url": GIVEN[sk.AI_OLLAMA_URL], "ollama_model": GIVEN[sk.AI_OLLAMA_MODEL]})
        self.assertGreaterEqual(status, 400)
        for body in ({"searxng_url": GIVEN[sk.LOUNGES_SEARXNG_URL]}, {"searxng_url": ""}, {"searxng_url": None},
                     {"searxng_url": GIVEN[sk.LOUNGES_SEARXNG_URL], "networks": ["Priority Pass"]}):
            with self.subTest(body), no_leaks(self, *CANARIES[:6]):
                status, got = self.call("ana", "POST", "/api/lounge-settings", body)
                self.assertEqual((status, got), (400, {"error": "Waypoint doesn’t take the SearXNG address here any more: set WAYPOINT_SEARXNG_URL on the server, "
                                                                "then restart Waypoint."}))
        with db.session() as conn:
            self.assertEqual([db.get_setting(conn, key) for key in (*NAMES, sk.LOUNGES_NETWORKS)], [None] * 4)

    def test_what_needs_an_address_names_the_variables_to_set(self):
        with environment(), mock.patch.object(jobs, "refresh_lounges_now") as start:
            status, got = self.call("ana", "POST", "/api/lounges/refresh", {})
        self.assertEqual((status, [name for name in NAMES.values() if name in got["error"]]), (400, list(NAMES.values())))
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
