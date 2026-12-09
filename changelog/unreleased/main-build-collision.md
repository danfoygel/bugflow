**A branch's build that shares main's build number stays held.** Build numbers are commit counts, so a branch's build
can have the same number as a build of main. Since an unlogged build of main no longer holds a device, such a branch
build that landed though `devicectl` gave up would have been taken for main's and overwritten. Now a number counts as
main's only while no branch's install here had it, logged or given up on (a failed install leaves `tried-<device>`),
and only installs.log lines that say `update` count, not ones whose kind is guessed from apps.log.
