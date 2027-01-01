#if PHONE_BACKEND
import WebKit
import XCTest
@testable import Waypoint

@MainActor
enum PhoneBackendScreen {
    static var session: PhoneBackendSession { .shared }

    static func open() async throws {
        PhoneBackendWindow.open()
        try await wait("the window") { PhoneBackendWindow.window != nil }
        try await waitForThePage()
    }

    static func closeWhileThePageOpens() async throws {
        session.leave()
        PhoneBackendWindow.close()
        PhoneBackendWindow.open()
        for _ in 0..<18_000 {
            if session.state == .open, session.isBusy {
                session.leave()
                PhoneBackendWindow.close()
                return
            }
            try await Task.sleep(nanoseconds: 5_000_000)
        }
        throw PhonePythonFailure(description: "The page never began to open: \(session.state)\n\(session.report.text)")
    }

    static func waitForThePage(in shown: PhoneBackendSession? = nil) async throws {
        let session = shown ?? session
        try await wait("the page", in: session) {
            if case .failed = session.state { return !session.isBusy }
            return session.state == .open && !session.isBusy
        }
        XCTAssertEqual(session.state, .open, session.report.text)
    }

    static func wait(_ what: String, in shown: PhoneBackendSession? = nil, until done: () -> Bool) async throws {
        let session = shown ?? session
        for _ in 0..<900 {
            if done() { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "Waited too long for \(what): \(session.state)\n\(session.report.text)")
    }

    static func text(in shown: PhoneBackendSession? = nil) async throws -> String {
        let view = try XCTUnwrap((shown ?? session).web).view
        return try await view.callAsyncJavaScript("return document.body.innerText;", arguments: [:], in: nil, contentWorld: .page) as? String ?? ""
    }

    static func waitForText(_ wanted: String, in shown: PhoneBackendSession? = nil) async throws {
        for _ in 0..<600 {
            if (try? await text(in: shown))?.contains(wanted) == true { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "The page never showed “\(wanted)”. It shows: \(try await text(in: shown).prefix(1_000))")
    }
}

@MainActor
enum PhoneBackendAppsOwn {
    private static let name = "phone-backend-canary"
    private static let file = URL.applicationSupportDirectory.appendingPathComponent("\(name).txt")

    static func leave() async throws {
        Keychain.set(Data(name.utf8), for: name)
        UserDefaults.standard.set(name, forKey: name)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data(name.utf8).write(to: file)
        let cookie = try XCTUnwrap(HTTPCookie(properties: [.name: name, .value: name, .domain: "waypoint.local", .path: "/", .expires: Date().addingTimeInterval(86_400)]))
        await WKWebsiteDataStore.default().httpCookieStore.setCookie(cookie)
    }

    static func missing() async -> [String] {
        var missing: [String] = []
        if Keychain.get(name) != Data(name.utf8) { missing.append("Keychain") }
        if UserDefaults.standard.string(forKey: name) != name { missing.append("settings") }
        if (try? Data(contentsOf: file)) != Data(name.utf8) { missing.append("files") }
        if !(await WKWebsiteDataStore.default().httpCookieStore.allCookies()).contains(where: { $0.name == name }) { missing.append("cookies") }
        return missing
    }
}

@MainActor
final class PhoneBackendScreenTests: XCTestCase {
    func testTheScreenOpensWaypointOnThisIPhoneAndKeepsWhatIsAdded() async throws {
        try PhoneBackendFolder.test.remove()
        _ = PhoneBackendKeychain().remove()
        try await PhoneBackendAppsOwn.leave()
        let session = PhoneBackendScreen.session

        try await PhoneBackendScreen.open()
        let window = try XCTUnwrap(PhoneBackendWindow.window)
        XCTAssertGreaterThan(window.windowLevel.rawValue, UIWindow.Level.normal.rawValue)
        XCTAssertTrue(PhoneBackendFolder.test.hasData)
        guard case .found = PhoneBackendKeychain().read() else { return XCTFail("The key is not in the Keychain.") }
        try await PhoneBackendScreen.waitForText("Upcoming")

        await session.addMadeUpTrips()
        XCTAssertEqual(session.note, "The made-up trips are added.")
        await session.addMadeUpTrips()
        XCTAssertEqual(session.note, "The made-up trips are already here.")
        session.note = nil
        let names = try await PhoneBackend.shared.tripNames()
        XCTAssertGreaterThan(names.count, 5)
        let added = try await PhoneBackend.shared.handle(PhoneBackendRequest(
            method: "POST", target: "/api/trips", headers: ["Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1", "Content-Type": "application/json"],
            body: Data(#"{"name": "\#(PhoneBackendFirstLaunchTests.trip)", "start_date": "2027-06-04", "end_date": "2027-06-06"}"#.utf8)))
        XCTAssertEqual(added.status, 200, String(decoding: added.body, as: UTF8.self))
        add(try await PhoneBackendPicture.of(window, "screen"))

        let report = session.report.text
        print("PHONE-BACKEND " + report.replacingOccurrences(of: "\n", with: "\nPHONE-BACKEND "))
        XCTAssertTrue(report.contains("Start 1. New data: Python "), report)
        for name in names + [PhoneBackendFirstLaunchTests.trip, NSHomeDirectory(), "waypoint.sqlite3"] { XCTAssertFalse(report.contains(name), name) }

        session.leave()
        PhoneBackendWindow.close()
        XCTAssertNil(PhoneBackendWindow.window)
        XCTAssertNil(session.web)
        XCTAssertTrue(window.isHidden)
        try await PhoneBackendScreen.open()
        XCTAssertTrue(session.report.text.contains("Start 2. Saved data: Python "), session.report.text)

        try await PhoneBackendScreen.closeWhileThePageOpens()
        XCTAssertEqual(session.state, .starting)
        try await PhoneBackendScreen.open()
        XCTAssertNotNil(session.web)
        try await PhoneBackendScreen.waitForText("Upcoming")

        let adding = Task { await session.addMadeUpTrips() }
        for _ in 0..<1_000 where !session.isBusy { await Task.yield() }
        XCTAssertTrue(session.isBusy)
        session.leave()
        await session.appear()
        XCTAssertNil(session.web)
        await adding.value
        XCTAssertEqual(session.state, .open, session.report.text)
        XCTAssertNotNil(session.web)
        session.note = nil

        let keys = PhoneBackendFakeKeys(.missing)
        let own = PhoneBackendSession(folder: .app, keys: keys)
        await own.appear()
        XCTAssertEqual(own.state, .failed(.theTestIsOpen))
        XCTAssertEqual(keys.changes, [])
        XCTAssertFalse(PhoneBackendFolder.app.hasData)
        own.leave()

        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        let missing = await PhoneBackendAppsOwn.missing()
        XCTAssertEqual(missing, [])
    }
}

@MainActor
final class PhoneBackendScreenLaterTests: XCTestCase {
    func testANewLaunchOpensTheSavedTripsAndDeleteTakesOnlyThisTestsData() async throws {
        let session = PhoneBackendScreen.session
        XCTAssertTrue(PhoneBackendFolder.test.hasData)
        let before = PhoneBackendKeychain().read()
        try await PhoneBackendScreen.open()
        XCTAssertTrue(session.report.text.contains("Start 1. Saved data: Python "), session.report.text)
        XCTAssertEqual(PhoneBackendKeychain().read(), before)
        let names = try await PhoneBackend.shared.tripNames()
        XCTAssertTrue(names.contains(PhoneBackendFirstLaunchTests.trip), "\(names)")

        await session.deleteData()
        XCTAssertEqual(session.state, .deleted, session.report.text)
        XCTAssertNil(session.web)
        XCTAssertFalse(FileManager.default.fileExists(atPath: PhoneBackendFolder.test.url.path))
        XCTAssertEqual(PhoneBackendKeychain().read(), .missing)
        do {
            _ = try await PhoneBackend.shared.handle(PhoneBackendRequest(target: "/api/trips"))
            XCTFail("The backend still answers.")
        } catch {}

        await session.start()
        try await PhoneBackendScreen.waitForThePage()
        XCTAssertNotEqual(PhoneBackendKeychain().read(), before)
        let after = try await PhoneBackend.shared.tripNames()
        XCTAssertEqual(after, [])
        XCTAssertTrue(session.report.text.contains("Start 2. New data: Python "), session.report.text)
        let missing = await PhoneBackendAppsOwn.missing()
        XCTAssertEqual(missing, [])
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        await session.deleteData()
    }
}
#endif
