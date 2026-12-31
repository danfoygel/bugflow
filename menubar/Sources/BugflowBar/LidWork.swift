import Foundation
import IOKit

/// Work with the laptop's lid closed (`bugflow lid`): where its root helper stands on this Mac, for the menu's lid button.
enum LidWork: Equatable {
    /// Never turned on here, or removed.
    case off
    /// The helper is there, and leaves the Mac alone until it's turned on again.
    case paused
    /// On, with nothing to stay awake for now.
    case on
    /// On, and holding the Mac awake for the sessions going.
    case holding
    /// The helper is another version's than this bugflow, which may not know a pause.
    case outdated
    /// The helper is there, but launchd isn't running it.
    case stopped

    static let helper = "/Library/PrivilegedHelperTools/bugflow.lid"
    static let plist = "/Library/LaunchDaemons/bugflow.lid.plist"
    static let label = "bugflow.lid"

    /// Nil on a Mac without a lid. `source` is this bugflow's runner/lid.sh, `loaded` whether launchd runs the helper.
    static func state(hasLid: Bool, installed: Bool, current: Bool, loaded: Bool, paused: Bool, awake: Bool) -> LidWork? {
        guard hasLid else { return nil }
        if !installed { return .off }
        if !loaded { return .stopped }
        if !current { return .outdated }
        if paused { return .paused }
        return awake ? .holding : .on
    }

    static func read(home: String, bin: String) async -> LidWork? {
        // A Mac without a lid doesn't have the property.
        guard power("AppleClamshellState") != nil else { return nil }
        let files = FileManager.default
        let installed = files.fileExists(atPath: helper) || files.fileExists(atPath: plist)
        let source = ((bin as NSString).deletingLastPathComponent as NSString).deletingLastPathComponent + "/runner/lid.sh"
        var loaded = false
        if installed { loaded = await Shell.run("/bin/launchctl", ["print", "system/\(label)"]).0 == 0 }
        return state(hasLid: true, installed: installed, current: files.contentsEqual(atPath: source, andPath: helper),
                     loaded: loaded, paused: files.fileExists(atPath: home + "/lid.paused"),
                     awake: power("SleepDisabled") ?? false)
    }

    /// What macOS's power management says of itself (`ioreg -r -c IOPMrootDomain`): nil when it doesn't.
    private static func power(_ key: String) -> Bool? {
        let root = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOPMrootDomain"))
        guard root != 0 else { return nil }
        defer { IOObjectRelease(root) }
        return IORegistryEntryCreateCFProperty(root, key as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? Bool
    }

    /// Whether it's on: the button's click pauses it then, and turns it on (or brings the helper up to date) otherwise.
    var isOn: Bool { self == .on || self == .holding }
    /// `bugflow lid`'s argument for a click.
    var click: String { isOn ? "pause" : "on" }

    var title: String {
        switch self {
        case .off, .paused: return "Lid work: off"
        case .on: return "Lid work: on"
        case .holding: return "Lid work: on, awake"
        case .outdated: return "Lid work: update"
        case .stopped: return "Lid work: not running"
        }
    }

    var help: String {
        switch self {
        case .off:
            return "This Mac sleeps when you close its lid. Click to let the Claude sessions going finish first, if it's plugged in within a minute (asks for your password, to install a small helper)"
        case .paused:
            return "This Mac sleeps when you close its lid. Click to let the Claude sessions going finish first, if it's plugged in within a minute"
        case .on:
            return "Close the lid, and the Claude sessions going finish before this Mac sleeps, if it's plugged in within a minute. Nothing holds it awake now: no session is working, the battery is low, or it got too hot. Click to turn it off"
        case .holding:
            return "Holding this Mac awake for the Claude sessions going, or to cool down after them: close the lid, and it sleeps once that's done, if it's plugged in within a minute. Click to turn it off"
        case .outdated:
            return "The helper that keeps this Mac working with its lid closed is another version's. Click to bring it up to date and turn it on (asks for your password)"
        case .stopped:
            return "The helper that keeps this Mac working with its lid closed isn't running. Click to start it again and turn it on (asks for your password)"
        }
    }
}
