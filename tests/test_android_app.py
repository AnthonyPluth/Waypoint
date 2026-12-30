import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from waypoint.server import mcp_oauth, oauth_http

ROOT = Path(__file__).resolve().parent.parent
ANDROID = ROOT / "android"
APP = ANDROID / "app" / "src" / "main"
CORE = ANDROID / "core" / "src" / "main"
NAME = "{http://schemas.android.com/apk/res/android}"
LOGGING = re.compile(r"\bandroid\.util\.Log\b|\bLog\.[deivw]\(|\bprintln?\(|\bprintStackTrace\b|\bTimber\b")
UNSAFE = re.compile(r"handler\.proceed\(|\baddJavascriptInterface\b|\bX509TrustManager\b|\bHostnameVerifier\b")
CONNECTIONS = re.compile(r"\bopenConnection\b|\bSocket\(|\bOkHttp|\bopenStream\(")


def kotlin(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*.kt"))


def constant(file: str, name: str) -> str:
    source = (CORE / "kotlin/com/anthonypluth/waypoint/core" / file).read_text()
    found = re.search(rf'const val {name} = "([^"]+)"', source)
    assert found, name
    return found[1]


class AndroidAppTests(unittest.TestCase):
    def setUp(self):
        self.manifest = ET.parse(APP / "AndroidManifest.xml").getroot()

    def test_the_app_is_the_client_the_server_knows(self):
        client = constant("AppClient.kt", "ID")
        self.assertEqual(client, mcp_oauth.ANDROID_CLIENT)
        self.assertEqual(oauth_http.APP_DEVICES[client], "Android phone")
        self.assertEqual(constant("AppClient.kt", "REDIRECT"), mcp_oauth.APP_REDIRECT)
        self.assertEqual(constant("AppClient.kt", "SCOPE"), mcp_oauth.APP_SCOPE)

    def test_the_web_app_and_the_app_name_the_same_listener(self):
        listener = constant("PageMessage.kt", "LISTENER")
        self.assertIn(f'ANDROID_LISTENER = "{listener}"', (ROOT / "frontend/src/lib/offline-shell.ts").read_text())
        self.assertIn(f"window.{listener}.postMessage(", (CORE / "resources/waypoint-page.js").read_text())

    def test_the_app_asks_for_the_internet_and_nothing_else(self):
        asked = [e.get(f"{NAME}name") for e in self.manifest.iter() if e.tag.startswith("uses-")]
        self.assertEqual(asked, ["android.permission.INTERNET"])
        self.assertEqual([e.tag for e in self.manifest.iter() if e.tag in ("service", "receiver", "provider", "queries")], [])

    def test_only_the_launcher_and_the_sign_in_reply_can_open_it(self):
        opened = {a.get(f"{NAME}name"): {(d.get(f"{NAME}scheme"), d.get(f"{NAME}host")) for d in a.iter("data")}
                  for a in self.manifest.iter("activity") if a.get(f"{NAME}exported") == "true"}
        self.assertEqual(opened, {".MainActivity": set(), ".SignInReturnActivity": {("waypoint", "auth")}})
        scheme, host = mcp_oauth.APP_REDIRECT.split("://")
        self.assertEqual(opened[".SignInReturnActivity"], {(scheme, host)})

    def test_nothing_is_backed_up_or_moved_to_another_phone(self):
        app = self.manifest.find("application")
        self.assertEqual(app.get(f"{NAME}allowBackup"), "false")
        self.assertEqual(app.get(f"{NAME}dataExtractionRules"), "@xml/data_extraction_rules")
        rules = ET.parse(APP / "res/xml/data_extraction_rules.xml").getroot()
        self.assertEqual([r.tag for r in rules], ["cloud-backup", "device-transfer"])
        for rule in rules:
            self.assertEqual({e.tag for e in rule}, {"exclude"})
            self.assertLessEqual({"root", "file", "database", "sharedpref", "external", "device_root"}, {e.get("domain") for e in rule})
            self.assertEqual({e.get("path") for e in rule}, {"."})

    def test_the_web_view_reports_nothing_to_google(self):
        settings = {m.get(f"{NAME}name"): m.get(f"{NAME}value") for m in self.manifest.iter("meta-data")}
        self.assertEqual(settings, {"android.webkit.WebView.EnableSafeBrowsing": "false", "android.webkit.WebView.MetricsOptOut": "true"})

    def test_the_code_logs_nothing_trusts_no_bad_certificate_and_connects_in_one_place(self):
        sources = kotlin(APP) + kotlin(CORE)
        self.assertGreater(len(sources), 15)
        for path in sources:
            with self.subTest(path.name):
                source = path.read_text()
                self.assertIsNone(LOGGING.search(source))
                self.assertIsNone(UNSAFE.search(source))
                self.assertEqual(bool(CONNECTIONS.search(source)), path.name == "Http.kt")

    def test_the_core_knows_nothing_of_android(self):
        for path in kotlin(ANDROID / "core"):
            with self.subTest(path.name):
                self.assertNotRegex(path.read_text(), r"import (android|androidx)\.")

    def test_the_picture_of_the_icon_is_drawn_not_a_raster(self):
        rasters = [p.name for p in ANDROID.rglob("*") if p.suffix in (".png", ".webp", ".jpg", ".jpeg", ".gif") and "build" not in p.parts]
        self.assertEqual(rasters, [])

    def test_the_merge_gate_waits_for_the_android_workflow(self):
        name = re.search(r"^name: (.+)$", (ROOT / ".github/workflows/android.yml").read_text(), re.M)[1]
        waits = re.search(r"^    workflows: \[(.+)\]$", (ROOT / ".github/workflows/merge-gate.yml").read_text(), re.M)[1]
        self.assertIn(name, waits.split(", "))


if __name__ == "__main__":
    unittest.main()
