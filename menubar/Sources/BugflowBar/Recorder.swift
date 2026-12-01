import AppKit
import AVFoundation
import ScreenCaptureKit

/// Records a device's mirror window in Xcode's Device Hub to a video: a real iPhone's screen can't be recorded
/// directly (devicectl's screen-record and Device Hub's Record Screen are for Simulators only), but its mirror can.
/// Needs macOS 15 (SCRecordingOutput) and the Screen Recording permission.
@available(macOS 15.0, *)
final class MirrorRecorder: NSObject, SCStreamDelegate, SCRecordingOutputDelegate {
    enum Failure: LocalizedError {
        case permission
        case noWindow(String)

        var errorDescription: String? {
            switch self {
            case .permission:
                return "Bugflow needs the Screen Recording permission to record the mirror: turn it on in System Settings › Privacy & Security › Screen & System Audio Recording, then quit and reopen Bugflow (if it's on already, remove Bugflow there with – and turn it on again: a rebuilt app can need that)"
            case .noWindow(let name):
                return "Device Hub's mirror of \(name) didn't open"
            }
        }
    }

    /// Where the video is being written.
    let url: URL
    /// Called on the main thread when the recording stops by itself (its window closed, say), with why.
    var stoppedByItself: ((Error?) -> Void)?

    private var stream: SCStream?
    private let lock = NSLock()
    private var finished: CheckedContinuation<Void, Error>?
    private var result: Result<Void, Error>?
    private var stopping = false

    init(url: URL) {
        self.url = url
    }

    static let deviceHub = "com.apple.dt.Devices"

    /// Device Hub's windows on screen, front to back (window server order; no permission needed).
    static func deviceHubWindowIDs() -> [CGWindowID] {
        let pids = Set(NSRunningApplication.runningApplications(withBundleIdentifier: deviceHub).map(\.processIdentifier))
        guard !pids.isEmpty,
              let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
                as? [[String: Any]] else { return [] }
        return list.compactMap { info in
            guard let pid = info[kCGWindowOwnerPID as String] as? pid_t, pids.contains(pid),
                  info[kCGWindowLayer as String] as? Int == 0,
                  let bounds = info[kCGWindowBounds as String] as? [String: Double], (bounds["Height"] ?? 0) > 100,
                  let id = info[kCGWindowNumber as String] as? CGWindowID else { return nil }
            return id
        }
    }

    /// Device Hub's mirror window of a device, once `bugflow devices mirror` has opened it: the window titled with
    /// its name ("Big Green Phone – iOS 27.2.1") when the window server says its title (Device Hub's mirrors don't
    /// always); else the frontmost Device Hub window that wasn't there `before` (its windows then, front to back);
    /// else, when its mirror was open already, the one the mirror URL brought to the front. A window that was in
    /// front already counts only after `settle` seconds with no new window, so a mirror that's slow to open isn't
    /// mistaken for whatever was in front (a Simulator, another device). Waits up to `wait` seconds.
    static func window(of deviceName: String, before: [CGWindowID], settle: TimeInterval = 6,
                       wait: TimeInterval = 15) async throws -> SCWindow {
        let started = Date()
        while true {
            let content: SCShareableContent
            do {
                content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            } catch let error as NSError where error.domain == SCStreamErrorDomain
                && error.code == SCStreamError.userDeclined.rawValue {
                // Not CGPreflightScreenCaptureAccess up front: it can say no until the app restarts after the grant.
                CGRequestScreenCaptureAccess()  // asks once; afterwards it's only in System Settings
                throw Failure.permission
            }
            let hub = content.windows.filter { $0.owningApplication?.bundleIdentifier == deviceHub }
            if let titled = hub.first(where: { ($0.title ?? "").hasPrefix(deviceName + " ") }) { return titled }
            let order = deviceHubWindowIDs()
            if let new = order.first(where: { !before.contains($0) }), let found = hub.first(where: { $0.windowID == new }) {
                return found
            }
            // Already open: the window the URL brought forward, or (after settle) the one that was in front already.
            let waited = Date().timeIntervalSince(started)
            if let front = order.first, before.contains(front),
               (front != before.first && waited > 1.5) || waited > settle,
               let found = hub.first(where: { $0.windowID == front }) {
                return found
            }
            if Date().timeIntervalSince(started) > wait {
                let titles = hub.compactMap(\.title).filter { !$0.isEmpty }
                throw Failure.noWindow(deviceName + (titles.isEmpty ? "" : " (Device Hub's windows: \(titles.joined(separator: ", ")))"))
            }
            try await Task.sleep(nanoseconds: 300_000_000)
        }
    }

    func start(window: SCWindow) async throws {
        let filter = SCContentFilter(desktopIndependentWindow: window)
        let config = SCStreamConfiguration()
        let scale = CGFloat(filter.pointPixelScale)
        config.width = Int(window.frame.width * scale)
        config.height = Int(window.frame.height * scale)
        config.minimumFrameInterval = CMTime(value: 1, timescale: 30)
        config.showsCursor = false
        config.capturesAudio = false
        let output = SCRecordingOutputConfiguration()
        output.outputURL = url
        output.outputFileType = .mp4
        output.videoCodecType = .h264
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        try stream.addRecordingOutput(SCRecordingOutput(configuration: output, delegate: self))
        try await stream.startCapture()
        self.stream = stream
    }

    /// Stops and waits until the video is written.
    func stop() async throws {
        lock.withLock { stopping = true }
        try? await stream?.stopCapture()
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            lock.lock()
            if let result {
                lock.unlock()
                done.resume(with: result)
            } else {
                finished = done
                lock.unlock()
            }
        }
    }

    private func finish(_ outcome: Result<Void, Error>) {
        lock.lock()
        guard result == nil else { lock.unlock(); return }
        result = outcome
        let waiting = finished
        finished = nil
        lock.unlock()
        waiting?.resume(with: outcome)
    }

    // MARK: SCRecordingOutputDelegate

    func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
        finish(.success(()))
    }

    func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
        finish(.failure(error))
    }

    // MARK: SCStreamDelegate

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        lock.lock()
        let asked = stopping
        lock.unlock()
        guard !asked else { return }
        DispatchQueue.main.async { self.stoppedByItself?(error) }
    }
}

/// Where macOS saves screenshots (its screencapture location when set, else the Desktop), as runner/apps.py
/// screenshot_folder: recordings go there too.
enum CaptureFolder {
    static var url: URL {
        let home = FileManager.default.homeDirectoryForCurrentUser
        if let location = CFPreferencesCopyAppValue("location" as CFString, "com.apple.screencapture" as CFString) as? String {
            let path = NSString(string: location).expandingTildeInPath
            var isDirectory: ObjCBool = false
            if FileManager.default.fileExists(atPath: path, isDirectory: &isDirectory), isDirectory.boolValue {
                return URL(fileURLWithPath: path)
            }
        }
        return home.appendingPathComponent("Desktop")
    }

    /// "<Name> <date> at <time>.<ext>", as the screenshots are named.
    static func fileName(_ title: String, at date: Date = Date(), ext: String) -> String {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.dateFormat = "yyyy-MM-dd 'at' HH.mm.ss"
        return "\(title) \(format.string(from: date)).\(ext)"
    }
}
