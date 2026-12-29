import XCTest
@testable import BugflowBar

final class LoginFailureTests: XCTestCase {
    private var home = ""

    override func setUpWithError() throws {
        home = NSTemporaryDirectory() + "login-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: home, withIntermediateDirectories: true)
    }

    override func tearDown() { try? FileManager.default.removeItem(atPath: home) }

    func testReadsSinceWhen() throws {
        XCTAssertNil(LoginFailure.read(home: home))
        try "1766500000\n".write(toFile: home + "/login.failed", atomically: true, encoding: .utf8)
        XCTAssertEqual(LoginFailure.read(home: home), LoginFailure(since: Date(timeIntervalSince1970: 1_766_500_000)))
        // Empty (being written, say): still failed.
        try "".write(toFile: home + "/login.failed", atomically: true, encoding: .utf8)
        XCTAssertEqual(LoginFailure.read(home: home), LoginFailure(since: nil))
    }

    func testTheTitleGivesTheDayWhenNotToday() {
        let since = Date(timeIntervalSince1970: 1_766_500_000)
        let failure = LoginFailure(since: since)
        XCTAssertEqual(failure.title(now: since),
                       "Claude can't log in, so the fixer is stopped, since \(Format.time.string(from: since)).")
        XCTAssertEqual(failure.title(now: since.addingTimeInterval(3 * 86_400)),
                       "Claude can't log in, so the fixer is stopped, since \(Format.day.string(from: since)).")
        XCTAssertEqual(LoginFailure(since: nil).title(), "Claude can't log in, so the fixer is stopped.")
    }

    func testReadsTheMissingToken() throws {
        XCTAssertNil(MissingToken.read(home: home))
        try "my-item\n".write(toFile: home + "/token.missing", atomically: true, encoding: .utf8)
        let token = try XCTUnwrap(MissingToken.read(home: home))
        XCTAssertEqual(token, MissingToken(item: "my-item"))
        XCTAssertTrue(token.detail.hasPrefix("There's no my-item in the keychain"))
    }

    @MainActor
    func testTheDotIsRedAndComesBeforeTheOthers() {
        let store = Store()
        store.missingToken = MissingToken(item: "bugflow-claude")
        XCTAssertNil(store.iconDot)  // the fixer still runs
        store.memoryHolds = [MemoryHold(name: "Demo", waiting: 1, since: nil)]
        XCTAssertEqual(store.iconDot, .memory)
        store.loginFailure = LoginFailure(since: nil)
        XCTAssertEqual(store.iconDot, .login)
        XCTAssertEqual(MenuIcon.Dot.login.color, .systemRed)
    }
}
