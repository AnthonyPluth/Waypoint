import ActivityKit
import SwiftUI
import WidgetKit

/// The Live Activity for a flight under way, started by the app. It counts down to the expected arrival with a timer the system keeps. Once
/// that has passed (the activity's stale date) it says the flight is due, and "Landed" only when the live status says so.
@available(iOS 16.2, *)
struct FlightLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: FlightActivityAttributes.self) { context in
            LockScreenView(attributes: context.attributes, state: context.state, stale: context.isStale)
                .padding()
                .widgetURL(WidgetLink.url(for: "#trip/\(context.attributes.tripId)/flight/\(context.attributes.flightId)"))
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) { Text(context.attributes.fromCode).font(.title2.bold()) }
                DynamicIslandExpandedRegion(.trailing) { Text(context.attributes.toCode).font(.title2.bold()) }
                DynamicIslandExpandedRegion(.center) {
                    VStack(spacing: 2) {
                        Text(context.attributes.title).font(.caption).lineLimit(1)
                        Badge(state: context.state)
                    }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 2) {
                        Place(state: context.state)
                        Landing(state: context.state, stale: context.isStale)
                    }
                }
            } compactLeading: {
                Text(context.attributes.fromCode)
            } compactTrailing: {
                Text(context.attributes.toCode)
            } minimal: {
                Image(systemName: "airplane")
            }
        }
    }
}

@available(iOS 16.2, *)
private struct LockScreenView: View {
    let attributes: FlightActivityAttributes
    let state: FlightActivityAttributes.ContentState
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(attributes.title).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                Spacer(minLength: 8)
                Badge(state: state)
            }
            HStack {
                Text(attributes.fromCode).font(.title2.bold())
                Image(systemName: "airplane")
                Text(attributes.toCode).font(.title2.bold())
                Spacer(minLength: 8)
                Place(state: state).multilineTextAlignment(.trailing)
            }
            Text(state.times).font(.footnote)
            if case .landsIn = state.headline(at: Date(), stale: stale), state.departs < state.arrives {
                ProgressView(timerInterval: state.departs...state.arrives, countsDown: false) { EmptyView() } currentValueLabel: { EmptyView() }
            }
            Landing(state: state, stale: stale)
        }
    }
}

/// "On time", "Delayed" or "Departed", when the server says so.
@available(iOS 16.2, *)
private struct Badge: View {
    let state: FlightActivityState

    var body: some View {
        if let badge = state.badge {
            Text(badge).font(.caption.weight(.semibold)).lineLimit(1).layoutPriority(1)
        }
    }
}

/// The terminal and gate to leave from or, once the flight has landed, where it arrived and its baggage claim.
@available(iOS 16.2, *)
private struct Place: View {
    let state: FlightActivityState

    var body: some View {
        if let place = state.live?.place {
            Text(place).font(.footnote.weight(.semibold)).lineLimit(2).minimumScaleFactor(0.8)
        }
    }
}

/// The countdown, or the word that replaces it, beside where the times come from.
@available(iOS 16.2, *)
private struct Landing: View {
    let state: FlightActivityState
    let stale: Bool

    var body: some View {
        HStack {
            headline.font(.footnote.weight(.semibold))
            Spacer(minLength: 8)
            Text(state.source).font(.caption).foregroundStyle(.secondary).lineLimit(1).layoutPriority(1)
        }
    }

    private var headline: Text {
        let now = Date()
        switch state.headline(at: now, stale: stale) {
        case .landsIn(let arrival): return Text("Lands in ") + Text(timerInterval: now...max(now, arrival), countsDown: true)
        case .words(let words): return Text(words)
        }
    }
}
