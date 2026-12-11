**The menubar counts what Claude costs on GitHub.** A row's cost was only a report's fixer runs on this Mac, so one
that had only been triaged showed none, and nothing counted the review and risk check that run on each PR in GitHub
Actions. Each of those three runs (triage, review, risk check) now ends the comment it leaves with what it cost, as
a hidden `bugflow-cost` marker naming the step and the run, read from the action's execution file. Claude no longer
posts its triage or review summary itself: it writes it, and the workflow posts it with the marker, taking out any
marker Claude wrote (`gh issue comment` and `gh pr comment` are gone from its tools), so nothing is ever edited after
it's posted. `bugflow status --json` gives each item's `cloud` costs by step, from the markers on github-actions'
comments (anyone else's don't count, and each step's run counts once): a report's triage plus its fix PR's review
and risk check, a PR's own. It reads no more from GitHub than before: a merged PR's figure is kept in `status.cache`
from when it was last seen open. The menubar adds them to the row's total, a PR's row now has one, and the tooltip
lists each step on GitHub first. Runs from before this aren't counted. Callers get it at `@v1` once it moves.
