#if MODEL_TEST
import Foundation

/// Reading a long email in overlapping parts: how it is cut, and how the parts' answers become one.
enum ModelTestParts {
    /// Longer than the bookings of any one email here, so each is whole in at least one part.
    static let overlap = 1_200
    static let largest = 12_000
    static let smallest = 3_000

    /// How many characters fit beside the instructions, the answer's schema and the answer itself.
    static func size(characters: Int, tokens: ModelTestTokens?, contextSize: Int) -> Int {
        guard let tokens, tokens.text > 0, contextSize > 0 else { return smallest }
        let room = contextSize - tokens.fixed - ModelTestPrompt.answerTokens
        let fits = Int(Double(room) * Double(characters) / Double(tokens.text) * 0.9)
        return min(largest, max(smallest, fits))
    }

    static func split(_ text: String, size: Int, overlap: Int = overlap) -> [String] {
        let letters = Array(text)
        guard letters.count > size, size > overlap * 2 else { return [text] }
        var parts: [String] = []
        var start = 0
        while true {
            let hardEnd = min(start + size, letters.count)
            if hardEnd == letters.count {
                parts.append(String(letters[start..<hardEnd]))
                return parts
            }
            let earliest = hardEnd - overlap / 4
            let end = letters[earliest..<hardEnd].lastIndex(where: \.isNewline).map { $0 + 1 } ?? hardEnd
            parts.append(String(letters[start..<end]))
            start = end - overlap
        }
    }

    /// One list from the parts' answers. A booking that two parts gave is kept once, with a detail only one of them had.
    static func merge(_ answers: [[ModelTestItem]]) -> [ModelTestItem] {
        var kept: [ModelTestItem] = []
        for item in answers.joined() {
            if let same = kept.firstIndex(where: { isSame($0, item) }) {
                kept[same] = kept[same].filled(from: item)
            } else {
                kept.append(item)
            }
        }
        return kept
    }

    /// The same kind, nothing that tells bookings apart in conflict, and at least one such thing the same.
    static func isSame(_ one: ModelTestItem, _ two: ModelTestItem) -> Bool {
        guard one[.kind] == two[.kind] else { return false }
        var agreed = false
        for field in [ModelTestField.confirmation, .flightNumber, .startDate, .startTime, .from, .to] {
            guard let mine = one[field], let theirs = two[field] else { continue }
            guard ModelTestCompare.same(.of(field, flight: one.isFlight), expected: mine, answered: theirs) else { return false }
            agreed = true
        }
        return agreed
    }
}
#endif
