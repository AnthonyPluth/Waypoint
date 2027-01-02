#if PHONE_BACKEND
import SwiftUI
import WebKit
import XCTest
@testable import Waypoint

@MainActor
enum PhoneBackendApp {
    static let testsKey = "the key of the hidden test"
    static let savedServer = "https://waypoint.invalid"

    static var window: UIWindow? {
        UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows).first { !$0.isHidden && $0.windowLevel == .normal }
    }

    static var showsTheFirstScreen: Bool {
        guard let window else { return false }
        return holds(UINavigationBar.self, window) && !holds(WKWebView.self, window)
    }

    private static func holds<Kind: UIView>(_ kind: Kind.Type, _ view: UIView) -> Bool {
        view is Kind || view.subviews.contains { holds(kind, $0) }
    }

    static func waitForTheFirstScreen() async throws {
        try await PhoneBackendScreen.wait("the first screen", in: .app) { showsTheFirstScreen && PhoneBackendSession.app.web == nil }
    }

    static func waitForThePage() async throws {
        try await PhoneBackendScreen.waitForThePage(in: .app)
        try await PhoneBackendScreen.waitForText("Upcoming", in: .app)
    }

    static func tripsOnThePage(_ name: String) async throws -> XCTAttachment {
        let view = try XCTUnwrap(PhoneBackendSession.app.web).view
        _ = try await view.callAsyncJavaScript("location.hash = '#trips';", arguments: [:], in: nil, contentWorld: .page)
        try await PhoneBackendScreen.waitForText(PhoneBackendFirstLaunchTests.trip, in: .app)
        return try await PhoneBackendPicture.of(XCTUnwrap(window), name)
    }

    static func picture(_ name: String, _ path: [PhoneBackendStep]) async throws -> XCTAttachment {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let shown = UIWindow(windowScene: scene)
        shown.windowLevel = .alert
        shown.overrideUserInterfaceStyle = .dark
        shown.rootViewController = UIHostingController(rootView: PhoneBackendStartView(connected: {}, path: path))
        shown.isHidden = false
        defer { shown.isHidden = true }
        return try await PhoneBackendPicture.of(shown, name)
    }

    static func forgetEverything() throws {
        try PhoneBackendChoice.app.undo()
        for folder in [PhoneBackendFolder.app, .test] { try folder.remove() }
        for keys in [PhoneBackendKeychain.app, PhoneBackendKeychain()] { _ = keys.remove() }
    }
}

@MainActor
final class PhoneBackendStartTests: XCTestCase {
    func testChoosingThisIPhoneOpensTheAppOnTripsOfItsOwn() async throws {
        let session = PhoneBackendSession.app
        try await PhoneBackendApp.waitForTheFirstScreen()
        try PhoneBackendApp.forgetEverything()
        try await PhoneBackendAppsOwn.leave()
        try PhoneBackendFolder.test.prepare()
        try Data("the test’s trips".utf8).write(to: PhoneBackendFolder.test.url.appendingPathComponent("waypoint.sqlite3"))
        XCTAssertEqual(PhoneBackendKeychain().add(PhoneBackendApp.testsKey), errSecSuccess)

        XCTAssertFalse(PhoneBackendUse.isWithoutServer)
        XCTAssertEqual(session.report.runs, [])
        XCTAssertFalse(PhoneBackendFolder.app.hasData)
        add(try await PhoneBackendApp.picture("start-1-first-screen", []))
        add(try await PhoneBackendApp.picture("start-2-on-this-iphone", [.onThisIPhone]))
        add(try await PhoneBackendApp.picture("start-3-with-a-server", [.withAServer]))
        let window = try XCTUnwrap(PhoneBackendApp.window)
        add(try await PhoneBackendPicture.of(window, "start-4-first-screen-in-the-app"))

        let leftovers = [PhoneBackendSaving.root, FileManager.default.temporaryDirectory.appendingPathComponent(PhoneBackendSaving.chosenFiles + "test", isDirectory: true)]
        for folder in leftovers { try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) }

        try PhoneBackendUse.begin()
        XCTAssertTrue(PhoneBackendUse.isWithoutServer)
        try await PhoneBackendApp.waitForThePage()
        XCTAssertEqual(leftovers.map { FileManager.default.fileExists(atPath: $0.path) }, [false, false])
        let view = try XCTUnwrap(session.web).view
        XCTAssertEqual(view.window, window)
        XCTAssertEqual(view.convert(view.bounds, to: nil), window.bounds)
        add(try await PhoneBackendPicture.of(window, "start-5-just-started"))
        XCTAssertTrue(session.report.text.contains("Start 1. New data: Python "), session.report.text)
        let none = try await PhoneBackend.shared.tripNames()
        XCTAssertEqual(none, [])
        let added = try await PhoneBackend.shared.handle(PhoneBackendRequest(
            method: "POST", target: "/api/trips", headers: ["Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1", "Content-Type": "application/json"],
            body: Data(#"{"name": "\#(PhoneBackendFirstLaunchTests.trip)", "start_date": "2027-06-04", "end_date": "2027-06-06"}"#.utf8)))
        XCTAssertEqual(added.status, 200, String(decoding: added.body, as: UTF8.self))

        guard case .found(let key) = PhoneBackendKeychain.app.read() else { return XCTFail("The key is not in the Keychain.") }
        XCTAssertNotEqual(key, PhoneBackendApp.testsKey)
        XCTAssertEqual(PhoneBackendKeychain().read(), .found(PhoneBackendApp.testsKey))
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: PhoneBackendFolder.test.url.path), ["waypoint.sqlite3"])
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        let missing = await PhoneBackendAppsOwn.missing()
        XCTAssertEqual(missing, [])
    }
}

@MainActor
final class PhoneBackendStartLaterTests: XCTestCase {
    func testTheNextLaunchOpensTheSameTripsByItselfAndGoingBackKeepsThem() async throws {
        let session = PhoneBackendSession.app, trip = PhoneBackendFirstLaunchTests.trip
        let key = PhoneBackendKeychain.app.read()
        try await PhoneBackendApp.waitForThePage()
        add(try await PhoneBackendApp.tripsOnThePage("start-6-the-next-launch"))
        XCTAssertTrue(PhoneBackendUse.isWithoutServer)
        XCTAssertTrue(session.report.text.contains("Start 1. Saved data: Python "), session.report.text)
        XCTAssertEqual(PhoneBackendKeychain.app.read(), key)
        let missing = await PhoneBackendAppsOwn.missing()
        XCTAssertEqual(missing, [])

        PhoneBackendWindow.open()
        try await PhoneBackendScreen.wait("the way back", in: session) { PhoneBackendWindow.window != nil }
        add(try await PhoneBackendPicture.of(XCTUnwrap(PhoneBackendWindow.window), "start-7-the-way-back"))
        XCTAssertEqual(PhoneBackendSession.shared.report.runs, [])
        PhoneBackendWindow.close()

        try PhoneBackendUse.end()
        try await PhoneBackendApp.waitForTheFirstScreen()
        XCTAssertFalse(PhoneBackendUse.isWithoutServer)
        XCTAssertNil(session.web)
        XCTAssertTrue(PhoneBackendFolder.app.hasData)
        XCTAssertEqual(PhoneBackendKeychain.app.read(), key)

        let test = PhoneBackendSession.shared
        await test.appear()
        XCTAssertEqual(test.state, .failed(.theAppsTripsAreOpen))
        await test.deleteData()
        XCTAssertEqual(test.state, .deleted)
        test.leave()
        XCTAssertEqual(PhoneBackendKeychain().read(), .missing)
        XCTAssertFalse(PhoneBackendFolder.test.hasData)
        XCTAssertEqual(PhoneBackendKeychain.app.read(), key)
        let names = try await PhoneBackend.shared.tripNames()
        XCTAssertEqual(names, [trip])

        try PhoneBackendUse.begin()
        try await PhoneBackendApp.waitForThePage()
        add(try await PhoneBackendApp.tripsOnThePage("start-8-opened-again"))
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        Keychain.set(Data(PhoneBackendApp.savedServer.utf8), for: "server")
        Keychain.set(Data("1".utf8), for: "open")
    }
}

@MainActor
final class PhoneBackendSavedServerTests: XCTestCase {
    func testASavedServerComesFirstAndTheTripsOnThisIPhoneStay() async throws {
        try await PhoneBackendScreen.wait("the saved server", in: .app) { ShellViewController.serverURL?.absoluteString == PhoneBackendApp.savedServer }
        XCTAssertFalse(PhoneBackendApp.showsTheFirstScreen)
        XCTAssertFalse(PhoneBackendUse.isWithoutServer)
        XCTAssertEqual(PhoneBackendSession.app.report.runs, [])
        XCTAssertTrue(PhoneBackendFolder.app.hasData)
        guard case .found = PhoneBackendKeychain.app.read() else { return XCTFail("The key is not in the Keychain.") }
        await ServerSession.shared.signOut()
        try PhoneBackendApp.forgetEverything()
    }
}
#endif
