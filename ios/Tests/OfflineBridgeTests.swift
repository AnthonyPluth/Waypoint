import WebKit
import XCTest
@testable import Waypoint

enum TripFixtures {
    static let utc: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    static let now = utc.date(from: DateComponents(year: 2026, month: 11, day: 10, hour: 12))!

    static func store(at root: URL, now: Date = TripFixtures.now) -> OfflineStore {
        OfflineStore(root: root, calendar: utc, now: { now })
    }

    static func reply(_ names: [String], version: Int = 1, end: String = "2026-12-08", cities: [String: String] = [:]) -> Data {
        let entries: [[String: Any]] = names.enumerated().map { index, name in
            ["trip": ["id": index + 1, "name": name, "start_date": "2026-12-01", "end_date": end] as [String: Any],
             "messages": [["id": 7, "subject": "Booking \(name)"] as [String: Any]],
             "cities": cities]
        }
        return try! JSONSerialization.data(withJSONObject: ["version": version, "trips": entries])
    }

    static let pictureData = "QUJD"

    static func replyWithCode(_ name: String, picture: Bool = true) -> Data {
        let parking: [String: Any] = ["id": 5, "kind": "parking", "status": "confirmed", "confirmation": "PK30417",
                                      "gate_code": ["state": "ready", "day": "2026-10-16"] as [String: Any]]
        let flight: [String: Any] = ["id": 6, "kind": "flight", "status": "confirmed", "gate_code": NSNull()]
        var entry: [String: Any] = ["trip": ["id": 1, "name": name, "start_date": "2026-12-01", "end_date": "2026-12-08",
                                             "segments": [parking, flight]] as [String: Any],
                                    "messages": [] as [Any]]
        if picture { entry["codes"] = [["segment_id": 5, "type": "image/png", "data": pictureData] as [String: Any]] }
        return try! JSONSerialization.data(withJSONObject: ["version": 1, "trips": [entry]])
    }
}

private final class BridgeFetching: OfflineFetching, @unchecked Sendable {
    var data = Data()
    private(set) var calls = 0

    func fetch(server: URL, bearer: String?) async throws -> (data: Data, status: Int) {
        calls += 1
        return (data, 200)
    }
}

final class OfflineBridgeTests: XCTestCase {
    private var root: URL!
    private var defaults: UserDefaults!
    private var suite: String!
    private var store: OfflineStore!
    private var pages: OfflinePages!
    private var settings: OfflineSettings!
    private var sync: OfflineSync!
    private var fetching: BridgeFetching!
    private var bridge: OfflineBridge!
    private var pending: PendingArrival!
    private var here: FakeArrivalHere!
    private var activities: FakeFlightActivities!
    private let home = URL(string: "https://waypoint.example.com")!

    override func setUp() {
        super.setUp()
        root = FileManager.default.temporaryDirectory.appendingPathComponent("offline-bridge-\(UUID().uuidString)", isDirectory: true)
        suite = "offline-bridge-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)
        store = TripFixtures.store(at: root.appendingPathComponent("trips"))
        pages = OfflinePages(root: root.appendingPathComponent("pages"))
        settings = OfflineSettings(defaults: defaults)
        fetching = BridgeFetching()
        sync = OfflineSync(store: store, settings: settings, fetching: fetching, pages: pages, server: { [home] in home }, bearer: { nil })
        pending = PendingArrival()
        here = FakeArrivalHere()
        activities = FakeFlightActivities()
        bridge = OfflineBridge(store: store, sync: sync, settings: settings, pending: pending, here: here, flights: flights(activities))
    }

    private func flights(_ activities: FakeFlightActivities) -> WidgetFlightPublisher {
        WidgetFlightPublisher(
            currentServer: { [home] in home }, settings: settings, store: store, snapshots: WidgetSnapshotStore(directory: nil),
            now: { AnswerFixtures.date("2026-11-10T06:00") }, calendar: TripFixtures.utc, reloadWidgets: {},
            activitySettings: FlightActivitySettings(defaults: defaults), statuses: FakeFlightStatuses(), activities: activities)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: root)
        defaults.removePersistentDomain(forName: suite)
        super.tearDown()
    }

    private func ask(_ body: Any) async throws -> [String: Any] {
        try await bridge.answer(body, server: home)
    }

    private func trips(_ reply: [String: Any]) -> [[String: Any]] {
        reply["trips"] as? [[String: Any]] ?? []
    }

    func testBrightnessAsksTheScreenAndAnswersWithWhatItDid() async throws {
        let brightness = RecordingBrightness()
        bridge.brightness = brightness
        let reply = try await ask(["type": "brightness", "full": true])
        XCTAssertEqual(reply["version"] as? Int, 1)
        XCTAssertEqual(reply["full"] as? Bool, true)
        _ = try await ask(["type": "brightness", "full": false])
        let asked = await MainActor.run { brightness.asked }
        XCTAssertEqual(asked, [true, false])
    }

    func testBrightnessWithoutFullIsRefused() async {
        let brightness = RecordingBrightness()
        bridge.brightness = brightness
        do {
            _ = try await ask(["type": "brightness"])
            XCTFail("expected a refusal")
        } catch {
            XCTAssertEqual(error as? OfflineBridge.Failure, .unknownRequest)
        }
        let asked = await MainActor.run { brightness.asked }
        XCTAssertEqual(asked, [])
    }

    func testStatusWithNothingSaved() async throws {
        let reply = try await ask(["type": "status"])
        XCTAssertEqual(reply["version"] as? Int, 1)
        XCTAssertEqual(reply["saving"] as? Bool, true)
        XCTAssertEqual(reply["syncing"] as? Bool, false)
        XCTAssertEqual(reply["lastSaveFailed"] as? Bool, false)
        XCTAssertTrue(reply["savedAt"] is NSNull)
        XCTAssertTrue(trips(reply).isEmpty)
    }

    func testSyncFetchesAgainAndAnswersWithTheStatusAfterTheFetch() async throws {
        fetching.data = TripFixtures.reply(["Lisbon", "Oslo"])
        let reply = try await ask(["type": "sync"])
        XCTAssertEqual(fetching.calls, 1)
        XCTAssertEqual(reply["version"] as? Int, 1)
        XCTAssertEqual(reply["saving"] as? Bool, true)
        XCTAssertEqual(reply["syncing"] as? Bool, false)
        XCTAssertEqual(reply["lastSaveFailed"] as? Bool, false)
        XCTAssertEqual(reply["savedAt"] as? Int, Int((TripFixtures.now.timeIntervalSince1970 * 1000).rounded()))
        XCTAssertEqual(trips(reply).map { $0["name"] as? String }, ["Lisbon", "Oslo"])
        XCTAssertEqual(store.tripNames(server: home), ["Lisbon", "Oslo"])
    }

    func testSyncWithSavingOffMakesNoFetchAndSavesNothing() async throws {
        settings.set(false)
        fetching.data = TripFixtures.reply(["Lisbon"])
        let reply = try await ask(["type": "sync"])
        XCTAssertEqual(fetching.calls, 0)
        XCTAssertEqual(reply["saving"] as? Bool, false)
        XCTAssertTrue(reply["savedAt"] is NSNull)
        XCTAssertTrue(trips(reply).isEmpty)
        XCTAssertNil(store.load(server: home))
    }

    func testStatusReportsSavingOffAfterItIsSwitchedOff() async throws {
        let reply = try await ask(["type": "setSaving", "on": false])
        XCTAssertEqual(reply["saving"] as? Bool, false)
    }

    func testStatusSaysWhetherTheFlightIsShownOnTheLockScreen() async throws {
        let reply = try await ask(["type": "status"])
        XCTAssertEqual(reply["lockScreenFlight"] as? Bool, true)
        XCTAssertTrue(JSONSerialization.isValidJSONObject(reply))
    }

    func testTurningTheLockScreenFlightOffEndsItAndAnswersWithTheStatus() async throws {
        try store.save(AnswerFixtures.reply([AnswerFixtures.trip(4, "Trip", [AnswerFixtures.flight(12, "2026-11-10T07:40", "2026-11-10T08:45")])]),
                       version: 1, for: home)
        await bridge.flights.refresh()
        XCTAssertEqual(activities.running, [12])
        let off = try await ask(["type": "setLockScreenFlight", "on": false])
        XCTAssertEqual(off["lockScreenFlight"] as? Bool, false)
        XCTAssertEqual(off["saving"] as? Bool, true)
        XCTAssertEqual(trips(off).count, 1, "the saved trips stay")
        XCTAssertEqual(activities.onScreen, [])
        let after = try await ask(["type": "status"])
        XCTAssertEqual(after["lockScreenFlight"] as? Bool, false)
        let on = try await ask(["type": "setLockScreenFlight", "on": true])
        XCTAssertEqual(on["lockScreenFlight"] as? Bool, true)
    }

    func testAPhoneWithoutLiveActivitiesSaysNothingOfTheSwitchAndRefusesIt() async throws {
        bridge.flights = flights(FakeFlightActivities(supported: false, allowed: false))
        let reply = try await ask(["type": "status"])
        XCTAssertNil(reply["lockScreenFlight"])
        do {
            _ = try await ask(["type": "setLockScreenFlight", "on": true])
            XCTFail("expected a refusal")
        } catch {
            XCTAssertEqual(error as? OfflineBridge.Failure, .unknownRequest)
        }
    }

    func testStatusReportsASyncInProgressAndAFailedSave() async throws {
        sync.state.began()
        sync.state.setFailed(true)
        let reply = try await ask(["type": "status"])
        XCTAssertEqual(reply["syncing"] as? Bool, true)
        XCTAssertEqual(reply["lastSaveFailed"] as? Bool, true)
        sync.state.ended()
        let after = try await ask(["type": "status"])
        XCTAssertEqual(after["syncing"] as? Bool, false)
    }

    func testStatusListsTheSavedTripsInOrderWithTheSavedAtDate() async throws {
        try store.save(TripFixtures.reply(["Lisbon", "Oslo"]), version: 1, for: home)
        settings.set(true)
        let reply = try await ask(["type": "status"])
        XCTAssertEqual(reply["saving"] as? Bool, true)
        let saved = try XCTUnwrap(store.load(server: home)?.savedAt)
        XCTAssertEqual(reply["savedAt"] as? Int, Int((saved.timeIntervalSince1970 * 1000).rounded()))
        let listed = trips(reply)
        XCTAssertEqual(listed.map { $0["id"] as? Int }, [1, 2])
        XCTAssertEqual(listed.map { $0["name"] as? String }, ["Lisbon", "Oslo"])
        XCTAssertEqual(listed.map { Set($0.keys) }, [["id", "name"], ["id", "name"]])
    }

    func testAnUnknownVersionOnDiskReadsAsNothingSaved() async throws {
        try store.save(TripFixtures.reply(["Lisbon"], version: 2), version: 2, for: home)
        let status = try await ask(["type": "status"])
        XCTAssertTrue(status["savedAt"] is NSNull)
        let loaded = try await ask(["type": "load"])
        XCTAssertTrue(trips(loaded).isEmpty)
    }

    func testLoadReturnsEachSavedTripAsSavedPlusTheSavedAtDate() async throws {
        try store.save(TripFixtures.reply(["Lisbon", "Oslo"]), version: 1, for: home)
        let reply = try await ask(["type": "load"])
        XCTAssertEqual(reply["version"] as? Int, 1)
        let saved = try XCTUnwrap(store.load(server: home))
        let stored = try XCTUnwrap(try JSONSerialization.jsonObject(with: saved.json) as? [String: Any])
        let storedTrips = try XCTUnwrap(stored["trips"] as? [[String: Any]])
        let loaded = trips(reply)
        XCTAssertEqual(loaded.count, 2)
        let millis = Int((saved.savedAt.timeIntervalSince1970 * 1000).rounded())
        for (index, entry) in loaded.enumerated() {
            XCTAssertEqual(entry["savedAt"] as? Int, millis)
            var rest = entry
            rest.removeValue(forKey: "savedAt")
            XCTAssertEqual(NSDictionary(dictionary: rest), NSDictionary(dictionary: storedTrips[index]))
        }
    }

    func testLoadPassesTheGateCodeAndTheCodesListThroughUnchanged() async throws {
        try store.save(TripFixtures.replyWithCode("Lisbon"), version: 1, for: home)
        let loaded = trips(try await ask(["type": "load"]))
        let entry = try XCTUnwrap(loaded.first)
        let codes = try XCTUnwrap(entry["codes"] as? [[String: Any]])
        XCTAssertEqual(codes.count, 1)
        XCTAssertEqual(codes.first?["segment_id"] as? Int, 5)
        XCTAssertEqual(codes.first?["type"] as? String, "image/png")
        XCTAssertEqual(codes.first?["data"] as? String, TripFixtures.pictureData)
        let segments = try XCTUnwrap((entry["trip"] as? [String: Any])?["segments"] as? [[String: Any]])
        XCTAssertEqual(NSDictionary(dictionary: try XCTUnwrap(segments.first?["gate_code"] as? [String: Any])),
                       NSDictionary(dictionary: ["state": "ready", "day": "2026-10-16"]))
        XCTAssertTrue(segments.last?["gate_code"] is NSNull)
    }

    func testLoadPassesEachSavedTripsCitiesToThePageUnchanged() async throws {
        let cities = ["DEN": "Denver", "GJT": "Grand Junction"]
        try store.save(TripFixtures.reply(["Lisbon", "Oslo"], cities: cities), version: 1, for: home)
        let reply = try await ask(["type": "load"])
        let loaded = trips(reply)
        XCTAssertEqual(loaded.count, 2)
        for entry in loaded {
            XCTAssertEqual(entry["cities"] as? [String: String], cities)
        }
    }

    func testLoadWithNothingSavedIsEmpty() async throws {
        let reply = try await ask(["type": "load"])
        XCTAssertEqual(reply["version"] as? Int, 1)
        XCTAssertTrue(trips(reply).isEmpty)
    }

    func testLoadDropsTripsThatEndedMoreThanThreeDaysAgo() async throws {
        try store.save(TripFixtures.reply(["Lisbon"], end: "2026-11-05"), version: 1, for: home)
        let later = TripFixtures.store(at: root.appendingPathComponent("trips"), now: TripFixtures.utc.date(from: DateComponents(year: 2026, month: 11, day: 9, hour: 12))!)
        let sync = OfflineSync(store: later, settings: settings, fetching: fetching, pages: pages, server: { [home] in home }, bearer: { nil })
        let answered = try await OfflineBridge(store: later, sync: sync, settings: settings).answer(["type": "load"], server: home)
        XCTAssertTrue(trips(answered).isEmpty)
    }

    func testRepliesAreWhatWebKitCanPassToThePage() async throws {
        try store.save(TripFixtures.reply(["Lisbon"]), version: 1, for: home)
        pending.hold(segmentId: 5, tripId: 7)
        here.found = ArrivalHereAnswer(segmentId: 5, tripId: 7)
        for body in [["type": "status"], ["type": "load"], ["type": "arrivalHere"], ["type": "pendingArrival"], ["type": "pendingArrival"]] {
            let reply = try await ask(body)
            XCTAssertTrue(JSONSerialization.isValidJSONObject(reply), "\(body)")
        }
    }

    func testSettingSavingOnOnlyTurnsTheFlagOn() async throws {
        try store.save(TripFixtures.reply(["Lisbon"]), version: 1, for: home)
        let reply = try await ask(["type": "setSaving", "on": true])
        XCTAssertEqual(reply["saving"] as? Bool, true)
        XCTAssertTrue(settings.isOn)
        XCTAssertEqual(trips(reply).count, 1)
        XCTAssertEqual(store.tripNames(server: home), ["Lisbon"])
    }

    func testSettingSavingOffPurgesTheSavedTripsAndThePages() async throws {
        settings.set(true)
        try store.save(TripFixtures.reply(["Lisbon"]), version: 1, for: home)
        try pages.save(["/": Data("<html/>".utf8)], build: "b", for: home)
        let reply = try await ask(["type": "setSaving", "on": false])
        XCTAssertEqual(reply["saving"] as? Bool, false)
        XCTAssertTrue(reply["savedAt"] is NSNull)
        XCTAssertTrue(trips(reply).isEmpty)
        XCTAssertFalse(settings.isOn)
        XCTAssertNil(store.load(server: home))
        XCTAssertFalse(pages.hasPage(for: home))
    }

    func testSettingSavingOffAndRemoveDeleteThePictureWithTheSavedTrips() async throws {
        settings.set(true)
        try store.save(TripFixtures.replyWithCode("Lisbon"), version: 1, for: home)
        _ = try await ask(["type": "setSaving", "on": false])
        XCTAssertNil(store.load(server: home))
        let loaded = trips(try await ask(["type": "load"]))
        XCTAssertTrue(loaded.isEmpty)
        try store.save(TripFixtures.replyWithCode("Lisbon"), version: 1, for: home)
        _ = try await ask(["type": "remove"])
        XCTAssertNil(store.load(server: home))
        let reloaded = trips(try await ask(["type": "load"]))
        XCTAssertTrue(reloaded.isEmpty)
    }

    func testLoadDropsThePictureWithATripThatEndedMoreThanThreeDaysAgo() async throws {
        let ended = TripFixtures.store(at: root.appendingPathComponent("trips"), now: TripFixtures.utc.date(from: DateComponents(year: 2026, month: 12, day: 20, hour: 12))!)
        try ended.save(TripFixtures.replyWithCode("Lisbon"), version: 1, for: home)
        let loaded = ended.load(server: home)
        XCTAssertTrue(loaded == nil || !String(decoding: loaded!.json, as: UTF8.self).contains(TripFixtures.pictureData))
    }

    func testRemovePurgesTheCopyAndLeavesTheFlagAlone() async throws {
        settings.set(true)
        try store.save(TripFixtures.reply(["Lisbon"]), version: 1, for: home)
        try pages.save(["/": Data("<html/>".utf8)], build: "b", for: home)
        let reply = try await ask(["type": "remove"])
        XCTAssertEqual(reply["saving"] as? Bool, true)
        XCTAssertTrue(reply["savedAt"] is NSNull)
        XCTAssertTrue(trips(reply).isEmpty)
        XCTAssertNil(store.load(server: home))
        XCTAssertFalse(pages.hasPage(for: home))
    }

    func testAPendingArrivalIsAnsweredOnceAndOnlyWithIds() async throws {
        pending.hold(segmentId: 5, tripId: 7)
        let first = try await ask(["type": "pendingArrival"])
        XCTAssertEqual(Set(first.keys), ["version", "segmentId", "tripId"])
        XCTAssertEqual(first["version"] as? Int, 1)
        XCTAssertEqual(first["segmentId"] as? Int, 5)
        XCTAssertEqual(first["tripId"] as? Int, 7)
        let second = try await ask(["type": "pendingArrival"])
        XCTAssertEqual(Set(second.keys), ["version", "segmentId", "tripId"])
        XCTAssertTrue(second["segmentId"] is NSNull)
        XCTAssertTrue(second["tripId"] is NSNull)
    }

    func testAnExpiredPendingArrivalIsNotAnswered() async throws {
        pending.hold(segmentId: 5, tripId: 7, now: Date().addingTimeInterval(-PendingArrival.lifetime - 5))
        let reply = try await ask(["type": "pendingArrival"])
        XCTAssertTrue(reply["segmentId"] is NSNull)
    }

    func testAPendingArrivalNeedsNothingSavedAndTouchesNothing() async throws {
        pending.hold(segmentId: 5, tripId: 7)
        let reply = try await ask(["type": "pendingArrival"])
        XCTAssertEqual(reply["tripId"] as? Int, 7)
        XCTAssertNil(store.load(server: home))
        XCTAssertTrue(here.asked.isEmpty)
    }

    func testArrivalHereIsAnsweredWithTheTwoIdsOfTheBookingTheAppFound() async throws {
        here.found = ArrivalHereAnswer(segmentId: 5, tripId: 7)
        let reply = try await ask(["type": "arrivalHere"])
        XCTAssertEqual(Set(reply.keys), ["version", "segmentId", "tripId"])
        XCTAssertEqual(reply["segmentId"] as? Int, 5)
        XCTAssertEqual(reply["tripId"] as? Int, 7)
        XCTAssertEqual(here.asked, [home])
    }

    func testArrivalHereWithNoBookingIsNull() async throws {
        let reply = try await ask(["type": "arrivalHere"])
        XCTAssertEqual(Set(reply.keys), ["version", "segmentId", "tripId"])
        XCTAssertTrue(reply["segmentId"] is NSNull)
        XCTAssertTrue(reply["tripId"] is NSNull)
    }

    func testARequestTheHandlerDoesNotKnowFails() async {
        let bodies: [Any] = [["type": "delete"], ["type": 3], ["nothing": true], "status", 7, ["type": "setSaving"], ["type": "setSaving", "on": "yes"],
                            ["type": "setLockScreenFlight"], ["type": "setLockScreenFlight", "on": "no"]]
        for body in bodies {
            do {
                _ = try await ask(body)
                XCTFail("\(body) should have been refused")
            } catch {
                XCTAssertEqual(error as? OfflineBridge.Failure, .unknownRequest)
            }
        }
        XCTAssertTrue(settings.isOn)
        XCTAssertEqual(bridge.flights.flightOnLockScreen, true)
    }

    func testTheServersOwnPageIsTrusted() {
        XCTAssertTrue(BridgeOrigin.accepts(scheme: "https", host: "waypoint.example.com", port: 0, isMainFrame: true, server: home))
        XCTAssertTrue(BridgeOrigin.accepts(scheme: "HTTPS", host: "Waypoint.Example.com", port: 443, isMainFrame: true, server: home))
        XCTAssertTrue(BridgeOrigin.accepts(scheme: "http", host: "192.168.1.20", port: 8080, isMainFrame: true, server: URL(string: "http://192.168.1.20:8080")!))
    }

    func testTheCachedPageIsTrusted() {
        XCTAssertTrue(BridgeOrigin.accepts(scheme: "waypoint-offline", host: "waypoint.offline", port: 0, isMainFrame: true, server: home))
    }

    func testNothingElseIsTrusted() {
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "https", host: "waypoint.example.com", port: 0, isMainFrame: false, server: home), "a frame is not the main page")
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "https", host: "evil.example.com", port: 0, isMainFrame: true, server: home))
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "http", host: "waypoint.example.com", port: 0, isMainFrame: true, server: home))
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "https", host: "waypoint.example.com", port: 8443, isMainFrame: true, server: home))
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "waypoint-offline", host: "evil.example", port: 0, isMainFrame: true, server: home))
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "waypoint-offline", host: "waypoint.offline", port: 0, isMainFrame: false, server: home))
        XCTAssertFalse(BridgeOrigin.accepts(scheme: "file", host: "", port: 0, isMainFrame: true, server: home))
    }
}
