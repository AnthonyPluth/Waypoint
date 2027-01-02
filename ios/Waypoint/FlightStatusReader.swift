import Foundation

/// One flight's live status as `GET /api/flight-status` answers it, matched to a saved flight by the booking's id. Only what the Live Activity
/// shows is decoded.
struct FlightStatusReport: Decodable, Equatable, Sendable {
    let segmentId: Int
    let state: FlightLiveState
    let depScheduled: String?
    let depEstimated: String?
    let depActual: String?
    let depZone: String
    let depTerminal: String?
    let depGate: String?
    let arrScheduled: String?
    let arrEstimated: String?
    let arrActual: String?
    let arrZone: String
    let arrTerminal: String?
    let arrGate: String?
    let arrBaggage: String?
    let fetchedAt: String
    let seenByPhone: Bool?
}

protocol FlightStatusReading: Sendable {
    /// The reports by booking id: empty when the server couldn't be read or has live status off, nil when it no longer accepts the sign-in.
    func read(server: URL) async -> [Int: FlightStatusReport]?
}

/// The one request the Live Activity makes: a GET with no body to the person's own server, with the app's own sign-in. The server answers from
/// what it holds, so it never makes the server ask a flight service. Nothing of the reply is written down.
struct LiveFlightStatusReader: FlightStatusReading {
    /// A slow server or no connection must not hold the activity up: past this the booked times are used.
    static let patience: UInt64 = 8_000_000_000

    let bearer: @Sendable () async throws -> String?
    let send: @Sendable (URLRequest) async throws -> (Data, HTTPURLResponse)
    let limit: UInt64

    init(bearer: @escaping @Sendable () async throws -> String? = { try await ServerSession.shared.offlineBearer() },
         send: @escaping @Sendable (URLRequest) async throws -> (Data, HTTPURLResponse) = { try await ServerClient.send($0) },
         patience: UInt64 = LiveFlightStatusReader.patience) {
        self.bearer = bearer
        self.send = send
        limit = patience
    }

    static func request(server: URL, bearer: String?) -> URLRequest {
        var request = URLRequest(url: server.appendingPathComponent("api/flight-status"), cachePolicy: .reloadIgnoringLocalCacheData,
                                 timeoutInterval: 15)
        request.setValue("1", forHTTPHeaderField: "X-Waypoint")
        if let bearer { request.setValue("Bearer \(bearer)", forHTTPHeaderField: "Authorization") }
        return request
    }

    private struct Reply: Decodable {
        let statuses: [Lossy<FlightStatusReport>]
    }

    static func reports(_ data: Data, status: Int) -> [Int: FlightStatusReport] {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        guard status == 200, let reply = try? decoder.decode(Reply.self, from: data) else { return [:] }
        return Dictionary(reply.statuses.compactMap(\.value).map { ($0.segmentId, $0) }, uniquingKeysWith: { first, _ in first })
    }

    func read(server: URL) async -> [Int: FlightStatusReport]? {
        let signIn = self.bearer
        let ask = self.send
        let limit = self.limit
        do {
            return try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<[Int: FlightStatusReport]?, Error>) in
                let once = ResumeOnce(continuation)
                let asking = Task {
                    do {
                        let bearer = try await signIn()
                        let (data, response) = try await ask(Self.request(server: server, bearer: bearer))
                        if response.statusCode == 401 || response.statusCode == 403 {
                            once.resume(.success(nil))
                        } else {
                            once.resume(.success(Self.reports(data, status: response.statusCode)))
                        }
                    } catch ServerError.signedOut {
                        once.resume(.success(nil))
                    } catch {
                        once.resume(.failure(error))
                    }
                }
                Task {
                    try? await Task.sleep(nanoseconds: limit)
                    asking.cancel()
                    once.resume(.success([:]))
                }
            }
        } catch {
            return [:]
        }
    }
}

/// Makes what the Live Activity shows from a saved flight and, when there is one, its live status. Every time is the wall clock at its airport.
struct FlightActivityStateBuilder {
    /// The server cuts a terminal, a gate and a baggage claim to 10 characters; this holds ActivityKit's 4 KB whatever it sends.
    static let longestText = 16

    private struct Moment {
        let at: Date
        let time: String
        let zone: String
    }

    let now: Date
    /// The phone's own, for "as of".
    let calendar: Calendar

    /// With no report the booked times stand alone, and `lastExpected` remembers the arrival an earlier report gave.
    func state(_ flight: WidgetFlight, report: FlightStatusReport?, lastExpected: Date?) -> FlightActivityState {
        guard let report, let fetched = ISO8601DateFormatter().date(from: report.fetchedAt) else {
            return FlightActivityState(booked: flight, lastExpected: lastExpected)
        }
        let bookedTimes = showsBookedTimes(report)
        let leaves = moment(bookedTimes ? [report.depScheduled] : [report.depActual, report.depEstimated, report.depScheduled], in: report.depZone)
            ?? Moment(at: flight.departs, time: flight.departTime, zone: flight.departZone)
        let said = moment(bookedTimes ? [report.arrScheduled] : [report.arrActual, report.arrEstimated, report.arrScheduled], in: report.arrZone)
            ?? Moment(at: flight.arrives, time: flight.arriveTime, zone: flight.arriveZone)
        let lands = said.at > leaves.at ? said : flown(from: leaves.at, flight, in: report.arrZone) ?? said
        let live = FlightLiveDetail(state: report.state, asOf: asOf(fetched), place: place(report), seenByPhone: report.seenByPhone ?? false,
                                    bookedTimes: bookedTimes)
        return FlightActivityState(departs: leaves.at, arrives: lands.at, departTime: leaves.time, arriveTime: lands.time,
                                   departZone: leaves.zone, arriveZone: lands.zone, live: live, lastExpected: lands.at)
    }

    /// A cancelled or diverted flight has no expected times, and a flight that landed with no landing time known isn't given one.
    private func showsBookedTimes(_ report: FlightStatusReport) -> Bool {
        switch report.state {
        case .scheduled, .delayed, .departed: return false
        case .cancelled, .diverted: return true
        case .landed: return report.arrActual == nil && report.arrEstimated == nil
        }
    }

    /// A late departure with no new arrival time can leave the arrival before it: then the flight is given its booked length, as the web app's
    /// `flightProgress` gives it.
    private func flown(from departure: Date, _ flight: WidgetFlight, in identifier: String) -> Moment? {
        guard let zone = TimeZone(identifier: identifier) else { return nil }
        let at = departure.addingTimeInterval(flight.arrives.timeIntervalSince(flight.departs))
        return Moment(at: at, time: Self.time(at, Self.gregorian(zone)), zone: zone.abbreviation(for: at) ?? zone.identifier)
    }

    private func moment(_ locals: [String?], in identifier: String) -> Moment? {
        guard let zone = TimeZone(identifier: identifier) else { return nil }
        for local in locals {
            guard let local, let wall = WallClock(local), let at = WidgetSnapshotBuilder.instant(wall, in: zone) else { continue }
            return Moment(at: at, time: WidgetSnapshotBuilder.time(wall), zone: zone.abbreviation(for: at) ?? zone.identifier)
        }
        return nil
    }

    private func place(_ report: FlightStatusReport) -> String? {
        let parts: [(String, String?)]
        switch report.state {
        case .scheduled, .delayed: parts = [("Terminal", report.depTerminal), ("Gate", report.depGate)]
        case .landed: parts = [("Terminal", report.arrTerminal), ("Gate", report.arrGate), ("Baggage claim", report.arrBaggage)]
        case .departed, .cancelled, .diverted: parts = []
        }
        let said = parts.compactMap { name, value in clean(value).map { "\(name) \($0)" } }
        return said.isEmpty ? nil : said.joined(separator: " · ")
    }

    private func clean(_ text: String?) -> String? {
        guard let text else { return nil }
        let line = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        let cut = String(String.UnicodeScalarView(line.unicodeScalars.prefix(Self.longestText)))
        return cut.isEmpty ? nil : cut
    }

    /// "2:10 pm", with the day when it wasn't today: "2:10 pm, Nov 19".
    private func asOf(_ fetched: Date) -> String {
        let here = Self.gregorian(calendar.timeZone)
        let text = Self.time(fetched, here)
        if here.isDate(fetched, inSameDayAs: now) { return text }
        let months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return "\(text), \(months[here.component(.month, from: fetched) - 1]) \(here.component(.day, from: fetched))"
    }

    private static func gregorian(_ zone: TimeZone) -> Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        return calendar
    }

    private static func time(_ date: Date, _ calendar: Calendar) -> String {
        WidgetSnapshotBuilder.time(hour: calendar.component(.hour, from: date), minute: calendar.component(.minute, from: date))
    }
}
