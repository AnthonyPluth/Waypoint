#if PHONE_BACKEND
import Foundation

struct PhoneBackendRequest {
    var method = "GET"
    var target: String
    var headers: [String: String] = [:]
    var body = Data()
}

struct PhoneBackendAnswer {
    let status: Int
    let headers: [(name: String, value: String)]
    let body: Data

    func header(_ name: String) -> String? { headers.first { $0.name.lowercased() == name.lowercased() }?.value }
}

struct PhoneBackendPlaces {
    let app: URL
    let python: URL
    let backend: URL

    static let bundled = PhoneBackendPlaces(
        app: Bundle.main.bundleURL.appendingPathComponent("Waypoint"),
        python: Bundle.main.bundleURL.appendingPathComponent("python"),
        backend: Bundle.main.bundleURL.appendingPathComponent("backend")
    )

    var searchPaths: [String] {
        let library = python.appendingPathComponent("lib/python3.14")
        return [library, library.appendingPathComponent("lib-dynload"), backend.appendingPathComponent("packages"), backend].map(\.path)
    }
}

final class PhoneBackend: @unchecked Sendable {
    static let shared = PhoneBackend()

    let threads = PhonePythonThreads()
    @MainActor var changed: @MainActor () -> Void = {}
    private let places: PhoneBackendPlaces

    init(places: PhoneBackendPlaces = .bundled) { self.places = places }

    func startPython() async throws {
        let places = places
        try await threads.start(count: 4, stack: 16 << 20) {
            try PhonePython.start(app: places.app.path, home: places.python.path, searchPaths: places.searchPaths)
        }
    }

    func startServer(folder: URL, key: String) async throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try await threads.run {
            _ = try Self.phone("use_reader").call(PhoneBackendReaderCall.function { await PhoneBackendEmailReader.onThisPhone.answer($0).json })
            _ = try Self.phone("start").call(PhonePythonObject(text: folder.path), PhonePythonObject(text: key))
        }
    }

    func stopServer() async throws {
        PhoneBackendHandover.shared.drop()
        try await threads.run { _ = try Self.phone("stop").call() }
    }

    func hasRoom(in folder: URL) async throws -> Bool {
        try await threads.run { try Self.phone("has_room").call(PhonePythonObject(text: folder.path)).number() != 0 }
    }

    func backup(lockedWith password: String) async throws -> (name: String, data: Data) {
        try await threads.run {
            let made = try Self.phone("make_backup").call(PhonePythonObject(text: password)).items()
            guard made.count == 2 else { throw PhonePythonFailure(description: "make_backup gave \(made.count) values, not 2") }
            return (name: try made[0].text(), data: try made[1].data())
        }
    }

    func backupSaved() async throws {
        try await threads.run { _ = try Self.phone("backup_saved").call() }
    }

    func comingReminders(at clock: String, waiting: [String], room: Int) async throws -> [PhoneBackendReminder] {
        let waiting = String(decoding: try JSONEncoder().encode(waiting), as: UTF8.self)
        let coming = try await threads.run {
            try Self.phone("coming_reminders").call(PhonePythonObject(text: clock), PhonePythonObject(text: waiting), PhonePythonObject(number: room)).text()
        }
        return try JSONDecoder().decode([PhoneBackendReminder].self, from: Data(coming.utf8))
    }

    func remindersHanded(at clock: String, _ handed: [String: Double]) async throws {
        let handed = String(decoding: try JSONEncoder().encode(handed), as: UTF8.self)
        try await threads.run { _ = try Self.phone("reminders_handed").call(PhonePythonObject(text: clock), PhonePythonObject(text: handed)) }
    }

    @discardableResult
    func seedDemo() async throws -> Bool {
        try await threads.run { try Self.phone("seed_demo").call().number() != 0 }
    }

    func handle(_ request: PhoneBackendRequest) async throws -> PhoneBackendAnswer {
        let answer = try await answer(request)
        if request.method != "GET", answer.status < 400 { await changed() }
        return answer
    }

    private func answer(_ request: PhoneBackendRequest) async throws -> PhoneBackendAnswer {
        try await threads.run {
            let answer = try Self.phone("handle").call(
                PhonePythonObject(text: request.method), PhonePythonObject(text: request.target),
                PhonePythonObject(pairs: request.headers), PhonePythonObject(data: request.body)
            ).items()
            guard answer.count == 3 else { throw PhonePythonFailure(description: "handle gave \(answer.count) values, not 3") }
            let headers = try answer[1].items().map { pair in
                let pair = try pair.items()
                guard pair.count == 2 else { throw PhonePythonFailure(description: "a header is not a name and a value") }
                return (name: try pair[0].text(), value: try pair[1].text())
            }
            return PhoneBackendAnswer(status: try answer[0].number(), headers: headers, body: try answer[2].data())
        }
    }

    func run(_ source: String) async throws -> String { try await threads.run { try PhonePython.run(source) } }

    private static func phone(_ name: String) throws -> PhonePythonObject { try PhonePythonObject.module("waypoint.server.phone").attribute(name) }
}
#endif
