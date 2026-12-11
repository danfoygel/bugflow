**A branch's build that shares main's build number stays held.** Build numbers are commit counts, so a branch's build
can have the same number as a build of main (a squash-merged one-commit PR's always does). Since an unlogged build of
main no longer holds a device, such a branch build that landed though `devicectl` gave up would have been taken for
main's and overwritten. A failed install now adds to `tried-<device>` (cleared at the device's next install, or once
it shows a build none of the tries is), and an unlogged build whose number matches a try there is main's only if every
such try was main; with no such try, the number is main's unless a branch's install on that same device since its last
install of main had it. Only installs.log lines that say `update` count as main's, not ones whose kind is guessed from
apps.log.
