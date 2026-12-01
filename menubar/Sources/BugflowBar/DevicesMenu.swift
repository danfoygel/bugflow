import AppKit
import SwiftUI

/// The devices menubar item's window: every registered device at once, then, as the answers come, whether it's on the
/// network (the dot), whether its screen is locked (a lock), when it was last seen, and for each one that's here a
/// live mirror of its screen, a recording of that mirror, or a screenshot. It asks again each time it opens.
struct DevicesMenu: View {
    @EnvironmentObject var devices: DeviceStore

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            if let problem = devices.problem {
                Text(problem)
                    .font(.callout)
                    .foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14).padding(.vertical, 8)
            }
            if devices.registered.isEmpty {
                Text("No devices yet: bugflow devices add <name> <udid>")
                    .foregroundStyle(.secondary)
                    .padding(14)
            } else {
                table.padding(.horizontal, 14).padding(.vertical, 10)
            }
            if let outcome = devices.outcome {
                ShotLine(device: outcome.device, path: outcome.path, error: outcome.error)
                    .padding(.horizontal, 14).padding(.bottom, 10)
            }
        }
        .frame(width: 600)
        .task { await devices.refresh() }  // the first opening, before the watcher below is in its window
        .background(MenuOpened { Task { await devices.refresh() } })
        .background(WindowAnchor(main: false))
    }

    private var header: some View {
        HStack {
            Text("Devices").font(.headline)
            Spacer()
            if devices.refreshing {
                ProgressView().controlSize(.small)
            } else if devices.refreshed != nil {
                Text("Updated \(Format.ago(devices.refreshed))").font(.caption).foregroundStyle(.secondary)
            }
            Button {
                Task { await devices.refresh(force: true) }
            } label: {
                Image(systemName: "arrow.clockwise")
            }
            .buttonStyle(.borderless)
            .disabled(devices.refreshing)
            .help("Ask the devices again (it asks each time the menu opens)")
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
    }

    private var table: some View {
        TimelineView(.periodic(from: .now, by: 30)) { context in
            Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 10) {
                GridRow {
                    Text("Device")
                    Text("Last seen")
                    Text("")
                }
                .font(.caption).foregroundStyle(.secondary)
                Divider().gridCellUnsizedAxes(.horizontal)
                ForEach(devices.registered) { device in
                    DeviceRow(device: device, status: devices.status[device.name], now: context.date)
                }
            }
        }
    }
}

private struct DeviceRow: View {
    @EnvironmentObject var devices: DeviceStore
    let device: RegisteredDevice
    /// nil until the first answer comes.
    let status: DeviceStatus?
    let now: Date

    var body: some View {
        GridRow(alignment: .firstTextBaseline) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                dot
                VStack(alignment: .leading, spacing: 1) {
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(device.title).font(.callout.weight(.semibold))
                        lock
                    }
                    // A line kept for the model even before it's known, so the row doesn't grow when it comes.
                    Text(status?.model ?? " ").font(.caption).foregroundStyle(.secondary).fixedSize()
                }
            }
            .help(device.groups.isEmpty ? "No groups" : "Groups: " + device.groups.joined(separator: ", "))
            Text(status?.seenText(now: now) ?? "…")
                .foregroundStyle(status == nil ? .secondary : .primary)
                .help(status?.seenDate.map { Format.day.string(from: $0) } ?? "")
            HStack(spacing: 6) {
                MirrorButton(device: device, here: status?.here == true)
                RecordButton(device: device, here: status?.here == true)
                ScreenshotButton(device: device, here: status?.here == true)
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
        }
        .font(.callout)
    }

    /// Green when it's on the network (the Mac's Wi-Fi or a cable), grey when not, a hollow ring until it's known.
    @ViewBuilder private var dot: some View {
        Group {
            if let status {
                Circle().fill(status.here ? Color.green : Color.secondary.opacity(0.4))
            } else {
                Circle().strokeBorder(Color.secondary.opacity(0.5), lineWidth: 1)
            }
        }
        .frame(width: 7, height: 7)
        .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 1 }
        .help(status?.whereText ?? "Looking…")
    }

    /// A lock when its screen is locked; a spinner while that's being asked of a device that's here.
    @ViewBuilder private var lock: some View {
        if status?.locked == true {
            Image(systemName: "lock.fill")
                .font(.caption)
                .foregroundStyle(.secondary)
                .help("Screen locked")
        } else if devices.checkingLocks && status?.here != false && status?.locked == nil {
            ProgressView()
                .controlSize(.mini)
                .scaleEffect(0.7)
                .frame(width: 10, height: 10)
                .help("Asking whether it's locked")
        }
    }
}

private struct MirrorButton: View {
    @EnvironmentObject var devices: DeviceStore
    let device: RegisteredDevice
    let here: Bool

    var body: some View {
        let busy = devices.mirroring.contains(device.name)
        Button {
            Task { await devices.mirror(device.name) }
        } label: {
            HStack(spacing: 4) {
                if busy {
                    ProgressView().controlSize(.mini)
                } else {
                    Image(systemName: "rectangle.on.rectangle")
                }
                Text("Mirror")
            }
        }
        .controlSize(.small)
        .disabled(busy || !here)
        .help(here ? "Show \(device.title)'s screen live in Xcode's Device Hub, with Home, Screenshot and Rotate"
                   : "\(device.title)'s device isn't on the network")
    }
}

/// Record, then Stop with how long it's been going: records the device's mirror window in Device Hub.
private struct RecordButton: View {
    @EnvironmentObject var devices: DeviceStore
    let device: RegisteredDevice
    let here: Bool

    var body: some View {
        let state = devices.recording[device.name]
        Button {
            Task {
                if case .recording = state {
                    await devices.stopRecording(device)
                } else {
                    await devices.startRecording(device)
                }
            }
        } label: {
            HStack(spacing: 4) {
                switch state {
                case .recording(let since)?:
                    Image(systemName: "stop.circle.fill").foregroundStyle(.red)
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text("Stop \(Self.clock(context.date.timeIntervalSince(since)))").monospacedDigit()
                    }
                case .starting?, .saving?:
                    ProgressView().controlSize(.mini)
                    Text(state == .starting ? "Starting" : "Saving")
                case nil:
                    Image(systemName: "record.circle")
                    Text("Record")
                }
            }
        }
        .controlSize(.small)
        .disabled(state == .starting || state == .saving || (state == nil && !here))
        .help(help(state))
    }

    private func help(_ state: DeviceStore.Recording?) -> String {
        switch state {
        case .recording?: return "Stop and save the recording where macOS saves screenshots, then open it"
        case nil where !here: return "\(device.title)'s device isn't on the network"
        default: return "Record \(device.title)'s screen: its mirror in Xcode's Device Hub, until you stop it (Bugflow needs the Screen Recording permission)"
        }
    }

    /// "0:07", "12:30".
    static func clock(_ seconds: TimeInterval) -> String {
        let s = max(0, Int(seconds))
        return "\(s / 60):" + String(format: "%02d", s % 60)
    }
}

private struct ScreenshotButton: View {
    @EnvironmentObject var devices: DeviceStore
    let device: RegisteredDevice
    let here: Bool

    var body: some View {
        let busy = devices.shooting.contains(device.name)
        Button {
            Task { await devices.screenshot(device.name) }
        } label: {
            HStack(spacing: 4) {
                if busy {
                    ProgressView().controlSize(.mini)
                } else {
                    Image(systemName: "camera")
                }
                Text("Screenshot")
            }
        }
        .controlSize(.small)
        .disabled(busy || !here)
        .help(here ? "Take a screenshot of \(device.title)'s screen and open it (saved where macOS saves screenshots)"
                   : "\(device.title)'s device isn't on the network")
    }
}

/// Where the last screenshot went, or why it didn't.
private struct ShotLine: View {
    let device: String
    let path: String?
    let error: String?

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: error == nil ? "camera" : "exclamationmark.triangle")
                .font(.caption)
                .foregroundStyle(error == nil ? Color.secondary : Color.orange)
            if let path {
                Text("Saved \(URL(fileURLWithPath: path).lastPathComponent)").font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle)
                Spacer(minLength: 0)
                Button("Show in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                }
                .buttonStyle(.link)
                .font(.caption)
            } else {
                Text(error ?? "").font(.caption).foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
        }
    }
}

/// Calls back each time the menubar window it's in opens (shows and becomes key), so the menu can ask again.
struct MenuOpened: NSViewRepresentable {
    let action: () -> Void

    func makeNSView(context: Context) -> Watcher { Watcher(action: action) }
    func updateNSView(_ nsView: Watcher, context: Context) { nsView.action = action }

    final class Watcher: NSView {
        var action: () -> Void
        private var observer: NSObjectProtocol?

        init(action: @escaping () -> Void) {
            self.action = action
            super.init(frame: .zero)
        }

        required init?(coder: NSCoder) { fatalError("not from a nib") }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observer.map(NotificationCenter.default.removeObserver)
            observer = nil
            guard let window else { return }
            observer = NotificationCenter.default.addObserver(forName: NSWindow.didBecomeKeyNotification,
                                                              object: window, queue: .main) { [weak self] _ in
                self?.action()
            }
        }

        deinit { observer.map(NotificationCenter.default.removeObserver) }
    }
}
