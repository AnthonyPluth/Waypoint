import Foundation

/// How a server answered one shared item.
enum ShareAnswer: Equatable {
    case accepted
    case refused
    case later
    case signedOut
}

enum ShareRequest {
    static func body(_ item: SharedItem, file: Data?) -> Data? {
        var fields: [String: Any] = ["kind": item.kind.rawValue]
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
actor ShareDelivery {
    static let shared = ShareDelivery(
        inbox: { ShareInbox.live },
        server: { await ServerSession.shared.server },
        bearer: { try await ServerSession.shared.offlineBearer() })

    private let inbox: @Sendable () -> ShareInbox?
    private let server: @Sendable () async -> URL?
    private let bearer: @Sendable () async throws -> String?
    private let sending: ShareSending
    private var running = false

    init(inbox: @escaping @Sendable () -> ShareInbox?, server: @escaping @Sendable () async -> URL?,
         bearer: @escaping @Sendable () async throws -> String?, sending: ShareSending = LiveShareSending()) {
        self.inbox = inbox
        self.server = server
        self.bearer = bearer
        self.sending = sending
    }

    /// Returns how many items the server took.
    @discardableResult
    func deliver() async -> Int {
        guard !running, let inbox = inbox(), let server = await server() else { return 0 }
        running = true
        defer { running = false }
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
                continue
            }
            guard let status = await sending.send(ShareRequest.request(server, bearer: token, body: body)) else { return taken }
            switch ShareRequest.answer(status: status) {
            case .accepted:
                inbox.remove(item.id)
                taken += 1
            case .refused:
                inbox.remove(item.id)
            case .signedOut:
                return taken
            case .later:
                continue
            }
        }
        return taken
    }

    func discard() {
        inbox()?.clear()
    }
}
