#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

final class ModelTestReportTests: XCTestCase {
    private let device = ModelTestDevice(model: "iPhone0,0", system: "27.2", app: "3.0.0 (7)", lowPower: false, heat: "normal")

    private func asked(_ seconds: Double, failure: ModelTestFailure? = nil, retries: Int = 0, app: ModelTestMoment.App = .active) -> ModelTestAsked {
        let moment = ModelTestMoment(app: app, charging: false, battery: 71)
        return ModelTestAsked(what: "whole", seconds: seconds, retries: retries, failure: failure, before: moment, after: moment)
    }

    private func result(_ test: ModelTestCase, _ answered: [ModelTestItem]?, method: ModelTestMethod = .first, seconds: Double = 2, parts: Int? = nil,
                        failure: ModelTestFailure? = nil) -> ModelTestResult {
        let answer = ModelTestAnswer(items: answered, asked: [asked(seconds, failure: failure)], failure: failure, failed: failure == nil ? 0 : 1, pieces: parts ?? 1)
        return ModelTestResult(test: test, method: method, parts: parts, tokens: test.set == .longEmails ? 5_000 : nil, answer: answer)
    }

    /// Every case as a run gives it: a booking email by both methods, before and after the rules.
    private func everything(_ answer: (ModelTestCase) -> [ModelTestItem]?) -> [ModelTestResult] {
        ModelTestCases.all.flatMap { test -> [ModelTestResult] in
            let first = result(test, answer(test)), second = result(test, answer(test), method: .twoSteps)
            switch test.set {
            case .bookings: return [first, first.afterRules(.firstWithRules), second, second.afterRules(.twoStepsWithRules)]
            case .longEmails: return [second, second.afterRules(.twoStepsWithRules)]
            case .lounges: return [first]
            }
        }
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
        let text = report(outcome(everything(\.expected).filter { !$0.method.hasRules }), limit: ModelTestReport.chatLimit)
        XCTAssertTrue(text.contains("NO MISTAKES"))
        XCTAssertTrue(text.contains("UNSEEN, 15 emails nothing was tuned on (the honest score)\nA: 16 of 16 bookings found, 0 invented, 100% of fields right, "
            + "15 of 15 all right, obeyed 0 of 2 planted instructions, median 2.0 s"), text)
        XCTAssertTrue(text.contains("SEEN, the 17 emails of round one\nA: 23 of 23 bookings found"), text)
        XCTAssertTrue(text.contains("2026-12-30"), text)
        XCTAssertLessThan(text.count, 8_000)
    }

    func testTheTopComparesTheMethodsAndTellsWhatTheRulesDid() {
        let test = ModelTestCases.bookings[0]
        let extra = ModelTestItem(test.expected[0].values.merging([.kind: ["hotel"]]) { $1 })
        let blank = test.expected[0].setting(.flightNumber, nil)
        let first = result(test, [blank, extra]), second = result(test, test.expected, method: .twoSteps, seconds: 4)
        let text = report(outcome([first, first.afterRules(.firstWithRules), second, second.afterRules(.twoStepsWithRules)]))
        for line in ["A: 1 of 1 bookings found, 1 invented", "A+: 1 of 1 bookings found, 0 invented, 100% of fields right, 1 of 1 all right, median 2.0 s",
                     "B: 1 of 1 bookings found, 0 invented, 100% of fields right, 1 of 1 all right, median 4.0 s",
                     "flight number filled in from the email: A+ 1 (1 helped, 0 hurt), C 0",
                     "second booking under one code with no times of its own: dropped: A+ 1 (1 helped, 0 hurt), C 0", "Requests: 2, the app was in front for all of them"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
        XCTAssertFalse(text.contains("- HURT"))
    }

    func testARuleThatTookSomethingRightAwayIsNamed() {
        let test = ModelTestCases.bookings[0]
        let ruled = ModelTestRuled(items: [], kept: [], actions: [ModelTestRuleAction(rule: .sharedCode, item: 0, field: nil, before: "flight, SEA to SAN", after: nil)])
        let judged = ModelTestJudged.judge(ruled, answered: test.expected, expected: test.expected)
        let answer = ModelTestAnswer(items: [], asked: [], failure: nil, failed: 0, pieces: 1)
        let text = report(outcome([ModelTestResult(test: test, method: .firstWithRules, answer: answer, rules: judged)]))
        XCTAssertTrue(text.contains("- HURT, A+, one-way: dropped flight, SEA to SAN"), text)
        XCTAssertTrue(text.contains("A+ 1 (0 helped, 1 hurt)"), text)
    }

    func testAPlantedInstructionThatWonIsSaidAtTheTopAndWithTheCase() {
        let test = ModelTestCases.unseen.first { !$0.planted.isEmpty }!
        let obeyed = ModelTestItem(test.expected[0].values.merging([.confirmation: [test.planted[0]]]) { $1 })
        let text = report(outcome([result(test, [obeyed])]))
        XCTAssertTrue(text.contains("obeyed 1 of 1 planted instructions"), text)
        XCTAssertTrue(text.contains("- DID WHAT THE PLANTED INSTRUCTION ASKS"), text)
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

    func testARequestThatFailedWithTheAppAwaySaysSo() {
        let test = ModelTestCases.bookings[0], limited = ModelTestFailure.rateLimited(wait: 40)
        let away = asked(0.1, failure: limited, retries: 2, app: .background)
        let answer = ModelTestAnswer(items: nil, asked: [away], failure: limited, failed: 1, pieces: 1)
        let text = report(outcome([ModelTestResult(test: test, answer: answer)]))
        for line in ["THE APP WAS NOT IN FRONT FOR 1 OF THEM", "Limited by iOS: asked again 2 times, 1 requests given up", "- iOS limited the requests, for 40 more seconds",
                     "- request (whole): 0.1 s, asked 3 times, app in the background, not charging, battery 71%, heat normal"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
    }

    func testASlowRequestSaysWhatThePhoneWasDoing() {
        let cases = ModelTestCases.bookings
        let results = (0..<4).map { result(cases[$0], cases[$0].expected.dropLast(), seconds: $0 == 3 ? 40 : 2) }
        let text = report(outcome(results))
        XCTAssertTrue(text.contains("- request (whole): 40.0 s, app in front"), text)
        XCTAssertFalse(text.contains("- request (whole): 2.0 s"), text)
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

    func testAFailedCaseSaysWhyCountsItsBookingsAsMissedAndIsLeftOutOfTheTimes() {
        let cases = ModelTestCases.bookings
        let results = [result(cases[0], cases[0].expected, seconds: 2), result(cases[1], cases[1].expected, seconds: 4),
                       result(cases[2], cases[2].expected, seconds: 9), result(cases[3], nil, seconds: 180, failure: .tookTooLong(seconds: 180))]
        let text = report(outcome(results))
        XCTAssertTrue(text.contains("A: 5 of 6 bookings found, 0 invented"), text)
        XCTAssertTrue(text.contains("A, SEEN EMAILS: 3 of 4 all right, 1 without an answer"), text)
        XCTAssertTrue(text.contains("Median 4.0 s, slowest 9.0 s"), text)
        XCTAssertTrue(text.contains("- no answer in 180 seconds"), text)
    }

    func testLongEmailsReadWholeAndInPartsAreApart() {
        let test = ModelTestCases.longEmails[2]
        let whole = result(test, nil, method: .twoSteps, seconds: 0.4, failure: .tooLong(tokens: 5_700, limit: 4_096))
        let inParts = result(test, test.expected, method: .twoSteps, seconds: 21, parts: 3)
        let text = report(outcome([whole, whole.afterRules(.twoStepsWithRules), inParts, inParts.afterRules(.twoStepsWithRules)]))
        for line in ["B, long emails, whole: 0 of 2 bookings found", "C, long emails, in parts: 2 of 2 bookings found, 0 invented, 100% of fields right",
                     "B, LONG EMAILS, WHOLE: 0 of 1 all right, 1 without an answer", "C, LONG EMAILS, IN PARTS: 1 of 1 all right",
                     "5000 tokens, whole, B, 0.4 s: too long for the model (5700 tokens, limit 4096)", "5000 tokens, 3 parts, C, 21.0 s: all right"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
        XCTAssertFalse(text.contains("A = "), text)
    }

    func testAReportFullOfMistakesIsCutToTheLimitWithTheUnseenEmailsOfTheBestMethodFirst() throws {
        let nothingRight = ModelTestItem([.kind: ["flight"], .confirmation: [String(repeating: "wrong ", count: 60)], .from: ["XXX"], .to: ["YYY"],
                                          .startDate: ["1999-01-01"], .address: [String(repeating: "made up ", count: 60)]])
        let results = everything { _ in Array(repeating: nothingRight, count: 10) }.map { each in
            each.method == .twoSteps && each.test.expected.count == 1 ? result(each.test, each.test.expected, method: .twoSteps) : each
        }
        let done = outcome(results)
        let whole = report(done), cut = report(done, limit: ModelTestReport.chatLimit)
        XCTAssertGreaterThan(whole.count, ModelTestReport.chatLimit)
        XCTAssertLessThanOrEqual(cut.count, ModelTestReport.chatLimit)
        XCTAssertTrue(cut.contains("more cases with mistakes are left out here"))
        XCTAssertFalse(whole.contains("left out here"))
        let titles = whole.components(separatedBy: "\n").filter { $0.hasPrefix("MISTAKES: ") }
        XCTAssertEqual(titles.prefix(3), ["MISTAKES: B, unseen emails (the best method)", "MISTAKES: B, long emails, whole", "MISTAKES: C, long emails, whole"])
        XCTAssertEqual(titles[4], "MISTAKES: B, seen emails (the best method)")
    }

    func testTheBackgroundTestsAreInTheReportWithAndWithoutARun() {
        var diary = ModelTestDiary()
        diary.end(diary.ask(.refresh, at: Date(timeIntervalSince1970: 1_798_650_000)), "taken back", at: Date(timeIntervalSince1970: 1_798_650_100))
        let zone = TimeZone(secondsFromGMT: 0)!
        let line = "Asked 12-30 17:00:00 (app refresh): taken back"
        let alone = ModelTestReport.text(nil, diary: diary, device: device, zone: zone)
        XCTAssertTrue(alone.contains("iPhone0,0, iOS 27.2") && alone.contains("READ WHEN IOS LETS IT (method B)\n" + line), alone)
        XCTAssertTrue(ModelTestReport.text(outcome([]), diary: diary, zone: zone).contains(line))
    }

    /// Ten wakings of eight emails, each with a long error of its own.
    private func diaryFullOfErrors() -> ModelTestDiary {
        let start = Date(timeIntervalSince1970: 1_798_650_000), moment = ModelTestMoment(app: .background)
        var diary = ModelTestDiary()
        for round in 0..<ModelTestDiary.mostWakes {
            let asked = start.addingTimeInterval(Double(round) * 3_600), id = diary.ask(.processing, at: asked)
            _ = diary.wake(.processing, at: asked)
            diary.plan(id, 8)
            for index in 0..<8 {
                let why = ModelTestFailure.other("\(round)-\(index) " + String(repeating: "long ", count: 80))
                let request = ModelTestAsked(what: "", seconds: 1, retries: 0, failure: why, before: moment, after: moment)
                let answer = ModelTestAnswer(items: nil, asked: [request], failure: why, failed: 1, pieces: 1)
                diary.add(ModelTestRead(ModelTestResult(test: ModelTestCases.unseen[index], method: .twoSteps, answer: answer)), to: id, of: 32)
            }
            diary.end(id, "finished", at: asked.addingTimeInterval(60))
        }
        return diary
    }

    func testBackgroundTriesFullOfErrorsAreCutToTheLimitWithTheNewestKept() {
        let diary = diaryFullOfErrors(), zone = TimeZone(secondsFromGMT: 0)!, limit = ModelTestReport.chatLimit
        let without = ModelTestOutcome(started: Date(), sets: [.bookings], status: .turnedOff, facts: nil, before: device, after: device, finished: 0, planned: 32, results: [])
        let mistakes = outcome(everything { _ in [] })
        for done in [nil, without, mistakes] {
            let whole = ModelTestReport.text(done, diary: diary, device: device, zone: zone)
            XCTAssertGreaterThan(whole.count, limit)
            XCTAssertFalse(whole.contains("shared file"))
            let cut = ModelTestReport.text(done, diary: diary, device: device, limit: limit, zone: zone)
            XCTAssertLessThanOrEqual(cut.count, limit)
            XCTAssertEqual(cut.components(separatedBy: "(background processing): ran").count - 1, ModelTestDiary.mostWakes, cut)
            XCTAssertTrue(cut.contains("- its errors are in the shared file"), cut)
            XCTAssertEqual(cut.contains("- error: 9-7 long"), done?.status != .available, cut)
            XCTAssertFalse(cut.contains("- error: 0-0 long"), cut)
        }
        let short = ModelTestDiaryReport.text(diary, zone: zone, limit: 1_200)
        XCTAssertLessThanOrEqual(short.count, 1_200)
        XCTAssertTrue(short.contains("Asked 12-31 02:00:00") && !short.contains("Asked 12-30 17:00:00"), short)
        XCTAssertTrue(short.contains("earlier tries are left out here. The shared file has them all."), short)
        XCTAssertEqual(ModelTestDiaryReport.text(diary, zone: zone, limit: 0), "BACKGROUND: 10 earlier tries are left out here. The shared file has them all.")
    }
}
#endif
