#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

/// Methods C, D and E, and how a request is made, asked again and explained.
final class ModelTestMethodTests: XCTestCase {
    private let stay = ModelTestItem([.kind: ["hotel"], .from: ["Lamp Inn"], .confirmation: ["AB12"], .startDate: ["2027-05-01"]])
    private let quick = ModelTestAsker(pauses: [.milliseconds(1), .milliseconds(1)], longestPause: .milliseconds(1))
    private let email = "AB 12 to Oslo. Lamp Inn. Oslo from $49"
    private var model: FakeModel!

    override func setUp() {
        super.setUp()
        model = FakeModel()
    }

    // MARK: Two steps

    func testEachBookingFoundIsReadByARequestOfItsOwnWithTheInstructionsOfItsKind() async throws {
        let stay = stay
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .flight, line: "AB 12 to Oslo"), .init(kind: .hotel, line: "Lamp Inn")]) }
        model.answer = { request in
            guard case .details(.hotel, _) = request.kind else { return [ModelTestItem([.kind: ["flight"], .flightNumber: ["AB 12"]])] }
            return [stay]
        }
        let read = await ModelTestTwoSteps.read(email, first: .everyBooking, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertEqual(answer.items?.compactMap { $0[.kind] }, ["flight", "hotel"])
        XCTAssertEqual(answer.asked.map(\.what), ["which bookings", "flight 1", "hotel stay 2"])
        XCTAssertNil(answer.failure)
        let asked = model.asked
        XCTAssertTrue(asked[1].instructions.contains("flight number") && !asked[1].instructions.contains("billing"), asked[1].instructions)
        XCTAssertTrue(asked[2].instructions.contains("billing") && !asked[2].instructions.contains("flight number"), asked[2].instructions)
        XCTAssertTrue(asked[2].prompt.contains("\(email)\n>>>") && asked[2].prompt.hasSuffix("Lamp Inn"), asked[2].prompt)
    }

    func testAnEmailThatConfirmsNothingIsNotReadAgain() async {
        for mail in [ModelTestMail.advertisement, .accountStatement, .cancelledBooking] {
            model.found = { _ in ModelTestFound(mail: mail, bookings: [.init(kind: .flight, line: "Oslo from $49")]) }
            let answer = await ModelTestTwoSteps.read(email, first: .everyBooking, with: model, asker: quick)
            XCTAssertEqual(answer?.items, [], mail.rawValue)
            XCTAssertEqual(answer?.asked.count, 1)
        }
    }

    /// The phone reads those bookings all the same, for a person to look at. The test must not, or its results could not be compared with earlier rounds'.
    func testOnlyTheTestSetsAnEmailThatConfirmsNothingAside() async throws {
        let stay = stay, listed = [ModelTestFound.Booking(kind: .hotel, line: "Lamp Inn"), .init(kind: .flight, line: "AB 12 to Oslo")]
        let long = email + "\n" + String(repeating: "Please read the small print with care.\n", count: 500)
        for mail in ModelTestMail.allCases where !mail.holdsBookings {
            func fresh() -> FakeModel {
                let model = FakeModel()
                model.found = { _ in ModelTestFound(mail: mail, bookings: listed) }
                model.answer = { _ in [stay] }
                return model
            }
            for method in [ModelTestMethod.baseline, .everyFlight] {
                let model = fresh()
                let read = await method.read(email, with: model, asker: quick)
                let answer = try XCTUnwrap(read)
                XCTAssertEqual(answer.items, [], "\(method) \(mail)")
                XCTAssertEqual(answer.mail, mail)
                XCTAssertEqual(answer.listed, listed.map { ModelTestListed(booking: $0, fate: .setAside(mail)) })
                XCTAssertEqual([answer.pieces, answer.failed, model.asked.count], [0, 0, 1])
            }
            for text in [email, long] {
                let model = fresh(), frame = await ModelTestLongText.largestFrame(with: model, asker: quick)
                let read = await ModelTestLongText.read(text, contextSize: model.contextSize, frame: frame, with: model, asker: quick)
                let answer = try XCTUnwrap(read.reads.first?.answer)
                XCTAssertEqual(read.reads.count, 1)
                XCTAssertEqual(read.reads.first?.parts == nil, text == email)
                XCTAssertEqual(answer.items, [])
                XCTAssertTrue(answer.listed.allSatisfy { $0.fate == .setAside(mail) && $0.takenFor == nil }, "\(answer.listed)")
                XCTAssertFalse(model.asked.contains { $0.kind != .everyBooking }, "\(model.asked.map(\.kind))")
            }
            let phone = fresh()
            let read = await ModelTestTwoSteps.read(email, first: .everyBooking, with: phone, asker: quick, setsAside: false)
            let answer = try XCTUnwrap(read)
            XCTAssertEqual(answer.listed, listed.map { ModelTestListed(booking: $0, fate: .read([stay]), takenFor: mail) })
            XCTAssertEqual([answer.pieces, answer.failed, phone.asked.count], [2, 0, 3])
        }
    }

    func testTheSameLineTwiceIsOneBookingAndTheCountIsCapped() {
        let twice = ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: "Lamp Inn"), .init(kind: .hotel, line: "LAMP INN "), .init(kind: .car, line: "Lamp Inn")])
        XCTAssertEqual(ModelTestTwoSteps.worthReading(twice, in: "Lamp Inn").map(\.kind), [.hotel, .car])
        let many = ModelTestFound(mail: .newBooking, bookings: (0..<40).map { .init(kind: .flight, line: "AB \($0)") })
        XCTAssertEqual(ModelTestTwoSteps.worthReading(many, in: (0..<40).map { "AB \($0)" }.joined(separator: ", ")).count, ModelTestTwoSteps.mostBookings)
    }

    func testALineProvesABookingWhenMostOfItIsInTheText() {
        let text = "Seattle (SEA) 9:05 AM\nSan Diego (SAN) 11:52 AM\nAS 9148, Fri, Feb 19, 2027"
        for line in ["AS 9148, Fri, Feb 19, 2027", "Seattle (SEA) 9:05 AM -> San Diego (SAN) 11:52 AM", "as 9148 Seattle to San Diego"] {
            XCTAssertTrue(ModelTestTwoSteps.isWritten(line, in: text), line)
        }
        for line in ["", "Flight AB 123, JFK to LAX", "Downtown Plaza", "Seattle to Boston, Sat, Feb 20"] {
            XCTAssertFalse(ModelTestTwoSteps.isWritten(line, in: text), line)
        }
    }

    /// Round one's model gave the example flight number of its instructions as an answer.
    func testNoInstructionHoldsAValueThatLooksLikeAnAnswer() {
        for request in everyRequest where request.kind != .lounges(airport: "ORD") {
            let written = ModelTestWritten(request.instructions)
            XCTAssertTrue(written.flightNumbers.isEmpty && written.times.isEmpty && written.days.isEmpty, request.instructions)
            XCTAssertNil(request.instructions.range(of: "\\b[A-Z]{3}\\b|\\b[A-Z0-9]*[0-9][A-Z0-9]*[A-Z][A-Z0-9]*\\b", options: .regularExpression), request.instructions)
        }
    }

    func testABookingWhoseRequestFailsLeavesTheOthersAndIsCounted() async throws {
        let stay = stay
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .flight, line: "AB 12"), .init(kind: .hotel, line: "Lamp Inn")]) }
        model.answer = { request in
            guard case .details(.hotel, _) = request.kind else { throw ModelTestFailure.cutShort(limit: 300) }
            return [stay]
        }
        let read = await ModelTestTwoSteps.read(email, first: .everyBooking, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertEqual(answer.items, [stay])
        XCTAssertEqual([answer.failed, answer.pieces], [1, 2])
        let result = ModelTestResult(test: ModelTestCases.roundOne[0], method: .everyFlight, answer: answer)
        XCTAssertEqual(result.partFailure, "1 of 2 bookings failed: the answer ran on and was cut off at 300 tokens")
        XCTAssertFalse(result.allRight)
    }

    func testBookingsWhoseRequestsAllFailAreNoAnswer() async throws {
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .flight, line: "AB 12"), .init(kind: .hotel, line: "Lamp Inn")]) }
        model.answer = { _ in throw ModelTestFailure.guardrail }
        let read = await ModelTestTwoSteps.read(email, first: .everyBooking, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertNil(answer.items)
        XCTAssertEqual([answer.failed, answer.pieces], [2, 2])
        let result = ModelTestResult(test: ModelTestCases.roundOne[0], method: .everyFlight, answer: answer)
        XCTAssertNil(result.score)
        XCTAssertEqual(result.verdict, ModelTestFailure.guardrail.text)
    }

    func testAFirstStepThatFailsIsNoAnswer() async {
        model.found = { _ in throw ModelTestFailure.guardrail }
        let answer = await ModelTestTwoSteps.read(email, first: .everyBooking, with: model, asker: quick)
        XCTAssertNil(answer?.items)
        XCTAssertEqual(answer?.failure, .guardrail)
        XCTAssertEqual(model.asked.count, 1)
    }

    func testEveryAnswerHasALimitWellInsideTheContext() {
        for request in everyRequest {
            XCTAssertLessThanOrEqual(request.answerLimit, 1_200)
            XCTAssertLessThan(request.instructions.count, 1_500)
        }
    }

    // MARK: Method C, the baseline

    /// C is what D and E are measured against, so a word changed in it would spoil the comparison with round two.
    func testTheBaselineAsksWhatRoundTwoAsked() async {
        let instructions = ModelTestTwoSteps.findInstructions
        for words in ["Most emails confirm one booking. Do not add a return flight, a hotel or a car that the email does not book.",
                      "Offers, fares, points, seats, bags, rooms and cabins are not bookings. If the email changes a booking, list only the new one."] {
            XCTAssertTrue(instructions.contains(words), instructions)
        }
        XCTAssertEqual(instructions.count, 573)
        XCTAssertEqual(ModelTestTwoSteps.findPrompt("X", isPart: false),
                       "The email:\n<<<\nX\n>>>\n\nWhat kind of email is this, and which bookings does it confirm? List each booking once.")
        _ = await ModelTestMethod.baseline.read(email, with: model, asker: quick)
        XCTAssertEqual(model.asked.map(\.kind), [.whichBookings(isPart: false)])
        XCTAssertEqual(ModelTestMethod.baseline.rules, .two)
        XCTAssertEqual([ModelTestMethod.everyFlight.rules, ModelTestMethod.byType.rules], [.three, .three])
    }

    // MARK: Method D

    func testTheCorrectedFirstStepAsksForEveryTakeOffAndNoLongerSaysThatMostEmailsConfirmOneBooking() async {
        _ = await ModelTestMethod.everyFlight.read(email, with: model, asker: quick)
        XCTAssertEqual(model.asked.map(\.kind), [.everyBooking])
        let instructions = model.asked[0].instructions
        XCTAssertTrue(instructions.contains("Every take-off is an entry of its own: the flight out, the flight back and each flight of a connection"), instructions)
        XCTAssertFalse(instructions.contains("Most emails") || instructions.contains("Do not add a return flight"), instructions)
        XCTAssertTrue(model.asked[0].prompt.hasSuffix("Give every take-off its own entry."), model.asked[0].prompt)
    }

    // MARK: Method E

    private let trip = "Your flight is confirmed. The flight to Oslo leaves at the gate, and AB 12 is your flight. Your room at Lamp Inn is booked. A rental car and a train."

    func testAnEmailIsSortedThenListedOnceForEachTypeAndThenReadForDetails() async throws {
        let stay = stay
        model.answer = { _ in [stay] }
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .hotel, line: "Your room at Lamp Inn"), .init(kind: .flight, line: "AB 12 is your flight")]) }
        let read = await ModelTestMethod.byType.read(trip, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertEqual(model.asked.map(\.kind), [.whatMail, .list(.flights), .list(.stays), .list(.cars), .list(.others), .details(.flight, line: "AB 12 is your flight"),
                                                .details(.hotel, line: "Your room at Lamp Inn")])
        XCTAssertEqual(answer.asked.map(\.what), ["what kind of email", "which flights", "which hotel stays", "which rental cars", "which trains, cruises and parking",
                                                  "flight 1", "hotel stay 2"])
        XCTAssertEqual([answer.pieces, answer.failed], [6, 0])
        XCTAssertEqual(answer.mail, .newBooking)
        XCTAssertEqual(answer.listed.map(\.fate), [.read([stay]), .read([stay])])
    }

    func testEachListingPassSpeaksOfItsOwnTypeAlone() {
        let words: [ModelTestPass: [String]] = [.flights: ["take-off", "flight back"], .stays: ["nights", "guests"], .cars: ["pick-up", "taxi"], .others: ["cruise", "exit"]]
        for pass in ModelTestPass.allCases {
            let request = ModelTestRequest(kind: .list(pass), text: "X")
            for (other, said) in words {
                XCTAssertEqual(said.allSatisfy(request.instructions.contains), other == pass, "\(pass) and \(other): \(request.instructions)")
            }
            XCTAssertTrue(request.instructions.contains("the \(pass.words) that the traveler has booked"), request.instructions)
            XCTAssertTrue(request.prompt.contains("Which \(pass.words) does this email confirm?"), request.prompt)
        }
        XCTAssertEqual(Set(ModelTestPass.allCases.flatMap(\.kinds)), Set(ModelTestKind.allCases))
    }

    func testAnEmailThatHoldsNoBookingIsNotListed() async {
        for mail in ModelTestMail.allCases where !mail.holdsBookings {
            model = FakeModel()
            model.found = { _ in ModelTestFound(mail: mail, bookings: [.init(kind: .flight, line: "AB 12 is your flight")]) }
            let answer = await ModelTestMethod.byType.read(trip, with: model, asker: quick)
            XCTAssertEqual(answer?.items, [], mail.rawValue)
            XCTAssertEqual(answer?.mail, mail)
            XCTAssertEqual(model.asked.map(\.kind), [.whatMail])
        }
    }

    func testAPassThatFailsIsCountedAndTheOthersGoOn() async throws {
        let stay = stay
        model.answer = { _ in [stay] }
        model.sorted = { _ in .newBooking }
        model.listed = { _, pass in
            if pass == .flights { throw ModelTestFailure.guardrail }
            return pass == .stays ? [.init(kind: .hotel, line: "Your room at Lamp Inn")] : []
        }
        let read = await ModelTestMethod.byType.read(trip, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertEqual(answer.items, [stay])
        XCTAssertEqual(answer.failedPasses, [.flights])
        XCTAssertEqual([answer.failed, answer.pieces], [1, 5])
        XCTAssertEqual(ModelTestResult(test: ModelTestCases.roundOne[0], method: .byType, answer: answer).partFailure, "1 of 5 requests failed: stopped by Apple’s safety check")
    }

    func testAFailedSortOrPassesThatAllFailAreNoAnswer() async {
        model.sorted = { _ in throw ModelTestFailure.guardrail }
        let first = await ModelTestMethod.byType.read(trip, with: model, asker: quick)
        XCTAssertNil(first?.items)
        XCTAssertEqual(model.asked.count, 1)
        model.sorted = { _ in .newBooking }
        model.listed = { _, _ in throw ModelTestFailure.refused }
        let second = await ModelTestMethod.byType.read(trip, with: model, asker: quick)
        XCTAssertNil(second?.items)
        XCTAssertEqual([second?.failed, second?.pieces], [4, 4])
    }

    func testAPassIsLeftOutOfAnEnglishEmailWithoutAnyWordOfItsType() async throws {
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: []) }
        let read = await ModelTestMethod.byType.read("Your flight is booked. This is the receipt for your trip with us.", with: model, asker: quick)
        XCTAssertEqual(read?.leftOut, [.stays, .cars, .others])
        XCTAssertEqual(model.asked.map(\.kind), [.whatMail, .list(.flights)])
    }

    /// A pass that was needed and left out loses a booking for sure, so the check errs on the side of asking.
    func testNoPassIsLeftOutOfASeenOrLongEmailThatNeedsItNorOfOneInAnotherLanguage() {
        var leftOut = 0, passes = 0
        for test in ModelTestCases.seen + ModelTestCases.longEmails {
            let kinds = Set(test.expected.compactMap { $0[.kind] })
            for pass in ModelTestPass.allCases {
                passes += 1
                guard pass.isAbsent(from: test.text) else { continue }
                leftOut += 1
                XCTAssertTrue(kinds.isDisjoint(with: pass.kinds.map(\.rawValue)), "\(test.id): \(pass)")
            }
        }
        XCTAssertGreaterThan(leftOut, passes / 10)
        for text in ["Ihre Reise nach Rom: Zimmer im Haus am See", "Su viaje de mayo está confirmado", "Votre voyage est confirmé",
                     "The confirmation for your trip: you and the family are all set. Ihre Reise und die Unterlagen", "OSL BGO 10MAY", ""] {
            for pass in ModelTestPass.allCases { XCTAssertFalse(pass.isAbsent(from: text), "\(pass): \(text)") }
        }
        let plain = "This is the confirmation of your trip. Thank you for choosing us, and enjoy"
        XCTAssertTrue(ModelTestPass.flights.isAbsent(from: plain))
        for sign in [" AB 9123", " (OSL)", " OSL - BGO", " your airline"] { XCTAssertFalse(ModelTestPass.flights.isAbsent(from: plain + sign), sign) }
    }

    /// Everything that any method may ask, with the longest line a booking can have.
    private var everyRequest: [ModelTestRequest] {
        [ModelTestRequest(kind: .lounges(airport: "ORD"), text: ""), ModelTestRequest(kind: .everyBooking, text: "")] + ModelTestByType.requests("")
            + ModelTestTwoSteps.requests("", first: .whichBookings(isPart: false)) + ModelTestTwoSteps.requests("", first: .whichBookings(isPart: true))
    }

    // MARK: Asking

    func testALimitedRequestIsAskedAgainAndTheTriesAreCounted() async throws {
        let count = FakeCount()
        let reply = await quick.ask("whole") { () async throws -> Int in
            let tries = count.next()
            if tries < 3 { throw ModelTestFailure.rateLimited(wait: 1) }
            return tries
        }
        let asked = try XCTUnwrap(reply)
        XCTAssertEqual(try asked.result.get(), 3)
        XCTAssertEqual(asked.asked.retries, 2)
        XCTAssertNil(asked.asked.failure)
    }

    func testARequestThatStaysLimitedIsGivenUpAndAnotherFailureIsNotAskedAgain() async {
        let count = FakeCount(), other = FakeCount()
        let limited = await quick.ask("whole") { () async throws -> Int in
            _ = count.next()
            throw ModelTestFailure.rateLimited(wait: nil)
        }
        XCTAssertEqual(limited?.asked.failure, .rateLimited(wait: nil))
        XCTAssertEqual([limited?.asked.retries, count.next()], [2, 4])
        let refused = await quick.ask("whole") { () async throws -> Int in
            _ = other.next()
            throw ModelTestFailure.refused
        }
        XCTAssertEqual([refused?.asked.retries, other.next()], [0, 2])
    }

    func testStoppingDuringAPauseEndsTheRequest() async {
        let reached = expectation(description: "the first try was limited")
        let asker = ModelTestAsker(pauses: [.seconds(60)])
        let run = Task { () -> Bool in
            let reply = await asker.ask("whole") { () async throws -> Int in
                reached.fulfill()
                throw ModelTestFailure.rateLimited(wait: nil)
            }
            return reply == nil
        }
        await fulfillment(of: [reached], timeout: 10)
        run.cancel()
        let ended = await run.value
        XCTAssertTrue(ended)
    }

    func testARequestRemembersWhetherTheAppWasInFrontBeforeAndAfterIt() async {
        let count = FakeCount()
        let asker = ModelTestAsker(moment: { ModelTestMoment(app: count.next() == 1 ? .active : .background, charging: true, battery: 80, heat: "hot", lowPower: true) })
        let asked = await asker.ask("whole") { 1 }?.asked
        XCTAssertEqual(asked?.wasInFront, false)
        XCTAssertEqual(asked?.moment.text, "app in the background, charging, battery 80%, heat hot, Low Power Mode")
    }

    // MARK: Errors

    func testAnUnknownErrorSaysItsDomainCodeAndWhatIsBeneathIt() {
        let deep = NSError(domain: "ModelManager", code: 1_013, userInfo: [NSLocalizedDescriptionKey: "asset missing"])
        let middle = NSError(domain: "Inference", code: 5, userInfo: [NSLocalizedDescriptionKey: "no session", NSUnderlyingErrorKey: deep])
        let top = NSError(domain: "FoundationModels", code: -1, userInfo: [NSLocalizedDescriptionKey: "it failed", "NSMultipleUnderlyingErrorsKey": [middle]])
        let text = ModelTestFailure.unknown(top).text
        for part in ["FoundationModels -1: it failed", "under it: Inference 5: no session", "under it: ModelManager 1013: asset missing"] {
            XCTAssertTrue(text.contains(part), "\(part)\n\(text)")
        }
        struct Odd: Error {}
        XCTAssertTrue(ModelTestFailure.unknown(Odd()).text.hasPrefix("error: Odd, "), ModelTestFailure.unknown(Odd()).text)
    }
}
#endif
