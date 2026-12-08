**The optimizer files what only bugflow could fix in bugflow's own repo.** Its findings about the runner, its prompts
or the fixer's skill, which every repo would gain from, went only into its summary; now it proposes them as
`bugflow-optimize` issues in `danfoygel/bugflow` (`bugflow-issue-<n>.md`, `bugflow-comment-<N>.md`), as it does the code
repo's in the code repo: up to three a go in each, none repeating an open or recent one. It reads this bugflow
checkout's `bin`, `runner` and `plugin` to ground them, and since bugflow's repo is public, the runner refuses one that
names the app or its repos, or cites a `#N` (which there would link to bugflow's own).

**`bugflow update` no longer misses a runner job that `launchctl list` alone says is going, now and then.** Under
`pipefail`, `grep -q` quitting at the job's `PID` line could fail the pipe, so the job was reloaded partway.
