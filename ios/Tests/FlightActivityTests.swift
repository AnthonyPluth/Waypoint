import ActivityKit
import XCTest
@testable import Waypoint

/// ActivityKit's stand-in: it keeps what the app would have on the Lock Screen and carries out each decision on it.
final class FakeFlightActivities: FlightActivityShowing, @unchecked Sendable {
    private let lock = NSLock()
    private var current: [FlightActivityShown] = []
    let isSupported: Bool
    let isAllowed: Bool

    init(supported: Bool = true, allowed: Bool = true) {
        isSupported = supported
        isAllowed = allowed
    }

    /// Everything still on the Lock Screen, ended or not.
    var onScreen: [FlightActivityShown] { lock.withLock { current } }
    var running: [Int] { onScreen.filter { !$0.ended }.map(\.flightId) }

    func shown() async -> [FlightActivityShown] { onScreen }

    func apply(_ decide: @escaping @Sendable ([FlightActivityShown]) -> FlightActivityPlan.Decision?) async {
        lock.withLock {
            guard let decision = decide(current) else { return }
            var next: [FlightActivityShown] = []
            for one in current where !decision.end.contains(one.flightId) {
                if let over = decision.finish.first(where: { $0.flight.id == one.flightId }), !one.ended {
                    next.append(FlightActivityShown(flightId: one.flightId, ended: true, state: over.state))
                } else if let update = decision.update, update.flight.id == one.flightId, !one.ended {
                    next.append(FlightActivityShown(flightId: one.flightId, ended: false, state: update.state))
                } else {
                    next.append(one)
                }
            }
            if let new = decision.start { next.append(FlightActivityShown(flightId: new.flight.id, ended: false, state: new.state)) }
            current = next
        }
    }
}

final class FakeFlightStatuses: FlightStatusReading, @unchecked Sendable {
    private let lock = NSLock()
    private var servers: [URL] = []
    private var answer: [Int: FlightStatusReport]? = [:]
    private var during: (@Sendable () async -> Void)?

    var asked: [URL] { lock.withLock { servers } }

    /// nil is a server that no longer accepts the sign-in.
    func say(_ reports: [Int: FlightStatusReport]?) { lock.withLock { answer = reports } }

    /// What happens while the server is being asked, once.
    func meanwhile(_ work: @escaping @Sendable () async -> Void) { lock.withLock { during = work } }

    func read(server: URL) async -> [Int: FlightStatusReport]? {
        let work = lock.withLock { () -> (@Sendable () async -> Void)? in
            servers.append(server)
            let work = during
            during = nil
            return work
        }
        await work?()
        return lock.withLock { answer }
    }
}

private enum StatusFixtures {
    static let home = URL(string: "https://waypoint.example.com")!
    static let canaries = ["LIVETERMINAL1", "LIVEGATE1", "LIVETERMINAL2", "LIVEGATE2", "LIVEBAGGAGE"]

    static let flight = WidgetFlight(id: 12, tripId: 4, flightNumber: "EA 214", fromCode: "DEN", toCode: "JFK", fromCity: "Denver", toCity: "New York",
                                     departs: AnswerFixtures.date("2026-11-20T07:40"),
                                     arrives: AnswerFixtures.date("2026-11-20T13:05", AnswerFixtures.newYork),
                                     departTime: "7:40 am", arriveTime: "1:05 pm", departZone: "MST", arriveZone: "EST")

    /// One flight as the server's reply lists it, with `more` over an on-time status.
    static func status(_ state: String, id: Int = 12, _ more: [String: Any] = [:]) -> [String: Any] {
        let plain: [String: Any] = [
            "segment_id": id, "state": state, "origin": "DEN", "destination": "JFK",
            "dep_scheduled": "2026-11-20T07:40", "dep_estimated": NSNull(), "dep_actual": NSNull(), "dep_zone": AnswerFixtures.denver,
            "dep_terminal": "B", "dep_gate": "22",
            "arr_scheduled": "2026-11-20T13:05", "arr_estimated": NSNull(), "arr_actual": NSNull(), "arr_zone": AnswerFixtures.newYork,
            "arr_terminal": "4", "arr_gate": "A7", "arr_baggage": "6",
            "dep_check_in": NSNull(), "delay_minutes": NSNull(), "fetched_at": "2026-11-20T14:10:00+00:00"]
        return plain.merging(more) { _, new in new }
    }

    static func reply(_ statuses: [[String: Any]], enabled: Bool = true) -> Data {
        try! JSONSerialization.data(withJSONObject: ["enabled": enabled, "month": "2026-11", "used": 3, "limit": 400, "paused": NSNull(),
                                                     "sources": [] as [Any], "statuses": statuses] as [String: Any])
    }

    static func reports(_ statuses: [[String: Any]]) -> [Int: FlightStatusReport] {
        LiveFlightStatusReader.reports(reply(statuses), status: 200)
    }
}

/// What the Lock Screen says in each state, from the server's own reply.
final class FlightActivityStateTests: XCTestCase {
    private let booked = StatusFixtures.flight
    /// 2:15 pm on the phone, whose clock is UTC here: before departure.
    private let before = AnswerFixtures.date("2026-11-20T07:15")

    private func state(_ name: String, _ more: [String: Any] = [:], lastExpected: Date? = nil, now: Date? = nil) throws -> FlightActivityState {
        let report = try XCTUnwrap(StatusFixtures.reports([StatusFixtures.status(name, more)])[12], "the status was not read")
        return FlightActivityStateBuilder(now: now ?? before, calendar: AnswerFixtures.phone).state(booked, report: report, lastExpected: lastExpected)
    }

    private func withoutStatus(lastExpected: Date? = nil) -> FlightActivityState {
        FlightActivityStateBuilder(now: before, calendar: AnswerFixtures.phone).state(booked, report: nil, lastExpected: lastExpected)
    }

    private func newYork(_ wall: String) -> Date { AnswerFixtures.date(wall, AnswerFixtures.newYork) }

    func testWithoutALiveStatusTheBookedTimesAreShownAndCalledThat() {
        let shown = withoutStatus()
        XCTAssertEqual(shown.times, "7:40 am MST to 1:05 pm EST, local times")
        XCTAssertEqual(shown.headline(at: before), .landsIn(booked.arrives))
        XCTAssertEqual(shown.source, "Booked times")
        XCTAssertNil(shown.badge)
        XCTAssertNil(shown.live)
        XCTAssertEqual(shown.staleDate(after: before), booked.arrives)
    }

    func testAnOnTimeFlightShowsItsStateItsGateAndWhenTheStatusWasFetched() throws {
        let shown = try state("scheduled")
        XCTAssertEqual(shown.badge, "On time")
        XCTAssertEqual(shown.live?.place, "Terminal B · Gate 22")
        XCTAssertEqual(shown.source, "as of 2:10 pm")
        XCTAssertEqual(shown.times, "7:40 am MST to 1:05 pm EST, local times")
        XCTAssertEqual(shown.headline(at: before), .landsIn(booked.arrives))
    }

    func testADelayedFlightShowsTheExpectedTimesAndCountsDownToTheExpectedArrival() throws {
        let shown = try state("delayed", ["dep_estimated": "2026-11-20T09:10", "arr_estimated": "2026-11-20T14:30"])
        XCTAssertEqual(shown.badge, "Delayed")
        XCTAssertEqual(shown.times, "9:10 am MST to 2:30 pm EST, local times")
        XCTAssertEqual(shown.departs, AnswerFixtures.date("2026-11-20T09:10"))
        XCTAssertEqual(shown.headline(at: before), .landsIn(newYork("2026-11-20T14:30")))
        XCTAssertEqual(shown.staleDate(after: before), newYork("2026-11-20T14:30"))
        XCTAssertEqual(shown.live?.place, "Terminal B · Gate 22")
    }

    func testADepartedFlightShowsWhenItLeftAndNoGate() throws {
        let shown = try state("departed", ["dep_estimated": "2026-11-20T07:50", "dep_actual": "2026-11-20T07:52", "arr_estimated": "2026-11-20T13:01"])
        XCTAssertEqual(shown.badge, "Departed")
        XCTAssertEqual(shown.times, "7:52 am MST to 1:01 pm EST, local times")
        XCTAssertNil(shown.live?.place)
        XCTAssertEqual(shown.headline(at: AnswerFixtures.date("2026-11-20T08:00")), .landsIn(newYork("2026-11-20T13:01")))
    }

    func testALandedFlightShowsWhereItArrivedAndItsBaggageClaim() throws {
        let shown = try state("landed", ["dep_actual": "2026-11-20T07:52", "arr_actual": "2026-11-20T12:58"])
        XCTAssertEqual(shown.headline(at: before), .words("Landed"))
        XCTAssertEqual(shown.live?.place, "Terminal 4 · Gate A7 · Baggage claim 6")
        XCTAssertEqual(shown.times, "7:52 am MST to 12:58 pm EST, local times")
        XCTAssertEqual(shown.source, "as of 2:10 pm")
        XCTAssertNil(shown.badge)
        XCTAssertNil(shown.staleDate(after: before))
        XCTAssertTrue(shown.isFinal)
    }

    func testACancelledOrDivertedFlightSaysSoBesideItsBookedTimes() throws {
        for (name, words) in [("cancelled", "Cancelled"), ("diverted", "Diverted")] {
            let shown = try state(name, ["dep_estimated": "2026-11-20T09:10", "arr_estimated": "2026-11-20T14:30"])
            XCTAssertEqual(shown.headline(at: before), .words(words))
            XCTAssertEqual(shown.headline(at: booked.arrives.addingTimeInterval(3600), stale: true), .words(words))
            XCTAssertEqual(shown.times, "Booked 7:40 am MST to 1:05 pm EST, local times")
            XCTAssertEqual(shown.source, "as of 2:10 pm")
            XCTAssertNil(shown.live?.place)
            XCTAssertNil(shown.badge)
            XCTAssertTrue(shown.isFinal)
        }
    }

    func testPastItsBookedArrivalAFlightIsDueAndNeverLanded() {
        let shown = withoutStatus()
        XCTAssertEqual(shown.headline(at: booked.arrives), .words("Due 1:05 pm"))
        XCTAssertEqual(shown.headline(at: booked.arrives.addingTimeInterval(-1), stale: true), .words("Due 1:05 pm"), "iOS says the arrival has passed")
        XCTAssertNil(shown.staleDate(after: booked.arrives))
        XCTAssertFalse(shown.isFinal)
    }

    func testPastItsExpectedArrivalALateFlightIsDueAndNeverLanded() throws {
        let shown = try state("departed", ["arr_estimated": "2026-11-20T15:10"])
        XCTAssertEqual(shown.headline(at: newYork("2026-11-20T14:00")), .landsIn(newYork("2026-11-20T15:10")))
        XCTAssertEqual(shown.headline(at: newYork("2026-11-20T15:10")), .words("Due 3:10 pm"))
        XCTAssertEqual(shown.headline(at: newYork("2026-11-20T16:00"), stale: true), .words("Due 3:10 pm"))
        XCTAssertEqual(shown.badge, "Departed")
    }

    func testALandingOnlyAPhoneSawSaysWhoSawItAndInventsNoLandingTime() throws {
        let shown = try state("landed", ["seen_by_phone": true])
        XCTAssertEqual(shown.headline(at: before), .words("Landed"))
        XCTAssertEqual(shown.badge, "Seen by a phone on this trip")
        XCTAssertEqual(shown.times, "Booked 7:40 am MST to 1:05 pm EST, local times")
        XCTAssertFalse(shown.isFinal, "a real status may still replace it")
    }

    func testAFailedReadFallsBackToTheBookedTimesAndRemembersTheLateArrival() {
        let late = newYork("2026-11-20T18:00")
        let shown = withoutStatus(lastExpected: late)
        XCTAssertEqual(shown.times, "7:40 am MST to 1:05 pm EST, local times")
        XCTAssertEqual(shown.source, "Booked times")
        XCTAssertEqual(shown.expected, late)
        XCTAssertNil(shown.live)
    }

    func testALateDepartureWithNoNewArrivalIsGivenTheBookedLength() throws {
        let shown = try state("delayed", ["dep_estimated": "2026-11-20T12:00"])
        XCTAssertEqual(shown.arrives, AnswerFixtures.date("2026-11-20T15:25"))
        XCTAssertEqual(shown.times, "12:00 pm MST to 5:25 pm EST, local times")
    }

    func testAStatusFromAnotherDaySaysWhichDay() throws {
        XCTAssertEqual(try state("scheduled", ["fetched_at": "2026-11-19T09:05:00+00:00"]).source, "as of 9:05 am, Nov 19")
    }

    func testMissingAndBlankPlacesAreLeftOut() throws {
        XCTAssertEqual(try state("scheduled", ["dep_terminal": NSNull()]).live?.place, "Gate 22")
        XCTAssertNil(try state("scheduled", ["dep_terminal": "  ", "dep_gate": NSNull()]).live?.place)
        XCTAssertEqual(try state("landed", ["arr_terminal": NSNull(), "arr_gate": NSNull()]).live?.place, "Baggage claim 6")
    }

    func testTheContentStateStaysUnderFourKilobytesWhateverTheServerSends() throws {
        let long = String(repeating: "👩‍👩‍👧‍👦", count: 5000)
        for name in ["scheduled", "delayed", "departed", "landed", "cancelled", "diverted"] {
            let shown = try state(name, ["dep_terminal": long, "dep_gate": long, "arr_terminal": long, "arr_gate": long, "arr_baggage": long],
                                  lastExpected: before)
            XCTAssertLessThan(try JSONEncoder().encode(shown).count, 1024, name)
            if #available(iOS 16.2, *) {
                let whole = try JSONEncoder().encode(shown).count + JSONEncoder().encode(FlightActivityAttributes(booked)).count
                XCTAssertLessThan(whole, 4096, name)
            }
        }
    }

    func testAnActivityAnOlderAppStartedStillReads() throws {
        let old = Data(#"{"departs":1000,"arrives":5000,"departTime":"7:40 am","arriveTime":"1:05 pm","departZone":"MST","arriveZone":"EST"}"#.utf8)
        let shown = try JSONDecoder().decode(FlightActivityState.self, from: old)
        XCTAssertNil(shown.live)
        XCTAssertEqual(shown.source, "Booked times")
    }

    func testTheLockScreenHoldsNoCodeSeatLoyaltyNumberOrTraveller() throws {
        let shown = try state("landed", ["confirmation": "CANARYCONF", "seat": "CANARYSEAT", "traveler": "CANARYTRAVELLER"])
        var fields = Set(Mirror(reflecting: shown).children.compactMap { $0.label })
        XCTAssertEqual(fields, ["departs", "arrives", "departTime", "arriveTime", "departZone", "arriveZone", "live", "lastExpected"])
        fields = Set(Mirror(reflecting: try XCTUnwrap(shown.live)).children.compactMap { $0.label })
        XCTAssertEqual(fields, ["state", "asOf", "place", "seenByPhone", "bookedTimes"])
        let text = String(decoding: try JSONEncoder().encode(shown), as: UTF8.self)
        for canary in AnswerFixtures.canaries { XCTAssertFalse(text.contains(canary), canary) }
    }
}

final class FlightStatusReaderTests: XCTestCase {
    private let home = StatusFixtures.home

    private final class Sent: @unchecked Sendable {
        private let lock = NSLock()
        private var seen: [URLRequest] = []
        var requests: [URLRequest] { lock.withLock { seen } }
        func add(_ request: URLRequest) { lock.withLock { seen.append(request) } }
    }

    private func reader(_ sent: Sent, status: Int = 200, body: Data) -> LiveFlightStatusReader {
        LiveFlightStatusReader(bearer: { "wpa_token" }, send: { request in
            sent.add(request)
            return (body, HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
        })
    }

    func testTheOneRequestIsAGetToThePersonsOwnServerWithNoBody() async throws {
        let sent = Sent()
        let reports = await reader(sent, body: StatusFixtures.reply([StatusFixtures.status("delayed")])).read(server: home)
        XCTAssertEqual(reports?[12]?.state, .delayed)
        XCTAssertEqual(sent.requests.count, 1)
        let request = try XCTUnwrap(sent.requests.first)
        XCTAssertEqual(request.httpMethod, "GET")
        XCTAssertEqual(request.url?.absoluteString, "https://waypoint.example.com/api/flight-status")
        XCTAssertNil(request.httpBody)
        XCTAssertNil(request.httpBodyStream)
        XCTAssertEqual(request.allHTTPHeaderFields, ["X-Waypoint": "1", "Authorization": "Bearer wpa_token"])
        XCTAssertNil(LiveFlightStatusReader.request(server: home, bearer: nil).allHTTPHeaderFields?["Authorization"])
    }

    func testAFailedRequestSaysNothing() async {
        let body = StatusFixtures.reply([StatusFixtures.status("delayed")])
        for status in [404, 500, 503] {
            let reports = await reader(Sent(), status: status, body: body).read(server: home)
            XCTAssertEqual(reports, [:], "\(status)")
        }
        let offline = await LiveFlightStatusReader(bearer: { nil }, send: { _ in throw ServerError.offline("no connection") }).read(server: home)
        XCTAssertEqual(offline, [:])
    }

    func testARefusedSignInIsToldFromAFailedRequest() async {
        let body = StatusFixtures.reply([StatusFixtures.status("delayed")])
        for status in [401, 403] {
            let reports = await reader(Sent(), status: status, body: body).read(server: home)
            XCTAssertNil(reports, "\(status)")
        }
        let signedOut = await LiveFlightStatusReader(bearer: { throw ServerError.signedOut }, send: { _ in throw ServerError.notWaypoint }).read(server: home)
        XCTAssertNil(signedOut)
    }

    func testAServerThatTakesTooLongSaysNothing() async {
        let slow = LiveFlightStatusReader(bearer: { nil }, send: { request in
            try await Task.sleep(nanoseconds: 60_000_000_000)
            return (Data(), HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
        }, patience: 50_000_000)
        let reports = await slow.read(server: home)
        XCTAssertEqual(reports, [:])
    }

    func testLiveStatusOffOrAnUnreadableReplySaysNothing() {
        XCTAssertEqual(LiveFlightStatusReader.reports(StatusFixtures.reply([], enabled: false), status: 200), [:])
        XCTAssertEqual(LiveFlightStatusReader.reports(Data("<html/>".utf8), status: 200), [:])
        XCTAssertEqual(LiveFlightStatusReader.reports(Data(), status: 200), [:])
    }

    func testAStatusThatCantBeReadIsSkippedAndTheOthersKept() {
        let statuses = [StatusFixtures.status("holding", id: 1), StatusFixtures.status("scheduled", id: 2, ["fetched_at": NSNull()]),
                        StatusFixtures.status("departed", id: 3)]
        XCTAssertEqual(Set(StatusFixtures.reports(statuses).keys), [3])
    }
}

/// The saved trips, the switch, the server's reply and the Lock Screen together.
final class FlightActivityPublisherTests: XCTestCase {
    private var root: URL!
    private var suite: String!
    private var defaults: UserDefaults!
    private let home = StatusFixtures.home
    private let clock = ArrivalClock(AnswerFixtures.date("2026-11-20T07:15"))
    private let statuses = FakeFlightStatuses()

    override func setUp() {
        super.setUp()
        root = FileManager.default.temporaryDirectory.appendingPathComponent("flight-activity-\(UUID().uuidString)", isDirectory: true)
        suite = "flight-activity-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: root)
        defaults.removePersistentDomain(forName: suite)
        super.tearDown()
    }

    private func makePublisher(_ activities: FakeFlightActivities) throws -> WidgetFlightPublisher {
        let group = root.appendingPathComponent("group", isDirectory: true)
        try FileManager.default.createDirectory(at: group, withIntermediateDirectories: true)
        let store = TripFixtures.store(at: root.appendingPathComponent("trips"), now: clock.date)
        let booked = [AnswerFixtures.flight(12, "2026-11-20T07:40", "2026-11-20T13:05", to: "JFK", endZone: AnswerFixtures.newYork)]
        try store.save(AnswerFixtures.reply([AnswerFixtures.trip(4, "Trip", booked)]), version: 1, for: home)
        return WidgetFlightPublisher(
            currentServer: { [home] in home }, settings: OfflineSettings(defaults: defaults), store: store, snapshots: WidgetSnapshotStore(directory: group),
            now: { [clock] in clock.date }, calendar: AnswerFixtures.phone, reloadWidgets: {}, activitySettings: FlightActivitySettings(defaults: defaults),
            statuses: statuses, activities: activities)
    }

    private func eventually(_ condition: () -> Bool) async -> Bool {
        for _ in 0..<200 {
            if condition() { return true }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return condition()
    }

    func testTheLiveStatusReachesTheActivityOfItsOwnBooking() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        statuses.say(StatusFixtures.reports([StatusFixtures.status("cancelled", id: 99), StatusFixtures.status("delayed", ["arr_estimated": "2026-11-20T14:30"])]))
        await publisher.refresh()
        XCTAssertEqual(activities.running, [12])
        XCTAssertEqual(activities.onScreen.first?.state.badge, "Delayed")
        XCTAssertEqual(activities.onScreen.first?.state.arriveTime, "2:30 pm")
        XCTAssertEqual(statuses.asked, [home])
    }

    func testAFailedReadStartsTheActivityWithTheBookedTimes() async throws {
        let activities = FakeFlightActivities()
        try await makePublisher(activities).refresh()
        XCTAssertEqual(activities.running, [12])
        XCTAssertEqual(activities.onScreen.first?.state.source, "Booked times")
        XCTAssertEqual(activities.onScreen.first?.state.arriveTime, "1:05 pm")
    }

    func testTheServerIsAskedOnlyWhileAFlightIsInsideTheWindow() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        clock.date = AnswerFixtures.date("2026-11-20T04:39")
        await publisher.refresh()
        XCTAssertEqual(statuses.asked, [])
        XCTAssertEqual(activities.onScreen, [])
        clock.date = AnswerFixtures.date("2026-11-20T04:40")
        await publisher.refresh()
        XCTAssertEqual(statuses.asked.count, 1)
        XCTAssertEqual(activities.running, [12])
    }

    func testALateFlightKeepsItsActivityPastItsBookedArrivalThroughAFailedRead() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        statuses.say(StatusFixtures.reports([StatusFixtures.status("departed", ["arr_estimated": "2026-11-20T22:00"])]))
        await publisher.refresh()
        clock.date = AnswerFixtures.date("2026-11-20T21:30", AnswerFixtures.newYork)
        statuses.say([:])
        await publisher.refresh()
        XCTAssertEqual(activities.running, [12])
        XCTAssertEqual(activities.onScreen.first?.state.headline(at: clock.date), .words("Due 1:05 pm"))
        statuses.say(StatusFixtures.reports([StatusFixtures.status("landed", ["arr_actual": "2026-11-20T21:20"])]))
        await publisher.refresh()
        XCTAssertEqual(activities.running, [])
        XCTAssertEqual(activities.onScreen.map(\.ended), [true])
        XCTAssertEqual(activities.onScreen.first?.state.headline(at: clock.date), .words("Landed"))
        let asked = statuses.asked.count
        await publisher.refresh()
        XCTAssertEqual(statuses.asked.count, asked, "a flight shown as landed is not asked about again")
    }

    func testALongDelayIsFoundWithNoActivityRunning() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        clock.date = AnswerFixtures.date("2026-11-20T20:00", AnswerFixtures.newYork)
        statuses.say(StatusFixtures.reports([StatusFixtures.status("departed", ["arr_estimated": "2026-11-20T22:00"])]))
        await publisher.refresh()
        XCTAssertEqual(statuses.asked.count, 1)
        XCTAssertEqual(activities.running, [12])
        XCTAssertEqual(activities.onScreen.first?.state.arriveTime, "10:00 pm")
    }

    func testAPastFlightWithNoLiveStatusStartsNothing() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        clock.date = AnswerFixtures.date("2026-11-20T20:00", AnswerFixtures.newYork)
        await publisher.refresh()
        statuses.say(StatusFixtures.reports([StatusFixtures.status("landed", ["arr_actual": "2026-11-20T13:00"])]))
        await publisher.refresh()
        XCTAssertEqual(activities.onScreen, [])
    }

    func testARefusedSignInEndsTheActivityAndRemovesTheSavedTrips() async throws {
        let activities = FakeFlightActivities()
        var publisher = try makePublisher(activities)
        let store = publisher.store
        publisher.refused = { try? store.purgeAll() }
        await publisher.refresh()
        XCTAssertEqual(activities.running, [12])
        XCTAssertNotNil(store.load(server: home))
        statuses.say(nil)
        await publisher.refresh()
        XCTAssertEqual(activities.onScreen, [])
        XCTAssertNil(store.load(server: home))
    }

    func testTheSwitchIsOnUntilItIsTurnedOff() {
        let settings = FlightActivitySettings(defaults: defaults)
        XCTAssertTrue(settings.isOn)
        settings.set(false)
        XCTAssertFalse(FlightActivitySettings(defaults: defaults).isOn)
    }

    func testTurningTheSwitchOffEndsTheActivityAtOnceAndStartsNoMore() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        await publisher.refresh()
        XCTAssertEqual(activities.running, [12])
        let asked = statuses.asked.count
        await publisher.setFlightOnLockScreen(false)
        XCTAssertEqual(activities.onScreen, [])
        XCTAssertEqual(publisher.flightOnLockScreen, false)
        await publisher.refresh()
        XCTAssertEqual(activities.onScreen, [])
        XCTAssertEqual(statuses.asked.count, asked, "the server is not asked with the switch off")
        guard case .snapshot(let snapshot) = publisher.snapshots.read() else { return XCTFail("the Home Screen widget lost its flights") }
        XCTAssertEqual(snapshot.flights.map(\.id), [12])
        await publisher.setFlightOnLockScreen(true)
        XCTAssertEqual(publisher.flightOnLockScreen, true)
        let back = await eventually { activities.running == [12] }
        XCTAssertTrue(back)
    }

    func testTurningTheSwitchOffWhileTheServerIsAskedStartsNothing() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        statuses.meanwhile { await publisher.setFlightOnLockScreen(false) }
        await publisher.refresh()
        XCTAssertEqual(statuses.asked.count, 1)
        XCTAssertEqual(activities.onScreen, [])
    }

    func testSigningOutWhileTheServerIsAskedStartsNothing() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        statuses.meanwhile {
            try? publisher.store.purgeAll()
            await publisher.refresh()
        }
        await publisher.refresh()
        XCTAssertEqual(statuses.asked.count, 1)
        XCTAssertEqual(activities.onScreen, [])
    }

    func testWithLiveActivitiesOffOnThePhoneTheServerIsNotAsked() async throws {
        let activities = FakeFlightActivities(allowed: false)
        try await makePublisher(activities).refresh()
        XCTAssertEqual(statuses.asked, [])
        XCTAssertEqual(activities.onScreen, [])
    }

    func testAPhoneWithoutLiveActivitiesHasNoSwitch() throws {
        XCTAssertNil(try makePublisher(FakeFlightActivities(supported: false, allowed: false)).flightOnLockScreen)
    }

    func testNoLiveDetailReachesTheWidgetsFileOrTheSavedTrips() async throws {
        let activities = FakeFlightActivities()
        let publisher = try makePublisher(activities)
        let canaries = StatusFixtures.canaries
        let details: [String: Any] = ["dep_terminal": canaries[0], "dep_gate": canaries[1], "arr_terminal": canaries[2], "arr_gate": canaries[3],
                                      "arr_baggage": canaries[4], "dep_estimated": "2026-11-20T09:13", "arr_estimated": "2026-11-20T14:37"]
        let saved = try XCTUnwrap(publisher.store.load(server: home)).json
        for state in ["delayed", "landed"] {
            statuses.say(StatusFixtures.reports([StatusFixtures.status(state, details)]))
            await publisher.refresh()
            let place = try XCTUnwrap(activities.onScreen.first?.state.live?.place)
            XCTAssertTrue(canaries.contains { place.contains($0) }, "the activity shows none of it, so this would pass by itself")
        }
        XCTAssertEqual(publisher.store.load(server: home)?.json, saved)
        let files = try XCTUnwrap(FileManager.default.enumerator(at: root, includingPropertiesForKeys: [.isRegularFileKey])).compactMap { $0 as? URL }
            .filter { (try? $0.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true }
        XCTAssertGreaterThanOrEqual(files.count, 2)
        for file in files {
            let text = String(decoding: try Data(contentsOf: file), as: UTF8.self)
            for canary in canaries + ["09:13", "9:13 am", "14:37", "2:37 pm", "as of", "Delayed"] {
                XCTAssertFalse(text.contains(canary), "\(file.lastPathComponent) holds \(canary)")
            }
        }
    }
}
