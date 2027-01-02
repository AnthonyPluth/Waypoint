import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("user_feature_map", ROOT / "tools" / "user_feature_map.py")
assert _spec and _spec.loader
ufm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ufm)

NAV = '''export const NAV: NavItem[] = [
  { page: "upcoming", label: "Upcoming", icon: PlaneTakeoff },
  { page: "trips", label: "Trips", icon: Luggage },
  { page: "settings", label: "Settings", icon: Settings },
];

const TAB_PAGES = ["upcoming", "trips"];
const MORE_PAGES = ["settings"];
const INSIDE: Record<string, string> = { trip: "trips", design: "settings" };
'''
FLOW = {"name": "trip-edit", "page": "trips", "viewports": ["desktop", "phone"], "host": "localhost", "steps": [
    {"goto": "#trips"}, {"goto": "#settings/offline"}, {"fake_labels": "Japan"},
    {"click": "button[aria-label^='Edit Harbour Hotel']"},
    {"click_if_present": "[role=dialog] button:text-is('Cancel')"},
    {"expect_text": {"selector": "body", "text": "Harbour Hotel"}}]}


class Reading(unittest.TestCase):
    def test_pages_and_nav_come_from_the_code(self):
        self.assertEqual(ufm.exported_list('export const PAGES = ["upcoming", "trips"];', "PAGES"), ["upcoming", "trips"])
        self.assertEqual(ufm.exported_list("", "PAGES"), [])
        self.assertEqual(ufm.nav_labels(NAV), {"upcoming": "Upcoming", "trips": "Trips", "settings": "Settings"})
        self.assertEqual(ufm.nav_list(NAV, "TAB_PAGES"), ["upcoming", "trips"])
        self.assertEqual(ufm.nav_list(NAV, "MORE_PAGES"), ["settings"])
        self.assertEqual(ufm.nav_inside(NAV), {"trip": "trips", "design": "settings"})

    def test_a_flow_is_summed_up_by_what_it_visits_touches_expects_and_fakes(self):
        self.assertEqual(ufm.summary(FLOW, "#trips"), {"goes to": ["#settings/offline"], "touches": ["Edit Harbour Hotel", "Cancel"],
                                                       "expects to see": ["Harbour Hotel"], "fakes": ["fake_labels"]})
        self.assertEqual(ufm.widths(FLOW), ["phone", "desktop"])

    def test_both_quote_styles_are_read(self):
        self.assertEqual(ufm.quoted("button[aria-label^=\"Details for \"]"), ["Details for "])
        self.assertEqual(ufm.quoted("button:has-text(\"Add a booking\")"), ["Add a booking"])
        self.assertEqual(ufm.quoted("button:text-is('Save')"), ["Save"])

    def test_reach_differs_for_a_tab_a_more_page_a_page_inside_another_and_the_assistant_page(self):
        labels, tabs, more, inside = ufm.nav_labels(NAV), ["upcoming", "trips"], ["settings"], ufm.nav_inside(NAV)
        self.assertIn("phone: the tab bar", ufm.reach("trips", labels, tabs, more, inside, []))
        self.assertIn("phone: tab bar > More", ufm.reach("settings", labels, tabs, more, inside, []))
        self.assertIn("keeps Settings lit", ufm.reach("design", labels, tabs, more, inside, []))
        self.assertIn("can't", ufm.reach("oauth-approve", labels, tabs, more, inside, ["oauth-approve"]))
        signed_in = ufm.reach("trip", labels, tabs, more, {"trip": "trips"}, [], ("trip",))
        self.assertIn("URL `#trip/<id>`", signed_in)
        self.assertIn("--signed-in jane", signed_in)
        self.assertNotIn("goto trip`", signed_in)


VERIFY = '''export const OPENED_PAGES = { lounges: { from: "settings/travel", ready: ["#lounges-title"] },
  trip: { from: "trips", open: "a[href^='#trip/']:has-text('Denver') >> visible=true", ready: ["[data-testid='x']"] },
  flight: { from: "trips", open: "a[href^='#trip/']:has-text('London') >> visible=true", tap: "a[data-flight-link]:has-text('LHR → JFK')", ready: ["[data-testid='flight-live']", "li"] } };
'''


class Followed(unittest.TestCase):
    def test_opened_pages_are_read_with_their_follow_step(self):
        opened = ufm.opened_pages(VERIFY)
        self.assertEqual(sorted(opened), ["flight", "lounges", "trip"])
        self.assertEqual(opened["flight"]["from"], "trips")
        self.assertEqual(opened["flight"]["tap"], "a[data-flight-link]:has-text('LHR → JFK')")
        self.assertNotIn("tap", opened["trip"])
        self.assertEqual(ufm.opened_pages(""), {})

    def test_a_followed_page_is_reached_by_its_trip_url_and_the_click_through(self):
        labels, inside = ufm.nav_labels(NAV), ufm.nav_inside(NAV)
        text = ufm.reach("flight", labels, ["trips"], [], inside, [], (), ufm.opened_pages(VERIFY))
        self.assertIn("URL `#trip/<id>/flight/<segment id>`", text)
        self.assertIn("open a trip from `#trips` and click its return flight card (LHR → JFK), which opens the flight page in one tap", text)
        self.assertNotIn("goto flight", text)

    def test_a_named_trip_is_opened_from_the_page_that_lists_it(self):
        opened = ufm.opened_pages('export const OPENED_PAGES = { tripmap: { from: "upcoming", open: "a:has-text(\'London\')", ready: ["li"] } };\n')
        text = ufm.reach("tripmap", ufm.nav_labels(NAV), ["upcoming"], [], ufm.nav_inside(NAV), [], (), opened)
        self.assertIn("the trip page of a trip that is under way, not a route of its own", text)
        self.assertNotIn("URL `#", text)
        self.assertIn("`#upcoming`", text)
        with tempfile.TemporaryDirectory() as tmp:
            page = ufm.render(["tripmap"], {}, [], [], {}, [], [], {}, Path(tmp), (), opened)
        self.assertNotIn("goto tripmap", page)
        self.assertIn('make verify PAGES="tripmap"', page)

    def test_the_page_only_the_phone_has_is_reached_by_a_flow_and_not_by_an_address(self):
        opened = ufm.opened_pages('export const OPENED_PAGES = { shared: { from: "upcoming", shared: "found", ready: ["li"] } };\n')
        with tempfile.TemporaryDirectory() as tmp:
            page = ufm.render(["shared"], {}, [], [], {}, [], [], {}, Path(tmp), (), opened)
        self.assertIn("only in the iPhone app's test build with no server", page)
        self.assertIn("tools/control flow shared-email", page)
        self.assertNotIn("goto shared", page)
        self.assertIn('make verify PAGES="shared"', page)

    def test_a_section_as_the_iphone_app_shows_it_is_reached_through_its_flows(self):
        opened = ufm.opened_pages('export const OPENED_PAGES = { settingsapp: { from: "settings/offline", shell: "saved", ready: ["li"] } };\n')
        text = ufm.reach("settingsapp", {"settings": "Settings"}, [], [], {}, [], (), opened)
        self.assertIn("`#settings/offline` as the iPhone app shows it", text)
        self.assertIn("tools/control flow lock-screen-flight", text)
        self.assertNotIn("goto", text)

    def test_a_section_page_is_reached_through_the_page_it_is_part_of_and_has_no_url_of_its_own(self):
        labels, inside = ufm.nav_labels(NAV), ufm.nav_inside(NAV)
        text = ufm.reach("lounges", labels, ["trips"], [], inside, [], (), ufm.opened_pages(VERIFY))
        self.assertIn("open `#settings/travel`", text)
        self.assertIn("a section of Settings", text)
        self.assertIn("tools/control goto '#settings/travel'", text)
        self.assertNotIn("URL `#", text)
        with tempfile.TemporaryDirectory() as tmp:
            page = ufm.render(["lounges"], {}, [], [], {}, [], [], {}, Path(tmp), (), ufm.opened_pages(VERIFY))
        self.assertNotIn("goto lounges", page)

    def test_rendering_a_followed_page_does_not_tell_you_to_goto_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = ufm.render(["flight"], {}, [], [], {}, [], [], {}, Path(tmp), (), ufm.opened_pages(VERIFY))
        self.assertIn("URL `#trip/<id>/flight/<segment id>`", text)
        self.assertNotIn("tools/control goto flight", text)
        self.assertIn('make verify PAGES="flight"', text)

    def test_a_follow_step_without_a_url_here_is_a_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "frontend/verify/flows").mkdir(parents=True)
            (root / "frontend/src/lib").mkdir(parents=True)
            (root / "frontend/src/lib/nav.ts").write_text(NAV)
            (root / "frontend/verify/verify.mjs").write_text(
                'export const PAGES = ["other"];\n' + VERIFY.replace("flight:", "other:").replace("trip:", "unrelated:"))
            _, problems = ufm.generate(root)
        self.assertEqual(len([p for p in problems if "FOLLOWED" in p]), 1)


class Gotchas(unittest.TestCase):
    def test_bullets_are_merged_under_their_name(self):
        notes, problems = ufm.gotchas("# T\n\nintro\n\n## trips\n- one\n- two\n\n## trip-edit\n- three\n", {"trips", "trip-edit"})
        self.assertEqual((notes, problems), ({"trips": ["one", "two"], "trip-edit": ["three"]}, []))

    def test_a_name_that_is_no_page_or_flow_a_repeat_or_loose_text_is_a_problem(self):
        _, problems = ufm.gotchas("## gone\n- x\n", {"trips"})
        self.assertIn("`## gone` is not a page or flow name", problems[0])
        _, problems = ufm.gotchas("## trips\n- x\n## trips\n- y\n", {"trips"})
        self.assertIn("appears twice", problems[0])
        _, problems = ufm.gotchas("## trips\nloose text\n", {"trips"})
        self.assertIn("only `- ` bullets", problems[0])


class Rendering(unittest.TestCase):
    def render(self, notes):
        with tempfile.TemporaryDirectory() as tmp:
            return ufm.render(["trips", "oauth-approve"], ufm.nav_labels(NAV), ["trips"], [], {}, ["oauth-approve"], [FLOW], notes, Path(tmp))

    def test_a_page_and_its_flow_say_how_to_reach_and_drive_them(self):
        text = self.render({"trips": ["Wait for it."], "trip-edit": ["Cancel it."]})
        for want in ("## Trips (`trips`)", "tools/control goto trips", "### Flows on Trips", "#### `trip-edit`", "tools/control flow trip-edit",
                     "run.py verify --flow trip-edit", "`localhost`", "`fake_labels`", "  - Wait for it.", "  - Cancel it.", "It is not `docs/feature-map.json`"):
            self.assertIn(want, text)
        self.assertNotIn("tools/control goto oauth-approve", text)

    def test_the_header_says_how_it_differs_from_the_route_map(self):
        self.assertIn("goes by API route", self.render({}))

    def test_docs_links_lead_to_the_page_files_from_where_the_map_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / ufm.DOCS
            docs.mkdir(parents=True)
            (docs / "trips.md").write_text("---\ntitle: Trips\ndescription: How trips work.\n---\nBody\n")
            self.assertEqual(ufm.docs_line("trips", Path(tmp)), f"How trips work. Docs: [Trips]({ufm.DOCS_LINK}/trips.md).")
            self.assertEqual(ufm.docs_line("upcoming", Path(tmp)), "No docs page of its own.")
        target = (ROOT / ufm.REFERENCES / ufm.DOCS_LINK).resolve()
        self.assertEqual(target, (ROOT / ufm.DOCS).resolve())


class Committed(unittest.TestCase):
    def test_the_inputs_are_sound_and_the_committed_file_is_current(self):
        text, problems = ufm.generate()
        self.assertEqual(problems, [])
        self.assertEqual(ufm.check(ufm.OUT.read_text(), text), [])

    def test_a_stale_or_missing_file_is_named(self):
        self.assertIn("make user-feature-map", ufm.check("old", "new")[0])
        self.assertIn("missing", ufm.check(None, "new")[0])
        self.assertEqual(ufm.check("same", "same"), [])

    def test_every_page_and_flow_is_in_the_file_and_every_docs_link_exists(self):
        text, _ = ufm.generate()
        for page in ufm.exported_list((ROOT / "frontend/verify/verify.mjs").read_text(), "PAGES"):
            self.assertIn(f"(`{page}`)", text)
        for flow in ufm.flows(ROOT / "frontend/verify/flows"):
            self.assertIn(f"#### `{flow['name']}`", text)
        for link in re.findall(r"\]\((\.\./[^)]+\.md)\)", text):
            self.assertTrue((ROOT / ufm.REFERENCES / link).resolve().exists(), link)


if __name__ == "__main__":
    unittest.main()
