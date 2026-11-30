import Foundation

/// Everything the menu shows: GitHub's side from `bugflow status --json` every few minutes (it asks GitHub, no
/// tokens spent), the fixer's runs from the state directory every few seconds (local files only).
@MainActor
final class Store: ObservableObject {
    @Published private(set) var repos: [RepoStatus] = []
    @Published private(set) var runs: [String: RepoRuns] = [:]  // by checkout
    @Published private(set) var activity: [String: String] = [:]  // by session
    @Published private(set) var refreshed: Date?
    @Published private(set) var refreshing = false
    @Published private(set) var problem: String?

    static let githubEvery: UInt64 = 180
    private var started = false

    var waitingOnOwner: Int { repos.reduce(0) { $0 + $1.waitingOnOwner } }
    var running: [FixerRun] { repos.compactMap { runs[$0.checkout]?.current } }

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
                try? await Task.sleep(nanoseconds: 3_000_000_000)
            }
        }
    }

    func refresh() async {
        guard !refreshing else { return }
        guard let bin = Setup.bugflowBin else {
            problem = "Can't find bin/bugflow: run `bin/bugflow install`, or rebuild the app with menubar/build.sh."
            return
        }
        refreshing = true
        defer { refreshing = false }
        let (status, out, err) = await Shell.run("/bin/bash", [bin, "status", "--json"], env: ["BUGFLOW_HOME": Setup.home])
        guard status == 0 else {
            problem = "bugflow status failed: " + (err.split(separator: "\n").last.map(String.init) ?? "exit \(status)")
            return
        }
        do {
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            repos = try decoder.decode([RepoStatus].self, from: out)
            problem = nil
            refreshed = Date()
            pollRuns()
        } catch {
            problem = "Couldn't read bugflow's status: \(error.localizedDescription)"
        }
    }

    func pollRuns() {
        var found: [String: RepoRuns] = [:]
        var doing: [String: String] = [:]
        for repo in repos {
            guard let dir = repo.stateDir else { continue }
            let read = Runs.read(app: repo.name, stateDir: dir)
            found[repo.checkout] = read
            if let run = read.current, let log = run.logPath, let now = Runs.activity(logPath: log) {
                doing[run.session] = now
            }
        }
        // A run that just ended changed the labels and PRs: ask GitHub again.
        let wasRunning = Set(running.map(\.session))
        let stillRunning = Set(found.values.compactMap(\.current?.session))
        if !wasRunning.subtracting(stillRunning).isEmpty {
            Task { await refresh() }
        }
        if found != runs { runs = found }
        if doing != activity { activity = doing }
    }

    func title(of issue: Int, in checkout: String) -> String? {
        repos.first { $0.checkout == checkout }?.allIssues.first { $0.number == issue }?.title
    }
}
