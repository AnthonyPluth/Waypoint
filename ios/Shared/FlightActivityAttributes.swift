import ActivityKit
import Foundation

/// The Live Activity of a flight under way. The Lock Screen is visible with the phone locked: it shows the fields of `WidgetFlight` and, from
/// the person's own server, the live times, state, terminal, gate and baggage claim (`FlightLiveDetail`), and no more. It never carries a
/// confirmation code, seat, loyalty number or traveller.
@available(iOS 16.2, *)
struct FlightActivityAttributes: ActivityAttributes {
    typealias ContentState = FlightActivityState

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
}
