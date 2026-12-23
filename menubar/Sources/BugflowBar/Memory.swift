import Foundation

/// A repo's run holding its fixer sessions back because the Mac's memory pressure is up (bin/bugflow memory_hold):
/// $BUGFLOW_HOME/slots/memory/<repo>/, with the run's pid, `held` ("<level> <sessions waiting>"), `since` (epoch
/// seconds) and `app` (its name; empty when the run didn't know it yet). Only while that run's process is alive.
struct MemoryHold: Hashable {
    /// The app's name, or the state directory's (<owner>--<name>) when the run didn't write one.
    let name: String
    let waiting: Int
    let since: Date?

    static func read(home: String) -> [MemoryHold] {
        let dir = home + "/slots/memory"
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).sorted()
        return names.compactMap { repo in
            let path = "\(dir)/\(repo)"
            guard Runs.alive(pidFile: path + "/pid") else { return nil }
            let read = { (file: String) in
                (try? String(contentsOfFile: "\(path)/\(file)", encoding: .utf8))?
                    .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            }
            let held = read("held").split(separator: " ")
            let app = read("app")
            return MemoryHold(name: app.isEmpty ? repo : app,
                              waiting: held.count > 1 ? Int(held[1]) ?? 0 : 0,
                              since: TimeInterval(read("since")).map(Date.init(timeIntervalSince1970:)))
        }
    }

    /// The warning at the top of the menu: what's held and since when, then how the Mac's memory stands.
    static func warning(_ holds: [MemoryHold], memory: MemoryInfo?) -> (title: String, detail: String) {
        let waiting = holds.reduce(0) { $0 + $1.waiting }
        let sessions = waiting == 1 ? "1 fixer session is" : "\(waiting) fixer sessions are"
        let pressure = memory.map { $0.pressure >= 4 ? "critical" : $0.pressure >= 2 ? "high" : "easing" } ?? "high"
        var title = "Memory pressure is \(pressure): \(sessions) waiting to start"
        if holds.count > 1 {
            title += " (" + holds.map { "\($0.name) \($0.waiting)" }.joined(separator: ", ") + ")"
        } else if let hold = holds.first {
            title += " in \(hold.name)"
        }
        if let since = holds.compactMap(\.since).min() { title += ", since \(Format.time.string(from: since))" }
        title += "."
        let detail = (memory?.summary).map { $0 + ". " } ?? ""
        return (title, detail + "They start once it's back to normal.")
    }
}

/// How the Mac's memory stands, as macOS says: the pressure (kern.memorystatus_vm_pressure_level: 1 normal, 2 warning,
/// 4 critical), the free percentage (kern.memorystatus_level, what `memory_pressure` prints), the memory there is, and
/// the swap.
struct MemoryInfo: Equatable {
    var pressure: Int
    var freePercent: Int?
    var physical: UInt64?
    var swapUsed: UInt64?
    var swapTotal: UInt64?

    static func read() -> MemoryInfo {
        var swap = xsw_usage()
        var size = MemoryLayout<xsw_usage>.size
        let gotSwap = sysctlbyname("vm.swapusage", &swap, &size, nil, 0) == 0
        return MemoryInfo(pressure: Int(sysctl(Int32.self, "kern.memorystatus_vm_pressure_level") ?? 1),
                          freePercent: sysctl(Int32.self, "kern.memorystatus_level").map(Int.init),
                          physical: sysctl(UInt64.self, "hw.memsize"),
                          swapUsed: gotSwap ? swap.xsu_used : nil, swapTotal: gotSwap ? swap.xsu_total : nil)
    }

    private static func sysctl<T: FixedWidthInteger>(_ type: T.Type, _ name: String) -> T? {
        var value = T.zero
        var size = MemoryLayout<T>.size
        return sysctlbyname(name, &value, &size, nil, 0) == 0 ? value : nil
    }

    /// "Memory: 46% free of 24 GB, swap 8.7 of 10 GB used" (the parts macOS gave).
    var summary: String {
        var parts: [String] = []
        if let freePercent { parts.append("\(freePercent)% free" + (physical.map { " of \(Self.gb($0))" } ?? "")) }
        if let swapUsed, let swapTotal, swapTotal > 0 {
            parts.append("swap \(Self.gb(swapUsed, unit: false)) of \(Self.gb(swapTotal)) used")
        }
        return parts.isEmpty ? "Memory: pressure level \(pressure)" : "Memory: " + parts.joined(separator: ", ")
    }

    /// Bytes as GB: whole numbers from 10 up, one decimal below.
    static func gb(_ bytes: UInt64, unit: Bool = true) -> String {
        let value = Double(bytes) / 1_073_741_824
        let text = value >= 10 || value == value.rounded() ? String(Int(value.rounded())) : String(format: "%.1f", value)
        return unit ? text + " GB" : text
    }
}
