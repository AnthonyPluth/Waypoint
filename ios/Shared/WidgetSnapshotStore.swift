import Foundation

/// The file the app writes and the widget extension reads, in the App Group container. It is `.complete` file protected, as the saved trips
/// are: with the phone locked iOS refuses to read it and the widget says so instead of showing a flight. It is deleted by every purge
/// (sign-out, saving off, a changed server, a rejected sign-in) because the app's refresh clears it whenever there are no saved trips.
struct WidgetSnapshotStore {
    enum Reading: Equatable {
        case snapshot(WidgetSnapshot)
        /// No file: nothing saved, signed out or saving off.
        case empty
        /// The file is there but iOS won't read it now (protected data is unavailable).
        case locked
        case unreadable
    }

    static let fileName = "next-flights.json"

    /// The App Group's name, read from the `WaypointAppGroup` Info.plist key both targets carry (`group.` + the bundle id).
    static var appGroupIdentifier: String? {
        Bundle.main.object(forInfoDictionaryKey: "WaypointAppGroup") as? String
    }

    /// nil when the App Group isn't available: then nothing is written and every read is `.empty`.
    let directory: URL?

    init(directory: URL?) {
        self.directory = directory
    }

    static func appGroup() -> WidgetSnapshotStore {
        let container = appGroupIdentifier.flatMap { FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: $0) }
        return WidgetSnapshotStore(directory: container)
    }

    private var file: URL? { directory?.appendingPathComponent(Self.fileName) }

    func write(_ snapshot: WidgetSnapshot) throws {
        guard let file, let data = try? JSONEncoder().encode(snapshot) else { return }
        try data.write(to: file, options: [.atomic, .completeFileProtection])
    }

    func read() -> Reading {
        guard let file, FileManager.default.fileExists(atPath: file.path) else { return .empty }
        let data: Data
        do {
            data = try Data(contentsOf: file)
        } catch {
            return Self.refusesToRead(error as NSError) ? .locked : .unreadable
        }
        guard let snapshot = try? JSONDecoder().decode(WidgetSnapshot.self, from: data),
              snapshot.version == WidgetSnapshot.currentVersion else { return .unreadable }
        return .snapshot(snapshot)
    }

    /// Removing works while the phone is locked, so a purge never has to wait for an unlock.
    func clear() {
        guard let file else { return }
        try? FileManager.default.removeItem(at: file)
    }

    /// Whether iOS refused the read because the phone is locked, as `OfflineStore` tells it.
    static func refusesToRead(_ error: NSError) -> Bool {
        if error.domain == NSCocoaErrorDomain, error.code == NSFileReadNoPermissionError { return true }
        let underneath = error.userInfo[NSUnderlyingErrorKey] as? NSError
        let refused = [Int(EPERM), Int(EACCES)]
        if error.domain == NSPOSIXErrorDomain { return refused.contains(error.code) }
        if let underneath, underneath.domain == NSPOSIXErrorDomain { return refused.contains(underneath.code) }
        return false
    }
}
