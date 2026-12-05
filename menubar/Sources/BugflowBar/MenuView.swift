import SwiftUI

/// Short names for what the owner has to do, by group key (runner/bugflow.py ISSUE_GROUPS / PR_GROUPS); the
/// group's full label is the tooltip.
private let ownerVerbs = [
    "approve": "Approve", "answer": "Answer", "close": "Close",
    "thumbs": "👍 to merge", "screenshots": "No screenshots",
    "merge": "Merge", "findings": "Fix findings", "conflicts": "Conflicts", "failing": "Failing checks",
]

struct MenuView: View {
    @EnvironmentObject var store: Store
    /// The list's own height: the menubar window sizes itself to its content's ideal size, and a ScrollView's is
    /// next to nothing, so the list gets an explicit height (up to a cap, then it scrolls).
    @State private var listHeight: CGFloat = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            pauses
            if let problem = store.problem {
                Text(problem)
                    .font(.callout)
                    .foregroundStyle(.red)
                    .padding(.horizontal, 14).padding(.bottom, 8)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(store.repos) { repo in
                        if let run = store.runs[repo.checkout]?.current {
                            RunningCard(run: run, checkout: repo.checkout)
                            Divider()
                        }
                    }
                    ForEach(store.repos) { repo in
                        RepoSection(repo: repo)
                        Divider()
                    }
                    if store.repos.isEmpty && store.problem == nil {
                        Text(store.refreshed == nil ? "Asking GitHub…" : "No repos registered (bin/bugflow register).")
                            .foregroundStyle(.secondary)
                            .padding(14)
                    }
                }
                .background(GeometryReader { geometry in
                    Color.clear.preference(key: HeightKey.self, value: geometry.size.height)
                })
            }
            .frame(height: min(listHeight, 620))
            .onPreferenceChange(HeightKey.self) { listHeight = $0 }
            footer
        }
        .frame(width: 400)
        .background(WindowAnchor())
    }

    private var header: some View {
        HStack {
            Text("bugflow").font(.headline)
            Spacer()
            if store.refreshing {
                ProgressView().controlSize(.small)
            } else {
                Text("Updated \(Format.ago(store.refreshed))").font(.caption).foregroundStyle(.secondary)
            }
            Button {
                Task { await store.refresh() }
            } label: {
                Image(systemName: "arrow.clockwise")
            }
            .buttonStyle(.borderless)
            .disabled(store.refreshing)
            .help("Ask GitHub again (every \(Store.githubEvery / 60) minutes on its own)")
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
    }

    /// Pause or resume the fixer and the app updates: a row of their own, so a pause shows at the top.
    private var pauses: some View {
        HStack(spacing: 8) {
            PauseButton(what: .fixer)
            // Only with an app whose main goes to its devices by itself (or still paused from when there was one).
            if store.apps.contains(where: \.updates) || store.installsPaused != nil {
                PauseButton(what: .installs)
            }
            Spacer()
        }
        .padding(.horizontal, 14).padding(.bottom, 10)
    }

    private var footer: some View {
        HStack {
            LoginToggle()
            Spacer()
            Button("Quit") { NSApp.terminate(nil) }
                .keyboardShortcut("q")
        }
        .font(.callout)
        .padding(.horizontal, 14).padding(.vertical, 8)
    }
}

/// Pauses or resumes launchd's fixer runs or the app updates (`bugflow pause|resume`); paused, it offers Resume, in
/// orange. A session or install going finishes either way, and running or installing by hand still works.
struct PauseButton: View {
    @EnvironmentObject var store: Store
    let what: Pausable

    var body: some View {
        let since = store.paused(what)
        Button {
            Task { await store.setPaused(what, since == nil) }
        } label: {
            Label(since == nil ? "Pause \(what.rawValue)" : "Resume \(what.rawValue)",
                  systemImage: since == nil ? "pause.fill" : "play.fill")
                .foregroundStyle(since == nil ? AnyShapeStyle(.primary) : AnyShapeStyle(.orange))
        }
        .controlSize(.small)
        .disabled(store.pausing.contains(what))
        .help(Self.help(what, since: since))
    }

    static func help(_ what: Pausable, since: Date?) -> String {
        switch (what, since) {
        case (.fixer, nil):
            return "Stop the fixer: a session going finishes, and no new one starts until you resume"
        case (.fixer, let since?):
            return "The fixer is paused (since \(Format.when(since))): no session starts. Resume, and the next check goes ahead"
        case (.installs, nil):
            return "Stop the app updates: an install going finishes, and main goes to no device until you resume (Install now still works)"
        case (.installs, let since?):
            return "The app updates are paused (since \(Format.when(since))): main goes to no device by itself. Resume, and the next pass goes ahead"
        }
    }
}

private struct HeightKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

struct RunningCard: View {
    @EnvironmentObject var store: Store
    let run: FixerRun
    let checkout: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Image(systemName: "ladybug.fill").foregroundStyle(.orange)
                TimelineView(.periodic(from: .now, by: 30)) { context in
                    Text("\(run.app) fixer · running since \(Format.when(run.started)) (\(Format.elapsed(since: run.started, now: context.date)))")
                        .font(.subheadline.weight(.semibold))
                }
                Spacer()
                WatchButton(run: run, checkout: checkout)
                    .controlSize(.small)
            }
            if run.issues.isEmpty {
                Text(run.reasons.joined(separator: "; ")).font(.callout).foregroundStyle(.secondary)
            }
            ForEach(run.issues, id: \.self) { number in
                IssueLine(number: number, title: store.title(of: number, in: checkout) ?? reason(for: number))
            }
            if let now = store.activity[run.session] {
                Label(now, systemImage: "ellipsis.circle")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            // A run by hand goes on through a pause.
            if store.fixerPaused != nil && store.runs[checkout]?.byLaunchd == true {
                Label("Paused: this session finishes, and no other starts", systemImage: "pause.circle")
                    .font(.caption)
                    .foregroundStyle(.orange)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .background(Color.orange.opacity(0.08))
    }

    private func reason(for number: Int) -> String {
        run.reasons.first { $0.hasPrefix("#\(number):") }.map { String($0.dropFirst("#\(number): ".count)) } ?? ""
    }
}

private struct IssueLine: View {
    let number: Int
    let title: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text("#\(number)").font(.callout.monospacedDigit()).foregroundStyle(.secondary)
            Text(title).font(.callout).lineLimit(1)
        }
    }
}

struct RepoSection: View {
    @EnvironmentObject var store: Store
    @Environment(\.openWindow) private var openWindow
    let repo: RepoStatus
    @State private var showAll = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(repo.name).font(.subheadline.weight(.semibold))
                if repo.error == nil && repo.waitingOnOwner > 0 {
                    Button("Open all") {
                        closeMenu()
                        open(all: repo.ownerURLs)
                    }
                        .buttonStyle(.link)
                        .font(.caption)
                        .help(repo.waitingOnOwner == 1 ? "Open the item waiting for you in your browser"
                              : "Open the \(repo.waitingOnOwner) items waiting for you, each in its own browser tab")
                }
                Spacer()
                if let url = repo.bugsURL {
                    Link("Issues", destination: url).font(.caption)
                }
                if let url = repo.pullsURL {
                    Link("PRs", destination: url).font(.caption)
                }
                if !(store.runs[repo.checkout]?.all.isEmpty ?? true) {
                    Button("Runs") { showHistory(of: repo.checkout, with: openWindow) }
                        .buttonStyle(.link)
                        .font(.caption)
                        .help("Every fixer run in \(repo.name)")
                }
                if let app {
                    Button("Installs") { showInstalls(of: app.repo, with: openWindow) }
                        .buttonStyle(.link)
                        .font(.caption)
                        .help("Every install of \(app.name) on the devices, and where each device stands")
                }
            }
            if let error = repo.error {
                Text(error).font(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
            } else {
                HStack(spacing: 16) {
                    Count(title: "Issues", open: repo.allIssues.count, mine: repo.issuesForOwner.count)
                    Count(title: "PRs", open: repo.allPRs.count, mine: repo.prsForOwner.count)
                }
                ForEach(repo.issuesForOwner) { issue in
                    ItemRow(verb: ownerVerbs[issue.group] ?? issue.group, help: repo.issueGroup(issue.group)?.label,
                            number: issue.number, title: issue.title, note: nil, url: issue.url)
                }
                ForEach(repo.prsForOwner) { pr in
                    ItemRow(verb: ownerVerbs[pr.group] ?? pr.group, help: repo.prGroup(pr.group)?.label,
                            number: pr.number, title: pr.title, note: pr.note, url: pr.url, isPR: true)
                }
                if !others.isEmpty {
                    DisclosureGroup(isExpanded: $showAll) {
                        VStack(alignment: .leading, spacing: 4) {
                            ForEach(others, id: \.label) { group in
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(group.label).font(.caption).foregroundStyle(.secondary)
                                    ForEach(group.items, id: \.url) { item in
                                        ItemRow(verb: nil, help: nil, number: item.number, title: item.title,
                                                note: item.note, url: item.url, isPR: item.isPR)
                                    }
                                }
                            }
                        }
                        .padding(.top, 4)
                    } label: {
                        Text("Waiting: \(repo.othersSummary)").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if let app {
                AppLine(app: app, paused: store.installsPaused != nil)
            }
            if let runs = store.runs[repo.checkout] {
                LastRun(runs: runs, checkout: repo.checkout)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
    }

    private var app: AppStatus? { repo.app(in: store.apps) }

    private struct Item { let number: Int; let title: String; let note: String?; let url: String; let isPR: Bool }

    /// The groups that wait on someone else, in the report's order.
    private var others: [(label: String, items: [Item])] {
        let issues = (repo.issueGroups ?? []).filter { !$0.owner }.map { group in
            (group.label, repo.allIssues.filter { $0.group == group.key }.map {
                Item(number: $0.number, title: $0.title, note: $0.size ?? $0.pr.map { "PR #\($0)" }, url: $0.url, isPR: false)
            })
        }
        let prs = (repo.prGroups ?? []).filter { !$0.owner }.map { group in
            (group.label, repo.allPRs.filter { $0.group == group.key }.map {
                Item(number: $0.number, title: $0.title, note: $0.note, url: $0.url, isPR: true)
            })
        }
        return (issues + prs).filter { !$0.1.isEmpty }.map { (label: $0.0, items: $0.1) }
    }
}

private struct Count: View {
    let title: String
    let open: Int
    let mine: Int

    var body: some View {
        HStack(spacing: 4) {
            Text("\(open)").font(.title3.monospacedDigit().weight(.semibold))
            Text("\(title) open").font(.callout).foregroundStyle(.secondary)
            if mine > 0 {
                Text("\(mine) for you")
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 6).padding(.vertical, 1)
                    .background(Capsule().fill(Color.accentColor.opacity(0.18)))
            }
        }
    }
}

private struct ItemRow: View {
    let verb: String?
    let help: String?
    let number: Int
    let title: String
    let note: String?
    let url: String
    var isPR = false
    @State private var hovering = false

    var body: some View {
        Button {
            open(url)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if let verb {
                    Text(verb)
                        .font(.caption.weight(.medium))
                        .frame(width: 74, alignment: .leading)
                        .foregroundStyle(Color.accentColor)
                }
                Image(systemName: isPR ? "arrow.triangle.pull" : "circle.dotted")
                    .font(.caption2).foregroundStyle(.secondary)
                Text("#\(number)").font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                Text(title).font(.callout).lineLimit(1)
                Spacer(minLength: 0)
                if let note, !note.isEmpty {
                    Text(note).font(.caption).foregroundStyle(note.contains("high risk") ? .red : .secondary)
                }
            }
            .contentShape(Rectangle())
            .padding(.vertical, 2).padding(.horizontal, 4)
            .background(RoundedRectangle(cornerRadius: 4).fill(hovering ? Color.primary.opacity(0.07) : .clear))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(help.map { "\($0) · \(url)" } ?? url)
    }
}

/// How many of an app's devices have it and how many need main: its tooltip says where each device stands.
private struct AppLine: View {
    let app: AppStatus
    /// Whether the owner paused the app updates.
    let paused: Bool

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: "iphone")
                .font(.caption)
                .foregroundStyle(app.error != nil ? .red : app.needsAttention ? .orange : .secondary)
            (Text(app.summary) + (paused && app.updates && app.error == nil ? Text(" · updates paused").foregroundColor(.orange) : Text("")))
                .font(.caption)
                .foregroundStyle(app.error != nil ? .red : .secondary)
                .lineLimit(2)
            Spacer(minLength: 0)
        }
        .help(app.details)
    }
}

private struct LastRun: View {
    let runs: RepoRuns
    let checkout: String

    var body: some View {
        // The latest run when it's not the one going; a run cut short shows too, so it isn't mistaken for a pass.
        if let run = runs.latest, run.state != .running {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: run.state == .stopped ? "exclamationmark.triangle" : "clock")
                    .font(.caption)
                    .foregroundStyle(run.state == .stopped || (run.exitCode ?? 0) != 0 ? .orange : .secondary)
                Text(line(run)).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                Spacer(minLength: 0)
                HStack(spacing: 4) {
                    WatchButton(run: run, checkout: checkout, label: "View")
                    OpenButton(run: run, checkout: checkout)
                }
                .controlSize(.mini)
            }
            .help(run.summaryText ?? "")
        }
    }

    private func line(_ run: FixerRun) -> String {
        var parts = ["Last run \(Format.span(run.started, run.ended))"]
        if let tier = run.tier { parts.append(tier) }
        if run.state == .stopped { parts.append("stopped without a result") }
        if let cost = run.cost { parts.append(cost) }
        if let text = run.summaryText { parts.append(text) }
        return parts.joined(separator: " · ")
    }
}
