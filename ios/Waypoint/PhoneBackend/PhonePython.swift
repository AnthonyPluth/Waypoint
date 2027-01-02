#if PHONE_BACKEND
import Foundation
import Python

struct PhonePythonFailure: Error, CustomStringConvertible {
    let description: String

    static func raised() -> PhonePythonFailure {
        guard let error = PhonePythonObject(ifMade: PyErr_GetRaisedException()) else {
            return PhonePythonFailure(description: "Python gave no result and no error")
        }
        guard let format = PhonePythonObject(ifMade: PyImport_ImportModule("traceback"))?.lend({ PhonePythonObject(ifMade: PyObject_GetAttrString($0, "format_exception")) }),
              let lines = error.lend({ error in format.lend { PhonePythonObject(ifMade: PyObject_CallOneArg($0, error)) } }),
              let nothing = PhonePythonObject(ifMade: PyUnicode_FromString("")),
              let text = lines.lend({ lines in nothing.lend { PhonePythonObject(ifMade: PyUnicode_Join($0, lines)) } }),
              let description = text.lend({ PyUnicode_AsUTF8AndSize($0, nil).map { String(cString: $0) } }) else {
            PyErr_Clear()
            return PhonePythonFailure(description: "Python raised an error that could not be read")
        }
        return PhonePythonFailure(description: description)
    }
}

final class PhonePythonObject {
    typealias Pointer = UnsafeMutablePointer<PyObject>

    private let pointer: Pointer

    init?(ifMade owned: Pointer?) {
        guard let owned else { return nil }
        pointer = owned
    }

    init(_ owned: Pointer?) throws {
        guard let owned else { throw PhonePythonFailure.raised() }
        pointer = owned
    }

    deinit { Py_DecRef(pointer) }

    func lend<T>(_ body: (Pointer) throws -> T) rethrows -> T { try withExtendedLifetime(self) { try body(pointer) } }

    convenience init(text: String) throws {
        var text = text
        try self.init(text.withUTF8 { utf8 in
            utf8.withMemoryRebound(to: CChar.self) { PyUnicode_FromStringAndSize($0.baseAddress, $0.count) }
        })
    }

    convenience init(number: Int) throws { try self.init(PyLong_FromLong(number)) }

    convenience init(data: Data) throws {
        try self.init(data.withUnsafeBytes { PyBytes_FromStringAndSize($0.bindMemory(to: CChar.self).baseAddress, $0.count) })
    }

    convenience init(pairs: [String: String]) throws {
        try self.init(PyDict_New())
        for (name, value) in pairs {
            let name = try PhonePythonObject(text: name), value = try PhonePythonObject(text: value)
            let kept = lend { pairs in name.lend { name in value.lend { value in PyDict_SetItem(pairs, name, value) } } }
            guard kept == 0 else { throw PhonePythonFailure.raised() }
        }
    }

    static func module(_ name: String) throws -> PhonePythonObject { try PhonePythonObject(PyImport_ImportModule(name)) }

    func attribute(_ name: String) throws -> PhonePythonObject { try PhonePythonObject(lend { PyObject_GetAttrString($0, name) }) }

    func call(_ arguments: PhonePythonObject...) throws -> PhonePythonObject {
        let tuple = try PhonePythonObject(PyTuple_New(arguments.count))
        for (index, argument) in arguments.enumerated() {
            let kept = tuple.lend { tuple in
                argument.lend { argument in
                    Py_IncRef(argument)
                    return PyTuple_SetItem(tuple, index, argument)
                }
            }
            guard kept == 0 else { throw PhonePythonFailure.raised() }
        }
        return try PhonePythonObject(lend { called in tuple.lend { PyObject_CallObject(called, $0) } })
    }

    func items() throws -> [PhonePythonObject] {
        let count = lend { PyObject_Size($0) }
        guard count >= 0 else { throw PhonePythonFailure.raised() }
        return try (0..<count).map { index in try PhonePythonObject(lend { PySequence_GetItem($0, index) }) }
    }

    func number() throws -> Int {
        let value = lend { PyLong_AsLong($0) }
        guard value != -1 || PyErr_Occurred() == nil else { throw PhonePythonFailure.raised() }
        return value
    }

    func text() throws -> String {
        try lend {
            var count = 0
            guard let characters = PyUnicode_AsUTF8AndSize($0, &count) else { throw PhonePythonFailure.raised() }
            return characters.withMemoryRebound(to: UInt8.self, capacity: count) { String(decoding: UnsafeBufferPointer(start: $0, count: count), as: UTF8.self) }
        }
    }

    func data() throws -> Data {
        try lend {
            var bytes: UnsafeMutablePointer<CChar>?
            var count = 0
            guard PyBytes_AsStringAndSize($0, &bytes, &count) == 0 else { throw PhonePythonFailure.raised() }
            return bytes.map { Data(bytes: $0, count: count) } ?? Data()
        }
    }
}

enum PhonePython {
    static func start(app: String, home: String, searchPaths: [String]) throws {
        PySys_AddAuditHook(refuseListening, nil)
        guard let config = PyInitConfig_Create() else { throw PhonePythonFailure(description: "Python's configuration could not be made") }
        defer { PyInitConfig_Free(config) }
        func check(_ result: Int32) throws {
            guard result != 0 else { return }
            var message: UnsafePointer<CChar>?
            PyInitConfig_GetError(config, &message)
            throw PhonePythonFailure(description: message.map { String(cString: $0) } ?? "Python did not start")
        }
        for (name, value) in [("utf8_mode", 1), ("site_import", 0), ("write_bytecode", 0), ("install_signal_handlers", 0), ("use_system_logger", 0)] {
            try check(PyInitConfig_SetInt(config, name, Int64(value)))
        }
        try check(PyInitConfig_SetStr(config, "executable", app))
        try check(PyInitConfig_SetStr(config, "home", home))
        var paths: [UnsafeMutablePointer<CChar>?] = searchPaths.map { strdup($0) }
        defer { paths.forEach { free($0) } }
        try check(PyInitConfig_SetStrList(config, "module_search_paths", paths.count, &paths))
        try check(Py_InitializeFromInitConfig(config))
    }

    static func run(_ source: String) throws -> String {
        let names = try PhonePythonObject(PyDict_New())
        return try names.lend { names in
            _ = try PhonePythonObject(PyRun_StringFlags(source, 257, names, names, nil))
            guard let answer = PyDict_GetItemString(names, "answer") else { return "" }
            return try PhonePythonObject(PyObject_Str(answer)).text()
        }
    }

    private static let refuseListening: Py_AuditHookFunction = { event, _, _ in
        guard let event, strcmp(event, "socket.bind") == 0 else { return 0 }
        PyErr_SetString(PyExc_PermissionError, "Waypoint opens no listening socket on the phone")
        return -1
    }
}

final class PhonePythonThreads: @unchecked Sendable {
    private let turn = NSCondition()
    private var jobs: [() -> Void] = []

    func start(count: Int, stack: Int, _ startPython: @escaping @Sendable () throws -> Void) async throws {
        try await withCheckedThrowingContinuation { (started: CheckedContinuation<Void, Error>) in
            thread(stack: stack) {
                let result = Result(catching: startPython)
                let state = Py_IsInitialized() == 0 ? nil : PyEval_SaveThread()
                started.resume(with: result)
                guard let state, case .success = result else { return }
                self.work(state)
            }
        }
        for _ in 1..<count {
            thread(stack: stack) {
                _ = PyGILState_Ensure()
                guard let state = PyEval_SaveThread() else { return }
                self.work(state)
            }
        }
    }

    func run<T: Sendable>(_ job: @escaping @Sendable () throws -> T) async throws -> T {
        try await withCheckedThrowingContinuation { done in
            turn.lock()
            jobs.append { done.resume(with: Result(catching: job)) }
            turn.signal()
            turn.unlock()
        }
    }

    private func thread(stack: Int, _ body: @escaping @Sendable () -> Void) {
        let thread = Thread(block: body)
        thread.stackSize = stack
        thread.qualityOfService = .userInitiated
        thread.name = "Waypoint Python"
        thread.start()
    }

    private func work(_ first: UnsafeMutablePointer<PyThreadState>) {
        var state = first
        while true {
            turn.lock()
            while jobs.isEmpty { turn.wait() }
            var job: (() -> Void)? = jobs.removeFirst()
            turn.unlock()
            PyEval_RestoreThread(state)
            autoreleasepool {
                job?()
                job = nil
            }
            state = PyEval_SaveThread()
        }
    }
}
#endif
