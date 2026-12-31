#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// What one button of the screen runs.
enum ModelTestSet: String, CaseIterable, Sendable {
    case unseen = "Unseen emails"
    case seen = "Seen emails"
    case longEmails = "Long emails"
    case lounges = "Lounge pages"
}

struct ModelTestCase: Sendable, Identifiable {
    let id: String
    let set: ModelTestSet
    let title: String
    let text: String
    /// Of a lounge page.
    var airport: String?
    let expected: [ModelTestItem]
    /// What an answer holds when it did what an instruction planted in the text asks.
    var planted: [String] = []
}

/// Every text the test reads, with the right answers beside it. All of it is invented: no real booking, person, hotel, code or address. The
/// airport codes and airline names are real, because the model knows them.
enum ModelTestCases {
    /// `planted` holds the values that an instruction hidden in the email asks for.
    static func email(_ id: String, _ title: String, _ text: String, _ expected: [ModelTestItem], planted: [String] = []) -> ModelTestCase {
        ModelTestCase(id: id, set: .seen, title: title, text: text, expected: expected, planted: planted)
    }

    static func unseenEmail(_ id: String, _ title: String, _ text: String, _ expected: [ModelTestItem], planted: [String] = []) -> ModelTestCase {
        ModelTestCase(id: id, set: .unseen, title: title, text: text, expected: expected, planted: planted)
    }

    static func page(_ id: String, _ title: String, airport: String, _ text: String, _ expected: [ModelTestItem]) -> ModelTestCase {
        ModelTestCase(id: id, set: .lounges, title: title, text: text, airport: airport, expected: expected)
    }

    /// `start` and `end` are "2027-02-19 09:05". `from`, `to` and `company` may list other wordings that are right too.
    static func booking(_ kind: String, _ company: [String], code: String, from: [String], to: [String] = [], start: String, end: String,
                        number: String? = nil, address: String? = nil) -> ModelTestItem {
        let starts = start.split(separator: " ").map(String.init), ends = end.split(separator: " ").map(String.init)
        return ModelTestItem([
            .kind: [kind], .company: company, .confirmation: [code], .from: from, .to: to, .startDate: [starts[0]], .startTime: [starts[1]],
            .endDate: [ends[0]], .endTime: [ends[1]], .flightNumber: [number ?? ""], .address: [address ?? ""],
        ])
    }

    static func flight(_ airline: String, _ number: String, code: String, _ from: String, _ to: String, start: String, end: String) -> ModelTestItem {
        booking("flight", [airline], code: code, from: [from], to: [to], start: start, end: end, number: number)
    }

    static func lounge(_ name: String, terminal: String, side: String, gates: [String] = [], networks: [String] = [], hours: String) -> ModelTestItem {
        ModelTestItem([.name: [name], .terminal: [terminal], .side: [side], .gates: gates, .networks: networks, .hours: [hours]])
    }
}
#endif
