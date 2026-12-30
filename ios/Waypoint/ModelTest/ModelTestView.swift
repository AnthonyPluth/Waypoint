#if MODEL_TEST
import SwiftUI
import UIKit

@MainActor
final class ModelTestModel: ObservableObject {
    @Published private(set) var status: ModelTestStatus?
    @Published private(set) var facts: ModelTestFacts?
    @Published private(set) var progress: ModelTestProgress?
    @Published private(set) var outcome: ModelTestOutcome?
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
        let runner = ModelTestRunner(reader: reader, device: { await Self.device() })
        running = Task {
            let done = await runner.run(sets) { step in await self.show(step) }
            outcome = done
            status = done.status
            file = Self.save(ModelTestReport.text(done))
            progress = nil
            running = nil
            awake.end()
        }
    }

    func stop() { running?.cancel() }

    private func show(_ step: ModelTestProgress) { progress = step }

    private static func save(_ report: String) -> URL? {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("waypoint-model-test.txt")
        do {
            try Data(report.utf8).write(to: url, options: .atomic)
            return url
        } catch {
            return nil
        }
    }

    static func device() -> ModelTestDevice {
        var machine = utsname()
        uname(&machine)
        let model = withUnsafeBytes(of: &machine.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        let info = Bundle.main.infoDictionary
        let version = info?["CFBundleShortVersionString"] as? String ?? "?", build = info?["CFBundleVersion"] as? String ?? "?"
        let heat: String
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: heat = "normal"
        case .fair: heat = "slightly warm"
        case .serious: heat = "hot, iOS slows down"
        case .critical: heat = "very hot, iOS slows down a lot"
        @unknown default: heat = "unknown"
        }
        return ModelTestDevice(model: model, system: UIDevice.current.systemVersion, app: "\(version) (\(build))",
                               lowPower: ProcessInfo.processInfo.isLowPowerModeEnabled, heat: heat)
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
                }
                if let outcome = model.outcome {
                    reportSection(outcome)
                    if model.progress == nil { resultSections(outcome) }
                }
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
                Button(set.rawValue) { model.start([set]) }
            }
            Button("Everything") { model.start(ModelTestSet.allCases) }
        } header: {
            Text("Run")
        } footer: {
            Text("Keep Waypoint open while it runs. A new run replaces the results of the last one.")
        }
        .disabled(model.status != .available)
    }

    private func progressSection(_ progress: ModelTestProgress) -> some View {
        Section("Running") {
            ProgressView(value: Double(progress.position - 1), total: Double(progress.total)) {
                Text(progress.text)
            } currentValueLabel: {
                Text(progress.detail)
            }
            Button("Stop", role: .destructive) { model.stop() }
        }
    }

    private func reportSection(_ outcome: ModelTestOutcome) -> some View {
        Section {
            if let file = model.file {
                ShareLink("Share", item: file)
            }
            Button("Copy") { UIPasteboard.general.string = ModelTestReport.text(outcome, limit: ModelTestReport.chatLimit) }
        } header: {
            Text(outcome.stoppedEarly ? "Report (stopped after \(outcome.finished) of \(outcome.planned))" : "Report")
        }
    }

    @ViewBuilder
    private func resultSections(_ outcome: ModelTestOutcome) -> some View {
        ForEach(ModelTestSummary.of(outcome), id: \.title) { summary in
            Section {
                ForEach(summary.results) { result in
                    NavigationLink {
                        ModelTestCaseView(result: result)
                    } label: {
                        VStack(alignment: .leading) {
                            Text(result.title)
                            Text("\(result.verdict), \(ModelTestReport.seconds(result.seconds))").font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                }
            } header: {
                Text(summary.title)
            } footer: {
                Text([summary.headline, summary.speed].compactMap { $0 }.joined(separator: ". "))
            }
        }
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
