**The fixer's own review is taken again.** Claude Code now refuses a subagent's Write of a report file, so the
`bugflow-reviewer` subagent couldn't write `summary.md`, and the runner reviewed almost every fixer push a second time.
The reviewer now writes only `comments.json` and gives its summary as its final report, and the runner takes it from
the fixer session's stream (the same check as before: a `bugflow-reviewer` started with step 4b's prompt alone) and
writes `summary.md` itself. A second round's `bugflow self-review` finds the first round's summary the same way, through
the session's log (`BUGFLOW_SESSION_LOG`), and `reviews.log` now says why whenever a commit the fixer prepared a review
of doesn't get its review taken.
