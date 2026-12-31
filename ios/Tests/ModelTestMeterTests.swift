#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

/// The progress inside an email, which only the model's own work may move, and what is noted of an email that wasn't finished.
final class ModelTestMeterTests: XCTestCase {
    private let zone = TimeZone(secondsFromGMT: 0)!
    private let quick = ModelTestAsker(pauses: [], moment: { ModelTestMoment(app: .background, charging: true, battery: 80) })
    private var file: URL!
    private var model: FakeModel!
    private var clock: FakeClock!
    private var steps: FakeSteps!

    override func setUp() {
        super.setUp()
        file = FileManager.default.temporaryDirectory.appendingPathComponent("meter-\(UUID().uuidString)/diary.json")
        model = FakeModel()
        clock = FakeClock()
        steps = FakeSteps()
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        super.tearDown()
    }

    private func meter() -> ModelTestMeter {
        let clock = clock!
        return ModelTestMeter(clock: { clock.now })
    }

    private func begin(_ keeper: ModelTestDiaryKeeper, _ way: ModelTestWay) async -> Int {
        let start = clock.now
        return await keeper.change { diary in
            _ = diary.ask(way, at: start)
            return diary.wake(way, at: start)!
        }
    }

    private func reading(_ keeper: ModelTestDiaryKeeper, _ count: Int, _ meter: ModelTestMeter) -> ModelTestBackgroundReading {
        let cases = (0..<count).map { ModelTestCase(id: "mail-\($0)", set: .seen, title: "", text: "mail \($0)", expected: []) }
        return ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases, meter: meter)
    }

    /// Two bookings in each email, and every answer grows in three steps.
    private func answerInSteps() {
        model.found = { request in
            [60, 120, 180].forEach { ModelTestGrowth.heard?($0, request.answerLimit) }
            return ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: request.text), .init(kind: .car, line: request.text)])
        }
        model.answer = { request in
            [30, 60, 150].forEach { ModelTestGrowth.heard?($0, request.answerLimit) }
            return []
        }
    }

    func testProgressMovesWithinAnEmailAndNeverBackOrPastTheTotal() async {
        answerInSteps()
        let keeper = ModelTestDiaryKeeper(file: file), steps = steps!
        let id = await begin(keeper, .leave)
        let done = await reading(keeper, 2, meter()).read(id, .leave) { steps.add($0, of: $1) }
        XCTAssertTrue(done)
        // The first step has 400 of an email's 1,000 units and each of the two bookings 300. The longest answers are 600 and 300 tokens.
        let first = [40, 80, 120, 400, 430, 460, 550, 700, 730, 760, 850, 1_000], second = first.map { $0 + 1_000 }
        XCTAssertEqual(steps.done, [0] + first + second)
        XCTAssertEqual(Set(steps.totals), [2_000])
        let reads = await keeper.diary.wakes[0].reads
        XCTAssertEqual(reads.map { $0.requests?.map(\.what) }, Array(repeating: ["which bookings", "hotel stay 1", "rental car 2"], count: 2))
    }

    func testAnAnswerThatShrinksRunsOnOrComesFromAnAbandonedTryMovesNothing() {
        let meter = meter(), steps = steps!
        meter.begin(emails: 1) { steps.add($0, of: $1) }
        meter.starts("mail")
        meter.asks("which bookings")
        let first = meter.tries(streamed: true)
        first(50, 100)
        first(20, 100)
        XCTAssertEqual(steps.done, [0, 200])
        meter.pauses()
        first(90, 100)
        XCTAssertEqual(steps.done, [0, 200])
        let second = meter.tries(streamed: true)
        second(50, 100)
        first(100, 100)
        second(900, 100)
        XCTAssertEqual(steps.done, [0, 200, 300, 400])
        meter.ends()
        second(1_000, 100)
        meter.finishes()
        XCTAssertEqual(steps.done, [0, 200, 300, 400, 1_000])
        XCTAssertNil(meter.now)
    }

    /// Only a request that ended moves it when the answers aren't streamed.
    func testAnEmailWithMoreRequestsThanUnitsStillEndsWhereItShould() {
        let meter = meter(), steps = steps!
        meter.begin(emails: 1) { steps.add($0, of: $1) }
        meter.starts("mail")
        meter.asks("which bookings")
        meter.ends()
        meter.expects(3_000)
        for _ in 0..<3_000 {
            meter.asks("flight")
            meter.tries(streamed: false)(10, 100)
            meter.ends()
        }
        meter.finishes()
        XCTAssertEqual(steps.done, steps.done.sorted())
        XCTAssertEqual(steps.done.last, 1_000)
    }

    func testAModelThatStallsLeavesTheBarStillAndTheReportSaysWhere() async {
        answerInSteps()
        let answers = model.answer, clock = clock!, steps = steps!, stalled = expectation(description: "the model stalls")
        model.answer = { request in
            guard request.text == "mail 1", case .details(.car, _) = request.kind else {
                clock.pass(4)
                return try await answers(request)
            }
            clock.pass(2)
            ModelTestGrowth.heard?(60, request.answerLimit)
            stalled.fulfill()
            return await withUnsafeContinuation { (_: UnsafeContinuation<[ModelTestItem], Never>) in }
        }
        let keeper = ModelTestDiaryKeeper(file: file), meter = meter()
        let id = await begin(keeper, .leave)
        let reading = reading(keeper, 32, meter)
        let run = Task { await reading.read(id, .leave) { steps.add($0, of: $1) } }
        await fulfillment(of: [stalled], timeout: 10)
        let before = steps.done
        XCTAssertEqual(before.last, 1_760)
        clock.pass(31.6)
        // Long enough for the diary to note it twice more by itself, which must not look like progress.
        try? await Task.sleep(for: .seconds(2.2))
        XCTAssertEqual(steps.done, before)
        let doing = meter.now, ended = clock.now
        await keeper.change { $0.endRunning(.leave, "iOS ended it", at: ended, doing: doing) }
        run.cancel()
        _ = await run.value
        XCTAssertEqual(steps.done, before)
        let kept = await ModelTestDiaryKeeper(file: file).diary
        let text = ModelTestDiaryReport.text(kept, zone: zone)
        for line in ["read 1 of 32 emails in 45.6 s, iOS ended it. Not finished: mail-1, rental car 2, running for 33.6 s, about 60 tokens of the answer, "
                        + "last progress 31.6 s before, 0 retries after a rate limit, app in the background, charging, battery 80%, heat normal. 1 all right",
                     "\n- seconds for each email (which bookings + each booking’s details): mail-0 "] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
        let cut = ModelTestDiaryReport.text(kept, zone: zone, limit: 700)
        XCTAssertTrue(cut.contains("Not finished: mail-1, rental car 2, running for 33.6 s"), cut)
        XCTAssertTrue(cut.contains("- its times and errors are in the shared file"), cut)
    }

    /// The app is closed without a word to it: what the file says is all there is.
    func testWhatItWasDoingIsInTheFileBeforeAnythingEnds() async {
        let clock = clock!, waiting = expectation(description: "the model is asked")
        model.found = { _ in
            waiting.fulfill()
            return await withUnsafeContinuation { (_: UnsafeContinuation<ModelTestFound, Never>) in }
        }
        let keeper = ModelTestDiaryKeeper(file: file)
        let id = await begin(keeper, .leave)
        let reading = reading(keeper, 32, meter())
        let run = Task { await reading.read(id, .leave) }
        await fulfillment(of: [waiting], timeout: 10)
        clock.pass(20)
        try? await Task.sleep(for: .seconds(1.5))
        let left = await ModelTestDiaryKeeper(file: file).diary
        run.cancel()
        _ = await run.value
        XCTAssertNil(left.wakes[0].ended)
        let text = ModelTestDiaryReport.text(left, zone: zone)
        XCTAssertTrue(text.contains("read 0 of 32 emails in at least 20.0 s, the app was closed while it read. Not finished: mail-0, which bookings, "
            + "running for 20.0 s, no answer yet, last progress 20.0 s before, 0 retries after a rate limit, app in the background, charging, battery 80%"), text)
    }

    func testAPauseAfterARateLimitIsSaidAndCounted() async {
        let keeper = ModelTestDiaryKeeper(file: file), tries = FakeCount()
        let seen = expectation(description: "the second pause is noted")
        model.found = { _ in
            _ = tries.next()
            throw ModelTestFailure.rateLimited(wait: nil)
        }
        let id = await begin(keeper, .leave)
        var reading = reading(keeper, 1, meter())
        reading.asker.pauses = [.milliseconds(1), .seconds(60)]
        let run = Task { [reading] in await reading.read(id, .leave) }
        Task {
            while await keeper.diary.wakes[0].now?.retries != 2 { try? await Task.sleep(for: .milliseconds(5)) }
            seen.fulfill()
        }
        await fulfillment(of: [seen], timeout: 10)
        let wake = await keeper.diary.wakes[0]
        run.cancel()
        _ = await run.value
        XCTAssertEqual(tries.next(), 3)
        let line = ModelTestDiaryReport.line(wake, zone: zone)
        XCTAssertTrue(line.contains("still reading. Now: mail-0, which bookings, waiting for 0.0 s to ask again, last progress 0.0 s before, 2 retries after a rate limit"), line)
    }

    /// Apple advises against streaming in the background, so only the test that has to show progress does it, and a run with the app open never.
    func testOnlyStartThenLeaveTheAppStreams() async {
        let streamed = FakeSteps()
        model.found = { _ in
            streamed.add(ModelTestGrowth.heard == nil ? 0 : 1, of: 1)
            return ModelTestFound(mail: .newBooking, bookings: [])
        }
        let keeper = ModelTestDiaryKeeper(file: file)
        for way in ModelTestWay.allCases {
            let id = await begin(keeper, way)
            _ = await reading(keeper, 1, meter()).read(id, way)
        }
        _ = await ModelTestMethod.everyFlight.read("mail", with: model, asker: quick)
        XCTAssertEqual(streamed.done, [1, 0, 0, 0])
    }

    /// The screen writes the report again when something ended, and not every second.
    func testWhatItIsDoingNowIsNoReasonToWriteTheReportAgain() {
        var diary = ModelTestDiary()
        let start = clock.now, id = diary.ask(.leave, at: start)
        _ = diary.wake(.leave, at: start)
        var later = diary
        later.note(ModelTestNow(email: "mail", began: start, moved: start, seen: start), on: id)
        XCTAssertNotEqual(later, diary)
        XCTAssertTrue(later.differsOnlyInNow(from: diary))
        later.end(id, "iOS ended it", at: start)
        XCTAssertFalse(later.differsOnlyInNow(from: diary))
        let ended = later
        later.note(nil, on: id)
        XCTAssertEqual(later, ended)
    }
}
#endif
