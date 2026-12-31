#if PHONE_BACKEND
import Foundation
import Security

struct PhoneBackendTrouble: Error, Equatable {
    let text: String
    let technical: String

    static func keychainCannotBeRead(_ status: OSStatus) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "The iPhone didn’t let Waypoint read this test’s key. Nothing was changed. Unlock the iPhone and try again.", technical: "Keychain read \(status)")
    }

    static let keyIsGone = PhoneBackendTrouble(
        text: "This test’s key is no longer on this iPhone, so its data can’t be opened. Nothing was changed. To start over, delete this test’s data.", technical: "Keychain item missing, folder not empty")

    static func keyWasNotKept(_ status: OSStatus) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "The iPhone couldn’t keep a key for this test, so nothing was saved. Try again.", technical: "Keychain add \(status)")
    }

    static let noRoom = PhoneBackendTrouble(text: "This iPhone is almost full. Free up about 100 MB and try again.", technical: "less than 100 MB free")

    static func pythonDidNotStart(_ error: any Error) -> PhoneBackendTrouble {
        let said = (error as? PhonePythonFailure)?.description ?? PhoneBackendTraceback.withoutData(error)
        return PhoneBackendTrouble(
            text: "Waypoint couldn’t start on this iPhone. Close the app in the app switcher, open it and try again.",
            technical: "Python: " + PhoneBackendTraceback.withoutFolders(said))
    }

    static func backendDidNotStart(_ error: any Error) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "Waypoint couldn’t open its data on this iPhone. Your server and its trips are not affected.", technical: "backend: " + PhoneBackendTraceback.withoutData(error))
    }

    static func pageDidNotOpen(_ reason: String) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "Waypoint started on this iPhone, but its page didn’t open. Try again.", technical: "page: \(reason)")
    }

    static func tripsWereNotAdded(_ error: any Error) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "The made-up trips couldn’t be added.", technical: "made-up trips: " + PhoneBackendTraceback.withoutData(error))
    }

    static func dataWasNotDeleted(_ error: any Error) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "This test’s data couldn’t be deleted. Delete it again.", technical: "delete: " + PhoneBackendTraceback.withoutData(error))
    }

    static func keyWasNotDeleted(_ status: OSStatus) -> PhoneBackendTrouble {
        PhoneBackendTrouble(text: "This test’s trips are deleted, but its key couldn’t be. Delete this test’s data again.", technical: "Keychain delete \(status)")
    }
}

enum PhoneBackendTraceback {
    private static let frame = try? NSRegularExpression(pattern: #"^ *File "([^"]+)", line (\d+), in ([\w<>.]+)$"#)

    static func withoutData(_ error: any Error) -> String {
        guard let failure = error as? PhonePythonFailure else {
            let error = error as NSError
            return "\(error.domain) \(error.code)"
        }
        var kept: [String] = []
        var inFrame = false
        for line in failure.description.components(separatedBy: "\n") {
            if let place = place(in: line) {
                kept.append(place)
                inFrame = true
            } else if inFrame, !line.hasPrefix(" "), let kind = line.range(of: #"^[A-Za-z_][\w.]*"#, options: .regularExpression) {
                kept.append(String(line[kind]))
                inFrame = false
            }
        }
        return kept.isEmpty ? "an error without a place" : kept.suffix(12).joined(separator: "\n")
    }

    static func withoutFolders(_ text: String) -> String {
        [Bundle.main.bundlePath, NSHomeDirectory()].reduce(text) { $0.replacingOccurrences(of: $1, with: "…") }
    }

    private static func place(in line: String) -> String? {
        let whole = NSRange(line.startIndex..., in: line)
        guard let found = frame?.firstMatch(in: line, range: whole) else { return nil }
        let parts = (1...3).compactMap { Range(found.range(at: $0), in: line).map { String(line[$0]) } }
        guard parts.count == 3 else { return nil }
        return "\(parts[0].components(separatedBy: "/").suffix(2).joined(separator: "/")):\(parts[1]) \(parts[2])"
    }
}
#endif
