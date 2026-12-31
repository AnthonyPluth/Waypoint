#if PHONE_BACKEND
import Security
import XCTest
@testable import Waypoint

private struct PhoneBackendServersKeychain: KeychainReading {
    var items: [String: Data] = [:]
    var isReadable = true

    func read(_ key: String) -> KeychainRead {
        guard isReadable else { return .unavailable }
        return items[key].map { .found($0) } ?? .missing
    }

    static let withAServer = PhoneBackendServersKeychain(items: ["server": Data("https://waypoint.example.com".utf8), "open": Data("1".utf8)])
}

@MainActor
final class PhoneBackendChoiceTests: XCTestCase {
    private let place = FileManager.default.temporaryDirectory.appendingPathComponent("phone-backend-choice-\(UUID().uuidString)", isDirectory: true)
    private var choice: PhoneBackendChoice { PhoneBackendChoice(file: place.appendingPathComponent("chosen")) }

    override func tearDown() {
        try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: place.path)
        try? FileManager.default.removeItem(at: place)
        super.tearDown()
    }

    private func opens(_ keychain: PhoneBackendServersKeychain) async -> Bool {
        choice.opens(savedServer: await ServerSession(keychain: keychain).standing() == .connected)
    }

    private func savedTrips() throws -> URL {
        guard !PhoneBackendFolder.app.hasData else { throw PhonePythonFailure(description: "Waypoint is used without a server in this simulator. These tests leave those trips alone.") }
        try PhoneBackendFolder.app.prepare()
        let trips = PhoneBackendFolder.app.url.appendingPathComponent("waypoint.sqlite3")
        try Data("saved trips".utf8).write(to: trips)
        return trips
    }

    func testNothingIsChosenUntilThePersonChoosesAndThenItIsRemembered() async throws {
        try choice.undo()
        XCTAssertFalse(choice.isMade)
        let first = await opens(PhoneBackendServersKeychain())
        XCTAssertFalse(first)

        try choice.make()
        try choice.make()
        XCTAssertTrue(PhoneBackendChoice(file: choice.file).isMade)
        let later = await opens(PhoneBackendServersKeychain())
        XCTAssertTrue(later)
        XCTAssertEqual(try Data(contentsOf: choice.file), Data())
        XCTAssertEqual(try choice.file.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)

        try choice.undo()
        XCTAssertFalse(choice.isMade)
    }

    func testASavedServerComesFirstAndEndsTheChoice() async throws {
        let withoutAChoice = await opens(.withAServer)
        XCTAssertFalse(withoutAChoice)
        try choice.make()
        let withAChoice = await opens(.withAServer)
        XCTAssertFalse(withAChoice)
        XCTAssertFalse(choice.isMade)
    }

    func testAKeychainThatCannotBeReadIsNeverTakenForNoChoice() async throws {
        let locked = PhoneBackendServersKeychain(isReadable: false)
        let standing = await ServerSession(keychain: locked).standing()
        XCTAssertEqual(standing, .unknown)
        let withoutAChoice = await opens(locked)
        XCTAssertFalse(withoutAChoice)
        XCTAssertEqual(LaunchDecision.of(standing), .failed(LaunchDecision.unreadable))
        try choice.make()
        let withAChoice = await opens(locked)
        XCTAssertTrue(withAChoice)
        XCTAssertTrue(choice.isMade)
    }

    func testAChoiceThatCannotBeLookedAtIsNotTakenForNone() async throws {
        try choice.make()
        try FileManager.default.setAttributes([.posixPermissions: 0], ofItemAtPath: place.path)
        XCTAssertTrue(choice.isMade)
        XCTAssertThrowsError(try choice.undo())
        let atLaunch = await opens(PhoneBackendServersKeychain())
        XCTAssertTrue(atLaunch)
    }

    func testAChoiceThatCannotBeKeptIsNotHalfMade() throws {
        try Data("a file, not a folder".utf8).write(to: place)
        XCTAssertThrowsError(try choice.make())
        try FileManager.default.removeItem(at: place)
        XCTAssertFalse(choice.isMade)
    }

    func testRealUseHasAFolderAndAKeyOfItsOwn() {
        let own = PhoneBackendFolder.app.url, tests = PhoneBackendFolder.test.url
        XCTAssertEqual(own.deletingLastPathComponent().path, URL.applicationSupportDirectory.path)
        XCTAssertNotEqual(own.path, tests.path)
        for other in [tests, OfflineStore.defaultRoot, OfflinePages.defaultRoot, PhoneBackendUnderTest.folder] {
            XCTAssertFalse(own.path.hasPrefix(other.path + "/") || other.path.hasPrefix(own.path + "/") || own.path == other.path, other.lastPathComponent)
        }
        XCTAssertFalse(PhoneBackendChoice.app.file.path.hasPrefix(own.path + "/"))
        XCTAssertNotEqual(PhoneBackendKeychain.app.service, PhoneBackendKeychain().service)
    }

    func testWhatTheTestCanDeleteAndAddIsNeverForRealUse() async throws {
        let trips = try savedTrips()
        defer { try? PhoneBackendFolder.app.remove() }
        let keys = PhoneBackendFakeKeys(.found("a key"))
        let session = PhoneBackendSession(folder: .app, keys: keys)
        await session.deleteData()
        await session.addMadeUpTrips()
        XCTAssertEqual(session.state, .starting)
        XCTAssertNil(session.note)
        XCTAssertEqual(keys.changes, [])
        XCTAssertEqual(try String(contentsOf: trips, encoding: .utf8), "saved trips")
    }

    func testRealUseNeverMakesANewKeyOverSavedTripsAndSaysSoInWordsOfItsOwn() async throws {
        let trips = try savedTrips()
        defer { try? PhoneBackendFolder.app.remove() }
        for (kept, expected) in [(PhoneBackendKeyRead.unavailable(errSecInteractionNotAllowed), PhoneBackendTrouble.keychainCannotBeRead(errSecInteractionNotAllowed)), (.missing, .keyIsGone)] {
            let keys = PhoneBackendFakeKeys(kept)
            let session = PhoneBackendSession(folder: .app, keys: keys)
            await session.appear()
            XCTAssertEqual(session.state, .failed(expected))
            XCTAssertTrue(expected.textInTheApp.contains("your trips"), expected.textInTheApp)
            XCTAssertTrue(expected.textInTheApp.contains("Nothing was changed."), expected.textInTheApp)
            XCTAssertEqual(keys.changes, [])
            XCTAssertEqual(try String(contentsOf: trips, encoding: .utf8), "saved trips")
            session.leave()
        }
    }

    func testNoTroubleInRealUseSpeaksOfTheTestOrAServer() {
        let error = PhonePythonFailure(description: "ValueError: Jane Doe")
        let troubles: [PhoneBackendTrouble] = [
            .keychainCannotBeRead(1), .keyIsGone, .keyWasNotKept(1), .noRoom, .backendDidNotStart(error), .pageDidNotOpen("no answer"),
            .choiceWasNotKept(error), .choiceWasNotUndone(error),
        ]
        for trouble in troubles + [.pythonDidNotStart(error)] {
            XCTAssertNil(trouble.textInTheApp.range(of: #"\btest|\bserver|Jane"#, options: [.regularExpression, .caseInsensitive]), trouble.textInTheApp)
        }
        for trouble in troubles {
            XCTAssertFalse(trouble.technical.contains("Jane"), trouble.technical)
        }
    }
}
#endif
