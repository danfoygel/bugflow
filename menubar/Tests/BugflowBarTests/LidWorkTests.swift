import XCTest
@testable import BugflowBar

final class LidWorkTests: XCTestCase {
    private func state(hasLid: Bool = true, installed: Bool = true, current: Bool = true, loaded: Bool = true,
                       paused: Bool = false, awake: Bool = false) -> LidWork? {
        LidWork.state(hasLid: hasLid, installed: installed, current: current, loaded: loaded, paused: paused, awake: awake)
    }

    func testSaysWhereTheHelperStands() {
        XCTAssertNil(state(hasLid: false))
        // Something else may have turned sleep off: without the helper, or paused, that isn't its doing.
        XCTAssertEqual(state(installed: false, current: false, loaded: false, awake: true), .off)
        XCTAssertEqual(state(paused: true, awake: true), .paused)
        XCTAssertEqual(state(), .on)
        XCTAssertEqual(state(awake: true), .holding)
        XCTAssertEqual(state(loaded: false), .stopped)
        // One from before a pause existed goes on whatever lid.paused says.
        XCTAssertEqual(state(current: false, paused: true), .outdated)
    }

    func testAClickTurnsItOffOnlyWhenItsOn() {
        XCTAssertEqual([LidWork.on, .holding].map(\.click), ["pause", "pause"])
        XCTAssertEqual([LidWork.off, .paused, .outdated, .stopped].map(\.click), ["on", "on", "on", "on"])
    }
}
