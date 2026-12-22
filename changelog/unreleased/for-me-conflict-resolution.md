**The menubar says to run shipit when your own PR conflicts with main.** bugflow merges main only into the fixer's
PRs, so a conflict on one of your own PRs stays yours, but its line said only "Conflicts with main", which read as
something the fixer would get to. It now says "Conflicts with main: run shipit in its session", ahead of anything else
the PR waits on (its review findings, say). That line is cut off when it's long, so its tooltip now shows all of it.
