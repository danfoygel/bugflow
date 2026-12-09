**`runner/test_run.sh` takes about 40s on a Mac, not 3½ minutes.** Most of its time was Python starting: each
`bugflow run` starts `python3 -I` about 20 times, and under `-I` macOS's Python has nowhere to cache the standard
library's bytecode, so every call compiled what it imports again (~120 ms a call). The test now puts a `python3` on
bugflow's PATH that names a bytecode cache (about half that), and on a Mac runs the developer tools' `python3` and
`git` directly rather than through `/usr/bin`'s launchers. And its six parts, which share no state (the fixer's runs in
three, each with its own copy of the repo and stand-ins; the local review; the fixer's worktree; `bugflow update`),
now run at once, each part's output shown when all are done. What it tests is unchanged.
