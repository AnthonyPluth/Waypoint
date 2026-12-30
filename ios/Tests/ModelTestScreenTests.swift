#if MODEL_TEST
import FoundationModels
import UIKit
import XCTest
@testable import Waypoint

@MainActor
final class ModelTestScreenTests: XCTestCase {
    private func wait(_ what: String, until done: () -> Bool) async throws {
        for _ in 0..<100 where !done() { try await Task.sleep(for: .milliseconds(100)) }
        XCTAssertTrue(done(), what)
    }

    func testTheTestOpensInItsOwnWindowAboveTheAppAndCloseTakesItAway() async throws {
        ModelTestWindow.open()
        try await wait("the window opens") { ModelTestWindow.window != nil }
        let shown = try XCTUnwrap(ModelTestWindow.window)
        let scene = try XCTUnwrap(shown.windowScene)
        XCTAssertGreaterThan(shown.windowLevel.rawValue, UIWindow.Level.normal.rawValue)
        XCTAssertFalse(shown.isHidden)
        ModelTestWindow.show(in: scene)
        XCTAssertTrue(ModelTestWindow.window === shown)
        ModelTestWindow.close()
        XCTAssertNil(ModelTestWindow.window)
        XCTAssertTrue(shown.isHidden)
        ModelTestWindow.close()
    }

    func testTheReportNamesThePhone() {
        let device = ModelTestModel.device()
        XCTAssertFalse(device.model.isEmpty)
        XCTAssertFalse(device.model.contains("\0"))
        XCTAssertEqual(device.system, UIDevice.current.systemVersion)
    }

    func testApplesErrorsAreNamedInTheTestsOwnWords() throws {
        guard #available(iOS 27.0, *) else { return }
        struct Odd: Error {}
        let long = LanguageModelError.contextSizeExceeded(.init(contextSize: 4_096, tokenCount: 5_000, debugDescription: "", metadata: [:]))
        XCTAssertEqual(AppleModelReader.failure(for: long) as? ModelTestFailure, .tooLong(tokens: 5_000, limit: 4_096))
        let limited = LanguageModelError.rateLimited(.init(resetDate: nil, debugDescription: "", metadata: [:]))
        XCTAssertEqual(AppleModelReader.failure(for: limited) as? ModelTestFailure, .rateLimited)
        XCTAssertTrue(AppleModelReader.failure(for: Odd()) is Odd)
        XCTAssertTrue(AppleModelReader.failure(for: CancellationError()) is CancellationError)
    }

    func testTheModelsAnswerBecomesTheFieldsThatAreScored() {
        guard #available(iOS 27.0, *) else { return }
        let flight = ModelTestGeneratedBooking(kind: .flight, company: "Delta", confirmation: nil, from: "ATL", to: "BOS", startDate: "2027-03-08", startTime: "07:20",
                                               endDate: nil, endTime: nil, flightNumber: "DL 9417", address: nil)
        XCTAssertEqual(flight.item, ModelTestItem([.kind: ["flight"], .company: ["Delta"], .from: ["ATL"], .to: ["BOS"], .startDate: ["2027-03-08"],
                                                   .startTime: ["07:20"], .flightNumber: ["DL 9417"]]))
        let lounge = ModelTestGeneratedLounge(name: "Summit Room", terminal: nil, side: .landside, gates: [], networks: ["Priority Pass"], hours: nil)
        XCTAssertEqual(lounge.item, ModelTestItem([.name: ["Summit Room"], .side: ["landside"], .networks: ["Priority Pass"]]))
    }
}
#endif
