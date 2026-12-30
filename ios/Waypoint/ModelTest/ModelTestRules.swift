#if MODEL_TEST
import Foundation

/// Plain-code checks of the model's answer against the email. They ask the model nothing, so they cost no time.
enum ModelTestRule: String, CaseIterable, Sendable {
    case nothingWritten = "booking with nothing that tells it apart in the email: dropped"
    case notWritten = "code, airport or flight number not in the email: blanked"
    case year = "year taken from the booking date"
    case undated = "booking without a date: dropped"
    case startNotWritten = "start date or time not in the email: dropped"
    case madeUpReturn = "return flight that starts where and when the first one lands: dropped"
    case sharedCode = "second booking under one code with no times of its own: dropped"
    case flightNumber = "flight number filled in from the email"
    case endFilled = "blank end date filled in"
    case endCorrected = "end date not in the email corrected"
}

/// One thing a rule did to one booking of the answer.
struct ModelTestRuleAction: Equatable, Sendable {
    let rule: ModelTestRule
    /// Which booking of the answer before any rule, from 0.
    let item: Int
    /// Nil when the whole booking was dropped.
    let field: ModelTestField?
    let before: String?
    let after: String?
}

struct ModelTestRuled: Equatable, Sendable {
    let items: [ModelTestItem]
    /// Which booking of the answer before any rule each of `items` is.
    let kept: [Int]
    let actions: [ModelTestRuleAction]
}

enum ModelTestRules {
    static func apply(_ answered: [ModelTestItem], text: String) -> ModelTestRuled {
        var work = Work(answered, text: text)
        work.dropWhatIsNotInTheEmailAtAll()
        work.blankWhatIsNotWritten()
        work.takeTheYearFromTheBookingDate()
        work.dropWhatHasNoWrittenStart()
        work.dropMadeUpReturns()
        work.dropSecondBookingsUnderOneCode()
        work.fillFlightNumbers()
        work.fillAndCorrectEndDates()
        return ModelTestRuled(items: work.kept.map(\.item), kept: work.kept.map(\.index), actions: work.actions)
    }

    private struct Work {
        var kept: [(index: Int, item: ModelTestItem)]
        var actions: [ModelTestRuleAction] = []
        let text: String
        let written: ModelTestWritten

        init(_ answered: [ModelTestItem], text: String) {
            kept = answered.enumerated().map { ($0.offset, $0.element) }
            self.text = text
            written = ModelTestWritten(text)
        }

        private mutating func set(_ place: Int, _ field: ModelTestField, _ value: String?, _ rule: ModelTestRule) {
            let before = kept[place].item[field]
            guard before != value else { return }
            actions.append(ModelTestRuleAction(rule: rule, item: kept[place].index, field: field, before: before, after: value))
            kept[place].item = kept[place].item.setting(field, value)
        }

        private mutating func drop(_ rule: ModelTestRule, where unwanted: (ModelTestItem) -> Bool) {
            for each in kept where unwanted(each.item) {
                actions.append(ModelTestRuleAction(rule: rule, item: each.index, field: nil, before: each.item.summary, after: nil))
            }
            kept.removeAll { unwanted($0.item) }
        }

        /// A flight is told apart by its number, code and airports; anything else by its code and its names. One right value is enough to keep it.
        mutating func dropWhatIsNotInTheEmailAtAll() {
            let text = text, words = Set(ModelTestCompare.words(text))
            drop(.nothingWritten) { item in
                let fields: [ModelTestField] = item.isFlight ? [.flightNumber, .confirmation, .from, .to] : [.confirmation, .company, .from, .to]
                let given = fields.compactMap { field in item[field].map { (ModelTestColumn.of(field, flight: item.isFlight), $0) } }
                return !given.isEmpty && !given.contains { column, value in
                    column.isCode ? ModelTestCompare.appears(value, column, in: text) : ModelTestCompare.isMostly(ModelTestCompare.words(value), in: words)
                }
            }
        }

        mutating func blankWhatIsNotWritten() {
            for place in kept.indices {
                for field in [ModelTestField.confirmation, .flightNumber, .from, .to] {
                    let column = ModelTestColumn.of(field, flight: kept[place].item.isFlight)
                    guard column.isCode, let value = kept[place].item[field], !ModelTestCompare.appears(value, column, in: text) else { continue }
                    set(place, field, nil, .notWritten)
                }
            }
        }

        mutating func takeTheYearFromTheBookingDate() {
            for place in kept.indices {
                guard let start = kept[place].item.day(.startDate), let answered = ModelTestWritten.parts(start) else { continue }
                let printed = written.years(month: answered.month, day: answered.day)
                guard written.prints(month: answered.month, day: answered.day), !printed.contains(answered.year), printed.count < 2,
                      let year = printed.first ?? written.yearAfterBooking(month: answered.month, day: answered.day), year != answered.year else { continue }
                set(place, .startDate, String(format: "%04d-%02d-%02d", year, answered.month, answered.day), .year)
                guard let end = kept[place].item.day(.endDate), let last = ModelTestWritten.parts(end), !written.years(month: last.month, day: last.day).contains(last.year)
                else { continue }
                set(place, .endDate, String(format: "%04d-%02d-%02d", last.year + year - answered.year, last.month, last.day), .year)
            }
        }

        mutating func dropWhatHasNoWrittenStart() {
            let written = written
            drop(.undated) { $0[.startDate] == nil }
            drop(.startNotWritten) { item in
                if let date = item.day(.startDate), !written.prints(date) { return true }
                if let time = item.time(.startTime), !written.prints(time: time) { return true }
                return false
            }
        }

        mutating func dropMadeUpReturns() {
            let flights = kept.map(\.item).filter(\.isFlight)
            drop(.madeUpReturn) { back in
                back.isFlight && flights.contains { out in
                    guard let from = out.airport(.from), let to = out.airport(.to), back.airport(.from) == to, back.airport(.to) == from,
                          let lands = out.time(.endTime), back.time(.startTime) == lands, let left = out.day(.startDate), let leaves = back.day(.startDate) else { return false }
                    return [out.day(.endDate), left, ModelTestWritten.adding(1, to: left), ModelTestWritten.adding(2, to: left)].contains(leaves)
                }
            }
        }

        /// A hotel or a car that has only the flight's code, or the flight's own dates and times, is the flight again.
        mutating func dropSecondBookingsUnderOneCode() {
            let all = kept
            var unwanted: Set<Int> = []
            for (place, each) in all.enumerated() {
                guard let code = each.item[.confirmation].map(ModelTestCompare.code) else { continue }
                let its = each.item.moments
                let isShadow = all.enumerated().contains { other, first in
                    guard first.item[.kind] != each.item[.kind], first.item[.confirmation].map(ModelTestCompare.code) == code, !unwanted.contains(first.index) else { return false }
                    return its.isSubset(of: first.item.moments) && (its != first.item.moments || other < place)
                }
                if isShadow { unwanted.insert(each.index) }
            }
            for each in kept where unwanted.contains(each.index) {
                actions.append(ModelTestRuleAction(rule: .sharedCode, item: each.index, field: nil, before: each.item.summary, after: nil))
            }
            kept.removeAll { unwanted.contains($0.index) }
        }

        mutating func fillFlightNumbers() {
            for place in kept.indices where kept[place].item.isFlight && kept[place].item[.flightNumber] == nil {
                let answered = Set(kept.compactMap { $0.item[.flightNumber].map(ModelTestCompare.flightNumber) })
                let taken = Set(written.flightNumbers.map(\.value).filter { answered.contains(ModelTestCompare.flightNumber($0)) })
                guard let number = written.onlyFlightNumber(departure: kept[place].item.time(.startTime), taken: taken) else { continue }
                set(place, .flightNumber, number, .flightNumber)
            }
        }

        /// Only a flight or a train ends hours after it starts, so only theirs can be worked out. No time zone is ever converted: a flight that lands
        /// at an earlier clock time than it left, with no "next day" beside it, may have crossed the date line, and is left as it is.
        mutating func fillAndCorrectEndDates() {
            for place in kept.indices {
                let item = kept[place].item
                guard item.isFlight || item[.kind]?.lowercased() == "train", let start = item.day(.startDate), let lands = item.time(.endTime) else { continue }
                let said = written.daysLater(arrival: lands)
                let sameDay = item.time(.startTime).map { $0 < lands } == true ? 0 : nil
                guard let later = said ?? sameDay, let end = ModelTestWritten.adding(later, to: start) else { continue }
                guard let answered = item.day(.endDate) else {
                    set(place, .endDate, end, .endFilled)
                    continue
                }
                if answered != end, said != nil || !written.prints(answered) { set(place, .endDate, end, .endCorrected) }
            }
        }
    }
}

extension ModelTestItem {
    func setting(_ field: ModelTestField, _ value: String?) -> ModelTestItem {
        var changed = values
        changed[field] = value.map { [$0] }
        return ModelTestItem(changed)
    }

    /// The date as "2027-05-14", however it was answered.
    func day(_ field: ModelTestField) -> String? { self[field].map(ModelTestCompare.date) }

    /// The time as "09:05", however it was answered.
    func time(_ field: ModelTestField) -> String? { self[field].map(ModelTestCompare.time) }

    func airport(_ field: ModelTestField) -> String? { self[field].map(ModelTestCompare.airport) }

    /// Its start and end, each a date or a time of day.
    var moments: Set<String> {
        Set([day(.startDate), time(.startTime), day(.endDate), time(.endTime)].compactMap { $0 })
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
