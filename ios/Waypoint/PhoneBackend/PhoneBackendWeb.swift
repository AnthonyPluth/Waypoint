#if PHONE_BACKEND
import Foundation
import UIKit
import WebKit

@MainActor
final class PhoneBackendWeb: NSObject, WKNavigationDelegate, WKUIDelegate {
    static let outside: Set<String> = ["https", "http", "mailto", "tel", "maps"]

    let view: WKWebView
    private let openOutside: @MainActor (URL) -> Void
    private let inbox: PhoneBackendInbox?
    private var failure: String?

    init(phone: PhoneBackend, inbox: PhoneBackendInbox? = nil, reminders: PhoneBackendReminders? = nil, openOutside: @escaping @MainActor (URL) -> Void = { UIApplication.shared.open($0) },
         share: @escaping PhoneBackendSaving.Share = PhoneBackendSaving.sheet, tell: @escaping @MainActor (PhoneBackendTrouble) -> Void = { _ in }) {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let pages = inbox.map { inbox in PhoneBackendPages { request in try await inbox.answer(request) { try await phone.handle($0) } } }
        (pages ?? PhoneBackendPages(backend: phone)).serve(in: configuration)
        PhoneBackendBridge(inbox: inbox, saving: PhoneBackendSaving(phone: phone, share: share), reminders: reminders, tell: tell).serve(in: configuration)
        if let reminders { phone.changed = { reminders.changed() } }
        view = WKWebView(frame: .zero, configuration: configuration)
        self.openOutside = openOutside
        self.inbox = inbox
        super.init()
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsBackForwardNavigationGestures = true
        view.allowsLinkPreview = false
    }

    func open(within seconds: Double = 60) async throws {
        failure = nil
        view.load(URLRequest(url: PhoneBackendAddress.home))
        let end = Date().addingTimeInterval(seconds)
        while failure == nil, Date() < end {
            if await showsSomething() { return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        throw PhoneBackendTrouble.pageDidNotOpen(failure ?? "nothing on it after \(Int(seconds)) s")
    }

    func stopOpening() { failure = "closed" }

    func reload() { view.reload() }

    private func showsSomething() async -> Bool {
        let script = "return location.protocol === '\(PhoneBackendAddress.scheme):' && document.body !== null && document.body.innerText.trim() !== '';"
        return (try? await view.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .defaultClient)) as? Bool == true
    }

    func policy(for url: URL?, isLink: Bool, isDownload: Bool) -> WKNavigationActionPolicy {
        guard let url, let scheme = url.scheme?.lowercased() else { return .cancel }
        if scheme == PhoneBackendAddress.scheme { return url.host == PhoneBackendAddress.host && !isDownload ? .allow : .cancel }
        if url.absoluteString == "about:blank" { return .allow }
        if isLink, Self.outside.contains(scheme) { openOutside(url) }
        return .cancel
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        policy(for: action.request.url, isLink: action.navigationType == .linkActivated || action.targetFrame == nil, isDownload: action.shouldPerformDownload)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: any Error) {
        failure = PhoneBackendTraceback.withoutData(error)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        guard let inbox else { return }
        Task { await inbox.pageIsNew() }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.load(URLRequest(url: PhoneBackendAddress.home)) }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? { nil }
}
#endif
