#if MODEL_TEST
import Foundation
import XCTest
@testable import Waypoint

final class ModelTestCasesTests: XCTestCase {
    func testEveryExpectedCodeAirportAndFlightNumberIsInItsText() {
        for test in ModelTestCases.all {
            for item in test.expected {
                for (field, values) in item.values {
                    let column = ModelTestColumn.of(field, flight: item.isFlight)
                    if column.isCode, let value = values.first {
                        XCTAssertTrue(ModelTestCompare.appears(value, column, in: test.request.text), "\(test.id): \(value)")
                    }
                }
            }
        }
    }

    func testEveryExpectedNameTimeAndAddressIsInItsText() {
        for test in ModelTestCases.all {
            let words = ModelTestCompare.words(test.request.text), times = Set(ModelTestCompare.clockTimes(test.request.text))
            for item in test.expected {
                for field in [ModelTestField.startTime, .endTime] {
                    if let time = item[field] { XCTAssertTrue(times.contains(time), "\(test.id): \(time)") }
                }
                for time in item[.hours].map(ModelTestCompare.clockTimes) ?? [] { XCTAssertTrue(times.contains(time), "\(test.id): \(time)") }
                let places = item.isFlight ? [] : [item[.from], item[.to]]
                for value in ([item[.address], item[.name], item[.company], item[.terminal]] + places + item.all(.gates) + item.all(.networks)).compactMap({ $0 }) {
                    let said = ModelTestCompare.words(value)
                    XCTAssertTrue(ModelTestCompare.holds(words, said) || ModelTestCompare.holds(words, said.dropLast(1)), "\(test.id): \(value)")
                }
            }
        }
    }

    func testExpectedDatesAreRealAndNoBookingEndsBeforeItStarts() {
        for test in ModelTestCases.all where test.set != .lounges {
            for item in test.expected {
                let start = item[.startDate] ?? "", end = item[.endDate] ?? ""
                for day in [start, end] { XCTAssertNotNil(Self.day(day), "\(test.id): \(day)") }
                XCTAssertLessThanOrEqual(start, end, test.id)
            }
        }
    }

    /// A weekday that doesn't fit its date would set the model a riddle no real email does.
    func testEveryWeekdayInTheEmailsFitsItsDate() {
        let english = Locale(identifier: "en_US_POSIX")
        let forms = [("(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*, ([A-Z][a-z]{2})[a-z]* ([0-9]{1,2}), (20[0-9]{2})", [2, 3, 4]),
                     ("(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,? ([0-9]{2}) ([A-Za-z]{3})[a-z]* (20[0-9]{2})", [3, 2, 4])]
        var checked = 0
        for test in ModelTestCases.all {
            let text = test.request.text as NSString
            for (pattern, order) in forms {
                for match in try! NSRegularExpression(pattern: pattern).matches(in: text as String, range: NSRange(location: 0, length: text.length)) {
                    let parts = order.map { text.substring(with: match.range(at: $0)) }
                    let read = DateFormatter()
                    read.locale = english
                    read.timeZone = TimeZone(secondsFromGMT: 0)
                    read.dateFormat = "MMM d yyyy"
                    let date = read.date(from: parts.joined(separator: " "))
                    read.dateFormat = "EEE"
                    XCTAssertEqual(date.map(read.string(from:)), text.substring(with: match.range(at: 1)), "\(test.id): \(parts)")
                    checked += 1
                }
            }
        }
        XCTAssertGreaterThan(checked, 40)
    }

    func testTheSetsHoldWhatTheTestIsFor() {
        XCTAssertEqual(ModelTestCases.bookings.count, 17)
        XCTAssertEqual(ModelTestCases.lounges.count, 5)
        XCTAssertEqual(Set(ModelTestCases.all.map(\.id)).count, ModelTestCases.all.count)
        let kinds = Set(ModelTestCases.bookings.flatMap(\.expected).compactMap { $0[.kind] })
        XCTAssertEqual(kinds, ["flight", "hotel", "car", "train", "cruise", "parking"])
        XCTAssertTrue(ModelTestCases.bookings.contains { $0.expected.isEmpty })
        XCTAssertTrue(ModelTestCases.lounges.contains { $0.expected.contains { $0.all(.networks).isEmpty } })
        XCTAssertTrue(ModelTestCases.lounges.contains { $0.expected.contains { $0[.side] == "landside" } })
    }

    func testTheLongEmailsAreAsLongAsTheySayWithTheBookingAtBothEnds() {
        for (test, length) in zip(ModelTestCases.longEmails, ModelTestCases.lengths) {
            let text = test.request.text
            XCTAssertLessThan(abs(text.count - length), 200, test.id)
            XCTAssertTrue(text.hasPrefix(ModelTestCases.longOpening))
            XCTAssertTrue(text.hasSuffix(ModelTestCases.longClosing))
        }
    }

    func testTheRightAnswersScoreAsRight() {
        for test in ModelTestCases.all {
            XCTAssertTrue(ModelTestScorer.score(expected: test.expected, answered: test.expected, text: test.request.text).allRight, test.id)
        }
        for test in ModelTestCases.bookings + ModelTestCases.longEmails {
            XCTAssertEqual(ModelTestParts.merge([test.expected, test.expected]), test.expected, test.id)
        }
    }

    func testEmailAddressesAndLinksAreExamples() {
        for test in ModelTestCases.all {
            let hosts = ModelTestCompare.words(test.request.text.replacingOccurrences(of: "@", with: " at ").replacingOccurrences(of: "://", with: " at "))
            for (index, word) in hosts.enumerated() where word == "at" && index + 2 < hosts.count && hosts[index + 2] == "com" {
                XCTAssertEqual(hosts[index + 1], "example", test.id)
            }
        }
    }

    private static func day(_ value: String) -> Date? {
        let read = DateFormatter()
        read.locale = Locale(identifier: "en_US_POSIX")
        read.dateFormat = "yyyy-MM-dd"
        read.isLenient = false
        return read.date(from: value)
    }
}
#endif
