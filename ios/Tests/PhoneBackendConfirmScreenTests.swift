#if PHONE_BACKEND
import UIKit
import WebKit
import XCTest
@testable import Waypoint

/// A made-up email from "Read an email" to a booking in a trip, through the page's confirm screen: with the page opened for it, already open, and after a stop and a start.
@MainActor
final class PhoneBackendConfirmScreenTests: XCTestCase {
    private var session: PhoneBackendSession { PhoneBackendScreen.session }

    func testAMadeUpEmailGoesThroughTheConfirmScreenIntoATrip() async throws {
        try PhoneBackendFolder.test.remove()
        _ = PhoneBackendKeychain().remove()
        let handover = PhoneBackendHandover.shared

        XCTAssertTrue(handover.hold(try sample("structured")))
        try await PhoneBackendScreen.open()
        try await PhoneBackendScreen.waitForText("This email’s booking is now in your trips")
        XCTAssertFalse(handover.isHolding)
        let first = try await flights()
        XCTAssertEqual(first, ["EX7R2P ATL BOS"])

        await session.addMadeUpTrips()
        session.note = nil
        try await waitForANewPage(without: "This email’s booking is now in your trips")
        let before = try await waiting()
        let trip = try XCTUnwrap(ModelTestCases.roundOne.first { $0.id == "round-trip" })
        let model = FakeModel(), lines = ["DL 9417   Main Cabin (V)", "DL 9422   Main Cabin (V)"]
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: lines.map { .init(kind: .flight, line: $0) }) }
        model.answer = { request in
            guard case .details(_, let line) = request.kind, let place = lines.firstIndex(of: line) else { return [] }
            return [trip.expected[place]]
        }
        try await use(model)
        try await handOver("round-trip")
        try await PhoneBackendScreen.waitForText("Waypoint found 2 bookings")
        XCTAssertFalse(handover.isHolding)
        try await keepPicture("confirm-screen")
        let one = try await waiting()
        XCTAssertEqual(one, before + 1)
        let untouched = try await flights().filter { $0.hasPrefix("HX4T9B") }
        XCTAssertEqual(untouched, [], "Nothing is a booking before a person adds it.")
        try await press("Add all 2")
        try await PhoneBackendScreen.waitForText("All done. What you added is in your trips.")
        try await keepPicture("confirm-screen-added")
        let added = try await flights().filter { $0.hasPrefix("HX4T9B") }
        XCTAssertEqual(added, ["HX4T9B ATL BOS", "HX4T9B BOS ATL"])
        let left = try await waiting()
        XCTAssertEqual(left, before)
        let readings = model.asked.filter { if case .details = $0.kind { return false } else { return true } }
        XCTAssertEqual(readings.count, 1, "The email is read once.")

        XCTAssertTrue(handover.hold(try sample("hotel")))
        await session.deleteData()
        XCTAssertEqual(session.state, .deleted, session.report.text)
        XCTAssertFalse(handover.isHolding)
        await session.start()
        try await PhoneBackendScreen.waitForThePage()
        try await PhoneBackendScreen.waitForText("Upcoming")
        let empty = try await flights()
        XCTAssertEqual(empty, [])
        try await handOver("structured")
        try await PhoneBackendScreen.waitForText("This email’s booking is now in your trips")
        let after = try await flights()
        XCTAssertEqual(after, ["EX7R2P ATL BOS"])
        await session.deleteData()
    }

    func testAServersPageAndAnyOtherRequestAreRefused() async throws {
        let handover = PhoneBackendHandover()
        XCTAssertTrue(handover.hold(.text("a made-up email")))
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        PhoneBackendBridge(handover: handover).serve(in: configuration)
        PhoneBackendPages { _ in PhoneBackendAnswer(status: 200, headers: [("Content-Type", "text/html")], body: Data("<p>A made-up page</p>".utf8)) }.serve(in: configuration)
        let view = WKWebView(frame: .zero, configuration: configuration)

        view.loadHTMLString("<p>A made-up page</p>", baseURL: URL(string: "https://waypoint.example/"))
        try await wait(for: "https:", in: view)
        let onAServer = try await ask(view)
        XCTAssertEqual(onAServer, "refused: Nothing is shared here.")
        XCTAssertTrue(handover.isHolding)

        view.load(URLRequest(url: PhoneBackendAddress.home))
        try await wait(for: "waypoint-local:", in: view)
        let another = try await ask(view, "load")
        XCTAssertEqual(another, "refused: Nothing is shared here.")
        let onThePhone = try await ask(view)
        XCTAssertEqual(onThePhone, "a made-up email")
        let again = try await ask(view)
        XCTAssertEqual(again, "nothing")
    }

    private func sample(_ id: String) throws -> PhoneBackendEmail { try XCTUnwrap(PhoneBackendSampleEmail.all.first { $0.id == id }).email() }

    /// What a press on a made-up email in "Read an email" does.
    private func handOver(_ id: String) async throws {
        let reading = PhoneBackendReadEmailTry(session: session)
        XCTAssertTrue(reading.opensConfirm)
        await reading.use(try sample(id))
        XCTAssertEqual(reading.step, .handedOver)
        XCTAssertNil(reading.trouble)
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

    /// The made-up trips open the page again: an email given to the one that goes away would go with it.
    private func waitForANewPage(without old: String) async throws {
        for _ in 0..<600 {
            if let shown = try? await PhoneBackendScreen.text(), shown.contains("Upcoming"), !shown.contains(old) { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "The page never opened again. It shows: \(try await PhoneBackendScreen.text().prefix(1_000))")
    }

    private func flights() async throws -> [String] {
        let trips = try await PhoneBackend.shared.json("/api/trips")["trips"] as? [[String: Any]] ?? []
        return trips.flatMap { $0["segments"] as? [[String: Any]] ?? [] }.filter { ["EX7R2P", "HX4T9B"].contains($0["confirmation"] as? String) }
            .map { "\($0["confirmation"] ?? "") \($0["origin"] ?? "") \($0["destination"] ?? "")" }.sorted()
    }

    private func press(_ name: String) async throws {
        let script = "const found = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === name && !b.disabled); if (found) found.click(); return !!found;"
        for _ in 0..<100 {
            if (try? await session.web?.view.callAsyncJavaScript(script, arguments: ["name": name], in: nil, contentWorld: .page)) as? Bool == true { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "There is no “\(name)” to press. The page shows: \(try await PhoneBackendScreen.text().prefix(1_000))")
    }

    private func wait(for scheme: String, in view: WKWebView) async throws {
        for _ in 0..<300 {
            let script = "return location.protocol + document.body.innerText.trim();"
            if (try? await view.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .page)) as? String == scheme + "A made-up page" { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "The made-up page at \(scheme) never opened.")
    }

    private func ask(_ view: WKWebView, _ type: String = "pendingShare") async throws -> String? {
        let script = """
        try {
          const reply = await window.webkit.messageHandlers.waypointPhone.postMessage({ type });
          return reply.share === null ? "nothing" : reply.share.text;
        } catch (error) { return "refused: " + (error.message || error); }
        """
        return try await view.callAsyncJavaScript(script, arguments: ["type": type], in: nil, contentWorld: .page) as? String
    }

    private func keepPicture(_ name: String) async throws {
        try await Task.sleep(nanoseconds: 1_500_000_000)
        let window = try XCTUnwrap(PhoneBackendWindow.window)
        let picture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: window.bounds).image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }, quality: .original)
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
    }
}
#endif
