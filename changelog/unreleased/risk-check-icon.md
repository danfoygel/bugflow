**The risk check has a slot of its own in the menubar's strip.** It was folded into the merge step, whose yellow
"Waiting for its risk check" looked like a merge under way. Between checks and screenshots, a shield is now dashed
until the PR's latest push is reviewed, blinks yellow while Claude rates it, and turns green for low risk or red for
high, with the reasons on the PR. It goes by the latest risk comment after the latest review, as the merge itself
does, not by the `risk-low` / `risk-high` label, which still says the last push's rating until the new one comes.
Merge is then grey until a fix is rated low. The owner's own PRs get the slot too: their rating acts on nothing, but
a high one is red so it gets read. A menubar from before this leaves the new step out, and a new menubar with an
older bugflow leaves the slot empty. The menu is 23 points wider for the new column.
