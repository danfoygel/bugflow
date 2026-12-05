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

    var id: String { checkout }
    var name: String { app ?? (checkout as NSString).lastPathComponent }
    var allIssues: [StatusIssue] { issues ?? [] }
    var allPRs: [StatusPR] { prs ?? [] }

    private var ownerKeys: (issues: Set<String>, prs: Set<String>) {
        (Set((issueGroups ?? []).filter(\.owner).map(\.key)), Set((prGroups ?? []).filter(\.owner).map(\.key)))
    }
    var issuesForOwner: [StatusIssue] { allIssues.filter { ownerKeys.issues.contains($0.group) } }
    var prsForOwner: [StatusPR] { allPRs.filter { ownerKeys.prs.contains($0.group) } }
    var waitingOnOwner: Int { issuesForOwner.count + prsForOwner.count }
    /// The pages of everything waiting on the owner, in the menu's order: issues, then PRs.
    var ownerURLs: [String] { issuesForOwner.map(\.url) + prsForOwner.map(\.url) }

    /// Who the groups that aren't the owner's wait on, by group key (runner/bugflow.py ISSUE_GROUPS / PR_GROUPS), in
    /// the order the summary names them; a key not here counts as "other".
    private static let waitingOn: [(who: String, issues: Set<String>, prs: Set<String>)] = [
        ("on the fixer", ["fixer", "fixing", "device"], ["fixer"]),
        ("on their PRs", ["pr"], []),
        ("in triage", ["triage"], []),
        ("on Claude's review", [], ["review"]),
        ("on checks", [], ["checks"]),
        ("merging", [], ["automerge"]),
        ("in draft", [], ["draft"]),
    ]

    /// What the items that aren't waiting on the owner are waiting on: "1 on the fixer · 7 on their PRs".
    var othersSummary: String {
        let ownerKeys = self.ownerKeys
        let issueKeys = allIssues.map(\.group).filter { !ownerKeys.issues.contains($0) }
        let prKeys = allPRs.map(\.group).filter { !ownerKeys.prs.contains($0) }
        var parts: [String] = []
        var named = 0
        for bucket in Self.waitingOn {
            let count = issueKeys.filter(bucket.issues.contains).count + prKeys.filter(bucket.prs.contains).count
            if count > 0 { parts.append("\(count) \(bucket.who)") }
            named += count
        }
        let other = issueKeys.count + prKeys.count - named
        if other > 0 { parts.append("\(other) other") }
        return parts.joined(separator: " · ")
    }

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
