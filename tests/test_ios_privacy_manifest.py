import plistlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios"
MANIFEST = "PrivacyInfo.xcprivacy"
POLICY_PAGE = ROOT / "docs" / "src" / "content" / "docs" / "privacy" / "policy.md"
SETTINGS = ROOT / "frontend" / "src" / "pages" / "Settings.svelte"
IPHONE_SETTINGS = "Waypoint"
POLICY = "https://anthonypluth.github.io/Waypoint/privacy/policy/"
CATEGORY = "NSPrivacyAccessedAPICategory"
ATTRIBUTE_LISTS = r"\b(?:f?getattrlist|getattrlistat|getattrlistbulk)\s*\("
REQUIRED_REASON_APIS = {
    "UserDefaults": r"\b(?:NS)?UserDefaults\b|\bAppStorage\b",
    "FileTimestamp": r"\b(?:creationDate|modificationDate|fileModificationDate|contentModificationDate)(?:Key)?\b"
                     r"|\b(?:[fl]?stat|fstatat)\s*\(|" + ATTRIBUTE_LISTS,
    "SystemBootTime": r"\b(?:systemUptime|mach_absolute_time)\b",
    "DiskSpace": r"\bvolume(?:Available|Total)Capacity\w*|\bsystem(?:Free)?Size\b|\bf?statv?fs\s*\(|" + ATTRIBUTE_LISTS,
    "ActiveKeyboards": r"\bactiveInputModes\b",
}
TARGET = re.compile(r"^  (\S.*):\n((?:    .*\n|\n)+)", re.M)
SHIPS = re.compile(r"^    type: (?!bundle\.)", re.M)


def shipping_targets() -> dict[str, list[Path]]:
    project = re.sub(r"^\s*#.*\n", "", (IOS / "project.yml").read_text(), flags=re.M)
    return {name: [file for folder in re.findall(r"^      - path: (\S+)$", body, re.M) for file in files(IOS / folder)]
            for name, body in TARGET.findall(project) if SHIPS.search(body)}


def files(source: Path) -> list[Path]:
    return [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file())


def categories(swift: str) -> set[str]:
    code = re.sub(r"^\s*//.*$", "", swift, flags=re.M)
    return {CATEGORY + name for name, uses in REQUIRED_REASON_APIS.items() if re.search(uses, code)}


class PrivacyManifestTests(unittest.TestCase):
    def test_the_apps_manifest_says_no_tracking_nothing_collected_and_only_its_own_defaults(self):
        self.assertEqual(plistlib.loads((IOS / "Waypoint" / MANIFEST).read_bytes()), {
            "NSPrivacyTracking": False,
            "NSPrivacyTrackingDomains": [],
            "NSPrivacyCollectedDataTypes": [],
            "NSPrivacyAccessedAPITypes": [
                {"NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategoryUserDefaults", "NSPrivacyAccessedAPITypeReasons": ["CA92.1"]},
            ],
        })

    def test_each_shipping_target_declares_exactly_the_required_reason_apis_it_uses(self):
        targets = shipping_targets()
        for target in ("Waypoint", "WaypointShare", "WaypointWidgets"):
            self.assertIn(IOS / "Shared" / "ShareHandoff.swift", targets[target])
        for target, sources in targets.items():
            with self.subTest(target=target):
                swift = [p for p in sources if p.suffix == ".swift"]
                self.assertTrue(swift, "none of its Swift files were found in ios/project.yml")
                manifests = [p for p in sources if p.name == MANIFEST]
                self.assertLessEqual(len(manifests), 1, "its bundle can hold one privacy manifest")
                declared = {entry["NSPrivacyAccessedAPIType"] for p in manifests
                            for entry in plistlib.loads(p.read_bytes())["NSPrivacyAccessedAPITypes"]}
                used = {category: [p.name for p in swift if category in categories(p.read_text())]
                        for category in sorted(set().union(*(categories(p.read_text()) for p in swift)))}
                self.assertEqual(set(used), declared, f"{target} uses {used}")

    def test_every_kind_of_required_reason_api_is_recognised(self):
        for swift, expected in {
            "let on = UserDefaults.standard.bool(forKey: key)": {"UserDefaults"},
            '@AppStorage("theme") var theme = ""': {"UserDefaults"},
            "let made = attributes[.creationDate]": {"FileTimestamp"},
            "try url.resourceValues(forKeys: [.contentModificationDateKey])": {"FileTimestamp"},
            "var info = stat()": {"FileTimestamp"},
            "lstat(path, &info)": {"FileTimestamp"},
            "getattrlist(path, &list, &buffer, size, 0)": {"FileTimestamp", "DiskSpace"},
            "ProcessInfo.processInfo.systemUptime": {"SystemBootTime"},
            "let ticks = mach_absolute_time()": {"SystemBootTime"},
            "[.volumeAvailableCapacityForImportantUsageKey]": {"DiskSpace"},
            "attributes[.systemFreeSize]": {"DiskSpace"},
            "statfs(path, &info)": {"DiskSpace"},
            "UITextInputMode.activeInputModes": {"ActiveKeyboards"},
            "// UserDefaults is never used here": set(),
            "let state = status(of: trip)": set(),
        }.items():
            with self.subTest(swift=swift):
                self.assertEqual(categories(swift), {CATEGORY + name for name in expected})


class PrivacyPolicyLinkTests(unittest.TestCase):
    def test_the_connect_screen_and_settings_link_to_the_published_policy(self):
        self.assertTrue(POLICY_PAGE.is_file())
        for path in (IOS / "Waypoint" / "ConnectView.swift", SETTINGS):
            with self.subTest(path=path.name):
                self.assertIn(f'"{POLICY}"', path.read_text())

    def test_every_settings_path_the_policy_names_is_in_the_app(self):
        page = SETTINGS.read_text()
        sections = re.findall(r'\{ id: "\w+", label: "([^"]+)"', page)
        shown = page + "".join(file.read_text() for file in (ROOT / "frontend/src/lib/components/settings").glob("*.svelte"))
        paths = [path.split(" → ") for path in re.findall(r"\*\*Settings → ([^*]+)\*\*", POLICY_PAGE.read_text())]
        in_app = [path for path in paths if path != [IPHONE_SETTINGS]]
        self.assertIn(["Account", "Delete account"], in_app)
        for section, *controls in in_app:
            with self.subTest(section=section, controls=controls):
                self.assertIn(section, sections)
                for control in controls:
                    self.assertIn(f">{control}<", shown)


if __name__ == "__main__":
    unittest.main()
