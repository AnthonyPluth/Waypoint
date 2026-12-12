import UIKit

@MainActor
protocol BrightnessScreen: AnyObject {
    var brightness: CGFloat { get set }
}

extension UIScreen: BrightnessScreen {}

protocol ScreenBrightening: Sendable {
    @MainActor func set(full: Bool)
}

@MainActor
final class ScreenBrightness: ScreenBrightening {
    static let shared = ScreenBrightness()

    private let screen: () -> BrightnessScreen
    private let center: NotificationCenter
    private var saved: CGFloat?
    private var raised = false
    private var observers: [NSObjectProtocol] = []

    init(screen: @escaping () -> BrightnessScreen = { UIScreen.main }, center: NotificationCenter = .default) {
        self.screen = screen
        self.center = center
    }

    var isFull: Bool { raised }

    func set(full: Bool) {
        if full { raise() } else { lower() }
    }

    func raise() {
        if !raised {
            raised = true
            observe()
        }
        brighten()
    }

    func lower() {
        guard raised else { return }
        raised = false
        stopObserving()
        giveBack()
    }

    func appLeft() {
        guard raised else { return }
        giveBack()
    }

    func appCameBack() {
        guard raised else { return }
        brighten()
    }

    private func brighten() {
        let display = screen()
        if saved == nil { saved = display.brightness }
        display.brightness = 1
    }

    private func giveBack() {
        guard let saved else { return }
        screen().brightness = saved
        self.saved = nil
    }

    private func observe() {
        observers = [
            center.addObserver(forName: UIApplication.willResignActiveNotification, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.appLeft() }
            },
            center.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.appCameBack() }
            },
        ]
    }

    private func stopObserving() {
        observers.forEach(center.removeObserver)
        observers = []
    }
}
