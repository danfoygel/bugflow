import AppKit
import SwiftUI

/// Keeps the menubar window hanging from its status item.
///
/// MenuBarExtra's `.window` style places the window under the status item when it opens, but not while it's open:
/// when the content changes height (a run ends and its card goes, a disclosure folds, a refresh) AppKit resizes it
/// with the bottom edge fixed, so its top drifts down into the screen (or up under the menubar), and a display
/// change or wake moves it too. So after every resize, whenever it opens or comes back into view, and when the
/// status item or the displays move, this puts the window's top left back under the status item, where SwiftUI
/// puts it. It works from the status item rather than a remembered position, so a position that went wrong
/// while nothing was watching (the window covered, the display asleep) isn't kept.
struct WindowAnchor: NSViewRepresentable {
    /// The menubar window, once it has opened.
    @MainActor static weak var menu: NSWindow?
    /// How far below the menubar SwiftUI hangs the window.
    static let gap: CGFloat = 2

    func makeNSView(context: Context) -> AnchorView { AnchorView() }
    func updateNSView(_ nsView: AnchorView, context: Context) {}

    final class AnchorView: NSView {
        private var observers: [NSObjectProtocol] = []

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach(NotificationCenter.default.removeObserver)
            observers = []
            guard let window else { return }
            WindowAnchor.menu = window
            let center = NotificationCenter.default
            let place: (Notification) -> Void = { _ in MainActor.assumeIsolated { WindowAnchor.place(window) } }
            for name in [NSWindow.didResizeNotification, NSWindow.didBecomeKeyNotification,
                         NSWindow.didChangeOcclusionStateNotification] {
                observers.append(center.addObserver(forName: name, object: window, queue: .main, using: place))
            }
            // Displays coming, going or waking, after which AppKit moves windows itself.
            observers.append(center.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                                object: nil, queue: .main, using: place))
            // The status item shifts along the menubar as other apps' items come and go. Its window is looked up on
            // each move, not kept, in case AppKit swaps it.
            observers.append(center.addObserver(forName: NSWindow.didMoveNotification, object: nil,
                                                queue: .main) { note in
                MainActor.assumeIsolated {
                    if let moved = note.object as? NSWindow, moved !== window, moved === statusItemButton()?.window {
                        WindowAnchor.place(window)
                    }
                }
            })
            WindowAnchor.place(window)
        }

        deinit { observers.forEach(NotificationCenter.default.removeObserver) }
    }

    /// Puts the window's top left just under the status item, kept on the status item's screen. Only while the
    /// status item is wholly on a screen: when the menubar slides away (auto-hide, full screen) the window stays put.
    @MainActor static func place(_ window: NSWindow) {
        guard let item = statusItemButton()?.window?.frame,
              let screen = NSScreen.screens.first(where: { $0.frame.insetBy(dx: -0.5, dy: -0.5).contains(item) })
        else { return }
        let x = min(max(item.minX, screen.frame.minX), screen.frame.maxX - window.frame.width)
        let top = NSPoint(x: x, y: item.minY - gap)
        guard abs(window.frame.minX - top.x) > 0.5 || abs(window.frame.maxY - top.y) > 0.5 else { return }
        window.setFrameTopLeftPoint(top)
    }
}
