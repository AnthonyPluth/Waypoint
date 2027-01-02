import Foundation

/// The states `GET /api/flight-status` answers with, in the words the web app shows for them.
enum FlightLiveState: String, Codable, Hashable, Sendable {
    case scheduled, delayed, departed, landed, cancelled, diverted

    var words: String {
        switch self {
        case .scheduled: return "On time"
        case .delayed: return "Delayed"
        case .departed: return "Departed"
        case .landed: return "Landed"
        case .cancelled: return "Cancelled"
        case .diverted: return "Diverted"
        }
    }

    /// Nothing more to count down to.
    var isOver: Bool { self == .landed || self == .cancelled || self == .diverted }
}

/// What the server knew of the flight when the app last asked. It lives in the Live Activity only: never in the saved trips, the widget
/// snapshot or a log.
struct FlightLiveDetail: Codable, Hashable, Sendable {
    let state: FlightLiveState
    /// "2:10 pm", the phone's clock when the server fetched the status.
    let asOf: String
    /// "Terminal B · Gate 22": the departure's before it leaves, the arrival's with the baggage claim once it has landed.
    let place: String?
    /// It landed by a phone's word alone, which a real landed, cancelled or diverted status replaces.
    let seenByPhone: Bool
    /// The times beside it are the booked ones: the flight won't fly as planned, or when it landed isn't known.
    let bookedTimes: Bool
}

/// The changing part of the flight's Live Activity. ActivityKit allows 4 KB for it, so every text from the server is cut to
/// `FlightActivityStateBuilder.longestText` before it gets here.
struct FlightActivityState: Codable, Hashable, Sendable {
    enum Headline: Equatable {
        case landsIn(Date)
        case words(String)
    }

    let departs: Date
    let arrives: Date
    let departTime: String
    let arriveTime: String
    let departZone: String
    let arriveZone: String
    /// nil with the booked times only.
    var live: FlightLiveDetail?
    /// The arrival the server last expected, kept when a later read fails so that a late flight isn't given up at its booked arrival.
    var lastExpected: Date?

    /// The moment the flight is due, for deciding how long its activity stays.
    var expected: Date { lastExpected ?? arrives }

    var landedByPhoneOnly: Bool { live?.seenByPhone ?? false }

    /// A status that nothing replaces.
    var isFinal: Bool { (live?.state.isOver ?? false) && !landedByPhoneOnly }

    /// "On time", "Delayed" or "Departed" beside the flight number; a state that ends the flight is the headline instead.
    var badge: String? {
        guard let live else { return nil }
        if live.seenByPhone { return "Seen by a phone on this trip" }
        return live.state.isOver ? nil : live.state.words
    }

    var times: String {
        let route = "\(departTime) \(departZone) to \(arriveTime) \(arriveZone), local times"
        return live?.bookedTimes == true ? "Booked \(route)" : route
    }

    /// "Landed" only when the live status says so: past the expected arrival without that, the flight is due. `stale` is ActivityKit's word
    /// that the expected arrival has passed.
    func headline(at now: Date, stale: Bool = false) -> Headline {
        if let live, live.state.isOver { return .words(live.state.words) }
        return stale || now >= arrives ? .words("Due \(arriveTime)") : .landsIn(arrives)
    }

    var source: String { live.map { "as of \($0.asOf)" } ?? "Booked times" }

    /// When iOS should draw the activity again without the app: at the expected arrival, and never for a flight that is over or due already.
    func staleDate(after now: Date) -> Date? {
        (live?.state.isOver ?? false) || now >= arrives ? nil : arrives
    }
}

extension FlightActivityState {
    init(booked flight: WidgetFlight, lastExpected: Date? = nil) {
        self.init(departs: flight.departs, arrives: flight.arrives, departTime: flight.departTime, arriveTime: flight.arriveTime,
                  departZone: flight.departZone, arriveZone: flight.arriveZone, live: nil, lastExpected: lastExpected)
    }
}
