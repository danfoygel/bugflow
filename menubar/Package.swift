// swift-tools-version:5.9
// bugflow's menubar app: build it with ./build.sh (an .app bundle), not `swift run` (a menubar app needs its bundle).
// Test it with `swift test`.
import PackageDescription

let package = Package(
    name: "BugflowBar",
    platforms: [.macOS(.v14)],  // 14: the runs table's rows nest (Table(_:children:))
    targets: [
        .executableTarget(name: "BugflowBar", path: "Sources/BugflowBar"),
        .testTarget(name: "BugflowBarTests", dependencies: ["BugflowBar"], path: "Tests/BugflowBarTests"),
    ]
)
