import XCTest
@testable import BugflowBar

final class MemoryTests: XCTestCase {
    private var home = ""

    override func setUpWithError() throws {
        home = NSTemporaryDirectory() + "memory-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: home + "/slots/memory", withIntermediateDirectories: true)
    }

    override func tearDown() { try? FileManager.default.removeItem(atPath: home) }

    private func hold(_ repo: String, pid: Int32, held: String, since: Int = 1_766_500_000, app: String) throws {
        let dir = "\(home)/slots/memory/\(repo)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        for (file, text) in [("pid", "\(pid)"), ("held", held), ("since", "\(since)"), ("app", app)] {
            try (text + "\n").write(toFile: "\(dir)/\(file)", atomically: true, encoding: .utf8)
        }
    }

    func testReadsTheHoldsOfRunsStillGoing() throws {
        try hold("me--demo", pid: getpid(), held: "2 3", app: "Demo")
        try hold("me--other", pid: getpid(), held: "4 1", app: "")
        // A run that was killed: its hold doesn't count.
        try hold("me--gone", pid: 999_999, held: "2 5", app: "Gone")
        XCTAssertEqual(MemoryHold.read(home: home), [
            MemoryHold(name: "Demo", waiting: 3, since: Date(timeIntervalSince1970: 1_766_500_000)),
            MemoryHold(name: "me--other", waiting: 1, since: Date(timeIntervalSince1970: 1_766_500_000)),
        ])
        XCTAssertEqual(MemoryHold.read(home: home + "/nowhere"), [])
    }

    func testTheWarningSaysWhatWaitsAndHowMemoryStands() {
        let since = Date(timeIntervalSince1970: 1_766_500_000)
        let at = Format.time.string(from: since)
        let memory = MemoryInfo(pressure: 2, freePercent: 12, physical: 25_769_803_776,
                                swapUsed: 9_379_512_320, swapTotal: 10_737_418_240)
        let one = MemoryHold.warning([MemoryHold(name: "Demo", waiting: 2, since: since)], memory: memory)
        XCTAssertEqual(one.title, "Memory pressure is high: 2 fixer sessions are waiting to start in Demo, since \(at).")
        XCTAssertEqual(one.detail, "Memory: 12% free of 24 GB, swap 8.7 of 10 GB used. They start once it's back to normal.")
        var critical = memory
        critical.pressure = 4
        let two = MemoryHold.warning([MemoryHold(name: "Demo", waiting: 1, since: nil),
                                      MemoryHold(name: "Other", waiting: 2, since: since)], memory: critical)
        XCTAssertEqual(two.title, "Memory pressure is critical: 3 fixer sessions are waiting to start (Demo 1, Other 2), since \(at).")
        let unknown = MemoryHold.warning([MemoryHold(name: "Demo", waiting: 1, since: nil)], memory: nil)
        XCTAssertEqual(unknown.title, "Memory pressure is high: 1 fixer session is waiting to start in Demo.")
        XCTAssertEqual(unknown.detail, "They start once it's back to normal.")
    }

    func testMemoryFigures() {
        XCTAssertEqual(MemoryInfo.gb(25_769_803_776), "24 GB")
        XCTAssertEqual(MemoryInfo.gb(9_379_512_320, unit: false), "8.7")
        XCTAssertEqual(MemoryInfo.gb(2_147_483_648), "2 GB")
        XCTAssertEqual(MemoryInfo(pressure: 2).summary, "Memory: pressure level 2")
        // This Mac's, whatever it is: macOS answers.
        let here = MemoryInfo.read()
        XCTAssertNotNil(here.physical)
        XCTAssertTrue([1, 2, 4].contains(here.pressure))
    }
}
