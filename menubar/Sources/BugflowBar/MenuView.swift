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
            if let failure = store.loginFailure {
                LoginWarning(failure)
            } else if let token = store.missingToken {
                LoginWarning(token)
            }
            if !store.memoryHolds.isEmpty {
                MemoryWarning(holds: store.memoryHolds, memory: store.memory)
            }
            if let until = store.limitedUntil {
                LimitWarning(until: until)
            }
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
                    let repos = store.shownRepos
                    ForEach(repos) { repo in
                        ForEach(store.runs[repo.checkout]?.running ?? []) { run in
                            if !repo.visible(apps: store.apps).contains(where: { $0.runRef.map(run.issueRefs.contains) ?? false }) {
                                RunningCard(run: run, checkout: repo.checkout)
                                Divider()
                            }
                        }
                    }
                    // A project with nothing open, no Claude session and no fixer run in the last 72 hours has no section.
                    ForEach(repos) { repo in
                        RepoSection(repo: repo)
                        Divider()
                    }
                    if store.repos.isEmpty && store.problem == nil {
                        Text(store.refreshed == nil ? "Asking GitHub…" : "No repos registered (bin/bugflow register).")
                            .foregroundStyle(.secondary)
                            .padding(14)
                    } else if repos.isEmpty && !store.repos.isEmpty {
                        Text("Nothing open, and no fixer runs in the last 72 hours.")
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
                store.refreshAndWake(full: true)
            } label: {
                Image(systemName: "arrow.clockwise")
            }
            .buttonStyle(.borderless)
            .disabled(store.refreshing)
            .help("Ask GitHub about every repo again, and have the fixer check now (the menu opening does both too, and the menu alone every \(Store.githubEvery / 60) minutes, but for the repos nothing changed in)")
            if let lid = store.lid { LidButton(lid: lid) }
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

/// Work with the laptop's lid closed: whether it's on, and a click to switch it (`bugflow lid`). Green while it holds the
/// Mac awake, orange when its helper needs the owner.
struct LidButton: View {
    @EnvironmentObject var store: Store
    let lid: LidWork

    var body: some View {
        Button {
            Task { await store.toggleLid() }
        } label: {
            Label(lid.title, systemImage: "laptopcomputer").foregroundStyle(color)
        }
        .controlSize(.small)
        .disabled(store.changingLid)
        .help(lid.help)
    }

    private var color: AnyShapeStyle {
        switch lid {
        case .off, .paused: return AnyShapeStyle(.secondary)
        case .on: return AnyShapeStyle(.primary)
        case .holding: return AnyShapeStyle(.green)
        case .outdated, .stopped: return AnyShapeStyle(.orange)
        }
    }
}

/// At the top of the menu, about the fixer's login, with a button to the README's steps: red while Claude can't log in
/// (the icon's red dot; heavier than the memory warning, which passes on its own: nothing runs until the owner acts),
/// orange while the fixer only lacks a token of its own, and still runs.
struct LoginWarning: View {
    let title: String
    let detail: String
    let color: Color

    init(_ failure: LoginFailure) { (title, detail, color) = (failure.title(), LoginFailure.detail, .red) }
    init(_ token: MissingToken) { (title, detail, color) = (MissingToken.title, token.detail, .orange) }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(color)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).scaledFont(.callout).fontWeight(.semibold).foregroundStyle(color)
                Text(detail).scaledFont(.caption).foregroundStyle(.secondary)
                Button("How to fix") { open(LoginFailure.help) }
                    .scaledFont(.caption)
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 6).fill(color.opacity(0.15)))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(color.opacity(0.5)))
        .padding(.horizontal, 14).padding(.bottom, 10)
    }
}

/// At the top of the menu while memory pressure holds fixer sessions back (the icon's red dot): what waits, since when,
/// and how the Mac's memory stands.
struct MemoryWarning: View {
    let holds: [MemoryHold]
    let memory: MemoryInfo?

    var body: some View {
        let warning = MemoryHold.warning(holds, memory: memory)
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "memorychip").foregroundStyle(.red)
            VStack(alignment: .leading, spacing: 2) {
                Text(warning.title).scaledFont(.callout).foregroundStyle(.red)
                Text(warning.detail).scaledFont(.caption).foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 6).fill(Color.red.opacity(0.1)))
        .padding(.horizontal, 14).padding(.bottom, 10)
    }
}

/// At the top of the menu while GitHub's GraphQL limit is used up: until when, and what that holds up.
struct LimitWarning: View {
    let until: Date

    static func title(_ until: Date, timeZone: TimeZone = .current) -> String {
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.timeZone = timeZone
        clock.dateFormat = "h:mm a"
        return "GitHub's rate limit is used up until \(clock.string(from: until))"
    }
    static let detail = "Until then the menu shows what it last read, and the fixer starts nothing new."

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "hourglass").foregroundStyle(.orange)
            VStack(alignment: .leading, spacing: 2) {
                Text(Self.title(until)).scaledFont(.callout).foregroundStyle(.orange)
                Text(Self.detail).scaledFont(.caption).foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 6).fill(Color.orange.opacity(0.1)))
        .padding(.horizontal, 14).padding(.bottom, 10)
    }
}

/// Pauses or resumes launchd's fixer runs, the app updates or the optimizer (`bugflow pause|resume`), saying how many
/// are going now; paused, it offers Resume, in orange. A session or install going finishes either way, and running or installing by hand still works
/// (but for the optimizer, which a paused run by hand doesn't start either).
struct PauseButton: View {
    @EnvironmentObject var store: Store
    let what: Pausable

    var body: some View {
        let since = store.paused(what)
        Button {
            Task { await store.setPaused(what, since == nil) }
        } label: {
            Label(since == nil ? what.pauseTitle(going: store.going(what)) : "Resume \(what.rawValue)",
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
                    Text(header(now: context.date))
                        .scaledFont(.subheadline, weight: .semibold)
                }
                Spacer()
                WatchButton(run: run, checkout: checkout)
                    .controlSize(.small)
            }
            if run.issueRefs.isEmpty {
                Text(run.reasons.joined(separator: "; ")).scaledFont(.callout).foregroundStyle(.secondary)
            }
            ForEach(run.issueRefs, id: \.self) { ref in
                IssueLine(ref: ref, title: store.title(of: ref, in: checkout) ?? reason(for: ref))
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

    /// "<app> fixer · running since <time> (<how long>, <cost so far>)".
    private func header(now: Date) -> String {
        let figures = [Format.elapsed(run.elapsed(now: now) ?? 0)] + [run.costShown].compactMap { $0 }
        return "\(run.app) fixer · running since \(Format.when(run.started)) (\(figures.joined(separator: ", ")))"
    }

    private func reason(for ref: String) -> String {
        run.reasons.first { $0.hasPrefix("\(ref):") }.map { String($0.dropFirst("\(ref): ".count)) } ?? ""
    }
}

private struct IssueLine: View {
    let ref: String
    let title: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(ref).scaledFont(.callout, digits: true).foregroundStyle(.secondary)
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
        // Each session under the item whose PR it's on; the others at the end.
        let sessions = store.sessions[repo.checkout] ?? []
        let linked = ClaudeSession.byItem(sessions, items: items)
        let others = sessions.filter { session in !linked.values.contains { $0.contains(session) } }
        VStack(alignment: .leading, spacing: 6) {
            // The figures beside the name, or when they don't fit there (a long name, items for you), under it.
            if let stats = store.stats[repo.checkout] {
                ViewThatFits(in: .horizontal) {
                    HStack {
                        title(forOwner)
                        Spacer(minLength: 8)
                        ProjectStatsView(stats: stats).padding(.trailing, 4)
                        links
                    }
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            title(forOwner)
                            Spacer()
                            links
                        }
                        ProjectStatsView(stats: stats)
                    }
                }
            } else {
                HStack {
                    title(forOwner)
                    Spacer()
                    links
                }
            }
            if repo.error != nil && repo.limitedUntil != nil {
                // Why is at the top of the menu (LimitWarning).
                Text("Not read yet").scaledFont(.caption).foregroundStyle(.secondary)
            } else if let error = repo.error {
                Text(error).scaledFont(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
            } else if repo.items == nil {
                Text("This bugflow's status has no steps: update the checkout the menubar app runs (bugflow update).")
                    .scaledFont(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            } else if !items.isEmpty {
                let reasons = store.runs[repo.checkout]?.running.flatMap(\.reasons) ?? []
                VStack(alignment: .leading, spacing: 2) {
                    // Those handled together (a grouped fix) in a box: the rows' own padding keeps it off them.
                    ForEach(StatusItem.together(items, reasons: reasons)) { box in
                        VStack(alignment: .leading, spacing: 2) {
                            ForEach(box.items) { item in
                                ItemRow(item: item, devices: Devices.lights(item, app, installing: store.installingNow,
                                                                            running: repo.running), columns: columns,
                                        checkout: repo.checkout)
                                ForEach(linked[item.id] ?? []) { SessionRow(session: $0, linked: true) }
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
            if !others.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(others) { SessionRow(session: $0) }
                }
            }
            // An app's status error, the one line left under the list: with it the strips have no device columns and
            // merged fixes leave the list, so without it the repo would look done.
            if let error = app?.error {
                Label(error, systemImage: "iphone")
                    .scaledFont(.caption).foregroundStyle(.red)
                    .lineLimit(2)
                    .tooltip(app?.details ?? "")
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
    }

    /// The repo's name, and what waits on the owner in it.
    @ViewBuilder private func title(_ forOwner: [StatusItem]) -> some View {
        Text(repo.name).scaledFont(.subheadline, weight: .semibold).lineLimit(1)
        if repo.error == nil && !forOwner.isEmpty {
            Text("\(forOwner.count) for you")
                .scaledFont(.caption, weight: .semibold)
                .foregroundStyle(Color.light(.you))
                .lineLimit(1)
            let pages = StatusItem.pages(forOwner)
            Button("Open all") {
                closeMenu()
                open(all: pages)
            }
                .buttonStyle(.link)
                .scaledFont(.caption)
                .help(pages.count == 1 ? "Open the page waiting for you in your browser"
                      : "Open the \(pages.count) pages waiting for you, each in its own browser tab")
        }
    }

    /// The links, each in a place of its own: one this repo hasn't but another shown does leaves its place empty, so
    /// the links and the figures before them line up from repo to repo.
    @ViewBuilder private var links: some View {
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
        } else if store.shownRepos.contains(where: { !(store.runs[$0.checkout]?.all.isEmpty ?? true) }) {
            Text("Runs").scaledFont(.caption).hidden()
        }
        if let app {
            Button("Installs") { showInstalls(of: app.repo, with: openWindow) }
                .buttonStyle(.link)
                .scaledFont(.caption)
                .help("Every install of \(app.name) on the devices, and where each device stands")
        } else if store.shownRepos.contains(where: { $0.app(in: store.apps) != nil }) {
            Text("Installs").scaledFont(.caption).hidden()
        }
    }

    private var app: AppStatus? { repo.app(in: store.apps) }
}

extension RepoStatus {
    /// The items the menu lists: every open one, and each fix still on its way to the devices (or not known yet to
    /// have reached them: Devices.waiting).
    func visible(apps: [AppStatus]) -> [StatusItem] {
        let app = self.app(in: apps)
        return (items ?? []).filter { Devices.waiting($0, app, running: running) }
    }

    /// How long a project with nothing listed stays in the menu after its last fixer run, its last merge or its
    /// registration.
    static let quietAfter: TimeInterval = 72 * 3600

    /// Whether the menu shows its section: not when it lists nothing and for `quietAfter` the fixer hasn't run in it,
    /// no PR has merged into it and it wasn't registered. One with a Claude session open, or something to say (its status or its app's couldn't
    /// be read, this bugflow's status has no steps, or its app has a device behind or not answering, which the menubar
    /// icon's dot is about and its Installs link leads to) shows either way.
    func shown(apps: [AppStatus], runs: RepoRuns?, sessions: [ClaudeSession] = [], now: Date = Date()) -> Bool {
        let app = self.app(in: apps)
        if error != nil || items == nil || app?.error != nil || app?.needsAttention == true
            || !visible(apps: apps).isEmpty || !sessions.isEmpty { return true }
        let all = runs?.all ?? []
        if all.contains(where: { $0.state == .running }) { return true }
        let times = all.compactMap { $0.ended ?? $0.started }
            + [lastMerged, registered].compactMap { $0.flatMap(Self.iso.date(from:)) }
        guard let last = times.max() else { return false }
        return now.timeIntervalSince(last) < Self.quietAfter
    }

    private static let iso = ISO8601DateFormatter()
}

/// An item: its number and title, its strip, and under them what it waits on. A click anywhere in it opens
/// where that is (the issue, or its PR when what waits on the owner is there).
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
            // Here rather than on the whole row, where the click is: there they'd reach the Watch button too.
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { open(item.link) }
            HStack(spacing: 6) {
                if run != nil {
                    RunningBug(style: .caption)
                }
                // One line, cut off when it's long ("Conflicts with main: run shipit in its session · …"): the
                // tooltip has it all.
                Text(captionText(run: run))
                    .scaledFont(.caption)
                    .foregroundStyle(needsYou ? AnyShapeStyle(Color.light(.you)) : AnyShapeStyle(.secondary))
                    .lineLimit(1)
                    .tooltip(captionText(run: run))
                if let run {
                    WatchButton(run: run, checkout: checkout, label: "Watch")
                        .controlSize(.mini)
                }
                // What its runs on GitHub and on this Mac cost in all and how long they took, under the strip; the
                // tooltip gives each step's. With a run going, its time goes on while the menu is open.
                if let cost = cost() {
                    Spacer(minLength: 4)
                    if cost.goingParts.isEmpty {
                        figures(cost)
                    } else {
                        TimelineView(.periodic(from: .now, by: 30)) { context in
                            figures(self.cost(now: context.date) ?? cost)
                        }
                    }
                }
            }
            .padding(.leading, 66)
        }
        .padding(.vertical, 3).padding(.horizontal, 4)
        .background(RoundedRectangle(cornerRadius: 4).fill(hovering ? Color.primary.opacity(0.07) : .clear))
        // All that lights up opens the link, the line under the title and the padding too; the Watch button in it
        // keeps its own clicks.
        .contentShape(Rectangle())
        .onTapGesture { open(item.link) }
        .onHover { hovering = $0 }
    }

    private var needsYou: Bool { item.needsYou || devices.contains { $0.light == .you } }

    /// Its cost: its runs on GitHub, and a report's on this Mac (an owner's PR has none there: runs.log's `#N` is a
    /// report's).
    private func cost(now: Date = Date()) -> ItemCost? {
        ItemCost.of(item.isPR ? nil : item.name, in: store.runs[checkout]?.all ?? [], cloud: item.cloud, now: now)
    }

    private func figures(_ cost: ItemCost) -> some View {
        Text(cost.label)
            .scaledFont(.caption, digits: true)
            .foregroundStyle(.secondary)
            .fixedSize()
            .tooltip(cost.help)
    }

    private func captionText(run: FixerRun?) -> String {
        if item.fixed != nil { return Devices.caption(devices) }
        if let run { return store.activity[run.session].map { "Fixer: \($0)" } ?? "The fixer is on it" }
        return item.caption
    }
}
