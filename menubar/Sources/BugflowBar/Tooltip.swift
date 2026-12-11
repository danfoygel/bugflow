import AppKit
import SwiftUI

/// Tooltips for the menubar window. Neither SwiftUI's `.help` nor an AppKit view's `toolTip` works well there: the
/// window is a panel of an app that isn't active, so `.help` shows nothing (except on a Button) and AppKit's own shows
/// only some of the time, a second or more late. Hovering does work there (it lights up a row), so a hover shows the
/// tip in a small window of its own, under the pointer: after a short pause, and at once when moving from one tip to
/// the next.
@MainActor
final class TipWindow {
    static let shared = TipWindow()

    /// How long the pointer rests before the first tip shows, and how soon after one goes the next shows at once.
    static let delay: TimeInterval = 0.3
    static let warm: TimeInterval = 0.4

    private let panel: NSPanel
    private let host = NSHostingView(rootView: TipLabel(text: "", width: 0, scale: 1))
    /// While a tip shows: checks that the menu is still open and the pointer still in it, since closing the menu
    /// ends no hover.
    private var watch: Timer?
    private var pending: DispatchWorkItem?
    /// Which hover the tip on screen (or about to show) belongs to.
    private var owner: UUID?
    private var hiddenAt: Date = .distantPast

    private init() {
        panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered,
                        defer: true)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.ignoresMouseEvents = true
        panel.level = .popUpMenu
        panel.collectionBehavior = [.canJoinAllSpaces, .transient, .ignoresCycle]
        panel.contentView = host
    }

    func show(_ text: String, for id: UUID) {
        pending?.cancel()
        owner = id
        guard !text.isEmpty else { return hide(for: id) }
        let work = DispatchWorkItem { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.owner == id else { return }
                self.present(text)
            }
        }
        pending = work
        let warm = panel.isVisible || Date().timeIntervalSince(hiddenAt) < Self.warm
        DispatchQueue.main.asyncAfter(deadline: .now() + (warm ? 0 : Self.delay), execute: work)
    }

    func hide(for id: UUID) {
        guard owner == id else { return }
        pending?.cancel()
        pending = nil
        owner = nil
        if panel.isVisible {
            panel.orderOut(nil)
            hiddenAt = Date()
        }
        watch?.invalidate()
        watch = nil
    }

    /// Shows the tip under the pointer, kept on its screen (above the pointer near the bottom).
    private func present(_ text: String) {
        // The menu can have closed while the pointer was resting.
        guard WindowAnchor.menu?.isVisible ?? true else { return }
        // As wide as the text on one line, up to a width past which it wraps. The panel is a window of its own,
        // outside the menu's environment, so it takes the text size (FontScale) as kept.
        let scale = FontScale.current
        let caption = NSFont.preferredFont(forTextStyle: .caption1)
        let font = scale == 1 ? caption : NSFont.systemFont(ofSize: (caption.pointSize * scale).rounded())
        let line = (text as NSString).size(withAttributes: [.font: font]).width
        host.rootView = TipLabel(text: text, width: min(ceil(line) + 2, 360 * scale), scale: scale)
        let size = host.fittingSize
        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) }?.visibleFrame
            ?? NSScreen.main?.visibleFrame ?? .zero
        var origin = NSPoint(x: mouse.x + 4, y: mouse.y - 22 - size.height)
        if origin.y < screen.minY { origin.y = mouse.y + 8 }
        origin.x = min(max(origin.x, screen.minX), screen.maxX - size.width)
        panel.setFrame(NSRect(origin: origin, size: size), display: true)
        panel.orderFrontRegardless()
        watch?.invalidate()
        watch = Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, let id = self.owner else { return }
                if let menu = WindowAnchor.menu,
                   !menu.isVisible || !NSMouseInRect(NSEvent.mouseLocation, menu.frame, false) {
                    self.hide(for: id)
                }
            }
        }
    }
}

private struct TipLabel: View {
    let text: String
    let width: CGFloat
    let scale: Double

    var body: some View {
        Text(text)
            .scaledFont(.caption)
            .foregroundStyle(.primary)
            .frame(width: width, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 6).padding(.vertical, 3)
            .background(RoundedRectangle(cornerRadius: 4).fill(Color(nsColor: .windowBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Color.secondary.opacity(0.35), lineWidth: 0.5))
            .environment(\.fontScale, scale)
    }
}

private struct TooltipModifier: ViewModifier {
    let text: String
    @State private var id = UUID()

    func body(content: Content) -> some View {
        content
            .onHover { inside in
                if inside { TipWindow.shared.show(text, for: id) } else { TipWindow.shared.hide(for: id) }
            }
            .onDisappear { TipWindow.shared.hide(for: id) }
    }
}

extension View {
    /// The view's tooltip in the menubar window, where `.help` doesn't show (see TipWindow). Other windows use `.help`.
    func tooltip(_ text: String) -> some View {
        modifier(TooltipModifier(text: text))
    }
}
