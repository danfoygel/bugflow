**An install that landed though `devicectl` gave up no longer holds the device.** When the connection dropped at the
end of an install, the updates logged it as not installed, but the build could land all the same. The next look found
a build the install log didn't know and held the device as "from Xcode?", until `bugflow apps release`. Now a build
number the updates made of main (recorded in the app's new `main-builds` as each commit builds, and in installs.log's
`update` lines for builds from before) is never taken for an Xcode build, so the device just goes on getting main.
