#if PHONE_BACKEND
import Security
import WebKit
import XCTest
@testable import Waypoint

final class PhoneBackendFakeKeys: PhoneBackendKeys, @unchecked Sendable {
    var kept: PhoneBackendKeyRead
    var addAnswers: OSStatus
    private(set) var changes: [String] = []

    init(_ kept: PhoneBackendKeyRead, addAnswers: OSStatus = errSecSuccess) {
        self.kept = kept
        self.addAnswers = addAnswers
    }

    func read() -> PhoneBackendKeyRead { kept }

    func add(_ key: String) -> OSStatus {
        changes.append("add")
        if addAnswers == errSecSuccess { kept = .found(key) }
        return addAnswers
    }

    func remove() -> OSStatus {
        changes.append("remove")
        kept = .missing
        return errSecSuccess
    }
}

@MainActor
final class PhoneBackendRulesTests: XCTestCase {
    private func folder(holding text: String? = nil) throws -> PhoneBackendFolder {
        let folder = PhoneBackendFolder(url: FileManager.default.temporaryDirectory.appendingPathComponent("phone-backend-\(UUID().uuidString)", isDirectory: true))
        if let text {
            try folder.prepare()
            try Data(text.utf8).write(to: folder.url.appendingPathComponent("waypoint.sqlite3"))
        }
        return folder
    }

    private func trouble(_ work: () throws -> String) -> PhoneBackendTrouble? {
        do { return PhoneBackendTrouble(text: "", technical: "no trouble: \(try work().count)") } catch { return error as? PhoneBackendTrouble }
    }

    func testAKeyIsMadeOnceAndNoTwoAreTheSame() throws {
        let one = PhoneBackendFakeKeys(.missing), two = PhoneBackendFakeKeys(.missing)
        let key = try PhoneBackendKey.take(from: one, hasData: false)
        XCTAssertEqual(Data(base64Encoded: key)?.count, 32)
        XCTAssertEqual(try PhoneBackendKey.take(from: one, hasData: true), key)
        XCTAssertEqual(one.changes, ["add"])
        XCTAssertNotEqual(try PhoneBackendKey.take(from: two, hasData: false), key)
    }

    func testAKeychainThatCannotBeReadNeverLeadsToANewKey() {
        for hasData in [false, true] {
            let keys = PhoneBackendFakeKeys(.unavailable(errSecInteractionNotAllowed))
            XCTAssertEqual(trouble { try PhoneBackendKey.take(from: keys, hasData: hasData) }, .keychainCannotBeRead(errSecInteractionNotAllowed))
            XCTAssertEqual(keys.changes, [])
        }
        let gone = PhoneBackendFakeKeys(.missing)
        XCTAssertEqual(trouble { try PhoneBackendKey.take(from: gone, hasData: true) }, .keyIsGone)
        XCTAssertEqual(gone.changes, [])
        let full = PhoneBackendFakeKeys(.missing, addAnswers: errSecDiskFull)
        XCTAssertEqual(trouble { try PhoneBackendKey.take(from: full, hasData: false) }, .keyWasNotKept(errSecDiskFull))
    }

    func testDataWhoseKeyIsGoneIsLeftAsItIsUntilThePersonDeletesIt() async throws {
        let folder = try folder(holding: "saved trips")
        defer { try? folder.remove() }
        for keys in [PhoneBackendFakeKeys(.missing), PhoneBackendFakeKeys(.unavailable(errSecInteractionNotAllowed))] {
            let session = PhoneBackendSession(folder: folder, keys: keys)
            await session.appear()
            guard case .failed(let trouble) = session.state else { return XCTFail("\(session.state)") }
            XCTAssertTrue(trouble.text.contains("Nothing was changed."), trouble.text)
            XCTAssertTrue(session.report.text.contains(trouble.technical), session.report.text)
            XCTAssertEqual(keys.changes, [])
            XCTAssertNil(session.web)
            XCTAssertEqual(try String(contentsOf: folder.url.appendingPathComponent("waypoint.sqlite3"), encoding: .utf8), "saved trips")
        }
        let keys = PhoneBackendFakeKeys(.missing)
        let session = PhoneBackendSession(folder: folder, keys: keys)
        await session.deleteData()
        XCTAssertEqual(session.state, .deleted)
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.url.path))
        XCTAssertEqual(keys.changes, ["remove"])
    }

    func testTheRealKeychainKeepsAKeyOfItsOwnOnThisDeviceOnly() throws {
        let keys = PhoneBackendKeychain(service: "phone-backend-rules-tests")
        _ = keys.remove()
        defer { _ = keys.remove() }
        XCTAssertEqual(keys.read(), .missing)
        XCTAssertEqual(keys.add("one"), errSecSuccess)
        XCTAssertEqual(keys.add("two"), errSecDuplicateItem)
        XCTAssertEqual(keys.read(), .found("one"))
        let asked: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "phone-backend-rules-tests", kSecReturnAttributes as String: true]
        var found: CFTypeRef?
        XCTAssertEqual(SecItemCopyMatching(asked as CFDictionary, &found), errSecSuccess)
        XCTAssertEqual((found as? [String: Any])?[kSecAttrAccessible as String] as? String, kSecAttrAccessibleWhenUnlockedThisDeviceOnly as String)
        XCTAssertEqual(keys.remove(), errSecSuccess)
        XCTAssertEqual(keys.read(), .missing)
    }

    func testTheFolderIsItsOwnAndStaysOutOfBackups() throws {
        XCTAssertEqual(PhoneBackendFolder.test.url.deletingLastPathComponent().path, URL.applicationSupportDirectory.path)
        XCTAssertFalse([OfflineStore.defaultRoot, OfflinePages.defaultRoot].map(\.path).contains(PhoneBackendFolder.test.url.path))
        let folder = try folder()
        defer { try? folder.remove() }
        XCTAssertFalse(folder.hasData)
        try folder.prepare()
        XCTAssertFalse(folder.hasData)
        var url = folder.url
        url.removeAllCachedResourceValues()
        XCTAssertEqual(try url.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)
        try Data("a".utf8).write(to: folder.url.appendingPathComponent("a"))
        try folder.protectFiles()
        XCTAssertTrue(folder.hasData)
        try folder.remove()
        try folder.remove()
        XCTAssertFalse(folder.hasData)
    }

    func testATechnicalReasonHasThePlaceAndTheKindOfAnErrorAndNoneOfItsWords() {
        let failure = PhonePythonFailure(description: """
        Traceback (most recent call last):
          File "/private/var/containers/Waypoint.app/backend/waypoint/storage/db.py", line 12, in session
            conn.execute(insert, name)
            ~~~~~~~~~~~~^^^^^^^^^^^^^^
          File "/private/var/containers/Waypoint.app/backend/packages/sqlalchemy/engine.py", line 7, in <lambda>
        sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) UNIQUE failed
        Jane Doe: QX7M2K
        [parameters: ('A made-up weekend in Lisbon',)]
        """)
        XCTAssertEqual(PhoneBackendTraceback.withoutData(failure), "storage/db.py:12 session\nsqlalchemy/engine.py:7 <lambda>\nsqlalchemy.exc.IntegrityError")
        XCTAssertEqual(PhoneBackendTraceback.withoutData(PhonePythonFailure(description: "ValueError: Jane Doe")), "an error without a place")
        XCTAssertEqual(PhoneBackendTraceback.withoutData(CocoaError(.fileNoSuchFile, userInfo: [NSFilePathErrorKey: "/Jane Doe"])), "NSCocoaErrorDomain 4")
        XCTAssertEqual(PhoneBackendTrouble.pythonDidNotStart(PhonePythonFailure(description: "no module in \(Bundle.main.bundlePath)/python")).technical, "Python: no module in …/python")
    }

    func testTheReportSaysHowLongAStartTookAndWhatWentWrong() {
        var report = PhoneBackendReport()
        report.runs = [
            PhoneBackendRun(isNew: true, python: 100, backend: 2_000, page: 900, memoryBefore: 20, memoryAfter: 90),
            PhoneBackendRun(trouble: .keyIsGone),
        ]
        let text = report.text
        XCTAssertTrue(text.contains("Start 1. New data: Python 100 ms, backend 2000 ms, page 900 ms, all 3000 ms\nMemory: 20 MB before, 90 MB after"), text)
        XCTAssertTrue(text.contains("Start 2. Saved data: nothing started\nProblem: Keychain item missing, folder not empty"), text)
        XCTAssertTrue(text.contains(", \(PhoneBackendPhone.model), iOS \(UIDevice.current.systemVersion)\n"), text)
        XCTAssertFalse(text.contains("\0"))
        XCTAssertGreaterThan(PhoneBackendPhone.memory()?.now ?? 0, 0)
    }

    func testThePageNeverLeavesThePhonesOwnAddress() {
        var opened: [String] = []
        let web = PhoneBackendWeb(phone: .shared) { opened.append($0.absoluteString) }
        func allows(_ url: String, isLink: Bool = true, isDownload: Bool = false) -> Bool {
            web.policy(for: URL(string: url), isLink: isLink, isDownload: isDownload) == .allow
        }
        XCTAssertTrue(allows("waypoint-local://waypoint.local/#trips"))
        XCTAssertTrue(allows("about:blank", isLink: false))
        XCTAssertFalse(allows("waypoint-local://waypoint.local/api/backup", isDownload: true))
        XCTAssertFalse(allows("waypoint-local://other/"))
        XCTAssertFalse(allows("waypoint://signed-in?code=1"))
        XCTAssertFalse(allows("https://trips.example/", isLink: false))
        XCTAssertEqual(opened, [])
        XCTAssertFalse(allows("https://airline.example/manage"))
        XCTAssertFalse(allows("mailto:help@airline.example"))
        XCTAssertEqual(opened, ["https://airline.example/manage", "mailto:help@airline.example"])
        XCTAssertFalse(web.view.configuration.websiteDataStore.isPersistent)
    }

    func testABackupIsNamedAsPythonSaysAndNeverOutsideItsFolder() {
        XCTAssertEqual(PhoneBackendSaving.name("waypoint-backup-2027-01-02.json.gz"), "waypoint-backup-2027-01-02.json.gz")
        XCTAssertEqual(PhoneBackendSaving.name("../../a.gz"), "a.gz")
        for given in ["", "..", "a/", ".a.gz", "a/.gz"] { XCTAssertEqual(PhoneBackendSaving.name(given), "waypoint-backup.json.gz", given) }
    }

    func testFilesLeftByAnAppThatEndedAreRemovedAndTheRestStays() throws {
        let temporary = FileManager.default.temporaryDirectory
        let saved = PhoneBackendSaving.root.appendingPathComponent("a", isDirectory: true)
        let chosen = temporary.appendingPathComponent(PhoneBackendSaving.chosenFiles + "test", isDirectory: true)
        let other = temporary.appendingPathComponent("phone-backend-other-\(UUID().uuidString)", isDirectory: true)
        defer { for each in [chosen, other] { try? FileManager.default.removeItem(at: each) } }
        for folder in [saved, chosen, other] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try Data("a".utf8).write(to: folder.appendingPathComponent("a.gz"))
        }
        func left() -> [Bool] { [PhoneBackendSaving.root, chosen, other].map { FileManager.default.fileExists(atPath: $0.path) } }
        PhoneBackendSaving.removeLeftovers(chosenFilesToo: false)
        XCTAssertEqual(left(), [false, true, true])
        PhoneBackendSaving.removeLeftovers(chosenFilesToo: true)
        XCTAssertEqual(left(), [false, false, true])
    }

    func testABackupThatCannotBeMadeIsToldAndSharesNothing() async throws {
        _ = try await PhoneBackendUnderTest.python()
        var shared = 0
        let saving = PhoneBackendSaving(phone: .shared) { _, _ in
            shared += 1
            return true
        }
        do {
            _ = try await saving.save(lockedWith: "a made-up password", from: UIView())
            XCTFail("A backend that has not started made a backup.")
        } catch let trouble as PhoneBackendTrouble {
            XCTAssertEqual(trouble.text, "The backup couldn’t be saved. Try again.")
            XCTAssertTrue(trouble.technical.hasPrefix("backup: server/phone.py:"), trouble.technical)
        }
        XCTAssertEqual(shared, 0)
        XCTAssertFalse(FileManager.default.fileExists(atPath: PhoneBackendSaving.root.path))
    }
}
#endif
