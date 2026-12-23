**The fixer starts sooner after an approval or any change on GitHub.** An approved plan used to wait for two checks:
one, up to five minutes later, to label the issue `approved`, and the next, a minute after that, to start the fix.
Now the check that labels it reads the jobs again and starts the fix itself. The fixer also checks every two minutes
when it has nothing to do, not every five. And every minute, `bugflow run --wake` asks GitHub whether any registered
repo's issues or PRs changed (a comment, a 👍 approval among them, a label, a push, a review, a merge; not a 👍
reaction on a PR, which the scheduled checks find), and checks those repos right away.
That's one conditional request per repo (`bugflow.py watch`, with the ETags kept in BUGFLOW_HOME's `watch`), and
GitHub's "not modified" answer when nothing changed counts against no rate limit. So a 👍 approving a plan now starts
its fix within a minute or so while the Mac is awake.
