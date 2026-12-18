import Foundation

/// What the next-flight widget shows at one moment. Pure: a function of what was read, and the clock.
enum FlightWidgetContent: Equatable {
    case upcoming(WidgetFlight)
    case inFlight(WidgetFlight)
    /// Saved trips were read and none has a flight still to come.
    case noFlight
    /// No file: nothing saved, signed out or saving off.
    case nothingSaved
    case locked
    case unreadable
}

struct FlightTimelineEntry: Equatable {
    let date: Date
    let content: FlightWidgetContent
}

struct FlightTimelinePlan: Equatable {
    let entries: [FlightTimelineEntry]
    /// When WidgetKit should ask again (the end of the last entry, or sooner when the phone is locked).
    let reloadAt: Date
}

enum FlightTimeline {
    static let maxEntries = 8
    static let emptyReload: TimeInterval = 6 * 3600
    static let lockedReload: TimeInterval = 15 * 60

    /// The flight to show: the one under way, else the next to leave. A flight is under way from its departure moment until its arrival
    /// moment; one that has landed is never shown. Ties go to the earlier departure, then the lower ids.
    static func current(_ flights: [WidgetFlight], at now: Date) -> FlightWidgetContent {
        let ahead = flights.filter { $0.arrives > now }
        guard let flight = ahead.min(by: { ($0.departs, $0.tripId, $0.id) < ($1.departs, $1.tripId, $1.id) }) else { return .noFlight }
        return now >= flight.departs ? .inFlight(flight) : .upcoming(flight)
    }

    static func content(_ reading: WidgetSnapshotStore.Reading, at now: Date) -> FlightWidgetContent {
        switch reading {
        case .snapshot(let snapshot): return current(snapshot.flights, at: now)
        case .empty: return .nothingSaved
        case .locked: return .locked
        case .unreadable: return .unreadable
        }
    }

    /// An entry now and one at each later departure and arrival, so the widget turns from "leaves in" to "in the air" to the next flight
    /// without the app running.
    static func plan(_ reading: WidgetSnapshotStore.Reading, at now: Date) -> FlightTimelinePlan {
        var entries = [FlightTimelineEntry(date: now, content: content(reading, at: now))]
        switch reading {
        case .snapshot(let snapshot):
            var moments = Set<Date>()
            for flight in snapshot.flights {
                if flight.departs > now { moments.insert(flight.departs) }
                if flight.arrives > now { moments.insert(flight.arrives) }
            }
            for moment in moments.sorted().prefix(maxEntries - 1) {
                entries.append(FlightTimelineEntry(date: moment, content: current(snapshot.flights, at: moment)))
            }
            let last = entries.last?.date ?? now
            return FlightTimelinePlan(entries: entries, reloadAt: last > now ? last : now.addingTimeInterval(emptyReload))
        case .locked, .unreadable:
            return FlightTimelinePlan(entries: entries, reloadAt: now.addingTimeInterval(lockedReload))
        case .empty:
            return FlightTimelinePlan(entries: entries, reloadAt: now.addingTimeInterval(emptyReload))
        }
    }
}

/// What the app does about the Live Activity, as a function of the flights and the clock. The activity runs from `lead` before departure
/// until arrival.
enum FlightActivityPlan {
    static let lead: TimeInterval = 3 * 3600

    struct Decision: Equatable {
        /// The flight to start an activity for, if none is running for it.
        let start: WidgetFlight?
        /// Flight ids whose running activity should end.
        let end: [Int]
        /// Whether the running activity for the target should be updated with the current times.
        let update: Bool
    }

    static func target(_ flights: [WidgetFlight], at now: Date) -> WidgetFlight? {
        flights.filter { $0.arrives > now && $0.departs.addingTimeInterval(-lead) <= now }
            .min(by: { ($0.departs, $0.tripId, $0.id) < ($1.departs, $1.tripId, $1.id) })
    }

    /// `running` are the flight ids of the activities now running. With no target (no flights, a purge) every one ends.
    static func decide(_ flights: [WidgetFlight], running: [Int], at now: Date) -> Decision {
        guard let target = target(flights, at: now) else { return Decision(start: nil, end: running, update: false) }
        let others = running.filter { $0 != target.id }
        let has = running.contains(target.id)
        return Decision(start: has ? nil : target, end: others, update: has)
    }
}
