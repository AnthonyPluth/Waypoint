#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

/// What the background tests note, and how much of it is kept when iOS cuts a waking off.
final class ModelTestDiaryTests: XCTestCase {
    private let zone = TimeZone(secondsFromGMT: 0)!
    private let start = Date(timeIntervalSince1970: 1_798_650_000)
    private let quick = ModelTestAsker(pauses: [])
    private var file: URL!
    private var model: FakeModel!

    override func setUp() {
        super.setUp()
        file = FileManager.default.temporaryDirectory.appendingPathComponent("diary-\(UUID().uuidString)/diary.json")
        model = FakeModel()
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        super.tearDown()
    }

    private func cases(_ count: Int) -> [ModelTestCase] {
        (0..<count).map { ModelTestCase(id: "mail-\($0)", set: .seen, title: "", text: "mail \($0)", expected: []) }
    }

    private func waking(_ keeper: ModelTestDiaryKeeper, _ way: ModelTestWay) async -> Int {
        let start = start
        return await keeper.change { diary in
            _ = diary.ask(way, at: start)
            return diary.wake(way, at: start)!
        }
    }

    func testAWakingReadsItsFewEmailsAndTheNextOneGoesOnFromThere() async {
        let keeper = ModelTestDiaryKeeper(file: file)
        let reading = ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(5))
        for _ in 0..<2 {
            let id = await waking(keeper, .refresh)
            let done = await reading.read(id, .refresh)
            XCTAssertTrue(done)
        }
        let diary = await keeper.diary
        XCTAssertEqual(diary.wakes.map { $0.reads.map(\.email) }, [["mail-0", "mail-1", "mail-2", "mail-3"], ["mail-4", "mail-0", "mail-1", "mail-2"]])
        XCTAssertEqual(diary.wakes.map(\.ending), ["finished", "finished"])
        XCTAssertTrue(diary.wakes.allSatisfy { $0.reads.allSatisfy(\.right) })
    }

    func testLeavingTheAppReadsEveryEmailFromTheFirstAndUsesUpNoWaking() async {
        let keeper = ModelTestDiaryKeeper(file: file), steps = FakeSteps()
        let refresh = await waking(keeper, .refresh)
        let reading = ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(9))
        _ = await reading.read(refresh, .refresh)
        let id = await waking(keeper, .leave)
        let done = await reading.read(id, .leave) { steps.add($0, of: $1) }
        XCTAssertTrue(done)
        let diary = await keeper.diary
        XCTAssertEqual(diary.wakes[1].reads.map(\.email), cases(9).map(\.id))
        XCTAssertEqual([diary.wakes[1].planned, diary.next], [9, 4])
        // The start, and each email's one request and end.
        let ends = (0..<9).flatMap { (email: Int) -> [Int] in [email * 1_000 + 400, email * 1_000 + 1_000] }
        XCTAssertEqual(steps.done, [0] + ends)
        XCTAssertEqual(Set(steps.totals), [9_000])
    }

    func testAWakingThatIsCutOffKeepsTheEmailsItFinishedInTheFile() async {
        let keeper = ModelTestDiaryKeeper(file: file)
        let reached = expectation(description: "the third email is being read")
        model.found = { request in
            if request.text == "mail 2" {
                reached.fulfill()
                return await withUnsafeContinuation { (_: UnsafeContinuation<ModelTestFound, Never>) in }
            }
            return ModelTestFound(mail: .newBooking, bookings: [])
        }
        let id = await waking(keeper, .processing)
        let reading = ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(20))
        let run = Task { await reading.read(id, .processing) }
        await fulfillment(of: [reached], timeout: 10)
        await keeper.change { $0.endRunning(.processing, "iOS ended it", at: Date()) }
        run.cancel()
        let done = await run.value
        XCTAssertFalse(done)
        let kept = await ModelTestDiaryKeeper(file: file).diary
        XCTAssertEqual(kept.wakes[0].reads.map(\.email), ["mail-0", "mail-1"])
        XCTAssertEqual(kept.wakes[0].planned, 8)
        XCTAssertEqual(kept.wakes[0].ending, "iOS ended it")
        XCTAssertEqual(kept.wakes[0].now?.email, "mail-2")
        XCTAssertNil(kept.wakes[0].now?.tokens)
        XCTAssertEqual(kept.next, 2)
    }

    /// iOS may end a task before the waking is noted as begun: then there is nothing yet for its end to be noted on.
    func testAWakingThatIOSEndedBeforeItWasNotedDoesNotStayReading() async {
        let keeper = ModelTestDiaryKeeper(file: file)
        await keeper.change { $0.endRunning(.leave, "iOS ended it", at: Date()) }
        let id = await waking(keeper, .leave)
        let reading = ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(3))
        let run = Task { () -> Bool in
            while !Task.isCancelled { await Task.yield() }
            return await reading.read(id, .leave)
        }
        run.cancel()
        let done = await run.value
        XCTAssertFalse(done)
        let diary = await keeper.diary
        XCTAssertEqual(diary.wakes[0].ending, "iOS ended it")
        XCTAssertFalse(diary.isReading)
        XCTAssertTrue(model.asked.isEmpty)
    }

    /// The first step answers, so only the requests for the details say that nothing works.
    func testAWakingStopsWhenEveryBookingFoundFails() async {
        let keeper = ModelTestDiaryKeeper(file: file)
        model.found = { request in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: request.text)]) }
        model.answer = { _ in throw ModelTestFailure.rateLimited(wait: nil) }
        let id = await waking(keeper, .leave)
        let done = await ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(20)).read(id, .leave)
        XCTAssertFalse(done)
        let diary = await keeper.diary
        XCTAssertEqual(diary.wakes[0].reads.count, ModelTestBackgroundReading.mostFailures)
        XCTAssertEqual(diary.wakes[0].ending, "stopped after 4 emails in a row without an answer")
    }

    func testAWakingStopsWhenNothingIsAnsweredAndWhenThereIsNoModel() async {
        let keeper = ModelTestDiaryKeeper(file: file)
        model.found = { _ in throw ModelTestFailure.rateLimited(wait: nil) }
        let reading = ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(20))
        let limited = await waking(keeper, .leave)
        let done = await reading.read(limited, .leave)
        XCTAssertFalse(done)
        model.state = .notReady
        let without = await waking(keeper, .leave)
        _ = await reading.read(without, .leave)
        let diary = await keeper.diary
        XCTAssertEqual(diary.wakes[0].reads.count, ModelTestBackgroundReading.mostFailures)
        XCTAssertEqual(diary.wakes[0].ending, "stopped after 4 emails in a row without an answer")
        XCTAssertTrue(diary.wakes[1].ending?.hasPrefix("the model was not available") == true)
        let text = ModelTestDiaryReport.text(diary, zone: zone)
        XCTAssertTrue(text.contains("- iOS limited the requests: mail-0, mail-1, mail-2, mail-3"), text)
    }

    func testTheWakingsStopByThemselves() {
        var diary = ModelTestDiary()
        XCTAssertEqual(diary.askForWakes(at: start), [.refresh: 1, .processing: 2])
        XCTAssertNil(diary.askForWakes(at: start))
        for count in 1...ModelTestDiary.mostWakes {
            XCTAssertNotNil(diary.wake(.refresh, at: start))
            XCTAssertEqual(diary.left, ModelTestDiary.mostWakes - count)
            _ = diary.ask(.refresh, at: start)
        }
        let leave = diary.ask(.leave, at: start)
        XCTAssertEqual(diary.wake(.leave, at: start), leave)
        XCTAssertEqual(diary.left, 0)
    }

    func testTheWakingsCanBeTakenBackAndOneThatComesAnywayIsNotCounted() {
        var diary = ModelTestDiary()
        _ = diary.askForWakes(at: start)
        diary.cancelWakes(at: start, "taken back")
        XCTAssertFalse(diary.isWaiting)
        XCTAssertEqual(diary.left, 0)
        XCTAssertEqual(diary.wakes.map(\.ending), ["taken back", "taken back"])
        XCTAssertNil(diary.wake(.processing, at: start))
        diary.end(1, "finished", at: start)
        XCTAssertEqual(diary.wakes[0].ending, "taken back")
        XCTAssertNotNil(diary.askForWakes(at: start))
    }

    func testWhatWasReadingWhenTheAppClosedIsSaidByTheNextStart() async {
        let first = ModelTestDiaryKeeper(file: file)
        let start = start
        _ = await waking(first, .processing)
        await first.change { diary in
            _ = diary.ask(.leave, at: start)
            _ = diary.ask(.refresh, at: start)
        }
        let running = await first.diary
        XCTAssertTrue(running.isReading)
        let diary = await ModelTestDiaryKeeper(file: file).diary
        XCTAssertEqual(diary.wakes.map(\.ending), ["the app was closed while it read", "never started", nil])
        XCTAssertFalse(diary.isReading)
        XCTAssertTrue(diary.isWaiting)
    }

    func testClearingDeletesTheFileAndAnUnreadableFileIsAnEmptyDiary() async throws {
        let keeper = ModelTestDiaryKeeper(file: file)
        _ = await waking(keeper, .leave)
        XCTAssertTrue(FileManager.default.fileExists(atPath: file.path))
        await keeper.clear()
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
        let cleared = await keeper.diary
        XCTAssertTrue(cleared.isEmpty)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("not a diary".utf8).write(to: file)
        let odd = await ModelTestDiaryKeeper(file: file).diary
        XCTAssertTrue(odd.isEmpty)
    }

    /// The app is updated over round two's build, whose diary says nothing of a method.
    func testWhatRoundTwoNotedIsStillReadAndSaysItsOwnMethod() async throws {
        let moment = #"{"app":"in the background","battery":71,"charging":false,"heat":"normal","lowPower":false}"#
        let read = #"{"email":"one-way","seconds":3.5,"retries":0,"verdict":"all right","right":true,"moment":\#(moment)}"#
        let wake = #"{"id":2,"way":"refresh","asked":0,"began":60,"ended":80,"planned":4,"reads":[\#(read)],"ending":"finished"}"#
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data(#"{"wakes":[\#(wake)],"left":7,"next":5}"#.utf8).write(to: file)
        let keeper = ModelTestDiaryKeeper(file: file)
        let id = await waking(keeper, .refresh)
        _ = await ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(6)).read(id, .refresh)
        let wakes = await keeper.diary.wakes
        XCTAssertEqual(wakes.map(\.method), [nil, "D"])
        XCTAssertEqual(wakes[1].reads.map(\.email), ["mail-5", "mail-0", "mail-1", "mail-2"])
        XCTAssertTrue(ModelTestDiaryReport.line(wakes[0], zone: zone).contains(" with method B, read 1 of 4 emails in 20.0 s, finished. 1 all right"), "\(wakes[0])")
    }

    /// Build 40 noted a method, and nothing of the email that iOS cut off.
    func testWhatBuild40NotedIsStillReadAndTheNextReadingIsAddedToIt() async throws {
        let moment = #"{"app":"in the background","battery":80,"charging":true,"heat":"normal","lowPower":false}"#
        let reads = ["one-way", "round-trip"].map { #"{"email":"\#($0)","seconds":15.7,"retries":0,"verdict":"all right","right":true,"moment":\#(moment)}"# }
        let wake = #"{"id":1,"way":"leave","asked":0,"began":1,"ended":64,"planned":32,"method":"C","reads":[\#(reads.joined(separator: ","))],"ending":"iOS ended it"}"#
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data(#"{"wakes":[\#(wake)],"left":0,"next":0}"#.utf8).write(to: file)
        let keeper = ModelTestDiaryKeeper(file: file)
        let id = await waking(keeper, .leave)
        _ = await ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(1)).read(id, .leave)
        let wakes = await ModelTestDiaryKeeper(file: file).diary.wakes
        XCTAssertEqual(wakes.map(\.reads.count), [2, 1])
        XCTAssertNil(wakes[0].now)
        let old = ModelTestDiaryReport.line(wakes[0], zone: zone)
        XCTAssertTrue(old.contains(" with method C, read 2 of 32 emails in 63.0 s, iOS ended it. 2 all right, 2 in the background (median 15.7 s). At the end: app in"), old)
        XCTAssertTrue(old.hasSuffix(": one-way 15.7, round-trip 15.7"), old)
        XCTAssertEqual(wakes[1].reads[0].requests?.map(\.what), ["which bookings"])
    }

    func testTheBackgroundReadsWithMethodDWhichMakesTheFewestRequests() async {
        model.found = { request in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: request.text)]) }
        let keeper = ModelTestDiaryKeeper(file: file)
        let id = await waking(keeper, .leave)
        _ = await ModelTestBackgroundReading(reader: model, keeper: keeper, asker: quick, cases: cases(1)).read(id, .leave)
        XCTAssertEqual(model.asked.map(\.kind), [.everyBooking, .details(.hotel, line: "mail 0")])
    }

    func testTheReportTellsWhenItRanHowFarItGotAndWhatThePhoneWasDoing() {
        var diary = ModelTestDiary()
        XCTAssertEqual(ModelTestDiaryReport.text(diary, zone: zone), "")
        let moments: [ModelTestMoment.App] = [.active, .background, .background]
        let left = diary.ask(.leave, at: start)
        _ = diary.wake(.leave, at: start.addingTimeInterval(1))
        diary.plan(left, 47, .everyFlight)
        for (index, app) in moments.enumerated() {
            let moment = ModelTestMoment(app: app, charging: false, battery: 70 - index)
            let asked = ModelTestAsked(what: "", seconds: Double(index + 2), retries: index == 2 ? 1 : 0, failure: nil, before: moment, after: moment)
            let answer = ModelTestAnswer(items: [], asked: [asked], failure: nil, failed: 0, pieces: 1)
            diary.add(ModelTestRead(ModelTestResult(test: cases(3)[index], method: .everyFlight, answer: answer)), to: left, of: 47)
        }
        diary.end(left, "iOS ended it", at: start.addingTimeInterval(20))
        XCTAssertNotNil(diary.askForWakes(at: start))
        let text = ModelTestDiaryReport.text(diary, zone: zone)
        for line in ["START, THEN LEAVE THE APP\nAsked 12-30 17:00:00 (after leaving the app): ran 12-30 17:00:01 with method D, read 3 of 47 emails in 19.0 s, iOS ended it.",
                     "3 all right, 1 in front (median 2.0 s), 2 in the background (median 3.5 s), asked again 1 times. "
                        + "At the end: app in the background, not charging, battery 68%, heat normal",
                     "READ WHEN IOS LETS IT\nAsked 12-30 17:00:00 (app refresh): waiting for iOS", "iOS may still wake the app 10 more times."] {
            XCTAssertTrue(text.contains(line), "\(line)\n\(text)")
        }
    }
}
#endif
