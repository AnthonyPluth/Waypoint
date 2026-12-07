import Foundation

enum LandedReply: Equatable, Sendable {
    case told
    case gone
    case refused
    case signedOut
    case unreachable
}

protocol LandedSending: Sendable {
    func send(segmentId: Int, server: URL) async -> LandedReply
}

/// The one request the arrival feature makes: a POST to the server's `api/flight-status/<id>/arrived` with an empty JSON object as its body.
/// The flight's id is in the path, the body holds no field, and nothing about where the phone is or when it got there goes with it.
struct LiveLandedSender: LandedSending {
    let bearer: @Sendable () async throws -> String?

    init(bearer: @escaping @Sendable () async throws -> String? = { try await ServerSession.shared.offlineBearer() }) {
        self.bearer = bearer
    }

    static func request(segmentId: Int, server: URL, bearer: String?) -> URLRequest {
        var request = URLRequest(url: server.appendingPathComponent("api/flight-status/\(segmentId)/arrived"), timeoutInterval: 15)
        request.httpMethod = "POST"
        request.setValue("1", forHTTPHeaderField: "X-Waypoint")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let bearer { request.setValue("Bearer \(bearer)", forHTTPHeaderField: "Authorization") }
        request.httpBody = Data("{}".utf8)
        return request
    }

    static func reply(for status: Int) -> LandedReply {
        switch status {
        case 200..<300: return .told
        case 404: return .gone
        case 401, 403: return .signedOut
        case 400..<500: return .refused
        default: return .unreachable
        }
    }

    func send(segmentId: Int, server: URL) async -> LandedReply {
        let token: String?
        do {
            token = try await bearer()
        } catch ServerError.signedOut {
            return .signedOut
        } catch {
            return .unreachable
        }
        guard let (_, response) = try? await ServerClient.send(Self.request(segmentId: segmentId, server: server, bearer: token)) else {
            return .unreachable
        }
        return Self.reply(for: response.statusCode)
    }
}

/// Tells the server, once for each flight, that the phone is at the flight's arrival airport. The only thing sent is the flight's id; the
/// server stores that a phone saw the arrival, not whose phone. A signal that cannot be sent yet waits in memory (nothing is written for it)
/// and is tried again until the flight's window closes. What is written is the list of flights the server has been told of, as ids with the
/// end of each window, in the server's folder of the saved trips (`OfflineStore`), so it goes with every purge.
actor LandedSignal: ArrivalLanding {
    static let fileVersion = 1
    static let retryAfter: TimeInterval = 60

    static let shared = LandedSignal(sender: LiveLandedSender(), unauthorized: { await OfflineSync.shared.purge() })

    struct Told: Codable, Equatable {
        let segmentId: Int
        let closes: Date
    }

    private struct Ledger: Codable {
        let version: Int
        var told: [Told]
    }

    private struct Waiting {
        let server: URL
        let closes: Date
    }

    private let sender: LandedSending
    private let store: OfflineStore
    private let now: @Sendable () -> Date
    private let sleep: @Sendable (TimeInterval) async -> Void
    private let unauthorized: @Sendable () async -> Void
    private var waiting: [Int: Waiting] = [:]
    private var sending: Set<Int> = []
    private var remembered: [URL: [Told]] = [:]
    private var retry: Task<Void, Never>?
    private var epoch = 0

    init(sender: LandedSending,
         store: OfflineStore = .shared,
         now: @escaping @Sendable () -> Date = { Date() },
         sleep: @escaping @Sendable (TimeInterval) async -> Void = { try? await Task.sleep(nanoseconds: UInt64($0 * 1_000_000_000)) },
         unauthorized: @escaping @Sendable () async -> Void = {}) {
        self.sender = sender
        self.unauthorized = unauthorized
        self.store = store
        self.now = now
        self.sleep = sleep
    }

    var queued: [Int] { waiting.keys.sorted() }

    func unsent(_ segmentIds: [Int], server: URL) -> [Int] {
        let told = Set(ledger(server: server).map(\.segmentId))
        return segmentIds.filter { !told.contains($0) }
    }

    func arrived(segmentId: Int, closes: Date, server: URL) async {
        guard now() < closes, waiting[segmentId] == nil, !sending.contains(segmentId),
              !ledger(server: server).contains(where: { $0.segmentId == segmentId }) else { return }
        waiting[segmentId] = Waiting(server: server, closes: closes)
        await flush()
    }

    /// Tries every waiting signal once; those whose window has closed are dropped. A signal that could not reach the server stays, and is tried
    /// again after `retryAfter`.
    func flush() async {
        let started = epoch
        for id in waiting.keys.sorted() {
            guard let entry = waiting[id], !sending.contains(id) else { continue }
            if now() >= entry.closes {
                waiting[id] = nil
                continue
            }
            sending.insert(id)
            let reply = await sender.send(segmentId: id, server: entry.server)
            sending.remove(id)
            guard started == epoch else { return }
            switch reply {
            case .told, .gone:
                waiting[id] = nil
                keep(Told(segmentId: id, closes: entry.closes), server: entry.server)
            case .refused:
                waiting[id] = nil
            case .signedOut:
                waiting[id] = nil
                await unauthorized()
            case .unreachable:
                break
            }
        }
        if waiting.isEmpty {
            retry?.cancel()
            retry = nil
        } else if retry == nil {
            retry = Task { [weak self] in
                guard let self else { return }
                await self.later()
            }
        }
    }

    private func later() async {
        let started = epoch
        await sleep(Self.retryAfter)
        guard !Task.isCancelled, started == epoch else { return }
        retry = nil
        await flush()
    }

    /// Everything waiting is dropped: a purge, saving switched off or location taken away.
    func cleared() {
        epoch += 1
        waiting = [:]
        remembered = [:]
        retry?.cancel()
        retry = nil
    }

    private func ledger(server: URL) -> [Told] {
        var found = remembered[server] ?? []
        if let data = store.loadLanded(server: server) {
            let decoder = JSONDecoder()
            decoder.dateDecodingStrategy = .iso8601
            if let file = try? decoder.decode(Ledger.self, from: data), file.version == Self.fileVersion {
                for entry in file.told where !found.contains(where: { $0.segmentId == entry.segmentId }) { found.append(entry) }
            }
        }
        let current = now()
        return found.filter { $0.closes > current }
    }

    private func keep(_ entry: Told, server: URL) {
        var all = ledger(server: server).filter { $0.segmentId != entry.segmentId }
        all.append(entry)
        remembered[server] = all
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        if let data = try? encoder.encode(Ledger(version: Self.fileVersion, told: all)) {
            try? store.saveLanded(data, for: server)
            if store.loadLanded(server: server) != nil { remembered[server] = nil }
        }
    }
}
