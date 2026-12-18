import SwiftUI
import WidgetKit

struct NextFlightEntry: TimelineEntry {
    let date: Date
    let content: FlightWidgetContent
}

/// Reads the snapshot the app wrote and builds the day's entries with `FlightTimeline`. It makes no network request and reads nothing but
/// that file; with the phone locked the read is refused and the entry says to unlock.
struct NextFlightProvider: TimelineProvider {
    var store: WidgetSnapshotStore = .appGroup()

    func placeholder(in context: Context) -> NextFlightEntry {
        NextFlightEntry(date: Date(), content: .nothingSaved)
    }

    func getSnapshot(in context: Context, completion: @escaping (NextFlightEntry) -> Void) {
        let now = Date()
        completion(NextFlightEntry(date: now, content: context.isPreview ? .nothingSaved : FlightTimeline.content(store.read(), at: now)))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<NextFlightEntry>) -> Void) {
        let plan = FlightTimeline.plan(store.read(), at: Date())
        let entries = plan.entries.map { NextFlightEntry(date: $0.date, content: $0.content) }
        completion(Timeline(entries: entries, policy: .after(plan.reloadAt)))
    }
}

struct NextFlightWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "NextFlight", provider: NextFlightProvider()) { entry in
            NextFlightView(entry: entry)
                .widgetBackground()
        }
        .configurationDisplayName("Next flight")
        .description("Your next flight, from the trips saved on this iPhone.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

extension View {
    @ViewBuilder
    func widgetBackground() -> some View {
        if #available(iOS 17.0, *) {
            containerBackground(.fill.tertiary, for: .widget)
        } else {
            padding().background(Color(.secondarySystemBackground))
        }
    }
}

struct NextFlightView: View {
    @Environment(\.widgetFamily) private var family
    let entry: NextFlightEntry

    var body: some View {
        content
            .widgetURL(entry.content.link)
    }

    @ViewBuilder
    private var content: some View {
        switch entry.content {
        case .upcoming(let flight):
            flightView(flight, status: Text("Leaves ") + Text(flight.departs, style: .relative))
        case .inFlight(let flight):
            flightView(flight, status: Text("Lands in ") + Text(timerInterval: entry.date...flight.arrives, countsDown: true))
        case .noFlight:
            message("No upcoming flight")
        case .nothingSaved:
            message("Open Waypoint to save your trips")
        case .locked:
            message("Unlock your iPhone to see your flight")
        case .unreadable:
            message("Open Waypoint to save your trips again")
        }
    }

    private func message(_ text: String) -> some View {
        Text(text)
            .font(.footnote)
            .foregroundStyle(.secondary)
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    private func flightView(_ flight: WidgetFlight, status: Text) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(flight.title).font(.caption).foregroundStyle(.secondary)
            HStack {
                Text(flight.fromCode).font(.title2.bold())
                Image(systemName: "airplane")
                Text(flight.toCode).font(.title2.bold())
            }
            if family == .systemMedium {
                Text("\(flight.departTime) \(flight.departZone) to \(flight.arriveTime) \(flight.arriveZone), local times")
                    .font(.footnote)
                if let from = flight.fromCity, let to = flight.toCity {
                    Text("\(from) to \(to)").font(.footnote).foregroundStyle(.secondary)
                }
            } else {
                Text("\(flight.departTime) \(flight.departZone)").font(.footnote)
            }
            Spacer(minLength: 0)
            status.font(.footnote.weight(.semibold))
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }
}

extension FlightWidgetContent {
    /// Tapping the widget opens the flight, or just the app.
    var link: URL? {
        switch self {
        case .upcoming(let flight), .inFlight(let flight): return WidgetLink.url(for: flight.page)
        default: return nil
        }
    }
}
