import XCTest
@testable import BugflowBar

final class MenuTextTests: XCTestCase {
    private func group(_ key: String, owner: Bool = false) -> StatusGroup { StatusGroup(key: key, label: key, owner: owner) }
    private func issue(_ number: Int, _ group: String) -> StatusIssue {
        StatusIssue(number: number, title: "", url: "u\(number)", group: group, pr: nil, size: nil)
    }
    private func pr(_ number: Int, _ group: String) -> StatusPR {
        StatusPR(number: number, title: "", url: "p\(number)", group: group, note: "", issue: nil)
    }
    private func repo(issues: [StatusIssue], prs: [StatusPR]) -> RepoStatus {
        RepoStatus(checkout: "/x", app: "App", codeRepo: nil, bugsRepo: nil, bugLabel: nil, ownerName: nil, error: nil,
                   stateDir: nil,
                   issueGroups: [group("close", owner: true), group("triage"), group("fixer"), group("fixing"), group("pr")],
                   prGroups: [group("merge", owner: true), group("fixer"), group("review"), group("checks"), group("automerge"),
                              group("draft")],
                   issues: issues, prs: prs)
    }

    /// The menu from the day this was written: seven issues with PRs open, one fixer PR with review findings.
    func testSummaryNamesWhoEachWaitsOn() {
        let status = repo(issues: [issue(69, "close")] + [73, 74, 75, 78, 79, 82, 83].map { issue($0, "pr") },
                          prs: [pr(142, "merge"), pr(173, "fixer")])
        XCTAssertEqual(status.othersSummary, "1 on the fixer · 7 on their PRs")
    }

    func testOwnerURLsAreTheOwnersIssuesThenPRs() {
        let status = repo(issues: [issue(1, "pr"), issue(2, "close"), issue(3, "close")],
                          prs: [pr(10, "merge"), pr(11, "review")])
        XCTAssertEqual(status.ownerURLs, ["u2", "u3", "p10"])
    }

    func testSummaryCountsFixerIssuesAndPRsTogetherAndUnknownKeysAsOther() {
        let status = repo(issues: [issue(1, "fixer"), issue(2, "fixing"), issue(3, "triage"), issue(4, "someday"),
                                   issue(5, "device")],
                          prs: [pr(10, "fixer"), pr(11, "review"), pr(12, "automerge"), pr(13, "draft"),
                                pr(14, "checks")])
        XCTAssertEqual(status.othersSummary,
                       "4 on the fixer · 1 in triage · 1 on Claude's review · 1 on checks · 1 merging · 1 in draft · 1 other")
    }

    func testSpanSaysTheSharedAMPMOnce() throws {
        let calendar = Calendar.current
        let start = try XCTUnwrap(calendar.date(bySettingHour: 10, minute: 35, second: 0, of: Date()))
        let end = try XCTUnwrap(calendar.date(bySettingHour: 10, minute: 54, second: 0, of: Date()))
        let span = Format.span(start, end)
        XCTAssertTrue(span.hasSuffix(Format.time.string(from: end)), span)
        // In a 12-hour locale, "10:35–10:54 AM": AM once, not after each time.
        let am = Format.time.amSymbol ?? "AM"
        XCTAssertLessThanOrEqual(span.components(separatedBy: am).count - 1, 1, span)
        XCTAssertEqual(Format.span(start, nil), Format.when(start))
    }
    private func device(_ name: String, _ state: String, installed: Bool?) -> AppDevice {
        AppDevice(name: name, state: state, why: "", installed: installed, version: nil, checked: nil, seen: nil)
    }
    private func app(_ devices: [AppDevice], updates: Bool = true, failed: String? = nil,
                     why: String = "build") -> AppStatus {
        AppStatus(name: "App", repo: "me/app", checkout: "/x", bundleId: "me.app", main: "main", commit: "abc",
                  updates: updates, devices: devices, installs: [], error: nil, failed: failed,
                  failedWhy: failed.map { _ in why }, buildLog: failed.map { _ in "/h/me--app/build.log" })
    }

    func testAppSummaryWhenMainFailedToBuild() {
        let status = app([device("dan", "update", installed: true), device("sam", "update", installed: true),
                          device("lee", "current", installed: true)], failed: "7f70e65")
        XCTAssertEqual(status.summary, "Installed on 3 of 3 devices · main at 7f70e65 didn't build, so 2 can't update")
        XCTAssertTrue(status.details.hasPrefix("main at 7f70e65 didn't build or pass its tests: /h/me--app/build.log\n"))
        XCTAssertTrue(status.needsAttention)
        // Nobody behind: the failure doesn't change the line.
        XCTAssertEqual(app([device("lee", "current", installed: true)], failed: "7f70e65").summary,
                       "Installed on 1 of 1 device · up to date")
    }

    func testAppSummaryWhenMainCantBeSigned() {
        let status = app([device("dan", "update", installed: true)], failed: "7f70e65", why: "signing")
        XCTAssertEqual(status.summary, "Installed on 1 of 1 device · main at 7f70e65 can't be signed here, so 1 can't update")
        XCTAssertTrue(status.details.contains("build it once in Xcode or Terminal"), status.details)
    }

    func testAppDecodesFailedBuild() throws {
        let json = #"{"name":"App","repo":"me/app","checkout":"/x","bundle_id":"me.app","main":"main","commit":"abc","updates":true,"devices":[],"installs":[],"failed":"7f70e65","failed_why":"signing","build_log":"/h/build.log"}"#
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let status = try decoder.decode(AppStatus.self, from: Data(json.utf8))
        XCTAssertEqual(status.failed, "7f70e65")
        XCTAssertEqual(status.failedWhy, "signing")
        XCTAssertEqual(status.buildLog, "/h/build.log")
    }

    func testAppSummaryCountsInstalledAndBehind() {
        let status = app([device("dan", "current", installed: true), device("sam", "update", installed: true),
                          device("lee", "update", installed: true), device("kim", "absent", installed: false),
                          device("pat", "held", installed: true), device("joe", "update", installed: nil)])
        XCTAssertEqual(status.summary, "Installed on 4 of 6 devices · 2 need an update · 1 held · 1 not looked at yet")
        XCTAssertTrue(status.needsAttention)
    }

    func testAppSummaryWhenWaitingForTheLock() {
        // Waiting for a device to be locked is the updates' own business: no orange dot.
        let status = app([device("dan", "current", installed: true), device("sam", "waiting", installed: true)])
        XCTAssertEqual(status.summary, "Installed on 2 of 2 devices · 1 waiting for the device to be locked")
        XCTAssertFalse(status.needsAttention)
        XCTAssertTrue(status.details.contains("sam: waiting for device to be locked"), status.details)
    }

    func testAppSummaryWhenADeviceIsNotAnswering() {
        // Only the owner can get it to answer (unlock it, wake it): an orange dot, and the reason in the details.
        let why = "its developer disk image isn't mounted (restarted?), which needs it unlocked: unlock it once on Wi-Fi"
        let lee = AppDevice(name: "lee", state: "unanswered", why: why, installed: true, version: "300",
                               checked: nil, seen: nil)
        let status = app([device("dan", "current", installed: true), lee])
        XCTAssertEqual(status.summary, "Installed on 2 of 2 devices · 1 not answering")
        XCTAssertTrue(status.needsAttention)
        XCTAssertTrue(status.details.contains("lee: not answering · build 300 · \(why)"), status.details)
    }

    func testAppSummaryWhenAllAreCurrent() {
        XCTAssertEqual(app([device("dan", "current", installed: true), device("sam", "absent", installed: false)]).summary,
                       "Installed on 1 of 2 devices · up to date")
        XCTAssertEqual(app([], updates: false).summary, "Installed by hand only (no updates turned on)")
    }

    func testRepoFindsItsAppByRepoName() {
        let repo = RepoStatus(checkout: "/elsewhere", app: "App", codeRepo: "me/app", bugsRepo: nil, bugLabel: nil,
                              ownerName: nil, error: nil, stateDir: nil, issueGroups: nil, prGroups: nil, issues: nil,
                              prs: nil)
        XCTAssertEqual(repo.app(in: [app([])])?.repo, "me/app")
        XCTAssertNil(repo.app(in: []))
    }

    /// The pause files bin/bugflow writes: there while paused, the time it was paused their own.
    func testPausedReadsTheStateDirectorysPauseFiles() throws {
        let home = NSTemporaryDirectory() + "bugflow-pause-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: home, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: home) }
        XCTAssertNil(Pausable.fixer.since(home: home))
        FileManager.default.createFile(atPath: home + "/fixer.paused", contents: Data("2026-12-04 10:00:00\n".utf8))
        XCTAssertNotNil(Pausable.fixer.since(home: home))
        XCTAssertNil(Pausable.installs.since(home: home))
        FileManager.default.createFile(atPath: home + "/apps.paused", contents: Data())
        XCTAssertNotNil(Pausable.installs.since(home: home))
        XCTAssertEqual(Pausable.allCases.map(\.rawValue), ["fixer", "installs"])   // bugflow pause's arguments
    }
}
