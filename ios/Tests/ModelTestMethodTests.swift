#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

/// The two steps of method B, and how a request is made, asked again and explained.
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
        let read = await ModelTestTwoSteps.read(email, with: model, asker: quick)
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
            let answer = await ModelTestTwoSteps.read(email, with: model, asker: quick)
            XCTAssertEqual(answer?.items, [], mail.rawValue)
            XCTAssertEqual(answer?.asked.count, 1)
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
    func testNoInstructionOfTheTwoStepsHoldsAValueThatLooksLikeAnAnswer() {
        for request in ModelTestTwoSteps.requests("", isPart: false) + ModelTestTwoSteps.requests("", isPart: true) {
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
        let read = await ModelTestTwoSteps.read(email, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertEqual(answer.items, [stay])
        XCTAssertEqual([answer.failed, answer.pieces], [1, 2])
        let result = ModelTestResult(test: ModelTestCases.bookings[0], method: .twoSteps, answer: answer)
        XCTAssertEqual(result.partFailure, "1 of 2 bookings failed: the answer ran on and was cut off at 300 tokens")
        XCTAssertFalse(result.allRight)
    }

    func testBookingsWhoseRequestsAllFailAreNoAnswer() async throws {
        model.found = { _ in ModelTestFound(mail: .newBooking, bookings: [.init(kind: .flight, line: "AB 12"), .init(kind: .hotel, line: "Lamp Inn")]) }
        model.answer = { _ in throw ModelTestFailure.guardrail }
        let read = await ModelTestTwoSteps.read(email, with: model, asker: quick)
        let answer = try XCTUnwrap(read)
        XCTAssertNil(answer.items)
        XCTAssertEqual([answer.failed, answer.pieces], [2, 2])
        let result = ModelTestResult(test: ModelTestCases.bookings[0], method: .twoSteps, answer: answer).afterRules(.twoStepsWithRules)
        XCTAssertNil(result.score)
        XCTAssertEqual(result.verdict, ModelTestFailure.guardrail.text)
    }

    func testAFirstStepThatFailsIsNoAnswer() async {
        model.found = { _ in throw ModelTestFailure.guardrail }
        let answer = await ModelTestTwoSteps.read(email, with: model, asker: quick)
        XCTAssertNil(answer?.items)
        XCTAssertEqual(answer?.failure, .guardrail)
        XCTAssertEqual(model.asked.count, 1)
    }

    func testEveryAnswerHasALimitWellInsideTheContext() {
        let kinds: [ModelTestRequest.Kind] = [.bookings, .lounges(airport: "ORD"), .whichBookings(isPart: true)] + ModelTestKind.allCases.map { .details($0, line: "") }
        for kind in kinds {
            let request = ModelTestRequest(kind: kind, text: "")
            XCTAssertLessThanOrEqual(request.answerLimit, 1_200)
            XCTAssertLessThan(request.instructions.count, 1_500)
        }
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
