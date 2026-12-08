import XCTest
@testable import Waypoint

/// A flight's arrival airport: which flights get a circle, how it is watched with Always and looked at once with While Using, the 15-region
/// cap, and that the phone hands the server's side nothing but the flight's id.
final class ArrivalLandedTests: XCTestCase {
    private var rig: ArrivalRig!

    override func tearDown() {
        rig?.cleanUp()
        rig = nil
        super.tearDown()
    }

    private let noon = ArrivalFixtures.moment(2026, 12, 1, 12)
    private func at(_ hour: Int, _ minute: Int = 0, day: Int = 1) -> Date { ArrivalFixtures.moment(2026, 12, day, hour, minute) }

    private func makeRig(_ authorization: ArrivalAuthorization = .always, at start: Date? = nil) -> ArrivalRig {
        let made = ArrivalRig(authorization: authorization, at: start ?? noon)
        rig = made
        return made
    }

    private func flying(_ authorization: ArrivalAuthorization = .always, segments: [[String: Any]]? = nil,
                        airports: [[String: Any]]? = nil) async -> ArrivalRig {
        let phone = makeRig(authorization)
        phone.save(segments ?? [ArrivalFixtures.flight(10)], airports: airports ?? [ArrivalFixtures.denver, ArrivalFixtures.chicago])
        await phone.watch.saved(server: phone.home)
        return phone
    }

    private func landing(_ id: Int, start: String, end: String = "2026-12-01T21:00", status: String = "confirmed",
                         origin: String = "DEN", destination: String = "ORD") -> [String: Any] {
        ArrivalFixtures.segment(id, "flight", start: start, end: end, address: nil, status: status, origin: origin)
            .merging(["destination": destination]) { _, new in new }
    }

    private func watched(_ phone: ArrivalRig) throws -> [ArrivalWatched] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(ArrivalFileContent.self, from: Data(try XCTUnwrap(phone.arrivalText).utf8)).watched
    }

    private func near(_ point: PlacePoint, north metres: Double) -> PlacePoint {
        PlacePoint(latitude: point.latitude + metres / 111_195, longitude: point.longitude)
    }

    // MARK: Which flights get a circle

    func testAFlightGetsA2kmCircleAtItsArrivalAirportFromDepartureToSixHoursAfterBookedArrival() async throws {
        let phone = await flying()
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found.count, 1)
        let place = try XCTUnwrap(found.first)
        XCTAssertEqual(place.kind, .flightArrival)
        XCTAssertEqual(place.segmentId, 10)
        XCTAssertEqual(place.radius, 2_000)
        XCTAssertEqual(PlacePoint(latitude: place.latitude, longitude: place.longitude), ArrivalFixtures.ohare)
        XCTAssertEqual(place.opens, at(18))
        XCTAssertEqual(place.closes, at(3, day: 2))
        XCTAssertEqual(place.iata, "ORD")
        XCTAssertNil(place.name)
        XCTAssertNil(place.lounges)
    }

    func testAFlightTheSignedInPersonIsNotTravellingOnIsNotWatched() async {
        let phone = makeRig(.always)
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago], travelling: [])
        await phone.watch.saved(server: phone.home)
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found, [])
        XCTAssertEqual(phone.locations.monitoredIds, [])
    }

    func testACancelledFlightIsNotWatched() async {
        let phone = await flying(segments: [landing(10, start: "2026-12-01T18:00", status: "cancelled")])
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found, [])
        XCTAssertEqual(phone.locations.monitoredIds, [])
    }

    func testAFlightWithoutTheArrivalAirportsCoordinateIsNotWatched() async {
        let phone = await flying(airports: [ArrivalFixtures.denver])
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found, [])
    }

    func testAFlightWhoseTwoAirportsAreTheSameIsNotWatched() async {
        let phone = await flying(segments: [landing(10, start: "2026-12-01T18:00", destination: "DEN")])
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found, [])
    }

    func testAFlightWhoseTwoCirclesOverlapIsNotWatchedAndOneWhoseCirclesDoNotIs() async {
        let close = near(ArrivalFixtures.airport, north: 3_900)
        let apart = near(ArrivalFixtures.airport, north: 4_100)
        let nearby: (PlacePoint) -> [String: Any] = { ["code": "ORD", "latitude": $0.latitude, "longitude": $0.longitude] }
        let overlapping = await flying(airports: [ArrivalFixtures.denver, nearby(close)])
        let none = await overlapping.places.places(server: overlapping.home)
        XCTAssertEqual(none, [])
        overlapping.cleanUp()
        let separate = await flying(airports: [ArrivalFixtures.denver, nearby(apart)])
        let one = await separate.places.places(server: separate.home)
        XCTAssertEqual(one.map(\.segmentId), [10])
    }

    func testAFlightWhoseDepartureAirportIsUnknownStillGetsItsArrivalCircle() async {
        let phone = await flying(airports: [ArrivalFixtures.chicago])
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found.map(\.segmentId), [10])
    }

    func testAFlightsWindowHasEndedWhenSixHoursHavePassedAfterItsBookedArrival() async {
        let phone = makeRig(.always, at: at(3, 1, day: 2))
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago])
        await phone.watch.saved(server: phone.home)
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(found, [])
    }

    func testFlightsAloneAskForNoPermission() async {
        let phone = makeRig(.notDetermined)
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago])
        let qualifies = await phone.places.qualifies(server: phone.home)
        XCTAssertFalse(qualifies)
        await phone.watch.foregrounded()
        await phone.watch.saved(server: phone.home)
        await phone.watch.activated()
        XCTAssertEqual(phone.locations.requests, [])
    }

    // MARK: Always: the region

    func testWithAlwaysTheCircleIsWatchedUnderItsOwnIdBesideTheFlightsLoungeCircle() async {
        let phone = makeRig()
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago], lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-10", "arrival-landed-10"])
        XCTAssertEqual(phone.locations.regions["arrival-landed-10"], ArrivalFixtures.ohare)
        XCTAssertEqual(phone.locations.radii["arrival-landed-10"], 2_000)
        XCTAssertEqual(phone.locations.regions["arrival-10"], ArrivalFixtures.airport)
        XCTAssertFalse(phone.locations.exits.contains("arrival-landed-10"))
    }

    func testTheRegionIdNamesTheFlightAndNothingElse() {
        XCTAssertEqual(ArrivalWatch.landedId(10), "arrival-landed-10")
        let parsed = ArrivalWatch.parse(regionId: "arrival-landed-10")
        XCTAssertEqual(parsed?.segmentId, 10)
        XCTAssertEqual(parsed?.landed, true)
        XCTAssertEqual(ArrivalWatch.parse(regionId: "arrival-10")?.landed, false)
        XCTAssertEqual(ArrivalWatch.parse(regionId: "arrival-approach-10")?.landed, false)
        XCTAssertNil(ArrivalWatch.parse(regionId: "arrival-landed-x"))
    }

    func testEnteringTheCircleInsideTheWindowTellsTheServerOnceAndPostsNoNotification() async {
        let phone = await flying()
        phone.clock.date = at(20, 30)
        await phone.watch.handle(.entered("arrival-landed-10"))
        XCTAssertEqual(phone.landing.ids, [10])
        XCTAssertEqual(phone.landing.told.first?.closes, at(3, day: 2))
        XCTAssertEqual(phone.landing.told.first?.server, phone.home)
        XCTAssertEqual(phone.notifications.posted.count, 0)
        XCTAssertEqual(phone.notifications.scheduled.count, 0)
        XCTAssertEqual(phone.notifications.requested, 0)
        XCTAssertEqual(phone.locations.monitoredIds, [])
        await phone.watch.handle(.entered("arrival-landed-10"))
        XCTAssertEqual(phone.landing.ids, [10])
    }

    func testEnteringTheCircleBeforeTheFlightLeavesOrAfterTheWindowClosedTellsNothing() async {
        let phone = await flying()
        phone.clock.date = at(17, 59)
        await phone.watch.handle(.entered("arrival-landed-10"))
        phone.clock.date = at(3, 1, day: 2)
        await phone.watch.handle(.entered("arrival-landed-10"))
        XCTAssertEqual(phone.landing.ids, [])
    }

    func testEnteringTheLoungeCircleOfTheSameFlightTellsTheServerNothing() async {
        let phone = makeRig()
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago], lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        phone.clock.date = at(13)
        await phone.watch.handle(.entered("arrival-10"))
        XCTAssertEqual(phone.landing.ids, [])
        XCTAssertEqual(phone.notifications.scheduled.count, 1)
    }

    func testAFlightTheServerWasToldOfIsNotWatchedAgain() async {
        let phone = makeRig()
        phone.landing.alreadyTold = [10]
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds, [])
    }

    func testTheFileKeepsNoMoreForAFlightThanForAnyOtherPlace() async throws {
        let phone = await flying()
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(try XCTUnwrap(phone.arrivalText).utf8)) as? [String: Any])
        let entry = try XCTUnwrap((object["watched"] as? [[String: Any]])?.first)
        XCTAssertEqual(Set(entry.keys), ["place"])
        let place = try XCTUnwrap(entry["place"] as? [String: Any])
        XCTAssertTrue(Set(place.keys).isSubset(of: ["segmentId", "tripId", "kind", "latitude", "longitude", "radius", "opens", "closes", "iata"]))
    }

    // MARK: The cap of 15 regions

    func testOnlyTheFifteenSoonestWindowsAreWatched() async {
        var flights: [[String: Any]] = []
        for index in 0..<16 {
            flights.append(landing(20 + index, start: "2026-12-01T\(String(format: "%02d", 14 + index / 4)):\(String(format: "%02d", (index % 4) * 15))"))
        }
        let phone = await flying(segments: flights)
        let watchedIds = phone.locations.monitoredIds
        XCTAssertEqual(watchedIds.count, 15)
        XCTAssertTrue(watchedIds.contains("arrival-landed-20"))
        XCTAssertTrue(watchedIds.contains("arrival-landed-34"))
        XCTAssertFalse(watchedIds.contains("arrival-landed-35"))
    }

    func testAFlightLeavingSoonerTakesTheRegionOfTheOneLeavingLater() async {
        var flights: [[String: Any]] = []
        for index in 0..<15 {
            flights.append(landing(20 + index, start: "2026-12-01T18:00"))
        }
        let phone = await flying(segments: flights)
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-landed-34"))
        flights.append(landing(50, start: "2026-12-01T15:00"))
        phone.save(flights, airports: [ArrivalFixtures.denver, ArrivalFixtures.chicago])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds.count, 15)
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-landed-50"))
        XCTAssertFalse(phone.locations.monitoredIds.contains("arrival-landed-34"))
    }

    // MARK: While Using: one look when the app opens

    func testWithWhileUsingNoRegionIsWatchedAndOneLookAtOpenTellsTheServer() async {
        let phone = await flying(.whenInUse)
        XCTAssertEqual(phone.locations.monitoredIds, [])
        phone.clock.date = at(20)
        phone.fix.point = near(ArrivalFixtures.ohare, north: 1_500)
        await phone.here.landed(server: phone.home)
        XCTAssertEqual(phone.fix.requests, 1)
        XCTAssertEqual(phone.landing.ids, [10])
    }

    func testAPurgeWhileTheLookIsWaitingForTheLocationSendsNothing() async {
        let phone = await flying(.whenInUse)
        phone.clock.date = at(20)
        phone.fix.point = near(ArrivalFixtures.ohare, north: 1_500)
        let store = phone.store
        phone.fix.whileLooking = { try? store.purgeAll() }
        await phone.here.landed(server: phone.home)
        XCTAssertEqual(phone.fix.requests, 1)
        XCTAssertEqual(phone.landing.ids, [])
    }

    func testALookOutsideTheCircleTellsNothing() async {
        let phone = await flying(.whenInUse)
        phone.clock.date = at(20)
        phone.fix.point = near(ArrivalFixtures.ohare, north: 2_500)
        await phone.here.landed(server: phone.home)
        XCTAssertEqual(phone.fix.requests, 1)
        XCTAssertEqual(phone.landing.ids, [])
    }

    func testNoLookIsMadeBeforeTheWindowAfterItAndWhenTheServerWasTold() async {
        let phone = await flying(.whenInUse)
        phone.fix.point = ArrivalFixtures.ohare
        phone.clock.date = at(17)
        await phone.here.landed(server: phone.home)
        phone.clock.date = at(4, day: 2)
        await phone.here.landed(server: phone.home)
        phone.clock.date = at(20)
        phone.landing.alreadyTold = [10]
        await phone.here.landed(server: phone.home)
        XCTAssertEqual(phone.fix.requests, 0)
        XCTAssertEqual(phone.landing.ids, [])
    }

    func testNoLookIsMadeWithoutPermissionToAskWhereThePhoneIs() async {
        let phone = await flying(.whenInUse)
        phone.clock.date = at(20)
        phone.fix.isAllowed = false
        await phone.here.landed(server: phone.home)
        XCTAssertEqual(phone.fix.requests, 0)
    }

    func testAFlightIsNotACardOnUpcoming() async {
        let phone = await flying(.whenInUse)
        phone.clock.date = at(20)
        phone.fix.point = ArrivalFixtures.ohare
        let found = await phone.places.places(server: phone.home)
        XCTAssertEqual(ArrivalHereRules.windowOpen(found, at: at(20)), [])
        let answer = await phone.here.answer(server: phone.home)
        XCTAssertNil(answer)
        XCTAssertEqual(phone.fix.requests, 0)
    }

    // MARK: Clearing

    func testAPurgeOrWithdrawalDropsWhatWaitsToBeTold() async {
        let phone = await flying()
        await phone.watch.cleared()
        XCTAssertEqual(phone.landing.clears, 1)
        phone.locations.authorization = .denied
        await phone.watch.activated()
        XCTAssertEqual(phone.landing.clears, 2)
    }
}
