import Foundation

/// Everything the menu shows: GitHub's side from `bugflow status --json` every few minutes (it asks GitHub, no
/// tokens spent), the fixer's runs from the state directory every few seconds (local files only).
@MainActor
final class Store: ObservableObject {
    @Published private(set) var repos: [RepoStatus] = []
    @Published private(set) var runs: [String: RepoRuns] = [:]  // by checkout
    @Published private(set) var activity: [String: String] = [:]  // by session
    /// The owner's Claude sessions open in the desktop app, by checkout, read with the runs.
    @Published private(set) var sessions: [String: [ClaudeSession]] = [:]
    private let sessionPRs = SessionPRs()
    /// Each repo's last 30 days, by checkout, kept from one drawing to the next: worked out again only for a repo whose
    /// GitHub side changed or that had a run end, or on a new day (updateStats).
    @Published private(set) var stats: [String: ProjectStats] = [:]
    private var githubStats: [String: GitHubStats] = [:]
    /// What each of `stats` was worked out from.
    private var statsInputs: [String: StatsInputs] = [:]
    private struct StatsInputs: Equatable {
        let github: GitHubStats
        let ended: Int
        let day: Date
    }
    /// `bugflow stats`' last output: the same again needn't be decoded.
    private var statsRead: Data?
    private var statsReading: Task<Void, Never>?
    @Published private(set) var refreshed: Date?
    @Published private(set) var refreshing = false
    @Published private(set) var problem: String?
    /// The apps registered for development builds, from `bugflow apps status --json` (local: the last fetch of main
    /// and what the updates last saw on each device), on GitHub's schedule.
    @Published private(set) var apps: [AppStatus] = []
    @Published private(set) var appsProblem: String?
    /// A run ended while a refresh was asking GitHub: that refresh may have read the run's issue before its last
    /// labels and comments and its PR after it (a fix PR listed alone, as the owner's), so it reads again when done.
    private var refreshAgain = false
    private var refreshingApps = false
    /// Asked for while a refresh was running: it reads again when done, so what it read before doesn't stand.
    private var refreshAppsAgain = false
    /// Devices getting main now over their hold (`installMain`), as Store.key(app, device).
    @Published private(set) var installing: Set<String> = []
    /// Devices an install (the updates', or by hand) is putting a build on right now, as Store.key: read with the runs,
    /// from the install lock (runner/apps.py install). Their lights blink.
    @Published private(set) var installingNow: Set<String> = []
    /// Why the last Install now failed. Its own value, since a refresh clears appsProblem and an install can take an
    /// hour: it stays until dismissed or the next install.
    @Published var installProblem: String?
    /// Sessions `bugflow open` is opening in the desktop app now.
    @Published private(set) var opening: Set<String> = []
    /// When the owner paused launchd's fixer runs, the app updates, or the optimizer (`bugflow pause`: fixer.paused,
    /// apps.paused, optimizer.paused in the state directory), read with the runs. Set by pollRuns; Snapshot sets them to
    /// draw the paused menu.
    @Published var fixerPaused: Date?
    @Published var installsPaused: Date?
    @Published var optimizerPaused: Date?
    /// What `bugflow pause|resume` is changing now.
    @Published private(set) var pausing: Set<Pausable> = []
    /// The runs holding fixer sessions back because the Mac's memory pressure is up (bin/bugflow memory_hold), and how
    /// its memory stands while there are any (nil otherwise), read with the runs: the menubar icon's red dot and the
    /// warning at the top of the menu. Snapshot sets them to draw the warning.
    @Published var memoryHolds: [MemoryHold] = []
    @Published var memory: MemoryInfo?

    /// Work with the lid closed (`bugflow lid`), read with the runs: nil on a Mac without a lid, or before the first look.
    /// Snapshot sets it to draw the button's states.
    @Published var lid: LidWork?
    /// `bugflow lid` is changing it now (it may be waiting for the owner's password).
    @Published private(set) var changingLid = false
    /// Set while Claude can't log in, so no fixer session can run (bin/bugflow login_down), read with the runs: the
    /// menubar icon's red dot and the warning at the top of the menu. Snapshot sets it to draw the warning.
    @Published var loginFailure: LoginFailure?
    /// Set while the fixer's own token isn't in the keychain (bin/bugflow token_check): a milder warning, with no dot.
    @Published var missingToken: MissingToken?

    static let githubEvery: UInt64 = 180
    private var started = false

    var waitingOnOwner: Int { repos.reduce(0) { $0 + $1.forOwner(fixing: fixing(in: $1.checkout)).count } }
    /// When GitHub's GraphQL limit resets, while it keeps repos from being read: one message at the top of the menu,
    /// over what was last read of each.
    var limitedUntil: Date? {
        repos.compactMap(\.limitedUntil).max().map { Date(timeIntervalSince1970: TimeInterval($0)) }
    }
    var running: [FixerRun] { repos.flatMap { runs[$0.checkout]?.running ?? [] } }
    /// The repos the menu has a section for (RepoStatus.shown): not those with nothing open and no recent fixer run.
    var shownRepos: [RepoStatus] {
        repos.filter { $0.shown(apps: apps, runs: runs[$0.checkout], sessions: sessions[$0.checkout] ?? []) }
    }
    /// Whether any app has a device that needs an update: the menubar icon shows an orange dot.
    var devicesBehind: Bool { apps.contains(where: \.needsAttention) }
    /// The menubar icon's dot: red while Claude can't log in or memory pressure holds fixer sessions back, orange while
    /// a device needs an update, none otherwise.
    var iconDot: MenuIcon.Dot? {
        loginFailure != nil ? .login : !memoryHolds.isEmpty ? .memory : devicesBehind ? .devices : nil
    }

    func start() {
        guard !started else { return }
        started = true
        Task {
            while true {
                await refresh()
                try? await Task.sleep(nanoseconds: Self.githubEvery * 1_000_000_000)
            }
        }
        Task {
            while true {
                pollRuns()
                await pollLid()
                try? await Task.sleep(nanoseconds: 3_000_000_000)
            }
        }
    }

    /// The menu opened: asks GitHub again, so it doesn't show a PR as it was minutes ago (a push since, its checks
    /// running again): a repo with an open PR is always read. Not in --snapshot, which never start()s: its drawings keep the data they were given.
    func menuOpened() {
        guard started else { return }
        refreshAndWake()
    }

    /// A refresh the owner made (the menu opened, or its button, which reads every repo in `full`): asks GitHub again, and has the fixer check now too
    /// rather than when it's next due, so a 👍 just given isn't left waiting. Not the refreshes on a timer or after a
    /// run, which would only add checks.
    func refreshAndWake(full: Bool = false) {
        Task { await refresh(full: full) }
        Task { await wakeFixer() }
    }

    /// `bugflow wake`: nothing while the fixer is paused. A failure isn't shown: the fixer's own checks go on.
    private func wakeFixer() async {
        guard let bin = Setup.bugflowBin else { return }
        _ = await Shell.run("/bin/bash", [bin, "wake"], env: ["BUGFLOW_HOME": Setup.home])
    }

    /// Asks GitHub (`bugflow status --json`) and, unless `apps` is false, the app updates (in the background). Asked
    /// while a refresh is running, it leaves it to that one; with `again` (a run just ended), that one reads again when
    /// it's done, since what it's reading may be from before the run's last changes.
    /// It leaves out the repos nothing changed in (`status --json --timed`), so it spends little of GitHub's rate limit;
    /// with `full` (the menu's button) it reads them all.
    func refresh(apps: Bool = true, again: Bool = false, full: Bool = false) async {
        guard !refreshing else {
            if again { refreshAgain = true }
            return
        }
        guard let bin = Setup.bugflowBin else {
            problem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        refreshing = true
        defer { refreshing = false }
        // On its own: the first time, it reads a month of GitHub, which the status needn't wait for.
        Task { await refreshStats() }
        repeat {
            refreshAgain = false
            await readStatus(bin, apps: apps, full: full)
        } while refreshAgain
    }

    /// Reads the repos' last 30 days (`bugflow stats`, which asks GitHub only when what it keeps is 10 minutes old).
    /// When it fails, the figures stay as they were: they're beside the status, not part of it.
    /// Asked for while it's reading, it waits for that read.
    func refreshStats() async {
        if let statsReading { return await statsReading.value }
        guard let bin = Setup.bugflowBin else { return }
        let reading = Task { await readStats(bin) }
        statsReading = reading
        await reading.value
        statsReading = nil
    }

    private func readStats(_ bin: String) async {
        let (status, out, _) = await Shell.run("/bin/bash", [bin, "stats"], env: ["BUGFLOW_HOME": Setup.home])
        guard status == 0, out != statsRead, let found = try? GitHubStats.decode(out) else { return }
        statsRead = out
        // One that couldn't be read this time keeps what it had.
        githubStats.merge(found) { $1 }
        updateStats()
    }

    /// Works out the figures of each repo whose inputs changed. A run going now doesn't count until it ends, so a
    /// session's stream growing changes nothing here.
    private func updateStats() {
        let day = Calendar.current.startOfDay(for: Date())
        for (checkout, runs) in runs {
            guard let github = githubStats[checkout] else { continue }
            let inputs = StatsInputs(github: github, ended: runs.all.filter { $0.ended != nil }.count, day: day)
            guard statsInputs[checkout] != inputs else { continue }
            statsInputs[checkout] = inputs
            let found = ProjectStats.of(github, runs: runs.all)
            if stats[checkout] != found { stats[checkout] = found }
        }
    }

    private func readStatus(_ bin: String, apps: Bool, full: Bool) async {
        // Alongside the status, since the devices are local and don't need GitHub (so a failed status doesn't stop them
        // either); and again after it, when it lists other fixes than the ones they were asked about, so they say which
        // devices have each fix that's merged. Not alongside the first: no fix is listed yet, so its answer would cover
        // none, and every fix the status then lists would show as checking until the next one. Only after it, failed
        // or not.
        let asked = fixCommits
        let alongside = apps && !repos.isEmpty
        if alongside { Task { await refreshApps() } }
        defer { if apps && (!alongside || fixCommits != asked) { Task { await refreshApps() } } }
        // "Updated" counts from when it began asking: a status of several repos takes a while, and the first repo's
        // answer is as old as the asking, not the last one's.
        let began = Date()
        let (status, out, err) = await Shell.run("/bin/bash", [bin, "status", "--json"] + (full ? [] : ["--timed"]),
                                                  env: ["BUGFLOW_HOME": Setup.home])
        guard status == 0 else {
            problem = "bugflow status failed: " + (err.split(separator: "\n").last.map(String.init) ?? "exit \(status)")
            return
        }
        do {
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            repos = try decoder.decode([RepoStatus].self, from: out)
            problem = nil
            refreshed = began
            pollRuns()
        } catch {
            problem = "Couldn't read bugflow's status: \(error.localizedDescription)"
        }
    }

    /// The merge commits of the fixes still listed, for the app updates to say which devices have them.
    var fixCommits: [String] {
        Array(Set(repos.flatMap { ($0.items ?? []).compactMap(\.fixed?.commit) })).sorted()
    }

    func refreshApps() async {
        guard let bin = Setup.bugflowBin else { return }
        guard !refreshingApps else {
            refreshAppsAgain = true
            return
        }
        refreshingApps = true
        defer { refreshingApps = false }
        repeat {
            refreshAppsAgain = false
            await readApps(bin)
        } while refreshAppsAgain
    }

    private func readApps(_ bin: String) async {
        let commits = fixCommits
        let asked = Date()
        let (status, out, err) = await Shell.run("/bin/bash", [bin, "apps", "status", "--json"]
                                                 + (commits.isEmpty ? [] : ["--contains"] + commits),
                                                 env: ["BUGFLOW_HOME": Setup.home])
        guard status == 0 else {
            appsProblem = "bugflow apps status failed: " + (err.split(separator: "\n").last.map(String.init) ?? "exit \(status)")
            return
        }
        do {
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            apps = try decoder.decode([AppStatus].self, from: out).map {
                var app = $0
                app.asked = Set(commits)
                app.read = asked
                return app
            }
            appsProblem = nil
        } catch {
            appsProblem = "Couldn't read bugflow's app status: \(error.localizedDescription)"
        }
    }

    nonisolated static func key(_ app: AppStatus, _ device: AppDevice) -> String { key(repo: app.repo, device: device.name) }
    nonisolated static func key(repo: String, device: String) -> String { "\(repo)\n\(device)" }

    /// The install lock's `installing` file: the app's repo and the devices still being installed on, as Store.key;
    /// empty with no install going (or its holder dead, its lock left behind).
    nonisolated static func installingNow(home: String) -> Set<String> {
        let lock = home + "/install.lock"
        guard let pid = (try? String(contentsOfFile: lock + "/pid", encoding: .utf8))
                .flatMap({ pid_t($0.trimmingCharacters(in: .whitespacesAndNewlines)) }),
              kill(pid, 0) == 0 || errno == EPERM,
              let data = FileManager.default.contents(atPath: lock + "/installing"),
              let now = try? JSONDecoder().decode(InstallingNow.self, from: data) else { return [] }
        return Set(now.devices.map { key(repo: now.repo, device: $0) })
    }

    /// Whether a device is getting a build: from this app's Install now (which may still be building it or waiting for
    /// its turn), or from any install going now. The second also covers an Install now from before this app was
    /// relaunched, which goes on without it.
    func isInstalling(_ app: AppStatus, on device: AppDevice) -> Bool {
        let key = Self.key(app, device)
        return installing.contains(key) || installingNow.contains(key)
    }

    private struct InstallingNow: Decodable {
        let repo: String
        let devices: [String]
    }

    /// Overrides a device's hold: `bugflow apps release <device> --install`, which gives it back to the updates and
    /// puts main on it now (building it first if need be, and waiting for a pass of the updates to finish).
    func installMain(_ app: AppStatus, on device: AppDevice) async {
        guard let bin = Setup.bugflowBin else {
            installProblem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        let key = Self.key(app, device)
        guard !installing.contains(key) else { return }
        installProblem = nil
        installing.insert(key)
        defer { installing.remove(key) }
        let (status, out, err) = await Shell.run("/bin/bash",
                                                 [bin, "apps", "release", device.name, "--app", app.checkout, "--install"],
                                                 env: ["BUGFLOW_HOME": Setup.home])
        await refreshApps()
        if status != 0 {
            // A refusal is on stderr ("bugflow: …"); a device that didn't take it, on stdout ("  dan  NOT installed: …").
            let lines = (err + "\n" + String(decoding: out, as: UTF8.self)).split(separator: "\n")
                .map { $0.trimmingCharacters(in: .whitespaces) }
            let why = lines.first { $0.hasPrefix("bugflow: ") }.map { String($0.dropFirst(9)) }
                ?? lines.first { $0.contains("NOT installed") }
                ?? "exit \(status)"
            installProblem = "\(app.name) on \(device.name): main wasn't installed: \(why)"
        }
    }

    /// Whether the menu offers Pause optimizer: a repo has the optimizer on (one from a bugflow from before it said
    /// counts as on), or it's paused.
    var optimizerShown: Bool { Self.optimizerShown(repos: repos, paused: optimizerPaused != nil) }

    nonisolated static func optimizerShown(repos: [RepoStatus], paused: Bool) -> Bool {
        paused || repos.contains { $0.optimizes ?? ($0.error == nil) }
    }

    func paused(_ what: Pausable) -> Date? {
        switch what {
        case .fixer: return fixerPaused
        case .installs: return installsPaused
        case .optimizer: return optimizerPaused
        }
    }

    /// How many are going now, for its Pause button: the fixer's sessions (side jobs and runs by hand too), the
    /// devices getting a build, or the optimizer's sessions.
    func going(_ what: Pausable) -> Int {
        switch what {
        case .fixer, .optimizer: return Self.sessions(of: what, in: running)
        case .installs: return installing.union(installingNow).count
        }
    }

    /// The optimizer's sessions are in the same runs.log as the fixer's: each counts only as its own.
    nonisolated static func sessions(of what: Pausable, in running: [FixerRun]) -> Int {
        running.filter { $0.steps.contains(.optimize) == (what == .optimizer) }.count
    }

    /// Pauses or resumes launchd's fixer runs, app updates or the optimizer: `bugflow pause|resume
    /// <fixer|installs|optimizer>`. A session or install going finishes either way.
    func setPaused(_ what: Pausable, _ on: Bool) async {
        guard let bin = Setup.bugflowBin else {
            problem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        guard !pausing.contains(what) else { return }
        pausing.insert(what)
        defer { pausing.remove(what) }
        let (status, _, err) = await Shell.run("/bin/bash", [bin, on ? "pause" : "resume", what.rawValue],
                                               env: ["BUGFLOW_HOME": Setup.home])
        if status != 0 {
            problem = err.split(separator: "\n").last.map(String.init) ?? "bugflow \(on ? "pause" : "resume") failed (exit \(status))"
        }
        pollRuns()
    }

    func pollLid() async {
        guard let bin = Setup.bugflowBin else { return }
        let now = await LidWork.read(home: Setup.home, bin: bin)
        if now != lid { lid = now }
    }

    /// The lid button: `bugflow lid pause` when it's on, `bugflow lid on` otherwise (which asks for the owner's password
    /// in macOS's own dialog when it has the helper to install; 130 when they cancelled that).
    func toggleLid() async {
        guard let bin = Setup.bugflowBin, let lid, !changingLid else { return }
        changingLid = true
        defer { changingLid = false }
        let (status, _, err) = await Shell.run("/bin/bash", [bin, "lid", lid.click], env: ["BUGFLOW_HOME": Setup.home])
        if status != 0 && status != 130 {
            problem = err.split(separator: "\n").last.map(String.init) ?? "bugflow lid \(lid.click) failed (exit \(status))"
        }
        await pollLid()
    }

    func pollRuns() {
        let fixer = Pausable.fixer.since(home: Setup.home), installs = Pausable.installs.since(home: Setup.home)
        let optimizer = Pausable.optimizer.since(home: Setup.home)
        if fixer != fixerPaused { fixerPaused = fixer }
        if installs != installsPaused { installsPaused = installs }
        if optimizer != optimizerPaused { optimizerPaused = optimizer }
        let login = LoginFailure.read(home: Setup.home)
        if login != loginFailure { loginFailure = login }
        let token = MissingToken.read(home: Setup.home)
        if token != missingToken { missingToken = token }
        let holds = MemoryHold.read(home: Setup.home)
        if holds != memoryHolds { memoryHolds = holds }
        let info = holds.isEmpty ? nil : MemoryInfo.read()
        if info != memory { memory = info }
        let now = Self.installingNow(home: Setup.home)
        if now != installingNow {
            // One finished: its device has the build now (or didn't take it), so ask the updates where it stands.
            if !installingNow.subtracting(now).isEmpty { Task { await refreshApps() } }
            installingNow = now
        }
        let open = ClaudeSession.byCheckout(sessionPRs.fill(ClaudeSession.read()), checkouts: repos.map(\.checkout))
        if open != sessions { sessions = open }
        var found: [String: RepoRuns] = [:]
        var doing: [String: String] = [:]
        for repo in repos {
            guard let dir = repo.stateDir else { continue }
            let read = Runs.read(app: repo.name, stateDir: dir)
            found[repo.checkout] = read
            for run in read.running {
                if let log = run.logPath, let now = Runs.activity(logPath: log) { doing[run.session] = now }
            }
        }
        // A run that just ended changed the labels and PRs: ask GitHub again.
        let wasRunning = Set(running.map(\.session))
        let stillRunning = Set(found.values.flatMap(\.running).map(\.session))
        if !wasRunning.subtracting(stillRunning).isEmpty {
            Task { await refresh(again: true) }
        }
        if found != runs { runs = found }
        updateStats()
        if doing != activity { activity = doing }
    }

    /// A run's session in the Claude desktop app, to read or continue: `bugflow open`, which starts it from the
    /// checkout it ran in.
    func openInDesktop(_ run: FixerRun, checkout: String) async {
        guard let bin = Setup.bugflowBin else {
            problem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        guard !opening.contains(run.session) else { return }
        opening.insert(run.session)
        defer { opening.remove(run.session) }
        let (status, _, err) = await Shell.run("/bin/bash", [bin, "open", checkout, run.session],
                                               env: ["BUGFLOW_HOME": Setup.home])
        if status != 0 {
            problem = err.split(separator: "\n").last.map(String.init) ?? "bugflow open failed (exit \(status))"
        }
    }

    func title(of issue: Int, in checkout: String) -> String? {
        repos.first { $0.checkout == checkout }?.allIssues.first { $0.inBugsRepo && $0.number == issue }?.title
    }

    /// An issue's title by its ref as the runner names it (#N, or <code repo's name>#N), when the status lists it.
    func title(of ref: String, in checkout: String) -> String? {
        repos.first { $0.checkout == checkout }?.allIssues.first { $0.name == ref }?.title
    }

    /// The bug reports (by ref) the sessions going in a checkout are on: the run's, and side jobs' beside it, each
    /// with the others in its box (StatusItem.fixing).
    func fixing(in checkout: String) -> Set<String> {
        StatusItem.fixing(items(in: checkout), running: runs[checkout]?.running ?? [])
    }

    /// The latest session going now in a repo that's working on this item: a bug report it named, or one in a box
    /// with it (StatusItem.run).
    func run(for item: StatusItem, in checkout: String) -> FixerRun? {
        StatusItem.run(for: item, in: items(in: checkout), running: runs[checkout]?.running ?? [])
    }

    private func items(in checkout: String) -> [StatusItem] {
        repos.first { $0.checkout == checkout }?.items ?? []
    }
}

/// What `bugflow pause` stops: launchd's fixer runs, the app updates, or the optimizer. The raw value is the argument
/// it takes.
enum Pausable: String, CaseIterable {
    case fixer, installs, optimizer

    /// Its file in the state directory (bin/bugflow FIXER_PAUSED, APPS_PAUSED, OPTIMIZER_PAUSED).
    var file: String {
        switch self {
        case .fixer: return "fixer.paused"
        case .installs: return "apps.paused"
        case .optimizer: return "optimizer.paused"
        }
    }

    /// Its Pause button's text: "Pause 3 fixers" with some going now, "Pause fixer" with none.
    func pauseTitle(going: Int) -> String {
        guard going > 0 else { return "Pause \(rawValue)" }
        let one = self == .installs ? "install" : rawValue
        return "Pause \(going) \(one)\(going == 1 ? "" : "s")"
    }

    /// When it was paused (the file's time), or nil while it isn't.
    func since(home: String) -> Date? {
        (try? FileManager.default.attributesOfItem(atPath: home + "/" + file))?[.modificationDate] as? Date
    }
}
