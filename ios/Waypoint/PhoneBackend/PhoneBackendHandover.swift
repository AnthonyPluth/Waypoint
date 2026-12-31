#if PHONE_BACKEND
import Foundation

/// The one email that waits for the confirm screen, in memory only. The page takes it once and shares it with the backend itself.
final class PhoneBackendHandover: @unchecked Sendable {
    enum Failure: Error, Equatable {
        case notItsPage
        case unknownRequest
    }

    static let shared = PhoneBackendHandover()
    static let version = 1

    private let lock = NSLock()
    private var held: PhoneBackendEmail?

    var isHolding: Bool { lock.withLock { held != nil } }

    /// Holds it in place of one that was never taken. False when there is nothing in it to share.
    func hold(_ email: PhoneBackendEmail) -> Bool {
        guard Self.fields(email) != nil else { return false }
        lock.withLock { held = email }
        return true
    }

    func drop() { lock.withLock { held = nil } }

    static func isItsPage(scheme: String, host: String, isMainFrame: Bool) -> Bool {
        isMainFrame && scheme.lowercased() == PhoneBackendAddress.scheme && host.lowercased() == PhoneBackendAddress.host
    }

    func answer(_ body: Any, scheme: String, host: String, isMainFrame: Bool) throws -> [String: Any] {
        guard Self.isItsPage(scheme: scheme, host: host, isMainFrame: isMainFrame) else { throw Failure.notItsPage }
        guard let request = body as? [String: Any], request["type"] as? String == "pendingShare" else { throw Failure.unknownRequest }
        let email = lock.withLock {
            defer { held = nil }
            return held
        }
        return ["version": Self.version, "share": email.flatMap(Self.fields) ?? NSNull()]
    }

    /// The same fields as in the request that the share sheet's items make.
    private static func fields(_ email: PhoneBackendEmail) -> [String: Any]? {
        email.request.flatMap { (try? JSONSerialization.jsonObject(with: $0.body)) as? [String: Any] }
    }
}
#endif
