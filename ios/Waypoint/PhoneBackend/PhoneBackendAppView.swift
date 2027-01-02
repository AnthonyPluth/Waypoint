#if PHONE_BACKEND
import SwiftUI
import UIKit

struct PhoneBackendAppView: View {
    @ObservedObject var session: PhoneBackendSession
    let again: @MainActor () -> Void
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        content
            .preferredColorScheme(.dark)
            .onAppear { Task { await session.appear() } }
            .onDisappear { session.leave() }
            .onChange(of: scenePhase) { phase in
                if phase == .active { session.returned() }
            }
            .phoneBackendAlert($session.note)
            .modifier(PhoneBackendInboxAtTheFront(session: session))
    }

    @ViewBuilder
    private var content: some View {
        if case .failed(let trouble) = session.state {
            VStack(spacing: 20) {
                Text(trouble.textInTheApp).multilineTextAlignment(.center)
                Button("Try again") { again() }.buttonStyle(.borderedProminent)
                PhoneBackendGoBackButton()
            }
            .padding(32)
        } else {
            ZStack {
                if let web = session.web { PhoneBackendWebView(web: web, fillsTheScreen: true).id(ObjectIdentifier(web)).ignoresSafeArea() }
                if session.web == nil || session.isBusy { starting }
            }
        }
    }

    private var starting: some View {
        ProgressView("Starting Waypoint on this iPhone")
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(uiColor: .systemBackground).ignoresSafeArea())
    }
}

struct PhoneBackendGoBackButton: View {
    var gone: @MainActor () -> Void = {}
    @State private var asks = false
    @State private var failure: String?

    var body: some View {
        Button("Go back to the first screen") { asks = true }
            .confirmationDialog("Go back to the first screen?", isPresented: $asks, titleVisibility: .visible) {
                Button("Go back") { goBack() }
            } message: {
                Text("Your trips stay on this iPhone. To open them again, choose “On this iPhone” on the first screen.")
            }
            .phoneBackendAlert($failure)
    }

    private func goBack() {
        do {
            try PhoneBackendUse.end()
            gone()
        } catch {
            failure = (error as? PhoneBackendTrouble)?.textInTheApp
        }
    }
}

struct PhoneBackendWayOutView: View {
    @ObservedObject var session: PhoneBackendSession
    let close: @MainActor () -> Void
    @State private var showsReport = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                Text("Waypoint is used without a server on this iPhone.").multilineTextAlignment(.center)
                PhoneBackendGoBackButton(gone: close)
                Button("Report") { showsReport = true }
                Text("The test that opens here has trips of its own. It stays closed, because only one set of trips can be open at a time.")
                    .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
            }
            .padding(32)
            .navigationTitle("On this iPhone")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { close() } } }
        }
        .preferredColorScheme(.dark)
        .sheet(isPresented: $showsReport) { PhoneBackendReportView(text: session.report.text) }
    }
}
#endif
