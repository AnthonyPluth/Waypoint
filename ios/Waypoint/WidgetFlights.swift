import ActivityKit
import Foundation
import WidgetKit

/// Makes the widget snapshot from the saved trips: the flights still to come or under way, not cancelled and with a time, soonest first.
/// It copies the route, the flight number and the times, and uses the same read model as the Siri answers (`SavedTripsReader`), which
/// never holds a confirmation code, gate, seat or loyalty number, so none can reach the file the widget reads.
struct WidgetSnapshotBuilder {
    static let maxFlights = 6

    let now: Date
    /// Its time zone is only the fallback for a booking whose zone the phone doesn't know.
    let calendar: Calendar

    func build(_ copy: SavedCopy) -> WidgetSnapshot {
        WidgetSnapshot(savedAt: copy.savedAt, flights: Array(flights(copy, arrivingAfter: now).prefix(Self.maxFlights)))
    }

    /// The flights the Live Activity may be about: also those past their booked arrival, which may be late. They never reach the file.
    func flightsForActivity(_ copy: SavedCopy) -> [WidgetFlight] {
        flights(copy, arrivingAfter: now.addingTimeInterval(-(FlightActivityPlan.longestDelay + FlightActivityPlan.overdue)))
    }

    private func flights(_ copy: SavedCopy, arrivingAfter earliest: Date) -> [WidgetFlight] {
        var flights: [WidgetFlight] = []
        for trip in copy.trips {
            for booking in trip.bookings where booking.kind == "flight" && !booking.isCancelled && !booking.datedOnly {
                if let flight = flight(booking, in: trip), flight.arrives > earliest { flights.append(flight) }
            }
        }
        return flights.sorted { ($0.departs, $0.tripId, $0.id) < ($1.departs, $1.tripId, $1.id) }
    }

    private func flight(_ booking: SavedBooking, in trip: SavedTrip) -> WidgetFlight? {
        guard let start = WallClock(booking.startLocal), let end = WallClock(booking.endLocal),
              let from = clean(booking.origin), let to = clean(booking.destination) else { return nil }
        let startZone = zone(booking.startZone)
        let endZone = zone(booking.endZone)
        guard let departs = Self.instant(start, in: startZone), let arrives = Self.instant(end, in: endZone),
              arrives > departs else { return nil }
        return WidgetFlight(id: booking.id, tripId: trip.id, flightNumber: clean(booking.flightNumber), fromCode: from, toCode: to,
                            fromCity: clean(trip.cities[from]), toCity: clean(trip.cities[to]), departs: departs, arrives: arrives,
                            departTime: Self.time(start), arriveTime: Self.time(end),
                            departZone: startZone.abbreviation(for: departs) ?? startZone.identifier,
                            arriveZone: endZone.abbreviation(for: arrives) ?? endZone.identifier)
    }

    /// "7:40 am".
    static func time(_ wall: WallClock) -> String {
        time(hour: wall.hour, minute: wall.minute)
    }

    static func time(hour: Int, minute: Int) -> String {
        "\(hour % 12 == 0 ? 12 : hour % 12):\(minute < 10 ? "0" : "")\(minute) \(hour < 12 ? "am" : "pm")"
    }

    private func zone(_ identifier: String) -> TimeZone {
        TimeZone(identifier: identifier) ?? calendar.timeZone
    }

    static func instant(_ wall: WallClock, in zone: TimeZone) -> Date? {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        return calendar.date(from: DateComponents(year: wall.year, month: wall.month, day: wall.day, hour: wall.hour, minute: wall.minute))
    }

    private func clean(_ text: String?) -> String? {
        guard let trimmed = text?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else { return nil }
        return trimmed
    }
}

/// "Flight on the Lock Screen" in Settings: kept on the phone, and on until it is turned off.
struct FlightActivitySettings: @unchecked Sendable {
    static let key = "lockScreenFlight"

    let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    var isOn: Bool { defaults.object(forKey: Self.key) as? Bool ?? true }

    func set(_ on: Bool) {
        defaults.set(on, forKey: Self.key)
    }
}

/// Which refresh of the Live Activity began last. Reading the live status takes a while, and a refresh that another one has overtaken (a
/// sign-out, the switch turned off) must not start or change anything with what it read.
final class FlightActivityTurns: @unchecked Sendable {
    private let lock = NSLock()
    private var latest = 0

    func begin() -> Int {
        lock.lock()
        defer { lock.unlock() }
        latest += 1
        return latest
    }

    func isLatest(_ turn: Int) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return turn == latest
    }
}

/// ActivityKit, as the publisher uses it.
protocol FlightActivityShowing: Sendable {
    /// False before iOS 16.2, where Settings shows no switch.
    var isSupported: Bool { get }
    /// False while Live Activities are off for Waypoint in the iPhone's own Settings.
    var isAllowed: Bool { get }
    func shown() async -> [FlightActivityShown]
    /// Carries out what `decide` makes of the activities shown at that moment; nothing for nil.
    func apply(_ decide: @escaping @Sendable ([FlightActivityShown]) -> FlightActivityPlan.Decision?) async
}

/// Keeps the widget snapshot and the Live Activity in step with the saved trips. `refresh` runs after every save and every purge, and when
/// the app comes forward (a Live Activity can only be started from the foreground).
struct WidgetFlightPublisher {
    var currentServer: @Sendable () async -> URL?
    var settings: OfflineSettings
    var store: OfflineStore
    var snapshots: WidgetSnapshotStore
    var now: @Sendable () -> Date
    var calendar: Calendar
    var reloadWidgets: @Sendable () -> Void
    var activitySettings: FlightActivitySettings
    var statuses: FlightStatusReading
    var activities: FlightActivityShowing
    /// What the app does when the server no longer accepts the sign-in: the saved copy goes, as when a save is refused.
    var refused: @Sendable () async -> Void = {}
    let turns = FlightActivityTurns()

    static let live = WidgetFlightPublisher(
        currentServer: { await ServerSession.shared.server },
        settings: OfflineSettings(),
        store: .shared,
        snapshots: .appGroup(),
        now: { Date() },
        calendar: .autoupdatingCurrent,
        reloadWidgets: { WidgetCenter.shared.reloadAllTimelines() },
        activitySettings: FlightActivitySettings(),
        statuses: LiveFlightStatusReader(),
        activities: LiveFlightActivities(),
        refused: { await OfflineSync.shared.purge() })

    /// For `OfflineSync`'s hook, which is not async.
    static func refreshInBackground() {
        Task { await live.refresh() }
    }

    /// With the phone locked the saved trips can't be read: that is not "nothing saved", so nothing is changed. Otherwise the file holds
    /// the current flights, or is removed when there are no saved trips (signed out, saving off, a purge, a changed server).
    func refresh() async {
        let server = settings.isOn ? await currentServer() : nil
        if let server, store.isLocked(server: server) { return }
        let turn = turns.begin()
        var flights: [WidgetFlight] = []
        if let server, case .copy(let copy) = SavedTripsReader.read(store, server: server) {
            let builder = WidgetSnapshotBuilder(now: now(), calendar: calendar)
            flights = builder.flightsForActivity(copy)
            try? snapshots.write(builder.build(copy))
        } else {
            snapshots.clear()
        }
        reloadWidgets()
        await refreshActivity(flights, server: server, turn: turn)
    }

    /// nil where this iPhone has no Live Activities.
    var flightOnLockScreen: Bool? { activities.isSupported ? activitySettings.isOn : nil }

    /// Off ends a running activity before this returns. On starts one as any refresh does, without making the caller wait for the server.
    func setFlightOnLockScreen(_ on: Bool) async {
        activitySettings.set(on)
        if on {
            Task { await refresh() }
        } else {
            _ = turns.begin()
            await activities.apply { FlightActivityPlan.endAll($0) }
        }
    }

    /// The server is asked only while a flight is inside the activity's window, and what it says goes to the activity and nowhere else.
    private func refreshActivity(_ flights: [WidgetFlight], server: URL?, turn: Int) async {
        let order = self.turns
        guard activitySettings.isOn, activities.isAllowed, let server, !flights.isEmpty else {
            return await activities.apply { order.isLatest(turn) ? FlightActivityPlan.endAll($0) : nil }
        }
        let shownBefore = await activities.shown()
        let near = FlightActivityPlan.window(flights, shown: shownBefore, at: now())
        let reports: [Int: FlightStatusReport]?
        if near.isEmpty {
            reports = [:]
        } else {
            reports = await statuses.read(server: server)
        }
        guard let said = reports else {
            await activities.apply { order.isLatest(turn) ? FlightActivityPlan.endAll($0) : nil }
            let isCurrent = await currentServer() == server
            if isCurrent, order.isLatest(turn) { await refused() }
            return
        }
        let date = now()
        let builder = FlightActivityStateBuilder(now: date, calendar: calendar)
        let lockScreen = activitySettings
        await activities.apply { shown in
            guard order.isLatest(turn), lockScreen.isOn else { return nil }
            let candidates = FlightActivityPlan.window(flights, shown: shown, at: date).map { flight -> FlightActivityCandidate in
                let before = shown.filter { $0.flightId == flight.id }.compactMap { $0.state.lastExpected }.max()
                return FlightActivityCandidate(flight: flight, state: builder.state(flight, report: said[flight.id], lastExpected: before))
            }
            return FlightActivityPlan.decide(candidates, of: flights, shown: shown, at: date)
        }
    }
}

extension WidgetLink {
    /// The page a widget or Live Activity tap asks for, or nil for any other address.
    static func page(from url: URL) -> String? {
        guard url.scheme == "waypoint", url.host == "open",
              let value = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "page" })?.value,
              PendingPage.isValid(value) else { return nil }
        return value
    }
}

struct LiveFlightActivities: FlightActivityShowing {
    var isSupported: Bool {
        if #available(iOS 16.2, *) { return true }
        return false
    }

    var isAllowed: Bool {
        if #available(iOS 16.2, *) { return ActivityAuthorizationInfo().areActivitiesEnabled }
        return false
    }

    func shown() async -> [FlightActivityShown] {
        if #available(iOS 16.2, *) { return await FlightActivities.shown() }
        return []
    }

    func apply(_ decide: @escaping @Sendable ([FlightActivityShown]) -> FlightActivityPlan.Decision?) async {
        if #available(iOS 16.2, *) { await FlightActivities.apply(decide) }
    }
}

/// Starts, updates and ends the flight's Live Activity as `FlightActivityPlan` decides. Main actor, and the start comes before the first wait,
/// so the check for a running activity and the start of one are not interleaved with another refresh.
@available(iOS 16.2, *)
@MainActor
enum FlightActivities {
    static func shown() -> [FlightActivityShown] {
        Activity<FlightActivityAttributes>.activities.filter { $0.activityState != .dismissed }.map { activity in
            FlightActivityShown(flightId: activity.attributes.flightId, ended: activity.activityState == .ended, state: activity.content.state)
        }
    }

    static func apply(_ decide: @Sendable ([FlightActivityShown]) -> FlightActivityPlan.Decision?) async {
        guard let decision = decide(shown()) else { return }
        let before = Activity<FlightActivityAttributes>.activities
        if let new = decision.start {
            _ = try? Activity.request(attributes: FlightActivityAttributes(new.flight), content: content(new), pushType: nil)
        }
        for activity in before {
            let id = activity.attributes.flightId
            if decision.end.contains(id) {
                await activity.end(nil, dismissalPolicy: .immediate)
            } else if activity.activityState == .ended || activity.activityState == .dismissed {
                continue
            } else if let over = decision.finish.first(where: { $0.flight.id == id }) {
                await activity.end(content(over), dismissalPolicy: .default)
            } else if let current = decision.update, current.flight.id == id {
                await activity.update(content(current))
            }
        }
    }

    private static func content(_ candidate: FlightActivityCandidate) -> ActivityContent<FlightActivityState> {
        ActivityContent(state: candidate.state, staleDate: candidate.state.staleDate(after: Date()))
    }
}
