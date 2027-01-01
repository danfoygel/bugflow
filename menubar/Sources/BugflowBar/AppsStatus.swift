import Foundation

// What `bugflow apps status --json` prints: one entry per app registered for development builds (runner/apps.py
// report), matched to a repo by its owner/name.

struct AppDevice: Codable, Hashable, Identifiable {
    let name: String
    /// current, update, held (runner/apps.py verdict), absent (no developer build of the app on it), or waiting: due
    /// main, but unlocked when the updates went to install it, so they wait for it to be locked; or unanswered: due
    /// main, but it couldn't say which build it has when they went to (why says what's in the way: a phone restarted
    /// and still locked answers nothing until it's unlocked once).
    let state: String
    let why: String
    /// Whether a developer build of the app is on it: as last looked, or true after an install since (or with no look
    /// yet); nil when there's neither a look nor an install.
    let installed: Bool?
    /// Its build number (CFBundleVersion), when it has one.
    let version: String?
    let checked: Double?
    let seen: Double?
    /// Whether it's on the network now (devicectl, asked as the status is read), so Install now can likely reach it; only
    /// when devicectl can't say, whether the updates saw it there lately (in the last half hour).
    /// nil from a bugflow from before the report said.
    var reachable: Bool? = nil
    /// Its last install from here's branch, nil with none (or from a bugflow from before the report said).
    var branch: String? = nil
    /// Which of the fix commits the menu asked about (`apps status --json --contains`) its build has.
    var contains: [String]? = nil
    /// Only on a device held by a build the install log doesn't know (from Xcode, say): which of those fix commits its
    /// last install from here had. The rest are what the hold keeps from it. nil on any other device (and from a
    /// bugflow from before the report said).
    var had: [String]? = nil
    /// The name the app shows under its icon there, as last known (devicectl's last look, or the last install from
    /// here, whichever is newer); nil when neither has said.
    var shown: String? = nil
    /// `bugflow apps name`'s name for it, nil with none.
    var displayName: String? = nil
    /// The name its next install brings, when that isn't what it shows (a name set or cleared since its install, or a
    /// renamed copy that couldn't be made or was refused); nil otherwise.
    var pendingName: String? = nil
    /// An Android device; nil from a bugflow from before the report said.
    var android: Bool? = nil
    var id: String { name }

    /// "shows “Sam's 360”" when it shows a name other than the app's own, and "“Sam's 360” at its next install" when
    /// its next install changes it, or "named “Sam's 360”" when it has a name and nothing has said what it shows yet;
    /// nil when there's nothing to say.
    func nameText(own: String) -> String? {
        var parts: [String] = []
        if let shown, shown != own { parts.append("shows \u{201C}\(shown)\u{201D}") }
        if shown == nil, let displayName { parts.append("named \u{201C}\(displayName)\u{201D}") }
        if let pendingName { parts.append("\u{201C}\(pendingName)\u{201D} at its next install") }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// This Mac (runner/apps.py's MAC), for an app with `apps add --mac`: it waits for the app's window to close, not
    /// for a lock, and is always reachable.
    var isMac: Bool { name == "mac" }

    var behind: Bool { installed == true && state == "update" }
    var held: Bool { installed == true && state == "held" }
    var waiting: Bool { installed == true && state == "waiting" }
    var unanswered: Bool { installed == true && state == "unanswered" }
}

struct AppInstall: Codable, Hashable {
    let at: Double
    let device: String
    let branch: String
    let commit: String
    let version: String?
    /// "update" (the updates put main on) or "hand" (`bugflow apps install`).
    let how: String?

    var date: Date { Date(timeIntervalSince1970: at) }
    var short: String { String(commit.prefix(7)) + (commit.hasSuffix("-dirty") ? "+" : "") }
    var howText: String {
        switch how {
        case "update": return "Update"
        case "hand": return "By hand"
        default: return "–"
        }
    }
}

struct AppStatus: Codable, Identifiable {
    let name: String
    let repo: String
    let checkout: String
    let bundleId: String?
    let main: String?
    /// origin's main as last fetched.
    let commit: String?
    /// Whether main goes to devices by itself (`apps add --to`).
    let updates: Bool
    /// The name the app shows under its icon by itself, without `bugflow apps name`; nil from a bugflow from before.
    var ownName: String? = nil
    let devices: [AppDevice]
    let installs: [AppInstall]
    let error: String?
    /// main's commit (short) when it didn't build or pass its tests, so no device gets it, and where the build said why.
    var failed: String? = nil
    /// Why: "build" (didn't build or pass its tests) or "signing" (needs a provisioning profile the updates can't
    /// make: one build from Xcode or Terminal fixes it, and the updates try again hourly).
    var failedWhy: String? = nil
    var buildLog: String? = nil
    /// Not in the JSON: the fix commits this answer was asked about (`--contains`) and when it was asked, set by the
    /// Store. A device's `contains` only says it lacks one of those; of any other fix it says nothing (at startup the
    /// first answer is read before the status names any fix). Nil when nobody said (the snapshot, tests): trusted.
    var asked: Set<String>? = nil
    var read: Date? = nil

    /// Whether this answer says which devices have the fix: it was asked about it, or the fix merged after it was
    /// asked (so no device could have had it then).
    func knows(_ fixed: FixedCommit) -> Bool {
        guard let asked, !asked.contains(fixed.commit) else { return true }
        guard let read, let merged = fixed.mergedAt.flatMap({ Self.iso.date(from: $0) }) else { return false }
        return merged > read
    }

    private static let iso = ISO8601DateFormatter()

    private var signing: Bool { failedWhy == "signing" }

    var id: String { repo }

    /// The menu's line for the app: "Installed on 1 of 3 devices · 1 needs an update · 2 not looked at yet".
    var summary: String {
        if let error { return error }
        guard updates else { return "Installed by hand only (no updates turned on)" }
        guard !devices.isEmpty else { return "No devices" }
        let on = devices.filter { $0.installed == true }.count
        let behind = devices.filter(\.behind).count
        let held = devices.filter(\.held).count
        let waiting = devices.filter(\.waiting).count
        let unanswered = devices.filter(\.unanswered).count
        let unknown = devices.filter { $0.installed == nil }.count
        var parts = ["Installed on \(on) of \(devices.count) device\(devices.count == 1 ? "" : "s")"]
        if behind > 0, let failed {
            parts.append("\(main ?? "main") at \(failed) \(signing ? "can't be signed here" : "didn't build"), so \(behind) can't update")
        } else if behind > 0 {
            parts.append("\(behind) need\(behind == 1 ? "s" : "") an update")
        }
        if unanswered > 0 { parts.append("\(unanswered) not answering") }
        let macWaits = devices.contains { $0.waiting && $0.isMac }
        if waiting > (macWaits ? 1 : 0) { parts.append("\(waiting - (macWaits ? 1 : 0)) waiting for the device to be locked") }
        if macWaits { parts.append("this Mac waiting for its window to close") }
        if held > 0 { parts.append("\(held) held") }
        if on > 0 && behind == 0 && held == 0 && waiting == 0 && unanswered == 0 { parts.append(on == 1 ? "up to date" : "all up to date") }
        if unknown > 0 { parts.append("\(unknown) not looked at yet") }
        return parts.joined(separator: " · ")
    }

    /// A line per device, for the summary's tooltip: "dan: current · build 546 · has 3c62ca7 (main)".
    var details: String {
        let failure = failed.map { commit in
            [signing
                ? "\(main ?? "main") at \(commit) needs a provisioning profile the updates can't make (they can't reach Xcode's accounts): build it once in Xcode or Terminal (xcodebuild -allowProvisioningUpdates), and they try again within the hour"
                : "\(main ?? "main") at \(commit) didn't build or pass its tests: \(buildLog ?? "build.log")"]
        } ?? []
        return (failure + devices.map { device in
            var parts = ["\(device.name): \(device.installed == nil ? "not looked at yet" : stateText(device))"]
            if let version = device.version { parts.append("build \(version)") }
            if let names = device.nameText(own: ownName ?? name) { parts.append(names) }
            parts.append(device.why)
            return parts.joined(separator: " · ")
        }).joined(separator: "\n")
    }

    func stateText(_ device: AppDevice) -> String {
        switch device.state {
        case "current": return "up to date"
        case "update": return "needs an update"
        case "held": return "held"
        case "waiting": return device.isMac ? "waiting for its window to close" : "waiting for device to be locked"
        case "unanswered": return "not answering"
        case "absent": return "not installed"
        default: return device.state
        }
    }

    /// Behind, or not answering (only the owner can get it to: unlock it, wake it).
    var needsAttention: Bool { devices.contains { $0.behind || $0.unanswered } }
}

extension RepoStatus {
    /// The app this repo builds, if it's registered for development builds.
    func app(in apps: [AppStatus]) -> AppStatus? {
        let path = URL(fileURLWithPath: checkout).resolvingSymlinksInPath().path
        return apps.first { $0.repo == codeRepo } ?? apps.first { URL(fileURLWithPath: $0.checkout).resolvingSymlinksInPath().path == path }
    }
}
