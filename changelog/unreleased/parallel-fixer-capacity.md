**Fixes no longer wait for memory while there's enough free, or on bugflow's own idle simulators.** Any memory pressure
macOS rated warning or critical held every new fix back, and it warns early, often with 30 to 45% of memory free. Now a
warning holds them only with less than 20% free (`MEMORY_FREE_MIN` in `bin/bugflow`); critical always does. Each fixer
slot's simulator also stays booted for half an hour after a fix, so the next one skips the boot, and it was never shut
down while a run was going in its repo, one held for memory included: three finished fixes' simulators (3 to 4 GB each)
could keep the pressure up, and the next fixes waiting, with nothing running. Now a run with fixes to start under memory
pressure shuts down every simulator no session is using, its own and other repos', and says so in `check.log`. The next
fix in that slot boots its simulator again. A fixer started by hand now has a simulator of its own,
`bugflow-<app>-hand`, which the runner never shuts down. Run `bugflow update` on the Mac.
