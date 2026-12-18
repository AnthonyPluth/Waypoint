import UIKit
import UniformTypeIdentifiers

/// The share extension (Mail, Safari, Files): no screen of its own. It takes what it was given, writes it into the App Group folder with
/// `ShareInbox` and finishes. It holds no sign-in, makes no request and writes no log; the Waypoint app sends the item with its own sign-in.
/// A thing it cannot take gets the system's own alert.
final class ShareViewController: UIViewController {
    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        Task { await handOver() }
    }

    private var providers: [NSItemProvider] {
        (extensionContext?.inputItems as? [NSExtensionItem])?.flatMap { $0.attachments ?? [] } ?? []
    }

    private func handOver() async {
        guard let inbox = ShareInbox.live else { return refuse(.noInbox) }
        var handed = 0
        var failure: ShareError?
        var text: [String] = []
        for provider in providers {
            guard let choice = ShareChoice.of(provider.registeredTypeIdentifiers) else { continue }
            do {
                switch choice {
                case .file(let type), .url(let type):
                    let url = try await Self.fileURL(provider, type)
                    if url.isFileURL {
                        _ = try inbox.add(kind: .file, name: url.lastPathComponent, file: try Data(contentsOf: url))
                    } else {
                        _ = try inbox.add(kind: .url, url: url.absoluteString)
                    }
                    handed += 1
                case .text(let type):
                    if let found = try await provider.loadItem(forTypeIdentifier: type) as? String { text.append(found) }
                }
            } catch let error as ShareError {
                failure = error
            } catch {
                failure = .nothingToShare
            }
        }
        if !text.isEmpty {
            do {
                _ = try inbox.add(kind: .text, text: text.joined(separator: "\n\n"))
                handed += 1
            } catch let error as ShareError {
                failure = error
            } catch {
                failure = .nothingToShare
            }
        }
        if handed == 0 { return refuse(failure ?? .nothingToShare) }
        extensionContext?.completeRequest(returningItems: nil)
    }

    private static func fileURL(_ provider: NSItemProvider, _ type: String) async throws -> URL {
        let loaded = try await provider.loadItem(forTypeIdentifier: type)
        if let url = loaded as? URL { return url }
        if let text = loaded as? String, let url = URL(string: text) { return url }
        throw ShareError.nothingToShare
    }

    private func refuse(_ why: ShareError) {
        let alert = UIAlertController(title: nil, message: ShareMessages.text(for: why), preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default) { [weak self] _ in
            self?.extensionContext?.cancelRequest(withError: why)
        })
        present(alert, animated: true)
    }
}
