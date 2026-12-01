import AppKit
import SwiftUI

/// `BugflowBar --snapshot <dir>`: draws the menu, the latest run's watch window, the run history, the app installs,
/// the devices menu and the status item, with real data, to <dir>/menu.png, <dir>/menubar.png, <dir>/watch.png,
/// <dir>/history.png, <dir>/installs.png and <dir>/devices.png, then quits. For checking the layout without clicking the menubar.
@MainActor
enum Snapshot {
    static var directory: String? {
        let args = CommandLine.arguments
        guard let i = args.firstIndex(of: "--snapshot"), i + 1 < args.count else { return nil }
        return args[i + 1]
    }

    static func run(store: Store, devices: DeviceStore, to dir: String) async {
        await store.refreshApps()
        await store.refresh()
        store.pollRuns()
        for dark in [false, true] {
            // At the size it asks for, as the menubar window shows it.
            await save(MenuView().environmentObject(store), size: nil,
                       to: dir + (dark ? "/menu-dark.png" : "/menu.png"), dark: dark)
        }
        let run = store.running.first ?? store.repos.compactMap { store.runs[$0.checkout]?.latest }.first
        if let run, let log = run.logPath,
           let checkout = store.repos.first(where: { store.runs[$0.checkout]?.latest?.session == run.session })?.checkout {
            let target = WatchTarget(session: run.session, app: run.app, checkout: checkout, logPath: log,
                                     issues: run.issues, started: run.started, model: run.model,
                                     effort: run.effort)
            await save(WatchView(target: target).environmentObject(store), size: CGSize(width: 760, height: 900),
                       to: dir + "/watch.png", settle: 3)
        }
        UserDefaults.standard.set("", forKey: "historyRepo")
        await save(HistoryView().environmentObject(store), size: CGSize(width: 900, height: 560),
                   to: dir + "/history.png")
        UserDefaults.standard.set(store.apps.first?.repo ?? "", forKey: "installsApp")
        await save(InstallsView().environmentObject(store), size: CGSize(width: 820, height: 560),
                   to: dir + "/installs.png")
        // The moment it opens: the registered devices, before the answers come.
        await save(DevicesMenu().environmentObject(devices), size: nil, to: dir + "/devices-loading.png", settle: 0.05)
        while devices.refreshing { try? await Task.sleep(nanoseconds: 100_000_000) }
        await devices.refresh(force: true)
        for dark in [false, true] {
            await save(DevicesMenu().environmentObject(devices), size: nil,
                       to: dir + (dark ? "/devices-dark.png" : "/devices.png"), dark: dark)
        }
        captureStatusItem(to: dir + "/menubar.png")
        await captureLiveMenu(to: dir + "/menu-live.png")
        await captureLiveMenu(to: dir + "/devices-live.png", button: .some(devicesItemButton()))
        NSApp.terminate(nil)
    }

    /// The status item as the menubar draws it: the icon (with its dot when a device needs an update) and the count.
    private static func captureStatusItem(to path: String) {
        guard let button = statusItemButton(),
              let rep = button.bitmapImageRepForCachingDisplay(in: button.bounds) else { return }
        button.cacheDisplay(in: button.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    /// The real menubar window: clicks this app's status item and draws the window that opens (it shows on screen
    /// for a moment). Its size is the one the menubar gives the menu, which the offscreen drawings can't show.
    /// The ladybug's menu, or the menu of the item `button` names.
    private static func captureLiveMenu(to path: String, button: NSButton?? = nil) async {
        let before = Set(NSApp.windows.map(ObjectIdentifier.init))
        guard let click = button ?? statusItemButton(), let item = click.window else {
            print("snapshot: no status item found")
            return
        }
        click.performClick(nil)
        try? await Task.sleep(nanoseconds: 4_000_000_000)  // the devices menu asks the devices when it opens
        guard let menu = NSApp.windows.first(where: { $0.isVisible && !before.contains(ObjectIdentifier($0)) })
                ?? NSApp.windows.first(where: { $0.isVisible && $0 !== item && $0.frame.width >= 300 }),
              let view = menu.contentView else {
            print("snapshot: the menu didn't open")
            return
        }
        print("snapshot: live menu \(Int(menu.frame.width))x\(Int(menu.frame.height))")
        if let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
            view.cacheDisplay(in: view.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
        }
        click.performClick(nil)
    }

    private static func save(_ view: some View, size: CGSize?, to path: String, settle: Double = 1,
                             dark: Bool = false) async {
        let host = NSHostingView(rootView: view.background(Color(nsColor: .windowBackgroundColor)))
        host.frame = CGRect(origin: .zero, size: size ?? host.fittingSize)
        let window = NSWindow(contentRect: host.frame, styleMask: [.titled], backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.contentView = host
        window.setFrameOrigin(NSPoint(x: -20_000, y: -20_000))
        window.orderFrontRegardless()
        try? await Task.sleep(nanoseconds: UInt64(settle * 1_000_000_000))
        if size == nil {
            host.setFrameSize(host.fittingSize)
            window.setContentSize(host.fittingSize)
        }
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
        window.orderOut(nil)
    }
}
