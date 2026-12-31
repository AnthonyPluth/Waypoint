#if MODEL_TEST || PHONE_BACKEND
import Foundation
@testable import Waypoint

/// A made-up model: answers from closures, and remembers what it was asked.
final class FakeModel: ModelTestReader, @unchecked Sendable {
    private let lock = NSLock()
    private var requests: [ModelTestRequest] = []
    var state = ModelTestStatus.available
    var contextSize = 4_096
    var charactersPerToken: Int? = 4
    var answer: @Sendable (ModelTestRequest) async throws -> [ModelTestItem] = { _ in [] }
    var found: @Sendable (ModelTestRequest) async throws -> ModelTestFound = { _ in ModelTestFound(mail: .newBooking, bookings: []) }
    /// Method E's first step and its passes say the same as `found`, unless a test gives them answers of their own.
    var sorted: (@Sendable (ModelTestRequest) async throws -> ModelTestMail)?
    var listed: (@Sendable (ModelTestRequest, ModelTestPass) async throws -> [ModelTestFound.Booking])?

    var asked: [ModelTestRequest] { lock.withLock { requests } }

    func status() async -> ModelTestStatus { state }
    func facts() async -> ModelTestFacts { ModelTestFacts(variant: "Made-up model", contextSize: contextSize) }
    func tokens(_ request: ModelTestRequest) async -> ModelTestTokens? {
        charactersPerToken.map { ModelTestTokens(fixed: 700, text: request.text.count / $0) }
    }

    func read(_ request: ModelTestRequest) async throws -> [ModelTestItem] {
        lock.withLock { requests.append(request) }
        return try await answer(request)
    }

    func find(_ request: ModelTestRequest) async throws -> ModelTestFound {
        lock.withLock { requests.append(request) }
        return try await found(request)
    }

    func sort(_ request: ModelTestRequest) async throws -> ModelTestMail {
        lock.withLock { requests.append(request) }
        if let sorted { return try await sorted(request) }
        return try await found(request).mail
    }

    func list(_ request: ModelTestRequest) async throws -> [ModelTestFound.Booking] {
        lock.withLock { requests.append(request) }
        guard case .list(let pass) = request.kind else { return [] }
        if let listed { return try await listed(request, pass) }
        return try await found(request).bookings.filter { pass.kinds.contains($0.kind) }
    }
}

/// Counts from closures that run at the same time as the test.
final class FakeCount: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0

    /// Adds one and gives the new count.
    func next() -> Int {
        lock.withLock {
            count += 1
            return count
        }
    }
}

/// The progress that was shown, in its order.
final class FakeSteps: @unchecked Sendable {
    private let lock = NSLock()
    private var shown: [(done: Int, total: Int)] = []

    var done: [Int] { lock.withLock { shown.map(\.done) } }
    var totals: [Int] { lock.withLock { shown.map(\.total) } }

    func add(_ done: Int, of total: Int) { lock.withLock { shown.append((done, total)) } }
}

/// A clock that only the test moves.
final class FakeClock: @unchecked Sendable {
    private let lock = NSLock()
    private var time = Date(timeIntervalSince1970: 1_798_650_000)

    var now: Date { lock.withLock { time } }

    func pass(_ seconds: TimeInterval) { lock.withLock { time += seconds } }
}
#endif
