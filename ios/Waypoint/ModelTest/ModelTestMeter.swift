#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// Where a request that is streamed says how much of its answer is written. The asker sets it for each try, so what an abandoned try still says
/// goes nowhere. Nil, as with the app open, means that the request isn't streamed.
enum ModelTestGrowth {
    @TaskLocal static var heard: (@Sendable (_ tokens: Int, _ limit: Int) -> Void)?
}

/// What a background test is doing: the email that it hasn't finished, and the request it waits for.
struct ModelTestNow: Codable, Equatable, Sendable {
    var email: String
    var request = "nothing yet"
    /// When the last try of the request began, or the pause before the next one.
    var began: Date
    /// When the progress last moved, which may have been during an earlier request or email.
    var moved: Date
    /// When this was noted. After an end that nobody could note, it is the last time the app was known to run.
    var seen: Date
    /// iOS limited the requests, and the next try waits.
    var isPausing = false
    /// How often a request for this email was asked again because iOS limited the requests.
    var retries = 0
    /// The tokens of the answer so far. Nil when the request isn't streamed.
    var tokens: Int?
    var moment = ModelTestMoment()
}

/// Counts what a background test has done, for iOS's progress bar and for the diary. Only the model's own work moves it: a request that ended, or
/// more of an answer. Nothing moves it because time went by, so when the model stalls, the bar stalls. It never goes back or past the total.
final class ModelTestMeter: @unchecked Sendable {
    static let unitsPerEmail = 1_000
    /// What a request gets of the units that are left while nobody knows how many follow it: the first step of an email.
    private static let firstShare = 0.4

    private let lock = NSLock()
    private let clock: @Sendable () -> Date
    private var show: @Sendable (_ done: Int, _ of: Int) -> Void = { _, _ in }
    private var total = 0
    private var done = 0
    /// The units at which the email being read ends, and the request being waited for.
    private var emailEnd = 0
    private var requestEnd = 0
    /// The requests still to come for this email, when they are known.
    private var toCome: Int?
    /// The number of the try that may still move the bar.
    private var current = 0
    private var doing: ModelTestNow?
    private var moved: Date

    init(clock: @escaping @Sendable () -> Date = { Date() }) {
        self.clock = clock
        moved = clock()
    }

    /// Nil between two emails, before the first and after the last.
    var now: ModelTestNow? {
        lock.withLock {
            var now = doing
            now?.seen = clock()
            return now
        }
    }

    /// `show` runs inside the lock, so that it sees the units in order. It must not ask the meter anything.
    func begin(emails: Int, show: @escaping @Sendable (_ done: Int, _ of: Int) -> Void) {
        lock.withLock {
            self.show = show
            total = emails * Self.unitsPerEmail
            done = 0
            moved = clock()
            show(0, total)
        }
    }

    func starts(_ email: String) {
        lock.withLock {
            let time = clock()
            emailEnd = min(done + Self.unitsPerEmail, total)
            requestEnd = done
            toCome = nil
            doing = ModelTestNow(email: email, began: time, moved: moved, seen: time)
        }
    }

    /// The email is read: call it before its result is noted, so that it isn't noted as unfinished any more.
    func finishes() {
        lock.withLock {
            current += 1
            doing = nil
            move(to: emailEnd)
        }
    }

    /// So many more requests will be made for this email.
    func expects(_ requests: Int) { lock.withLock { toCome = requests } }

    /// A new request, which gets its share of what is left of the email.
    func asks(_ request: String) {
        lock.withLock {
            let left = emailEnd - done
            requestEnd = done + (toCome.map { left / max(1, $0) } ?? Int(Double(left) * Self.firstShare))
            toCome = toCome.map { max(0, $0 - 1) }
            doing?.request = request
        }
    }

    /// One try of that request, and where it says how much of its answer is written.
    func tries(streamed: Bool) -> @Sendable (_ tokens: Int, _ limit: Int) -> Void {
        lock.withLock {
            current += 1
            doing?.began = clock()
            doing?.isPausing = false
            doing?.tokens = streamed ? 0 : nil
            let mine = current, start = done
            return { [weak self] tokens, limit in self?.wrote(tokens, of: limit, from: start, try: mine) }
        }
    }

    func pauses() {
        lock.withLock {
            current += 1
            doing?.began = clock()
            doing?.isPausing = true
            doing?.retries += 1
            doing?.tokens = nil
        }
    }

    /// The request ended, with an answer or without one.
    func ends() {
        lock.withLock {
            current += 1
            move(to: requestEnd)
        }
    }

    func saw(_ moment: ModelTestMoment) { lock.withLock { doing?.moment = moment } }

    /// The share of the request is the share of the longest answer it may give, so most requests end well before their share is used up.
    private func wrote(_ tokens: Int, of limit: Int, from start: Int, try mine: Int) {
        lock.withLock {
            guard mine == current, let before = doing?.tokens, tokens > before else { return }
            doing?.tokens = tokens
            let share = min(1, Double(tokens) / Double(max(1, limit)))
            move(to: start + Int(Double(requestEnd - start) * share))
        }
    }

    private func move(to units: Int) {
        let next = min(units, total)
        guard next > done else { return }
        done = next
        moved = clock()
        doing?.moved = moved
        show(done, total)
    }
}
#endif
