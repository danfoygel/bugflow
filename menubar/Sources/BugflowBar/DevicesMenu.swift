import AppKit
import SwiftUI

/// The devices menubar item's window: every registered device, when it was last on the network, whether it's on the
/// Mac's Wi-Fi, whether its screen is locked, its battery, and a screenshot of each. It asks again each time it opens.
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
            if devices.devices.isEmpty {
                Text(devices.refreshed == nil ? "Looking at the devices…" : "No devices yet: bugflow devices add <name> <udid>")
                    .foregroundStyle(.secondary)
                    .padding(14)
            } else {
                table.padding(.horizontal, 14).padding(.vertical, 10)
            }
            if let shot = devices.shot {
                ShotLine(device: shot.device, path: shot.path, error: shot.error)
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
                Task { await devices.refresh() }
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
                    ForEach(["Device", "Last seen", "Same Wi-Fi", "Locked", "Battery", "Charging", ""], id: \.self) {
                        Text($0).font(.caption).foregroundStyle(.secondary)
                    }
                }
                Divider().gridCellUnsizedAxes(.horizontal)
                ForEach(devices.devices) { device in
                    DeviceRow(device: device, now: context.date)
                }
            }
        }
    }
}

private struct DeviceRow: View {
    @EnvironmentObject var devices: DeviceStore
    let device: DeviceStatus
    let now: Date

    var body: some View {
        GridRow(alignment: .firstTextBaseline) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Circle()
                    .fill(device.here ? Color.green : Color.secondary.opacity(0.4))
                    .frame(width: 7, height: 7)
                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 1 }
                VStack(alignment: .leading, spacing: 1) {
                    Text(device.title).font(.callout.weight(.semibold))
                    if let model = device.model {
                        Text(model).font(.caption).foregroundStyle(.secondary).fixedSize()
                    }
                }
            }
            .help(device.details)
            Text(device.seenText(now: now))
                .help(device.seenDate.map { Format.day.string(from: $0) } ?? "")
            Value(text: device.wifiText)
            Value(text: device.lockedText)
                .help(device.here ? "" : "Asked only while it's on the network")
            Value(text: device.batteryText)
                .help(device.battery == nil ? "devicectl doesn't report an iPhone's battery" : "")
            Value(text: device.chargingText)
                .help(device.charging == nil ? "devicectl doesn't report whether an iPhone is charging" : "")
            ScreenshotButton(device: device)
                .frame(maxWidth: .infinity, alignment: .trailing)
        }
        .font(.callout)
    }
}

/// A table value: "No" and "–" (not known) in the secondary colour, so the yeses stand out.
private struct Value: View {
    let text: String

    var body: some View {
        Text(text).foregroundStyle(text == "No" || text == "–" ? .secondary : .primary).monospacedDigit()
    }
}

private struct ScreenshotButton: View {
    @EnvironmentObject var devices: DeviceStore
    let device: DeviceStatus

    var body: some View {
        let busy = devices.shooting.contains(device.name)
        Button {
            Task { await devices.screenshot(device) }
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
        .disabled(busy || !device.here)
        .help(device.here ? "Take a screenshot of \(device.title)'s screen and open it (saved where macOS saves screenshots)"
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
