**A fix that builds on another issue's waits for it to land.** Triage could only say "land #N first" in a plan bullet,
which the fixer never read: it took approved issues oldest first, and built a plan on a setting the other issue hadn't
added yet. Triage now writes it on a line of its own, `**After:** #N`, and the runner holds the issue, approved or not,
until each issue named there has its fix PR merged or is closed out by the fixer ("✅ Fixed"), then fixes it off the main
that has it. When it's the other issue's triage that sees the link (an older issue's triage can't name a newer one), it
writes `**Before:** #M` instead, and the Triage workflow posts a "⏳ Waits for #N" comment on #M, which holds it the same
way (at most three issues a triage, as triage reads reporters' text, and never one #N already waits for). A later triage
that leaves the line out doesn't drop the wait; `**After:** none` does, so to fix one without waiting, say so on it. The
menubar lists a held issue under "Waiting for another issue to land first", not as starting at the next check, and its
fix step names what it waits for. Issues that wait for each other, or for one closed without the fixer's fix, stay held
with a warning in `check.log`.
