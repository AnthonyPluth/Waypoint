import UIKit
import WebKit
import XCTest
@testable import Waypoint

@MainActor
final class FakeScreen: BrightnessScreen {
    var brightness: CGFloat = 0.4
}

final class RecordingBrightness: ScreenBrightening, @unchecked Sendable {
    private(set) var asked: [Bool] = []
    @MainActor func set(full: Bool) { asked.append(full) }
}

@MainActor
final class ScreenBrightnessTests: XCTestCase {
    private var screen: FakeScreen!
    private var center: NotificationCenter!
    private var brightness: ScreenBrightness!

    override func setUp() {
        super.setUp()
        screen = FakeScreen()
        center = NotificationCenter()
        let display = screen!
        brightness = ScreenBrightness(screen: { display }, center: center)
    }

    func testFullTurnsTheScreenAllTheWayUpAndOffPutsItBack() {
        brightness.set(full: true)
        XCTAssertEqual(screen.brightness, 1)
        XCTAssertTrue(brightness.isFull)
        brightness.set(full: false)
        XCTAssertEqual(screen.brightness, 0.4)
        XCTAssertFalse(brightness.isFull)
    }

    func testAskingTwiceKeepsTheBrightnessFromBeforeTheFirstAsk() {
        brightness.set(full: true)
        brightness.set(full: true)
        brightness.set(full: false)
        XCTAssertEqual(screen.brightness, 0.4)
    }

    func testOffWithoutFullLeavesTheScreenAlone() {
        screen.brightness = 0.7
        brightness.set(full: false)
        XCTAssertEqual(screen.brightness, 0.7)
    }

    func testLeavingTheAppGivesTheBrightnessBackAndComingBackRaisesItAgain() {
        brightness.set(full: true)
        brightness.appLeft()
        XCTAssertEqual(screen.brightness, 0.4)
        screen.brightness = 0.2
        brightness.appCameBack()
        XCTAssertEqual(screen.brightness, 1)
        brightness.set(full: false)
        XCTAssertEqual(screen.brightness, 0.2)
    }

    func testComingBackAfterTheCodeClosedChangesNothing() {
        brightness.set(full: true)
        brightness.set(full: false)
        brightness.appCameBack()
        XCTAssertEqual(screen.brightness, 0.4)
    }

    func testANewDocumentInTheWebViewLowersTheBrightness() {
        var changed = 0
        let navigation = OfflineNavigation(wrapping: nil, server: URL(string: "https://waypoint.example.com")!,
                                           showCachedPage: { _ in }, serverPageLoaded: { _ in }, documentChanged: { _ in changed += 1 })
        navigation.webView(WKWebView(), didCommit: nil)
        XCTAssertEqual(changed, 1)
    }
}
