#if PHONE_BACKEND
import SwiftUI
import UIKit
import WebKit
import XCTest
@testable import Waypoint

/// The "Look up a flight" screen, with made-up flight numbers. What Apple shows after a tap can only be seen on a real iPhone.
@MainActor
final class PhoneBackendFlightLookupTests: XCTestCase {
    func testEachBoxFindsFlightNumbersAndHoldsTheTypedOne() async throws {
        let lookup = PhoneBackendFlightLookup()
        let window = UIWindow(windowScene: try await scene())
        window.windowLevel = .alert
        window.rootViewController = UIHostingController(rootView: PhoneBackendFlightLookupView(lookup: lookup))
        window.isHidden = false
        defer { window.isHidden = true }

        XCTAssertEqual(lookup.number, "")
        XCTAssertEqual(lookup.textView.text, "My flight … leaves today.")
        XCTAssertEqual(lookup.textView.dataDetectorTypes, .flightNumber)
        XCTAssertFalse(lookup.textView.isEditable)
        XCTAssertTrue(lookup.textView.isSelectable)
        for web in [lookup.webView, lookup.emailWebView] {
            XCTAssertEqual(web.configuration.dataDetectorTypes, .flightNumber)
            XCTAssertFalse(web.configuration.websiteDataStore.isPersistent)
        }

        lookup.number = " DL 9417 "
        XCTAssertEqual(lookup.textView.text, "My flight DL 9417 leaves today.")
        try await check(lookup.webView, shows: "My flight DL 9417 leaves today.")
        try await check(lookup.emailWebView, shows: PhoneBackendFlightLookup.emailSentence("DL 9417", on: Date()))
        add(try await PhoneBackendPicture.of(window, "flight-lookup"))
        for box in [lookup.textView, lookup.webView, lookup.emailWebView] as [UIView] { XCTAssertTrue(box.window === window) }
        let links = try await flightLinks(in: lookup.webView), emailLinks = try await flightLinks(in: lookup.emailWebView)
        PhoneBackendMeasures.add("flight numbers made into links in this simulator: web page \(links), worded like an email \(emailLinks)")

        lookup.number = "<b>DL&9417</b>"
        XCTAssertEqual(lookup.textView.text, "My flight <b>DL&9417</b> leaves today.")
        try await check(lookup.webView, shows: "My flight <b>DL&9417</b> leaves today.")
    }

    func testTheEmailsSentenceHasTheDateAndTheNameOfAnAirlineOnTheList() throws {
        let day = try XCTUnwrap(Calendar(identifier: .gregorian).date(from: DateComponents(year: 2027, month: 3, day: 8, hour: 12)))
        for (number, sentence) in [
            "DL 9417": "My Delta Air Lines flight DL 9417 leaves today, Monday, March 8, 2027.",
            "b69417": "My JetBlue flight b69417 leaves today, Monday, March 8, 2027.",
            "ZZ 9417": "My flight ZZ 9417 leaves today, Monday, March 8, 2027.",
            "DL": "My flight DL leaves today, Monday, March 8, 2027.",
        ] {
            XCTAssertEqual(PhoneBackendFlightLookup.emailSentence(number, on: day), sentence)
        }
    }

    private func scene() async throws -> UIWindowScene {
        for _ in 0..<100 {
            if let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first { return scene }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "The app has no window scene.")
    }

    private func check(_ web: WKWebView, shows wanted: String) async throws {
        var shown = ""
        for _ in 0..<300 where shown != wanted {
            try await Task.sleep(nanoseconds: 100_000_000)
            shown = (try? await web.callAsyncJavaScript("return document.body.innerText.trim();", arguments: [:], in: nil, contentWorld: .defaultClient)) as? String ?? ""
        }
        XCTAssertEqual(shown, wanted)
    }

    /// WebKit marks the links it makes. Only said in the log: whether a simulator finds them is Apple's to change.
    private func flightLinks(in web: WKWebView) async throws -> Int {
        try await web.callAsyncJavaScript("return document.querySelectorAll('a[x-apple-data-detectors]').length;", arguments: [:], in: nil, contentWorld: .defaultClient) as? Int ?? 0
    }
}
#endif
