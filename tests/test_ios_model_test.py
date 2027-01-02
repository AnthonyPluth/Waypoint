import os
import plistlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios"
FOLDER = IOS / "Waypoint" / "ModelTest"
SCREEN = sorted(FOLDER.rglob("*.swift"))
SCREEN_TESTS = sorted((IOS / "Tests").glob("ModelTest*.swift"))
SHARED_FLAG = "#if MODEL_TEST || PHONE_BACKEND"
SHARED = [
    "AppleModelReader.swift", "ModelTestAnswer.swift", "ModelTestAsker.swift", "ModelTestByType.swift", "ModelTestCases.swift", "ModelTestCompare.swift",
    "ModelTestDeadline.swift", "ModelTestEmails.swift", "ModelTestFakeModel.swift", "ModelTestLongText.swift", "ModelTestMeter.swift",
    "ModelTestParts.swift", "ModelTestReader.swift", "ModelTestRules.swift", "ModelTestTwoSteps.swift", "ModelTestWording.swift", "ModelTestWritten.swift",
]
PHONE_READER = IOS / "Waypoint" / "PhoneBackend" / "PhoneBackendEmailReader.swift"
PHONE_READER_CALL = PHONE_READER.with_name("PhoneBackendReaderCall.swift")
PHONE_READER_TESTS = IOS / "Tests" / "PhoneBackendReaderTests.swift"
PHONE_SAMPLES = PHONE_READER.with_name("PhoneBackendSampleEmails.swift")
PHONE_USERS = [PHONE_READER, PHONE_SAMPLES, *(PHONE_READER_TESTS.with_name(f"PhoneBackend{name}Tests.swift") for name in ("Reader", "ReadEmail", "ConfirmScreen", "ShareSheet"))]
OWN_TYPE = re.compile(r"\b(ModelTest\w+|AppleModelReader)\b")
DECLARED = re.compile(r"(?m)^(?:@\w+(?:\([^()\n]*\))? )*(?:final )?(?:struct|enum|class|actor|protocol) (\w+)")
HOOKS = {
    IOS / "Waypoint" / "ParkingQuickAction.swift": "if type == ModelTestWindow.shortcut { return ModelTestWindow.open() }",
    IOS / "Waypoint" / "WaypointApp.swift": "ModelTestBackground.register()",
}
INFO = IOS / "Waypoint" / "Info.plist"
BACKGROUND_KEYS = {"BGTaskSchedulerPermittedIdentifiers", "UIBackgroundModes"}
TESTFLIGHT = (ROOT / ".github/workflows/ios-testflight.yml").read_text(encoding="utf-8")
CI = (ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8")
REACHES_OUT = re.compile(
    r"\b(URLSession\w*|URLRequest|URLProtocol|NW[A-Z]\w+|CFNetwork|CFSocket|CFStream\w*|WK[A-Z]\w+|ServerClient|ServerAPI|ServerSession|SearxNG)\b|contentsOf:"
)
OTHER_MODELS = re.compile(r"PrivateCloudCompute|\bLanguageModelProvider\b|\bCoreAI\w*|\bMLX\w*|\blogFeedbackAttachment\b")
PRIVATE = re.compile(
    r"\b(Keychain|SecItem\w*|Tokens|accessToken|refreshToken|UserDefaults|Offline\w+|SavedTrips\w*|Trip[A-Z]\w+|IntentRuntime|Widget\w+|Arrival\w+|Share[A-Z]\w*Delivery"
    r"|CL[A-Z]\w+|CN[A-Z]\w+|EK[A-Z]\w+|PH(?!ONE_BACKEND\b)[A-Z]\w+|MessageUI|MFMail\w*)\b"
)
LOGGING = re.compile(r"\b(os_log|Logger|NSLog|OSLog|OSSignposter)\b|\bprint\s*\(|\bdebugPrint\s*\(|\bdump\s*\(")
ARCHIVE = "Archive the app"
EXPORT = "Export the .ipa"
INFO_STEP = "Add the model test to the app's Info.plist"
PLIST_BUDDY = """import plistlib, shlex, sys
from pathlib import Path
path = Path(sys.argv[-1])
info = plistlib.loads(path.read_bytes())
for command in sys.argv[2:-1:2]:
    verb, entry, *rest = shlex.split(command)
    *above, last = [int(part) if part.isdigit() else part for part in entry.strip(":").split(":")]
    holder = info
    for part in above:
        holder = holder[part]
    if verb == "Print":
        print(holder[last])
        continue
    value = {"dict": dict, "array": list}[rest[0]]() if rest[0] != "string" else rest[1]
    if isinstance(holder, list):
        assert len(holder) == last, command
        holder.append(value)
    else:
        assert last not in holder, command
        holder[last] = value
path.write_bytes(plistlib.dumps(info))
"""


def step(name: str) -> str:
    start = TESTFLIGHT.index(f"      - name: {name}\n")
    following = TESTFLIGHT.find("\n      - ", start + 1)
    return TESTFLIGHT[start : following + 1 if following > 0 else len(TESTFLIGHT)]


def script(name: str) -> str:
    return "".join(line[10:] or "\n" for line in step(name).split("        run: |\n", 1)[1].splitlines(keepends=True))


def commands(name: str, model_test: str, phone_backend: str = "") -> tuple[list[str], dict[str, object]]:
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        fake = Path(tmp) / "xcodebuild"
        fake.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "$RUNNER_TEMP/said"\n', encoding="utf-8")
        fake.chmod(0o755)
        names = ("DEVELOPMENT_TEAM", "WAYPOINT_BUNDLE_ID", "MARKETING_VERSION", "BUILD_NUMBER", "PROFILE_NAME", "SHARE_PROFILE_NAME", "WIDGETS_PROFILE_NAME")
        env = {"PATH": f"{tmp}:{os.environ['PATH']}", "RUNNER_TEMP": tmp, "MODEL_TEST": model_test, "PHONE_BACKEND": phone_backend, **{n: f"a {n.lower()}" for n in names}}
        subprocess.run(["bash", "-eo", "pipefail", "-c", script(name)], env=env, check=True, capture_output=True, cwd=tmp)
        options = Path(tmp) / "ExportOptions.plist"
        said = (Path(tmp) / "said").read_text(encoding="utf-8").replace(tmp, "TEMP").splitlines()
        return said, plistlib.loads(options.read_bytes()) if options.exists() else {}


def info_plist_of_a_test_build() -> dict[str, object]:
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        buddy, info = Path(tmp) / "buddy.py", Path(tmp) / "Waypoint" / "Info.plist"
        info.parent.mkdir()
        info.write_bytes(INFO.read_bytes())
        buddy.write_text(PLIST_BUDDY, encoding="utf-8")
        steps = script(INFO_STEP).replace("/usr/libexec/PlistBuddy", f"'{sys.executable}' '{buddy}'")
        subprocess.run(["bash", "-eo", "pipefail", "-c", steps], check=True, capture_output=True, cwd=tmp)
        return plistlib.loads(info.read_bytes())


class ModelTestLimitsTests(unittest.TestCase):
    def test_the_whole_of_every_file_is_behind_the_flag(self):
        self.assertGreater(len(SCREEN), 5)
        self.assertGreater(len(SCREEN_TESTS), 3)
        for path in (*SCREEN, *SCREEN_TESTS):
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual((lines[0], lines[-1]), (SHARED_FLAG if path.name in SHARED else "#if MODEL_TEST", "#endif"), path.name)
            depth = 0
            for number, line in enumerate(lines[:-1]):
                word = line.strip().split(" ")[0]
                depth += {"#if": 1, "#endif": -1}.get(word, 0)
                self.assertGreater(depth, 0, f"{path.name}:{number + 1} is outside the flag")
                self.assertFalse(depth == 1 and word in ("#else", "#elseif"), f"{path.name}:{number + 1}")

    def test_the_files_the_phones_backend_shares_name_nothing_it_does_not_have(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in (*SCREEN, *SCREEN_TESTS)}
        self.assertEqual(sorted(name for name, text in texts.items() if text.startswith(SHARED_FLAG)), SHARED)
        types = {name for each in SHARED for name in DECLARED.findall(texts[each])}
        self.assertLessEqual({"ModelTestTwoSteps", "ModelTestRules", "ModelTestLongText", "AppleModelReader"}, types)
        for name, text in (*((name, texts[name]) for name in SHARED), *((path.name, path.read_text(encoding="utf-8")) for path in PHONE_USERS)):
            self.assertLessEqual(set(OWN_TYPE.findall(text)), types, name)

    def test_the_phones_reader_asks_as_method_d_does_with_the_tests_own_code(self):
        for path in (PHONE_READER, PHONE_READER_CALL):
            text = path.read_text(encoding="utf-8")
            for pattern in (REACHES_OUT, OTHER_MODELS, PRIVATE, LOGGING, re.compile(r"<<<|\binstructions\b|LanguageModelSession|\bstreams\b|ModelTestGrowth|ModelTestMeter|round:")):
                self.assertIsNone(pattern.search(text), f"{path.name}: {pattern.pattern[:60]}")
        reader = PHONE_READER.read_text(encoding="utf-8")
        self.assertEqual(reader.count("ModelTestLongText.read("), 1)
        self.assertEqual(reader.count("ModelTestRules.apply(items, text: text)"), 1)
        self.assertNotRegex(reader, r"ModelTestTwoSteps\.|ModelTestByType\.")
        self.assertIn("var asker = ModelTestAsker()", reader)
        self.assertEqual((FOLDER / "ModelTestLongText.swift").read_text(encoding="utf-8").count("first: .everyBooking"), 3)

    def test_the_phones_backend_offers_only_emails_the_model_has_already_seen(self):
        samples = PHONE_SAMPLES.read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"ModelTest\w+(?:\.\w+)?", samples)), {"ModelTestCases.roundOne"})
        offered = re.findall(r'"([\w-]+)"', re.findall(r"seenIds = \[(.+)\]", samples)[0])
        self.assertLessEqual({"round-trip", *offered}, set(re.findall(r'email\("([\w-]+)"', (FOLDER / "ModelTestEmails.swift").read_text(encoding="utf-8"))))
        for path in PHONE_USERS:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?i)unseen", path.name)

    def test_only_the_phones_reader_reads_what_an_email_that_confirms_nothing_lists(self):
        told = {p.name: re.findall(r"setsAside: (?!setsAside)([^,)]+)", p.read_text(encoding="utf-8")) for p in (IOS / "Waypoint").rglob("*.swift")}
        self.assertEqual({name: values for name, values in told.items() if values},
                         {"ModelTestLongText.swift": ["Bool = true"], "ModelTestTwoSteps.swift": ["Bool = true"] * 3, "PhoneBackendEmailReader.swift": ["false"]})

    def test_the_rest_of_the_app_names_the_test_in_two_lines_behind_the_flag(self):
        for path in sorted(IOS.rglob("*.swift")):
            if path not in (*SCREEN, *SCREEN_TESTS, *HOOKS, *PHONE_USERS) and "node_modules" not in path.parts:
                self.assertIsNone(re.search(r"MODEL_TEST|ModelTest|AppleModelReader", path.read_text(encoding="utf-8")), path.name)
        for path, line in HOOKS.items():
            text = path.read_text(encoding="utf-8")
            found = re.findall(r"#if MODEL_TEST\n(.*?)\n\s*#endif", text, re.S)
            self.assertEqual([each.strip() for each in found], [line], path.name)
            self.assertEqual(text.count("ModelTest"), line.count("ModelTest"), path.name)
            self.assertEqual(text.count("MODEL_TEST"), 1, path.name)

    def test_only_the_test_asks_for_background_tasks_and_in_one_file(self):
        users = [p.name for p in sorted(IOS.rglob("*.swift")) if "node_modules" not in p.parts and re.search(r"import BackgroundTasks|\bBG[A-Z]\w+", p.read_text(encoding="utf-8"))]
        self.assertEqual(users, ["ModelTestBackground.swift"])

    def test_every_type_the_test_declares_has_a_name_the_check_above_looks_for(self):
        for path in SCREEN:
            for name in re.findall(r"(?m)^(?:[\w@()]+ )*(?:struct|enum|class|actor|protocol|typealias|extension|func|let|var) (\w+)", path.read_text(encoding="utf-8")):
                self.assertRegex(name, "ModelTest|AppleModelReader", path.name)

    def test_apples_model_is_used_in_one_file_and_only_the_one_on_the_phone(self):
        users = [p.name for p in sorted(IOS.rglob("*.swift")) if "node_modules" not in p.parts and re.search(r"import FoundationModels", p.read_text(encoding="utf-8"))]
        self.assertEqual(users, ["ModelTestScreenTests.swift", "AppleModelReader.swift"])
        steps = (FOLDER / "ModelTestTwoSteps.swift").read_text(encoding="utf-8")
        reader = (FOLDER / "AppleModelReader.swift").read_text(encoding="utf-8")
        self.assertIn("private var model: SystemLanguageModel { .default }", reader)
        self.assertEqual(re.findall(r"LanguageModelSession\((.{13})", reader), ["model: model,"])
        self.assertIn("options.maximumResponseTokens = request.answerLimit", reader)
        same = "to: request.prompt, generating: shape, includeSchemaInPrompt: true, options: options"
        self.assertEqual(re.findall(r"session\.(respond|streamResponse)\((.+?)\)", reader), [("streamResponse", same), ("respond", same)])
        most = re.findall(r"mostBookings = (\d+)", steps)
        self.assertEqual(re.findall(r"confirms none\", \.maximumCount\((\d+)\)", reader), most * 4)
        for path in SCREEN:
            self.assertIsNone(OTHER_MODELS.search(path.read_text(encoding="utf-8")), f"{path.name} names another model")

    def test_answers_are_streamed_only_after_leaving_the_app_and_no_timer_moves_the_progress(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in SCREEN}
        self.assertEqual([name for name, text in texts.items() if "streams = " in text and "var streams = false" not in text], ["ModelTestDiary.swift"])
        self.assertIn("asker.streams = way == .leave", texts["ModelTestDiary.swift"])
        self.assertEqual([name for name, text in texts.items() if "completedUnitCount" in text], ["ModelTestBackground.swift"])
        self.assertNotRegex(texts["ModelTestMeter.swift"], r"\bTask\b|\bTimer\b|sleep")

    def test_every_kind_of_request_has_an_answer_shape_of_its_own(self):
        reader = (FOLDER / "AppleModelReader.swift").read_text(encoding="utf-8")
        asked = re.findall(r"respond\(request, ModelTestGenerated(\w+)\.self\)", reader)
        self.assertEqual(sorted(asked), sorted(set(asked)))
        for shape in asked:
            self.assertEqual(reader.count(f"@Generable\nstruct ModelTestGenerated{shape} {{"), 1, shape)
        for shape in ("Found", "Every", "Sort", "Lines", "Others"):
            self.assertIn(shape, asked)

    def test_no_guide_for_an_email_shows_a_value_the_model_could_answer_with(self):
        reader = (FOLDER / "AppleModelReader.swift").read_text(encoding="utf-8")
        emails = reader[reader.index("// MARK: Which bookings") : reader.index("// MARK: Lounge pages")]
        guides = re.findall(r'@Guide\(description: "([^"]+)"', emails)
        self.assertGreater(len(guides), 40)
        for guide in guides:
            self.assertNotRegex(guide, r"such as|\be\.g\.|\b[A-Z]{1,3} ?\d", guide)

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
        info = plistlib.loads(INFO.read_bytes())
        self.assertEqual([item["UIApplicationShortcutItemType"] for item in info["UIApplicationShortcutItems"]], ["ParkingCode"])
        self.assertEqual(BACKGROUND_KEYS & set(info), set())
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
        self.assertEqual(lines, [
            "if: inputs.phone_backend && github.ref == 'refs/heads/main'", *["if: inputs.phone_backend"] * 3, "if: inputs.model_test", "if: inputs.phone_backend",
            "MODEL_TEST: ${{ inputs.model_test }}", "MODEL_TEST: ${{ inputs.model_test }}", "PHONE_BACKEND: ${{ inputs.phone_backend }}", "if: inputs.phone_backend",
        ])

    def test_info_plist_changes_only_for_a_test_build_and_only_by_the_menu_item_and_the_background_tasks(self):
        self.assertIn("        if: inputs.model_test\n", step(INFO_STEP))
        self.assertLess(TESTFLIGHT.index(INFO_STEP), TESTFLIGHT.index(ARCHIVE))
        for name in ("UIApplicationShortcutItemType string ModelTest", *BACKGROUND_KEYS):
            self.assertEqual(TESTFLIGHT.count(name), step(INFO_STEP).count(name), name)
        ordinary, changed = plistlib.loads(INFO.read_bytes()), info_plist_of_a_test_build()
        added = changed["UIApplicationShortcutItems"].pop()
        self.assertEqual(added["UIApplicationShortcutItemType"], "ModelTest")
        self.assertIn('static let shortcut = "ModelTest"', (FOLDER / "ModelTestWindow.swift").read_text(encoding="utf-8"))
        self.assertEqual({key: changed.pop(key) for key in BACKGROUND_KEYS}["UIBackgroundModes"], ["fetch", "processing"])
        self.assertEqual(changed, ordinary)

    def test_the_background_tasks_that_are_permitted_are_the_ones_the_app_asks_for(self):
        permitted = info_plist_of_a_test_build()["BGTaskSchedulerPermittedIdentifiers"]
        ways = re.findall(r"enum ModelTestWay: .*\{\n    case (.+)\n", (FOLDER / "ModelTestDiary.swift").read_text(encoding="utf-8"))[0].split(", ")
        own = "$(PRODUCT_BUNDLE_IDENTIFIER).model-test."
        self.assertEqual(sorted(permitted), sorted(own + way + (".*" if way == "leave" else "") for way in ways))
        background = (FOLDER / "ModelTestBackground.swift").read_text(encoding="utf-8")
        for line in ('name = "\\(Bundle.main.bundleIdentifier ?? "").model-test"', '{ "\\(name).\\(way.rawValue)" }', 'let own = "\\(identifier(.leave)).\\('):
            self.assertIn(line, background)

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
