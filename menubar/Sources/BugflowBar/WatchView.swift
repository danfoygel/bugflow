import SwiftUI

/// A fixer run as it happens: its stream, followed as the file grows, newest at the bottom.
struct WatchView: View {
    @EnvironmentObject var store: Store
    let target: WatchTarget
    @StateObject private var tail: StreamTail
    @State private var follow = true
    @State private var prompt: StreamEntry?

    init(target: WatchTarget) {
        self.target = target
        _tail = StateObject(wrappedValue: StreamTail(path: target.logPath))
    }

    private var run: FixerRun? {
        store.runs[target.checkout]?.run(target.session, round: target.round)
    }
    /// The session's runs, its first round first: a resumed round's stream goes on in the same file, each round
    /// beginning with a `Started` line.
    private var rounds: [FixerRun] {
        store.runs[target.checkout]?.all.filter { $0.session == target.session } ?? []
    }

    /// Under each `Started` line after the first, why that round started (runs.log's reasons): bin/bugflow doesn't
    /// save a resumed round's prompt.
    private func roundStarts(_ entries: [StreamEntry]) -> [Int: StreamEntry] {
        let rounds = self.rounds
        var marks: [Int: StreamEntry] = [:]
        var round = 0
        for entry in entries where entry.kind == .info && !entry.nested {
            if round > 0, round < rounds.count {
                let run = rounds[round]
                marks[entry.id] = StreamEntry(kind: .prompt, time: run.started, title: run.reasons.joined(separator: "; "),
                                              detail: "Resumed: " + run.reasons.joined(separator: "\n"),
                                              toolName: "Round \(round + 1)")
            }
            round += 1
        }
        return marks
    }
    /// The session's latest round: the stream file is the session's, so a round resumed while this window is open
    /// streams into it, whichever round the window was opened for.
    private var latest: FixerRun? { store.runs[target.checkout]?.run(target.session) }
    private var isRunning: Bool { latest?.state == .running && !tail.finished }
    /// The run's progress: what it says, not its tool calls (those are in the Log). The working line under them
    /// shows it's still busy between messages. A subagent's call stays, as the row its (indented) messages go under.
    private var shown: [StreamEntry] {
        tail.entries.filter { $0.kind != .tool || $0.toolName == "Agent" || $0.toolName == "Task" }
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        // Under the stream's first line (`Started · <model>`), or alone until there is one.
                        if tail.entries.isEmpty, let prompt {
                            EntryRow(entry: prompt)
                        }
                        let marks = roundStarts(tail.entries)
                        ForEach(shown) { entry in
                            EntryRow(entry: entry).id(entry.id)
                            if entry.id == 0, let prompt {
                                EntryRow(entry: prompt)
                            }
                            if let mark = marks[entry.id] {
                                EntryRow(entry: mark)
                            }
                        }
                        if isRunning {
                            TimelineView(.periodic(from: .now, by: 1)) { context in
                                HStack(spacing: 6) {
                                    ProgressView().controlSize(.small)
                                    Text("Working · last update \(Int(context.date.timeIntervalSince(tail.lastChange)))s ago")
                                        .scaledFont(.caption).foregroundStyle(.secondary)
                                }
                            }
                            .id(-1)
                        }
                    }
                    .padding(16)
                    .textSelection(.enabled)
                }
                .onChange(of: tail.entries.count) {
                    guard follow else { return }
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo(isRunning ? -1 : (shown.last?.id ?? 0), anchor: .bottom)
                    }
                }
            }
        }
        .frame(minWidth: 520, minHeight: 360)
        .navigationTitle("\(target.app) fixer · \(Format.when(target.started))")
        .onAppear { tail.start() }
        .task {
            // The saved prompt is the session's first round's, whichever round this window is for.
            let started = rounds.first?.started ?? target.started
            let (log, session) = (target.logPath, target.session)
            let text = await Task.detached { Runs.prompt(logPath: log, session: session) }.value
            guard let text else { return }
            let first = text.split(separator: "\n").first.map(String.init) ?? ""
            prompt = StreamEntry(kind: .prompt, time: started, title: first, detail: text, toolName: "Prompt")
        }
        .onDisappear { tail.stop() }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                status
                if let settings {
                    Text(settings).scaledFont(.callout).foregroundStyle(.secondary)
                        .help("The model and effort this session runs on")
                }
                Spacer()
                Toggle("Follow", isOn: $follow).toggleStyle(.switch).controlSize(.small)
                // Not while any round of the session is going.
                if let latest {
                    OpenButton(run: latest, checkout: target.checkout, label: "Open in Claude")
                }
                Button {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: target.logPath)])
                } label: {
                    Label("Log", systemImage: "doc.text.magnifyingglass")
                }
                .help(target.logPath)
            }
            if !target.issues.isEmpty {
                HStack(spacing: 10) {
                    ForEach(target.issues, id: \.self) { number in
                        if let issue = store.repos.first(where: { $0.checkout == target.checkout })?
                            .allIssues.first(where: { $0.inBugsRepo && $0.number == number }) {
                            Button("#\(number)") { open(issue.url) }
                                .buttonStyle(.link)
                                .help(issue.title)
                        } else {
                            Text("#\(number)").foregroundStyle(.secondary)
                        }
                    }
                }
                .scaledFont(.callout)
            }
            if let reasons = run?.reasons, target.issues.isEmpty {
                Text(reasons.joined(separator: "; ")).scaledFont(.callout).foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
    }

    /// `Opus 5.5 · high`: from the target, else the run as runs.log and its stream have it now.
    private var settings: String? {
        let model = run?.ranOn ?? target.model ?? run?.model
        let parts = [model.map(Format.model), target.effort ?? run?.effort].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    @ViewBuilder private var status: some View {
        if isRunning {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                // Its time at it, the Mac's sleep left out.
                let took = latest?.elapsed(now: context.date).map(Format.elapsed)
                Label("Running \(took ?? Format.elapsed(since: target.started, now: context.date))",
                      systemImage: "ladybug.fill")
                    .foregroundStyle(.orange)
            }
            .scaledFont(.headline)
        } else if let latest, latest.state == .stopped {
            Label("Stopped without a result", systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
                .scaledFont(.headline)
        } else {
            Label("Finished \(Format.when(latest?.ended))", systemImage: "checkmark.circle").foregroundStyle(.green)
                .scaledFont(.headline)
        }
    }
}

private struct EntryRow: View {
    let entry: StreamEntry
    @State private var expanded = false
    @Environment(\.fontScale) private var scale

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(entry.time.map { Format.time.string(from: $0) } ?? "")
                .scaledFont(.caption, digits: true)
                .foregroundStyle(.tertiary)
                .frame(width: 58 * scale, alignment: .trailing)
            content
                .padding(.leading, entry.nested ? 18 : 0)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder private var content: some View {
        switch entry.kind {
        case .info:
            Text(entry.title).scaledFont(.caption).foregroundStyle(.secondary)
        case .text:
            Text(markdown(entry.title))
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 8).fill(Color.accentColor.opacity(0.08)))
        case .tool, .prompt:
            VStack(alignment: .leading, spacing: 4) {
                Button {
                    expanded.toggle()
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: expanded ? "chevron.down" : "chevron.right")
                            .scaledFont(.caption2).foregroundStyle(.secondary).frame(width: 10)
                        Image(systemName: icon).foregroundStyle(entry.isError ? .red : .secondary)
                        Text(entry.toolName ?? "").scaledFont(.callout, weight: .medium)
                        Text(entry.title).scaledFont(.callout).foregroundStyle(.secondary).lineLimit(1)
                        if entry.kind == .tool && entry.output == nil {
                            ProgressView().controlSize(.mini)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                if expanded {
                    if let detail = entry.detail, !detail.isEmpty {
                        Code(text: detail)
                    }
                    if let output = entry.output, !output.isEmpty {
                        Code(text: output, tint: entry.isError ? .red : nil)
                    }
                }
            }
        case .done:
            VStack(alignment: .leading, spacing: 6) {
                Label(entry.title, systemImage: entry.isError ? "xmark.octagon" : "checkmark.seal")
                    .scaledFont(.headline)
                    .foregroundStyle(entry.isError ? .red : .green)
                if let detail = entry.detail {
                    Text(markdown(detail))
                }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8).stroke(Color.secondary.opacity(0.3)))
        }
    }

    private var icon: String {
        if entry.kind == .prompt { return "text.bubble" }
        switch entry.toolName {
        case "Bash": return "terminal"
        case "Read": return "doc.text"
        case "Edit", "Write", "MultiEdit": return "pencil"
        case "Grep", "Glob": return "magnifyingglass"
        case "Task", "Agent": return "person.2"
        case "WebFetch", "WebSearch": return "globe"
        default: return "wrench.and.screwdriver"
        }
    }

    private func markdown(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        return (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
    }
}

private struct Code: View {
    let text: String
    var tint: Color?

    var body: some View {
        Text(text)
            .scaledFont(.caption, design: .monospaced)
            .foregroundStyle(tint ?? .primary)
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(0.05)))
            .padding(.leading, 16)
    }
}
