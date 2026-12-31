#if PHONE_BACKEND
import XCTest
@testable import Waypoint

final class PhoneBackendPythonTests: XCTestCase {
    func testPythonRunsInTheAppsProcess() async throws {
        let python = try await PhoneBackendUnderTest.python()
        let said = try await python.run("""
        import os, platform, sqlite3, sys
        answer = f"{sys.version_info[0]}.{sys.version_info[1]} {sys.platform} {os.getpid()} {platform.machine()}"
        details = (sys.version, sys.prefix, sys.path, sqlite3.sqlite_version)
        """)
        XCTAssertTrue(said.hasPrefix("3.14 ios \(ProcessInfo.processInfo.processIdentifier) "), said)
        PhoneBackendMeasures.add("Python: " + (try await python.run("import sys, sqlite3, ssl; answer = f'{sys.version.split()[0]}, SQLite {sqlite3.sqlite_version}, {ssl.OPENSSL_VERSION}'")))
    }

    func testTheCompiledModulesOfTheStandardLibraryLoad() async throws {
        let python = try await PhoneBackendUnderTest.python()
        let failed = try await python.run("""
        import importlib, os, sys
        folder = next(path for path in sys.path if path.endswith("lib-dynload"))
        answer = []
        for name in sorted({each.split(".")[0] for each in os.listdir(folder)}):
            try:
                importlib.import_module(name)
            except Exception as e:
                answer.append(f"{name}: {type(e).__name__}: {e}")
        found = os.listdir(folder)
        assert len(found) > 40 and all(each.endswith(".fwork") for each in found), found
        """)
        XCTAssertEqual(failed, "[]")
    }

    func testADatabaseIsKeptInTheAppsOwnFolderThroughSqlalchemy() async throws {
        let python = try await PhoneBackendUnderTest.python()
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("phone-backend-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let said = try await PhoneBackendMeasures.time("import SQLAlchemy and use a database") {
            try await python.run("""
            import sqlalchemy as sa
            engine = sa.create_engine("sqlite+pysqlite:///\(folder.path)/a.sqlite3")
            things = sa.Table("things", sa.MetaData(), sa.Column("id", sa.Integer, primary_key=True), sa.Column("name", sa.String))
            with engine.begin() as conn:
                things.create(conn)
                conn.execute(things.insert(), [{"name": "one"}, {"name": "two"}])
            with engine.connect() as conn:
                answer = [row.name for row in conn.execute(sa.select(things).order_by(things.c.id.desc()))]
            engine.dispose()
            """)
        }
        XCTAssertEqual(said, "['two', 'one']")
        XCTAssertTrue(FileManager.default.fileExists(atPath: folder.appendingPathComponent("a.sqlite3").path))
    }

    func testThePackagesTheBackendNeedsImport() async throws {
        let python = try await PhoneBackendUnderTest.python()
        let failed = try await python.run("""
        import importlib
        answer = []
        for name in ["alembic", "certifi", "dateutil.relativedelta", "h2", "httpx", "jwt", "mako", "markupsafe", "sqlalchemy", "tzdata", "zoneinfo"]:
            try:
                importlib.import_module(name)
            except Exception as e:
                answer.append(f"{name}: {type(e).__name__}: {e}")
        """)
        XCTAssertEqual(failed, "[]")
    }

    func testCallsRunAtTheSameTimeOnTheirOwnThreads() async throws {
        let python = try await PhoneBackendUnderTest.python()
        let threads = try await withThrowingTaskGroup(of: String.self) { group in
            for _ in 0..<24 { group.addTask { try await python.run("import threading, time; time.sleep(0.02); answer = threading.get_ident()") } }
            return try await group.reduce(into: Set<String>()) { $0.insert($1) }
        }
        XCTAssertGreaterThan(threads.count, 1)
        XCTAssertLessThanOrEqual(threads.count, 4)
    }

    func testWhatSwiftHandsToPythonIsStillThereWhenPythonReadsIt() async throws {
        let python = try await PhoneBackendUnderTest.python()
        for size in [1, 20, 200, 5000] {
            let sent = ["Accept": String(repeating: "a", count: size), "Referer": String(repeating: "’", count: size), "X": ""]
            let said = try await withThrowingTaskGroup(of: [String: String].self) { group in
                for _ in 0..<40 { group.addTask { try await python.echo(sent) } }
                return try await group.reduce(into: [[String: String]]()) { $0.append($1) }
            }
            XCTAssertEqual(said, Array(repeating: sent, count: 40))
        }
    }

    func testAnErrorInPythonIsAnErrorHereAndNotACrash() async throws {
        let python = try await PhoneBackendUnderTest.python()
        do {
            _ = try await python.run("raise ValueError('a made-up problem')")
            XCTFail("The error was lost.")
        } catch {
            XCTAssertTrue("\(error)".contains("ValueError: a made-up problem"), "\(error)")
        }
    }

    func testAppleCommonCryptoIsThereForPython() async throws {
        let python = try await PhoneBackendUnderTest.python()
        let sealed = try await python.run("""
        import ctypes
        crypt = ctypes.CDLL(None).CCCrypt
        crypt.restype = ctypes.c_int32
        crypt.argtypes = [ctypes.c_uint32] * 3 + [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        out, moved = ctypes.create_string_buffer(16), ctypes.c_size_t(0)
        status = crypt(0, 0, 2, bytes(range(16)), 16, None, bytes.fromhex("00112233445566778899aabbccddeeff"), 16, out, 16, ctypes.byref(moved))
        answer = (status, moved.value, out.raw.hex())
        """)
        XCTAssertEqual(sealed, "(0, 16, '69c4e0d86a7b0430d8cdb78070b4c55a')")
    }

    func testTheAppListensOnNoSocketAndPythonCannotOpenOne() async throws {
        let python = try await PhoneBackendUnderTest.python()
        do {
            _ = try await python.run("import socket; socket.socket().bind(('127.0.0.1', 0))")
            XCTFail("Python opened a listening socket.")
        } catch {
            XCTAssertTrue("\(error)".contains("Waypoint opens no listening socket on the phone"), "\(error)")
        }
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        let mine = socket(AF_INET, SOCK_STREAM, 0)
        defer { close(mine) }
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
        XCTAssertEqual(listen(mine, 1), 0)
        XCTAssertEqual(PhoneBackendSockets.listening(), [mine])
    }
}
#endif
