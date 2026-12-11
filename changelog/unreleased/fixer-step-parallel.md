**The menubar draws a box around the bug reports fixed together.** A grouped fix's issues each showed as a row of
their own, so the session fixing them looked like several at once, and once its PR was open, a session on it showed
on the lead's row alone. The rows of one grouped fix now share a box, from when the fixer lines it up to its merge:
the status names each approved issue's group by its first issue (`fix_group`, from the same `fix_groups` the jobs
use), a session going now fixes `#N: approved, with #M`, or the issues share one fix PR. The box goes where its newest
issue is, the others pulled up under it. A session on any issue of a box is on all of it: each row shows it with its
Watch button, and nothing in the box waits on the owner while it goes.
