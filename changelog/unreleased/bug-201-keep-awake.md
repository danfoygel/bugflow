**The Mac stays awake while a fixer session runs.** Sessions kept running into the Mac's idle sleep: a launchd job in
the background isn't activity that keeps a Mac awake, so it slept mid-session and the session moved only in the dark
wakes, a few seconds every 15 minutes. Twenty minutes of work took all night, and a device data pull lost the network
and gave up with "not reached". Now `bin/bugflow` starts every Claude session (fixes, resumes, local reviews and risk
checks, the optimizer) under `caffeinate -i -s` where there is one. The Mac doesn't idle-sleep while a session lives,
and on AC power holds off system sleep too; its builds and simulator runs are covered as well. A closed lid still
sleeps a laptop unless it runs closed on power with a display. The optimizer's digest now shows how long the Mac slept
during each session beside its minutes, so sleep like this shows there.
