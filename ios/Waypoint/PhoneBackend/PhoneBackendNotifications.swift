#if PHONE_BACKEND
import Foundation
import UserNotifications

struct PhoneBackendNotifications: PhoneBackendNotifying {
    static let prefix = "on-this-iphone-"

    static func isOurs(_ identifier: String) -> Bool { identifier.hasPrefix(prefix) }

    func permission() async -> PhoneBackendPermission {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        return Self.permission(settings.authorizationStatus, showsThem: [settings.alertSetting, settings.lockScreenSetting, settings.notificationCenterSetting].contains(.enabled))
    }

    static func permission(_ status: UNAuthorizationStatus, showsThem: Bool) -> PhoneBackendPermission {
        switch status {
        case .notDetermined: return .unasked
        case .denied: return .denied
        default: return showsThem ? .allowed : .denied
        }
    }

    func ask() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
    }

    func waiting() async -> [PhoneBackendWaiting] {
        await UNUserNotificationCenter.current().pendingNotificationRequests().filter { Self.isOurs($0.identifier) }.map { request in
            PhoneBackendWaiting(
                id: String(request.identifier.dropFirst(Self.prefix.count)), title: request.content.title, body: request.content.body,
                marks: request.content.userInfo as? [String: String] ?? [:]
            )
        }
    }

    func waitingForOthers() async -> Int {
        await UNUserNotificationCenter.current().pendingNotificationRequests().filter { !Self.isOurs($0.identifier) }.count
    }

    func shownRefs() async -> Set<String> {
        Set(await UNUserNotificationCenter.current().deliveredNotifications().map(\.request).filter { Self.isOurs($0.identifier) }.compactMap { $0.content.userInfo["ref"] as? String })
    }

    func add(_ reminder: PhoneBackendReminder) async throws {
        try await UNUserNotificationCenter.current().add(Self.request(reminder))
    }

    func takeBack(_ ids: [String]) async {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: ids.map { Self.prefix + $0 })
    }

    func takeAllBack() async {
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: await center.pendingNotificationRequests().map(\.identifier).filter(Self.isOurs))
        center.removeDeliveredNotifications(withIdentifiers: await center.deliveredNotifications().map(\.request.identifier).filter(Self.isOurs))
    }

    static func request(_ reminder: PhoneBackendReminder, now: Date = Date(), calendar: Calendar = .current) -> UNNotificationRequest {
        let content = UNMutableNotificationContent()
        content.title = reminder.title
        content.body = reminder.body
        content.sound = .default
        content.userInfo = reminder.marks
        let parts = parts(reminder, now: now, calendar: calendar)
        return UNNotificationRequest(identifier: prefix + reminder.id, content: content, trigger: parts.map { UNCalendarNotificationTrigger(dateMatching: $0, repeats: false) })
    }

    static func parts(_ reminder: PhoneBackendReminder, now: Date, calendar: Calendar) -> DateComponents? {
        if reminder.isDue(at: now) { return nil }
        var gregorian = Calendar(identifier: .gregorian)
        if let numbers = reminder.local.map({ $0.split { !$0.isNumber }.compactMap { Int($0) } }) {
            guard numbers.count == 5 else { return nil }
            var parts = DateComponents(year: numbers[0], month: numbers[1], day: numbers[2], hour: numbers[3], minute: numbers[4])
            if calendar.identifier != .gregorian { parts.calendar = gregorian }
            return parts
        }
        gregorian.timeZone = .gmt
        var parts = gregorian.dateComponents([.year, .month, .day, .hour, .minute, .second], from: Date(timeIntervalSince1970: reminder.comes))
        parts.calendar = gregorian
        parts.timeZone = gregorian.timeZone
        return parts
    }
}
#endif
