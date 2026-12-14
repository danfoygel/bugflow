**An app can show a name of its own on one device.** iOS shows an app under its `CFBundleDisplayName`, fixed when
it's signed, and the updates put one build on every device. `bugflow apps name <device> "<name>" [--app <checkout>]`
gives one device its own name (`--clear` takes it away; `bugflow apps name` lists them): each install there, by the
updates or by hand, puts on a copy of the build with that name in its `Info.plist`, the outer app signed again by the
identity that signed the build, its extensions untouched. The build number is the build's, so the install log and
the checks of which build a device has are unchanged. A copy that can't be made or signed, or that the device refuses,
leaves the device with the build as it is, and a notification. The names are kept only in the app's state folder
(`~/.claude/bugflow/<owner>--<name>/display-name-<device>`), never in a repo.
