import CoreLocation
import Foundation
import UIKit
import UserNotifications

enum ArrivalAuthorization: Equatable {
    case notDetermined
    case denied
    case whenInUse
    case always
}

enum ArrivalLocationEvent: Equatable {
    case entered(String)
    case exited(String)
    case authorizationChanged
}

/// What `ArrivalWatch` needs of the system's location manager. Only region monitoring and the two authorization requests: the app never
/// asks for a location fix here, and nothing keeps one.
protocol ArrivalLocationManaging: LocationPermission, AnyObject {
    var authorization: ArrivalAuthorization { get }
    var hasPreciseLocation: Bool { get }
    var monitoredIds: [String] { get }
    func requestWhenInUse()
    func requestAlways()
    func monitor(id: String, latitude: Double, longitude: Double, radius: Double, notifyOnExit: Bool)
    func stopMonitoring(id: String)
}

extension ArrivalLocationManaging {
    func monitor(id: String, latitude: Double, longitude: Double, radius: Double) {
        monitor(id: id, latitude: latitude, longitude: longitude, radius: radius, notifyOnExit: false)
    }
}

final class LiveArrivalLocations: NSObject, ArrivalLocationManaging, CLLocationManagerDelegate, @unchecked Sendable {
    private let manager = CLLocationManager()
    private let lock = NSLock()
    private var pendingStarts: Set<String> = []
    private var pendingStops: Set<String> = []
    var onEvent: (@Sendable (ArrivalLocationEvent) -> Void)?

    override init() {
        super.init()
        manager.delegate = self
    }

    var authorization: ArrivalAuthorization {
        switch manager.authorizationStatus {
        case .authorizedAlways: return .always
        case .authorizedWhenInUse: return .whenInUse
        case .notDetermined: return .notDetermined
        default: return .denied
        }
    }

    var isAllowed: Bool {
        let current = authorization
        return current == .whenInUse || current == .always
    }

    var hasPreciseLocation: Bool { manager.accuracyAuthorization == .fullAccuracy }

    /// What the system holds, plus starts and minus stops that were asked for and have not run on the main queue yet, so a read right after a
    /// call sees the call.
    var monitoredIds: [String] {
        let held = Set(manager.monitoredRegions.map(\.identifier))
        lock.lock()
        defer { lock.unlock() }
        return held.union(pendingStarts).subtracting(pendingStops).sorted()
    }

    func requestWhenInUse() {
        DispatchQueue.main.async { [manager] in manager.requestWhenInUseAuthorization() }
    }

    func requestAlways() {
        DispatchQueue.main.async { [manager] in manager.requestAlwaysAuthorization() }
    }

    func monitor(id: String, latitude: Double, longitude: Double, radius: Double, notifyOnExit: Bool) {
        let region = CLCircularRegion(center: CLLocationCoordinate2D(latitude: latitude, longitude: longitude), radius: radius, identifier: id)
        region.notifyOnEntry = true
        region.notifyOnExit = notifyOnExit
        lock.lock()
        pendingStarts.insert(id)
        pendingStops.remove(id)
        lock.unlock()
        DispatchQueue.main.async { [self, manager] in
            manager.startMonitoring(for: region)
            lock.lock()
            pendingStarts.remove(id)
            lock.unlock()
        }
    }

    func stopMonitoring(id: String) {
        lock.lock()
        pendingStops.insert(id)
        pendingStarts.remove(id)
        lock.unlock()
        DispatchQueue.main.async { [self, manager] in
            for region in manager.monitoredRegions where region.identifier == id {
                manager.stopMonitoring(for: region)
            }
            lock.lock()
            pendingStops.remove(id)
            lock.unlock()
        }
    }

    func locationManager(_ manager: CLLocationManager, didEnterRegion region: CLRegion) {
        onEvent?(.entered(region.identifier))
    }

    func locationManager(_ manager: CLLocationManager, didExitRegion region: CLRegion) {
        onEvent?(.exited(region.identifier))
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        onEvent?(.authorizationChanged)
    }
}

/// An arrival notification's content (design frames A1a and A1b). It may name the place (a parking lot or hotel by its name, an airport by its
/// code) and an airport's lounges: owner decision, #980, 2026-12-05. Never a coordinate, an address, a confirmation number or a code; its user info
/// holds the two ids and nothing else.
struct ArrivalNotice: Equatable {
    let id: String
    let segmentId: Int
    let tripId: Int
    let title: String
    let body: String
    /// A lounge alert for a departure airport comes this long after entering its circle.
    let delay: TimeInterval?

    init(_ place: ArrivalPlace) {
        id = ArrivalWatch.noticeId(place)
        segmentId = place.segmentId
        tripId = place.tripId
        delay = place.kind == .loungeDeparture ? ArrivalRules.departureDelay : nil
        switch place.kind {
        case .parking:
            title = "Your parking code is ready"
            body = place.name.map { "You’re near \($0). Tap to show the QR code." } ?? "You’re near your parking booking. Tap to show the QR code."
        case .rentalPickup:
            title = "Your rental pickup is near"
            body = "Tap to show your confirmation number."
        case .hotel:
            title = place.name.map { "You’re near \($0)" } ?? "You’re near your hotel"
            body = "Tap to show your check-in details."
        case .flightArrival:
            title = ""
            body = ""
        case .loungeDeparture, .loungeConnection:
            title = place.iata.map { "Lounges at \($0)" } ?? "Lounges at your airport"
            body = Self.loungeLine(place.lounges ?? [])
        }
    }

    static let loungesShown = 3

    /// The lounges' names with their terminals, a few and a count of the rest: "Admirals Club (3), Club Aspire (5), 2 more".
    static func loungeLine(_ lounges: [ArrivalLounge]) -> String {
        var parts = lounges.prefix(loungesShown).map { lounge -> String in
            guard let terminal = lounge.terminal, !terminal.isEmpty else { return lounge.name }
            return "\(lounge.name) (\(terminal))"
        }
        if lounges.count > loungesShown { parts.append("\(lounges.count - loungesShown) more") }
        return parts.joined(separator: ", ")
    }

    /// Alerts only: no sound, no badge, passive. The user info holds the two ids and nothing else.
    func content() -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = nil
        content.interruptionLevel = .passive
        content.userInfo = ["segmentId": segmentId, "tripId": tripId]
        return content
    }
}

protocol ArrivalNotifying: Sendable {
    func allowsAlerts() async -> Bool
    func requestAlerts() async
    func post(_ notice: ArrivalNotice) async
    /// Posts the notice after `seconds`, by the system, so it comes even if the app is not running; `remove(ids:)` takes it back before then.
    func schedule(_ notice: ArrivalNotice, after seconds: TimeInterval) async
    func arrivalIds() async -> [String]
    /// The ids the phone posted or scheduled itself: the server's landing push shares `lounge-<id>` and is never the phone's to remove.
    func ownIds() async -> [String]
    func remove(ids: [String]) async
}

struct LiveArrivalNotifications: ArrivalNotifying {
    func allowsAlerts() async -> Bool {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        let status = settings.authorizationStatus
        return (status == .authorized || status == .provisional) && settings.alertSetting == .enabled
    }

    func requestAlerts() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert])
    }

    func post(_ notice: ArrivalNotice) async {
        let request = UNNotificationRequest(identifier: notice.id, content: notice.content(), trigger: nil)
        try? await UNUserNotificationCenter.current().add(request)
    }

    func schedule(_ notice: ArrivalNotice, after seconds: TimeInterval) async {
        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: max(1, seconds), repeats: false)
        let request = UNNotificationRequest(identifier: notice.id, content: notice.content(), trigger: trigger)
        try? await UNUserNotificationCenter.current().add(request)
    }

    func arrivalIds() async -> [String] {
        let center = UNUserNotificationCenter.current()
        let pending = await center.pendingNotificationRequests().map(\.identifier)
        let delivered = await center.deliveredNotifications().map { $0.request.identifier }
        return Array(Set(pending + delivered)).filter(ArrivalWatch.isNoticeId).sorted()
    }

    func ownIds() async -> [String] {
        let center = UNUserNotificationCenter.current()
        let pending = await center.pendingNotificationRequests().map(\.identifier)
        let delivered = await center.deliveredNotifications().filter { !($0.request.trigger is UNPushNotificationTrigger) }.map { $0.request.identifier }
        return Array(Set(pending + delivered)).filter(ArrivalWatch.isNoticeId).sorted()
    }

    func remove(ids: [String]) async {
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: ids)
        center.removeDeliveredNotifications(withIdentifiers: ids)
    }
}

/// Which of iOS's asks have been made, per phone: kept across sign-outs and purges, because iOS itself never asks again after an answer.
struct ArrivalAsks: @unchecked Sendable {
    enum Step: String {
        case whenInUse = "arrivalAskedLocation"
        case always = "arrivalAskedAlways"
        case notifications = "arrivalAskedNotifications"
    }

    let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    func done(_ step: Step) -> Bool { defaults.bool(forKey: step.rawValue) }

    func mark(_ step: Step) {
        defaults.set(true, forKey: step.rawValue)
    }
}

/// A watched booking in the arrival file, with when it last brought up a notification (a lounge alert for a departure airport: when it is
/// due, 15 minutes after entering, and nil again if the phone left first). The file holds no address, confirmation number or code.
struct ArrivalWatched: Codable, Equatable {
    let place: ArrivalPlace
    var notifiedAt: Date?
}

struct ArrivalFileContent: Codable, Equatable {
    let version: Int
    var watched: [ArrivalWatched]
}

/// The frequency rules of design point 5, decided from a watched entry and the time alone.
enum ArrivalRules {
    static let parkingRepeat: TimeInterval = 4 * 3600
    /// How long after entering a departure airport's circle its lounge alert comes.
    static let departureDelay: TimeInterval = 15 * 60

    /// A rental pickup, hotel or connection lounge alert that has notified is done: it keeps its history and its delivered notification until
    /// the window ends, but no longer holds a region. A departure lounge alert is done once it is due; until then its region stays, to take the
    /// alert back if the phone leaves. `now` left out means the alert is taken as due.
    static func finished(_ watched: ArrivalWatched, at now: Date = .distantFuture) -> Bool {
        guard let at = watched.notifiedAt else { return false }
        switch watched.place.kind {
        case .parking: return false
        case .rentalPickup, .hotel, .loungeConnection, .flightArrival: return true
        case .loungeDeparture: return now >= at
        }
    }

    /// Whether the phone is waiting for a departure lounge alert to come due.
    static func pending(_ watched: ArrivalWatched, at now: Date) -> Bool {
        watched.place.kind == .loungeDeparture && (watched.notifiedAt.map { now < $0 } ?? false)
    }

    static func shouldNotify(_ watched: ArrivalWatched, at now: Date) -> Bool {
        let place = watched.place
        guard now >= place.opens, now < place.closes else { return false }
        guard let last = watched.notifiedAt else { return true }
        switch place.kind {
        case .parking: return now.timeIntervalSince(last) >= parkingRepeat
        case .rentalPickup, .hotel, .loungeDeparture, .loungeConnection, .flightArrival: return false
        }
    }
}

/// What the phone does when it finds itself inside a flight's arrival circle: tells the server, once for each flight, by the flight's id alone.
/// The sending is done by `LandedSignal`; nothing here names a request, a coordinate or a time.
protocol ArrivalLanding: Sendable {
    /// The flights among `segmentIds` that the server has not been told of yet.
    func unsent(_ segmentIds: [Int], server: URL) async -> [Int]
    /// The phone is inside this flight's arrival circle: tell the server, or keep it to tell when it can, until `closes`.
    func arrived(segmentId: Int, closes: Date, server: URL) async
    /// A purge, saving switched off or location taken away: whatever waits to be told is dropped.
    func cleared() async
}

struct ArrivalStanding: Equatable {
    let authorization: ArrivalAuthorization
    let precise: Bool
}

protocol ArrivalWatching: Sendable {
    func saved(server: URL) async
    func cleared() async
}

/// Region monitoring for the places `ArrivalPlaces` found, the permission asks that make it possible and the arrival notification (design
/// `docs/design/arrival-codes/`, points 2 to 6). There is no switch: iOS's own permissions are the opt-in.
///
/// The phone's location never leaves the phone and is never stored: the only inputs are iOS's region-entry events and the authorization
/// status, and the only outputs are regions, a local notification and the arrival file (ids, kind, window, circle centre and radius, and
/// when each alert last fired). Nothing here
/// makes a request or logs; `tests/test_ios_arrival_privacy.py` holds that. A wake-up reads the arrival file only, never the saved trips,
/// which iOS keeps unreadable while the phone is locked.
actor ArrivalWatch: ArrivalWatching {
    static let regionPrefix = "arrival-"
    static let maxRegions = 15
    static let fileVersion = 1

    static func regionId(_ segmentId: Int) -> String { "\(regionPrefix)\(segmentId)" }
    /// A flight's arrival circle: its own id, because the flight's lounge alert may share the flight's segment id.
    static func landedId(_ segmentId: Int) -> String { "\(regionPrefix)landed-\(segmentId)" }
    /// The wider circle of a parking booking with a ready code, watched alongside its lot's.
    static func approachId(_ segmentId: Int) -> String { "\(regionPrefix)approach-\(segmentId)" }
    static let loungePrefix = "lounge-"
    /// A lounge alert's identifier: the phone's own and the server's push (its collapse id) share it, so one replaces the other and the phone
    /// can tell the push came first.
    static func loungeId(_ segmentId: Int) -> String { "\(loungePrefix)\(segmentId)" }

    static func isNoticeId(_ id: String) -> Bool { id.hasPrefix(regionPrefix) || id.hasPrefix(loungePrefix) }

    /// The booking a region belongs to, and whether it is the approach circle.
    static func parse(regionId id: String) -> (segmentId: Int, approach: Bool, landed: Bool)? {
        guard id.hasPrefix(regionPrefix) else { return nil }
        let rest = String(id.dropFirst(regionPrefix.count))
        if rest.hasPrefix("approach-") {
            return Int(rest.dropFirst("approach-".count)).map { ($0, true, false) }
        }
        if rest.hasPrefix("landed-") {
            return Int(rest.dropFirst("landed-".count)).map { ($0, false, true) }
        }
        return Int(rest).map { ($0, false, false) }
    }

    /// The circles to watch for a booking: its own, and for a parking booking with a ready code that has not notified, the approach circle.
    struct Circle: Equatable {
        let id: String
        let latitude: Double
        let longitude: Double
        let radius: Double
        let notifyOnExit: Bool
    }

    static func circles(for watched: ArrivalWatched) -> [Circle] {
        let place = watched.place
        var found = [Circle(id: place.kind.isFlightArrival ? landedId(place.segmentId) : regionId(place.segmentId), latitude: place.latitude, longitude: place.longitude, radius: place.radius,
                            notifyOnExit: place.kind == .loungeDeparture)]
        if place.kind == .parking, watched.notifiedAt == nil, let approach = place.approach {
            found.append(Circle(id: approachId(place.segmentId), latitude: approach.latitude, longitude: approach.longitude,
                                radius: approach.radius, notifyOnExit: false))
        }
        return found
    }

    /// The notification a booking's alert goes by.
    static func noticeId(_ place: ArrivalPlace) -> String {
        if place.kind.isFlightArrival { return landedId(place.segmentId) }
        return place.kind.isLounge ? loungeId(place.segmentId) : regionId(place.segmentId)
    }

    static let shared: ArrivalWatch = {
        let live = LiveArrivalLocations()
        let watch = ArrivalWatch(
            places: ArrivalPlaces(permission: live),
            locations: live,
            notifications: LiveArrivalNotifications(),
            server: { await ServerSession.shared.server },
            signedOut: { await ServerSession.shared.standing() == .notConnected },
            protectedDataAvailable: { await MainActor.run { UIApplication.shared.isProtectedDataAvailable } },
            landing: LandedSignal.shared)
        live.onEvent = { event in
            Task { await watch.handle(event) }
        }
        return watch
    }()

    /// Makes the manager exist from the first moment of a launch, so a region wake-up has a delegate to reach.
    static func listen() {
        _ = shared
    }

    private enum Chain {
        case idle
        case awaitingLocation
        case awaitingAlways
    }

    private let store: OfflineStore
    private let places: ArrivalPlaces
    private let locations: ArrivalLocationManaging
    private let notifications: ArrivalNotifying
    private let landing: ArrivalLanding?
    private let asks: ArrivalAsks
    private let settings: OfflineSettings
    private let currentServer: @Sendable () async -> URL?
    private let signedOut: @Sendable () async -> Bool
    private let protectedDataAvailable: @Sendable () async -> Bool
    private let now: @Sendable () -> Date
    private var foreground = false
    private var chain: Chain = .idle
    private var epoch = 0
    private var refreshTail: Task<Void, Never>?
    private var refreshTasks: [Int: Task<Void, Never>] = [:]
    private var refreshCounter = 0
    private var lastSeen: ArrivalStanding

    init(store: OfflineStore = .shared,
         places: ArrivalPlaces,
         locations: ArrivalLocationManaging,
         notifications: ArrivalNotifying,
         asks: ArrivalAsks = ArrivalAsks(),
         settings: OfflineSettings = OfflineSettings(),
         server: @escaping @Sendable () async -> URL?,
         signedOut: @escaping @Sendable () async -> Bool = { true },
         protectedDataAvailable: @escaping @Sendable () async -> Bool = { true },
         now: @escaping @Sendable () -> Date = { Date() },
         landing: ArrivalLanding? = nil) {
        self.store = store
        self.places = places
        self.locations = locations
        self.notifications = notifications
        self.landing = landing
        self.asks = asks
        self.settings = settings
        self.currentServer = server
        self.signedOut = signedOut
        self.protectedDataAvailable = protectedDataAvailable
        self.now = now
        self.lastSeen = ArrivalStanding(authorization: locations.authorization, precise: locations.hasPreciseLocation)
    }

    // MARK: When the app is used

    func foregrounded() {
        foreground = true
    }

    /// The app became active: asks that were waiting can be made, and the places and regions are rebuilt from the saved copy (which also
    /// resumes watching after location was turned back on in iOS Settings, with no new ask).
    func activated() async {
        foreground = true
        guard let server = await currentServer() else {
            if await signedOut() { await cleared() }
            return
        }
        await askIfNeeded(server: server)
        await refresh(server: server)
    }

    func backgrounded() {
        foreground = false
        chain = .idle
    }

    /// After a save of the trips: the asks, if a booking qualifies, then the places and the regions.
    func saved(server: URL) async {
        await askIfNeeded(server: server)
        await refresh(server: server)
    }

    /// Everything stopped and removed: a purge (sign-out, 401 or 403, saving off, server change, no server). The files are the store's to
    /// delete; this stops the regions and takes back every arrival notification, the server's landing push included (it names a flight).
    func cleared() async {
        epoch += 1
        for task in refreshTasks.values { task.cancel() }
        stopRegions()
        await landing?.cleared()
        await removeNotifications(includingPushes: true) { _ in true }
    }

    func handle(_ event: ArrivalLocationEvent) async {
        switch event {
        case .entered(let id): await entered(id)
        case .exited(let id): await exited(id)
        case .authorizationChanged: await authorizationChanged()
        }
    }

    // MARK: The asks (design frames C1a to C1c)

    private func askIfNeeded(server: URL) async {
        guard canAskLocation() else { return }
        guard await places.qualifies(server: server), canAskLocation() else { return }
        asks.mark(.whenInUse)
        chain = .awaitingLocation
        locations.requestWhenInUse()
    }

    private func canAskLocation() -> Bool {
        foreground && settings.isOn && !asks.done(.whenInUse) && locations.authorization == .notDetermined
    }

    /// The Always upgrade follows an allowed While Using straight away, and notifications follow Always: each is made only as the answer to the
    /// one before it, in this launch, so turning location back on in iOS Settings later never asks again.
    private func continueAsks() async {
        let status = locations.authorization
        switch (chain, status) {
        case (.idle, _), (.awaitingLocation, .notDetermined), (.awaitingAlways, .whenInUse):
            return
        case (.awaitingLocation, .whenInUse):
            chain = .awaitingAlways
            asks.mark(.always)
            locations.requestAlways()
        case (_, .always):
            chain = .idle
            guard foreground, !asks.done(.notifications) else { return }
            asks.mark(.notifications)
            await notifications.requestAlerts()
        default:
            chain = .idle
        }
    }

    /// iOS reports the authorization to a new manager at every launch, a background region relaunch included, so a report that changes
    /// nothing only rebuilds from what is known: the places are looked up again (and an address Apple could not find sent again) only after
    /// a change, a save or an active launch.
    private func authorizationChanged() async {
        await continueAsks()
        let standing = ArrivalStanding(authorization: locations.authorization, precise: locations.hasPreciseLocation)
        let changed = standing != lastSeen
        lastSeen = standing
        guard let server = await currentServer() else {
            if await signedOut() { await cleared() }
            return
        }
        if changed {
            await refresh(server: server)
        } else {
            await rebuild(server: server)
        }
    }

    // MARK: What is watched

    private func refresh(server: URL) async {
        refreshCounter += 1
        let id = refreshCounter
        let previous = refreshTail
        let mine = Task {
            await previous?.value
            await refreshOnce(server: server)
            refreshTasks[id] = nil
        }
        refreshTasks[id] = mine
        refreshTail = mine
        await withTaskCancellationHandler {
            await mine.value
        } onCancel: {
            mine.cancel()
        }
    }

    private func refreshOnce(server: URL) async {
        let started = epoch
        guard settings.isOn else {
            await withdraw(server: server)
            return
        }
        switch locations.authorization {
        case .notDetermined, .denied:
            await withdraw(server: server)
            return
        case .whenInUse, .always:
            break
        }
        guard await protectedDataAvailable() else { return }
        _ = await places.refresh(server: server)
        guard !Task.isCancelled, started == epoch else { return }
        await rebuild(server: server)
    }

    /// Location Never or Ask Next Time, or saving off: every region stopped, every arrival notification removed, the arrival file and the
    /// looked-up coordinates deleted. Never a trip or a picture.
    private func withdraw(server: URL) async {
        epoch += 1
        stopRegions()
        await landing?.cleared()
        await removeNotifications { _ in true }
        store.deleteArrival(server: server)
        store.deletePlaces(server: server)
    }

    /// Chooses at most 15 places, soonest window first, and makes the regions, the arrival file and the delivered notifications match.
    func rebuild(server: URL) async {
        let started = epoch
        guard settings.isOn else {
            await withdraw(server: server)
            return
        }
        switch locations.authorization {
        case .notDetermined, .denied:
            await withdraw(server: server)
            return
        case .whenInUse:
            await suspend(server: server)
            return
        case .always:
            break
        }
        guard locations.hasPreciseLocation else {
            await suspend(server: server)
            return
        }
        guard await protectedDataAvailable() else {
            await trim(server: server)
            return
        }
        let found = await places.places(server: server)
        guard started == epoch else { return }
        let current = now()
        let earlier = readFile(server: server)?.watched ?? []
        var told: Set<Int> = []
        if let landing {
            let flights = found.filter { $0.kind.isFlightArrival }.map(\.segmentId)
            told = Set(flights).subtracting(await landing.unsent(flights, server: server))
        }
        let upcoming = found.filter { $0.closes > current && !($0.kind.isFlightArrival && told.contains($0.segmentId)) }
            .sorted { ($0.opens, $0.tripId, $0.segmentId) < ($1.opens, $1.tripId, $1.segmentId) }
        let history = upcoming.map { place -> ArrivalWatched in
            let same = earlier.first {
                $0.place.segmentId == place.segmentId && $0.place.kind.isFlightArrival == place.kind.isFlightArrival
                    && $0.place.opens == place.opens && $0.place.closes == place.closes
            }
            let waiting = earlier.first { old in
                ArrivalRules.pending(old, at: current) && old.place.segmentId == place.segmentId && old.place.kind == place.kind
                    && (old.notifiedAt.map { $0 >= place.opens && $0 < place.closes } ?? false)
            }
            return ArrivalWatched(place: place, notifiedAt: same?.notifiedAt ?? waiting?.notifiedAt)
        }
        // At most 15 circles, soonest window first: a parking booking with a ready code takes two.
        var chosen: [ArrivalWatched] = []
        var used = 0
        for watched in history where !ArrivalRules.finished(watched, at: current) {
            let need = Self.circles(for: watched).count
            if used + need > Self.maxRegions { break }
            chosen.append(watched)
            used += need
        }
        let finished = history.filter { ArrivalRules.finished($0, at: current) }
        write(ArrivalFileContent(version: Self.fileVersion, watched: chosen + finished), server: server)
        let circles = chosen.flatMap(Self.circles(for:))
        let wanted = Set(circles.map(\.id))
        // A departure alert still waiting whose window was edited keeps its history above while its time is still inside the new window; otherwise it
        // has lost it, so its notification goes too.
        let reset = Set(earlier.filter { old in
            ArrivalRules.pending(old, at: current) && !history.contains { $0.place.segmentId == old.place.segmentId && $0.notifiedAt != nil }
        }.map { Self.noticeId($0.place) })
        let delivered = Set((chosen + finished).map { Self.noticeId($0.place) }).subtracting(reset)
        let monitored = Set(locations.monitoredIds.filter { $0.hasPrefix(Self.regionPrefix) })
        for id in monitored where !wanted.contains(id) {
            locations.stopMonitoring(id: id)
        }
        for watched in chosen {
            let before = earlier.first {
                $0.place.segmentId == watched.place.segmentId && $0.place.kind.isFlightArrival == watched.place.kind.isFlightArrival
            }.map(Self.circles(for:)) ?? []
            for circle in Self.circles(for: watched) where !monitored.contains(circle.id) || !before.contains(circle) {
                locations.monitor(id: circle.id, latitude: circle.latitude, longitude: circle.longitude, radius: circle.radius,
                                  notifyOnExit: circle.notifyOnExit)
            }
        }
        await removeNotifications { !delivered.contains($0) }
    }

    /// Stops every region and removes the notifications while the permission is missing. A departure lounge alert still waiting for its 15
    /// minutes goes with its notification, so it is not taken for sent once the permission comes back.
    private func suspend(server: URL) async {
        stopRegions()
        if var file = readFile(server: server) {
            let current = now()
            var changed = false
            for index in file.watched.indices where ArrivalRules.pending(file.watched[index], at: current) {
                file.watched[index].notifiedAt = nil
                changed = true
            }
            if changed { write(file, server: server) }
        }
        await removeNotifications { _ in true }
    }

    /// With the saved trips unreadable (the phone is locked), only what the arrival file says: places whose window has ended are dropped, their
    /// regions stopped and their notifications removed.
    private func trim(server: URL) async {
        guard var file = readFile(server: server) else { return }
        let current = now()
        let kept = file.watched.filter { $0.place.closes > current }
        let wanted = Set(kept.filter { !ArrivalRules.finished($0, at: current) }.flatMap(Self.circles(for:)).map(\.id))
        let delivered = Set(kept.map { Self.noticeId($0.place) })
        for id in locations.monitoredIds where id.hasPrefix(Self.regionPrefix) && !wanted.contains(id) {
            locations.stopMonitoring(id: id)
        }
        if kept.count != file.watched.count {
            file.watched = kept
            write(file, server: server)
        }
        await removeNotifications { !delivered.contains($0) }
    }

    // MARK: A region event

    private func entered(_ regionId: String) async {
        guard let parsed = Self.parse(regionId: regionId) else { return }
        let segmentId = parsed.segmentId
        guard settings.isOn, locations.authorization == .always, locations.hasPreciseLocation,
              let server = await currentServer() else { return }
        let started = epoch
        if parsed.landed {
            await landedEntered(segmentId, server: server, started: started)
            return
        }
        // The approach circle of a parking booking brings the alert once, whichever circle is entered first: it counts only before any alert.
        func due(_ watched: ArrivalWatched) -> Bool {
            ArrivalRules.shouldNotify(watched, at: now()) && (!parsed.approach || watched.notifiedAt == nil)
        }
        if let file = readFile(server: server),
           let index = file.watched.firstIndex(where: { $0.place.segmentId == segmentId && !$0.place.kind.isFlightArrival }),
           due(file.watched[index]),
           await notifications.allowsAlerts() {
            let entry = file.watched[index]
            guard started == epoch, settings.isOn, locations.authorization == .always, locations.hasPreciseLocation,
                  var current = readFile(server: server),
                  let position = current.watched.firstIndex(where: { $0.place == entry.place }),
                  due(current.watched[position]) else { return }
            let notice = ArrivalNotice(entry.place)
            switch entry.place.kind {
            case .loungeDeparture:
                let delay = ArrivalRules.departureDelay
                guard now().addingTimeInterval(delay) < entry.place.closes else { return }
                current.watched[position].notifiedAt = now().addingTimeInterval(delay)
                write(current, server: server)
                await notifications.schedule(notice, after: delay)
            case .loungeConnection:
                // The server's push for the inbound flight's landing may have come first; it carries this notification's identifier.
                let already = await notifications.arrivalIds().contains(notice.id)
                current.watched[position].notifiedAt = now()
                write(current, server: server)
                if !already { await notifications.post(notice) }
            case .flightArrival:
                return
            case .parking, .rentalPickup, .hotel:
                current.watched[position].notifiedAt = now()
                write(current, server: server)
                await notifications.post(notice)
            }
            if started != epoch { await notifications.remove(ids: [notice.id]) }
        }
        if await protectedDataAvailable() {
            await rebuild(server: server)
        } else {
            await trim(server: server)
        }
    }

    /// The phone is inside a flight's arrival circle: the server is told once, by the flight's id, and only while the flight's window is open.
    /// No notification and no note of it here: what has been told is `LandedSignal`'s.
    private func landedEntered(_ segmentId: Int, server: URL, started: Int) async {
        if let landing, let file = readFile(server: server),
           let entry = file.watched.first(where: { $0.place.segmentId == segmentId && $0.place.kind.isFlightArrival }),
           now() >= entry.place.opens, now() < entry.place.closes, started == epoch {
            await landing.arrived(segmentId: segmentId, closes: entry.place.closes, server: server)
        }
        if await protectedDataAvailable() {
            await rebuild(server: server)
        } else {
            await trim(server: server)
        }
    }

    /// The phone left a departure airport's circle: a lounge alert still waiting for its 15 minutes is taken back, and the booking may bring it
    /// up again on the next entry (it has not fired).
    private func exited(_ regionId: String) async {
        guard let parsed = Self.parse(regionId: regionId), !parsed.approach, let server = await currentServer(),
              var file = readFile(server: server),
              !parsed.landed,
              let index = file.watched.firstIndex(where: { $0.place.segmentId == parsed.segmentId && !$0.place.kind.isFlightArrival }),
              ArrivalRules.pending(file.watched[index], at: now()) else { return }
        let id = Self.noticeId(file.watched[index].place)
        file.watched[index].notifiedAt = nil
        write(file, server: server)
        await notifications.remove(ids: [id])
    }

    // MARK: Regions, notifications and the file

    private func stopRegions() {
        for id in locations.monitoredIds where id.hasPrefix(Self.regionPrefix) {
            locations.stopMonitoring(id: id)
        }
    }

    private func removeNotifications(includingPushes: Bool = false, where matches: (String) -> Bool) async {
        let ids = await (includingPushes ? notifications.arrivalIds() : notifications.ownIds()).filter(matches)
        if !ids.isEmpty { await notifications.remove(ids: ids) }
    }

    private static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        return encoder
    }()

    private func write(_ content: ArrivalFileContent, server: URL) {
        guard let data = try? Self.encoder.encode(content) else { return }
        try? store.saveArrival(data, for: server)
    }

    private func readFile(server: URL) -> ArrivalFileContent? {
        guard let data = store.loadArrival(server: server) else { return nil }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let file = try? decoder.decode(ArrivalFileContent.self, from: data), file.version == Self.fileVersion else { return nil }
        return file
    }
}
