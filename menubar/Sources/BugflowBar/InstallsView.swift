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
                Text(problem).font(.callout).foregroundStyle(.red)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16).padding(.bottom, 8)
            }
            if let problem = store.installProblem {
                HStack(alignment: .firstTextBaseline) {
                    Text(problem).font(.callout).foregroundStyle(.red).textSelection(.enabled)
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
                                  : "bugflow apps install from a checkout or worktree, or Install main over a hold")
                    }
                    .width(min: 50, ideal: 70, max: 80)
                    TableColumn("Build") { row in Text(row.install.version ?? "–").monospacedDigit() }
                        .width(min: 40, ideal: 50, max: 60)
                    TableColumn("Commit") { row in
                        Text(row.install.short).font(.body.monospaced()).foregroundStyle(.secondary)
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
            Text(totals(rows)).font(.callout).foregroundStyle(.secondary)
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

/// Where each of an app's devices stands: up to date, needs an update, waiting for it to be locked, held, not
/// installed, or not looked at yet.
private struct DeviceList: View {
    let app: AppStatus
    let named: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                if named { Text(app.name).font(.subheadline.weight(.semibold)) }
                Text(app.summary).font(.callout).foregroundStyle(app.error != nil ? .red : .secondary)
                    .help(named ? app.details : "")
                Spacer()
                if let main = app.main, let commit = app.commit {
                    Text("\(main) at \(String(commit.prefix(7)))")
                        .font(.caption.monospaced()).foregroundStyle(.secondary)
                        .help("origin/\(main) as the updates last fetched it")
                }
            }
            // Each device's line for one app; for all of them, their summaries only (the tooltip has the rest).
            if !named && !app.devices.isEmpty {
                Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 3) {
                    ForEach(app.devices) { device in
                        GridRow {
                            DeviceIcon(device: device)
                            Text(device.name).font(.callout)
                            Text(device.installed == nil ? "not looked at yet" : app.stateText(device))
                                .font(.callout)
                                .foregroundStyle(device.behind ? .orange : device.installed == true ? .primary : .secondary)
                            Text(device.version.map { "build \($0)" } ?? "")
                                .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                            Text(device.why).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                .help(device.why)
                            Text(device.seen.map { "seen \(Format.when(Date(timeIntervalSince1970: $0)))" } ?? "")
                                .font(.caption).foregroundStyle(.secondary)
                                .help("When the updates last saw it on the network")
                            if device.state == "held" || device.state == "waiting" {
                                InstallMainButton(app: app, device: device)
                            }
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 8)
    }
}

/// Overrides a held device's hold, or a device's wait for it to be locked: releases it and installs main on it now
/// (Store.installMain), after asking.
private struct InstallMainButton: View {
    @EnvironmentObject var store: Store
    let app: AppStatus
    let device: AppDevice
    @State private var asking = false

    private var main: String { app.main ?? "main" }
    private var commit: String { app.commit.map { " at \(String($0.prefix(7)))" } ?? "" }

    var body: some View {
        if store.installing.contains(Store.key(app, device)) {
            HStack(spacing: 4) {
                ProgressView().controlSize(.small)
                Text("Installing…").font(.caption).foregroundStyle(.secondary)
            }
            .help("Building \(main)\(commit) if need be, then installing it on \(device.name)")
        } else {
            Button("Install \(main)") { asking = true }
                .controlSize(.small)
                .help(device.state == "waiting"
                      ? "Don't wait for \(device.name) to be locked: install \(main)\(commit) on it now"
                      : "Override the hold: release \(device.name) and install \(main)\(commit) on it now")
                .confirmationDialog("Install \(main)\(commit) on \(device.name)?", isPresented: $asking) {
                    Button("Install \(main)") { Task { await store.installMain(app, on: device) } }
                    Button("Cancel", role: .cancel) {}
                } message: {
                    Text((device.state == "waiting"
                          ? "It's waiting for the device to be locked, so the install doesn't quit the app under "
                            + "whoever's using it. This replaces "
                          : "It's held: \(device.why). This releases it and replaces ")
                         + (device.version.map { "build \($0)" } ?? "what's on it")
                         + " with \(main)\(commit) now. It has to be on the network; if the install doesn't go "
                         + "through, it stays released, and the updates bring it to \(main) when they next see it.")
                }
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
        case (_, "waiting"):
            Image(systemName: "lock.circle").foregroundStyle(.secondary)
        default:
            Image(systemName: "circle").foregroundStyle(.secondary)
        }
    }
}
