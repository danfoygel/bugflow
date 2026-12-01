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

extension WatchTarget {
    init?(run: FixerRun, checkout: String) {
        guard let log = run.logPath else { return nil }
        self.init(session: run.session, app: run.app, checkout: checkout, logPath: log, issues: run.issues,
                  started: run.started, model: run.model, effort: run.effort)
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

/// The button in the menubar that opens and closes the menubar window: the ladybug's (its image's description starts
/// "bugflow"), not the devices item's.
@MainActor
func statusItemButton() -> NSButton? {
    let buttons = statusItemButtons()
    return buttons.first { $0.image?.accessibilityDescription?.hasPrefix("bugflow") == true }
        ?? buttons.first { $0.image?.accessibilityDescription != DevicesLabel.description }
}

/// This app's status item buttons: the ladybug's and the devices item's.
@MainActor
func statusItemButtons() -> [NSButton] {
    func button(in view: NSView?) -> NSButton? {
        guard let view else { return nil }
        if let found = view as? NSButton { return found }
        return view.subviews.lazy.compactMap { button(in: $0) }.first
    }
    return NSApp.windows.filter { String(describing: type(of: $0)).contains("StatusBar") }
        .compactMap { button(in: $0.contentView) }
}

/// The devices item's button in the menubar.
@MainActor
func devicesItemButton() -> NSButton? {
    statusItemButtons().first { $0.image?.accessibilityDescription == DevicesLabel.description }
}

@main
struct BugflowBar: App {
    @StateObject private var store = Store()
    @StateObject private var devices = DeviceStore()
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        MenuBarExtra {
            MenuView()
                .environmentObject(store)
        } label: {
            MenuLabel()
                .environmentObject(store)
                .task {
                    if let dir = Snapshot.directory {
                        await Snapshot.run(store: store, devices: devices, to: dir)
                    } else {
                        store.start()
                    }
                }
        }
        .menuBarExtraStyle(.window)

        // The devices' own item: each registered device as it is now, asked when it opens.
        MenuBarExtra {
            DevicesMenu()
                .environmentObject(devices)
        } label: {
            DevicesLabel()
                .environmentObject(devices)
        }
        .menuBarExtraStyle(.window)

        WindowGroup("Fixer run", id: "watch", for: WatchTarget.self) { $target in
            if let target {
                WatchView(target: target)
                    .environmentObject(store)
            }
        }
        .defaultSize(width: 760, height: 720)

        Window("Fixer runs", id: "history") {
            HistoryView()
                .environmentObject(store)
        }
        .defaultSize(width: 900, height: 560)

        Window("App installs", id: "installs") {
            InstallsView()
                .environmentObject(store)
        }
        .defaultSize(width: 820, height: 560)
    }
}

struct MenuLabel: View {
    @EnvironmentObject var store: Store

    var body: some View {
        let count = store.waitingOnOwner
        HStack(spacing: 3) {
            Image(nsImage: MenuIcon.image(running: !store.running.isEmpty, dot: store.devicesBehind))
            if count > 0 { Text("\(count)") }
        }
        .help(help)
    }

    private var help: String {
        var parts = [store.running.isEmpty ? "bugflow" : "bugflow: the fixer is running"]
        if store.devicesBehind { parts.append("a device needs an update") }
        return parts.joined(separator: " · ")
    }
}

/// The devices item's icon. Its image's description tells its status item from the ladybug's (statusItemButton).
/// A red dot on it while a device's screen is being recorded.
struct DevicesLabel: View {
    @EnvironmentObject var devices: DeviceStore
    static let description = "Devices"

    var body: some View {
        let recording = !devices.recording.isEmpty
        Image(nsImage: MenuIcon.image("iphone", description: Self.description, dot: recording ? .systemRed : nil))
            .help(recording ? "bugflow: recording a device's screen" : "bugflow: the devices")
    }
}

/// Saves a recording going before the app quits.
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let devices = DeviceStore.current, !devices.recording.isEmpty else { return .terminateNow }
        Task { @MainActor in
            await devices.stopAllRecordings()
            NSApp.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}

/// The menubar icons: the ladybug, with an orange dot at its top right when a device needs an update, and the
/// devices' iPhone, with a red one while recording. The menubar draws a template image in its own colour, which would
/// turn the dot grey too, so with the dot the image isn't a template: it draws the symbol in the menubar's colour
/// itself, each time the menubar draws it.
enum MenuIcon {
    static func image(running: Bool, dot: Bool) -> NSImage {
        image(running ? "ladybug.fill" : "ladybug", description: "bugflow", dot: dot ? .systemOrange : nil,
              dotDescription: "bugflow: a device needs an update")
    }

    /// A symbol, with a dot of that colour when there is one. Its image's description (dotDescription with the dot,
    /// when given) tells the status items apart (statusItemButton).
    static func image(_ name: String, description: String, dot: NSColor?, dotDescription: String? = nil) -> NSImage {
        let config = NSImage.SymbolConfiguration(pointSize: 13, weight: .regular)
        guard let symbol = NSImage(systemSymbolName: name, accessibilityDescription: description)?
            .withSymbolConfiguration(config) else {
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
            dot.set()
            NSBezierPath(ovalIn: spot).fill()
            cg.endTransparencyLayer()
            return true
        }
        image.cacheMode = .never  // redrawn in the menubar's current colour when it switches between light and dark
        image.accessibilityDescription = dotDescription ?? description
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
        let minutes = max(0, Int(now.timeIntervalSince(date) / 60))
        return minutes < 60 ? "\(minutes)m" : "\(minutes / 60)h \(minutes % 60)m"
    }

    /// How long a run took: "45s", "18m", "1h 5m".
    static func duration(_ seconds: TimeInterval) -> String {
        let s = max(0, Int(seconds))
        return s < 60 ? "\(s)s" : s < 3600 ? "\(s / 60)m" : "\(s / 3600)h \(s % 3600 / 60)m"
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
            .onChange(of: on) { want in
                do {
                    if want { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
                } catch {
                    on = SMAppService.mainApp.status == .enabled
                }
            }
    }
}
