#if PHONE_BACKEND
import SwiftUI
import UIKit

enum PhoneBackendStep: Hashable {
    case onThisIPhone
    case withAServer
}

struct PhoneBackendStartView: View {
    let connected: () async -> Void
    @State var path: [PhoneBackendStep] = []

    var body: some View {
        NavigationStack(path: $path) {
            Form {
                Section {
                    row(.onThisIPhone, "On this iPhone", "Your trips stay on this phone. No server needed.")
                    row(.withAServer, "With a server", "Connect to the Waypoint you or someone you know runs.")
                } header: {
                    Text("How do you want to use Waypoint?").textCase(nil)
                }
                Section {
                    Link("Privacy policy", destination: ConnectView.privacyPolicy)
                }
            }
            .navigationTitle("Waypoint")
            .navigationDestination(for: PhoneBackendStep.self) { step in
                switch step {
                case .onThisIPhone: PhoneBackendLimitsView()
                case .withAServer: ConnectView(connected: connected)
                }
            }
        }
    }

    private func row(_ step: PhoneBackendStep, _ title: String, _ detail: String) -> some View {
        NavigationLink(value: step) {
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                Text(detail).font(.subheadline).foregroundStyle(.secondary)
            }
            .padding(.vertical, 6)
        }
    }
}

extension View {
    func phoneBackendAlert(_ text: Binding<String?>) -> some View {
        alert(text.wrappedValue ?? "", isPresented: Binding(get: { text.wrappedValue != nil }, set: { if !$0 { text.wrappedValue = nil } })) { Button("OK") {} }
    }
}

struct PhoneBackendLimitsView: View {
    static let works = [
        "Trips, stats and maps",
        "Reminders",
        "Booking emails you share to Waypoint",
        "Flight status, with your own key",
    ]
    static let needsAServer = [
        "Flight alerts",
        "Finding bookings in Gmail",
        "Sharing trips with other people",
        "Waypoint in a browser, and AI assistants",
    ]
    static let backup = "Your trips are kept only on this iPhone. If you lose it or delete Waypoint, you need a backup to get them back."

    @State private var failure: String?

    var body: some View {
        Form {
            Section {
                ForEach(Self.works, id: \.self) { row($0, icon: "checkmark", .green) }
            } header: {
                Text("Works on this iPhone").textCase(nil)
            }
            Section {
                ForEach(Self.needsAServer, id: \.self) { row($0, icon: "minus", .secondary) }
            } header: {
                Text("Needs a server").textCase(nil)
            } footer: {
                Text(Self.backup)
            }
        }
        .navigationTitle("On this iPhone")
        .navigationBarTitleDisplayMode(.large)
        .safeAreaInset(edge: .bottom) { startButton }
        .phoneBackendAlert($failure)
    }

    private var startButton: some View {
        Button { start() } label: { Text("Start").fontWeight(.semibold).frame(maxWidth: .infinity) }
            .buttonStyle(.borderedProminent)
            .buttonBorderShape(.roundedRectangle(radius: 14))
            .controlSize(.large)
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
            .background(Color(uiColor: .systemGroupedBackground))
    }

    private func row(_ text: String, icon: String, _ color: Color) -> some View {
        Label {
            Text(text)
        } icon: {
            Image(systemName: icon).foregroundStyle(color).accessibilityHidden(true)
        }
    }

    private func start() {
        do { try PhoneBackendUse.begin() } catch { failure = (error as? PhoneBackendTrouble)?.textInTheApp }
    }
}
#endif
