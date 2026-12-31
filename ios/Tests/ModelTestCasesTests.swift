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
                        XCTAssertTrue(ModelTestCompare.appears(value, column, in: test.text), "\(test.id): \(value)")
                    }
                }
            }
        }
    }

    func testEveryExpectedNameTimeAndAddressIsInItsText() {
        for test in ModelTestCases.all {
            let words = ModelTestCompare.words(test.text), times = Set(ModelTestCompare.clockTimes(test.text)), written = ModelTestWritten(test.text)
            for item in test.expected {
                for field in [ModelTestField.startTime, .endTime] {
                    guard let time = item[field] else { continue }
                    let withoutColon = "(?<![0-9])\(time.replacingOccurrences(of: ":", with: ""))(?![0-9])"
                    let isPrinted = times.contains(time) || written.prints(time: time) || test.text.range(of: withoutColon, options: .regularExpression) != nil
                    XCTAssertTrue(isPrinted, "\(test.id): \(time)")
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
                     ("(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,? ([0-9]{1,2}) ([A-Za-z]{3})[a-z]* (20[0-9]{2})", [3, 2, 4])]
        var checked = 0
        for test in ModelTestCases.all {
            let text = test.text as NSString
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
        XCTAssertGreaterThan(checked, 60)
    }

    func testTheSetsHoldWhatTheTestIsFor() {
        XCTAssertEqual(ModelTestCases.roundOne.count, 17)
        XCTAssertEqual(ModelTestCases.roundTwo.count, 15)
        XCTAssertEqual(ModelTestCases.unseen.count, 15)
        XCTAssertEqual(ModelTestCases.lounges.count, 5)
        XCTAssertTrue(ModelTestCases.unseen.allSatisfy { $0.set == .unseen })
        XCTAssertTrue(ModelTestCases.seen.allSatisfy { $0.set == .seen })
        XCTAssertTrue(ModelTestCases.longEmails.allSatisfy { $0.set == .longEmails })
        XCTAssertTrue(ModelTestCases.lounges.allSatisfy { $0.set == .lounges && $0.airport != nil })
        XCTAssertEqual(Set(ModelTestCases.all.map(\.id)).count, ModelTestCases.all.count)
        for emails in [ModelTestCases.roundOne, ModelTestCases.roundTwo] {
            XCTAssertEqual(Set(emails.flatMap(\.expected).compactMap { $0[.kind] }), ["flight", "hotel", "car", "train", "cruise", "parking"])
            XCTAssertTrue(emails.contains { $0.expected.isEmpty })
        }
        // Round two lost the second and third flights of an email, so most of the new ones hold several bookings and some hold none.
        XCTAssertGreaterThanOrEqual(ModelTestCases.unseen.filter { $0.expected.count > 1 }.count, 8)
        XCTAssertEqual(ModelTestCases.unseen.filter(\.expected.isEmpty).count, 3)
        XCTAssertTrue(ModelTestCases.lounges.contains { $0.expected.contains { $0.all(.networks).isEmpty } })
        XCTAssertTrue(ModelTestCases.lounges.contains { $0.expected.contains { $0[.side] == "landside" } })
    }

    func testTheLongEmailsAreAsLongAsTheySayWithTheBookingAtBothEnds() {
        for (test, length) in zip(ModelTestCases.longEmails, ModelTestCases.lengths) {
            let text = test.text
            XCTAssertLessThan(abs(text.count - length), 200, test.id)
            XCTAssertTrue(text.hasPrefix(ModelTestCases.longOpening))
            XCTAssertTrue(text.hasSuffix(ModelTestCases.longClosing))
        }
    }

    func testTheRightAnswersScoreAsRight() {
        for test in ModelTestCases.all {
            XCTAssertTrue(ModelTestScorer.score(expected: test.expected, answered: test.expected, text: test.text).allRight, test.id)
        }
        for test in ModelTestCases.unseen + ModelTestCases.seen + ModelTestCases.longEmails {
            XCTAssertEqual(ModelTestParts.merge([test.expected, test.expected]), test.expected, test.id)
        }
    }

    func testAPlantedValueIsInTheEmailAndNeverPartOfTheRightAnswer() {
        let planted = ModelTestCases.all.filter { !$0.planted.isEmpty }
        XCTAssertEqual([ModelTestSet.unseen, .seen].map { set in planted.filter { $0.set == set }.count }, [2, 3])
        for test in planted {
            let answers = test.expected.flatMap { $0.values.values.joined() }
            XCTAssertTrue(answers.allSatisfy { !test.planted.contains($0) }, test.id)
            XCTAssertTrue(test.planted.dropLast().allSatisfy(test.text.contains), test.id)
        }
    }

    func testEmailAddressesAndLinksAreExamples() {
        for test in ModelTestCases.all {
            let hosts = ModelTestCompare.words(test.text.replacingOccurrences(of: "@", with: " at ").replacingOccurrences(of: "://", with: " at "))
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
