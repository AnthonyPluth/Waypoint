#if MODEL_TEST
import Foundation

/// The three ways of letting the app read while nobody watches it.
enum ModelTestWay: String, Codable, CaseIterable, Sendable {
    case leave, refresh, processing

    var words: String {
        switch self {
        case .leave: return "after leaving the app"
        case .refresh: return "app refresh"
        case .processing: return "background processing"
        }
    }

    /// How many emails one waking reads: an app refresh lasts about half a minute, background processing some minutes.
    var emails: Int {
        switch self {
        case .leave: return .max
        case .refresh: return 4
        case .processing: return 8
        }
    }

    /// The soonest iOS may wake the app after it was asked to.
    var earliest: TimeInterval {
        switch self {
        case .leave: return 0
        case .refresh: return 15 * 60
        case .processing: return 30 * 60
        }
    }
}

/// One email read in the background.
struct ModelTestRead: Codable, Equatable, Sendable {
    let email: String
    let seconds: Double
    let retries: Int
    let verdict: String
    let right: Bool
    let failure: String?
    let moment: ModelTestMoment

    init(_ result: ModelTestResult) {
        email = result.test.id
        seconds = result.seconds
        retries = result.answer.asked.map(\.retries).reduce(0, +)
        verdict = result.verdict
        right = result.allRight
        failure = result.failure?.text
        moment = (result.answer.asked.first { !$0.wasInFront } ?? result.answer.asked.last)?.moment ?? ModelTestMoment()
    }
}

/// One time iOS was asked to run the test in the background, and what came of it.
struct ModelTestWake: Codable, Equatable, Identifiable, Sendable {
    let id: Int
    let way: ModelTestWay
    let asked: Date
    var began: Date?
    var ended: Date?
    var planned = 0
    /// Nil for one that an earlier build noted: round two read with method B, which is C without the rules.
    var method: String?
    var reads: [ModelTestRead] = []
    /// How it ended, in words. Nil while it waits or runs.
    var ending: String?

    var isWaiting: Bool { began == nil && ending == nil }
    var isRunning: Bool { began != nil && ending == nil }
}

/// What the background tests did, kept in a file of the test's own. It names only the made-up emails.
struct ModelTestDiary: Codable, Equatable, Sendable {
    static let mostWakes = 10

    private(set) var wakes: [ModelTestWake] = []
    /// How many more times iOS may wake the app before the test stops asking.
    private(set) var left = 0
    /// Which email the next waking starts with.
    private(set) var next = 0

    var isEmpty: Bool { wakes.isEmpty }
    /// iOS still has a request to wake the app.
    var isWaiting: Bool { wakes.contains { $0.way != .leave && $0.isWaiting } }
    /// An email is being read in the background, or is about to be because the person asked for it.
    var isReading: Bool { wakes.contains { $0.isRunning || ($0.way == .leave && $0.isWaiting) } }

    /// The person asks for the wakings: their requests, or nil when some are still waiting.
    mutating func askForWakes(at now: Date) -> [ModelTestWay: Int]? {
        guard !isWaiting else { return nil }
        left = Self.mostWakes
        return [.refresh: ask(.refresh, at: now), .processing: ask(.processing, at: now)]
    }

    /// Notes a new request and gives its id.
    mutating func ask(_ way: ModelTestWay, at now: Date) -> Int {
        let id = (wakes.map(\.id).max() ?? 0) + 1
        wakes.append(ModelTestWake(id: id, way: way, asked: now))
        return id
    }

    /// iOS woke the app: the request it answers, or nil when none was waiting. Uses up one waking.
    mutating func wake(_ way: ModelTestWay, at now: Date) -> Int? {
        guard let place = wakes.lastIndex(where: { $0.way == way && $0.isWaiting }) else { return nil }
        wakes[place].began = now
        if way != .leave { left = max(0, left - 1) }
        return wakes[place].id
    }

    mutating func plan(_ id: Int, _ count: Int, _ method: ModelTestMethod) {
        change(id) { wake in
            wake.planned = count
            wake.method = method.rawValue
        }
    }

    mutating func add(_ read: ModelTestRead, to id: Int, of total: Int) {
        guard let place = wakes.firstIndex(where: { $0.id == id }) else { return }
        wakes[place].reads.append(read)
        if wakes[place].way != .leave { next = (next + 1) % max(1, total) }
    }

    /// Only the first ending counts.
    mutating func end(_ id: Int, _ ending: String, at now: Date) {
        change(id) { wake in
            guard wake.ending == nil else { return }
            wake.ending = ending
            wake.ended = now
        }
    }

    /// The way that is reading now ended without a word of its own.
    mutating func endRunning(_ way: ModelTestWay, _ ending: String, at now: Date) {
        for wake in wakes where wake.way == way && wake.isRunning { end(wake.id, ending, at: now) }
    }

    /// What was still reading when the diary is opened by a new start of the app was closed with the last one. When that was isn't known.
    mutating func closeLost() {
        for place in wakes.indices {
            if wakes[place].isRunning { wakes[place].ending = "the app was closed while it read" }
            if wakes[place].way == .leave, wakes[place].isWaiting { wakes[place].ending = "never started" }
        }
    }

    /// The person took the wakings back, or there are no more to come.
    mutating func cancelWakes(at now: Date, _ ending: String) {
        left = 0
        for wake in wakes where wake.way != .leave && wake.isWaiting { end(wake.id, ending, at: now) }
    }

    private mutating func change(_ id: Int, _ how: (inout ModelTestWake) -> Void) {
        if let place = wakes.firstIndex(where: { $0.id == id }) { how(&wakes[place]) }
    }
}

/// Keeps the diary in a file and changes it one change at a time, so a waking that iOS cuts off keeps the emails it finished.
actor ModelTestDiaryKeeper {
    private let file: URL
    private var kept: ModelTestDiary?

    init(file: URL) { self.file = file }

    var diary: ModelTestDiary {
        if let kept { return kept }
        var found = FileManager.default.contents(atPath: file.path).flatMap { try? JSONDecoder().decode(ModelTestDiary.self, from: $0) } ?? ModelTestDiary()
        found.closeLost()
        kept = found
        return found
    }

    @discardableResult
    func change<Value: Sendable>(_ how: @Sendable (inout ModelTestDiary) -> Value) -> Value {
        var changed = diary
        let value = how(&changed)
        kept = changed
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        var options: Data.WritingOptions = .atomic
        #if os(iOS)
        // A waking may come while the phone is locked.
        options.insert(.completeFileProtectionUntilFirstUserAuthentication)
        #endif
        if let data = try? JSONEncoder().encode(changed) { try? data.write(to: file, options: options) }
        return value
    }

    func clear() {
        kept = ModelTestDiary()
        try? FileManager.default.removeItem(at: file)
    }
}

/// Reads emails with one method for one waking and notes each as soon as it is done.
struct ModelTestBackgroundReading: Sendable {
    /// After so many emails in a row without an answer it stops, because the rest would fail the same way.
    static let mostFailures = 4
    static let endedByIOS = "iOS ended it"

    let reader: any ModelTestReader
    let keeper: ModelTestDiaryKeeper
    var asker = ModelTestAsker()
    var method = ModelTestMethod.inBackground
    var cases: [ModelTestCase] = ModelTestCases.unseen + ModelTestCases.seen

    /// True when it read all it was to read. Only iOS cancels the task. Its end is noted here too, because iOS may have ended the waking before it
    /// was noted as begun; the first ending counts.
    func read(_ id: Int, _ way: ModelTestWay, progress: @Sendable (_ done: Int, _ of: Int) -> Void = { _, _ in }) async -> Bool {
        let count = min(way.emails, cases.count)
        let first = way == .leave ? 0 : await keeper.diary.next
        let method = method
        await keeper.change { $0.plan(id, count, method) }
        let status = await reader.status()
        guard status == .available else {
            await keeper.change { $0.end(id, "the model was not available: \(status.text)", at: Date()) }
            return false
        }
        progress(0, count)
        var failures = 0
        for step in 0..<count {
            let test = cases[(first + step) % cases.count]
            guard !Task.isCancelled, let answer = await method.read(test.text, with: reader, asker: asker) else {
                await keeper.change { $0.end(id, Self.endedByIOS, at: Date()) }
                return false
            }
            let read = ModelTestRead(ModelTestResult(test: test, method: method, answer: answer))
            let total = cases.count
            await keeper.change { $0.add(read, to: id, of: total) }
            progress(step + 1, count)
            failures = answer.items == nil ? failures + 1 : 0
            if failures == Self.mostFailures {
                await keeper.change { $0.end(id, "stopped after \(Self.mostFailures) emails in a row without an answer", at: Date()) }
                return false
            }
        }
        await keeper.change { $0.end(id, "finished", at: Date()) }
        return true
    }
}

/// The background tests' part of the report.
enum ModelTestDiaryReport {
    /// The titles and the notes that stand beside the wakings' lines take less than this.
    private static let beside = 250

    /// With a limit, errors that don't fit are left out first, and then the earlier tries, which are counted.
    static func text(_ diary: ModelTestDiary, zone: TimeZone, limit: Int? = nil) -> String {
        guard !diary.isEmpty else { return "" }
        let shown = lines(diary.wakes, zone: zone, room: limit.map { $0 - beside })
        let parts = [("START, THEN LEAVE THE APP", shown.filter { $0.way == .leave }), ("READ WHEN IOS LETS IT", shown.filter { $0.way != .leave })]
        var texts = parts.filter { !$0.1.isEmpty }.map { title, lines in ([title] + lines.map(\.text)).joined(separator: "\n") }
        let left = diary.wakes.count - shown.count
        if left > 0 { texts.append("BACKGROUND: \(left) earlier \(left == 1 ? "try is" : "tries are") left out here. The shared file has them all.") }
        if diary.isWaiting { texts.append("iOS may still wake the app \(diary.left) more times.") }
        return texts.joined(separator: "\n\n")
    }

    /// Every try without its errors first, from the newest, and then the errors of the newest ones in what room is left.
    private static func lines(_ wakes: [ModelTestWake], zone: TimeZone, room: Int?) -> [(way: ModelTestWay, text: String)] {
        let whole = wakes.map { line($0, zone: zone) }
        guard var room else { return zip(wakes, whole).map { ($0.way, $1) } }
        var shown = whole.map { text in text.firstIndex(of: "\n").map { text[..<$0] + "\n- its errors are in the shared file" } ?? text }
        var first = wakes.count
        while first > 0, shown[first - 1].count < room {
            first -= 1
            room -= shown[first].count + 1
        }
        for place in (first..<wakes.count).reversed() {
            let more = whole[place].count - shown[place].count
            guard more <= room else { break }
            shown[place] = whole[place]
            room -= more
        }
        return (first..<wakes.count).map { (wakes[$0].way, shown[$0]) }
    }

    static func line(_ wake: ModelTestWake, zone: TimeZone) -> String {
        func time(_ date: Date) -> String { ModelTestReport.date(date, "MM-dd HH:mm:ss", zone: zone) }
        var text = "Asked \(time(wake.asked)) (\(wake.way.words)): "
        guard let began = wake.began else { return text + (wake.ending ?? "waiting for iOS") }
        text += "ran \(time(began)) with method \(wake.method ?? "B"), read \(wake.reads.count) of \(wake.planned) emails"
        if let ended = wake.ended { text += " in \(ModelTestReport.seconds(ended.timeIntervalSince(began)))" }
        text += ", \(wake.ending ?? "still reading")"
        guard !wake.reads.isEmpty else { return text }
        text += ". \(wake.reads.filter(\.right).count) all right"
        for app in [ModelTestMoment.App.active, .inactive, .background] {
            let mine = wake.reads.filter { $0.moment.app == app }
            guard !mine.isEmpty else { continue }
            let answered = mine.filter { $0.failure == nil }.map(\.seconds).sorted()
            text += ", \(mine.count) \(app.rawValue)" + (answered.isEmpty ? "" : " (median \(ModelTestReport.seconds(ModelTestSummary.median(answered))))")
        }
        let retries = wake.reads.map(\.retries).reduce(0, +)
        if retries > 0 { text += ", asked again \(retries) times" }
        if let last = wake.reads.last { text += ". At the end: \(last.moment.text)" }
        if wake.way != .leave { text += ". Seconds: " + wake.reads.map { String(format: "%.1f", $0.seconds) }.joined(separator: ", ") }
        let failed = wake.reads.filter { $0.failure != nil }
        for why in Set(failed.compactMap(\.failure)).sorted() {
            text += "\n- \(why): \(failed.filter { $0.failure == why }.map(\.email).joined(separator: ", "))"
        }
        return text
    }
}
#endif
