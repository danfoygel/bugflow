import SwiftUI

/// Every fixer run runs.log has, newest first, for one repo or all of them: what each did, what it cost, and its
/// stream (View) or its session in the desktop app (Open). The local review's sessions that checked a run's push (its
/// risk check, and a review the runner ran) sit under that run (Runs.grouped). Above them, the sessions still to
/// come: those the run going now has lined up, and approved issues the next check will pick up.
struct HistoryView: View {
    @EnvironmentObject var store: Store
    @Environment(\.openWindow) private var openWindow
    /// The repo shown (its checkout), or "" for all of them; a repo's Runs link sets it before opening the window.
    @AppStorage("historyRepo") private var repo = ""
    @State private var selection: HistoryRow.ID?

    private var rows: [HistoryRow] {
        let shown = store.repos.filter { repo.isEmpty || $0.checkout == repo }
        // The last to start at the top, so the next one sits just above the run going now.
        let queued = shown.flatMap { status in
            queue(status).reversed().map { HistoryRow(checkout: status.checkout, item: .queued($0)) }
        }
        let runs = shown
            .flatMap { status in
                Runs.grouped(store.runs[status.checkout]?.all ?? []).map { group in
                    HistoryRow(checkout: status.checkout, item: .run(group.run),
                               children: group.checks.isEmpty ? nil : group.checks.map {
                                   HistoryRow(checkout: status.checkout, item: .run($0))
                               })
                }
            }
            .sorted { ($0.run?.started ?? .distantPast) > ($1.run?.started ?? .distantPast) }
        return queued + runs
    }

    /// The rows and the checks under them, for finding the selected one and the totals.
    private func flat(_ rows: [HistoryRow]) -> [HistoryRow] {
        rows.flatMap { [$0] + ($0.children ?? []) }
    }

    /// A repo's sessions still to come, next first: the run going now's queue, then the approved issues it didn't
    /// find (approved since it checked, or with no run going), which the next check starts.
    private func queue(_ status: RepoStatus) -> [QueuedRun] {
        let runs = store.runs[status.checkout] ?? RepoRuns()
        // GitHub's side can be a few minutes old: an issue a run has started on since isn't waiting any more.
        let since = store.refreshed ?? .distantFuture
        let taken = Set(runs.queued.flatMap(\.issues)
                        + runs.all.filter { $0.state == .running || ($0.started ?? .distantPast) >= since }.flatMap(\.issues))
        let waiting = status.allIssues
            .filter { $0.group == "fixer" && !($0.inBugsRepo && taken.contains($0.number)) }
            .sorted { ($0.inBugsRepo ? 0 : 1, $0.number) < ($1.inBugsRepo ? 0 : 1, $1.number) }
            .map { QueuedRun(app: status.name, tier: $0.size ?? "large", reasons: ["\($0.name): approved"],
                             issues: $0.inBugsRepo ? [$0.number] : [], state: .nextCheck) }
        return runs.queued + waiting
    }

    var body: some View {
        let rows = self.rows
        let all = flat(rows)
        VStack(spacing: 0) {
            header(all)
            Divider()
            Table(rows, children: \.children, selection: $selection) {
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
                TableColumn("Repo") { row in Text(row.app) }
                    .width(min: 60, ideal: 90, max: 120)
                TableColumn("Step") { row in StepLabel(steps: row.steps) }
                    .width(min: 80, ideal: 120, max: 160)
                TableColumn("Tier") { row in Text(row.tier ?? "–").foregroundStyle(.secondary) }
                    .width(min: 50, ideal: 90, max: 100)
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
                TableColumn("Cost") { row in Text(row.run?.cost ?? "–").monospacedDigit() }
                    .width(min: 40, ideal: 50, max: 60)
                TableColumn("Issues") { row in
                    Text(row.issues.map { "#\($0)" }.joined(separator: " ")).foregroundStyle(.secondary)
                }
                .width(min: 50, ideal: 80, max: 120)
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
                if let row = all.first(where: { ids.contains($0.id) }), let run = row.run {
                    RunActions(run: run, checkout: row.checkout)
                }
            } primaryAction: { ids in
                if let row = all.first(where: { ids.contains($0.id) }), let run = row.run {
                    watch(run, checkout: row.checkout, with: openWindow)
                }
            }
            if let row = all.first(where: { $0.id == selection }) {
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
            if !store.repos.isEmpty && !store.repos.contains(where: { $0.checkout == repo }) { repo = "" }
        }
    }

    private func header(_ rows: [HistoryRow]) -> some View {
        HStack(spacing: 12) {
            Picker("Repo", selection: $repo) {
                Text("All repos").tag("")
                ForEach(store.repos) { status in Text(status.name).tag(status.checkout) }
            }
            .labelsHidden()
            .fixedSize()
            Text(totals(rows)).font(.callout).foregroundStyle(.secondary)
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
    /// The local review's sessions that checked this run's push (Runs.grouped); nil when there are none, so the
    /// table shows no disclosure triangle.
    var children: [HistoryRow]? = nil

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
    var issues: [Int] {
        switch item {
        case .run(let run): return run.issues
        case .queued(let queued): return queued.issues
        }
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
                    .joined(separator: " · ")).font(.headline)
                if let tier = queued.tier { Text(tier).font(.callout).foregroundStyle(.secondary) }
                Spacer()
            }
            Text("For: " + queued.reasons.joined(separator: "; "))
                .font(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text(when).font(.callout).foregroundStyle(.secondary)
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
        case .nextCheck: return "The runner's next check (within 5 minutes) starts it."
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
                    .joined(separator: " · ")).font(.headline)
                if let settings = [run.model, run.effort].compactMap({ $0 }).nonEmpty {
                    Text(settings.joined(separator: " · ")).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                RunActions(run: run, checkout: checkout)
                    .controlSize(.small)
            }
            Text("Started for: " + run.reasons.joined(separator: "; "))
                .font(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if let text = run.summaryText {
                ScrollView {
                    Text(text).font(.callout).frame(maxWidth: .infinity, alignment: .leading)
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
