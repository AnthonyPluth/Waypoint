#if PHONE_BACKEND
import UIKit
import WebKit
import XCTest
@testable import Waypoint

/// Made-up emails from the share extension's folder to bookings in a trip, in the app as it is used without a server.
@MainActor
final class PhoneBackendShareSheetTests: XCTestCase {
    private let session = PhoneBackendSession.app

    /// The launches after this one start from the same place, also when it stopped halfway.
    override func tearDown() async throws {
        ShareInbox.live?.clear()
        if PhoneBackendUse.isWithoutServer { try PhoneBackendUse.end() }
        try? await PhoneBackend.shared.stopServer()
        try PhoneBackendApp.forgetEverything()
    }

    func testWhatIsSharedWithoutAServerIsConfirmedOneEmailAfterAnother() async throws {
        let box = try XCTUnwrap(ShareInbox.live, "The app has no App Group in this simulator.")
        try await PhoneBackendApp.waitForTheFirstScreen()
        try PhoneBackendApp.forgetEverything()
        box.clear()

        _ = try share("structured", in: box)
        await session.lookForSharedItems()
        let beforeTheChoice = await PhoneBackendInbox.app.next()
        XCTAssertNil(beforeTheChoice)
        XCTAssertEqual(box.pending().count, 1)
        XCTAssertFalse(box.staysOnThePhone)

        try PhoneBackendUse.begin()
        try await PhoneBackendApp.waitForThePage()
        try await PhoneBackendScreen.waitForText("This email’s booking is now in your trips", in: session)
        XCTAssertEqual(box.pending(), [])
        XCTAssertTrue(box.staysOnThePhone)
        let first = try await flights()
        XCTAssertEqual(first, ["EX7R2P ATL BOS"])

        let model = FakeModel(), before = try await waiting()
        try prepare(model)
        try await use(model)
        _ = try share("round-trip", in: box)
        let interrupted = try share("hotel", in: box)
        model.state = .unavailable
        try await answerWithoutDeleting(interrupted, in: box)
        model.state = .available
        let filed = try await waiting()
        XCTAssertEqual(filed, before + 1)

        await session.lookForSharedItems()
        try await PhoneBackendScreen.waitForText("Waypoint found 2 bookings", in: session)
        XCTAssertEqual(box.pending().map(\.id), [interrupted], "One is read at a time, and goes as soon as it was.")
        add(try await PhoneBackendPicture.of(XCTUnwrap(PhoneBackendApp.window), "share-sheet-confirm"))
        let untouched = try await flights()
        XCTAssertEqual(untouched, first, "Nothing is a booking before a person adds it.")
        await session.lookForSharedItems()
        try await Task.sleep(nanoseconds: 1_000_000_000)
        XCTAssertEqual(box.pending().map(\.id), [interrupted], "The next one waits for the one before.")
        try await press("Add all 2")
        try await PhoneBackendScreen.waitForText("All done. What you added is in your trips.", in: session)
        let added = try await flights()
        XCTAssertEqual(added, first + ["HX4T9B ATL BOS", "HX4T9B BOS ATL"])
        XCTAssertEqual(model.asked.filter { if case .details = $0.kind { return false } else { return true } }.count, 1, "The email is read once.")

        model.state = .unavailable
        try await go("#trips")
        try await PhoneBackendScreen.waitForText("If you leave, a reminder waits in Review.", in: session)
        XCTAssertEqual(box.pending(), [])
        let again = try await waiting()
        XCTAssertEqual(again, filed, "The one that was answered before the app closed is not filed twice.")
        try await go("#trips")
        try await Task.sleep(nanoseconds: 1_000_000_000)
        let place = try await run("return location.hash;") as? String
        XCTAssertEqual(place, "#trips")

        try PhoneBackendUse.end()
        try await PhoneBackendApp.waitForTheFirstScreen()
        _ = try share("hotel", in: box)
        await session.lookForSharedItems()
        let afterwards = await PhoneBackendInbox.app.next()
        XCTAssertNil(afterwards)
        XCTAssertEqual(box.pending().count, 1)
    }

    private func share(_ id: String, in box: ShareInbox) throws -> String {
        let email = try XCTUnwrap(PhoneBackendSampleEmail.all.first { $0.id == id }).email()
        return try box.add(kind: email.item.kind, text: email.item.text, name: email.item.name, file: email.file).id
    }

    /// What an app that is closed at the wrong moment leaves: the backend has answered, and the item is still in the folder.
    private func answerWithoutDeleting(_ id: String, in box: ShareInbox) async throws {
        let item = try XCTUnwrap(box.pending().first { $0.id == id })
        let answer = try await PhoneBackend.shared.handle(XCTUnwrap(PhoneBackendEmail(item: item, file: box.file(for: item)).request))
        XCTAssertEqual(answer.status, 200)
        XCTAssertTrue(box.pending().contains { $0.id == id })
    }

    private func prepare(_ model: FakeModel) throws {
        let trip = try XCTUnwrap(ModelTestCases.roundOne.first { $0.id == "round-trip" }), lines = ["DL 9417   Main Cabin (V)", "DL 9422   Main Cabin (V)"]
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: lines.map { .init(kind: .flight, line: $0) }) }
        model.answer = { request in
            guard case .details(_, let line) = request.kind, let place = lines.firstIndex(of: line) else { return [] }
            return [trip.expected[place]]
        }
    }

    private func use(_ model: FakeModel) async throws {
        let reader = PhoneBackendEmailReader(model: model, asker: ModelTestAsker(limit: .seconds(5), pauses: []), tells: { _ in })
        try await PhoneBackend.shared.threads.run {
            _ = try PhonePythonObject.module("waypoint.server.phone").attribute("use_reader").call(PhoneBackendReaderCall.function { await reader.answer($0).json })
        }
    }

    private func waiting() async throws -> Int {
        let state = try await PhoneBackend.shared.json("/api/state")
        return try XCTUnwrap(state["review_count"] as? Int)
    }

    private func flights() async throws -> [String] {
        let trips = try await PhoneBackend.shared.json("/api/trips")["trips"] as? [[String: Any]] ?? []
        return trips.flatMap { $0["segments"] as? [[String: Any]] ?? [] }.map { "\($0["confirmation"] ?? "") \($0["origin"] ?? "") \($0["destination"] ?? "")" }.sorted()
    }

    private func run(_ script: String, _ arguments: [String: Any] = [:]) async throws -> Any? {
        try await XCTUnwrap(session.web).view.callAsyncJavaScript(script, arguments: arguments, in: nil, contentWorld: .page)
    }

    private func go(_ place: String) async throws { _ = try await run("location.hash = place;", ["place": place]) }

    private func press(_ name: String) async throws {
        for _ in 0..<100 {
            if try await run("const found = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === name && !b.disabled); if (found) found.click(); return !!found;", ["name": name]) as? Bool == true { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "There is no “\(name)” to press. The page shows: \(try await PhoneBackendScreen.text(in: session).prefix(1_000))")
    }
}
#endif
