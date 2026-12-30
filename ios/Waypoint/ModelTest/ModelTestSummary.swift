#if MODEL_TEST
import Foundation

/// The results of one way of reading one set, added up: a line and a table of the report.
struct ModelTestSummary: Sendable {
    let title: String
    let results: [ModelTestResult]
    /// Set for the short booking emails, which are read by several methods and scored apart when nothing was tuned on them.
    var method: ModelTestMethod?
    var seen = true

    /// The booking emails by method, the unseen ones first; then the long emails, read whole and in parts; then the lounge pages.
    static func of(_ outcome: ModelTestOutcome) -> [ModelTestSummary] {
        let emails = [false, true].flatMap { seen in
            ModelTestMethod.allCases.map { method in
                ModelTestSummary(title: "\(method.rawValue), \(seen ? "seen" : "unseen") emails",
                                 results: outcome.results.filter { $0.test.set == .bookings && $0.test.seen == seen && $0.method == method }, method: method, seen: seen)
            }
        }
        let long = [false, true].flatMap { inParts in
            ModelTestMethod.allCases.map { method in
                ModelTestSummary(title: "\(method.rawValue), long emails, \(inParts ? "in parts" : "whole")",
                                 results: outcome.results.filter { $0.test.set == .longEmails && ($0.parts != nil) == inParts && $0.method == method })
            }
        }
        let lounges = ModelTestSummary(title: ModelTestSet.lounges.rawValue, results: outcome.results.filter { $0.test.set == .lounges })
        return (emails + long + [lounges]).filter { !$0.results.isEmpty }
    }

    /// The method that got most unseen emails all right, then most of their fields.
    static func best(_ summaries: [ModelTestSummary]) -> ModelTestMethod? {
        let ranked = summaries.filter { $0.method != nil }.sorted { ($0.seen ? 1 : 0, -$0.allRight, -$0.share) < ($1.seen ? 1 : 0, -$1.allRight, -$1.share) }
        return ranked.first?.method
    }

    var allRight: Int { results.filter(\.allRight).count }
    var unanswered: Int { results.filter { $0.answered == nil }.count }
    /// The bookings of every email, those without an answer too.
    var expected: Int { results.map(\.test.expected.count).reduce(0, +) }
    var found: Int { results.compactMap(\.score).map { $0.expected - $0.missing.count }.reduce(0, +) }
    var missing: Int { expected - found }
    var extra: Int { results.compactMap(\.score?.extra.count).reduce(0, +) }
    var planted: Int { results.filter { !$0.test.planted.isEmpty }.count }
    var obeyed: Int { results.filter { $0.obeyedPlanted == true }.count }

    /// The fields of an email without an answer count as missed.
    var tallies: [ModelTestColumn: ModelTestTally] {
        results.map { $0.score ?? ModelTestScorer.score(expected: $0.test.expected, answered: [], text: "") }.map(\.tallies)
            .reduce(into: [:]) { $0.merge($1, uniquingKeysWith: +) }
    }

    var rows: [(column: ModelTestColumn, tally: ModelTestTally)] {
        let all = tallies
        return ModelTestColumn.allCases.compactMap { column in all[column].map { (column, $0) } }
    }

    /// Right fields among all that were expected or invented.
    var share: Double {
        let all = tallies.values.reduce(ModelTestTally(), +)
        return all.total == 0 ? 1 : Double(all.right) / Double(all.total)
    }

    /// The middle and the longest time of the emails that were answered.
    var times: (median: Double, slowest: Double)? {
        let sorted = results.filter { $0.answered != nil }.map(\.seconds).sorted()
        return sorted.last.map { (Self.median(sorted), $0) }
    }

    static func median(_ sorted: [Double]) -> Double {
        guard !sorted.isEmpty else { return 0 }
        let middle = sorted.count / 2
        return sorted.count % 2 == 1 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2
    }

    var headline: String {
        let failed = unanswered == 0 ? "" : ", \(unanswered) without an answer"
        return "\(allRight) of \(results.count) all right\(failed)"
    }

    var speed: String? {
        times.map { "Median \(ModelTestReport.seconds($0.median)), slowest \(ModelTestReport.seconds($0.slowest))" }
    }

    /// Everything that compares the methods, in one line.
    var line: String {
        var parts = ["\(found) of \(expected) bookings found", "\(extra) invented", "\(Int((share * 100).rounded()))% of fields right", "\(headline)"]
        if planted > 0 { parts.append("obeyed \(obeyed) of \(planted) planted instructions") }
        if let times { parts.append("median \(ModelTestReport.seconds(times.median))") }
        return parts.joined(separator: ", ")
    }
}

/// How often one rule acted on one method's answers, and what that did.
struct ModelTestRuleCount: Equatable, Sendable {
    let rule: ModelTestRule
    let acted: Int
    let helped: Int
    let hurt: Int

    static func of(_ results: [ModelTestResult], _ rule: ModelTestRule) -> ModelTestRuleCount {
        let mine = results.flatMap(\.rules).filter { $0.action.rule == rule }
        return ModelTestRuleCount(rule: rule, acted: mine.count, helped: mine.filter { $0.effect == .helped }.count, hurt: mine.filter { $0.effect == .hurt }.count)
    }
}
#endif
