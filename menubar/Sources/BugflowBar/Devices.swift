import AppKit
import Foundation

/// What `bugflow devices status --json` prints: one entry per registered device (runner/apps.py device_status), as
/// it is now.
struct DeviceStatus: Codable, Hashable, Identifiable {
    let name: String
    let groups: [String]
    /// devicectl's name for the model ("iPhone 17"), when the Mac is paired with it.
    let model: String?
    /// Whether the Mac is paired with it; nil when devicectl couldn't say.
    let paired: Bool?
    /// On the network or a cable now.
    let here: Bool
    /// "wifi" or "cable" when here.
    let network: String?
    /// When it was last on the network: now when here (seconds).
    let seen: Double?
    /// Whether its screen is locked now: nil when it isn't here or didn't answer.
    let locked: Bool?
    /// Battery percent and whether it's charging: nil while nothing on the Mac can read them.
    let battery: Int?
    let charging: Bool?

    var id: String { name }
    var title: String { name.prefix(1).uppercased() + name.dropFirst() }
    var seenDate: Date? { seen.map { Date(timeIntervalSince1970: $0) } }

    /// "Yes", "No", or "Cable" (on a cable, not the Wi-Fi).
    var wifiText: String { network == "cable" ? "Cable" : here ? "Yes" : "No" }
    var lockedText: String { locked.map { $0 ? "Yes" : "No" } ?? "–" }
    var batteryText: String { battery.map { "\($0)%" } ?? "–" }
    var chargingText: String { charging.map { $0 ? "Yes" : "No" } ?? "–" }

    /// The tooltip on its name: groups, and why a value is missing.
    var details: String {
        var parts = [groups.isEmpty ? "no groups" : "groups: " + groups.joined(separator: ", ")]
        if paired == false { parts.append("not paired with this Mac: pair it in Xcode's Devices window") }
        if here && locked == nil { parts.append("didn't say whether it's locked") }
        return parts.joined(separator: "\n")
    }

    /// When it was last on the network: "Now", "12m ago", "3h ago", "Yesterday 7:06 PM", "Nov 28, 7:06 PM".
    func seenText(now: Date = Date()) -> String {
        if here { return "Now" }
        guard let date = seenDate else { return "Never" }
        let minutes = max(0, Int(now.timeIntervalSince(date) / 60))
        if minutes < 1 { return "Just now" }
        if minutes < 60 { return "\(minutes)m ago" }
        if minutes < 12 * 60 { return "\(minutes / 60)h ago" }
        if Calendar.current.isDateInToday(date) { return "Today " + Format.time.string(from: date) }
        if Calendar.current.isDateInYesterday(date) { return "Yesterday " + Format.time.string(from: date) }
        return Format.day.string(from: date)
    }
}

/// The devices menu's data: `bugflow devices status --json` when the menu opens (it asks each device that's on the
/// network whether it's locked, a few seconds), and the screenshots it takes.
@MainActor
final class DeviceStore: ObservableObject {
    @Published private(set) var devices: [DeviceStatus] = []
    @Published private(set) var refreshed: Date?
    @Published private(set) var refreshing = false
    @Published private(set) var problem: String?
    /// The devices a screenshot is being taken of now.
    @Published private(set) var shooting: Set<String> = []
    /// The last screenshot's outcome: where it was saved, or why it failed, by device.
    @Published private(set) var shot: (device: String, path: String?, error: String?)?

    func refresh() async {
        guard !refreshing else { return }
        guard let bin = Setup.bugflowBin else {
            problem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        refreshing = true
        defer { refreshing = false }
        let (status, out, err) = await Shell.run("/bin/bash", [bin, "devices", "status", "--json"],
                                                 env: ["BUGFLOW_HOME": Setup.home])
        guard status == 0 else {
            problem = "bugflow devices status failed: " + (err.split(separator: "\n").last.map(String.init) ?? "exit \(status)")
            return
        }
        do {
            devices = try JSONDecoder().decode([DeviceStatus].self, from: out)
            problem = nil
            refreshed = Date()
        } catch {
            problem = "Couldn't read the devices' status: \(error.localizedDescription)"
        }
    }

    /// A screenshot of a device's screen, saved where macOS saves screenshots (`bugflow devices screenshot`), then
    /// opened.
    func screenshot(_ device: DeviceStatus) async {
        guard let bin = Setup.bugflowBin, !shooting.contains(device.name) else { return }
        shooting.insert(device.name)
        defer { shooting.remove(device.name) }
        let (status, out, err) = await Shell.run("/bin/bash", [bin, "devices", "screenshot", device.name],
                                                 env: ["BUGFLOW_HOME": Setup.home])
        let path = String(decoding: out, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        guard status == 0, !path.isEmpty else {
            let why = err.split(separator: "\n").last.map(String.init) ?? "exit \(status)"
            shot = (device.name, nil, why.replacingOccurrences(of: "bugflow: ", with: ""))
            return
        }
        shot = (device.name, path, nil)
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }
}
