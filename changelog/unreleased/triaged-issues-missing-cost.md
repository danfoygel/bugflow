**The menubar counts triage's cost.** A report's cost at the right of its row was only its fixer runs on this Mac, so
one that had only been triaged showed none, though triage runs Claude too, in GitHub Actions. The triage workflow now
reads each run's cost from the action's execution file and adds it to the end of the comment the run posted, as a
hidden `bugflow-triage-cost` marker naming the run (the comment shows as edited). `bugflow status --json` sums the
markers on github-actions' comments, each run once (anyone else's don't count), as each report's `triage`, and the
menubar adds that to the total, first in the tooltip as "Triage (on GitHub)". It costs no extra GitHub queries: the
status already reads the comments. Triage runs from before this aren't counted. Callers get it at `@v1` once it moves.
