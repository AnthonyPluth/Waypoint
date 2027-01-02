#if PHONE_BACKEND
import UserNotifications
import WebKit
import XCTest
@testable import Waypoint

actor PhoneBackendFakeIPhone: PhoneBackendNotifying {
    private(set) var says = PhoneBackendPermission.allowed
    private(set) var pending: [String: PhoneBackendReminder] = [:]
    private(set) var shown: [String: PhoneBackendReminder] = [:]
    private(set) var adds: [String] = []
    private(set) var asks = 0
    private var others = 0
    private var refuses: Set<String> = []
    private var answer = PhoneBackendPermission.allowed
    private var afterAnAdd: (@Sendable () async -> Void)?

    func set(permission: PhoneBackendPermission) { says = permission }
    func set(others count: Int) { others = count }
    func refuse(_ ids: Set<String>) { refuses = ids }
    func willAnswer(_ permission: PhoneBackendPermission) { answer = permission }
    func after(anAdd work: (@Sendable () async -> Void)?) { afterAnAdd = work }

    func comes(_ id: String) { shown[id] = pending.removeValue(forKey: id) }

    var ids: [String] { pending.keys.sorted() }

    func permission() -> PhoneBackendPermission { says }

    func ask() {
        asks += 1
        if says == .unasked { says = answer }
    }

    func waiting() -> [PhoneBackendWaiting] { pending.values.map { PhoneBackendWaiting(id: $0.id, title: $0.title, body: $0.body, marks: $0.marks) } }

    func waitingForOthers() -> Int { others }

    func shownRefs() -> Set<String> { Set(shown.values.map(\.ref)) }

    func add(_ reminder: PhoneBackendReminder) async throws {
        if refuses.contains(reminder.id) { throw PhonePythonFailure(description: "refused") }
        adds.append(reminder.id)
        if reminder.isDue(at: Date()) { shown[reminder.id] = reminder } else { pending[reminder.id] = reminder }
        await afterAnAdd?()
    }

    func takeBack(_ ids: [String]) { for id in ids { pending[id] = nil } }

    func takeAllBack() {
        pending = [:]
        shown = [:]
    }
}

actor PhoneBackendFakePlan {
    private(set) var asked: [(waiting: [String], room: Int)] = []
    private(set) var handed: [[String: Double]] = []
    private var coming: [PhoneBackendReminder] = []
    private var fails = false

    func set(_ reminders: [PhoneBackendReminder]) { coming = reminders }
    func set(fails: Bool) { self.fails = fails }

    func plan(_ waiting: [String], _ room: Int) throws -> [PhoneBackendReminder] {
        asked.append((waiting.sorted(), room))
        if fails { throw PhonePythonFailure(description: "no plan") }
        return Array(coming.prefix(max(room, 0)))
    }

    func hand(_ given: [String: Double]) { handed.append(given) }
}

@MainActor
final class PhoneBackendRemindersTests: XCTestCase {
    private let iPhone = PhoneBackendFakeIPhone()
    private let backend = PhoneBackendFakePlan()
    private let later = Date().timeIntervalSince1970.rounded() + 86_400

    private func reminders() -> PhoneBackendReminders {
        let backend = backend
        return PhoneBackendReminders(notifications: iPhone, plan: { _, waiting, room in try await backend.plan(waiting, room) }, handed: { _, given in await backend.hand(given) })
    }

    private func reminder(_ number: Int, title: String = "Check in", comes: Double? = nil, local: String? = nil) -> PhoneBackendReminder {
        PhoneBackendReminder(id: "check-in-\(number)", ref: "check_in \(number)@2030-06-04T19:00", title: title, body: "Check-in is open.", page: "#trip/\(number)", comes: comes ?? later + Double(number), local: local)
    }

    func testWhatIsComingIsHandedToTheIPhoneAndOnlyWhatChangedIsHandedAgain() async {
        let reminders = reminders()
        let early = await reminders.refresh()
        XCTAssertFalse(early)
        await backend.set([reminder(1), reminder(2)])
        reminders.open()
        var isSet = await reminders.refresh()
        XCTAssertTrue(isSet)
        var ids = await iPhone.ids
        XCTAssertEqual(ids, ["check-in-1", "check-in-2"])

        await backend.set([reminder(1), reminder(2, title: "Moved"), reminder(3)])
        isSet = await reminders.refresh()
        XCTAssertTrue(isSet)
        let adds = await iPhone.adds
        XCTAssertEqual(adds, ["check-in-1", "check-in-2", "check-in-2", "check-in-3"])
        let moved = await iPhone.pending["check-in-2"]?.title
        XCTAssertEqual(moved, "Moved")

        await backend.set([reminder(3)])
        isSet = await reminders.refresh()
        XCTAssertTrue(isSet)
        ids = await iPhone.ids
        XCTAssertEqual(ids, ["check-in-3"])
        let handed = await backend.handed.last
        XCTAssertEqual(handed, [reminder(3).ref: reminder(3).comes])
        let waiting = await backend.asked.last?.waiting
        XCTAssertEqual(waiting, [1, 2, 3].map { reminder($0).ref })
    }

    func testOtherNotificationsKeepTheirRoom() async {
        await iPhone.set(others: 60)
        await backend.set((1...10).map { reminder($0) })
        let reminders = reminders()
        reminders.open()
        let isSet = await reminders.refresh()
        XCTAssertTrue(isSet)
        let ids = await iPhone.ids
        XCTAssertEqual(ids, (1...4).map { "check-in-\($0)" })
        let room = await backend.asked.last?.room
        XCTAssertEqual(room, 4)
    }

    func testADueReminderIsToldOnceAlsoWhenItCouldNotBeRecorded() async {
        await backend.set([reminder(1, comes: Date().timeIntervalSince1970 - 60)])
        let reminders = reminders()
        reminders.open()
        _ = await reminders.refresh()
        _ = await reminders.refresh()
        let adds = await iPhone.adds
        XCTAssertEqual(adds, ["check-in-1"])
    }

    func testAPermissionTakenAwayTakesThemBackAndGivenBackSetsThemAgain() async {
        await backend.set([reminder(1)])
        let reminders = reminders()
        reminders.open()
        _ = await reminders.refresh()
        for permission in [PhoneBackendPermission.denied, .unasked] {
            await iPhone.set(permission: permission)
            let isSet = await reminders.refresh()
            XCTAssertTrue(isSet)
            let ids = await iPhone.ids
            XCTAssertEqual(ids, [])
            let handed = await backend.handed.last
            XCTAssertEqual(handed, [:])
        }
        await iPhone.set(permission: .allowed)
        _ = await reminders.refresh()
        let ids = await iPhone.ids
        XCTAssertEqual(ids, ["check-in-1"])
        let asks = await iPhone.asks
        XCTAssertEqual(asks, 0)
    }

    func testAReminderTheIPhoneRefusesIsSaidAndNotRecorded() async {
        await iPhone.refuse(["check-in-1"])
        await backend.set([reminder(1), reminder(2)])
        let reminders = reminders()
        reminders.open()
        var isSet = await reminders.refresh()
        XCTAssertFalse(isSet)
        let handed = await backend.handed.last
        XCTAssertEqual(handed, [reminder(2).ref: reminder(2).comes])
        await iPhone.refuse([])
        isSet = await reminders.refresh()
        XCTAssertTrue(isSet)
    }

    func testAPlanThatFailsLeavesWhatIsSetAndSaysSo() async {
        await backend.set([reminder(1)])
        let reminders = reminders()
        reminders.open()
        _ = await reminders.refresh()
        await backend.set(fails: true)
        let isSet = await reminders.refresh()
        XCTAssertFalse(isSet)
        let ids = await iPhone.ids
        XCTAssertEqual(ids, ["check-in-1"])
    }

    func testGoingBackTakesAllBackEvenWhileTheyAreBeingSetAndOpeningAgainSetsThemAgain() async {
        await backend.set((1...20).map { reminder($0) })
        let reminders = reminders()
        reminders.open()
        await iPhone.after(anAdd: { await reminders.leave() })
        _ = await reminders.refresh()
        await iPhone.after(anAdd: nil)
        _ = await reminders.leave().value
        var ids = await iPhone.ids
        XCTAssertEqual(ids, [])
        let handed = await backend.handed.last
        XCTAssertEqual(handed, [:])
        reminders.changed()
        let isSet = await reminders.refresh()
        XCTAssertFalse(isSet)
        ids = await iPhone.ids
        XCTAssertEqual(ids, [])

        reminders.open()
        reminders.leave()
        reminders.open()
        _ = await reminders.refresh()
        ids = await iPhone.ids
        XCTAssertEqual(ids.count, 20)
    }

    func testGoingBackWithoutHavingOpenedAsksTheBackendNothing() async {
        let reminders = reminders()
        _ = await reminders.leave().value
        let handed = await backend.handed
        XCTAssertEqual(handed, [])
    }

    func testEachBecomesANotificationOfOurOwnAtItsTime() throws {
        let now = Date(timeIntervalSince1970: 1_780_000_000)
        let new = Calendar(identifier: .gregorian)
        let checkIn = PhoneBackendNotifications.request(reminder(7, comes: 1_780_090_061), now: now)
        XCTAssertEqual(checkIn.identifier, "on-this-iphone-check-in-7")
        XCTAssertTrue(PhoneBackendNotifications.isOurs(checkIn.identifier))
        XCTAssertFalse(PhoneBackendNotifications.isOurs("arrival-7"))
        XCTAssertEqual([checkIn.content.title, checkIn.content.body], ["Check in", "Check-in is open."])
        XCTAssertEqual(checkIn.content.userInfo as? [String: String], ["ref": "check_in 7@2030-06-04T19:00", "page": "#trip/7", "time": "1780090061.0"])
        let instant = try XCTUnwrap((checkIn.trigger as? UNCalendarNotificationTrigger)?.dateComponents)
        XCTAssertEqual(instant.timeZone?.secondsFromGMT(), 0)
        XCTAssertEqual(new.date(from: instant), Date(timeIntervalSince1970: 1_780_090_061))
        XCTAssertEqual(checkIn.trigger?.repeats, false)

        let dayOf = PhoneBackendNotifications.request(reminder(8, comes: 1_780_090_061, local: "2030-06-04T07:00"), now: now, calendar: new)
        let morning = try XCTUnwrap((dayOf.trigger as? UNCalendarNotificationTrigger)?.dateComponents)
        XCTAssertEqual(morning, DateComponents(year: 2030, month: 6, day: 4, hour: 7, minute: 0))
        let elsewhere = try XCTUnwrap(PhoneBackendNotifications.parts(reminder(8, local: "2030-06-04T07:00"), now: now, calendar: Calendar(identifier: .buddhist)))
        XCTAssertEqual([elsewhere.year, elsewhere.month, elsewhere.day, elsewhere.hour, elsewhere.minute], [2030, 6, 4, 7, 0])
        XCTAssertEqual(elsewhere.calendar?.identifier, .gregorian)
        XCTAssertNil(elsewhere.timeZone)

        XCTAssertNil(PhoneBackendNotifications.request(reminder(9, comes: now.timeIntervalSince1970), now: now).trigger)
        XCTAssertNotNil(PhoneBackendNotifications.request(reminder(9, comes: 0, local: "2030-06-04T07:00"), now: now).trigger)
    }

    func testWhatIOSSaysOfThePermissionIsReadAsAPersonWouldSeeIt() {
        for status in [UNAuthorizationStatus.authorized, .provisional] {
            XCTAssertEqual(PhoneBackendNotifications.permission(status, showsThem: true), .allowed)
            XCTAssertEqual(PhoneBackendNotifications.permission(status, showsThem: false), .denied)
        }
        XCTAssertEqual(PhoneBackendNotifications.permission(.denied, showsThem: true), .denied)
        XCTAssertEqual(PhoneBackendNotifications.permission(.notDetermined, showsThem: false), .unasked)
    }

    func testTheClockSentHasTheIPhonesOwnOffset() throws {
        let moment = Date(timeIntervalSince1970: 1_793_514_600)
        XCTAssertEqual(PhoneBackendReminders.clock(moment, in: try XCTUnwrap(TimeZone(identifier: "America/New_York"))), "2026-11-01T01:30:00-05:00")
        XCTAssertEqual(PhoneBackendReminders.clock(moment.addingTimeInterval(-3_600), in: try XCTUnwrap(TimeZone(identifier: "America/New_York"))), "2026-11-01T01:30:00-04:00")
    }

    func testThePageIsAnsweredAndOnlyAskingAsksIOS() async {
        await iPhone.set(permission: .unasked)
        await iPhone.willAnswer(.denied)
        let reminders = reminders()
        reminders.open()
        var opened = 0
        let page = PhoneBackendRemindersInThePage(reminders: reminders, openSettings: { opened += 1 })
        for (asked, permission, asks) in [("state", "unasked", 0), ("allow", "denied", 1), ("settings", "denied", 1)] {
            let answer = await page.answer(asked)
            XCTAssertEqual(answer?["version"] as? Int, 1)
            XCTAssertEqual(answer?["permission"] as? String, permission)
            XCTAssertEqual(answer?["set"] as? Bool, true)
            let count = await iPhone.asks
            XCTAssertEqual(count, asks)
        }
        XCTAssertEqual(opened, 1)
        let other = await page.answer("remove everything")
        XCTAssertNil(other)
        let test = await PhoneBackendRemindersInThePage(reminders: nil, openSettings: { opened += 1 }).answer("allow")
        XCTAssertTrue(test?["permission"] is NSNull)
        XCTAssertEqual(opened, 1)
    }

    func testOnlyTheAppsOwnTripsSetReminders() {
        XCTAssertNotNil(PhoneBackendSession.app.reminders)
        XCTAssertNil(PhoneBackendSession.shared.reminders)
        XCTAssertNil(PhoneBackendSession(folder: .test).reminders)
    }
}

@MainActor
final class PhoneBackendRemindersPageTests: XCTestCase {
    private static let trip = "Reminders on this iPhone"

    private func send(_ target: String, _ body: String, to phone: PhoneBackend) async throws -> [String: Any] {
        let answer = try await phone.handle(PhoneBackendRequest(
            method: "POST", target: target, headers: ["Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1", "Content-Type": "application/json"], body: Data(body.utf8)))
        XCTAssertEqual(answer.status, 200, String(decoding: answer.body, as: UTF8.self))
        return try XCTUnwrap(try JSONSerialization.jsonObject(with: answer.body) as? [String: Any])
    }

    private func date(_ days: Int) -> String { String(PhoneBackendReminders.clock(Date().addingTimeInterval(Double(days) * 86_400)).prefix(10)) }

    private func wait(_ what: String, in web: PhoneBackendWeb, until done: () async throws -> Bool) async throws {
        for _ in 0..<600 {
            if try await done() { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw PhonePythonFailure(description: "Waited too long for \(what). The page shows: \(try await text(of: web).prefix(1_000))")
    }

    private func run(_ script: String, in web: PhoneBackendWeb) async throws -> Any? {
        try await web.view.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .page)
    }

    private func window(showing web: PhoneBackendWeb) throws -> UIWindow {
        let window = UIWindow(windowScene: try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first))
        window.windowLevel = .alert
        let controller = UIViewController()
        controller.view = web.view
        window.rootViewController = controller
        window.isHidden = false
        return window
    }

    private func text(of web: PhoneBackendWeb) async throws -> String { try await run("return document.body.innerText;", in: web) as? String ?? "" }

    func testASwitchInSettingsAsksIOSAndSetsTheRemindersOfTheTripsAndAChangeMovesThem() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let iPhone = PhoneBackendFakeIPhone()
        await iPhone.set(permission: .unasked)
        let reminders = PhoneBackendReminders(
            notifications: iPhone, plan: { try await phone.comingReminders(at: $0, waiting: $1, room: $2) }, handed: { try await phone.remindersHanded(at: $0, $1) })
        let web = PhoneBackendWeb(phone: phone, reminders: reminders)
        let window = try window(showing: web)
        defer { window.isHidden = true }
        try await web.open()
        reminders.open()

        _ = try await send("/api/reminders", #"{"check_in": true, "day_of": true}"#, to: phone)
        let made = try await send("/api/trips", #"{"name": "\#(Self.trip)", "start_date": "\#(date(20))", "end_date": "\#(date(22))"}"#, to: phone)
        let trip = try XCTUnwrap(made["id"] as? Int)
        let flight = #"{"trip_id": \#(trip), "kind": "flight", "origin": "JFK", "destination": "LHR", "provider": "Delta", "flight_number": "DL1", "start_local": "\#(date(20))T19:00", "end_local": "\#(date(21))T07:00"}"#
        _ = try await send("/api/segments", flight, to: phone)

        _ = try await run("location.hash = '#settings/offline';", in: web)
        try await wait("the switches", in: web) { try await text(of: web).contains("Check-in opens") }
        let before = await (iPhone.asks, iPhone.ids)
        XCTAssertEqual(before.0, 0)
        XCTAssertEqual(before.1, [])
        add(try await PhoneBackendPicture.of(window, "reminders-1-off"))
        let click = "[...document.querySelectorAll('label')].find((each) => each.innerText.includes('Check-in opens')).querySelector('input').click();"
        _ = try await run(click, in: web)
        try await wait("the reminders", in: web) { await iPhone.ids.contains { $0.hasPrefix("check-in-") } }
        let after = await (iPhone.asks, iPhone.ids)
        XCTAssertEqual(after.0, 1)
        XCTAssertFalse(after.1.contains { $0.hasPrefix("day-of-") })
        add(try await PhoneBackendPicture.of(window, "reminders-2-check-in-on"))

        func ours() async -> PhoneBackendReminder? { await iPhone.pending.values.first { $0.page == "#trip/\(trip)" } }
        let found = await ours()
        let first = try XCTUnwrap(found)
        web.show("#settings/backup")
        web.show(first.page)
        try await wait("the trip a tap opens", in: web) { try await text(of: web).contains(Self.trip) }
        XCTAssertEqual(web.view.url?.fragment, "trip/\(trip)")
        _ = try await run("await fetch('/api/trips/\(trip)', { method: 'DELETE', headers: { 'X-Waypoint': '1' } });", in: web)
        try await wait("the reminder to go", in: web) { await ours() == nil }
        let ids = await iPhone.ids
        XCTAssertFalse(ids.contains(first.id))

        await iPhone.set(permission: .denied)
        _ = try await run("location.hash = '#settings/offline';", in: web)
        try await wait("what to do about it", in: web) { try await text(of: web).contains("Notifications are off for Waypoint") }
        add(try await PhoneBackendPicture.of(window, "reminders-3-not-allowed"))
        XCTAssertEqual(PhoneBackendSockets.listening(), [])
    }

    func testAnEmailSharedInMailAndARestoreSetThemAgain() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let iPhone = PhoneBackendFakeIPhone()
        let reminders = PhoneBackendReminders(
            notifications: iPhone, plan: { try await phone.comingReminders(at: $0, waiting: $1, room: $2) }, handed: { try await phone.remindersHanded(at: $0, $1) })
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("phone-backend-reminders-\(UUID().uuidString)", isDirectory: true)
        let inbox = PhoneBackendInbox(isWithoutServer: { true }, noServerIsSaved: { true }, inbox: { ShareInbox(directory: folder) })
        let web = PhoneBackendWeb(phone: phone, inbox: inbox, reminders: reminders)
        let window = try window(showing: web)
        defer {
            window.isHidden = true
            phone.changed = {}
            try? FileManager.default.removeItem(at: folder)
        }
        _ = try await send("/api/reminders", #"{"check_in": true, "day_of": false}"#, to: phone)
        reminders.open()
        _ = await reminders.refresh()
        let before = await iPhone.ids
        func isNew() async -> Bool { await iPhone.ids.contains { !before.contains($0) } }

        let saved = try await phone.handle(PhoneBackendRequest(target: "/api/backup"))
        XCTAssertEqual(saved.status, 200)
        let email = """
        <html><body><script type="application/ld+json">
        {"@context": "https://schema.org", "@type": "FlightReservation", "reservationNumber": "EX4R8K", "reservationStatus": "https://schema.org/ReservationConfirmed",
         "underName": {"@type": "Person", "name": "Robin Example"},
         "reservationFor": {"@type": "Flight", "flightNumber": "9418", "airline": {"@type": "Airline", "name": "Delta Air Lines", "iataCode": "DL"},
          "departureAirport": {"@type": "Airport", "name": "Atlanta", "iataCode": "ATL"}, "departureTime": "\(date(9))T07:20:00",
          "arrivalAirport": {"@type": "Airport", "name": "Boston", "iataCode": "BOS"}, "arrivalTime": "\(date(9))T09:58:00"}}
        </script><p>Your made-up trip is booked. Confirmation EX4R8K.</p></body></html>
        """
        _ = try ShareInbox(directory: folder).add(kind: .file, name: "Example.html", file: Data(email.utf8))
        try await web.open()
        try await wait("the shared flight's reminder", in: web) { await isNew() }
        try await wait("the shared email to go", in: web) { ShareInbox(directory: folder).pending().isEmpty }

        let restored = try await phone.handle(PhoneBackendRequest(method: "POST", target: "/api/restore", headers: ["Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"], body: saved.body))
        XCTAssertEqual(restored.status, 200, String(decoding: restored.body, as: UTF8.self))
        try await wait("the reminders of the restored trips", in: web) { await iPhone.ids == before }
    }

    func testThePageOfTheHiddenTestCannotSetReminders() async throws {
        let phone = try await PhoneBackendUnderTest.onANewDatabase()
        let web = PhoneBackendWeb(phone: phone)
        try await web.open()
        let permission = try await run(Self.ask, in: web) as? String
        XCTAssertEqual(permission, "null")
    }

    func testAServersPageIsRefusedAndIOSIsNotAsked() async throws {
        let iPhone = PhoneBackendFakeIPhone()
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        PhoneBackendBridge(reminders: PhoneBackendReminders(notifications: iPhone, plan: { _, _, _ in [] }, handed: { _, _ in })).serve(in: configuration)
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.loadHTMLString("<p>A made-up page</p>", baseURL: URL(string: "https://waypoint.example/"))
        for _ in 0..<600 {
            if try await view.callAsyncJavaScript("return location.protocol;", arguments: [:], in: nil, contentWorld: .page) as? String == "https:" { break }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        let answer = try await view.callAsyncJavaScript(Self.ask, arguments: [:], in: nil, contentWorld: .page) as? String
        XCTAssertEqual(answer, "refused: Reminders can’t be set here.")
        let asks = await iPhone.asks
        XCTAssertEqual(asks, 0)
    }

    private static let ask = """
    try {
      const reply = await window.webkit.messageHandlers.\(PhoneBackendBridge.name).postMessage({ type: "reminders", ask: "allow" });
      return String(reply.permission);
    } catch (error) { return "refused: " + (error.message || error); }
    """
}
#endif
