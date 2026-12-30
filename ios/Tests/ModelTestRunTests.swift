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
        XCTAssertEqual(model.asked.prefix(3).map(\.kind), [.bookings, .whichBookings, .details(.hotel, line: "Lamp Inn")])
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

    func testAnEmailOverTheLimitIsReadWholeAndThenInParts() async {
        let stay = stay
        let long = String(repeating: "A line of small print that says nothing.\n", count: 700) + "Lamp Inn AB12"
        model.answer = { request in
            if request.text.count > 20_000 { throw ModelTestFailure.tooLong(tokens: 7_500, limit: 4_096) }
            return request.text.contains("AB12") ? [stay] : []
        }
        let steps = Steps()
        let done = await runner([test("long", .longEmails, text: long)]).run([.longEmails]) { await steps.add($0) }
        XCTAssertEqual(done.results.map(\.id), ["long-A", "long-A-parts"])
        XCTAssertEqual(done.results[0].failure, .tooLong(tokens: 7_500, limit: 4_096))
        let parts = try? XCTUnwrap(done.results[1].parts)
        XCTAssertEqual(model.asked.count, (parts ?? 0) + 1)
        XCTAssertGreaterThan(parts ?? 0, 2)
        XCTAssertTrue(done.results[1].allRight)
        let last = await steps.all.last?.detail
        XCTAssertEqual(last, "long, part \(parts ?? 0) of \(parts ?? 0)")
    }

    func testAnEmailThatFitsIsReadOnce() async {
        let done = await runner([test("short", .longEmails, text: String(repeating: "x", count: 8_000))]).run([.longEmails]) { _ in }
        XCTAssertEqual(done.results.map(\.id), ["short-A"])
        XCTAssertEqual(done.results[0].tokens, 2_000)
    }

    func testAnEmailThatTookTooLongIsReadInPartsEvenWithoutATokenCount() async {
        model.charactersPerToken = nil
        model.answer = { request in
            if request.text.count > 5_000 { throw ModelTestFailure.modelTimedOut }
            return []
        }
        let done = await runner([test("long", .longEmails, text: String(repeating: "word ", count: 2_000))]).run([.longEmails]) { _ in }
        XCTAssertEqual(done.results.count, 2)
        XCTAssertNil(done.results[1].failure)
    }

    func testAPartThatFailsIsCountedAndTheOthersAreKept() async {
        let stay = stay
        let text = "Lamp Inn AB12\n" + String(repeating: "A line of small print that says nothing.\n", count: 700)
        model.answer = { request in
            if request.text.count > 20_000 { throw ModelTestFailure.tooLong(tokens: nil, limit: nil) }
            guard request.text.contains("AB12") else { throw ModelTestFailure.rateLimited(wait: nil) }
            return [stay]
        }
        let done = await runner([test("long", .longEmails, text: text)]).run([.longEmails]) { _ in }
        let inParts = done.results[1]
        XCTAssertEqual(inParts.answer.failed, (inParts.parts ?? 0) - 1)
        XCTAssertEqual(inParts.failure, .rateLimited(wait: nil))
        XCTAssertEqual(inParts.score?.allRight, true)
        XCTAssertFalse(inParts.allRight)
        XCTAssertTrue(inParts.verdict.contains("parts failed: iOS limited the requests"), inParts.verdict)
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
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: ModelTestTokens(fixed: 700, text: 10_000), contextSize: 4_096), 8_985)
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: ModelTestTokens(fixed: 700, text: 10_000), contextSize: 32_768), ModelTestParts.largest)
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: ModelTestTokens(fixed: 3_900, text: 10_000), contextSize: 4_096), ModelTestParts.smallest)
        XCTAssertEqual(ModelTestParts.size(characters: 40_000, tokens: nil, contextSize: 4_096), ModelTestParts.smallest)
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
