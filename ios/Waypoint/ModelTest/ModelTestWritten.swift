#if MODEL_TEST
import Foundation

/// The days, times of day and flight numbers that an email prints, in the forms emails print them. Finding a value that isn't one ("24.10" in a
/// price) only makes the rules more careful, so the forms are wide.
struct ModelTestWritten: Sendable {
    struct Day: Equatable, Sendable {
        let year: Int?
        let month: Int
        let day: Int
        let place: Int
    }

    struct Mark: Equatable, Sendable {
        let value: String
        let place: Int
    }

    let text: String
    let days: [Day]
    let times: [Mark]
    let flightNumbers: [Mark]
    private let lines: [NSRange]

    init(_ email: String) {
        let plain = email.folding(options: .diacriticInsensitive, locale: Locale(identifier: "en_US_POSIX"))
        text = plain
        days = Self.days(in: plain)
        times = Self.times(in: plain).sorted { $0.place < $1.place }
        flightNumbers = Self.flightNumbers(in: plain)
        lines = Self.lines(of: plain)
    }

    // MARK: Days

    /// "2027-05-14" as numbers, or nil when it isn't a date.
    static func parts(_ date: String) -> (year: Int, month: Int, day: Int)? {
        let numbers = date.split(separator: "-").compactMap { Int($0) }
        guard numbers.count == 3, (1...12).contains(numbers[1]), (1...31).contains(numbers[2]) else { return nil }
        return (numbers[0], numbers[1], numbers[2])
    }

    static func adding(_ count: Int, to date: String) -> String? {
        guard let parts = parts(date) else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC") ?? calendar.timeZone
        let start = calendar.date(from: DateComponents(year: parts.year, month: parts.month, day: parts.day))
        guard let moved = start.flatMap({ calendar.date(byAdding: .day, value: count, to: $0) }) else { return nil }
        let found = calendar.dateComponents([.year, .month, .day], from: moved)
        return String(format: "%04d-%02d-%02d", found.year ?? 0, found.month ?? 0, found.day ?? 0)
    }

    /// Whether the email prints this day, with its year or with none.
    func prints(_ date: String) -> Bool {
        guard let wanted = Self.parts(date) else { return false }
        return days.contains { $0.month == wanted.month && $0.day == wanted.day && ($0.year ?? wanted.year) == wanted.year }
    }

    /// The years the email prints with this day and month.
    func years(month: Int, day: Int) -> Set<Int> {
        Set(days.filter { $0.month == month && $0.day == day }.compactMap(\.year))
    }

    func prints(month: Int, day: Int) -> Bool { days.contains { $0.month == month && $0.day == day } }

    /// The first year in which this day falls on or after the day the booking was made, when the email says when that was.
    func yearAfterBooking(month: Int, day: Int) -> Int? {
        let made = days.compactMap { each -> (Int, Int, Int)? in
            guard let year = each.year, Self.matches(Self.bookingWords, line(at: each.place)) else { return nil }
            return (year, each.month, each.day)
        }
        let years = Set(made.map { ($0.1, $0.2) <= (month, day) ? $0.0 : $0.0 + 1 })
        return years.count == 1 ? years.first : nil
    }

    private static let bookingWords = "(?i)\\b(book|issue|purchas|order|placed|reserv|buchung|gebucht|ausgestellt|achat|emis|compra|prenot|acquist|besteld|geboekt)"

    /// Month names and their short forms in the languages Waypoint's readers meet most.
    private static let months: [String: Int] = {
        var names: [String: Int] = ["sept": 9]
        for language in ["en_US", "de_DE", "fr_FR", "es_ES", "it_IT", "pt_PT", "nl_NL"] {
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: language)
            for symbols in [formatter.monthSymbols, formatter.standaloneMonthSymbols, formatter.shortMonthSymbols, formatter.shortStandaloneMonthSymbols] {
                for (index, name) in (symbols ?? []).enumerated() {
                    let plain = name.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: Locale(identifier: "en_US_POSIX"))
                        .trimmingCharacters(in: CharacterSet(charactersIn: "."))
                    // "out" (October) and "set" (September) are English words too.
                    if plain.count >= 3, !["out", "set"].contains(plain), names[plain] == nil { names[plain] = index + 1 }
                }
            }
        }
        return names
    }()

    private static let monthPattern = "(\(months.keys.sorted { ($0.count, $0) > ($1.count, $1) }.joined(separator: "|")))\\.?"

    private static func days(in text: String) -> [Day] {
        let dash = "[ \\t]*(?:[-–—]|to|bis|al?|a)[ \\t]*", day = "([0-3]?[0-9])(?:st|nd|rd|th|er|\\.|º)?", ends = "(?![0-9:]|\\.[0-9])", starts = "(?<![0-9A-Za-z:./])"
        let year = "(?:,?[ \\t]*(?:de[ \\t]+|del[ \\t]+)?(20[0-9]{2})(?![0-9]))?"
        let gap = "[ \\t]*(?:of[ \\t]+|de[ \\t]+)?"
        var found: [Day] = []
        func add(_ year: String, _ month: Int?, _ day: String, _ place: Int) {
            guard let month, (1...12).contains(month), let day = Int(day), (1...31).contains(day) else { return }
            let year = Int(year).map { $0 < 100 ? 2000 + $0 : $0 }
            found.append(Day(year: year, month: month, day: day, place: place))
        }
        for match in groups("(?i)\\b\(monthPattern)[ \\t]*\(day)\(dash)\(day)\(ends)\(year)", in: text) {
            for day in [match.text[2], match.text[3]] { add(match.text[4], months[match.text[1].lowercased()], day, match.place) }
        }
        for match in groups("(?i)\\b\(monthPattern)[ \\t]*\(day)\(ends)\(year)", in: text) {
            add(match.text[3], months[match.text[1].lowercased()], match.text[2], match.place)
        }
        for match in groups("(?i)\(starts)\(day)\(dash)\(day)\(gap)\(monthPattern)(?![A-Za-z])\(year)", in: text) {
            for day in [match.text[1], match.text[2]] { add(match.text[4], months[match.text[3].lowercased()], day, match.place) }
        }
        for match in groups("(?i)\(starts)\(day)\(gap)\(monthPattern)(?![A-Za-z])(?:'?([0-9]{2})(?![0-9:])|\(year))", in: text) {
            add(match.text[3] + match.text[4], months[match.text[2].lowercased()], match.text[1], match.place)
        }
        for match in groups("(?<![0-9])(20[0-9]{2})[-/.](0?[1-9]|1[0-2])[-/.]([0-3]?[0-9])(?![0-9])", in: text) {
            add(match.text[1], Int(match.text[2]), match.text[3], match.place)
        }
        for match in groups("(?<![0-9/.-])([0-3]?[0-9])([/.-])([0-3]?[0-9])\\2(20[0-9]{2}|[0-9]{2})(?![0-9])", in: text) {
            add(match.text[4], Int(match.text[1]), match.text[3], match.place)
            add(match.text[4], Int(match.text[3]), match.text[1], match.place)
        }
        for match in groups("(?<![0-9/.$£€])([0-3]?[0-9])/([0-3]?[0-9])(?![0-9/])", in: text) {
            add("", Int(match.text[1]), match.text[2], match.place)
            add("", Int(match.text[2]), match.text[1], match.place)
        }
        for match in groups("(?:(20[0-9]{2})年)?([0-9]{1,2})月([0-9]{1,2})日", in: text) {
            add(match.text[1], Int(match.text[2]), match.text[3], match.place)
        }
        return found
    }

    // MARK: Times

    func prints(time: String) -> Bool { times.contains { $0.value == time } }

    /// How many days after departure the flight lands, when the email says so beside the arrival time ("+1", "next day").
    func daysLater(arrival: String) -> Int? {
        let said = Set(times.indices.filter { times[$0].value == arrival }.compactMap { index -> Int? in
            let line = line(around: times[index].place)
            let from = index > 0 ? max(line.location, times[index - 1].place + 4) : line.location
            let to = index + 1 < times.count ? min(NSMaxRange(line), times[index + 1].place) : NSMaxRange(line)
            guard from < to else { return nil }
            let near = (text as NSString).substring(with: NSRange(location: from, length: to - from))
            if let plus = Self.groups("\\+[ \\t]?([1-3])(?![0-9]|[ \\t]?(?:[(0-9]|h|min))", in: near).first { return Int(plus.text[1]) }
            return Self.matches(Self.nextDay, near) ? 1 : nil
        })
        return said.count == 1 ? said.first : nil
    }

    private static let nextDay = "(?i)next day|following day|nachste[nr] tag|folgetag|lendemain|jour suivant|dia siguiente|giorno (dopo|successivo|seguente)"
        + "|dia seguinte|volgende dag"

    private static func times(in text: String) -> [Mark] {
        var found: [Mark] = []
        func add(_ hour: String, _ minute: String, _ half: String, _ place: Int) {
            guard var hour = Int(hour), let minute = Int(minute.isEmpty ? "0" : minute), hour < 24, minute < 60 else { return }
            let half = half.lowercased().first
            if half == "p", hour < 12 { hour += 12 }
            if half == "a", hour == 12 { hour = 0 }
            found.append(Mark(value: String(format: "%02d:%02d", hour, minute), place: place))
        }
        let half = "(a\\.?m\\b|p\\.?m\\b)"
        for match in groups("(?i)(?<![0-9:.,/$£€])([0-9]{1,2})[:.]([0-9]{2})(?::[0-9]{2})?(?![0-9])[ \\t]*\(half)?", in: text) {
            add(match.text[1], match.text[2], match.text[3], match.place)
        }
        for match in groups("(?i)(?<![0-9:.,/$£€])([0-9]{1,2})[ \\t]*\(half)", in: text) { add(match.text[1], "", match.text[2], match.place) }
        for match in groups("(?i)(?<![0-9:.,/])([0-9]{1,2})[ \\t]?h[ \\t]?([0-9]{2})(?![0-9A-Za-z])", in: text) { add(match.text[1], match.text[2], "", match.place) }
        for match in groups("(?i)\\b(noon|midday|midnight)\\b", in: text) { add(match.text[1].lowercased() == "midnight" ? "0" : "12", "", "", match.place) }
        // Four digits are a time when they say so, when a word like "dep" is before them, or when a line holds two of them, as a timetable does.
        let four = "([01][0-9]|2[0-3])([0-5][0-9])"
        for match in groups("(?i)(?<![0-9])\(four)[ \\t]?(?:h|hrs|hours|uhr)\\b", in: text) { add(match.text[1], match.text[2], "", match.place) }
        for match in groups("(?i)\\b(?:dep|arr|departs?|arrives?|departure|arrival|leaves?|std|sta)\\.?:?[ \\t]+\(four)(?![0-9])", in: text) {
            add(match.text[1], match.text[2], "", match.place)
        }
        for line in lines(of: text) {
            let row = (text as NSString).substring(with: line)
            let pair = groups("(?<![0-9A-Za-z#-])\(four)(?![0-9A-Za-z])", in: row)
            guard pair.count >= 2 else { continue }
            for match in pair { add(match.text[1], match.text[2], "", line.location + match.place) }
        }
        return found
    }

    // MARK: Flight numbers

    /// The one flight number this flight can have: the only one in the email that no other flight has, or else the only one in the paragraph that
    /// prints its departure time.
    func onlyFlightNumber(departure: String?, taken: Set<String>) -> String? {
        let free = flightNumbers.filter { !taken.contains($0.value) }
        let all = Set(free.map(\.value))
        if all.count == 1 { return all.first }
        guard let departure else { return nil }
        let near = Set(times.filter { $0.value == departure }.flatMap { time -> [String] in
            let paragraph = paragraph(around: time.place)
            return free.filter { NSLocationInRange($0.place, paragraph) }.map(\.value)
        })
        return near.count == 1 ? near.first : nil
    }

    private static let notAirlines: Set<String> = ["AM", "PM", "TO", "OF", "NO", "AT", "IN", "ON", "BY", "OR", "ID"]

    private static func flightNumbers(in text: String) -> [Mark] {
        groups("(?<![0-9A-Za-z-])([A-Z]{2}[ \\t]?|[A-Z][0-9][ \\t]|[0-9][A-Z][ \\t])([0-9]{1,4})(?![0-9A-Za-z-]|[:.,/][0-9])", in: text).compactMap { match in
            let airline = match.text[1].trimmingCharacters(in: .whitespaces)
            return notAirlines.contains(airline) ? nil : Mark(value: "\(airline) \(match.text[2])", place: match.place)
        }
    }

    // MARK: Lines

    private func line(at place: Int) -> String { (text as NSString).substring(with: line(around: place)) }

    private func line(around place: Int) -> NSRange {
        lines.last { $0.location <= place } ?? NSRange(location: 0, length: 0)
    }

    /// The lines around a place up to the next empty ones.
    private func paragraph(around place: Int) -> NSRange {
        let whole = text as NSString
        let here = lines.lastIndex { $0.location <= place } ?? 0
        func isEmpty(_ index: Int) -> Bool { whole.substring(with: lines[index]).trimmingCharacters(in: .whitespaces).isEmpty }
        var first = here, last = here
        while first > 0, !isEmpty(first - 1) { first -= 1 }
        while last + 1 < lines.count, !isEmpty(last + 1) { last += 1 }
        return NSUnionRange(lines[first], lines[last])
    }

    private static func lines(of text: String) -> [NSRange] {
        groups("[^\\r\\n]*(?:\\r?\\n|$)", in: text).map { match in
            NSRange(location: match.place, length: (match.text[0].trimmingCharacters(in: .newlines) as NSString).length)
        }
    }

    private static func matches(_ pattern: String, _ text: String) -> Bool { !groups(pattern, in: text).isEmpty }

    private static func groups(_ pattern: String, in text: String) -> [(text: [String], place: Int)] {
        guard let expression = try? NSRegularExpression(pattern: pattern) else { return [] }
        let whole = text as NSString
        return expression.matches(in: text, range: NSRange(location: 0, length: whole.length)).map { match in
            let parts = (0..<match.numberOfRanges).map { match.range(at: $0).location == NSNotFound ? "" : whole.substring(with: match.range(at: $0)) }
            return (parts, match.range.location)
        }
    }
}
#endif
