import XCTest
@testable import BugflowBar

final class MenuTextTests: XCTestCase {
    private func step(_ key: String, _ state: Light, _ why: String = "") -> StatusStep {
        StatusStep(key: key, state: state, why: why)
    }
    private func item(_ number: Int, pr: Int? = nil, kind: String = "issue", _ states: [Light],
                      fixed: String? = nil) -> StatusItem {
        let keys = kind == "pr" ? Step.prKeys : Step.keys.filter { $0 != "device" }
        return StatusItem(kind: kind, number: number, title: "", url: "u\(number)", created: nil, pr: pr,
                          prUrl: pr.map { "p\($0)" }, steps: zip(keys, states).map { step($0, $1) }, caption: "",
                          fixed: fixed.map { FixedCommit(commit: $0, mergedAt: nil) })
    }
    private func repo(_ items: [StatusItem]) -> RepoStatus {
        RepoStatus(checkout: "/x", app: "App", codeRepo: "me/app", bugsRepo: nil, bugLabel: nil, ownerName: nil,
                   error: nil, stateDir: nil, issueGroups: nil, prGroups: nil, issues: nil, prs: nil, items: items)
    }

    func testTooltipsNameWhereAStepStands() {
        XCTAssertEqual(Step.help(StatusStep(key: "review", state: .auto, why: "Claude reviews the latest push",
                                            going: true)),
                       "Reviewing: Claude reviews the latest push")
        // Yellow but not under way: the fixer's turn, or bugflow's next check.
        XCTAssertEqual(Step.help(step("merge", .auto, "The fixer merges main in")),
                       "Merge, left to bugflow: The fixer merges main in")
        XCTAssertEqual(Step.help(step("checks", .auto, "The fixer fixes the failing checks")),
                       "Checks, left to bugflow: The fixer fixes the failing checks")
        XCTAssertEqual(Step.help(step("review", .done, "Claude's review: looks good to merge")),
                       "Reviewed: Claude's review: looks good to merge")
        // Yellow, but the PR's Claude session's (its Auto-fix), not bugflow's.
        XCTAssertEqual(Step.help(StatusStep(key: "checks", state: .auto,
                                            why: "Its Claude session's Auto-fix fixes the failing checks",
                                            by: "session")),
                       "Checks, left to its Claude session: Its Claude session's Auto-fix fixes the failing checks")
        XCTAssertEqual(Step.help(step("review", .you, "Review findings to fix")),
                       "Review, waiting on you: Review findings to fix")
        XCTAssertEqual(Step.help(step("merge", .todo, "Once it's reviewed and its checks pass")),
                       "Merge, not yet: Once it's reviewed and its checks pass")
        XCTAssertEqual(Step.help(step("screenshots", .skip, "Your own PR")),
                       "Screenshots (your 👍), skipped: Your own PR")
        XCTAssertEqual(Step.help(StatusStep(key: "checks", state: .auto, why: "Checks running", going: true)),
                       "Checks running")
        XCTAssertEqual(Step.help(step("merge", .done)), "Merged")
        XCTAssertEqual(Step.help(StatusStep(key: "risk", state: .auto, why: "Claude rates its risk", going: true)),
                       "Rating the risk: Claude rates its risk")
        XCTAssertEqual(Step.help(step("risk", .you, "High risk: read why on the PR")),
                       "Risk check, waiting on you: High risk: read why on the PR")
        XCTAssertEqual(Step.help(step("risk", .done, "Low risk")), "Risk rated: Low risk")
    }

    func testOwnerURLsGoWhereTheFirstRedStepIs() {
        let status = repo([
            item(1, [.you, .todo, .todo, .todo, .todo, .todo, .todo, .todo]),          // answer: the issue
            item(2, pr: 20, [.done, .done, .done, .done, .done, .done, .you, .todo]),  // 👍: the PR
            item(3, pr: 30, [.done, .done, .done, .auto, .auto, .todo, .todo, .todo]), // nothing for the owner
            item(4, kind: "pr", [.done, .done, .done, .done, .you]),                   // own PR: itself
        ])
        XCTAssertEqual(status.forOwner(fixing: []).map(\.link), ["u1", "p20", "u4"])
    }

    func testOpenAllOpensAPageOnce() {
        let merge: [Light] = [.done, .done, .done, .done, .done, .done, .you, .todo]
        let status = repo([
            item(1, pr: 20, merge),
            item(2, [.you, .todo, .todo, .todo, .todo, .todo, .todo, .todo]),
            item(3, pr: 20, merge),  // fixed together with #1
        ])
        XCTAssertEqual(StatusItem.pages(status.forOwner(fixing: [])), ["p20", "u2"])
    }

    func testNothingTheFixerIsOnWaitsOnTheOwner() {
        let conflicts = item(2, pr: 20, [.done, .done, .done, .done, .done, .done, .skip, .you])
        let status = repo([item(1, [.you, .todo, .todo, .todo, .todo, .todo, .todo, .todo]), conflicts])
        XCTAssertEqual(status.forOwner(fixing: ["#2"]).map(\.number), [1])
        let shown = conflicts.shown(fixing: ["#2"])
        XCTAssertFalse(shown.needsYou)
        XCTAssertEqual(shown.steps.map(\.state), [.done, .done, .done, .done, .done, .done, .skip, .auto])
        XCTAssertEqual(conflicts.shown(fixing: ["#1"]), conflicts)
        // A run names a code repo issue <name>#N: a run on the bug report #2 isn't on the code repo's #2, nor the
        // other way round.
        var own = conflicts
        own.ref = "demo#2"
        XCTAssertTrue(own.shown(fixing: ["#2"]).needsYou)
        XCTAssertFalse(own.shown(fixing: ["demo#2"]).needsYou)
        XCTAssertEqual(conflicts.shown(fixing: ["demo#2"]), conflicts)
        // The runs name a fix PR by its issue: an owner's PR #2 is never what a run is on.
        let pr = item(2, kind: "pr", [.done, .done, .done, .done, .you])
        XCTAssertEqual(pr.shown(fixing: ["#2"]), pr)
    }

    func testAGroupedFixsRowsGoInOneBox() {
        let open: [Light] = [.done, .done, .done, .auto, .todo, .todo, .todo]
        let items = [item(9, open), item(8, open), item(7, open), item(6, open), item(5, open),
                     item(4, kind: "pr", [.auto, .todo, .todo, .todo])]
        func boxes(_ items: [StatusItem], _ reasons: [String]) -> [[Int]] {
            StatusItem.together(items, reasons: reasons).map { $0.items.map(\.number) }
        }
        // The session going fixes #5 with #7 and #9: one box where #9 is, #7 and #5 under it.
        XCTAssertEqual(boxes(items, ["#5: approved, with #7, #9"]), [[9, 7, 5], [8], [6], [4]])
        // Still one box once that session is resumed.
        XCTAssertEqual(boxes(items, ["#5: approved, with #7, #9 (resumed after bugflow's update)"]),
                       [[9, 7, 5], [8], [6], [4]])
        // A close-out names each merged fix: none of them goes with another.
        XCTAssertEqual(boxes(items, ["#6: PR #60 is merged", "#8: PR #80 is merged"]),
                       [[9], [8], [7], [6], [5], [4]])
        XCTAssertEqual(boxes(items, []).count, 6)
        // Pushed, they share its PR; one fixed already, or the owner's PR #4, stays out.
        let pushed = [item(9, pr: 50, open), item(8, pr: 80, open), item(7, pr: 50, open),
                      item(5, pr: 50, open, fixed: "abc"), item(4, pr: 4, kind: "pr", [.auto, .todo, .todo, .todo])]
        XCTAssertEqual(boxes(pushed, []), [[9, 7], [8], [5], [4]])
        // A code repo issue #7 isn't the bug report #7 the session names.
        var own = item(7, open)
        own.ref = "demo#7"
        XCTAssertEqual(boxes([item(9, open), own, item(5, open)], ["#5: approved, with #7, #9"]), [[9, 5], [7]])
        // Lined up, not started: the status names each one's group by its first issue.
        func lined(_ n: Int, _ lead: String?) -> StatusItem {
            var it = item(n, [.done, .done, .auto, .todo, .todo, .todo, .todo])
            it.fixGroup = lead
            return it
        }
        XCTAssertEqual(boxes([lined(9, "#5"), lined(8, nil), lined(7, "#7"), lined(6, "#7"), lined(5, "#5")], []),
                       [[9, 5], [8], [7, 6]])
    }

    func testASessionOnOneIssueOfABoxIsOnTheWholeBox() {
        let open: [Light] = [.done, .done, .done, .auto, .you, .todo, .todo]
        let items = [item(9, pr: 50, open), item(8, open), item(7, pr: 50, open)]
        func run(_ session: String, _ reason: String) -> FixerRun {
            FixerRun(app: "App", session: session, started: nil, reasons: [reason],
                     issues: Runs.issues(in: [reason]), state: .running)
        }
        // A review of the group's PR names its first issue only.
        let review = run("r", "#7: review of PR #50 at abc")
        XCTAssertEqual(StatusItem.fixing(items, running: [review]), ["#7", "#9"])
        XCTAssertEqual(StatusItem.run(for: items[0], in: items, running: [review])?.session, "r")
        XCTAssertNil(StatusItem.run(for: items[1], in: items, running: [review]))
        XCTAssertFalse(repo(items).forOwner(fixing: StatusItem.fixing(items, running: [review])).contains {
            $0.number == 9 })
        XCTAssertEqual(StatusItem.fixing(items, running: []), [])
        // A session on #8 alone is on #8 alone.
        XCTAssertEqual(StatusItem.fixing(items, running: [run("f", "#8: approved")]), ["#8"])
    }

    func testAQuietProjectIsLeftOut() {
        let now = Date()
        func ran(hoursAgo: Double, state: FixerRun.State = .finished) -> RepoRuns {
            let at = now.addingTimeInterval(-hoursAgo * 3600)
            var run = FixerRun(app: "App", session: "s", started: at.addingTimeInterval(-600), reasons: [], issues: [],
                               state: state)
            if state != .running { run.ended = at }
            return RepoRuns(all: [run])
        }
        let empty = repo([])
        XCTAssertFalse(empty.shown(apps: [], runs: nil, now: now))
        XCTAssertFalse(empty.shown(apps: [], runs: RepoRuns(), now: now))
        XCTAssertTrue(empty.shown(apps: [], runs: ran(hoursAgo: 71), now: now))
        XCTAssertFalse(empty.shown(apps: [], runs: ran(hoursAgo: 73), now: now))
        // A run going now, however long ago it started.
        XCTAssertTrue(empty.shown(apps: [], runs: ran(hoursAgo: 100, state: .running), now: now))
        // Something open shows it, however long the fixer has been idle.
        let open: [Light] = [.done, .you, .todo, .todo, .todo, .todo, .todo]
        XCTAssertTrue(repo([item(5, open)]).shown(apps: [], runs: nil, now: now))
        // So does a status it can't read, or one with no steps.
        let broken = RepoStatus(checkout: "/x", app: "App", codeRepo: nil, bugsRepo: nil, bugLabel: nil, ownerName: nil,
                                error: "no access", stateDir: nil, issueGroups: nil, prGroups: nil, issues: nil, prs: nil)
        XCTAssertTrue(broken.shown(apps: [], runs: nil, now: now))
        // A PR merged, or the repo registered, in the last 72 hours keeps it too.
        func iso(hoursAgo: Double) -> String {
            ISO8601DateFormatter().string(from: now.addingTimeInterval(-hoursAgo * 3600))
        }
        var merged = empty
        merged.lastMerged = iso(hoursAgo: 71)
        XCTAssertTrue(merged.shown(apps: [], runs: nil, now: now))
        merged.lastMerged = iso(hoursAgo: 73)
        XCTAssertFalse(merged.shown(apps: [], runs: nil, now: now))
        var registered = empty
        registered.registered = iso(hoursAgo: 2)
        XCTAssertTrue(registered.shown(apps: [], runs: nil, now: now))
        registered.registered = iso(hoursAgo: 100)
        XCTAssertFalse(registered.shown(apps: [], runs: ran(hoursAgo: 80), now: now))
        // As status --json says them.
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let decoded = try? decoder.decode(RepoStatus.self, from: Data(
            #"{"checkout": "/a", "last_merged": "2026-12-23T02:04:04Z", "registered": "2026-12-23T02:01:00Z"}"#.utf8))
        XCTAssertEqual(decoded?.lastMerged, "2026-12-23T02:04:04Z")
        XCTAssertEqual(decoded?.registered, "2026-12-23T02:01:00Z")
        // And an app with a device behind or not answering (the menubar icon's dot), but not one that's current.
        XCTAssertFalse(empty.shown(apps: [app([device("Phone", "current", installed: true)])], runs: nil, now: now))
        XCTAssertTrue(empty.shown(apps: [app([device("Phone", "update", installed: true)])], runs: nil, now: now))
        XCTAssertTrue(empty.shown(apps: [app([device("Phone", "unanswered", installed: true)])], runs: nil, now: now))
    }

    func testASessionOnACodeRepoIssueIsOnThatRowNotTheBugReportWithItsNumber() {
        let open: [Light] = [.done, .done, .done, .auto, .you, .todo, .todo]
        var own = item(9, pr: 90, open)
        own.ref = "demo#9"
        var ownMate = item(4, pr: 90, open)
        ownMate.ref = "demo#4"
        let bug = item(9, pr: 50, open)
        let items = [bug, own, ownMate, item(8, open)]
        func run(_ session: String, _ reason: String) -> FixerRun {
            FixerRun(app: "App", session: session, started: nil, reasons: [reason],
                     issues: Runs.issues(in: [reason]), state: .running)
        }
        // A run on the code repo's #9 is on its row (and the one sharing its PR), not on the bug report #9.
        let fix = run("c", "demo#9: review findings on PR #90")
        XCTAssertEqual(fix.issueRefs, ["demo#9"])
        XCTAssertEqual(StatusItem.fixing(items, running: [fix]), ["demo#9", "demo#4"])
        XCTAssertEqual(StatusItem.run(for: own, in: items, running: [fix])?.session, "c")
        XCTAssertEqual(StatusItem.run(for: ownMate, in: items, running: [fix])?.session, "c")
        XCTAssertNil(StatusItem.run(for: bug, in: items, running: [fix]))
        XCTAssertEqual(repo(items).forOwner(fixing: StatusItem.fixing(items, running: [fix])).map(\.name),
                       ["#9", "#8"])
        // And a run on the bug report #9 is on its row alone.
        let other = run("b", "#9: review findings on PR #50")
        XCTAssertEqual(StatusItem.fixing(items, running: [other]), ["#9"])
        XCTAssertEqual(StatusItem.run(for: bug, in: items, running: [fix, other])?.session, "b")
        XCTAssertEqual(StatusItem.run(for: own, in: items, running: [fix, other])?.session, "c")
        XCTAssertNil(StatusItem.run(for: own, in: items, running: [other]))
        // A grouped fix of code repo issues names its others as <name>#N too.
        let pair = [item(7, open), item(3, open)].map { var it = $0; it.ref = "demo#\($0.number)"; return it }
        let grouped = run("g", "demo#3: approved, with demo#7")
        XCTAssertEqual(StatusItem.together(pair + [item(7, open)], reasons: grouped.reasons).map { $0.items.map(\.name) },
                       [["demo#7", "demo#3"], ["#7"]])
        XCTAssertEqual(StatusItem.fixing(pair + [item(7, open)], running: [grouped]), ["demo#3", "demo#7"])
    }

    func testStripLeavesAPRsTriageAndApprovalEmpty() {
        let slots = Step.slots(item(4, kind: "pr", [.auto, .done, .todo, .skip, .todo]))
        XCTAssertEqual(slots.map { $0?.state }, [nil, nil, nil, nil, .auto, .done, .todo, .skip, .todo])
        // A bugflow from before the risk check had a slot of its own sends none: the slot stays empty.
        var old = item(5, kind: "pr", [.auto, .done, .todo, .skip, .todo])
        old.steps.removeAll { $0.key == "risk" }
        XCTAssertEqual(Step.slots(old).map { $0?.state }, [nil, nil, nil, nil, .auto, .done, nil, .skip, .todo])
    }

    func testStripLeavesDeviceDataEmptyWhereTriageNeverAskedForIt() {
        let plain = item(5, [.done, .you, .todo, .todo, .todo, .todo, .todo, .todo])
        XCTAssertEqual(Step.slots(plain).map { $0?.state },
                       [.done, nil, .you, .todo, .todo, .todo, .todo, .todo, .todo])
        var asked = plain
        asked.steps.insert(step("device", .auto, "The fixer pulls the data from the device triage named"), at: 1)
        XCTAssertEqual(Step.slots(asked).map { $0?.key }, Step.keys)
        XCTAssertEqual(Step.help(asked.steps[1]),
                       "Device data, left to bugflow: The fixer pulls the data from the device triage named")
    }

    func testDevicesLightUpAsTheFixReachesThem() {
        var has = device("dan", "current", installed: true)
        has.contains = ["m1"]
        let devices = [has, device("sam", "held", installed: true), device("lee", "waiting", installed: true),
                       device("kim", "update", installed: true), device("old", "absent", installed: false)]
        let fixed = item(5, pr: 50, Array(repeating: .done, count: 7), fixed: "m1")
        let lights = Devices.lights(fixed, app(devices))
        XCTAssertEqual(lights.map(\.name), ["dan", "sam", "lee", "kim"])   // no developer build, no column
        XCTAssertEqual(lights.map(\.light), [.done, .skip, .auto, .auto])
        XCTAssertTrue(Devices.waiting(fixed, app(devices)))
        XCTAssertEqual(Devices.caption(lights), "Merged · once it's locked: lee · next update: kim · has it: dan")
        XCTAssertEqual(lights.map(\.blink), [false, false, false, false])   // waiting is steady yellow
        // Being installed on now: it blinks.
        let installing = Devices.lights(fixed, app(devices), installing: ["me/app\nkim"])
        XCTAssertEqual(installing.map(\.blink), [false, false, false, true])
        XCTAssertEqual(installing.last?.reason, "installing now")
        let unanswered = Devices.lights(fixed, app([has, device("pat", "unanswered", installed: true)]))
        XCTAssertEqual(unanswered.map(\.light), [.done, .you])
        XCTAssertEqual(Devices.caption(unanswered), "Merged · not answering: pat · has it: dan")
        // Off the network now: yellow and one reason, whether or not it was asked before it left. Held stays held, a
        // main that doesn't build is still what's in the way, and one on the network not answering is still red.
        let away = ["unanswered", "update", "waiting", "held"].map { state -> AppDevice in
            var gone = device(state, state, installed: true)
            gone.reachable = false
            return gone
        }
        var here = device("pat", "unanswered", installed: true)
        here.reachable = true
        let gone = Devices.lights(fixed, app(away + [here]))
        XCTAssertEqual(gone.map(\.light), [.auto, .auto, .auto, .skip, .you])
        XCTAssertEqual(Devices.caption(gone),
                       "Merged · not answering: pat · once it's back on the network: unanswered, update, waiting")
        var broken = app([away[1]])
        broken.failed = "abc1234"
        XCTAssertEqual(Devices.lights(fixed, broken).map(\.reason),
                       ["once main builds (it doesn't at abc1234: the fixer is on it)"])
        XCTAssertEqual(Devices.short(["dan", "stella", "simon", "sim2", "Mo"]),
                       ["dan": "Da", "stella": "St", "simon": "Simo", "sim2": "Sim2", "Mo": "Mo"])
        // The only Android device is "An"; two go by their own names.
        XCTAssertEqual(Devices.short(["mommo", "moto"], android: ["moto"]), ["mommo": "Mo", "moto": "An"])
        XCTAssertEqual(Devices.short(["andy", "moto"], android: ["moto"]), ["andy": "Andy", "moto": "Andr"])
        XCTAssertEqual(Devices.short(["pixel", "moto"], android: ["pixel", "moto"]), ["pixel": "Pi", "moto": "Mo"])
        var moto = device("moto", "current", installed: true)
        moto.android = true
        XCTAssertEqual(Devices.lights(fixed, app([has, moto])).map(\.android), [false, true])

        // Every device has it: it leaves the list.
        XCTAssertFalse(Devices.waiting(fixed, app([has])))
        // The rest are held: they don't keep it listed either.
        XCTAssertFalse(Devices.waiting(fixed, app([has, device("sam", "held", installed: true)])))
        XCTAssertTrue(repo([fixed]).visible(apps: [app([has, device("sam", "held", installed: true)])]).isEmpty)
        XCTAssertTrue(repo([fixed]).visible(apps: [app([has])]).isEmpty)
        // Not merged yet: every device waits on it, and it stays.
        let open = item(6, [.done, .you, .todo, .todo, .todo, .todo, .todo, .todo])
        XCTAssertEqual(Devices.lights(open, app([has])).map(\.light), [.todo])
        XCTAssertEqual(repo([open, fixed]).visible(apps: [app([has])]).map(\.number), [6])
        // No updates: no devices, and a fix leaves the list once it's closed.
        XCTAssertTrue(Devices.targets(app([has], updates: false)).isEmpty)
        XCTAssertFalse(Devices.waiting(fixed, app([has], updates: false)))

        // The owner's own PR, merged: listed like a fix until every device has it.
        let mine = item(7, kind: "pr", [.done, .done, .done, .skip, .done], fixed: "m9")
        XCTAssertEqual(repo([mine, fixed]).visible(apps: [app([has])]).map(\.number), [7])
        XCTAssertEqual(Devices.caption(Devices.lights(mine, app([has]))), "Merged · next update: dan")
    }

    func testABuildBugflowDidntInstallKeepsWhatMergedSinceListed() throws {
        // From Xcode, say: no merge ends that hold, so what merged since the last install from here stays, in red.
        let json = #"{"name":"dan","state":"held","why":"","installed":true,"version":"1","contains":[],"had":["m0"]}"#
        let dan = try JSONDecoder().decode(AppDevice.self, from: Data(json.utf8))
        let before = item(4, kind: "pr", [.done, .done, .done, .skip, .done], fixed: "m0")
        let since = item(5, kind: "pr", [.done, .done, .done, .skip, .done], fixed: "m1")
        XCTAssertEqual(repo([since, before]).visible(apps: [app([dan])]).map(\.number), [5])
        let lights = Devices.lights(since, app([dan]))
        XCTAssertEqual(lights.map(\.light), [.you])
        XCTAssertEqual(Devices.caption(lights), "Merged · held by build 1, not installed by bugflow: dan")
        XCTAssertEqual(Devices.lights(before, app([dan])).map(\.light), [.skip])
        // Install now: it's on its way.
        XCTAssertEqual(Devices.lights(since, app([dan]), installing: ["me/app\ndan"]).map(\.reason), ["installing now"])
    }

    func testAFixTheDevicesWerentAskedAboutIsListedAsChecking() {
        // A fix closed since the devices last answered (merged before it): their answer says nothing of m1.
        var current = device("dan", "current", installed: true)
        current.contains = []
        var early = app([current])
        early.asked = []
        early.read = Date(timeIntervalSince1970: 1_800_000_000)   // 2027-01-15T08:00:00Z
        let fixed = item(5, pr: 50, Array(repeating: .done, count: 7), fixed: "m1")
        let open = item(6, [.done, .you, .todo, .todo, .todo, .todo, .todo, .todo])
        XCTAssertFalse(Devices.known(fixed, early))
        // Listed, not shown as missing from devices that may have it: gray lights, and the caption says why.
        XCTAssertEqual(repo([open, fixed]).visible(apps: [early]).map(\.number), [6, 5])
        let lights = Devices.lights(fixed, early)
        XCTAssertEqual(lights.map(\.light), [.todo])
        XCTAssertEqual(Devices.caption(lights), "Merged · checking which devices have it")
        // With bugflow's own column beside, which knows by itself: its reason stands after.
        var two = app([current, device("sam", "update", installed: true)])
        two.asked = early.asked
        two.read = early.read
        let here = Devices.lights(fixed, two, running: RunningBugflow(checkout: "/b", commit: "c1", contains: []))
        XCTAssertEqual(here.map(\.light), [.todo, .todo, .you])
        XCTAssertEqual(Devices.caption(here),
                       "Merged · checking which devices have it · not running here yet: bugflow update")
        // Asked about it: the answer stands, and dan doesn't have it.
        var asked = early
        asked.asked = ["m1"]
        XCTAssertEqual(repo([open, fixed]).visible(apps: [asked]).map(\.number), [6, 5])
        XCTAssertEqual(Devices.lights(fixed, asked).map(\.light), [.auto])
        // Merged after the devices answered: none had it then, so it's listed without asking again.
        let merged = { (at: String) in
            StatusItem(kind: "issue", number: 7, title: "", url: "u7", created: nil, pr: 70, prUrl: "p70",
                       steps: [], caption: "", fixed: FixedCommit(commit: "m2", mergedAt: at))
        }
        XCTAssertTrue(Devices.known(merged("2027-01-15T08:00:01Z"), early))
        XCTAssertFalse(Devices.known(merged("2027-01-15T07:59:59Z"), early))
        // No answer about what was asked (the snapshot): the devices' contains is taken as it is.
        XCTAssertTrue(Devices.known(fixed, app([current])))
    }

    func testBugflowsOwnColumnLightsUpOnceItRunsHere() throws {
        let running = RunningBugflow(checkout: "/Users/x/bugflow", commit: "c7280e5abc", contains: ["m1"])
        var status = repo([])
        status.running = running
        let here = item(20, kind: "pr", [.done, .done, .done, .done, .done], fixed: "m1")
        let behind = item(21, kind: "pr", [.done, .done, .done, .done, .done], fixed: "m2")
        let open = item(22, kind: "pr", [.done, .auto, .todo, .skip, .todo])
        // No app, so no devices: the one column is the bugflow running here.
        XCTAssertEqual(Devices.columns(nil, running: running), 1)
        XCTAssertEqual(Devices.lights(here, nil, running: running).map(\.light), [.done])
        let red = Devices.lights(behind, nil, running: running)
        XCTAssertEqual(red.map(\.light), [.you])
        XCTAssertEqual(Devices.caption(red), "Merged · not running here yet: bugflow update")
        XCTAssertEqual(red[0].why, "bugflow on this Mac (/Users/x/bugflow, at c7280e5) doesn't have it yet: "
                       + "bugflow update brings it here")
        XCTAssertEqual(Devices.lights(open, nil, running: running).map(\.light), [.todo])
        // Due to update itself: yellow. Red only where that takes the owner.
        let states: [(update: String, light: Light, caption: String)] = [
            ("waiting", .auto, "Merged · updates itself once main's tests pass"),
            ("passed", .auto, "Merged · updates itself in a minute or so"),
            ("updating", .auto, "Merged · updating now"),
            ("tests", .you, "Merged · not running here yet: main's tests failed"),
            ("failed", .you, "Merged · update failed: bugflow update"),
            ("paused", .you, "Merged · not running here yet: the fixer is paused"),
            ("off", .you, "Merged · not running here yet: bugflow update"),
        ]
        for state in states {
            var at = running
            at.update = state.update
            let lights = Devices.lights(behind, nil, running: at)
            XCTAssertEqual(lights.map(\.light), [state.light], state.update)
            XCTAssertEqual(lights.map(\.blink), [state.update == "updating"], state.update)
            XCTAssertEqual(Devices.caption(lights), state.caption)
            XCTAssertEqual(Devices.lights(here, nil, running: at).map(\.light), [.done], state.update)
        }
        // Merged and running here: off the list.
        status.items = [here, behind, open]
        XCTAssertEqual(status.visible(apps: []).map(\.number), [21, 22])
        // With devices too (not bugflow's case, but it holds): both, the bugflow light last.
        var has = device("dan", "current", installed: true)
        has.contains = ["m2"]
        let both = Devices.lights(behind, app([has]), running: running)
        XCTAssertEqual(both.map(\.light), [.done, .you])
        XCTAssertEqual(Devices.caption(both), "Merged · not running here yet: bugflow update · has it: dan")

        let json = #"[{"checkout":"/b","app":"bugflow","code_repo":"me/bugflow","error":null,"items":[],"running":{"checkout":"/b","commit":"c7280e5abc","contains":["m1"]}}]"#
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let decoded = try decoder.decode([RepoStatus].self, from: Data(json.utf8))
        XCTAssertEqual(decoded.first?.running, RunningBugflow(checkout: "/b", commit: "c7280e5abc", contains: ["m1"]))
        let due = json.replacingOccurrences(of: #""contains":["m1"]"#, with: #""contains":["m1"],"update":"waiting""#)
        XCTAssertEqual(try decoder.decode([RepoStatus].self, from: Data(due.utf8)).first?.running?.update, "waiting")
    }

    func testItemsDecodeFromTheRunnersJSON() throws {
        let json = """
        {"kind": "issue", "number": 7, "title": "Crash", "url": "u7", "created": "2026-12-01T00:00:00Z", "pr": 70,
         "pr_url": "p70", "caption": "👍 to merge", "fixed": null,
         "steps": [{"key": "triage", "state": "done", "why": ""}, {"key": "screenshots", "state": "you", "why": "👍"}]}
        """
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let item = try decoder.decode(StatusItem.self, from: Data(json.utf8))
        XCTAssertEqual(item.prUrl, "p70")
        XCTAssertTrue(item.needsYou)
        XCTAssertEqual(item.link, "p70")
        XCTAssertEqual(item.name, "#7")
        XCTAssertTrue(item.inBugsRepo)
        // One of the code repo's own issues (code_issues): named by its ref, and no run names it by number.
        let own = try decoder.decode(StatusItem.self, from: Data(json.replacingOccurrences(
            of: #""number": 7,"#, with: #""number": 7, "ref": "demo#7","#).utf8))
        XCTAssertEqual(own.name, "demo#7")
        XCTAssertFalse(own.inBugsRepo)
        XCTAssertNotEqual(own.id, item.id)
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

    func testDeviceNames() throws {
        let json = """
        {"name": "Demo", "repo": "me/app", "checkout": "/x", "bundle_id": "me.app", "main": "main", "commit": "abc",
         "updates": true, "own_name": "Demo", "installs": [], "error": null, "devices": [
          {"name": "sam", "state": "current", "why": "", "installed": true, "version": "767", "checked": null,
           "seen": null, "shown": "Sam's 360", "display_name": "Sam's 360", "pending_name": null},
          {"name": "lee", "state": "current", "why": "", "installed": true, "version": "767", "checked": null,
           "seen": null, "shown": "Demo", "display_name": "Lee360", "pending_name": "Lee360"},
          {"name": "kim", "state": "current", "why": "", "installed": true, "version": "767", "checked": null,
           "seen": null, "shown": "Demo", "display_name": null, "pending_name": null}]}
        """
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let status = try decoder.decode(AppStatus.self, from: Data(json.utf8))
        XCTAssertEqual(status.ownName, "Demo")
        let texts = status.devices.map { $0.nameText(own: "Demo") }
        XCTAssertEqual(texts, ["shows \u{201C}Sam's 360\u{201D}", "\u{201C}Lee360\u{201D} at its next install", nil])
        XCTAssertTrue(status.details.contains("sam: up to date · build 767 · shows \u{201C}Sam's 360\u{201D}"))
        // From a bugflow from before the names: nothing to say.
        XCTAssertNil(device("lee", "current", installed: true).nameText(own: "App"))
        // Named, and nothing has said what it shows yet.
        var lee = device("lee", "current", installed: true)
        lee.displayName = "Lee360"
        XCTAssertEqual(lee.nameText(own: "App"), "named \u{201C}Lee360\u{201D}")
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

    func testThisMacWaitsForItsWindowNotForALock() {
        let status = app([device("dan", "waiting", installed: true), device("mac", "waiting", installed: true)])
        XCTAssertEqual(status.summary, "Installed on 2 of 2 devices · 1 waiting for the device to be locked"
                       + " · this Mac waiting for its window to close")
        XCTAssertEqual(status.stateText(status.devices[1]), "waiting for its window to close")
        XCTAssertEqual(app([device("mac", "waiting", installed: true)]).summary,
                       "Installed on 1 of 1 device · this Mac waiting for its window to close")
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

    /// Pause optimizer shows with a repo the optimizer is on for (status --json's optimizes; one from a bugflow from
    /// before it said counts as on, one that couldn't be read doesn't), or while it's paused.
    func testPauseOptimizerShowsOnlyWhereTheOptimizerIsOn() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        func repos(_ json: String) throws -> [RepoStatus] { try decoder.decode([RepoStatus].self, from: Data(json.utf8)) }
        let off = try repos(#"[{"checkout": "/a", "optimizes": false}, {"checkout": "/b", "error": "no bugflow.json"}]"#)
        XCTAssertFalse(Store.optimizerShown(repos: off, paused: false))
        XCTAssertTrue(Store.optimizerShown(repos: off, paused: true))
        XCTAssertTrue(Store.optimizerShown(repos: try repos(#"[{"checkout": "/a", "optimizes": true}]"#), paused: false))
        XCTAssertTrue(Store.optimizerShown(repos: try repos(#"[{"checkout": "/a"}]"#), paused: false))
        XCTAssertFalse(Store.optimizerShown(repos: [], paused: false))
    }

    /// The Pause buttons say how many are going now, and nothing of it with none.
    func testPauseTitleCountsWhatIsGoing() {
        XCTAssertEqual(Pausable.allCases.map { $0.pauseTitle(going: 0) },
                       ["Pause fixer", "Pause installs", "Pause optimizer"])
        XCTAssertEqual(Pausable.allCases.map { $0.pauseTitle(going: 1) },
                       ["Pause 1 fixer", "Pause 1 install", "Pause 1 optimizer"])
        XCTAssertEqual(Pausable.allCases.map { $0.pauseTitle(going: 3) },
                       ["Pause 3 fixers", "Pause 3 installs", "Pause 3 optimizers"])
    }

    func testOptimizerSessionsArentCountedAsFixers() {
        let runs = ["small", "review", "optimize"].map {
            FixerRun(app: "App", session: $0, started: nil, tier: $0, reasons: [], issues: [], state: .running)
        }
        XCTAssertEqual(Store.sessions(of: .fixer, in: runs), 2)
        XCTAssertEqual(Store.sessions(of: .optimizer, in: runs), 1)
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
        XCTAssertNil(Pausable.optimizer.since(home: home))
        FileManager.default.createFile(atPath: home + "/optimizer.paused", contents: Data())
        XCTAssertNotNil(Pausable.optimizer.since(home: home))
        XCTAssertEqual(Pausable.allCases.map(\.rawValue), ["fixer", "installs", "optimizer"])   // bugflow pause's arguments
    }

    /// An install goes on when the app is relaunched: the new one reads it from the install lock, while its holder lives.
    func testInstallGoingIsReadFromTheLock() throws {
        let home = NSTemporaryDirectory() + "bugflow-test-" + UUID().uuidString
        let lock = home + "/install.lock"
        try FileManager.default.createDirectory(atPath: lock, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: home) }
        XCTAssertEqual(Store.installingNow(home: home), [])
        try #"{"repo": "me/app", "devices": ["kim"]}"#.write(toFile: lock + "/installing", atomically: true, encoding: .utf8)
        try "\(getpid())".write(toFile: lock + "/pid", atomically: true, encoding: .utf8)
        XCTAssertEqual(Store.installingNow(home: home), [Store.key(repo: "me/app", device: "kim")])
        try "99999999".write(toFile: lock + "/pid", atomically: true, encoding: .utf8)
        XCTAssertEqual(Store.installingNow(home: home), [])
    }

    /// GitHub's limit used up: status --json says until when, and the menu says it once.
    func testLimitedUntil() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let repos = try decoder.decode([RepoStatus].self, from: Data(
            #"[{"checkout": "/a", "items": [], "limited_until": 1798823246}, {"checkout": "/b", "items": []}]"#.utf8))
        XCTAssertEqual(repos.map(\.limitedUntil), [1798823246, nil])
        XCTAssertEqual(LimitWarning.title(Date(timeIntervalSince1970: 1798823246), timeZone: TimeZone(identifier: "America/Los_Angeles")!),
                       "GitHub's rate limit is used up until 9:07 AM")
    }
}
