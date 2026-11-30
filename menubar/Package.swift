// swift-tools-version:5.9
// bugflow's menubar app: build it with ./build.sh (an .app bundle), not `swift run` (a menubar app needs its bundle).
import PackageDescription

let package = Package(
    name: "BugflowBar",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "BugflowBar", path: "Sources/BugflowBar"),
    ]
)
