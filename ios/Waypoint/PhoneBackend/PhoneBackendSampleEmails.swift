#if PHONE_BACKEND
import Foundation

/// The made-up emails that the test screen offers: some that the model test has already seen, and three of its own. No real booking, person or code.
///
/// Waypoint’s own readers know only the first. The others are written in ways that they don’t, so Apple’s model is asked.
struct PhoneBackendSampleEmail: Identifiable, Sendable {
    let id: String
    let title: String
    let email: @Sendable () -> PhoneBackendEmail

    static let all = [structured, halfCancelled] + seen + [long]

    /// Named by hand, so that nothing is offered only because the model test gained it.
    private static let seenIds = ["round-trip", "hotel", "car", "promotion"]

    private static let seen = seenIds.compactMap { id in
        ModelTestCases.roundOne.first { $0.id == id }.map { test in
            PhoneBackendSampleEmail(id: id, title: test.title) { .text(test.text) }
        }
    }

    private static let long = PhoneBackendSampleEmail(id: "long", title: "Long round trip, read in parts") {
        let trip = ModelTestCases.roundOne.first { $0.id == "round-trip" }?.text ?? ""
        let terms = (1...90).map { "\($0). These made-up terms say nothing about a booking. They stand here so that the email is longer than Apple’s model reads at once." }
        return .text(([trip, "TERMS AND CONDITIONS"] + terms).joined(separator: "\n\n"))
    }

    private static let structured = PhoneBackendSampleEmail(id: "structured", title: "Flight that Waypoint’s own readers know") {
        .file(named: "Example.html", Data("""
        <html><body><script type="application/ld+json">
        {"@context": "https://schema.org", "@type": "FlightReservation", "reservationNumber": "EX7R2P", "reservationStatus": "https://schema.org/ReservationConfirmed",
         "underName": {"@type": "Person", "name": "Robin Example"},
         "reservationFor": {"@type": "Flight", "flightNumber": "9417", "airline": {"@type": "Airline", "name": "Delta Air Lines", "iataCode": "DL"},
          "departureAirport": {"@type": "Airport", "name": "Atlanta", "iataCode": "ATL"}, "departureTime": "2027-03-08T07:20:00-05:00",
          "arrivalAirport": {"@type": "Airport", "name": "Boston", "iataCode": "BOS"}, "arrivalTime": "2027-03-08T09:58:00-05:00"}}
        </script><p>Your trip to Boston is booked. Confirmation EX7R2P.</p></body></html>
        """.utf8))
    }

    private static let halfCancelled = PhoneBackendSampleEmail(id: "half-cancelled", title: "Trip of which one half is cancelled") {
        .text("""
        Subject: Part of your trip was cancelled

        A change to your trip with Alaska Airlines

        Passenger: ROBIN EXAMPLE
        Confirmation number M4XT7W

        We cancelled one flight of your trip. The other one stays booked.

        CANCELLED
        Fri, 19 FEB 2027
        AS 9148   Main Cabin (V)
        Depart SEATTLE (SEA)     9:05 AM
        Arrive SAN DIEGO (SAN)   11:52 AM

        STILL BOOKED
        Tue, 23 FEB 2027
        AS 9153   Main Cabin (V)
        Depart SAN DIEGO (SAN)   4:10 PM
        Arrive SEATTLE (SEA)     7:08 PM

        The fare of the cancelled flight goes back to your card in 7 days.
        Questions? help@example.com
        """)
    }
}
#endif
