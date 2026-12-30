#if MODEL_TEST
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
#endif
