#if PHONE_BACKEND
import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// One go at reading an email. It outlives its screen only when that is closed while an email is being read, until the screen is opened again.
@MainActor
final class PhoneBackendReadEmailTry: ObservableObject {
    enum Step: Equatable {
        case choosing
        /// The page has the email, or takes it as soon as it is open.
        case handedOver
        case reading
        case done(PhoneBackendReadResult)
    }

    static let fileTypes = ["eml", "html", "htm", "txt", "ics"].compactMap { UTType(filenameExtension: $0) }
    static let tooLarge = "That file is too large to share to Waypoint."
    static let cannotOpen = "That file couldn’t be opened."
    static let nothingToRead = "There is nothing in that email to read."

    private static var leftReading: PhoneBackendReadEmailTry?

    @Published private(set) var step = Step.choosing
    @Published var text = ""
    @Published var trouble: String?
    /// On, the page's confirm screen reads the email. Off, this screen does and says how. Never both: the email is shared once.
    @Published var opensConfirm = true
    private let session: PhoneBackendSession
    private let reader: PhoneBackendReadEmail
    private let handover: PhoneBackendHandover

    init(session: PhoneBackendSession, handover: PhoneBackendHandover = .shared, answering: @escaping PhoneBackendReadEmail.Answering = { try await PhoneBackend.shared.handle($0) }) {
        self.session = session
        self.handover = handover
        reader = PhoneBackendReadEmail(answering: answering)
    }

    static func current(_ session: PhoneBackendSession) -> PhoneBackendReadEmailTry { leftReading ?? PhoneBackendReadEmailTry(session: session) }

    var canOpenReview: Bool { session.web != nil }

    func use(_ email: PhoneBackendEmail) async {
        if opensConfirm { handOver(email) } else { await read(email) }
    }

    private func handOver(_ email: PhoneBackendEmail) {
        guard step == .choosing else { return }
        guard handover.hold(email) else {
            trouble = Self.nothingToRead
            return
        }
        text = ""
        step = .handedOver
        session.web?.tellOfAnEmail()
    }

    func read(_ email: PhoneBackendEmail) async {
        guard step != .reading else { return }
        step = .reading
        text = ""
        let result = await reader.read(email)
        step = .done(result)
        if result.isSaved { session.web?.reload() }
    }

    func readFile(_ chosen: Result<URL, any Error>) async {
        do {
            let url = try chosen.get(), isOpened = url.startAccessingSecurityScopedResource()
            defer { if isOpened { url.stopAccessingSecurityScopedResource() } }
            guard try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0 <= ShareLimits.file else {
                trouble = Self.tooLarge
                return
            }
            let data = try Data(contentsOf: url)
            await use(.file(named: url.lastPathComponent, data))
        } catch {
            trouble = Self.cannotOpen
        }
    }

    func another() { step = .choosing }

    func isClosed() { Self.leftReading = step == .reading ? self : nil }

    func openReview() { session.web?.view.evaluateJavaScript("location.hash = '#review'; location.reload();", completionHandler: nil) }
}

/// "Read an email" in the test screen's menu. It opens the page's confirm screen, or says plainly how the email was read.
struct PhoneBackendReadEmailView: View {
    @ObservedObject var reading: PhoneBackendReadEmailTry
    let close: @MainActor () -> Void
    @State private var choosesFile = false

    init(reading: PhoneBackendReadEmailTry, close: @escaping @MainActor () -> Void) {
        self.reading = reading
        self.close = close
    }

    var body: some View {
        NavigationStack {
            List {
                switch reading.step {
                case .choosing: choices
                case .handedOver: Text("The confirm screen has the email. Close this to see it.")
                case .reading: progress
                case .done(let result): shown(result)
                }
            }
            .navigationTitle("Read an email")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { close() } } }
        }
        .preferredColorScheme(.dark)
        .onDisappear { reading.isClosed() }
        .onChange(of: reading.step) { step in if step == .handedOver { close() } }
        .fileImporter(isPresented: $choosesFile, allowedContentTypes: PhoneBackendReadEmailTry.fileTypes) { chosen in Task { await reading.readFile(chosen) } }
        .alert(reading.trouble ?? "", isPresented: Binding(get: { reading.trouble != nil }, set: { if !$0 { reading.trouble = nil } })) { Button("OK") {} }
    }

    @ViewBuilder
    private var choices: some View {
        Section {
            Toggle("Open the confirm screen", isOn: $reading.opensConfirm)
        } footer: {
            Text("Turn it off to see how an email was read and how long it took.")
        }
        Section {
            TextEditor(text: $reading.text).frame(minHeight: 120).accessibilityLabel("The email’s text")
            PasteButton(payloadType: String.self) { pasted in
                let text = pasted.joined(separator: "\n")
                Task { @MainActor in reading.text = text }
            }
            Button("Read this text") { use(.text(reading.text)) }.disabled(reading.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        } header: {
            Text("Paste an email’s text")
        }
        Section {
            Button("Choose a file") { choosesFile = true }
        } footer: {
            Text("An .eml, .html, .txt or .ics file.")
        }
        Section {
            ForEach(PhoneBackendSampleEmail.all) { sample in Button(sample.title) { use(sample.email()) } }
        } header: {
            Text("Or a made-up email")
        } footer: {
            Text("The email is read on this iPhone and sent nowhere, and it isn’t kept. The result says what stays of it.")
        }
    }

    private var progress: some View {
        Section {
            ProgressView("Reading the email")
        } footer: {
            Text("A long email can take several minutes. You can close this and go on; open it again to see what was found.")
        }
    }

    @ViewBuilder
    private func shown(_ result: PhoneBackendReadResult) -> some View {
        Section("How it was read") { lines(result.how) }
        ForEach(Array(result.bookings.enumerated()), id: \.offset) { _, booking in
            Section(booking.title) {
                ForEach(Array(booking.fields.enumerated()), id: \.offset) { _, field in LabeledContent(field.name, value: field.value ?? "not found") }
            }
        }
        if let says = result.says { Section("What Review says") { Text(says) } }
        if !result.leftOut.isEmpty { Section("Left out by Apple’s model or the checks") { lines(result.leftOut) } }
        if !result.dropped.isEmpty { Section("Second copies and offers, not counted") { lines(result.dropped) } }
        Section {
            Button("Open Review") {
                reading.openReview()
                close()
            }
            .disabled(!reading.canOpenReview)
            Button("Read another email") { reading.another() }
        } footer: {
            Text("The email isn’t kept: not its subject, its text or its layout. When something was added, what stays is the fields above, the sender’s domain, the email’s day, a keyed hash of its confirmation code and, for a parking booking, the one picture that looks like its gate code, encrypted.")
        }
    }

    private func lines(_ all: [String]) -> some View { ForEach(Array(all.enumerated()), id: \.offset) { _, line in Text(line) } }

    private func use(_ email: PhoneBackendEmail) { Task { await reading.use(email) } }
}

@MainActor
enum PhoneBackendReadEmailScreen {
    /// Opens it over the test screen, once the menu it was chosen from is gone.
    static func open(_ session: PhoneBackendSession) {
        Task {
            for _ in 0..<60 {
                guard let root = PhoneBackendWindow.window?.rootViewController else { return }
                if root.presentedViewController == nil { return show(session, over: root) }
                try? await Task.sleep(nanoseconds: 50_000_000)
            }
        }
    }

    private static func show(_ session: PhoneBackendSession, over root: UIViewController) {
        let screen = PhoneBackendReadEmailView(reading: .current(session)) { [weak root] in root?.dismiss(animated: true) }
        root.present(UIHostingController(rootView: screen), animated: true)
    }
}
#endif
