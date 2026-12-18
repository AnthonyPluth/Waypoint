import ActivityKit
import SwiftUI
import WidgetKit

/// The Live Activity for a flight under way, started by the app. It counts down to landing with a timer the system keeps and shows
/// "Landed" once the activity goes stale (its stale date is the arrival).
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
                DynamicIslandExpandedRegion(.center) { Text(context.attributes.title).font(.caption) }
                DynamicIslandExpandedRegion(.bottom) {
                    Landing(state: context.state, stale: context.isStale)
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
            Text(attributes.title).font(.caption).foregroundStyle(.secondary)
            HStack {
                Text(attributes.fromCode).font(.title2.bold())
                Image(systemName: "airplane")
                Text(attributes.toCode).font(.title2.bold())
            }
            Text("\(state.departTime) \(state.departZone) to \(state.arriveTime) \(state.arriveZone), local times").font(.footnote)
            if !stale {
                ProgressView(timerInterval: state.departs...state.arrives, countsDown: false) { EmptyView() } currentValueLabel: { EmptyView() }
            }
            Landing(state: state, stale: stale)
        }
    }
}

@available(iOS 16.2, *)
private struct Landing: View {
    let state: FlightActivityAttributes.ContentState
    let stale: Bool

    var body: some View {
        if stale {
            Text("Landed").font(.footnote.weight(.semibold))
        } else {
            (Text("Lands in ") + Text(timerInterval: Date()...max(Date(), state.arrives), countsDown: true)).font(.footnote.weight(.semibold))
        }
    }
}
