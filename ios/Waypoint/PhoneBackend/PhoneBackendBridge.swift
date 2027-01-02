#if PHONE_BACKEND
import Foundation
import WebKit

/// How the page in the phone's own web view asks for the email that waits for it, to save a backup, and about the reminders. A server's page is never in that web view, and is refused if it were.
@MainActor
final class PhoneBackendBridge: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "waypointPhone"

    private let handover: PhoneBackendHandover
    private let inbox: PhoneBackendInbox?
    private let saving: PhoneBackendSaving?
    private let reminders: PhoneBackendReminders?
    private let tell: @MainActor (PhoneBackendTrouble) -> Void

    init(handover: PhoneBackendHandover = .shared, inbox: PhoneBackendInbox? = nil, saving: PhoneBackendSaving? = nil, reminders: PhoneBackendReminders? = nil,
         tell: @escaping @MainActor (PhoneBackendTrouble) -> Void = { _ in }) {
        self.handover = handover
        self.inbox = inbox
        self.saving = saving
        self.reminders = reminders
        self.tell = tell
    }

    func serve(in configuration: WKWebViewConfiguration) {
        configuration.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: Self.name)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) async -> (Any?, String?) {
        let origin = message.frameInfo.securityOrigin
        if let request = message.body as? [String: Any], request["type"] as? String == "saveBackup" {
            guard PhoneBackendHandover.isItsPage(scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame),
                  let password = request["password"] as? String, let saving, let view = message.webView else {
                return (nil, "A backup can’t be saved here.")
            }
            return await save(with: saving, lockedWith: password, from: view)
        }
        if let request = message.body as? [String: Any], request["type"] as? String == "reminders" {
            guard PhoneBackendHandover.isItsPage(scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame),
                  let asked = request["ask"] as? String, let reply = await PhoneBackendRemindersInThePage(reminders: reminders).answer(asked) else {
                return (nil, "Reminders can’t be set here.")
            }
            return (reply, nil)
        }
        guard var reply = try? handover.answer(message.body, scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame) else {
            return (nil, "Nothing is shared here.")
        }
        if reply["share"] is NSNull, let email = await inbox?.next() { reply["share"] = PhoneBackendHandover.fields(email) }
        return (reply, nil)
    }

    private func save(with saving: PhoneBackendSaving, lockedWith password: String, from view: WKWebView) async -> (Any?, String?) {
        do {
            return (["version": PhoneBackendHandover.version, "saved": try await saving.save(lockedWith: password, from: view)], nil)
        } catch {
            let trouble = error as? PhoneBackendTrouble ?? .backupWasNotSaved(PhoneBackendTraceback.withoutData(error))
            tell(trouble)
            return (nil, trouble.text)
        }
    }
}

extension PhoneBackendWeb {
    /// Tells the page that an email waits. A page that is still opening asks by itself.
    func tellOfAnEmail() { view.evaluateJavaScript("window.dispatchEvent(new Event('waypointshare'));", completionHandler: nil) }
}
#endif
