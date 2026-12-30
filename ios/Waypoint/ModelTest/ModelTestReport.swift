#if MODEL_TEST
import Foundation

/// The results of one way of reading one set, added up: the table of the report and of the screen.
struct ModelTestSummary: Sendable {
    let title: String
    let results: [ModelTestResult]

    /// In the order they were run. Long emails read in parts are apart from those read whole.
    static func of(_ outcome: ModelTestOutcome) -> [ModelTestSummary] {
        ModelTestSet.allCases.flatMap { set -> [ModelTestSummary] in
            let mine = outcome.results.filter { $0.test.set == set }
            let whole = mine.filter { $0.parts == nil }, inParts = mine.filter { $0.parts != nil }
            return [ModelTestSummary(title: set == .longEmails ? "\(set.rawValue), whole" : set.rawValue, results: whole),
                    ModelTestSummary(title: "\(set.rawValue), in parts", results: inParts)].filter { !$0.results.isEmpty }
        }
    }

    var allRight: Int { results.filter(\.allRight).count }
    var unanswered: Int { results.filter { $0.answered == nil }.count }
    var expected: Int { results.compactMap(\.score?.expected).reduce(0, +) }
    var missing: Int { results.compactMap(\.score?.missing.count).reduce(0, +) }
    var extra: Int { results.compactMap(\.score?.extra.count).reduce(0, +) }

    var tallies: [(column: ModelTestColumn, tally: ModelTestTally)] {
        let all = results.compactMap(\.score?.tallies).reduce(into: [:]) { $0.merge($1, uniquingKeysWith: +) }
        return ModelTestColumn.allCases.compactMap { column in all[column].map { (column, $0) } }
    }

    /// The middle and the longest time of the requests that were answered.
    var times: (median: Double, slowest: Double)? {
        let sorted = results.filter { $0.answered != nil }.map(\.seconds).sorted()
        guard let slowest = sorted.last else { return nil }
        let middle = sorted.count / 2
        return (sorted.count % 2 == 1 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2, slowest)
    }

    var headline: String {
        let failed = unanswered == 0 ? "" : ", \(unanswered) without an answer"
        return "\(allRight) of \(results.count) all right\(failed)"
    }

    var speed: String? {
        times.map { "Median \(ModelTestReport.seconds($0.median)), slowest \(ModelTestReport.seconds($0.slowest))" }
    }
}

/// The results as plain text, to paste in a chat or share as a file. Every text the model read is made up, so nothing in it is private.
enum ModelTestReport {
    static let chatLimit = 15_000

    /// With a limit, the cases that don't fit at the end are left out and counted.
    static func text(_ outcome: ModelTestOutcome, limit: Int? = nil, zone: TimeZone = .current) -> String {
        var text = heading(outcome, zone: zone)
        guard outcome.status == .available else { return text + "\n\nNothing was read: \(outcome.status.text)" }
        for summary in ModelTestSummary.of(outcome) { text += "\n\n" + table(summary) }
        text += longTable(outcome.results)
        text += "\n\nRight = the same value. Wrong = another value. Missed = in the email, not answered. Invented = answered, not in the expected answer. "
            + "The fields of a missing booking count as missed, those of an extra one as invented."
        let mistakes = outcome.results.filter { !$0.allRight }.map(lines)
        text += mistakes.isEmpty ? "\n\nNO MISTAKES" : "\n\nMISTAKES"
        for (index, each) in mistakes.enumerated() {
            if let limit, text.count + each.count + 60 > limit {
                return text + "\n\n\(mistakes.count - index) more cases with mistakes are left out here. The shared file has them all."
            }
            text += "\n\n" + each
        }
        return text
    }

    static func seconds(_ value: Double) -> String { String(format: "%.1f s", value) }

    private static func heading(_ outcome: ModelTestOutcome, zone: TimeZone) -> String {
        let day = DateFormatter()
        day.locale = Locale(identifier: "en_US_POSIX")
        day.timeZone = zone
        day.dateFormat = "yyyy-MM-dd HH:mm"
        let device = outcome.before
        var lines = [
            "WAYPOINT: TEST OF APPLE'S ON-DEVICE MODEL",
            "\(day.string(from: outcome.started)), \(outcome.sets.map(\.rawValue).joined(separator: " + "))",
            "\(device.model), iOS \(device.system), app \(device.app)",
        ]
        if let facts = outcome.facts { lines.append("Model: \(facts.variant), context \(facts.contextSize) tokens") }
        lines.append("Low Power Mode: \(device.lowPower ? "on" : "off")\(device.lowPower == outcome.after.lowPower ? "" : ", changed during the run")")
        lines.append("Heat: \(device.heat) at the start, \(outcome.after.heat) at the end")
        if outcome.status == .available, outcome.stoppedEarly {
            lines.append("PARTIAL: stopped after \(outcome.finished) of \(outcome.planned) cases")
        }
        return lines.joined(separator: "\n")
    }

    private static func table(_ summary: ModelTestSummary) -> String {
        let what = summary.results.first?.test.set == .lounges ? "Lounges" : "Bookings"
        var lines = ["\(summary.title.uppercased()): \(summary.headline)"]
        if let speed = summary.speed { lines.append(speed) }
        let counted = summary.unanswered == 0 ? "" : " (in the cases with an answer)"
        lines.append("\(what): \(summary.expected) expected, \(summary.missing) missing, \(summary.extra) extra\(counted)")
        guard !summary.tallies.isEmpty else { return lines.joined(separator: "\n") }
        lines.append(row("field", "right", "wrong", "missed", "invented"))
        for (column, tally) in summary.tallies {
            lines.append(row(column.rawValue, "\(tally.right)", "\(tally.wrong)", "\(tally.missed)", "\(tally.invented)"))
        }
        let codes = summary.tallies.filter { $0.column.isCode && $0.tally.catchable + $0.tally.silent > 0 }
        for (column, tally) in codes {
            lines.append("\(column.rawValue), wrong or invented: \(tally.catchable) not written in the email (an app could catch them), "
                + "\(tally.silent) written in it (silent)")
        }
        return lines.joined(separator: "\n")
    }

    private static func row(_ name: String, _ counts: String...) -> String {
        name.padding(toLength: 18, withPad: " ", startingAt: 0) + counts.map { String(repeating: " ", count: max(1, 9 - $0.count)) + $0 }.joined()
    }

    private static func longTable(_ results: [ModelTestResult]) -> String {
        let long = results.filter { $0.test.set == .longEmails }
        guard !long.isEmpty else { return "" }
        let lines = long.map { each in
            let read = each.parts.map { "\($0) parts" } ?? "whole"
            let tokens = each.tokens.map(String.init) ?? "?"
            return "\(each.test.request.text.count) characters, \(tokens) tokens, \(read), \(seconds(each.seconds)): \(each.verdict)"
        }
        return "\n\nLONG EMAILS, ONE BY ONE\n" + lines.joined(separator: "\n")
    }

    /// One case's mistakes, a line each.
    static func lines(_ result: ModelTestResult) -> String {
        var lines = ["\(result.title) (\(result.test.id), \(seconds(result.seconds)))"]
        if let failure = result.failure {
            lines.append(result.answered == nil ? "- \(failure.text)" : "- \(result.failedParts) of \(result.parts ?? 1) parts failed: \(failure.text)")
        }
        guard let score = result.score else { return lines.joined(separator: "\n") }
        for mistake in score.mistakes {
            let place = score.expected > 1 ? "\(mistake.item): " : ""
            lines.append("- \(place)\(describe(mistake))")
        }
        lines += score.missing.map { "- missing: \($0.summary)" }
        lines += score.extra.map { "- extra: \($0.summary)" }
        return lines.joined(separator: "\n")
    }

    static func describe(_ mistake: ModelTestMistake) -> String {
        let note = mistake.inText.map { $0 ? " (written in the email)" : " (not in the email)" } ?? ""
        switch (mistake.expected, mistake.answered) {
        case (let expected?, let answered?): return "\(mistake.column.rawValue): expected \(expected), answered \(short(answered))\(note)"
        case (let expected?, nil): return "\(mistake.column.rawValue): missed \(expected)"
        case (nil, let answered?): return "\(mistake.column.rawValue): invented \(short(answered))\(note)"
        case (nil, nil): return mistake.column.rawValue
        }
    }

    private static func short(_ value: String) -> String { value.count > 100 ? "\(value.prefix(100))…" : value }
}
#endif
