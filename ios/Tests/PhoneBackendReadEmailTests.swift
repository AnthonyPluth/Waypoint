#if PHONE_BACKEND
import XCTest
@testable import Waypoint

/// What the test screen shows of an email, with the real backend and a made-up model.
final class PhoneBackendReadEmailTests: XCTestCase {
    private static let round = ModelTestCases.roundOne.first { $0.id == "round-trip" }

    private func reader(_ phone: PhoneBackend, _ model: (any ModelTestReader)?) async throws -> PhoneBackendReadEmail {
        let readings = PhoneBackendReadings()
        let reader = PhoneBackendEmailReader(model: model, asker: ModelTestAsker(limit: .seconds(5), pauses: []), tells: readings.add)
        try await phone.threads.run {
            _ = try PhonePythonObject.module("waypoint.server.phone").attribute("use_reader").call(PhoneBackendReaderCall.function { await reader.answer($0).json })
        }
        return PhoneBackendReadEmail(answering: { try await phone.handle($0) }, readings: readings)
    }

    private func fields(_ booking: PhoneBackendReadResult.Booking) -> [String: String] {
        Dictionary(uniqueKeysWithValues: booking.fields.map { ($0.name, $0.value ?? "not found") })
    }

    private func sample(_ id: String) throws -> PhoneBackendEmail { try XCTUnwrap(PhoneBackendSampleEmail.all.first { $0.id == id }).email() }

    /// Says what a made-up email holds, from the right answers beside it, line for line.
    private func model(mail: ModelTestMail = .newBooking, _ found: [(line: String, item: ModelTestItem)]) -> FakeModel {
        let model = FakeModel()
        model.found = { request in
            let listed = found.filter { request.text.contains($0.line) }
            return ModelTestFound(mail: mail, bookings: listed.map { .init(kind: .init(rawValue: $0.item[.kind] ?? "") ?? .flight, line: $0.line) })
        }
        model.answer = { request in
            guard case .details(_, let line) = request.kind else { return [] }
            return found.filter { $0.line == line }.map(\.item)
        }
        return model
    }

    func testAnEmailThatTheOrdinaryReadersKnowIsOnATripAndTheModelIsNotAsked() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let model = FakeModel()
        let result = try await reader(phone, model).read(sample("structured"))
        XCTAssertEqual(result.bookings.map(\.title), ["Flight, added to a trip"], "\(result)")
        let found = fields(try XCTUnwrap(result.bookings.first))
        XCTAssertEqual([found["Company"], found["Code"], found["From"], found["To"], found["Starts"]?.prefix(16).description],
                       ["Delta Air Lines", "EX7R2P", "ATL", "BOS", "2027-03-08 07:20"], "\(found)")
        XCTAssertEqual(result.how.first, "Read by Waypoint’s own readers. Apple’s model wasn’t asked.")
        XCTAssertEqual(model.asked, [])
        XCTAssertTrue(result.isSaved)
        XCTAssertNil(result.says)
    }

    func testATripOfWhichHalfIsCancelledIsShownWithTheSentenceAndTheTime() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let out = ModelTestCases.flight("Alaska Airlines", "AS 9148", code: "M4XT7W", "SEA", "SAN", start: "2027-02-19 09:05", end: "2027-02-19 11:52")
        let back = ModelTestCases.flight("Alaska Airlines", "AS 9153", code: "M4XT7W", "SAN", "SEA", start: "2027-02-23 16:10", end: "2027-02-23 19:08")
        let result = try await reader(phone, model(mail: .cancelledBooking, [("AS 9148   Main Cabin (V)", out), ("AS 9153   Main Cabin (V)", back)])).read(sample("half-cancelled"))
        XCTAssertEqual(result.bookings.map(\.title), ["Flight, waits in Review", "Flight, waits in Review"], "\(result)")
        XCTAssertEqual(result.bookings.map { fields($0)["Flight"] }, ["AS 9148", "AS 9153"])
        XCTAssertEqual(result.bookings.map { fields($0)["Starts"] }, ["2027-02-19 09:05", "2027-02-23 16:10"])
        XCTAssertEqual(result.says, "Apple’s model took this email for a cancellation. Check that a booking still stands before you add it.")
        XCTAssertEqual(result.how.first, "Read by Apple’s model, whole.")
        XCTAssertNotNil(result.how.last?.range(of: #"^It took \d+\.\d seconds, \d+\.\d of them Apple’s model\.$"#, options: .regularExpression), "\(result.how)")
        XCTAssertEqual(result.leftOut, [])
    }

    func testWhatWasLeftOutSaysWhyAndNoErrorIsRepeated() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let right = try XCTUnwrap(Self.round)
        let model = model([("DL 9417   Main Cabin (V)", right.expected[0]), ("DL 9422   Main Cabin (V)", right.expected[1])])
        let found = model.found
        model.found = { request in
            let said = try await found(request)
            return ModelTestFound(mail: said.mail, bookings: said.bookings + [.init(kind: .hotel, line: "A hotel that nobody wrote about"), .init(kind: .car, line: "TICKET AMOUNT")])
        }
        let answer = model.answer
        model.answer = { request in
            if case .details(.car, _) = request.kind { throw ModelTestFailure.other("an error that quotes HX4T9B") }
            return try await answer(request)
        }
        let result = try await reader(phone, model).read(sample("round-trip"))
        XCTAssertEqual(result.bookings.map { fields($0)["Flight"] }, ["DL 9417", "DL 9422"], "\(result)")
        XCTAssertEqual(result.leftOut, ["hotel stay, “A hotel that nobody wrote about”: this line isn’t in the email", "rental car, “TICKET AMOUNT”: the model gave an error"])
        XCTAssertEqual(result.says?.hasPrefix("Only 2 of the AI’s 4 bookings could be used."), true, "\(result)")
    }

    func testAMissingFieldIsSaidAndAnOfferIsToldApart() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let text = "Lamp Inn, 1 Made Up Road, Lisbon. Your room is booked, code LM2207. Arrive 4 June 2027, leave 6 June 2027."
        let stay = ModelTestItem([.kind: ["hotel"], .from: ["Lamp Inn"], .confirmation: ["LM2207"], .startDate: ["2027-06-04"], .endDate: ["2027-06-06"]])
        let result = try await reader(phone, model([("Lamp Inn, 1 Made Up Road, Lisbon", stay)])).read(.text(text))
        let found = fields(try XCTUnwrap(result.bookings.first, "\(result)"))
        XCTAssertEqual([found["Place"], found["Starts"], found["Address"], found["Company"]], ["Lamp Inn", "2027-06-04", "not found", "not found"], "\(found)")

        let advert = try XCTUnwrap(ModelTestCases.roundOne.first { $0.id == "promotion" })
        let line = try XCTUnwrap(advert.text.split(separator: "\n").map(String.init).last { $0.contains("$") }, advert.text)
        let offer = ModelTestItem([.kind: ["flight"], .from: ["SEA"], .to: ["PSP"], .startDate: ["2027-01-19"]])
        let nothing = try await reader(phone, model(mail: .advertisement, [(line, offer)])).read(sample("promotion"))
        XCTAssertEqual(nothing.bookings, [], "\(nothing)")
        XCTAssertFalse(nothing.isSaved, "\(nothing)")
        XCTAssertEqual(nothing.how.last, "It holds no booking, so nothing was added.")
        XCTAssertEqual(nothing.leftOut, [])
        XCTAssertEqual(nothing.dropped.count, 1)
    }

    func testALongEmailSaysHowManyPartsItWasReadIn() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let trip = try XCTUnwrap(Self.round)
        let result = try await reader(phone, model([("DL 9417   Main Cabin (V)", trip.expected[0]), ("DL 9422   Main Cabin (V)", trip.expected[1])])).read(sample("long"))
        XCTAssertNotNil(result.how.first?.range(of: #"^Read by Apple’s model, in \d+ parts\.$"#, options: .regularExpression), "\(result.how)")
        XCTAssertEqual(result.bookings.map { fields($0)["Flight"] }, ["DL 9417", "DL 9422"], "\(result)")
    }

    func testWithoutAModelTheReasonIsTheBackendsOwnSentence() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let result = try await reader(phone, nil).read(sample("round-trip"))
        XCTAssertEqual(result.how.first, "Waypoint’s own readers found no complete booking, and Apple’s model didn’t read it.")
        XCTAssertEqual(result.says, "Apple’s model isn’t available on this iPhone, so this email wasn’t read.")
        XCTAssertEqual(result.how.last, "No booking to show. It waits in Review.")
    }

    func testAFileThatIsRefusedAndABackendThatIsClosedGiveOneFixedSentence() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let reader = try await reader(phone, nil)
        let refused = await reader.read(.file(named: "Picture.png", Data("a made-up picture".utf8)))
        XCTAssertEqual(refused.how, ["Waypoint can read a shared email (.eml), a calendar file (.ics), a web page (.html) or text (.txt)."])
        XCTAssertFalse(refused.isSaved)
        try await phone.stopServer()
        let closed = await reader.read(.text("A made-up note"))
        try await phone.startServer(folder: PhoneBackendUnderTest.folder, key: PhoneBackendUnderTest.key)
        XCTAssertEqual(closed, PhoneBackendReadResult(how: [PhoneBackendReadEmail.notRead]))
    }

    func testAReadingIsHeldOnlyWhileTheScreenWaitsForIt() {
        let readings = PhoneBackendReadings()
        readings.add(PhoneBackendReading(leftOut: ["a line of an email"]))
        XCTAssertNil(readings.take())
        readings.begin()
        readings.add(PhoneBackendReading(parts: 2))
        XCTAssertEqual(readings.take()?.parts, 2)
        XCTAssertNil(readings.take())
        readings.add(PhoneBackendReading(parts: 3))
        XCTAssertNil(readings.take())
    }

    func testItIsTheSameRequestAsFromTheShareSheetAndTheEmailsOfferedAreTheOnesTheModelHasSeen() throws {
        let email = PhoneBackendEmail.file(named: "Booking.eml", Data("a made-up file".utf8))
        let request = try XCTUnwrap(email.request)
        XCTAssertEqual([request.method, request.target], ["POST", "/api/review/share"])
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: String])
        XCTAssertEqual(body, ["kind": "file", "id": email.item.id, "name": "Booking.eml", "file": Data("a made-up file".utf8).base64EncodedString()])
        XCTAssertEqual(PhoneBackendSampleEmail.all.map(\.id), ["structured", "half-cancelled", "round-trip", "hotel", "car", "promotion", "long"])
        for sample in PhoneBackendSampleEmail.all { XCTAssertNotNil(sample.email().request) }
    }
}
#endif
