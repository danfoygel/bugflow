import XCTest
@testable import BugflowBar

final class ProjectStatsTests: XCTestCase {
    private var calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "America/Los_Angeles")!
        return calendar
    }()

    private func date(_ text: String) -> Date { ISO8601DateFormatter().date(from: text)! }

    private func run(_ started: String, minutes: Double, cost: Double, ended: Bool = true) -> FixerRun {
        let start = date(started)
        return FixerRun(app: "App", session: started, started: start, reasons: [], issues: [],
                        ended: ended ? start.addingTimeInterval(minutes * 60) : nil,
                        state: ended ? .finished : .running, costValue: ended ? cost : nil, costSoFar: cost)
    }

    func testThirtyDaysOnBothSides() throws {
        let json = """
        {"/Users/sam/my_app": {"issues": ["2026-12-25T18:00:00Z", "2026-11-26T08:00:00Z", "2026-11-26T07:59:00Z"],
          "prs": ["2026-12-25T07:00:00Z"], "runs": [{"at": "2026-12-25T18:00:00Z", "cost": 0.5, "secs": 60}]}}
        """
        let github = try XCTUnwrap(try GitHubStats.decode(Data(json.utf8))["/Users/sam/my_app"])
        let stats = ProjectStats.of(github, runs: [
            run("2026-12-25T17:00:00Z", minutes: 90, cost: 3),
            run("2026-12-25T19:00:00Z", minutes: 5, cost: 7, ended: false),   // going: counts once it ends
            run("2026-10-01T17:00:00Z", minutes: 90, cost: 100),              // before the window
        ], now: date("2026-12-25T20:00:00Z"), calendar: calendar)
        // The window's first day is November 26 here: 7:59 UTC is still the 25th.
        XCTAssertEqual(stats.issues, 2)
        XCTAssertEqual(stats.prs, 1)
        XCTAssertEqual(stats.seconds, 91 * 60)
        XCTAssertEqual(stats.cost, 3.5, accuracy: 0.001)
        XCTAssertEqual(stats.activity.count, 30)
        XCTAssertEqual(stats.activity.first, 1)
        XCTAssertEqual(stats.activity.last, 3)       // an issue, a run on GitHub and one here
        XCTAssertEqual(stats.activity[28], 1)        // the PR: 11 PM the day before
        XCTAssertEqual(stats.activity.reduce(0, +), 5)
    }

    func testFigures() {
        XCTAssertEqual(ProjectStats.counted(1, "PR"), "1 PR")
        XCTAssertEqual(ProjectStats.counted(0, "issue"), "0 issues")
        XCTAssertEqual(ProjectStats.time(5 * 3600 + 300), "5h")
        XCTAssertEqual(ProjectStats.time(41.6 * 3600), "42h")
        XCTAssertEqual(ProjectStats.dollars(3.456), "$3.46")
        XCTAssertEqual(ProjectStats.dollars(86.7), "$87")
    }
}
