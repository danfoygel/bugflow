import Foundation

/// A fixer run, from a repo's state directory (bin/bugflow run_one): runs.log has a start and an end line per run,
/// runs/<time>-<session>.jsonl its stream (and .prompt.txt its prompt), and run.lock/pid the process holding the repo
/// while it's going. Side jobs (device data, a local review) go beside it, or with no run going: each under a claim on
/// its issue, claims/<source>-<issue>, with its process's pid and its sessions. A session can run more than once: a fix
/// whose local review has findings is resumed (address_review), with a start and end line of its own and its stream
/// going on in the same file.
struct FixerRun: Identifiable, Hashable, Codable {
    enum State: String, Codable { case running, finished, stopped }

    let app: String
    let session: String
    /// How many times runs.log started this session before this run: 0 for its first, 1 for the round that resumed it
    /// to address its review, and so on.
    var round = 0
    let started: Date?
    /// The session's tier (housekeeping, small or large); nil in logs from before bin/bugflow wrote it.
    var tier: String? = nil
    /// The model and effort bin/bugflow started the session with (its tier's, from bugflow.json); nil in older logs.
    var model: String? = nil
    var effort: String? = nil
    /// The model the session ran on, from its stream's init event (Runs.streamModel): the full name, where runs.log
    /// has the fixer tiers' alias (opus); nil with no stream, or none yet.
    var ranOn: String? = nil
    let reasons: [String]
    let issues: [Int]
    var logPath: String?
    var ended: Date?
    var exitCode: Int?
    var summary: String?
    var state: State
    /// How long the Mac had slept since it booted when the start and end lines were written (bin/bugflow's asleep);
    /// nil in logs from before it wrote them. The difference is the run's time asleep, which `duration` leaves out.
    var asleepAtStart: TimeInterval? = nil
    var asleepAtEnd: TimeInterval? = nil

    /// What this run cost, for its row and the totals: the end line's figure, less what the session had cost by its
    /// previous round's end (Runs.parse). Claude's result gives a resumed session's total so far, not the round's.
    var costValue: Double? = nil
    /// A run going now's cost so far, estimated from its stream (StreamCost): its end line's figure replaces it.
    var costSoFar: Double? = nil

    var id: String { round == 0 ? session : "\(session)/\(round)" }
    /// The model, for people: the one it ran on, else the one runs.log says it started with ("Opus 5.5", "Opus").
    var modelName: String? { (ranOn ?? model).map(Format.model) }
    var cost: String? { costValue.map { String(format: "$%.2f", $0) } }
    /// The cost column's figure: the end line's, or for a run going now, its estimate so far, marked as one.
    var costShown: String? {
        if let cost { return cost }
        guard state == .running, let costSoFar else { return nil }
        return "~" + String(format: "$%.2f", costSoFar)
    }
    /// The end line's figure: the session's total so far.
    var loggedCost: Double? {
        summary.flatMap { $0.hasPrefix("$") ? Double($0.split(separator: " ").first?.dropFirst() ?? "") : nil }
    }
    /// How long the run was at it: start to end, less the time the Mac slept (a closed lid only lets it go on in
    /// Power Nap's short wakes, so a run of a few minutes could otherwise show as hours).
    var duration: TimeInterval? {
        guard let started, let ended else { return nil }
        return Runs.awake(from: started, to: ended, asleepFrom: asleepAtStart, asleepTo: asleepAtEnd)
    }
    /// How long a run going now has been at it, less the time the Mac has slept since it started: its start line's
    /// figure against the Mac's now, when both count from the same boot.
    func elapsed(now: Date = Date(), asleepNow: TimeInterval? = MacClock.asleep(), boot: Date? = MacClock.boot)
        -> TimeInterval? {
        guard let started else { return nil }
        let sameBoot = boot.map { $0 <= started } ?? false
        return Runs.awake(from: started, to: now, asleepFrom: sameBoot ? asleepAtStart : nil, asleepTo: asleepNow)
    }
    var steps: [RunStep] { RunStep.of(tier: tier, reasons: reasons) }
    /// The reports its reasons name, as bin/bugflow names them (cfg.ref): #N, or <code repo's name>#N for one of the
    /// code repo's own issues, which `issues` leaves out.
    var refs: [String] {
        var out: [String] = []
        for ref in reasons.compactMap(Runs.ref(of:)) where !out.contains(ref) { out.append(ref) }
        return out
    }
    /// Every report it's on, as the status names them (Runs.refList): unlike `issues`, a code repo issue too, and
    /// unlike `refs`, a grouped fix's others.
    var issueRefs: [String] { Runs.refList(in: reasons) }
    /// The code repo's PRs its reasons name (Runs.prList).
    var prNumbers: [Int] { Runs.prList(in: reasons) }
    /// The step it took for one of its reports: its tier's, or that report's reasons' (a session from before per-job
    /// sessions could take several reports, each with a step of its own).
    func step(for ref: String) -> RunStep? {
        RunStep.of(tier: tier, reasons: reasons.filter { Runs.ref(of: $0) == ref }).first
    }
    var summaryText: String? {
        guard let summary else { return nil }
        guard loggedCost != nil, let space = summary.firstIndex(of: " ") else { return summary }
        return String(summary[summary.index(after: space)...])
    }
}

/// A session the fixer has yet to start. `linedUp`: one the run going now will start (run.lock/queue, in the order
/// it takes them); `nextCheck`: an approved issue the run going now didn't find, which the next check will.
struct QueuedRun: Hashable {
    enum State: Hashable { case linedUp, nextCheck }

    let app: String
    let tier: String?
    let reasons: [String]
    let issues: [Int]
    let state: State

    var steps: [RunStep] { RunStep.of(tier: tier, reasons: reasons) }
    var issueRefs: [String] { Runs.refList(in: reasons) }
    var prNumbers: [Int] { Runs.prList(in: reasons) }
}

/// What a report or a PR has cost, step by step, and how long its runs took, for its row's total and that total's
/// tooltip: its Claude runs in GitHub Actions (triage, review, risk check: the figures the workflows end their comments
/// with), then a report's sessions on this Mac (runs.log's figures: each run's own, a resumed round's less the round
/// before; each run's time awake, start to end, or to now for one going now). Approval costs nothing and takes no
/// time: no Claude runs for it.
struct ItemCost: Equatable {
    struct Part: Equatable {
        let step: RunStep
        var runs: Int
        var cost: Double
        var seconds: TimeInterval = 0
    }

    struct CloudPart: Equatable {
        let step: String
        let runs: Int
        let cost: Double
        /// Nil when none of its runs recorded how long it took.
        var seconds: TimeInterval? = nil

        var name: String {
            switch step {
            case "triage": return "Triage"
            case "review": return "Review"
            case "risk": return "Risk check"
            default: return step.capitalized
            }
        }
    }

    /// Each step's runs in GitHub Actions and what they cost, in the order a report goes through them (`cloudOrder`).
    var cloud: [CloudPart] = []
    /// Each step's runs on this Mac and what they cost, in the order a report goes through them (`order`).
    var parts: [Part] = []
    /// Runs of it cut short, with no end line and so no figure.
    var cutShort = 0
    /// Whether a run of it is going now: its figure comes when it ends.
    var going = false
    /// The runs going now, each step's, with what they've cost so far (FixerRun.costSoFar, an estimate) and how long
    /// they've been at it: in the totals until their end lines give the figures.
    var goingParts: [Part] = []
    /// Whether a figure is a share of a run that took several reports (before per-job sessions), split evenly.
    var shared = false

    var total: Double {
        cloud.reduce(0) { $0 + $1.cost } + parts.reduce(0) { $0 + $1.cost } + goingParts.reduce(0) { $0 + $1.cost }
    }
    /// The total, marked as an estimate while it has one of a run going now in it.
    var text: String { (goingParts.isEmpty ? "" : "~") + Self.dollars(total) }
    /// How long its runs took in all: each run's time added up, so runs that went side by side (a review and its risk
    /// check) each count.
    var seconds: TimeInterval {
        cloud.reduce(0) { $0 + ($1.seconds ?? 0) } + (parts + goingParts).reduce(0) { $0 + $1.seconds }
    }
    /// The time, or nil with none recorded.
    var timeText: String? { seconds > 0 ? Format.duration(seconds) : nil }
    /// The row's figure: the cost, then the time.
    var label: String { [text, timeText].compactMap { $0 }.joined(separator: " · ") }

    /// The cost of a report's or a PR's runs: `cloud` its runs in GitHub Actions' (StatusItem.cloud), and for a report,
    /// `ref` as bin/bugflow names it (StatusItem.name), its runs on this Mac (a PR has none of its own: runs.log's
    /// `#N` is a report's). Nil without a cloud figure, a run that finished or one going now with an estimate.
    static func of(_ ref: String?, in runs: [FixerRun], cloud: [String: CloudCost]? = nil, now: Date = Date())
        -> ItemCost? {
        var cost = ItemCost()
        let rankCloud = { (step: String) in cloudOrder.firstIndex(of: step) ?? cloudOrder.count }
        cost.cloud = (cloud ?? [:]).map {
            CloudPart(step: $0.key, runs: $0.value.runs, cost: $0.value.cost, seconds: $0.value.secs)
        }
            .sorted { (rankCloud($0.step), $0.step) < (rankCloud($1.step), $1.step) }
        for run in runs {
            guard let ref else { break }
            let refs = run.refs
            guard refs.contains(ref) else { continue }
            switch run.state {
            case .running:
                cost.going = true
                guard let value = run.costSoFar, let step = run.step(for: ref) else { continue }
                let share = value / Double(refs.count)
                let time = (run.elapsed(now: now) ?? 0) / Double(refs.count)
                if let i = cost.goingParts.firstIndex(where: { $0.step == step }) {
                    cost.goingParts[i].runs += 1
                    cost.goingParts[i].cost += share
                    cost.goingParts[i].seconds += time
                } else {
                    cost.goingParts.append(Part(step: step, runs: 1, cost: share, seconds: time))
                }
            case .stopped: cost.cutShort += 1
            case .finished:
                guard let value = run.costValue, let step = run.step(for: ref) else { continue }
                if refs.count > 1 { cost.shared = true }
                let share = value / Double(refs.count)
                let time = (run.duration ?? 0) / Double(refs.count)
                if let i = cost.parts.firstIndex(where: { $0.step == step }) {
                    cost.parts[i].runs += 1
                    cost.parts[i].cost += share
                    cost.parts[i].seconds += time
                } else {
                    cost.parts.append(Part(step: step, runs: 1, cost: share, seconds: time))
                }
            }
        }
        guard !cost.cloud.isEmpty || !cost.parts.isEmpty || !cost.goingParts.isEmpty else { return nil }
        // A step `order` doesn't list yet goes last rather than trapping.
        let rank = { (step: RunStep) in order.firstIndex(of: step) ?? order.count }
        cost.parts.sort { rank($0.step) < rank($1.step) }
        return cost
    }

    /// The steps as a report goes through them: device data before triage plans, the fix, its push's review and risk
    /// check, the review's findings addressed, and the close-out once it's merged.
    static let order: [RunStep] = [.deviceData, .fix, .review, .risk, .addressReview, .closeOut, .optimize]
    /// The cloud's steps, in the same order: triage, then a PR's review and risk check.
    static let cloudOrder = ["triage", "review", "risk"]

    /// The tooltip: the total, each step's runs, cost and time, then what it leaves out.
    var help: String {
        var lines = ["\(timeText.map { "\(text) and \($0)" } ?? text) in all, by step:"]
        lines += cloud.map {
            "\($0.name) (GitHub)\($0.runs > 1 ? " ×\($0.runs)" : ""): \(Self.figures($0.cost, $0.seconds))"
        }
        lines += parts.map { "\($0.step.name)\($0.runs > 1 ? " ×\($0.runs)" : ""): \(Self.figures($0.cost, $0.seconds))" }
        lines += goingParts.map {
            "\($0.step.name), going now\($0.runs > 1 ? " ×\($0.runs)" : ""): "
                + "~\(Self.figures($0.cost, $0.seconds)) so far"
        }
        if !goingParts.isEmpty {
            lines.append("A run going now's cost is estimated from its stream: its own figure replaces it when it ends")
        } else if going {
            lines.append("A run going now counts once it ends")
        }
        if cutShort > 0 {
            lines.append(cutShort == 1 ? "1 run cut short isn't counted: it left no cost"
                         : "\(cutShort) runs cut short aren't counted: they left no cost")
        }
        if shared { lines.append("A run that took several reports is split evenly among them") }
        if timeText != nil { lines.append("The time is each run's added up: runs side by side each count") }
        lines.append("Runs on GitHub from before bugflow recorded their cost, or their time, aren't counted in it")
        return lines.joined(separator: "\n")
    }

    /// A step's cost, and its time when it has one.
    private static func figures(_ cost: Double, _ seconds: TimeInterval?) -> String {
        guard let seconds, seconds > 0 else { return dollars(cost) }
        return "\(dollars(cost)) · \(Format.duration(seconds))"
    }

    static func dollars(_ value: Double) -> String { String(format: "$%.2f", value) }
}

/// The state machine's step a session takes (docs/state-machine.svg's Mac arrows, the fixer's skill's numbered steps):
/// what bin/bugflow started it for. runs.log and the queue say it only through the tier and the reasons
/// (runner/bugflow.py find_work and open_pr_work, runner/review.py's reason), so it's read from those, which works for
/// every run the log has.
enum RunStep: String, CaseIterable {
    case closeOut, addressReview, fix, deviceData, review, risk, optimize

    var name: String {
        switch self {
        case .closeOut: return "Close out"
        case .addressReview: return "Address review"
        case .fix: return "Fix"
        case .deviceData: return "Device data"
        case .review: return "Review"
        case .risk: return "Risk check"
        case .optimize: return "Optimize"
        }
    }

    var symbol: String {
        switch self {
        case .closeOut: return "checkmark.seal"
        case .addressReview: return "arrow.uturn.backward"
        case .fix: return "hammer"
        case .deviceData: return "iphone"
        case .review: return "eye"
        case .risk: return "shield"
        case .optimize: return "gauge.with.dots.needle.67percent"
        }
    }

    /// The arrow it is, for a tooltip.
    var help: String {
        switch self {
        case .closeOut:
            return "Close out (step 1, housekeeping): a merged fix's issue closed ✅, or a closed one handed back to you"
        case .addressReview:
            return "Address review (step 1b): Needs work → Pushed: the review's findings, conflicts with main, "
                + "failing checks or your comment on the fix PR"
        case .fix:
            return "Fix (steps 3 to 6): Approved → PR open: a branch off main, the fix, verify, screenshots, push"
        case .deviceData:
            return "Device data (step 7): Needs device data → Triaged: the fixer pulls the data, triage plans from it"
        case .review: return "Review: Pushed → Reviewed: the local review of the fix PR's push"
        case .risk: return "Risk check: Pushed → Rated: risk-low, sensitive-area or risk-high for the fix PR's push"
        case .optimize: return "Optimize: the optimizer's proposals to make the fixer faster, cheaper or better"
        }
    }

    /// A session's steps: its tier's, or, for the fixer's own tiers (small, large, and none in logs from before them,
    /// when one session could take several jobs), each reason's, in the state machine's order.
    static func of(tier: String?, reasons: [String]) -> [RunStep] {
        switch tier {
        case "housekeeping": return [.closeOut]
        case "review": return [.review]
        case "risk": return [.risk]
        case "optimize": return [.optimize]
        default:
            let found = Set(reasons.compactMap(of(reason:)))
            return allCases.filter(found.contains)
        }
    }

    /// One reason's step, as bin/bugflow's jobs word it: `#N: approved` a fix, `#N: needs device data` device data,
    /// `#N: PR #M is merged` (or closed) and `#N: PR #M still has findings after …; <owner> needs telling` a close-out
    /// (runs.log's `;` splits that one in two, so each half is read as one), and anything else about the PR (findings,
    /// conflicts, failing checks, the owner's comment, missing screenshots) addressed as step 1b does.
    static func of(reason: String) -> RunStep? {
        if reason.contains(": approved") { return .fix }
        if reason.contains("needs device data") { return .deviceData }
        if reason.range(of: #"PR #\d+ is (merged|closed)"#, options: .regularExpression) != nil
            || reason.contains("still has findings after") || reason.contains("needs telling") { return .closeOut }
        if reason.contains("PR #") { return .addressReview }
        return nil
    }
}

/// A repo's runs, oldest first: every one runs.log has, and the sessions the run going now has lined up.
struct RepoRuns: Equatable {
    var all: [FixerRun] = []
    var queued: [QueuedRun] = []
    /// Whether the run going now is launchd's (run.lock/launchd), which a pause stops; one by hand goes on.
    var byLaunchd = false
    var latest: FixerRun? { all.last }
    var lastFinished: FixerRun? { all.last { $0.state == .finished } }
    /// Every session going now, oldest first: the run's, and side jobs' beside it.
    var running: [FixerRun] { all.filter { $0.state == .running } }

    /// The sessions still to come, next first: the run going now's queue, then the fixer's approved issues it didn't
    /// find (approved since it checked, or with no run going), which the next check starts. An issue counts as found
    /// by its ref, as the runner's reasons name it, so a code repo issue (`<name>#N`) is listed once, not again as
    /// waiting. GitHub's side can be a few minutes old (`since`: when it was read): an issue a run has started on
    /// since isn't waiting any more.
    func queue(app: String, issues: [StatusIssue], since: Date) -> [QueuedRun] {
        let taken = Runs.refs(in: queued.flatMap(\.reasons)
                              + all.filter { $0.state == .running || ($0.started ?? .distantPast) >= since }
                                  .flatMap(\.reasons))
        let waiting = issues
            .filter { $0.group == "fixer" && !taken.contains($0.name) }
            .sorted { ($0.inBugsRepo ? 0 : 1, $0.number) < ($1.inBugsRepo ? 0 : 1, $1.number) }
            .map { QueuedRun(app: app, tier: $0.size ?? "large", reasons: ["\($0.name): approved"],
                             issues: $0.inBugsRepo ? [$0.number] : [], state: .nextCheck) }
        return queued + waiting
    }
    /// The latest of them.
    var current: FixerRun? { all.last { $0.state == .running } }
    /// A session's run in that round, or its latest when the round is nil.
    func run(_ session: String, round: Int? = nil) -> FixerRun? {
        all.last { $0.session == session && (round == nil || $0.round == round) }
    }
}

/// The Mac's clocks, as bin/bugflow's asleep reads them for runs.log.
enum MacClock {
    /// How long the Mac has slept since it booted: the clock that counts sleep less the one that doesn't.
    static func asleep() -> TimeInterval? {
        let withSleep = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW), awake = clock_gettime_nsec_np(CLOCK_UPTIME_RAW)
        guard withSleep > 0, awake > 0, withSleep >= awake else { return nil }
        return TimeInterval(withSleep - awake) / 1e9
    }

    /// When the Mac booted: an asleep figure from before it counts from another boot.
    static let boot: Date? = {
        var time = timeval()
        var size = MemoryLayout<timeval>.size
        guard sysctlbyname("kern.boottime", &time, &size, nil, 0) == 0, time.tv_sec > 0 else { return nil }
        return Date(timeIntervalSince1970: TimeInterval(time.tv_sec) + TimeInterval(time.tv_usec) / 1e6)
    }()
}

enum Runs {
    private static let stamp: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return f
    }()
    // `<stamp> start <session> (<tier>: <model>, <effort>): <reasons>`; logs from before per-job sessions have no
    // `(...)` part, so it's optional.
    private static let startLine = try! NSRegularExpression(pattern: #"^(\S+ \S+) start (\S+)(?: \(([^)]*)\))?: (.*)$"#)
    // `<stamp> end   <session> (exit <code>; asleep <seconds>): <summary>`; the asleep part is newer.
    private static let endLine =
        try! NSRegularExpression(pattern: #"^(\S+ \S+) end\s+(\S+) \(exit (-?\d+)(?:; asleep (\d+))?\): (.*)$"#)
    /// The end of a start line's parentheses: `; asleep <seconds>`.
    private static let asleepPart = try! NSRegularExpression(pattern: #"; asleep (\d+)$"#)

    /// The time from one moment to another less the Mac's sleep between them: the difference of their asleep figures,
    /// when there are both and the later isn't smaller (which would be a reboot's).
    static func awake(from start: Date, to end: Date, asleepFrom: TimeInterval?, asleepTo: TimeInterval?) -> TimeInterval {
        var seconds = end.timeIntervalSince(start)
        if let asleepFrom, let asleepTo, asleepTo >= asleepFrom { seconds -= asleepTo - asleepFrom }
        return max(0, seconds)
    }

    /// A start line's parentheses without their asleep part, and that part's figure.
    static func splitAsleep(_ text: String?) -> (settings: String?, asleep: TimeInterval?) {
        guard let text, let m = asleepPart.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let whole = Range(m.range, in: text), let figure = Range(m.range(at: 1), in: text) else { return (text, nil) }
        return (String(text[..<whole.lowerBound]), TimeInterval(text[figure]))
    }

    /// The runs parsed from each state directory's runs.log, kept while the file is unchanged: the menu reads it
    /// every few seconds and the log only grows.
    private static var parsed: [String: (modified: Date, size: Int, runs: [FixerRun])] = [:]

    static func read(app: String, stateDir: String) -> RepoRuns {
        let path = stateDir + "/runs.log"
        guard let attributes = try? FileManager.default.attributesOfItem(atPath: path),
              let modified = attributes[.modificationDate] as? Date,
              let size = (attributes[.size] as? NSNumber)?.intValue else { return RepoRuns() }
        var runs: [FixerRun]
        if let cached = parsed[stateDir], cached.modified == modified, cached.size == size {
            runs = cached.runs
        } else {
            guard let text = try? String(contentsOfFile: path, encoding: .utf8) else { return RepoRuns() }
            runs = parse(text, app: app, stateDir: stateDir)
            parsed[stateDir] = (modified, size, runs)
        }
        let held = lockHeld(stateDir: stateDir)
        let queued = held ? queue(app: app, stateDir: stateDir) : []
        let byLaunchd = held && FileManager.default.fileExists(atPath: stateDir + "/run.lock/launchd")
        // A start with no end is going if the repo's lock is held by a live process and the run holding it started
        // it: the last one, and any other since the lock was taken (the local review and its risk check go side by
        // side, so the review's start is the one before the risk check's); or a live side job's claim names it.
        // Otherwise it was cut short.
        let taken = held ? lockTaken(stateDir: stateDir) : nil
        let claimed = runs.contains { $0.ended == nil } ? claimedSessions(stateDir: stateDir) : []
        var streams: [String: String]?
        for i in runs.indices.reversed() where runs[i].ended == nil {
            let last = i == runs.count - 1
            let side = claimed.contains(runs[i].session)
            guard side || last || (taken != nil && (runs[i].started ?? .distantPast) >= taken!) else { continue }
            // The stream file may show up after the start line does.
            if runs[i].logPath == nil {
                if streams == nil { streams = logPaths(stateDir: stateDir) }
                runs[i].logPath = streams?[runs[i].session]
            }
            runs[i].state = held || side ? .running : .stopped
        }
        for i in runs.indices { runs[i].ranOn = runs[i].logPath.flatMap(streamModel(logPath:)) }
        // A run going now: what it's cost so far. A resumed round's stream has the rounds before it, whose end lines
        // say what they came to.
        for i in runs.indices where runs[i].state == .running {
            guard let log = runs[i].logPath else { continue }
            let before = runs[..<i].last { $0.session == runs[i].session && $0.loggedCost != nil }?.loggedCost
            runs[i].costSoFar = StreamCost.read(logPath: log).soFar(before: before)
        }
        return RepoRuns(all: runs, queued: queued, byLaunchd: byLaunchd)
    }

    /// Each stream's model, once found: it doesn't change.
    private static var streamModels: [String: String] = [:]
    /// Each stream read with no init event in it, and its size then: it's read again only once it has grown (a session
    /// that ended before Claude started never will).
    private static var streamMisses: [String: Int] = [:]

    /// The model a session ran on: its stream's init event's (`{"type":"system","subtype":"init","model":…}`), near the
    /// top. Nil while the stream has none yet, so a session just started gets it on a later read.
    static func streamModel(logPath: String) -> String? {
        if let found = streamModels[logPath] { return found }
        let size = ((try? FileManager.default.attributesOfItem(atPath: logPath))?[.size] as? NSNumber)?.intValue
        if let size, streamMisses[logPath] == size { return nil }
        guard let handle = FileHandle(forReadingAtPath: logPath) else { return nil }
        defer { try? handle.close() }
        guard let data = try? handle.read(upToCount: 65_536) else { return nil }
        // Any line of what was read: bin/bugflow sends stderr into the stream too, so lines may come before it.
        for line in data.split(separator: UInt8(ascii: "\n")) {
            guard let event = (try? JSONSerialization.jsonObject(with: Data(line))) as? [String: Any],
                  event["type"] as? String == "system", event["subtype"] as? String == "init",
                  let model = event["model"] as? String, !model.isEmpty else { continue }
            streamModels[logPath] = model
            streamMisses[logPath] = nil
            return model
        }
        streamMisses[logPath] = size
        return nil
    }

    /// The sessions the run going now has yet to start: run.lock/queue, a `<tier>\t<reasons>` line each (bin/bugflow
    /// run_one), next first.
    static func queue(app: String, stateDir: String) -> [QueuedRun] {
        guard let text = try? String(contentsOfFile: stateDir + "/run.lock/queue", encoding: .utf8) else { return [] }
        return text.split(separator: "\n").compactMap { line in
            let parts = line.split(separator: "\t", maxSplits: 1, omittingEmptySubsequences: false)
            guard parts.count == 2 else { return nil }
            let tier = parts[0].trimmingCharacters(in: .whitespaces)
            let reasons = reasonList(String(parts[1]))
            return QueuedRun(app: app, tier: tier.isEmpty ? nil : tier, reasons: reasons, issues: issues(in: reasons),
                             state: .linedUp)
        }
    }

    /// The reports reasons are about, as the status names them (StatusIssue.name): each reason's ref, and a grouped
    /// fix's others (`<ref>: approved, with <ref>, <ref>`). Unlike issues(in:), a code repo issue's too (`<name>#N`).
    static func refs(in reasons: [String]) -> Set<String> { Set(refList(in: reasons)) }

    /// The same, in the order the reasons name them, each once.
    static func refList(in reasons: [String]) -> [String] {
        var out: [String] = []
        for reason in reasons {
            guard let lead = ref(of: reason) else { continue }
            var found = [lead]
            found += companions(in: reason).compactMap { ref(of: $0 + ":") }
            for ref in found where !out.contains(ref) { out.append(ref) }
        }
        return out
    }

    /// What a grouped fix's reason names after `approved, with`: its others, without the note a resumed session's last
    /// one has after it (`#N: approved, with #M (resumed after bugflow's update)`). None for any other reason.
    private static func companions(in reason: String) -> [String] {
        guard let with = reason.range(of: ": approved, with ") else { return [] }
        return reason[with.upperBound...].prefix { $0 != "(" }.split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespaces) }
    }

    /// The code repo's PRs reasons name (`PR #N`), in the order they name them, each once.
    static func prList(in reasons: [String]) -> [Int] {
        var out: [Int] = []
        for reason in reasons {
            var rest = reason[...]
            while let found = rest.range(of: "PR #") {
                let digits = rest[found.upperBound...].prefix(while: \.isNumber)
                if let number = Int(digits), !out.contains(number) { out.append(number) }
                rest = rest[found.upperBound...]
            }
        }
        return out
    }

    /// The PR each reason names for its report (`<ref>: … PR #N …`), by ref.
    static func prByRef(in reasons: [String]) -> [String: Int] {
        var out: [String: Int] = [:]
        for reason in reasons {
            if let ref = ref(of: reason), let number = prList(in: [reason]).first { out[ref] = number }
        }
        return out
    }

    static func reasonList(_ text: String) -> [String] {
        text.split(separator: ";").map { $0.trimmingCharacters(in: .whitespaces) }
    }

    /// The report a reason is about, as bin/bugflow's cfg.ref names it: what's before its `:` when that's `#N` or
    /// `<code repo's name>#N`. Nil for one that names none (the optimizer's).
    static func ref(of reason: String) -> String? {
        guard let colon = reason.firstIndex(of: ":") else { return nil }
        let ref = reason[..<colon]
        guard let hash = ref.lastIndex(of: "#") else { return nil }
        let number = ref[ref.index(after: hash)...], name = ref[..<hash]
        guard !number.isEmpty, number.allSatisfy(\.isNumber),
              name.allSatisfy({ $0.isLetter || $0.isNumber || "._-".contains($0) }) else { return nil }
        return String(ref)
    }

    /// As bin/bugflow names a run: the issue numbers its reasons start with, and a grouped fix's others
    /// (`#N: approved, with #M, #K`).
    static func issues(in reasons: [String]) -> [Int] {
        Array(Set(reasons.flatMap { reason -> [Int] in
            guard reason.hasPrefix("#") else { return [] }
            let lead = Int(reason.dropFirst().prefix { $0.isNumber })
            let others = companions(in: reason).compactMap { $0.hasPrefix("#") ? Int($0.dropFirst()) : nil }
            return (lead.map { [$0] } ?? []) + others
        })).sorted()
    }

    static func parse(_ text: String, app: String, stateDir: String) -> [FixerRun] {
        let logs = logPaths(stateDir: stateDir)
        var runs: [FixerRun] = []
        for line in text.split(separator: "\n").map(String.init) {
            let whole = NSRange(line.startIndex..., in: line)
            if let m = startLine.firstMatch(in: line, range: whole) {
                let group = { (i: Int) in String(line[Range(m.range(at: i), in: line)!]) }
                let session = group(2)
                let (parens, asleep) = splitAsleep(Range(m.range(at: 3), in: line).map { String(line[$0]) })
                let (tier, model, effort) = settings(parens)
                let reasons = reasonList(group(4))
                let issues = issues(in: reasons)
                let round = runs.filter { $0.session == session }.count
                runs.append(FixerRun(app: app, session: session, round: round, started: stamp.date(from: group(1)),
                                     tier: tier, model: model, effort: effort, reasons: reasons, issues: issues,
                                     logPath: logs[session], state: .stopped, asleepAtStart: asleep))
            } else if let m = endLine.firstMatch(in: line, range: whole) {
                let group = { (i: Int) in String(line[Range(m.range(at: i), in: line)!]) }
                // The session's latest run with no end yet: an earlier round keeps the end it had.
                if let i = runs.lastIndex(where: { $0.session == group(2) && $0.ended == nil }) {
                    runs[i].ended = stamp.date(from: group(1))
                    runs[i].exitCode = Int(group(3))
                    runs[i].summary = group(5)
                    runs[i].asleepAtEnd = Range(m.range(at: 4), in: line).flatMap { TimeInterval(line[$0]) }
                    runs[i].state = .finished
                    // A resumed session's figure is its total so far (Claude's total_cost_usd), so each round's own
                    // cost is what it adds to the last round's; one that went down wasn't a running total.
                    if let total = runs[i].loggedCost {
                        let before = runs[..<i].last { $0.session == group(2) && $0.loggedCost != nil }?.loggedCost
                        runs[i].costValue = before.map { total >= $0 ? total - $0 : total } ?? total
                    }
                }
            }
        }
        return runs
    }

    /// A start line's `<tier>: <model>, <effort>`, any part of which may be missing.
    static func settings(_ text: String?) -> (tier: String?, model: String?, effort: String?) {
        guard let text else { return (nil, nil, nil) }
        let nonEmpty = { (s: Substring?) in s.map { $0.trimmingCharacters(in: .whitespaces) }.flatMap { $0.isEmpty ? nil : $0 } }
        let halves = text.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        let rest = halves.count > 1 ? halves[1].split(separator: ",", maxSplits: 1, omittingEmptySubsequences: false) : []
        return (nonEmpty(halves.first), nonEmpty(rest.first), nonEmpty(rest.count > 1 ? rest[1] : nil))
    }

    static func lockHeld(stateDir: String) -> Bool { alive(pidFile: stateDir + "/run.lock/pid") }

    static func alive(pidFile: String) -> Bool {
        guard let text = try? String(contentsOfFile: pidFile, encoding: .utf8),
              let pid = pid_t(text.trimmingCharacters(in: .whitespacesAndNewlines)) else { return false }
        return kill(pid, 0) == 0 || errno == EPERM
    }

    /// The sessions of the jobs going under a claim on their issue (bin/bugflow's claim): claims/<source>-<issue>/
    /// sessions, a line each, while its pid's process is alive.
    static func claimedSessions(stateDir: String) -> Set<String> {
        let dir = stateDir + "/claims"
        var found = Set<String>()
        for name in (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [] {
            guard alive(pidFile: "\(dir)/\(name)/pid"),
                  let text = try? String(contentsOfFile: "\(dir)/\(name)/sessions", encoding: .utf8) else { continue }
            found.formUnion(text.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty })
        }
        return found
    }

    /// When the run going now took the repo's lock: bin/bugflow run_one writes run.lock/pid once, before any start
    /// line. To the second, as runs.log's stamps are.
    static func lockTaken(stateDir: String) -> Date? {
        guard let attributes = try? FileManager.default.attributesOfItem(atPath: stateDir + "/run.lock/pid"),
              let modified = attributes[.modificationDate] as? Date else { return nil }
        return Date(timeIntervalSince1970: modified.timeIntervalSince1970.rounded(.down))
    }

    /// Each session's stream, runs/<time>-<session>.jsonl, by session: a resumed round goes on in the same file.
    static func logPaths(stateDir: String) -> [String: String] {
        let dir = stateDir + "/runs"
        var found: [String: String] = [:]
        for name in (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [] where name.hasSuffix(".jsonl") {
            // <yyyymmdd>-<hhmmss>-<session>: the session (a UUID) has dashes of its own.
            let parts = name.dropLast(".jsonl".count).split(separator: "-", maxSplits: 2)
            guard parts.count == 3 else { continue }
            found[String(parts[2])] = dir + "/" + name
        }
        return found
    }

    /// The prompt a run started with: bin/bugflow saves it beside the stream as <time>-<session>.prompt.txt. Runs from
    /// before it did have it only in Claude's own transcript of the session, so that's the fallback.
    static func prompt(logPath: String, session: String, projectsDir: String = NSHomeDirectory() + "/.claude/projects")
        -> String? {
        let saved = String(logPath.dropLast(logPath.hasSuffix(".jsonl") ? 6 : 0)) + ".prompt.txt"
        if let text = try? String(contentsOfFile: saved, encoding: .utf8) {
            return text.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return transcriptPrompt(session: session, projectsDir: projectsDir)
    }

    /// The first user message in ~/.claude/projects/<project>/<session>.jsonl.
    static func transcriptPrompt(session: String, projectsDir: String) -> String? {
        let fm = FileManager.default
        guard let path = (try? fm.contentsOfDirectory(atPath: projectsDir))?
            .lazy.map({ "\(projectsDir)/\($0)/\(session).jsonl" }).first(where: { fm.fileExists(atPath: $0) }),
              let handle = FileHandle(forReadingAtPath: path) else { return nil }
        defer { try? handle.close() }
        // It's near the top; the rest of a long session needn't be read.
        guard let data = try? handle.read(upToCount: 4_194_304) else { return nil }
        for line in data.split(separator: UInt8(ascii: "\n")) {
            guard let event = (try? JSONSerialization.jsonObject(with: Data(line))) as? [String: Any],
                  event["type"] as? String == "user",
                  let message = event["message"] as? [String: Any] else { continue }
            let text: String
            if let s = message["content"] as? String {
                text = s
            } else if let parts = message["content"] as? [[String: Any]] {
                text = parts.compactMap { $0["type"] as? String == "text" ? $0["text"] as? String : nil }
                    .joined(separator: "\n")
            } else {
                continue
            }
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { return trimmed }
        }
        return nil
    }

    /// What the run is doing now: its latest tool call or message, from the end of its stream.
    static func activity(logPath: String) -> String? {
        guard let handle = FileHandle(forReadingAtPath: logPath) else { return nil }
        defer { try? handle.close() }
        let size = (try? handle.seekToEnd()) ?? 0
        try? handle.seek(toOffset: size > 262_144 ? size - 262_144 : 0)
        guard let data = try? handle.readToEnd() else { return nil }
        for line in data.split(separator: UInt8(ascii: "\n")).reversed() {
            let entries = StreamParser.entries(from: Data(line))
            if let entry = entries.last(where: { ($0.kind == .tool || $0.kind == .text) && !$0.title.isEmpty }) {
                return entry.kind == .tool ? entry.title : entry.title.split(separator: "\n").first.map(String.init)
            }
        }
        return nil
    }
}
