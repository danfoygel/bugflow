import Foundation

// What `bugflow status --json` prints: one entry per registered checkout (runner/bugflow.py status_json).

struct StatusGroup: Codable, Hashable {
    let key: String
    let label: String
    let owner: Bool
}

struct StatusIssue: Codable, Hashable, Identifiable {
    let number: Int
    let title: String
    let url: String
    let group: String
    let pr: Int?
    /// Triage's size of an approved issue, small or large (the fixer's model and budget follow it).
    let size: String?
    /// How the status names it: #N, or <code repo's name>#N for one of the code repo's own issues when bugflow.json's
    /// code_issues makes them bug reports too (none from a bugflow before that: #N).
    var ref: String? = nil
    /// Its URL: two sources can each have an issue N.
    var id: String { url }
    var name: String { ref ?? "#\(number)" }
    /// In the bug repository, whose issues the runner's reasons and runs.log name #N (a code repo issue's are
    /// <name>#N, so the runs list no number for it).
    var inBugsRepo: Bool { name == "#\(number)" }
}

struct StatusPR: Codable, Hashable, Identifiable {
    let number: Int
    let title: String
    let url: String
    let group: String
    let note: String
    let issue: Int?
    var id: Int { number }
}

struct RepoStatus: Codable, Identifiable {
    let checkout: String
    let app: String?
    let codeRepo: String?
    let bugsRepo: String?
    let bugLabel: String?
    let ownerName: String?
    let error: String?
    let stateDir: String?
    let issueGroups: [StatusGroup]?
    let prGroups: [StatusGroup]?
    let issues: [StatusIssue]?
    let prs: [StatusPR]?
    /// The menu's list: each bug report and PR as its steps (runner/bugflow.py items), newest first. Nil from a
    /// bugflow from before it said.
    var items: [StatusItem]? = nil
    /// For bugflow's own repo: the bugflow running on this Mac, and which listed changes it has (nil for any other
    /// repo, or from a bugflow from before it said).
    var running: RunningBugflow? = nil
    /// Whether the optimizer is on for this repo (bugflow.json's optimize isn't false). Nil from a bugflow from before
    /// it said, or for a repo that couldn't be read.
    var optimizes: Bool? = nil
    /// When its latest PR merged in the last few days (runner/bugflow.py latest_merge), and when it was registered
    /// (registered_at), as ISO times: either keeps a quiet repo in the menu for a while (shown). Nil when it has none,
    /// or from a bugflow from before it said.
    var lastMerged: String? = nil
    var registered: String? = nil
    /// When GitHub's GraphQL limit resets (epoch seconds), while it's used up and kept this repo from being read: the
    /// rest is what was last read of it, or an `error` when nothing was.
    var limitedUntil: Int? = nil

    var id: String { checkout }
    var name: String { app ?? (checkout as NSString).lastPathComponent }
    var allIssues: [StatusIssue] { issues ?? [] }
    var allPRs: [StatusPR] { prs ?? [] }

    /// The items waiting on the owner (a step of theirs is red), in the menu's order, with `fixing` the issues a
    /// fixer run is on now, by ref (none of those waits on the owner: StatusItem.shown). Their links are the pages to
    /// open.
    func forOwner(fixing: Set<String>) -> [StatusItem] { (items ?? []).filter { $0.shown(fixing: fixing).needsYou } }

    func issueGroup(_ key: String) -> StatusGroup? { issueGroups?.first { $0.key == key } }
    func prGroup(_ key: String) -> StatusGroup? { prGroups?.first { $0.key == key } }

    var bugsURL: URL? {
        guard let repo = bugsRepo else { return nil }
        var url = "https://github.com/\(repo)/issues"
        if let label = bugLabel, let quoted = "label:\"\(label)\" is:open".addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            url += "?q=\(quoted)"
        }
        return URL(string: url)
    }
    var pullsURL: URL? { codeRepo.flatMap { URL(string: "https://github.com/\($0)/pulls") } }

    /// An issue's page by its ref as the runner names it: the status's URL when it lists the issue, else #N in the
    /// bug repository, <code repo's name>#N in the code repo.
    func issueURL(_ ref: String) -> URL? {
        if let url = allIssues.first(where: { $0.name == ref })?.url
            ?? items?.first(where: { !$0.isPR && $0.name == ref })?.url {
            return URL(string: url)
        }
        guard let hash = ref.lastIndex(of: "#"), let number = Int(ref[ref.index(after: hash)...]) else { return nil }
        guard let repo = ref.hasPrefix("#") ? bugsRepo : codeRepo else { return nil }
        return URL(string: "https://github.com/\(repo)/issues/\(number)")
    }

    /// A PR's page in the code repo.
    func prURL(_ number: Int) -> URL? { codeRepo.flatMap { URL(string: "https://github.com/\($0)/pull/\(number)") } }

    /// The fix PR the status lists for an issue, by its ref.
    func pr(for ref: String) -> Int? {
        allIssues.first(where: { $0.name == ref })?.pr ?? items?.first(where: { !$0.isPR && $0.name == ref })?.pr
    }
}

/// The bugflow running on this Mac (runner/bugflow.py running_state): the checkout launchd's jobs run, which the
/// menubar app is built from too, at its HEAD, and which of the listed changes' merge commits that has.
struct RunningBugflow: Codable, Hashable {
    let checkout: String
    let commit: String
    let contains: [String]
    /// Where its own update stands while it lacks a change (runner/bugflow.py update_state); nil from an older runner.
    var update: String? = nil

    var short: String { String(commit.prefix(7)) }
}

/// Where bugflow is on this Mac: the checkout this app was built from (Info.plist `BugflowBin`, the version whose
/// `status --json` it reads), else the installed launchd job's; the state directory is the launchd job's.
enum Setup {
    static let launchPlist = NSString(string: "~/Library/LaunchAgents/bugflow.runner.plist").expandingTildeInPath

    private static var job: [String: Any]? {
        guard let data = FileManager.default.contents(atPath: launchPlist) else { return nil }
        return (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any]
    }

    static var bugflowBin: String? {
        let installed = (job?["ProgramArguments"] as? [String])?.first { $0.hasSuffix("/bin/bugflow") }
        let built = Bundle.main.object(forInfoDictionaryKey: "BugflowBin") as? String
        return [built, installed].compactMap { $0 }.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    static var home: String {
        let env = job?["EnvironmentVariables"] as? [String: String]
        return env?["BUGFLOW_HOME"] ?? NSString(string: "~/.claude/bugflow").expandingTildeInPath
    }
}

enum Shell {
    /// Runs a command off the main thread: (exit status, stdout, stderr).
    static func run(_ path: String, _ args: [String], env: [String: String] = [:]) async -> (Int32, Data, String) {
        await withCheckedContinuation { done in
            DispatchQueue.global(qos: .utility).async {
                let process = Process()
                process.executableURL = URL(fileURLWithPath: path)
                process.arguments = args
                process.environment = ProcessInfo.processInfo.environment.merging(env) { $1 }
                let out = Pipe(), err = Pipe()
                process.standardOutput = out
                process.standardError = err
                process.standardInput = FileHandle.nullDevice
                do { try process.run() } catch {
                    done.resume(returning: (-1, Data(), error.localizedDescription))
                    return
                }
                // Read before waiting, so a big output can't fill the pipe and stall the process.
                let stdout = out.fileHandleForReading.readDataToEndOfFile()
                let stderr = err.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                done.resume(returning: (process.terminationStatus, stdout, String(decoding: stderr, as: UTF8.self)))
            }
        }
    }
}
