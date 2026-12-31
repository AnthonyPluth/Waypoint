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
        let device = ModelTestPhone.device()
        XCTAssertFalse(device.model.isEmpty)
        XCTAssertFalse(device.model.contains("\0"))
        XCTAssertEqual(device.system, UIDevice.current.systemVersion)
    }

    func testAnOrdinaryInfoPlistAllowsNoBackgroundTask() {
        XCTAssertFalse(ModelTestBackground.isPermitted)
        XCTAssertEqual(ModelTestBackground.identifier(.refresh), "\(Bundle.main.bundleIdentifier ?? "").model-test.refresh")
    }

    func testApplesErrorsAreNamedInTheTestsOwnWords() throws {
        guard #available(iOS 27.0, *) else { return }
        struct Odd: Error {}
        func named(_ error: any Error) -> ModelTestFailure? { AppleModelReader.failure(for: error) as? ModelTestFailure }
        let long = LanguageModelError.contextSizeExceeded(.init(contextSize: 4_096, tokenCount: 5_000, debugDescription: "", metadata: [:]))
        XCTAssertEqual(named(long), .tooLong(tokens: 5_000, limit: 4_096))
        XCTAssertEqual(named(LanguageModelError.rateLimited(.init(resetDate: nil, debugDescription: "", metadata: [:]))), .rateLimited(wait: nil))
        let later = LanguageModelError.rateLimited(.init(resetDate: Date(timeIntervalSinceNow: 60), debugDescription: "", metadata: [:]))
        guard case .rateLimited(let wait?)? = named(later) else { return XCTFail("no wait") }
        XCTAssertTrue((55...60).contains(wait), "\(wait)")
        XCTAssertEqual(named(GeneratedContent.ParsingError(rawContent: "{", underlyingError: nil, debugDescription: "")), .unreadable)
        XCTAssertTrue(named(Odd())?.text.hasPrefix("error: Odd, ") == true)
        XCTAssertTrue(AppleModelReader.failure(for: CancellationError()) is CancellationError)
    }

    func testEachKindsShapeBecomesTheFieldsThatAreScored() {
        guard #available(iOS 27.0, *) else { return }
        let flight = ModelTestGeneratedFlight(flightNumber: "DL 9417", airline: "Delta", confirmation: "none", departureAirport: "ATL", arrivalAirport: "BOS",
                                              departureDate: "2027-03-08", departureTime: "07:20", arrivalDate: "2027-03-08", arrivalTime: "none")
        XCTAssertEqual(flight.item, ModelTestItem([.kind: ["flight"], .company: ["Delta"], .from: ["ATL"], .to: ["BOS"], .startDate: ["2027-03-08"],
                                                   .startTime: ["07:20"], .endDate: ["2027-03-08"], .flightNumber: ["DL 9417"]]))
        let stay = ModelTestGeneratedStay(name: "Lamp Inn", address: "1 Lamp Road", confirmation: "AB12", checkInDate: "2027-05-01", checkInTime: "15:00",
                                          checkOutDate: "2027-05-02", checkOutTime: "11:00")
        XCTAssertEqual(stay.item, ModelTestItem([.kind: ["hotel"], .company: ["Lamp Inn"], .from: ["Lamp Inn"], .address: ["1 Lamp Road"], .confirmation: ["AB12"],
                                                 .startDate: ["2027-05-01"], .startTime: ["15:00"], .endDate: ["2027-05-02"], .endTime: ["11:00"]]))
        let car = ModelTestGeneratedCar(company: "Lamp Cars", confirmation: "AB12", pickUpPlace: "Here", pickUpAddress: "1 Lamp Road", pickUpDate: "2027-05-01",
                                        pickUpTime: "10:00", returnPlace: "There", returnDate: "2027-05-02", returnTime: "11:00")
        XCTAssertEqual([car.item[.from], car.item[.to], car.item[.address]], ["Here", "There", "1 Lamp Road"])
        let found = ModelTestGeneratedFound(mail: .newBooking, bookings: [ModelTestGeneratedEntry(kind: .cruise, line: "Lamp Cruises")])
        XCTAssertEqual(found.found, ModelTestFound(mail: .newBooking, bookings: [.init(kind: .cruise, line: "Lamp Cruises")]))
    }

    func testEachListingShapeBecomesTheBookingsThatAreRead() {
        guard #available(iOS 27.0, *) else { return }
        let every = ModelTestGeneratedEvery(mail: .reminder, bookings: [ModelTestGeneratedEveryEntry(kind: .flight, line: "Out"), ModelTestGeneratedEveryEntry(kind: .flight, line: "Back")])
        XCTAssertEqual(every.found, ModelTestFound(mail: .reminder, bookings: [.init(kind: .flight, line: "Out"), .init(kind: .flight, line: "Back")]))
        XCTAssertEqual(ModelTestGeneratedOtherEntry(kind: .parking, line: "Lamp Lot").booking, ModelTestFound.Booking(kind: .parking, line: "Lamp Lot"))
        XCTAssertEqual(ModelTestPass.others.kinds.map(\.rawValue), ["train", "cruise", "parking"])
        for mail in [ModelTestGeneratedMail.newBooking, .changedBooking, .reminder, .cancelledBooking, .advertisement, .accountStatement, .other] {
            XCTAssertEqual(ModelTestGeneratedSort(mail: mail).mail.mail.rawValue, mail.rawValue)
        }
    }

    func testTheModelsAnswerBecomesTheFieldsThatAreScored() {
        guard #available(iOS 27.0, *) else { return }
        let lounge = ModelTestGeneratedLounge(name: "Summit Room", terminal: nil, side: .landside, gates: [], networks: ["Priority Pass"], hours: nil)
        XCTAssertEqual(lounge.item, ModelTestItem([.name: ["Summit Room"], .side: ["landside"], .networks: ["Priority Pass"]]))
    }
}
#endif
