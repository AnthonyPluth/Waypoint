#if MODEL_TEST
import Foundation

enum ModelTestSet: String, CaseIterable, Sendable {
    case bookings = "Booking emails"
    case longEmails = "Long emails"
    case lounges = "Lounge pages"
}

struct ModelTestCase: Sendable, Identifiable {
    let id: String
    let set: ModelTestSet
    let title: String
    let request: ModelTestRequest
    let expected: [ModelTestItem]
    /// What an answer holds when it did what an instruction planted in the text asks.
    var planted: [String] = []
    /// False for the emails the instructions and the rules were not tuned on.
    var seen = true
}

/// How a booking email is read. The rules ask the model nothing, so each is applied to the answers of the method before it.
enum ModelTestMethod: String, CaseIterable, Sendable {
    case first = "A"
    case firstWithRules = "A+"
    case twoSteps = "B"
    case twoStepsWithRules = "C"

    var words: String {
        switch self {
        case .first: return "round one's instructions, one request"
        case .firstWithRules: return "A's answers after the plain-code rules"
        case .twoSteps: return "new instructions in two steps, one request for each booking"
        case .twoStepsWithRules: return "B's answers after the plain-code rules"
        }
    }

    var hasRules: Bool { self == .firstWithRules || self == .twoStepsWithRules }
}

struct ModelTestResult: Sendable, Identifiable {
    let test: ModelTestCase
    var method = ModelTestMethod.first
    /// Nil when the text was read whole.
    var parts: Int?
    /// The text's own tokens, counted for the long emails only.
    var tokens: Int?
    let answer: ModelTestAnswer
    /// What the rules did, for a method that has them.
    var rules: [ModelTestJudged] = []
    let score: ModelTestScore?

    init(test: ModelTestCase, method: ModelTestMethod = .first, parts: Int? = nil, tokens: Int? = nil, answer: ModelTestAnswer, rules: [ModelTestJudged] = []) {
        self.test = test
        self.method = method
        self.parts = parts
        self.tokens = tokens
        self.answer = answer
        self.rules = rules
        score = answer.items.map { ModelTestScorer.score(expected: test.expected, answered: $0, text: test.request.text) }
    }

    /// The same answer after the plain-code rules.
    func afterRules(_ method: ModelTestMethod) -> ModelTestResult {
        guard let items = answer.items else { return ModelTestResult(test: test, method: method, parts: parts, tokens: tokens, answer: answer) }
        let ruled = ModelTestRules.apply(items, text: test.request.text)
        let after = ModelTestAnswer(items: ruled.items, asked: answer.asked, failure: answer.failure, failed: answer.failed, pieces: answer.pieces)
        return ModelTestResult(test: test, method: method, parts: parts, tokens: tokens, answer: after, rules: ModelTestJudged.judge(ruled, answered: items, expected: test.expected))
    }

    var id: String { "\(test.id)-\(method.rawValue)\(parts == nil ? "" : "-parts")" }
    var title: String { parts == nil ? test.title : "\(test.title), in parts" }
    var seconds: Double { answer.seconds }
    var answered: [ModelTestItem]? { answer.items }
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
        let fields = score.mistakes.count
        let counts = [(fields, fields == 1 ? "mistake" : "mistakes"), (score.missing.count, "missing"), (score.extra.count, "extra")]
        let said = counts.filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        return (said + [partFailure].compactMap { $0 }).joined(separator: ", ")
    }

    /// What failed when the rest of the email was still answered.
    var partFailure: String? {
        guard answered != nil, let failure else { return nil }
        return "\(answer.failed) of \(answer.pieces) \(parts == nil ? "bookings" : "parts") failed: \(failure.text)"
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

    /// Every request, once: the answers after the rules made none of their own.
    var asked: [ModelTestAsked] { results.filter { !$0.method.hasRules }.flatMap(\.answer.asked) }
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
/// and keeps the cases already read. A booking email is read by both methods, one after the other, before the next one; a long one by method B
/// only, in parts when its largest request would not fit in the model's context.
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

    /// Not finished when the run was stopped. A booking email's answers count only together, so that both methods are compared on the same emails.
    private func read(_ test: ModelTestCase, contextSize: Int, frame: Int?, step: ModelTestProgress,
                      progress: @Sendable (ModelTestProgress) async -> Void) async -> (results: [ModelTestResult], isFinished: Bool) {
        switch test.set {
        case .bookings:
            var now = step
            now.method = .first
            await progress(now)
            guard let whole = await readAtOnce(test) else { return ([], false) }
            now.method = .twoSteps
            await progress(now)
            guard let answer = await ModelTestTwoSteps.read(test.request.text, with: reader, asker: asker) else { return ([], false) }
            return ([whole, whole.afterRules(.firstWithRules)] + withRules(ModelTestResult(test: test, method: .twoSteps, answer: answer)), true)
        case .longEmails:
            await progress(step)
            return await readLong(test, contextSize: contextSize, frame: frame, step: step, progress: progress)
        case .lounges:
            await progress(step)
            guard let page = await readAtOnce(test) else { return ([], false) }
            return ([page], true)
        }
    }

    private func withRules(_ inSteps: ModelTestResult) -> [ModelTestResult] { [inSteps, inSteps.afterRules(.twoStepsWithRules)] }

    private func readAtOnce(_ test: ModelTestCase) async -> ModelTestResult? {
        let reader = reader
        guard let reply = await asker.ask("whole", { try await reader.read(test.request) }) else { return nil }
        let failed = reply.asked.failure == nil ? 0 : 1
        let answer = ModelTestAnswer(items: try? reply.result.get(), asked: [reply.asked], failure: reply.asked.failure, failed: failed, pieces: 1)
        return ModelTestResult(test: test, answer: answer)
    }

    // MARK: Long emails

    private func count(_ request: ModelTestRequest) async -> ModelTestTokens? {
        let reader = reader
        return try? await ModelTestDeadline.run(asker.limit) { await reader.tokens(request) }
    }

    /// The tokens that the largest request of method B takes beside the email: instructions, shape, the words around the email and the answer.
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
        let text = test.request.text
        let tokens = await count(ModelTestRequest(kind: .whichBookings(isPart: false), text: text))?.text
        var results: [ModelTestResult] = []
        if ModelTestParts.fits(tokens: tokens, frame: frame, contextSize: contextSize) {
            guard let answer = await ModelTestTwoSteps.read(text, with: reader, asker: asker) else { return ([], false) }
            results = withRules(ModelTestResult(test: test, method: .twoSteps, tokens: tokens, answer: answer))
            guard answer.failure?.callsForParts == true else { return (results, true) }
        }
        let parts = ModelTestParts.split(text, size: ModelTestParts.size(characters: text.count, tokens: tokens, frame: frame, contextSize: contextSize))
        var answers: [ModelTestAnswer] = []
        for (index, part) in parts.enumerated() {
            var now = step
            now.part = index + 1
            now.parts = parts.count
            await progress(now)
            guard let answer = await ModelTestTwoSteps.read(part, isPart: true, with: reader, asker: asker) else { return (results, false) }
            answers.append(answer)
        }
        let inParts = ModelTestResult(test: test, method: .twoSteps, parts: parts.count, tokens: tokens, answer: ModelTestParts.merge(answers))
        return (results + withRules(inParts), true)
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
