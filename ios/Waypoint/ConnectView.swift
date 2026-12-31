import SwiftUI

struct ConnectView: View {
    var connected: () async -> Void

    static func canConnect(address: String, working: Bool) -> Bool {
        !working && !address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    static func startingAddress(typed: String, previous: URL?) -> String {
        guard typed.isEmpty else { return typed }
        return previous?.absoluteString ?? ""
    }

    static let privacyPolicy = URL(string: "https://anthonypluth.github.io/Waypoint/privacy/policy/")!

    @State private var address = ""
    @State private var working = false
    @State private var failure: String?

    var body: some View {
        screen.task {
            let previous = await ServerSession.shared.previousServer
            address = Self.startingAddress(typed: address, previous: previous)
        }
    }

    @ViewBuilder
    private var screen: some View {
        #if PHONE_BACKEND
        form.navigationBarBackButtonHidden(working)
        #else
        NavigationStack { form }
        #endif
    }

    private var form: some View {
        Form {
            Section {
                TextField("https://waypoint.example.com", text: $address)
                    .textContentType(.URL)
                    .keyboardType(.URL)
                    .autocapitalization(.none)
                    .autocorrectionDisabled()
                    .disabled(working)
            } header: {
                Text("Your Waypoint")
            } footer: {
                Text("The address of the Waypoint you or someone you know runs.")
            }
            if let failure {
                Section { Text(failure).foregroundStyle(.red) }
            }
            Section {
                Button(working ? "Connecting…" : "Connect") { connect() }
                    .disabled(!Self.canConnect(address: address, working: working))
            }
            Section {
                Link("Privacy policy", destination: Self.privacyPolicy)
            }
        }
        .navigationTitle("Waypoint")
    }

    private func connect() {
        guard Self.canConnect(address: address, working: working) else { return }
        working = true
        failure = nil
        Task { @MainActor in
            defer { working = false }
            do {
                try await ServerSession.shared.connect(to: address) { SignIn() }
                await connected()
            } catch {
                failure = error.localizedDescription
            }
        }
    }
}
