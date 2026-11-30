import XCTest
@testable import BugflowBar

final class RunsTests: XCTestCase {
    private var stateDir: String!

    override func setUpWithError() throws {
        stateDir = NSTemporaryDirectory() + "bugflow-runs-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: stateDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(atPath: stateDir)
    }

    private func read(_ lines: [String]) throws -> RepoRuns {
        try (lines.joined(separator: "\n") + "\n").write(toFile: stateDir + "/runs.log", atomically: true, encoding: .utf8)
        return Runs.read(app: "App", stateDir: stateDir)
    }

    /// bin/bugflow's start line before per-job sessions: no `(tier: model, effort)` part.
    func testOldStartLine() throws {
        let runs = try read([
            "2026-11-30 08:48:28 start fd27ccbb: #76: PR #166 is merged;#80: approved",
            "2026-11-30 09:10:25 end   fd27ccbb (exit 0): $2.30 I closed #76.",
        ])
        let run = try XCTUnwrap(runs.latest)
        XCTAssertEqual(run.session, "fd27ccbb")
        XCTAssertNil(run.tier)
        XCTAssertNil(run.model)
        XCTAssertNil(run.effort)
        XCTAssertEqual(run.reasons, ["#76: PR #166 is merged", "#80: approved"])
        XCTAssertEqual(run.issues, [76, 80])
        XCTAssertEqual(run.state, .finished)
        XCTAssertEqual(run.cost, "$2.30")
        XCTAssertEqual(run.summaryText, "I closed #76.")
    }

    /// The start line bin/bugflow's run_session writes now, after a run in the old format.
    func testTieredStartLine() throws {
        let runs = try read([
            "2026-11-30 08:48:28 start fd27ccbb: #76: PR #166 is merged",
            "2026-11-30 09:10:25 end   fd27ccbb (exit 0): $2.30 I closed #76.",
            "2026-11-30 10:33:35 start 57d1beb0 (housekeeping: sonnet, low): #72: PR #160 is merged",
            "2026-11-30 10:35:30 end   57d1beb0 (exit 0): $0.16 I closed #72.",
        ])
        let run = try XCTUnwrap(runs.latest)
        XCTAssertEqual(run.session, "57d1beb0")
        XCTAssertEqual(run.tier, "housekeeping")
        XCTAssertEqual(run.model, "sonnet")
        XCTAssertEqual(run.effort, "low")
        XCTAssertEqual(run.reasons, ["#72: PR #160 is merged"])
        XCTAssertEqual(run.issues, [72])
        XCTAssertEqual(run.state, .finished)
        XCTAssertEqual(run.cost, "$0.16")
        XCTAssertEqual(runs.lastFinished?.session, "57d1beb0")
    }

    /// A start with no end and no live lock was cut short.
    func testUnfinishedTieredRun() throws {
        let runs = try read([
            "2026-11-30 10:33:35 start 57d1beb0 (housekeeping: sonnet, low): #72: PR #160 is merged",
            "2026-11-30 10:35:30 end   57d1beb0 (exit 0): $0.16 I closed #72.",
            "2026-11-30 10:35:37 start 57541f6c (large: opus, high): #83: approved",
        ])
        XCTAssertEqual(runs.latest?.session, "57541f6c")
        XCTAssertEqual(runs.latest?.tier, "large")
        XCTAssertEqual(runs.latest?.model, "opus")
        XCTAssertEqual(runs.latest?.effort, "high")
        XCTAssertEqual(runs.latest?.state, .stopped)
        XCTAssertEqual(runs.lastFinished?.session, "57d1beb0")
    }

    /// Model names with brackets (`opus[1m]`) and a tier with no effort.
    func testSettings() {
        XCTAssertTrue(Runs.settings("large: opus[1m], xhigh") == ("large", "opus[1m]", "xhigh"))
        XCTAssertTrue(Runs.settings("small: sonnet") == ("small", "sonnet", nil))
        XCTAssertTrue(Runs.settings("small") == ("small", nil, nil))
        XCTAssertTrue(Runs.settings(nil) == (nil, nil, nil))
    }
}
