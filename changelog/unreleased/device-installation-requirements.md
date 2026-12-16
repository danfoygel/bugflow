**A merge that changes nothing in the app no longer goes to the devices.** The updates counted a device as behind
whenever main moved, so a PR that changed only a workflow had main rebuilt and installed on every device, quitting the
app under whoever had it open for the same app, and the menubar kept the PR listed as "next update" until it had. A
device whose build is in main's history, with only changes to `.github/`, `.claude/` or the Markdown at the top of the
repo since, is now current: nothing is built or installed for it, and the menubar shows those PRs as on it already.
Markdown anywhere else may be bundled in the app, so it still counts as a change to it.
