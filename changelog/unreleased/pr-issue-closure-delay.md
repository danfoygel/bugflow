**A merged fix's issue closes within minutes, even while the fixer is busy.** The close-out was the first session of
a run, but only a run that found the merge when it started: a PR that merged while a run was working through its
fixes waited until every fix that run had lined up was done (half an hour or more on a busy evening), then a minute
for the next check. The close-out is now a side job, like device data and local reviews: every check (every five
minutes, a minute after a run with work) starts it as soon as it finds a merged or closed fix, beside any run going.
It builds and tests main in a worktree of its own, `.claude/worktrees/bugflow-closeout`, kept from one close-out to the
next like the fixer's, so it never collides with a fix's; one goes at a time per repo, under `claims/closeout`, and
it never waits for one of the four side job slots. A fix's build and tests can still share the Mac with it (one
simulator, the caches), so a check that fails beside them decides nothing: the close-out leaves that issue as it is,
and the next run closes it out first, under its lock with nothing beside it (every other close-out waiting goes in
that same session, and no side job starts beside it), where a failure counts against the fix as before (so a good
fix is never handed back over a busy simulator). The two worktrees' resets take turns on the checkout's git
(`git.lock` in the repo's state). The menubar's merge step says "The fixer is
closing out the issue: checking main" while one is going for the issue, that it waits for the close-out going now
when another one has it, and that the next run closes it out first when a check failed beside another session. The
in-run housekeeping session is left with those close-outs and the owner notes (a PR still with findings after two
rounds).
