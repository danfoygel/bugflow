import SwiftUI

/// A Claude Code session open in the Claude desktop app now. Claude Code keeps a file for each of its processes
/// (`~/.claude/sessions/<pid>.json`), gone when the process ends; the files are its own, not a documented format: if
/// they change, the menu just lists no sessions.
struct ClaudeSession: Hashable, Identifiable {
    enum State: Hashable { case working, waiting, idle }

    /// The desktop app's id for it (`local_…`).
    let id: String
    let title: String
    let cwd: String
    let state: State
    /// When it got to that state.
    let since: Date?
    let started: Date?
    /// The PRs it opened, or that its Auto-fix is on for, by URL (SessionPRs), in lower case.
    var prs: Set<String> = []

    static let directory = NSString(string: "~/.claude/sessions").expandingTildeInPath

    /// Its page in the desktop app: the app's own route for a session, by its id. (`claude://resume` takes the CLI's
    /// id instead, and imports the session as a new one.)
    var link: String { "claude://claude.ai/epitaxy/\(id)" }

    /// "working 3m", "waiting for you 3m", "idle 1h 5m".
    func caption(now: Date = Date()) -> String {
        let what: String
        switch state {
        case .working: what = "working"
        case .waiting: what = "waiting for you"
        case .idle: what = "idle"
        }
        return since == nil ? what : "\(what) \(Format.elapsed(since: since, now: now))"
    }

    private struct File: Decodable {
        let pid: Int32
        let cwd: String
        let hostSessionId: String?
        let name: String?
        let status: String?
        let statusUpdatedAt: Double?
        let startedAt: Double?
    }

    /// Reads one process's file: nil for one the desktop app can't open (in a terminal, or the fixer's own), or whose
    /// process is gone.
    static func parse(_ data: Data, alive: (Int32) -> Bool = isAlive) -> ClaudeSession? {
        guard let file = try? JSONDecoder().decode(File.self, from: data),
              let id = file.hostSessionId,
              id.range(of: "^local_[A-Za-z0-9-]+$", options: .regularExpression) != nil,
              alive(file.pid) else { return nil }
        let state: State = file.status == "busy" ? .working : file.status == "waiting" ? .waiting : .idle
        let title = file.name.flatMap { $0.isEmpty ? nil : $0 } ?? (file.cwd as NSString).lastPathComponent
        return ClaudeSession(id: id, title: title, cwd: file.cwd, state: state,
                             since: file.statusUpdatedAt.map { Date(timeIntervalSince1970: $0 / 1000) },
                             started: file.startedAt.map { Date(timeIntervalSince1970: $0 / 1000) })
    }

    /// Every session open now, the latest started first.
    static func read(directory: String = directory, alive: (Int32) -> Bool = isAlive) -> [ClaudeSession] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: directory)) ?? []
        let found = names.filter { $0.hasSuffix(".json") }.compactMap { name in
            FileManager.default.contents(atPath: directory + "/" + name).flatMap { parse($0, alive: alive) }
        }.sorted { ($0.started ?? .distantPast, $0.id) > ($1.started ?? .distantPast, $1.id) }
        // One restarting can have two processes for a moment: the later one is it.
        var seen: Set<String> = []
        return found.filter { seen.insert($0.id).inserted }
    }

    /// The sessions by the checkout each works in: its folder or one inside it, as the desktop app's worktrees
    /// (`<checkout>/.claude/worktrees/…`) are. With one checkout inside another, the inner one's.
    static func byCheckout(_ sessions: [ClaudeSession], checkouts: [String]) -> [String: [ClaudeSession]] {
        Dictionary(grouping: sessions) { session in
            checkouts.filter { session.cwd == $0 || session.cwd.hasPrefix($0 + "/") }.max { $0.count < $1.count } ?? ""
        }.filter { !$0.key.isEmpty }
    }

    /// The sessions by the item (its id) each shows under, one whose PR it's on: the item itself, or a bug report's fix
    /// PR. A session with several shows under each that's open, or with none open under the newest merged one still
    /// listed. The ones left out of this are on none of the items.
    static func byItem(_ sessions: [ClaudeSession], items: [StatusItem]) -> [String: [ClaudeSession]] {
        var out: [String: [ClaudeSession]] = [:]
        for session in sessions {
            let on = items.filter { item in
                (item.isPR ? item.url : item.prUrl).map { session.prs.contains($0.lowercased()) } ?? false
            }
            let open = on.filter { $0.fixed == nil }
            let newest = on.max { ($0.fixed?.mergedAt ?? "") < ($1.fixed?.mergedAt ?? "") }
            for item in open.isEmpty ? [newest].compactMap({ $0 }) : open { out[item.id, default: []].append(session) }
        }
        return out
    }

    static func isAlive(_ pid: Int32) -> Bool { kill(pid, 0) == 0 || errno == EPERM }
}

/// The PRs of each session, from the desktop app's own file for it (`<account>/<org>/<session>.json`, which the runner
/// reads for Auto-fix too: runner/bugflow.py autofix_sessions). Those files are big, and there's one for every session
/// there ever was: only an open session's is read, and again only once it has changed.
final class SessionPRs {
    static let directory = NSString(string: "~/Library/Application Support/Claude/claude-code-sessions")
        .expandingTildeInPath

    private let root: String
    private var read: [String: (path: String, changed: Date, prs: Set<String>)] = [:]

    init(root: String = directory) { self.root = root }

    /// The sessions, each with its PRs (none for one whose file is missing or can't be read).
    func fill(_ sessions: [ClaudeSession]) -> [ClaudeSession] {
        read = read.filter { id, _ in sessions.contains { $0.id == id } }
        return sessions.map { session in
            var session = session
            session.prs = prs(of: session.id)
            return session
        }
    }

    private func prs(of id: String) -> Set<String> {
        let known = read[id]
        guard let path = known?.path ?? find(id), let changed = Self.changed(path) else {
            read[id] = nil
            return []
        }
        if let known, known.changed == changed { return known.prs }
        // One caught half written keeps what it had, and is read again next time.
        guard let data = FileManager.default.contents(atPath: path), let prs = Self.parse(data) else {
            return known?.prs ?? []
        }
        read[id] = (path, changed, prs)
        return prs
    }

    private func find(_ id: String) -> String? {
        let files = FileManager.default
        for account in (try? files.contentsOfDirectory(atPath: root)) ?? [] {
            for org in (try? files.contentsOfDirectory(atPath: "\(root)/\(account)")) ?? [] {
                let path = "\(root)/\(account)/\(org)/\(id).json"
                if files.fileExists(atPath: path) { return path }
            }
        }
        return nil
    }

    private static func changed(_ path: String) -> Date? {
        (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
    }

    /// The PRs that are the session's: not ones it only looked at, or its worktree came with.
    static func parse(_ data: Data) -> Set<String>? {
        guard let file = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return nil }
        let prs = file["prs"] as? [[String: Any]] ?? []
        return Set(prs.filter { $0["own"] as? Bool == true || $0["autoFix"] as? Bool == true }
            .compactMap { ($0["url"] as? String)?.lowercased() })
    }
}

/// A session's line: its title, and whether it's working. A click opens it in the desktop app. It goes under the item
/// whose PR it's on (`linked`: smaller, in line with the item's title), or else at the end of its project.
struct SessionRow: View {
    let session: ClaudeSession
    var linked = false
    @State private var hovering = false
    @Environment(\.fontScale) private var scale

    var body: some View {
        HStack(spacing: linked ? 5 : 8) {
            Image(systemName: session.state == .idle ? "bubble.left" : "bubble.left.fill")
                .scaledFont(.caption)
                .foregroundStyle(color)
                .frame(width: linked ? nil : 58 * scale, alignment: .leading)
            Text(session.title).scaledFont(linked ? .caption : .callout).lineLimit(1).truncationMode(.tail)
            Spacer(minLength: 4)
            TimelineView(.periodic(from: .now, by: 30)) { context in
                Text(session.caption(now: context.date))
                    .scaledFont(.caption, digits: true)
                    .foregroundStyle(color)
                    .fixedSize()
            }
        }
        .padding(.vertical, linked ? 2 : 3).padding(.horizontal, 4)
        .background(RoundedRectangle(cornerRadius: 4).fill(hovering ? Color.primary.opacity(0.07) : .clear))
        .contentShape(Rectangle())
        .onTapGesture(perform: show)
        .onHover { hovering = $0 }
        .padding(.leading, linked ? 66 : 0)
        .tooltip("Open this session in the Claude desktop app")
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction(.default, show)
    }

    private var color: Color {
        switch session.state {
        case .working: return .light(.auto)
        case .waiting: return .light(.you)
        case .idle: return .secondary
        }
    }

    private func show() {
        closeMenu()
        open(session.link)
    }
}
