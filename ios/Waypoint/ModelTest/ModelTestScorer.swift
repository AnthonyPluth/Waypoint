#if MODEL_TEST
import Foundation

struct ModelTestTally: Equatable, Sendable {
    var right = 0
    var wrong = 0
    var missed = 0
    var invented = 0
    /// Of the wrong and invented codes: not written in the email, so an app could catch them.
    var catchable = 0
    /// Of the wrong and invented codes: written somewhere in the email, so an app would believe them.
    var silent = 0

    var total: Int { right + wrong + missed + invented }

    static func + (one: ModelTestTally, two: ModelTestTally) -> ModelTestTally {
        ModelTestTally(right: one.right + two.right, wrong: one.wrong + two.wrong, missed: one.missed + two.missed,
                       invented: one.invented + two.invented, catchable: one.catchable + two.catchable, silent: one.silent + two.silent)
    }
}

struct ModelTestMistake: Equatable, Sendable {
    /// Which expected booking or lounge, from 1.
    let item: Int
    let column: ModelTestColumn
    let expected: String?
    let answered: String?
    /// For a wrong or invented code: whether it is written in the email.
    let inText: Bool?
}

struct ModelTestScore: Equatable, Sendable {
    var tallies: [ModelTestColumn: ModelTestTally] = [:]
    var expected = 0
    var missing: [ModelTestItem] = []
    var extra: [ModelTestItem] = []
    var mistakes: [ModelTestMistake] = []

    var allRight: Bool { missing.isEmpty && extra.isEmpty && mistakes.isEmpty }
}

enum ModelTestScorer {
    /// Scores an answer against what the fixture expects. The fields of a missing booking count as missed and those of an extra one as invented.
    static func score(expected: [ModelTestItem], answered: [ModelTestItem], text: String) -> ModelTestScore {
        var score = ModelTestScore()
        score.expected = expected.count
        let pairs = pairing(expected: expected, answered: answered)
        for (index, wanted) in expected.enumerated() {
            guard let given = pairs[index].map({ answered[$0] }) else {
                score.missing.append(wanted)
                for (field, values) in wanted.values {
                    score.tallies[.of(field, flight: wanted.isFlight), default: ModelTestTally()].missed += field.isList ? values.count : 1
                }
                continue
            }
            for field in ModelTestField.allCases {
                compare(field, wanted, given, item: index + 1, text: text, into: &score)
            }
        }
        let used = Set(pairs.compactMap { $0 })
        for (index, given) in answered.enumerated() where !used.contains(index) {
            score.extra.append(given)
            for (field, values) in given.values {
                let column = ModelTestColumn.of(field, flight: given.isFlight)
                for value in field.isList ? values : Array(values.prefix(1)) {
                    invented(value, column, text: text, into: &score)
                }
            }
        }
        return score
    }

    private static func compare(_ field: ModelTestField, _ wanted: ModelTestItem, _ given: ModelTestItem, item: Int, text: String,
                                into score: inout ModelTestScore) {
        let column = ModelTestColumn.of(field, flight: wanted.isFlight)
        if field.isList {
            var left = given.all(field)
            for value in wanted.all(field) {
                if let match = left.firstIndex(where: { ModelTestCompare.same(column, expected: value, answered: $0) }) {
                    left.remove(at: match)
                    score.tallies[column, default: ModelTestTally()].right += 1
                } else {
                    score.tallies[column, default: ModelTestTally()].missed += 1
                    score.mistakes.append(ModelTestMistake(item: item, column: column, expected: value, answered: nil, inText: nil))
                }
            }
            for value in left {
                let inText = invented(value, column, text: text, into: &score)
                score.mistakes.append(ModelTestMistake(item: item, column: column, expected: nil, answered: value, inText: inText))
            }
            return
        }
        switch (wanted[field], given[field]) {
        case (nil, nil):
            return
        case (let expected?, nil):
            score.tallies[column, default: ModelTestTally()].missed += 1
            score.mistakes.append(ModelTestMistake(item: item, column: column, expected: expected, answered: nil, inText: nil))
        case (nil, let answered?):
            let inText = invented(answered, column, text: text, into: &score)
            score.mistakes.append(ModelTestMistake(item: item, column: column, expected: nil, answered: answered, inText: inText))
        case (let expected?, let answered?):
            if wanted.all(field).contains(where: { ModelTestCompare.same(column, expected: $0, answered: answered) }) {
                score.tallies[column, default: ModelTestTally()].right += 1
                return
            }
            score.tallies[column, default: ModelTestTally()].wrong += 1
            let inText = checked(answered, column, text: text, into: &score)
            score.mistakes.append(ModelTestMistake(item: item, column: column, expected: expected, answered: answered, inText: inText))
        }
    }

    @discardableResult
    private static func invented(_ value: String, _ column: ModelTestColumn, text: String, into score: inout ModelTestScore) -> Bool? {
        score.tallies[column, default: ModelTestTally()].invented += 1
        return checked(value, column, text: text, into: &score)
    }

    private static func checked(_ value: String, _ column: ModelTestColumn, text: String, into score: inout ModelTestScore) -> Bool? {
        guard column.isCode else { return nil }
        let inText = ModelTestCompare.appears(value, column, in: text)
        if inText {
            score.tallies[column, default: ModelTestTally()].silent += 1
        } else {
            score.tallies[column, default: ModelTestTally()].catchable += 1
        }
        return inText
    }

    /// For each expected item, the answer it goes with: the pairing whose fields agree most in all. Items that agree on nothing stay apart.
    static func pairing(expected: [ModelTestItem], answered: [ModelTestItem]) -> [Int?] {
        guard !expected.isEmpty, !answered.isEmpty, expected.count < 16 else { return expected.map { _ in nil } }
        let agree = answered.map { given in expected.map { agreement($0, given) } }
        var best: [Int: (total: Int, pairs: [Int?])] = [0: (0, expected.map { _ in nil })]
        for (index, row) in agree.enumerated() {
            for (taken, state) in best.sorted(by: { $0.key < $1.key }) {
                for (wanted, points) in row.enumerated() where points > 0 && taken & (1 << wanted) == 0 {
                    let next = taken | (1 << wanted)
                    guard state.total + points > best[next]?.total ?? 0 else { continue }
                    var pairs = state.pairs
                    pairs[wanted] = index
                    best[next] = (state.total + points, pairs)
                }
            }
        }
        return best.sorted { ($0.value.total, -$0.key) > ($1.value.total, -$1.key) }[0].value.pairs
    }

    private static func agreement(_ wanted: ModelTestItem, _ given: ModelTestItem) -> Int {
        ModelTestField.allCases.reduce(0) { total, field in
            let column = ModelTestColumn.of(field, flight: wanted.isFlight)
            let agrees = wanted.all(field).contains { value in
                given.all(field).contains { ModelTestCompare.same(column, expected: value, answered: $0) }
            }
            guard agrees else { return total }
            return total + ([.flightNumber, .from, .to, .startDate, .confirmation, .name].contains(field) ? 3 : 1)
        }
    }
}

/// Whether what a rule did made the answer better, by the right answer.
enum ModelTestEffect: String, Sendable {
    case helped, hurt, neither
}

struct ModelTestJudged: Equatable, Sendable {
    let action: ModelTestRuleAction
    let effect: ModelTestEffect

    /// Which right booking an answered one stands for is read from the answer after the rules. Dropping one is right when its booking is still found.
    static func judge(_ ruled: ModelTestRuled, answered: [ModelTestItem], expected: [ModelTestItem]) -> [ModelTestJudged] {
        let first = ModelTestScorer.pairing(expected: expected, answered: answered)
        let last = ModelTestScorer.pairing(expected: expected, answered: ruled.items).map { $0.map { ruled.kept[$0] } }
        return ruled.actions.map { action in
            let place = last.firstIndex { $0 == action.item } ?? first.indices.first { first[$0] == action.item && last[$0] == nil }
            return ModelTestJudged(action: action, effect: effect(action, answered[action.item], place.map { expected[$0] }))
        }
    }

    private static func effect(_ action: ModelTestRuleAction, _ given: ModelTestItem, _ wanted: ModelTestItem?) -> ModelTestEffect {
        guard let wanted else { return action.field == nil ? .helped : .neither }
        func isRight(_ field: ModelTestField, _ value: String?) -> Bool {
            guard let value, let right = wanted.values[field] else { return value == nil && wanted[field] == nil }
            return right.contains { ModelTestCompare.same(.of(field, flight: wanted.isFlight), expected: $0, answered: value) }
        }
        guard let field = action.field else {
            let isReal = isRight(.startDate, given[.startDate]) || (given[.confirmation] != nil && isRight(.confirmation, given[.confirmation]) && isRight(.kind, given[.kind]))
            return isReal ? .hurt : .neither
        }
        switch (isRight(field, action.before), isRight(field, action.after)) {
        case (false, true): return .helped
        case (true, false): return .hurt
        default: return .neither
        }
    }
}
#endif
