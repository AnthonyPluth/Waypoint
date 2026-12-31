#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// Runs work that may never come back: whichever comes first of its answer, the time limit and the caller's cancellation ends the wait. The work
/// is cancelled but not waited for, so a model that ignores cancellation can't hold the run up.
enum ModelTestDeadline {
    static func run<Value: Sendable>(_ limit: Duration, _ work: @escaping @Sendable () async throws -> Value) async throws -> Value {
        let race = Race<Value>()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { race.start($0, limit: limit, work: work) }
        } onCancel: {
            race.finish(.failure(CancellationError()))
        }
    }

    private final class Race<Value: Sendable>: @unchecked Sendable {
        private let lock = NSLock()
        private var waiting: CheckedContinuation<Value, any Error>?
        private var result: Result<Value, any Error>?
        private var tasks: [Task<Void, Never>] = []

        func start(_ continuation: CheckedContinuation<Value, any Error>, limit: Duration, work: @escaping @Sendable () async throws -> Value) {
            lock.lock()
            if let result {
                lock.unlock()
                continuation.resume(with: result)
                return
            }
            waiting = continuation
            tasks = [
                Task {
                    do { self.finish(.success(try await work())) } catch { self.finish(.failure(error)) }
                },
                Task {
                    guard (try? await Task.sleep(for: limit)) != nil else { return }
                    self.finish(.failure(ModelTestFailure.tookTooLong(seconds: Int(limit.components.seconds))))
                },
            ]
            lock.unlock()
        }

        func finish(_ outcome: Result<Value, any Error>) {
            lock.lock()
            guard result == nil else { return lock.unlock() }
            result = outcome
            let continuation = waiting
            let running = tasks
            waiting = nil
            tasks = []
            lock.unlock()
            running.forEach { $0.cancel() }
            continuation?.resume(with: outcome)
        }
    }
}
#endif
