import Foundation
import UIKit

/// How a server answered one shared item.
enum ShareAnswer: Equatable {
    case accepted
    case refused
    case later
    case signedOut
}

enum ShareRequest {
    static func body(_ item: SharedItem, file: Data?) -> Data? {
        var fields: [String: Any] = ["kind": item.kind.rawValue, "id": item.id]
        if let text = item.text { fields["text"] = text }
        if let url = item.url { fields["url"] = url }
        if item.kind == .file {
            guard let file else { return nil }
            fields["name"] = item.name ?? ""
            fields["file"] = file.base64EncodedString()
        }
        return try? JSONSerialization.data(withJSONObject: fields)
    }

    static func request(_ server: URL, bearer: String?, body: Data) -> URLRequest {
        var request = URLRequest(url: server.appendingPathComponent("api/review/share"), timeoutInterval: 30)
        request.httpMethod = "POST"
        request.setValue("1", forHTTPHeaderField: "X-Waypoint")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let bearer { request.setValue("Bearer \(bearer)", forHTTPHeaderField: "Authorization") }
        request.httpBody = body
        return request
    }

    /// 200 is done. 400, 413 and 422 are the server refusing this item for good, so it is dropped. 409 is a server with no mailbox for it yet, and 401
    /// and 403 a sign-in that has ended, 5xx and an unreachable server a try later: those keep the item (for `ShareLimits.keptFor`).
    static func answer(status: Int) -> ShareAnswer {
        switch status {
        case 200..<300: return .accepted
        case 400, 413, 422: return .refused
        case 401, 403: return .signedOut
        default: return .later
        }
    }
}

/// What the person is told when something they shared did not get into Waypoint: one system alert, shown when the app is open. Its wording and
/// look are for the owner to sign off.
enum ShareNotice {
    static func message(refused: Int, expired: Int, needsMailbox: Bool) -> String? {
        var lines: [String] = []
        if refused > 0 {
            lines.append(refused == 1 ? "Waypoint couldn’t use something you shared, so it was removed." : "Waypoint couldn’t use \(refused) things you shared, so they were removed.")
        }
        if expired > 0 {
            lines.append(expired == 1 ? "Something you shared couldn’t be sent for a week, so it was removed."
                                      : "\(expired) things you shared couldn’t be sent for a week, so they were removed.")
        }
        if needsMailbox { lines.append("Connect a Gmail mailbox in Waypoint to add what you shared.") }
        return lines.isEmpty ? nil : lines.joined(separator: "\n")
    }
}

protocol ShareSending: Sendable {
    func send(_ request: URLRequest) async -> Int?
}

struct LiveShareSending: ShareSending {
    func send(_ request: URLRequest) async -> Int? {
        guard let (_, response) = try? await ServerClient.send(request) else { return nil }
        return response.statusCode
    }
}

/// Sends what the share extension left, with the app's own sign-in, when the app is open. Nothing is logged or shown: what was shared never leaves
/// the phone except in the request to the person's own server.
struct LiveShareTelling {
    @MainActor
    static func tell(_ message: String) {
        var top = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows).first(where: \.isKeyWindow)?.rootViewController
        while let next = top?.presentedViewController { top = next }
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default))
        top?.present(alert, animated: true)
    }
}

actor ShareDelivery {
    static let shared = ShareDelivery(
        inbox: { ShareInbox.live },
        server: { await ServerSession.shared.server },
        bearer: { try await ServerSession.shared.offlineBearer() },
        telling: { message in await LiveShareTelling.tell(message) })

    private let inbox: @Sendable () -> ShareInbox?
    private let server: @Sendable () async -> URL?
    private let bearer: @Sendable () async throws -> String?
    private let sending: ShareSending
    private let telling: @Sendable (String) async -> Void
    private var running = false
    private var toldAboutMailbox: Set<String> = []

    init(inbox: @escaping @Sendable () -> ShareInbox?, server: @escaping @Sendable () async -> URL?,
         bearer: @escaping @Sendable () async throws -> String?, sending: ShareSending = LiveShareSending(),
         telling: @escaping @Sendable (String) async -> Void = { _ in }) {
        self.inbox = inbox
        self.server = server
        self.bearer = bearer
        self.sending = sending
        self.telling = telling
    }

    /// Returns how many items the server took. `running` is set before the first await, so two calls at once send each item once.
    @discardableResult
    func deliver() async -> Int {
        guard !running else { return 0 }
        running = true
        defer { running = false }
        guard let inbox = inbox() else { return 0 }
        let expired = inbox.removeExpired()
        var refused = 0
        var needsMailbox = false
        var taken = 0
        if let server = await server() {
            taken = await send(inbox, to: server, refused: &refused, needsMailbox: &needsMailbox)
        }
        if let message = ShareNotice.message(refused: refused, expired: expired, needsMailbox: needsMailbox) { await telling(message) }
        return taken
    }

    private func send(_ inbox: ShareInbox, to server: URL, refused: inout Int, needsMailbox: inout Bool) async -> Int {
        var taken = 0
        for item in inbox.pending() {
            let token: String?
            do {
                token = try await bearer()
            } catch {
                return taken
            }
            guard let body = ShareRequest.body(item, file: inbox.file(for: item)) else {
                inbox.remove(item.id)
                refused += 1
                continue
            }
            guard let status = await sending.send(ShareRequest.request(server, bearer: token, body: body)) else { return taken }
            switch ShareRequest.answer(status: status) {
            case .accepted:
                inbox.remove(item.id)
                taken += 1
            case .refused:
                inbox.remove(item.id)
                refused += 1
            case .signedOut:
                return taken
            case .later:
                if status == 409, toldAboutMailbox.insert(item.id).inserted { needsMailbox = true }
            }
        }
        return taken
    }

    func discard() {
        inbox()?.clear()
    }
}
