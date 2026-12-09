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
