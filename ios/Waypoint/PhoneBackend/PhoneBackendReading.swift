#if PHONE_BACKEND
import Foundation

/// What Apple's model did with one email, for the test screen. It can hold lines of the email, so it isn't sent to Python, written or logged.
struct PhoneBackendReading: Equatable, Sendable {
    /// Nil when the email was read.
    var reason: PhoneBackendEmailReader.Reason?
    /// Nil when it was read whole.
    var parts: Int?
    var took = Duration.zero
    /// Why each booking that counts as left out was.
    var leftOut: [String] = []
    /// Second copies and offers, which don't count as left out.
    var dropped: [String] = []
}

/// Carries a reading from the backend's thread to the test screen. It holds one only while the screen waits for it.
final class PhoneBackendReadings: @unchecked Sendable {
    static let shared = PhoneBackendReadings()

    private let lock = NSLock()
    private var isAwaited = false
    private var last: PhoneBackendReading?

    func begin() {
        lock.withLock {
            isAwaited = true
            last = nil
        }
    }

    @Sendable
    func add(_ reading: PhoneBackendReading) {
        lock.withLock { if isAwaited { last = reading } }
    }

    /// Nil when Apple's model wasn't asked.
    func take() -> PhoneBackendReading? {
        lock.withLock {
            defer {
                isAwaited = false
                last = nil
            }
            return last
        }
    }
}
#endif
