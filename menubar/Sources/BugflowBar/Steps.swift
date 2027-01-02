import AppKit
import SwiftUI

// Each bug report and PR as a strip of steps, in the workflow's order (README's state machine), and, for a fix that's
// merged, an icon per device that should get it. From `bugflow status --json`'s items (runner/bugflow.py items).

/// Where a step stands: done (green); auto, in progress or left to bugflow or a PR's Claude session (yellow; it blinks
/// only while it's under way, a step `going` or a device being installed on); you, waiting on the owner (red); todo,
/// not reached yet; skip, not needed for this one.
enum Light: String, Codable {
    case done, auto, you, todo, skip
}

struct StatusStep: Codable, Hashable {
    let key: String
    let state: Light
    let why: String
    /// An `auto` step under way now ("Reviewing"), rather than only left to bugflow: the runner says which.
    var going: Bool? = nil
    /// "session": an `auto` step left to the PR's Claude session (its Auto-fix), not to bugflow.
    var by: String? = nil
}

struct FixedCommit: Codable, Hashable {
    let commit: String
    let mergedAt: String?
}

struct StatusItem: Codable, Hashable, Identifiable {
    let kind: String      // issue (a bug report) or pr (one of the owner's own, not a fix)
    let number: Int
    /// How the status names it: #N, or <code repo's name>#N for one of the code repo's own issues (code_issues). Nil
    /// from a bugflow from before it said.
    var ref: String? = nil
    let title: String
    let url: String
    let created: String?
    let pr: Int?
    let prUrl: String?
    /// For an approved bug report the fixer will fix with others (runner/bugflow.py fix_groups), not started yet:
    /// how the status names the group's first issue. Nil alone, and from a bugflow from before it said.
    var fixGroup: String? = nil
    var steps: [StatusStep]
    let caption: String
    /// A fix that's merged and closed, still listed until the devices have it.
    let fixed: FixedCommit?
    /// What its Claude runs in GitHub Actions cost, by step (triage, review, risk): a bug report's triage and its fix
    /// PR's review and risk check, a PR's review and risk check, from the markers the workflows end their comments
    /// with (runner/bugflow.py cloud_cost). Nil without any (runs from before they recorded it), or from a bugflow
    /// from before it said.
    var cloud: [String: CloudCost]? = nil

    var id: String { "\(kind)-\(name)" }
    var name: String { ref ?? "#\(number)" }
    var isPR: Bool { kind == "pr" }
    /// A bug report in the bug repository, which the fixer's runs name by number (not one of the code repo's own).
    var inBugsRepo: Bool { !isPR && name == "#\(number)" }
    /// How the fixer's runs name it (runs.log's reasons, Runs.refs): `name`, a bug report's in either repo. Nil for a
    /// PR: the runs name a fix PR by its issue, and the owner's own PRs not at all.
    var runRef: String? { isPR ? nil : name }
    var needsYou: Bool { steps.contains { $0.state == .you } }

    /// How the menu shows it, with `fixing` the issues a fixer run is on now, by ref (StatusItem.fixing): while one
    /// is, nothing of it waits on the owner (the run may be doing that very thing, merging main in say, and what it
    /// pushes changes what's left), so each of the owner's steps shows in progress until the run ends and GitHub's
    /// side is asked again.
    func shown(fixing: Set<String>) -> StatusItem {
        guard let runRef, fixing.contains(runRef) else { return self }
        var copy = self
        copy.steps = steps.map {
            $0.state == .you ? StatusStep(key: $0.key, state: .auto, why: "The fixer is on it (before it: \($0.why))")
                             : $0
        }
        return copy
    }
    /// Where a click goes: the PR when what waits on the owner is there, else the issue (or the PR, for a PR).
    var link: String {
        if let first = steps.first(where: { $0.state == .you }), Step.prKeys.contains(first.key), let prUrl {
            return prUrl
        }
        return url
    }

    /// The pages `items` link to, in their order, each once: bug reports fixed together share a PR.
    static func pages(_ items: [StatusItem]) -> [String] {
        var seen = Set<String>()
        return items.map(\.link).filter { seen.insert($0).inserted }
    }

    /// The menu's rows as boxes: the bug reports handled together in one, each other item alone. Handled together:
    /// a grouped fix (runner/bugflow.py fix_groups), from when the fixer lines it up (their `fixGroup`), while a
    /// session going now fixes them as one (one of `reasons`, the sessions' going now, is `#N: approved, with #M,
    /// #K`), and once it's pushed, while they share its PR. A box goes where its first item is in `items`, the others
    /// pulled up under it in their order.
    static func together(_ items: [StatusItem], reasons: [String]) -> [Box] {
        var root = Array(items.indices)
        func find(_ i: Int) -> Int { root[i] == i ? i : find(root[i]) }
        func join(_ a: Int, _ b: Int) {
            let (a, b) = (find(a), find(b))
            root[max(a, b)] = min(a, b)
        }
        let open = items.indices.filter { !items[$0].isPR && items[$0].fixed == nil }
        // Each reason on its own: a close-out's session names every merged fix, none of them with another.
        for reason in reasons {
            let refs = Runs.refs(in: [reason])
            let fixing = open.filter { items[$0].runRef.map(refs.contains) ?? false }
            for i in fixing.dropFirst() { join(fixing[0], i) }
        }
        var byPR: [String: Int] = [:], byGroup: [String: Int] = [:]
        for i in open {
            if let pr = items[i].prUrl {
                if let first = byPR[pr] { join(first, i) } else { byPR[pr] = i }
            }
            if let lead = items[i].fixGroup {
                if let first = byGroup[lead] { join(first, i) } else { byGroup[lead] = i }
            }
        }
        var boxes: [Int: [StatusItem]] = [:], order: [Int] = []
        for i in items.indices {
            let r = find(i)
            if boxes[r] == nil { order.append(r) }
            boxes[r, default: []].append(items[i])
        }
        return order.map { Box(items: boxes[$0]!) }
    }

    struct Box: Identifiable {
        let items: [StatusItem]
        var id: String { items[0].id }
    }

    /// The bug reports the sessions going now are on, by ref (#N, or <code repo's name>#N): those they name, and
    /// every other in a box with one (together). A grouped fix's later sessions (its PR's review, the fixer's rounds
    /// on its findings) name only its first issue, and are on all of them.
    static func fixing(_ items: [StatusItem], running: [FixerRun]) -> Set<String> {
        let named = Set(running.flatMap(\.issueRefs))
        let boxes = together(items, reasons: running.flatMap(\.reasons))
        let more = boxes.filter { $0.items.contains { $0.runRef.map(named.contains) ?? false } }
            .flatMap { $0.items.compactMap(\.runRef) }
        return named.union(more)
    }

    /// The latest session going now that's on this item: one that names it (a bug report), or another in its box.
    static func run(for item: StatusItem, in items: [StatusItem], running: [FixerRun]) -> FixerRun? {
        let box = together(items, reasons: running.flatMap(\.reasons)).first { $0.items.contains { $0.id == item.id } }
        let mates = Set((box?.items ?? [item]).compactMap(\.runRef))
        return running.last { run in run.issueRefs.contains { mates.contains($0) } }
    }
}

struct CloudCost: Codable, Hashable {
    let cost: Double
    let runs: Int
    /// How long those runs took, in seconds: the ones with a time marker (runner/bugflow.py CLOUD_TIME). Nil when none
    /// has one (runs from before the workflows wrote it), or from a bugflow from before it said.
    var secs: Double? = nil
}

/// The steps, as the strip shows them: a bug report's nine, in order. Device data is a step only for a report triage
/// asked it for, and a PR has no triage, device data, approval or fix of its own: the strip leaves a slot empty where an
/// item has no step, so the columns line up. A status from a bugflow from before the risk check had a step of its own
/// has no "risk": its slot is left empty too.
enum Step {
    static let keys = ["triage", "device", "approve", "fix", "review", "checks", "risk", "screenshots", "merge"]
    /// A PR's own steps (runner/bugflow.py PR_STEPS).
    static let prKeys = ["review", "checks", "risk", "screenshots", "merge"]
    /// Each step's name in each state, so a tooltip says where it stands: done ("Reviewed"), under way ("Reviewing"),
    /// left to bugflow, waiting on the owner, not reached yet, or skipped.
    static let names: [String: (done: String, going: String, noun: String)] = [
        "triage": ("Triaged", "Triaging", "Triage"),
        "device": ("Device data pulled", "Pulling device data", "Device data"),
        "approve": ("Approved", "Approving", "Approval"),
        "fix": ("Fixed (a PR)", "Fixing", "Fix"),
        "review": ("Reviewed", "Reviewing", "Review"),
        "checks": ("Checks passed", "Checks running", "Checks"),
        "risk": ("Risk rated", "Rating the risk", "Risk check"),
        "screenshots": ("Screenshots 👍", "Adding screenshots", "Screenshots (your 👍)"),
        "merge": ("Merged", "Merging", "Merge"),
    ]

    /// A step's name as it stands now. A yellow (`auto`) step is "-ing" only while it's under way (`going`): one
    /// that's the fixer's turn, or waits for bugflow's next check, is left to bugflow; one the PR's Claude session's
    /// Auto-fix addresses (`session`) is left to that session.
    static func name(_ key: String, _ state: Light, going: Bool = false, session: Bool = false) -> String {
        guard let names = names[key] else { return key }
        switch state {
        case .done: return names.done
        case .auto: return going ? names.going
                                 : "\(names.noun), left to \(session ? "its Claude session" : "bugflow")"
        case .you: return "\(names.noun), waiting on you"
        case .todo: return "\(names.noun), not yet"
        case .skip: return "\(names.noun), skipped"
        }
    }

    /// A step's tooltip: its name as it stands now, then why (unless that only says the same).
    static func help(_ step: StatusStep) -> String {
        let name = name(step.key, step.state, going: step.going == true, session: step.by == "session")
        return step.why.isEmpty || step.why == name ? name : "\(name): \(step.why)"
    }
    static let symbols = ["triage": "doc.text.magnifyingglass", "device": "iphone", "approve": "hand.thumbsup",
                          "fix": "hammer", "review": "eye", "checks": "checklist", "risk": "shield",
                          "screenshots": "photo",
                          "merge": "arrow.triangle.merge"]

    /// The strip's slots for an item: its step for each key, nil where it has none.
    static func slots(_ item: StatusItem) -> [StatusStep?] {
        keys.map { key in item.steps.first { $0.key == key } }
    }
}

/// A device's light for a fix: why, for its tooltip, and the reason without its name, for the caption. Or, for
/// bugflow's own repo, the light of the bugflow running on this Mac (`running`): drawn as a symbol rather than a
/// short name, its reason stands alone in the caption, and `help` is its tooltip.
struct DeviceLight: Hashable, Identifiable {
    let name: String
    let light: Light
    let reason: String
    /// Being installed on now: its yellow blinks. Yellow and waiting (to be locked, for the next update) is steady.
    var blink = false
    var running = false
    var android = false
    var help: String? = nil
    var why: String { help ?? "\(name): \(reason)" }
    var id: String { running ? "\n" + name : name }
}

enum Devices {
    /// The devices a repo's fixes go to: the app's devices that have a developer build of it, when its main goes to
    /// them by itself. A device without the app never gets a fix, so it isn't shown.
    static func targets(_ app: AppStatus?) -> [AppDevice] {
        guard let app, app.updates, app.error == nil else { return [] }
        return app.devices.filter { $0.installed == true }
    }

    /// Each target device's light for an item: green once its build has the fix's merge commit; red where only the
    /// owner can get it there (on the network, not answering); yellow where the updates will (behind, waiting to be
    /// locked, or off the network now, whatever it last said: they go on once it's back); grayed out (skip) where
    /// it's held, since it's testing something else on purpose, but red for what merged since its last install from
    /// here when a build bugflow didn't install holds it: no branch's merge ends that hold; not reached yet (todo) for anything not merged.
    /// `installing`: the devices being installed on now (Store.key), whose yellow blinks.
    /// With `running` (bugflow's own repo), the bugflow running here's light last (here).
    static func lights(_ item: StatusItem, _ app: AppStatus?, installing: Set<String> = [],
                       running: RunningBugflow? = nil) -> [DeviceLight] {
        let android = Set(targets(app).filter { $0.android == true }.map(\.name))
        return targets(app).map { device -> DeviceLight in
            guard let fixed = item.fixed else {
                return DeviceLight(name: device.name, light: .todo, reason: "gets it once it's merged")
            }
            // Merged before the devices' last answer, which wasn't asked about it: whether it's there isn't known yet.
            if let app, !app.knows(fixed) {
                return DeviceLight(name: device.name, light: .todo, reason: checking)
            }
            if (device.contains ?? []).contains(fixed.commit) {
                return DeviceLight(name: device.name, light: .done,
                                   reason: "has it" + (device.version.map { " (build \($0))" } ?? ""))
            }
            if let app, installing.contains(Store.key(app, device)) {
                return DeviceLight(name: device.name, light: .auto, reason: "installing now", blink: true)
            }
            // Only a plain no: nil is a bugflow from before the report said.
            let away = device.reachable == false
            switch device.state {
            case "held" where device.had.map { !$0.contains(fixed.commit) } ?? false:
                // The caption's reason; the tooltip says what to do about it.
                let reason = "held by " + (device.version.map { "build \($0)" } ?? "a build") + ", not installed by bugflow"
                return DeviceLight(name: device.name, light: .you, reason: reason,
                                   help: "\(device.name): \(reason). Install now, in Installs, replaces it with main")
            case "held":
                return DeviceLight(name: device.name, light: .skip, reason: "held")
            case "unanswered" where away, "waiting" where away:
                return DeviceLight(name: device.name, light: .auto, reason: offNetwork)
            case "unanswered":
                return DeviceLight(name: device.name, light: .you, reason: "not answering")
            case "waiting":
                return DeviceLight(name: device.name, light: .auto, reason: device.isMac ? "once its window is closed" : "once it's locked")
            default:
                if let failed = app?.failed {
                    return DeviceLight(name: device.name, light: .auto,
                                       reason: "once main builds (it doesn't at \(failed): the fixer is on it)")
                }
                return DeviceLight(name: device.name, light: .auto, reason: away ? offNetwork : "next update")
            }
        }.map { light -> DeviceLight in
            var light = light
            light.android = android.contains(light.name)
            return light
        } + (running.map { [here(item, $0)] } ?? [])
    }

    /// A device's reason while it's off the network: the updates can't reach it, and there's nothing to fix.
    static let offNetwork = "once it's back on the network"

    /// The symbol of the bugflow running here's column, on its lights.
    static let hereSymbol = "laptopcomputer"

    /// The bugflow running here's light for an item: green once its checkout's HEAD has the merge commit; until
    /// then yellow while bugflow is due to update itself, blinking while it does, and red when that takes the owner
    /// (main's tests or the update failed, the fixer's paused, or only `bugflow update` does it); not reached yet for
    /// anything not merged.
    static func here(_ item: StatusItem, _ running: RunningBugflow) -> DeviceLight {
        let at = "bugflow on this Mac (\(running.checkout), at \(running.short))"
        guard let fixed = item.fixed else {
            return DeviceLight(name: "bugflow", light: .todo, reason: "runs it once it's merged", running: true,
                               help: "\(at): runs it once it's merged and bugflow has updated itself")
        }
        if running.contains.contains(fixed.commit) {
            return DeviceLight(name: "bugflow", light: .done, reason: "running here", running: true,
                               help: "\(at) runs it")
        }
        func light(_ light: Light, _ reason: String, _ help: String, blink: Bool = false) -> DeviceLight {
            DeviceLight(name: "bugflow", light: light, reason: reason, blink: blink, running: true,
                        help: "\(at) doesn't have it yet: \(help)")
        }
        switch running.update {
        case "waiting":
            return light(.auto, "updates itself once main's tests pass", "it updates itself once main's tests pass")
        case "passed":
            return light(.auto, "updates itself in a minute or so",
                         "main's tests passed, so it updates itself in a minute or so")
        case "updating":
            return light(.auto, "updating now", "it's updating now", blink: true)
        case "tests":
            return light(.you, "not running here yet: main's tests failed",
                         "main's tests failed, and it updates itself only once they pass")
        case "failed":
            return light(.you, "update failed: bugflow update",
                         "its update failed (launchd.log says why): bugflow update tries again")
        case "paused":
            return light(.you, "not running here yet: the fixer is paused",
                         "it doesn't update itself while the fixer is paused")
        default:
            return light(.you, "not running here yet: bugflow update", "bugflow update brings it here")
        }
    }

    /// Whether a fixed item is still listed: some device that should have it doesn't yet. A held device doesn't keep
    /// it listed, unless a build bugflow didn't install holds it (lights). With no devices to go to, a fix leaves the list when it closes.
    /// Listed too while it isn't known: a fix the devices' last answer wasn't asked about (one closed since, the
    /// next answer a second away), its lights gray and its caption saying so, rather than gone until that answer.
    static func waiting(_ item: StatusItem, _ app: AppStatus?, running: RunningBugflow? = nil) -> Bool {
        guard item.fixed != nil else { return true }
        guard known(item, app) else { return true }
        return lights(item, app, running: running).contains { $0.light != .done && $0.light != .skip }
    }

    /// A device's reason while the devices' answer doesn't say whether it has a fix (known), and the caption's.
    static let checking = "checking which devices have it"

    /// Whether the devices' answer says where a fix is (always, for an item not merged or with no devices to go to).
    static func known(_ item: StatusItem, _ app: AppStatus?) -> Bool {
        guard let fixed = item.fixed, let app, !targets(app).isEmpty else { return true }
        return app.knows(fixed)
    }

    /// How many columns a repo's strips have after the steps: its devices', and the bugflow running here's.
    static func columns(_ app: AppStatus?, running: RunningBugflow?) -> Int {
        targets(app).count + (running == nil ? 0 : 1)
    }

    /// A fixed item's caption: where the devices stand, the ones waiting on the owner first, each reason once:
    /// "Merged · not answering: sam · next update: stella, simon · has it: dan". A held device's gray light says it;
    /// the caption leaves it out. Before the devices' answer covers it: "Merged · checking which devices have it".
    static func caption(_ lights: [DeviceLight]) -> String {
        var reasons: [(light: Light, reason: String, names: [String])] = []
        for light in lights {
            // The bugflow running here: its reason says it all ("running here", "not running here yet: …").
            if light.running {
                reasons.append((light.light, light.reason, []))
                continue
            }
            // Not known yet (checking): of every device alike, so it names none.
            if light.reason == checking {
                if !reasons.contains(where: { $0.reason == checking }) { reasons.append((.todo, checking, [])) }
                continue
            }
            let reason = light.light == .done ? "has it" : light.reason
            if let at = reasons.firstIndex(where: { $0.reason == reason && !$0.names.isEmpty }) {
                reasons[at].names.append(light.name)
            } else {
                reasons.append((light.light, reason, [light.name]))
            }
        }
        let order: [Light] = [.todo, .you, .auto, .done]
        let parts = order.flatMap { light in
            reasons.filter { $0.light == light }.map {
                $0.names.isEmpty ? $0.reason : "\($0.reason): \($0.names.joined(separator: ", "))"
            }
        }
        return (["Merged"] + parts).joined(separator: " · ")
    }

    /// Each device's short name for its light: its first two letters, more where two would share them. The only Android
    /// device goes by "Android" ("An"), so a moto and a mommo don't share theirs; two or more go by their own names.
    static func short(_ names: [String], android: Set<String> = []) -> [String: String] {
        let called = names.map { android.count == 1 && android.contains($0) ? "android" : $0 }
        var out: [String: String] = [:]
        for (name, call) in zip(names, called) {
            var length = 2
            while length < call.count,
                  called.contains(where: { $0 != call && $0.lowercased().hasPrefix(call.lowercased().prefix(length)) }) {
                length += 1
            }
            out[name] = call.prefix(1).uppercased() + call.dropFirst().prefix(length - 1)
        }
        return out
    }
}

// MARK: - Views

extension Color {
    /// The lights' colours, each a shade that reads on the menu's background in light and dark.
    static func light(_ light: Light) -> Color {
        switch light {
        case .done: return dynamic(light: 0x1a7f37, dark: 0x3fb950)
        case .auto: return dynamic(light: 0x9a6700, dark: 0xe3b341)
        case .you: return dynamic(light: 0xcf222e, dark: 0xf85149)
        case .todo, .skip: return .secondary
        }
    }

    private static func dynamic(light: Int, dark: Int) -> Color {
        func color(_ hex: Int) -> NSColor {
            NSColor(srgbRed: CGFloat((hex >> 16) & 0xff) / 255, green: CGFloat((hex >> 8) & 0xff) / 255,
                    blue: CGFloat(hex & 0xff) / 255, alpha: 1)
        }
        return Color(nsColor: NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? color(dark) : color(light)
        })
    }
}

/// One light: a step's symbol (or a device's) on its colour. Yellow blinks with `blink`: only what's under way now
/// (a step `going`, a device being installed on), so one only left to bugflow or a session (its next check, say) is
/// steady.
struct LightView: View {
    let light: Light
    let symbol: String
    let help: String
    var width: CGFloat = 20
    /// Shown in place of the symbol: a device's short name.
    var text: String? = nil
    var blink = false
    @State private var dim = false
    @Environment(\.fontScale) private var scale

    var body: some View {
        let color = Color.light(light)
        ZStack {
            switch light {
            case .done, .you:
                RoundedRectangle(cornerRadius: 5).fill(color.opacity(0.18))
            case .auto:
                RoundedRectangle(cornerRadius: 5).fill(color.opacity(dim ? 0.06 : 0.28))
            case .todo:
                RoundedRectangle(cornerRadius: 5)
                    .strokeBorder(Color.secondary.opacity(0.45), style: StrokeStyle(lineWidth: 0.8, dash: [2, 2]))
            case .skip:
                Color.clear
            }
            let style = light == .todo || light == .skip ? AnyShapeStyle(.tertiary) : AnyShapeStyle(color)
            if let text {
                Text(text).scaledFont(size: 10, weight: .semibold).foregroundStyle(style)
            } else {
                Image(systemName: light == .skip ? "minus" : symbol)
                    .scaledFont(size: 10.5, weight: .medium)
                    .foregroundStyle(style)
            }
        }
        .frame(width: width * scale, height: 20 * scale)
        .tooltip(help)
        .onAppear {
            guard light == .auto, blink else { return }
            withAnimation(.easeInOut(duration: 0.7).repeatForever(autoreverses: true)) { dim = true }
        }
    }
}

/// A fixer run going: the ladybug, yellow and blinking like the lights of a step bugflow is on.
struct RunningBug: View {
    var style: Font.TextStyle = .body
    @State private var dim = false

    var body: some View {
        Image(systemName: "ladybug.fill")
            .scaledFont(style)
            .foregroundStyle(Color.light(.auto))
            .opacity(dim ? 0.25 : 1)
            .tooltip("The fixer is running")
            .onAppear {
                withAnimation(.easeInOut(duration: 0.7).repeatForever(autoreverses: true)) { dim = true }
            }
    }
}

/// An item's strip: its steps, then its devices' lights.
struct StripView: View {
    let item: StatusItem
    let devices: [DeviceLight]
    /// The repo's devices, when the app has any: the device columns are there for every row, so they line up.
    let columns: Int
    @Environment(\.fontScale) private var scale

    var body: some View {
        HStack(spacing: 3) {
            ForEach(Array(Step.slots(item).enumerated()), id: \.offset) { index, step in
                let key = Step.keys[index]
                if let step {
                    LightView(light: step.state, symbol: Step.symbols[key] ?? "circle", help: Step.help(step),
                              blink: step.going == true)
                        .id("\(key) \(step.state) \(step.going == true)")   // a step starts (or stops) blinking
                } else {
                    Color.clear.frame(width: 20 * scale, height: 20 * scale)
                }
            }
            if columns > 0 {
                Divider().frame(height: 16 * scale).padding(.horizontal, 3)
                let short = Devices.short(devices.filter { !$0.running }.map(\.name),
                                          android: Set(devices.filter(\.android).map(\.name)))
                ForEach(devices) { device in
                    LightView(light: device.light, symbol: device.running ? Devices.hereSymbol : "iphone",
                              help: device.why, width: 22, text: device.running ? nil : short[device.name],
                              blink: device.blink)
                        .id("\(device.id) \(device.light) \(device.blink)")   // a new light starts (or stops) blinking
                }
            }
        }
    }
}
