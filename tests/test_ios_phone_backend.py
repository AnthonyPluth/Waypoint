import hashlib
import importlib.util
import plistlib
import re
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

from waypoint.server.api.backups import MAX_RESTORE_BODY

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios"
FOLDER = IOS / "Waypoint" / "PhoneBackend"
CODE = sorted(FOLDER.rglob("*.swift"))
CODE_TESTS = sorted((IOS / "Tests").glob("PhoneBackend*.swift"))
WORKFLOWS = ROOT / ".github/workflows"
HOOKED = "if type == PhoneBackendWindow.shortcut { return PhoneBackendWindow.open() }"
HOOKS = {
    "ParkingQuickAction.swift": [HOOKED],
    "WaypointApp.swift": [
        "case onThisIPhone",
        ".onReceive(PhoneBackendUse.changes) { Task { await open() } }",
        "PhoneBackendStartView { await open() }\n#else\nConnectView { await open() }",
        "case .onThisIPhone:\nPhoneBackendAppView(session: .app) { phase = .starting }",
        "if PhoneBackendChoice.app.opens(savedServer: await ServerSession.shared.standing() == .connected) {\n"
        "await PhoneBackendInbox.app.use { await ServerSession.shared.standing() == .notConnected }\nphase = .onThisIPhone\nreturn\n}",
    ],
    "ShareHandoff.swift": [
        "if staysOnThePhone { [bytes(item.id), json(item.id)].forEach(protect) }",
        "/// Whether Waypoint is used without a server: the app then keeps this folder out of backups, which is also how the extension knows.\n"
        "var staysOnThePhone: Bool { (try? URL(fileURLWithPath: directory.path).resourceValues(forKeys: [.isExcludedFromBackupKey]))?.isExcludedFromBackup == true }\n\n"
        "/// Keeps the folder out of iCloud and computer backups, and what is in it readable only while the iPhone is unlocked. `clear` ends that with the folder.\n"
        "func stayOnThePhone() throws {\ntry fileManager.createDirectory(at: directory, withIntermediateDirectories: true)\nvar folder = directory\nvar values = URLResourceValues()\n"
        "values.isExcludedFromBackup = true\ntry folder.setResourceValues(values)\nprotect(directory)\n"
        "try fileManager.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).forEach(protect)\n}\n\n"
        "private func protect(_ place: URL) { try? fileManager.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: place.path) }\n\n"
        "/// Such a file can't be read while the iPhone is locked. That doesn't make it a broken one.\n"
        "private func isLocked(_ id: String) -> Bool { staysOnThePhone && fileManager.fileExists(atPath: json(id).path) && (try? Data(contentsOf: json(id))) == nil }",
        "if isLocked(id) { continue }",
    ],
    "ConnectView.swift": ["form.navigationBarBackButtonHidden(working)\n#else\nNavigationStack { form }"],
    "ArrivalTap.swift": [
        "PhoneBackendReminderTap.open(identifier: request.identifier, userInfo: request.content.userInfo)",
        "if PhoneBackendReminderTap.isOurs(notification.request.identifier) { return completionHandler([.banner, .list, .sound]) }",
    ],
}
FIRST_SCREEN = {
    "On this iPhone": "Your trips stay on this phone. No server needed.",
    "With a server": "Connect to the Waypoint you or someone you know runs.",
}
WORKS = ["Trips, stats and maps", "Reminders", "Booking emails you share to Waypoint", "Flight status, with your own key"]
NEEDS_A_SERVER = ["Flight alerts", "Finding bookings in Gmail", "Sharing trips with other people", "Waypoint in a browser, and AI assistants"]
KEPT_ONLY_HERE = "Your trips are kept only on this iPhone. If you lose it or delete Waypoint, you need a backup to get them back."
NOT_BUILT_YET = "**The second screen promises these, which aren’t built yet:** "
CI = (WORKFLOWS / "ios-phone.yml").read_text(encoding="utf-8")
ORDINARY = (WORKFLOWS / "ios.yml").read_text(encoding="utf-8")
SPEC = (IOS / "phone.yml").read_text(encoding="utf-8")
SHARED_WITH_THE_MODEL_TEST = "#if MODEL_TEST || PHONE_BACKEND\n"
SHARE_TYPES = {"ShareLimits", "ShareRequest", "SharedItem"}
INBOX_TYPES = {"ShareInbox", "ShareAnswer", "ShareNotice"}
BUILT_ON = {
    "ios/Waypoint/ModelTest/**", "ios/Tests/ModelTestFakeModel.swift", "ios/Waypoint/ShareDelivery.swift", "ios/Shared/ShareHandoff.swift", "waypoint/domain/mail/applemodel.py",
    "frontend/src/lib/sharing.ts", "frontend/src/lib/shared-email.svelte.ts", "frontend/src/lib/offline-shell.ts", "frontend/src/lib/components/Shared*.svelte", "frontend/src/pages/SharedEmail.svelte",
    "frontend/src/lib/components/settings/DataSection.svelte", "frontend/src/lib/backup-password.ts", "waypoint/server/api/backups.py", "waypoint/storage/backup.py", "waypoint/storage/lockedkey.py",
    "waypoint/domain/reminders.py",
}
HOOKED_IN = {"ios/Waypoint/WaypointApp.swift", "ios/Waypoint/ConnectView.swift", "ios/Waypoint/ArrivalTap.swift"}
LISTENS = re.compile(r"\b(NWListener|CFSocket\w*|NetService|bind|listen|accept)\b\s*\(|\bNWListener\b|\bGCDWebServer\w*")
THE_APPS_OWN = re.compile(
    r"\bKeychain\.|\b(LiveKeychainReader|Tokens|Server(?:Session|Client|API|Sync)\w*|UserDefaults|AppStorage|Offline[A-Z]\w+|SavedTrips\w*|Trip[A-Z]\w+|IntentRuntime|Widget\w+|Activity\w*|Arrival\w+"
    r"|Share[A-Z]\w*(?:Delivery|Handoff)|UN[A-Z]\w+|CL[A-Z]\w+|URLSession\w*|HTTPCookie\w*|NotificationCenter|containerURL|WKWebsiteDataStore|webViewUnauthorized)\b"
    r"|websiteDataStore = \.default|httpCookieStore"
)
NOTIFICATIONS = "PhoneBackendNotifications.swift"
HANDLES_REMINDERS = "PhoneBackendRemindersInTheApp.swift"
OF_IOS_NOTIFICATIONS = re.compile(r"\bUN(?:UserNotificationCenter|AuthorizationStatus|MutableNotificationContent|NotificationRequest|CalendarNotificationTrigger)\b")
LOGGING = re.compile(r"\b(os_log|Logger|NSLog|OSLog|OSSignposter)\b|\bprint\s*\(|\bdebugPrint\s*\(|\bdump\s*\(")


def prepare() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ios_phone_backend_prepare", IOS / "PhoneBackend/prepare.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hooks(path: Path) -> tuple[list[str], str]:
    text = path.read_text(encoding="utf-8")
    blocks = re.compile(r"[ ]*#if PHONE_BACKEND\n(?P<phone>.*?)(?:[ ]*#else\n(?P<ordinary>.*?))?[ ]*#endif\n", re.S)
    found = [re.sub(r"(?m)^ +", "", each[0]).split("\n", 1)[1].removesuffix("\n#endif\n") for each in blocks.finditer(text)]
    return found, blocks.sub(lambda each: each["ordinary"] or "", text)


def function(source: str, name: str) -> str:
    start = source.index(f"func {name}(")
    return source[start : source.index("\n    }\n", start)]


def quoted(source: str, name: str) -> list[str]:
    return re.findall(r'^\s*"(.+)",$', source[source.index(f"static let {name} = [") :].split("]")[0], re.M)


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

    def test_the_rest_of_the_app_names_it_only_in_these_lines_behind_the_flag(self):
        for path in sorted(IOS.rglob("*.swift")):
            if path not in CODE and path not in CODE_TESTS and not {"node_modules", "build", "device"} & set(path.parts):
                found, ordinary = hooks(path)
                if path.name.startswith("ModelTest") or path.name == "AppleModelReader.swift":
                    ordinary = ordinary.removeprefix(SHARED_WITH_THE_MODEL_TEST)
                self.assertEqual(found, HOOKS.get(path.name, []) if path.parent in (IOS / "Waypoint", IOS / "Shared") else [], path.name)
                self.assertIsNone(re.search(r"PHONE_BACKEND|PhoneBackend|PhonePython|import Python|(?i:onThisIPhone)", ordinary), path.name)

    def test_an_ordinary_build_opens_as_it_did(self):
        app = hooks(IOS / "Waypoint/WaypointApp.swift")[1]
        self.assertIn("        case .connect:\n            ConnectView { await open() }\n        case .signedOut:\n", app)
        self.assertIn("    private func open() async {\n        Task { await ServerSession.shared.retryPendingRevocations() }\n        switch LaunchDecision.of(await ServerSession.shared.standing()) {\n", app)
        form = hooks(IOS / "Waypoint/ConnectView.swift")[1]
        self.assertIn("    private var screen: some View {\n        NavigationStack { form }\n    }\n", form)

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
        before, extension, tests = re.split(r"  WaypointShare:\n|  WaypointTests:\n", SPEC)
        self.assertEqual(re.sub(r"(?m)^ *#.*\n", "", extension), "    settings:\n      base:\n        SWIFT_ACTIVE_COMPILATION_CONDITIONS: $(inherited) PHONE_BACKEND\n")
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
            if path.name == NOTIFICATIONS:
                text = OF_IOS_NOTIFICATIONS.sub("", text)
            for pattern in (THE_APPS_OWN, LOGGING):
                found = pattern.search(text)
                self.assertIsNone(found, f"{path.name}: {found and found.group(0)}")
        for name in ("Keychain.set(", "ServerSession.shared", "OfflineStore(", "UserDefaults.standard", "WidgetCenter.shared", "UNUserNotificationCenter.current()", "WKWebsiteDataStore.default()", "URLSession.shared"):
            self.assertIsNotNone(THE_APPS_OWN.search(name), name)
        web = (FOLDER / "PhoneBackendWeb.swift").read_text(encoding="utf-8")
        self.assertLess(web.index("configuration.websiteDataStore = .nonPersistent()"), web.index("WKWebView(frame: .zero, configuration: configuration)"))

    def test_its_reminders_are_told_from_the_apps_other_notifications_and_never_touch_them(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        center = texts[NOTIFICATIONS]
        self.assertEqual([name for name, text in texts.items() if re.search(r"\bUN[A-Z]\w+|UserNotifications", text)], [NOTIFICATIONS])
        prefix = re.search(r'static let prefix = "(.+)"', center)
        assert prefix is not None
        self.assertEqual([path.name for path in sorted((IOS / "Waypoint").rglob("*.swift")) if prefix.group(1) in path.read_text(encoding="utf-8")], [NOTIFICATIONS])
        self.assertNotIn("removeAll", center)
        for removal in re.findall(r"remove\w+NotificationRequests?\(.*|removeDeliveredNotifications\(.*", center):
            self.assertRegex(removal, r"Self\.prefix \+|\.filter\(Self\.isOurs\)")
        self.assertEqual(len(re.findall(r"UNNotificationRequest\(identifier: prefix \+ reminder\.id,", center)), 1)
        self.assertEqual(set(re.findall(r"content\.(\w+) = (.+)", center)), {("title", "reminder.title"), ("body", "reminder.body"), ("sound", ".default"), ("userInfo", "reminder.marks")})
        self.assertIn('var marks: [String: String] { ["ref": ref, "page": page, "time": local ?? String(comes)] }', texts["PhoneBackendReminders.swift"])
        self.assertNotRegex(center, r"badge|[rR]emoteNotification|\.delegate|attachments|timeSensitive|critical")

    def test_ios_is_asked_only_when_a_reminder_is_turned_on_and_only_the_apps_own_trips_have_any(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        asking = {name: len(re.findall(r"requestAuthorization\(|(?:notifications|reminders)\.ask\(\)", text)) for name, text in texts.items()}
        self.assertEqual({name: count for name, count in asking.items() if count}, {NOTIFICATIONS: 1, "PhoneBackendReminders.swift": 1, HANDLES_REMINDERS: 1})
        self.assertIn('case "allow": await reminders.ask()', texts[HANDLES_REMINDERS])
        session = texts["PhoneBackendSession.swift"]
        self.assertIn("reminders = folder == .app ? .app : nil", session)
        self.assertEqual(len(re.findall(r"\breminders = ", session)), 1)
        self.assertIn("left: { Task { @MainActor in PhoneBackendReminders.app.leave() } }", texts["PhoneBackendUse.swift"])
        section = (ROOT / "frontend/src/lib/components/settings/PhoneRemindersSection.svelte").read_text(encoding="utf-8")
        self.assertEqual(section.count('"allow"'), 1)
        self.assertIn("asks = wanted[kind] && !allowed;\n      await save(wanted);\n      iphone = await phoneReminders(asks ? \"allow\" : \"state\");\n", section)

    def test_the_screen_that_reads_an_email_takes_nothing_from_the_share_sheets_inbox_and_asks_only_the_phones_backend(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        inbox = texts.pop("PhoneBackendInbox.swift")
        self.assertEqual(set(re.findall(r"\bShared?[A-Z]\w*", inbox)) - {"ShareDelivery"}, SHARE_TYPES - {"ShareLimits"} | INBOX_TYPES)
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
        self.assertEqual([path.name for path in CODE if "PhoneBackendBridge(" in path.read_text(encoding="utf-8")], ["PhoneBackendWeb.swift"])
        self.assertIn("PhoneBackendBridge(inbox: inbox, ", (FOLDER / "PhoneBackendWeb.swift").read_text(encoding="utf-8"))
        self.assertIn('SHARE_EVENT = "waypointshare"', (ROOT / "frontend/src/lib/sharing.ts").read_text(encoding="utf-8"))

    def test_shared_items_are_taken_only_without_a_server_and_only_by_the_apps_own_session(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        inbox = texts["PhoneBackendInbox.swift"]
        self.assertIn("guard isWithoutServer(), await noServerIsSaved(), isWithoutServer() else { return nil }\n        return inbox()\n", inbox)
        self.assertIn("noServerIsSaved: @escaping @Sendable () async -> Bool = { false }", inbox)
        self.assertEqual(len(re.findall(r"\binbox\(\)", inbox)), 2)
        self.assertIn("case .accepted, .refused:\n            answered.insert(id)\n            inbox()?.remove(id)\n", inbox)
        self.assertEqual({name for name, text in texts.items() if re.search(r"ShareInbox\b", text)}, {"PhoneBackendInbox.swift"})
        self.assertEqual([line.strip() for line in texts["PhoneBackendSession.swift"].splitlines() if "inbox" in line], ["let page = PhoneBackendWeb(phone: phone, inbox: folder == .app ? .app : nil, reminders: reminders, tell: { [weak self] in self?.report.laterTroubles.append($0) })"])
        self.assertIn("inbox: PhoneBackendInbox? = nil", texts["PhoneBackendWeb.swift"])
        self.assertIn("inbox: PhoneBackendInbox? = nil", texts["PhoneBackendBridge.swift"])
        bridge = texts["PhoneBackendBridge.swift"]
        self.assertLess(bridge.index("handover.answer("), bridge.index("inbox?.next()"))

    def test_the_page_hears_of_a_waiting_item_by_a_name_of_its_own(self):
        told = re.findall(r"new Event\('(.+?)'\)", (FOLDER / "PhoneBackendInboxAtTheFront.swift").read_text(encoding="utf-8"))
        self.assertEqual(told, re.findall(r'WAITING_EVENT = "(.+)"', (ROOT / "frontend/src/lib/sharing.ts").read_text(encoding="utf-8")))

    def test_an_email_is_read_by_the_page_or_by_the_screen_and_never_by_both(self):
        view = (FOLDER / "PhoneBackendReadEmailView.swift").read_text(encoding="utf-8")
        self.assertIn("if opensConfirm { handOver(email) } else { await read(email) }", view)
        self.assertEqual(len(re.findall(r"(?:await |reading\.)read\(", view)), 1)
        self.assertEqual(len(re.findall(r"\bhandOver\(email\)", view)), 1)

    def test_the_key_is_kept_apart_from_the_apps_own_and_on_this_device_only(self):
        key = (FOLDER / "PhoneBackendKey.swift").read_text(encoding="utf-8")
        own = re.findall(r'static let service = "(.+)"', (IOS / "Waypoint/Keychain.swift").read_text(encoding="utf-8"))
        self.assertEqual(len(own), 1)
        self.assertEqual(sorted(re.findall(r'service(?: =|:) "(.+)"', key)), ["on-this-iphone", "phone-backend-test"])
        self.assertNotIn(own[0], key)
        self.assertEqual(set(re.findall(r"kSecAttrAccessible\w+", key)), {"kSecAttrAccessibleWhenUnlockedThisDeviceOnly"})
        users = [path.name for path in CODE if re.search(r"\bSecItem", path.read_text(encoding="utf-8"))]
        self.assertEqual(users, ["PhoneBackendKey.swift"])

    def test_every_screen_and_key_test_runs_in_a_launch_of_its_own_kind(self):
        ran = [line.split()[2:] for line in re.findall(r"run: (PhoneBackend/simulator-tests\.sh .+)", CI)]
        self.assertEqual(ran, [["PhoneBackendPythonTests", "PhoneBackendRulesTests", "PhoneBackendChoiceTests", "PhoneBackendHandoverTests", "PhoneBackendInboxTests"], ["PhoneBackendReaderTests", "PhoneBackendReadEmailTests"], ["PhoneBackendFirstLaunchTests"], ["PhoneBackendLaterLaunchTests"], ["PhoneBackendBackupTests"], ["PhoneBackendRemindersTests", "PhoneBackendRemindersPageTests"], ["PhoneBackendScreenTests"],
                               ["PhoneBackendScreenLaterTests"], ["PhoneBackendReadEmailScreenTests"], ["PhoneBackendConfirmScreenTests"], ["PhoneBackendShareSheetTests"], ["PhoneBackendStartTests"], ["PhoneBackendStartLaterTests"], ["PhoneBackendSavedServerTests"]])
        declared = re.findall(r"final class (\w+): XCTestCase", "".join(path.read_text(encoding="utf-8") for path in CODE_TESTS))
        self.assertEqual(sorted(declared), sorted(name for names in ran for name in names))

    def test_a_file_too_big_to_restore_is_refused_in_the_page_as_a_server_refuses_it(self):
        pages = (FOLDER / "PhoneBackendPages.swift").read_text(encoding="utf-8")
        limit = re.search(r"static let largestFile = (\d+) << 20", pages)
        assert limit is not None
        self.assertEqual(int(limit.group(1)) << 20, MAX_RESTORE_BODY)
        error = re.search(r'body\.size > \\\(largestFile\)\) return new Response\(JSON\.stringify\(\{ error: "(.+?)" \}\), \{ status: 413', pages)
        assert error is not None
        self.assertIn(f'"{error.group(1)}" if n > limit', (ROOT / "waypoint/server/handler.py").read_text(encoding="utf-8"))

    def test_a_backup_being_saved_is_a_protected_file_that_is_removed_again(self):
        writes = [(path.name, each) for path in CODE for each in re.findall(r"\S*(?:body|data)\.write\(to: .+", path.read_text(encoding="utf-8"))]
        self.assertEqual(writes, [("PhoneBackendSaving.swift", "backup.data.write(to: file, options: [.withoutOverwriting, .completeFileProtectionUnlessOpen])")])
        saving = (FOLDER / "PhoneBackendSaving.swift").read_text(encoding="utf-8")
        self.assertLess(saving.index("try folder.prepare()"), saving.index("backup.data.write(to: file"))
        save = function(saving, "save")
        self.assertLess(save.index("defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }"), save.index("await share(file, view)"))
        self.assertLess(save.index("await share(file, view)"), save.index("phone.backupSaved()"))
        starting = (FOLDER / "PhoneBackendSession.swift").read_text(encoding="utf-8").split("private func start(_ run: inout PhoneBackendRun)")[1]
        self.assertLess(starting.index("PhoneBackendSaving.removeLeftovers(chosenFilesToo: folder == .app)"), starting.index("startServer("))

    def test_only_the_phones_own_page_hands_a_backups_password_over_and_never_in_an_address(self):
        handlers = [(path.name, each) for path in CODE for each in re.findall(r"class \w+: NSObject, WKScriptMessageHandler\w*", path.read_text(encoding="utf-8"))]
        self.assertEqual(handlers, [("PhoneBackendBridge.swift", "class PhoneBackendBridge: NSObject, WKScriptMessageHandlerWithReply")])
        bridge, saving = ((FOLDER / f"PhoneBackend{name}.swift").read_text(encoding="utf-8") for name in ("Bridge", "Saving"))
        received = function(bridge, "userContentController")
        asked = received[received.index('request["type"] as? String == "saveBackup"') :]
        self.assertIn('{ type: "saveBackup"; password: string }', (ROOT / "frontend/src/lib/offline-shell.ts").read_text(encoding="utf-8"))
        guard = asked[asked.index("guard ") : asked.index("return (nil")]
        self.assertIn("PhoneBackendHandover.isItsPage(scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame),", guard)
        self.assertLess(asked.index("return (nil"), asked.index("await save("))
        users = {path.name for path in CODE if re.search(r"\bpassword\b", path.read_text(encoding="utf-8"))}
        self.assertEqual(users, {"PhoneBackend.swift", "PhoneBackendBridge.swift", "PhoneBackendSaving.swift"})
        for text in (bridge, saving):
            self.assertIsNone(re.search(r"URL\w*\([^)]*password|technical[^\n]*password|UserDefaults|Keychain", text))

    def test_an_email_shared_in_mail_sets_the_reminders_again_through_the_same_backend_and_the_share_extension_has_none(self):
        pages = [line.strip() for line in (FOLDER / "PhoneBackendWeb.swift").read_text(encoding="utf-8").splitlines() if "PhoneBackendPages" in line]
        self.assertEqual(pages, ["let pages = inbox.map { inbox in PhoneBackendPages { request in try await inbox.answer(request) { try await phone.handle($0) } } }", "(pages ?? PhoneBackendPages(backend: phone)).serve(in: configuration)"])
        spec = (IOS / "project.yml").read_text(encoding="utf-8")
        extension = spec[spec.index("\n  WaypointShare:\n") : spec.index("\n  WaypointWidgets:\n")]
        self.assertEqual(re.findall(r"- path: (.+)", extension), ["ShareExtension", "Shared"])
        compiled = [path for folder in ("ShareExtension", "Shared") for path in sorted((IOS / folder).rglob("*.swift"))]
        self.assertIn("ShareViewController.swift", [path.name for path in compiled])
        for path in compiled:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"PhoneBackend|UserNotifications|\bUN[A-Z]\w+|[rR]eminder", path.name)

    def test_only_the_phones_own_page_sets_reminders(self):
        received = function((FOLDER / "PhoneBackendBridge.swift").read_text(encoding="utf-8"), "userContentController")
        asked = received[received.index('request["type"] as? String == "reminders"') :]
        self.assertIn('{ type: "reminders"; ask: "state" | "allow" | "settings" }', (ROOT / "frontend/src/lib/offline-shell.ts").read_text(encoding="utf-8"))
        guard = asked[asked.index("guard ") : asked.index("return (nil")]
        page = "PhoneBackendHandover.isItsPage(scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame),"
        self.assertIn(page, guard)
        self.assertLess(guard.index(page), guard.index(".answer(asked)"))

    def test_every_change_the_phones_backend_makes_sets_the_reminders_again_whoever_asked_for_it(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        self.assertIn('let answer = try await answer(request)\n        if request.method != "GET", answer.status < 400 { await changed() }\n        return answer', function(texts["PhoneBackend.swift"], "handle"))
        self.assertEqual([name for name, text in texts.items() if 'phone("handle")' in text], ["PhoneBackend.swift"])
        setting = {name: re.findall(r"\bchanged = (.+)", text) for name, text in texts.items()}
        self.assertEqual({name: each for name, each in setting.items() if each}, {"PhoneBackendWeb.swift": ["{ reminders.changed() } }"]})

    def test_choosing_a_file_needs_no_permission(self):
        with (IOS / "Waypoint/Info.plist").open("rb") as f:
            asked = {name for name in plistlib.load(f) if name.endswith("UsageDescription")}
        self.assertEqual(asked & {"NSCameraUsageDescription", "NSMicrophoneUsageDescription", "NSPhotoLibraryUsageDescription", "NSPhotoLibraryAddUsageDescription"}, set())
        chooser = (ROOT / "frontend/src/lib/components/settings/DataSection.svelte").read_text(encoding="utf-8")
        self.assertIn('<input type="file" accept=".gz,.json,application/gzip,application/json"', chooser)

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
        for path in set(paths) - BUILT_ON - HOOKED_IN:
            self.assertRegex(path, r"(?i)phone")
        self.assertLessEqual(BUILT_ON | HOOKED_IN, set(paths))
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


class PhoneBackendFirstScreenTests(unittest.TestCase):
    def setUp(self):
        self.start = (FOLDER / "PhoneBackendStartView.swift").read_text(encoding="utf-8")
        self.session = (FOLDER / "PhoneBackendSession.swift").read_text(encoding="utf-8")
        self.app = (IOS / "Waypoint/WaypointApp.swift").read_text(encoding="utf-8")

    def test_the_screens_say_the_words_that_were_signed_off(self):
        first, second = self.start.split("struct PhoneBackendLimitsView")
        self.assertIn('.navigationTitle("Waypoint")', first)
        self.assertIn('Text("How do you want to use Waypoint?")', first)
        self.assertEqual(dict(re.findall(r'row\(\.\w+, "(.+)", "(.+)"\)', first)), FIRST_SCREEN)
        self.assertIn('Link("Privacy policy", destination: ConnectView.privacyPolicy)', first)
        self.assertIn('.navigationTitle("On this iPhone")', second)
        for header in ("Works on this iPhone", "Needs a server"):
            self.assertIn(f'Text("{header}")', second)
        self.assertEqual((quoted(second, "works"), quoted(second, "needsAServer")), (WORKS, NEEDS_A_SERVER))
        self.assertIn(f'static let backup = "{KEPT_ONLY_HERE}"', second)
        self.assertIn('Text("Start")', second)

    def test_the_screen_stays_in_test_builds_while_it_promises_what_is_not_built(self):
        line = next(line for line in (IOS / "README.md").read_text(encoding="utf-8").splitlines() if line.startswith(NOT_BUILT_YET))
        missing = line.removeprefix(NOT_BUILT_YET).split(". ")[0].split("; ")
        self.assertEqual([each for each in missing if each not in (*WORKS, "a backup")], [])
        self.assertTrue(missing)
        self.assertRegex((IOS / "Config.xcconfig").read_text(encoding="utf-8"), r"(?m)^WAYPOINT_PHONE_BACKEND =$")
        self.assertNotIn("WAYPOINT_PHONE_BACKEND: PHONE_BACKEND", (IOS / "project.yml").read_text(encoding="utf-8"))

    def test_without_a_server_a_launch_reaches_nothing_that_is_for_one(self):
        self.assertEqual(self.app.count("phase = .onThisIPhone"), 1)
        opening = function(self.app, "open")
        self.assertRegex(opening, r"\Afunc open\(\) async \{\n        #if PHONE_BACKEND\n        if PhoneBackendChoice\.app\.opens\(")
        returned = opening.index("phase = .onThisIPhone\n            return")
        for name in ("retryPendingRevocations()", "OfflineSync.shared.purge()", "launchWebView()", "OfflineSync.shared.sync()", "ShareDelivery.shared.deliver()"):
            self.assertLess(returned, opening.index(name), name)
        for name in ("endSession", "returnToForeground", "renewWebSession"):
            body = function(self.app, name).replace("await renewWebSession()\n        ", "")
            self.assertRegex(body, r"\A.+\{\n        guard phase == \.shell", name)
        self.assertEqual(re.findall(r"PhoneBackend\.shared|\.handle\(", self.app), [])

    def test_one_question_says_whether_waypoint_is_used_without_a_server(self):
        use = (FOLDER / "PhoneBackendUse.swift").read_text(encoding="utf-8")
        self.assertEqual(use.count("nonisolated static var isWithoutServer: Bool { PhoneBackendChoice.app.isMade }"), 1)
        self.assertIn("var isMade: Bool { access(file.path, F_OK) == 0 || errno != ENOENT }", use)
        markers = [path.name for path in CODE if "OnThisIPhone.chosen" in path.read_text(encoding="utf-8")]
        self.assertEqual(markers, ["PhoneBackendUse.swift"])

    def test_the_trips_have_a_folder_of_their_own(self):
        folder = (FOLDER / "PhoneBackendFolder.swift").read_text(encoding="utf-8")
        self.assertEqual(dict(re.findall(r'static let (\w+) = PhoneBackendFolder\(url: URL\.applicationSupportDirectory\.appendingPathComponent\("(\w+)"', folder)), {"app": "OnThisIPhone", "test": "PhoneBackendTest"})
        for path in sorted((IOS / "Waypoint").glob("*.swift")):
            self.assertNotIn('"OnThisIPhone"', path.read_text(encoding="utf-8"), path.name)
        self.assertIn("static let app = PhoneBackendSession(folder: .app, keys: PhoneBackendKeychain.app)", self.session)
        self.assertIn("folder: PhoneBackendFolder = .test, keys: any PhoneBackendKeys = PhoneBackendKeychain()", self.session)

    def test_nothing_in_the_app_can_delete_the_trips_or_add_made_up_ones(self):
        code = {path.name: path.read_text(encoding="utf-8") for path in CODE}
        for call in (r"\bfolder\.remove\(\)", r"\bkeys\.remove\(\)"):
            self.assertEqual({name: len(re.findall(call, text)) for name, text in code.items() if re.search(call, text)}, {"PhoneBackendSession.swift": 1}, call)
        for text in code.values():
            self.assertIsNone(re.search(r"PhoneBackendFolder\.app\.remove|PhoneBackendKeychain\.app\.remove|PhoneBackendFolder\.app\b.*removeItem", text))
        deleting = function(self.session, "deleteData")
        self.assertTrue(deleting.startswith("func deleteData() async {\n        guard folder != .app, !isBusy else { return }"))
        self.assertIn("folder.remove()", deleting)
        self.assertIn("keys.remove()", deleting)
        self.assertTrue(function(self.session, "addMadeUpTrips").startswith("func addMadeUpTrips() async {\n        guard folder != .app, "))
        self.assertEqual([name for name, text in code.items() if "seedDemo()" in text and name != "PhoneBackend.swift"], ["PhoneBackendSession.swift"])

    def test_only_one_set_of_trips_is_opened_in_a_launch(self):
        self.assertEqual(self.session.count("phone.startServer("), 1)
        starting = function(self.session, "startServer")
        self.assertLess(starting.index("try checkThatNoOtherIsOpen()"), starting.index("Self.opened = folder"))
        self.assertLess(starting.index("Self.opened = folder"), starting.index("phone.startServer("))
        self.assertIn("if Self.pythonRuns, Self.opened == folder {\n                try await phone.stopServer()", self.session)
        window = (FOLDER / "PhoneBackendWindow.swift").read_text(encoding="utf-8")
        self.assertIn("session == nil && PhoneBackendUse.isWithoutServer ? wayOut() : test(session ?? .shared)", window)

    def test_the_way_back_says_the_trips_stay_and_deletes_nothing(self):
        views = (FOLDER / "PhoneBackendAppView.swift").read_text(encoding="utf-8")
        self.assertIn("Your trips stay on this iPhone. To open them again, choose “On this iPhone” on the first screen.", views)
        self.assertIsNone(re.search(r"(?i)deleteData|remove|role: \.destructive", views))
        self.assertEqual(views.count("PhoneBackendUse.end()"), 1)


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

    def test_a_download_with_another_script_than_the_signing_job_expects_is_refused(self):
        module = prepare()
        with tempfile.TemporaryDirectory() as tmp:
            utils = Path(tmp) / "Python.xcframework/build/utils.sh"
            utils.parent.mkdir(parents=True)
            utils.write_bytes(b"another one")
            archive = Path(tmp) / "python.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(Path(tmp) / "Python.xcframework", "Python.xcframework")
            pinned = hashlib.sha256(archive.read_bytes()).hexdigest()
            with mock.patch.multiple(module, BUILD=Path(tmp) / "build", SUPPORT_SHA256=pinned), self.assertRaisesRegex(SystemExit, "utils.sh is not the one that was pinned"):
                module.fetch_python(archive)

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
