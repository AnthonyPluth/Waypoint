#if MODEL_TEST || PHONE_BACKEND
import Foundation

enum ModelTestField: String, CaseIterable, Sendable {
    case kind, company, confirmation, from, to, startDate, startTime, endDate, endTime, flightNumber, address
    case name, terminal, side, gates, networks, hours

    /// Every value of these counts by itself. The others hold one value, and a fixture may list other wordings it accepts after the first.
    var isList: Bool { self == .gates || self == .networks }
}

/// One booking or one lounge: what the model answered, or what a fixture expects.
struct ModelTestItem: Equatable, Sendable {
    private(set) var values: [ModelTestField: [String]]

    private static let blanks: Set<String> = ["", "-", "–", "—", "null", "nil", "none", "n/a", "na", "unknown", "not provided", "not specified", "not stated"]

    init(_ values: [ModelTestField: [String]]) {
        self.values = values.compactMapValues { given in
            let kept = given.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !Self.blanks.contains($0.lowercased()) }
            return kept.isEmpty ? nil : kept
        }
    }

    subscript(field: ModelTestField) -> String? { values[field]?.first }

    func all(_ field: ModelTestField) -> [String] { values[field] ?? [] }

    var isFlight: Bool { self[.kind]?.lowercased() == "flight" }

    func filled(from other: ModelTestItem) -> ModelTestItem {
        ModelTestItem(values.merging(other.values) { mine, _ in mine })
    }

    /// One line that says which booking or lounge this is.
    var summary: String {
        let when = [self[.startDate], self[.startTime]].compactMap { $0 }.joined(separator: " ")
        let route = [self[.from], self[.to]].compactMap { $0 }.joined(separator: " to ")
        let parts = [self[.kind], self[.name], self[.terminal], self[.flightNumber], route, when, self[.confirmation]]
        return parts.compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

/// A row of the results table: a field, with a flight's airports apart from the names of other places.
enum ModelTestColumn: String, CaseIterable, Sendable {
    case kind = "kind"
    case company = "company"
    case confirmation = "confirmation code"
    case flightNumber = "flight number"
    case airportFrom = "from (airport)"
    case airportTo = "to (airport)"
    case placeFrom = "from (place)"
    case placeTo = "to (place)"
    case startDate = "start date"
    case startTime = "start time"
    case endDate = "end date"
    case endTime = "end time"
    case address = "address"
    case name = "name"
    case terminal = "terminal"
    case side = "airside or not"
    case gates = "gates"
    case networks = "programmes"
    case hours = "hours"

    /// The values an app could check against the email itself, because they are always written in it.
    var isCode: Bool { [.confirmation, .flightNumber, .airportFrom, .airportTo].contains(self) }

    static func of(_ field: ModelTestField, flight: Bool) -> ModelTestColumn {
        switch field {
        case .kind: return .kind
        case .company: return .company
        case .confirmation: return .confirmation
        case .from: return flight ? .airportFrom : .placeFrom
        case .to: return flight ? .airportTo : .placeTo
        case .startDate: return .startDate
        case .startTime: return .startTime
        case .endDate: return .endDate
        case .endTime: return .endTime
        case .flightNumber: return .flightNumber
        case .address: return .address
        case .name: return .name
        case .terminal: return .terminal
        case .side: return .side
        case .gates: return .gates
        case .networks: return .networks
        case .hours: return .hours
        }
    }
}
#endif
