#if PHONE_BACKEND
import Foundation
import UIKit

@MainActor
final class PhoneBackendSaving {
    typealias Share = @MainActor (URL, UIView) async -> Bool

    nonisolated static let root = FileManager.default.temporaryDirectory.appendingPathComponent("PhoneBackendSaving", isDirectory: true)
    nonisolated static let chosenFiles = "WKFileUploadPanel-"

    private let phone: PhoneBackend
    private let share: Share
    private var isBusy = false

    init(phone: PhoneBackend, share: @escaping Share = PhoneBackendSaving.sheet) {
        self.phone = phone
        self.share = share
    }

    func save(lockedWith password: String, from view: UIView) async throws -> Bool {
        guard !isBusy else { return false }
        isBusy = true
        defer { isBusy = false }
        let file = try await Self.file(lockedWith: password, by: phone)
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        guard await share(file, view) else { return false }
        try? await phone.backupSaved()
        return true
    }

    nonisolated static func removeLeftovers(chosenFilesToo: Bool) {
        try? FileManager.default.removeItem(at: root)
        guard chosenFilesToo else { return }
        let temporary = root.deletingLastPathComponent()
        for name in (try? FileManager.default.contentsOfDirectory(atPath: temporary.path)) ?? [] where name.hasPrefix(chosenFiles) {
            try? FileManager.default.removeItem(at: temporary.appendingPathComponent(name))
        }
    }

    nonisolated static func name(_ given: String) -> String {
        let name = given.components(separatedBy: "/").last ?? ""
        return name.isEmpty || name.hasPrefix(".") ? "waypoint-backup.json.gz" : name
    }

    nonisolated private static func file(lockedWith password: String, by phone: PhoneBackend) async throws -> URL {
        let folder = PhoneBackendFolder(url: root.appendingPathComponent(UUID().uuidString, isDirectory: true))
        do {
            let backup = try await phone.backup(lockedWith: password)
            try folder.prepare()
            let file = folder.url.appendingPathComponent(name(backup.name))
            try backup.data.write(to: file, options: [.withoutOverwriting, .completeFileProtectionUnlessOpen])
            return file
        } catch {
            try? FileManager.default.removeItem(at: folder.url)
            throw error as? PhoneBackendTrouble ?? .backupWasNotSaved(PhoneBackendTraceback.withoutData(error))
        }
    }

    static func sheet(_ file: URL, from view: UIView) async -> Bool {
        var over = view.window?.rootViewController
        while let next = over?.presentedViewController { over = next }
        guard let over else { return false }
        let sheet = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        sheet.popoverPresentationController?.sourceView = view
        sheet.popoverPresentationController?.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 0, height: 0)
        sheet.popoverPresentationController?.permittedArrowDirections = []
        var saved: Bool?
        sheet.completionWithItemsHandler = { _, completed, _, _ in saved = saved == true || completed }
        over.present(sheet, animated: true)
        for _ in 0..<300 where sheet.presentingViewController == nil && saved == nil { try? await Task.sleep(nanoseconds: 100_000_000) }
        while sheet.presentingViewController != nil { try? await Task.sleep(nanoseconds: 100_000_000) }
        for _ in 0..<20 where saved == nil { try? await Task.sleep(nanoseconds: 100_000_000) }
        return saved ?? false
    }
}
#endif
