import XCTest
@testable import BugflowBar

final class SessionsTests: XCTestCase {
    private func file(pid: Int = 1, host: String? = "local_a-1", cwd: String = "/dev/app", name: String? = "Fix it",
                      status: String = "idle", started: Int = 1_000_000) -> Data {
        var fields: [String: Any] = ["pid": pid, "cwd": cwd, "status": status, "statusUpdatedAt": 2_000_000,
                                     "startedAt": started, "sessionId": "cli", "peerFeatures": ["x"]]
        fields["hostSessionId"] = host
        fields["name"] = name
        return try! JSONSerialization.data(withJSONObject: fields)
    }
    private func parse(_ data: Data) -> ClaudeSession? { ClaudeSession.parse(data) { _ in true } }

    func testReadsASession() throws {
        let session = try XCTUnwrap(parse(file(status: "busy")))
        XCTAssertEqual(session.title, "Fix it")
        XCTAssertEqual(session.link, "claude://claude.ai/epitaxy/local_a-1")
        XCTAssertEqual(session.caption(now: Date(timeIntervalSince1970: 2000 + 180)), "working 3m")
        XCTAssertEqual(parse(file(status: "waiting"))?.state, .waiting)
        XCTAssertEqual(parse(file(status: "idle"))?.state, .idle)
        XCTAssertEqual(parse(file(name: nil))?.title, "app")
    }

    func testLeavesOutWhatTheAppCannotOpen() {
        XCTAssertNil(parse(file(host: nil)))              // in a terminal, or the fixer's
        XCTAssertNil(parse(file(host: "local_a/../b")))   // not an id: never put in a link
        XCTAssertNil(parse(Data("{".utf8)))
        XCTAssertNil(ClaudeSession.parse(file()) { _ in false })  // its process is gone
    }

    func testReadsTheDirectoryLatestFirstOncePerSession() throws {
        let dir = NSTemporaryDirectory() + UUID().uuidString
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        func write(_ name: String, _ data: Data) { FileManager.default.createFile(atPath: dir + "/" + name, contents: data) }
        write("1.json", file(pid: 1, host: "local_a", name: "old process", started: 1))
        write("2.json", file(pid: 2, host: "local_b", started: 2))
        write("3.json", file(pid: 3, host: "local_a", name: "new process", started: 3))
        write("3.abc.key", Data("secret".utf8))
        let found = ClaudeSession.read(directory: dir) { _ in true }
        XCTAssertEqual(found.map(\.id), ["local_a", "local_b"])
        XCTAssertEqual(found.first?.title, "new process")
        XCTAssertEqual(ClaudeSession.read(directory: dir + "/none"), [])
    }

    func testGoesToTheCheckoutItWorksIn() {
        let sessions = ["/dev/app", "/dev/app/.claude/worktrees/x", "/dev/app-two", "/dev/app/inner/src", "/other"]
            .enumerated().compactMap { parse(file(host: "local_\($0.offset)", cwd: $0.element)) }
        let found = ClaudeSession.byCheckout(sessions, checkouts: ["/dev/app", "/dev/app-two", "/dev/app/inner"])
        XCTAssertEqual(found.mapValues { $0.map(\.id) },
                       ["/dev/app": ["local_0", "local_1"], "/dev/app-two": ["local_2"], "/dev/app/inner": ["local_3"]])
    }

    func testAQuietProjectShowsWithASessionOpen() throws {
        var repo = RepoStatus(checkout: "/dev/app", app: "App", codeRepo: nil, bugsRepo: nil, bugLabel: nil,
                              ownerName: nil, error: nil, stateDir: nil, issueGroups: nil, prGroups: nil, issues: nil,
                              prs: nil)
        repo.items = []
        XCTAssertFalse(repo.shown(apps: [], runs: nil))
        XCTAssertTrue(repo.shown(apps: [], runs: nil, sessions: [try XCTUnwrap(parse(file()))]))
    }

    private func item(_ number: Int, kind: String = "pr", pr: Int? = nil, merged: String? = nil) -> StatusItem {
        StatusItem(kind: kind, number: number, title: "", url: "https://github.com/me/App/\(kind)/\(number)",
                   created: nil, pr: pr, prUrl: pr.map { "https://github.com/me/App/pr/\($0)" }, steps: [], caption: "",
                   fixed: merged.map { FixedCommit(commit: "c", mergedAt: $0) })
    }
    private func session(_ id: String, prs: [Int]) throws -> ClaudeSession {
        var session = try XCTUnwrap(parse(file(host: "local_" + id)))
        session.prs = Set(prs.map { "https://github.com/me/app/pr/\($0)" })
        return session
    }

    func testGoesUnderTheItemItsPRIsOn() throws {
        let items = [item(1), item(2, kind: "issue", pr: 20), item(3, kind: "issue"),
                     item(4, merged: "2026-12-01"), item(5, merged: "2026-12-02")]
        let found = ClaudeSession.byItem([
            try session("own", prs: [1]), try session("fix", prs: [20]),
            try session("both", prs: [1, 20, 4]),   // each open one, not the merged one
            try session("merged", prs: [4, 5]),     // none open: the newest merged
            try session("none", prs: []), try session("issue3", prs: [3]), try session("gone", prs: [99]),
        ], items: items)
        XCTAssertEqual(found.mapValues { $0.map(\.id) },
                       ["pr-#1": ["local_own", "local_both"], "issue-#2": ["local_fix", "local_both"],
                        "pr-#5": ["local_merged"]])
    }

    func testReadsASessionsOwnPRs() throws {
        let root = NSTemporaryDirectory() + UUID().uuidString
        try FileManager.default.createDirectory(atPath: root + "/account/org", withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: root) }
        let path = root + "/account/org/local_a-1.json"
        func write(_ text: String, at time: TimeInterval) throws {
            FileManager.default.createFile(atPath: path, contents: Data(text.utf8))
            try FileManager.default.setAttributes([.modificationDate: Date(timeIntervalSince1970: time)], ofItemAtPath: path)
        }
        let reader = SessionPRs(root: root)
        let open = [try XCTUnwrap(parse(file()))]
        XCTAssertEqual(reader.fill(open).first?.prs, [])  // no file
        try write(#"{"prs": [{"url": "U/1", "own": true}, {"url": "U/2", "onlySeen": true}, {"url": "U/3", "autoFix": true}]}"#, at: 1)
        XCTAssertEqual(reader.fill(open).first?.prs, ["u/1", "u/3"])
        try write(#"{"prs": [{"#, at: 2)  // half written: as it was
        XCTAssertEqual(reader.fill(open).first?.prs, ["u/1", "u/3"])
        try write(#"{"title": "none now"}"#, at: 3)
        XCTAssertEqual(reader.fill(open).first?.prs, [])
    }
}
