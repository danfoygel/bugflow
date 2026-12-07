**Changelog entries no longer conflict.** Every branch put its entry at the top of CHANGELOG.md's Unreleased list, so
branches made in parallel conflicted there whichever merged first. Each change now adds its entry as a file of its own
in `changelog/unreleased/`, and the Release workflow moves them into CHANGELOG.md, newest first, once main's tests pass
(`.github/changelog.py fold`).
