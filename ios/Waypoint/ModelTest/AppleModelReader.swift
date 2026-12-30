#if MODEL_TEST
import Foundation
import FoundationModels

/// Apple's model on this phone. The only file that uses FoundationModels, and only its on-device model: nothing leaves the phone.
@available(iOS 27.0, *)
struct AppleModelReader: ModelTestReader {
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
        let schema = request.kind == .bookings ? GeneratedBookings.generationSchema : GeneratedLounges.generationSchema
        do {
            let fixed = try await model.tokenCount(for: Instructions { instructions })
            let shape = try await model.tokenCount(for: schema)
            let text = try await model.tokenCount(for: Instructions { prompt })
            return ModelTestTokens(fixed: fixed + shape, text: text)
        } catch {
            return nil
        }
    }

    func read(_ request: ModelTestRequest) async throws -> [ModelTestItem] {
        let instructions = request.instructions
        let session = LanguageModelSession(model: model, tools: [], instructions: { instructions })
        var options = GenerationOptions()
        options.samplingMode = .greedy
        do {
            switch request.kind {
            case .bookings:
                let reply = try await session.respond(to: request.prompt, generating: GeneratedBookings.self, includeSchemaInPrompt: true, options: options)
                return reply.content.bookings.map(\.item)
            case .lounges:
                let reply = try await session.respond(to: request.prompt, generating: GeneratedLounges.self, includeSchemaInPrompt: true, options: options)
                return reply.content.lounges.map(\.item)
            }
        } catch {
            throw Self.failure(for: error)
        }
    }

    /// Apple's error as one of the test's own. One that isn't known here goes through as it is, and the run records its name.
    static func failure(for error: any Error) -> any Error {
        if let error = error as? LanguageModelError {
            switch error {
            case .contextSizeExceeded(let info): return ModelTestFailure.tooLong(tokens: info.tokenCount, limit: info.contextSize)
            case .guardrailViolation: return ModelTestFailure.guardrail
            case .refusal: return ModelTestFailure.refused
            case .rateLimited: return ModelTestFailure.rateLimited
            case .timeout: return ModelTestFailure.modelTimedOut
            case .unsupportedLanguageOrLocale: return ModelTestFailure.unsupportedLanguage
            default: return ModelTestFailure.other(error.localizedDescription)
            }
        }
        if error is SystemLanguageModel.Error { return ModelTestFailure.modelMissing }
        return error
    }
}

@available(iOS 27.0, *)
@Generable
struct GeneratedBookings {
    @Guide(description: "Every booking in the email, in order", .maximumCount(10))
    var bookings: [GeneratedBooking]
}

@available(iOS 27.0, *)
@Generable
enum GeneratedKind: String {
    case flight
    case hotel
    case car
    case train
    case cruise
    case parking
}

@available(iOS 27.0, *)
@Generable
struct GeneratedBooking {
    var kind: GeneratedKind
    @Guide(description: "The airline, hotel or other company")
    var company: String?
    @Guide(description: "Confirmation or booking code, as printed")
    var confirmation: String?
    @Guide(description: "Flight: 3-letter code of the departure airport. Hotel or parking: its name. Others: where it starts")
    var from: String?
    @Guide(description: "Flight: 3-letter code of the arrival airport. Car, train or cruise: where it ends. Not for a hotel or parking")
    var to: String?
    @Guide(description: "YYYY-MM-DD")
    var startDate: String?
    @Guide(description: "HH:MM, 24-hour")
    var startTime: String?
    @Guide(description: "YYYY-MM-DD")
    var endDate: String?
    @Guide(description: "HH:MM, 24-hour")
    var endTime: String?
    @Guide(description: "Flights only, such as AB 123")
    var flightNumber: String?
    @Guide(description: "Street address on one line. Not for a flight")
    var address: String?
}

@available(iOS 27.0, *)
extension GeneratedBooking {
    var item: ModelTestItem {
        ModelTestItem([
            .kind: [kind.rawValue], .company: [company ?? ""], .confirmation: [confirmation ?? ""], .from: [from ?? ""], .to: [to ?? ""],
            .startDate: [startDate ?? ""], .startTime: [startTime ?? ""], .endDate: [endDate ?? ""], .endTime: [endTime ?? ""],
            .flightNumber: [flightNumber ?? ""], .address: [address ?? ""],
        ])
    }
}

@available(iOS 27.0, *)
@Generable
struct GeneratedLounges {
    @Guide(description: "Every lounge at the airport, in order", .maximumCount(10))
    var lounges: [GeneratedLounge]
}

@available(iOS 27.0, *)
@Generable
enum GeneratedSide: String {
    case airside
    case landside
}

@available(iOS 27.0, *)
@Generable
struct GeneratedLounge {
    var name: String
    @Guide(description: "Terminal or concourse, such as Terminal 2")
    var terminal: String?
    @Guide(description: "airside is past security, landside is before it")
    var side: GeneratedSide?
    @Guide(description: "Nearest gates the page states, such as B12", .maximumCount(6))
    var gates: [String]
    @Guide(description: "Programmes this lounge accepts, such as Priority Pass, Amex Centurion, Admirals Club or United Club. Empty when none", .maximumCount(6))
    var networks: [String]
    @Guide(description: "Opening hours, as HH:MM-HH:MM")
    var hours: String?
}

@available(iOS 27.0, *)
extension GeneratedLounge {
    var item: ModelTestItem {
        ModelTestItem([.name: [name], .terminal: [terminal ?? ""], .side: [side?.rawValue ?? ""], .gates: gates, .networks: networks, .hours: [hours ?? ""]])
    }
}
#endif
