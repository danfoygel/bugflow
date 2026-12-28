import SwiftUI

/// An app's development builds on the devices (or every app's): where each device stands now, and every install from
/// this Mac, newest first, whether the updates put main on it or it came from `bugflow apps install`.
struct InstallsView: View {
    @EnvironmentObject var store: Store
    /// The app shown (its owner/name), or "" for all of them; a repo's Installs link sets it before opening the window.
    @AppStorage("installsApp") private var repo = ""
    @State private var selection: InstallRow.ID?

    private var shown: [AppStatus] { store.apps.filter { repo.isEmpty || $0.repo == repo } }

    private var rows: [InstallRow] {
        shown.flatMap { app in app.installs.enumerated().map { InstallRow(app: app, index: $0.offset, install: $0.element) } }
            .sorted { $0.install.at > $1.install.at }
    }

    var body: some View {
        let rows = self.rows
        VStack(spacing: 0) {
            header(rows)
            if let problem = store.appsProblem {
                Text(problem).scaledFont(.callout).foregroundStyle(.red)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16).padding(.bottom, 8)
            }
            if let problem = store.installProblem {
                HStack(alignment: .firstTextBaseline) {
                    Text(problem).scaledFont(.callout).foregroundStyle(.red).textSelection(.enabled)
                    Spacer()
                    Button {
                        store.installProblem = nil
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                    }
                    .buttonStyle(.borderless)
                    .help("Dismiss")
                }
                .padding(.horizontal, 16).padding(.bottom, 8)
            }
            Divider()
            ForEach(shown) { app in
                DeviceList(app: app, named: repo.isEmpty)
            }
            if !shown.isEmpty { Divider() }
            if rows.isEmpty {
                Text(store.apps.isEmpty ? "No apps registered (bin/bugflow apps add <checkout>)." : "No installs from here yet.")
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Table(rows, selection: $selection) {
                    TableColumn("When") { row in Text(Format.when(row.install.date)).monospacedDigit() }
                        .width(min: 110, ideal: 130, max: 150)
                    TableColumn("App") { row in Text(row.app.name) }
                        .width(min: 60, ideal: 100, max: 140)
                    TableColumn("Device") { row in Text(row.install.device) }
                        .width(min: 50, ideal: 70, max: 110)
                    TableColumn("How") { row in
                        Text(row.install.howText)
                            .foregroundStyle(row.install.how == "update" ? .primary : .secondary)
                            .help(row.install.how == "update" ? "The updates put main on it"
                                  : "bugflow apps install from a checkout or worktree, or Install now")
                    }
                    .width(min: 50, ideal: 70, max: 80)
                    TableColumn("Build") { row in Text(row.install.version ?? "–").monospacedDigit() }
                        .width(min: 40, ideal: 50, max: 60)
                    TableColumn("Commit") { row in
                        Text(row.install.short).scaledFont(.body, design: .monospaced).foregroundStyle(.secondary)
                            .help(row.install.commit.hasSuffix("-dirty") ? "With uncommitted changes" : row.install.commit)
                    }
                    .width(min: 60, ideal: 70, max: 90)
                    TableColumn("Branch") { row in Text(row.install.branch) }
                        .width(min: 80)
                }
                .contextMenu(forSelectionType: InstallRow.ID.self) { ids in
                    if let row = rows.first(where: { ids.contains($0.id) }), let url = row.commitURL {
                        Button("Open the commit on GitHub") { open(url) }
                    }
                } primaryAction: { ids in
                    if let row = rows.first(where: { ids.contains($0.id) }), let url = row.commitURL { open(url) }
                }
            }
        }
        .frame(minWidth: 640, minHeight: 360)
        .navigationTitle("App installs")
        .onAppear {
            // An app since removed: show them all.
            if !store.apps.isEmpty && !store.apps.contains(where: { $0.repo == repo }) { repo = "" }
            Task { await store.refreshApps() }
        }
    }

    private func header(_ rows: [InstallRow]) -> some View {
        HStack(spacing: 12) {
            Picker("App", selection: $repo) {
                Text("All apps").tag("")
                ForEach(store.apps) { app in Text(app.name).tag(app.repo) }
            }
            .labelsHidden()
            .fixedSize()
            Text(totals(rows)).scaledFont(.callout).foregroundStyle(.secondary)
            Spacer()
            Button {
                Task { await store.refreshApps() }
            } label: {
                Image(systemName: "arrow.clockwise")
            }
            .buttonStyle(.borderless)
            .help("Read the install log and the devices' last look again")
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
    }

    private func totals(_ rows: [InstallRow]) -> String {
        let updates = rows.filter { $0.install.how == "update" }.count
        var parts = ["\(rows.count) install\(rows.count == 1 ? "" : "s")"]
        if updates > 0 { parts.append("\(updates) by the updates") }
        return parts.joined(separator: " · ")
    }
}

struct InstallRow: Identifiable {
    let app: AppStatus
    let index: Int
    let install: AppInstall
    var id: String { "\(app.repo)\n\(index)" }

    var commitURL: String? {
        guard !install.commit.hasSuffix("-dirty") else { return nil }
        return "https://github.com/\(app.repo)/commit/\(install.commit)"
    }
}

/// Where each of an app's devices stands: up to date, needs an update, not answering, waiting for it to be locked,
/// held, not installed, or not looked at yet.
private struct DeviceList: View {
    let app: AppStatus
    let named: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                if named { Text(app.name).scaledFont(.subheadline, weight: .semibold) }
                Text(app.summary).scaledFont(.callout).foregroundStyle(app.error != nil ? .red : .secondary)
                    .help(named ? app.details : "")
                Spacer()
                if let main = app.main, let commit = app.commit {
                    Text("\(main) at \(String(commit.prefix(7)))")
                        .scaledFont(.caption, design: .monospaced).foregroundStyle(.secondary)
                        .help("origin/\(main) as the updates last fetched it")
                }
            }
            // Each device's line for one app; for all of them, their summaries only (the tooltip has the rest).
            if !named && !app.devices.isEmpty {
                Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 3) {
                    ForEach(app.devices) { device in
                        GridRow {
                            DeviceIcon(device: device)
                            Text(device.name).scaledFont(.callout)
                            Text(device.nameText(own: app.ownName ?? app.name) ?? "")
                                .scaledFont(.callout)
                                .foregroundStyle(device.pendingName != nil ? .orange : .secondary)
                                .help(nameHelp(device))
                            Text(device.installed == nil ? "not looked at yet" : app.stateText(device))
                                .scaledFont(.callout)
                                .foregroundStyle(device.behind || device.unanswered ? .orange
                                                 : device.installed == true ? .primary : .secondary)
                            Text(device.version.map { "build \($0)" } ?? "")
                                .scaledFont(.callout, digits: true).foregroundStyle(.secondary)
                            Text(device.why).scaledFont(.caption).foregroundStyle(.secondary).lineLimit(1)
                                .help(device.why)
                            Text(device.seen.map { "seen \(Format.when(Date(timeIntervalSince1970: $0)))" } ?? "")
                                .scaledFont(.caption).foregroundStyle(.secondary)
                                .help("When the updates last saw it on the network")
                            InstallMainButton(app: app, device: device)
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 8)
    }

    private func nameHelp(_ device: AppDevice) -> String {
        let own = app.ownName ?? app.name
        let now = device.shown.map {
            "It shows \u{201C}\($0)\u{201D} under its icon (as devicectl or the last install from here says)."
        } ?? "Nothing has said yet which name it shows."
        guard let pending = device.pendingName else {
            return device.shown == nil || device.shown == own ? "" : now + " bugflow apps name sets it."
        }
        return now + " Its next install puts \u{201C}\(pending)\u{201D} on it"
            + (device.displayName == nil ? " (its own name: bugflow apps name was cleared)." : " (bugflow apps name).")
    }
}

/// Puts main on a device now (Store.installMain), after asking: whatever's on it, and over a hold or a wait for it to
/// be locked. On every device, usable when it's on the network now (or, when devicectl can't say, the updates saw it
/// there lately); a held one can always be released this way, since the release counts even if the install doesn't
/// reach it.
private struct InstallMainButton: View {
    @EnvironmentObject var store: Store
    let app: AppStatus
    let device: AppDevice
    @State private var asking = false

    private var main: String { app.main ?? "main" }
    private var commit: String { app.commit.map { " at \(String($0.prefix(7)))" } ?? "" }
    private var build: String { device.version.map { "build \($0)" } ?? "what's on it" }
    /// Current on a build of a branch ahead of main: being tested, so installing main releases it as a hold would.
    private var testing: String? {
        guard device.state == "current", let branch = device.branch, branch != main else { return nil }
        return branch
    }
    private var usable: Bool { device.reachable != false || device.state == "held" || device.state == "waiting" }

    var body: some View {
        if store.isInstalling(app, on: device) {
            HStack(spacing: 4) {
                ProgressView().controlSize(.small)
                Text("Installing…").scaledFont(.caption).foregroundStyle(.secondary)
            }
            .help(store.installing.contains(Store.key(app, device))
                  ? "Building \(main)\(commit) if need be, then installing it on \(device.name)"
                  : "An install of \(app.name) on \(device.name) is going now")
        } else {
            Button("Install now") { asking = true }
                .controlSize(.small)
                .disabled(!usable)
                .help(help)
                .confirmationDialog("Install \(main)\(commit) on \(device.name)?", isPresented: $asking) {
                    Button("Install \(main)") { Task { await store.installMain(app, on: device) } }
                    Button("Cancel", role: .cancel) {}
                } message: {
                    Text(message + (device.isMac ? " The app opens again if it was open" : " It has to be on the network") + (device.state == "absent" || testing != nil ? "."
                         : "; if the install doesn't go through, the updates bring it to \(main) when they next see it."))
                }
        }
    }

    private var help: String {
        guard usable else {
            let when = device.seen.map { " (last seen \(Format.when(Date(timeIntervalSince1970: $0))))" } ?? ""
            return "Xcode can't reach \(device.name)\(when): wake it and unlock it, check it's on this Mac's Wi-Fi, "
                + "or plug it in"
        }
        if let testing { return "Release \(device.name) from \(testing) and install \(main)\(commit) on it now" }
        switch device.state {
        case "waiting" where device.isMac:
            return "Don't wait for its window to close: install \(main)\(commit) on this Mac now"
        case "waiting": return "Don't wait for \(device.name) to be locked: install \(main)\(commit) on it now"
        case "held": return "Override the hold: release \(device.name) and install \(main)\(commit) on it now"
        default: return "Install \(main)\(commit) on \(device.name) now"
        }
    }

    private var message: String {
        if let testing {
            return "It has a build of \(testing) (\(build)) that \(main) hasn't caught up to, so it may be testing it. "
                + "This releases it (for good, even if the install doesn't go through: the updates then replace the "
                + "\(testing) build once \(main) moves past it) and replaces it with \(main)\(commit) now."
        }
        switch device.state {
        case "unanswered":
            return "It didn't say which build it has when the updates went to install \(main): \(device.why). "
                + "This tries to replace \(build) with \(main)\(commit) now, quitting the app if it's open."
        case "waiting" where device.isMac:
            return "It's waiting for the app's window to close, so the install doesn't quit it while you're using it. "
                + "This replaces \(build) with \(main)\(commit) now."
        case "waiting":
            return "It's waiting for the device to be locked, so the install doesn't quit the app under whoever's "
                + "using it. This replaces \(build) with \(main)\(commit) now."
        case "held":
            return "It's held: \(device.why). This releases it (for good, even if the install doesn't go through) "
                + "and replaces \(build) with \(main)\(commit) now."
        case "current":
            return "It's up to date (\(build)). This installs \(main)\(commit) over it again now, quitting the app "
                + "if it's open."
        case "absent":
            return "It has no developer build of \(app.name). This puts \(main)\(commit) on it now, and the updates "
                + "keep it on \(main) from then on."
        default:
            return "This replaces \(build) with \(main)\(commit) now, quitting the app if it's open."
        }
    }
}

private struct DeviceIcon: View {
    let device: AppDevice

    var body: some View {
        switch (device.installed, device.state) {
        case (nil, _):
            Image(systemName: "questionmark.circle").foregroundStyle(.secondary)
        case (false?, _), (_, "absent"):
            Image(systemName: "minus.circle").foregroundStyle(.secondary)
        case (_, "current"):
            Image(systemName: "checkmark.circle").foregroundStyle(.green)
        case (_, "update"):
            Image(systemName: "arrow.down.circle").foregroundStyle(.orange)
        case (_, "held"):
            Image(systemName: "pause.circle").foregroundStyle(.secondary)
        case (_, "waiting") where device.isMac:
            Image(systemName: "macwindow").foregroundStyle(.secondary)
        case (_, "waiting"):
            Image(systemName: "lock.circle").foregroundStyle(.secondary)
        case (_, "unanswered"):
            Image(systemName: "exclamationmark.circle").foregroundStyle(.orange)
        default:
            Image(systemName: "circle").foregroundStyle(.secondary)
        }
    }
}
