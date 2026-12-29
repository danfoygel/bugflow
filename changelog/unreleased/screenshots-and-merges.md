**A PR that changes what's on screen is blocked until it shows it before and after.** The review decides from the code
whether the screen changes, and bugflow checks the PR's description for a before and an after itself, so an explanation
("the test data doesn't cover it") no longer stands in for them: the fixer and `shipit` add to the test data instead.
When they really can't be taken, the PR stops at "Blocked: needs before/after screenshots", on the PR, in `bugflow
status` and in the menubar, until you act. Your own PRs fail the "Claude review" status with that line; add them and
comment `/review`.
**Only fixes with nothing left to look at merge by themselves.** On top of low risk and nothing on screen, the review must
list no findings (a "looks good to merge" that listed some used to merge; it waits for your 👍 now), the PR must have no
screenshots, and you must have approved the issue with a 👍 or `/approve`, not only the label. Run `bugflow update` on
the Mac, and `bugflow labels` for the labels' new descriptions.
