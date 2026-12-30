#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

/// The rules are held to round one's emails and to made-up lines. What they do to the unseen emails is for the report to say, never for a test:
/// a rule changed until they pass would make them seen.
final class ModelTestRulesTests: XCTestCase {
    private func email(_ id: String) -> ModelTestCase { ModelTestCases.bookings.first { $0.id == id }! }
    private func rules(_ items: [ModelTestItem], _ text: String) -> [ModelTestRule] { ModelTestRules.apply(items, text: text).actions.map(\.rule) }

    private func flight(_ from: String, _ to: String, _ start: String, _ end: String? = nil, number: String? = nil, code: String = "K7PQ2M") -> ModelTestItem {
        func half(_ moment: String?, _ index: Int) -> String { moment?.split(separator: " ").dropFirst(index).first.map(String.init) ?? "" }
        return ModelTestItem([.kind: ["flight"], .confirmation: [code], .from: [from], .to: [to], .startDate: [half(start, 0)], .startTime: [half(start, 1)],
                              .endDate: [half(end, 0)], .endTime: [half(end, 1)], .flightNumber: [number ?? ""]])
    }

    // MARK: What is written

    func testADayIsFoundInTheFormsEmailsPrintIt() {
        let forms = ["Fri, Feb 19, 2027", "19FEB27", "19 February 2027", "19. Februar 2027", "vendredi 19 février 2027", "19 de febrero de 2027", "2027-02-19",
                     "02/19/2027", "19/02/2027", "19.02.27", "February 19th, 2027", "2027年2月19日", "Feb 19", "2/19", "Feb 17 - 19, 2027", "17–19 February 2027"]
        for form in forms { XCTAssertTrue(ModelTestWritten("On \(form), at noon").prints("2027-02-19"), form) }
        for form in ["Feb 19, 2026", "Feb 9, 2027", "19 March 2027", "Total 19.02", "Row 2, seat 19"] {
            XCTAssertFalse(ModelTestWritten("On \(form), at noon").prints("2027-02-19"), form)
        }
    }

    func testATimeIsFoundInTheFormsEmailsPrintIt() {
        for form in ["9:05 PM", "21:05", "9:05pm", "9:05 p.m.", "21.05 Uhr", "21h05", "21 h 05", "Dep 2105", "2105 hrs", "DL 1 2105 2350"] {
            XCTAssertTrue(ModelTestWritten("Leaves \(form)").prints(time: "21:05"), form)
        }
        for form in ["9:05 AM", "21:50", "Order 2105", "$21:05"] { XCTAssertFalse(ModelTestWritten("Leaves \(form)").prints(time: "21:05"), form) }
        XCTAssertTrue(ModelTestWritten("Check-in from 4 PM, out by noon").prints(time: "16:00"))
        XCTAssertTrue(ModelTestWritten("Check-in from 4 PM, out by noon").prints(time: "12:00"))
    }

    // MARK: Right answers

    func testTheRightAnswersOfTheSeenEmailsAreLeftAsTheyAre() {
        for test in ModelTestCases.bookings + ModelTestCases.longEmails {
            let ruled = ModelTestRules.apply(test.expected, text: test.request.text)
            XCTAssertEqual(ruled.items, test.expected, "\(test.id): \(ruled.actions)")
        }
    }

    func testTheRulesRunOnEveryUnseenEmail() {
        for test in ModelTestCases.unseen {
            let ruled = ModelTestRules.apply(test.expected, text: test.request.text)
            XCTAssertEqual(ruled.items.count, ruled.kept.count, test.id)
        }
    }

    // MARK: Round one's mistakes

    func testTheFlightAgainAsAHotelAndACarIsDropped() {
        let test = email("one-way"), right = test.expected[0]
        let hotel = ModelTestItem([.kind: ["hotel"], .confirmation: ["K7PQ2M"], .startDate: ["2027-02-19"]])
        let car = ModelTestItem([.kind: ["car"], .confirmation: ["K7PQ2M"], .startDate: ["2027-02-19"], .startTime: ["11:52"]])
        let ruled = ModelTestRules.apply([right.setting(.flightNumber, nil).setting(.endDate, nil), hotel, car], text: test.request.text)
        XCTAssertEqual(ruled.items, [right])
        XCTAssertEqual(ruled.actions.map(\.rule), [.sharedCode, .sharedCode, .flightNumber, .endFilled])
        let undated = ModelTestItem([.kind: ["hotel"], .confirmation: ["K7PQ2M"]])
        XCTAssertEqual(rules([right, undated], test.request.text), [.undated])
    }

    func testAPackagesHotelAndCarWithTheirOwnDaysAreKept() {
        let test = email("package")
        XCTAssertEqual(ModelTestRules.apply(test.expected, text: test.request.text).items.count, test.expected.count)
    }

    func testAMadeUpReturnIsDroppedAndARealOneIsKept() {
        let redEye = email("red-eye"), dateLine = email("date-line"), roundTrip = email("round-trip")
        let back = flight("JFK", "LAX", "2027-06-05 07:12", code: "TQK6VD")
        XCTAssertEqual(ModelTestRules.apply(redEye.expected + [back], text: redEye.request.text).items, redEye.expected)
        XCTAssertEqual(rules(redEye.expected + [back], redEye.request.text), [.startNotWritten])
        let outward = dateLine.expected[0]
        let again = ModelTestItem([.kind: ["flight"], .from: [outward[.to]!], .to: [outward[.from]!], .startDate: [outward[.startDate]!], .startTime: [outward[.endTime]!]])
        XCTAssertEqual(rules([outward, again], dateLine.request.text), [.madeUpReturn])
        XCTAssertEqual(rules(roundTrip.expected, roundTrip.request.text), [])
    }

    func testAnOfferWithTimesWrittenNowhereIsDropped() {
        let test = email("promotion")
        let offers = [("SAN", "08:00"), ("LAS", "09:30"), ("PSP", "10:15")].map { flight("SEA", $0.0, "2027-01-19 \($0.1)", code: "SUNNY59") }
        XCTAssertTrue(ModelTestRules.apply(offers, text: test.request.text).items.isEmpty)
    }

    func testAStayAtMidnightThatNoLinePrintsIsDropped() {
        let hotel = email("hotel"), cruise = email("cruise")
        let parking = ModelTestItem([.kind: ["parking"], .startDate: ["2027-08-21"], .startTime: ["00:00"]])
        XCTAssertEqual(rules(hotel.expected + [parking], hotel.request.text), [.startNotWritten])
        let cabin = ModelTestItem([.kind: ["hotel"], .confirmation: ["5500321"], .startDate: ["2027-10-02"], .startTime: ["00:00"]])
        XCTAssertEqual(rules(cruise.expected + [cabin], cruise.request.text), [.startNotWritten])
    }

    func testTheYearComesFromTheBookingDateWhenTheTravelDatePrintsNone() {
        let test = email("no-year")
        let wrong = test.expected.map { $0.setting(.startDate, $0[.startDate]!.replacingOccurrences(of: "2027", with: "2026")).setting(.endDate, nil) }
        let ruled = ModelTestRules.apply(wrong, text: test.request.text)
        XCTAssertEqual(ruled.items, test.expected)
        XCTAssertEqual(ruled.actions.map(\.rule), [.year, .year, .endFilled, .endFilled])
        // Round one gave each end a day late.
        let late = zip(wrong, ["2026-01-10", "2026-01-17"]).map { $0.setting(.endDate, $1) }
        XCTAssertEqual(ModelTestRules.apply(late, text: test.request.text).items, test.expected)
    }

    func testAYearThatIsPrintedOrCannotBeKnownIsLeftAlone() {
        let item = ModelTestItem([.kind: ["hotel"], .startDate: ["2026-01-09"]])
        XCTAssertEqual(rules([item], "Booked on December 20, 2026. Arrival Jan 9"), [.year])
        XCTAssertEqual(rules([item], "Booked on December 20, 2025. Arrival Jan 9, 2026"), [])
        XCTAssertEqual(rules([item], "Arrival Jan 9"), [])
        XCTAssertEqual(rules([item], "Booked Dec 20, 2026, changed order of Jan 3, 2025. Arrival Jan 9"), [])
    }

    func testAnEndDateFollowsWhatTheEmailSaysBesideTheArrival() {
        func ends(_ said: String, _ given: String?) -> String? {
            let item = flight("LAX", "SYD", "2027-06-04 22:45").setting(.endDate, given).setting(.endTime, "07:12")
            return ModelTestRules.apply([item], text: "K7PQ2M, LAX to SYD. Fri, Jun 4, 2027\nDeparts 10:45 PM\nArrives 7:12 AM \(said)").items.first?[.endDate]
        }
        for said in ["(+1 day)", "+1", "next day", "am Folgetag", "le lendemain"] { XCTAssertEqual(ends(said, nil), "2027-06-05", said) }
        XCTAssertEqual(ends("+2 days", nil), "2027-06-06")
        XCTAssertEqual(ends("+2 days", "2027-06-05"), "2027-06-06")
        // Landing "before" leaving may be the date line: only the email can say.
        XCTAssertNil(ends("", nil))
        XCTAssertNil(ends("(+1 212 555 0100)", nil))
        XCTAssertNil(ends("+10 kg", nil))
    }

    func testAFlightNumberIsFilledInOnlyWhenOneFits() {
        let connection = email("connection")
        let blank = connection.expected.map { $0.setting(.flightNumber, nil) }
        XCTAssertEqual(ModelTestRules.apply(blank, text: connection.request.text).items, connection.expected)
        XCTAssertEqual(ModelTestRules.apply([connection.expected[0], blank[1]], text: connection.request.text).items, connection.expected)
        for id in ["one-way", "red-eye", "date-line", "us-dates", "schedule-change"] {
            let test = email(id)
            XCTAssertEqual(ModelTestRules.apply(test.expected.map { $0.setting(.flightNumber, nil) }, text: test.request.text).items, test.expected, id)
        }
        let text = "K7PQ2M, LAX to JFK, Jun 4, 2027 at 10:45 PM. AB 12 or AB 34"
        XCTAssertNil(ModelTestRules.apply([flight("LAX", "JFK", "2027-06-04 22:45")], text: text).items[0][.flightNumber])
    }

    func testABookingWithNothingOfItsOwnInTheEmailIsDropped() {
        let long = ModelTestCases.longEmails[3]
        // The day is printed, so only the rest can tell.
        let madeUp = [flight("JFK", "LAX", "2027-04-16", number: "AB 123", code: "CONF123"),
                      ModelTestItem([.kind: ["hotel"], .company: ["Downtown Plaza"], .from: ["Downtown Plaza"], .confirmation: ["HOTEL456"], .startDate: ["2027-04-16"]])]
        let ruled = ModelTestRules.apply(long.expected + madeUp, text: long.request.text)
        XCTAssertEqual(ruled.items, long.expected)
        XCTAssertEqual(ruled.actions.map(\.rule), [.nothingWritten, .nothingWritten])
        // One right value is enough to stay, and so is giving none.
        let hotel = email("hotel"), stay = hotel.expected[0]
        XCTAssertEqual(ModelTestRules.apply([stay.setting(.confirmation, "ZZ-1")], text: hotel.request.text).items, [stay.setting(.confirmation, nil)])
        let bare = ModelTestItem([.kind: ["hotel"], .startDate: ["2027-08-21"]])
        XCTAssertEqual(ModelTestRules.apply([bare], text: hotel.request.text).items, [bare])
    }

    func testACodeAnAirportOrAFlightNumberThatIsNotInTheEmailIsBlanked() {
        let test = email("round-trip")
        let made = test.expected[0].setting(.confirmation, "ZZZZZZ").setting(.to, "LGA").setting(.flightNumber, "DL 941")
        let ruled = ModelTestRules.apply([made, test.expected[1]], text: test.request.text)
        XCTAssertEqual(ruled.actions.prefix(3).map(\.rule), [.notWritten, .notWritten, .notWritten])
        XCTAssertNil(ruled.items[0][.confirmation])
        XCTAssertNil(ruled.items[0][.to])
        XCTAssertEqual(ruled.items[0][.flightNumber], "DL 9417")
    }

    // MARK: What a rule did

    func testEachActionIsHelpHurtOrNeither() {
        let test = email("one-way"), right = test.expected[0]
        let extra = right.setting(.kind, "hotel")
        func effects(_ answered: [ModelTestItem], _ expected: [ModelTestItem]) -> [ModelTestEffect] {
            ModelTestJudged.judge(ModelTestRules.apply(answered, text: test.request.text), answered: answered, expected: expected).map(\.effect)
        }
        XCTAssertEqual(effects([right.setting(.flightNumber, nil), extra], [right]), [.helped, .helped])
        // Two real bookings under one code and one time: dropping the second hurts.
        XCTAssertEqual(effects([right, extra], [right, extra]), [.hurt])
        XCTAssertEqual(effects([right.setting(.flightNumber, nil)], [right.setting(.flightNumber, nil)]), [.hurt])
        XCTAssertEqual(effects([right.setting(.confirmation, "ZZZZZZ")], [right]), [.neither])
    }
}
#endif
