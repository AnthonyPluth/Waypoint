import XCTest
@testable import Waypoint

/// The lounge alerts and the parking approach circle: the 15-minute delay and its cancel on leaving, once per flight, the connection alert
/// (whichever of the phone's entry and the server's push comes first wins), and which tap opens what.
final class ArrivalLoungeTests: XCTestCase {
    private var rig: ArrivalRig!

    override func tearDown() {
        rig?.cleanUp()
        rig = nil
        super.tearDown()
    }

    private let noon = ArrivalFixtures.moment(2026, 12, 1, 12)
    private func at(_ hour: Int, _ minute: Int = 0) -> Date { ArrivalFixtures.moment(2026, 12, 1, hour, minute) }

    private func makeRig(at start: Date? = nil) -> ArrivalRig {
        let made = ArrivalRig(authorization: .always, at: start ?? noon)
        rig = made
        return made
    }

    /// A phone holding one flight from DEN (id 10) with lounge results.
    private func departing(connection: Bool = false) async -> ArrivalRig {
        let phone = makeRig()
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver], lounges: [ArrivalFixtures.lounges(10, connection: connection)])
        await phone.watch.saved(server: phone.home)
        return phone
    }

    private func enter(_ phone: ArrivalRig, _ id: String, at date: Date) async {
        phone.clock.date = date
        await phone.watch.handle(.entered(id))
    }

    private func leave(_ phone: ArrivalRig, _ id: String, at date: Date) async {
        phone.clock.date = date
        await phone.watch.handle(.exited(id))
    }

    private func watched(_ phone: ArrivalRig) throws -> [ArrivalWatched] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(ArrivalFileContent.self, from: Data(try XCTUnwrap(phone.arrivalText).utf8)).watched
    }

    // MARK: The departure alert

    func testAFlightWithLoungesWatchesItsDepartureAirportAndTellsWhenItLeaves() async {
        let phone = await departing()
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-10"])
        XCTAssertEqual(phone.locations.radii["arrival-10"], 2_000)
        XCTAssertEqual(phone.locations.regions["arrival-10"], ArrivalFixtures.airport)
        XCTAssertEqual(phone.locations.exits, ["arrival-10"])
    }

    func testNothingIsScheduledWhenTheFifteenMinutesWouldEndAfterTheFlightLeft() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(17, 50))
        XCTAssertTrue(phone.notifications.scheduled.isEmpty)
        XCTAssertNil(try watched(phone)[0].notifiedAt)
        await enter(phone, "arrival-10", at: at(17, 40))
        XCTAssertEqual(phone.notifications.scheduled.count, 1)
    }

    func testAFlightWithoutLoungesOrAnAirportPointIsNotWatched() async {
        let phone = makeRig()
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds, [])
        phone.save([ArrivalFixtures.flight(10)], lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds, [])
    }

    func testEnteringTheAirportSchedulesOneNotificationFifteenMinutesLaterAndPostsNothingYet() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.posted.count, 0)
        XCTAssertEqual(phone.notifications.scheduled.count, 1)
        XCTAssertEqual(phone.notifications.scheduled[0].after, 15 * 60)
        XCTAssertEqual(phone.notifications.scheduled[0].notice.id, "lounge-10")
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13, 15))
    }

    func testTheNotificationListsTheLoungesShortAndOpensTheFlight() async {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        let notice = phone.notifications.scheduled[0].notice
        XCTAssertEqual(notice.title, "Lounges at DEN")
        XCTAssertEqual(notice.body, "Admirals Club (B), Club Aspire (C), The Club, 1 more")
        let content = notice.content()
        XCTAssertEqual(Set(content.userInfo.keys.compactMap { $0 as? String }), ["segmentId", "tripId"])
        XCTAssertEqual(ArrivalTap.target(identifier: notice.id, userInfo: content.userInfo),
                       PendingArrival.Target(segmentId: 10, tripId: 7, lounge: true))
    }

    func testLeavingBeforeTheFifteenMinutesAreUpTakesTheNotificationBack() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
        await leave(phone, "arrival-10", at: at(13, 10))
        XCTAssertEqual(phone.notifications.current, [])
        XCTAssertNil(try watched(phone)[0].notifiedAt)
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-10"))
    }

    func testComingBackAfterLeavingEarlySchedulesItAgainAndItFiresOnlyOnce() async {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        await leave(phone, "arrival-10", at: at(13, 5))
        await enter(phone, "arrival-10", at: at(14))
        XCTAssertEqual(phone.notifications.scheduled.count, 2)
        await enter(phone, "arrival-10", at: at(14, 3))
        XCTAssertEqual(phone.notifications.scheduled.count, 2)
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
    }

    func testLosingPreciseLocationDuringTheFifteenMinutesTakesTheWaitingAlertBackSoTheRegionReturnsWithThePermission() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13, 15))
        phone.locations.hasPreciseLocation = false
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(phone.notifications.current, [])
        XCTAssertNil(try watched(phone)[0].notifiedAt)
        phone.clock.date = at(13, 10)
        phone.locations.hasPreciseLocation = true
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-10"])
    }

    func testDroppingToWhileUsingDuringTheFifteenMinutesTakesTheWaitingAlertBack() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        phone.locations.authorization = .whenInUse
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(phone.notifications.current, [])
        XCTAssertNil(try watched(phone)[0].notifiedAt)
    }

    func testLeavingAfterTheFifteenMinutesLeavesTheNotificationBeAndItIsNotSentAgain() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        await leave(phone, "arrival-10", at: at(13, 20))
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13, 15))
        await enter(phone, "arrival-10", at: at(15))
        XCTAssertEqual(phone.notifications.scheduled.count, 1)
        XCTAssertEqual(phone.notifications.posted.count, 0)
    }

    func testLosingPreciseLocationAfterTheAlertIsDueKeepsItSentAndTheRegionStaysReleased() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        phone.clock.date = at(13, 20)
        phone.locations.hasPreciseLocation = false
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13, 15))
        XCTAssertFalse(phone.locations.monitoredIds.contains("arrival-10"))
        phone.locations.hasPreciseLocation = true
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13, 15))
        XCTAssertFalse(phone.locations.monitoredIds.contains("arrival-10"))
    }

    func testEditingTheDepartureToALaterTimeDuringTheFifteenMinutesKeepsTheWaitingNotification() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
        phone.clock.date = at(13, 5)
        phone.save([ArrivalFixtures.flight(10, start: "2026-12-01T19:00")], airports: [ArrivalFixtures.denver],
                   lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13, 15))
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-10"))
    }

    func testEditingTheDepartureToAnEarlierTimeThanTheWaitingAlertTakesTheWaitingNotificationBack() async throws {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
        phone.clock.date = at(13, 5)
        phone.save([ArrivalFixtures.flight(10, start: "2026-12-01T13:10")], airports: [ArrivalFixtures.denver],
                   lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.notifications.current, [])
        XCTAssertNil(try watched(phone)[0].notifiedAt)
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-10"))
    }

    func testOnceItIsDueTheAirportsRegionIsReleasedButTheNotificationIsKept() async {
        let phone = await departing()
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-10"])
        phone.clock.date = at(13, 30)
        await phone.watch.activated()
        XCTAssertEqual(phone.locations.monitoredIds, [])
        XCTAssertEqual(phone.notifications.current, ["lounge-10"])
    }

    func testOnlyFlightsWithinTheirWindowAreNotified() async {
        let phone = await departing()
        await enter(phone, "arrival-10", at: ArrivalFixtures.moment(2026, 12, 1, 11))
        XCTAssertEqual(phone.notifications.scheduled.count, 0)
        await enter(phone, "arrival-10", at: at(18, 1))
        XCTAssertEqual(phone.notifications.scheduled.count, 0)
    }

    func testNothingIsScheduledWithNotificationsOff() async {
        let phone = await departing()
        phone.notifications.allowed = false
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.scheduled.count, 0)
    }

    // MARK: The connection alert

    func testAConnectionNotifiesAsTheAirportIsEnteredWithNoDelay() async throws {
        let phone = await departing(connection: true)
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.scheduled.count, 0)
        XCTAssertEqual(phone.notifications.posted.map(\.id), ["lounge-10"])
        XCTAssertEqual(phone.notifications.posted[0].title, "Lounges at DEN")
        XCTAssertEqual(try watched(phone)[0].notifiedAt, at(13))
        XCTAssertEqual(phone.locations.monitoredIds, [])
    }

    func testAConnectionNotifiesOnceWhenTheAirportIsEnteredTwice() async {
        let phone = await departing(connection: true)
        await enter(phone, "arrival-10", at: at(13))
        await enter(phone, "arrival-10", at: at(13, 5))
        XCTAssertEqual(phone.notifications.posted.count, 1)
    }

    func testWhenTheServersLandingPushCameFirstTheAirportEntryAddsNothing() async throws {
        let phone = await departing(connection: true)
        phone.notifications.leaveDelivered("lounge-10")
        await enter(phone, "arrival-10", at: at(13))
        XCTAssertEqual(phone.notifications.posted.count, 0)
        XCTAssertNotNil(try watched(phone)[0].notifiedAt)
        await enter(phone, "arrival-10", at: at(13, 5))
        XCTAssertEqual(phone.notifications.posted.count, 0)
    }

    func testAPurgeAlsoTakesBackTheServersLandingPush() async {
        let phone = await departing()
        phone.notifications.leaveDelivered("lounge-99")
        await phone.watch.cleared()
        XCTAssertFalse(phone.notifications.current.contains("lounge-99"))
    }

    func testAFlightWithLoungesAloneBringsTheLocationAndNotificationAsks() async {
        let phone = ArrivalRig(authorization: .notDetermined, at: noon)
        rig = phone
        phone.save([ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver], lounges: [ArrivalFixtures.lounges(10, connection: false)])
        await phone.watch.foregrounded()
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.requests, ["whenInUse"])
        phone.locations.authorization = .whenInUse
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(phone.locations.requests, ["whenInUse", "always"])
        phone.locations.authorization = .always
        await phone.watch.handle(.authorizationChanged)
        XCTAssertEqual(phone.notifications.requested, 1)
    }

    func testTheServersLandingPushForAFlightThePhoneIsNotWatchingIsNotRemoved() async {
        let phone = await departing()
        phone.notifications.leaveDelivered("lounge-99")
        await phone.watch.saved(server: phone.home)
        phone.locations.authorization = .denied
        await phone.watch.handle(.authorizationChanged)
        XCTAssertTrue(phone.notifications.current.contains("lounge-99"))
    }

    func testWhenTheAirportEntryCameFirstTheLaterPushSharesItsIdentifierSoTheyReplaceEachOther() async {
        let phone = await departing(connection: true)
        await enter(phone, "arrival-10", at: at(13))
        let local = phone.notifications.posted[0].id
        XCTAssertEqual(local, ArrivalWatch.loungeId(10))
        // The server's push for the same flight is sent with this identifier as its collapse id (tests/test_lounge_alerts.py).
        XCTAssertEqual(ArrivalTap.target(identifier: local, userInfo: ["segmentId": 10, "tripId": 7, "lounge": true, "aps": ["alert": "x"]]),
                       PendingArrival.Target(segmentId: 10, tripId: 7, lounge: true))
    }

    // MARK: Which taps open what

    func testALoungeTapOpensTheFlightAndAnyOtherNoticeStaysAsItWas() {
        let info: [AnyHashable: Any] = ["segmentId": 10, "tripId": 7]
        XCTAssertEqual(ArrivalTap.target(identifier: "lounge-10", userInfo: info)?.lounge, true)
        XCTAssertEqual(ArrivalTap.target(identifier: "arrival-10", userInfo: info)?.lounge, false)
        XCTAssertNil(ArrivalTap.target(identifier: "lounge-11", userInfo: info))
        XCTAssertNil(ArrivalTap.target(identifier: "lounge-10", userInfo: ["segmentId": 10]))
    }

    func testTheBridgeSaysLoungeOnlyForALoungeTap() async throws {
        let phone = makeRig()
        let pending = PendingArrival()
        let bridge = OfflineBridge(store: phone.store, sync: phone.makeSync(), settings: OfflineSettings(defaults: phone.defaults), pending: pending,
                                   here: phone.here)
        pending.hold(segmentId: 10, tripId: 7, lounge: true)
        let lounge = try await bridge.answer(["type": "pendingArrival"], server: phone.home)
        XCTAssertEqual(Set(lounge.keys), ["version", "segmentId", "tripId", "lounge"])
        XCTAssertEqual(lounge["lounge"] as? Bool, true)
        pending.hold(segmentId: 1, tripId: 7)
        let parking = try await bridge.answer(["type": "pendingArrival"], server: phone.home)
        XCTAssertEqual(Set(parking.keys), ["version", "segmentId", "tripId"])
    }

    // MARK: The parking approach circle

    private func parkingRig(address: String? = "1 Main St", lot: PlacePoint? = ArrivalFixtures.lot, ready: Bool = true) async -> ArrivalRig {
        let phone = makeRig()
        if let lot { phone.geocoder.answers = ["1 Main St": lot] }
        let parking = ready ? ArrivalFixtures.readyParking(address: address)
                            : ArrivalFixtures.segment(1, "parking", start: "2026-12-01T09:00", end: "2026-12-05T18:00", address: address, origin: "Lot B")
        phone.save([parking, ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver])
        await phone.watch.saved(server: phone.home)
        return phone
    }

    func testAParkingBookingWithAReadyCodeAlsoWatchesThreeKilometresRoundTheLot() async {
        let phone = await parkingRig()
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-1", "arrival-approach-1"])
        XCTAssertEqual(phone.locations.radii["arrival-1"], 250)
        XCTAssertEqual(phone.locations.radii["arrival-approach-1"], 3_000)
        XCTAssertEqual(phone.locations.regions["arrival-approach-1"], ArrivalFixtures.lot)
    }

    func testALotWithinThreeKilometresOfTheAirportUsesTheAirportsCircleAsTheApproach() async {
        let phone = await parkingRig(lot: ArrivalFixtures.airportLot)
        XCTAssertEqual(phone.locations.radii["arrival-approach-1"], 2_000)
        XCTAssertEqual(phone.locations.regions["arrival-approach-1"], ArrivalFixtures.airport)
        XCTAssertEqual(phone.locations.radii["arrival-1"], 250)
    }

    func testALotThatCannotBeFoundIsWatchedAsTheAirportsCircleAlone() async {
        let phone = await parkingRig(lot: nil)
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-1"])
        XCTAssertEqual(phone.locations.radii["arrival-1"], 2_000)
        XCTAssertEqual(phone.locations.regions["arrival-1"], ArrivalFixtures.airport)
    }

    func testAParkingOnlyTripWithNoAirportPointStillGetsTheLotsApproachCircle() async {
        let phone = makeRig()
        phone.geocoder.answers = ["1 Main St": ArrivalFixtures.lot]
        phone.save([ArrivalFixtures.readyParking(address: "1 Main St")])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-1", "arrival-approach-1"])
        XCTAssertEqual(phone.locations.radii["arrival-approach-1"], 3_000)
        XCTAssertEqual(phone.locations.regions["arrival-approach-1"], ArrivalFixtures.lot)
    }

    func testWithoutAReadyCodeThereIsNoApproachCircle() async {
        let phone = await parkingRig(ready: false)
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-1"])
    }

    func testTheApproachCircleNotifiesFirstAndTheLotsOwnCircleThenAddsNothing() async {
        let phone = await parkingRig()
        await enter(phone, "arrival-approach-1", at: at(8))
        XCTAssertEqual(phone.notifications.posted.map(\.id), ["arrival-1"])
        XCTAssertEqual(phone.notifications.posted[0].body, "You’re near Lot B. Tap to show the QR code.")
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-1"])
        await enter(phone, "arrival-1", at: at(8, 20))
        XCTAssertEqual(phone.notifications.posted.count, 1)
    }

    func testTheLotsCircleFirstAlsoSilencesTheApproachCircle() async {
        let phone = await parkingRig()
        await enter(phone, "arrival-1", at: at(8))
        XCTAssertEqual(phone.notifications.posted.count, 1)
        XCTAssertEqual(phone.locations.monitoredIds, ["arrival-1"])
        await enter(phone, "arrival-approach-1", at: at(8, 20))
        XCTAssertEqual(phone.notifications.posted.count, 1)
    }

    func testTheApproachCircleBringsTheAlertOnlyOnceEvenAfterTheParkingRepeatTime() async {
        let phone = await parkingRig()
        await enter(phone, "arrival-approach-1", at: at(8))
        await enter(phone, "arrival-approach-1", at: at(14))
        XCTAssertEqual(phone.notifications.posted.count, 1)
    }

    func testTheApproachCircleBringsNothingBeforeTheWindowOpensOrAfterItCloses() async {
        let phone = await parkingRig()
        await enter(phone, "arrival-approach-1", at: ArrivalFixtures.moment(2026, 12, 1, 6, 59))
        await enter(phone, "arrival-approach-1", at: ArrivalFixtures.moment(2026, 12, 5, 18, 1))
        XCTAssertEqual(phone.notifications.posted.count, 0)
    }

    func testTheApproachCircleOpensTheParkingBookingByTheSameIdsAsTheLotsDid() async {
        let phone = await parkingRig()
        await enter(phone, "arrival-approach-1", at: at(8))
        let notice = phone.notifications.posted[0]
        XCTAssertEqual(ArrivalTap.target(identifier: notice.id, userInfo: notice.content().userInfo),
                       PendingArrival.Target(segmentId: 1, tripId: 7))
    }

    func testParkingCirclesCountTwiceAgainstTheFifteenAndTheSoonestBookingsAreKept() async {
        let phone = makeRig()
        var segments: [[String: Any]] = []
        for id in 1...9 {
            let day = String(format: "2026-12-%02d", id + 1)
            segments.append(ArrivalFixtures.segment(id, "parking", start: "\(day)T09:00", end: "2026-12-30T18:00", address: "\(id) Main St",
                                                    origin: "Lot \(id)", gateCode: "ready"))
            phone.geocoder.answers["\(id) Main St"] = PlacePoint(latitude: 39.0 + Double(id) / 100, longitude: -104.0)
        }
        segments.append(ArrivalFixtures.flight(20, start: "2026-12-10T09:00"))
        phone.save(segments, airports: [ArrivalFixtures.denver])
        await phone.watch.saved(server: phone.home)
        XCTAssertEqual(phone.locations.monitoredIds.count, 14)
        XCTAssertLessThanOrEqual(phone.locations.monitoredIds.count, ArrivalWatch.maxRegions)
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-1"))
        XCTAssertTrue(phone.locations.monitoredIds.contains("arrival-approach-7"))
        XCTAssertFalse(phone.locations.monitoredIds.contains("arrival-8"))
        XCTAssertFalse(phone.locations.monitoredIds.contains("arrival-9"))
    }

    // MARK: What the arrival file and the notices hold

    func testTheArrivalFileKeepsTheLoungesAndNamesButNoAddressCodeOrConfirmationNumber() async throws {
        let phone = makeRig()
        phone.geocoder.answers = ["1 Main St": ArrivalFixtures.lot]
        phone.save([ArrivalFixtures.readyParking(), ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver],
                   lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        let text = try XCTUnwrap(phone.arrivalText)
        for kept in ["Lot B", "Admirals Club", "DEN"] {
            XCTAssertTrue(text.contains(kept), kept)
        }
        for secret in ["Main St", "ABC123", "555-0100", "Denver", "12A"] {
            XCTAssertFalse(text.contains(secret), secret)
        }
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any])
        let entries = try XCTUnwrap(object["watched"] as? [[String: Any]])
        let places = try entries.map { try XCTUnwrap($0["place"] as? [String: Any]) }
        let allowed: Set<String> = ["segmentId", "tripId", "kind", "latitude", "longitude", "radius", "opens", "closes", "name", "iata", "lounges",
                                    "approach"]
        for place in places { XCTAssertTrue(Set(place.keys).isSubset(of: allowed), "\(place.keys)") }
    }

    func testNoNoticeCarriesACoordinateAnAddressOrACode() async {
        let phone = makeRig()
        phone.geocoder.answers = ["1 Main St": ArrivalFixtures.lot]
        phone.save([ArrivalFixtures.readyParking(), ArrivalFixtures.flight(10)], airports: [ArrivalFixtures.denver],
                   lounges: [ArrivalFixtures.lounges(10)])
        await phone.watch.saved(server: phone.home)
        await enter(phone, "arrival-approach-1", at: at(13))
        await enter(phone, "arrival-10", at: at(13, 1))
        let notices = phone.notifications.posted + phone.notifications.scheduled.map(\.notice)
        XCTAssertEqual(notices.count, 2)
        for notice in notices {
            let content = notice.content()
            let visible = [notice.title, notice.body, notice.id, "\(content.userInfo)"].joined(separator: " ")
            for forbidden in [String(ArrivalFixtures.lot.latitude), String(ArrivalFixtures.lot.longitude), String(ArrivalFixtures.airport.latitude),
                              String(ArrivalFixtures.airport.longitude), "Main St", "ABC123", "555-0100"] {
                XCTAssertFalse(visible.contains(forbidden), forbidden)
            }
            XCTAssertEqual(Set(content.userInfo.keys.compactMap { $0 as? String }), ["segmentId", "tripId"])
        }
    }
}
