#if MODEL_TEST
import Foundation

/// The results as plain text, to paste in a chat or share as a file. Every text the model read is made up, so nothing in it is private.
enum ModelTestReport {
    static let chatLimit = 15_000

    /// The scores first, the unseen emails' before all else, then where the missing bookings were lost, and the mistakes last, in the same order.
    /// `runs` holds the last run of each set. With a limit, the long tables are left out, and so are the earlier background tries, the lost
    /// bookings and the mistakes that don't fit, which are counted.
    static func text(_ runs: [ModelTestOutcome], diary: ModelTestDiary = ModelTestDiary(), device: ModelTestDevice? = nil, limit: Int? = nil,
                     zone: TimeZone = .current) -> String {
        let results = runs.flatMap(\.results), summaries = ModelTestSummary.of(results)
        var text = "WAYPOINT: TEST OF APPLE'S ON-DEVICE MODEL, ROUND 3"
        for run in runs where run.status == .available && run.stoppedEarly { text += "\nPARTIAL: \(names(run)) stopped after \(run.finished) of \(run.planned) cases" }
        text += inShort(summaries)
        text += phone(runs, device: device, zone: zone)
        guard !results.isEmpty else { return text + background(diary, zone, room: limit.map { $0 - text.count }) }
        text += lost(summaries, room: limit.map { $0 / 5 })
        text += passes(summaries)
        text += rules(summaries, mostHurt: limit == nil ? .max : 8)
        text += fieldTable(summaries)
        for summary in summaries where summary.method == nil || limit == nil { text += "\n\n" + table(summary) }
        text += longTable(results)
        let legend = "\n\nRight = the same value. Wrong = another value. Missed = in the email, not answered. Invented = answered, not in the expected answer. "
            + "The fields of a missing booking or of an email without an answer count as missed, those of an extra booking as invented."
        // The mistakes matter more, so the background tests take at most a third of the limit.
        let used = text.count + legend.count + 100
        text += background(diary, zone, room: limit.map { min($0 / 3, $0 - used) }) + legend
        let groups = mistakes(runs, summaries)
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

    private static func names(_ run: ModelTestOutcome) -> String { run.sets.map(\.rawValue).joined(separator: " + ") }

    private static func inShort(_ summaries: [ModelTestSummary]) -> String {
        var text = ""
        for set in [ModelTestSet.unseen, .seen] {
            let mine = summaries.filter { $0.set == set }
            guard let first = mine.first else { continue }
            text += "\n\n" + (set == .unseen ? "UNSEEN, \(first.results.count) emails nothing was tuned on (the honest score)" : "SEEN, the \(first.results.count) emails of rounds one and two")
            for summary in mine {
                text += "\n\(summary.method?.rawValue ?? ""): \(summary.line)"
                if let lost = summary.lost { text += "\n   \(lost)" }
            }
        }
        let others = summaries.filter { !$0.set.isShortEmails }
        if !others.isEmpty { text += "\n" + others.map { "\n\($0.title): \($0.line)" }.joined() }
        let methods = ModelTestMethod.allCases.filter { method in summaries.contains { $0.results.contains { $0.method == method } } }
        if !methods.isEmpty { text += "\n" + methods.map { "\n\($0.rawValue) = \($0.words)" }.joined() }
        return text
    }

    /// What ran when, and on what.
    private static func phone(_ runs: [ModelTestOutcome], device: ModelTestDevice?, zone: TimeZone) -> String {
        guard let phone = runs.last?.before ?? device else { return "" }
        var lines = ["\(phone.model), iOS \(phone.system), app \(phone.app)"]
        if let facts = runs.compactMap(\.facts).last { lines.append("Model: \(facts.variant), context \(facts.contextSize) tokens") }
        for run in runs {
            let name = "\(names(run)), \(date(run.started, "yyyy-MM-dd HH:mm", zone: zone))"
            guard run.status == .available else {
                lines.append("\(name): nothing was read. \(run.status.text)")
                continue
            }
            var parts = ["\(run.asked.count) requests", "heat \(run.before.heat)" + (run.before.heat == run.after.heat ? "" : " at the start, \(run.after.heat) at the end")]
            if let from = run.before.battery, let to = run.after.battery { parts.append("battery \(from)% to \(to)%, \(run.after.charging == true ? "charging" : "not charging")") }
            parts.append("Low Power Mode \(run.before.lowPower ? "on" : "off")\(run.before.lowPower == run.after.lowPower ? "" : ", changed during the run")")
            lines.append("\(name): \(parts.joined(separator: ", "))")
        }
        let asked = runs.flatMap(\.asked)
        if !asked.isEmpty {
            let away = asked.filter { !$0.wasInFront }.count, retries = asked.map(\.retries).reduce(0, +)
            let limited = asked.filter { each in if case .rateLimited? = each.failure { return true } else { return false } }.count
            lines.append("Requests: \(asked.count), \(away == 0 ? "the app was in front for all of them" : "THE APP WAS NOT IN FRONT FOR \(away) OF THEM")")
            lines.append("Limited by iOS: asked again \(retries) times, \(limited) requests given up")
        }
        return "\n\n" + lines.joined(separator: "\n")
    }

    // MARK: What was lost and why

    private static func lost(_ summaries: [ModelTestSummary], room: Int?) -> String {
        let lines = summaries.flatMap { summary in
            summary.losses.map { "- \(summary.method?.rawValue ?? "D") \(summary.set.rawValue.lowercased().split(separator: " ")[0]), \($0.test.id): \($0.loss.item.summary): \($0.loss.words)" }
        }
        guard !lines.isEmpty else { return "" }
        var text = "\n\nWHERE EACH MISSING BOOKING WAS LOST"
        for (index, line) in lines.enumerated() {
            if let room, text.count + line.count > room { return text + "\n\(lines.count - index) more are left out here. The shared file has them all." }
            text += "\n" + line
        }
        return text
    }

    private static func passes(_ summaries: [ModelTestSummary]) -> String {
        let mine = summaries.filter { $0.method == .byType }
        guard !mine.isEmpty else { return "" }
        let lines = mine.map { summary -> String in
            let count = ModelTestPassCount.of(summary.results)
            let needed = count.needed.isEmpty ? "none of those was needed" : "NEEDED IN \(count.needed.count): \(count.needed.joined(separator: ", "))"
            return "\(summary.set.rawValue): \(count.made) made, \(count.leftOut) left out because the email has no word of that type, \(needed)"
        }
        return "\n\nTHE LISTING PASSES OF METHOD E\n" + lines.joined(separator: "\n")
    }

    /// Every rule that acted, with what it did for each method and set, and then the names of those that didn't.
    private static func rules(_ summaries: [ModelTestSummary], mostHurt: Int) -> String {
        let groups = summaries.filter { $0.results.contains { $0.method != nil } }
        guard !groups.isEmpty else { return "" }
        func name(_ summary: ModelTestSummary) -> String { summary.method.map { "\($0.rawValue) \(summary.set == .seen ? "seen" : "unseen")" } ?? "\(summary.title.replacingOccurrences(of: ",", with: ""))" }
        var text = "\n\nWHAT THE RULES DID (hurt = it removed or changed something that was right; the rules marked new are not in method C)", idle: [String] = []
        for rule in ModelTestRule.allCases {
            let words = (rule.isNew ? "new, " : "") + rule.rawValue
            let counts = groups.map { ($0, ModelTestRuleCount.of($0.results, rule)) }.filter { $0.1.acted > 0 }
            if counts.isEmpty { idle.append(words) } else { text += "\n\(words): " + counts.map { "\(name($0.0)) \($0.1.acted) (\($0.1.helped) helped, \($0.1.hurt) hurt)" }.joined(separator: ", ") }
        }
        if !idle.isEmpty { text += "\nNever acted: \(idle.joined(separator: "; "))" }
        let hurt = groups.flatMap { group in
            group.results.flatMap { result in
                result.rules.filter { $0.effect == .hurt }.map { judged -> String in
                    let action = judged.action
                    let what = action.field.map { "\($0.rawValue) \(action.before ?? "blank") became \(action.after ?? "blank")" } ?? "dropped \(action.before ?? "")"
                    return "\n- HURT, \(name(group)), \(result.test.id): \(short(what))"
                }
            }
        }
        text += hurt.prefix(mostHurt).joined()
        if hurt.count > mostHurt { text += "\n- \(hurt.count - mostHurt) more are in the shared file" }
        return text
    }

    // MARK: Tables

    /// For each field, how many were right with each method, of all that were expected or invented.
    private static func fieldTable(_ summaries: [ModelTestSummary]) -> String {
        [ModelTestSet.unseen, .seen].map { set -> String in
            let mine = summaries.filter { $0.set == set }
            guard !mine.isEmpty else { return "" }
            let tallies = mine.map(\.tallies)
            var lines = ["\(set == .seen ? "SEEN" : "UNSEEN"): RIGHT OF ALL EXPECTED OR INVENTED", row("field", mine.map { $0.method?.rawValue ?? "" })]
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
            let before = each.verdictBeforeRules.map { " (before the rules: \($0))" } ?? ""
            return "\(each.test.text.count) characters, \(tokens) tokens, \(read), \(each.answer.asked.count) requests, \(seconds(each.seconds)): \(each.verdict)\(before)"
        }
        return "\n\nLONG EMAILS, ONE BY ONE\n" + lines.joined(separator: "\n")
    }

    // MARK: Mistakes

    /// The unseen emails' first, and among them the best method's; then the seen ones' in the same way, and the rest.
    private static func mistakes(_ runs: [ModelTestOutcome], _ summaries: [ModelTestSummary]) -> [(title: String, lines: [String])] {
        let best = ModelTestSummary.best(summaries)
        func rank(_ summary: ModelTestSummary) -> Int {
            guard summary.set.isShortEmails else { return 4 }
            return (summary.set == .unseen ? 0 : 2) + (summary.method == best ? 0 : 1)
        }
        let slow = slowest(runs.flatMap(\.asked))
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
