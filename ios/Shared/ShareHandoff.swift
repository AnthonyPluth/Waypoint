import Foundation

/// What the share extension hands to the app: one thing the person shared, written into the App Group folder the two share and nowhere else.
/// Compiled into both targets. It holds no sign-in, no server address and no token (the extension has none to hold): the app sends it with its own.
struct SharedItem: Codable, Equatable {
    enum Kind: String, Codable {
        case text, url, file
    }

    let id: String
    let kind: Kind
    var text: String?
    var url: String?
    var name: String?
    let created: Date
}

enum ShareLimits {
    static let text = 200_000
    static let link = 2_000
    static let file = 600_000
    static let items = 20
    static let keptFor: TimeInterval = 7 * 24 * 3600
    static let fileTypes: Set<String> = ["eml", "ics", "txt", "text", "html", "htm"]

    static func supports(fileNamed name: String) -> Bool {
        fileTypes.contains((name as NSString).pathExtension.lowercased())
    }
}

enum ShareGroup {
    static let infoKey = "WaypointAppGroup"

    /// The App Group's name, from the `WaypointAppGroup` key both targets' Info.plist carry (`group.` and the app's bundle identifier).
    static func identifier(_ bundle: Bundle = .main) -> String? {
        guard let name = bundle.object(forInfoDictionaryKey: infoKey) as? String, name.hasPrefix("group."), !name.contains("$(") else { return nil }
        return name
    }

    static func inboxDirectory(_ bundle: Bundle = .main, fileManager: FileManager = .default) -> URL? {
        identifier(bundle).flatMap { fileManager.containerURL(forSecurityApplicationGroupIdentifier: $0) }?.appendingPathComponent("SharedInbox", isDirectory: true)
    }
}

enum ShareError: Error, Equatable {
    case nothingToShare
    case tooLarge
    case unsupportedFile
    case full
    case noInbox
}

/// A folder of shared items, one `<id>.json` each, and `<id>.bin` for a file's bytes. The extension adds; the app reads, sends and removes.
struct ShareInbox {
    let directory: URL
    var now: () -> Date = { Date() }
    private let fileManager = FileManager.default

    init(directory: URL, now: @escaping () -> Date = { Date() }) {
        self.directory = directory
        self.now = now
    }

    static var live: ShareInbox? { ShareGroup.inboxDirectory().map { ShareInbox(directory: $0) } }

    private func json(_ id: String) -> URL { directory.appendingPathComponent(id + ".json") }
    private func bytes(_ id: String) -> URL { directory.appendingPathComponent(id + ".bin") }

    func add(kind: SharedItem.Kind, text: String? = nil, url: String? = nil, name: String? = nil, file: Data? = nil) throws -> SharedItem {
        let text = text.flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
        let link = url.flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
        switch kind {
        case .text, .url:
            guard text != nil || link != nil else { throw ShareError.nothingToShare }
        case .file:
            guard let file, !file.isEmpty else { throw ShareError.nothingToShare }
            guard file.count <= ShareLimits.file else { throw ShareError.tooLarge }
            guard let name, ShareLimits.supports(fileNamed: name) else { throw ShareError.unsupportedFile }
        }
        if (text?.count ?? 0) > ShareLimits.text { throw ShareError.tooLarge }
        try fileManager.createDirectory(at: directory, withIntermediateDirectories: true,
                                        attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication])
        if pending().count >= ShareLimits.items { throw ShareError.full }
        let item = SharedItem(id: UUID().uuidString, kind: kind, text: text, url: link.map { String($0.prefix(ShareLimits.link)) },
                              name: name.map { String($0.prefix(255)) }, created: now())
        if let file { try file.write(to: bytes(item.id), options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication]) }
        try JSONEncoder().encode(item).write(to: json(item.id), options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #if PHONE_BACKEND
        if staysOnThePhone { [bytes(item.id), json(item.id)].forEach(protect) }
        #endif
        return item
    }

    #if PHONE_BACKEND
    /// Whether Waypoint is used without a server: the app then keeps this folder out of backups, which is also how the extension knows.
    var staysOnThePhone: Bool { (try? URL(fileURLWithPath: directory.path).resourceValues(forKeys: [.isExcludedFromBackupKey]))?.isExcludedFromBackup == true }

    /// Keeps the folder out of iCloud and computer backups, and what is in it readable only while the iPhone is unlocked. `clear` ends that with the folder.
    func stayOnThePhone() throws {
        try fileManager.createDirectory(at: directory, withIntermediateDirectories: true)
        var folder = directory
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try folder.setResourceValues(values)
        protect(directory)
        try fileManager.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).forEach(protect)
    }

    private func protect(_ place: URL) { try? fileManager.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: place.path) }

    /// Such a file can't be read while the iPhone is locked. That doesn't make it a broken one.
    private func isLocked(_ id: String) -> Bool { staysOnThePhone && fileManager.fileExists(atPath: json(id).path) && (try? Data(contentsOf: json(id))) == nil }
    #endif

    /// Items waiting, oldest first. Ones kept past `ShareLimits.keptFor` or whose file is gone are deleted here.
    func pending() -> [SharedItem] {
        guard let names = try? fileManager.contentsOfDirectory(atPath: directory.path) else { return [] }
        var found: [SharedItem] = []
        for name in names where name.hasSuffix(".json") {
            let id = String(name.dropLast(5))
            #if PHONE_BACKEND
            if isLocked(id) { continue }
            #endif
            guard let data = try? Data(contentsOf: json(id)), let item = try? JSONDecoder().decode(SharedItem.self, from: data) else {
                remove(id)
                continue
            }
            let expired = now().timeIntervalSince(item.created) > ShareLimits.keptFor
            let lostFile = item.kind == .file && !fileManager.fileExists(atPath: bytes(id).path)
            if expired || lostFile {
                remove(id)
            } else {
                found.append(item)
            }
        }
        return found.sorted { ($0.created, $0.id) < ($1.created, $1.id) }
    }

    /// Deletes the items kept past `ShareLimits.keptFor` and says how many, so the person can be told they were never sent.
    func removeExpired() -> Int {
        guard let names = try? fileManager.contentsOfDirectory(atPath: directory.path) else { return 0 }
        var gone = 0
        for name in names where name.hasSuffix(".json") {
            let id = String(name.dropLast(5))
            guard let data = try? Data(contentsOf: json(id)), let item = try? JSONDecoder().decode(SharedItem.self, from: data),
                  now().timeIntervalSince(item.created) > ShareLimits.keptFor else { continue }
            remove(id)
            gone += 1
        }
        return gone
    }

    func file(for item: SharedItem) -> Data? {
        try? Data(contentsOf: bytes(item.id))
    }

    func remove(_ id: String) {
        try? fileManager.removeItem(at: json(id))
        try? fileManager.removeItem(at: bytes(id))
    }

    func clear() {
        try? fileManager.removeItem(at: directory)
    }
}

/// Which of a shared thing's representations to take: a file first (Files, and Mail's attached messages), then a web address, then text.
enum ShareChoice: Equatable {
    case file(String)
    case url(String)
    case text(String)

    static let fileType = "public.file-url"
    static let urlType = "public.url"
    static let textTypes = ["public.plain-text", "public.text", "public.utf8-plain-text"]

    static func of(_ typeIdentifiers: [String]) -> ShareChoice? {
        if typeIdentifiers.contains(fileType) { return .file(fileType) }
        if typeIdentifiers.contains(urlType) { return .url(urlType) }
        if let text = textTypes.first(where: typeIdentifiers.contains) { return .text(text) }
        return nil
    }
}

enum ShareMessages {
    static func text(for error: ShareError) -> String {
        switch error {
        case .nothingToShare: return "Waypoint couldn’t read that. Share some text, a web address, or an email, calendar, web page or text file."
        case .tooLarge: return "That is too large to share to Waypoint."
        case .unsupportedFile: return "Waypoint can read an email (.eml), a calendar file (.ics), a web page (.html) or a text file (.txt)."
        case .full: return "Waypoint still has shared items to send. Open Waypoint, then share again."
        case .noInbox: return "Open Waypoint once, then share again."
        }
    }
}
