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

/// A flight's activity as ActivityKit has it now.
struct FlightActivityShown: Equatable, Sendable {
    let flightId: Int
    /// It was ended and is still on the Lock Screen, until iOS or the person takes it away.
    let ended: Bool
    let state: FlightActivityState
}

/// A flight inside the activity's window, with what its activity would show.
struct FlightActivityCandidate: Equatable, Sendable {
    let flight: WidgetFlight
    let state: FlightActivityState
}

/// What the app does about the Live Activity, as a function of the flights, what the server said of them and the clock. An activity runs from
/// `lead` before departure until a final status, or until `overdue` after the expected arrival.
enum FlightActivityPlan {
    static let lead: TimeInterval = 3 * 3600
    static let overdue: TimeInterval = 6 * 3600
    /// The server believes no arrival later than a day after the booked one (`MOST_LATE` in waypoint/domain/flightstatus.py).
    static let longestDelay: TimeInterval = 24 * 3600

    struct Decision: Equatable, Sendable {
        /// The flight to start an activity for.
        var start: FlightActivityCandidate?
        /// The flight whose running activity gets its current state.
        var update: FlightActivityCandidate?
        /// Running activities that show their last state and are then left to iOS's default dismissal.
        var finish: [FlightActivityCandidate] = []
        /// Flight ids whose activity goes at once.
        var end: [Int] = []
    }

    /// The flights an activity may be about now. Only these make the app ask the server for a status. With no expected arrival known yet, a
    /// flight may be as late as the server believes one can be, so that a long delay is found.
    static func window(_ flights: [WidgetFlight], shown: [FlightActivityShown], at now: Date) -> [WidgetFlight] {
        flights.filter { flight in
            let its = shown.filter { $0.flightId == flight.id }
            if its.contains(where: { $0.ended && $0.state.live?.state == .landed }) { return false }
            let expected = its.compactMap { $0.state.lastExpected }.max() ?? flight.arrives.addingTimeInterval(longestDelay)
            return flight.departs.addingTimeInterval(-lead) <= now && now < expected.addingTimeInterval(overdue)
        }
    }

    /// The earliest flight still on its way, as its live status or the clock says. A flight past its booked arrival that nothing live is known
    /// of, and one that only a phone saw land, keep a running activity but give way to the next flight, and neither starts one.
    static func target(_ candidates: [FlightActivityCandidate], shown: [FlightActivityShown], at now: Date) -> FlightActivityCandidate? {
        let running = Set(shown.filter { !$0.ended }.map(\.flightId))
        let ended = Set(shown.filter(\.ended).map(\.flightId)).subtracting(running)
        let possible = candidates.filter { candidate in
            !candidate.state.isFinal && now < candidate.state.expected.addingTimeInterval(overdue)
                && !(candidate.state.live == nil && ended.contains(candidate.flight.id))
        }
        let onItsWay = possible.filter { !$0.state.landedByPhoneOnly && ($0.state.live != nil || now < $0.state.expected) }
        return onItsWay.min(by: leavesFirst) ?? possible.filter { running.contains($0.flight.id) }.max(by: leavesFirst)
    }

    /// `flights` are all the flights the saved trips hold around now. An activity of any other flight goes at once, an ended one too: with no
    /// flights (signed out, saving off, a purge) that is every one.
    static func decide(_ candidates: [FlightActivityCandidate], of flights: [WidgetFlight], shown: [FlightActivityShown],
                       at now: Date) -> Decision {
        let chosen = target(candidates, shown: shown, at: now)
        let running = Set(shown.filter { !$0.ended }.map(\.flightId))
        let known = Set(flights.map(\.id))
        var decision = Decision()
        var gone = Set(shown.map(\.flightId)).subtracting(known)
        if let chosen {
            if running.contains(chosen.flight.id) {
                decision.update = chosen
            } else {
                decision.start = chosen
                if shown.contains(where: { $0.flightId == chosen.flight.id }) { gone.insert(chosen.flight.id) }
            }
        }
        for id in running.sorted() where id != chosen?.flight.id && known.contains(id) {
            if let over = candidates.first(where: { $0.flight.id == id && $0.state.live?.state.isOver == true }) {
                decision.finish.append(over)
            } else {
                gone.insert(id)
            }
        }
        decision.end = gone.sorted()
        return decision
    }

    static func endAll(_ shown: [FlightActivityShown]) -> Decision {
        Decision(end: Set(shown.map(\.flightId)).sorted())
    }

    private static func leavesFirst(_ one: FlightActivityCandidate, _ other: FlightActivityCandidate) -> Bool {
        (one.flight.departs, one.flight.tripId, one.flight.id) < (other.flight.departs, other.flight.tripId, other.flight.id)
    }
}
