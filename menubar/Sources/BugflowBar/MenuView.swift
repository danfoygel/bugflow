import SwiftUI

struct MenuView: View {
    @EnvironmentObject var store: Store
    /// The list's own height: the menubar window sizes itself to its content's ideal size, and a ScrollView's is
    /// next to nothing, so the list gets an explicit height (up to a cap, then it scrolls).
    @State private var listHeight: CGFloat = 0
    @Environment(\.fontScale) private var scale

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            pauses
            if let problem = store.problem {
                Text(problem)
                    .scaledFont(.callout)
                    .foregroundStyle(.red)
                    .padding(.horizontal, 14).padding(.bottom, 8)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    // A run shows on the rows of the issues it's working on; one working on none of them (a close-out of
                    // fixes no longer listed, say) gets a card of its own. Side jobs go beside the fixer's run, so a
                    // repo can have several.
                    ForEach(store.repos) { repo in
                        ForEach(store.runs[repo.checkout]?.running ?? []) { run in
                            if !repo.visible(apps: store.apps).contains(where: { $0.inBugsRepo && run.issues.contains($0.number) }) {
                                RunningCard(run: run, checkout: repo.checkout)
                                Divider()
                            }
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
        .frame(width: (586 * scale).rounded())
        .background(WindowAnchor())
        // The menubar window becomes key each time it opens (and closes when it stops being key).
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { note in
            if let window = note.object as? NSWindow, window === WindowAnchor.menu { store.menuOpened() }
        }
    }

    private var header: some View {
        HStack {
            Text("bugflow").scaledFont(.headline)
            Spacer()
            if store.refreshing {
                ProgressView().controlSize(.small)
            } else {
                Text("Updated \(Format.ago(store.refreshed))").scaledFont(.caption).foregroundStyle(.secondary)
            }
            Button {
                Task { await store.refresh() }
            } label: {
                Image(systemName: "arrow.clockwise")
            }
            .buttonStyle(.borderless)
            .disabled(store.refreshing)
            .help("Ask GitHub again (on its own each time the menu opens, and every \(Store.githubEvery / 60) minutes)")
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
    }

    /// Pause or resume the fixer, the app updates and the optimizer: a row of their own, so a pause shows at the top.
    private var pauses: some View {
        HStack(spacing: 8) {
            PauseButton(what: .fixer)
            // Only with an app whose main goes to its devices by itself (or still paused from when there was one).
            if store.apps.contains(where: \.updates) || store.installsPaused != nil {
                PauseButton(what: .installs)
            }
            // Only with a repo the optimizer is on for (or still paused from when there was one).
            if store.optimizerShown {
                PauseButton(what: .optimizer)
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
        .scaledFont(.callout)
        .padding(.horizontal, 14).padding(.vertical, 8)
    }
}

/// Pauses or resumes launchd's fixer runs, the app updates or the optimizer (`bugflow pause|resume`); paused, it offers
/// Resume, in orange. A session or install going finishes either way, and running or installing by hand still works
/// (but for the optimizer, which a paused run by hand doesn't start either).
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
        case (.optimizer, nil):
            return "Stop the optimizer: one going finishes, and no run starts another until you resume (the fixes go on)"
        case (.optimizer, let since?):
            return "The optimizer is paused (since \(Format.when(since))): no run starts it. Resume, and the next run starts it if it's due"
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
                RunningBug()
                TimelineView(.periodic(from: .now, by: 30)) { context in
                    Text("\(run.app) fixer · running since \(Format.when(run.started)) (\(Format.elapsed(run.elapsed(now: context.date) ?? 0)))")
                        .scaledFont(.subheadline, weight: .semibold)
                }
                Spacer()
                WatchButton(run: run, checkout: checkout)
                    .controlSize(.small)
            }
            if run.issues.isEmpty {
                Text(run.reasons.joined(separator: "; ")).scaledFont(.callout).foregroundStyle(.secondary)
            }
            ForEach(run.issues, id: \.self) { number in
                IssueLine(number: number, title: store.title(of: number, in: checkout) ?? reason(for: number))
            }
            if let now = store.activity[run.session] {
                Label(now, systemImage: "ellipsis.circle")
                    .scaledFont(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            // A run by hand goes on through a pause.
            if store.fixerPaused != nil && store.runs[checkout]?.byLaunchd == true {
                Label("Paused: this session finishes, and no other starts", systemImage: "pause.circle")
                    .scaledFont(.caption)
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
            Text("#\(number)").scaledFont(.callout, digits: true).foregroundStyle(.secondary)
            Text(title).scaledFont(.callout).lineLimit(1)
        }
    }
}

struct RepoSection: View {
    @EnvironmentObject var store: Store
    @Environment(\.openWindow) private var openWindow
    let repo: RepoStatus

    var body: some View {
        let fixing = store.fixing(in: repo.checkout)
        let items = repo.visible(apps: store.apps).map { $0.shown(fixing: fixing) }
        let forOwner = repo.forOwner(fixing: fixing)
        let columns = Devices.columns(app, running: repo.running)
        let checking = repo.checking(apps: store.apps)
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(repo.name).scaledFont(.subheadline, weight: .semibold)
                if repo.error == nil && !forOwner.isEmpty {
                    Text("\(forOwner.count) for you")
                        .scaledFont(.caption, weight: .semibold)
                        .foregroundStyle(Color.light(.you))
                    Button("Open all") {
                        closeMenu()
                        open(all: forOwner.map(\.link))
                    }
                        .buttonStyle(.link)
                        .scaledFont(.caption)
                        .help(forOwner.count == 1 ? "Open the item waiting for you in your browser"
                              : "Open the \(forOwner.count) items waiting for you, each in its own browser tab")
                }
                Spacer()
                if let url = repo.bugsURL {
                    Link("Issues", destination: url).scaledFont(.caption)
                }
                if let url = repo.pullsURL {
                    Link("PRs", destination: url).scaledFont(.caption)
                }
                if !(store.runs[repo.checkout]?.all.isEmpty ?? true) {
                    Button("Runs") { showHistory(of: repo.checkout, with: openWindow) }
                        .buttonStyle(.link)
                        .scaledFont(.caption)
                        .help("Every fixer run in \(repo.name)")
                }
                if let app {
                    Button("Installs") { showInstalls(of: app.repo, with: openWindow) }
                        .buttonStyle(.link)
                        .scaledFont(.caption)
                        .help("Every install of \(app.name) on the devices, and where each device stands")
                }
            }
            if let error = repo.error {
                Text(error).scaledFont(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
            } else if repo.items == nil {
                Text("This bugflow's status has no steps: update the checkout the menubar app runs (bugflow update).")
                    .scaledFont(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            } else if items.isEmpty {
                Text(columns == 0 || checking > 0 ? "Nothing open."
                     : "Nothing open: every \(repo.listsMerges ? "change" : "fix") is merged and "
                       + "\(Devices.everywhere(app, running: repo.running)).")
                    .scaledFont(.callout).foregroundStyle(.secondary)
            } else {
                let reasons = store.runs[repo.checkout]?.running.flatMap(\.reasons) ?? []
                VStack(alignment: .leading, spacing: 2) {
                    // Those handled together (a grouped fix) in a box: the rows' own padding keeps it off them.
                    ForEach(StatusItem.together(items, reasons: reasons)) { box in
                        VStack(alignment: .leading, spacing: 2) {
                            ForEach(box.items) { item in
                                ItemRow(item: item, devices: Devices.lights(item, app, installing: store.installingNow,
                                                                            running: repo.running), columns: columns,
                                        checkout: repo.checkout)
                            }
                        }
                        .overlay {
                            if box.items.count > 1 {
                                RoundedRectangle(cornerRadius: 6).strokeBorder(Color.secondary.opacity(0.5))
                                    .allowsHitTesting(false)
                            }
                        }
                    }
                }
            }
            if let done = repo.fixedAndInstalled(apps: store.apps), done > 0 {
                Label("\(done) \(repo.listsMerges ? "merged" : "fixed") in the last 30 days and "
                      + Devices.everywhere(app, running: repo.running), systemImage: "checkmark.circle")
                    .scaledFont(.caption).foregroundStyle(.secondary)
            }
            if checking > 0 {
                let what = repo.listsMerges ? (checking == 1 ? "merged change" : "merged changes")
                    : (checking == 1 ? "fix" : "fixes")
                Label("Checking which devices have \(checking) \(what)…", systemImage: "hourglass")
                    .scaledFont(.caption).foregroundStyle(.secondary)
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
}

extension RepoStatus {
    /// The items the menu lists: every open one, and each fix still on its way to the devices.
    func visible(apps: [AppStatus]) -> [StatusItem] {
        let app = self.app(in: apps)
        return (items ?? []).filter { Devices.waiting($0, app, running: running) }
    }

    /// How many merged items the devices' last answer doesn't cover yet (Devices.known): neither listed nor counted
    /// as everywhere until it does.
    func checking(apps: [AppStatus]) -> Int {
        let app = self.app(in: apps)
        return (items ?? []).filter { !Devices.known($0, app) }.count
    }

    /// Whether what it keeps listed till it's everywhere is every merged change, not just the fixes: bugflow's own
    /// repo, and an app's whose own PRs (or a bot's) are among its merged items.
    var listsMerges: Bool { running != nil || (items ?? []).contains { $0.isPR && $0.fixed != nil } }

    /// How many changes merged lately are everywhere they go: on every device, held ones aside (Devices.every says
    /// so), and for bugflow's own repo, running here (nil with no devices to go to and not bugflow's own).
    func fixedAndInstalled(apps: [AppStatus]) -> Int? {
        let app = self.app(in: apps)
        guard Devices.columns(app, running: running) > 0 else { return nil }
        return (items ?? []).filter {
            $0.fixed != nil && Devices.known($0, app) && !Devices.waiting($0, app, running: running)
        }.count
    }
}

/// An item: its number and title, its strip, and under them what it waits on. A click opens where that is (the
/// issue, or its PR when what waits on the owner is there).
private struct ItemRow: View {
    @EnvironmentObject var store: Store
    let item: StatusItem
    let devices: [DeviceLight]
    let columns: Int
    let checkout: String
    @State private var hovering = false
    @Environment(\.fontScale) private var scale

    var body: some View {
        let run = store.run(for: item, in: checkout)
        VStack(alignment: .leading, spacing: 1) {
            // Not a Button: a button's label is one view to AppKit, so its tooltip would cover the number's and each
            // light's (a step's name and why) with the link.
            HStack(spacing: 8) {
                HStack(spacing: 3) {
                    // A PR, or one of the code repo's own issues (code_issues), is marked as such; its tooltip
                    // names it in full.
                    if item.isPR {
                        Image(systemName: "arrow.triangle.pull").scaledFont(.caption2).foregroundStyle(.secondary)
                    } else if !item.inBugsRepo {
                        Image(systemName: "chevron.left.forwardslash.chevron.right")
                            .scaledFont(.caption2).foregroundStyle(.secondary)
                    }
                    Text("#\(item.number)").scaledFont(.callout, digits: true).foregroundStyle(.secondary)
                        .fixedSize()
                }
                .frame(width: 58 * scale, alignment: .leading)
                .tooltip(item.isPR ? "PR #\(item.number)" : item.inBugsRepo ? item.name
                      : "\(item.name): one of the code repo's own issues")
                Text(item.title).scaledFont(.callout).lineLimit(1).truncationMode(.tail)
                    .tooltip(item.link)
                Spacer(minLength: 4)
                StripView(item: item, devices: devices, columns: columns)
            }
            .contentShape(Rectangle())
            .onTapGesture { open(item.link) }
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { open(item.link) }
            HStack(spacing: 6) {
                if run != nil {
                    RunningBug(style: .caption)
                }
                Text(captionText(run: run))
                    .scaledFont(.caption)
                    .foregroundStyle(needsYou ? AnyShapeStyle(Color.light(.you)) : AnyShapeStyle(.secondary))
                    .lineLimit(1)
                if let run {
                    WatchButton(run: run, checkout: checkout, label: "Watch")
                        .controlSize(.mini)
                }
                // What its runs on GitHub and on this Mac cost in all, under the strip; the tooltip gives each step's.
                if let cost {
                    Spacer(minLength: 4)
                    Text(cost.text)
                        .scaledFont(.caption, digits: true)
                        .foregroundStyle(.secondary)
                        .fixedSize()
                        .tooltip(cost.help)
                }
            }
            .padding(.leading, 66)
        }
        .padding(.vertical, 3).padding(.horizontal, 4)
        .background(RoundedRectangle(cornerRadius: 4).fill(hovering ? Color.primary.opacity(0.07) : .clear))
        .onHover { hovering = $0 }
    }

    private var needsYou: Bool { item.needsYou || devices.contains { $0.light == .you } }

    /// Its cost: its runs on GitHub, and a report's on this Mac (an owner's PR has none there: runs.log's `#N` is a
    /// report's).
    private var cost: ItemCost? {
        ItemCost.of(item.isPR ? nil : item.name, in: store.runs[checkout]?.all ?? [], cloud: item.cloud)
    }

    private func captionText(run: FixerRun?) -> String {
        if item.fixed != nil { return Devices.caption(devices) }
        if let run { return store.activity[run.session].map { "Fixer: \($0)" } ?? "The fixer is on it" }
        return item.caption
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
                .scaledFont(.caption)
                .foregroundStyle(app.error != nil ? .red : app.needsAttention ? .orange : .secondary)
            (Text(app.summary) + (paused && app.updates && app.error == nil ? Text(" · updates paused").foregroundColor(.orange) : Text("")))
                .scaledFont(.caption)
                .foregroundStyle(app.error != nil ? .red : .secondary)
                .lineLimit(2)
            Spacer(minLength: 0)
        }
        .tooltip(app.details)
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
                    .scaledFont(.caption)
                    .foregroundStyle(run.state == .stopped || (run.exitCode ?? 0) != 0 ? .orange : .secondary)
                Text(line(run)).scaledFont(.caption).foregroundStyle(.secondary).lineLimit(2)
                    .tooltip(run.summaryText ?? "")
                Spacer(minLength: 0)
                HStack(spacing: 4) {
                    WatchButton(run: run, checkout: checkout, label: "View")
                    OpenButton(run: run, checkout: checkout)
                }
                .controlSize(.mini)
            }
        }
    }

    private func line(_ run: FixerRun) -> String {
        var parts = ["Last run \(Format.span(run.started, run.ended))"]
        parts += run.steps.map(\.name)
        if let tier = run.tier { parts.append(tier) }
        if run.state == .stopped { parts.append("stopped without a result") }
        if let cost = run.cost { parts.append(cost) }
        if let text = run.summaryText { parts.append(text) }
        return parts.joined(separator: " · ")
    }
}
