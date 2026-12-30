#if MODEL_TEST
import Foundation
import UIKit

/// What the phone and the app are doing, for the report.
@MainActor
enum ModelTestPhone {
    static func moment() -> ModelTestMoment {
        let app: ModelTestMoment.App
        switch UIApplication.shared.applicationState {
        case .active: app = .active
        case .background: app = .background
        default: app = .inactive
        }
        let power = battery()
        return ModelTestMoment(app: app, charging: power.charging, battery: power.percent, heat: heat, lowPower: ProcessInfo.processInfo.isLowPowerModeEnabled)
    }

    static func device() -> ModelTestDevice {
        var machine = utsname()
        uname(&machine)
        let model = withUnsafeBytes(of: &machine.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        let info = Bundle.main.infoDictionary
        let version = info?["CFBundleShortVersionString"] as? String ?? "?", build = info?["CFBundleVersion"] as? String ?? "?"
        let power = battery()
        return ModelTestDevice(model: model, system: UIDevice.current.systemVersion, app: "\(version) (\(build))",
                               lowPower: ProcessInfo.processInfo.isLowPowerModeEnabled, heat: heat, battery: power.percent, charging: power.charging)
    }

    /// Nils when the phone doesn't say, as the Simulator doesn't.
    private static func battery() -> (percent: Int?, charging: Bool?) {
        let phone = UIDevice.current
        phone.isBatteryMonitoringEnabled = true
        let percent = phone.batteryLevel < 0 ? nil : Int((phone.batteryLevel * 100).rounded())
        switch phone.batteryState {
        case .charging, .full: return (percent, true)
        case .unplugged: return (percent, false)
        default: return (percent, nil)
        }
    }

    private static var heat: String {
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: return "normal"
        case .fair: return "slightly warm"
        case .serious: return "hot, iOS slows down"
        case .critical: return "very hot, iOS slows down a lot"
        @unknown default: return "unknown"
        }
    }
}
#endif
