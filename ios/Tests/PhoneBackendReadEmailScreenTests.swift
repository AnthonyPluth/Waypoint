#if PHONE_BACKEND
import SwiftUI
import UIKit
import XCTest
@testable import Waypoint

/// The "Read an email" screen itself. The simulator has no Apple model, so it reads the made-up email that Waypoint’s own readers know.
@MainActor
final class PhoneBackendReadEmailScreenTests: XCTestCase {
    func testAMadeUpEmailIsReadAndReviewOpens() async throws {
        let session = PhoneBackendScreen.session
        try await PhoneBackendScreen.open()
        let root = try XCTUnwrap(PhoneBackendWindow.window?.rootViewController)
        PhoneBackendReadEmailScreen.open(session)
        try await PhoneBackendScreen.wait("the screen that reads an email") { root.presentedViewController != nil }
        try await keepPicture("read-an-email")
        await root.dismiss(animated: false)

        let reading = PhoneBackendReadEmailTry(session: session)
        let sample = try XCTUnwrap(PhoneBackendSampleEmail.all.first { $0.id == "structured" })
        await reading.read(sample.email())
        guard case .done(let result) = reading.step else { return XCTFail("\(reading.step)") }
        XCTAssertEqual(result.bookings.map(\.title), ["Flight, added to a trip"], "\(result)")
        await root.present(UIHostingController(rootView: PhoneBackendReadEmailView(reading: reading) {}), animated: false)
        try await keepPicture("what-was-read")
        await root.dismiss(animated: false)

        reading.openReview()
        var title: String?
        for _ in 0..<600 where title != "Review" {
            try await Task.sleep(nanoseconds: 100_000_000)
            let script = "return location.hash === '#review' ? document.querySelector('h1')?.innerText : null;"
            title = (try? await session.web?.view.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .page)) as? String
        }
        XCTAssertEqual(title, "Review")
        await session.deleteData()
    }

    private func keepPicture(_ name: String) async throws {
        try await Task.sleep(nanoseconds: 1_500_000_000)
        let window = try XCTUnwrap(PhoneBackendWindow.window)
        let picture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: window.bounds).image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }, quality: .original)
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
    }
}
#endif
