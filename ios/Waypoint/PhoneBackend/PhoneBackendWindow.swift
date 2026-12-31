#if PHONE_BACKEND
import SwiftUI
import UIKit

@MainActor
enum PhoneBackendWindow {
    static let shortcut = "PhoneBackend"

    private(set) static var window: UIWindow?
    private static weak var before: UIWindow?

    static func open() {
        Task {
            for _ in 0..<100 {
                if let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first {
                    show(in: scene)
                    return
                }
                try? await Task.sleep(nanoseconds: 100_000_000)
            }
        }
    }

    static func show(in scene: UIWindowScene, session: PhoneBackendSession? = nil) {
        guard window == nil else { return }
        before = scene.windows.first(where: \.isKeyWindow)
        let shown = UIWindow(windowScene: scene)
        shown.windowLevel = .normal + 1
        shown.rootViewController = session == nil && PhoneBackendUse.isWithoutServer ? wayOut() : test(session ?? .shared)
        window = shown
        shown.makeKeyAndVisible()
    }

    static func close() {
        guard let shown = window else { return }
        let app = before ?? shown.windowScene?.windows.first { $0 !== shown && !$0.isHidden }
        window = nil
        shown.isHidden = true
        shown.rootViewController = nil
        app?.makeKey()
    }

    private static func test(_ session: PhoneBackendSession) -> UIViewController {
        UIHostingController(rootView: PhoneBackendView(session: session) {
            session.leave()
            close()
        })
    }

    private static func wayOut() -> UIViewController {
        UIHostingController(rootView: PhoneBackendWayOutView(session: .app) { close() })
    }
}
#endif
