#if PHONE_BACKEND
import Foundation
import UIKit
import WebKit

@MainActor
struct PhoneBackendRemindersInThePage {
    let reminders: PhoneBackendReminders?
    var openSettings: @MainActor () -> Void = PhoneBackendRemindersInThePage.settings

    func answer(_ asked: String) async -> [String: Any]? {
        guard let reminders else { return ["version": PhoneBackendHandover.version, "permission": NSNull()] }
        switch asked {
        case "state": break
        case "allow": await reminders.ask()
        case "settings": openSettings()
        default: return nil
        }
        let isSet = await reminders.refresh()
        return ["version": PhoneBackendHandover.version, "permission": await reminders.permission().rawValue, "set": isSet]
    }

    static func settings() {
        guard let url = URL(string: UIApplication.openNotificationSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }
}

extension PhoneBackendSession {
    func returned() { reminders?.changed() }

    func showTappedPage() {
        guard reminders != nil, state == .open, !isBusy, let web, let page = PhoneBackendReminderTap.page.take() else { return }
        web.show(page)
    }
}

extension PhoneBackendWeb {
    func show(_ page: String) {
        guard let script = PendingPage.script(for: page) else { return }
        view.evaluateJavaScript(script, completionHandler: nil)
    }
}

enum PhoneBackendReminderTap {
    static let page = PendingPage()

    static func isOurs(_ identifier: String) -> Bool { PhoneBackendNotifications.isOurs(identifier) }

    static func open(identifier: String, userInfo: [AnyHashable: Any]) {
        guard isOurs(identifier), PhoneBackendUse.isWithoutServer else { return }
        page.hold(userInfo["page"] as? String)
        Task { @MainActor in
            PhoneBackendWindow.close()
            PhoneBackendSession.app.showTappedPage()
        }
    }
}
#endif
