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

    /// The run going now's queue (run.lock/queue), read while its lock is held by a live process, and not once it
    /// isn't (a queue left by a run that was cut short).
    func testQueue() throws {
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        try "housekeeping\t#2: PR #28 is merged;#4: PR #30 is merged\nsmall\t#9: approved\nsmall\t#12: approved, with #14, #15\n"
            .write(toFile: stateDir + "/run.lock/queue", atomically: true, encoding: .utf8)
        var runs = try read(["2026-12-01 21:37:00 start 57541f6c (large: opus, high): #11: approved"])
        XCTAssertEqual(runs.current?.session, "57541f6c")
        XCTAssertEqual(runs.queued.map(\.tier), ["housekeeping", "small", "small"])
        XCTAssertEqual(runs.queued.first?.reasons, ["#2: PR #28 is merged", "#4: PR #30 is merged"])
        XCTAssertEqual(runs.queued.map(\.issues), [[2, 4], [9], [12, 14, 15]])  // a grouped fix: all of its issues
        XCTAssertEqual(runs.queued.first?.state, .linedUp)

        try "999999\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        runs = Runs.read(app: "App", stateDir: stateDir)
        XCTAssertEqual(runs.latest?.state, .stopped)
        XCTAssertEqual(runs.queued, [])
    }

    /// The local review and its risk check go side by side (bin/bugflow local_review): while the run holding the lock
    /// goes, both show as going, not only the last start line; a session an earlier run left without an end, before
    /// this run took the lock, still shows as cut short.
    func testReviewAndRiskSideBySide() throws {
        let earlier = "57541f6c-0000-4000-8000-000000000000", fix = "c83dc034-db8f-46c2-833a-14d23b20f82b"
        let review = "4f719efa-7853-4fad-825b-7cce2dc8d262", risk = "9a0e1b6c-1d2e-4f3a-8b4c-5d6e7f8a9b0c"
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        let pid = stateDir + "/run.lock/pid"
        try "\(getpid())\n".write(toFile: pid, atomically: true, encoding: .utf8)
        let stamp = DateFormatter()
        stamp.locale = Locale(identifier: "en_US_POSIX")
        stamp.dateFormat = "yyyy-MM-dd HH:mm:ss"
        // The lock was taken mid-second, after the earlier run's start and before this run's first.
        let taken = try XCTUnwrap(stamp.date(from: "2026-12-04 10:15:00")).addingTimeInterval(0.6)
        try FileManager.default.setAttributes([.modificationDate: taken], ofItemAtPath: pid)
        let lines = [
            "2026-12-04 09:50:00 start \(earlier) (large: opus, high): #88: approved",
            "2026-12-04 10:15:00 start \(fix) (small: sonnet, medium): #90: approved",
            "2026-12-04 10:31:12 end   \(fix) (exit 0): $1.20 Opened PR #200 for #90.",
            "2026-12-04 10:31:20 start \(review) (review: opus, high): #90: review of PR #200 at 1abc2c2",
            "2026-12-04 10:31:20 start \(risk) (risk: opus, high): #90: review of PR #200 at 1abc2c2",
        ]
        var runs = try read(lines)
        XCTAssertEqual(runs.run(earlier)?.state, .stopped)
        XCTAssertEqual(runs.run(fix)?.state, .finished)
        XCTAssertEqual(runs.run(review)?.state, .running)
        XCTAssertEqual(runs.run(risk)?.state, .running)

        // The review ends first: the risk check is still going.
        runs = try read(lines + ["2026-12-04 10:31:48 end   \(review) (exit 0): $0.14 Looks good to merge."])
        XCTAssertEqual(runs.run(review)?.state, .finished)
        XCTAssertEqual(runs.run(risk)?.state, .running)

        // The run died with both going: both were cut short.
        try "999999\n".write(toFile: pid, atomically: true, encoding: .utf8)
        runs = try read(lines)
        XCTAssertEqual(runs.run(review)?.state, .stopped)
        XCTAssertEqual(runs.run(risk)?.state, .stopped)
    }

    /// A side job (device data, a local review: bin/bugflow side_jobs) goes beside the run holding the lock, or with none,
    /// under a claim on its issue (claims/<source>-<issue>: its pid, its sessions): going while its process is, though
    /// it isn't the last start or the lock isn't held; cut short once its process is gone.
    func testSideJobUnderItsClaim() throws {
        let device = "11111111-0000-4000-8000-000000000000", fix = "22222222-0000-4000-8000-000000000000"
        let claim = stateDir + "/claims/bugs-4"
        try FileManager.default.createDirectory(atPath: claim, withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: claim + "/pid", atomically: true, encoding: .utf8)
        try "\(device)\n".write(toFile: claim + "/sessions", atomically: true, encoding: .utf8)
        let lines = [
            "2026-12-04 10:15:00 start \(device) (large: opus, high): #4: needs device data",
            "2026-12-04 10:15:01 start \(fix) (small: sonnet, medium): #5: approved",
            "2026-12-04 10:31:12 end   \(fix) (exit 0): $1.20 Opened PR #200 for #5.",
        ]
        var runs = try read(lines)
        XCTAssertEqual(runs.run(device)?.state, .running)
        XCTAssertEqual(runs.run(fix)?.state, .finished)
        XCTAssertEqual(runs.current?.session, device)

        // Beside a fix going, in the run holding the lock: both are.
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        runs = try read(Array(lines.prefix(2)))
        XCTAssertEqual(runs.running.map(\.session), [device, fix])
        XCTAssertEqual(runs.current?.session, fix)
        try FileManager.default.removeItem(atPath: stateDir + "/run.lock")

        try "999999\n".write(toFile: claim + "/pid", atomically: true, encoding: .utf8)
        runs = try read(lines)
        XCTAssertEqual(runs.run(device)?.state, .stopped)
        XCTAssertEqual(runs.running, [])
    }

    /// launchd's run (run.lock/launchd), which a pause stops, told apart from one by hand, which goes on; only while
    /// its lock is held.
    func testByLaunchd() throws {
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        var runs = try read(["2026-12-01 21:37:00 start 57541f6c (large: opus, high): #11: approved"])
        XCTAssertFalse(runs.byLaunchd)
        FileManager.default.createFile(atPath: stateDir + "/run.lock/launchd", contents: Data())
        runs = Runs.read(app: "App", stateDir: stateDir)
        XCTAssertTrue(runs.byLaunchd)
        try "999999\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        runs = Runs.read(app: "App", stateDir: stateDir)
        XCTAssertFalse(runs.byLaunchd)
    }

    /// Every run, oldest first, however long the log: not only the last one.
    func testFullHistory() throws {
        var lines: [String] = []
        for n in 0..<300 {
            let session = String(format: "%08x-0000-4000-8000-000000000000", n)
            lines.append("2026-11-01 10:00:00 start \(session) (small: sonnet, medium): #\(n): approved")
            lines.append("2026-11-01 10:05:00 end   \(session) (exit 0): $0.50 Fixed #\(n).")
        }
        let runs = try read(lines)
        XCTAssertEqual(runs.all.count, 300)
        XCTAssertEqual(runs.all.first?.issues, [0])
        XCTAssertEqual(runs.latest?.issues, [299])
        XCTAssertEqual(runs.all.compactMap(\.costValue).reduce(0, +), 150, accuracy: 0.001)
        XCTAssertEqual(runs.latest?.duration, 300)
        XCTAssertEqual(runs.run("00000005-0000-4000-8000-000000000000")?.summaryText, "Fixed #5.")
    }

    /// A fix whose local review has findings: bin/bugflow's address_review resumes the fix's session, so runs.log
    /// starts that session again. Each start is its own run with its own id; the round that's going shows as going,
    /// and the fix keeps its own end, cost and summary.
    func testResumedSession() throws {
        let fix = "c83dc034-db8f-46c2-833a-14d23b20f82b"
        let review = "4f719efa-7853-4fad-825b-7cce2dc8d262", risk = "9a0e1b6c-1d2e-4f3a-8b4c-5d6e7f8a9b0c"
        try FileManager.default.createDirectory(atPath: stateDir + "/runs", withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: stateDir + "/runs/20261204-101500-\(fix).jsonl", contents: nil)
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        let lines = [
            "2026-12-04 10:15:00 start \(fix) (small: sonnet, medium): #90: approved",
            "2026-12-04 10:31:12 end   \(fix) (exit 0): $1.20 Opened PR #200 for #90.",
            "2026-12-04 10:31:20 start \(review) (review: opus, high): #90: PR #200",
            "2026-12-04 10:31:20 start \(risk) (review: opus, high): #90: PR #200",
            "2026-12-04 10:36:02 end   \(review) (exit 0): $0.40 Two findings.",
            "2026-12-04 10:36:40 end   \(risk) (exit 0): $0.10 Low risk.",
            "2026-12-04 10:36:45 start \(fix) (small: sonnet, medium): #90: review of PR #200 has findings (round 1)",
        ]
        var runs = try read(lines)
        XCTAssertEqual(runs.all.count, 4)
        XCTAssertEqual(Set(runs.all.map(\.id)).count, 4)
        let first = runs.all[0], resumed = runs.all[3]
        XCTAssertEqual(first.session, fix)
        XCTAssertEqual(resumed.session, fix)
        XCTAssertEqual([first.round, resumed.round], [0, 1])
        XCTAssertNotEqual(first.id, resumed.id)
        XCTAssertEqual(first.state, .finished)
        XCTAssertEqual(first.duration, 16 * 60 + 12)
        XCTAssertEqual(first.cost, "$1.20")
        XCTAssertEqual(first.summaryText, "Opened PR #200 for #90.")
        XCTAssertEqual(resumed.state, .running)
        XCTAssertEqual(resumed.started, runs.all[0].started?.addingTimeInterval(21 * 60 + 45))
        XCTAssertNil(resumed.ended)
        XCTAssertNil(resumed.cost)
        XCTAssertEqual(resumed.reasons, ["#90: review of PR #200 has findings (round 1)"])
        // Both rounds' streams are the one file.
        XCTAssertEqual(resumed.logPath, first.logPath)
        XCTAssertEqual(runs.current?.id, resumed.id)
        XCTAssertEqual(runs.run(fix)?.id, resumed.id)
        XCTAssertEqual(runs.run(fix, round: 0)?.id, first.id)

        runs = try read(lines + ["2026-12-04 10:44:00 end   \(fix) (exit 0): $0.65 Addressed the review on PR #200."])
        XCTAssertEqual(runs.all[0].summaryText, "Opened PR #200 for #90.")
        XCTAssertEqual(runs.all[0].cost, "$1.20")
        XCTAssertEqual(runs.all[3].state, .finished)
        XCTAssertEqual(runs.all[3].cost, "$0.65")
        XCTAssertEqual(runs.all[3].duration, 7 * 60 + 15)
        XCTAssertEqual(runs.all[3].summaryText, "Addressed the review on PR #200.")
        XCTAssertNil(runs.current)
    }

    /// A resumed session's end line gives what the session has cost so far (Claude's total_cost_usd), so each round
    /// shows, and the totals add, only what it added; the review between rounds is its own session.
    func testResumedSessionCostIsRunningTotal() throws {
        let fix = "c83dc034-db8f-46c2-833a-14d23b20f82b", review = "4f719efa-7853-4fad-825b-7cce2dc8d262"
        let runs = try read([
            "2026-12-04 16:58:39 start \(fix) (small: sonnet, medium): #86: approved",
            "2026-12-04 17:04:33 end   \(fix) (exit 0): $0.49 PR opened.",
            "2026-12-04 17:04:45 start \(review) (review: opus, high): #86: review of PR #128 at 1cf447d",
            "2026-12-04 17:05:51 end   \(review) (exit 0): $0.49 Merge after fixes.",
            "2026-12-04 17:05:58 start \(fix) (small: sonnet, medium): #86: review of PR #128 has findings (round 1)",
            "2026-12-04 17:07:25 end   \(fix) (exit 0): $0.55 Review addressed.",
            "2026-12-04 17:08:13 start \(fix) (small: sonnet, medium): #86: review of PR #128 has findings (round 2)",
            "2026-12-04 17:09:32 end   \(fix) (exit 0): $0.62 Review addressed.",
        ])
        XCTAssertEqual(runs.all.map(\.cost), ["$0.49", "$0.49", "$0.06", "$0.07"])
        XCTAssertEqual(runs.all.compactMap(\.costValue).reduce(0, +), 1.11, accuracy: 0.001)
        XCTAssertEqual(runs.all[3].summaryText, "Review addressed.")
    }

    /// Streams are runs/<yyyymmdd>-<hhmmss>-<session>.jsonl, and sessions are UUIDs with dashes of their own; one
    /// that shows up after the log was read is still found for a run that's going.
    func testLogPaths() throws {
        let first = "c83dc034-db8f-46c2-833a-14d23b20f82b", second = "4f719efa-7853-4fad-825b-7cce2dc8d262"
        try FileManager.default.createDirectory(atPath: stateDir + "/runs", withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: stateDir + "/runs/20261129-212116-\(first).jsonl", contents: nil)
        var runs = try read([
            "2026-11-29 21:21:16 start \(first): #71: PR #159 is merged",
            "2026-11-29 21:26:04 end   \(first) (exit 0): $0.48 Closed #71.",
            "2026-11-30 08:08:18 start \(second) (large: opus, high): #78: approved",
        ])
        XCTAssertEqual(runs.all.first?.logPath, stateDir + "/runs/20261129-212116-\(first).jsonl")
        XCTAssertNil(runs.latest?.logPath)
        FileManager.default.createFile(atPath: stateDir + "/runs/20261130-080818-\(second).jsonl", contents: nil)
        runs = Runs.read(app: "App", stateDir: stateDir)
        XCTAssertEqual(runs.latest?.logPath, stateDir + "/runs/20261130-080818-\(second).jsonl")
    }

    /// The model a run ran on comes from its stream's init event, once there is one; runs.log's alias until then.
    func testModelFromStream() throws {
        let session = "4f719efa-7853-4fad-825b-7cce2dc8d262"
        try FileManager.default.createDirectory(atPath: stateDir + "/runs", withIntermediateDirectories: true)
        let stream = stateDir + "/runs/20261130-080818-\(session).jsonl"
        try #"{"type":"system","subtype":"session_title_changed","title":"x"}"#.write(toFile: stream, atomically: true,
                                                                                       encoding: .utf8)
        var runs = try read([
            "2026-11-30 08:08:18 start \(session) (large: opus, high): #78: approved",
            "2026-11-30 08:20:00 end   \(session) (exit 0): $1.00 Done.",
        ])
        XCTAssertNil(runs.latest?.ranOn)
        XCTAssertEqual(runs.latest?.modelName, "Opus")
        try ([#"{"type":"system","subtype":"session_title_changed","title":"x"}"#,
              #"{"type":"system","subtype":"init","cwd":"/tmp","model":"claude-opus-5-5"}"#,
              #"{"type":"assistant","message":{"model":"claude-opus-5-5"}}"#].joined(separator: "\n") + "\n")
            .write(toFile: stream, atomically: true, encoding: .utf8)
        runs = Runs.read(app: "App", stateDir: stateDir)
        XCTAssertEqual(runs.latest?.ranOn, "claude-opus-5-5")
        XCTAssertEqual(runs.latest?.modelName, "Opus 5.5")
    }

    func testModelName() {
        XCTAssertEqual(Format.model("claude-opus-5-5"), "Opus 5.5")
        XCTAssertEqual(Format.model("claude-sonnet-4-5-20250929"), "Sonnet 4.5")
        XCTAssertEqual(Format.model("claude-3-5-haiku-20241022"), "Haiku 3.5")
        XCTAssertEqual(Format.model("claude-opus-4-6[1m]"), "Opus 4.6 [1m]")
        XCTAssertEqual(Format.model("opus[1m]"), "Opus [1m]")
        XCTAssertEqual(Format.model("sonnet"), "Sonnet")
        XCTAssertEqual(Format.model("some-custom-model"), "some-custom-model")
    }

    func testDuration() {
        XCTAssertEqual(Format.duration(45), "45s")
        XCTAssertEqual(Format.duration(18 * 60 + 5), "18m")
        XCTAssertEqual(Format.duration(65 * 60), "1h 5m")
    }

    func testRunning() {
        let start = Date(timeIntervalSince1970: 0)
        XCTAssertEqual(Format.running(since: start, now: start.addingTimeInterval(45)), "45s")
        XCTAssertEqual(Format.running(since: start, now: start.addingTimeInterval(6 * 60 + 12)), "6m 12s")
        XCTAssertEqual(Format.running(since: start, now: start.addingTimeInterval(65 * 60 + 3)), "1h 5m 3s")
        XCTAssertEqual(Format.running(since: start, now: start.addingTimeInterval(-5)), "0s")
    }

    /// Start and end lines with the Mac's asleep figures: the run's time leaves out the sleep between them.
    func testAsleepLeftOut() throws {
        let runs = try read([
            "2026-12-06 13:33:14 start rev (review: claude-opus-5-5, high; asleep 1000): #147: review of PR #180",
            "2026-12-06 14:04:55 end   rev (exit 0; asleep 2771): $0.55 Looks good to merge.",
            // Old lines: the clock's time.
            "2026-12-06 15:00:00 start old (small: sonnet, medium): #1: approved",
            "2026-12-06 15:10:00 end   old (exit 0): $0.10 Done.",
        ])
        let run = try XCTUnwrap(runs.run("rev"))
        XCTAssertEqual(run.tier, "review")
        XCTAssertEqual(run.model, "claude-opus-5-5")
        XCTAssertEqual(run.effort, "high")
        XCTAssertEqual(run.asleepAtStart, 1000)
        XCTAssertEqual(run.asleepAtEnd, 2771)
        XCTAssertEqual(run.exitCode, 0)
        XCTAssertEqual(run.cost, "$0.55")
        XCTAssertEqual(run.summaryText, "Looks good to merge.")
        XCTAssertEqual(run.duration, 1901 - 1771)
        XCTAssertEqual(Format.duration(run.duration!), "2m")
        XCTAssertEqual(runs.run("old")?.duration, 600)
    }

    /// A run going now: the time since its start less the Mac's sleep since then, unless its figure is from
    /// another boot.
    func testElapsedLeavesOutSleep() throws {
        let start = Date(timeIntervalSince1970: 1_000_000)
        let run = FixerRun(app: "App", session: "s", started: start, reasons: [], issues: [], state: .running,
                           asleepAtStart: 500)
        let now = start.addingTimeInterval(3600)
        XCTAssertEqual(run.elapsed(now: now, asleepNow: 2900, boot: start.addingTimeInterval(-60)), 1200)
        XCTAssertEqual(run.elapsed(now: now, asleepNow: 2900, boot: start.addingTimeInterval(60)), 3600)
        XCTAssertEqual(run.elapsed(now: now, asleepNow: nil, boot: nil), 3600)
        // A figure gone down is a reboot's: never a negative sleep.
        XCTAssertEqual(run.elapsed(now: now, asleepNow: 100, boot: start.addingTimeInterval(-60)), 3600)
        XCTAssertEqual(Format.running(1200), "20m 0s")
        XCTAssertNotNil(MacClock.asleep())
        XCTAssertNotNil(MacClock.boot)
    }

    /// Model names with brackets (`opus[1m]`) and a tier with no effort.
    func testSettings() {
        XCTAssertTrue(Runs.settings("large: opus[1m], xhigh") == ("large", "opus[1m]", "xhigh"))
        XCTAssertTrue(Runs.settings("small: sonnet") == ("small", "sonnet", nil))
        XCTAssertTrue(Runs.settings("small") == ("small", nil, nil))
        XCTAssertTrue(Runs.settings(nil) == (nil, nil, nil))
    }

    /// Each session's step, from its tier and reasons as bin/bugflow words them (every pattern runs.logs have had).
    func testSteps() throws {
        XCTAssertEqual(RunStep.of(tier: "housekeeping", reasons: ["#2: PR #28 is merged", "#4: PR #30 is closed"]),
                       [.closeOut])
        XCTAssertEqual(RunStep.of(tier: "review", reasons: ["#5: review of PR #31 at 1a2b3c4"]), [.review])
        XCTAssertEqual(RunStep.of(tier: "risk", reasons: ["#5: risk check of PR #31 at 1a2b3c4"]), [.risk])
        XCTAssertEqual(RunStep.of(tier: "optimize", reasons: ["12 fixes merged since 2026-11-28 23:11"]), [.optimize])
        XCTAssertEqual(RunStep.of(tier: "small", reasons: ["#9: approved"]), [.fix])
        XCTAssertEqual(RunStep.of(tier: "large", reasons: ["app#9: approved (resumed after bugflow's update)"]), [.fix])
        XCTAssertEqual(RunStep.of(tier: "large", reasons: ["#7: needs device data"]), [.deviceData])
        for reason in ["#5: review of PR #31 has findings (round 1)", "#5: PR #31 conflicts with main",
                       "#5: PR #31 has failing checks", "#5: Dan commented on PR #31",
                       "#5: PR #31 changes what's on screen but has no before/after screenshots"] {
            XCTAssertEqual(RunStep.of(tier: "small", reasons: [reason]), [.addressReview], reason)
        }
        // Before tiers, one session took every job, close-outs first.
        XCTAssertEqual(RunStep.of(tier: nil, reasons: ["#80: approved", "#76: PR #166 is merged"]), [.closeOut, .fix])
        // The notify reason has a `;` of its own, which runs.log's reasons are split on.
        XCTAssertEqual(RunStep.of(tier: nil, reasons: Runs.reasonList(
            "#76: PR #166 still has findings after two rounds; Dan needs telling")), [.closeOut])
        let runs = try read(["2026-11-30 08:48:28 start fd27ccbb: #76: PR #166 still has findings after the fixer's own "
                             + "review; Dan needs telling;#80: approved"])
        XCTAssertEqual(runs.latest?.steps, [.closeOut, .fix])
        XCTAssertEqual(RunStep.of(tier: nil, reasons: ["something else"]), [])
    }

    /// bin/bugflow's saved prompt, beside the stream.
    func testSavedPrompt() throws {
        let log = stateDir + "/20261130-110826-abc.jsonl"
        try "Fix #83\nmore\n".write(toFile: stateDir + "/20261130-110826-abc.prompt.txt", atomically: true, encoding: .utf8)
        XCTAssertEqual(Runs.prompt(logPath: log, session: "abc", projectsDir: stateDir + "/none"), "Fix #83\nmore")
    }

    /// A run from before the prompt was saved: the first user message in Claude's transcript of the session.
    func testTranscriptPrompt() throws {
        let projects = stateDir + "/projects"
        try FileManager.default.createDirectory(atPath: projects + "/-Users-me-app", withIntermediateDirectories: true)
        try FileManager.default.createDirectory(atPath: projects + "/-Users-me-other", withIntermediateDirectories: true)
        try [
            #"{"type":"queue-operation","operation":"enqueue"}"#,
            #"{"type":"user","message":{"role":"user","content":"This is an automated run\nYour job"}}"#,
            #"{"type":"user","message":{"role":"user","content":[{"type":"tool_result","content":"x"}]}}"#,
        ].joined(separator: "\n").write(toFile: projects + "/-Users-me-app/abc.jsonl", atomically: true, encoding: .utf8)
        XCTAssertEqual(Runs.prompt(logPath: stateDir + "/runs/1-abc.jsonl", session: "abc", projectsDir: projects),
                       "This is an automated run\nYour job")
        XCTAssertNil(Runs.prompt(logPath: stateDir + "/runs/1-xyz.jsonl", session: "xyz", projectsDir: projects))
    }

    /// A report's cost and time: each step's finished runs, a resumed round's own part, a code repo issue's runs by
    /// its ref, an old multi-report session split evenly, and runs cut short only noted.
    func testItemCost() throws {
        let runs = try read([
            "2026-11-30 08:48:28 start aaaa: #7: approved;#8: approved",
            "2026-11-30 09:10:25 end   aaaa (exit 0): $2.00 Two fixes.",
            "2026-12-08 17:48:53 start fix1 (large: opus, high): #129: approved",
            "2026-12-08 18:01:27 end   fix1 (exit 0): $3.01 I opened PR #210.",
            "2026-12-08 18:01:36 start rev1 (review: claude-opus-5-5, high): #129: review of PR #210 at 4e8cda6",
            "2026-12-08 18:01:36 start risk1 (risk: claude-opus-5-5, high): #129: review of PR #210 at 4e8cda6",
            "2026-12-08 18:02:44 end   rev1 (exit 0): $0.46 Merge after fixes.",
            "2026-12-08 18:02:44 end   risk1 (exit 0): $0.20 Low.",
            "2026-12-08 18:03:00 start fix1 (large: opus, high): #129: review of PR #210 has findings (round 1)",
            "2026-12-08 18:05:00 end   fix1 (exit 0): $3.51 Addressed.",
            "2026-12-08 18:05:10 start rev2 (review: claude-opus-5-5, high): #129: review of PR #210 at 5f00000",
            "2026-12-08 18:06:00 end   rev2 (exit 0): $0.20 Good.",
            "2026-12-08 18:07:00 start gone (risk: claude-opus-5-5, high): #129: review of PR #210 at 5f00000",
            "2026-12-08 19:04:52 start close (housekeeping: sonnet, low): #129: PR #210 is merged;#130: PR #211 is merged",
            "2026-12-08 19:06:15 end   close (exit 0): $0.46 Closed both.",
            "2026-12-08 20:00:00 start code (large: opus, high): app#196: approved",
            "2026-12-08 20:10:00 end   code (exit 0): $1.50 Fixed.",
            "2026-12-08 21:00:00 start opt (optimize: opus, high): 17 fixes merged since 2026-12-05 23:11",
            "2026-12-08 21:10:00 end   opt (exit 0): $0.90 Proposals.",
        ])
        let cost = try XCTUnwrap(ItemCost.of("#129", in: runs.all))
        XCTAssertEqual(cost.parts.map(\.step), [.fix, .review, .risk, .addressReview, .closeOut])
        XCTAssertEqual(cost.parts.map(\.runs), [1, 2, 1, 1, 1])
        for (part, expected) in zip(cost.parts, [3.01, 0.66, 0.2, 0.5, 0.23]) {
            XCTAssertEqual(part.cost, expected, accuracy: 0.001)
        }
        // Each run's time start to end: the fix 754s, the reviews 68s and 50s, the risk check 68s, the round that
        // addressed the review 120s, and half of the close-out's 83s (it took two reports); the one cut short none.
        for (part, expected) in zip(cost.parts, [754, 118, 68, 120, 41.5]) {
            XCTAssertEqual(part.seconds, expected, accuracy: 0.001)
        }
        XCTAssertEqual(cost.seconds, 1101.5, accuracy: 0.001)
        XCTAssertEqual(cost.text, "$4.60")
        XCTAssertEqual(cost.timeText, "18m")
        XCTAssertEqual(cost.label, "$4.60 · 18m")
        XCTAssertEqual(cost.cutShort, 1)
        XCTAssertTrue(cost.shared)
        XCTAssertEqual(cost.help.split(separator: "\n").prefix(3), ["$4.60 and 18m in all, by step:", "Fix: $3.01 · 12m",
                                                                   "Review ×2: $0.66 · 1m"])
        XCTAssertTrue(cost.help.contains("Address review: $0.50 · 2m\nClose out: $0.23 · 41s"))
        XCTAssertTrue(cost.help.contains("1 run cut short"))
        XCTAssertTrue(cost.help.contains("runs side by side each count"))

        XCTAssertEqual(ItemCost.of("#7", in: runs.all)?.text, "$1.00")
        XCTAssertEqual(ItemCost.of("app#196", in: runs.all)?.text, "$1.50")
        XCTAssertNil(ItemCost.of("#196", in: runs.all))
        XCTAssertNil(ItemCost.of("#9", in: runs.all))

        // Runs on GitHub, each step's, in the order a report goes through them, first in the tooltip and in the
        // totals (a step whose runs recorded no time adds none); a report with only those has a cost too, and so does
        // a PR, which has no runs on this Mac.
        let cloud = ["risk": CloudCost(cost: 0.2, runs: 1, secs: 40), "triage": CloudCost(cost: 0.43, runs: 2, secs: 158.5),
                     "review": CloudCost(cost: 1.0, runs: 2)]
        let withCloud = try XCTUnwrap(ItemCost.of("#129", in: runs.all, cloud: cloud))
        XCTAssertEqual(withCloud.cloud.map(\.step), ["triage", "review", "risk"])
        XCTAssertEqual(withCloud.text, "$6.23")
        XCTAssertEqual(withCloud.seconds, 1300, accuracy: 0.001)
        XCTAssertEqual(withCloud.label, "$6.23 · 21m")
        XCTAssertEqual(withCloud.help.split(separator: "\n").prefix(5),
                       ["$6.23 and 21m in all, by step:", "Triage (GitHub) ×2: $0.43 · 2m", "Review (GitHub) ×2: $1.00",
                        "Risk check (GitHub): $0.20 · 40s", "Fix: $3.01 · 12m"])
        let onlyTriage = try XCTUnwrap(ItemCost.of("#9", in: runs.all, cloud: ["triage": CloudCost(cost: 0.2, runs: 1)]))
        XCTAssertEqual(onlyTriage.text, "$0.20")
        // No time recorded: the cost alone, as before.
        XCTAssertNil(onlyTriage.timeText)
        XCTAssertEqual(onlyTriage.label, "$0.20")
        XCTAssertEqual(onlyTriage.help.split(separator: "\n").first, "$0.20 in all, by step:")
        XCTAssertFalse(onlyTriage.help.contains("side by side"))
        let pr = try XCTUnwrap(ItemCost.of(nil, in: runs.all, cloud: ["review": CloudCost(cost: 0.5, runs: 1, secs: 75)]))
        XCTAssertEqual(pr.text, "$0.50")
        XCTAssertEqual(pr.label, "$0.50 · 1m")
        XCTAssertTrue(pr.parts.isEmpty)
        XCTAssertNil(ItemCost.of(nil, in: runs.all))
        XCTAssertNil(ItemCost.of("#9", in: runs.all, cloud: [:]))
    }

    /// A run going now counts in its report's cost with its estimate so far, marked as one, until it ends, and in its
    /// time with how long it's been at it.
    func testItemCostWithRunGoing() throws {
        var runs = try read([
            "2026-12-08 17:48:53 start fix1 (large: opus, high): app#231: approved",
            "2026-12-08 18:01:27 end   fix1 (exit 0): $3.01 I opened PR #210.",
            "2026-12-08 18:03:00 start fix1 (large: opus, high): app#231: review of PR #210 has findings (round 1)",
        ]).all
        runs[1].state = .running
        let cloud = ["triage": CloudCost(cost: 0.34, runs: 1, secs: 43)]
        let now = try XCTUnwrap(runs[1].started).addingTimeInterval(600)
        var cost = try XCTUnwrap(ItemCost.of("app#231", in: runs, cloud: cloud, now: now))
        XCTAssertEqual(cost.text, "$3.35")
        XCTAssertTrue(cost.help.contains("A run going now counts once it ends"))
        runs[1].costSoFar = 1.2
        cost = try XCTUnwrap(ItemCost.of("app#231", in: runs, cloud: cloud, now: now))
        XCTAssertEqual(cost.text, "~$4.55")
        // Triage's 43s, the fix's 754s and the 600s so far of the round going now.
        XCTAssertEqual(cost.seconds, 1397, accuracy: 0.001)
        XCTAssertEqual(cost.label, "~$4.55 · 23m")
        XCTAssertTrue(cost.help.contains("Address review, going now: ~$1.20 · 10m so far"))
        XCTAssertFalse(cost.help.contains("counts once it ends"))
        // Going alone, with nothing finished or on GitHub yet.
        XCTAssertEqual(ItemCost.of("app#231", in: [runs[1]], now: now)?.label, "~$1.20 · 10m")
    }

    /// `bugflow status --json`'s cloud cost, under an item's `cloud`; none from a bugflow from before it said.
    func testItemCloudDecodes() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        func item(_ cloud: String) throws -> StatusItem {
            let json = #"{"kind": "issue", "number": 3, "title": "T", "url": "u", "created": null, "pr": null, "#
                + #""pr_url": null, "steps": [], "caption": "c", "fixed": null"# + cloud + "}"
            return try decoder.decode(StatusItem.self, from: Data(json.utf8))
        }
        XCTAssertEqual(try item(#", "cloud": {"triage": {"cost": 0.4012, "runs": 2, "secs": 95}, "risk": {"cost": 0.1, "runs": 1}}"#).cloud,
                       ["triage": CloudCost(cost: 0.4012, runs: 2, secs: 95), "risk": CloudCost(cost: 0.1, runs: 1)])
        XCTAssertNil(try item("").cloud)
        XCTAssertNil(try item(#", "cloud": null"#).cloud)
    }

    func testRefs() {
        XCTAssertEqual(Runs.refs(in: ["#2: PR #28 is merged", "app#9: approved", "17 fixes merged since 2026-12-05"]),
                       ["#2", "app#9"])
        XCTAssertEqual(Runs.refs(in: ["#12: approved, with #14, #15"]), ["#12", "#14", "#15"])
        XCTAssertEqual(Runs.refs(in: ["app#12: approved, with app#14"]), ["app#12", "app#14"])
        // Resumed: the note after the last one isn't part of it.
        for note in ["(resumed after bugflow's update)", "(resumed: its turn ended with work, still going)"] {
            XCTAssertEqual(Runs.refList(in: ["#12: approved, with #14, #15 \(note)"]), ["#12", "#14", "#15"])
            XCTAssertEqual(Runs.refList(in: ["app#12: approved, with app#14 \(note)"]), ["app#12", "app#14"])
            XCTAssertEqual(Runs.issues(in: ["#12: approved, with #14, #15 \(note)"]), [12, 14, 15])
        }
    }

    /// An approved issue the run going now has lined up, or has started on, is listed once, as that; one it didn't
    /// find waits for the next check. A code repo issue (`app#N`) as much as a bug repo one (`#N`), each by its ref:
    /// the code repo's #9 is not the bug repo's.
    func testQueueWithWaiting() throws {
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        try "small\tapp#9: approved\nsmall\t#12: approved, with #14\n"
            .write(toFile: stateDir + "/run.lock/queue", atomically: true, encoding: .utf8)
        let runs = try read(["2026-12-01 21:37:00 start 57541f6c (large: opus, high): app#11: approved"])
        func issue(_ number: Int, _ ref: String? = nil) -> StatusIssue {
            StatusIssue(number: number, title: "", url: "u\(ref ?? "")\(number)", group: "fixer", pr: nil,
                        size: "small", ref: ref)
        }
        let issues = [issue(9, "app#9"), issue(11, "app#11"), issue(12), issue(14), issue(9), issue(20, "app#20")]
        let queue = runs.queue(app: "App", issues: issues, since: .distantFuture)
        XCTAssertEqual(queue.map(\.reasons), [["app#9: approved"], ["#12: approved, with #14"], ["#9: approved"],
                                              ["app#20: approved"]])
        XCTAssertEqual(queue.map(\.state), [.linedUp, .linedUp, .nextCheck, .nextCheck])
    }

    /// The reports a run is on, in its reasons' order: a code repo issue's ref as much as a bug repo one's, and a
    /// grouped fix's others; a reason naming none (the optimizer's) adds nothing.
    func testIssueRefs() throws {
        let runs = try read([
            "2026-12-21 13:04:34 start 23e4eb17 (large: opus, high): app#231: approved",
            "2026-12-21 13:05:00 start 1fdf8861 (small: sonnet, medium): #12: approved, with #14, app#3;#14: PR #9 is merged",
            "2026-12-21 13:06:00 start 9ad75108 (optimize: opus, high): 17 fixes merged since 2026-12-05",
        ])
        XCTAssertEqual(runs.all.map(\.issueRefs), [["app#231"], ["#12", "#14", "app#3"], []])
        XCTAssertEqual(runs.all[0].issues, [])
        let queued = QueuedRun(app: "App", tier: "small", reasons: ["app#9: approved"], issues: [], state: .linedUp)
        XCTAssertEqual(queued.issueRefs, ["app#9"])
    }

    /// The history window's menu: every repo's runs, one repo's, or the optimizer's across all repos.
    func testHistoryFilter() {
        let all = HistoryFilter(picked: ""), one = HistoryFilter(picked: "/a")
        let optimizer = HistoryFilter(picked: HistoryFilter.optimizer)
        XCTAssertEqual([all, one, optimizer].map { $0.includes(checkout: "/a") }, [true, true, true])
        XCTAssertEqual([all, one, optimizer].map { $0.includes(checkout: "/b") }, [true, false, true])
        XCTAssertEqual([all, one, optimizer].map { $0.includes(steps: [.optimize]) }, [true, true, true])
        XCTAssertEqual([all, one, optimizer].map { $0.includes(steps: [.fix]) }, [true, true, false])
        XCTAssertEqual([all, one, optimizer].map { $0.includes(steps: []) }, [true, true, false])
        // Opening the window keeps the pick, but for a repo since unregistered.
        XCTAssertEqual([all, one, optimizer].map { $0.valid(checkouts: ["/b"]) }, [true, false, true])
    }

    func testModelPrice() {
        XCTAssertEqual(ModelPrice.of(model: "claude-opus-5-5"), ModelPrice(input: 4, output: 20, cacheRead: 0.2))
        XCTAssertEqual(ModelPrice.of(model: "claude-opus-5"), ModelPrice(input: 5, output: 25, cacheRead: 0.5))
        XCTAssertEqual(ModelPrice.of(model: "claude-sonnet-5-5"), ModelPrice(input: 2, output: 10, cacheRead: 0.1))
        XCTAssertEqual(ModelPrice.of(model: "claude-fable-5-2"), ModelPrice(input: 8, output: 40, cacheRead: 0.2))
        XCTAssertNil(ModelPrice.of(model: "some-other-model"))
    }

    /// Stream lines for StreamCost: an init, one response in two events (its usage repeated, a block each), and
    /// thinking. Opus 5.5: input 2 × $4, cache reads 10,000 × $0.20, an hour's cache writes 1,000 × $8; output 5
    /// tokens, then 300 characters of text and 20 of a tool call at 3 to a token, and 50 thinking tokens, at $20.
    private let streamLines = [
        #"{"type":"system","subtype":"init","model":"claude-opus-5-5"}"#,
        #"{"type":"assistant","message":{"id":"msg_1","model":"claude-opus-5-5","content":[{"type":"text","text":"\#(String(repeating: "a", count: 300))"}],"usage":{"input_tokens":2,"cache_read_input_tokens":10000,"cache_creation_input_tokens":1000,"cache_creation":{"ephemeral_5m_input_tokens":0,"ephemeral_1h_input_tokens":1000},"output_tokens":5}}}"#,
        #"{"type":"system","subtype":"thinking_tokens","estimated_tokens":50,"estimated_tokens_delta":50}"#,
        #"{"type":"assistant","message":{"id":"msg_1","model":"claude-opus-5-5","content":[{"type":"tool_use","name":"Bash","input":{"command":"ls"}}],"usage":{"input_tokens":2,"cache_read_input_tokens":10000,"cache_creation_input_tokens":1000,"cache_creation":{"ephemeral_5m_input_tokens":0,"ephemeral_1h_input_tokens":1000},"output_tokens":5}}}"#,
    ]
    private let streamEstimate: Double = (8 + 2000 + 8000 + (5 + 320 / 3.0 + 50) * 20) / 1e6

    func testStreamCost() {
        var tally = StreamCost()
        XCTAssertNil(tally.soFar(before: nil))
        for line in streamLines { tally.add(Data(line.utf8)) }
        XCTAssertEqual(tally.responses.count, 1)
        XCTAssertEqual(try XCTUnwrap(tally.soFar(before: nil)), streamEstimate, accuracy: 1e-9)
        // A usage with no breakdown of its cache writes: five minutes' price.
        XCTAssertEqual(StreamCost.inputCost(["cache_creation_input_tokens": 1000], ModelPrice.of(model: "claude-opus-5-5")!),
                       1000 * 4 * 1.25 / 1e6, accuracy: 1e-12)
    }

    /// A resumed round's stream goes on after the rounds before it: what it's cost is the session's total at its last
    /// result, less what runs.log's end lines gave the rounds before, plus the estimate since.
    func testStreamCostAfterResult() {
        var tally = StreamCost()
        for line in streamLines + [#"{"type":"result","subtype":"success","total_cost_usd":1.2}"#] {
            tally.add(Data(line.utf8))
        }
        XCTAssertEqual(tally.soFar(before: 1.2), 0)
        // A turn that ended mid-round (a background task's notice started another): its total counts.
        tally.lastTotal = 1.5
        XCTAssertEqual(try XCTUnwrap(tally.soFar(before: 1.2)), 0.3, accuracy: 1e-9)
        for line in streamLines { tally.add(Data(line.utf8)) }
        XCTAssertEqual(try XCTUnwrap(tally.soFar(before: 1.2)), 0.3 + streamEstimate, accuracy: 1e-9)
    }

    /// A run going now shows its cost so far, from its stream, read on as it grows (a line still being written waits);
    /// once its end line is in, the line's figure.
    func testRunningCost() throws {
        let session = "23e4eb17-0e3d-42f6-aeb9-4b3dbe9e2252"
        try FileManager.default.createDirectory(atPath: stateDir + "/runs", withIntermediateDirectories: true)
        try FileManager.default.createDirectory(atPath: stateDir + "/run.lock", withIntermediateDirectories: true)
        try "\(getpid())\n".write(toFile: stateDir + "/run.lock/pid", atomically: true, encoding: .utf8)
        let stream = stateDir + "/runs/20261221-130434-\(session).jsonl"
        let start = "2026-12-21 13:04:34 start \(session) (large: opus, high): app#231: approved"
        let partial: String = streamLines[0] + "\n" + String(streamLines[1].prefix(40))
        try partial.write(toFile: stream, atomically: true, encoding: .utf8)
        var runs = try read([start])
        XCTAssertEqual(runs.latest?.state, .running)
        XCTAssertNil(runs.latest?.costSoFar)
        XCTAssertNil(runs.latest?.costShown)

        let handle = try XCTUnwrap(FileHandle(forWritingAtPath: stream))
        handle.seekToEndOfFile()
        let rest: String = String(streamLines[1].dropFirst(40)) + "\n" + streamLines[2...].joined(separator: "\n") + "\n"
        handle.write(Data(rest.utf8))
        try handle.close()
        runs = Runs.read(app: "App", stateDir: stateDir)
        XCTAssertEqual(try XCTUnwrap(runs.latest?.costSoFar), streamEstimate, accuracy: 1e-9)
        XCTAssertEqual(runs.latest?.costShown, String(format: "~$%.2f", streamEstimate))
        XCTAssertNil(runs.latest?.cost)

        runs = try read([start, "2026-12-21 13:20:00 end   \(session) (exit 0): $1.40 Opened PR #232."])
        XCTAssertEqual(runs.latest?.costShown, "$1.40")
    }

    func testRef() {
        XCTAssertEqual(Runs.ref(of: "#76: PR #166 is merged"), "#76")
        XCTAssertEqual(Runs.ref(of: "app#196: approved"), "app#196")
        XCTAssertNil(Runs.ref(of: "17 fixes merged since 2026-12-05 23:11"))
        XCTAssertNil(Runs.ref(of: "danfoygel/x#3: approved"))
    }

    /// The PRs reasons name, each once, and which report each names one for.
    func testPRs() {
        let reasons = ["#12: PR #9 is merged", "app#3: review of PR #10 has findings (round 2)",
                       "#14: PR #9 has failing checks", "#15: approved"]
        XCTAssertEqual(Runs.prList(in: reasons), [9, 10])
        XCTAssertEqual(Runs.prByRef(in: reasons), ["#12": 9, "app#3": 10, "#14": 9])
        XCTAssertEqual(Runs.prList(in: ["17 fixes merged since 2026-12-05"]), [])
    }

    /// A fix's PR: none it names, so the one the run after it named for its issue, else the status's; any other
    /// step only its own. Each PR goes to one fix: an earlier fix on the issue, or a stopped one, doesn't borrow it.
    func testHistoryRowPRs() {
        let status = RepoStatus(
            checkout: "/x", app: "App", codeRepo: "me/app", bugsRepo: "me/bugs", bugLabel: nil, ownerName: nil,
            error: nil, stateDir: nil, issueGroups: nil, prGroups: nil,
            issues: [StatusIssue(number: 5, title: "", url: "https://github.com/me/bugs/issues/5", group: "fixer",
                                 pr: 21, size: nil)],
            prs: nil)
        func run(_ reasons: String, tier: String = "small", state: FixerRun.State = .finished) -> FixerRun {
            FixerRun(app: "App", session: UUID().uuidString, started: nil, tier: tier,
                     reasons: Runs.reasonList(reasons), issues: [], logPath: nil, state: state)
        }
        let runs = [  // newest first
            run("#5: approved"),                                  // the status's PR
            run("#5: approved"),                                  // an earlier fix: the status's PR is taken
            run("#4: PR #11 is merged", tier: "housekeeping"),
            run("#4: review of PR #11 has findings (round 1)", tier: "review"),
            run("#4: approved"),                                  // opened #11
            run("#4: approved", state: .stopped),                 // stopped: none
            run("#4: approved"),                                  // opened none: #11 is taken
            run("#4: PR #10 is closed", tier: "housekeeping"),
            run("#4: approved"),                                  // opened #10
            run("#6: approved, with #4"),                         // #4's #10 is taken, #6 has none
        ]
        XCTAssertEqual(HistoryRow.prs(of: runs, status: status), [[21], [], [11], [11], [11], [], [], [10], [10], []])
        // One session's rounds, resumed after bugflow's update: one fix, each round with its PR.
        let rounds = [1, 0].map { round in
            FixerRun(app: "App", session: "s7", round: round, started: nil, tier: "large", reasons: ["#7: approved"],
                     issues: [], logPath: nil, state: .finished)
        }
        XCTAssertEqual(HistoryRow.prs(of: [run("#7: review of PR #12 has findings (round 1)", tier: "review")] + rounds,
                                      status: status), [[12], [12], [12]])
        // An issue's page: the status's when listed, else by its ref, a bug repo's or the code repo's.
        XCTAssertEqual(status.issueURL("#5")?.absoluteString, "https://github.com/me/bugs/issues/5")
        XCTAssertEqual(status.issueURL("#4")?.absoluteString, "https://github.com/me/bugs/issues/4")
        XCTAssertEqual(status.issueURL("app#3")?.absoluteString, "https://github.com/me/app/issues/3")
        XCTAssertEqual(status.prURL(9)?.absoluteString, "https://github.com/me/app/pull/9")
    }
}
