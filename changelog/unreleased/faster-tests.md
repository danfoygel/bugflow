**The Python tests take about 15s, not 70.** Each of `runner/test_apps.py`'s 78 repo tests built the same demo repo
(a bare origin, a clone, three commits, a dozen `git` commands) in its own `setUp`: 31s of the suite. It's now made
once a run and copied for each test. And the four test files, which ran one after another, now run at once with
`python3 runner/tests.py` (a process per `test_*.py`, so a new file is picked up without a change). `verify`,
`checks_after_merge` and CI use it, and `verify`'s commands other than the menubar's run in parallel. A new
`CLAUDE.md` says how to run the checks without waiting on them twice.
