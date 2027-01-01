#if PHONE_BACKEND
import Foundation

struct PhoneBackendFolder: Equatable, Sendable {
    static let app = PhoneBackendFolder(url: URL.applicationSupportDirectory.appendingPathComponent("OnThisIPhone", isDirectory: true))
    static let test = PhoneBackendFolder(url: URL.applicationSupportDirectory.appendingPathComponent("PhoneBackendTest", isDirectory: true))
    static let protection = FileProtectionType.completeUnlessOpen

    let url: URL

    var hasData: Bool {
        guard FileManager.default.fileExists(atPath: url.path) else { return false }
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: url.path) else { return true }
        return !names.isEmpty
    }

    func prepare() throws {
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        try FileManager.default.setAttributes([.protectionKey: Self.protection], ofItemAtPath: url.path)
        var folder = url
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try folder.setResourceValues(values)
    }

    func protectFiles() throws {
        for name in try FileManager.default.contentsOfDirectory(atPath: url.path) {
            do {
                try FileManager.default.setAttributes([.protectionKey: Self.protection], ofItemAtPath: url.appendingPathComponent(name).path)
            } catch CocoaError.fileNoSuchFile, CocoaError.fileReadNoSuchFile {
                continue
            }
        }
    }

    func remove() throws {
        guard FileManager.default.fileExists(atPath: url.path) else { return }
        try FileManager.default.removeItem(at: url)
    }
}
#endif
