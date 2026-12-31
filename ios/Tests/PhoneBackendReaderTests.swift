#if PHONE_BACKEND
import XCTest
@testable import Waypoint

final class PhoneBackendReaderTests: XCTestCase {
    private static let email = """
    Example Air. Your trip is booked. Booking code QX7M2K.
    EX 101 on 20 September 2027 leaves New York (JFK) at 19:00 and lands in London (LHR) at 07:10 on 21 September 2027.
    EX 102 on 27 September 2027 leaves London (LHR) at 11:00 and lands in New York (JFK) at 14:05.
    """
    private static let out = "EX 101 on 20 September 2027 leaves New York (JFK) at 19:00"
    private static let back = "EX 102 on 27 September 2027 leaves London (LHR) at 11:00"

    private static func flight(_ number: String, _ from: String, _ to: String, _ start: (String, String), _ end: (String, String)) -> ModelTestItem {
        ModelTestItem([.kind: ["flight"], .company: ["Example Air"], .confirmation: ["QX7M2K"], .flightNumber: [number], .from: [from], .to: [to],
                       .startDate: [start.0], .startTime: [start.1], .endDate: [end.0], .endTime: [end.1]])
    }

    private static let first = flight("EX101", "JFK", "LHR", ("2027-09-20", "19:00"), ("2027-09-21", "07:10"))
    private static let second = flight("EX 102", "LHR", "JFK", ("2027-09-27", "11:00"), ("2027-09-27", "14:05"))

    private func model(_ lines: [(ModelTestKind, String)], mail: ModelTestMail = .newBooking,
                       details: @escaping @Sendable (String) throws -> [ModelTestItem]) -> FakeModel {
        let model = FakeModel(), listed = lines.map { ModelTestFound.Booking(kind: $0.0, line: $0.1) }
        model.found = { _ in ModelTestFound(mail: mail, bookings: listed) }
        model.answer = { request in
            guard case .details(_, let line) = request.kind else { return [] }
            return try details(line)
        }
        return model
    }

    private func read(_ model: (any ModelTestReader)?, _ text: String = email) async -> PhoneBackendEmailReader.Answer {
        await PhoneBackendEmailReader(model: model, asker: ModelTestAsker(limit: .seconds(5), pauses: [])).answer(text)
    }

    // MARK: What the backend is told

    func testEveryFlightIsGivenWithTheKeysThatOllamasAnswersHave() async throws {
        let answer = await read(model([(.flight, Self.out), (.flight, Self.back)]) { $0 == Self.out ? [Self.first] : [Self.second] })
        XCTAssertEqual(answer, PhoneBackendEmailReader.Answer(bookings: [
            ["kind": "flight", "provider": "Example Air", "confirmation": "QX7M2K", "flight_number": "EX 101", "origin": "JFK", "destination": "LHR",
             "start_local": "2027-09-20T19:00", "end_local": "2027-09-21T07:10"],
            ["kind": "flight", "provider": "Example Air", "confirmation": "QX7M2K", "flight_number": "EX 102", "origin": "LHR", "destination": "JFK",
             "start_local": "2027-09-27T11:00", "end_local": "2027-09-27T14:05"],
        ], leftOut: 0, inParts: false))
        let said = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(answer.json.utf8)) as? [String: Any])
        XCTAssertEqual(Set(said.keys), ["bookings", "left_out", "in_parts"])
        XCTAssertEqual(PhoneBackendEmailReader.Answer(reason: .limited).json, #"{"reason":"limited"}"#)
    }

    func testATimeThatTheEmailDoesNotGiveIsLeftOutAndTheDayIsKept() async {
        let text = "Hotel Example, Rua Inventada 1, Lisbon. Your stay is confirmed: 4 June 2027 to 6 June 2027. Booking code HX52QP."
        let stay = ModelTestItem([.kind: ["hotel"], .company: ["Hotel Example"], .from: ["Hotel Example"], .address: ["Rua Inventada 1, Lisbon"],
                                  .confirmation: ["HX52QP"], .startDate: ["2027-06-04"], .startTime: ["none"], .endDate: ["2027-06-06"], .endTime: ["none"]])
        let answer = await read(model([(.hotel, text)]) { _ in [stay] }, text)
        XCTAssertEqual(answer.bookings, [["kind": "hotel", "provider": "Hotel Example", "origin": "Hotel Example", "address": "Rua Inventada 1, Lisbon",
                                          "confirmation": "HX52QP", "start_local": "2027-06-04", "end_local": "2027-06-06"]])
        XCTAssertEqual(answer.leftOut, 0)
    }

    func testABookingThatCouldNotBeReadOrIsNotInTheEmailIsCounted() async {
        let one = await read(model([(.flight, Self.out), (.flight, Self.back)]) { line in
            guard line == Self.out else { throw ModelTestFailure.guardrail }
            return [Self.first]
        })
        XCTAssertEqual(one.bookings?.count, 1)
        XCTAssertEqual(one.leftOut, 1)

        let madeUp = Self.flight("ZZ 900", "CDG", "NRT", ("2027-01-02", "03:33"), ("2027-01-03", "04:44"))
        let checked = await read(model([(.flight, Self.out), (.flight, Self.back), (.car, "A rental car nobody wrote about")]) { $0 == Self.out ? [Self.first] : [madeUp] })
        XCTAssertEqual(checked.bookings?.count, 1)
        XCTAssertEqual(checked.leftOut, 2)
    }

    func testASecondCopyIsNotCountedAndAnEmailWithNothingListedGivesNothing() async {
        let twice = await read(model([(.flight, Self.out), (.flight, Self.out), (.flight, "EX 101 JFK LHR 20 September 2027")]) { _ in [Self.first] })
        XCTAssertEqual(twice.bookings?.count, 1)
        XCTAssertEqual(twice.leftOut, 0)
        for mail in ModelTestMail.allCases {
            let empty = await read(model([], mail: mail) { _ in [] })
            XCTAssertEqual(empty, PhoneBackendEmailReader.Answer(bookings: [], leftOut: 0, inParts: false), mail.rawValue)
        }
    }

    // MARK: An email taken for one that holds no booking

    private static let halfCancelled = """
    Example Air. Part of your trip is cancelled. Booking code QX7M2K.
    Cancelled: EX 101 on 20 September 2027 leaves New York (JFK) at 19:00 and lands in London (LHR) at 07:10 on 21 September 2027.
    Still booked: EX 102 on 27 September 2027 leaves London (LHR) at 11:00 and lands in New York (JFK) at 14:05.
    """

    func testATripOfWhichHalfIsCancelledKeepsWhatTheModelListed() async throws {
        let model = model([(.flight, Self.out), (.flight, Self.back)], mail: .cancelledBooking) { $0 == Self.out ? [Self.first] : [Self.second] }
        let answer = await read(model, Self.halfCancelled)
        XCTAssertEqual(answer.bookings?.map { $0["flight_number"] }, ["EX 101", "EX 102"])
        XCTAssertEqual(answer.leftOut, 0)
        XCTAssertEqual(answer.takenFor, [.cancellation])
        XCTAssertEqual(model.asked.count, 3)
        let said = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(answer.json.utf8)) as? [String: Any])
        XCTAssertEqual(said["taken_for"] as? [String], ["cancellation"])

        let standing = await read(self.model([(.flight, Self.back)], mail: .cancelledBooking) { _ in [Self.second] }, Self.halfCancelled)
        XCTAssertEqual(standing.bookings?.map { $0["flight_number"] }, ["EX 102"])
        XCTAssertEqual(standing.takenFor, [.cancellation])
    }

    func testEachKindOfEmailThatHoldsNoBookingHasOneFixedWordAndTheOthersNone() async {
        let words: [ModelTestMail: PhoneBackendEmailReader.TakenFor] = [.cancelledBooking: .cancellation, .advertisement: .advertisement, .accountStatement: .statement]
        for mail in ModelTestMail.allCases {
            let answer = await read(model([(.flight, Self.out)], mail: mail) { _ in [Self.first] })
            XCTAssertEqual(answer.bookings?.count, 1, mail.rawValue)
            XCTAssertEqual(answer.takenFor, words[mail].map { [$0] }, mail.rawValue)
            XCTAssertEqual(mail.holdsBookings, words[mail] == nil, mail.rawValue)
        }
        XCTAssertEqual(PhoneBackendEmailReader.TakenFor.allCases.map(\.rawValue), ["cancellation", "advertisement", "statement"])
    }

    func testABookingOfSuchAnEmailThatFailsACheckIsStillCounted() async {
        let madeUp = Self.flight("ZZ 900", "CDG", "NRT", ("2027-01-02", "03:33"), ("2027-01-03", "04:44"))
        let lines = [(ModelTestKind.flight, Self.out), (.flight, Self.back), (.car, "A rental car nobody wrote about")]
        let checked = await read(model(lines, mail: .cancelledBooking) { line in
            guard line == Self.out else { throw ModelTestFailure.guardrail }
            return [madeUp]
        })
        XCTAssertEqual(checked, PhoneBackendEmailReader.Answer(bookings: [], leftOut: 3, inParts: false, takenFor: [.cancellation]))
    }

    func testEachPartOfALongEmailIsTakenForWhatItIs() async {
        let filler = String(repeating: "Please read the small print of this made-up airline with care.\n", count: 250)
        let text = Self.out + ", lands in London (LHR) at 07:10 on 21 September 2027. Booking code QX7M2K.\n" + filler + Self.back + ", lands in New York (JFK) at 14:05.\n"
        func answer(first: ModelTestMail, last: ModelTestMail) async -> PhoneBackendEmailReader.Answer {
            let model = FakeModel()
            model.found = { request in
                if request.text.contains(Self.out) { return ModelTestFound(mail: first, bookings: [.init(kind: .flight, line: Self.out)]) }
                if request.text.contains(Self.back) { return ModelTestFound(mail: last, bookings: [.init(kind: .flight, line: Self.back)]) }
                return ModelTestFound(mail: .accountStatement, bookings: [])
            }
            model.answer = { request in
                guard case .details(_, let line) = request.kind else { return [] }
                return line == Self.out ? [Self.first] : [Self.second]
            }
            return await read(model, text)
        }
        for (first, last, taken) in [(ModelTestMail.newBooking, ModelTestMail.cancelledBooking, [PhoneBackendEmailReader.TakenFor.cancellation]),
                                     (.advertisement, .reminder, [.advertisement]), (.advertisement, .cancelledBooking, [.cancellation, .advertisement])] {
            let answer = await answer(first: first, last: last)
            XCTAssertEqual(answer.bookings?.map { $0["flight_number"] }, ["EX 101", "EX 102"], "\(first) \(last)")
            XCTAssertEqual(answer.takenFor, taken, "\(first) \(last)")
            XCTAssertEqual([answer.leftOut, answer.inParts == true ? 1 : 0], [0, 1])
        }
        let whole = await answer(first: .newBooking, last: .changedBooking)
        XCTAssertNil(whole.takenFor)
    }

    func testAnEmailThatWasNotReadGivesOneFixedWordAndNothingOfTheEmail() async {
        let failures: [(ModelTestFailure, PhoneBackendEmailReader.Reason)] = [
            (.modelMissing, .unavailable), (.rateLimited(wait: 900), .limited), (.modelTimedOut, .slow), (.tookTooLong(seconds: 180), .slow),
            (.guardrail, .unreadable), (.refused, .unreadable), (.unsupportedLanguage, .unreadable), (.other(Self.email), .unreadable),
        ]
        for (failure, reason) in failures {
            let model = FakeModel()
            model.found = { _ in throw failure }
            let answer = await read(model)
            XCTAssertEqual(answer.json, "{\"reason\":\"\(reason.rawValue)\"}")
        }
        let none = await read(nil)
        XCTAssertEqual(none, PhoneBackendEmailReader.Answer(reason: .unavailable))
        for state in [ModelTestStatus.needsNewerSystem, .notEligible, .turnedOff, .notReady, .unavailable] {
            let model = FakeModel()
            model.state = state
            let answer = await read(model)
            XCTAssertEqual(answer, PhoneBackendEmailReader.Answer(reason: .unavailable))
            XCTAssertEqual(model.asked, [])
        }
    }

    func testAModelThatNeverAnswersIsSlowAndAShortEmailIsNotAskedForAgain() async {
        let model = FakeModel()
        model.found = { _ in
            try await Task.sleep(for: .seconds(60))
            return ModelTestFound(mail: .other, bookings: [])
        }
        let answer = await PhoneBackendEmailReader(model: model, asker: ModelTestAsker(limit: .milliseconds(50), pauses: [])).answer(Self.email)
        XCTAssertEqual(answer, PhoneBackendEmailReader.Answer(reason: .slow))
        XCTAssertEqual(model.asked.count, 1)
    }

    func testAnEmailThatDoesNotFitIsReadInPartsAndSaysSo() async {
        let filler = String(repeating: "Please read the small print of this made-up airline with care.\n", count: 250)
        let text = Self.out + ", lands in London (LHR) at 07:10 on 21 September 2027. Booking code QX7M2K.\n" + filler + Self.back + ", lands in New York (JFK) at 14:05.\n"
        let model = FakeModel()
        model.found = { request in
            let lines = [Self.out, Self.back].filter(request.text.contains)
            return ModelTestFound(mail: .newBooking, bookings: lines.map { ModelTestFound.Booking(kind: .flight, line: $0) })
        }
        model.answer = { request in
            guard case .details(_, let line) = request.kind else { return [] }
            return line == Self.out ? [Self.first] : [Self.second]
        }
        let answer = await read(model, text)
        XCTAssertEqual(answer.bookings?.map { $0["flight_number"] }, ["EX 101", "EX 102"])
        XCTAssertEqual(answer.leftOut, 0)
        XCTAssertEqual(answer.inParts, true)
        XCTAssertFalse(model.asked.contains { $0.text == text })
    }

    func testItAsksAsMethodDDoesAndNeverStreams() async {
        let streamed = FakeCount()
        let model = model([(.flight, Self.out)]) { _ in [Self.first] }
        let found = model.found
        model.found = { request in
            if ModelTestGrowth.heard != nil { _ = streamed.next() }
            return try await found(request)
        }
        _ = await read(model)
        XCTAssertEqual(model.asked, [ModelTestRequest(kind: .everyBooking, text: Self.email), ModelTestRequest(kind: .details(.flight, line: Self.out), text: Self.email)])
        XCTAssertEqual(streamed.next(), 1)
        XCTAssertEqual(ModelTestAsker().limit, .seconds(180))
    }

    // MARK: The call from Python

    private func use(_ read: @escaping PhoneBackendReaderCall.Read, in phone: PhoneBackend) async throws {
        try await phone.threads.run {
            _ = try PhonePythonObject.module("waypoint.server.phone").attribute("use_reader").call(PhoneBackendReaderCall.function(read))
        }
    }

    private func share(_ text: String, with phone: PhoneBackend) async throws -> (status: Int, reply: [String: Any]) {
        let body = try JSONSerialization.data(withJSONObject: ["kind": "text", "text": text])
        let answer = try await phone.handle(PhoneBackendRequest(method: "POST", target: "/api/review/share", headers: ["X-Waypoint": "1", "Content-Type": "application/json"], body: body))
        return (answer.status, try JSONSerialization.jsonObject(with: answer.body) as? [String: Any] ?? [:])
    }

    func testTheTextReachesSwiftWholeAndTheAnswerPython() async throws {
        let phone = try await PhoneBackendUnderTest.python()
        let sent = "Zoë’s stay\u{0} 東京 \u{1F6EB}\n" + String(repeating: "é", count: 70_000)
        let said = try await phone.threads.run {
            try PhoneBackendReaderCall.function { "\($0.count) \($0)" }.call(PhonePythonObject(text: sent)).text()
        }
        XCTAssertEqual(said, "\(sent.count) \(sent)")
    }

    func testWhatIsNoTextIsAnErrorInPythonAndNotACrash() async throws {
        let phone = try await PhoneBackendUnderTest.python()
        do {
            _ = try await phone.threads.run { try PhoneBackendReaderCall.function { $0 }.call(PhonePythonObject(data: Data("a made-up secret".utf8))).text() }
            XCTFail("The error was lost.")
        } catch {
            XCTAssertTrue("\(error)".contains("ValueError: The email's text could not be handed to Swift"), "\(error)")
            XCTAssertFalse("\(error)".contains("a made-up secret"), "\(error)")
        }
    }

    func testOtherRequestsAreAnsweredWhileTheModelWorks() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let (asked, ask) = AsyncStream<Void>.makeStream(), (allowed, allow) = AsyncStream<Void>.makeStream()
        let gaveUp = FakeCount()
        try await use({ _ in
            ask.finish()
            await withTaskGroup(of: Void.self) { group in
                group.addTask { for await _ in allowed {} }
                group.addTask { if (try? await Task.sleep(for: .seconds(20))) != nil { _ = gaveUp.next() } }
                await group.next()
                group.cancelAll()
            }
            return #"{"bookings":[],"left_out":0,"in_parts":false}"#
        }, in: phone)
        async let shared = share("A made-up note about nothing that is booked.", with: phone)
        for await _ in asked {}
        for target in ["/healthz", "/api/trips", "/api/review"] {
            let answer = try await phone.handle(PhoneBackendRequest(target: target))
            XCTAssertEqual(answer.status, 200, target)
        }
        let added = try await phone.handle(PhoneBackendRequest(method: "POST", target: "/api/trips", headers: ["X-Waypoint": "1", "Content-Type": "application/json"],
                                                              body: Data(#"{"name":"Made while the model worked","start_date":"2027-07-01","end_date":"2027-07-02"}"#.utf8)))
        XCTAssertEqual(added.status, 200, String(decoding: added.body, as: UTF8.self))
        allow.finish()
        let answer = try await shared
        XCTAssertEqual(answer.status, 200, "\(answer.reply)")
        XCTAssertEqual(answer.reply["review"] as? Int, 0, "\(answer.reply)")
        XCTAssertEqual(gaveUp.next(), 1, "The other requests waited for the model.")
    }

    /// Says when it is gone.
    private final class Canary: @unchecked Sendable {
        let gone: FakeCount
        init(_ gone: FakeCount) { self.gone = gone }
        deinit { _ = gone.next() }
    }

    func testTheReaderSurvivesEveryStopAndStartAndTheOldOnesAreLetGo() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let gone = FakeCount()
        for _ in 0..<5 {
            let canary = Canary(gone)
            try await use({ _ in withExtendedLifetime(canary) { #"{"bookings":[],"left_out":0,"in_parts":false}"# } }, in: phone)
            try await phone.stopServer()
            try await phone.startServer(folder: PhoneBackendUnderTest.folder, key: PhoneBackendUnderTest.key)
        }
        XCTAssertEqual(gone.next(), 6, "A reader that was replaced is still kept.")
        let said = try await phone.threads.run {
            let reader = try PhonePythonObject.module("waypoint.domain.mail.applemodel").attribute("_reader")
            return try reader.call(PhonePythonObject(text: "")).text()
        }
        XCTAssertNotNil(try JSONSerialization.jsonObject(with: Data(said.utf8)) as? [String: Any], said)
        let reader = PhoneBackendEmailReader(model: model([(.flight, Self.out)]) { _ in [Self.first] })
        try await use({ await reader.answer($0).json }, in: phone)
        let found = try await share(Self.email, with: phone)
        XCTAssertEqual(found.reply["review"] as? Int, 1, "\(found.reply)")
    }

    func testAShareThatAStopOvertakesEndsWithFixedWordsAndIsNotInTheDatabaseOpenedSince() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        for reopens in [true, false] {
            let before = try await phone.json("/api/review")["items"] as? [[String: Any]]
            let (asked, ask) = AsyncStream<Void>.makeStream(), (allowed, allow) = AsyncStream<Void>.makeStream()
            let reader = PhoneBackendEmailReader(model: model([(.flight, Self.out)]) { _ in [Self.first] })
            try await use({ text in
                ask.finish()
                for await _ in allowed {}
                return await reader.answer(text).json
            }, in: phone)
            async let shared = share(Self.email, with: phone)
            for await _ in asked {}
            try await phone.stopServer()
            if reopens { try await phone.startServer(folder: PhoneBackendUnderTest.folder, key: PhoneBackendUnderTest.key) }
            allow.finish()
            let answer = try await shared
            XCTAssertEqual(answer.status, 503)
            XCTAssertEqual(answer.reply["error"] as? String, "Waypoint was closed on this iPhone while it read this email, so nothing of it was saved. Share it again.")
            if !reopens { try await phone.startServer(folder: PhoneBackendUnderTest.folder, key: PhoneBackendUnderTest.key) }
            let after = try await phone.json("/api/review")["items"] as? [[String: Any]]
            XCTAssertEqual(after?.compactMap { $0["id"] as? Int }, before?.compactMap { $0["id"] as? Int })
        }
    }

    func testWhatTheModelFindsWaitsInReviewAndAReaderThatFailsSaysWhy() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let reader = PhoneBackendEmailReader(model: model([(.flight, Self.out)]) { _ in [Self.first] })
        try await use({ await reader.answer($0).json }, in: phone)
        let found = try await share(Self.email, with: phone)
        XCTAssertEqual(found.reply["review"] as? Int, 1, "\(found.reply)")
        XCTAssertEqual(found.reply["bookings"] as? Int, 0, "\(found.reply)")
        let waiting = try XCTUnwrap(found.reply["on_phone"] as? [String: Any], "\(found.reply)")
        XCTAssertEqual((waiting["suggestions"] as? [[String: Any]])?.first?["flight_number"] as? String, "EX 101", "\(waiting)")

        let half = PhoneBackendEmailReader(model: model([(.flight, Self.back)], mail: .cancelledBooking) { _ in [Self.second] })
        try await use({ await half.answer($0).json }, in: phone)
        let standing = try await share(Self.halfCancelled, with: phone)
        let shown = try XCTUnwrap(standing.reply["on_phone"] as? [String: Any], "\(standing.reply)")
        XCTAssertEqual((shown["suggestions"] as? [[String: Any]])?.first?["flight_number"] as? String, "EX 102", "\(shown)")
        XCTAssertEqual(shown["suggestion_error"] as? String, "Apple’s model took this email for a cancellation. Check that a booking still stands before you add it.")

        let broken = FakeModel()
        broken.found = { _ in throw ModelTestFailure.other("an error that quotes the email") }
        let failing = PhoneBackendEmailReader(model: broken)
        try await use({ await failing.answer($0).json }, in: phone)
        let failed = try await share("Your room is booked at a made-up hotel.", with: phone)
        XCTAssertEqual(failed.reply["review"] as? Int, 1, "\(failed.reply)")
        XCTAssertEqual((failed.reply["on_phone"] as? [String: Any])?["suggestion_error"] as? String, "Apple’s model couldn’t read this email.", "\(failed.reply)")
    }
}
#endif
