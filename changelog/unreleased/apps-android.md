**The app updates work for Android phones too.** For a repo that also has an Android app, `bugflow apps add <checkout>
--android <folder>` puts each new main of it on the Android devices among the app's `--to`, over USB or wireless debugging,
while their screen is off or locked. Add one with `bugflow devices add <name> adb:<serial number>` (`bugflow devices` lists
the ones connected), then `bugflow apps release <name> --app <checkout>` starts it. Run `bugflow update` on the Mac.
