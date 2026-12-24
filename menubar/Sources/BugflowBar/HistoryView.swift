import SwiftUI

/// What the history window's menu picks, kept as a string (`historyRepo`): all repos' runs (""), one repo's (its
/// checkout, an absolute path, so never `optimizer`), or the optimizer's across all repos.
struct HistoryFilter {
    static let optimizer = "optimizer"

    let picked: String

    func includes(checkout: String) -> Bool { picked.isEmpty || picked == Self.optimizer || checkout == picked }
    func includes(steps: [RunStep]) -> Bool { picked != Self.optimizer || steps.contains(.optimize) }
    /// Whether it still picks something: a repo since unregistered doesn't.
    func valid(checkouts: [String]) -> Bool {
        picked.isEmpty || picked == Self.optimizer || checkouts.contains(picked)
    }
}

/// Every fixer run runs.log has, newest first, for one repo, all of them, or only the optimizer's: what each did, what
/// it cost, and its stream (View) or its session in the desktop app (Open). One flat list by start time: the local
/// review's sessions (risk checks, reviews) are rows of their own like any other. Above them, the sessions still to
/// come: those the run going now has lined up, and approved issues the next check will pick up.
struct HistoryView: View {
    @EnvironmentObject var store: Store
    @Environment(\.openWindow) private var openWindow
    /// What's shown (HistoryFilter.picked); a repo's Runs link sets it before opening the window.
    @AppStorage("historyRepo") private var repo = ""
    @State private var selection: HistoryRow.ID?

    private var filter: HistoryFilter { HistoryFilter(picked: repo) }
    /// The repos whose rows are shown: the one picked, or all of them.
    private var shown: [RepoStatus] { store.repos.filter { filter.includes(checkout: $0.checkout) } }

    private var rows: [HistoryRow] {
        // The last to start at the top, so the next one sits just above the run going now.
        let queued = shown.flatMap { status in
            // Yet to start: only the PRs its reasons name (a fix has opened none yet).
            queue(status).reversed().map { queued in
                HistoryRow(checkout: status.checkout, item: .queued(queued), prs: queued.prNumbers)
            }
        }
        let runs = shown
            .flatMap { status in
                let all = (store.runs[status.checkout]?.all ?? [])
                    .sorted { ($0.started ?? .distantPast) > ($1.started ?? .distantPast) }
                return zip(all, HistoryRow.prs(of: all, status: status)).map { run, prs in
                    HistoryRow(checkout: status.checkout, item: .run(run), prs: prs)
                }
            }
            .sorted { ($0.run?.started ?? .distantPast) > ($1.run?.started ?? .distantPast) }
        return (queued + runs).filter { filter.includes(steps: $0.steps) }
    }

    /// A repo's sessions still to come, next first (RepoRuns.queue).
    private func queue(_ status: RepoStatus) -> [QueuedRun] {
        (store.runs[status.checkout] ?? RepoRuns())
            .queue(app: status.name, issues: status.allIssues, since: store.refreshed ?? .distantFuture)
    }

    var body: some View {
        let rows = self.rows
        // One repo's rows (one picked, or only one registered) all name it: no Repo column then.
        let manyRepos = shown.count > 1
        VStack(spacing: 0) {
            header(rows)
            Divider()
            Table(rows, selection: $selection) {
                TableColumn("Started") { row in
                    HStack(spacing: 6) {
                        switch row.item {
                        case .run(let run):
                            StateIcon(run: run)
                            Text(Format.when(run.started)).monospacedDigit()
                        case .queued(let queued):
                            QueuedIcon(queued: queued)
                            Text(queued.state == .linedUp ? "Queued" : "Next check").foregroundStyle(.secondary)
                        }
                    }
                }
                .width(min: 110, ideal: 130, max: 150)
                // Hidden, not left out with an `if`: a Table's `if` needs macOS 14.4.
                TableColumn("Repo") { row in Text(row.app) }
                    .width(min: 60, ideal: 90, max: 120)
                    .defaultVisibility(manyRepos ? .automatic : .hidden)
                TableColumn("Step") { row in StepLabel(steps: row.steps) }
                    .width(min: 80, ideal: 120, max: 160)
                TableColumn("Model") { row in
                    Text(row.run?.modelName ?? "–").foregroundStyle(.secondary)
                        .help(row.tier.map { "\($0) tier" } ?? "")
                }
                .width(min: 50, ideal: 90, max: 110)
                TableColumn("Took") { row in
                    if let run = row.run, run.state == .running, run.started != nil {
                        // A run going now: how long it's been at it (the Mac's sleep left out), ticking.
                        TimelineView(.periodic(from: .now, by: 1)) { context in
                            Text(Format.running(run.elapsed(now: context.date) ?? 0)).monospacedDigit()
                        }
                    } else {
                        Text(row.run?.duration.map(Format.duration) ?? "–").monospacedDigit().foregroundStyle(.secondary)
                    }
                }
                .width(min: 40, ideal: 60, max: 80)
                TableColumn("Cost") { row in
                    if let run = row.run, run.cost == nil, let soFar = run.costShown {
                        // A run going now: its estimate so far, until its end line gives the figure.
                        Text(soFar).monospacedDigit().foregroundStyle(.secondary)
                            .help("So far, estimated from the session's stream: its own figure replaces it when it ends")
                    } else {
                        Text(row.run?.cost ?? "–").monospacedDigit()
                    }
                }
                .width(min: 40, ideal: 55, max: 70)
                TableColumn("Issues") { row in
                    let status = store.repos.first { $0.checkout == row.checkout }
                    RefLinks(links: row.issues.map { ref in
                        // Just the number: the link goes to the right repo, the tooltip names it.
                        (ref.lastIndex(of: "#").map { String(ref[$0...]) } ?? ref, status?.issueURL(ref), store.title(of: ref, in: row.checkout).map { "\(ref): \($0)" } ?? ref)
                    })
                }
                .width(min: 60, ideal: 125, max: 170)
                TableColumn("PRs") { row in
                    let status = store.repos.first { $0.checkout == row.checkout }
                    RefLinks(links: row.prs.map { number in
                        let title = status?.allPRs.first { $0.number == number }?.title
                        return ("#\(number)", status?.prURL(number), title.map { "PR #\(number): \($0)" } ?? "PR #\(number)")
                    })
                }
                .width(min: 50, ideal: 90, max: 170)
                TableColumn("Result") { row in
                    switch row.item {
                    case .run(let run):
                        Text(result(run)).lineLimit(1).help(run.summaryText ?? "")
                    case .queued(let queued):
                        Text(queued.reasons.joined(separator: "; ")).lineLimit(1).foregroundStyle(.secondary)
                    }
                }
                .width(min: 200)
            }
            .contextMenu(forSelectionType: HistoryRow.ID.self) { ids in
                if let row = rows.first(where: { ids.contains($0.id) }), let run = row.run {
                    RunActions(run: run, checkout: row.checkout)
                }
            } primaryAction: { ids in
                if let row = rows.first(where: { ids.contains($0.id) }), let run = row.run {
                    watch(run, checkout: row.checkout, with: openWindow)
                }
            }
            if let row = rows.first(where: { $0.id == selection }) {
                Divider()
                switch row.item {
                case .run(let run): Detail(run: run, checkout: row.checkout)
                case .queued(let queued):
                    // The next check is launchd's, which a pause holds; so is a lined-up session of launchd's run,
                    // but not of a run by hand.
                    QueuedDetail(queued: queued, runGoing: store.runs[row.checkout]?.current != nil,
                                 paused: store.fixerPaused != nil
                                     && (queued.state == .nextCheck || store.runs[row.checkout]?.byLaunchd == true))
                }
            }
        }
        .frame(minWidth: 640, minHeight: 360)
        .navigationTitle("Fixer runs")
        .onAppear {
            // A repo since unregistered: show them all.
            if !store.repos.isEmpty && !filter.valid(checkouts: store.repos.map(\.checkout)) { repo = "" }
        }
    }

    private func header(_ rows: [HistoryRow]) -> some View {
        HStack(spacing: 12) {
            Picker("Repo", selection: $repo) {
                Text("All repos").tag("")
                Text("Optimizer").tag(HistoryFilter.optimizer)
                Divider()
                ForEach(store.repos) { status in Text(status.name).tag(status.checkout) }
            }
            .labelsHidden()
            .fixedSize()
            Text(totals(rows)).scaledFont(.callout).foregroundStyle(.secondary)
            Spacer()
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
    }

    private func totals(_ rows: [HistoryRow]) -> String {
        let runs = rows.compactMap(\.run)
        let cost = runs.compactMap(\.costValue).reduce(0, +)
        var parts = ["\(runs.count) run\(runs.count == 1 ? "" : "s")"]
        let queued = rows.count - runs.count
        if queued > 0 { parts.append("\(queued) queued") }
        if cost > 0 { parts.append(String(format: "$%.2f in all", cost)) }
        return parts.joined(separator: " · ")
    }

    private func result(_ run: FixerRun) -> String {
        switch run.state {
        case .running: return "Running…"
        case .stopped: return "Stopped without a result"
        case .finished: return run.summaryText ?? ""
        }
    }
}

struct HistoryRow: Identifiable {
    enum Item { case run(FixerRun), queued(QueuedRun) }

    let checkout: String
    let item: Item
    /// The code repo's PRs it's on (HistoryRow.prs).
    var prs: [Int] = []

    var id: String {
        switch item {
        case .run(let run): return checkout + "\n" + run.id
        case .queued(let queued): return checkout + "\nqueued\n" + queued.reasons.joined(separator: ";")
        }
    }
    var run: FixerRun? { if case .run(let run) = item { return run } else { return nil } }
    var app: String {
        switch item {
        case .run(let run): return run.app
        case .queued(let queued): return queued.app
        }
    }
    var steps: [RunStep] {
        switch item {
        case .run(let run): return run.steps
        case .queued(let queued): return queued.steps
        }
    }
    var tier: String? {
        switch item {
        case .run(let run): return run.tier
        case .queued(let queued): return queued.tier
        }
    }
    /// The reports it's on, as the status names them: #N, or <code repo's name>#N for a code repo issue.
    var issues: [String] {
        switch item {
        case .run(let run): return run.issueRefs
        case .queued(let queued): return queued.issueRefs
        }
    }
    /// The code repo's PRs each of a repo's runs (newest first) is on: those its reasons name, else, for a fix (whose
    /// reasons name only its issues: the PR is what it opens), the PR the first run after it named for each of its
    /// issues (its review or close-out), or for the latest fix on an issue no later run named one for, the PR the
    /// status lists. A PR goes to the one fix just before the run naming it: an earlier fix on the same issue (one
    /// that opened none, or whose PR was closed and the issue fixed again) has its own PR or none. A stopped fix has
    /// none. A session's rounds (one resumed after bugflow's update, say) are one fix: each has its latest round's.
    static func prs(of runs: [FixerRun], status: RepoStatus?) -> [[Int]] {
        // By ref: the PR the closest later run named that no fix has taken yet, and the issues a fix has taken one
        // for, or the status's; by session, the PRs its latest round took.
        var later: [String: Int] = [:], taken: Set<String> = [], bySession: [String: [Int]] = [:]
        return runs.map { run in
            var out = run.prNumbers
            if out.isEmpty, run.steps.contains(.fix), let theirs = bySession[run.session] {
                out = theirs
            } else if out.isEmpty, run.steps.contains(.fix), run.state != .stopped {
                for ref in run.issueRefs {
                    let number = later.removeValue(forKey: ref) ?? (taken.contains(ref) ? nil : status?.pr(for: ref))
                    taken.insert(ref)
                    if let number, !out.contains(number) { out.append(number) }
                }
                bySession[run.session] = out
            }
            for (ref, number) in Runs.prByRef(in: run.reasons) {
                later[ref] = number
                taken.remove(ref)
            }
            return out
        }
    }
}

/// A cell's refs, each a link to its page on GitHub (plain text where there's none), its tooltip the title. Each
/// stays whole on one line: when they don't all fit the column, as many as do, then "+N" for the rest, its tooltip
/// theirs.
private struct RefLinks: View {
    let links: [(text: String, url: URL?, help: String)]

    var body: some View {
        ViewThatFits(in: .horizontal) {
            ForEach((1...max(links.count, 1)).reversed(), id: \.self) { shown in
                row(shown)
            }
            // Not even the first and a "+N": the first alone, clipped where the column ends (a Link wraps, whatever
            // its line limit).
            if let first = links.first {
                ref(first).fixedSize().frame(maxWidth: .infinity, alignment: .leading).clipped()
            }
        }
        .lineLimit(1)
    }

    private func row(_ shown: Int) -> some View {
        HStack(spacing: 6) {
            ForEach(0..<min(shown, links.count), id: \.self) { i in ref(links[i]).fixedSize() }
            if shown < links.count {
                Text("+\(links.count - shown)").foregroundStyle(.secondary).fixedSize()
                    .help(links[shown...].map(\.help).joined(separator: "\n"))
            }
        }
    }

    @ViewBuilder private func ref(_ link: (text: String, url: URL?, help: String)) -> some View {
        Group {
            if let url = link.url {
                Link(link.text, destination: url)
            } else {
                Text(link.text).foregroundStyle(.secondary)
            }
        }
        .help(link.help)
    }
}

/// The state machine's step a session took or will take (RunStep): its symbol and name, the arrow in its tooltip.
/// An old session that took several jobs names each.
private struct StepLabel: View {
    let steps: [RunStep]

    var body: some View {
        if steps.isEmpty {
            Text("–").foregroundStyle(.secondary)
        } else {
            HStack(spacing: 5) {
                Image(systemName: steps[0].symbol).foregroundStyle(.secondary).frame(width: 16)
                Text(steps.map(\.name).joined(separator: " + ")).lineLimit(1)
            }
            .help(steps.map(\.help).joined(separator: "\n"))
        }
    }
}

private struct QueuedIcon: View {
    let queued: QueuedRun

    var body: some View {
        switch queued.state {
        case .linedUp:
            Image(systemName: "clock").foregroundStyle(.secondary).help("Queued: the run going now starts it")
        case .nextCheck:
            Image(systemName: "clock.badge.questionmark").foregroundStyle(.tertiary)
                .help("Approved: the next check starts it")
        }
    }
}

/// A selected session still to come: what it's for, and when it starts.
private struct QueuedDetail: View {
    let queued: QueuedRun
    /// Whether a run is going in its repo now.
    let runGoing: Bool
    /// Whether the owner paused the fixer.
    let paused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(([queued.app] + queued.steps.map(\.name) + [queued.state == .linedUp ? "queued" : "next check"])
                    .joined(separator: " · ")).scaledFont(.headline)
                if let tier = queued.tier { Text(tier).scaledFont(.callout).foregroundStyle(.secondary) }
                Spacer()
            }
            Text("For: " + queued.reasons.joined(separator: "; "))
                .scaledFont(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text(when).scaledFont(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .textSelection(.enabled)
        .padding(.horizontal, 16).padding(.vertical, 10)
    }

    private var when: String {
        if paused {
            return "The fixer is paused: it starts once you resume it (Resume fixer in the menu)."
        }
        switch queued.state {
        case .linedUp: return "The run going now starts it once the sessions ahead of it are done."
        case .nextCheck where runGoing:
            return "Approved after the run going now checked for work: the first check after that run ends starts it."
        case .nextCheck: return "The runner's next check (within 2 minutes) starts it."
        }
    }
}

private struct StateIcon: View {
    let run: FixerRun

    var body: some View {
        switch run.state {
        case .running:
            Image(systemName: "ladybug.fill").foregroundStyle(.orange).help("Running")
        case .stopped:
            Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange).help("Stopped without a result")
        case .finished:
            if (run.exitCode ?? 0) != 0 {
                Image(systemName: "xmark.circle").foregroundStyle(.orange).help("Exited \(run.exitCode ?? 0)")
            } else {
                Image(systemName: "checkmark.circle").foregroundStyle(.green).help("Finished")
            }
        }
    }
}

/// The selected run in full: why it started, what it said at the end, and its actions.
private struct Detail: View {
    let run: FixerRun
    let checkout: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(([run.app] + run.steps.map(\.name) + [Format.span(run.started, run.ended)])
                    .joined(separator: " · ")).scaledFont(.headline)
                if let settings = [run.tier, run.modelName, run.effort].compactMap({ $0 }).nonEmpty {
                    Text(settings.joined(separator: " · ")).scaledFont(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                RunActions(run: run, checkout: checkout)
                    .controlSize(.small)
            }
            Text("Started for: " + run.reasons.joined(separator: "; "))
                .scaledFont(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if let text = run.summaryText {
                ScrollView {
                    Text(text).scaledFont(.callout).frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 120)
            }
        }
        .textSelection(.enabled)
        .padding(.horizontal, 16).padding(.vertical, 10)
    }
}

/// View (the run's stream in a watch window) and Open (its session in the Claude desktop app).
struct RunActions: View {
    @Environment(\.openWindow) private var openWindow
    let run: FixerRun
    let checkout: String

    var body: some View {
        if run.logPath != nil {
            Button("View") { watch(run, checkout: checkout, with: openWindow) }
                .help("The run's stream, in a window")
        }
        OpenButton(run: run, checkout: checkout)
    }
}

/// Opens a finished run's session in the Claude desktop app, to read or continue (`bugflow open`).
struct OpenButton: View {
    @EnvironmentObject var store: Store
    let run: FixerRun
    let checkout: String
    var label = "Open"

    var body: some View {
        Button(label) { Task { await store.openInDesktop(run, checkout: checkout) } }
            .disabled(run.state == .running || store.opening.contains(run.session))
            .help(run.state == .running ? "Opens in the Claude desktop app once it's finished"
                  : "The session in the Claude desktop app, to read or continue")
    }
}

private extension Array {
    var nonEmpty: Self? { isEmpty ? nil : self }
}
