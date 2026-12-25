**The menubar shows each project's last 30 days beside its name.** A sparkline of its activity (issues opened, PRs
opened and agent runs a day), the issues opened (across the bug repository and the code repo, when it has both), the PRs
opened, and how long bugflow's agents ran and what they cost, on GitHub and on this Mac; the tooltip breaks them down.
The GitHub side is the new `bugflow stats`, kept in each repo's `stats.cache` and asked for at most every 10 minutes,
then only for what changed. Run `bugflow update` on the Mac.
