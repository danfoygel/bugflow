**Fix runs no longer wait for the self-review and the simulator's boot one after the other.** A small fix spent most of
its time in three steps that ran in turn: verify's build, booting the simulator for the screenshots, and the pre-push
review. The fixer now commits the fix and starts its reviewer in the background before verify, and the review reads
while verify builds and the shots are taken. `bugflow self-review` gives the reviewer a checkout of the commit of its
own (`self-<sha>/head`, removed after a day), so verify and the code for the shots in the fixer's worktree never
reach it. The fixer also starts booting the app's simulator before verify. And the runner no longer shuts the
simulator down at each run's end: it stays booted until no session has used it for half an hour, so the next run's
fix skips the boot as well.
