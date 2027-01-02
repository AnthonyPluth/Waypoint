#if PHONE_BACKEND
import Foundation
import SwiftUI

@MainActor
final class PhoneBackendSession: ObservableObject {
    enum State: Equatable {
        case starting
        case open
        case failed(PhoneBackendTrouble)
        case deleting
        case deleted
    }

    static let shared = PhoneBackendSession()
    static let app = PhoneBackendSession(folder: .app, keys: PhoneBackendKeychain.app)
    static let python = Task {
        try await PhoneBackend.shared.startPython()
        pythonRuns = true
    }
    private static var pythonRuns = false
    private static var opened: PhoneBackendFolder?
    private static var isTidied = false

    @Published private(set) var state = State.starting
    @Published private(set) var isBusy = false
    @Published private(set) var web: PhoneBackendWeb?
    @Published private(set) var report = PhoneBackendReport()
    @Published var note: String?

    private let phone: PhoneBackend
    private let folder: PhoneBackendFolder
    private let keys: any PhoneBackendKeys
    let reminders: PhoneBackendReminders?
    private var isShown = false

    init(phone: PhoneBackend = .shared, folder: PhoneBackendFolder = .test, keys: any PhoneBackendKeys = PhoneBackendKeychain()) {
        self.phone = phone
        self.folder = folder
        self.keys = keys
        reminders = folder == .app ? .app : nil
    }

    func appear() async {
        isShown = true
        if web == nil { await start() }
    }

    func leave() {
        isShown = false
        web?.stopOpening()
        web = nil
        if !isBusy || state == .open { state = .starting }
    }

    func start() async {
        guard !isBusy else { return }
        isBusy = true
        state = .starting
        web = nil
        var run = PhoneBackendRun(isNew: !folder.hasData, memoryBefore: PhoneBackendPhone.memory()?.now)
        do {
            try await start(&run)
        } catch {
            let trouble = error as? PhoneBackendTrouble ?? .backendDidNotStart(error)
            run.trouble = trouble
            web = nil
            state = .failed(trouble)
        }
        run.memoryAfter = PhoneBackendPhone.memory()?.now
        report.runs.append(run)
        await finish()
    }

    private func finish() async {
        isBusy = false
        showTappedPage()
        if isShown, web == nil, state == .starting { await start() }
    }

    private func start(_ run: inout PhoneBackendRun) async throws {
        try checkThatNoOtherIsOpen()
        if !Self.isTidied {
            Self.isTidied = true
            PhoneBackendSaving.removeLeftovers(chosenFilesToo: folder == .app)
        }
        let key = try PhoneBackendKey.take(from: keys, hasData: folder.hasData)
        run.python = try await timed {
            do { try await Self.python.value } catch { throw PhoneBackendTrouble.pythonDidNotStart(error) }
        }
        run.backend = try await timed {
            try folder.prepare()
            guard try await phone.hasRoom(in: folder.url) else { throw PhoneBackendTrouble.noRoom }
            try await startServer(key: key)
            try folder.protectFiles()
        }
        guard isShown else { return }
        let page = PhoneBackendWeb(phone: phone, inbox: folder == .app ? .app : nil, reminders: reminders, tell: { [weak self] in self?.report.laterTroubles.append($0) })
        web = page
        state = .open
        do {
            run.page = try await timed { try await page.open() }
            if web === page { reminders?.open() }
        } catch {
            if web === page { throw error }
        }
    }

    private func startServer(key: String) async throws {
        try checkThatNoOtherIsOpen()
        let before = Self.opened
        Self.opened = folder
        do {
            try await phone.startServer(folder: folder.url, key: key)
        } catch {
            Self.opened = before
            throw error
        }
    }

    private func checkThatNoOtherIsOpen() throws {
        guard let opened = Self.opened, opened != folder else { return }
        throw folder == .app ? PhoneBackendTrouble.theTestIsOpen : .theAppsTripsAreOpen
    }

    func addMadeUpTrips() async {
        guard folder != .app, !isBusy, state == .open else { return }
        isBusy = true
        do {
            note = try await phone.seedDemo() ? "The made-up trips are added." : "The made-up trips are already here."
            web?.reload()
        } catch {
            tell(.tripsWereNotAdded(error))
        }
        await finish()
    }

    func deleteData() async {
        guard folder != .app, !isBusy else { return }
        isBusy = true
        defer { isBusy = false }
        state = .deleting
        web = nil
        do {
            if Self.pythonRuns, Self.opened == folder {
                try await phone.stopServer()
                Self.opened = nil
            }
            try folder.remove()
            let status = keys.remove()
            guard status == errSecSuccess || status == errSecItemNotFound else { throw PhoneBackendTrouble.keyWasNotDeleted(status) }
            state = .deleted
        } catch {
            let trouble = error as? PhoneBackendTrouble ?? .dataWasNotDeleted(error)
            report.laterTroubles.append(trouble)
            state = .failed(trouble)
        }
    }

    private func tell(_ trouble: PhoneBackendTrouble) {
        report.laterTroubles.append(trouble)
        note = trouble.text
    }

    private func timed(_ work: () async throws -> Void) async throws -> Int {
        let began = DispatchTime.now().uptimeNanoseconds
        try await work()
        return Int((DispatchTime.now().uptimeNanoseconds - began) / 1_000_000)
    }
}
#endif
