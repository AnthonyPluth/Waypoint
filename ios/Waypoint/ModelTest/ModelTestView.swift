#if MODEL_TEST
import SwiftUI
import UIKit

@MainActor
final class ModelTestModel: ObservableObject {
    @Published private(set) var status: ModelTestStatus?
    @Published private(set) var facts: ModelTestFacts?
    @Published private(set) var progress: ModelTestProgress?
    @Published private(set) var outcome: ModelTestOutcome?
    @Published private(set) var diary = ModelTestDiary()
    @Published private(set) var file: URL?

    private let reader: (any ModelTestReader)?
    private let awake = ModelTestAwake(read: { UIApplication.shared.isIdleTimerDisabled }, write: { UIApplication.shared.isIdleTimerDisabled = $0 })
    private var running: Task<Void, Never>?

    init() {
        if #available(iOS 27.0, *) {
            reader = AppleModelReader()
        } else {
            reader = nil
        }
    }

    func check() async {
        guard let reader else {
            status = .needsNewerSystem
            return
        }
        let found = await reader.status()
        status = found
        facts = found == .available ? await reader.facts() : nil
    }

    func start(_ sets: [ModelTestSet]) {
        guard running == nil, let reader else { return }
        awake.begin()
        let asker = ModelTestAsker(moment: { await ModelTestPhone.moment() })
        let runner = ModelTestRunner(reader: reader, asker: asker, device: { await ModelTestPhone.device() })
        running = Task {
            let done = await runner.run(sets) { step in await self.show(step) }
            outcome = done
            status = done.status
            save()
            progress = nil
            running = nil
            awake.end()
        }
    }

    func stop() { running?.cancel() }

    /// Shows what the background tests note, for as long as the screen is open.
    func follow() async {
        while !Task.isCancelled {
            let now = await ModelTestBackground.keeper.diary
            if now != diary {
                diary = now
                save()
            }
            try? await Task.sleep(for: .seconds(1))
        }
    }

    func startAndLeave() {
        guard #available(iOS 27.0, *) else { return }
        Task { await ModelTestBackground.startAndLeave() }
    }

    func askForWakes() {
        guard #available(iOS 27.0, *) else { return }
        Task { await ModelTestBackground.askForWakes() }
    }

    func cancelWakes() {
        Task { await ModelTestBackground.cancelWakes() }
    }

    func clearBackground() {
        Task { await ModelTestBackground.clear() }
    }

    func report(limit: Int? = nil) -> String {
        ModelTestReport.text(outcome, diary: diary, device: ModelTestPhone.device(), limit: limit)
    }

    private func show(_ step: ModelTestProgress) { progress = step }

    private func save() {
        guard outcome != nil || !diary.isEmpty else {
            file = nil
            return
        }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("waypoint-model-test.txt")
        do {
            try Data(report().utf8).write(to: url, options: .atomic)
            file = url
        } catch {
            file = nil
        }
    }
}

struct ModelTestView: View {
    let close: @MainActor () -> Void
    @StateObject private var model = ModelTestModel()

    var body: some View {
        NavigationStack {
            List {
                statusSection
                if let progress = model.progress {
                    progressSection(progress)
                } else {
                    runSection
                    leaveSection
                    wakeSection
                }
                if model.file != nil { reportSection }
                if let outcome = model.outcome, model.progress == nil { resultSections(outcome) }
            }
            .navigationTitle("Model test")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") {
                        model.stop()
                        close()
                    }
                }
            }
        }
        .task { await model.check() }
        .task { await model.follow() }
    }

    private var statusSection: some View {
        Section {
            if let status = model.status {
                Text(status.text)
                if let facts = model.facts {
                    LabeledContent("Model", value: facts.variant)
                    LabeledContent("Context", value: "\(facts.contextSize) tokens")
                }
                if status != .available, status != .needsNewerSystem {
                    Button("Check again") { Task { await model.check() } }
                }
            } else {
                ProgressView()
            }
        } header: {
            Text("Apple’s on-device model")
        } footer: {
            Text("Reads made-up emails and lounge pages on this iPhone and checks the answers. It uses none of your trips or mail and sends nothing.")
        }
    }

    private var runSection: some View {
        Section {
            ForEach(ModelTestSet.allCases, id: \.self) { set in
                Button { model.start([set]) } label: { LabeledContent(set.rawValue, value: set.length) }
            }
        } header: {
            Text("With the app open")
        } footer: {
            Text("Keep Waypoint open until each is done. Booking emails compares the methods. A new run replaces the results of the last one.")
        }
        .disabled(model.status != .available || model.diary.isReading)
    }

    private var leaveSection: some View {
        Section {
            Button { model.startAndLeave() } label: { LabeledContent("Start, then leave the app", value: "about 3 min") }
                .disabled(model.status != .available || model.diary.isReading || !ModelTestBackground.isPermitted)
            wakes { $0.way == .leave }
        } header: {
            Text("With the app in the background")
        } footer: {
            Text(ModelTestBackground.isPermitted
                ? "Tap it, then go to the Home Screen or lock the iPhone. iOS shows how far it is, and you can stop it there."
                : "This build’s Info.plist doesn’t allow background tasks. Builds from the TestFlight workflow do.")
        }
    }

    private var wakeSection: some View {
        Section {
            if model.diary.isWaiting {
                Button("Stop waking the app", role: .destructive) { model.cancelWakes() }
            } else {
                Button("Read when iOS lets it") { model.askForWakes() }
                    .disabled(model.status != .available || !ModelTestBackground.isPermitted)
            }
            wakes { $0.way != .leave }
            if !model.diary.isEmpty {
                Button("Clear background results", role: .destructive) { model.clearBackground() }.disabled(model.diary.isReading)
            }
        } footer: {
            Text("iOS wakes the app when it wants to, often at night or while charging, and it reads a few emails each time. It stops after "
                + "\(ModelTestDiary.mostWakes) times. Leave the app in the app switcher: if you swipe it away, iOS doesn’t wake it. Look here again tomorrow.")
        }
    }

    private func wakes(_ wanted: (ModelTestWake) -> Bool) -> some View {
        ForEach(model.diary.wakes.filter(wanted)) { wake in
            Text(ModelTestDiaryReport.line(wake, zone: .current)).font(.footnote).foregroundStyle(.secondary)
        }
    }

    private func progressSection(_ progress: ModelTestProgress) -> some View {
        Section {
            ProgressView(value: Double(progress.position - 1), total: Double(progress.total)) {
                Text(progress.text)
            } currentValueLabel: {
                Text(progress.detail)
            }
            Button("Stop", role: .destructive) { model.stop() }
        } header: {
            Text("Running")
        } footer: {
            Text("Keep Waypoint open and the iPhone unlocked. The screen stays on by itself.")
        }
    }

    private var reportSection: some View {
        Section {
            if let file = model.file {
                ShareLink("Share", item: file)
            }
            Button("Copy") { UIPasteboard.general.string = model.report(limit: ModelTestReport.chatLimit) }
        } header: {
            Text(model.outcome.map { $0.stoppedEarly ? "Report (stopped after \($0.finished) of \($0.planned))" : "Report" } ?? "Report")
        } footer: {
            Text("Copy is short enough for a chat. Share has every mistake.")
        }
    }

    @ViewBuilder
    private func resultSections(_ outcome: ModelTestOutcome) -> some View {
        ForEach(ModelTestSummary.of(outcome), id: \.title) { summary in
            Section {
                NavigationLink {
                    ModelTestResultsView(summary: summary)
                } label: {
                    VStack(alignment: .leading) {
                        Text(summary.headline)
                        Text([summary.line, summary.speed].compactMap { $0 }.joined(separator: ". ")).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            } header: {
                Text(summary.title)
            }
        }
    }
}

private extension ModelTestSet {
    /// About how long it takes on a recent iPhone.
    var length: String {
        switch self {
        case .bookings: return "about 5 min"
        case .longEmails: return "about 3 min"
        case .lounges: return "under 1 min"
        }
    }
}

struct ModelTestResultsView: View {
    let summary: ModelTestSummary

    var body: some View {
        List(summary.results) { result in
            NavigationLink {
                ModelTestCaseView(result: result)
            } label: {
                VStack(alignment: .leading) {
                    Text(result.title)
                    Text("\(result.verdict), \(ModelTestReport.seconds(result.seconds))").font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle(summary.title)
        .navigationBarTitleDisplayMode(.inline)
    }
}

struct ModelTestCaseView: View {
    let result: ModelTestResult

    var body: some View {
        List {
            Section("Result") {
                LabeledContent("Time", value: ModelTestReport.seconds(result.seconds))
                Text(result.verdict)
                if let score = result.score, !result.allRight {
                    ForEach(Array(score.mistakes.enumerated()), id: \.offset) { Text(ModelTestReport.describe($0.element)) }
                }
            }
            if !result.rules.isEmpty {
                Section("What the rules did") {
                    ForEach(Array(result.rules.enumerated()), id: \.offset) { _, judged in
                        LabeledContent(judged.action.rule.rawValue, value: judged.effect.rawValue)
                    }
                }
            }
            items("Expected", result.test.expected)
            items("Answered", result.answered ?? [])
            Section("What it read") {
                Text(result.test.request.text.prefix(4_000)).font(.footnote.monospaced())
                if result.test.request.text.count > 4_000 { Text("The rest is left out here.").foregroundStyle(.secondary) }
            }
        }
        .navigationTitle(result.title)
        .navigationBarTitleDisplayMode(.inline)
    }

    private func items(_ title: String, _ items: [ModelTestItem]) -> some View {
        Section(title) {
            if items.isEmpty { Text("Nothing").foregroundStyle(.secondary) }
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(ModelTestField.allCases.filter { item[$0] != nil }, id: \.self) { field in
                        let column = ModelTestColumn.of(field, flight: item.isFlight)
                        LabeledContent(column.rawValue, value: field.isList ? item.all(field).joined(separator: ", ") : item[field] ?? "")
                    }
                }
            }
        }
    }
}
#endif
