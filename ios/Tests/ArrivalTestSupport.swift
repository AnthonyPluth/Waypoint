import XCTest
@testable import Waypoint

final class FakeArrivalLocations: ArrivalLocationManaging, @unchecked Sendable {
    var authorization: ArrivalAuthorization
    var hasPreciseLocation = true
    private(set) var regions: [String: PlacePoint] = [:]
    private(set) var radii: [String: Double] = [:]
    private(set) var exits: Set<String> = []
    private(set) var requests: [String] = []
    private(set) var starts: [String] = []

    init(_ authorization: ArrivalAuthorization = .notDetermined) {
        self.authorization = authorization
    }

    var isAllowed: Bool { authorization == .whenInUse || authorization == .always }
    var monitoredIds: [String] { regions.keys.sorted() }

    func requestWhenInUse() {
        requests.append("whenInUse")
    }

    func requestAlways() {
        requests.append("always")
    }

    func monitor(id: String, latitude: Double, longitude: Double, radius: Double, notifyOnExit: Bool) {
        regions[id] = PlacePoint(latitude: latitude, longitude: longitude)
        radii[id] = radius
        if notifyOnExit { exits.insert(id) } else { exits.remove(id) }
        starts.append(id)
    }

    func stopMonitoring(id: String) {
        regions[id] = nil
        radii[id] = nil
        exits.remove(id)
    }
}

final class FakeArrivalNotifications: ArrivalNotifying, @unchecked Sendable {
    var allowed = true
    var beforeAllowsAlerts: (() async -> Void)?
    private(set) var requested = 0
    private(set) var posted: [ArrivalNotice] = []
    private(set) var scheduled: [(notice: ArrivalNotice, after: TimeInterval)] = []
    private(set) var current: [String] = []
    private(set) var pushed: Set<String> = []

    func allowsAlerts() async -> Bool {
        await beforeAllowsAlerts?()
        return allowed
    }

    func requestAlerts() async {
        requested += 1
    }

    func post(_ notice: ArrivalNotice) async {
        posted.append(notice)
        current.append(notice.id)
    }

    func schedule(_ notice: ArrivalNotice, after seconds: TimeInterval) async {
        scheduled.append((notice, seconds))
        current.append(notice.id)
    }

    func arrivalIds() async -> [String] {
        current.filter(ArrivalWatch.isNoticeId)
    }

    func ownIds() async -> [String] {
        current.filter { ArrivalWatch.isNoticeId($0) && !pushed.contains($0) }
    }

    func remove(ids: [String]) async {
        current.removeAll { ids.contains($0) }
    }

    func leaveDelivered(_ id: String) {
        current.append(id)
        if id.hasPrefix(ArrivalWatch.loungePrefix) { pushed.insert(id) }
    }
}

final class FakeArrivalGeocoder: AddressGeocoding, @unchecked Sendable {
    var answers: [String: PlacePoint] = [:]
    var duringAsk: (() async -> Void)?
    private(set) var asked: [String] = []

    func point(for address: String) async -> PlacePoint? {
        asked.append(address)
        await duringAsk?()
        return answers[address]
    }
}

final class FakeArrivalFix: ArrivalFixing, @unchecked Sendable {
    var isAllowed = true
    var point: PlacePoint?
    private(set) var requests = 0
    var whileLooking: (() -> Void)?

    func current() async -> PlacePoint? {
        requests += 1
        whileLooking?()
        return point
    }
}

final class FakeArrivalLanding: ArrivalLanding, @unchecked Sendable {
    private(set) var told: [(segmentId: Int, closes: Date, server: URL)] = []
    private(set) var clears = 0
    var alreadyTold: Set<Int> = []

    func unsent(_ segmentIds: [Int], server: URL) async -> [Int] {
        segmentIds.filter { !alreadyTold.contains($0) }
    }

    func arrived(segmentId: Int, closes: Date, server: URL) async {
        told.append((segmentId, closes, server))
        alreadyTold.insert(segmentId)
    }

    func cleared() async {
        clears += 1
    }

    var ids: [Int] { told.map(\.segmentId) }
}

final class FakeLandedSender: LandedSending, @unchecked Sendable {
    var replies: [LandedReply] = []
    private(set) var sent: [(segmentId: Int, server: URL)] = []
    var beforeReply: (() async -> Void)?

    func send(segmentId: Int, server: URL) async -> LandedReply {
        sent.append((segmentId, server))
        await beforeReply?()
        return replies.isEmpty ? .told : replies.removeFirst()
    }
}

final class FakeArrivalHere: ArrivalHereAnswering, @unchecked Sendable {
    var found: ArrivalHereAnswer?
    private(set) var asked: [URL] = []
    private(set) var backgrounds = 0

    func answer(server: URL) async -> ArrivalHereAnswer? {
        asked.append(server)
        return found
    }

    func backgrounded() async {
        backgrounds += 1
    }
}

final class ArrivalGate: @unchecked Sendable {
    private let lock = NSLock()
    private var isOpen = false
    private var waiting: [CheckedContinuation<Void, Never>] = []

    func wait() async {
        await withCheckedContinuation { continuation in
            lock.lock()
            if isOpen {
                lock.unlock()
                continuation.resume()
            } else {
                waiting.append(continuation)
                lock.unlock()
            }
        }
    }

    func open() {
        lock.lock()
        isOpen = true
        let released = waiting
        waiting = []
        lock.unlock()
        for continuation in released { continuation.resume() }
    }
}

final class ArrivalClock: @unchecked Sendable {
    var date: Date

    init(_ date: Date) {
        self.date = date
    }
}

final class ArrivalFlag: @unchecked Sendable {
    var value: Bool

    init(_ value: Bool) {
        self.value = value
    }
}

final class ArrivalFakeSaves: OfflineFetching, @unchecked Sendable {
    var data = Data()
    var status = 200

    func fetch(server: URL, bearer: String?) async throws -> (data: Data, status: Int) {
        (data, status)
    }
}

final class ArrivalRecordingWatch: ArrivalWatching, @unchecked Sendable {
    private(set) var saves: [URL] = []
    private(set) var clears = 0

    func saved(server: URL) async {
        saves.append(server)
    }

    func cleared() async {
        clears += 1
    }
}

enum ArrivalFixtures {
    static let utc: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    static func moment(_ year: Int, _ month: Int, _ day: Int, _ hour: Int, _ minute: Int = 0, zone: String = "America/Denver") -> Date {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: zone)!
        return calendar.date(from: DateComponents(year: year, month: month, day: day, hour: hour, minute: minute))!
    }

    static let lot = PlacePoint(latitude: 39.7392, longitude: -104.9903)
    static let inn = PlacePoint(latitude: 39.75, longitude: -105.0)
    static let counter = PlacePoint(latitude: 39.8, longitude: -104.8)
    /// An airport, far from `lot`, and a lot beside it.
    static let airport = PlacePoint(latitude: 39.8561, longitude: -104.6737)
    static let airportLot = PlacePoint(latitude: 39.8601, longitude: -104.6701)

    static func segment(_ id: Int, _ kind: String, start: String, end: String, address: String?, status: String = "confirmed",
                        origin: String? = nil, gateCode: String? = nil) -> [String: Any] {
        var details: [String: Any] = ["seat": "12A", "phone": "555-0100"]
        if let address { details["address"] = address }
        var made: [String: Any] = ["id": id, "kind": kind, "status": status, "start_local": start, "start_zone": "America/Denver",
                                   "end_local": end, "end_zone": "America/Denver", "confirmation": "ABC123", "details": details]
        if let origin { made["origin"] = origin }
        if let gateCode { made["gate_code"] = ["state": gateCode, "day": "2026-12-01"] }
        return made
    }

    /// A parking booking whose gate code's picture is ready, at the lot named `lotName`, for the airport `DEN` on the same trip.
    static func readyParking(_ id: Int = 1, address: String? = "1 Main St", lotName: String? = "Lot B") -> [String: Any] {
        segment(id, "parking", start: "2026-12-01T09:00", end: "2026-12-05T18:00", address: address, origin: lotName, gateCode: "ready")
    }

    static func flight(_ id: Int, start: String = "2026-12-01T18:00", origin: String = "DEN", destination: String = "ORD") -> [String: Any] {
        segment(id, "flight", start: start, end: "2026-12-01T21:00", address: nil, origin: origin).merging(["destination": destination]) { _, new in new }
    }

    static let denver: [String: Any] = ["code": "DEN", "latitude": 39.8561, "longitude": -104.6737]
    static let chicago: [String: Any] = ["code": "ORD", "latitude": 41.9742, "longitude": -87.9073]
    static let ohare = PlacePoint(latitude: 41.9742, longitude: -87.9073)

    static func lounges(_ segmentId: Int, iata: String = "DEN", connection: Bool = false) -> [String: Any] {
        ["segment_id": segmentId, "iata": iata, "connection": connection,
         "lounges": [["name": "Admirals Club", "terminal": "B"], ["name": "Club Aspire", "terminal": "C"], ["name": "The Club", "terminal": NSNull()],
                     ["name": "Sky Lounge", "terminal": "A"]]]
    }

    static func parking(_ id: Int = 1, address: String? = "1 Main St") -> [String: Any] {
        segment(id, "parking", start: "2026-12-01T09:00", end: "2026-12-05T18:00", address: address)
    }

    static func rental(_ id: Int = 2, address: String? = "2 Rental Rd") -> [String: Any] {
        segment(id, "car", start: "2026-12-01T10:00", end: "2026-12-05T10:00", address: address)
    }

    static func hotel(_ id: Int = 3, address: String? = "3 Inn Ave") -> [String: Any] {
        segment(id, "hotel", start: "2026-12-01T15:00", end: "2026-12-05T11:00", address: address)
    }

    static func tripsJSON(_ segments: [[String: Any]], airports: [[String: Any]] = [], lounges: [[String: Any]] = [], travelling: [Int]? = nil) -> Data {
        var entry: [String: Any] = ["trip": ["id": 7, "name": "Denver", "start_date": "2026-12-01", "end_date": "2026-12-08",
                                             "segments": segments] as [String: Any],
                                    "messages": [] as [Any], "codes": [] as [Any],
                                    "travelling": travelling ?? segments.filter { $0["kind"] as? String == "flight" }.compactMap { $0["id"] as? Int }]
        if !airports.isEmpty { entry["airports"] = airports }
        if !lounges.isEmpty { entry["lounges"] = lounges }
        return try! JSONSerialization.data(withJSONObject: ["version": 1, "trips": [entry]])
    }
}

/// One phone: a store, a clock, the fake location manager and notification centre, and a watch over them.
final class ArrivalRig {
    let root: URL
    let suite: String
    let defaults: UserDefaults
    let store: OfflineStore
    let clock: ArrivalClock
    let protectedData: ArrivalFlag
    let locations: FakeArrivalLocations
    let notifications: FakeArrivalNotifications
    let geocoder: FakeArrivalGeocoder
    let home: URL
    let places: ArrivalPlaces
    let watch: ArrivalWatch
    let fix: FakeArrivalFix
    let here: ArrivalHere
    let landing: FakeArrivalLanding

    init(authorization: ArrivalAuthorization = .always, at start: Date = ArrivalFixtures.moment(2026, 11, 30, 12)) {
        let rootFolder = FileManager.default.temporaryDirectory.appendingPathComponent("arrival-watch-\(UUID().uuidString)", isDirectory: true)
        let suiteName = "arrival-watch-\(UUID().uuidString)"
        let suiteDefaults = UserDefaults(suiteName: suiteName)!
        let storeNow = ArrivalFixtures.moment(2026, 11, 10, 12)
        let offlineStore = OfflineStore(root: rootFolder, calendar: ArrivalFixtures.utc, now: { storeNow })
        let time = ArrivalClock(start)
        let flag = ArrivalFlag(true)
        let manager = FakeArrivalLocations(authorization)
        let center = FakeArrivalNotifications()
        let lookups = FakeArrivalGeocoder()
        let server = URL(string: "https://waypoint.example.com")!
        let found = ArrivalPlaces(store: offlineStore, geocoder: lookups, permission: manager, calendar: ArrivalFixtures.utc,
                                  now: { time.date })
        let looking = FakeArrivalFix()
        let telling = FakeArrivalLanding()
        fix = looking
        landing = telling
        here = ArrivalHere(places: found, fix: looking, settings: OfflineSettings(defaults: suiteDefaults),
                           protectedDataAvailable: { flag.value }, now: { time.date }, landing: telling)
        root = rootFolder
        suite = suiteName
        defaults = suiteDefaults
        store = offlineStore
        clock = time
        protectedData = flag
        locations = manager
        notifications = center
        geocoder = lookups
        home = server
        places = found
        watch = ArrivalWatch(store: offlineStore, places: found, locations: manager, notifications: center,
                             asks: ArrivalAsks(defaults: suiteDefaults), settings: OfflineSettings(defaults: suiteDefaults),
                             server: { server }, protectedDataAvailable: { flag.value }, now: { time.date }, landing: telling)
    }

    func cleanUp() {
        try? FileManager.default.removeItem(at: root)
        defaults.removePersistentDomain(forName: suite)
    }

    func save(_ segments: [[String: Any]], airports: [[String: Any]] = [], lounges: [[String: Any]] = [], travelling: [Int]? = nil) {
        try! store.save(ArrivalFixtures.tripsJSON(segments, airports: airports, lounges: lounges, travelling: travelling), version: 1, for: home)
    }

    func makeSync(data: Data = Data(), status: Int = 200, hasServer: Bool = true, using saves: ArrivalFakeSaves? = nil) -> OfflineSync {
        let fetching = saves ?? ArrivalFakeSaves()
        fetching.data = data
        fetching.status = status
        let address = home
        return OfflineSync(store: store, settings: OfflineSettings(defaults: defaults), fetching: fetching, arrival: places,
                           server: { hasServer ? address : nil }, bearer: { "wpa_token" }, watching: watch)
    }

    var arrivalText: String? {
        store.loadArrival(server: home).flatMap { String(data: $0, encoding: .utf8) }
    }

    var arrivalFile: URL {
        root.appendingPathComponent(OfflineStore.folderName(for: home), isDirectory: true).appendingPathComponent("arrival-watch.json")
    }
}
