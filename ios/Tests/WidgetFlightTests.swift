import XCTest
@testable import Waypoint

private func flight(_ id: Int, departs: Date, arrives: Date, trip: Int = 1) -> WidgetFlight {
    WidgetFlight(id: id, tripId: trip, flightNumber: "EA \(id)", fromCode: "DEN", toCode: "JFK", fromCity: "Denver", toCity: "New York",
                 departs: departs, arrives: arrives, departTime: "7:40 am", arriveTime: "1:05 pm", departZone: "MST", arriveZone: "EST")
}

private let base = AnswerFixtures.date("2026-11-20T12:00")

private func at(_ hours: Double) -> Date { base.addingTimeInterval(hours * 3600) }

final class FlightTimelineTests: XCTestCase {
    func testTheNextFlightToLeaveIsShownBeforeDeparture() {
        let later = flight(2, departs: at(30), arrives: at(34))
        let sooner = flight(1, departs: at(5), arrives: at(9))
        XCTAssertEqual(FlightTimeline.current([later, sooner], at: base), .upcoming(sooner))
    }

    func testAFlightIsInTheAirFromDepartureUntilArrival() {
        let one = flight(1, departs: at(1), arrives: at(4))
        XCTAssertEqual(FlightTimeline.current([one], at: at(1)), .inFlight(one))
        XCTAssertEqual(FlightTimeline.current([one], at: at(3.99)), .inFlight(one))
        XCTAssertEqual(FlightTimeline.current([one], at: at(4)), .noFlight)
    }

    func testALandedFlightGivesWayToTheNextOne() {
        let one = flight(1, departs: at(1), arrives: at(4))
        let two = flight(2, departs: at(10), arrives: at(12))
        XCTAssertEqual(FlightTimeline.current([one, two], at: at(5)), .upcoming(two))
    }

    func testNoFlightsIsNoUpcomingFlight() {
        XCTAssertEqual(FlightTimeline.current([], at: base), .noFlight)
    }

    func testEachReadingMapsToItsContent() {
        let one = flight(1, departs: at(1), arrives: at(4))
        XCTAssertEqual(FlightTimeline.content(.snapshot(WidgetSnapshot(savedAt: base, flights: [one])), at: base), .upcoming(one))
        XCTAssertEqual(FlightTimeline.content(.empty, at: base), .nothingSaved)
        XCTAssertEqual(FlightTimeline.content(.locked, at: base), .locked)
        XCTAssertEqual(FlightTimeline.content(.unreadable, at: base), .unreadable)
    }

    func testThePlanTurnsAtEachDepartureAndArrival() {
        let one = flight(1, departs: at(1), arrives: at(4))
        let two = flight(2, departs: at(10), arrives: at(12))
        let plan = FlightTimeline.plan(.snapshot(WidgetSnapshot(savedAt: base, flights: [two, one])), at: base)
        XCTAssertEqual(plan.entries.map(\.date), [base, at(1), at(4), at(10), at(12)])
        XCTAssertEqual(plan.entries.map(\.content), [.upcoming(one), .inFlight(one), .upcoming(two), .inFlight(two), .noFlight])
        XCTAssertEqual(plan.reloadAt, at(12))
    }

    func testThePlanSkipsMomentsThatHavePassedAndIsCapped() {
        let flights = (1...10).map { flight($0, departs: at(Double($0) * 10), arrives: at(Double($0) * 10 + 2)) }
        let plan = FlightTimeline.plan(.snapshot(WidgetSnapshot(savedAt: base, flights: flights)), at: at(15))
        XCTAssertEqual(plan.entries.count, FlightTimeline.maxEntries)
        XCTAssertEqual(plan.entries.first?.date, at(15))
        XCTAssertTrue(plan.entries.dropFirst().allSatisfy { $0.date > at(15) })
        XCTAssertEqual(plan.reloadAt, plan.entries.last?.date)
    }

    func testAPlanWithNothingAheadAsksAgainLater() {
        let past = flight(1, departs: at(-5), arrives: at(-2))
        let plan = FlightTimeline.plan(.snapshot(WidgetSnapshot(savedAt: base, flights: [past])), at: base)
        XCTAssertEqual(plan.entries.map(\.content), [.noFlight])
        XCTAssertEqual(plan.reloadAt, base.addingTimeInterval(FlightTimeline.emptyReload))
    }

    func testALockedPhoneShowsTheLockedEntryAndTriesAgainSoon() {
        let plan = FlightTimeline.plan(.locked, at: base)
        XCTAssertEqual(plan.entries, [FlightTimelineEntry(date: base, content: .locked)])
        XCTAssertEqual(plan.reloadAt, base.addingTimeInterval(FlightTimeline.lockedReload))
        XCTAssertEqual(FlightTimeline.plan(.unreadable, at: base).reloadAt, base.addingTimeInterval(FlightTimeline.lockedReload))
        XCTAssertEqual(FlightTimeline.plan(.empty, at: base).entries.map(\.content), [.nothingSaved])
    }
}

private func candidate(_ flight: WidgetFlight, _ state: FlightLiveState? = nil, arrives: Date? = nil, seenByPhone: Bool = false) -> FlightActivityCandidate {
    var shown = FlightActivityState(booked: flight)
    if let state {
        let expected = arrives ?? flight.arrives
        shown = FlightActivityState(departs: flight.departs, arrives: expected, departTime: flight.departTime, arriveTime: flight.arriveTime,
                                    departZone: flight.departZone, arriveZone: flight.arriveZone,
                                    live: FlightLiveDetail(state: state, asOf: "2:10 pm", place: nil, seenByPhone: seenByPhone, bookedTimes: false),
                                    lastExpected: expected)
    }
    return FlightActivityCandidate(flight: flight, state: shown)
}

private func running(_ candidate: FlightActivityCandidate) -> FlightActivityShown {
    FlightActivityShown(flightId: candidate.flight.id, ended: false, state: candidate.state)
}

private func ended(_ candidate: FlightActivityCandidate) -> FlightActivityShown {
    FlightActivityShown(flightId: candidate.flight.id, ended: true, state: candidate.state)
}

/// What the app would do: only the flights inside the window are candidates, as in `WidgetFlightPublisher`.
private func decide(_ candidates: [FlightActivityCandidate], shown: [FlightActivityShown] = [], at now: Date) -> FlightActivityPlan.Decision {
    let flights = candidates.map(\.flight)
    let near = Set(FlightActivityPlan.window(flights, shown: shown, at: now).map(\.id))
    return FlightActivityPlan.decide(candidates.filter { near.contains($0.flight.id) }, of: flights, shown: shown, at: now)
}

final class FlightActivityPlanTests: XCTestCase {
    func testNoActivityBeforeTheLeadWindow() {
        let one = candidate(flight(1, departs: at(4), arrives: at(8)))
        XCTAssertEqual(FlightActivityPlan.window([one.flight], shown: [], at: base), [])
        XCTAssertEqual(decide([one], at: base), .init())
    }

    func testStartsInTheLeadWindowAndWhileInTheAir() {
        let one = candidate(flight(1, departs: at(2), arrives: at(6)))
        XCTAssertEqual(decide([one], at: base), .init(start: one))
        XCTAssertEqual(decide([one], at: at(3)), .init(start: one))
    }

    func testARunningActivityIsUpdatedNotStartedAgain() {
        let one = candidate(flight(1, departs: at(2), arrives: at(6)))
        XCTAssertEqual(decide([one], shown: [running(one)], at: base), .init(update: one))
    }

    func testALandedFlightsActivityEndsAndTheNextOneStarts() {
        let one = candidate(flight(1, departs: at(-5), arrives: at(-1)), .landed)
        let two = candidate(flight(2, departs: at(1), arrives: at(3)))
        XCTAssertEqual(decide([one, two], shown: [running(one)], at: base), .init(start: two, finish: [one]))
    }

    func testWithNoFlightsEveryActivityEnds() {
        let one = candidate(flight(1, departs: at(2), arrives: at(6)))
        let two = candidate(flight(2, departs: at(3), arrives: at(6)))
        XCTAssertEqual(decide([], shown: [running(one), ended(two)], at: base), .init(end: [1, 2]))
        XCTAssertEqual(FlightActivityPlan.endAll([ended(two), running(one)]), .init(end: [1, 2]))
    }

    func testALateFlightIsNeitherEndedNorReplacedAtItsBookedArrival() {
        let late = candidate(flight(1, departs: at(-4), arrives: at(-1)), .departed, arrives: at(2))
        let next = candidate(flight(2, departs: at(1), arrives: at(5)))
        XCTAssertEqual(decide([late, next], shown: [running(late)], at: base), .init(update: late))
        XCTAssertEqual(decide([late], at: base), .init(start: late))
    }

    func testAFlightStaysUntilSixHoursAfterItsExpectedArrival() {
        let late = candidate(flight(1, departs: at(-4), arrives: at(-1)), .delayed, arrives: at(2))
        XCTAssertEqual(decide([late], shown: [running(late)], at: at(7.9)), .init(update: late))
        XCTAssertEqual(decide([late], shown: [running(late)], at: at(8)), .init(end: [1]))
    }

    func testWithNoExpectedArrivalKnownAFlightIsAskedAboutAsLateAsItCanBe() {
        let one = candidate(flight(1, departs: at(-4), arrives: at(-1)))
        XCTAssertEqual(FlightActivityPlan.window([one.flight], shown: [], at: at(28.9)), [one.flight])
        XCTAssertEqual(FlightActivityPlan.window([one.flight], shown: [], at: at(29)), [])
        let late = candidate(one.flight, .departed, arrives: at(9))
        XCTAssertEqual(decide([late], at: at(8)), .init(start: late))
        XCTAssertEqual(decide([one], at: at(8)), .init())
    }

    func testWithBookedTimesOnlyARunningActivityStaysPastTheBookedArrivalAndNoneStarts() {
        let one = candidate(flight(1, departs: at(-4), arrives: at(-1)))
        XCTAssertEqual(decide([one], shown: [running(one)], at: base), .init(update: one))
        XCTAssertEqual(decide([one], at: base), .init())
        XCTAssertEqual(decide([one], shown: [running(one)], at: at(5)), .init(end: [1]))
    }

    func testWithBookedTimesOnlyAPastFlightGivesWayToTheNext() {
        let one = candidate(flight(1, departs: at(-4), arrives: at(-1)))
        let next = candidate(flight(2, departs: at(1), arrives: at(5)))
        XCTAssertEqual(decide([one, next], shown: [running(one)], at: base), .init(start: next, end: [1]))
    }

    func testAFinalStatusIsShownAndThenLeftToTheSystem() {
        for state in [FlightLiveState.landed, .cancelled, .diverted] {
            let over = candidate(flight(1, departs: at(-4), arrives: at(1)), state)
            XCTAssertEqual(decide([over], shown: [running(over)], at: base), .init(finish: [over]), state.rawValue)
            XCTAssertEqual(decide([over], shown: [ended(over)], at: base), .init(), state.rawValue)
            XCTAssertEqual(decide([over], at: base), .init(), state.rawValue)
        }
    }

    func testAFlightShownAsLandedIsNotAskedAboutAgain() {
        let one = flight(1, departs: at(-4), arrives: at(-1))
        XCTAssertEqual(FlightActivityPlan.window([one], shown: [ended(candidate(one, .landed))], at: base), [])
        XCTAssertEqual(FlightActivityPlan.window([one], shown: [ended(candidate(one, .cancelled))], at: base), [one])
    }

    func testAReinstatedFlightTakesTheCancelledOnesPlace() {
        let one = flight(1, departs: at(1), arrives: at(4))
        XCTAssertEqual(decide([candidate(one, .scheduled)], shown: [ended(candidate(one, .cancelled))], at: base),
                       .init(start: candidate(one, .scheduled), end: [1]))
        XCTAssertEqual(decide([candidate(one)], shown: [ended(candidate(one, .cancelled))], at: base), .init(), "a failed read says nothing new")
    }

    func testALandingOnlyAPhoneSawKeepsRunningUntilTheNextFlight() {
        let seen = candidate(flight(1, departs: at(-4), arrives: at(-1)), .landed, seenByPhone: true)
        let next = candidate(flight(2, departs: at(1), arrives: at(5)))
        XCTAssertEqual(decide([seen], shown: [running(seen)], at: base), .init(update: seen))
        XCTAssertEqual(decide([seen], at: base), .init())
        XCTAssertEqual(decide([seen, next], shown: [running(seen)], at: base), .init(start: next, finish: [seen]))
    }
}

final class WidgetSnapshotBuilderTests: XCTestCase {
    private let builder = WidgetSnapshotBuilder(now: AnswerFixtures.date("2026-11-18T05:00"), calendar: AnswerFixtures.phone)

    private func copy(_ bookings: [SavedBooking], cities: [String: String] = ["DEN": "Denver", "JFK": "New York"]) -> SavedCopy {
        SavedCopy(savedAt: AnswerFixtures.date("2026-11-18T03:00"), trips: [SavedTrip(id: 7, name: "Trip", cities: cities, bookings: bookings)])
    }

    private func booking(_ id: Int, kind: String = "flight", status: String = "confirmed", _ start: String, _ end: String,
                         endZone: String = AnswerFixtures.newYork, from: String? = "DEN", to: String? = "JFK", untimed: Bool = false) -> SavedBooking {
        SavedBooking(id: id, kind: kind, status: status, startLocal: start, startZone: AnswerFixtures.denver, endLocal: end, endZone: endZone,
                     origin: from, destination: to, flightNumber: "EA \(id)", timeUnknown: untimed)
    }

    func testAFlightKeepsItsRouteNumberAndWallClockTimesInEachZone() throws {
        let snapshot = builder.build(copy([booking(12, "2026-11-20T07:40", "2026-11-20T13:05")]))
        let flight = try XCTUnwrap(snapshot.flights.first)
        XCTAssertEqual([flight.id, flight.tripId], [12, 7])
        XCTAssertEqual([flight.fromCode, flight.toCode, flight.fromCity ?? "", flight.toCity ?? "", flight.flightNumber ?? ""],
                       ["DEN", "JFK", "Denver", "New York", "EA 12"])
        XCTAssertEqual([flight.departTime, flight.arriveTime, flight.departZone, flight.arriveZone], ["7:40 am", "1:05 pm", "MST", "EST"])
        XCTAssertEqual(flight.departs, AnswerFixtures.date("2026-11-20T07:40", AnswerFixtures.denver))
        XCTAssertEqual(flight.arrives, AnswerFixtures.date("2026-11-20T13:05", AnswerFixtures.newYork))
        XCTAssertEqual(flight.page, "#trip/7/flight/12")
        XCTAssertEqual(snapshot.version, WidgetSnapshot.currentVersion)
    }

    func testLeavesOutWhatIsNotAFlightStillToCome() {
        let flights = builder.build(copy([
            booking(1, kind: "hotel", "2026-11-20T15:00", "2026-11-22T11:00"),
            booking(2, status: "cancelled", "2026-11-20T07:40", "2026-11-20T13:05"),
            booking(3, "2026-11-20T07:40", "2026-11-20T13:05", untimed: true),
            booking(4, "2026-11-17T07:40", "2026-11-17T13:05"),
            booking(5, "2026-11-20T07:40", "2026-11-20T13:05", from: nil),
            booking(6, "not a time", "2026-11-20T13:05"),
            booking(7, "2026-11-20T07:40", "2026-11-20T07:00", endZone: AnswerFixtures.denver),
            booking(8, "2026-11-20T07:40", "2026-11-20T13:05")
        ])).flights
        XCTAssertEqual(flights.map(\.id), [8])
    }

    func testAFlightUnderWayIsKeptAndTheListIsSoonestFirstAndCapped() {
        let under = booking(1, "2026-11-17T20:00", "2026-11-18T08:00", endZone: AnswerFixtures.denver)
        let many = (2...12).map { booking($0, "2026-11-\(10 + $0)T07:40", "2026-11-\(10 + $0)T13:05") }
        let flights = builder.build(copy(Array(many.reversed()) + [under])).flights
        XCTAssertEqual(flights.count, WidgetSnapshotBuilder.maxFlights)
        XCTAssertEqual(flights.first?.id, 1)
        XCTAssertEqual(flights.map(\.departs), flights.map(\.departs).sorted())
    }

    func testTheSnapshotNeverHoldsAPrivateValue() throws {
        let store = TripFixtures.store(at: FileManager.default.temporaryDirectory.appendingPathComponent("widget-\(UUID().uuidString)", isDirectory: true),
                                       now: AnswerFixtures.date("2026-11-18T03:00"))
        let home = URL(string: "https://waypoint.example.com")!
        try store.save(AnswerFixtures.reply([AnswerFixtures.trip(4, "Trip", [AnswerFixtures.flight(12, "2026-11-20T07:40", "2026-11-20T08:45")])]),
                       version: 1, for: home)
        guard case .copy(let copy) = SavedTripsReader.read(store, server: home) else { return XCTFail("the saved copy was not read") }
        let data = try JSONEncoder().encode(builder.build(copy))
        let text = String(decoding: data, as: UTF8.self)
        XCTAssertTrue(text.contains("EA 214"))
        for canary in AnswerFixtures.canaries { XCTAssertFalse(text.contains(canary), canary) }
        XCTAssertFalse(text.contains("Trip"))
        let keys = Set(Mirror(reflecting: try XCTUnwrap(builder.build(copy).flights.first)).children.compactMap { $0.label })
        XCTAssertEqual(keys, ["id", "tripId", "flightNumber", "fromCode", "toCode", "fromCity", "toCity", "departs", "arrives", "departTime",
                              "arriveTime", "departZone", "arriveZone"])
    }
}

final class WidgetSnapshotStoreTests: XCTestCase {
    private var directory: URL!
    private var store: WidgetSnapshotStore!
    private let snapshot = WidgetSnapshot(savedAt: base, flights: [flight(1, departs: at(1), arrives: at(4))])

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory.appendingPathComponent("widget-store-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        store = WidgetSnapshotStore(directory: directory)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: directory)
    }

    func testWritesAndReadsBack() throws {
        XCTAssertEqual(store.read(), .empty)
        try store.write(snapshot)
        XCTAssertEqual(store.read(), .snapshot(snapshot))
    }

    func testClearRemovesTheFile() throws {
        try store.write(snapshot)
        store.clear()
        XCTAssertEqual(store.read(), .empty)
        store.clear()
    }

    func testAnUnreadableOrNewerFileIsUnreadable() throws {
        let file = directory.appendingPathComponent(WidgetSnapshotStore.fileName)
        try Data("not json".utf8).write(to: file)
        XCTAssertEqual(store.read(), .unreadable)
        let newer = try JSONEncoder().encode(snapshot)
        try Data(String(decoding: newer, as: UTF8.self).replacingOccurrences(of: "\"version\":1", with: "\"version\":2").utf8).write(to: file)
        XCTAssertEqual(store.read(), .unreadable)
    }

    func testWithoutAnAppGroupNothingIsWrittenAndEveryReadIsEmpty() throws {
        let none = WidgetSnapshotStore(directory: nil)
        try none.write(snapshot)
        XCTAssertEqual(none.read(), .empty)
        none.clear()
    }

    func testTheFileIsProtectedUntilTheNextUnlock() throws {
        try store.write(snapshot)
        let attributes = try FileManager.default.attributesOfItem(atPath: directory.appendingPathComponent(WidgetSnapshotStore.fileName).path)
        #if targetEnvironment(simulator)
        throw XCTSkip("The simulator doesn't apply file protection.")
        #else
        XCTAssertEqual(attributes[.protectionKey] as? FileProtectionType, .complete)
        #endif
    }

    func testARefusedReadIsTheLockedPhone() {
        XCTAssertTrue(WidgetSnapshotStore.refusesToRead(NSError(domain: NSCocoaErrorDomain, code: NSFileReadNoPermissionError)))
        XCTAssertTrue(WidgetSnapshotStore.refusesToRead(NSError(domain: NSPOSIXErrorDomain, code: Int(EPERM))))
        let wrapped = NSError(domain: NSCocoaErrorDomain, code: NSFileReadUnknownError,
                              userInfo: [NSUnderlyingErrorKey: NSError(domain: NSPOSIXErrorDomain, code: Int(EACCES))])
        XCTAssertTrue(WidgetSnapshotStore.refusesToRead(wrapped))
        XCTAssertFalse(WidgetSnapshotStore.refusesToRead(NSError(domain: NSCocoaErrorDomain, code: NSFileReadCorruptFileError)))
    }
}

final class WidgetLinkTests: XCTestCase {
    func testALinkRoundTripsToItsPage() throws {
        for page in ["#trip/3/flight/12", "#trip/3"] {
            let url = try XCTUnwrap(WidgetLink.url(for: page))
            XCTAssertEqual(WidgetLink.page(from: url), page)
        }
    }

    func testOnlyKnownPagesAndTheOpenAddressAreTaken() throws {
        XCTAssertNil(WidgetLink.page(from: URL(string: "waypoint://open?page=%23trip/3/../x")!))
        XCTAssertNil(WidgetLink.page(from: URL(string: "waypoint://open?page=javascript:alert(1)")!))
        XCTAssertNil(WidgetLink.page(from: URL(string: "waypoint://auth?page=%23trip/3")!))
        XCTAssertNil(WidgetLink.page(from: URL(string: "https://open?page=%23trip/3")!))
        XCTAssertNil(WidgetLink.page(from: URL(string: "waypoint://open")!))
    }
}

final class WidgetPublisherTests: XCTestCase {
    private var root: URL!
    private var directory: URL!
    private let home = URL(string: "https://waypoint.example.com")!
    private let now = AnswerFixtures.date("2026-11-18T05:00")

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("publisher-\(UUID().uuidString)", isDirectory: true)
        directory = root.appendingPathComponent("group", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: root)
    }

    private final class Calls: @unchecked Sendable {
        private let lock = NSLock()
        private var reloadsSeen = 0
        func reload() { lock.lock(); reloadsSeen += 1; lock.unlock() }
        var reloads: Int { lock.lock(); defer { lock.unlock() }; return reloadsSeen }
    }

    private let activities = FakeFlightActivities()

    private func makePublisher(server: URL?, saving: Bool = true, calls: Calls) -> WidgetFlightPublisher {
        let defaults = UserDefaults(suiteName: "publisher-\(UUID().uuidString)")!
        let settings = OfflineSettings(defaults: defaults)
        settings.set(saving)
        return WidgetFlightPublisher(
            currentServer: { server }, settings: settings, store: TripFixtures.store(at: root.appendingPathComponent("trips"), now: now),
            snapshots: WidgetSnapshotStore(directory: directory), now: { [now] in now }, calendar: AnswerFixtures.phone,
            reloadWidgets: { calls.reload() }, activitySettings: FlightActivitySettings(defaults: defaults), statuses: FakeFlightStatuses(),
            activities: activities)
    }

    private func save(_ publisher: WidgetFlightPublisher) throws {
        try publisher.store.save(AnswerFixtures.reply([AnswerFixtures.trip(4, "Trip", [AnswerFixtures.flight(12, "2026-11-18T07:40", "2026-11-18T08:45")])]),
                                 version: 1, for: home)
    }

    func testRefreshWritesTheFlightsReloadsAndSyncsTheActivity() async throws {
        let calls = Calls()
        let publisher = makePublisher(server: home, calls: calls)
        try save(publisher)
        await publisher.refresh()
        guard case .snapshot(let snapshot) = WidgetSnapshotStore(directory: directory).read() else { return XCTFail("nothing written") }
        XCTAssertEqual(snapshot.flights.map(\.id), [12])
        XCTAssertEqual(calls.reloads, 1)
        XCTAssertEqual(activities.running, [12])
    }

    func testRefreshAfterAPurgeRemovesTheFileAndEndsTheActivity() async throws {
        let calls = Calls()
        let publisher = makePublisher(server: home, calls: calls)
        try save(publisher)
        await publisher.refresh()
        try publisher.store.purgeAll()
        await publisher.refresh()
        XCTAssertEqual(WidgetSnapshotStore(directory: directory).read(), .empty)
        XCTAssertEqual(activities.onScreen, [])
    }

    func testSigningOutOrSwitchingSavingOffRemovesTheFile() async throws {
        let calls = Calls()
        let signedIn = makePublisher(server: home, calls: calls)
        try save(signedIn)
        await signedIn.refresh()
        await makePublisher(server: nil, calls: calls).refresh()
        XCTAssertEqual(WidgetSnapshotStore(directory: directory).read(), .empty)
        XCTAssertEqual(activities.onScreen, [])
        await signedIn.refresh()
        XCTAssertEqual(activities.running, [12])
        let off = makePublisher(server: home, saving: false, calls: calls)
        await off.refresh()
        XCTAssertEqual(WidgetSnapshotStore(directory: directory).read(), .empty)
        XCTAssertEqual(activities.onScreen, [])
    }
}
