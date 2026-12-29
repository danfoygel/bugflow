import AppKit
import SwiftUI

/// `BugflowBar --snapshot <dir>`: draws the menu (and as it shows the fixer, app updates and optimizer paused, and at a
/// bigger text size, and with memory pressure holding fixes back, and with Claude's login failed, and its token missing), the latest run's watch window, the run history, the
/// app installs and the status item, with real data, to <dir>/menu.png, <dir>/menu-paused.png, <dir>/menu-memory.png, <dir>/menu-login.png, <dir>/menu-token.png,
/// <dir>/menu-large.png, <dir>/menubar.png, <dir>/watch.png, <dir>/history.png and <dir>/installs.png, and the lid button in each state to <dir>/lid.png, then quits. For
/// checking the layout without clicking the menubar.
@MainActor
enum Snapshot {
    static var directory: String? {
        let args = CommandLine.arguments
        guard let i = args.firstIndex(of: "--snapshot"), i + 1 < args.count else { return nil }
        return args[i + 1]
    }

    static func run(store: Store, to dir: String) async {
        await store.refresh(apps: false)
        await store.refreshApps()
        await store.refreshStats()
        store.pollRuns()
        await store.pollLid()
        for dark in [false, true] {
            // At the size it asks for, as the menubar window shows it.
            await save(MenuView().environmentObject(store).fontScaled(), size: nil,
                       to: dir + (dark ? "/menu-dark.png" : "/menu.png"), dark: dark)
        }
        // Paused, without pausing anything: the menu as it shows a pause.
        let (fixer, installs, optimizer) = (store.fixerPaused, store.installsPaused, store.optimizerPaused)
        store.fixerPaused = fixer ?? Date()
        store.installsPaused = installs ?? Date()
        store.optimizerPaused = optimizer ?? Date()
        await save(MenuView().environmentObject(store).fontScaled(), size: nil, to: dir + "/menu-paused.png")
        (store.fixerPaused, store.installsPaused, store.optimizerPaused) = (fixer, installs, optimizer)
        // Memory pressure holding fixes back, without any: the menu's warning.
        let (holds, memory) = (store.memoryHolds, store.memory)
        store.memoryHolds = [MemoryHold(name: store.repos.first?.app ?? "Demo", waiting: 2,
                                        since: Date().addingTimeInterval(-600))]
        store.memory = MemoryInfo.read()
        store.memory?.pressure = 2
        await save(MenuView().environmentObject(store).fontScaled(), size: nil, to: dir + "/menu-memory.png")
        (store.memoryHolds, store.memory) = (holds, memory)
        // Claude's login failed, whether or not it has: the menu's warning.
        let login = store.loginFailure
        store.loginFailure = LoginFailure(since: Date().addingTimeInterval(-600))
        await save(MenuView().environmentObject(store).fontScaled(), size: nil, to: dir + "/menu-login.png")
        // Its token missing, in the same way.
        let token = store.missingToken
        (store.loginFailure, store.missingToken) = (nil, MissingToken(item: "bugflow-claude"))
        await save(MenuView().environmentObject(store).fontScaled(), size: nil, to: dir + "/menu-token.png")
        (store.loginFailure, store.missingToken) = (login, token)
        // The lid button as each state draws it, whatever this Mac's is.
        await save(VStack(alignment: .trailing, spacing: 8) {
            ForEach([LidWork.off, .on, .holding, .outdated, .stopped], id: \.title) { LidButton(lid: $0) }
        }.padding().environmentObject(store).fontScaled(), size: nil, to: dir + "/lid.png")
        // Bigger text (⌘+ three times), whatever size is kept.
        await save(MenuView().environmentObject(store).scaledFont(.body).environment(\.fontScale, 1.35), size: nil,
                   to: dir + "/menu-large.png")
        let run = store.running.first ?? store.repos.compactMap { store.runs[$0.checkout]?.latest }.first
        if let run,
           let checkout = store.repos.first(where: { store.runs[$0.checkout]?.latest?.id == run.id })?.checkout,
           let target = WatchTarget(run: run, checkout: checkout) {
            await save(WatchView(target: target).environmentObject(store).fontScaled(),
                       size: CGSize(width: 760, height: 900), to: dir + "/watch.png", settle: 3)
        }
        UserDefaults.standard.set("", forKey: "historyRepo")
        await save(HistoryView().environmentObject(store).fontScaled(), size: CGSize(width: 900, height: 560),
                   to: dir + "/history.png")
        UserDefaults.standard.set(store.apps.first?.repo ?? "", forKey: "installsApp")
        await save(InstallsView().environmentObject(store).fontScaled(), size: CGSize(width: 820, height: 560),
                   to: dir + "/installs.png")
        captureStatusItem(to: dir + "/menubar.png")
        await captureLiveMenu(to: dir + "/menu-live.png")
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
    private static func captureLiveMenu(to path: String) async {
        let before = Set(NSApp.windows.map(ObjectIdentifier.init))
        guard let click = statusItemButton(), let item = click.window else {
            print("snapshot: no status item found")
            return
        }
        click.performClick(nil)
        try? await Task.sleep(nanoseconds: 1_500_000_000)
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
