#if PHONE_BACKEND
import Foundation
import Python

/// The function that Swift hands to Python: an email's text in, the reader's answer as JSON out. Python's lock is given back while the model works,
/// so that the pages are answered meanwhile; only the calling thread waits. Nothing is thrown through C and nothing of the text is in an error.
enum PhoneBackendReaderCall {
    typealias Read = @Sendable (String) async -> String

    /// The reader that Python's function calls. It is let go when Python lets go of the function, such as when the backend is started again and is
    /// given a new one. Python holds the function for as long as a call to it runs.
    private final class Holder {
        let read: Read
        init(_ read: @escaping Read) { self.read = read }
    }

    /// What the waiting thread and the model's task share. The semaphore orders the write before the read.
    private final class Reply: @unchecked Sendable {
        let given = DispatchSemaphore(value: 0)
        var text = ""
    }

    private static let holderName = "waypoint.reader"

    /// Python keeps a pointer to this, so it is never freed.
    nonisolated(unsafe) private static let method: UnsafeMutablePointer<PyMethodDef> = {
        let method = UnsafeMutablePointer<PyMethodDef>.allocate(capacity: 1)
        method.initialize(to: PyMethodDef(ml_name: UnsafePointer(strdup("read_email")), ml_meth: call, ml_flags: Int32(METH_O), ml_doc: nil))
        return method
    }()
    nonisolated(unsafe) private static let capsuleName: UnsafePointer<CChar> = UnsafePointer(strdup(holderName))

    /// Call it on a thread that holds Python's lock.
    static func function(_ read: @escaping Read) throws -> PhonePythonObject {
        let holder = Unmanaged.passRetained(Holder(read)).toOpaque()
        guard let capsule = PhonePythonObject(ifMade: PyCapsule_New(holder, capsuleName, letGo)) else {
            Unmanaged<Holder>.fromOpaque(holder).release()
            throw PhonePythonFailure.raised()
        }
        return try PhonePythonObject(capsule.lend { PyCFunction_NewEx(method, $0, nil) })
    }

    private static let letGo: PyCapsule_Destructor = { capsule in
        guard let holder = PyCapsule_GetPointer(capsule, capsuleName) else { return PyErr_Clear() }
        Unmanaged<Holder>.fromOpaque(holder).release()
    }

    private static let call: PyCFunction = { capsule, argument in
        guard let holder = PyCapsule_GetPointer(capsule, capsuleName) else { return nil }
        var count = 0
        guard let argument, let characters = PyUnicode_AsUTF8AndSize(argument, &count) else {
            PyErr_Clear()
            PyErr_SetString(PyExc_ValueError, "The email's text could not be handed to Swift")
            return nil
        }
        let text = characters.withMemoryRebound(to: UInt8.self, capacity: count) { String(decoding: UnsafeBufferPointer(start: $0, count: count), as: UTF8.self) }
        let read = Unmanaged<Holder>.fromOpaque(holder).takeUnretainedValue().read
        let state = PyEval_SaveThread()
        let reply = Reply()
        Task.detached(priority: .userInitiated) {
            reply.text = await read(text)
            reply.given.signal()
        }
        reply.given.wait()
        PyEval_RestoreThread(state)
        var answer = reply.text
        return answer.withUTF8 { utf8 in utf8.withMemoryRebound(to: CChar.self) { PyUnicode_FromStringAndSize($0.baseAddress, $0.count) } }
    }
}
#endif
