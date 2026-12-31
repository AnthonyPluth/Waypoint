import importlib.util
import plistlib
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios"
FOLDER = IOS / "Waypoint" / "PhoneBackend"
CODE = sorted(FOLDER.rglob("*.swift"))
CODE_TESTS = sorted((IOS / "Tests").glob("PhoneBackend*.swift"))
WORKFLOWS = ROOT / ".github/workflows"
HOOK = IOS / "Waypoint" / "ParkingQuickAction.swift"
HOOKED = "if type == PhoneBackendWindow.shortcut { return PhoneBackendWindow.open() }"
CI = (WORKFLOWS / "ios-phone.yml").read_text(encoding="utf-8")
ORDINARY = (WORKFLOWS / "ios.yml").read_text(encoding="utf-8")
SPEC = (IOS / "phone.yml").read_text(encoding="utf-8")
SHARED_WITH_THE_MODEL_TEST = "#if MODEL_TEST || PHONE_BACKEND\n"
SHARE_TYPES = {"ShareLimits", "ShareRequest", "SharedItem"}
BUILT_ON = {
    "ios/Waypoint/ModelTest/**", "ios/Tests/ModelTestFakeModel.swift", "ios/Waypoint/ShareDelivery.swift", "ios/Shared/ShareHandoff.swift", "waypoint/domain/mail/applemodel.py",
    "frontend/src/lib/sharing.ts", "frontend/src/lib/shared-email.svelte.ts", "frontend/src/lib/offline-shell.ts", "frontend/src/lib/components/Shared*.svelte", "frontend/src/pages/SharedEmail.svelte",
}
LISTENS = re.compile(r"\b(NWListener|CFSocket\w*|NetService|bind|listen|accept)\b\s*\(|\bNWListener\b|\bGCDWebServer\w*")
THE_APPS_OWN = re.compile(
    r"\bKeychain\.|\b(LiveKeychainReader|Tokens|Server(?:Session|Client|API|Sync)\w*|UserDefaults|AppStorage|Offline[A-Z]\w+|SavedTrips\w*|Trip[A-Z]\w+|IntentRuntime|Widget\w+|Activity\w*|Arrival\w+"
    r"|Share[A-Z]\w*(?:Delivery|Handoff)|UN[A-Z]\w+|CL[A-Z]\w+|URLSession\w*|HTTPCookie\w*|NotificationCenter|containerURL|WKWebsiteDataStore|webViewUnauthorized)\b"
    r"|websiteDataStore = \.default|httpCookieStore"
)
LOGGING = re.compile(r"\b(os_log|Logger|NSLog|OSLog|OSSignposter)\b|\bprint\s*\(|\bdebugPrint\s*\(|\bdump\s*\(")


def prepare() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ios_phone_backend_prepare", IOS / "PhoneBackend/prepare.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(workflow: str, name: str) -> list[str]:
    start = workflow.index(f"      - name: {name}\n")
    following = workflow.find("\n      - ", start + 1)
    return [line for line in workflow[start:following].splitlines() if line.strip() and not line.strip().startswith("# ")]


class PhoneBackendLimitsTests(unittest.TestCase):
    def test_the_whole_of_every_file_is_behind_the_flag(self):
        self.assertGreater(len(CODE), 2)
        self.assertGreater(len(CODE_TESTS), 1)
        self.assertEqual([path for path in sorted(FOLDER.rglob("*")) if path.is_file()], CODE)
        for path in (*CODE, *CODE_TESTS):
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual((lines[0], lines[-1]), ("#if PHONE_BACKEND", "#endif"), path.name)
            depth = 0
            for number, line in enumerate(lines[:-1]):
                word = line.strip().split(" ")[0]
                depth += {"#if": 1, "#endif": -1}.get(word, 0)
                self.assertGreater(depth, 0, f"{path.name}:{number + 1} is outside the flag")
                self.assertFalse(depth == 1 and word in ("#else", "#elseif"), f"{path.name}:{number + 1}")

    def test_the_rest_of_the_app_names_it_in_one_line_behind_the_flag(self):
        text = HOOK.read_text(encoding="utf-8")
        self.assertEqual([each.strip() for each in re.findall(r"#if PHONE_BACKEND\n(.*?)\n\s*#endif", text, re.S)], [HOOKED])
        self.assertEqual((text.count("PhoneBackend"), text.count("PHONE_BACKEND")), (HOOKED.count("PhoneBackend"), 1))
        for path in sorted(IOS.rglob("*.swift")):
            if path != HOOK and path not in CODE and path not in CODE_TESTS and not {"node_modules", "build", "device"} & set(path.parts):
                text = path.read_text(encoding="utf-8")
                if path.name.startswith("ModelTest") or path.name == "AppleModelReader.swift":
                    text = text.removeprefix(SHARED_WITH_THE_MODEL_TEST)
                self.assertIsNone(re.search(r"PHONE_BACKEND|PhoneBackend|PhonePython|import Python", text), path.name)

    def test_every_type_it_declares_has_a_name_the_check_above_looks_for(self):
        for path in (*CODE, *CODE_TESTS):
            for name in re.findall(r"(?m)^(?:[\w@()]+ )*(?:struct|enum|class|actor|protocol|typealias|func|let|var) (\w+)", path.read_text(encoding="utf-8")):
                self.assertRegex(name, "PhoneBackend|PhonePython", path.name)

    def test_an_ordinary_build_has_no_flag_no_python_and_no_new_file(self):
        self.assertRegex((IOS / "Config.xcconfig").read_text(encoding="utf-8"), r"(?m)^WAYPOINT_PHONE_BACKEND =$")
        project = (IOS / "project.yml").read_text(encoding="utf-8")
        self.assertEqual(project.count("$(WAYPOINT_PHONE_BACKEND)"), 2)
        self.assertEqual(re.findall(r"(?i)python|phone_?-?backend|phone\.yml", project.replace("$(WAYPOINT_PHONE_BACKEND)", "")), [])
        self.assertIsNone(re.search(r"(?i)phone[_-]?backend|phone\.yml|import python", ORDINARY))
        self.assertNotIn("PhoneBackend", (IOS / "Waypoint/Info.plist").read_text(encoding="utf-8"))

    def test_the_test_build_adds_python_and_the_backend_and_leaves_info_plist_alone(self):
        self.assertIn("include:\n  - project.yml\n", SPEC)
        self.assertEqual(re.findall(r"(?m)^      - path: (.+)$", SPEC), ["PhoneBackend/build/backend"])
        self.assertEqual(SPEC.count("WAYPOINT_PHONE_BACKEND: PHONE_BACKEND"), 1)
        before, tests = SPEC.split("  WaypointTests:\n")
        self.assertIsNone(re.search(r"(?i)info\.?plist|entitlements|bundle_?id", before))
        self.assertEqual(re.sub(r"(?m)^ *#.*\n", "", tests), '    settings:\n      base: *phone\n      configs:\n        Debug:\n          GENERATE_INFOPLIST_FILE: "YES"\n')
        self.assertEqual(set(plistlib.loads((IOS / "Waypoint/Info.plist").read_bytes())) & {"UIBackgroundModes", "NSBonjourServices"}, set())

    def test_it_opens_no_listening_socket(self):
        for path in CODE:
            self.assertIsNone(LISTENS.search(path.read_text(encoding="utf-8")), path.name)
        for name in ("NWListener(using: .tcp)", "bind(mine, address, size)", "CFSocketCreate("):
            self.assertIsNotNone(LISTENS.search(name), name)
        python = (FOLDER / "PhonePython.swift").read_text(encoding="utf-8")
        self.assertIn('strcmp(event, "socket.bind") == 0', python)
        self.assertLess(python.index("PySys_AddAuditHook(refuseListening, nil)"), python.index("Py_InitializeFromInitConfig("))

    def test_python_is_given_the_reader_before_the_backend_starts_and_its_lock_back_while_the_model_works(self):
        start = (FOLDER / "PhoneBackend.swift").read_text(encoding="utf-8")
        self.assertEqual(start.count("use_reader"), 1)
        self.assertLess(start.index('Self.phone("use_reader")'), start.index('Self.phone("start")'))
        call = (FOLDER / "PhoneBackendReaderCall.swift").read_text(encoding="utf-8")
        order = [call.index(each) for each in ("PyUnicode_AsUTF8AndSize(argument", "PyEval_SaveThread()", "await read(text)", "reply.given.wait()", "PyEval_RestoreThread(state)", "PyUnicode_FromStringAndSize(")]
        self.assertEqual(order, sorted(order))
        self.assertNotRegex(call, r"\btry!|fatalError|precondition")

    def test_it_reaches_nothing_of_the_apps_own_and_logs_nothing(self):
        for path in CODE:
            text = path.read_text(encoding="utf-8")
            for pattern in (THE_APPS_OWN, LOGGING):
                found = pattern.search(text)
                self.assertIsNone(found, f"{path.name}: {found and found.group(0)}")
        for name in ("Keychain.set(", "ServerSession.shared", "OfflineStore(", "UserDefaults.standard", "WidgetCenter.shared", "UNUserNotificationCenter.current()", "WKWebsiteDataStore.default()", "URLSession.shared"):
            self.assertIsNotNone(THE_APPS_OWN.search(name), name)
        web = (FOLDER / "PhoneBackendWeb.swift").read_text(encoding="utf-8")
        self.assertLess(web.index("configuration.websiteDataStore = .nonPersistent()"), web.index("WKWebView(frame: .zero, configuration: configuration)"))

    def test_the_screen_that_reads_an_email_takes_nothing_from_the_share_sheets_inbox_and_asks_only_the_phones_backend(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        self.assertEqual({name for text in texts.values() for name in re.findall(r"\bShared?[A-Z]\w*", text)}, SHARE_TYPES | {"ShareLink"})
        self.assertEqual([name for name, text in texts.items() if "/api/review/share" in re.sub(r"(?m)^\s*///.*$", "", text)], ["PhoneBackendReadEmail.swift"])
        view = texts["PhoneBackendReadEmailView.swift"]
        self.assertEqual(re.findall(r"PhoneBackend\.shared\S*", view), ["PhoneBackend.shared.handle($0)"])
        self.assertIn("The email isn’t kept: not its subject, its text or its layout.", view)
        self.assertIn("for a parking booking, the one picture that looks like its gate code, encrypted.", view)
        self.assertNotRegex(view, r"(?i)nothing of (it|the email) is kept")
        self.assertEqual([line.strip() for line in texts["PhoneBackendView.swift"].splitlines() if "ReadEmail" in line],
                         ['Button("Read an email") { PhoneBackendReadEmailScreen.open(session) }.disabled(session.state != .open)'])

    def test_a_waiting_email_is_in_memory_only_and_goes_once_to_the_phones_own_page(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        handover, bridge = texts["PhoneBackendHandover.swift"], texts["PhoneBackendBridge.swift"]
        for text in (handover, bridge):
            self.assertIsNone(re.search(r"\bwrite\(|FileManager|FileHandle|UIPasteboard|URL\(|URLComponents|contentsOf|Codable|SecItem|try!|fatalError|precondition", text))
        self.assertIn("            defer { held = nil }\n            return held\n", handover)
        answer = handover[handover.index("func answer(") :]
        self.assertLess(answer.index("Self.isItsPage("), answer.index("held"))
        self.assertIn("isMainFrame && scheme.lowercased() == PhoneBackendAddress.scheme && host.lowercased() == PhoneBackendAddress.host", handover)
        self.assertIn("scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame", bridge)
        self.assertEqual(re.findall(r'evaluateJavaScript\("(.*?)", completionHandler', bridge), ["window.dispatchEvent(new Event('waypointshare'));"])
        backend = texts["PhoneBackend.swift"]
        stop = backend[backend.index("func stopServer()") :]
        self.assertLess(stop.index("PhoneBackendHandover.shared.drop()"), stop.index("threads.run"))

    def test_the_page_asks_the_phone_by_a_name_that_only_the_phones_web_view_answers(self):
        name = re.findall(r'static let name = "(.+)"', (FOLDER / "PhoneBackendBridge.swift").read_text(encoding="utf-8"))
        page = (ROOT / "frontend/src/lib/offline-shell.ts").read_text(encoding="utf-8")
        self.assertEqual(name, re.findall(r'PHONE_HANDLER = "(.+)"', page))
        self.assertEqual([path.name for path in sorted((IOS / "Waypoint").rglob("*.swift")) if name[0] in path.read_text(encoding="utf-8")], ["PhoneBackendBridge.swift"])
        self.assertEqual([path.name for path in CODE if "PhoneBackendBridge()" in path.read_text(encoding="utf-8")], ["PhoneBackendWeb.swift"])
        self.assertIn('SHARE_EVENT = "waypointshare"', (ROOT / "frontend/src/lib/sharing.ts").read_text(encoding="utf-8"))

    def test_an_email_is_read_by_the_page_or_by_the_screen_and_never_by_both(self):
        view = (FOLDER / "PhoneBackendReadEmailView.swift").read_text(encoding="utf-8")
        self.assertIn("if opensConfirm { handOver(email) } else { await read(email) }", view)
        self.assertEqual(len(re.findall(r"(?:await |reading\.)read\(", view)), 1)
        self.assertEqual(len(re.findall(r"\bhandOver\(email\)", view)), 1)

    def test_the_key_is_kept_apart_from_the_apps_own_and_on_this_device_only(self):
        key = (FOLDER / "PhoneBackendKey.swift").read_text(encoding="utf-8")
        own = re.findall(r'static let service = "(.+)"', (IOS / "Waypoint/Keychain.swift").read_text(encoding="utf-8"))
        self.assertEqual(len(own), 1)
        self.assertEqual(re.findall(r'service = "(.+)"', key), ["phone-backend-test"])
        self.assertNotIn(own[0], key)
        self.assertEqual(set(re.findall(r"kSecAttrAccessible\w+", key)), {"kSecAttrAccessibleWhenUnlockedThisDeviceOnly"})
        users = [path.name for path in CODE if re.search(r"\bSecItem", path.read_text(encoding="utf-8"))]
        self.assertEqual(users, ["PhoneBackendKey.swift"])

    def test_every_screen_and_key_test_runs_in_a_launch_of_its_own_kind(self):
        ran = [line.split()[2:] for line in re.findall(r"run: (PhoneBackend/simulator-tests\.sh .+)", CI)]
        self.assertEqual(ran, [["PhoneBackendPythonTests", "PhoneBackendRulesTests", "PhoneBackendHandoverTests"], ["PhoneBackendReaderTests", "PhoneBackendReadEmailTests"], ["PhoneBackendFirstLaunchTests"], ["PhoneBackendLaterLaunchTests"], ["PhoneBackendScreenTests"], ["PhoneBackendScreenLaterTests"],
                               ["PhoneBackendReadEmailScreenTests"], ["PhoneBackendConfirmScreenTests"]])
        declared = re.findall(r"final class (\w+): XCTestCase", "".join(path.read_text(encoding="utf-8") for path in CODE_TESTS))
        self.assertEqual(sorted(declared), sorted(name for names in ran for name in names))

    def test_this_workflow_uploads_nothing_and_has_no_certificate(self):
        self.assertIsNone(re.search(r"altool|secrets\.|environment:|exportArchive|DEVELOPMENT_TEAM", CI))
        self.assertEqual(re.findall(r"CODE_SIGNING_ALLOWED=(\w+)", CI), ["YES", "NO"])
        self.assertEqual(re.findall(r"CODE_SIGN_IDENTITY=(\S*)", CI), ["-", '""'])

    def test_the_build_for_a_real_iphone_is_looked_through_for_what_apple_refuses(self):
        self.assertIn('-destination "generic/platform=iOS"', CI)
        self.assertIn("python3 -I ios/PhoneBackend/check-bundle.py ios/device/Build/Products/Release-iphoneos/Waypoint.app", CI)

    def test_it_runs_only_for_its_own_files_and_the_gate_does_not_name_it(self):
        triggers = CI[CI.index("\non:\n") : CI.index("\npermissions:\n")]
        self.assertNotIn("push:", triggers)
        paths = re.findall(r"(?m)^      - (.+)$", triggers)
        self.assertGreater(len(paths), 5)
        for path in set(paths) - BUILT_ON:
            self.assertRegex(path, r"(?i)phone")
        self.assertLessEqual(BUILT_ON, set(paths))
        texts = {path.relative_to(ROOT): path.read_text(encoding="utf-8") for path in IOS.rglob("*.swift")}
        compiled = [path for path, text in texts.items() if text.startswith(SHARED_WITH_THE_MODEL_TEST)]
        self.assertGreater(len(compiled), 10)
        declared = {name: path for path, text in texts.items() for name in re.findall(r"(?m)^(?:struct|enum) (\w+)", text) if name in SHARE_TYPES}
        self.assertEqual(set(declared), SHARE_TYPES)
        self.assertEqual([path for path in (*compiled, *declared.values()) if not any(path.full_match(trigger) for trigger in paths)], [])
        self.assertNotIn("iOS phone backend", (WORKFLOWS / "merge-gate.yml").read_text(encoding="utf-8"))

    def test_the_mac_is_set_up_as_for_the_ordinary_build(self):
        for name in ("Select Xcode 27.2 and require the iOS 27 SDK", "Install XcodeGen", "Pick an iPhone simulator"):
            self.assertEqual(step(CI, name), step(ORDINARY, name), name)


class PhoneBackendPrepareTests(unittest.TestCase):
    def test_the_download_is_pinned_by_version_and_hash(self):
        module = prepare()
        self.assertRegex(module.SUPPORT_SHA256, r"^[0-9a-f]{64}$")
        self.assertRegex(module.SUPPORT_URL, r"^https://github\.com/beeware/Python-Apple-support/releases/download/3\.14-b(\d+)/Python-3\.14-iOS-support\.b\1\.tar\.gz$")

    def test_a_download_that_is_not_the_pinned_one_is_refused_and_thrown_away(self):
        module = prepare()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(module, "BUILD", Path(tmp) / "build"):
            archive = Path(tmp) / "python.tar.gz"
            archive.write_bytes(b"something else")
            with self.assertRaisesRegex(SystemExit, "is not the file that was pinned"):
                module.fetch_python(archive)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_the_packages_are_the_locked_ones_with_their_hashes(self):
        module = prepare()
        locked = {each["name"]: each for each in tomllib.loads((ROOT / "poetry.lock").read_text(encoding="utf-8"))["package"]}
        lines = module.requirements(module.PACKAGES).splitlines()
        self.assertEqual([line.split("==")[0] for line in lines], module.PACKAGES)
        for line in lines:
            name, version, *hashes = re.split(r"==| --hash=", line)
            self.assertEqual(version, locked[name]["version"])
            self.assertEqual(sorted(hashes), sorted(each["hash"] for each in locked[name]["files"]))
            self.assertIn("main", locked[name]["groups"])

    def test_every_package_but_markupsafe_comes_without_compiled_code(self):
        locked = {each["name"]: each for each in tomllib.loads((ROOT / "poetry.lock").read_text(encoding="utf-8"))["package"]}
        needs_building = [name for name in prepare().PACKAGES if not any(each["file"].endswith("-none-any.whl") for each in locked[name]["files"])]
        self.assertEqual(needs_building, ["markupsafe"])
        self.assertFalse({"cryptography", "cffi", "psycopg", "psycopg-binary", "aiohttp"} & set(prepare().PACKAGES))


if __name__ == "__main__":
    unittest.main()
