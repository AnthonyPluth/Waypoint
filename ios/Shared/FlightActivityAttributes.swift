import ActivityKit
import Foundation

/// The Live Activity of a flight under way. It shows the same fields as `WidgetFlight` and no more; the Lock Screen is visible with the
/// phone locked, so it never carries a confirmation code, gate, seat or loyalty number.
@available(iOS 16.2, *)
struct FlightActivityAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        let departs: Date
        let arrives: Date
        let departTime: String
        let arriveTime: String
        let departZone: String
        let arriveZone: String
    }

    let flightId: Int
    let tripId: Int
    let title: String
    let fromCode: String
    let toCode: String
    let fromCity: String?
    let toCity: String?

    init(_ flight: WidgetFlight) {
        flightId = flight.id
        tripId = flight.tripId
        title = flight.title
        fromCode = flight.fromCode
        toCode = flight.toCode
        fromCity = flight.fromCity
        toCity = flight.toCity
    }

    static func state(_ flight: WidgetFlight) -> ContentState {
        ContentState(departs: flight.departs, arrives: flight.arrives, departTime: flight.departTime, arriveTime: flight.arriveTime,
                     departZone: flight.departZone, arriveZone: flight.arriveZone)
    }
}
