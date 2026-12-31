#if PHONE_BACKEND
import Foundation
import XCTest
@testable import Waypoint

/// The email that waits for the confirm screen: in memory, once, and only for the phone's own page.
final class PhoneBackendHandoverTests: XCTestCase {
    private let ask: [String: Any] = ["type": "pendingShare"]
    private let handover = PhoneBackendHandover()

    private func page(_ body: Any) throws -> [String: Any] {
        try handover.answer(body, scheme: "waypoint-local", host: "waypoint.local", isMainFrame: true)
    }

    private func share() throws -> [String: String]? { try page(ask)["share"] as? [String: String] }

    func testThePageGetsTheSameFieldsAsTheShareSheetsRequestAndGetsThemOnce() throws {
        let email = PhoneBackendEmail.file(named: "Booking.eml", Data("a made-up file".utf8))
        XCTAssertTrue(handover.hold(email))
        XCTAssertTrue(handover.isHolding)
        let reply = try page(ask)
        XCTAssertEqual(reply["version"] as? Int, 1)
        XCTAssertEqual(reply["share"] as? [String: String], ["kind": "file", "id": email.item.id, "name": "Booking.eml", "file": Data("a made-up file".utf8).base64EncodedString()])
        XCTAssertFalse(handover.isHolding)
        let again = try page(ask)
        XCTAssertTrue(again["share"] is NSNull, "\(again)")
        XCTAssertEqual(again["version"] as? Int, 1)
    }

    func testPagesThatAskAtTheSameTimeGetItOnce() {
        for _ in 0..<50 {
            XCTAssertTrue(handover.hold(.text("a made-up email")))
            let got = PhoneBackendTally()
            DispatchQueue.concurrentPerform(iterations: 8) { _ in
                let reply = try? handover.answer(["type": "pendingShare"], scheme: "waypoint-local", host: "waypoint.local", isMainFrame: true)
                if reply?["share"] is [String: Any] { got.add() }
            }
            XCTAssertEqual(got.count, 1)
        }
    }

    func testANewEmailTakesThePlaceOfOneThatWasNeverTaken() throws {
        XCTAssertTrue(handover.hold(.text("the first")))
        XCTAssertTrue(handover.hold(.text("the second")))
        XCTAssertEqual(try share()?["text"], "the second")
        XCTAssertNil(try share())
    }

    func testOneThatIsDroppedIsGone() throws {
        XCTAssertTrue(handover.hold(.text("a made-up email")))
        handover.drop()
        XCTAssertFalse(handover.isHolding)
        XCTAssertNil(try share())
    }

    func testAFileThatHasNothingInItIsNotHeldAndTheOneBeforeItStays() throws {
        XCTAssertTrue(handover.hold(.text("the first")))
        var empty = PhoneBackendEmail.file(named: "Booking.eml", Data())
        empty.file = nil
        XCTAssertFalse(handover.hold(empty))
        XCTAssertEqual(try share()?["text"], "the first")
    }

    func testNoOtherPageAndNoFrameInItGetsAnything() throws {
        XCTAssertTrue(handover.hold(.text("a made-up email")))
        for (scheme, host, isMainFrame) in [("https", "waypoint.example", true), ("https", "waypoint.local", true), ("http", "waypoint.local", true), ("waypoint-local", "waypoint.example", true),
                                            ("waypoint-local", "", true), ("", "", true), ("waypoint-local", "waypoint.local", false)] {
            XCTAssertThrowsError(try handover.answer(ask, scheme: scheme, host: host, isMainFrame: isMainFrame)) { XCTAssertEqual($0 as? PhoneBackendHandover.Failure, .notItsPage) }
        }
        XCTAssertTrue(handover.isHolding)
        XCTAssertEqual(try share()?["text"], "a made-up email")
    }

    func testAnythingElseThePageAsksIsAnErrorAndTakesNothing() throws {
        XCTAssertTrue(handover.hold(.text("a made-up email")))
        let others: [Any] = ["pendingShare", ["type": "load"], ["type": "pendingArrival"], [String: Any](), 1]
        for body in others {
            XCTAssertThrowsError(try page(body)) { XCTAssertEqual($0 as? PhoneBackendHandover.Failure, .unknownRequest) }
        }
        XCTAssertTrue(handover.isHolding)
    }
}

private final class PhoneBackendTally: @unchecked Sendable {
    private let lock = NSLock()
    private var counted = 0
    var count: Int { lock.withLock { counted } }
    func add() { lock.withLock { counted += 1 } }
}
#endif
