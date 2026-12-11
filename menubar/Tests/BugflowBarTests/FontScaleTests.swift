import AppKit
import SwiftUI
import XCTest
@testable import BugflowBar

final class FontScaleTests: XCTestCase {
    func testStepsGoUpAndDownAndStopAtTheEnds() {
        XCTAssertEqual(FontScale.bigger(1), 1.1)
        XCTAssertEqual(FontScale.smaller(1), 0.9)
        XCTAssertEqual(FontScale.bigger(2), 2)
        XCTAssertEqual(FontScale.smaller(0.8), 0.8)
        // A kept size between steps goes to the next step either way.
        XCTAssertEqual(FontScale.bigger(1.15), 1.2)
        XCTAssertEqual(FontScale.smaller(1.15), 1.1)
    }

    func testAKeptSizeIsKeptInRange() {
        XCTAssertEqual(FontScale.clamp(0), 1)       // nothing kept
        XCTAssertEqual(FontScale.clamp(-3), 1)
        XCTAssertEqual(FontScale.clamp(9), 2)
        XCTAssertEqual(FontScale.clamp(0.1), 0.8)
        XCTAssertEqual(FontScale.clamp(1.35), 1.35)
    }

    func testControlPlusMinusAndZeroChangeIt() {
        func press(_ characters: String, _ modifiers: NSEvent.ModifierFlags, at scale: Double = 1.2) -> Double? {
            FontScale.change(scale, characters: characters, modifiers: modifiers)
        }
        XCTAssertEqual(press("=", .control), 1.35)
        XCTAssertEqual(press("+", [.control, .shift]), 1.35)
        XCTAssertEqual(press("-", .control), 1.1)
        XCTAssertEqual(press("0", .control), 1)
        // ⌘ as well, as other Mac apps have it.
        XCTAssertEqual(press("=", .command), 1.35)
        XCTAssertEqual(press("-", [.command, .numericPad]), 1.1)
        // Not without ⌃ or ⌘, nor with both or with ⌥, nor another key.
        XCTAssertNil(press("=", []))
        XCTAssertNil(press("-", [.control, .command]))
        XCTAssertNil(press("-", [.control, .option]))
        XCTAssertNil(press("q", .command))
    }

    func testAFontAtOneIsTheSystemsOwn() {
        XCTAssertEqual(FontScale.font(.callout, scale: 1), Font.system(.callout))
        XCTAssertEqual(FontScale.font(.caption, scale: 1, digits: true), Font.system(.caption).monospacedDigit())
        let callout = NSFont.preferredFont(forTextStyle: .callout).pointSize
        XCTAssertEqual(FontScale.font(.callout, scale: 1.5), Font.system(size: (callout * 1.5).rounded()))
        // The headline stays bold, as macOS has it.
        let headline = NSFont.preferredFont(forTextStyle: .headline).pointSize
        XCTAssertEqual(FontScale.font(.headline, scale: 2), Font.system(size: headline * 2, weight: .bold))
    }
}
