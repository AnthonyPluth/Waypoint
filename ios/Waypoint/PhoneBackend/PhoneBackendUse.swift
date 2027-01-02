#if PHONE_BACKEND
import Combine
import Foundation

@MainActor
enum PhoneBackendUse {
    nonisolated static var isWithoutServer: Bool { PhoneBackendChoice.app.isMade }

    static let changes = PassthroughSubject<Void, Never>()

    static func begin() throws {
        do { try PhoneBackendChoice.app.make() } catch { throw PhoneBackendTrouble.choiceWasNotKept(error) }
        changes.send()
    }

    static func end() throws {
        do { try PhoneBackendChoice.app.undo() } catch { throw PhoneBackendTrouble.choiceWasNotUndone(error) }
        changes.send()
    }
}

struct PhoneBackendChoice: Sendable {
    static let app = PhoneBackendChoice(file: URL.applicationSupportDirectory.appendingPathComponent("OnThisIPhone.chosen"), left: { Task { @MainActor in PhoneBackendReminders.app.leave() } })

    let file: URL
    var left: @Sendable () -> Void = {}

    var isMade: Bool { access(file.path, F_OK) == 0 || errno != ENOENT }

    func make() throws {
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data().write(to: file, options: .noFileProtection)
        do {
            var file = file
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try file.setResourceValues(values)
        } catch {
            try? undo()
            throw error
        }
    }

    func undo() throws {
        guard isMade else { return }
        try FileManager.default.removeItem(at: file)
        left()
    }

    func opens(savedServer: Bool) -> Bool {
        guard savedServer else { return isMade }
        try? undo()
        return false
    }
}
#endif
