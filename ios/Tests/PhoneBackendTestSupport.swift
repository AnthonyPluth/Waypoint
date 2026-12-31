#if PHONE_BACKEND
import XCTest
@testable import Waypoint

enum PhoneBackendUnderTest {
    static let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("PhoneBackendTests", isDirectory: true)
    static let key = "a-made-up-key-for-the-simulator-tests-0001"

    private static let pythonStarted = Task { () -> PhoneBackend in
        PhoneBackendMeasures.memory("memory before Python")
        try await PhoneBackendMeasures.time("start Python") { try await PhoneBackend.shared.startPython() }
        PhoneBackendMeasures.memory("memory with Python")
        return PhoneBackend.shared
    }

    static func python() async throws -> PhoneBackend { try await pythonStarted.value }
}

enum PhoneBackendMeasures {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var lines: [String] = []

    static var report: String { lock.withLock { lines.joined(separator: "\n") } }

    static func add(_ line: String) {
        lock.withLock { lines.append(line) }
        print("PHONE-BACKEND \(line)")
    }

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
    static func listening() -> [Int32] {
        (0..<Int32(getdtablesize())).filter { descriptor in
            var accepts: Int32 = 0
            var size = socklen_t(MemoryLayout<Int32>.size)
            return getsockopt(descriptor, SOL_SOCKET, SO_ACCEPTCONN, &accepts, &size) == 0 && accepts != 0
        }
    }
}

extension XCTestCase {
    func attachPhoneBackendMeasures() {
        let attachment = XCTAttachment(string: PhoneBackendMeasures.report)
        attachment.name = "phone-backend-measures-\(name.filter { $0.isLetter || $0.isNumber })"
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
#endif
