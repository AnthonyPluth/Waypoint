#if PHONE_BACKEND
import UIKit
import WebKit
import XCTest
@testable import Waypoint

enum PhoneBackendUnderTest {
    static let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("PhoneBackendTests", isDirectory: true)
    static let key = "a-made-up-key-for-the-simulator-tests-0001"

    private static let pythonStarted = Task { () -> PhoneBackend in
        PhoneBackendMeasures.memory("memory before Python")
        try await PhoneBackendMeasures.time("start Python") { try await PhoneBackendSession.python.value }
        PhoneBackendMeasures.memory("memory with Python")
        return PhoneBackend.shared
    }

    private static let newDatabase = Task { () -> PhoneBackend in
        try? FileManager.default.removeItem(at: folder)
        let phone = try await python()
        try await PhoneBackendMeasures.time("start the backend, making its database") { try await phone.startServer(folder: folder, key: key) }
        try await PhoneBackendMeasures.time("first answer") { _ = try await phone.handle(PhoneBackendRequest(target: "/healthz")) }
        try await PhoneBackendMeasures.time("add the demo data") { try await phone.seedDemo() }
        PhoneBackendMeasures.memory("memory with the backend and demo data")
        return phone
    }

    private static let keptDatabase = Task { () -> PhoneBackend in
        guard FileManager.default.fileExists(atPath: folder.appendingPathComponent("waypoint.sqlite3").path) else {
            throw PhonePythonFailure(description: "An earlier launch left no database. Run PhoneBackendFirstLaunchTests before this.")
        }
        let phone = try await python()
        try await PhoneBackendMeasures.time("start the backend on the database an earlier launch left") { try await phone.startServer(folder: folder, key: key) }
        try await PhoneBackendMeasures.time("first answer") { _ = try await phone.handle(PhoneBackendRequest(target: "/healthz")) }
        PhoneBackendMeasures.memory("memory with the backend")
        return phone
    }

    static func python() async throws -> PhoneBackend { try await pythonStarted.value }
    static func onANewDatabase() async throws -> PhoneBackend { try await newDatabase.value }
    static func onTheKeptDatabase() async throws -> PhoneBackend { try await keptDatabase.value }
}

extension PhoneBackend {
    func echo(_ pairs: [String: String]) async throws -> [String: String] {
        try await threads.run {
            let said = try PhonePythonObject.module("json").attribute("dumps").call(PhonePythonObject(pairs: pairs)).text()
            return try JSONDecoder().decode([String: String].self, from: Data(said.utf8))
        }
    }

    func json(_ target: String) async throws -> [String: Any] {
        let answer = try await handle(PhoneBackendRequest(target: target))
        guard answer.status == 200, let value = try JSONSerialization.jsonObject(with: answer.body) as? [String: Any] else {
            throw PhonePythonFailure(description: "\(target) answered \(answer.status): \(String(decoding: answer.body.prefix(500), as: UTF8.self))")
        }
        return value
    }

    func tripNames() async throws -> [String] {
        (try await json("/api/trips")["trips"] as? [[String: Any]] ?? []).compactMap { $0["name"] as? String }
    }
}

@MainActor
final class PhoneBackendPage {
    let view: WKWebView
    private let window: UIWindow

    private static let watch = """
    window.phoneBackendProblems = [];
    const phoneBackendNote = (kind, text) => window.phoneBackendProblems.push(kind + ": " + String(text).slice(0, 300));
    addEventListener("error", (e) => phoneBackendNote("error", e.message || (e.target && (e.target.src || e.target.href))), true);
    addEventListener("unhandledrejection", (e) => phoneBackendNote("rejection", e.reason));
    addEventListener("securitypolicyviolation", (e) => phoneBackendNote("policy", e.violatedDirective + " " + e.blockedURI));
    const phoneBackendError = console.error;
    console.error = (...all) => { phoneBackendNote("console", all.join(" ")); phoneBackendError(...all); };
    """

    init(_ pages: PhoneBackendPages) throws {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        pages.serve(in: configuration)
        configuration.userContentController.addUserScript(WKUserScript(source: Self.watch, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        window.windowLevel = .alert
        view = WKWebView(frame: window.bounds, configuration: configuration)
        let controller = UIViewController()
        controller.view = view
        window.rootViewController = controller
        window.isHidden = false
    }

    func open(_ place: String = "") {
        let url = URL(string: PhoneBackendAddress.home.absoluteString + place)!
        view.load(URLRequest(url: url))
    }

    func close() { window.isHidden = true }

    func run(_ script: String, _ arguments: [String: Any] = [:]) async throws -> Any? {
        try await view.callAsyncJavaScript(script, arguments: arguments, in: nil, contentWorld: .page)
    }

    func text() async -> String { (try? await run("return document.body ? document.body.innerText : '';")) as? String ?? "" }

    func waitForText(_ wanted: String, seconds: Double = 60) async throws {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if await text().contains(wanted) { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        let problems = try? await run("return (window.phoneBackendProblems || []).join('\\n') + '\\n' + location.href + ' ' + document.readyState;")
        throw PhonePythonFailure(description: "The page never showed “\(wanted)”. It shows: \(await text().prefix(1500)) Problems: \(problems ?? "unknown")")
    }

    func problems() async throws -> [String] { try await run("return window.phoneBackendProblems;") as? [String] ?? [] }

    func fetch(_ method: String, _ target: String, _ body: [String: Any]? = nil) async throws -> (status: Int, reply: [String: Any]) {
        var arguments: [String: Any] = ["method": method, "target": target, "body": NSNull()]
        if let body { arguments["body"] = String(decoding: try JSONSerialization.data(withJSONObject: body), as: UTF8.self) }
        let said = try await run("""
        const options = { method, headers: { "X-Waypoint": "1" } };
        if (body !== null) { options.body = body; options.headers["Content-Type"] = "application/json"; }
        const reply = await fetch(target, options);
        return { status: reply.status, text: await reply.text() };
        """, arguments) as? [String: Any]
        let text = said?["text"] as? String ?? ""
        return ((said?["status"] as? NSNumber)?.intValue ?? 0, (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] ?? ["text": text])
    }

    func picture(_ name: String) async throws -> XCTAttachment {
        try await Task.sleep(nanoseconds: 1_000_000_000)
        let attachment = XCTAttachment(image: try await view.takeSnapshot(configuration: nil), quality: .original)
        attachment.name = name
        attachment.lifetime = .keepAlways
        return attachment
    }
}

@MainActor
enum PhoneBackendPicture {
    static func of(_ window: UIWindow, _ name: String) async throws -> XCTAttachment {
        try await Task.sleep(nanoseconds: 2_000_000_000)
        let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
        let attachment = XCTAttachment(image: image, quality: .original)
        attachment.name = name
        attachment.lifetime = .keepAlways
        return attachment
    }
}

enum PhoneBackendMeasures {
    static func add(_ line: String) { print("PHONE-BACKEND \(line)") }

    static func time<T>(_ name: String, _ work: () async throws -> T) async throws -> T {
        let start = DispatchTime.now().uptimeNanoseconds
        let value = try await work()
        add("\(name): \(String(format: "%.0f", Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000)) ms")
        return value
    }

    static func memory(_ name: String) {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let result = withUnsafeMutablePointer(to: &info) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
        }
        add("\(name): \(result == KERN_SUCCESS ? String(format: "%.1f", Double(info.phys_footprint) / 1_048_576) : "unknown") MB")
    }
}

enum PhoneBackendSockets {
    static func listening() -> [Int32] { (0..<Int32(getdtablesize())).filter(isListening) }

    private static func isListening(_ descriptor: Int32) -> Bool {
        var kind: Int32 = 0
        var size = socklen_t(MemoryLayout<Int32>.size)
        guard getsockopt(descriptor, SOL_SOCKET, SO_TYPE, &kind, &size) == 0 else { return false }
        var peer = sockaddr_storage()
        var peerSize = socklen_t(MemoryLayout<sockaddr_storage>.size)
        let connected = withUnsafeMutablePointer(to: &peer) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getpeername(descriptor, $0, &peerSize) == 0 } }
        guard !connected else { return false }
        let flags = fcntl(descriptor, F_GETFL)
        guard flags >= 0, fcntl(descriptor, F_SETFL, flags | O_NONBLOCK) == 0 else { return false }
        defer { _ = fcntl(descriptor, F_SETFL, flags) }
        let accepted = accept(descriptor, nil, nil)
        if accepted >= 0 { close(accepted) }
        return accepted >= 0 || errno == EWOULDBLOCK
    }
}
#endif
