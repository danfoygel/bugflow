import SwiftUI

/// Every fixer run runs.log has, newest first, for one repo or all of them: what each did, what it cost, and its
/// stream (View) or its session in the desktop app (Open).
struct HistoryView: View {
    @EnvironmentObject var store: Store
    @Environment(\.openWindow) private var openWindow
    /// The repo shown (its checkout), or "" for all of them; a repo's Runs link sets it before opening the window.
    @AppStorage("historyRepo") private var repo = ""
    @State private var selection: HistoryRow.ID?

    private var rows: [HistoryRow] {
        store.repos
            .filter { repo.isEmpty || $0.checkout == repo }
            .flatMap { status in (store.runs[status.checkout]?.all ?? []).map { HistoryRow(checkout: status.checkout, run: $0) } }
            .sorted { ($0.run.started ?? .distantPast) > ($1.run.started ?? .distantPast) }
    }

    var body: some View {
        let rows = self.rows
        VStack(spacing: 0) {
            header(rows)
            Divider()
            Table(rows, selection: $selection) {
                TableColumn("Started") { row in
                    HStack(spacing: 6) {
                        StateIcon(run: row.run)
                        Text(Format.when(row.run.started)).monospacedDigit()
                    }
                }
                .width(min: 110, ideal: 130, max: 150)
                TableColumn("Repo") { row in Text(row.run.app) }
                    .width(min: 60, ideal: 90, max: 120)
                TableColumn("Tier") { row in Text(row.run.tier ?? "–").foregroundStyle(.secondary) }
                    .width(min: 50, ideal: 90, max: 100)
                TableColumn("Took") { row in
                    Text(row.run.duration.map(Format.duration) ?? "–").monospacedDigit().foregroundStyle(.secondary)
                }
                .width(min: 40, ideal: 50, max: 60)
                TableColumn("Cost") { row in Text(row.run.cost ?? "–").monospacedDigit() }
                    .width(min: 40, ideal: 50, max: 60)
                TableColumn("Issues") { row in
                    Text(row.run.issues.map { "#\($0)" }.joined(separator: " ")).foregroundStyle(.secondary)
                }
                .width(min: 50, ideal: 80, max: 120)
                TableColumn("Result") { row in
                    Text(result(row.run)).lineLimit(1).help(row.run.summaryText ?? "")
                }
                .width(min: 200)
            }
            .contextMenu(forSelectionType: HistoryRow.ID.self) { ids in
                if let row = rows.first(where: { ids.contains($0.id) }) {
                    RunActions(run: row.run, checkout: row.checkout)
                }
            } primaryAction: { ids in
                if let row = rows.first(where: { ids.contains($0.id) }) {
                    watch(row.run, checkout: row.checkout, with: openWindow)
                }
            }
            if let row = rows.first(where: { $0.id == selection }) {
                Divider()
                Detail(row: row)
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
        let cost = rows.compactMap(\.run.costValue).reduce(0, +)
        var parts = ["\(rows.count) run\(rows.count == 1 ? "" : "s")"]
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
    let checkout: String
    let run: FixerRun
    var id: String { checkout + "\n" + run.session }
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
    let row: HistoryRow

    var body: some View {
        let run = row.run
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\(run.app) · \(Format.span(run.started, run.ended))").font(.headline)
                if let settings = [run.model, run.effort].compactMap({ $0 }).nonEmpty {
                    Text(settings.joined(separator: " · ")).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                RunActions(run: run, checkout: row.checkout)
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
