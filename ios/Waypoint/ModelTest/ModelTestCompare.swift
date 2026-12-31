#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// Whether two values say the same thing. A difference only in how a value is written ("9:05" and "09:05", "k7 pq2m" and "K7PQ2M") is not a mistake.
enum ModelTestCompare {
    static func same(_ column: ModelTestColumn, expected: String, answered: String) -> Bool {
        switch column {
        case .confirmation: return code(expected) == code(answered)
        case .flightNumber: return flightNumber(expected) == flightNumber(answered)
        case .airportFrom, .airportTo: return airport(expected) == airport(answered)
        case .startDate, .endDate: return date(expected) == date(answered)
        case .startTime, .endTime: return time(expected) == time(answered)
        case .kind, .side: return words(expected) == words(answered)
        case .company, .name: return holds(words(answered), words(expected)) || holds(words(expected), words(answered))
        case .placeFrom, .placeTo, .address: return place(expected: expected, answered: answered)
        case .terminal: return terminal(expected) == terminal(answered)
        case .gates: return gate(expected) == gate(answered)
        case .networks: return network(expected) == network(answered)
        case .hours: return hours(expected: expected, answered: answered)
        }
    }

    /// True when the value is written in the text, so a wrong one is a mistake an app could not catch by looking.
    static func appears(_ value: String, _ column: ModelTestColumn, in text: String) -> Bool {
        if column == .airportFrom || column == .airportTo {
            return matches("(?<![A-Za-z0-9])\(NSRegularExpression.escapedPattern(for: airport(value)))(?![A-Za-z0-9])", in: text)
        }
        let letters = code(value).map { NSRegularExpression.escapedPattern(for: String($0)) }
        guard !letters.isEmpty else { return false }
        return matches("(?i)(?<![A-Za-z0-9])\(letters.joined(separator: "[\\s-]?"))(?![A-Za-z0-9])", in: text)
    }

    static func code(_ value: String) -> String {
        String(value.uppercased().filter { $0.isLetter || $0.isNumber })
    }

    static func flightNumber(_ value: String) -> String {
        let plain = code(value)
        let digits = plain.dropFirst(2)
        guard plain.count > 2, digits.allSatisfy(\.isNumber) else { return plain }
        let trimmed = digits.drop { $0 == "0" }
        return plain.prefix(2) + (trimmed.isEmpty ? "0" : String(trimmed))
    }

    /// The one 3-letter code in the answer ("Denver (DEN)" is DEN), else the whole answer.
    static func airport(_ value: String) -> String {
        let codes = found("(?<![A-Za-z0-9])[A-Z]{3}(?![A-Za-z0-9])", in: value)
        return codes.count == 1 ? codes[0] : value.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
    }

    static func date(_ value: String) -> String {
        let parts = value.split(whereSeparator: { !$0.isNumber }).map(String.init)
        guard parts.count >= 3, parts[0].count == 4, let month = Int(parts[1]), let day = Int(parts[2]) else { return value.lowercased() }
        return String(format: "%@-%02d-%02d", parts[0], month, day)
    }

    static func time(_ value: String) -> String {
        let times = clockTimes(value)
        return times.count == 1 ? times[0] : value.lowercased()
    }

    /// Every time of day in the text, as "HH:MM".
    static func clockTimes(_ text: String) -> [String] {
        let pattern = "(?i)(?<![0-9:.])([0-9]{1,2})(?:[:.]([0-9]{2}))?(?::[0-9]{2})?\\s*(a\\.?m\\.?|p\\.?m\\.?)?(?![A-Za-z0-9])"
        return groups(pattern, in: text).compactMap { group in
            guard var hour = Int(group[1]), group[2] != "" || group[3] != "" else { return nil }
            let minute = Int(group[2]) ?? 0
            let half = group[3].lowercased().first
            if half == "p", hour < 12 { hour += 12 }
            if half == "a", hour == 12 { hour = 0 }
            guard hour <= 24, minute < 60 else { return nil }
            return String(format: "%02d:%02d", hour, minute)
        }
    }

    static func words(_ value: String) -> [String] {
        value.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: Locale(identifier: "en_US"))
            .split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
    }

    /// Whether the words of `inner` stand together, in order, in `outer`.
    static func holds(_ outer: [String], _ inner: [String]) -> Bool {
        guard !inner.isEmpty, outer.count >= inner.count else { return false }
        return (0...(outer.count - inner.count)).contains { Array(outer[$0..<($0 + inner.count)]) == inner }
    }

    /// Whether most of the words of `said` are in `written`, in any order: a copy with a word left out or added still counts.
    static func isMostly(_ said: [String], in written: Set<String>) -> Bool {
        !said.isEmpty && said.filter(written.contains).count * 4 >= said.count * 3
    }

    /// A longer answer that holds the expected words is right; a shorter one is right when it keeps at least half of them.
    private static func place(expected: String, answered: String) -> Bool {
        let wanted = words(expected), given = words(answered)
        return holds(given, wanted) || (given.count * 2 >= wanted.count && holds(wanted, given))
    }

    private static func terminal(_ value: String) -> [String] {
        words(value).filter { !["terminal", "concourse", "the"].contains($0) }
    }

    private static func gate(_ value: String) -> String {
        words(value).filter { !["gate", "gates", "near"].contains($0) }.joined()
    }

    private static func network(_ value: String) -> String {
        let plain = words(value).joined().replacingOccurrences(of: "americanexpress", with: "amex")
        for (known, name) in ["prioritypass": "prioritypass", "centurion": "centurion", "skyclub": "skyclub", "unitedclub": "unitedclub",
                              "admiralsclub": "admiralsclub", "sapphire": "sapphire", "capitalone": "capitalone"] where plain.contains(known) {
            return name
        }
        return plain
    }

    private static func hours(expected: String, answered: String) -> Bool {
        let wanted = clockTimes(expected)
        return wanted.isEmpty ? holds(words(answered), words(expected)) : wanted == clockTimes(answered)
    }

    private static func matches(_ pattern: String, in text: String) -> Bool { !found(pattern, in: text).isEmpty }

    private static func found(_ pattern: String, in text: String) -> [String] { groups(pattern, in: text).map { $0[0] } }

    private static func groups(_ pattern: String, in text: String) -> [[String]] {
        guard let expression = try? NSRegularExpression(pattern: pattern) else { return [] }
        let whole = text as NSString
        return expression.matches(in: text, range: NSRange(location: 0, length: whole.length)).map { match in
            (0..<match.numberOfRanges).map { match.range(at: $0).location == NSNotFound ? "" : whole.substring(with: match.range(at: $0)) }
        }
    }
}
#endif
