import SwiftUI

/// A repo's last 30 days on GitHub, as `bugflow stats` prints them (runner/bugflow.py project_stats, which keeps them
/// and asks GitHub at most every 10 minutes): when each issue and PR was opened, and its Claude runs there.
struct GitHubStats: Codable, Equatable {
    struct Run: Codable, Equatable {
        let at: Date
        let cost: Double
        let secs: Double
    }

    let issues: [Date]
    let prs: [Date]
    let runs: [Run]

    /// `bugflow stats`' output, by checkout. Its keys are paths, so no key conversion.
    static func decode(_ data: Data) throws -> [String: GitHubStats] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode([String: GitHubStats].self, from: data)
    }
}

/// The figures beside a repo's name: its last 30 days, today included, on GitHub and in the runs on this Mac that have
/// ended. The store keeps each repo's and works it out again only when what it's made of changes (Store.updateStats).
struct ProjectStats: Equatable {
    static let days = 30

    /// What happened each day, oldest first, today last: issues opened, PRs opened and agent runs.
    var activity = [Int](repeating: 0, count: days)
    var issues = 0
    var prs = 0
    var macRuns = 0
    var macSeconds: TimeInterval = 0
    var macCost = 0.0
    var cloudRuns = 0
    var cloudSeconds: TimeInterval = 0
    var cloudCost = 0.0

    var seconds: TimeInterval { macSeconds + cloudSeconds }
    var cost: Double { macCost + cloudCost }

    static func of(_ github: GitHubStats, runs: [FixerRun], now: Date = Date(), calendar: Calendar = .current)
        -> ProjectStats {
        var stats = ProjectStats()
        let today = calendar.startOfDay(for: now)
        /// Counts it on its day; false when that's outside the window.
        func count(_ date: Date) -> Bool {
            // By the calendar, as a day can be 23 or 25 hours long.
            guard let ago = calendar.dateComponents([.day], from: calendar.startOfDay(for: date), to: today).day,
                  (0..<days).contains(ago) else { return false }
            stats.activity[days - 1 - ago] += 1
            return true
        }
        for date in github.issues where count(date) { stats.issues += 1 }
        for date in github.prs where count(date) { stats.prs += 1 }
        for run in github.runs where count(run.at) {
            stats.cloudRuns += 1
            stats.cloudSeconds += run.secs
            stats.cloudCost += run.cost
        }
        for run in runs where run.ended != nil {
            guard let started = run.started, count(started) else { continue }
            stats.macRuns += 1
            stats.macSeconds += run.duration ?? 0
            stats.macCost += run.costValue ?? 0
        }
        return stats
    }

    /// "149 issues", "1 PR".
    static func counted(_ n: Int, _ one: String) -> String { "\(n.formatted()) \(one)\(n == 1 ? "" : "s")" }
    /// Whole hours from one on, whole dollars from ten: the tooltip has the rest.
    static func time(_ seconds: TimeInterval) -> String {
        seconds >= 3600 ? "\(Int((seconds / 3600).rounded()).formatted())h" : Format.elapsed(seconds)
    }
    static func dollars(_ cost: Double) -> String {
        cost >= 10 ? "$\(Int(cost.rounded()).formatted())" : ItemCost.dollars(cost)
    }

    var help: String {
        func runs(_ n: Int, _ seconds: TimeInterval, _ cost: Double) -> String {
            "\(Self.counted(n, "agent run")), \(Format.elapsed(seconds)), \(ItemCost.dollars(cost))"
        }
        return """
        The last \(Self.days) days, today included:
        \(Self.counted(issues, "issue")) and \(Self.counted(prs, "PR")) opened
        On this Mac: \(runs(macRuns, macSeconds, macCost))
        On GitHub: \(runs(cloudRuns, cloudSeconds, cloudCost))
        The line is issues opened, PRs opened and agent runs a day: \(activity.max() ?? 0) at its highest
        Only bugflow's own agents count, each run once it ends
        """
    }
}

/// A repo's figures in its section's top row. Each has a column of its own, so they line up from repo to repo.
struct ProjectStatsView: View {
    let stats: ProjectStats
    @Environment(\.fontScale) private var scale

    var body: some View {
        HStack(spacing: 6) {
            Sparkline(values: stats.activity)
                .frame(width: 48 * scale, height: 13 * scale)
            figure(ProjectStats.counted(stats.issues, "issue"), width: 55)
            figure(ProjectStats.counted(stats.prs, "PR"), width: 43)
            figure(ProjectStats.time(stats.seconds), width: 26)
            figure(ProjectStats.dollars(stats.cost), width: 34)
        }
        .contentShape(Rectangle())
        .tooltip(stats.help)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(stats.help)
    }

    private func figure(_ text: String, width: CGFloat) -> some View {
        Text(text).scaledFont(.caption, digits: true).foregroundStyle(.secondary)
            .fixedSize()
            .frame(minWidth: width * scale, alignment: .trailing)
    }
}

/// A line through the values from zero to their highest, with a dot on the last.
struct Sparkline: View {
    let values: [Int]

    var body: some View {
        Canvas { context, size in
            let top = CGFloat(max(values.max() ?? 0, 1)), dot: CGFloat = 2
            let box = CGRect(origin: .zero, size: size).insetBy(dx: dot, dy: dot)
            let points = values.enumerated().map { i, value in
                CGPoint(x: box.minX + box.width * CGFloat(i) / CGFloat(max(values.count - 1, 1)),
                        y: box.maxY - box.height * CGFloat(value) / top)
            }
            guard let first = points.first, let last = points.last else { return }
            var line = Path()
            line.addLines(points)
            var area = line
            area.addLine(to: CGPoint(x: last.x, y: box.maxY))
            area.addLine(to: CGPoint(x: first.x, y: box.maxY))
            area.closeSubpath()
            context.fill(area, with: .color(.accentColor.opacity(0.15)))
            context.stroke(line, with: .color(.accentColor), style: StrokeStyle(lineWidth: 1, lineJoin: .round))
            context.fill(Path(ellipseIn: CGRect(x: last.x - dot, y: last.y - dot, width: 2 * dot, height: 2 * dot)),
                         with: .color(.accentColor))
        }
    }
}
