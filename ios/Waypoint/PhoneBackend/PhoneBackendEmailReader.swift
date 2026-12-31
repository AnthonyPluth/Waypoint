#if PHONE_BACKEND
import Foundation

/// Reads a shared email with Apple's model on this phone, when no server and no ordinary reader can: method D of the model test, whose own code this
/// calls (`ModelTestLongText`, `ModelTestTwoSteps`, `ModelTestRules`). The text goes to the model and nowhere else. An answer holds the bookings'
/// fields or one of four fixed words, never an error's own text, which could quote the email.
struct PhoneBackendEmailReader: Sendable {
    /// Why an email was not read. `waypoint/domain/mail/applemodel.py` has a sentence for each.
    enum Reason: String, Encodable, Sendable {
        case unavailable, limited, slow, unreadable

        init(_ failure: ModelTestFailure?) {
            switch failure {
            case .modelMissing: self = .unavailable
            case .rateLimited: self = .limited
            case .modelTimedOut, .tookTooLong: self = .slow
            default: self = .unreadable
            }
        }
    }

    /// What the model took the email for, or a part of it, when that holds no booking and it listed one all the same. The backend has a sentence for each.
    enum TakenFor: String, CaseIterable, Encodable, Sendable {
        case cancellation, advertisement, statement

        init?(_ mail: ModelTestMail?) {
            switch mail {
            case .cancelledBooking: self = .cancellation
            case .advertisement: self = .advertisement
            case .accountStatement: self = .statement
            default: return nil
            }
        }
    }

    /// What the backend is told, as JSON. `bookings` have the keys that Ollama's answers have.
    struct Answer: Encodable, Equatable, Sendable {
        var reason: Reason?
        var bookings: [[String: String]]?
        /// The bookings that the model listed and that are not in `bookings`, because a request or a check failed.
        var leftOut: Int?
        var inParts: Bool?
        /// Nil when every booking was listed in an email that can hold one.
        var takenFor: [TakenFor]?

        private enum CodingKeys: String, CodingKey {
            case reason, bookings, leftOut = "left_out", inParts = "in_parts", takenFor = "taken_for"
        }

        var json: String { (try? JSONEncoder().encode(self)).map { String(decoding: $0, as: UTF8.self) } ?? #"{"reason":"unreadable"}"# }
    }

    /// Nil before iOS 27, which has no such model.
    let model: (any ModelTestReader)?
    var asker = ModelTestAsker()
    /// Told what became of each email that was read, for the test screen. Python isn't.
    var tells: @Sendable (PhoneBackendReading) -> Void = { _ in }

    static var onThisPhone: PhoneBackendEmailReader {
        guard #available(iOS 27.0, *) else { return PhoneBackendEmailReader(model: nil, tells: PhoneBackendReadings.shared.add) }
        return PhoneBackendEmailReader(model: AppleModelReader(), tells: PhoneBackendReadings.shared.add)
    }

    func answer(_ text: String) async -> Answer {
        let clock = ContinuousClock(), began = clock.now
        var reading = PhoneBackendReading()
        let answer = await read(text, &reading)
        reading.reason = answer.reason
        reading.took = clock.now - began
        tells(reading)
        return answer
    }

    private func read(_ text: String, _ reading: inout PhoneBackendReading) async -> Answer {
        guard let model, await model.status() == .available else { return Answer(reason: .unavailable) }
        let contextSize = await model.facts().contextSize
        let frame = await ModelTestLongText.largestFrame(with: model, asker: asker)
        let reads = await ModelTestLongText.read(text, contextSize: contextSize, frame: frame, with: model, asker: asker, setsAside: false).reads
        guard let read = reads.last(where: { $0.answer.items != nil }) ?? reads.last, let items = read.answer.items else {
            return Answer(reason: Reason(reads.last?.answer.failure))
        }
        reading.parts = read.parts
        let ruled = ModelTestRules.apply(items, text: text), left = Self.left(read.answer, ruled), taken = Set(read.answer.listed.compactMap { TakenFor($0.takenFor) })
        reading.leftOut = left.out
        reading.dropped = left.dropped
        return Answer(bookings: ruled.items.map(Self.booking), leftOut: left.out.count, inParts: read.parts != nil,
                      takenFor: taken.isEmpty ? nil : TakenFor.allCases.filter(taken.contains))
    }

    private static func booking(_ item: ModelTestItem) -> [String: String] {
        func moment(_ day: ModelTestField, _ time: ModelTestField) -> String? {
            item.day(day).map { day in item.time(time).map { "\(day)T\($0)" } ?? day }
        }
        func place(_ field: ModelTestField) -> String? { item.isFlight ? item.airport(field) : item[field] }
        let fields = [
            "kind": item[.kind], "provider": item[.company], "confirmation": item[.confirmation], "origin": place(.from), "destination": place(.to),
            "start_local": moment(.startDate, .startTime), "end_local": moment(.endDate, .endTime),
            "flight_number": item[.flightNumber].map(flightNumber), "address": item[.address],
        ]
        return fields.compactMapValues { $0 }
    }

    /// As the backend keeps it: "DL 9417".
    private static func flightNumber(_ value: String) -> String {
        let plain = ModelTestCompare.code(value), digits = plain.dropFirst(2)
        return !digits.isEmpty && digits.allSatisfy(\.isNumber) ? "\(plain.prefix(2)) \(digits)" : value
    }

    /// Why each booking that the model listed is not in the answer. A booking that two parts listed counts once, and not at all when one of them read
    /// it. What the rules take for a second copy of another booking, or for an offer, is no booking that was lost, so it is told apart.
    private static func left(_ answer: ModelTestAnswer, _ ruled: ModelTestRuled) -> (out: [String], dropped: [String]) {
        var read: Set<[String]> = [], lost: [(name: [String], why: String)] = []
        var failedDetails = 0
        for each in answer.listed {
            let name = [each.booking.kind.rawValue] + ModelTestCompare.words(each.booking.line)
            func lose(_ why: String) {
                if !lost.contains(where: { $0.name == name }) { lost.append((name, "\(each.booking.kind.words), “\(each.booking.line.prefix(120))”: \(why)")) }
            }
            switch each.fate {
            case .read(let items):
                if items.isEmpty { lose("the model gave no details") } else { read.insert(name) }
            case .failed(let failure):
                failedDetails += 1
                lose(words(failure))
            case .notWritten: lose("this line isn’t in the email")
            case .tooMany: lose("too many bookings were listed for one reading")
            case .repeated, .setAside: break
            }
        }
        let partsNotListed = answer.asked.filter { $0.failure != nil }.count - failedDetails
        let whole = ruled.actions.filter { $0.field == nil }, isOther = Set([ModelTestRule.sameFlight, .sharedCode, .offer])
        func said(_ action: ModelTestRuleAction) -> String { "\(action.before ?? "a booking"): \(action.rule.rawValue)" }
        return (lost.filter { !read.contains($0.name) }.map(\.why) + Array(repeating: "a part of the email that the model couldn’t read", count: partsNotListed)
                    + whole.filter { !isOther.contains($0.rule) }.map(said),
                whole.filter { isOther.contains($0.rule) }.map(said))
    }

    /// An error that has no words of its own may quote the email, so it isn't repeated.
    private static func words(_ failure: ModelTestFailure) -> String {
        if case .other = failure { return "the model gave an error" }
        return failure.text
    }
}
#endif
