import UIKit

/// The Home Screen quick action on the app's icon ("Parking code", `UIApplicationShortcutItems` in `Info.plist`). It does what the
/// parking Siri action does: finds the current or next parking booking in the saved trips, then opens the app at its code. It reads only
/// the saved trips, makes no request, and never holds, shows or says a code.
enum ParkingQuickAction {
    static let type = "ParkingCode"

    /// True when `type` is this action's, whether or not a booking was found (with none, the app just opens).
    @discardableResult
    static func handle(type: String, service: TripAnswerService = IntentRuntime.service) async -> Bool {
        guard type == Self.type else { return false }
        await ParkingOpener.open(await service.answer(.parking))
        return true
    }
}

final class WaypointAppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting connectingSceneSession: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: nil, sessionRole: connectingSceneSession.role)
        configuration.delegateClass = WaypointSceneDelegate.self
        return configuration
    }
}

final class WaypointSceneDelegate: NSObject, UIWindowSceneDelegate {
    /// A launch from the quick action brings the item here, before the app has shown anything.
    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let item = connectionOptions.shortcutItem else { return }
        run(item)
    }

    /// The app was already running.
    func windowScene(_ windowScene: UIWindowScene, performActionFor shortcutItem: UIApplicationShortcutItem,
                     completionHandler: @escaping (Bool) -> Void) {
        run(shortcutItem)
        completionHandler(shortcutItem.type == ParkingQuickAction.type)
    }

    private func run(_ item: UIApplicationShortcutItem) {
        let type = item.type
        #if MODEL_TEST
        if type == ModelTestWindow.shortcut { return ModelTestWindow.open() }
        #endif
        #if PHONE_BACKEND
        if type == PhoneBackendWindow.shortcut { return PhoneBackendWindow.open() }
        #endif
        Task { await ParkingQuickAction.handle(type: type) }
    }
}
