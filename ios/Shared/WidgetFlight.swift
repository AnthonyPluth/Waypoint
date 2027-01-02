import Foundation

/// One flight as the widgets show it, and what a Live Activity starts from. The app writes it from the saved trips and the widget extension
/// only reads it. It holds the route, the flight number and the booked times, and nothing else: no confirmation code, gate, terminal, seat,
/// loyalty number, traveller, trip name or email text, so none of them can reach a widget. The Live Activity alone adds the live status the
/// app read from the server (`FlightLiveDetail`), which never comes here. Times are moments for ordering and counting down; the wall-clock
/// text is made by the app, in each airport's own zone, and never converted here.
struct WidgetFlight: Codable, Equatable, Identifiable {
    let id: Int
    let tripId: Int
    let flightNumber: String?
    let fromCode: String
    let toCode: String
    let fromCity: String?
    let toCity: String?
    let departs: Date
    let arrives: Date
    /// "7:40 am", the departure airport's wall clock.
    let departTime: String
    let arriveTime: String
    /// "MST", the zone's abbreviation on that day.
    let departZone: String
    let arriveZone: String

    /// The web app's hash route this flight opens (`PendingPage` accepts it).
    var page: String { "#trip/\(tripId)/flight/\(id)" }

    /// "EA 214", or "Flight" when the booking has no number.
    var title: String { flightNumber ?? "Flight" }
}

struct WidgetSnapshot: Codable, Equatable {
    static let currentVersion = 1

    let version: Int
    let savedAt: Date
    let flights: [WidgetFlight]

    init(savedAt: Date, flights: [WidgetFlight]) {
        self.version = Self.currentVersion
        self.savedAt = savedAt
        self.flights = flights
    }
}

/// The widget extension's way to the app's pages: `waypoint://open?page=%23trip/3/flight/12`. The app accepts only the hash routes `PendingPage` knows (`WidgetLink.page(from:)`).
enum WidgetLink {
    static func url(for page: String) -> URL? {
        var parts = URLComponents()
        parts.scheme = "waypoint"
        parts.host = "open"
        parts.queryItems = [URLQueryItem(name: "page", value: page)]
        return parts.url
    }
}
