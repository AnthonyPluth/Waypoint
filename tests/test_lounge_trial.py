import contextlib
import io
import json
import os
import re
import subprocess
import sys
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from sqlalchemy import MetaData, delete, event, select, update

from tests.privacy import no_leaks
from tests.test_lounges import NOW, SEARX, Answer, leg, lounge, reply, turn_on
from tests.test_trips import Household
from waypoint import tls
from waypoint.domain import lounge_trial, lounges
from waypoint.providers import searxng, webpage
from waypoint.storage import db
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import Setting

ROOT = Path(__file__).resolve().parent.parent
OLLAMA = "http://ollama.home.example"
CANARIES = ("CANARY-AIRLINE-5521", "CONF7X2Q", "XX 98713", "Jane Doe", "Grandma Joan", "u-jane@example.com", "2026-12-08")
EARLIER = '{"airport": "from an earlier run"}\n'


class Web:
    def __init__(self, unreachable=(), nonsense=(), empty=(), results_file=None):
        self.unreachable, self.nonsense, self.empty, self.results_file = unreachable, nonsense, empty, results_file
        self.sent: list[tuple[str, str]] = []
        self.requests: list[tuple[str, dict[str, str], dict]] = []
        self.finished: list[int] = []

    def __call__(self, req, timeout, **kw):
        url = req.full_url
        self.requests.append((url, dict(req.header_items()), kw))
        if url.startswith(SEARX):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["q"][0]
            self.sent.append(("search", query))
            iata = next(code for code in lounge_trial.AIRPORTS if re.search(rf"\b{code}\b", query))
            if iata in self.unreachable:
                raise OSError("no route to host")
            return self.listed(iata, searxng.queries_for(iata).index(query))
        if url.startswith(OLLAMA):
            text = json.loads(req.data)["messages"][1]["content"]
            iata = text.split("\n", 1)[0].removeprefix("Airport: ")
            self.sent.append(("model", iata))
            if self.results_file:
                self.finished.append(len(self.results_file.read_text().splitlines()))
            return Answer({"message": {"content": "no list here" if iata in self.nonsense else reply(lounge("Made-up Club"))}})
        self.sent.append(("page", url))
        return Answer("" if url in self.empty else "<p>The Made-up Club is near gate B12.</p>", "text/html; charset=utf-8")

    @staticmethod
    def listed(iata, number):
        return Answer({"results": [{"title": "t", "url": url, "content": "s"} for url in (
            f"https://www.aa.com/{iata}/{number}", f"https://PRO.Delta.com/{iata}/{number}", f"https://loungereview.com./{iata}/{number}",
            f"https://notdelta.com/{iata}/{number}", f"https://delta.com.example.org/{iata}/{number}")]})

    def of(self, kind):
        return [what for each, what in self.sent if each == kind]


class SkippedSiteTests(unittest.TestCase):
    def test_a_skipped_site_and_its_subdomains_are_skipped_however_the_address_is_written(self):
        for site in lounge_trial.SKIPPED_SITES:
            for url in (f"https://{site}/x", f"https://www.{site}/x", f"https://a.b.{site}", f"https://{site.upper()}/x", f"https://{site}.:443/x"):
                with self.subTest(url=url):
                    self.assertTrue(lounge_trial.skipped(url))

    def test_a_lookalike_is_not_skipped(self):
        for url in ("https://notdelta.com/x", "https://delta.com.example.org/x", "https://example.org/delta.com", "https://delta.community/x",
                    "https://aa.co/x", *lounge_trial.AIRPORT_PAGES.values()):
            with self.subTest(url=url):
                self.assertFalse(lounge_trial.skipped(url))


class OutcomeTests(unittest.TestCase):
    def test_the_progress_line_counts_the_lounges_or_names_the_failure(self):
        def row(**extra):
            return {"airport": "BNA", "method": "search", "model": "m", "seconds": 1, **extra}

        self.assertEqual([lounge_trial.outcome(row(lounges=[lounge()] * n)) for n in (0, 1, 2)], ["0 lounges", "1 lounge", "2 lounges"])
        self.assertEqual(lounge_trial.outcome(row(failed="ai")), "failed (ai)")


class NotPartOfTheAppTests(unittest.TestCase):
    def test_nothing_in_the_app_names_the_trial(self):
        sources = [*(ROOT / "waypoint").rglob("*.py"), ROOT / "run.py", ROOT / "with_secrets.py", ROOT / "Dockerfile", ROOT / "docker-compose.yml"]
        self.assertGreater(len(sources), 100)
        self.assertEqual([str(p) for p in sources if p.name != "lounge_trial.py" and re.search(r"lounge[_-]trial", p.read_text())], [])

    def test_it_runs_as_a_module_and_refuses_another_airport_with_a_plain_message(self):
        done = subprocess.run([sys.executable, "-m", "waypoint.domain.lounge_trial", "ZZZ"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual(done.stderr, "The lounge trial reads only these airports: ATL, DFW, DEN, ORD, LAX, JFK, LAS, SEA, SAN, BNA. Nothing was read.\n")


class TrialTests(Household):

    def setUp(self):
        super().setUp()
        turn_on(self.c)
        self.file = Path(os.environ["WAYPOINT_DATA"]) / "lounge-trial.jsonl"
        self.web = Web()

    def run_trial(self, *codes, web=None):
        out = io.StringIO()
        with mock.patch.object(tls, "urlopen", web or self.web), contextlib.redirect_stdout(out):
            lounge_trial.main(list(codes))
        return out.getvalue().splitlines()

    def refused(self, *codes):
        with mock.patch.object(tls, "urlopen", self.web), self.assertRaises(SystemExit) as stopped:
            lounge_trial.main(list(codes))
        self.assertEqual(self.web.requests, [])
        self.assertIsInstance(stopped.exception.code, str)
        return stopped.exception.code

    def rows(self):
        return [json.loads(line) for line in self.file.read_text().splitlines()]

    def everything(self):
        found = {}
        with db.engine(self.path).connect() as conn:
            meta = MetaData()
            meta.reflect(conn)
            for table in meta.sorted_tables:
                found[table.name] = sorted(repr(tuple(row)) for row in conn.execute(select(table)))
        return found

    def test_all_ten_airports_are_searched_then_the_five_with_a_page_of_their_own_are_read_from_it(self):
        said = self.run_trial()
        searched = [("search", iata) for iata in ("ATL", "DFW", "DEN", "ORD", "LAX", "JFK", "LAS", "SEA", "SAN", "BNA")]
        self.assertEqual([(r["method"], r["airport"]) for r in self.rows()], searched + [("airport page", iata) for iata in ("DFW", "DEN", "ORD", "SEA", "SAN")])
        self.assertEqual(self.web.of("search"), [q for _, iata in searched for q in searxng.queries_for(iata)])
        first = self.rows()[0]
        self.assertEqual(first, {"airport": "ATL", "method": "search", "model": "llama3.1", "seconds": first["seconds"], "lounges": [lounge("Made-up Club")],
                                 "sources": first["sources"], "connected_terminals": None})
        self.assertIsInstance(first["seconds"], int)
        self.assertEqual(said, [f"{n} of 15: {r['airport']}, {r['method']}: 1 lounge in {r['seconds']} s" for n, r in enumerate(self.rows(), 1)]
                         + [f"The readings are in {self.file}"])

    def test_a_skipped_site_is_never_fetched_or_read_and_a_lookalike_is(self):
        self.run_trial()
        fetched = self.web.of("page")
        self.assertEqual([url for url in fetched if lounge_trial.skipped(url)], [])
        self.assertEqual([u for u in fetched if "/BNA/" in u][:3], ["https://notdelta.com/BNA/0", "https://delta.com.example.org/BNA/0", "https://notdelta.com/BNA/1"])
        for row in self.rows():
            self.assertTrue(row["sources"])
            self.assertEqual([url for url in row["sources"] if lounge_trial.skipped(url)], [])

    def test_an_airport_page_pass_makes_no_search_and_fetches_only_that_page(self):
        self.assertEqual(set(lounge_trial.AIRPORT_PAGES), {"DFW", "DEN", "ORD", "SEA", "SAN"})
        for iata, page in lounge_trial.AIRPORT_PAGES.items():
            with self.subTest(iata=iata):
                web = Web()
                self.run_trial(iata, web=web)
                after_the_search_pass = web.sent[web.sent.index(("model", iata)) + 1:]
                self.assertEqual(after_the_search_pass, [("page", page), ("model", iata)])
                self.assertEqual(self.rows()[1]["sources"], [page])

    def test_pages_are_fetched_from_public_addresses_only_with_nothing_attached(self):
        self.run_trial("DFW")
        pages = [each for each in self.web.requests if each[0].startswith("https://")]
        self.assertIn(lounge_trial.AIRPORT_PAGES["DFW"], [url for url, _, _ in pages])
        for _, headers, options in pages:
            self.assertEqual((headers, options["public_only"]), ({"Accept": "text/html, text/plain;q=0.8", "User-agent": webpage.USER_AGENT}, True))

    def test_only_the_airports_asked_for_are_read_once_each_in_any_case(self):
        self.run_trial("bna", "SAN", "BNA")
        self.assertEqual([(r["method"], r["airport"]) for r in self.rows()], [("search", "BNA"), ("search", "SAN"), ("airport page", "SAN")])

    def test_an_airport_outside_the_ten_is_refused_before_anything_is_sent(self):
        self.file.write_text(EARLIER)
        for codes in (("MIA",), ("DFW", "MIA"), ("",), ("DFW ",), ("--help",), ("lounges at DFW",)):
            with self.subTest(codes=codes):
                self.assertEqual(self.refused(*codes), "The lounge trial reads only these airports: ATL, DFW, DEN, ORD, LAX, JFK, LAS, SEA, SAN, BNA. Nothing was read.")
        self.assertEqual(self.file.read_text(), EARLIER)

    def test_a_missing_setting_stops_it_before_anything_is_sent_and_keeps_an_earlier_file(self):
        self.file.write_text(EARLIER)
        for missing in (sk.AI_OLLAMA_URL, sk.AI_OLLAMA_MODEL, sk.LOUNGES_SEARXNG_URL):
            with self.subTest(missing=missing):
                turn_on(self.c)
                self.c.execute(delete(Setting).where(Setting.key == missing))
                self.c.commit()
                self.assertEqual(self.refused(), f"The lounge trial can’t run. {sk.SUPPLIED_BY[missing]} isn’t set. Nothing was read.")
        self.assertEqual(self.file.read_text(), EARLIER)

    def test_the_demos_made_up_searxng_address_stops_it_before_anything_is_sent_and_keeps_an_earlier_file(self):
        self.file.write_text(EARLIER)
        turn_on(self.c, address="http://searxng.home.invalid")
        for codes in ((), ("SAN",)):
            with self.subTest(codes=codes):
                self.assertEqual(self.refused(*codes), "The SearXNG address is the demo’s made-up one. Nothing was read.")
        self.assertEqual(self.file.read_text(), EARLIER)

    def test_a_variable_that_is_not_usable_stops_it_even_with_a_saved_value_and_is_named_without_its_value(self):
        bad = {"WAYPOINT_OLLAMA_URL": "canary-host.example:1234", "WAYPOINT_OLLAMA_MODEL": "canary model", "WAYPOINT_SEARXNG_URL": "http://me:canary@searxng.example"}
        for name, problem in (("WAYPOINT_OLLAMA_URL", "isn’t a usable web address"), ("WAYPOINT_OLLAMA_MODEL", "isn’t a usable model name"),
                              ("WAYPOINT_SEARXNG_URL", "isn’t a usable web address")):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: bad[name]}):
                self.assertEqual(self.refused(), f"The lounge trial can’t run. {name} {problem}. Nothing was read.")
        self.c.execute(delete(Setting))
        self.c.commit()
        with mock.patch.dict(os.environ, {"WAYPOINT_OLLAMA_URL": bad["WAYPOINT_OLLAMA_URL"]}):
            self.assertEqual(self.refused(), "The lounge trial can’t run. WAYPOINT_OLLAMA_URL isn’t a usable web address. WAYPOINT_OLLAMA_MODEL isn’t set. "
                                             "WAYPOINT_SEARXNG_URL isn’t set. Nothing was read.")

    def test_the_servers_variables_are_used_and_never_the_saved_values(self):
        turn_on(self.c, address="http://searxng-saved.example")
        self.c.execute(update(Setting).where(Setting.key == sk.AI_OLLAMA_URL).values(value="http://ollama-saved.example"))
        self.c.commit()
        with mock.patch.dict(os.environ, {"WAYPOINT_OLLAMA_URL": OLLAMA, "WAYPOINT_OLLAMA_MODEL": "given-model", "WAYPOINT_SEARXNG_URL": SEARX}):
            self.run_trial("SAN")
        self.assertEqual([url for url, _, _ in self.web.requests if "saved" in url], [])
        self.assertEqual((len(self.web.of("search")), self.web.of("model")), (8, ["SAN", "SAN"]))
        self.assertEqual({row["model"] for row in self.rows()}, {"given-model"})

    def test_no_address_is_printed_or_written_whether_a_reading_works_or_fails(self):
        self.c.execute(delete(Setting))
        self.c.commit()

        def broken(req, timeout, **kw):
            raise OSError(f"no route to {req.full_url}")

        given = {"WAYPOINT_OLLAMA_URL": OLLAMA, "WAYPOINT_OLLAMA_MODEL": "given-model", "WAYPOINT_SEARXNG_URL": SEARX}
        for web in (self.web, Web(unreachable=("SAN",), nonsense=("BNA",)), broken):
            complaints = io.StringIO()
            with self.subTest(web=web), mock.patch.dict(os.environ, given), contextlib.redirect_stderr(complaints):
                said = "\n".join([*self.run_trial("SAN", "BNA", web=web), complaints.getvalue(), self.file.read_text()])
                self.assertEqual(len(self.rows()), 3)
                self.assertEqual([private for private in ("ollama.home.example", "searxng.home.example") if private in said], [])

    def test_a_folder_it_cannot_write_to_stops_it_before_anything_is_sent(self):
        in_the_way = self.file.with_name("in-the-way")
        in_the_way.write_text("")
        with mock.patch.dict(os.environ, {"WAYPOINT_DATA": str(in_the_way / "data")}):
            self.assertEqual(self.refused(), "The lounge trial can’t write lounge-trial.jsonl in Waypoint’s data folder (Not a directory). Nothing was read.")
        with mock.patch("builtins.open", side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(self.refused(), "The lounge trial can’t write lounge-trial.jsonl in Waypoint’s data folder (Permission denied). Nothing was read.")

    def test_a_failed_reading_is_recorded_with_its_kind_and_the_run_carries_on(self):
        web = Web(unreachable=("DFW",), nonsense=("ORD",), empty=(lounge_trial.AIRPORT_PAGES["SAN"],))
        said = self.run_trial("DFW", "ORD", "SAN", web=web)
        self.assertEqual([(r["airport"], r["method"], r.get("failed"), "lounges" in r) for r in self.rows()], [
            ("DFW", "search", "unreachable", False), ("ORD", "search", "unusable", False), ("SAN", "search", None, True),
            ("DFW", "airport page", None, True), ("ORD", "airport page", "unusable", False), ("SAN", "airport page", "no_pages", False)])
        self.assertRegex(said[0], r"^1 of 6: DFW, search: failed \(unreachable\) in \d+ s$")
        self.assertEqual(len(said), 7)

    def test_each_reading_is_in_the_file_before_the_next_one_starts(self):
        web = Web(results_file=self.file)
        self.run_trial("DFW", "BNA", web=web)
        self.assertEqual(web.finished, [0, 1, 2])
        self.assertEqual(len(self.rows()), 3)

    def test_a_run_replaces_the_file_of_an_earlier_one_even_one_still_writing(self):
        with self.file.open("w") as earlier:
            earlier.write(EARLIER)
            earlier.flush()
            self.run_trial("BNA")
            earlier.write(EARLIER)
        self.assertEqual([(r["airport"], r["method"]) for r in self.rows()], [("BNA", "search")])

    def test_it_changes_nothing_in_the_database_and_reads_only_the_three_settings(self):
        self.add(self.jane, leg("ORD", "LAX", 8), None, self.on(self.jane.person_id))
        lounges._save(self.c, "ORD", NOW, [lounge("Stored Club")], ["https://example.com/stored"])
        self.c.commit()
        before = self.everything()
        self.assertTrue(before["segments"] and before["trips"] and before["settings"] and before["airport_lounges"])
        asked = []

        def note(_conn, _cursor, statement, parameters, _context, _many):
            asked.append((statement, parameters))

        engine = db.engine(self.path)
        event.listen(engine, "before_cursor_execute", note)
        try:
            self.run_trial()
        finally:
            event.remove(engine, "before_cursor_execute", note)
        self.assertEqual(self.everything(), before)
        self.assertTrue(asked)
        self.assertEqual({tuple(re.findall(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+(\S+)", statement)) for statement, _ in asked}, {("settings",)})
        self.assertEqual({value for _, values in asked for value in values.values()}, {sk.AI_OLLAMA_URL, sk.AI_OLLAMA_MODEL, sk.LOUNGES_SEARXNG_URL})

    def test_nothing_of_a_trip_or_a_person_is_sent_printed_or_written(self):
        self.add(self.jane, leg("ORD", "LAX", 8, details={"flight_number": "XX 98713"}, confirmation="CONF7X2Q", provider="CANARY-AIRLINE-5521"), None,
                 self.on(self.jane.person_id, self.joan))
        with mock.patch.object(tls, "urlopen", self.web), no_leaks(self, *CANARIES):
            lounge_trial.main([])
        self.assertEqual(len(self.rows()), 15)
        written = self.file.read_text()
        for private in (*CANARIES, SEARX, OLLAMA):
            self.assertNotIn(private, written)


if __name__ == "__main__":
    unittest.main()
