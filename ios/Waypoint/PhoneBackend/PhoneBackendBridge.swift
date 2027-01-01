#if PHONE_BACKEND
import Foundation
import WebKit

/// How the page in the phone's own web view asks for the email that waits for it. A server's page is never in that web view, and is refused if it were.
@MainActor
final class PhoneBackendBridge: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "waypointPhone"

    private let handover: PhoneBackendHandover

    init(handover: PhoneBackendHandover = .shared) { self.handover = handover }

    func serve(in configuration: WKWebViewConfiguration) {
        configuration.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: Self.name)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) async -> (Any?, String?) {
        let origin = message.frameInfo.securityOrigin
        guard let reply = try? handover.answer(message.body, scheme: origin.`protocol`, host: origin.host, isMainFrame: message.frameInfo.isMainFrame) else {
            return (nil, "Nothing is shared here.")
        }
        return (reply, nil)
    }
}

extension PhoneBackendWeb {
    /// Tells the page that an email waits. A page that is still opening asks by itself.
    func tellOfAnEmail() { view.evaluateJavaScript("window.dispatchEvent(new Event('waypointshare'));", completionHandler: nil) }
}
#endif
