import AppKit
import SwiftUI

/// Keeps the menubar window hanging from its status item, as tall as what it shows.
///
/// MenuBarExtra's `.window` style places the window under the status item when it opens, but it only ever grows
/// the window: when the content gets shorter (a run ends and its card goes, a disclosure folds, a refresh) the
/// window keeps its height and SwiftUI centres the content in it, so the menu shows up partway down the screen with
/// an invisible band above and below it. And a display change or wake moves the window too. So whenever the content
/// changes size, after every resize, whenever it opens or comes back into view, and when the status item or the
/// displays move, this sizes the window to the content and puts its top left back under the status item, where
/// SwiftUI puts it. It works from the status item rather than a remembered position, so a position that went wrong
/// while nothing was watching (the window covered, the display asleep) isn't kept.
///
/// It goes in the background of the whole menu, so its own size is the content's.
struct WindowAnchor: NSViewRepresentable {
    /// The menubar window, once it has opened.
    @MainActor static weak var menu: NSWindow?
    /// How far below the menubar SwiftUI hangs the window.
    static let gap: CGFloat = 2

    func makeNSView(context: Context) -> AnchorView { AnchorView() }
    func updateNSView(_ nsView: AnchorView, context: Context) {}

    final class AnchorView: NSView {
        private var observers: [NSObjectProtocol] = []

        /// Puts the window right for the content as it is now.
        private func place() {
            guard let window else { return }
            WindowAnchor.place(window, contentHeight: bounds.height)
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach(NotificationCenter.default.removeObserver)
            observers = []
            guard let window else { return }
            WindowAnchor.menu = window
            let center = NotificationCenter.default
            let refit: (Notification) -> Void = { [weak self] _ in MainActor.assumeIsolated { self?.place() } }
            for name in [NSWindow.didResizeNotification, NSWindow.didBecomeKeyNotification,
                         NSWindow.didChangeOcclusionStateNotification] {
                observers.append(center.addObserver(forName: name, object: window, queue: .main, using: refit))
            }
            // Displays coming, going or waking, after which AppKit moves windows itself.
            observers.append(center.addObserver(forName: NSApplication.didChangeScreenParametersNotification,
                                                object: nil, queue: .main, using: refit))
            // The status item shifts along the menubar as other apps' items come and go. Its window is looked up on
            // each move, not kept, in case AppKit swaps it.
            observers.append(center.addObserver(forName: NSWindow.didMoveNotification, object: nil,
                                                queue: .main) { [weak self] note in
                MainActor.assumeIsolated {
                    if let moved = note.object as? NSWindow, moved !== window, moved === statusItemButton()?.window {
                        self?.place()
                    }
                }
            })
            place()
        }

        /// The content changed size. The window is fitted to it once SwiftUI has finished laying it out, not in
        /// the middle of that.
        override func setFrameSize(_ newSize: NSSize) {
            let changed = newSize.height != frame.height
            super.setFrameSize(newSize)
            if changed { DispatchQueue.main.async { [weak self] in self?.place() } }
        }

        deinit { observers.forEach(NotificationCenter.default.removeObserver) }
    }

    /// Makes the window as tall as its content and puts its top left just under the status item, kept on the
    /// status item's screen. Only while the status item is wholly on a screen: when the menubar slides away
    /// (auto-hide, full screen) the window stays put.
    @MainActor static func place(_ window: NSWindow, contentHeight: CGFloat) {
        guard let item = statusItemButton()?.window?.frame,
              let screen = NSScreen.screens.first(where: { $0.frame.insetBy(dx: -0.5, dy: -0.5).contains(item) })
        else { return }
        var frame = window.frame
        if contentHeight > 0 {
            frame.size.height = window.frameRect(forContentRect: NSRect(x: 0, y: 0, width: frame.width,
                                                                        height: contentHeight)).height
        }
        frame.origin.x = min(max(item.minX, screen.frame.minX), screen.frame.maxX - frame.width)
        frame.origin.y = item.minY - gap - frame.height
        let old = window.frame
        guard abs(old.minX - frame.minX) > 0.5 || abs(old.maxY - frame.maxY) > 0.5
                || abs(old.height - frame.height) > 0.5 else { return }
        window.setFrame(frame, display: true)
    }
}
