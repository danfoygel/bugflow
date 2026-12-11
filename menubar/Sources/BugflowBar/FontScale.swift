import AppKit
import SwiftUI

/// The app's text size: ⌃+ makes it bigger, ⌃− smaller and ⌃0 puts it back (⌘ works as well as ⌃), in every window,
/// kept across launches. SwiftUI's Dynamic Type doesn't change fonts on macOS, so the views take their fonts from
/// `scaledFont`, which sizes a text style's font by the scale, rather than from `font`.
enum FontScale {
    static let key = "fontScale"
    /// The sizes ⌃+ and ⌃− step through, as a factor on the system's.
    static let steps: [Double] = [0.8, 0.9, 1, 1.1, 1.2, 1.35, 1.5, 1.75, 2]

    /// The scale as kept, within the steps' range (1 when nothing's kept).
    static var current: Double { clamp(UserDefaults.standard.double(forKey: key)) }

    static func clamp(_ scale: Double) -> Double {
        scale > 0 ? min(max(scale, steps[0]), steps[steps.count - 1]) : 1
    }

    static func bigger(_ scale: Double) -> Double { steps.first { $0 > scale + 0.001 } ?? steps[steps.count - 1] }
    static func smaller(_ scale: Double) -> Double { steps.last { $0 < scale - 0.001 } ?? steps[0] }

    /// The scale a key press makes of `scale`, or nil when the press isn't one of ⌃+ (⌃=), ⌃− and ⌃0 (or ⌘'s).
    static func change(_ scale: Double, characters: String?, modifiers: NSEvent.ModifierFlags) -> Double? {
        // Shift is let through: ⌃+ is ⌃⇧= on most keyboards.
        let held = modifiers.intersection([.control, .command, .option])
        guard held == .control || held == .command else { return nil }
        switch characters {
        case "=", "+": return bigger(scale)
        case "-", "_": return smaller(scale)
        case "0": return 1
        default: return nil
        }
    }

    private static var monitor: Any?

    /// Watches the keys in all of the app's windows, the menubar window's included, while one of them is key.
    @MainActor static func install() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard let scale = change(current, characters: event.charactersIgnoringModifiers,
                                     modifiers: event.modifierFlags) else { return event }
            UserDefaults.standard.set(scale, forKey: key)
            return nil
        }
    }

    /// A text style's font at `scale`: the system's own at 1, its point size (and weight) times the scale otherwise.
    static func font(_ style: Font.TextStyle, scale: Double, weight: Font.Weight? = nil,
                     design: Font.Design? = nil, digits: Bool = false) -> Font {
        var font: Font
        if scale == 1 {
            font = .system(style, design: design, weight: weight)
        } else {
            let base = NSFont.preferredFont(forTextStyle: style.ns)
            let bold = base.fontDescriptor.symbolicTraits.contains(.bold)
            font = .system(size: (base.pointSize * scale).rounded(), weight: weight ?? (bold ? .bold : nil),
                           design: design)
        }
        return digits ? font.monospacedDigit() : font
    }
}

private extension Font.TextStyle {
    var ns: NSFont.TextStyle {
        switch self {
        case .largeTitle: .largeTitle
        case .title: .title1
        case .title2: .title2
        case .title3: .title3
        case .headline: .headline
        case .subheadline: .subheadline
        case .callout: .callout
        case .footnote: .footnote
        case .caption: .caption1
        case .caption2: .caption2
        default: .body
        }
    }
}

private struct FontScaleKey: EnvironmentKey {
    static let defaultValue: Double = 1
}

extension EnvironmentValues {
    /// The app's text size (FontScale), for the views under a `fontScaled()` root.
    var fontScale: Double {
        get { self[FontScaleKey.self] }
        set { self[FontScaleKey.self] = newValue }
    }
}

private struct ScaledFont: ViewModifier {
    @Environment(\.fontScale) private var scale
    let style: Font.TextStyle
    var weight: Font.Weight?
    var design: Font.Design?
    var digits: Bool

    func body(content: Content) -> some View {
        content.font(FontScale.font(style, scale: scale, weight: weight, design: design, digits: digits))
    }
}

private struct ScaledSize: ViewModifier {
    @Environment(\.fontScale) private var scale
    let size: CGFloat
    var weight: Font.Weight?

    func body(content: Content) -> some View {
        content.font(.system(size: size * scale, weight: weight))
    }
}

/// A window's root: the scale as kept, for the views in it, and the body font at that scale for text with no font of
/// its own.
private struct FontScaled: ViewModifier {
    @AppStorage(FontScale.key) private var kept = 1.0

    func body(content: Content) -> some View {
        content
            .scaledFont(.body)
            .environment(\.fontScale, FontScale.clamp(kept))
    }
}

extension View {
    /// The text style's font at the app's text size (FontScale): `.scaledFont(.callout)` for `.font(.callout)`,
    /// `.scaledFont(.callout, digits: true)` for `.font(.callout.monospacedDigit())`.
    func scaledFont(_ style: Font.TextStyle, weight: Font.Weight? = nil, design: Font.Design? = nil,
                    digits: Bool = false) -> some View {
        modifier(ScaledFont(style: style, weight: weight, design: design, digits: digits))
    }

    /// A font of a fixed point size (at a scale of 1), at the app's text size.
    func scaledFont(size: CGFloat, weight: Font.Weight? = nil) -> some View {
        modifier(ScaledSize(size: size, weight: weight))
    }

    /// Puts a window's views at the app's text size, following ⌃+ and ⌃− as they're pressed.
    func fontScaled() -> some View {
        modifier(FontScaled())
    }
}
