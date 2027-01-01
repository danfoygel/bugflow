**The menu no longer hides merged PRs that a build from Xcode keeps off a device.** The app updates leave a build they
didn't install alone, and the menu dropped each PR as it merged, as if the device had it. Now what merged since bugflow's
last install there stays listed, with a red light and "held by build 1, not installed by bugflow", until you press
**Install now** in Installs (or run `bugflow apps release`). A device testing a branch still hides them. Run `bugflow
update` on the Mac.
