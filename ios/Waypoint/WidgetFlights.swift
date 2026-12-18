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
        var flights: [WidgetFlight] = []
        for trip in copy.trips {
            for booking in trip.bookings where booking.kind == "flight" && !booking.isCancelled && !booking.datedOnly {
                if let flight = flight(booking, in: trip) { flights.append(flight) }
            }
        }
        flights.sort { ($0.departs, $0.tripId, $0.id) < ($1.departs, $1.tripId, $1.id) }
        return WidgetSnapshot(savedAt: copy.savedAt, flights: Array(flights.prefix(Self.maxFlights)))
    }

    private func flight(_ booking: SavedBooking, in trip: SavedTrip) -> WidgetFlight? {
        guard let start = WallClock(booking.startLocal), let end = WallClock(booking.endLocal),
              let from = clean(booking.origin), let to = clean(booking.destination) else { return nil }
        let startZone = zone(booking.startZone)
        let endZone = zone(booking.endZone)
        guard let departs = instant(start, in: startZone), let arrives = instant(end, in: endZone),
              arrives > departs, arrives > now else { return nil }
        return WidgetFlight(id: booking.id, tripId: trip.id, flightNumber: clean(booking.flightNumber), fromCode: from, toCode: to,
                            fromCity: clean(trip.cities[from]), toCity: clean(trip.cities[to]), departs: departs, arrives: arrives,
                            departTime: Self.time(start), arriveTime: Self.time(end),
                            departZone: startZone.abbreviation(for: departs) ?? startZone.identifier,
                            arriveZone: endZone.abbreviation(for: arrives) ?? endZone.identifier)
    }

    /// "7:40 am".
    static func time(_ wall: WallClock) -> String {
        let hour = wall.hour % 12 == 0 ? 12 : wall.hour % 12
        return "\(hour):\(wall.minute < 10 ? "0" : "")\(wall.minute) \(wall.hour < 12 ? "am" : "pm")"
    }

    private func zone(_ identifier: String) -> TimeZone {
        TimeZone(identifier: identifier) ?? calendar.timeZone
    }

    private func instant(_ wall: WallClock, in zone: TimeZone) -> Date? {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        return calendar.date(from: DateComponents(year: wall.year, month: wall.month, day: wall.day, hour: wall.hour, minute: wall.minute))
    }

    private func clean(_ text: String?) -> String? {
        guard let trimmed = text?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else { return nil }
        return trimmed
    }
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
    var syncActivities: @Sendable ([WidgetFlight], Date) async -> Void

    static let live = WidgetFlightPublisher(
        currentServer: { await ServerSession.shared.server },
        settings: OfflineSettings(),
        store: .shared,
        snapshots: .appGroup(),
        now: { Date() },
        calendar: .current,
        reloadWidgets: { WidgetCenter.shared.reloadAllTimelines() },
        syncActivities: { flights, now in
            if #available(iOS 16.2, *) { await FlightActivities.sync(flights, at: now) }
        })

    /// For `OfflineSync`'s hook, which is not async.
    static func refreshInBackground() {
        Task { await live.refresh() }
    }

    /// With the phone locked the saved trips can't be read: that is not "nothing saved", so nothing is changed. Otherwise the file holds
    /// the current flights, or is removed when there are no saved trips (signed out, saving off, a purge, a changed server).
    func refresh() async {
        let date = now()
        var flights: [WidgetFlight] = []
        if settings.isOn, let server = await currentServer() {
            if store.isLocked(server: server) { return }
            if case .copy(let copy) = SavedTripsReader.read(store, server: server) {
                let snapshot = WidgetSnapshotBuilder(now: date, calendar: calendar).build(copy)
                flights = snapshot.flights
                try? snapshots.write(snapshot)
            } else {
                snapshots.clear()
            }
        } else {
            snapshots.clear()
        }
        reloadWidgets()
        await syncActivities(flights, date)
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

/// Starts, updates and ends the flight's Live Activity as `FlightActivityPlan` decides. Main actor, so the check for a running activity
/// and the start of one are not interleaved with another refresh.
@available(iOS 16.2, *)
@MainActor
enum FlightActivities {
    static func sync(_ flights: [WidgetFlight], at now: Date) async {
        let running = Activity<FlightActivityAttributes>.activities
        let decision = FlightActivityPlan.decide(flights, running: running.map(\.attributes.flightId), at: now)
        for activity in running where decision.end.contains(activity.attributes.flightId) {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        if decision.update, let target = FlightActivityPlan.target(flights, at: now) {
            let content = ActivityContent(state: FlightActivityAttributes.state(target), staleDate: target.arrives)
            for activity in running where activity.attributes.flightId == target.id { await activity.update(content) }
        }
        if let flight = decision.start {
            let content = ActivityContent(state: FlightActivityAttributes.state(flight), staleDate: flight.arrives)
            _ = try? Activity.request(attributes: FlightActivityAttributes(flight), content: content, pushType: nil)
        }
    }
}
