#if PHONE_BACKEND
import Foundation
import XCTest
@testable import Waypoint

/// What the share extension left and the page gets, without Python or a page: when it is taken, in which order, and when it is deleted.
final class PhoneBackendInboxTests: XCTestCase {
    private let folder = FileManager.default.temporaryDirectory.appendingPathComponent("phone-backend-inbox-\(UUID().uuidString)", isDirectory: true)
    private let told = PhoneBackendTold()
    private let answers = PhoneBackendFakeAnswers()
    private var box: ShareInbox { ShareInbox(directory: folder) }

    override func tearDown() {
        try? FileManager.default.removeItem(at: folder)
        super.tearDown()
    }

    private func inbox(withoutServer: Bool = true, noServerIsSaved: Bool = true) -> PhoneBackendInbox {
        let folder = folder, told = told
        return PhoneBackendInbox(isWithoutServer: { withoutServer }, noServerIsSaved: { noServerIsSaved }, inbox: { ShareInbox(directory: folder) }, telling: { told.add($0) })
    }

    private func leave(_ text: String, ago: TimeInterval = 0) throws -> String {
        try ShareInbox(directory: folder, now: { Date().addingTimeInterval(-ago) }).add(kind: .text, text: text).id
    }

    private func read(_ email: PhoneBackendEmail?, in inbox: PhoneBackendInbox) async throws {
        let request = try XCTUnwrap(email?.request), answers = answers
        _ = try? await inbox.answer(request) { try await answers.answer($0) }
    }

    private func texts() -> [String?] { box.pending().map(\.text) }

    func testItemsComeOneAfterAnotherTheOldestFirstAndEachGoesOnceItIsAnswered() async throws {
        let inbox = inbox()
        let second = try leave("the second", ago: 60), first = try leave("the first", ago: 120), third = try leave("the third")
        var order: [String?] = []
        for _ in 0..<3 {
            let email = await inbox.next()
            let another = await inbox.next()
            XCTAssertNil(another, "One that is on its way holds the next one back.")
            order.append(email?.item.id)
            XCTAssertEqual(box.pending().first?.id, email?.item.id, "It is kept until the backend has answered.")
            try await read(email, in: inbox)
            XCTAssertNotEqual(box.pending().first?.id, email?.item.id)
        }
        XCTAssertEqual(order, [first, second, third])
        XCTAssertEqual(answers.ids, [first, second, third])
        let none = await inbox.next()
        XCTAssertNil(none)
        XCTAssertEqual(told.messages, [])
    }

    func testTheNextWaitsWhileOneIsReadAndOneThatArrivesMeanwhileIsNotLost() async throws {
        let inbox = inbox()
        _ = try leave("the first", ago: 60)
        let first = await inbox.next()
        answers.during = { [self] in
            _ = try? leave("the second")
            let early = await inbox.next()
            XCTAssertNil(early)
            XCTAssertEqual(texts(), ["the first", "the second"])
        }
        try await read(first, in: inbox)
        XCTAssertEqual(texts(), ["the second"])
        let second = await inbox.next()
        XCTAssertEqual(second?.item.text, "the second")
    }

    func testNothingIsTakenOrMarkedWithAServerOrWhenTheIPhoneCannotSay() async throws {
        let id = try leave("for the server")
        try Data("not a record".utf8).write(to: folder.appendingPathComponent("broken.json"))
        let withAServer: @Sendable () async -> Bool = { await ServerSession(keychain: PhoneBackendInboxKeychain(read: .found(Data("1".utf8)))).standing() == .notConnected }
        let locked: @Sendable () async -> Bool = { await ServerSession(keychain: PhoneBackendInboxKeychain(read: .unavailable)).standing() == .notConnected }
        let without: @Sendable () async -> Bool = { await ServerSession(keychain: PhoneBackendInboxKeychain(read: .missing)).standing() == .notConnected }
        let saved = inbox(), unknown = inbox()
        await saved.use(noServerIsSaved: withAServer)
        await unknown.use(noServerIsSaved: locked)
        for refused in [inbox(withoutServer: false), inbox(noServerIsSaved: false), saved, unknown] {
            await refused.front()
            let email = await refused.next()
            XCTAssertNil(email)
        }
        XCTAssertFalse(box.staysOnThePhone)
        XCTAssertEqual(try Set(FileManager.default.contentsOfDirectory(atPath: folder.path)), ["\(id).json", "broken.json"])
        XCTAssertEqual(told.messages, [])

        await saved.use(noServerIsSaved: without)
        let email = await saved.next()
        XCTAssertEqual(email?.item.id, id)
    }

    func testUntilTheAppSaysHowToAskAboutAServerNothingIsTaken() async throws {
        _ = try leave("an email")
        let folder = folder
        let email = await PhoneBackendInbox(isWithoutServer: { true }, inbox: { ShareInbox(directory: folder) }).next()
        XCTAssertNil(email)
    }

    func testATemporaryFailureKeepsItAndItIsTriedAgainOnlyWhenTheAppComesToTheFront() async throws {
        let inbox = inbox()
        for status in [503, 500, 409, 401, nil] as [Int?] {
            let id = try leave("an email")
            answers.status = status
            try await read(await inbox.next(), in: inbox)
            XCTAssertEqual(box.pending().map(\.id), [id], "\(String(describing: status))")
            let atOnce = await inbox.next()
            XCTAssertNil(atOnce)
            await inbox.front()
            answers.status = 200
            let again = await inbox.next()
            XCTAssertEqual(again?.item.id, id, "The same id, so that the backend can tell.")
            try await read(again, in: inbox)
            XCTAssertEqual(box.pending(), [])
        }
    }

    func testOneThatFailsForNowDoesNotHoldBackTheOthers() async throws {
        let inbox = inbox()
        _ = try leave("the first", ago: 60)
        _ = try leave("the second")
        answers.status = 503
        try await read(await inbox.next(), in: inbox)
        let next = await inbox.next()
        XCTAssertEqual(next?.item.text, "the second")
    }

    func testOneThatTheBackendRefusesForGoodIsDeleted() async throws {
        let inbox = inbox()
        for status in [400, 413, 422] {
            _ = try leave("an email")
            answers.status = status
            try await read(await inbox.next(), in: inbox)
            XCTAssertEqual(box.pending(), [], "\(status)")
        }
    }

    func testAPageThatWasClosedBeforeItSentTheItemGetsItAgain() async throws {
        let inbox = inbox(), id = try leave("an email")
        let lost = await inbox.next()
        XCTAssertEqual(lost?.item.id, id)
        await inbox.front()
        let sameLife = await inbox.next()
        XCTAssertNil(sameLife)
        await inbox.pageIsNew()
        let again = await inbox.next()
        XCTAssertEqual(again?.item.id, id)
    }

    func testAnEmailOfAnotherKindOrAnotherRequestTouchesNoItem() async throws {
        let inbox = inbox(), id = try leave("an email")
        let pasted = try XCTUnwrap(PhoneBackendEmail(item: SharedItem(id: id, kind: .text, text: "x", url: nil, name: nil, created: Date())).request)
        _ = try await inbox.answer(pasted) { [answers] in try await answers.answer($0) }
        _ = await inbox.next()
        for request in [PhoneBackendRequest(target: PhoneBackendEmail.target, body: pasted.body), PhoneBackendRequest(method: "POST", target: "/api/trips", body: pasted.body)] {
            _ = try await inbox.answer(request) { [answers] in try await answers.answer($0) }
        }
        XCTAssertEqual(box.pending().map(\.id), [id])
    }

    func testABrokenItemAndAnOldOneAreDeletedAndThePersonIsTold() async throws {
        let good = try leave("good")
        _ = try leave("old", ago: ShareLimits.keptFor + 60)
        try Data("not a record".utf8).write(to: folder.appendingPathComponent("broken.json"))
        let email = await inbox().next()
        XCTAssertEqual(email?.item.id, good)
        XCTAssertEqual(box.pending().map(\.id), [good])
        XCTAssertEqual(told.messages, ["Waypoint couldn’t use something you shared, so it was removed.\nSomething you shared waited for more than a week, so it was removed. Share it again to add it."])
    }

    func testAnEmailsFileWhoseRecordNeverCameDoesNotStay() async throws {
        let id = try leave("good"), half = folder.appendingPathComponent("half.bin"), slow = folder.appendingPathComponent("slow.bin"), folder = folder
        for file in [half, slow] { try Data("an email".utf8).write(to: file) }
        let inbox = PhoneBackendInbox(isWithoutServer: { true }, noServerIsSaved: { true }, inbox: { ShareInbox(directory: folder) }, patience: .milliseconds(300))
        await inbox.front()
        try JSONEncoder().encode(SharedItem(id: "slow", kind: .file, text: nil, url: nil, name: "a.eml", created: Date())).write(to: folder.appendingPathComponent("slow.json"))
        for _ in 0..<100 where FileManager.default.fileExists(atPath: half.path) { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertEqual(try Set(FileManager.default.contentsOfDirectory(atPath: folder.path)), ["\(id).json", "slow.bin", "slow.json"])
    }

    func testAFileComesWithItsBytesAndBothPartsGo() async throws {
        let inbox = inbox()
        _ = try box.add(kind: .file, name: "Booking.eml", file: Data("Subject: made up\r\n\r\nx".utf8))
        let email = await inbox.next()
        XCTAssertEqual(email?.file, Data("Subject: made up\r\n\r\nx".utf8))
        try await read(email, in: inbox)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: folder.path), [])
    }

    func testTheFolderStaysOutOfBackupsFromTheStartAndAgainWhenItIsNew() async throws {
        let inbox = inbox()
        XCTAssertFalse(box.staysOnThePhone)
        _ = try leave("shared before the choice")
        await inbox.front()
        XCTAssertTrue(box.staysOnThePhone)
        _ = try leave("shared after it")
        XCTAssertEqual(box.pending().count, 2)
        box.clear()
        _ = try leave("for a server")
        XCTAssertFalse(box.staysOnThePhone, "Connecting to a server empties the folder, and the extension makes an ordinary one.")
        await inbox.front()
        XCTAssertTrue(box.staysOnThePhone)
    }

    func testAnItemThatCannotBeReadWhileTheIPhoneIsLockedIsNotTakenForABrokenOne() async throws {
        try XCTSkipIf(getuid() == 0, "Nothing is unreadable for root.")
        let inbox = inbox(), id = try leave("an email"), file = folder.appendingPathComponent("\(id).json").path
        await inbox.front()
        try FileManager.default.setAttributes([.posixPermissions: 0], ofItemAtPath: file)
        let locked = await inbox.next()
        XCTAssertNil(locked)
        XCTAssertEqual(box.pending(), [])
        XCTAssertTrue(FileManager.default.fileExists(atPath: file))
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file)
        let unlocked = await inbox.next()
        XCTAssertEqual(unlocked?.item.id, id)
        XCTAssertEqual(told.messages, [])
    }
}

private final class PhoneBackendTold: @unchecked Sendable {
    private let lock = NSLock()
    private var all: [String] = []
    var messages: [String] { lock.withLock { all } }
    func add(_ message: String) { lock.withLock { all.append(message) } }
}

private final class PhoneBackendFakeAnswers: @unchecked Sendable {
    /// Nil is a backend that isn't started.
    var status: Int? = 200
    var during: (@Sendable () async -> Void)?
    private(set) var ids: [String] = []

    func answer(_ request: PhoneBackendRequest) async throws -> PhoneBackendAnswer {
        let fields = try JSONSerialization.jsonObject(with: request.body) as? [String: Any]
        ids.append(fields?["id"] as? String ?? "")
        await during?()
        guard let status else { throw CocoaError(.featureUnsupported) }
        return PhoneBackendAnswer(status: status, headers: [], body: Data("{}".utf8))
    }
}

private struct PhoneBackendInboxKeychain: KeychainReading {
    let read: KeychainRead
    func read(_ key: String) -> KeychainRead { key == "server" && read != .missing && read != .unavailable ? .found(Data("https://waypoint.example.com".utf8)) : read }
}
#endif
