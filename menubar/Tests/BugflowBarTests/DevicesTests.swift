import XCTest
@testable import BugflowBar

final class DevicesTests: XCTestCase {
    /// `bugflow devices status --json` as runner/apps.py device_status prints it.
    private let json = """
    [{"name": "dan", "groups": ["parents"], "model": "iPhone 17", "paired": true, "here": true, "network": "wifi",
      "seen": 1796158114.5, "locked": true, "battery": null, "charging": null},
     {"name": "lee", "groups": [], "model": null, "paired": true, "here": true, "network": "cable",
      "seen": 1796158114.5, "locked": false, "battery": 80, "charging": true},
     {"name": "sam", "groups": ["kids"], "model": null, "paired": false, "here": false, "network": null,
      "seen": null, "locked": null, "battery": null, "charging": null}]
    """

    private func devices() throws -> [DeviceStatus] {
        try JSONDecoder().decode([DeviceStatus].self, from: Data(json.utf8))
    }

    func testDecodesTheRunnersJSONAndSaysEachValue() throws {
        let found = try devices()
        XCTAssertEqual(found.map(\.title), ["Dan", "Lee", "Sam"])
        let (dan, lee, sam) = (found[0], found[1], found[2])
        XCTAssertEqual([dan.wifiText, dan.lockedText, dan.batteryText, dan.chargingText], ["Yes", "Yes", "–", "–"])
        XCTAssertEqual([lee.wifiText, lee.lockedText, lee.batteryText, lee.chargingText], ["Cable", "No", "80%", "Yes"])
        XCTAssertEqual([sam.wifiText, sam.lockedText], ["No", "–"])
        XCTAssertEqual(dan.seenText(), "Now")
        XCTAssertEqual(sam.seenText(), "Never")
        XCTAssertTrue(sam.details.contains("not paired"), sam.details)
    }

    func testSeenTextForADeviceAway() throws {
        let now = Date()
        func away(_ ago: TimeInterval) -> DeviceStatus {
            DeviceStatus(name: "sam", groups: [], model: nil, paired: true, here: false, network: nil,
                         seen: now.addingTimeInterval(-ago).timeIntervalSince1970, locked: nil, battery: nil,
                         charging: nil)
        }
        XCTAssertEqual(away(20).seenText(now: now), "Just now")
        XCTAssertEqual(away(12 * 60 + 5).seenText(now: now), "12m ago")
        XCTAssertEqual(away(3 * 3600 + 60).seenText(now: now), "3h ago")
        XCTAssertEqual(away(10 * 86400).seenText(now: now), Format.day.string(from: now.addingTimeInterval(-10 * 86400)))
    }
}
