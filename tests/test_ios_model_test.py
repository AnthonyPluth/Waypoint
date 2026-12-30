import os
import plistlib
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios"
FOLDER = IOS / "Waypoint" / "ModelTest"
SCREEN = sorted(FOLDER.rglob("*.swift"))
SCREEN_TESTS = sorted((IOS / "Tests").glob("ModelTest*.swift"))
HOOK = IOS / "Waypoint" / "ParkingQuickAction.swift"
TESTFLIGHT = (ROOT / ".github/workflows/ios-testflight.yml").read_text(encoding="utf-8")
CI = (ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8")
REACHES_OUT = re.compile(
    r"\b(URLSession\w*|URLRequest|URLProtocol|NW[A-Z]\w+|CFNetwork|CFSocket|CFStream\w*|WK[A-Z]\w+|ServerClient|ServerAPI|ServerSession|SearxNG)\b|contentsOf:"
)
OTHER_MODELS = re.compile(r"PrivateCloudCompute|\bLanguageModelProvider\b|\bCoreAI\w*|\bMLX\w*|\blogFeedbackAttachment\b")
PRIVATE = re.compile(
    r"\b(Keychain|SecItem\w*|Tokens|accessToken|refreshToken|UserDefaults|Offline\w+|SavedTrips\w*|Trip[A-Z]\w+|IntentRuntime|Widget\w+|Arrival\w+|Share[A-Z]\w*Delivery"
    r"|CL[A-Z]\w+|CN[A-Z]\w+|EK[A-Z]\w+|PH[A-Z]\w+|MessageUI|MFMail\w*)\b"
)
LOGGING = re.compile(r"\b(os_log|Logger|NSLog|OSLog|OSSignposter)\b|\bprint\s*\(|\bdebugPrint\s*\(|\bdump\s*\(")
ARCHIVE = "Archive the app"
EXPORT = "Export the .ipa"
MENU = "Add the model test to the app icon's menu"


def step(name: str) -> str:
    start = TESTFLIGHT.index(f"      - name: {name}\n")
    following = TESTFLIGHT.find("\n      - ", start + 1)
    return TESTFLIGHT[start : following + 1 if following > 0 else len(TESTFLIGHT)]


def script(name: str) -> str:
    return "".join(line[10:] or "\n" for line in step(name).split("        run: |\n", 1)[1].splitlines(keepends=True))


def commands(name: str, model_test: str) -> tuple[list[str], dict[str, object]]:
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        fake = Path(tmp) / "xcodebuild"
        fake.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "$RUNNER_TEMP/said"\n', encoding="utf-8")
        fake.chmod(0o755)
        names = ("DEVELOPMENT_TEAM", "WAYPOINT_BUNDLE_ID", "MARKETING_VERSION", "BUILD_NUMBER", "PROFILE_NAME", "SHARE_PROFILE_NAME", "WIDGETS_PROFILE_NAME")
        env = {"PATH": f"{tmp}:{os.environ['PATH']}", "RUNNER_TEMP": tmp, "MODEL_TEST": model_test, **{n: f"a {n.lower()}" for n in names}}
        subprocess.run(["bash", "-eo", "pipefail", "-c", script(name)], env=env, check=True, capture_output=True, cwd=tmp)
        options = Path(tmp) / "ExportOptions.plist"
        said = (Path(tmp) / "said").read_text(encoding="utf-8").replace(tmp, "TEMP").splitlines()
        return said, plistlib.loads(options.read_bytes()) if options.exists() else {}


class ModelTestLimitsTests(unittest.TestCase):
    def test_the_whole_of_every_file_is_behind_the_flag(self):
        self.assertGreater(len(SCREEN), 5)
        self.assertGreater(len(SCREEN_TESTS), 3)
        for path in (*SCREEN, *SCREEN_TESTS):
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual((lines[0], lines[-1]), ("#if MODEL_TEST", "#endif"), path.name)
            depth = 0
            for number, line in enumerate(lines[:-1]):
                word = line.strip().split(" ")[0]
                depth += {"#if": 1, "#endif": -1}.get(word, 0)
                self.assertGreater(depth, 0, f"{path.name}:{number + 1} is outside the flag")
                self.assertFalse(depth == 1 and word in ("#else", "#elseif"), f"{path.name}:{number + 1}")

    def test_the_rest_of_the_app_names_the_test_in_one_line_behind_the_flag(self):
        for path in sorted(IOS.rglob("*.swift")):
            if path not in SCREEN and path not in SCREEN_TESTS and path != HOOK and "node_modules" not in path.parts:
                self.assertIsNone(re.search(r"MODEL_TEST|ModelTest|AppleModelReader", path.read_text(encoding="utf-8")), path.name)
        hook = HOOK.read_text(encoding="utf-8")
        found = re.findall(r"#if MODEL_TEST\n(.*?)\n\s*#endif", hook, re.S)
        self.assertEqual([line.strip() for line in found], ["if type == ModelTestWindow.shortcut { return ModelTestWindow.open() }"])
        self.assertEqual(hook.count("ModelTest"), 2)

    def test_every_type_the_test_declares_has_a_name_the_check_above_looks_for(self):
        for path in SCREEN:
            for name in re.findall(r"(?m)^(?:[\w@()]+ )*(?:struct|enum|class|actor|protocol|typealias|extension|func|let|var) (\w+)", path.read_text(encoding="utf-8")):
                self.assertRegex(name, "ModelTest|AppleModelReader", path.name)

    def test_apples_model_is_used_in_one_file_and_only_the_one_on_the_phone(self):
        users = [p.name for p in sorted(IOS.rglob("*.swift")) if "node_modules" not in p.parts and re.search(r"import FoundationModels", p.read_text(encoding="utf-8"))]
        self.assertEqual(users, ["ModelTestScreenTests.swift", "AppleModelReader.swift"])
        reader = (FOLDER / "AppleModelReader.swift").read_text(encoding="utf-8")
        self.assertIn("private var model: SystemLanguageModel { .default }", reader)
        self.assertEqual(re.findall(r"LanguageModelSession\((.{13})", reader), ["model: model,"])
        for path in SCREEN:
            self.assertIsNone(OTHER_MODELS.search(path.read_text(encoding="utf-8")), f"{path.name} names another model")

    def test_the_test_reaches_nothing_outside_the_phone_and_nothing_of_the_persons(self):
        for path in SCREEN:
            text = path.read_text(encoding="utf-8")
            for pattern, what in ((REACHES_OUT, "a network type"), (PRIVATE, "the person's data"), (LOGGING, "a log line")):
                found = pattern.search(text)
                self.assertIsNone(found, f"{path.name} names {what}: {found and found.group(0)}")
        for name in ("URLSession.shared", "Data(contentsOf: url)", "NWConnection(", "WKWebView("):
            self.assertIsNotNone(REACHES_OUT.search(name), name)
        for name in ("OfflineStore.load", "SavedTripsReader(", "Keychain.read", "TripAnswerService(", "CLLocationManager("):
            self.assertIsNotNone(PRIVATE.search(name), name)

    def test_an_ordinary_build_has_no_flag_and_no_menu_item(self):
        self.assertRegex((IOS / "Config.xcconfig").read_text(encoding="utf-8"), r"(?m)^WAYPOINT_MODEL_TEST =$")
        items = plistlib.loads((IOS / "Waypoint" / "Info.plist").read_bytes())["UIApplicationShortcutItems"]
        self.assertEqual([item["UIApplicationShortcutItemType"] for item in items], ["ParkingCode"])
        project = (IOS / "project.yml").read_text(encoding="utf-8")
        condition = "SWIFT_ACTIVE_COMPILATION_CONDITIONS: $(inherited) $(WAYPOINT_MODEL_TEST)"
        targets = {part.split(":", 1)[0].strip(): part for part in re.split(r"\n(?=  \w+:\n)", project[project.index("\ntargets:\n") : project.index("\nschemes:\n")])}
        self.assertEqual([name for name, part in targets.items() if condition in part], ["Waypoint", "WaypointTests"])
        self.assertEqual(project.count("MODEL_TEST"), 2)

    def test_ci_compiles_and_tests_it(self):
        self.assertIn("            WAYPOINT_MODEL_TEST=MODEL_TEST\n", CI[CI.index("xcodebuild test") :])


class ModelTestWorkflowTests(unittest.TestCase):
    def test_only_a_run_started_by_hand_can_ask_for_it_and_it_is_off_until_asked(self):
        triggers = TESTFLIGHT[TESTFLIGHT.index("\non:\n") : TESTFLIGHT.index("\npermissions:\n")]
        self.assertRegex(triggers, r"  workflow_dispatch:\n    inputs:\n      model_test:\n        description: .+\n        type: boolean\n        default: false\n")
        self.assertNotIn("model_test", triggers[: triggers.index("workflow_dispatch:")])

    def test_the_input_reaches_the_scripts_only_through_the_environment(self):
        lines = [line.strip() for line in TESTFLIGHT.splitlines() if "inputs." in line]
        self.assertEqual(lines, ["if: inputs.model_test", "MODEL_TEST: ${{ inputs.model_test }}", "MODEL_TEST: ${{ inputs.model_test }}"])

    def test_the_menu_item_is_added_only_for_a_test_build_and_is_the_one_the_app_opens(self):
        self.assertEqual(TESTFLIGHT.count("UIApplicationShortcutItemType string ModelTest"), 1)
        self.assertIn("        if: inputs.model_test\n", step(MENU))
        self.assertIn('static let shortcut = "ModelTest"', (FOLDER / "ModelTestWindow.swift").read_text(encoding="utf-8"))
        self.assertLess(TESTFLIGHT.index(MENU), TESTFLIGHT.index(ARCHIVE))

    def test_the_archive_command_changes_only_by_the_flag_and_only_for_a_test_build(self):
        ordinary, _ = commands(ARCHIVE, "")
        self.assertEqual(ordinary[0], "archive")
        self.assertEqual(ordinary[-1], "WAYPOINT_WIDGETS_PROFILE_NAME=a widgets_profile_name")
        self.assertEqual(commands(ARCHIVE, "false")[0], ordinary)
        self.assertEqual(commands(ARCHIVE, "true")[0], [*ordinary, "WAYPOINT_MODEL_TEST=MODEL_TEST"])

    def test_a_test_build_is_exported_for_internal_testers_only_and_an_ordinary_one_as_before(self):
        said, ordinary = commands(EXPORT, "")
        self.assertEqual(set(ordinary), {"method", "teamID", "signingStyle", "signingCertificate", "provisioningProfiles", "uploadSymbols"})
        self.assertEqual(commands(EXPORT, "false"), (said, ordinary))
        self.assertEqual(commands(EXPORT, "true"), (said, {**ordinary, "testFlightInternalTestingOnly": True}))


if __name__ == "__main__":
    unittest.main()
