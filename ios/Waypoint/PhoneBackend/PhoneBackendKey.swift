#if PHONE_BACKEND
import Foundation
import Security

enum PhoneBackendKeyRead: Equatable {
    case found(String)
    case missing
    case unavailable(OSStatus)
}

protocol PhoneBackendKeys: Sendable {
    func read() -> PhoneBackendKeyRead
    func add(_ key: String) -> OSStatus
    func remove() -> OSStatus
}

struct PhoneBackendKeychain: PhoneBackendKeys {
    static let app = PhoneBackendKeychain(service: "on-this-iphone")

    var service = "phone-backend-test"

    private var item: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: "key"]
    }

    func read() -> PhoneBackendKeyRead {
        var asked = item
        asked[kSecReturnData as String] = true
        asked[kSecMatchLimit as String] = kSecMatchLimitOne
        var found: CFTypeRef?
        let status = SecItemCopyMatching(asked as CFDictionary, &found)
        if status == errSecItemNotFound { return .missing }
        guard status == errSecSuccess else { return .unavailable(status) }
        guard let data = found as? Data, let key = String(data: data, encoding: .utf8), !key.isEmpty else { return .unavailable(errSecDecode) }
        return .found(key)
    }

    func add(_ key: String) -> OSStatus {
        var added = item
        added[kSecValueData as String] = Data(key.utf8)
        added[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(added as CFDictionary, nil)
    }

    func remove() -> OSStatus { SecItemDelete(item as CFDictionary) }
}

enum PhoneBackendKey {
    static func take(from keys: any PhoneBackendKeys, hasData: Bool) throws -> String {
        switch keys.read() {
        case .found(let key): return key
        case .unavailable(let status): throw PhoneBackendTrouble.keychainCannotBeRead(status)
        case .missing:
            guard !hasData else { throw PhoneBackendTrouble.keyIsGone }
            let key = try make()
            let status = keys.add(key)
            guard status == errSecSuccess, keys.read() == .found(key) else { throw PhoneBackendTrouble.keyWasNotKept(status) }
            return key
        }
    }

    private static func make() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        guard status == errSecSuccess else { throw PhoneBackendTrouble.keyWasNotKept(status) }
        return Data(bytes).base64EncodedString()
    }
}
#endif
