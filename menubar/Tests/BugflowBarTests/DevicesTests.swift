import XCTest
@testable import BugflowBar

final class DevicesTests: XCTestCase {
    /// `bugflow devices status --json` as runner/apps.py device_status prints it.
    private let json = """
    [{"name": "dan", "groups": ["parents"], "model": "iPhone 17", "device_name": "Big Phone", "paired": true, "here": true, "network": "wifi",
      "seen": 1796158114.5, "locked": true},
     {"name": "lee", "groups": [], "model": null, "paired": true, "here": true, "network": "cable",
      "seen": 1796158114.5, "locked": false},
     {"name": "sam", "groups": ["kids"], "model": null, "paired": false, "here": false, "network": null,
      "seen": null, "locked": null}]
    """

    func testReadsTheDevicesFileAsTheRunnerDoes() {
        let file = """
        dan 00008150-AAAA0000000000000 parents
        # a comment
        sam 00008130-BBBB0000000000000 kids,family
        lee 00008110-CCCC0000000000000   # the old phone

        broken
        """
        XCTAssertEqual(RegisteredDevice.parse(file), [
            RegisteredDevice(name: "dan", groups: ["parents"]),
            RegisteredDevice(name: "sam", groups: ["kids", "family"]),
            RegisteredDevice(name: "lee", groups: []),
        ])
        XCTAssertEqual(RegisteredDevice(name: "sam", groups: []).title, "Sam")
    }

    func testDecodesTheRunnersJSON() throws {
        let found = try DeviceStatus.decoder.decode([DeviceStatus].self, from: Data(json.utf8))
        let (dan, lee, sam) = (found[0], found[1], found[2])
        XCTAssertEqual(dan.locked, true)
        XCTAssertEqual(dan.deviceName, "Big Phone")
        XCTAssertNil(lee.deviceName)
        XCTAssertEqual([dan.whereText, lee.whereText], ["On this Mac's Wi-Fi", "On a cable to this Mac"])
        XCTAssertTrue(sam.whereText.contains("Not paired"), sam.whereText)
        XCTAssertEqual(dan.seenText(), "Now")
        XCTAssertEqual(sam.seenText(), "Never")
    }

    func testSeenTextForADeviceAway() {
        let now = Date()
        func away(_ ago: TimeInterval) -> DeviceStatus {
            DeviceStatus(name: "sam", groups: [], model: nil, paired: true, here: false, network: nil,
                         seen: now.addingTimeInterval(-ago).timeIntervalSince1970, locked: nil)
        }
        XCTAssertEqual(away(20).seenText(now: now), "Just now")
        XCTAssertEqual(away(12 * 60 + 5).seenText(now: now), "12m ago")
        XCTAssertEqual(away(3 * 3600 + 60).seenText(now: now), "3h ago")
        XCTAssertEqual(away(10 * 86400).seenText(now: now), Format.day.string(from: now.addingTimeInterval(-10 * 86400)))
        XCTAssertEqual(away(10).whereText, "Not on the network")
    }

    func testRecordingsAreNamedLikeTheScreenshots() throws {
        let date = try XCTUnwrap(Calendar.current.date(from: DateComponents(year: 2026, month: 12, day: 1, hour: 13,
                                                                           minute: 4, second: 9)))
        XCTAssertEqual(CaptureFolder.fileName("Dan", at: date, ext: "mp4"), "Dan 2026-12-01 at 13.04.09.mp4")
    }
}
