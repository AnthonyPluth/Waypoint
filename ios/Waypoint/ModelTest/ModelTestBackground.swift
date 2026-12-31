#if MODEL_TEST
import BackgroundTasks
import Foundation

/// The two background tests. Only a test build's Info.plist permits their names (`.github/workflows/ios-testflight.yml`); without them nothing is
/// registered and the screen says so. What each did is kept in `keeper`'s file, which holds only the made-up emails' names and numbers.
enum ModelTestBackground {
    static let keeper = ModelTestDiaryKeeper(file: FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("ModelTest/diary.json"))

    private static let name = "\(Bundle.main.bundleIdentifier ?? "").model-test"

    static func identifier(_ way: ModelTestWay) -> String { "\(name).\(way.rawValue)" }

    static var isPermitted: Bool {
        let permitted = Bundle.main.object(forInfoDictionaryKey: "BGTaskSchedulerPermittedIdentifiers") as? [String] ?? []
        return permitted.contains(identifier(.refresh)) && permitted.contains(identifier(.processing))
    }

    /// Called once, from the app's start: iOS takes these two registrations only before the launch ends, also when it starts the app for them.
    static func register() {
        guard #available(iOS 27.0, *), isPermitted else { return }
        for way in [ModelTestWay.refresh, .processing] {
            BGTaskScheduler.shared.register(forTaskWithIdentifier: identifier(way), using: nil) { begin(ModelTestTask($0), way) }
        }
    }

    // MARK: Start, then leave the app

    /// Called from a tap, as iOS asks of this kind of task. Its registration may come after the launch, but a name may be registered only once in
    /// the life of the process, so each start has a name of its own.
    @available(iOS 27.0, *)
    static func startAndLeave() async {
        guard let id = await keeper.change({ $0.isReading ? nil : $0.ask(.leave, at: Date()) }) else { return }
        let own = "\(identifier(.leave)).\(UUID().uuidString.prefix(8))"
        guard BGTaskScheduler.shared.register(forTaskWithIdentifier: own, using: nil, launchHandler: { begin(ModelTestTask($0), .leave) }) else {
            await keeper.change { $0.end(id, "iOS did not accept the task’s name", at: Date()) }
            return
        }
        let request = BGContinuedProcessingTaskRequest(identifier: own, title: "Model test", subtitle: "Reading made-up emails")
        request.strategy = .fail
        await submit(request, id)
    }

    // MARK: Read when iOS lets it

    @available(iOS 27.0, *)
    static func askForWakes() async {
        guard let asked = await keeper.change({ $0.askForWakes(at: Date()) }) else { return }
        for (way, id) in asked { await submit(request(way), id) }
    }

    static func cancelWakes(_ why: String = "taken back before it ran") async {
        BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: identifier(.refresh))
        BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: identifier(.processing))
        await keeper.change { $0.cancelWakes(at: Date(), why) }
    }

    static func clear() async {
        await cancelWakes()
        await keeper.clear()
    }

    /// Asks iOS for one more waking of this kind while any are left.
    @available(iOS 27.0, *)
    private static func askAgain(_ way: ModelTestWay) async {
        guard let id = await keeper.change({ $0.left > 0 ? $0.ask(way, at: Date()) : nil }) else {
            return await cancelWakes("not needed, the last waking was used up")
        }
        await submit(request(way), id)
    }

    private static func request(_ way: ModelTestWay) -> BGTaskRequest {
        let request: BGTaskRequest = way == .refresh ? BGAppRefreshTaskRequest(identifier: identifier(way)) : BGProcessingTaskRequest(identifier: identifier(way))
        request.earliestBeginDate = Date(timeIntervalSinceNow: way.earliest)
        return request
    }

    @available(iOS 27.0, *)
    private static func submit(_ request: BGTaskRequest, _ id: Int) async {
        do {
            try await BGTaskScheduler.shared.submitTaskRequest(request)
        } catch {
            let why = "iOS did not take the request: \(ModelTestFailure.unknown(error).text)"
            await keeper.change { $0.end(id, why, at: Date()) }
        }
    }

    // MARK: A task iOS started

    @available(iOS 27.0, *)
    private static func begin(_ task: ModelTestTask, _ way: ModelTestWay) {
        let meter = ModelTestMeter()
        let work = Task {
            guard let id = await keeper.change({ $0.wake(way, at: Date()) }) else { return task.finish(false) }
            if way != .leave { await askAgain(way) }
            // A waking is short, so it can't wait as long as the screen does when iOS limits the requests.
            let pauses: [Duration] = way == .leave ? [.seconds(5), .seconds(15)] : [.seconds(2), .seconds(4)]
            let asker = ModelTestAsker(pauses: pauses, longestPause: way == .leave ? .seconds(30) : .seconds(5), moment: { await ModelTestPhone.moment() })
            let reading = ModelTestBackgroundReading(reader: AppleModelReader(), keeper: keeper, asker: asker, meter: meter)
            task.finish(await reading.read(id, way) { task.show($0, of: $1) })
        }
        // iOS wants the task ended within moments of this. The emails read so far are in the file already; of the one being read only what it was
        // doing is kept.
        task.onExpiration {
            let doing = meter.now, ended = Date()
            Task {
                await keeper.change { $0.endRunning(way, ModelTestBackgroundReading.endedByIOS, at: ended, doing: doing) }
                work.cancel()
                task.finish(false)
            }
        }
    }
}

/// iOS's task, which may be told that it is done only once.
private final class ModelTestTask: @unchecked Sendable {
    private let lock = NSLock()
    private let task: BGTask
    private var isFinished = false
    private var emails = -1

    init(_ task: BGTask) { self.task = task }

    func onExpiration(_ work: @escaping @Sendable () -> Void) { task.expirationHandler = work }

    /// iOS shows the progress of the task that a person started, and ends the ones that make none. The meter calls this with units in their order.
    @available(iOS 27.0, *)
    func show(_ done: Int, of total: Int) {
        guard let shown = task as? BGContinuedProcessingTask else { return }
        if shown.progress.totalUnitCount != Int64(total) { shown.progress.totalUnitCount = Int64(total) }
        shown.progress.completedUnitCount = Int64(done)
        let read = done / ModelTestMeter.unitsPerEmail
        guard read != emails else { return }
        emails = read
        shown.updateTitle("Model test", subtitle: "\(read) of \(total / ModelTestMeter.unitsPerEmail) made-up emails read")
    }

    func finish(_ success: Bool) {
        lock.lock()
        let isFirst = !isFinished
        isFinished = true
        lock.unlock()
        if isFirst { task.setTaskCompleted(success: success) }
    }
}
#endif
