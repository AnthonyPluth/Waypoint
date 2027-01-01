#if PHONE_BACKEND
import SwiftUI

/// Looks for shared items when Waypoint without a server opens and each time it comes to the front.
struct PhoneBackendInboxAtTheFront: ViewModifier {
    let session: PhoneBackendSession
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .onAppear { Task { await session.lookForSharedItems() } }
            .onChange(of: scenePhase) { phase in if phase == .active { Task { await session.lookForSharedItems() } } }
    }
}

extension PhoneBackendSession {
    /// A page that is still opening asks by itself.
    func lookForSharedItems(in inbox: PhoneBackendInbox = .app) async {
        await inbox.front()
        web?.tellOfTheInbox()
    }
}

extension PhoneBackendWeb {
    /// The page then asks for the next item, unless it shows an email that isn't decided yet: it asks when the person leaves that one.
    func tellOfTheInbox() { view.evaluateJavaScript("window.dispatchEvent(new Event('waypointwaiting'));", completionHandler: nil) }
}
#endif
