// bugflow's notifications, so that clicking one opens what it's about. `osascript -e 'display notification …'`
// posts as Script Editor, and clicking that opens Script Editor's Open dialog; this posts as its own app (Bugflow,
// bundle id bugflow.notifier) and opens the notification's target when it's clicked.
//
//   notifier <message> [<target>]   post <message>; a click opens <target> (a URL, or a file or folder path)
//
// It exits once the notification is posted. A click on it later launches the app again with no arguments: the
// system hands that launch the click, and it opens the target and exits. Built by build.sh, which `bugflow install`
// runs.
import AppKit
import UserNotifications

final class Notifier: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    let args = Array(CommandLine.arguments.dropFirst())

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let message = args.first else {
            // Launched for a click: it's delivered just after launch. Nothing came: someone opened the app itself.
            DispatchQueue.main.asyncAfter(deadline: .now() + 10) { exit(0) }
            return
        }
        post(message, target: args.count > 1 ? args[1] : nil)
    }

    // Exits 0 when posted, 3 when the owner turned Bugflow's notifications off (the callers then stay quiet), and 1
    // otherwise (the callers fall back to osascript): an error, or no answer yet to the first run's "allow
    // notifications?" within a minute.
    func post(_ message: String, target: String?) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) {
            FileHandle.standardError.write("notifier: no answer to allowing Bugflow's notifications\n")
            exit(1)
        }
        let center = UNUserNotificationCenter.current()
        center.getNotificationSettings { settings in
            if settings.authorizationStatus == .denied {
                FileHandle.standardError.write("notifier: Bugflow's notifications are off (System Settings > "
                    + "Notifications > Bugflow)\n")
                exit(3)
            }
            self.authorizeAndAdd(message, target: target)
        }
    }

    func authorizeAndAdd(_ message: String, target: String?) {
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert, .sound]) { granted, error in
            guard granted else {
                FileHandle.standardError.write("notifier: notifications aren't allowed for Bugflow"
                    + "\(error.map { ": \($0.localizedDescription)" } ?? "")\n")
                exit(1)
            }
            let content = UNMutableNotificationContent()
            content.body = message
            if let target { content.userInfo = ["open": target] }
            center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { error in
                if let error {
                    FileHandle.standardError.write("notifier: \(error.localizedDescription)\n")
                    exit(1)
                }
                exit(0)
            }
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        if response.actionIdentifier == UNNotificationDefaultActionIdentifier,
           let target = response.notification.request.content.userInfo["open"] as? String {
            open(target)
        }
        done()
        // Only when no notification is being posted from this same launch.
        if args.isEmpty { DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { exit(0) } }
    }

    // Shown even when this app is the one in front (it never is, but the system asks).
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list])
    }

    func open(_ target: String) {
        let url: URL
        if target.contains("://"), let parsed = URL(string: target) {
            url = parsed
        } else {
            url = URL(fileURLWithPath: (target as NSString).expandingTildeInPath)
        }
        NSWorkspace.shared.open(url)
    }
}

extension FileHandle {
    func write(_ text: String) { write(Data(text.utf8)) }
}

let app = NSApplication.shared
let notifier = Notifier()
app.delegate = notifier
// Before the app finishes launching, or a click that launched it isn't delivered.
UNUserNotificationCenter.current().delegate = notifier
app.setActivationPolicy(.prohibited)
app.run()
