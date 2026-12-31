#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// Method D on an email of any length: whole when its largest request fits in the model's context, and in parts when it doesn't fit or the whole failed.
enum ModelTestLongText {
    struct Read: Sendable {
        /// Nil when the text was read whole.
        let parts: Int?
        /// The text's own tokens. Nil when they could not be counted.
        let tokens: Int?
        let answer: ModelTestAnswer
    }

    private static func count(_ request: ModelTestRequest, with reader: any ModelTestReader, asker: ModelTestAsker) async -> ModelTestTokens? {
        try? await ModelTestDeadline.run(asker.limit) { await reader.tokens(request) }
    }

    /// The tokens that the largest request of method D takes beside the email: instructions, shape, the words around the email and the answer.
    static func largestFrame(with reader: any ModelTestReader, asker: ModelTestAsker) async -> Int? {
        var largest = 0
        for request in ModelTestTwoSteps.requests("", first: .everyBooking) {
            guard let tokens = await count(request, with: reader, asker: asker) else { return nil }
            largest = max(largest, tokens.fixed + tokens.text + request.answerLimit)
        }
        return largest
    }

    /// Whole when it fits, or when nothing says that it doesn't, and in parts when it doesn't fit or the whole failed: then both are given, the
    /// whole first. An email too short to cut is not asked for again. What the whole gave is kept when the run is stopped during the parts, and
    /// `isFinished` is false. `setsAside` is as in `ModelTestTwoSteps.sorted`, for the whole and for each part.
    static func read(_ text: String, contextSize: Int, frame: Int?, with reader: any ModelTestReader, asker: ModelTestAsker, setsAside: Bool = true,
                     progress: @Sendable (_ part: Int, _ parts: Int) async -> Void = { _, _ in }) async -> (reads: [Read], isFinished: Bool) {
        let tokens = await count(ModelTestRequest(kind: .everyBooking, text: text), with: reader, asker: asker)?.text
        var reads: [Read] = []
        if ModelTestParts.fits(tokens: tokens, frame: frame, contextSize: contextSize) {
            guard let answer = await ModelTestTwoSteps.read(text, first: .everyBooking, with: reader, asker: asker, setsAside: setsAside) else { return ([], false) }
            reads = [Read(parts: nil, tokens: tokens, answer: answer)]
            guard answer.failure?.callsForParts == true else { return (reads, true) }
        }
        let parts = ModelTestParts.split(text, size: ModelTestParts.size(characters: text.count, tokens: tokens, frame: frame, contextSize: contextSize))
        guard parts.count > 1 || reads.isEmpty else { return (reads, true) }
        var answers: [ModelTestAnswer] = []
        for (index, part) in parts.enumerated() {
            await progress(index + 1, parts.count)
            guard let answer = await ModelTestTwoSteps.read(part, first: .everyBooking, with: reader, asker: asker, setsAside: setsAside) else { return (reads, false) }
            answers.append(answer)
        }
        return (reads + [Read(parts: parts.count, tokens: tokens, answer: ModelTestParts.merge(answers))], true)
    }
}
#endif
