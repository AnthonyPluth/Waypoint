#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

private actor Steps {
    private(set) var all: [ModelTestProgress] = []
    func add(_ step: ModelTestProgress) { all.append(step) }
}

final class ModelTestRunTests: XCTestCase {
    private let stay = ModelTestItem([.kind: ["hotel"], .from: ["Lamp Inn"], .confirmation: ["AB12"], .startDate: ["2027-05-01"]])
    private var model: FakeModel!

    override func setUp() {
        super.setUp()
        model = FakeModel()
        let stay = stay
        model.answer = { _ in [stay] }
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: "Lamp Inn")]) }
    }

    private func test(_ id: String, _ set: ModelTestSet = .bookings, text: String = "Lamp Inn AB12, 1 May 2027") -> ModelTestCase {
        ModelTestCase(id: id, set: set, title: id, request: ModelTestRequest(kind: .bookings, text: text), expected: [stay])
    }

    private func runner(_ cases: [ModelTestCase], limit: Duration = .seconds(30)) -> ModelTestRunner {
        ModelTestRunner(reader: model, asker: ModelTestAsker(limit: limit, pauses: []), cases: cases) {
            ModelTestDevice(model: "iPhone0,0", system: "27.0", app: "1.0.0 (1)", lowPower: false, heat: "normal")
        }
    }

    func testABookingEmailIsReadByBothMethodsAndTheRulesAskNothing() async {
        let steps = Steps()
        let done = await runner([test("a"), test("b"), test("c", .lounges)]).run([.bookings]) { await steps.add($0) }
        XCTAssertEqual(done.results.map(\.id), ["a-A", "a-A+", "a-B", "a-C", "b-A", "b-A+", "b-B", "b-C"])
        XCTAssertTrue(done.results.allSatisfy(\.allRight))
        XCTAssertFalse(done.stoppedEarly)
        let details = await steps.all.map { "\($0.text): \($0.detail)" }
        XCTAssertEqual(details, ["1 of 2: a, method A", "1 of 2: a, method B", "2 of 2: b, method A", "2 of 2: b, method B"])
        XCTAssertEqual(model.asked.prefix(3).map(\.kind), [.bookings, .whichBookings(isPart: false), .details(.hotel, line: "Lamp Inn")])
        XCTAssertEqual(done.asked.count, model.asked.count)
        XCTAssertEqual(done.asked.map(\.what).prefix(3), ["whole", "which bookings", "hotel stay 1"])
    }

    func testTheRulesWorkOnTheAnswersOfTheMethodBeforeThem() async {
        let stay = stay
        let madeUp = ModelTestItem([.kind: ["parking"], .confirmation: ["AB12"], .startDate: ["2030-01-01"]])
        model.answer = { request in request.kind == .bookings ? [stay, madeUp] : [stay] }
        let done = await runner([test("a")]).run([.bookings]) { _ in }
        XCTAssertEqual(done.results.map { $0.answered?.count }, [2, 1, 1, 1])
        XCTAssertEqual(done.results.map(\.allRight), [false, true, true, true])
        XCTAssertEqual(done.results[1].rules.map(\.effect), [.helped])
        XCTAssertTrue(done.results[3].rules.isEmpty)
    }

    func testAFailedCaseIsRecordedAndTheRunGoesOn() async {
        struct Odd: Error {}
        let stay = stay
        let answer: @Sendable (ModelTestRequest) async throws -> [ModelTestItem] = { request in
            switch request.text {
            case "1": throw ModelTestFailure.guardrail
            case "2": throw Odd()
            default: return [stay]
            }
        }
        model.answer = answer
        let done = await runner([test("a", .lounges, text: "1"), test("b", .lounges, text: "2"), test("c", .lounges)]).run([.lounges]) { _ in }
        XCTAssertEqual(done.results[0].failure, .guardrail)
        XCTAssertNil(done.results[0].score)
        XCTAssertTrue(done.results[1].verdict.hasPrefix("error: Odd"), done.results[1].verdict)
        XCTAssertTrue(done.results[2].allRight)
        XCTAssertEqual(done.finished, 3)
    }

    func testACaseThatNeverEndsIsGivenUpAndTheRunGoesOn() async {
        let stay = stay
        model.answer = { request in
            if request.text == "stuck" { return await withUnsafeContinuation { (_: UnsafeContinuation<[ModelTestItem], Never>) in } }
            return [stay]
        }
        let done = await runner([test("a", .lounges, text: "stuck"), test("b", .lounges)], limit: .seconds(1)).run([.lounges]) { _ in }
        XCTAssertEqual(done.results.map(\.failure), [.tookTooLong(seconds: 1), nil])
        XCTAssertGreaterThanOrEqual(done.results[0].seconds, 0.9)
        XCTAssertTrue(done.results[1].allRight)
    }

    func testStoppingKeepsWhatWasReadAndSaysItIsPartial() async {
        let stay = stay
        let reached = expectation(description: "the second case is being read")
        model.answer = { request in
            if request.text == "stuck" {
                reached.fulfill()
                return await withUnsafeContinuation { (_: UnsafeContinuation<[ModelTestItem], Never>) in }
            }
            return [stay]
        }
        let runner = runner([test("a"), test("b", text: "stuck"), test("c")])
        let run = Task { await runner.run([.bookings]) { _ in } }
        await fulfillment(of: [reached], timeout: 10)
        run.cancel()
        let done = await run.value
        XCTAssertEqual(done.results.map(\.id), ["a-A", "a-A+", "a-B", "a-C"])
        XCTAssertTrue(done.stoppedEarly)
        XCTAssertEqual([done.finished, done.planned], [1, 3])
        XCTAssertTrue(ModelTestReport.text(done).contains("PARTIAL: stopped after 1 of 3 cases"))
    }

    func testAnUnavailableModelIsAskedNothing() async {
        model.state = .turnedOff
        let done = await runner([test("a")]).run([.bookings]) { _ in }
        XCTAssertEqual(done.status, .turnedOff)
        XCTAssertTrue(done.results.isEmpty)
        XCTAssertTrue(model.asked.isEmpty)
        XCTAssertTrue(ModelTestReport.text(done).contains("Nothing was read: Apple Intelligence is turned off"))
    }

    // MARK: Long emails

    private let filler = String(repeating: "A line of small print that says nothing.\n", count: 700)

    /// The made-up model finds the stay only in a text that holds it.
    private func findTheStayWhereItIs() {
        model.found = { request in
            ModelTestFound(mail: .newBooking, bookings: request.text.contains("AB12") ? [.init(kind: .hotel, line: "Lamp Inn AB12")] : [])
        }
    }

    func testAnEmailThatDoesNotFitIsReadInPartsByTheTwoStepsOnly() async {
        findTheStayWhereItIs()
        let steps = Steps()
        let done = await runner([test("long", .longEmails, text: filler + "Lamp Inn AB12, 1 May 2027")]).run([.longEmails]) { await steps.add($0) }
        XCTAssertEqual(done.results.map(\.id), ["long-B-parts", "long-C-parts"])
        XCTAssertTrue(done.results.allSatisfy(\.allRight))
        let parts = done.results[0].parts ?? 0
        XCTAssertGreaterThan(parts, 2)
        // One first step for each part, and one more request for the one booking.
        XCTAssertEqual(model.asked.count, parts + 1)
        XCTAssertTrue(model.asked.dropLast().allSatisfy { $0.kind == .whichBookings(isPart: true) })
        let last = await steps.all.last?.detail
        XCTAssertEqual(last, "long, part \(parts) of \(parts)")
    }

    func testAnEmailThatFitsIsReadWhole() async {
        findTheStayWhereItIs()
        let done = await runner([test("short", .longEmails, text: "Lamp Inn AB12, 1 May 2027")]).run([.longEmails]) { _ in }
        XCTAssertEqual(done.results.map(\.id), ["short-B", "short-C"])
        XCTAssertEqual(done.results.map(\.tokens).first, 6)
        XCTAssertEqual(model.asked.map(\.kind), [.whichBookings(isPart: false), .details(.hotel, line: "Lamp Inn AB12")])
    }

    func testAnEmailThatFailedWholeIsReadInPartsEvenWithoutATokenCount() async {
        model.charactersPerToken = nil
        model.found = { request in
            if request.text.count > 5_000 { throw ModelTestFailure.modelTimedOut }
            return ModelTestFound(mail: .other, bookings: [])
        }
        let done = await runner([test("long", .longEmails, text: String(repeating: "word ", count: 2_000))]).run([.longEmails]) { _ in }
        XCTAssertEqual(done.results.map(\.id), ["long-B", "long-C", "long-B-parts", "long-C-parts"])
        XCTAssertEqual(done.results[1].failure, .modelTimedOut)
        XCTAssertNil(done.results[2].failure)
    }

    func testStoppingDuringThePartsKeepsWhatTheWholeEmailGave() async {
        let stay = stay, reached = expectation(description: "the second part is being read"), parts = FakeCount()
        model.charactersPerToken = nil
        model.found = { request in
            if request.kind == .whichBookings(isPart: true), parts.next() == 2 {
                reached.fulfill()
                return await withUnsafeContinuation { (_: UnsafeContinuation<ModelTestFound, Never>) in }
            }
            return ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: "Lamp Inn AB12"), .init(kind: .car, line: "Lamp Inn AB12")])
        }
        model.answer = { request in
            guard case .details(.hotel, _) = request.kind else { throw ModelTestFailure.tooLong(tokens: nil, limit: nil) }
            return [stay]
        }
        let runner = runner([test("long", .longEmails, text: "Lamp Inn AB12, 1 May 2027\n" + filler), test("next", .longEmails)])
        let run = Task { await runner.run([.longEmails]) { _ in } }
        await fulfillment(of: [reached], timeout: 10)
        run.cancel()
        let done = await run.value
        XCTAssertEqual(done.results.map(\.id), ["long-B", "long-C"])
        XCTAssertEqual(done.results[0].answered, [stay])
        XCTAssertEqual([done.finished, done.planned], [0, 2])
        XCTAssertTrue(ModelTestReport.text(done).contains("PARTIAL: stopped after 0 of 2 cases"))
    }

    func testTheSizeCheckUsesTheLargestRequest() async {
        // 700 tokens for instructions and shape, 4 characters a token: the first step has the longest answer, the second the longest instructions.
        let frame = ModelTestTwoSteps.requests("", isPart: true).map { 700 + $0.answerLimit }.max() ?? 0
        XCTAssertEqual(ModelTestTwoSteps.requests("", isPart: true).count, 1 + ModelTestKind.allCases.count)
        XCTAssertEqual(frame, 700 + ModelTestRequest(kind: .whichBookings(isPart: true), text: "").answerLimit)
        XCTAssertTrue(ModelTestParts.fits(tokens: 2_946, frame: frame, contextSize: 4_096))
        XCTAssertFalse(ModelTestParts.fits(tokens: 2_947, frame: frame, contextSize: 4_096))
        XCTAssertTrue(ModelTestParts.fits(tokens: nil, frame: frame, contextSize: 4_096))
    }

    func testAPartThatFailsIsCountedAndTheOthersAreKept() async {
        findTheStayWhereItIs()
        let found = model.found
        model.found = { request in
            guard request.text.contains("AB12") else { throw ModelTestFailure.rateLimited(wait: nil) }
            return try await found(request)
        }
        let done = await runner([test("long", .longEmails, text: "Lamp Inn AB12, 1 May 2027\n" + filler)]).run([.longEmails]) { _ in }
        let inParts = done.results[0]
        XCTAssertEqual(inParts.answer.failed, (inParts.parts ?? 0) - 1)
        XCTAssertEqual(inParts.failure, .rateLimited(wait: nil))
        XCTAssertEqual(inParts.score?.allRight, true)
        XCTAssertFalse(inParts.allRight)
        XCTAssertTrue(inParts.verdict.contains("parts failed: iOS limited the requests"), inParts.verdict)
    }

    /// Round one's model answered the parts that hold only fare rules with bookings of its own.
    func testABookingMadeUpFromAPartOfFareRulesIsNeverReadOrIsDroppedByTheRules() async throws {
        let long = try XCTUnwrap(ModelTestCases.longEmails.last), right = long.expected
        let madeUpLine = "Flight AB 123, JFK to LAX, October 5, 2023", ruleLine = "Rule 327. A child under 6 travels only with an adult."
        model.contextSize = 8_192
        model.found = { request in
            let real = right.compactMap { $0[.flightNumber] }.filter(request.text.contains).map { ModelTestFound.Booking(kind: .flight, line: "\($0), Denver (DEN)") }
            let rule = request.text.components(separatedBy: "\n").first { $0.hasPrefix("Rule ") } ?? ruleLine
            return ModelTestFound(mail: .other, bookings: real.isEmpty ? [.init(kind: .flight, line: madeUpLine), .init(kind: .hotel, line: rule)] : real)
        }
        model.answer = { request in
            guard case .details(let kind, let line) = request.kind, kind == .flight else {
                return [ModelTestItem([.kind: ["hotel"], .company: ["Downtown Plaza"], .from: ["Downtown Plaza"], .confirmation: ["HOTEL456"], .startDate: ["2023-10-01"]])]
            }
            return right.filter { line.contains($0[.flightNumber] ?? "?") }
        }
        let done = await runner([long]).run([.longEmails]) { _ in }
        XCTAssertEqual(done.results.map(\.id), ["long-80k-B-parts", "long-80k-C-parts"])
        let read = done.results[0], ruled = done.results[1]
        XCTAssertEqual(read.score?.missing, [])
        XCTAssertEqual(read.score?.extra.count, 1)
        // The line that no part holds is proof of nothing, so no second request was made for it.
        XCTAssertFalse(model.asked.contains { $0.kind == .details(.flight, line: madeUpLine) })
        XCTAssertEqual(Set(read.answer.unproved.map(\.line)), [madeUpLine])
        XCTAssertEqual(ruled.answered, right)
        XCTAssertTrue(ruled.allRight)
        XCTAssertEqual(ruled.rules.map(\.action.rule), [.nothingWritten])
        XCTAssertEqual(ruled.rules.map(\.effect), [.helped])
        let text = ModelTestReport.text(done)
        XCTAssertTrue(text.contains("- not read further, its line isn't in the email: flight, \(madeUpLine)"), text)
        XCTAssertTrue(text.contains("C, long emails, in parts: 2 of 2 bookings found, 0 invented"), text)
    }

    func testPartsOverlapLeaveNothingOutAndKeepABookingWhole() {
        for test in ModelTestCases.longEmails {
            for size in [ModelTestParts.smallest, 7_500, ModelTestParts.largest] {
                let text = test.request.text
                let parts = ModelTestParts.split(text, size: size)
                XCTAssertTrue(parts.allSatisfy { $0.count <= size })
                XCTAssertEqual(parts.dropFirst().reduce(parts[0]) { $0 + $1.dropFirst(ModelTestParts.overlap) }, text)
                XCTAssertTrue(parts.contains { $0.contains(ModelTestCases.longOpening) })
                XCTAssertTrue(parts.contains { $0.contains(ModelTestCases.longClosing) })
            }
        }
        XCTAssertEqual(ModelTestParts.split("short", size: 3_000), ["short"])
    }

    func testAPartIsAsLongAsTheModelHasRoomFor() {
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: 10_000, frame: 1_600, contextSize: 4_096), 8_985)
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: 10_000, frame: 1_600, contextSize: 32_768), ModelTestParts.largest)
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: 10_000, frame: 4_800, contextSize: 4_096), ModelTestParts.smallest)
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: nil, frame: 1_600, contextSize: 4_096), ModelTestParts.smallest)
    }

    func testTheSameBookingFromTwoPartsIsKeptOnceWithTheDetailsOfBoth() {
        let out = ModelTestItem([.kind: ["flight"], .confirmation: ["QF7D3X"], .flightNumber: ["DL 9530"], .startDate: ["2027-04-16"]])
        let more = ModelTestItem([.kind: ["flight"], .confirmation: ["qf7d3x"], .flightNumber: ["DL9530"], .startTime: ["09:15"]])
        let back = ModelTestItem([.kind: ["flight"], .confirmation: ["QF7D3X"], .flightNumber: ["DL 9541"], .startDate: ["2027-04-19"]])
        let merged = ModelTestParts.merge([[out], [], [more, back]])
        XCTAssertEqual(merged, [out.filled(from: more), back])
        XCTAssertEqual(merged[0][.startTime], "09:15")
        let bare = ModelTestItem([.kind: ["flight"]])
        XCTAssertEqual(ModelTestParts.merge([[bare], [bare]]).count, 2)
    }

    @MainActor
    func testTheScreenIsKeptAwakeForTheRunAndTheSettingIsPutBack() {
        for before in [false, true] {
            var setting = before
            let awake = ModelTestAwake(read: { setting }, write: { setting = $0 })
            awake.end()
            XCTAssertEqual(setting, before)
            awake.begin()
            awake.begin()
            XCTAssertTrue(setting)
            awake.end()
            XCTAssertEqual(setting, before)
        }
    }
}
#endif
