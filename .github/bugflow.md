# bugflow's notes for bugflow

bugflow (github.com/danfoygel/bugflow) triages bug reports, fixes approved ones and reviews PRs. Each `##` section
below goes into one of its prompts, read from main; `.github/bugflow.json` has the values. There's no CLAUDE.md:
README.md is the source for how bugflow works, CHANGELOG.md for what changed. These notes only say what each step
should look at.

## About

bugflow runs on itself. It is triage and review GitHub workflows (reusable, called by other repos at `@v1`), a fixer
runner on Dan's Mac (`bin/bugflow` + `runner/bugflow.py`, started by launchd, driving `plugin/skills/fix-approved-bugs`),
a setup skill, and a macOS menubar app (`menubar/`). Bug reports are this repo's issues labeled `bug`, filed by Dan.
Dan writes and merges the PRs; other repos (ScreenThyme and others) depend on whatever reaches main and `v1`.

## Triage

- Read README.md first, then the file the report is about: the header comment of `bin/bugflow`, `runner/bugflow.py`
  or the workflow says what it does; the fixer's behavior is in `plugin/skills/fix-approved-bugs/SKILL.md`.
- A report about how bugflow behaved on another repo (a triage comment, a fixer PR) is about bugflow's prompts or
  runner here, not that repo's code; plan the change to bugflow.
- New features and policy changes (what auto-merges, what the fixer may do) are requests: recommend investigate and
  say what Dan would need to decide.

## Review

- The runner targets macOS's bash 3.2 and Python 3.9 with no packages: no `mapfile`, no associative arrays, no
  Python 3.10+ features (`match`, `X | Y` types).
- Strings shared between the workflows, the runner and SKILL.md (`MARK`, `FIX_READY`, `ADDRESSED`,
  `STILL_FINDINGS`, `SUMMARY` in `runner/bugflow.py`) must change together everywhere.
- The reusable workflows are called at `@v1`: a change to their inputs, secrets, permissions or required config is
  breaking for callers and needs the `breaking` label and a changelog entry. `templates/` must match the workflows.
- User-visible changes get a changelog entry, as a new file in `changelog/unreleased/` (never an edit to
  CHANGELOG.md's Unreleased list: see that folder's README), and a README update; the CLI usage in `bin/bugflow`'s
  header stays in sync with the commands.
- `runner/test_run.sh` must stay isolated (temporary `BUGFLOW_HOME`, stand-in `claude`, fake keychain item).

## Ship

- A changelog entry is a new file in `changelog/unreleased/`, never an edit to CHANGELOG.md's Unreleased list (the
  Release workflow moves the files there after the merge), so the two don't conflict. A conflict in CHANGELOG.md
  itself means both sides edited an entry already there: keep both edits.

## Risk

High risk, beyond security and data loss: anything that changes what the fixer may do unattended (its permissions,
allowed tools, what it pushes, merges or closes), what the review rates or merges, the risk check itself, where config
is read from (it must stay origin/main), the launchd job, the keychain token, and anything every other bugflow repo
runs (the runner, the skills, the reusable workflows, the templates).

## Fix

- Never run `bin/bugflow install`, `uninstall`, `register`, `unregister`, `run` or `labels` against the real setup,
  and never touch launchd, the keychain, `~/.claude/bugflow` or `~/Applications`. Test the runner only through
  `runner/test_run.sh` and the unit tests; `bin/bugflow config`, `check` and `status` (read-only) are fine.
- A changelog entry is a new file in `changelog/unreleased/`, not an edit to CHANGELOG.md (see that folder's README).
- Never run `menubar/build.sh --install` (it replaces Dan's running app); `swift test --package-path menubar` is enough.
- Never create, move or push tags (`v1` moves only by Dan's hand), and never edit the main checkout: the running
  fixer is that checkout's `bin/bugflow`.
- **To try it** says which command to run from the PR's worktree (with a temporary `BUGFLOW_HOME` if it writes state),
  or for the menubar, `menubar/build.sh` and the `--snapshot` check.
- Screenshots: for the menubar, `menubar/build.sh` (never `--install`), then
  `menubar/build/Bugflow.app/Contents/MacOS/BugflowBar --snapshot <tmp dir>`, which draws its PNGs. A change to the
  runner, a prompt or a workflow has nothing on screen: show its effect in the PR as the command's output (from
  `runner/test_run.sh`, or `bin/bugflow` with a temporary `BUGFLOW_HOME`), or for a prompt, the changed lines as
  `runner/bugflow.py render` fills them in.

## Privacy

Reports here are filed by Dan and may quote other repos' issues, PRs or logs: don't copy names, bug report text or log
lines from other repos into code, tests or commit messages.
