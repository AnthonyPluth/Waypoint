#if MODEL_TEST
import SwiftUI
import UIKit

/// Shows the test in a window of its own above the app, so the app underneath starts and runs as it always does. Opened by the "Model test"
/// item of a long press on the app's icon, which only a test build's Info.plist has (`.github/workflows/ios-testflight.yml`).
@MainActor
enum ModelTestWindow {
    static let shortcut = "ModelTest"

    private(set) static var window: UIWindow?
    private static weak var before: UIWindow?

    /// A launch from the icon asks before the app has a window scene, so this waits for one.
    static func open() {
        Task {
            for _ in 0..<100 {
                if let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first {
                    show(in: scene)
                    return
                }
                try? await Task.sleep(for: .milliseconds(100))
            }
        }
    }

    static func show(in scene: UIWindowScene) {
        guard window == nil else { return }
        before = scene.windows.first(where: \.isKeyWindow)
        let shown = UIWindow(windowScene: scene)
        shown.windowLevel = .normal + 1
        shown.rootViewController = UIHostingController(rootView: ModelTestView(close: close))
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
}
#endif
