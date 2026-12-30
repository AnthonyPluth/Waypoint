#if MODEL_TEST
import Foundation

extension ModelTestCases {
    static let lengths = [5_000, 10_000, 20_000, 40_000, 80_000]

    /// One round trip, padded with made-up fare rules to each length. The booking is at the start and again at the end.
    static let longEmails: [ModelTestCase] = lengths.map { length in
        ModelTestCase(id: "long-\(length / 1_000)k", set: .longEmails, title: "About \(length / 1_000),000 characters",
                      request: ModelTestRequest(kind: .bookings, text: longEmail(length)), expected: [
                          flight("Delta Air Lines", "DL 9530", code: "QF7D3X", "MSP", "DEN", start: "2027-04-16 09:15", end: "2027-04-16 10:20"),
                          flight("Delta Air Lines", "DL 9541", code: "QF7D3X", "DEN", "MSP", start: "2027-04-19 17:30", end: "2027-04-19 20:32"),
                      ])
    }

    static let longOpening = """
        Subject: Your trip to Denver is confirmed

        Hi Robin, thanks for flying with Delta Air Lines.

        Confirmation number: QF7D3X
        Fri, Apr 16, 2027 - DL 9530
        Minneapolis (MSP) 9:15 AM to Denver (DEN) 10:20 AM
        Mon, Apr 19, 2027 - DL 9541
        Denver (DEN) 5:30 PM to Minneapolis (MSP) 8:32 PM
        Passenger: Robin Example, ticket 0062100661188

        The rules of your fare follow. Your trip is repeated at the end.
        """

    static let longClosing = """
        YOUR TRIP AT A GLANCE
        Confirmation number: QF7D3X, Delta Air Lines
        DL 9530, Fri, Apr 16, 2027: Minneapolis (MSP) 9:15 AM to Denver (DEN) 10:20 AM
        DL 9541, Mon, Apr 19, 2027: Denver (DEN) 5:30 PM to Minneapolis (MSP) 8:32 PM

        Thank you for choosing us. Please do not reply to this email.
        """

    private static let rules = [
        "Changes. A change made more than %d days before departure costs %d dollars for each traveler, plus any difference in fare.",
        "Refunds. This fare is refunded as a credit. A credit is good for %d months, and a handling charge of %d dollars is taken from it.",
        "Baggage. The first bag may weigh %d pounds. A heavier bag costs %d dollars each way and may travel on a later flight.",
        "Children. A child under %d travels only with an adult. An unaccompanied child costs %d dollars each way and must be registered by phone.",
        "Seats. A seat may be chosen up to %d hours before departure. A seat with more legroom costs from %d dollars and is not refunded.",
        "Delays. After a delay of %d hours or more a traveler may ask for a meal voucher of up to %d dollars at the service desk.",
        "Groups. A group of %d or more travelers has its own terms, with a deposit of %d dollars for each seat held.",
        "Animals. A small animal travels in the cabin in a carrier no taller than %d inches, for %d dollars each way.",
    ]

    static func longEmail(_ length: Int) -> String {
        var middle: [String] = []
        var left = length - longOpening.count - longClosing.count - 4
        var number = 1
        while left > 0 {
            let rule = String(format: rules[(number - 1) % rules.count], number % 9 + 3, number * 7 % 60 + 15)
            let line = "Rule \(number). \(rule)"
            middle.append(line)
            left -= line.count + 1
            number += 1
        }
        return [longOpening, middle.joined(separator: "\n"), longClosing].joined(separator: "\n\n")
    }
}
#endif
