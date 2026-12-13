**The runner keeps working when GitHub's GraphQL rate limit runs out.** Every fixer and review session on the account
spends the same hourly GraphQL budget (`gh issue` and `gh pr` go through it), and in a busy stretch it ran out: the
runner then couldn't label approved issues `fixing`, couldn't review their PRs, and its checks failed every five
minutes until the hour reset. Its checks now read issues and PRs over REST (`gh api`), which has a budget of its own
the sessions hardly touch: the `approved`, `fixing`, `pr-open` and `needs-device` lists, each issue's comments and
labels, and each fix PR's state, in the checks, the reviews and `bin/bugflow`. When GitHub says a limit is used up,
the runner asks GitHub when it resets (`gh api rate_limit`) and asks nothing more through that API until then; what
needs it (an open PR's review or merge, the approvals search, fixes GitHub closed at their merge) waits, said once in
check.log, while the rest of the check goes on. The `fixing` label goes on over REST too, is tried again a few seconds
later if GitHub refuses it, and then at each check while the fix runs.
