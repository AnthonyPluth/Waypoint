#if PHONE_BACKEND
import Foundation

/// What the share extension left, for the page's confirm screen while Waypoint is used without a server: one at a time, the oldest first. An item stays in the
/// extension's folder until the backend has answered for it, so one that was interrupted is read again, under the same id. With a server `ShareDelivery` has them.
actor PhoneBackendInbox {
    static let app = PhoneBackendInbox(telling: { await LiveShareTelling.tell($0) })

    private let isWithoutServer: @Sendable () -> Bool
    private let inbox: @Sendable () -> ShareInbox?
    private let telling: @Sendable (String) async -> Void
    /// How long a file without a record is left alone: the extension writes an email's file just before its record.
    private let patience: Duration
    private var noServerIsSaved: @Sendable () async -> Bool
    private var given: Set<String> = []
    private var onItsWay: String?
    private var reading: Set<String> = []
    private var triedSinceTheFront: Set<String> = []
    private var answered: Set<String> = []

    init(isWithoutServer: @escaping @Sendable () -> Bool = { PhoneBackendUse.isWithoutServer }, noServerIsSaved: @escaping @Sendable () async -> Bool = { false },
         inbox: @escaping @Sendable () -> ShareInbox? = { ShareInbox.live }, telling: @escaping @Sendable (String) async -> Void = { _ in }, patience: Duration = .seconds(60)) {
        self.isWithoutServer = isWithoutServer
        self.noServerIsSaved = noServerIsSaved
        self.inbox = inbox
        self.telling = telling
        self.patience = patience
    }

    /// The app says how to ask whether a server is saved. Until then nothing is taken, and nor is it when the iPhone can't say.
    func use(noServerIsSaved: @escaping @Sendable () async -> Bool) { self.noServerIsSaved = noServerIsSaved }

    private func usable() async -> ShareInbox? {
        guard isWithoutServer(), await noServerIsSaved(), isWithoutServer() else { return nil }
        return inbox()
    }

    /// The app opened or came to the front: what could not be read before may be tried again.
    func front() async {
        triedSinceTheFront = []
        guard let inbox = await usable() else { return }
        try? inbox.stayOnThePhone()
        let leftovers = Self.leftovers(in: inbox)
        guard !leftovers.isEmpty else { return }
        Task {
            try? await Task.sleep(for: patience)
            await removeLeftovers(leftovers)
        }
    }

    private func removeLeftovers(_ seen: Set<String>) async {
        guard let inbox = await usable() else { return }
        for name in seen.intersection(Self.leftovers(in: inbox)) { try? FileManager.default.removeItem(at: inbox.directory.appendingPathComponent(name)) }
    }

    /// A new page knows nothing of an item that the last one was given and never sent.
    func pageIsNew() { onItsWay = nil }

    /// The oldest item, once: none while another is on its way or being read.
    func next() async -> PhoneBackendEmail? {
        guard let inbox = await usable(), onItsWay == nil, reading.isEmpty else { return nil }
        let expired = inbox.removeExpired(), before = Self.ids(in: inbox)
        let waiting = inbox.pending()
        let broken = before.subtracting(Self.ids(in: inbox)).count
        let email = waiting.first { !answered.contains($0.id) && !triedSinceTheFront.contains($0.id) }.flatMap { Self.email($0, in: inbox) }
        if let email {
            given.insert(email.item.id)
            onItsWay = email.item.id
        }
        if let message = Self.message(broken: broken, expired: expired) { await telling(message) }
        return email
    }

    /// Passes a request on to the backend, and deletes the item it shares as soon as that is answered for good.
    nonisolated func answer(_ request: PhoneBackendRequest, by answering: PhoneBackendReadEmail.Answering) async throws -> PhoneBackendAnswer {
        guard request.method == "POST", request.target == PhoneBackendEmail.target, let id = Self.id(in: request.body), await begins(id) else { return try await answering(request) }
        do {
            let answer = try await answering(request)
            await ends(id, ShareRequest.answer(status: answer.status))
            return answer
        } catch {
            await ends(id, .later)
            throw error
        }
    }

    private func begins(_ id: String) -> Bool {
        guard given.contains(id) else { return false }
        if onItsWay == id { onItsWay = nil }
        reading.insert(id)
        return true
    }

    private func ends(_ id: String, _ answer: ShareAnswer) {
        reading.remove(id)
        switch answer {
        case .accepted, .refused:
            answered.insert(id)
            inbox()?.remove(id)
        case .later, .signedOut:
            triedSinceTheFront.insert(id)
        }
    }

    /// Nil when its file can't be read now, which is no reason to delete it.
    private static func email(_ item: SharedItem, in inbox: ShareInbox) -> PhoneBackendEmail? {
        let email = PhoneBackendEmail(item: item, file: item.kind == .file ? inbox.file(for: item) : nil)
        return email.request == nil ? nil : email
    }

    private static func id(in body: Data) -> String? { ((try? JSONSerialization.jsonObject(with: body)) as? [String: Any])?["id"] as? String }

    private static func names(in inbox: ShareInbox) -> [String] { (try? FileManager.default.contentsOfDirectory(atPath: inbox.directory.path)) ?? [] }

    private static func ids(in inbox: ShareInbox) -> Set<String> { Set(names(in: inbox).filter { $0.hasSuffix(".json") }.map { String($0.dropLast(5)) }) }

    private static func leftovers(in inbox: ShareInbox) -> Set<String> {
        let ids = ids(in: inbox)
        return Set(names(in: inbox).filter { !ids.contains(($0 as NSString).deletingPathExtension) })
    }

    static func message(broken: Int, expired: Int) -> String? {
        var lines = [ShareNotice.message(refused: broken, expired: 0, needsMailbox: false)].compactMap { $0 }
        if expired > 0 {
            lines.append(expired == 1 ? "Something you shared waited for more than a week, so it was removed. Share it again to add it."
                                      : "\(expired) things you shared waited for more than a week, so they were removed. Share them again to add them.")
        }
        return lines.isEmpty ? nil : lines.joined(separator: "\n")
    }
}
#endif
