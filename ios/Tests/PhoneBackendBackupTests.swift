#if PHONE_BACKEND
import UIKit
import WebKit
import XCTest
@testable import Waypoint

@MainActor
final class PhoneBackendSettings {
    static let find = """
    const button = (name) => [...document.querySelectorAll("a, button")].find((each) => each.textContent.trim() === name);
    const chooser = () => document.querySelector("input[type=file][accept*='.gz']");
    const passwords = (kind) => [...document.querySelectorAll(`input[type=password][autocomplete=${kind}]`)];
    const write = (fields, text) => fields.forEach((field) => {
      field.value = text;
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
    """

    let web: PhoneBackendWeb
    let window: UIWindow
    private(set) var troubles: [PhoneBackendTrouble] = []

    init(phone: PhoneBackend, share: @escaping PhoneBackendSaving.Share = PhoneBackendSaving.sheet) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        var told: (PhoneBackendTrouble) -> Void = { _ in }
        web = PhoneBackendWeb(phone: phone, share: share, tell: { told($0) })
        window = UIWindow(windowScene: scene)
        window.windowLevel = .alert
        let controller = UIViewController()
        controller.view = web.view
        window.rootViewController = controller
        window.isHidden = false
        told = { [weak self] in self?.troubles.append($0) }
        try await web.open()
        _ = try await run("location.hash = '#settings/data';")
        try await waitForText("Save backup")
    }

    var shown: UIViewController? { window.rootViewController?.presentedViewController }

    func close() { window.isHidden = true }

    func run(_ script: String, _ arguments: [String: Any] = [:]) async throws -> Any? {
        try await web.view.callAsyncJavaScript(Self.find + script, arguments: arguments, in: nil, contentWorld: .page)
    }

    func text() async throws -> String { try await run("return document.body.innerText;") as? String ?? "" }

    func wait(_ what: String, until done: () async throws -> Bool) async throws {
        for _ in 0..<600 {
            if try await done() { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "Waited too long for \(what). The page shows: \(try await text().suffix(1_500))")
    }

    func waitForText(_ wanted: String) async throws { try await wait("“\(wanted)”") { try await text().contains(wanted) } }

    func isAskingForAPassword(_ kind: String) async throws -> Bool { try await run("return passwords(kind).length > 0;", ["kind": kind]) as? Bool ?? false }

    func save(lockedWith password: String) async throws {
        _ = try await run("button('Save backup').click();")
        try await wait("the password fields") { try await isAskingForAPassword("new-password") }
        _ = try await run("""
        write(passwords("new-password"), password);
        await new Promise((next) => setTimeout(next, 100));
        passwords("new-password")[0].closest("form").querySelector("button[type=submit]").click();
        """, ["password": password])
    }

    func choose(_ backup: Data) async throws {
        _ = try await run("""
        const bytes = Uint8Array.from(atob(sent), (each) => each.charCodeAt(0));
        const chosen = new DataTransfer();
        chosen.items.add(new File([bytes], "waypoint-backup-2027-01-02.json.gz", { type: "application/gzip" }));
        chooser().files = chosen.files;
        chooser().dispatchEvent(new Event("change", { bubbles: true }));
        """, ["sent": backup.base64EncodedString()])
    }

    func confirmRestore(with password: String? = nil) async throws {
        if let password {
            _ = try await run("write(passwords('current-password'), password); await new Promise((next) => setTimeout(next, 100));", ["password": password])
        }
        _ = try await run("button('Restore…').click();")
        try await waitForText("Replace everything with this backup?")
        _ = try await run("""
        const box = document.querySelector("[data-slot=confirm-dialog] input");
        box.value = "RESTORE";
        box.dispatchEvent(new Event("input", { bubbles: true }));
        await new Promise((next) => setTimeout(next, 100));
        document.querySelector("[data-slot=confirm-dialog] button[type=submit]").click();
        """)
    }
}

@MainActor
final class PhoneBackendBackupTests: XCTestCase {
    private var leftovers: [String] { (try? FileManager.default.contentsOfDirectory(atPath: PhoneBackendSaving.root.path)) ?? [] }

    private func copiesBeforeRestoring() throws -> Set<String> {
        Set(try FileManager.default.contentsOfDirectory(atPath: PhoneBackendUnderTest.folder.path).filter { $0.hasPrefix("waypoint-before-restore") })
    }

    private func add(_ name: String, to phone: PhoneBackend) async throws {
        let answer = try await phone.handle(PhoneBackendRequest(
            method: "POST", target: "/api/trips", headers: ["Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1", "Content-Type": "application/json"],
            body: Data(#"{"name": "\#(name)"}"#.utf8)))
        XCTAssertEqual(answer.status, 200, String(decoding: answer.body, as: UTF8.self))
    }

    func testSavingABackupHandsTheWholeFileOverAndKeepsNothingOfIt() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        var handed: [(name: String, start: [UInt8], count: Int, excluded: Bool?, protection: FileProtectionType?)] = []
        var isSaved = false
        let settings = try await PhoneBackendSettings(phone: phone) { file, _ in
            let data = (try? Data(contentsOf: file)) ?? Data()
            var folder = file.deletingLastPathComponent()
            folder.removeAllCachedResourceValues()
            handed.append((
                file.lastPathComponent, Array(data.prefix(2)), data.count,
                try? folder.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup,
                (try? FileManager.default.attributesOfItem(atPath: file.path))?[.protectionKey] as? FileProtectionType))
            return isSaved
        }
        defer { settings.close() }
        try await settings.waitForText("No backup saved yet.")
        for saved in [false, true] {
            isSaved = saved
            try await settings.save(lockedWith: "a made-up password")
            try await settings.wait("the file") {
                guard handed.count == (saved ? 2 : 1), leftovers.isEmpty else { return false }
                return try await !settings.isAskingForAPassword("new-password")
            }
            try await settings.waitForText(saved ? "Last backup" : "No backup saved yet.")
            let last = try await phone.json("/api/state")["last_backup"] as? String
            XCTAssertEqual(last != nil, saved)
        }
        for each in handed {
            XCTAssertNotNil(each.name.range(of: #"^waypoint-backup-\d{4}-\d\d-\d\d\.json\.gz$"#, options: .regularExpression), each.name)
            XCTAssertEqual(each.start, [0x1f, 0x8b])
            XCTAssertGreaterThan(each.count, 5_000)
            XCTAssertEqual(each.excluded, true)
            if let protection = each.protection { XCTAssertEqual(protection, PhoneBackendFolder.protection) }
        }
        PhoneBackendMeasures.add("protection of the backup handed over: \(handed.last?.protection?.rawValue ?? "none told by this simulator")")
        XCTAssertEqual(settings.troubles, [])
        XCTAssertEqual(settings.web.view.url?.fragment, "settings/data")
    }

    func testTheRealShareSheetOpensOverThePageAndClosingItKeepsNothing() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let settings = try await PhoneBackendSettings(phone: phone)
        defer { settings.close() }
        try await settings.save(lockedWith: "a made-up password")
        try await settings.wait("the share sheet") { settings.shown is UIActivityViewController }
        XCTAssertEqual(leftovers.count, 1)
        add(try await PhoneBackendPicture.of(settings.window, "backup-1-share-sheet"))
        try await Task.sleep(nanoseconds: 1_000_000_000)
        XCTAssertTrue(settings.shown is UIActivityViewController)
        XCTAssertEqual(leftovers.count, 1)
        settings.shown?.dismiss(animated: false)
        try await settings.wait("the file to go") { leftovers.isEmpty }
        XCTAssertEqual(settings.troubles, [])
    }

    func testChoosingAFileOpensFilesAndAsksForNoPermission() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        for name in ["NSCameraUsageDescription", "NSPhotoLibraryUsageDescription", "NSMicrophoneUsageDescription"] {
            XCTAssertNil(Bundle.main.object(forInfoDictionaryKey: name), name)
        }
        let settings = try await PhoneBackendSettings(phone: phone)
        defer { settings.close() }
        _ = try await settings.run("chooser().click();")
        try await settings.wait("the picker") { settings.shown != nil }
        XCTAssertTrue(settings.shown is UIDocumentPickerViewController, "\(String(describing: settings.shown))")
        add(try await PhoneBackendPicture.of(settings.window, "backup-2-choose-a-file"))
        settings.shown?.dismiss(animated: false)
    }

    func testRestoringInSettingsBringsTheBackupBackAndThePageGoesOn() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        try await add("Kept in the backup", to: phone)
        let backup = try await phone.handle(PhoneBackendRequest(target: "/api/backup")).body
        let names = try await phone.tripNames().sorted()
        try await add("Added after the backup", to: phone)
        let earlierCopies = try copiesBeforeRestoring()
        let settings = try await PhoneBackendSettings(phone: phone)
        defer { settings.close() }
        try await settings.choose(backup)
        try await settings.waitForText("In the backup")
        add(try await PhoneBackendPicture.of(settings.window, "backup-3-before-restoring"))
        PhoneBackendMeasures.memory("memory before a restore")
        try await PhoneBackendMeasures.time("restore the demo trips in Settings") {
            try await settings.confirmRestore()
            try await settings.waitForText("Restored the backup from")
        }
        PhoneBackendMeasures.memory("memory after a restore")
        add(try await PhoneBackendPicture.of(settings.window, "backup-4-restored"))
        let after = try await phone.tripNames().sorted()
        XCTAssertEqual(after, names)
        let user = try await phone.json("/api/state")["user"] as? [String: Any]
        XCTAssertEqual(user?["local"] as? Bool, true)
        _ = try await settings.run("location.hash = '#trips';")
        try await settings.waitForText("Kept in the backup")
        let shown = try await settings.text()
        XCTAssertFalse(shown.contains("Added after the backup"))
        let copies = try copiesBeforeRestoring().subtracting(earlierCopies)
        XCTAssertEqual(copies.count, 1, "\(copies)")
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        XCTAssertEqual(settings.troubles, [])
    }

    func testABackupFromAnotherIPhoneAsksForItsPasswordAndAWrongOneChangesNothing() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let made = try await phone.run("""
        import base64, os
        from waypoint.server import phone
        here = os.environ["WAYPOINT_SECRET_KEY"]
        os.environ["WAYPOINT_SECRET_KEY"] = "the-made-up-key-of-another-iphone-0002"
        try:
            answer = base64.b64encode(phone.make_backup("a made-up password")[1]).decode()
        finally:
            os.environ["WAYPOINT_SECRET_KEY"] = here
        """)
        let backup = try XCTUnwrap(Data(base64Encoded: made))
        let names = try await phone.tripNames().sorted()
        try await add("Added after the other backup", to: phone)
        let settings = try await PhoneBackendSettings(phone: phone)
        defer { settings.close() }
        try await settings.choose(backup)
        try await settings.waitForText("are locked with a password.")
        add(try await PhoneBackendPicture.of(settings.window, "backup-5-asks-for-the-password"))
        try await settings.confirmRestore(with: "another made-up password")
        try await settings.waitForText("That password doesn’t open this backup. Nothing was changed.")
        var now = try await phone.tripNames().sorted()
        XCTAssertEqual(now, (names + ["Added after the other backup"]).sorted())
        try await PhoneBackendMeasures.time("restore a backup locked with a password") {
            try await settings.confirmRestore(with: "a made-up password")
            try await settings.waitForText("Restored the backup from")
        }
        PhoneBackendMeasures.memory("memory after a restore with a password")
        now = try await phone.tripNames().sorted()
        XCTAssertEqual(now, names)
        XCTAssertEqual(settings.troubles, [])
    }

    func testABigFileReachesPythonAsItIsAndOneOverTheLimitIsRefusedUnread() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let settings = try await PhoneBackendSettings(phone: phone)
        defer { settings.close() }
        let send = """
        const reply = await fetch("/api/backup/inspect", { method: "POST", headers: { "X-Waypoint": "1", "Content-Type": "application/octet-stream" }, body: file });
        return reply.status + " " + (await reply.json()).error;
        """
        PhoneBackendMeasures.memory("memory before a 60 MB file")
        let read = try await PhoneBackendMeasures.time("send a 60 MB file from the page to Python") {
            try await settings.run("const file = new File(Array.from({ length: 60 }, () => new Uint8Array(1 << 20).fill(7)), 'a.gz');" + send) as? String
        }
        PhoneBackendMeasures.memory("memory after a 60 MB file")
        XCTAssertEqual(read, "400 That file isn't a Waypoint backup.")
        let refused = try await settings.run("const file = new File(['a'], 'a.gz'); Object.defineProperty(file, 'size', { value: \(PhoneBackendPages.largestFile + 1) });" + send) as? String
        XCTAssertEqual(refused, "413 That request is too large.")
    }
}
#endif
