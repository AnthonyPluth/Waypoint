#if MODEL_TEST || PHONE_BACKEND
import Foundation
import FoundationModels

/// Apple's model on this phone. The only file that uses FoundationModels, and only its on-device model: nothing leaves the phone.
@available(iOS 27.0, *)
struct AppleModelReader: ModelTestReader {
    /// About as many as Apple gives for English.
    private static let charactersPerToken = 4

    private var model: SystemLanguageModel { .default }

    func status() async -> ModelTestStatus {
        switch model.availability {
        case .available: return .available
        case .unavailable(.deviceNotEligible): return .notEligible
        case .unavailable(.appleIntelligenceNotEnabled): return .turnedOff
        case .unavailable(.modelNotReady): return .notReady
        default: return .unavailable
        }
    }

    func facts() async -> ModelTestFacts {
        ModelTestFacts(variant: model.variant.displayName, contextSize: model.contextSize)
    }

    /// The email is counted as `Instructions`, because that is the text count Apple documents; the few tokens a prompt adds around it are left out.
    func tokens(_ request: ModelTestRequest) async -> ModelTestTokens? {
        let instructions = request.instructions, prompt = request.prompt
        do {
            let fixed = try await model.tokenCount(for: Instructions { instructions })
            let shape = try await model.tokenCount(for: Self.schema(request.kind))
            let text = try await model.tokenCount(for: Instructions { prompt })
            return ModelTestTokens(fixed: fixed + shape, text: text)
        } catch {
            return nil
        }
    }

    private static func schema(_ kind: ModelTestRequest.Kind) -> GenerationSchema {
        switch kind {
        case .lounges: return ModelTestGeneratedLounges.generationSchema
        case .whichBookings: return ModelTestGeneratedFound.generationSchema
        case .everyBooking: return ModelTestGeneratedEvery.generationSchema
        case .whatMail: return ModelTestGeneratedSort.generationSchema
        case .list(.others): return ModelTestGeneratedOthers.generationSchema
        case .list: return ModelTestGeneratedLines.generationSchema
        case .details(.flight, _): return ModelTestGeneratedFlight.generationSchema
        case .details(.hotel, _): return ModelTestGeneratedStay.generationSchema
        case .details(.car, _): return ModelTestGeneratedCar.generationSchema
        case .details(.train, _): return ModelTestGeneratedTrain.generationSchema
        case .details(.cruise, _): return ModelTestGeneratedCruise.generationSchema
        case .details(.parking, _): return ModelTestGeneratedParking.generationSchema
        }
    }

    func read(_ request: ModelTestRequest) async throws -> [ModelTestItem] {
        switch request.kind {
        case .lounges: return try await respond(request, ModelTestGeneratedLounges.self).lounges.map(\.item)
        case .whichBookings, .everyBooking, .whatMail, .list: return []
        case .details(.flight, _): return [try await respond(request, ModelTestGeneratedFlight.self).item]
        case .details(.hotel, _): return [try await respond(request, ModelTestGeneratedStay.self).item]
        case .details(.car, _): return [try await respond(request, ModelTestGeneratedCar.self).item]
        case .details(.train, _): return [try await respond(request, ModelTestGeneratedTrain.self).item]
        case .details(.cruise, _): return [try await respond(request, ModelTestGeneratedCruise.self).item]
        case .details(.parking, _): return [try await respond(request, ModelTestGeneratedParking.self).item]
        }
    }

    func find(_ request: ModelTestRequest) async throws -> ModelTestFound {
        if request.kind == .everyBooking { return try await respond(request, ModelTestGeneratedEvery.self).found }
        return try await respond(request, ModelTestGeneratedFound.self).found
    }

    func sort(_ request: ModelTestRequest) async throws -> ModelTestMail {
        try await respond(request, ModelTestGeneratedSort.self).mail.mail
    }

    func list(_ request: ModelTestRequest) async throws -> [ModelTestFound.Booking] {
        guard case .list(let pass) = request.kind else { return [] }
        if pass == .others { return try await respond(request, ModelTestGeneratedOthers.self).bookings.compactMap(\.booking) }
        let lines = try await respond(request, ModelTestGeneratedLines.self).lines
        return pass.kinds.prefix(1).flatMap { kind in lines.map { ModelTestFound.Booking(kind: kind, line: $0) } }
    }

    /// One request in a session of its own. Apple ends an answer that reaches `maximumResponseTokens` without an error, and what is left of it may
    /// or may not be readable, so an answer that used all its tokens counts as cut short either way. It is streamed only when somebody listens to how
    /// it grows: Apple doesn't say that a streamed answer is always the same as one given whole.
    private func respond<Answer: Generable>(_ request: ModelTestRequest, _ shape: Answer.Type) async throws -> Answer {
        let session = LanguageModelSession(model: model, tools: [], instructions: request.instructions)
        var options = GenerationOptions()
        options.samplingMode = .greedy
        options.maximumResponseTokens = request.answerLimit
        var written = 0
        let answer: Answer
        do {
            if let heard = ModelTestGrowth.heard {
                let stream = session.streamResponse(to: request.prompt, generating: shape, includeSchemaInPrompt: true, options: options)
                for try await snapshot in stream {
                    written = max(written, snapshot.usage.output.totalTokenCount)
                    // Apple doesn't say how often it counts the tokens of an answer that is still being written, so its text counts too.
                    heard(max(written, snapshot.rawContent.jsonString.count / Self.charactersPerToken), request.answerLimit)
                }
                answer = try await stream.collect().content
            } else {
                answer = try await session.respond(to: request.prompt, generating: shape, includeSchemaInPrompt: true, options: options).content
            }
        } catch {
            if max(written, session.usage.output.totalTokenCount) >= request.answerLimit { throw ModelTestFailure.cutShort(limit: request.answerLimit) }
            throw Self.failure(for: error)
        }
        if max(written, session.usage.output.totalTokenCount) >= request.answerLimit { throw ModelTestFailure.cutShort(limit: request.answerLimit) }
        return answer
    }

    /// Apple's error as one of the test's own. One that isn't known here keeps its type, domain, code and the errors beneath it.
    static func failure(for error: any Error) -> any Error {
        if error is CancellationError { return error }
        if let error = error as? LanguageModelError {
            switch error {
            case .contextSizeExceeded(let info): return ModelTestFailure.tooLong(tokens: info.tokenCount, limit: info.contextSize)
            case .guardrailViolation: return ModelTestFailure.guardrail
            case .refusal: return ModelTestFailure.refused
            case .rateLimited(let info): return ModelTestFailure.rateLimited(wait: info.resetDate.map { max(0, Int($0.timeIntervalSinceNow.rounded(.up))) })
            case .timeout: return ModelTestFailure.modelTimedOut
            case .unsupportedLanguageOrLocale: return ModelTestFailure.unsupportedLanguage
            default: return ModelTestFailure.unknown(error)
            }
        }
        if error is SystemLanguageModel.Error { return ModelTestFailure.modelMissing }
        if error is GeneratedContent.ParsingError { return ModelTestFailure.unreadable }
        return ModelTestFailure.unknown(error)
    }
}

// MARK: Which bookings, as methods C and D ask

@available(iOS 27.0, *)
@Generable
enum ModelTestGeneratedKind: String {
    case flight
    case hotel
    case car
    case train
    case cruise
    case parking
}

@available(iOS 27.0, *)
@Generable
enum ModelTestGeneratedMail: String {
    case newBooking
    case changedBooking
    case reminder
    case cancelledBooking
    case advertisement
    case accountStatement
    case other
}

@available(iOS 27.0, *)
extension ModelTestGeneratedMail {
    var mail: ModelTestMail { ModelTestMail(rawValue: rawValue) ?? .other }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedEntry {
    var kind: ModelTestGeneratedKind
    @Guide(description: "The one line of the email that shows this booking, copied")
    var line: String
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedFound {
    @Guide(description: "What the email is")
    var mail: ModelTestGeneratedMail
    @Guide(description: "Each booking the email confirms, once. Empty when it confirms none", .maximumCount(8))
    var bookings: [ModelTestGeneratedEntry]
}

@available(iOS 27.0, *)
extension ModelTestGeneratedFound {
    var found: ModelTestFound {
        ModelTestFound(mail: mail.mail, bookings: bookings.compactMap { entry in
            ModelTestKind(rawValue: entry.kind.rawValue).map { ModelTestFound.Booking(kind: $0, line: entry.line) }
        })
    }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedEveryEntry {
    var kind: ModelTestGeneratedKind
    @Guide(description: "The line of the email that shows this entry and no other, copied")
    var line: String
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedEvery {
    @Guide(description: "What the email is")
    var mail: ModelTestGeneratedMail
    @Guide(description: "Everything the email confirms, in its order, every take-off as an entry of its own. Empty when it confirms none", .maximumCount(8))
    var bookings: [ModelTestGeneratedEveryEntry]
}

@available(iOS 27.0, *)
extension ModelTestGeneratedEvery {
    var found: ModelTestFound {
        ModelTestFound(mail: mail.mail, bookings: bookings.compactMap { entry in
            ModelTestKind(rawValue: entry.kind.rawValue).map { ModelTestFound.Booking(kind: $0, line: entry.line) }
        })
    }
}

// MARK: One pass for each type, as method E asks

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedSort {
    @Guide(description: "What the email is")
    var mail: ModelTestGeneratedMail
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedLines {
    @Guide(description: "For each entry, the line of the email that shows it and no other, copied. Empty when the email confirms none", .maximumCount(8))
    var lines: [String]
}

@available(iOS 27.0, *)
@Generable
enum ModelTestGeneratedOtherKind: String {
    case train
    case cruise
    case parking
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedOtherEntry {
    var kind: ModelTestGeneratedOtherKind
    @Guide(description: "The line of the email that shows this entry and no other, copied")
    var line: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedOtherEntry {
    var booking: ModelTestFound.Booking? { ModelTestKind(rawValue: kind.rawValue).map { ModelTestFound.Booking(kind: $0, line: line) } }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedOthers {
    @Guide(description: "Every train, cruise and parking space the email confirms. Empty when the email confirms none", .maximumCount(8))
    var bookings: [ModelTestGeneratedOtherEntry]
}

// MARK: The details, a shape for each kind

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedFlight {
    @Guide(description: "The airline's two-character code and one to four digits, as printed")
    var flightNumber: String
    @Guide(description: "The airline")
    var airline: String
    @Guide(description: "The booking or confirmation code as printed, or none")
    var confirmation: String
    @Guide(description: "3-letter code of the airport it leaves from")
    var departureAirport: String
    @Guide(description: "3-letter code of the airport it lands at")
    var arrivalAirport: String
    @Guide(description: "Day it leaves, YYYY-MM-DD")
    var departureDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var departureTime: String
    @Guide(description: "Day it lands, YYYY-MM-DD")
    var arrivalDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var arrivalTime: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedFlight {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: ["flight"], .company: [airline], .confirmation: [confirmation], .flightNumber: [flightNumber],
            .from: [departureAirport], .to: [arrivalAirport],
            .startDate: [departureDate], .startTime: [departureTime], .endDate: [arrivalDate], .endTime: [arrivalTime],
        ])
    }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedStay {
    @Guide(description: "The name of the hotel")
    var name: String
    @Guide(description: "The street address of the hotel on one line, or none")
    var address: String
    @Guide(description: "The booking or confirmation code as printed, or none")
    var confirmation: String
    @Guide(description: "Day of arrival, YYYY-MM-DD")
    var checkInDate: String
    @Guide(description: "Check-in time, HH:MM, 24-hour, or none")
    var checkInTime: String
    @Guide(description: "Day of departure, YYYY-MM-DD")
    var checkOutDate: String
    @Guide(description: "Check-out time, HH:MM, 24-hour, or none")
    var checkOutTime: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedStay {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: ["hotel"], .company: [name], .confirmation: [confirmation], .from: [name], .address: [address],
            .startDate: [checkInDate], .startTime: [checkInTime], .endDate: [checkOutDate], .endTime: [checkOutTime],
        ])
    }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedCar {
    @Guide(description: "The rental company")
    var company: String
    @Guide(description: "The booking or confirmation code as printed, or none")
    var confirmation: String
    @Guide(description: "The name of the place where the car is picked up")
    var pickUpPlace: String
    @Guide(description: "The street address where the car is picked up, on one line, or none")
    var pickUpAddress: String
    @Guide(description: "Day, YYYY-MM-DD")
    var pickUpDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var pickUpTime: String
    @Guide(description: "The name of the place where the car is returned")
    var returnPlace: String
    @Guide(description: "Day, YYYY-MM-DD")
    var returnDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var returnTime: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedCar {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: ["car"], .company: [company], .confirmation: [confirmation], .from: [pickUpPlace], .to: [returnPlace], .address: [pickUpAddress],
            .startDate: [pickUpDate], .startTime: [pickUpTime], .endDate: [returnDate], .endTime: [returnTime],
        ])
    }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedTrain {
    @Guide(description: "The railway company")
    var company: String
    @Guide(description: "The booking or confirmation code as printed, or none")
    var confirmation: String
    @Guide(description: "The station it leaves from")
    var departureStation: String
    @Guide(description: "The station where the ride ends")
    var arrivalStation: String
    @Guide(description: "Day it leaves, YYYY-MM-DD")
    var departureDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var departureTime: String
    @Guide(description: "Day it arrives, YYYY-MM-DD")
    var arrivalDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var arrivalTime: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedTrain {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: ["train"], .company: [company], .confirmation: [confirmation], .from: [departureStation], .to: [arrivalStation],
            .startDate: [departureDate], .startTime: [departureTime], .endDate: [arrivalDate], .endTime: [arrivalTime],
        ])
    }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedCruise {
    @Guide(description: "The cruise line")
    var company: String
    @Guide(description: "The booking or confirmation code as printed, or none")
    var confirmation: String
    @Guide(description: "The port where the cruise starts")
    var firstPort: String
    @Guide(description: "The street address of that port on one line, or none")
    var firstPortAddress: String
    @Guide(description: "Day of boarding, YYYY-MM-DD")
    var boardingDate: String
    @Guide(description: "When boarding opens, HH:MM, 24-hour, or none")
    var boardingTime: String
    @Guide(description: "The port where the cruise ends")
    var lastPort: String
    @Guide(description: "Day the cruise ends, YYYY-MM-DD")
    var endDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var endTime: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedCruise {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: ["cruise"], .company: [company], .confirmation: [confirmation], .from: [firstPort], .to: [lastPort], .address: [firstPortAddress],
            .startDate: [boardingDate], .startTime: [boardingTime], .endDate: [endDate], .endTime: [endTime],
        ])
    }
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedParking {
    @Guide(description: "The company the parking is booked with")
    var company: String
    @Guide(description: "The name of the parking lot")
    var lot: String
    @Guide(description: "The street address of the parking lot on one line, or none")
    var address: String
    @Guide(description: "The booking or confirmation code as printed, or none")
    var confirmation: String
    @Guide(description: "Day of entry, YYYY-MM-DD")
    var entryDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var entryTime: String
    @Guide(description: "Day of exit, YYYY-MM-DD")
    var exitDate: String
    @Guide(description: "HH:MM, 24-hour, or none")
    var exitTime: String
}

@available(iOS 27.0, *)
extension ModelTestGeneratedParking {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: ["parking"], .company: [company], .confirmation: [confirmation], .from: [lot], .address: [address],
            .startDate: [entryDate], .startTime: [entryTime], .endDate: [exitDate], .endTime: [exitTime],
        ])
    }
}

// MARK: Lounge pages

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedLounges {
    @Guide(description: "Every lounge at the airport, in order", .maximumCount(10))
    var lounges: [ModelTestGeneratedLounge]
}

@available(iOS 27.0, *)
@Generable
enum ModelTestGeneratedSide: String {
    case airside
    case landside
}

@available(iOS 27.0, *)
@Generable
struct ModelTestGeneratedLounge {
    var name: String
    @Guide(description: "Terminal or concourse, such as Terminal 2")
    var terminal: String?
    @Guide(description: "airside is past security, landside is before it")
    var side: ModelTestGeneratedSide?
    @Guide(description: "Nearest gates the page states, such as B12", .maximumCount(6))
    var gates: [String]
    @Guide(description: "Programmes this lounge accepts, such as Priority Pass, Amex Centurion, Admirals Club or United Club. Empty when none", .maximumCount(6))
    var networks: [String]
    @Guide(description: "Opening hours, as HH:MM-HH:MM")
    var hours: String?
}

@available(iOS 27.0, *)
extension ModelTestGeneratedLounge {
    var item: ModelTestItem {
        ModelTestItem([.name: [name], .terminal: [terminal ?? ""], .side: [side?.rawValue ?? ""], .gates: gates, .networks: networks, .hours: [hours ?? ""]])
    }
}
#endif
