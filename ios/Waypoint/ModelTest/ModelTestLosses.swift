#if MODEL_TEST
import Foundation

/// Where a booking that is missing from an answer was lost on the way.
struct ModelTestLoss: Equatable, Sendable {
    enum Why: Equatable, Sendable {
        /// Not even the first request was answered.
        case noAnswer
        /// The email was taken for one that holds no booking.
        case takenFor(ModelTestMail)
        case passLeftOut(ModelTestPass)
        case passFailed(ModelTestPass)
        case notListed
        /// Listed, but with a line that isn't in the email.
        case lineNotWritten(String)
        /// Listed with the same line as another, so it was not read by itself.
        case sameLine(String)
        case tooMany
        case detailsFailed(String)
        /// Listed, but its details were another booking's or its own were wrong beyond recognition.
        case details(String, answered: String)
        case rule(ModelTestRule)
        /// Something of its kind was listed with a line that could mean several of them.
        case unclear(String)
    }

    /// What the report counts.
    enum Step: String, CaseIterable, Sendable {
        case notListed = "not listed"
        case lineNotWritten = "listed with a line not in the email"
        case sameLine = "listed with another one's line"
        case details = "lost by the details step"
        case rule = "dropped by a rule"
        case unclear = "unclear"
        case noAnswer = "in an email without an answer"
    }

    let item: ModelTestItem
    let why: Why

    var step: Step {
        switch why {
        case .noAnswer: return .noAnswer
        case .takenFor, .passLeftOut, .passFailed, .notListed, .tooMany: return .notListed
        case .lineNotWritten: return .lineNotWritten
        case .sameLine: return .sameLine
        case .detailsFailed, .details: return .details
        case .rule: return .rule
        case .unclear: return .unclear
        }
    }

    var words: String {
        func quoted(_ line: String) -> String { "“\(line.count > 70 ? "\(line.prefix(70))…" : line)”" }
        switch why {
        case .noAnswer: return "the email has no answer"
        case .takenFor(let mail): return "NOT LISTED, the email was taken for \(mail.words)"
        case .passLeftOut(let pass): return "NOT LISTED, plain code left the pass for \(pass.words) out"
        case .passFailed(let pass): return "NOT LISTED, the pass for \(pass.words) failed"
        case .notListed: return "NOT LISTED"
        case .tooMany: return "NOT READ, more than \(ModelTestTwoSteps.mostBookings) were listed"
        case .lineNotWritten(let line): return "LINE NOT IN THE EMAIL: \(quoted(line))"
        case .sameLine(let line): return "LISTED WITH ANOTHER ONE'S LINE: \(quoted(line))"
        case .detailsFailed(let line): return "DETAILS FAILED for \(quoted(line))"
        case .details(let line, let answered): return "LOST BY THE DETAILS: \(quoted(line)) became \(answered)"
        case .rule(let rule): return "DROPPED BY A RULE: \(rule.rawValue)"
        case .unclear(let line): return "UNCLEAR, listed with a line that fits several: \(quoted(line))"
        }
    }

    /// Every booking that is missing from a booking email's result.
    static func of(_ result: ModelTestResult) -> [ModelTestLoss] {
        guard result.method != nil else { return [] }
        let expected = result.test.expected
        // When every details request failed there is no answer either, but the email was sorted or a booking was listed.
        guard result.answer.items != nil || result.answer.mail != nil || !result.answer.listed.isEmpty else {
            return expected.map { ModelTestLoss(item: $0, why: .noAnswer) }
        }
        let answered = result.answer.items ?? []
        let after = ModelTestScorer.pairing(expected: expected, answered: result.answered ?? []), before = ModelTestScorer.pairing(expected: expected, answered: answered)
        let places = result.answer.listed.map { place(of: $0.booking, among: expected) }
        return expected.indices.filter { after[$0] == nil }.map { index in
            let item = expected[index]
            func why() -> Why {
                if let dropped = result.rules.first(where: { $0.action.field == nil && $0.effect == .hurt && $0.action.item == before[index] }) { return .rule(dropped.action.rule) }
                if let mail = result.answer.mail, !mail.holdsBookings { return .takenFor(mail) }
                let mine = zip(result.answer.listed, places).filter { $0.1 == index }.map(\.0)
                if let best = mine.map({ told($0) }).min(by: { $0.rank < $1.rank }) { return best.why }
                if let pass = result.answer.failedPasses.first(where: { $0.kinds.map(\.rawValue).contains(item[.kind] ?? "") }) { return .passFailed(pass) }
                if let pass = result.answer.leftOut.first(where: { $0.kinds.map(\.rawValue).contains(item[.kind] ?? "") }) { return .passLeftOut(pass) }
                // A line that names none or several of them may stand for one that was found. Only those left over may stand for this one.
                let vague = zip(result.answer.listed, places).filter { $0.1 == nil && $0.0.booking.kind.rawValue == item[.kind] }.map(\.0)
                let taken = expected.indices.filter { after[$0] != nil && !places.contains($0) && expected[$0][.kind] == item[.kind] }.count
                return vague.count > taken ? .unclear(vague[taken].booking.line) : .notListed
            }
            return ModelTestLoss(item: item, why: why())
        }
    }

    /// How far it came: the furthest is the one that explains the loss.
    private static func told(_ listed: ModelTestListed) -> (rank: Int, why: Why) {
        let line = listed.booking.line
        switch listed.fate {
        case .read(let items): return (0, .details(line, answered: items.first?.summary ?? "nothing"))
        case .failed: return (1, .detailsFailed(line))
        case .repeated: return (2, .sameLine(line))
        case .notWritten: return (3, .lineNotWritten(line))
        case .tooMany: return (4, .tooMany)
        case .setAside(let mail): return (5, .takenFor(mail))
        }
    }

    /// The one expected booking that a listed line speaks of, or nil when it fits none or several equally well.
    static func place(of booking: ModelTestFound.Booking, among expected: [ModelTestItem]) -> Int? {
        let line = ModelTestWritten(booking.line)
        let points = expected.map { item -> Int in
            let points = agreement(item, line)
            // A line of another kind has to say more than a day they share.
            return item[.kind] == booking.kind.rawValue || points >= 4 ? points : 0
        }
        guard let most = points.max(), most > 0, points.filter({ $0 == most }).count == 1 else { return nil }
        return points.firstIndex(of: most)
    }

    private static func agreement(_ item: ModelTestItem, _ line: ModelTestWritten) -> Int {
        func held(_ field: ModelTestField) -> Bool { item.all(field).contains { line.holds($0, field, flight: item.isFlight) } }
        var points = 0
        if held(.flightNumber) { points += 4 }
        if item.isFlight {
            let from = held(.from), to = held(.to)
            points += (from ? 1 : 0) + (to ? 1 : 0)
            // The way back has the same two airports the other way round.
            if from, to, let first = item[.from].flatMap({ line.text.range(of: $0) }), let second = item[.to].flatMap({ line.text.range(of: $0) }), first.lowerBound < second.lowerBound {
                points += 1
            }
        } else {
            points += (held(.from) || held(.company) || held(.to) ? 3 : 0) + (held(.confirmation) ? 2 : 0) + (held(.address) ? 3 : 0)
        }
        if held(.startDate) { points += 2 }
        if item[.endDate] != item[.startDate], held(.endDate) { points += 1 }
        if let time = item[.startTime], line.prints(time: time) { points += 2 }
        if let time = item[.endTime], line.prints(time: time) { points += 1 }
        return points
    }
}

extension ModelTestMail {
    var words: String {
        switch self {
        case .newBooking: return "a new booking"
        case .changedBooking: return "a changed booking"
        case .reminder: return "a reminder"
        case .cancelledBooking: return "a cancelled booking"
        case .advertisement: return "an advertisement"
        case .accountStatement: return "an account statement"
        case .other: return "something else"
        }
    }
}

/// What method E's plain-code check left out, over some results.
struct ModelTestPassCount: Equatable, Sendable {
    let made: Int
    let leftOut: Int
    /// The emails, by id, in which a pass was left out although such a booking is in the email.
    let needed: [String]

    static func of(_ results: [ModelTestResult]) -> ModelTestPassCount {
        let mine = results.filter { $0.method == .byType && $0.answer.mail?.holdsBookings == true }
        let leftOut = mine.map(\.answer.leftOut.count).reduce(0, +)
        let needed = mine.filter { result in
            let kinds = Set(result.test.expected.compactMap { $0[.kind] })
            return result.answer.leftOut.contains { $0.kinds.contains { kinds.contains($0.rawValue) } }
        }
        return ModelTestPassCount(made: mine.count * ModelTestPass.allCases.count - leftOut, leftOut: leftOut, needed: needed.map(\.test.id))
    }
}
#endif
