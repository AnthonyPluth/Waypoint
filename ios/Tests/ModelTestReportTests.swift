#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

final class ModelTestReportTests: XCTestCase {
    private let device = ModelTestDevice(model: "iPhone0,0", system: "27.2", app: "3.0.0 (7)", lowPower: false, heat: "normal")

    private func result(_ test: ModelTestCase, _ answered: [ModelTestItem]?, seconds: Double = 2, parts: Int? = nil, failure: ModelTestFailure? = nil) -> ModelTestResult {
        ModelTestResult(test: test, parts: parts, tokens: test.set == .longEmails ? 5_000 : nil, seconds: seconds, answered: answered, failure: failure,
                        failedParts: 0, score: answered.map { ModelTestScorer.score(expected: test.expected, answered: $0, text: test.request.text) })
    }

    private func outcome(_ results: [ModelTestResult], after: ModelTestDevice? = nil, finished: Int = 1, planned: Int = 1) -> ModelTestOutcome {
        ModelTestOutcome(started: Date(timeIntervalSince1970: 1_798_650_000), sets: ModelTestSet.allCases, status: .available,
                         facts: ModelTestFacts(variant: "Made-up model", contextSize: 4_096), before: device, after: after ?? device, finished: finished,
                         planned: planned, results: results)
    }

    private func report(_ outcome: ModelTestOutcome, limit: Int? = nil) -> String {
        ModelTestReport.text(outcome, limit: limit, zone: TimeZone(secondsFromGMT: 0)!)
    }

    func testAPerfectRunFitsAChatAndHasNoMistakes() {
        let text = report(outcome(ModelTestCases.all.map { result($0, $0.expected) }))
        XCTAssertTrue(text.contains("NO MISTAKES"))
        XCTAssertTrue(text.contains("BOOKING EMAILS: 17 of 17 all right"), text)
        XCTAssertTrue(text.contains("2026-12-30"), text)
        XCTAssertLessThan(text.count, 6_000)
    }

    func testTheHeadingSaysWhatRanOnWhat() {
        var warm = device
        warm.heat = "hot, iOS slows down"
        warm.lowPower = true
        let text = report(outcome([], after: warm, finished: 3, planned: 27))
        for line in ["iPhone0,0, iOS 27.2, app 3.0.0 (7)", "Model: Made-up model, context 4096 tokens", "Low Power Mode: off, changed during the run",
                     "Heat: normal at the start, hot, iOS slows down at the end", "PARTIAL: stopped after 3 of 27 cases"] {
            XCTAssertTrue(text.contains(line), line)
        }
    }

    func testAMistakeSaysWhatWasExpectedAndWhatWasAnswered() {
        let test = ModelTestCases.bookings[0]
        let wrong = ModelTestItem(test.expected[0].values.merging([.confirmation: ["WEB-44120987"], .endTime: [""], .address: ["1 Made Up Road"]]) { $1 })
        let text = report(outcome([result(test, [wrong], seconds: 3.14)]))
        for line in ["One flight, with look-alike numbers (one-way, 3.1 s)", "- confirmation code: expected K7PQ2M, answered WEB-44120987 (written in the email)",
                     "- end time: missed 11:52", "- address: invented 1 Made Up Road",
                     "confirmation code, wrong or invented: 0 not written in the email (an app could catch them), 1 written in it (silent)"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
        XCTAssertFalse(text.contains("- start time"))
    }

    func testAFailedCaseSaysWhyAndIsLeftOutOfTheTimes() {
        let cases = ModelTestCases.bookings
        let results = [result(cases[0], cases[0].expected, seconds: 2), result(cases[1], cases[1].expected, seconds: 4),
                       result(cases[2], cases[2].expected, seconds: 9), result(cases[3], nil, seconds: 180, failure: .tookTooLong(seconds: 180))]
        let text = report(outcome(results))
        XCTAssertTrue(text.contains("BOOKING EMAILS: 3 of 4 all right, 1 without an answer"), text)
        XCTAssertTrue(text.contains("Median 4.0 s, slowest 9.0 s"), text)
        XCTAssertTrue(text.contains("- no answer in 180 seconds"), text)
    }

    func testLongEmailsReadWholeAndInPartsAreApart() {
        let test = ModelTestCases.longEmails[2]
        let text = report(outcome([result(test, nil, seconds: 0.4, failure: .tooLong(tokens: 5_700, limit: 4_096)), result(test, test.expected, seconds: 21, parts: 3)]))
        XCTAssertTrue(text.contains("LONG EMAILS, WHOLE: 0 of 1 all right, 1 without an answer"), text)
        XCTAssertTrue(text.contains("LONG EMAILS, IN PARTS: 1 of 1 all right"), text)
        XCTAssertTrue(text.contains("5000 tokens, whole, 0.4 s: too long for the model (5700 tokens, limit 4096)"), text)
        XCTAssertTrue(text.contains("5000 tokens, 3 parts, 21.0 s: all right"), text)
    }

    func testAReportFullOfMistakesIsCutToTheLimitAndSaysSo() {
        let nothingRight = ModelTestItem([.kind: ["flight"], .confirmation: [String(repeating: "wrong ", count: 60)], .from: ["XXX"], .to: ["YYY"],
                                          .startDate: ["1999-01-01"], .address: [String(repeating: "made up ", count: 60)]])
        let done = outcome(ModelTestCases.all.map { result($0, Array(repeating: nothingRight, count: 10)) })
        let whole = report(done), cut = report(done, limit: ModelTestReport.chatLimit)
        XCTAssertGreaterThan(whole.count, ModelTestReport.chatLimit)
        XCTAssertLessThanOrEqual(cut.count, ModelTestReport.chatLimit + 100)
        XCTAssertTrue(cut.contains("more cases with mistakes are left out here"))
        XCTAssertFalse(whole.contains("left out here"))
    }
}
#endif
