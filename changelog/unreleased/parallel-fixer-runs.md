**Fixes run side by side, up to four at once on the Mac.** A run used to fix one issue at a time in each repo, so an
approved fix waited behind every review and fix lined up ahead of it, sometimes for hours. Now each review or fix
session gets a fixer slot as it starts: at most four go at once across all repos (`FIXERS` in `bin/bugflow`), each in a
worktree of its own (`bugflow-fixer`, then `bugflow-fixer-2` to `-4`, made the first time they're needed) with its own
simulator (`bugflow-<app>`, then `bugflow-<app>-2` and so on). A repo with nothing going gets the next free slot ahead
of a repo that already has a fix going. While a fix goes and a slot is free, the run checks GitHub for new work every
two minutes and starts it beside the fixes going. Close-outs, owner notes, device data, local reviews and risk checks
take no slot, as before. Merge conflicts aren't any likelier: in the runs logs, the fix before one in line had never
merged by the time the next started, so each already started from the same main it would have had side by side. A
session `bugflow update --interrupt` stops is saved in its slot's own `resume-<n>`, and the next run resumes each
stopped session in its own slot. None starts while the Mac's memory pressure is up (warning or critical): the run
holds them until it's back to normal, the menubar's ladybug gets a red dot, and the menu says at its top what's waiting
and how the Mac's memory stands. Run `bugflow update` on the Mac.
