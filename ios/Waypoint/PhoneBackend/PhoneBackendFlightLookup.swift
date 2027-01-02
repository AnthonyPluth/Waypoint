#if PHONE_BACKEND
import SwiftUI
import UIKit
import WebKit

/// The sentence with the typed flight number, in three boxes where iOS turns a flight number into a link. What a tap opens is Apple's.
@MainActor
final class PhoneBackendFlightLookup: ObservableObject {
    private static let airlines = [
        "AA": "American Airlines", "AC": "Air Canada", "AF": "Air France", "AS": "Alaska Airlines", "AY": "Finnair", "B6": "JetBlue", "BA": "British Airways",
        "CX": "Cathay Pacific", "DL": "Delta Air Lines", "EI": "Aer Lingus", "EK": "Emirates", "F9": "Frontier Airlines", "G4": "Allegiant Air", "HA": "Hawaiian Airlines",
        "IB": "Iberia", "JL": "Japan Airlines", "KE": "Korean Air", "KL": "KLM", "LH": "Lufthansa", "LX": "SWISS", "NH": "All Nippon Airways", "QF": "Qantas",
        "QR": "Qatar Airways", "SK": "Scandinavian Airlines", "SQ": "Singapore Airlines", "SY": "Sun Country Airlines", "TK": "Turkish Airlines", "TP": "TAP Air Portugal",
        "U2": "easyJet", "UA": "United Airlines", "VS": "Virgin Atlantic", "WN": "Southwest Airlines", "WS": "WestJet",
    ]

    @Published var number = "" {
        didSet { if number != oldValue { show() } }
    }

    let textView: UITextView
    let webView: WKWebView
    let emailWebView: WKWebView

    init() {
        textView = PhoneBackendFlightLookup.makeTextView()
        webView = PhoneBackendFlightLookup.makeWebView()
        emailWebView = PhoneBackendFlightLookup.makeWebView()
        show()
    }

    static func sentence(_ number: String) -> String { "My flight \(number) leaves today." }

    /// The same sentence as an email would have it, with the day and, for an airline on the list above, its name.
    static func emailSentence(_ number: String, on day: Date) -> String {
        let company = airline(of: number).map { $0 + " " } ?? ""
        let date = day.formatted(Date.FormatStyle(date: .complete, time: .omitted, locale: Locale(identifier: "en_US")))
        return "My \(company)flight \(number) leaves today, \(date)."
    }

    private static func airline(of number: String) -> String? {
        let code = number.uppercased().filter { !$0.isWhitespace }
        guard let digit = code.dropFirst(2).first, digit.isNumber else { return nil }
        return airlines[String(code.prefix(2))]
    }

    private func show() {
        let typed = number.trimmingCharacters(in: .whitespacesAndNewlines)
        let shown = typed.isEmpty ? "…" : typed
        textView.text = Self.sentence(shown)
        webView.loadHTMLString(Self.page(Self.sentence(shown)), baseURL: nil)
        emailWebView.loadHTMLString(Self.page(Self.emailSentence(shown, on: Date())), baseURL: nil)
    }

    private static func page(_ sentence: String) -> String {
        let text = sentence.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        return """
        <!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
        <style>:root { color-scheme: dark; } body { margin: 0; font: -apple-system-body; }</style></head><body>\(text)</body></html>
        """
    }

    private static func makeTextView() -> UITextView {
        let view = UITextView()
        view.isEditable = false
        view.dataDetectorTypes = .flightNumber
        view.font = .preferredFont(forTextStyle: .body)
        view.textColor = .label
        view.backgroundColor = .clear
        view.textContainerInset = .zero
        view.textContainer.lineFragmentPadding = 0
        return view
    }

    private static func makeWebView() -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        configuration.dataDetectorTypes = .flightNumber
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.isOpaque = false
        view.backgroundColor = .clear
        return view
    }
}

/// "Look up a flight" in the test screen's menu: a try, on a real iPhone, of whether Apple's own flight lookup works inside Waypoint.
struct PhoneBackendFlightLookupView: View {
    @StateObject var lookup = PhoneBackendFlightLookup()
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Flight number", text: $lookup.number)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                } footer: {
                    Text("Type the number of a flight leaving today, tap it in each box and note what Apple shows. Tapping a number may send it to Apple. Waypoint doesn’t save, log or send what you type.")
                }
                box("1. Text", lookup.textView)
                box("2. Web page", lookup.webView)
                box("3. Web page, worded like an email", lookup.emailWebView)
            }
            .navigationTitle("Look up a flight")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        }
        .preferredColorScheme(.dark)
    }

    private func box(_ title: String, _ view: UIView) -> some View {
        Section(title) { PhoneBackendFlightLookupBox(view: view).frame(height: 72) }
    }
}

struct PhoneBackendFlightLookupBox: UIViewRepresentable {
    let view: UIView

    func makeUIView(context: Context) -> UIView { view }

    func updateUIView(_ view: UIView, context: Context) {}
}
#endif
