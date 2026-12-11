# bugflow

## Running the checks

`.github/bugflow.json`'s `verify` lists them (`jq -r '.verify[] | .run? // .' .github/bugflow.json`). None depends on another, so:

- Run them in parallel, in the background, each with its full output saved to a file in the scratchpad. Read the
  results from those files: never run a suite again just to see its summary line.
- Don't run a check again when it passed and nothing it covers has changed since. `swift test --package-path menubar`
  is only for changes under `menubar/`.
- `python3 runner/tests.py` runs the Python tests, a process per `test_*.py`, all at once: about 15s, the time of the
  slowest file (`test_bugflow`, `test_apps`), where `python3 -m unittest discover runner` runs the same tests one file
  after another in about 40s. While working on something, run just the file or tests it touches, and the whole suite
  once before pushing:
  - `python3 -m unittest discover runner -p test_review.py` (one file)
  - `python3 -m unittest discover runner -k SelfReviewTests` (matching tests)
- Starting `git` is most of what these tests cost. `test_apps`' `Base` makes its repo once a run and copies it for each
  test (`demo()`): a test that needs a repo of its own should start from a copy like that, not run `git init`, a
  clone and commits in its own `setUp`.
- `runner/test_run.sh` runs its seven parts at once, each in a subshell with its own `$T` (BUGFLOW_HOME, repo and
  stand-ins): about 40s on a Mac, the time of the slowest part, each part's time in its `ok` line. A new test goes in
  the part whose state it needs; one that starts from nothing can be a part of its own (`fixer_copy` gives it a copy
  of the fixer's repo and stand-ins). Python starting is most of what it costs: about 20 calls per `bugflow run`.
- Don't edit `runner/test_run.sh` while it runs: bash reads a script as it goes, so the run picks up the edit midway.
  To keep working while it runs, run a copy of it beside it in `runner/` (its `ROOT` is its folder's parent).
