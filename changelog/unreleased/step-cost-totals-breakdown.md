**Each report's row in the menu shows what its runs cost.** Under the strip, a report's row gives the total of every
fixer run on this Mac that named it (runs.log's figures, a resumed round's own part), and its tooltip breaks that down
by step: fix, review, risk check, address review, close-out and device data, with how many runs each took. A run going
now counts once it ends, a run cut short has no figure to count, an old session that took several reports is split
evenly among them, and triage and approval happen on GitHub, which reports no cost, so they aren't in it. A code
repo's own issues are matched by their `<repo>#N` name; the owner's own PRs have no runs and show no cost.
