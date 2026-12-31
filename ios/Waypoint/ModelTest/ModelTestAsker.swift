#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// The state of the app and the phone at one moment, because iOS treats a request from an app that isn't in front differently.
struct ModelTestMoment: Codable, Equatable, Sendable {
    enum App: String, Codable, Sendable {
        case active = "in front"
        case inactive = "not active"
        case background = "in the background"
    }

    var app: App = .active
    /// Nil when the phone doesn't say.
    var charging: Bool?
    var battery: Int?
    var heat = "normal"
    var lowPower = false

    var text: String {
        var parts = ["app \(app.rawValue)"]
        if let charging { parts.append(charging ? "charging" : "not charging") }
        if let battery { parts.append("battery \(battery)%") }
        parts.append("heat \(heat)")
        if lowPower { parts.append("Low Power Mode") }
        return parts.joined(separator: ", ")
    }
}

/// One request to the model: how long its last try took, and what the app and the phone were doing.
struct ModelTestAsked: Equatable, Sendable {
    let what: String
    let seconds: Double
    /// How often it was asked again because iOS limited the requests.
    let retries: Int
    let failure: ModelTestFailure?
    let before: ModelTestMoment
    let after: ModelTestMoment

    /// The state that explains the most: the one in which the app was not in front, if there was one.
    var moment: ModelTestMoment { after.app == .active ? before : after }
    var wasInFront: Bool { before.app == .active && after.app == .active }
}

/// The model's answer for one email or page, by one method.
struct ModelTestAnswer: Sendable {
    /// Nil when nothing was answered.
    let items: [ModelTestItem]?
    let asked: [ModelTestAsked]
    let failure: ModelTestFailure?
    /// Of `pieces` (the parts of a long email, the bookings of methods C and D, or the passes and bookings of method E), how many failed.
    let failed: Int
    var pieces: Int
    /// What the email was taken for. Nil for a long email read in parts and for a lounge page.
    var mail: ModelTestMail?
    /// Every booking that a listing step gave, and what became of it.
    var listed: [ModelTestListed] = []
    /// Method E's passes that plain code left out, and those that failed.
    var leftOut: [ModelTestPass] = []
    var failedPasses: [ModelTestPass] = []

    var seconds: Double { asked.map(\.seconds).reduce(0, +) }
    /// Bookings listed with a line that isn't in the email. They were not read further.
    var unproved: [ModelTestFound.Booking] { listed.filter { $0.fate == .notWritten }.map(\.booking) }
}

/// Makes a request with a time limit, waits and asks again when iOS limits the requests, and notes the state of the phone.
struct ModelTestAsker: Sendable {
    var limit: Duration = .seconds(180)
    /// How long to wait before each new try.
    var pauses: [Duration] = [.seconds(5), .seconds(15)]
    /// The longest wait iOS may ask for that is still waited out.
    var longestPause: Duration = .seconds(30)
    var moment: @Sendable () async -> ModelTestMoment = { ModelTestMoment() }
    /// The background tests' only: what they count, whether the answers are streamed, and what notes each request as it begins or pauses.
    var meter: ModelTestMeter?
    var streams = false
    var note: @Sendable () async -> Void = {}

    /// Nil when the run was stopped.
    func ask<Value: Sendable>(_ what: String, _ work: @escaping @Sendable () async throws -> Value) async
        -> (result: Result<Value, ModelTestFailure>, asked: ModelTestAsked)? {
        let clock = ContinuousClock()
        var retries = 0
        meter?.asks(what)
        while true {
            let grows = meter?.tries(streamed: streams)
            let before = await moment()
            meter?.saw(before)
            await note()
            let start = clock.now
            let result: Result<Value, ModelTestFailure>
            do {
                result = .success(try await ModelTestGrowth.$heard.withValue(streams ? grows : nil) { try await ModelTestDeadline.run(limit, work) })
            } catch let why as ModelTestFailure {
                result = .failure(why)
            } catch {
                result = .failure(.unknown(error))
            }
            if Task.isCancelled { return nil }
            let took = start.duration(to: clock.now).components
            var failure: ModelTestFailure?
            if case .failure(let why) = result { failure = why }
            if case .rateLimited(let wait)? = failure, retries < pauses.count {
                let asked = Duration.seconds(wait ?? 0)
                meter?.pauses()
                await note()
                try? await Task.sleep(for: max(pauses[retries], min(asked, longestPause)))
                if Task.isCancelled { return nil }
                retries += 1
                continue
            }
            meter?.ends()
            let asked = ModelTestAsked(what: what, seconds: Double(took.seconds) + Double(took.attoseconds) / 1e18, retries: retries, failure: failure,
                                       before: before, after: await moment())
            return (result, asked)
        }
    }
}
#endif
