**Device data waits for a device, with no session, while none is reachable.** A `needs-device` report used to start a
large Claude session at once, which found every phone off the network, posted "📱 Device data not reached" and gave the
report back to the owner. Now the runner asks `devicectl` first: when it lists paired devices and none is on the
network, the job waits ("no device reachable (waiting)" in `check.log`, and in the menubar's device step) and goes at
the first check that finds one. After a day of waiting the runner gives up by itself, with no session: the "not
reached" comment, and `device-unreachable` in place of `needs-device` (swap it back to retry). When `devicectl` can't
say, or lists no devices, the job goes as before.
