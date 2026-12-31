#if PHONE_BACKEND
import Foundation
import UIKit

struct PhoneBackendRun: Equatable {
    var isNew = false
    var python: Int?
    var backend: Int?
    var page: Int?
    var memoryBefore: Int?
    var memoryAfter: Int?
    var trouble: PhoneBackendTrouble?

    var text: String {
        let times = [("Python", python), ("backend", backend), ("page", page)].compactMap { name, time in time.map { "\(name) \($0) ms" } }
        let all = [python, backend, page].compactMap { $0 }
        var lines = ["\(isNew ? "New data" : "Saved data"): " + (times.isEmpty ? "nothing started" : times.joined(separator: ", "))]
        if all.count == 3 { lines[0] += ", all \(all.reduce(0, +)) ms" }
        if let memoryBefore, let memoryAfter { lines.append("Memory: \(memoryBefore) MB before, \(memoryAfter) MB after") }
        if let trouble { lines.append("Problem: \(trouble.technical)") }
        return lines.joined(separator: "\n")
    }
}

struct PhoneBackendReport {
    var runs: [PhoneBackendRun] = []
    var laterTroubles: [PhoneBackendTrouble] = []

    @MainActor
    var text: String {
        let memory = PhoneBackendPhone.memory()
        return ([
            "Waypoint on the iPhone alone: test report",
            "App \(PhoneBackendPhone.app), \(PhoneBackendPhone.model), iOS \(UIDevice.current.systemVersion)",
            "Memory now: \(memory.map { "\($0.now) MB, at most \($0.most) MB" } ?? "unknown") (the whole app, without the web view’s own processes)",
        ] + runs.enumerated().map { "\nStart \($0.offset + 1). \($0.element.text)" } + laterTroubles.map { "\nProblem: \($0.technical)" }).joined(separator: "\n")
    }
}

enum PhoneBackendPhone {
    static var app: String {
        let info = Bundle.main.infoDictionary
        return "\(info?["CFBundleShortVersionString"] as? String ?? "?") (\(info?["CFBundleVersion"] as? String ?? "?"))"
    }

    static var model: String {
        var machine = utsname()
        uname(&machine)
        return withUnsafeBytes(of: &machine.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }

    static func memory() -> (now: Int, most: Int)? {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let result = withUnsafeMutablePointer(to: &info) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
        }
        guard result == KERN_SUCCESS else { return nil }
        let now = Int(info.phys_footprint >> 20)
        return (now, max(now, Int(info.ledger_phys_footprint_peak >> 20)))
    }
}
#endif
