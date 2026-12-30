#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

final class ModelTestScoringTests: XCTestCase {
    private let text = "Confirmation: K7PQ2M. Order 44120987. AS 9148, Seattle (SEA) to San Diego (SAN). See also LAX."

    private func flight(_ changes: [ModelTestField: String] = [:]) -> ModelTestItem {
        let whole: [ModelTestField: String] = [
            .kind: "flight", .company: "Alaska Airlines", .confirmation: "K7PQ2M", .from: "SEA", .to: "SAN", .startDate: "2027-02-19", .startTime: "09:05",
            .endDate: "2027-02-19", .endTime: "11:52", .flightNumber: "AS 9148",
        ]
        return ModelTestItem(whole.merging(changes) { $1 }.mapValues { [$0] })
    }

    private func tally(_ score: ModelTestScore, _ column: ModelTestColumn) -> ModelTestTally { score.tallies[column] ?? ModelTestTally() }

    func testValuesWrittenAnotherWayAreTheSame() {
        let same: [(ModelTestColumn, String, String)] = [
            (.confirmation, "K7PQ2M", "k7 pq2m"), (.confirmation, "PN-204718", "PN204718"), (.flightNumber, "DL 9417", "dl9417"),
            (.flightNumber, "BA 62", "BA 0062"), (.airportFrom, "SEA", "Seattle (SEA)"), (.airportTo, "SAN", "san"), (.startTime, "09:05", "9:05"),
            (.startTime, "21:05", "9:05 PM"), (.endTime, "00:10", "12:10 am"), (.startDate, "2027-03-04", "2027-3-4"),
            (.company, "Delta Air Lines", "DELTA"), (.address, "410 Example Quay, Portland, ME 04101", "410 Example Quay\nPortland ME 04101"),
            (.address, "410 Example Quay, Portland, ME 04101", "410 Example Quay, Portland"), (.placeFrom, "Port of Vancouver", "Port of Vancouver, Canada"),
            (.networks, "Priority Pass", "Priority Pass members"), (.networks, "Amex Centurion", "American Express Centurion Lounge"),
            (.terminal, "Concourse B", "B"), (.gates, "B32", "Gate B32"), (.hours, "05:00-22:00", "5 am to 10 pm"), (.kind, "flight", "Flight"),
        ]
        for (column, expected, answered) in same {
            XCTAssertTrue(ModelTestCompare.same(column, expected: expected, answered: answered), "\(column) \(expected) \(answered)")
        }
    }

    func testAnotherValueIsWrong() {
        let different: [(ModelTestColumn, String, String)] = [
            (.confirmation, "K7PQ2M", "K7PQ2N"), (.flightNumber, "DL 9417", "9417"), (.flightNumber, "DL 9417", "DL 9422"), (.airportFrom, "SEA", "Seattle"),
            (.airportFrom, "SEA", "SEA to SAN"), (.startTime, "21:05", "09:05"), (.startDate, "2027-03-04", "2027-04-03"), (.startDate, "2027-03-04", "03-04"),
            (.company, "Delta Air Lines", "United Airlines"), (.address, "410 Example Quay, Portland, ME 04101", "Portland"),
            (.placeTo, "Marseille Saint-Charles", "Paris Gare de Lyon"), (.hours, "05:00-22:00", "05:00-21:00"), (.gates, "B32", "B3"),
            (.networks, "Priority Pass", "Admirals Club"), (.side, "airside", "landside"),
        ]
        for (column, expected, answered) in different {
            XCTAssertFalse(ModelTestCompare.same(column, expected: expected, answered: answered), "\(column) \(expected) \(answered)")
        }
    }

    func testARightAnswerIsAllRight() {
        let score = ModelTestScorer.score(expected: [flight()], answered: [flight([.startTime: "9:05 AM", .confirmation: "k7pq2m"])], text: text)
        XCTAssertTrue(score.allRight)
        XCTAssertEqual(tally(score, .startTime), ModelTestTally(right: 1))
        XCTAssertEqual(tally(score, .airportFrom), ModelTestTally(right: 1))
        XCTAssertNil(score.tallies[.address])
    }

    func testEachFieldIsRightWrongMissedOrInvented() {
        let answer = flight([.startTime: "19:05", .endDate: "", .address: "1 Made Up Road"])
        let score = ModelTestScorer.score(expected: [flight()], answered: [answer], text: text)
        XCTAssertFalse(score.allRight)
        XCTAssertEqual(tally(score, .startTime), ModelTestTally(wrong: 1))
        XCTAssertEqual(tally(score, .endDate), ModelTestTally(missed: 1))
        XCTAssertEqual(tally(score, .address), ModelTestTally(invented: 1))
        XCTAssertEqual(score.mistakes, [
            ModelTestMistake(item: 1, column: .startTime, expected: "09:05", answered: "19:05", inText: nil),
            ModelTestMistake(item: 1, column: .endDate, expected: "2027-02-19", answered: nil, inText: nil),
            ModelTestMistake(item: 1, column: .address, expected: nil, answered: "1 Made Up Road", inText: nil),
        ])
    }

    func testAWrongCodeIsCatchableOnlyWhenTheEmailDoesNotHoldIt() {
        let made = ModelTestScorer.score(expected: [flight()], answered: [flight([.confirmation: "QQQQQQ", .to: "JFK", .flightNumber: "AS 914"])], text: text)
        for column in [ModelTestColumn.confirmation, .airportTo, .flightNumber] {
            XCTAssertEqual(tally(made, column), ModelTestTally(wrong: 1, catchable: 1), column.rawValue)
        }
        let copied = ModelTestScorer.score(expected: [flight()], answered: [flight([.confirmation: "4412 0987", .to: "LAX"])], text: text)
        XCTAssertEqual(tally(copied, .confirmation), ModelTestTally(wrong: 1, silent: 1))
        XCTAssertEqual(tally(copied, .airportTo), ModelTestTally(wrong: 1, silent: 1))
        XCTAssertEqual(copied.mistakes.map(\.inText), [true, true])
    }

    func testMissingAndExtraBookingsAreCountedWithTheirFields() {
        let back = flight([.from: "SAN", .to: "SEA", .flightNumber: "AS 9149", .startDate: "2027-02-22", .endDate: "2027-02-22", .startTime: "18:00"])
        let missing = ModelTestScorer.score(expected: [flight(), back], answered: [back], text: text)
        XCTAssertEqual(missing.missing, [flight()])
        XCTAssertTrue(missing.extra.isEmpty)
        XCTAssertEqual(tally(missing, .flightNumber), ModelTestTally(right: 1, missed: 1))

        let extra = ModelTestScorer.score(expected: [], answered: [flight()], text: text)
        XCTAssertEqual(extra.extra, [flight()])
        XCTAssertEqual(tally(extra, .confirmation), ModelTestTally(invented: 1, silent: 1))
        XCTAssertFalse(extra.allRight)
        XCTAssertTrue(ModelTestScorer.score(expected: [], answered: [], text: text).allRight)
    }

    func testAnswersInAnotherOrderAreStillPairedWithTheirBookings() {
        let back = flight([.from: "SAN", .to: "SEA", .flightNumber: "AS 9149", .startDate: "2027-02-22", .endDate: "2027-02-22"])
        XCTAssertEqual(ModelTestScorer.pairing(expected: [flight(), back], answered: [back, flight()]), [1, 0])
        XCTAssertTrue(ModelTestScorer.score(expected: [flight(), back], answered: [back, flight()], text: text).allRight)
    }

    func testThePairingIsTheBestInAllAndNotTheFirstThatFits() {
        let one = ModelTestItem([.kind: ["hotel"], .confirmation: ["A1"], .from: ["Lamp"]]), two = ModelTestItem([.kind: ["hotel"], .from: ["Lamp"]])
        let both = ModelTestItem([.kind: ["hotel"], .confirmation: ["A1"], .from: ["Lamp"]]), kindOnly = ModelTestItem([.kind: ["hotel"]])
        XCTAssertEqual(ModelTestScorer.pairing(expected: [two, one], answered: [both, kindOnly]), [1, 0])
    }

    func testAnswersThatAgreeOnNothingAreNotPaired() {
        let hotel = ModelTestItem([.kind: ["hotel"], .from: ["Lamp Inn"]])
        XCTAssertEqual(ModelTestScorer.pairing(expected: [flight()], answered: [hotel]), [nil])
    }

    func testGatesAndProgrammesAreCountedOneByOne() {
        let wanted = ModelTestItem([.name: ["Summit Room"], .networks: ["Priority Pass", "Admirals Club"]])
        let given = ModelTestItem([.name: ["The Summit Room"], .networks: ["priority pass", "United Club"], .gates: ["B1"]])
        let score = ModelTestScorer.score(expected: [wanted], answered: [given], text: "")
        XCTAssertEqual(tally(score, .networks), ModelTestTally(right: 1, missed: 1, invented: 1))
        XCTAssertEqual(tally(score, .gates), ModelTestTally(invented: 1))
        XCTAssertEqual(tally(score, .name), ModelTestTally(right: 1))
    }

    func testAnyWordingAFixtureListsIsRight() {
        let wanted = ModelTestItem([.kind: ["car"], .from: ["Portland International Airport", "PDX"]])
        XCTAssertTrue(ModelTestScorer.score(expected: [wanted], answered: [ModelTestItem([.kind: ["car"], .from: ["PDX"]])], text: "").allRight)
    }

    func testABlankAnswerIsNoAnswer() {
        let item = ModelTestItem([.kind: ["flight"], .to: [" "], .address: ["N/A"], .company: ["null"], .networks: ["None"]])
        XCTAssertEqual(item.values, [.kind: ["flight"]])
    }
}
#endif
