#if PHONE_BACKEND
import Foundation
import Python

struct PhonePythonFailure: Error, CustomStringConvertible {
    let description: String

    static func raised() -> PhonePythonFailure {
        guard let error = PyErr_GetRaisedException() else { return PhonePythonFailure(description: "Python gave no result and no error") }
        defer { Py_DecRef(error) }
        guard let traceback = PyImport_ImportModule("traceback"), let format = PyObject_GetAttrString(traceback, "format_exception"),
              let arguments = PyTuple_New(1) else { return PhonePythonFailure(description: "Python raised an error that could not be read") }
        Py_IncRef(error)
        PyTuple_SetItem(arguments, 0, error)
        guard let lines = PyObject_CallObject(format, arguments), let empty = PyUnicode_FromString(""), let text = PyUnicode_Join(empty, lines),
              let characters = PyUnicode_AsUTF8AndSize(text, nil) else { return PhonePythonFailure(description: "Python raised an error that could not be read") }
        return PhonePythonFailure(description: String(cString: characters))
    }
}

final class PhonePythonObject {
    let pointer: UnsafeMutablePointer<PyObject>

    init(_ owned: UnsafeMutablePointer<PyObject>?) throws {
        guard let owned else { throw PhonePythonFailure.raised() }
        pointer = owned
    }

    deinit { Py_DecRef(pointer) }

    convenience init(text: String) throws {
        var text = text
        try self.init(text.withUTF8 { utf8 in
            utf8.withMemoryRebound(to: CChar.self) { PyUnicode_FromStringAndSize($0.baseAddress, $0.count) }
        })
    }

    convenience init(data: Data) throws {
        try self.init(data.withUnsafeBytes { PyBytes_FromStringAndSize($0.bindMemory(to: CChar.self).baseAddress, $0.count) })
    }

    convenience init(pairs: [String: String]) throws {
        try self.init(PyDict_New())
        for (name, value) in pairs {
            guard PyDict_SetItem(pointer, try PhonePythonObject(text: name).pointer, try PhonePythonObject(text: value).pointer) == 0 else {
                throw PhonePythonFailure.raised()
            }
        }
    }

    static func module(_ name: String) throws -> PhonePythonObject { try PhonePythonObject(PyImport_ImportModule(name)) }

    func attribute(_ name: String) throws -> PhonePythonObject { try PhonePythonObject(PyObject_GetAttrString(pointer, name)) }

    func call(_ arguments: PhonePythonObject...) throws -> PhonePythonObject {
        let tuple = try PhonePythonObject(PyTuple_New(arguments.count))
        for (index, argument) in arguments.enumerated() {
            Py_IncRef(argument.pointer)
            guard PyTuple_SetItem(tuple.pointer, index, argument.pointer) == 0 else { throw PhonePythonFailure.raised() }
        }
        return try PhonePythonObject(PyObject_CallObject(pointer, tuple.pointer))
    }

    func items() throws -> [PhonePythonObject] {
        let count = PyObject_Size(pointer)
        guard count >= 0 else { throw PhonePythonFailure.raised() }
        return try (0..<count).map { try PhonePythonObject(PySequence_GetItem(pointer, $0)) }
    }

    func number() throws -> Int {
        let value = PyLong_AsLong(pointer)
        guard value != -1 || PyErr_Occurred() == nil else { throw PhonePythonFailure.raised() }
        return value
    }

    func text() throws -> String {
        var count = 0
        guard let characters = PyUnicode_AsUTF8AndSize(pointer, &count) else { throw PhonePythonFailure.raised() }
        return characters.withMemoryRebound(to: UInt8.self, capacity: count) { String(decoding: UnsafeBufferPointer(start: $0, count: count), as: UTF8.self) }
    }

    func data() throws -> Data {
        var bytes: UnsafeMutablePointer<CChar>?
        var count = 0
        guard PyBytes_AsStringAndSize(pointer, &bytes, &count) == 0 else { throw PhonePythonFailure.raised() }
        return bytes.map { Data(bytes: $0, count: count) } ?? Data()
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
        _ = try PhonePythonObject(PyRun_StringFlags(source, 257, names.pointer, names.pointer, nil))
        guard let answer = PyDict_GetItemString(names.pointer, "answer") else { return "" }
        return try PhonePythonObject(PyObject_Str(answer)).text()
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

    func run<T>(_ job: @escaping () throws -> T) async throws -> T {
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
            let job = jobs.removeFirst()
            turn.unlock()
            PyEval_RestoreThread(state)
            autoreleasepool { job() }
            state = PyEval_SaveThread()
        }
    }
}
#endif
