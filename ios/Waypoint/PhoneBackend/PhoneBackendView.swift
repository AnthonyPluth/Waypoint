#if PHONE_BACKEND
import SwiftUI
import UIKit

struct PhoneBackendView: View {
    @ObservedObject var session: PhoneBackendSession
    let close: @MainActor () -> Void
    @State private var asksToDelete = false
    @State private var showsReport = false
    @State private var showsFlightLookup = false

    init(session: PhoneBackendSession, close: @escaping @MainActor () -> Void) {
        self.session = session
        self.close = close
    }

    var body: some View {
        NavigationStack {
            content
                .navigationTitle("On this iPhone")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Close") { close() } }
                    ToolbarItem(placement: .primaryAction) { menu }
                }
        }
        .preferredColorScheme(.dark)
        .confirmationDialog("Delete this test’s data?", isPresented: $asksToDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { Task { await session.deleteData() } }
        } message: {
            Text("This deletes the trips and key this test keeps on this iPhone. Your server and its trips stay as they are.")
        }
        .alert(session.note ?? "", isPresented: Binding(get: { session.note != nil }, set: { if !$0 { session.note = nil } })) { Button("OK") {} }
        .sheet(isPresented: $showsReport) { PhoneBackendReportView(text: session.report.text) }
        .sheet(isPresented: $showsFlightLookup) { PhoneBackendFlightLookupView() }
        .onAppear { Task { await session.appear() } }
    }

    private var menu: some View {
        Menu {
            Button("Add made-up trips") { Task { await session.addMadeUpTrips() } }.disabled(session.state != .open)
            Button("Read an email") { PhoneBackendReadEmailScreen.open(session) }.disabled(session.state != .open)
            Button("Look up a flight") { showsFlightLookup = true }
            Button("Report") { showsReport = true }
            Button("Delete this test’s data", role: .destructive) { asksToDelete = true }
        } label: {
            Label("Test", systemImage: "ellipsis.circle")
        }
        .disabled(session.isBusy)
    }

    @ViewBuilder
    private var content: some View {
        switch session.state {
        case .starting:
            ProgressView("Starting Waypoint on this iPhone")
        case .deleting:
            ProgressView("Deleting this test’s data")
        case .open:
            if let web = session.web { PhoneBackendWebView(web: web).id(ObjectIdentifier(web)).ignoresSafeArea(edges: .bottom) }
        case .deleted:
            message("This test’s data is deleted.", button: "Start again")
        case .failed(let trouble):
            message(trouble.text, button: "Try again")
        }
    }

    private func message(_ text: String, button: String) -> some View {
        VStack(spacing: 20) {
            Text(text).multilineTextAlignment(.center)
            Button(button) { Task { await session.start() } }.buttonStyle(.borderedProminent).disabled(session.isBusy)
            Button("Report") { showsReport = true }
            if session.state != .deleted { Button("Delete this test’s data", role: .destructive) { asksToDelete = true }.disabled(session.isBusy) }
        }
        .padding(32)
    }
}

struct PhoneBackendWebView: UIViewRepresentable {
    let web: PhoneBackendWeb
    var fillsTheScreen = false

    func makeUIView(context: Context) -> UIView {
        if fillsTheScreen { web.view.scrollView.contentInsetAdjustmentBehavior = .never }
        return web.view
    }

    func updateUIView(_ view: UIView, context: Context) {}
}

struct PhoneBackendReportView: View {
    let text: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView { Text(text).font(.footnote.monospaced()).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding() }
                .navigationTitle("Report")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } }
                    ToolbarItemGroup(placement: .primaryAction) {
                        Button("Copy") { UIPasteboard.general.string = text }
                        ShareLink("Share", item: text)
                    }
                }
        }
    }
}
#endif
