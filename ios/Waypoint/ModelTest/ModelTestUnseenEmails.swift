#if MODEL_TEST
import Foundation

/// Emails written after round three's instructions and rules, which were not changed because of them, so their score is the honest one. When
/// the instructions or the rules change because of what these show, move them to the seen emails and write new ones.
extension ModelTestCases {
    static let unseen: [ModelTestCase] = []
}
#endif
