import XCTest
@testable import Waypoint

private final class PurgeCount: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0
    var count: Int { lock.withLock { value } }
    func add() { lock.withLock { value += 1 } }
}

final class LandedSignalTests: XCTestCase {
    private var root: URL!
    private var store: OfflineStore!
    private let clock = ArrivalClock(ArrivalFixtures.moment(2026, 12, 1, 20))
    private let home = URL(string: "https://waypoint.example.com")!
    private let closes = ArrivalFixtures.moment(2026, 12, 2, 3)

    override func setUp() {
        super.setUp()
        root = FileManager.default.temporaryDirectory.appendingPathComponent("landed-\(UUID().uuidString)", isDirectory: true)
        let storeNow = ArrivalFixtures.moment(2026, 11, 10, 12)
        store = OfflineStore(root: root, calendar: ArrivalFixtures.utc, now: { storeNow })
        try? store.save(ArrivalFixtures.tripsJSON([ArrivalFixtures.flight(10)]), version: 1, for: home)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: root)
        super.tearDown()
    }

    private func make(_ sender: LandedSending, sleep: @escaping @Sendable (TimeInterval) async -> Void = { _ in
        try? await Task.sleep(nanoseconds: 3_600_000_000_000)
    }, unauthorized: @escaping @Sendable () async -> Void = {}) -> LandedSignal {
        let time = clock
        return LandedSignal(sender: sender, store: store, now: { time.date }, sleep: sleep, unauthorized: unauthorized)
    }

    private func eventually(_ condition: () async -> Bool) async -> Bool {
        for _ in 0..<300 {
            if await condition() { return true }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return false
    }

    // MARK: The request

    func testTheRequestIsAPostToTheFlightsOwnPathWithAnEmptyObjectAndNoCoordinateTimeOrPlace() throws {
        let request = LiveLandedSender.request(segmentId: 10, server: home, bearer: "wpa_token")
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.absoluteString, "https://waypoint.example.com/api/flight-status/10/arrived")
        XCTAssertNil(request.url?.query)
        let body = try XCTUnwrap(request.httpBody)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
        XCTAssertTrue(object.isEmpty)
        XCTAssertEqual(String(data: body, encoding: .utf8), "{}")
        XCTAssertEqual(Set(request.allHTTPHeaderFields?.keys.map { $0 } ?? []), ["X-Waypoint", "Content-Type", "Authorization"])
        XCTAssertEqual(request.allHTTPHeaderFields?["Authorization"], "Bearer wpa_token")
    }

    func testTheRequestHoldsOnlyTheFlightsIdWhateverTheFlightIs() throws {
        for id in [1, 10, 987_654] {
            let request = LiveLandedSender.request(segmentId: id, server: home, bearer: nil)
            let text = (request.url?.absoluteString ?? "") + (String(data: request.httpBody ?? Data(), encoding: .utf8) ?? "")
            XCTAssertEqual(text, "https://waypoint.example.com/api/flight-status/\(id)/arrived{}")
            XCTAssertNil(request.allHTTPHeaderFields?["Authorization"])
        }
    }

    func testTheServersAnswersAreTold() {
        XCTAssertEqual(LiveLandedSender.reply(for: 200), .told)
        XCTAssertEqual(LiveLandedSender.reply(for: 204), .told)
        XCTAssertEqual(LiveLandedSender.reply(for: 404), .gone)
        XCTAssertEqual(LiveLandedSender.reply(for: 409), .refused)
        XCTAssertEqual(LiveLandedSender.reply(for: 400), .refused)
        XCTAssertEqual(LiveLandedSender.reply(for: 401), .signedOut)
        XCTAssertEqual(LiveLandedSender.reply(for: 403), .signedOut)
        XCTAssertEqual(LiveLandedSender.reply(for: 500), .unreachable)
        XCTAssertEqual(LiveLandedSender.reply(for: 503), .unreachable)
    }

    // MARK: Once for each flight

    func testASignalIsSentAndRememberedAndNotSentAgain() async {
        let sender = FakeLandedSender()
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        XCTAssertEqual(sender.sent.map(\.segmentId), [10])
        let unsent = await signal.unsent([10, 11], server: home)
        XCTAssertEqual(unsent, [11])
        let queued = await signal.queued
        XCTAssertEqual(queued, [])
    }

    func testWhatWasToldIsKeptForANewLaunchAndCarriedThroughASaveOfTheTrips() async throws {
        let sender = FakeLandedSender()
        await make(sender).arrived(segmentId: 10, closes: closes, server: home)
        try store.save(ArrivalFixtures.tripsJSON([ArrivalFixtures.flight(10), ArrivalFixtures.flight(11)]), version: 1, for: home)
        let later = make(FakeLandedSender())
        let unsent = await later.unsent([10, 11], server: home)
        XCTAssertEqual(unsent, [11])
        let text = String(data: try XCTUnwrap(store.loadLanded(server: home)), encoding: .utf8) ?? ""
        XCTAssertTrue(text.contains("\"segmentId\":10"))
        XCTAssertFalse(text.contains("latitude"))
    }

    func testASaveThatDropsTheFlightsTripDropsItsRecordAndAKeptTripKeepsIt() async throws {
        let signal = make(FakeLandedSender())
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        try store.save(ArrivalFixtures.tripsJSON([ArrivalFixtures.flight(10), ArrivalFixtures.flight(11)]), version: 1, for: home)
        XCTAssertTrue(String(data: try XCTUnwrap(store.loadLanded(server: home)), encoding: .utf8)?.contains("\"segmentId\":10") ?? false)
        try store.save(ArrivalFixtures.tripsJSON([ArrivalFixtures.flight(11)]), version: 1, for: home)
        XCTAssertNil(store.loadLanded(server: home))
        await signal.arrived(segmentId: 11, closes: closes, server: home)
        let text = String(data: try XCTUnwrap(store.loadLanded(server: home)), encoding: .utf8) ?? ""
        XCTAssertFalse(text.contains("\"segmentId\":10"))
        XCTAssertTrue(text.contains("\"segmentId\":11"))
    }

    func testAPurgeTakesTheListWithIt() async throws {
        await make(FakeLandedSender()).arrived(segmentId: 10, closes: closes, server: home)
        XCTAssertNotNil(store.loadLanded(server: home))
        try store.purge(server: home)
        XCTAssertNil(store.loadLanded(server: home))
        let unsent = await make(FakeLandedSender()).unsent([10], server: home)
        XCTAssertEqual(unsent, [10])
    }

    func testAnEntryIsForgottenOnceItsWindowHasClosed() async {
        await make(FakeLandedSender()).arrived(segmentId: 10, closes: closes, server: home)
        clock.date = ArrivalFixtures.moment(2026, 12, 2, 3, 1)
        let unsent = await make(FakeLandedSender()).unsent([10], server: home)
        XCTAssertEqual(unsent, [10])
    }

    func testTwoAsksWhileTheSendIsOutstandingSendOnce() async {
        let sender = FakeLandedSender()
        let gate = ArrivalGate()
        sender.beforeReply = { await gate.wait() }
        let signal = make(sender)
        async let first: Void = signal.arrived(segmentId: 10, closes: closes, server: home)
        let started = await eventually { sender.sent.count == 1 }
        XCTAssertTrue(started)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        gate.open()
        await first
        XCTAssertEqual(sender.sent.count, 1)
    }

    // MARK: Offline, refused and closed

    func testASignalThatCannotBeSentWaitsInMemoryAndGoesWhenTheServerIsReachable() async {
        let sender = FakeLandedSender()
        sender.replies = [.unreachable]
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        var queued = await signal.queued
        XCTAssertEqual(queued, [10])
        XCTAssertNil(store.loadLanded(server: home))
        var unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [10])
        await signal.flush()
        XCTAssertEqual(sender.sent.count, 2)
        queued = await signal.queued
        XCTAssertEqual(queued, [])
        unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [])
    }

    func testAWaitingSignalIsTriedAgainByItselfAfterAWhile() async {
        let sender = FakeLandedSender()
        sender.replies = [.unreachable, .unreachable]
        let slept = ArrivalFlag(false)
        let signal = make(sender, sleep: { _ in
            if slept.value { try? await Task.sleep(nanoseconds: 3_600_000_000_000) }
            slept.value = true
        })
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        let sentAgain = await eventually { sender.sent.count >= 2 }
        XCTAssertTrue(sentAgain)
        let queued = await signal.queued
        XCTAssertEqual(queued, [10])
        await signal.cleared()
    }

    func testAWaitingSignalIsDroppedWhenItsWindowHasClosedAndIsNeverSent() async {
        let sender = FakeLandedSender()
        sender.replies = [.unreachable]
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        clock.date = ArrivalFixtures.moment(2026, 12, 2, 3)
        await signal.flush()
        XCTAssertEqual(sender.sent.count, 1)
        let queued = await signal.queued
        XCTAssertEqual(queued, [])
        let unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [10])
    }

    func testASignalForAWindowThatIsAlreadyClosedIsNotQueued() async {
        let sender = FakeLandedSender()
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: ArrivalFixtures.moment(2026, 12, 1, 19), server: home)
        XCTAssertEqual(sender.sent.count, 0)
        let queued = await signal.queued
        XCTAssertEqual(queued, [])
    }

    func testARefusalIsNotRememberedNorQueuedSoALaterLookMayTryAgain() async {
        let sender = FakeLandedSender()
        sender.replies = [.refused]
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        let queued = await signal.queued
        XCTAssertEqual(queued, [])
        var unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [10])
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        XCTAssertEqual(sender.sent.count, 2)
        unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [])
    }

    func testAFlightTheServerDoesNotKnowIsRememberedAndNotAskedAgain() async {
        let sender = FakeLandedSender()
        sender.replies = [.gone]
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        let unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [])
    }

    func testASignedOutPhoneDropsTheSignal() async {
        let sender = FakeLandedSender()
        sender.replies = [.signedOut]
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        let queued = await signal.queued
        XCTAssertEqual(queued, [])
        let unsent = await signal.unsent([10], server: home)
        XCTAssertEqual(unsent, [10])
    }

    func testASignedOutReplyRunsThePurgeOfTheSavedCopy() async {
        let sender = FakeLandedSender()
        sender.replies = [.signedOut]
        let purged = PurgeCount()
        let signal = make(sender, unauthorized: { purged.add() })
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        XCTAssertEqual(purged.count, 1)
    }

    func testATokenRenewalThatCannotReachTheServerKeepsTheSignalQueued() async {
        let sender = LiveLandedSender(bearer: { throw ServerError.offline("no connection") })
        let reply = await sender.send(segmentId: 10, server: home)
        XCTAssertEqual(reply, .unreachable)
    }

    func testARevokedSignInIsSignedOut() async {
        let sender = LiveLandedSender(bearer: { throw ServerError.signedOut })
        let reply = await sender.send(segmentId: 10, server: home)
        XCTAssertEqual(reply, .signedOut)
    }

    func testClearingDropsWhatWaits() async {
        let sender = FakeLandedSender()
        sender.replies = [.unreachable]
        let signal = make(sender)
        await signal.arrived(segmentId: 10, closes: closes, server: home)
        await signal.cleared()
        let queued = await signal.queued
        XCTAssertEqual(queued, [])
        await signal.flush()
        XCTAssertEqual(sender.sent.count, 1)
    }

    func testTheSignalAndTheLedgerNameNoCoordinateAndNoTime() async throws {
        await make(FakeLandedSender()).arrived(segmentId: 10, closes: closes, server: home)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: try XCTUnwrap(store.loadLanded(server: home))) as? [String: Any])
        XCTAssertEqual(Set(object.keys), ["version", "told"])
        let entry = try XCTUnwrap((object["told"] as? [[String: Any]])?.first)
        XCTAssertEqual(Set(entry.keys), ["segmentId", "closes"])
    }
}
