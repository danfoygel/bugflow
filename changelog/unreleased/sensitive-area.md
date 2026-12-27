**A sound change in a sensitive area is no longer called high risk.** The risk check has a third rating, "sensitive
area" (label `sensitive-area`): no real problem found, but the change is on the list in `bugflow.md`'s Risk notes that
always waits for you. High is now only for a real problem, or a change that does something to decide on, such as deleting
data or loosening a control. Both still wait for you to merge. The list is now called the sensitive areas list; one that
says "always high" still works. Run `bugflow update` on the Mac; the label is made when it's first needed.
