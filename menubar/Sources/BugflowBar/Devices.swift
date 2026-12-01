import AppKit
import Foundation

/// A device in $BUGFLOW_HOME/devices (runner/apps.py devices): a line per device, `name udid groups`, with `#`
/// comments. Read straight from the file, so the menu lists the devices before anything has asked about them.
struct RegisteredDevice: Hashable, Identifiable {
    let name: String
    let groups: [String]
    var id: String { name }
    var title: String { name.prefix(1).uppercased() + name.dropFirst() }

    static func parse(_ text: String) -> [RegisteredDevice] {
        text.split(separator: "\n").compactMap { line in
            let parts = line.split(separator: "#", maxSplits: 1, omittingEmptySubsequences: false).first?
                .split(whereSeparator: \.isWhitespace) ?? []
            guard parts.count >= 2 else { return nil }
            let groups = parts.count > 2 ? parts[2].split(separator: ",").map(String.init) : []
            return RegisteredDevice(name: String(parts[0]), groups: groups)
        }
    }

    static func read(home: String) -> [RegisteredDevice] {
        guard let data = FileManager.default.contents(atPath: home + "/devices") else { return [] }
        return parse(String(decoding: data, as: UTF8.self))
    }
}

/// What `bugflow devices status --json` prints: one entry per registered device (runner/apps.py device_status), as
/// it is now. With `--quick`, `locked` is always nil.
struct DeviceStatus: Codable, Hashable, Identifiable {
    let name: String
    let groups: [String]
    /// devicectl's name for the model ("iPhone 17"), when the Mac is paired with it.
    let model: String?
    /// What devicectl (and Device Hub's mirror window title) calls it: "Big Green Phone".
    var deviceName: String? = nil
    /// Whether the Mac is paired with it; nil when devicectl couldn't say.
    let paired: Bool?
    /// On the network or a cable now.
    let here: Bool
    /// "wifi" or "cable" when here.
    let network: String?
    /// When it was last on the network: now when here (seconds).
    let seen: Double?
    /// Whether its screen is locked now: nil when it isn't here, didn't answer, or wasn't asked (`--quick`).
    let locked: Bool?

    var id: String { name }
    var seenDate: Date? { seen.map { Date(timeIntervalSince1970: $0) } }

    /// For the runner's JSON (device_name).
    static var decoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }

    /// The dot's tooltip.
    var whereText: String {
        if paired == false { return "Not paired with this Mac: pair it in Xcode's Devices window" }
        return network == "cable" ? "On a cable to this Mac" : here ? "On this Mac's Wi-Fi" : "Not on the network"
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

/// The devices menu's data, filled in as it comes: the registered devices from the devices file at once, then where
/// each one is (`bugflow devices status --json --quick`, a fraction of a second), then whether each one that's here
/// is locked (the full status, a few seconds). Asked again each time the menu opens.
@MainActor
final class DeviceStore: ObservableObject {
    @Published private(set) var registered: [RegisteredDevice] = []
    /// The latest status of each device, by name.
    @Published private(set) var status: [String: DeviceStatus] = [:]
    @Published private(set) var refreshed: Date?
    @Published private(set) var refreshing = false
    /// While the full status (the lock state) is still coming.
    @Published private(set) var checkingLocks = false
    @Published private(set) var problem: String?
    /// The devices a screenshot is being taken of now.
    @Published private(set) var shooting: Set<String> = []
    /// The devices Device Hub is being opened on now.
    @Published private(set) var mirroring: Set<String> = []
    /// The devices whose mirror is being recorded, by name.
    @Published private(set) var recording: [String: Recording] = [:]
    private var recorders: [String: AnyObject] = [:]

    enum Recording: Equatable {
        case starting
        case recording(since: Date)
        case saving
    }

    /// The store the app made, for quitting: a recording going is saved first (AppDelegate).
    static weak var current: DeviceStore?

    init() {
        Self.current = self
    }
    /// The last screenshot's or mirror's outcome: where the screenshot was saved, or why it failed, by device.
    @Published private(set) var outcome: (device: String, path: String?, error: String?)?

    /// force: even when the last answer is only seconds old (the refresh button); otherwise opening the menu again
    /// right away keeps what it has.
    func refresh(force: Bool = false) async {
        guard !refreshing else { return }
        if !force, let refreshed, Date().timeIntervalSince(refreshed) < 5 { return }
        registered = RegisteredDevice.read(home: Setup.home)
        guard let bin = Setup.bugflowBin else {
            problem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        refreshing = true
        checkingLocks = true
        defer { refreshing = false; checkingLocks = false }
        guard let quick = await ask(bin, ["devices", "status", "--json", "--quick"]) else { return }
        // Where each device is now; a lock state from before stays out until the full status says it again.
        status = Dictionary(quick.map { ($0.name, $0) }, uniquingKeysWith: { $1 })
        guard let full = await ask(bin, ["devices", "status", "--json"]) else { return }
        status = Dictionary(full.map { ($0.name, $0) }, uniquingKeysWith: { $1 })
        refreshed = Date()
    }

    private func ask(_ bin: String, _ args: [String]) async -> [DeviceStatus]? {
        let (code, out, err) = await Shell.run("/bin/bash", [bin] + args, env: ["BUGFLOW_HOME": Setup.home])
        guard code == 0 else {
            problem = "bugflow devices status failed: " + (err.split(separator: "\n").last.map(String.init) ?? "exit \(code)")
            return nil
        }
        do {
            let found = try DeviceStatus.decoder.decode([DeviceStatus].self, from: out)
            problem = nil
            return found
        } catch {
            problem = "Couldn't read the devices' status: \(error.localizedDescription)"
            return nil
        }
    }

    /// A screenshot of a device's screen, saved where macOS saves screenshots (`bugflow devices screenshot`), then
    /// opened.
    func screenshot(_ name: String) async {
        guard let bin = Setup.bugflowBin, !shooting.contains(name) else { return }
        shooting.insert(name)
        defer { shooting.remove(name) }
        let (code, out, err) = await Shell.run("/bin/bash", [bin, "devices", "screenshot", name],
                                               env: ["BUGFLOW_HOME": Setup.home])
        let path = String(decoding: out, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        guard code == 0, !path.isEmpty else {
            outcome = (name, nil, Self.why(err, code))
            return
        }
        outcome = (name, path, nil)
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }

    /// A live view of a device's screen in Xcode's Device Hub (`bugflow devices mirror`).
    func mirror(_ name: String) async {
        guard let bin = Setup.bugflowBin, !mirroring.contains(name) else { return }
        mirroring.insert(name)
        defer { mirroring.remove(name) }
        let (code, _, err) = await Shell.run("/bin/bash", [bin, "devices", "mirror", name],
                                             env: ["BUGFLOW_HOME": Setup.home])
        outcome = code == 0 ? nil : (name, nil, Self.why(err, code))
    }

    /// Starts recording a device's screen: its mirror in Xcode's Device Hub (a real iPhone's screen can't be recorded
    /// directly), until stopRecording.
    func startRecording(_ device: RegisteredDevice) async {
        guard recording[device.name] == nil, let bin = Setup.bugflowBin else { return }
        guard #available(macOS 15.0, *) else {
            outcome = (device.name, nil, "Recording needs macOS 15 or later")
            return
        }
        guard let deviceName = status[device.name]?.deviceName else {
            outcome = (device.name, nil, "\(device.title)'s device isn't paired with this Mac")
            return
        }
        recording[device.name] = .starting
        let before = Set(MirrorRecorder.deviceHubWindowIDs())
        let (code, _, err) = await Shell.run("/bin/bash", [bin, "devices", "mirror", device.name],
                                             env: ["BUGFLOW_HOME": Setup.home])
        guard code == 0 else {
            recording[device.name] = nil
            outcome = (device.name, nil, Self.why(err, code))
            return
        }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("bugflow-\(device.name)-\(UUID().uuidString).mp4")
        let recorder = MirrorRecorder(url: url)
        do {
            try await recorder.start(window: MirrorRecorder.window(of: deviceName, before: before))
        } catch {
            recording[device.name] = nil
            outcome = (device.name, nil, error.localizedDescription)
            return
        }
        recorder.stoppedByItself = { [weak self] _ in Task { await self?.stopRecording(device) } }
        recorders[device.name] = recorder
        recording[device.name] = .recording(since: Date())
        outcome = nil
    }

    /// Stops a recording and saves it where macOS saves screenshots, then opens it.
    func stopRecording(_ device: RegisteredDevice) async {
        guard #available(macOS 15.0, *), case .recording(let since) = recording[device.name],
              let recorder = recorders[device.name] as? MirrorRecorder else { return }
        recording[device.name] = .saving
        defer {
            recording[device.name] = nil
            recorders[device.name] = nil
        }
        do {
            try await recorder.stop()
            let saved = CaptureFolder.url.appendingPathComponent(CaptureFolder.fileName(device.title, at: since, ext: "mp4"))
            try FileManager.default.moveItem(at: recorder.url, to: saved)
            outcome = (device.name, saved.path, nil)
            NSWorkspace.shared.open(saved)
        } catch {
            outcome = (device.name, nil, "\(device.title)'s recording didn't save: \(error.localizedDescription)")
        }
    }

    /// Saves every recording going (when the app quits).
    func stopAllRecordings() async {
        for device in registered where recording[device.name] != nil {
            await stopRecording(device)
        }
    }

    /// A failed command's last line, without its "bugflow: ".
    private static func why(_ err: String, _ code: Int32) -> String {
        (err.split(separator: "\n").last.map(String.init) ?? "exit \(code)").replacingOccurrences(of: "bugflow: ", with: "")
    }
}
