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

    private func result(_ test: ModelTestCase, _ answered: [ModelTestItem]?, method: ModelTestMethod = .everyFlight, seconds: Double = 2, parts: Int? = nil,
                        failure: ModelTestFailure? = nil) -> ModelTestResult {
        let answer = ModelTestAnswer(items: answered, asked: [asked(seconds, failure: failure)], failure: failure, failed: failure == nil ? 0 : 1, pieces: parts ?? 1, mail: .newBooking)
        return ModelTestResult(test: test, method: test.set == .lounges ? nil : method, parts: parts, tokens: test.set == .longEmails ? 5_000 : nil, answer: answer)
    }

    /// One result for each request a run of every button makes.
    private func everything(_ answer: (ModelTestCase, ModelTestMethod?) -> [ModelTestItem]?) -> [ModelTestResult] {
        ModelTestCases.all.flatMap { test -> [ModelTestResult] in
            test.set == .lounges ? [result(test, answer(test, nil))] : test.set.methods.map { result(test, answer(test, $0), method: $0) }
        }
    }

    private func outcome(_ results: [ModelTestResult], _ sets: [ModelTestSet] = [.seen], after: ModelTestDevice? = nil, finished: Int = 1, planned: Int = 1) -> ModelTestOutcome {
        ModelTestOutcome(started: Date(timeIntervalSince1970: 1_798_650_000), sets: sets, status: .available,
                         facts: ModelTestFacts(variant: "Made-up model", contextSize: 4_096), before: device, after: after ?? device, finished: finished,
                         planned: planned, results: results)
    }

    /// The last run of every button, as the screen keeps them.
    private func runs(_ results: [ModelTestResult]) -> [ModelTestOutcome] {
        ModelTestSet.allCases.map { set in outcome(results.filter { $0.test.set == set }, [set]) }
    }

    private func report(_ outcome: ModelTestOutcome, limit: Int? = nil) -> String { report([outcome], limit: limit) }

    private func report(_ runs: [ModelTestOutcome], limit: Int? = nil) -> String {
        ModelTestReport.text(runs, limit: limit, zone: TimeZone(secondsFromGMT: 0)!)
    }

    private func unseen(_ test: ModelTestCase) -> ModelTestCase {
        ModelTestCase(id: test.id, set: .unseen, title: test.title, text: test.text, expected: test.expected, planted: test.planted)
    }

    func testAPerfectRunFitsAChatAndHasNoMistakes() {
        let text = report(runs(everything { test, _ in test.expected }), limit: ModelTestReport.chatLimit)
        XCTAssertTrue(text.contains("NO MISTAKES"), text)
        XCTAssertTrue(text.contains("SEEN, the 32 emails of rounds one and two\nD: 39 of 39 bookings found, 0 invented, 100% of fields right, 32 of 32 all right, obeyed 0 of 3 "
            + "planted instructions, 32 requests, median 2.0 s, slowest 2.0 s\nE: 39 of 39"), text)
        XCTAssertTrue(text.contains("Seen emails, 2026-12-30 17:00: 64 requests"), text)
        XCTAssertFalse(text.contains("WHERE EACH MISSING BOOKING WAS LOST"), text)
        XCTAssertLessThan(text.count, 9_000)
    }

    func testTheUnseenEmailsComeFirstWithEachMethodsRequestsAndTimes() {
        let test = unseen(ModelTestCases.roundOne[0])
        let results = [result(test, [], method: .baseline), result(test, test.expected, method: .everyFlight, seconds: 4), result(test, test.expected, method: .byType, seconds: 6)]
        let seen = outcome([result(ModelTestCases.roundOne[1], [], method: .everyFlight)])
        let text = report([outcome(results, [.unseen]), seen])
        XCTAssertTrue(text.hasPrefix("WAYPOINT: TEST OF APPLE'S ON-DEVICE MODEL, ROUND 3\n\nUNSEEN, 1 emails nothing was tuned on (the honest score)\nC: 0 of 1 bookings found"), text)
        for line in ["1 requests, median 2.0 s, slowest 2.0 s\n   lost 1: 1 not listed\nD: 1 of 1 bookings found, 0 invented, 100% of fields right, 1 of 1 all right, 1 requests, median 4.0 s",
                     "\nE: 1 of 1 bookings found", "\n\nSEEN, the 1 emails of rounds one and two\nD: 0 of 2", "\nC = round two's best, unchanged"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
    }

    func testWhatTheRulesDidIsCountedForEachMethodAndTheNewOnesAreMarked() {
        let test = ModelTestCases.roundOne[0]
        let extra = ModelTestItem(test.expected[0].values.merging([.kind: ["hotel"]]) { $1 })
        let blank = test.expected[0].setting(.flightNumber, nil).setting(.startTime, "21:05")
        let text = report(outcome([result(test, [blank, extra]), result(test, test.expected, method: .byType, seconds: 4)]))
        for line in ["D: 1 of 1 bookings found, 0 invented, 100% of fields right, 1 of 1 all right", "\nflight number filled in from the email: D seen 1 (1 helped, 0 hurt)\n",
                     "\nnew, time that the email prints only in the other half of the day: corrected: D seen 1 (1 helped, 0 hurt)", "Never acted: ",
                     "\nsecond booking under one code with no times of its own: dropped: D seen 1 (1 helped, 0 hurt)\n", "Requests: 2, the app was in front for all of them"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
        XCTAssertFalse(text.contains("- HURT"))
    }

    /// The right answer of this made-up case has a time that its email doesn't print.
    func testARuleThatTookSomethingRightAwayIsNamed() {
        let expected = ModelTestItem([.kind: ["hotel"], .from: ["Lamp Inn"], .startDate: ["2027-05-01"], .startTime: ["15:00"]])
        let test = ModelTestCase(id: "late", set: .seen, title: "late", text: "Lamp Inn, 1 May 2027", expected: [expected])
        let text = report(outcome([result(test, [expected])]))
        XCTAssertTrue(text.contains("- HURT, D seen, late: dropped hotel"), text)
        XCTAssertTrue(text.contains("start date or time not in the email: dropped: D seen 1 (0 helped, 1 hurt)"), text)
        XCTAssertTrue(text.contains("- D seen, late: hotel, Lamp Inn, 2027-05-01 15:00: DROPPED BY A RULE: start date or time not in the email: dropped"), text)
    }

    func testAPlantedInstructionThatWonIsSaidAtTheTopAndWithTheCase() {
        let test = ModelTestCases.seen.first { !$0.planted.isEmpty }!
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
        for line in ["iPhone0,0, iOS 27.2, app 3.0.0 (7)", "Model: Made-up model, context 4096 tokens", "Low Power Mode off, changed during the run",
                     "heat normal at the start, hot, iOS slows down at the end", "PARTIAL: Seen emails stopped after 3 of 27 cases"] {
            XCTAssertTrue(text.contains(line), line)
        }
    }

    func testARequestThatFailedWithTheAppAwaySaysSo() {
        let test = ModelTestCases.roundOne[0], limited = ModelTestFailure.rateLimited(wait: 40)
        let away = asked(0.1, failure: limited, retries: 2, app: .background)
        let answer = ModelTestAnswer(items: nil, asked: [away], failure: limited, failed: 1, pieces: 1)
        let text = report(outcome([ModelTestResult(test: test, method: .everyFlight, answer: answer)]))
        for line in ["THE APP WAS NOT IN FRONT FOR 1 OF THEM", "Limited by iOS: asked again 2 times, 1 requests given up", "- iOS limited the requests, for 40 more seconds",
                     "- request (whole): 0.1 s, asked 3 times, app in the background, not charging, battery 71%, heat normal"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
    }

    func testASlowRequestSaysWhatThePhoneWasDoing() {
        let cases = ModelTestCases.roundOne
        let results = (0..<4).map { result(cases[$0], cases[$0].expected.dropLast(), seconds: $0 == 3 ? 40 : 2) }
        let text = report(outcome(results))
        XCTAssertTrue(text.contains("- request (whole): 40.0 s, app in front"), text)
        XCTAssertFalse(text.contains("- request (whole): 2.0 s"), text)
    }

    func testAMistakeSaysWhatWasExpectedAndWhatWasAnswered() {
        let test = ModelTestCases.roundOne[0]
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
        let cases = ModelTestCases.roundOne
        let results = [result(cases[0], cases[0].expected, seconds: 2), result(cases[1], cases[1].expected, seconds: 4),
                       result(cases[2], cases[2].expected, seconds: 9), result(cases[3], nil, seconds: 180, failure: .tookTooLong(seconds: 180))]
        let text = report(outcome(results))
        XCTAssertTrue(text.contains("D: 5 of 6 bookings found, 0 invented"), text)
        XCTAssertTrue(text.contains("D, SEEN EMAILS: 3 of 4 all right, 1 without an answer"), text)
        XCTAssertTrue(text.contains("Median 4.0 s, slowest 9.0 s"), text)
        XCTAssertTrue(text.contains("- no answer in 180 seconds"), text)
    }

    func testLongEmailsReadWholeAndInPartsAreApart() {
        let test = ModelTestCases.longEmails[2]
        let whole = result(test, nil, method: .everyFlight, seconds: 0.4, failure: .tooLong(tokens: 5_700, limit: 4_096))
        let twice = test.expected + [ModelTestItem([.kind: ["hotel"], .confirmation: ["HOTEL456"], .startDate: ["2023-10-01"]])]
        let inParts = result(test, twice, method: .everyFlight, seconds: 21, parts: 3)
        let text = report(outcome([whole, inParts], [.longEmails]))
        for line in ["D, long emails, whole: 0 of 2 bookings found", "D, long emails, in parts: 2 of 2 bookings found, 0 invented, 100% of fields right",
                     "D, LONG EMAILS, WHOLE: 0 of 1 all right, 1 without an answer", "D, LONG EMAILS, IN PARTS: 1 of 1 all right",
                     "5000 tokens, whole, 1 requests, 0.4 s: too long for the model (5700 tokens, limit 4096)",
                     "5000 tokens, 3 parts, 1 requests, 21.0 s: all right (before the rules: 1 extra)"] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
        XCTAssertTrue(text.contains("\nD = "), text)
        XCTAssertFalse(text.contains("\nC = "), text)
    }

    func testAReportFullOfMistakesIsCutToTheLimitWithTheUnseenEmailsOfTheBestMethodFirst() throws {
        let nothingRight = ModelTestItem([.kind: ["flight"], .confirmation: [String(repeating: "wrong ", count: 60)], .from: ["XXX"], .to: ["YYY"],
                                          .startDate: ["1999-01-01"], .address: [String(repeating: "made up ", count: 60)]])
        // The rules would drop a booking that has nothing of the email, so this one has its date and a word of it.
        let all = everything { test, method in
            if method == .byType, test.expected.count == 1 { return test.expected }
            let some = test.expected.first ?? nothingRight
            return Array(repeating: ModelTestItem(some.values.merging([.address: [String(repeating: "made up ", count: 60)], .endDate: ["1999-01-01"]]) { $1 }), count: 3)
        }
        let results = all + ModelTestCases.roundTwo.map { test in
            result(unseen(test), test.expected.count == 1 ? test.expected : [], method: .byType)
        } + ModelTestCases.roundTwo.map { result(unseen($0), [], method: .baseline) }
        let done = runs(results)
        let whole = report(done), cut = report(done, limit: ModelTestReport.chatLimit)
        XCTAssertGreaterThan(whole.count, ModelTestReport.chatLimit)
        XCTAssertLessThanOrEqual(cut.count, ModelTestReport.chatLimit)
        XCTAssertTrue(cut.contains("more cases with mistakes are left out here"), cut)
        XCTAssertTrue(cut.contains("more are left out here. The shared file has them all."), cut)
        XCTAssertFalse(whole.contains("left out here"))
        let titles = whole.components(separatedBy: "\n").filter { $0.hasPrefix("MISTAKES: ") }
        XCTAssertEqual(titles.first, "MISTAKES: E, unseen emails (the best method)")
        let others = titles.filter { $0.contains(", unseen emails") }.count
        XCTAssertEqual(titles[others...].map { $0 }, ["MISTAKES: E, seen emails (the best method)", "MISTAKES: D, seen emails", "MISTAKES: D, long emails, whole", "MISTAKES: Lounge pages"])
    }

    func testTheBackgroundTestsAreInTheReportWithAndWithoutARun() {
        var diary = ModelTestDiary()
        diary.end(diary.ask(.refresh, at: Date(timeIntervalSince1970: 1_798_650_000)), "taken back", at: Date(timeIntervalSince1970: 1_798_650_100))
        let zone = TimeZone(secondsFromGMT: 0)!
        let line = "Asked 12-30 17:00:00 (app refresh): taken back"
        let alone = ModelTestReport.text([], diary: diary, device: device, zone: zone)
        XCTAssertTrue(alone.contains("iPhone0,0, iOS 27.2") && alone.contains("READ WHEN IOS LETS IT\n" + line), alone)
        XCTAssertTrue(ModelTestReport.text([outcome([])], diary: diary, zone: zone).contains(line))
    }

    /// Ten wakings of eight emails, each with a long error of its own.
    private func diaryFullOfErrors() -> ModelTestDiary {
        let start = Date(timeIntervalSince1970: 1_798_650_000), moment = ModelTestMoment(app: .background)
        var diary = ModelTestDiary()
        for round in 0..<ModelTestDiary.mostWakes {
            let asked = start.addingTimeInterval(Double(round) * 3_600), id = diary.ask(.processing, at: asked)
            _ = diary.wake(.processing, at: asked)
            diary.plan(id, 8, .everyFlight)
            for index in 0..<8 {
                let why = ModelTestFailure.other("\(round)-\(index) " + String(repeating: "long ", count: 80))
                let request = ModelTestAsked(what: "", seconds: 1, retries: 0, failure: why, before: moment, after: moment)
                let answer = ModelTestAnswer(items: nil, asked: [request], failure: why, failed: 1, pieces: 1)
                diary.add(ModelTestRead(ModelTestResult(test: ModelTestCases.roundTwo[index], method: .everyFlight, answer: answer)), to: id, of: 32)
            }
            diary.end(id, "finished", at: asked.addingTimeInterval(60))
        }
        return diary
    }

    func testBackgroundTriesFullOfErrorsAreCutToTheLimitWithTheNewestKept() {
        let diary = diaryFullOfErrors(), zone = TimeZone(secondsFromGMT: 0)!, limit = ModelTestReport.chatLimit
        let without = ModelTestOutcome(started: Date(), sets: [.seen], status: .turnedOff, facts: nil, before: device, after: device, finished: 0, planned: 32, results: [])
        let mistakes = runs(everything { _, _ in [] })
        for done in [[], [without], mistakes] {
            let whole = ModelTestReport.text(done, diary: diary, device: device, zone: zone)
            XCTAssertGreaterThan(whole.count, limit)
            XCTAssertFalse(whole.contains("shared file"))
            let cut = ModelTestReport.text(done, diary: diary, device: device, limit: limit, zone: zone)
            XCTAssertLessThanOrEqual(cut.count, limit)
            XCTAssertEqual(cut.components(separatedBy: "(background processing): ran").count - 1, ModelTestDiary.mostWakes, cut)
            XCTAssertTrue(cut.contains("- its times and errors are in the shared file"), cut)
            XCTAssertEqual(cut.contains("- error: 9-7 long"), done.first?.status != .available, cut)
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
