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
                   prGroups: [group("merge", owner: true), group("fixer"), group("review"), group("automerge"), group("draft")],
                   issues: issues, prs: prs)
    }

    /// The menu from the day this was written: seven issues with PRs open, one fixer PR with review findings.
    func testSummaryNamesWhoEachWaitsOn() {
        let status = repo(issues: [issue(69, "close")] + [73, 74, 75, 78, 79, 82, 83].map { issue($0, "pr") },
                          prs: [pr(142, "merge"), pr(173, "fixer")])
        XCTAssertEqual(status.othersSummary, "1 on the fixer · 7 on their PRs")
    }

    func testSummaryCountsFixerIssuesAndPRsTogetherAndUnknownKeysAsOther() {
        let status = repo(issues: [issue(1, "fixer"), issue(2, "fixing"), issue(3, "triage"), issue(4, "someday")],
                          prs: [pr(10, "fixer"), pr(11, "review"), pr(12, "automerge"), pr(13, "draft")])
        XCTAssertEqual(status.othersSummary,
                       "3 on the fixer · 1 in triage · 1 on Claude's review · 1 merging · 1 in draft · 1 other")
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
}
