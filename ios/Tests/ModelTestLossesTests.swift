#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

/// Where the report says that a missing booking was lost.
final class ModelTestLossesTests: XCTestCase {
    private let package = ModelTestCases.roundTwo.first { $0.id == "new-package" }!
    private let out = ModelTestFound.Booking(kind: .flight, line: "London Gatwick (LGW) 07:05, Lisbon (LIS) 09:55")
    private let back = ModelTestFound.Booking(kind: .flight, line: "Lisbon (LIS) 19:40, London Gatwick (LGW) 22:25")
    private let stay = ModelTestFound.Booking(kind: .hotel, line: "Casa Azulejo Exemplo, Rua do Exemplo 12, 1100-000 Lisboa")
    private let quick = ModelTestAsker(pauses: [])

    /// The way back is missing from the answer, and `more` is what is known of it.
    private func loss(_ more: [ModelTestListed], mail: ModelTestMail = .newBooking, method: ModelTestMethod = .everyFlight, leftOut: [ModelTestPass] = [], failed: [ModelTestPass] = [],
                      items: [ModelTestItem]? = nil) -> [ModelTestLoss] {
        let right = package.expected
        let known = [ModelTestListed(booking: out, fate: .read([right[0]])), ModelTestListed(booking: stay, fate: .read([right[1]]))]
        let answer = ModelTestAnswer(items: items ?? Array(right.prefix(2)), asked: [], failure: nil, failed: 0, pieces: 2, mail: mail, listed: known + more, leftOut: leftOut,
                                     failedPasses: failed)
        return ModelTestLoss.of(ModelTestResult(test: package, method: method, answer: answer))
    }

    func testEachWayToLoseABookingHasWordsOfItsOwn() {
        let right = package.expected
        XCTAssertEqual(loss([]), [ModelTestLoss(item: right[2], why: .notListed)])
        let ways: [([ModelTestListed], ModelTestLoss.Step, String)] = [
            ([], .notListed, "NOT LISTED"),
            ([ModelTestListed(booking: .init(kind: .flight, line: "easyJet U2 9478 to London, September 19"), fate: .notWritten)], .lineNotWritten,
             "LINE NOT IN THE EMAIL: “easyJet U2 9478 to London, September 19”"),
            ([ModelTestListed(booking: back, fate: .read([right[0]]))], .details, "LOST BY THE DETAILS: “\(back.line)” became \(right[0].summary)"),
            ([ModelTestListed(booking: back, fate: .failed(.refused))], .details, "DETAILS FAILED for “\(back.line)”"),
            ([ModelTestListed(booking: back, fate: .repeated)], .sameLine, "LISTED WITH ANOTHER ONE'S LINE: “\(back.line)”"),
            ([ModelTestListed(booking: back, fate: .tooMany)], .notListed, "NOT READ, more than 8 were listed"),
            // One part of a long email.
            ([ModelTestListed(booking: back, fate: .setAside(.accountStatement))], .notListed, "NOT LISTED, the email was taken for an account statement"),
            ([ModelTestListed(booking: .init(kind: .flight, line: "Your Lisbon city break is booked"), fate: .read([right[0]]))], .unclear,
             "UNCLEAR, listed with a line that fits several: “Your Lisbon city break is booked”"),
        ]
        for (more, step, words) in ways {
            let losses = loss(more)
            XCTAssertEqual(losses.map(\.item), [right[2]], words)
            XCTAssertEqual(losses.map(\.step), [step], words)
            XCTAssertEqual(losses.map(\.words), [words])
        }
        XCTAssertEqual(loss([], method: .byType, leftOut: [.flights]).map(\.words), ["NOT LISTED, plain code left the pass for flights out"])
        XCTAssertEqual(loss([], method: .byType, failed: [.flights]).map(\.words), ["NOT LISTED, the pass for flights failed"])
        XCTAssertEqual(loss([], method: .byType, leftOut: [.cars], failed: [.others]).map(\.words), ["NOT LISTED"])
        XCTAssertEqual(loss([], mail: .advertisement, items: []).map(\.words), Array(repeating: "NOT LISTED, the email was taken for an advertisement", count: 3))
        XCTAssertEqual(loss([], items: right), [])
    }

    func testAnEmailWithoutAnAnswerAndABookingThatARuleDroppedAreSaidSo() {
        let answer = ModelTestAnswer(items: nil, asked: [], failure: .refused, failed: 1, pieces: 1)
        XCTAssertEqual(ModelTestLoss.of(ModelTestResult(test: package, method: .everyFlight, answer: answer)).map(\.step), [.noAnswer, .noAnswer, .noAnswer])
        let dropped = package.expected[2].setting(.startTime, "19:30")
        let losses = loss([ModelTestListed(booking: back, fate: .read([dropped]))], items: Array(package.expected.prefix(2)) + [dropped])
        XCTAssertEqual(losses.map(\.why), [.rule(.startNotWritten)])
    }

    func testWhenEveryDetailsRequestFailsTheListingStillSaysWhereEachWasLost() async throws {
        let model = FakeModel(), right = package.expected, out = out, stay = stay
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [out, stay]) }
        model.answer = { _ in throw ModelTestFailure.refused }
        let read = await ModelTestTwoSteps.read(package.text, first: .everyBooking, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertNil(answer.items)
        let losses = ModelTestLoss.of(ModelTestResult(test: package, method: .everyFlight, answer: answer))
        XCTAssertEqual(losses, [ModelTestLoss(item: right[0], why: .detailsFailed(out.line)), ModelTestLoss(item: right[1], why: .detailsFailed(stay.line)),
                                ModelTestLoss(item: right[2], why: .notListed)])
        let noPass = ModelTestAnswer(items: nil, asked: [], failure: .refused, failed: 1, pieces: 1, mail: .newBooking, leftOut: [.stays], failedPasses: [.flights])
        XCTAssertEqual(ModelTestLoss.of(ModelTestResult(test: package, method: .byType, answer: noPass)).map(\.why),
                       [.passFailed(.flights), .passLeftOut(.stays), .passFailed(.flights)])
    }

    /// The model lists one line of the email for each booking, most often the one with the number or the places.
    func testTheLineWithAFlightsNumberBelongsToThatFlight() {
        for test in ModelTestCases.seen {
            let lines = test.text.components(separatedBy: "\n")
            for (index, item) in test.expected.enumerated() {
                guard let number = item[.flightNumber], let line = lines.first(where: { ModelTestCompare.appears(number, .flightNumber, in: $0) }) else { continue }
                XCTAssertEqual(ModelTestLoss.place(of: .init(kind: .flight, line: line), among: test.expected), index, "\(test.id): \(line)")
            }
        }
        for (index, listed) in [out, stay, back].enumerated() { XCTAssertEqual(ModelTestLoss.place(of: listed, among: package.expected), index) }
        XCTAssertNil(ModelTestLoss.place(of: .init(kind: .flight, line: "easyJet"), among: package.expected))
    }

    func testTheReportSaysWhereEachWasLostAndCountsThemByMethod() async {
        let model = FakeModel(), right = package.expected, out = out, back = back
        // The first step of C forgets the way back, that of D gives it with a line of its own making, and the details of E answer the way out twice.
        model.found = { request in
            switch request.kind {
            case .whichBookings: return ModelTestFound(mail: .newBooking, bookings: [out])
            case .everyBooking: return ModelTestFound(mail: .newBooking, bookings: [out, .init(kind: .flight, line: "Returning home, U2 9478, Lisbon Airport, Sunday evening")])
            default: return ModelTestFound(mail: .newBooking, bookings: [out, back])
            }
        }
        model.answer = { _ in [right[0]] }
        let test = ModelTestCase(id: "trip", set: .unseen, title: "trip", text: package.text, expected: [right[0], right[2]])
        let runner = ModelTestRunner(reader: model, asker: quick, cases: [test]) { ModelTestDevice(model: "iPhone0,0", system: "27.0", app: "1", lowPower: false, heat: "normal") }
        let done = await runner.run([.unseen]) { _ in }
        let text = ModelTestReport.text([done])
        for line in ["\nC: 1 of 2 bookings found, 0 invented, 50% of fields right, 0 of 1 all right, 2 requests, ", "\n   lost 1: 1 not listed\nD: ",
                     "\n   lost 1: 1 listed with a line not in the email\nE: ", " 0 of 1 all right, 6 requests, ", "\n   lost 1: 1 lost by the details step\n",
                     "WHERE EACH MISSING BOOKING WAS LOST\n- C unseen, trip: \(right[2].summary): NOT LISTED\n- D unseen, trip: \(right[2].summary): LINE NOT IN THE EMAIL: “Returning home",
                     "- E unseen, trip: \(right[2].summary): LOST BY THE DETAILS: “\(back.line)” became \(right[0].summary)",
                     "Unseen emails: 3 made, 1 left out because the email has no word of that type, none of those was needed"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
    }

    func testAPassThatWasNeededAndLeftOutIsNamed() {
        let answer = ModelTestAnswer(items: [], asked: [], failure: nil, failed: 0, pieces: 2, mail: .newBooking, leftOut: [.stays, .cars])
        let set = ModelTestAnswer(items: [], asked: [], failure: nil, failed: 0, pieces: 0, mail: .advertisement)
        let results = [answer, set].map { ModelTestResult(test: package, method: .byType, answer: $0) }
        XCTAssertEqual(ModelTestPassCount.of(results), ModelTestPassCount(made: 2, leftOut: 2, needed: ["new-package"]))
        XCTAssertEqual(ModelTestPassCount.of([ModelTestResult(test: package, method: .everyFlight, answer: answer)]), ModelTestPassCount(made: 0, leftOut: 0, needed: []))
    }
}
#endif
