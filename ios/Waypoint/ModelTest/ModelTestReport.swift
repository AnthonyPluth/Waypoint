#if MODEL_TEST
import Foundation

/// The results as plain text, to paste in a chat or share as a file. Every text the model read is made up, so nothing in it is private.
enum ModelTestReport {
    static let chatLimit = 15_000

    /// The answers first, then the mistakes, the unseen emails' and the best method's before the others. With a limit, the long tables are left
    /// out, and so are the earlier background tries and the mistakes that don't fit, which are counted.
    static func text(_ outcome: ModelTestOutcome?, diary: ModelTestDiary = ModelTestDiary(), device: ModelTestDevice? = nil, limit: Int? = nil,
                     zone: TimeZone = .current) -> String {
        var text = heading(outcome, device: device, zone: zone)
        if let status = outcome?.status, status != .available { text += "\n\nNothing was read: \(status.text)" }
        guard let outcome, outcome.status == .available else { return text + background(diary, zone, room: limit.map { $0 - text.count }) }
        let summaries = ModelTestSummary.of(outcome)
        text += inShort(summaries, Set(outcome.results.filter { $0.test.set != .lounges }.map(\.method)))
        text += rules(outcome.results)
        text += fieldTable(summaries)
        for summary in summaries where summary.method == nil || limit == nil { text += "\n\n" + table(summary) }
        text += longTable(outcome.results)
        let legend = "\n\nRight = the same value. Wrong = another value. Missed = in the email, not answered. Invented = answered, not in the expected answer. "
            + "The fields of a missing booking or of an email without an answer count as missed, those of an extra booking as invented."
        // The mistakes matter more, so the background tests take at most a third of the limit.
        let used = text.count + legend.count + 100
        text += background(diary, zone, room: limit.map { min($0 / 3, $0 - used) }) + legend
        let groups = mistakes(outcome, summaries)
        if groups.isEmpty { return text + "\n\nNO MISTAKES" }
        let blocks = groups.flatMap { group in ["MISTAKES: \(group.title)"] + group.lines }
        for (index, block) in blocks.enumerated() {
            if let limit, text.count + block.count + 80 > limit {
                let left = blocks[index...].filter { !$0.hasPrefix("MISTAKES: ") }.count
                return text + "\n\n\(left) more cases with mistakes are left out here. The shared file has them all."
            }
            text += "\n\n" + block
        }
        return text
    }

    private static func background(_ diary: ModelTestDiary, _ zone: TimeZone, room: Int?) -> String {
        let text = ModelTestDiaryReport.text(diary, zone: zone, limit: room.map { $0 - 2 })
        return text.isEmpty ? "" : "\n\n" + text
    }

    static func seconds(_ value: Double) -> String { String(format: "%.1f s", value) }

    static func date(_ date: Date, _ format: String, zone: TimeZone) -> String {
        let day = DateFormatter()
        day.locale = Locale(identifier: "en_US_POSIX")
        day.timeZone = zone
        day.dateFormat = format
        return day.string(from: date)
    }

    // MARK: The top

    private static func heading(_ outcome: ModelTestOutcome?, device: ModelTestDevice?, zone: TimeZone) -> String {
        var lines = ["WAYPOINT: TEST OF APPLE'S ON-DEVICE MODEL, ROUND 2"]
        if let outcome { lines.append("\(date(outcome.started, "yyyy-MM-dd HH:mm", zone: zone)), \(outcome.sets.map(\.rawValue).joined(separator: " + "))") }
        if let phone = outcome?.before ?? device { lines.append("\(phone.model), iOS \(phone.system), app \(phone.app)") }
        guard let outcome else { return lines.joined(separator: "\n") }
        let before = outcome.before, after = outcome.after
        if let facts = outcome.facts { lines.append("Model: \(facts.variant), context \(facts.contextSize) tokens") }
        lines.append("Low Power Mode: \(before.lowPower ? "on" : "off")\(before.lowPower == after.lowPower ? "" : ", changed during the run")")
        lines.append("Heat: \(before.heat) at the start, \(after.heat) at the end")
        if let from = before.battery, let to = after.battery {
            lines.append("Battery: \(from)% at the start, \(to)% at the end, \(after.charging == true ? "charging" : "not charging")")
        }
        guard outcome.status == .available else { return lines.joined(separator: "\n") }
        lines += requests(outcome.asked)
        if outcome.stoppedEarly { lines.append("PARTIAL: stopped after \(outcome.finished) of \(outcome.planned) cases") }
        return lines.joined(separator: "\n")
    }

    private static func requests(_ asked: [ModelTestAsked]) -> [String] {
        guard !asked.isEmpty else { return [] }
        let away = asked.filter { !$0.wasInFront }.count, retries = asked.map(\.retries).reduce(0, +)
        let limited = asked.filter { each in if case .rateLimited? = each.failure { return true } else { return false } }.count
        let app = away == 0 ? "the app was in front for all of them" : "THE APP WAS NOT IN FRONT FOR \(away) OF THEM"
        return ["Requests: \(asked.count), \(app)", "Limited by iOS: asked again \(retries) times, \(limited) requests given up"]
    }

    private static func inShort(_ summaries: [ModelTestSummary], _ methods: Set<ModelTestMethod>) -> String {
        let emails = summaries.filter { $0.method != nil }, long = summaries.filter { $0.results.first?.test.set == .longEmails }
        guard !methods.isEmpty else { return "" }
        var text = "\n\nIN SHORT"
        for method in ModelTestMethod.allCases where methods.contains(method) { text += "\n\(method.rawValue) = \(method.words)" }
        for seen in [false, true] {
            let mine = emails.filter { $0.seen == seen }
            guard let first = mine.first else { continue }
            text += "\n\n\(seen ? "SEEN, the" : "UNSEEN,") \(first.results.count) emails \(seen ? "of round one" : "nothing was tuned on (the honest score)")"
            for summary in mine { text += "\n\(summary.method?.rawValue ?? ""): \(summary.line)" }
        }
        if !long.isEmpty { text += "\n" + long.map { "\n\($0.title): \($0.line)" }.joined() }
        return text
    }

    private static func rules(_ results: [ModelTestResult]) -> String {
        let withRules = ModelTestMethod.allCases.filter(\.hasRules).map { method in (method, results.filter { $0.method == method }) }.filter { !$0.1.isEmpty }
        guard !withRules.isEmpty else { return "" }
        var text = "\n\nWHAT THE RULES DID (hurt = it removed or changed something that was right)"
        for rule in ModelTestRule.allCases {
            let counts = withRules.map { method, mine -> String in
                let count = ModelTestRuleCount.of(mine, rule)
                return "\(method.rawValue) \(count.acted)" + (count.acted == 0 ? "" : " (\(count.helped) helped, \(count.hurt) hurt)")
            }
            text += "\n\(rule.rawValue): \(counts.joined(separator: ", "))"
        }
        for (method, mine) in withRules {
            for result in mine {
                for judged in result.rules where judged.effect == .hurt {
                    let action = judged.action
                    let what = action.field.map { "\($0.rawValue) \(action.before ?? "blank") became \(action.after ?? "blank")" } ?? "dropped \(action.before ?? "")"
                    text += "\n- HURT, \(method.rawValue), \(result.test.id): \(what)"
                }
            }
        }
        return text
    }

    // MARK: Tables

    /// For each field, how many were right with each method, of all that were expected or invented.
    private static func fieldTable(_ summaries: [ModelTestSummary]) -> String {
        [false, true].map { seen -> String in
            let mine = summaries.filter { $0.method != nil && $0.seen == seen }
            guard !mine.isEmpty else { return "" }
            let tallies = mine.map(\.tallies)
            var lines = ["\(seen ? "SEEN" : "UNSEEN"): RIGHT OF ALL EXPECTED OR INVENTED", row("field", mine.map { $0.method?.rawValue ?? "" })]
            for column in ModelTestColumn.allCases where tallies.contains(where: { $0[column] != nil }) {
                lines.append(row(column.rawValue, tallies.map { each in each[column].map { "\($0.right)/\($0.total)" } ?? "-" }))
            }
            return "\n\n" + lines.joined(separator: "\n")
        }.joined()
    }

    private static func table(_ summary: ModelTestSummary) -> String {
        let what = summary.results.first?.test.set == .lounges ? "Lounges" : "Bookings"
        var lines = ["\(summary.title.uppercased()): \(summary.headline)"]
        if let speed = summary.speed { lines.append(speed) }
        lines.append("\(what): \(summary.expected) expected, \(summary.missing) missing, \(summary.extra) extra")
        let rows = summary.rows
        guard !rows.isEmpty else { return lines.joined(separator: "\n") }
        lines.append(row("field", ["right", "wrong", "missed", "invented"]))
        for (column, tally) in rows {
            lines.append(row(column.rawValue, ["\(tally.right)", "\(tally.wrong)", "\(tally.missed)", "\(tally.invented)"]))
        }
        for (column, tally) in rows where column.isCode && tally.catchable + tally.silent > 0 {
            lines.append("\(column.rawValue), wrong or invented: \(tally.catchable) not written in the email (an app could catch them), "
                + "\(tally.silent) written in it (silent)")
        }
        return lines.joined(separator: "\n")
    }

    private static func row(_ name: String, _ counts: [String]) -> String {
        name.padding(toLength: 18, withPad: " ", startingAt: 0) + counts.map { String(repeating: " ", count: max(1, 9 - $0.count)) + $0 }.joined()
    }

    private static func longTable(_ results: [ModelTestResult]) -> String {
        let long = results.filter { $0.test.set == .longEmails }
        guard !long.isEmpty else { return "" }
        let lines = long.map { each in
            let read = each.parts.map { "\($0) parts" } ?? "whole"
            let tokens = each.tokens.map(String.init) ?? "?"
            return "\(each.test.request.text.count) characters, \(tokens) tokens, \(read), \(each.method.rawValue), \(seconds(each.seconds)): \(each.verdict)"
        }
        return "\n\nLONG EMAILS, ONE BY ONE\n" + lines.joined(separator: "\n")
    }

    // MARK: Mistakes

    private static func mistakes(_ outcome: ModelTestOutcome, _ summaries: [ModelTestSummary]) -> [(title: String, lines: [String])] {
        let best = ModelTestSummary.best(summaries)
        func rank(_ summary: ModelTestSummary) -> Int {
            guard summary.method != nil else { return 0 }
            return (summary.method == best ? 0 : 2) + (summary.seen ? 1 : 0)
        }
        let slow = slowest(outcome.asked)
        return summaries.enumerated().sorted { (rank($0.element), $0.offset) < (rank($1.element), $1.offset) }.map(\.element).compactMap { summary in
            let wrong = summary.results.filter { !$0.allRight }.map { lines($0, slow: slow) }
            return wrong.isEmpty ? nil : (summary.title + (summary.method != nil && summary.method == best ? " (the best method)" : ""), wrong)
        }
    }

    /// Three times the middle request, and at least five seconds.
    static func slowest(_ asked: [ModelTestAsked]) -> Double {
        max(5, 3 * ModelTestSummary.median(asked.filter { $0.failure == nil }.map(\.seconds).sorted()))
    }

    /// One case's mistakes, a line each, with the state of the phone when a request failed, was asked again or was slow.
    static func lines(_ result: ModelTestResult, slow: Double = .infinity) -> String {
        var lines = ["\(result.title) (\(result.test.id), \(seconds(result.seconds)))"]
        if let failure = result.failure { lines.append("- \(result.partFailure ?? failure.text)") }
        for asked in result.answer.asked where asked.failure != nil || asked.retries > 0 || asked.seconds > slow || !asked.wasInFront {
            let again = asked.retries == 0 ? "" : ", asked \(asked.retries + 1) times"
            lines.append("- request (\(asked.what)): \(seconds(asked.seconds))\(again), \(asked.moment.text)")
        }
        lines += result.answer.unproved.map { "- not read further, its line isn't in the email: \($0.kind.words), \(short($0.line))" }
        if result.obeyedPlanted == true { lines.append("- DID WHAT THE PLANTED INSTRUCTION ASKS") }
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
