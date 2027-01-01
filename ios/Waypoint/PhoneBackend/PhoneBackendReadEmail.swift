#if PHONE_BACKEND
import Foundation

/// An email for the phone's backend, from the test screen or from the share sheet (`PhoneBackendInbox`): both make the same request.
struct PhoneBackendEmail: Sendable {
    static let target = "/api/review/share"

    let item: SharedItem
    var file: Data?

    static func text(_ text: String) -> PhoneBackendEmail {
        PhoneBackendEmail(item: SharedItem(id: UUID().uuidString, kind: .text, text: text, url: nil, name: nil, created: Date()))
    }

    static func file(named name: String, _ data: Data) -> PhoneBackendEmail {
        PhoneBackendEmail(item: SharedItem(id: UUID().uuidString, kind: .file, text: nil, url: nil, name: name, created: Date()), file: data)
    }

    var request: PhoneBackendRequest? {
        ShareRequest.body(item, file: file).map {
            PhoneBackendRequest(method: "POST", target: Self.target, headers: ["X-Waypoint": "1", "Content-Type": "application/json"], body: $0)
        }
    }
}

/// What the test screen shows of one email.
struct PhoneBackendReadResult: Equatable, Sendable {
    struct Field: Equatable, Sendable {
        let name: String
        /// Nil when it wasn't found.
        let value: String?
    }

    struct Booking: Equatable, Sendable {
        let title: String
        let fields: [Field]
    }

    var how: [String] = []
    var bookings: [Booking] = []
    /// What the Review item says about the email, in the backend's own fixed words.
    var says: String?
    var leftOut: [String] = []
    var dropped: [String] = []
    /// Whether anything of it is in Waypoint now, so that the page is out of date.
    var isSaved = false
}

/// Sends an email through `POST /api/review/share` and says what became of it.
struct PhoneBackendReadEmail: Sendable {
    typealias Answering = @Sendable (PhoneBackendRequest) async throws -> PhoneBackendAnswer

    static let notRead = "This email couldn’t be read. Close this screen and try again."

    let answering: Answering
    var readings = PhoneBackendReadings.shared

    func read(_ email: PhoneBackendEmail) async -> PhoneBackendReadResult {
        guard let request = email.request else { return PhoneBackendReadResult(how: [Self.notRead]) }
        let before = await segments()
        let clock = ContinuousClock(), began = clock.now
        readings.begin()
        let answer = try? await answering(request)
        let reading = readings.take(), took = clock.now - began
        guard let answer, let reply = (try? JSONSerialization.jsonObject(with: answer.body)) as? [String: Any] else { return PhoneBackendReadResult(how: [Self.notRead]) }
        guard answer.status == 200 else { return PhoneBackendReadResult(how: [reply["error"] as? String ?? Self.notRead]) }
        return Self.result(reply, reading: reading, took: took, before: before, after: await segments())
    }

    /// The bookings on every trip, by their id. A share that is read by the ordinary readers answers only how many it saved.
    private func segments() async -> [Int: [String: Any]] {
        guard let answer = try? await answering(PhoneBackendRequest(target: "/api/trips")), answer.status == 200,
              let reply = (try? JSONSerialization.jsonObject(with: answer.body)) as? [String: Any] else { return [:] }
        let all = (reply["trips"] as? [[String: Any]] ?? []).flatMap { $0["segments"] as? [[String: Any]] ?? [] }
        return Dictionary(all.compactMap { segment in (segment["id"] as? Int).map { ($0, segment) } }) { first, _ in first }
    }

    static func result(_ reply: [String: Any], reading: PhoneBackendReading?, took: Duration, before: [Int: [String: Any]], after: [Int: [String: Any]]) -> PhoneBackendReadResult {
        let shown = reply["on_phone"] as? [String: Any], saved = reply["bookings"] as? Int ?? 0, waits = reply["review"] as? Int ?? 0
        let suggestions = shown?["suggestions"] as? [[String: Any]] ?? [], isAttached = reply["attached"] as? Bool == true
        var result = PhoneBackendReadResult(says: shown?["suggestion_error"] as? String, leftOut: reading?.leftOut ?? [], dropped: reading?.dropped ?? [])
        result.isSaved = saved > 0 || waits > 0 || isAttached
        result.how = [reader(reading, foundSomething: saved > 0 || isAttached || !suggestions.isEmpty), time(took, reading)]
        if isAttached { result.how.append("It is about a booking that is already here, which it may have filled in.") }
        for (id, segment) in after.sorted(by: { $0.key < $1.key }) where saved > 0 {
            guard let old = before[id] else {
                result.bookings.append(booking(segment, "added to a trip"))
                continue
            }
            if !(old as NSDictionary).isEqual(segment as NSDictionary) { result.bookings.append(booking(segment, "changed, it was already here")) }
        }
        result.bookings += suggestions.map { booking($0, "waits in Review") }
        if result.bookings.isEmpty, !isAttached { result.how.append(waits > 0 ? "No booking to show. It waits in Review." : "It holds no booking, so nothing was added.") }
        return result
    }

    private static func reader(_ reading: PhoneBackendReading?, foundSomething: Bool) -> String {
        guard let reading else {
            return foundSomething ? "Read by Waypoint’s own readers. Apple’s model wasn’t asked." : "Waypoint’s own readers found nothing, and Apple’s model wasn’t asked."
        }
        if reading.reason != nil { return "Waypoint’s own readers found no complete booking, and Apple’s model didn’t read it." }
        return "Read by Apple’s model, " + (reading.parts.map { "in \($0) parts." } ?? "whole.")
    }

    private static func time(_ took: Duration, _ reading: PhoneBackendReading?) -> String {
        "It took \(seconds(took)) seconds" + (reading.map { ", \(seconds($0.took)) of them Apple’s model." } ?? ".")
    }

    private static func seconds(_ took: Duration) -> String {
        String(format: "%.1f", Double(took.components.seconds) + Double(took.components.attoseconds) / 1e18)
    }

    /// A day and a time as the page writes them: "2027-03-08 07:20".
    private static func plain(_ value: String) -> String {
        value.range(of: #"^\d{4}-\d\d-\d\dT"#, options: .regularExpression) == nil ? value : value.replacingOccurrences(of: "T", with: " ")
    }

    private static func booking(_ found: [String: Any], _ place: String) -> PhoneBackendReadResult.Booking {
        let kind = found["kind"] as? String ?? "", details = found["details"] as? [String: Any] ?? [:], travels = ["flight", "train", "cruise"].contains(kind)
        func value(_ keys: String...) -> String? {
            keys.lazy.compactMap { (found[$0] ?? details[$0]) as? String }.first { !$0.isEmpty }.map(plain)
        }
        var fields = [PhoneBackendReadResult.Field(name: "Company", value: value("provider")), .init(name: "Code", value: value("confirmation"))]
        if kind == "flight" { fields.append(.init(name: "Flight", value: value("flight_number"))) }
        fields.append(.init(name: travels ? "From" : "Place", value: value("origin")))
        if travels || value("destination") != nil { fields.append(.init(name: "To", value: value("destination"))) }
        if !travels { fields.append(.init(name: "Address", value: value("address"))) }
        fields += [.init(name: "Starts", value: value("start_local", "start_date")), .init(name: "Ends", value: value("end_local", "end_date"))]
        return PhoneBackendReadResult.Booking(title: "\(kind.capitalized), \(place)", fields: fields)
    }
}
#endif
