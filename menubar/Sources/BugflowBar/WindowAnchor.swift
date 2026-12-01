import AppKit
import SwiftUI

/// Keeps the menubar window hanging from the menubar while its content changes height.
///
/// MenuBarExtra's `.window` style places the window under the status item when it opens, but when the content
/// grows or shrinks while it's open (a run ends and its card goes, a disclosure folds, a refresh) the window is
/// resized the AppKit way, bottom edge fixed, so its top drifts down into the screen (or up under the menubar).
/// This puts the top back where it was when the window opened after every resize.
struct WindowAnchor: NSViewRepresentable {
    /// The menubar window, once it has opened: the ladybug's (closeMenu), not the devices item's.
    @MainActor static weak var menu: NSWindow?
    /// Whether this is the ladybug's window, the one `menu` holds.
    var main = true

    func makeNSView(context: Context) -> AnchorView { AnchorView(main: main) }
    func updateNSView(_ nsView: AnchorView, context: Context) {}

    final class AnchorView: NSView {
        private let main: Bool
        private var top: CGFloat?
        private var observers: [NSObjectProtocol] = []

        init(main: Bool) {
            self.main = main
            super.init(frame: .zero)
        }

        required init?(coder: NSCoder) { fatalError("not from a nib") }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach(NotificationCenter.default.removeObserver)
            observers = []
            top = nil
            guard let window else { return }
            if main { WindowAnchor.menu = window }
            let center = NotificationCenter.default
            // Opening the window shows it and makes it key, after SwiftUI has placed it: that's the top to keep.
            observers.append(center.addObserver(forName: NSWindow.didBecomeKeyNotification, object: window,
                                                queue: .main) { [weak self] _ in
                self?.top = window.frame.maxY
            })
            observers.append(center.addObserver(forName: NSWindow.didChangeOcclusionStateNotification, object: window,
                                                queue: .main) { [weak self] _ in
                self?.top = window.occlusionState.contains(.visible) ? window.frame.maxY : nil
            })
            observers.append(center.addObserver(forName: NSWindow.didResizeNotification, object: window,
                                                queue: .main) { [weak self] _ in
                self?.pin(window)
            })
        }

        private func pin(_ window: NSWindow) {
            guard window.isVisible, let top, abs(window.frame.maxY - top) > 0.5 else { return }
            window.setFrameTopLeftPoint(NSPoint(x: window.frame.minX, y: top))
        }

        deinit { observers.forEach(NotificationCenter.default.removeObserver) }
    }
}
