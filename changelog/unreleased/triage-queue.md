**A triage waiting its turn is no longer cancelled by something else on the issue.** While one triage ran and another
waited, a 👍, the fixer's comment or a label could cancel the waiting one, and that comment went unanswered. Now every one
waits its turn. A few comments in a row are a run each, where the ones in the middle used to be dropped.
**Take the `concurrency:` block (its `group:` and `cancel-in-progress:` lines too) out of your copies of
`templates/triage.yml`**: `.github/workflows/triage.yml` in the bug repository and `claude-triage.yml` in the code repo,
whichever you have. Until you do, triage works as before, and a waiting one can still be cancelled.
