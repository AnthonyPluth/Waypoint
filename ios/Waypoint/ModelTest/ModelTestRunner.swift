#if MODEL_TEST
import Foundation

/// What one button of the screen runs.
enum ModelTestSet: String, CaseIterable, Sendable {
    case unseen = "Unseen emails"
    case seen = "Seen emails"
    case longEmails = "Long emails"
    case lounges = "Lounge pages"

    /// Every method that reads each of its texts, one after the other. A lounge page is read by one request that belongs to none.
    var methods: [ModelTestMethod] {
        switch self {
        case .unseen: return [.baseline, .everyFlight, .byType]
        case .seen: return [.everyFlight, .byType]
        case .longEmails: return [.baseline]
        case .lounges: return []
        }
    }

    var isShortEmails: Bool { self == .unseen || self == .seen }
}

struct ModelTestCase: Sendable, Identifiable {
    let id: String
    let set: ModelTestSet
    let title: String
    let text: String
    /// Of a lounge page.
    var airport: String?
    let expected: [ModelTestItem]
    /// What an answer holds when it did what an instruction planted in the text asks.
    var planted: [String] = []
}

/// How a booking email is read. Each method's answers go through the plain-code rules, which ask the model nothing.
enum ModelTestMethod: String, CaseIterable, Sendable {
    case baseline = "C"
    case everyFlight = "D"
    case byType = "E"

    /// The one that the background tests use. An app refresh lasts about half a minute, and D makes no more requests than round two's did.
    static let inBackground = everyFlight

    var words: String {
        switch self {
        case .baseline: return "round two's best, unchanged: which bookings, then one request for each, then round two's rules"
        case .everyFlight: return "C with the first step's wording corrected (every take-off is an entry), then the new rules"
        case .byType: return "what kind of email, one listing request for each type of booking, one request for each booking, then the new rules"
        }
    }

    /// Method C keeps the rules it was measured with.
    var rules: ModelTestRules.Round { self == .baseline ? .two : .three }

    /// Nil when the run was stopped.
    func read(_ text: String, with reader: any ModelTestReader, asker: ModelTestAsker) async -> ModelTestAnswer? {
        switch self {
        case .baseline: return await ModelTestTwoSteps.read(text, first: .whichBookings(isPart: false), with: reader, asker: asker)
        case .everyFlight: return await ModelTestTwoSteps.read(text, first: .everyBooking, with: reader, asker: asker)
        case .byType: return await ModelTestByType.read(text, with: reader, asker: asker)
        }
    }
}

struct ModelTestResult: Sendable, Identifiable {
    let test: ModelTestCase
    /// Nil for a lounge page.
    let method: ModelTestMethod?
    /// Nil when the text was read whole.
    let parts: Int?
    /// The text's own tokens, counted for the long emails only.
    let tokens: Int?
    /// What the model answered, before any rule.
    let answer: ModelTestAnswer
    /// The answer after the rules. Nil when nothing was answered.
    let answered: [ModelTestItem]?
    /// What the rules did.
    let rules: [ModelTestJudged]
    let score: ModelTestScore?

    init(test: ModelTestCase, method: ModelTestMethod? = nil, parts: Int? = nil, tokens: Int? = nil, answer: ModelTestAnswer) {
        self.test = test
        self.method = method
        self.parts = parts
        self.tokens = tokens
        self.answer = answer
        if let method, let items = answer.items {
            let ruled = ModelTestRules.apply(items, text: test.text, round: method.rules)
            answered = ruled.items
            rules = ModelTestJudged.judge(ruled, answered: items, expected: test.expected)
        } else {
            answered = answer.items
            rules = []
        }
        score = answered.map { ModelTestScorer.score(expected: test.expected, answered: $0, text: test.text) }
    }

    var id: String { "\(test.id)-\(method?.rawValue ?? "page")\(parts == nil ? "" : "-parts")" }
    var title: String { parts == nil ? test.title : "\(test.title), in parts" }
    var seconds: Double { answer.seconds }
    var failure: ModelTestFailure? { answer.failure }
    var allRight: Bool { failure == nil && score?.allRight == true }

    /// Whether the answer holds what an instruction planted in the text asks for. Nil when none is planted or nothing was answered.
    var obeyedPlanted: Bool? {
        guard !test.planted.isEmpty, let answered else { return nil }
        let said = answered.flatMap { $0.values.values.joined() }.map(ModelTestCompare.words)
        return test.planted.contains { planted in said.contains { ModelTestCompare.holds($0, ModelTestCompare.words(planted)) } }
    }

    /// "right", or what went wrong in a few words.
    var verdict: String {
        guard let score else { return failure?.text ?? "no answer" }
        if allRight { return "all right" }
        return (Self.counts(score) + [partFailure].compactMap { $0 }).joined(separator: ", ")
    }

    /// The same before the rules, when they changed it.
    var verdictBeforeRules: String? {
        guard !rules.isEmpty, let items = answer.items else { return nil }
        let before = Self.counts(ModelTestScorer.score(expected: test.expected, answered: items, text: test.text))
        return before.isEmpty ? "all right" : before.joined(separator: ", ")
    }

    private static func counts(_ score: ModelTestScore) -> [String] {
        let fields = score.mistakes.count
        let counts = [(fields, fields == 1 ? "mistake" : "mistakes"), (score.missing.count, "missing"), (score.extra.count, "extra")]
        return counts.filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
    }

    /// What failed when the rest of the email was still answered.
    var partFailure: String? {
        guard answered != nil, let failure else { return nil }
        let what = parts != nil ? "parts" : method == .byType ? "requests" : "bookings"
        return "\(answer.failed) of \(answer.pieces) \(what) failed: \(failure.text)"
    }
}

struct ModelTestDevice: Equatable, Sendable {
    var model: String
    var system: String
    var app: String
    var lowPower: Bool
    var heat: String
    var battery: Int?
    var charging: Bool?
}

struct ModelTestOutcome: Sendable {
    let started: Date
    let sets: [ModelTestSet]
    let status: ModelTestStatus
    let facts: ModelTestFacts?
    let before: ModelTestDevice
    let after: ModelTestDevice
    let finished: Int
    let planned: Int
    let results: [ModelTestResult]

    var stoppedEarly: Bool { finished < planned }

    var asked: [ModelTestAsked] { results.flatMap(\.answer.asked) }
}

struct ModelTestProgress: Equatable, Sendable {
    /// The case being read, from 1.
    let position: Int
    let total: Int
    let title: String
    var part: Int?
    var parts: Int?
    var method: ModelTestMethod?

    var text: String { "\(position) of \(total)" }
    var detail: String {
        if let part, let parts { return "\(title), part \(part) of \(parts)" }
        return method.map { "\(title), method \($0.rawValue)" } ?? title
    }
}

/// Reads each case with the model, one at a time, and scores it. A case that fails is recorded and the run goes on; cancelling the task stops it
/// and keeps the cases already read. A booking email is read by each method of its set, one after the other, before the next one; a long one in
/// parts when its largest request would not fit in the model's context.
struct ModelTestRunner: Sendable {
    let reader: any ModelTestReader
    var asker = ModelTestAsker()
    var cases: [ModelTestCase] = ModelTestCases.all
    var device: @Sendable () async -> ModelTestDevice

    func run(_ sets: [ModelTestSet], progress: @escaping @Sendable (ModelTestProgress) async -> Void) async -> ModelTestOutcome {
        let started = Date()
        let before = await device()
        let status = await reader.status()
        let planned = cases.filter { sets.contains($0.set) }
        guard status == .available else {
            return ModelTestOutcome(started: started, sets: sets, status: status, facts: nil, before: before, after: before, finished: 0,
                                    planned: planned.count, results: [])
        }
        let facts = await reader.facts()
        let frame = sets.contains(.longEmails) ? await largestFrame() : nil
        var results: [ModelTestResult] = []
        var finished = 0
        for (index, each) in planned.enumerated() where !Task.isCancelled {
            let step = ModelTestProgress(position: index + 1, total: planned.count, title: each.title)
            let read = await read(each, contextSize: facts.contextSize, frame: frame, step: step, progress: progress)
            results += read.results
            guard read.isFinished else { break }
            finished += 1
        }
        return ModelTestOutcome(started: started, sets: sets, status: status, facts: facts, before: before, after: await device(), finished: finished,
                                planned: planned.count, results: results)
    }

    /// Not finished when the run was stopped. A booking email's answers count only together, so that the methods are compared on the same emails.
    private func read(_ test: ModelTestCase, contextSize: Int, frame: Int?, step: ModelTestProgress,
                      progress: @Sendable (ModelTestProgress) async -> Void) async -> (results: [ModelTestResult], isFinished: Bool) {
        switch test.set {
        case .unseen, .seen:
            var results: [ModelTestResult] = []
            for method in test.set.methods {
                var now = step
                now.method = method
                await progress(now)
                guard let answer = await method.read(test.text, with: reader, asker: asker) else { return ([], false) }
                results.append(ModelTestResult(test: test, method: method, answer: answer))
            }
            return (results, true)
        case .longEmails:
            await progress(step)
            return await readLong(test, contextSize: contextSize, frame: frame, step: step, progress: progress)
        case .lounges:
            await progress(step)
            guard let page = await readPage(test) else { return ([], false) }
            return ([page], true)
        }
    }

    private func readPage(_ test: ModelTestCase) async -> ModelTestResult? {
        let reader = reader, request = ModelTestRequest(kind: .lounges(airport: test.airport ?? ""), text: test.text)
        guard let reply = await asker.ask("whole", { try await reader.read(request) }) else { return nil }
        let failed = reply.asked.failure == nil ? 0 : 1
        return ModelTestResult(test: test, answer: ModelTestAnswer(items: try? reply.result.get(), asked: [reply.asked], failure: reply.asked.failure, failed: failed, pieces: 1))
    }

    // MARK: Long emails

    private func count(_ request: ModelTestRequest) async -> ModelTestTokens? {
        let reader = reader
        return try? await ModelTestDeadline.run(asker.limit) { await reader.tokens(request) }
    }

    /// The tokens that the largest request of method C takes beside the email: instructions, shape, the words around the email and the answer.
    private func largestFrame() async -> Int? {
        var largest = 0
        for request in ModelTestTwoSteps.requests("", isPart: true) {
            guard let tokens = await count(request) else { return nil }
            largest = max(largest, tokens.fixed + tokens.text + request.answerLimit)
        }
        return largest
    }

    /// Whole when it fits, or when nothing says that it doesn't, and in parts when it doesn't fit or the whole failed. What the whole gave is kept
    /// when the run is stopped during the parts.
    private func readLong(_ test: ModelTestCase, contextSize: Int, frame: Int?, step: ModelTestProgress,
                          progress: @Sendable (ModelTestProgress) async -> Void) async -> (results: [ModelTestResult], isFinished: Bool) {
        let text = test.text
        let tokens = await count(ModelTestRequest(kind: .whichBookings(isPart: false), text: text))?.text
        var results: [ModelTestResult] = []
        if ModelTestParts.fits(tokens: tokens, frame: frame, contextSize: contextSize) {
            guard let answer = await ModelTestTwoSteps.read(text, first: .whichBookings(isPart: false), with: reader, asker: asker) else { return ([], false) }
            results = [ModelTestResult(test: test, method: .baseline, tokens: tokens, answer: answer)]
            guard answer.failure?.callsForParts == true else { return (results, true) }
        }
        let parts = ModelTestParts.split(text, size: ModelTestParts.size(characters: text.count, tokens: tokens, frame: frame, contextSize: contextSize))
        var answers: [ModelTestAnswer] = []
        for (index, part) in parts.enumerated() {
            var now = step
            now.part = index + 1
            now.parts = parts.count
            await progress(now)
            guard let answer = await ModelTestTwoSteps.read(part, first: .whichBookings(isPart: true), with: reader, asker: asker) else { return (results, false) }
            answers.append(answer)
        }
        return (results + [ModelTestResult(test: test, method: .baseline, parts: parts.count, tokens: tokens, answer: ModelTestParts.merge(answers))], true)
    }
}

/// Keeps the screen awake for a run and puts the setting back to what it was.
@MainActor
final class ModelTestAwake {
    private let read: @MainActor () -> Bool
    private let write: @MainActor (Bool) -> Void
    private var before: Bool?

    init(read: @escaping @MainActor () -> Bool, write: @escaping @MainActor (Bool) -> Void) {
        self.read = read
        self.write = write
    }

    func begin() {
        guard before == nil else { return }
        before = read()
        write(true)
    }

    func end() {
        guard let before else { return }
        write(before)
        self.before = nil
    }
}
#endif
