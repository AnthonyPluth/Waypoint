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

struct ModelTestResult: Sendable, Identifiable {
    let test: ModelTestCase
    /// Nil when the text was read whole.
    let parts: Int?
    /// The text's own tokens, counted for the long emails only.
    let tokens: Int?
    let seconds: Double
    /// Nil when nothing was answered.
    let answered: [ModelTestItem]?
    let failure: ModelTestFailure?
    let failedParts: Int
    let score: ModelTestScore?

    var id: String { parts == nil ? test.id : "\(test.id)-parts" }
    var title: String { parts == nil ? test.title : "\(test.title), in parts" }
    var allRight: Bool { failure == nil && score?.allRight == true }

    /// "right", or what went wrong in a few words.
    var verdict: String {
        guard let score else { return failure?.text ?? "no answer" }
        if allRight { return "all right" }
        let fields = score.mistakes.count
        let counts = [(fields, fields == 1 ? "mistake" : "mistakes"), (score.missing.count, "missing"), (score.extra.count, "extra")]
        let said = counts.filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        let failed = failure.map { ["\(failedParts) of \(parts ?? 1) parts failed: \($0.text)"] } ?? []
        return (said + failed).joined(separator: ", ")
    }
}

struct ModelTestDevice: Equatable, Sendable {
    var model: String
    var system: String
    var app: String
    var lowPower: Bool
    var heat: String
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
}

struct ModelTestProgress: Equatable, Sendable {
    /// The case being read, from 1.
    let position: Int
    let total: Int
    let title: String
    var part: Int?
    var parts: Int?

    var text: String { "\(position) of \(total)" }
    var detail: String {
        guard let part, let parts else { return title }
        return "\(title), part \(part) of \(parts)"
    }
}

/// Reads each case with the model, one at a time, and scores it. A case that fails is recorded and the run goes on; cancelling the task stops it
/// and keeps the cases already read.
struct ModelTestRunner: Sendable {
    let reader: any ModelTestReader
    var limit: Duration = .seconds(180)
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
        var results: [ModelTestResult] = []
        var finished = 0
        for (index, each) in planned.enumerated() where !Task.isCancelled {
            let step = ModelTestProgress(position: index + 1, total: planned.count, title: each.title)
            await progress(step)
            let tokens = each.set == .longEmails ? await count(each.request) : nil
            guard let whole = await readWhole(each, tokens: tokens) else { break }
            results.append(whole)
            if each.set == .longEmails, needsParts(whole, tokens: tokens, facts: facts) {
                guard let inParts = await readInParts(each, tokens: tokens, facts: facts, step: step, progress: progress) else { break }
                results.append(inParts)
            }
            finished += 1
        }
        return ModelTestOutcome(started: started, sets: sets, status: status, facts: facts, before: before, after: await device(), finished: finished,
                                planned: planned.count, results: results)
    }

    private func count(_ request: ModelTestRequest) async -> ModelTestTokens? {
        let reader = reader
        return try? await ModelTestDeadline.run(limit) { await reader.tokens(request) }
    }

    private func needsParts(_ whole: ModelTestResult, tokens: ModelTestTokens?, facts: ModelTestFacts) -> Bool {
        if whole.failure?.callsForParts == true { return true }
        guard let tokens, facts.contextSize > 0 else { return false }
        return tokens.fixed + tokens.text > facts.contextSize
    }

    /// Nil when the run was stopped.
    private func readWhole(_ test: ModelTestCase, tokens: ModelTestTokens?) async -> ModelTestResult? {
        guard let (answer, seconds) = await ask(test.request) else { return nil }
        var answered: [ModelTestItem]?
        var failure: ModelTestFailure?
        switch answer {
        case .success(let items): answered = items
        case .failure(let why): failure = why
        }
        return result(test, parts: nil, tokens: tokens, seconds: seconds, answered: answered, failure: failure, failedParts: 0)
    }

    /// Nil when the run was stopped.
    private func readInParts(_ test: ModelTestCase, tokens: ModelTestTokens?, facts: ModelTestFacts, step: ModelTestProgress,
                             progress: @Sendable (ModelTestProgress) async -> Void) async -> ModelTestResult? {
        let text = test.request.text
        let parts = ModelTestParts.split(text, size: ModelTestParts.size(characters: text.count, tokens: tokens, contextSize: facts.contextSize))
        var answers: [[ModelTestItem]] = []
        var failures: [ModelTestFailure] = []
        var total = 0.0
        for (index, part) in parts.enumerated() {
            var now = step
            now.part = index + 1
            now.parts = parts.count
            await progress(now)
            guard let (answer, seconds) = await ask(ModelTestRequest(kind: test.request.kind, text: part)) else { return nil }
            total += seconds
            switch answer {
            case .success(let items): answers.append(items)
            case .failure(let why): failures.append(why)
            }
        }
        return result(test, parts: parts.count, tokens: tokens, seconds: total, answered: answers.isEmpty ? nil : ModelTestParts.merge(answers),
                      failure: failures.first, failedParts: failures.count)
    }

    private func result(_ test: ModelTestCase, parts: Int?, tokens: ModelTestTokens?, seconds: Double, answered: [ModelTestItem]?,
                        failure: ModelTestFailure?, failedParts: Int) -> ModelTestResult {
        let score = answered.map { ModelTestScorer.score(expected: test.expected, answered: $0, text: test.request.text) }
        return ModelTestResult(test: test, parts: parts, tokens: tokens?.text, seconds: seconds, answered: answered, failure: failure,
                               failedParts: failedParts, score: score)
    }

    /// One request with its time, or nil when the run was stopped.
    private func ask(_ request: ModelTestRequest) async -> (Result<[ModelTestItem], ModelTestFailure>, Double)? {
        let reader = reader
        let clock = ContinuousClock()
        let start = clock.now
        let answer: Result<[ModelTestItem], ModelTestFailure>
        do {
            answer = .success(try await ModelTestDeadline.run(limit) { try await reader.read(request) })
        } catch let why as ModelTestFailure {
            answer = .failure(why)
        } catch {
            answer = .failure(.other("\(type(of: error)): \(error.localizedDescription)"))
        }
        if Task.isCancelled { return nil }
        let took = start.duration(to: clock.now).components
        return (answer, Double(took.seconds) + Double(took.attoseconds) / 1e18)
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
