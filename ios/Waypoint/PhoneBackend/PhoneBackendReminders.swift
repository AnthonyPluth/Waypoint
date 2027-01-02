#if PHONE_BACKEND
import Foundation

struct PhoneBackendReminder: Decodable, Equatable, Sendable {
    let id: String
    let ref: String
    let title: String
    let body: String
    let page: String
    let comes: Double
    var local: String?

    var marks: [String: String] { ["ref": ref, "page": page, "time": local ?? String(comes)] }

    func isDue(at now: Date) -> Bool { local == nil && comes <= now.timeIntervalSince1970 }
}

struct PhoneBackendWaiting: Equatable, Sendable {
    let id: String
    let title: String
    let body: String
    let marks: [String: String]

    func isStill(_ reminder: PhoneBackendReminder) -> Bool {
        id == reminder.id && title == reminder.title && body == reminder.body && marks == reminder.marks
    }
}

enum PhoneBackendPermission: String, Sendable {
    case allowed
    case denied
    case unasked
}

protocol PhoneBackendNotifying: Sendable {
    func permission() async -> PhoneBackendPermission
    func ask() async
    func waiting() async -> [PhoneBackendWaiting]
    func waitingForOthers() async -> Int
    func shownRefs() async -> Set<String>
    func add(_ reminder: PhoneBackendReminder) async throws
    func takeBack(_ ids: [String]) async
    func takeAllBack() async
}

@MainActor
final class PhoneBackendReminders {
    typealias Plan = @Sendable (_ clock: String, _ waiting: [String], _ room: Int) async throws -> [PhoneBackendReminder]
    typealias Handed = @Sendable (_ clock: String, _ handed: [String: Double]) async throws -> Void

    static let app = PhoneBackendReminders(
        notifications: PhoneBackendNotifications(),
        plan: { try await PhoneBackend.shared.comingReminders(at: $0, waiting: $1, room: $2) },
        handed: { try await PhoneBackend.shared.remindersHanded(at: $0, $1) }
    )
    nonisolated static let iPhoneKeeps = 64

    private let notifications: any PhoneBackendNotifying
    private let plan: Plan
    private let handed: Handed
    private let now: @Sendable () -> Date
    private var isOpen = false
    private var isWanted = false
    private var isLeaving = false
    private var wasOpened = false
    private var work: Task<Bool, Never>?

    init(notifications: any PhoneBackendNotifying, plan: @escaping Plan, handed: @escaping Handed, now: @escaping @Sendable () -> Date = { Date() }) {
        self.notifications = notifications
        self.plan = plan
        self.handed = handed
        self.now = now
    }

    func open() {
        isOpen = true
        wasOpened = true
        changed()
    }

    func changed() {
        guard isOpen else { return }
        isWanted = true
        _ = running()
    }

    func refresh() async -> Bool {
        guard isOpen else { return false }
        isWanted = true
        return await running().value
    }

    @discardableResult
    func leave() -> Task<Bool, Never> {
        isOpen = false
        isLeaving = true
        return running()
    }

    func permission() async -> PhoneBackendPermission { await notifications.permission() }

    func ask() async { await notifications.ask() }

    private func running() -> Task<Bool, Never> {
        if let work { return work }
        let started = Task {
            var isDone = false
            while isLeaving || isWanted {
                if isLeaving {
                    isLeaving = false
                    await takeAllBack()
                } else {
                    isWanted = false
                    isDone = await handOver()
                }
            }
            work = nil
            return isDone
        }
        work = started
        return started
    }

    private func takeAllBack() async {
        await notifications.takeAllBack()
        if wasOpened { try? await handed(Self.clock(now()), [:]) }
    }

    private func handOver() async -> Bool {
        guard isOpen else { return false }
        let moment = now()
        let clock = Self.clock(moment)
        let waiting = await notifications.waiting()
        do {
            let isAllowed = await notifications.permission() == .allowed
            let room = Self.iPhoneKeeps - (await notifications.waitingForOthers())
            let coming = isAllowed ? try await plan(clock, waiting.compactMap { $0.marks["ref"] }, room) : []
            guard isOpen else { return false }
            let ids = Set(coming.map(\.id))
            await notifications.takeBack(waiting.map(\.id).filter { !ids.contains($0) })
            let shown = await notifications.shownRefs()
            var kept: [String: Double] = [:]
            for reminder in coming {
                let isThere = waiting.contains { $0.isStill(reminder) } || (reminder.isDue(at: moment) && shown.contains(reminder.ref))
                if !isThere {
                    guard isOpen, (try? await notifications.add(reminder)) != nil else { continue }
                }
                kept[reminder.ref] = reminder.comes
            }
            try await handed(clock, kept)
            return kept.count == coming.count
        } catch {
            return false
        }
    }

    nonisolated static func clock(_ moment: Date, in zone: TimeZone = .autoupdatingCurrent) -> String {
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime]
        format.timeZone = zone
        return format.string(from: moment)
    }
}
#endif
