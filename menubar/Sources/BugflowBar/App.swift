import AppKit
import ServiceManagement
import SwiftUI

/// The run a watch window follows: fixed when the window opens, so the window keeps its identity as the run goes on.
struct WatchTarget: Codable, Hashable {
    let session: String
    let app: String
    let checkout: String
    let logPath: String
    let issues: [Int]
    let started: Date?
    var model: String? = nil
    var effort: String? = nil
}

@main
struct BugflowBar: App {
    @StateObject private var store = Store()

    var body: some Scene {
        MenuBarExtra {
            MenuView()
                .environmentObject(store)
        } label: {
            MenuLabel()
                .environmentObject(store)
                .task {
                    if let dir = Snapshot.directory {
                        await Snapshot.run(store: store, to: dir)
                    } else {
                        store.start()
                    }
                }
        }
        .menuBarExtraStyle(.window)

        WindowGroup("Fixer run", id: "watch", for: WatchTarget.self) { $target in
            if let target {
                WatchView(target: target)
                    .environmentObject(store)
            }
        }
        .defaultSize(width: 760, height: 720)
    }
}

struct MenuLabel: View {
    @EnvironmentObject var store: Store

    var body: some View {
        let count = store.waitingOnOwner
        HStack(spacing: 3) {
            Image(systemName: store.running.isEmpty ? "ladybug" : "ladybug.fill")
            if count > 0 { Text("\(count)") }
        }
        .help(store.running.isEmpty ? "bugflow" : "bugflow: the fixer is running")
    }
}

enum Format {
    static let time: DateFormatter = {
        let f = DateFormatter()
        f.dateStyle = .none
        f.timeStyle = .short
        return f
    }()
    static let day: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "MMM d, h:mm a"
        return f
    }()

    static func when(_ date: Date?) -> String {
        guard let date else { return "?" }
        return Calendar.current.isDateInToday(date) ? time.string(from: date) : day.string(from: date)
    }

    /// When a run went, start to end: "10:35–10:54 AM" (the shared AM/PM said once), or the start alone when it has
    /// no end.
    static func span(_ start: Date?, _ end: Date?) -> String {
        guard let start, let end else { return when(start) }
        let calendar = Calendar.current
        guard calendar.isDate(start, inSameDayAs: end) else { return "\(when(start))–\(when(end))" }
        var from = when(start)
        let to = time.string(from: end)
        for symbol in [time.amSymbol, time.pmSymbol].compactMap({ $0 }) where from.hasSuffix(symbol) && to.hasSuffix(symbol) {
            from = String(from.dropLast(symbol.count)).trimmingCharacters(in: .whitespaces)
        }
        return "\(from)–\(to)"
    }

    static func elapsed(since date: Date?, now: Date = Date()) -> String {
        guard let date else { return "" }
        let minutes = max(0, Int(now.timeIntervalSince(date) / 60))
        return minutes < 60 ? "\(minutes)m" : "\(minutes / 60)h \(minutes % 60)m"
    }

    static func ago(_ date: Date?) -> String {
        guard let date else { return "never" }
        let seconds = Int(Date().timeIntervalSince(date))
        return seconds < 60 ? "just now" : "\(seconds / 60)m ago"
    }
}

func open(_ url: String) {
    if let url = URL(string: url) { NSWorkspace.shared.open(url) }
}

/// Opens a run's watch window and brings the app forward (a menubar app isn't active on its own).
struct WatchButton: View {
    @Environment(\.openWindow) private var openWindow
    let run: FixerRun
    let checkout: String
    var label = "Watch"

    var body: some View {
        if let log = run.logPath {
            Button(label) {
                openWindow(id: "watch", value: WatchTarget(session: run.session, app: run.app, checkout: checkout,
                                                           logPath: log, issues: run.issues, started: run.started,
                                                           model: run.model, effort: run.effort))
                NSApp.activate(ignoringOtherApps: true)
            }
        }
    }
}

struct LoginToggle: View {
    @State private var on = SMAppService.mainApp.status == .enabled

    var body: some View {
        Toggle("Open at login", isOn: $on)
            .toggleStyle(.checkbox)
            .onChange(of: on) { want in
                do {
                    if want { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
                } catch {
                    on = SMAppService.mainApp.status == .enabled
                }
            }
    }
}
