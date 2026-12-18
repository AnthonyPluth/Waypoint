import XCTest
@testable import Waypoint

final class ShareInboxTests: XCTestCase {
    private var root: URL!
    private var clock = Date(timeIntervalSince1970: 1_790_000_000)

    override func setUp() {
        super.setUp()
        root = FileManager.default.temporaryDirectory.appendingPathComponent("share-\(UUID().uuidString)")
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: root)
        super.tearDown()
    }

    private func inbox() -> ShareInbox { ShareInbox(directory: root, now: { [unowned self] in clock }) }

    func testTextIsKeptAndComesBackOldestFirst() throws {
        let box = inbox()
        let first = try box.add(kind: .text, text: "hotel in Lisbon")
        clock.addTimeInterval(5)
        let second = try box.add(kind: .url, url: "https://example.com/a")
        XCTAssertEqual(box.pending().map(\.id), [first.id, second.id])
        XCTAssertEqual(box.pending().first?.text, "hotel in Lisbon")
    }

    func testAFileIsKeptWithItsBytesAndItsName() throws {
        let box = inbox()
        let item = try box.add(kind: .file, name: "Booking.EML", file: Data("Subject: x\r\n\r\nhi".utf8))
        XCTAssertEqual(box.file(for: item), Data("Subject: x\r\n\r\nhi".utf8))
        XCTAssertEqual(box.pending().first?.name, "Booking.EML")
    }

    func testNothingToShareAndWhatCannotBeReadAreRefused() {
        let box = inbox()
        XCTAssertThrowsError(try box.add(kind: .text, text: "  \n ")) { XCTAssertEqual($0 as? ShareError, .nothingToShare) }
        XCTAssertThrowsError(try box.add(kind: .file, name: "a.eml", file: Data())) { XCTAssertEqual($0 as? ShareError, .nothingToShare) }
        XCTAssertThrowsError(try box.add(kind: .file, name: "ticket.pdf", file: Data("%PDF".utf8))) { XCTAssertEqual($0 as? ShareError, .unsupportedFile) }
        XCTAssertThrowsError(try box.add(kind: .file, name: "a.eml", file: Data(count: ShareLimits.file + 1))) { XCTAssertEqual($0 as? ShareError, .tooLarge) }
        XCTAssertThrowsError(try box.add(kind: .text, text: String(repeating: "a", count: ShareLimits.text + 1))) { XCTAssertEqual($0 as? ShareError, .tooLarge) }
        XCTAssertEqual(box.pending(), [])
    }

    func testTheInboxHoldsAtMostTwentyItems() throws {
        let box = inbox()
        for n in 0..<ShareLimits.items { _ = try box.add(kind: .text, text: "item \(n)") }
        XCTAssertThrowsError(try box.add(kind: .text, text: "one more")) { XCTAssertEqual($0 as? ShareError, .full) }
        XCTAssertEqual(box.pending().count, ShareLimits.items)
    }

    func testAnItemOlderThanAWeekIsDeletedWithItsFile() throws {
        let box = inbox()
        let item = try box.add(kind: .file, name: "a.ics", file: Data("BEGIN:VCALENDAR".utf8))
        clock.addTimeInterval(ShareLimits.keptFor + 1)
        XCTAssertEqual(box.pending(), [])
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.appendingPathComponent(item.id + ".bin").path))
    }

    func testAnItemWhoseFileIsGoneOrWhoseRecordIsBrokenIsDropped() throws {
        let box = inbox()
        let item = try box.add(kind: .file, name: "a.txt", file: Data("hello".utf8))
        try FileManager.default.removeItem(at: root.appendingPathComponent(item.id + ".bin"))
        try Data("not json".utf8).write(to: root.appendingPathComponent("broken.json"))
        XCTAssertEqual(box.pending(), [])
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.appendingPathComponent("broken.json").path))
    }

    func testRemovingOneLeavesTheOthersAndClearingEmptiesTheFolder() throws {
        let box = inbox()
        let a = try box.add(kind: .text, text: "a")
        let b = try box.add(kind: .text, text: "b")
        box.remove(a.id)
        XCTAssertEqual(box.pending().map(\.id), [b.id])
        box.clear()
        XCTAssertEqual(box.pending(), [])
    }

    func testTheFolderIsOnlyNamedByTheAppGroupKeyAndNeverByAGuess() {
        XCTAssertNil(ShareGroup.identifier(Bundle(for: ShareInboxTests.self)))
        XCTAssertNil(ShareGroup.inboxDirectory(Bundle(for: ShareInboxTests.self)))
    }
}

final class ShareChoiceTests: XCTestCase {
    func testAFileComesBeforeAnAddressAndAnAddressBeforeText() {
        XCTAssertEqual(ShareChoice.of(["public.url", "public.file-url", "public.plain-text"]), .file("public.file-url"))
        XCTAssertEqual(ShareChoice.of(["public.plain-text", "public.url"]), .url("public.url"))
        XCTAssertEqual(ShareChoice.of(["public.utf8-plain-text"]), .text("public.utf8-plain-text"))
        XCTAssertNil(ShareChoice.of(["public.jpeg"]))
    }

    func testOnlyTheKindsTheServerReadsAreTaken() {
        for name in ["a.eml", "A.ICS", "b.txt", "c.html", "d.htm", "e.text"] { XCTAssertTrue(ShareLimits.supports(fileNamed: name), name) }
        for name in ["a.pdf", "b.png", "noextension", "c.eml.exe"] { XCTAssertFalse(ShareLimits.supports(fileNamed: name), name) }
    }

    func testEveryRefusalHasAMessage() {
        for error in [ShareError.nothingToShare, .tooLarge, .unsupportedFile, .full, .noInbox] {
            XCTAssertFalse(ShareMessages.text(for: error).isEmpty)
        }
    }
}

final class ShareRequestTests: XCTestCase {
    private let when = Date(timeIntervalSince1970: 1_790_000_000)

    func testATextItemIsSentAsJSONWithItsKind() throws {
        let item = SharedItem(id: "1", kind: .text, text: "hello", url: nil, name: nil, created: when)
        let body = try XCTUnwrap(ShareRequest.body(item, file: nil))
        let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: String])
        XCTAssertEqual(fields, ["kind": "text", "text": "hello", "id": "1"])
    }

    func testAFileItemCarriesItsNameAndBase64Bytes() throws {
        let item = SharedItem(id: "1", kind: .file, text: nil, url: nil, name: "a.eml", created: when)
        let body = try XCTUnwrap(ShareRequest.body(item, file: Data("abc".utf8)))
        let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: String])
        XCTAssertEqual(fields, ["kind": "file", "name": "a.eml", "file": "YWJj", "id": "1"])
        XCTAssertNil(ShareRequest.body(item, file: nil))
    }

    func testTheRequestGoesToTheShareRouteWithTheAppHeaderAndTheBearer() throws {
        let request = ShareRequest.request(URL(string: "https://waypoint.example.com")!, bearer: "wpa_token", body: Data("{}".utf8))
        XCTAssertEqual(request.url?.absoluteString, "https://waypoint.example.com/api/review/share")
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.value(forHTTPHeaderField: "X-Waypoint"), "1")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer wpa_token")
        XCTAssertNil(ShareRequest.request(URL(string: "http://192.168.1.2:8080")!, bearer: nil, body: Data()).value(forHTTPHeaderField: "Authorization"))
    }

    func testWhatEachAnswerMeans() {
        XCTAssertEqual(ShareRequest.answer(status: 200), .accepted)
        for status in [400, 413, 422] { XCTAssertEqual(ShareRequest.answer(status: status), .refused) }
        for status in [401, 403] { XCTAssertEqual(ShareRequest.answer(status: status), .signedOut) }
        for status in [409, 500, 502, 503] { XCTAssertEqual(ShareRequest.answer(status: status), .later) }
    }
}

final class ToldLog: @unchecked Sendable {
    private let lock = NSLock()
    private var all: [String] = []
    var messages: [String] { lock.lock(); defer { lock.unlock() }; return all }
    func add(_ message: String) { lock.lock(); all.append(message); lock.unlock() }
}

private final class FakeSending: ShareSending, @unchecked Sendable {
    private let lock = NSLock()
    private var answers: [Int?]
    private(set) var sent: [URLRequest] = []

    init(_ answers: [Int?]) { self.answers = answers }

    func send(_ request: URLRequest) async -> Int? {
        lock.lock()
        defer { lock.unlock() }
        sent.append(request)
        return answers.isEmpty ? 200 : answers.removeFirst()
    }
}

final class ShareDeliveryTests: XCTestCase {
    private var root: URL!

    override func setUp() {
        super.setUp()
        root = FileManager.default.temporaryDirectory.appendingPathComponent("delivery-\(UUID().uuidString)")
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: root)
        super.tearDown()
    }

    private func delivery(_ sending: ShareSending, server: URL? = URL(string: "https://waypoint.example.com"), bearer: String? = "wpa_t",
                          told: ToldLog = ToldLog(), now: @escaping () -> Date = { Date() }) -> ShareDelivery {
        let box = ShareInbox(directory: root, now: now)
        return ShareDelivery(inbox: { box }, server: { server }, bearer: { bearer }, sending: sending, telling: { told.add($0) })
    }

    func testAnAcceptedItemIsSentOnceWithTheAppsBearerAndThenGone() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "hello")
        let sending = FakeSending([200])
        let taken = await delivery(sending).deliver()
        XCTAssertEqual(taken, 1)
        XCTAssertEqual(sending.sent.first?.value(forHTTPHeaderField: "Authorization"), "Bearer wpa_t")
        XCTAssertEqual(box.pending(), [])
        _ = await delivery(sending).deliver()
        XCTAssertEqual(sending.sent.count, 1)
    }

    func testAServerWithNoSignInGetsNoBearer() async throws {
        _ = try ShareInbox(directory: root).add(kind: .url, url: "https://example.com")
        let sending = FakeSending([200])
        _ = await delivery(sending, bearer: nil).deliver()
        XCTAssertNil(sending.sent.first?.value(forHTTPHeaderField: "Authorization"))
    }

    func testAnItemTheServerCannotUseForGoodIsDropped() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "hello")
        let taken = await delivery(FakeSending([413])).deliver()
        XCTAssertEqual(taken, 0)
        XCTAssertEqual(box.pending(), [])
    }

    func testAnItemWaitsWhenThereIsNoMailboxYetTheServerIsDownOrTheServerCannotBeReached() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "hello")
        for answer in [409, 503, nil] as [Int?] {
            _ = await delivery(FakeSending([answer])).deliver()
            XCTAssertEqual(box.pending().count, 1, "\(String(describing: answer))")
        }
    }

    func testASignedOutAnswerStopsTheRunAndKeepsEverything() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "one")
        _ = try box.add(kind: .text, text: "two")
        let sending = FakeSending([401, 200])
        _ = await delivery(sending).deliver()
        XCTAssertEqual(sending.sent.count, 1)
        XCTAssertEqual(box.pending().count, 2)
    }

    func testWithNoServerNothingIsSentAndNothingIsLost() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "hello")
        let sending = FakeSending([])
        _ = await delivery(sending, server: nil).deliver()
        XCTAssertEqual(sending.sent.count, 0)
        XCTAssertEqual(box.pending().count, 1)
    }

    func testDiscardingEmptiesTheInbox() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "hello")
        await delivery(FakeSending([])).discard()
        XCTAssertEqual(box.pending(), [])
    }

    func testARefusedItemIsRemovedAndThePersonIsToldOnce() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "one")
        _ = try box.add(kind: .text, text: "two")
        let told = ToldLog()
        _ = await delivery(FakeSending([413, 400]), told: told).deliver()
        XCTAssertEqual(box.pending(), [])
        XCTAssertEqual(told.messages, ["Waypoint couldn’t use 2 things you shared, so they were removed."])
    }

    func testAnItemThatWasNeverAcceptedInAWeekIsRemovedAndThePersonIsTold() async throws {
        var clock = Date(timeIntervalSince1970: 1_790_000_000)
        let box = ShareInbox(directory: root, now: { clock })
        _ = try box.add(kind: .text, text: "old")
        clock.addTimeInterval(ShareLimits.keptFor + 1)
        let told = ToldLog()
        let later = clock
        _ = await delivery(FakeSending([]), told: told, now: { later }).deliver()
        XCTAssertEqual(box.pending(), [])
        XCTAssertEqual(told.messages, ["Something you shared couldn’t be sent for a week, so it was removed."])
    }

    func testAMissingMailboxIsToldOncePerItemAndTheItemWaits() async throws {
        let box = ShareInbox(directory: root)
        _ = try box.add(kind: .text, text: "hello")
        let told = ToldLog()
        let run = delivery(FakeSending([409, 409]), told: told)
        _ = await run.deliver()
        _ = await run.deliver()
        XCTAssertEqual(told.messages, ["Connect a Gmail mailbox in Waypoint to add what you shared."])
        XCTAssertEqual(box.pending().count, 1)
    }

    func testNothingIsSaidWhenEverythingWasAccepted() async throws {
        _ = try ShareInbox(directory: root).add(kind: .text, text: "hello")
        let told = ToldLog()
        _ = await delivery(FakeSending([200]), told: told).deliver()
        XCTAssertEqual(told.messages, [])
    }

    func testTheItemsIdTravelsWithItSoASecondSendIsTheSameItem() throws {
        let item = SharedItem(id: "11111111-2222-3333-4444-555555555555", kind: .text, text: "hi", url: nil, name: nil, created: Date())
        let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(ShareRequest.body(item, file: nil))) as? [String: String])
        XCTAssertEqual(fields["id"], item.id)
    }
}
