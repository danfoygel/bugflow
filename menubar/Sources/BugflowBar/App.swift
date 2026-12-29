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
    /// The run's round of its session (FixerRun.round); nil in a window restored from before there were rounds.
    var round: Int? = nil
}

extension WatchTarget {
    init?(run: FixerRun, checkout: String) {
        guard let log = run.logPath else { return nil }
        self.init(session: run.session, app: run.app, checkout: checkout, logPath: log, issues: run.issues,
                  started: run.started, model: run.ranOn ?? run.model, effort: run.effort, round: run.round)
    }
}

/// Opens a run's watch window and brings the app forward (a menubar app isn't active on its own).
@MainActor
func watch(_ run: FixerRun, checkout: String, with openWindow: OpenWindowAction) {
    guard let target = WatchTarget(run: run, checkout: checkout) else { return }
    closeMenu()
    openWindow(id: "watch", value: target)
    NSApp.activate(ignoringOtherApps: true)
}

/// Opens the history window on one repo's runs ("" for all of them).
@MainActor
func showHistory(of checkout: String, with openWindow: OpenWindowAction) {
    UserDefaults.standard.set(checkout, forKey: "historyRepo")
    closeMenu()
    openWindow(id: "history")
    NSApp.activate(ignoringOtherApps: true)
}

/// Opens the installs window on one app (its owner/name, "" for all of them).
@MainActor
func showInstalls(of repo: String, with openWindow: OpenWindowAction) {
    UserDefaults.standard.set(repo, forKey: "installsApp")
    closeMenu()
    openWindow(id: "installs")
    NSApp.activate(ignoringOtherApps: true)
}

/// Closes the menubar window if it's open. It floats above ordinary windows, so a window opened from it would show
/// up behind it. It's closed the way a click on the status item closes it, so SwiftUI knows it's shut and the next
/// click opens it again.
@MainActor
func closeMenu() {
    guard let menu = WindowAnchor.menu, menu.isVisible else { return }
    if let button = statusItemButton() {
        button.performClick(nil)
    } else {
        menu.orderOut(nil)
    }
}

/// The button in the menubar that opens and closes the menubar window.
@MainActor
func statusItemButton() -> NSButton? {
    func button(in view: NSView?) -> NSButton? {
        guard let view else { return nil }
        if let found = view as? NSButton { return found }
        return view.subviews.lazy.compactMap { button(in: $0) }.first
    }
    let item = NSApp.windows.first { String(describing: type(of: $0)).contains("StatusBar") }
    return button(in: item?.contentView)
}

@main
struct BugflowBar: App {
    @StateObject private var store = Store()

    var body: some Scene {
        MenuBarExtra {
            MenuView()
                .environmentObject(store)
                .fontScaled()
        } label: {
            MenuLabel()
                .environmentObject(store)
                .task {
                    FontScale.install()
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
                    .fontScaled()
            }
        }
        .defaultSize(width: 760, height: 720)

        Window("Fixer runs", id: "history") {
            HistoryView()
                .environmentObject(store)
                .fontScaled()
        }
        .defaultSize(width: 900, height: 560)

        Window("App installs", id: "installs") {
            InstallsView()
                .environmentObject(store)
                .fontScaled()
        }
        .defaultSize(width: 820, height: 560)
    }
}

struct MenuLabel: View {
    @EnvironmentObject var store: Store

    var body: some View {
        let count = store.waitingOnOwner
        HStack(spacing: 3) {
            Image(nsImage: MenuIcon.image(running: !store.running.isEmpty, dot: store.iconDot))
            if count > 0 { Text("\(count)") }
        }
        .help(help)
    }

    private var help: String {
        var parts = [store.running.isEmpty ? "bugflow" : "bugflow: the fixer is running"]
        if store.fixerPaused != nil { parts.append("the fixer is paused") }
        if store.installsPaused != nil { parts.append("the app updates are paused") }
        if store.optimizerPaused != nil { parts.append("the optimizer is paused") }
        if store.loginFailure != nil { parts.append("Claude can't log in, so the fixer is stopped") }
        if !store.memoryHolds.isEmpty { parts.append("fixes are waiting for memory pressure to ease") }
        if store.devicesBehind { parts.append("a device needs an update") }
        return parts.joined(separator: " · ")
    }
}

/// The menubar icon: the ladybug, with a dot at its top right: red while Claude can't log in or memory pressure
/// holds fixer sessions back, orange when a device needs an update. The menubar draws a template image in its own colour, which would turn the dot
/// grey too, so with the dot the image isn't a template: it draws the ladybug in the menubar's colour itself, each time
/// the menubar draws it.
enum MenuIcon {
    enum Dot {
        case login, memory, devices

        var color: NSColor { self == .devices ? .systemOrange : .systemRed }
        var description: String {
            switch self {
            case .login: "bugflow: Claude can't log in, so the fixer is stopped"
            case .memory: "bugflow: fixes are waiting for memory pressure to ease"
            case .devices: "bugflow: a device needs an update"
            }
        }
    }

    static func image(running: Bool, dot: Dot?) -> NSImage {
        let config = NSImage.SymbolConfiguration(pointSize: 13, weight: .regular)
        guard let symbol = NSImage(systemSymbolName: running ? "ladybug.fill" : "ladybug",
                                   accessibilityDescription: "bugflow")?.withSymbolConfiguration(config) else {
            return NSImage()
        }
        guard let dot else {
            symbol.isTemplate = true
            return symbol
        }
        let size = symbol.size
        let image = NSImage(size: size, flipped: false) { rect in
            guard let cg = NSGraphicsContext.current?.cgContext else { return false }
            // In a layer of its own, so tinting the ladybug and cutting round the dot touch only the icon.
            cg.beginTransparencyLayer(auxiliaryInfo: nil)
            symbol.draw(in: rect)
            // The menubar's light or dark follows the wallpaper, not the app, so the colour is the status item's.
            MainActor.assumeIsolated {
                let appearance = statusItemButton()?.effectiveAppearance ?? NSAppearance.currentDrawing()
                appearance.performAsCurrentDrawingAppearance { NSColor.labelColor.set() }
            }
            rect.fill(using: .sourceAtop)
            let d = (size.height * 0.4).rounded()
            let spot = NSRect(x: rect.maxX - d, y: rect.maxY - d, width: d, height: d)
            cg.setBlendMode(.clear)
            NSBezierPath(ovalIn: spot.insetBy(dx: -1.25, dy: -1.25)).fill()
            cg.setBlendMode(.normal)
            dot.color.set()
            NSBezierPath(ovalIn: spot).fill()
            cg.endTransparencyLayer()
            return true
        }
        image.cacheMode = .never  // redrawn in the menubar's current colour when it switches between light and dark
        image.accessibilityDescription = dot.description
        return image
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
        return elapsed(now.timeIntervalSince(date))
    }

    /// "18m", "1h 5m".
    static func elapsed(_ seconds: TimeInterval) -> String {
        let minutes = max(0, Int(seconds / 60))
        return minutes < 60 ? "\(minutes)m" : "\(minutes / 60)h \(minutes % 60)m"
    }

    /// How long a run took: "45s", "18m", "1h 5m".
    static func duration(_ seconds: TimeInterval) -> String {
        let s = max(0, Int(seconds))
        return s < 60 ? "\(s)s" : s < 3600 ? "\(s / 60)m" : "\(s / 3600)h \(s % 3600 / 60)m"
    }

    /// How long a run going now has been at it, to the second so it ticks: "45s", "6m 12s", "1h 5m 3s".
    static func running(since start: Date, now: Date = Date()) -> String { running(now.timeIntervalSince(start)) }

    static func running(_ seconds: TimeInterval) -> String {
        let s = max(0, Int(seconds))
        return s < 60 ? "\(s)s" : s < 3600 ? "\(s / 60)m \(s % 60)s" : "\(s / 3600)h \(s % 3600 / 60)m \(s % 60)s"
    }

    /// A model as people name it: "claude-opus-5-5" → "Opus 5.5", "claude-3-5-sonnet-20241022" → "Sonnet 3.5",
    /// "opus" → "Opus", "claude-opus-4-6[1m]" → "Opus 4.6 [1m]". A name it can't read that way is left as it is.
    static func model(_ id: String) -> String {
        var name = id, suffix = ""
        if let bracket = name.firstIndex(of: "[") { suffix = " " + name[bracket...]; name = String(name[..<bracket]) }
        if name.hasPrefix("claude-") { name.removeFirst("claude-".count) }
        var parts = name.split(separator: "-").map(String.init)
        // A dated snapshot's date: claude-opus-4-5-20251101.
        if let last = parts.last, last.count == 8, last.allSatisfy(\.isNumber) { parts.removeLast() }
        let words = parts.filter { !$0.allSatisfy(\.isNumber) }, numbers = parts.filter { $0.allSatisfy(\.isNumber) }
        guard words.count == 1, words[0].allSatisfy(\.isLetter) else { return id }
        return ([words[0].capitalized] + (numbers.isEmpty ? [] : [numbers.joined(separator: ".")]))
            .joined(separator: " ") + suffix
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

/// Opens each in its own tab of the default browser, in order: one request to the browser with all of them, since
/// one `open` each can land them out of order.
func open(all urls: [String]) {
    let urls = urls.compactMap(URL.init(string:))
    guard let first = urls.first else { return }
    guard let browser = NSWorkspace.shared.urlForApplication(toOpen: first) else {
        urls.forEach { NSWorkspace.shared.open($0) }
        return
    }
    NSWorkspace.shared.open(urls, withApplicationAt: browser, configuration: NSWorkspace.OpenConfiguration())
}

/// Opens a run's watch window.
struct WatchButton: View {
    @Environment(\.openWindow) private var openWindow
    let run: FixerRun
    let checkout: String
    var label = "Watch"

    var body: some View {
        if run.logPath != nil {
            Button(label) { watch(run, checkout: checkout, with: openWindow) }
        }
    }
}

struct LoginToggle: View {
    @State private var on = SMAppService.mainApp.status == .enabled

    var body: some View {
        Toggle("Open at login", isOn: $on)
            .toggleStyle(.checkbox)
            .onChange(of: on) { _, want in
                do {
                    if want { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
                } catch {
                    on = SMAppService.mainApp.status == .enabled
                }
            }
    }
}
