#if PHONE_BACKEND
import XCTest
@testable import Waypoint

final class PhoneBackendFirstLaunchTests: XCTestCase {
    static let trip = "A made-up weekend in Lisbon"

    func testTheBackendAnswersWithNoServer() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let answer = try await phone.handle(PhoneBackendRequest(target: "/healthz"))
        XCTAssertEqual(answer.status, 200, String(decoding: answer.body, as: UTF8.self))
        let names = try await phone.tripNames()
        XCTAssertGreaterThan(names.count, 5)
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
    }

    func testManyRequestsLikeThePagesAtTheSameTimeAreAllAnswered() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let headers = ["Accept": "application/json", "Content-Type": "application/json", "Referer": PhoneBackendAddress.home.absoluteString, "User-Agent": "Mozilla/5.0 (iPhone)"]
        let targets = ["/", "/api/state", "/api/trips", "/api/people", "/api/loyalty", "/api/stats", "/api/review", "/api/reminders", "/healthz", "/api/flight-status"]
        let started = DispatchTime.now().uptimeNanoseconds
        let answers = try await withThrowingTaskGroup(of: String.self) { group in
            for target in Array(repeating: targets, count: 20).joined() {
                group.addTask { "\(target) \(try await phone.handle(PhoneBackendRequest(target: target, headers: headers)).status)" }
            }
            return try await group.reduce(into: [String: Int]()) { $0[$1, default: 0] += 1 }
        }
        XCTAssertEqual(answers, Dictionary(uniqueKeysWithValues: targets.map { ("\($0) 200", 20) }))
        PhoneBackendMeasures.add("200 requests at the same time: \((DispatchTime.now().uptimeNanoseconds - started) / 1_000_000) ms")
    }

    @MainActor
    func testTheRealWebAppShowsTheDemoTrips() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let trips = (try await phone.json("/api/trips")["trips"] as? [[String: Any]]) ?? []
        let today = String(ISO8601DateFormatter().string(from: Date()).prefix(10))
        let next = try XCTUnwrap(trips.filter { ($0["end_date"] as? String ?? "") > today }.min { ($0["start_date"] as? String ?? "") < ($1["start_date"] as? String ?? "") }?["name"] as? String)
        let page = try PhoneBackendPage(PhoneBackendPages(backend: phone))
        defer { page.close() }
        try await PhoneBackendMeasures.time("the page, from its first request to the trips on it") {
            page.open()
            try await page.waitForText(next)
        }
        add(try await page.picture("upcoming"))
        let about = try await page.run("return [location.origin, 'secure ' + isSecureContext, 'subtle crypto ' + !!(window.crypto && crypto.subtle), 'service worker ' + ('serviceWorker' in navigator), 'IndexedDB ' + !!window.indexedDB, 'stylesheets ' + document.styleSheets.length].join(', ');")
        PhoneBackendMeasures.add("the page: \(about ?? "unknown")")
        page.open("#trips")
        try await page.waitForText("\(trips.count) trips")
        add(try await page.picture("trips"))
        PhoneBackendMeasures.memory("memory with the page open")
        let problems = try await page.problems()
        XCTAssertEqual(problems, [])
    }

    @MainActor
    func testATripAddedByThePageAndASharedEmailAreKept() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let page = try PhoneBackendPage(PhoneBackendPages(backend: phone))
        defer { page.close() }
        page.open()
        try await page.waitForText("Upcoming")

        let added = try await page.fetch("POST", "/api/trips", ["name": Self.trip, "start_date": "2027-06-04", "end_date": "2027-06-06"])
        XCTAssertEqual(added.status, 200, "\(added.reply)")
        let names = try await phone.tripNames()
        XCTAssertTrue(names.contains(Self.trip), "\(names)")

        let email = Data(PhoneBackendEmails.flight.utf8).base64EncodedString()
        let filed = try await page.fetch("POST", "/api/review/share", ["kind": "file", "name": "Booking.eml", "file": email])
        XCTAssertEqual(filed.status, 200, "\(filed.reply)")
        XCTAssertEqual(filed.reply["bookings"] as? Int, 1, "\(filed.reply)")
        let waiting = try await page.fetch("POST", "/api/review/share", ["kind": "text", "text": "Hotel in Lisbon, no times yet"])
        XCTAssertEqual(waiting.status, 200, "\(waiting.reply)")
        XCTAssertEqual(waiting.reply["review"] as? Int, 1, "\(waiting.reply)")
        let trips = try await phone.handle(PhoneBackendRequest(target: "/api/trips"))
        XCTAssertTrue(String(decoding: trips.body, as: UTF8.self).contains(PhoneBackendEmails.code))

        let file = "Date,From,To,Flight_Number,Airline,Distance,Duration,Seat,Seat_Type,Class,Reason,Plane,Registration,Trip,Note,From_OID,To_OID,Airline_OID,Plane_OID\n2024-03-01,JFK,LHR,EX101,Example Air,3451,07:10,1A,W,Y,L,,,,,,,,\n"
        let read = try await page.run("const reply = await fetch('/api/import/preview', { method: 'POST', headers: { 'X-Waypoint': '1', 'Content-Type': 'application/octet-stream' }, body: new File([file], 'flights.csv') }); return reply.status + ' ' + await reply.text();", ["file": file]) as? String
        XCTAssertTrue(read?.contains("\"JFK\"") == true, read ?? "nothing")

        page.open("#review")
        try await page.waitForText("These emails need your help")
        add(try await page.picture("review"))
    }

    @MainActor
    func testEveryKindOfRequestBodyReachesTheBackendWhole() async throws {
        let seen = PhoneBackendSeen()
        let page = try PhoneBackendPage(PhoneBackendPages { request in
            await seen.keep(request)
            return PhoneBackendAnswer(status: 200, headers: [("Content-Type", request.target == "/" ? "text/html" : "application/json")], body: Data("{}".utf8))
        })
        defer { page.close() }
        page.open()
        try await page.waitForText("{}")
        let long = String(repeating: "x", count: 5000)
        let kinds: [(name: String, source: String, type: String, arrived: (Data) -> Bool)] = [
            ("text", "'x'.repeat(5000)", "text/plain", { $0 == Data(long.utf8) }),
            ("json", "JSON.stringify({ a: 'é'.repeat(100) })", "text/plain", { $0 == Data("{\"a\":\"\(String(repeating: "é", count: 100))\"}".utf8) }),
            ("bytes", "new Uint8Array(70000).fill(7)", "", { $0 == Data(repeating: 7, count: 70000) }),
            ("form", "new URLSearchParams({ a: 'b' })", "application/x-www-form-urlencoded", { $0 == Data("a=b".utf8) }),
            ("blob", "new Blob(['x'.repeat(5000)])", "", { $0 == Data(long.utf8) }),
            ("blob with a type", "new Blob(['x'.repeat(5000)], { type: 'text/csv' })", "text/csv", { $0 == Data(long.utf8) }),
            ("big file", "new File([new Uint8Array(3000000).fill(7)], 'a.gz')", "", { $0 == Data(repeating: 7, count: 3_000_000) }),
            ("empty blob", "new Blob([])", "", { $0.isEmpty }),
            ("file in a form", "(() => { const f = new FormData(); f.append('file', new Blob(['x'.repeat(5000)]), 'a.eml'); return f; })()", "multipart/form-data; boundary=", {
                let sent = String(decoding: $0, as: UTF8.self)
                return sent.contains("filename=\"a.eml\"") && sent.contains(long)
            }),
        ]
        var lost: [String] = []
        for method in ["POST", "PUT"] {
            for kind in kinds {
                for own in ["", "application/octet-stream"] {
                    let headers = own.isEmpty ? "{ 'X-Waypoint': '1' }" : "{ 'X-Waypoint': '1', 'Content-Type': '\(own)' }"
                    _ = try await page.run("await fetch('/api/body', { method: '\(method)', headers: \(headers), body: \(kind.source) });")
                    let request = await seen.last
                    let type = request?.header("Content-Type") ?? "", body = request?.body ?? Data()
                    guard request?.method == method, request?.header("X-Waypoint") == "1", type.lowercased().hasPrefix(own.isEmpty ? kind.type : own), kind.arrived(body) else {
                        lost.append("\(method) \(kind.name): \(body.count) bytes as “\(type)”")
                        continue
                    }
                }
            }
        }
        PhoneBackendMeasures.add("request bodies that did not arrive whole: \(lost.isEmpty ? "none" : lost.joined(separator: ", "))")
        XCTAssertEqual(lost, [])
    }

    func testSecretsAreSealedWithApplesCommonCrypto() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let made = try await phone.run("""
        import sys
        from waypoint.storage import fernet
        assert "cryptography" not in sys.modules
        answer = fernet.Fernet.__module__
        """)
        XCTAssertEqual(made, "waypoint.storage.phone_fernet")
        let opened = try await phone.run("""
        from waypoint.storage.fernet import Fernet
        answer = Fernet("\(PhoneBackendSealed.key)").decrypt(b"\(PhoneBackendSealed.token)").decode()
        """)
        XCTAssertEqual(opened, PhoneBackendSealed.text)
        let kept = try await phone.run("""
        from waypoint.storage.fernet import Fernet, InvalidToken
        fernet = Fernet(Fernet.generate_key())
        answer = []
        for length in (0, 1, 15, 16, 17, 100_000):
            data = bytes(n % 251 for n in range(length))
            token = fernet.encrypt(data)
            assert fernet.decrypt(token) == data
            try:
                Fernet(Fernet.generate_key()).decrypt(token)
            except InvalidToken:
                answer.append(length)
        """)
        XCTAssertEqual(kept, "[0, 1, 15, 16, 17, 100000]")
    }
}

extension PhoneBackendRequest {
    func header(_ name: String) -> String? { headers.first { $0.key.lowercased() == name.lowercased() }?.value }
}

actor PhoneBackendSeen {
    private(set) var last: PhoneBackendRequest?
    func keep(_ request: PhoneBackendRequest) { last = request }
}

enum PhoneBackendSealed {
    static let key = "MNs4bwTurLIkawr0IbpqhCk3uiOUbdYZBn-zwL29TLM="
    static let token = "gAAAAABrNZ_vo_WD0odLEwQNeAnBFjsh1ez-W6OPH4l2dwLFfQHq0LFXMkoFwYoLYpgCUIpnPVOVQPqjWUK3DZEj5JQoia4Xr5GzBA_f_E0CZnb4Ahn94jXSToSq5OLsGZ1YQKKv45HM"
    static let text = "a made-up secret, sealed on another machine"
}

enum PhoneBackendEmails {
    static let code = "QX7M2K"
    static let flight = """
    From: Example Air <reservations@example-air.example>
    To: traveller@gmail.example
    Subject: Your e-ticket receipt and itinerary QX7M2K
    Date: Mon, 12 Oct 2026 09:30:00 -0400
    Message-ID: <phone-backend-flight@example-air.example>
    MIME-Version: 1.0
    Content-Type: text/html; charset=utf-8

    <html><head>
    <script type="application/ld+json">
    {
      "@context": "http://schema.org",
      "@type": "FlightReservation",
      "reservationNumber": "QX7M2K",
      "reservationStatus": "http://schema.org/ReservationConfirmed",
      "underName": {"@type": "Person", "name": "Jane Doe"},
      "reservationFor": {
        "@type": "Flight",
        "flightNumber": "101",
        "airline": {"@type": "Airline", "name": "Example Air", "iataCode": "EX"},
        "departureAirport": {"@type": "Airport", "name": "John F. Kennedy", "iataCode": "JFK"},
        "departureTime": "2027-09-20T19:00:00-04:00",
        "departureTerminal": "7",
        "arrivalAirport": {"@type": "Airport", "name": "Heathrow", "iataCode": "LHR"},
        "arrivalTime": "2027-09-21T07:10:00+01:00"
      }
    }
    </script></head>
    <body><p>Hello Jane. Your trip to London is confirmed.</p></body></html>
    """
}
#endif
