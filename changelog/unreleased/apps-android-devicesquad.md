**The app updates reach an Android phone that only DeviceSquad is connected to.** macOS can keep the usual `adb` server
off the local network, depending on which app started it, so a phone on the Wi-Fi showed in DeviceSquad while bugflow's
App installs had "Install now" greyed out and its updates never came. bugflow now also looks on DeviceSquad's own `adb`
server while that's running (and the same version as the Mac's `adb`), and knows a phone connected by address (`adb connect`) by its serial number. Run `bugflow
update` on the Mac.
