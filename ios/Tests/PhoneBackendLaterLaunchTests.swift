#if PHONE_BACKEND
import XCTest
@testable import Waypoint

final class PhoneBackendLaterLaunchTests: XCTestCase {
    override func tearDown() {
        attachPhoneBackendMeasures()
        super.tearDown()
    }

    @MainActor
    func testWhatAnEarlierLaunchSavedIsStillThere() async throws {
        let (phone, page) = try await PhoneBackendMeasures.time("everything, from starting Python to the trips on the page") {
            let phone = try await PhoneBackendUnderTest.onTheKeptDatabase()
            let page = try PhoneBackendPage(PhoneBackendPages(backend: phone))
            page.open("#trips")
            try await page.waitForText(PhoneBackendFirstLaunchTests.trip)
            return (phone, page)
        }
        defer { page.close() }
        PhoneBackendMeasures.memory("memory with the page open")
        let trips = try await phone.handle(PhoneBackendRequest(target: "/api/trips"))
        XCTAssertTrue(String(decoding: trips.body, as: UTF8.self).contains(PhoneBackendEmails.code))
        add(try await page.picture("trips-after-relaunch"))
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
    }
}
#endif
