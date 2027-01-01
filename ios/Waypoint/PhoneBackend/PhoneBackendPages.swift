#if PHONE_BACKEND
import Foundation
import WebKit

enum PhoneBackendAddress {
    static let scheme = "waypoint-local"
    static let host = "waypoint.local"
    static let home = URL(string: "\(scheme)://\(host)/")!

    static func request(for asked: URLRequest) -> PhoneBackendRequest? {
        guard let url = asked.url, url.scheme == scheme, url.host == host, let parts = URLComponents(url: url, resolvingAgainstBaseURL: true) else { return nil }
        let path = parts.percentEncodedPath.isEmpty ? "/" : parts.percentEncodedPath
        var headers = asked.allHTTPHeaderFields ?? [:]
        for name in headers.keys where name.lowercased() == "accept-encoding" { headers[name] = nil }
        return PhoneBackendRequest(
            method: asked.httpMethod ?? "GET", target: parts.percentEncodedQuery.map { "\(path)?\($0)" } ?? path, headers: headers,
            body: asked.httpBody ?? asked.httpBodyStream.map(body) ?? Data()
        )
    }

    private static func body(of stream: InputStream) -> Data {
        stream.open()
        defer { stream.close() }
        var all = Data()
        var part = [UInt8](repeating: 0, count: 64 << 10)
        while case let count = stream.read(&part, maxLength: part.count), count > 0 { all.append(contentsOf: part[0..<count]) }
        return all
    }
}

@MainActor
final class PhoneBackendPages: NSObject, WKURLSchemeHandler {
    typealias Answering = @Sendable (PhoneBackendRequest) async throws -> PhoneBackendAnswer

    private let answering: Answering
    private var open: Set<ObjectIdentifier> = []

    init(answering: @escaping Answering) { self.answering = answering }

    convenience init(backend: PhoneBackend) { self.init { try await backend.handle($0) } }

    func serve(in configuration: WKWebViewConfiguration) {
        configuration.setURLSchemeHandler(self, forURLScheme: PhoneBackendAddress.scheme)
        configuration.userContentController.addUserScript(WKUserScript(source: Self.filesAsBytes, injectionTime: .atDocumentStart, forMainFrameOnly: true))
    }

    static let largestFile = 200 << 20

    private static let filesAsBytes = """
    (() => {
      const send = window.fetch;
      window.fetch = async (place, options) => {
        const body = options && options.body;
        const form = body instanceof FormData;
        if (!form && !(body instanceof Blob)) return send.call(window, place, options);
        if (!form && body.size > \(largestFile)) return new Response(JSON.stringify({ error: "That request is too large." }), { status: 413, headers: { "Content-Type": "application/json" } });
        const whole = form ? new Response(body) : body;
        const kind = form ? whole.headers.get("Content-Type") : body.type;
        const headers = new Headers(options.headers);
        if (kind && !headers.has("Content-Type")) headers.set("Content-Type", kind);
        const bytes = await whole.arrayBuffer().catch(() => { throw new TypeError("That file could not be read."); });
        return send.call(window, place, { ...options, headers, body: bytes });
      };
    })();
    """

    func webView(_ webView: WKWebView, start urlSchemeTask: WKURLSchemeTask) {
        let id = ObjectIdentifier(urlSchemeTask)
        let asked = urlSchemeTask.request
        open.insert(id)
        Task {
            let answer = await Self.answer(asked, by: answering)
            guard open.remove(id) != nil else { return }
            guard let answer, let url = asked.url,
                  let response = HTTPURLResponse(url: url, statusCode: answer.status, httpVersion: "HTTP/1.1", headerFields: Dictionary(answer.headers.map { ($0.name, $0.value) }) { "\($0), \($1)" }) else {
                urlSchemeTask.didFailWithError(URLError(.badServerResponse))
                return
            }
            urlSchemeTask.didReceive(response)
            urlSchemeTask.didReceive(answer.body)
            urlSchemeTask.didFinish()
        }
    }

    func webView(_ webView: WKWebView, stop urlSchemeTask: WKURLSchemeTask) { open.remove(ObjectIdentifier(urlSchemeTask)) }

    nonisolated private static func answer(_ asked: URLRequest, by answering: Answering) async -> PhoneBackendAnswer? {
        guard let request = PhoneBackendAddress.request(for: asked) else { return nil }
        return try? await answering(request)
    }
}
#endif
