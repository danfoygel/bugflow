**Triage and review use far fewer GitHub Actions minutes in a private repository.** GitHub bills each job there by
the minute, rounded up, and most of triage's and review's jobs ran a few seconds only to decide there was nothing to
do, so a busy bug repository used up a month's included minutes in days. Triage is now one job an event instead of
a gate job plus a job for its work. An approval (a 👍 or `/approve`) starts no run: the runner on the Mac finds it
at its next check, labels the issue `approved` and `recommend-fix` and says so on it ("👍 Approved"), and the fixer
starts it at the check after; only the fixer acts on an approval, and only while the Mac is awake. With the
repository variable `BUGFLOW_REVIEW_LOCAL` set to match `review.local`, the Review workflow skips its `where` job,
and a push to the fixer's PR starts no job when its review is the Mac's. Without `bug_label`, the triage template's
`labeled` event can go, since no label triages an issue then. The README's "GitHub Actions minutes" has the details.
