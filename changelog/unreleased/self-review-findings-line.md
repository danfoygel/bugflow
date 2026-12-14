**A fix PR's findings from the fixer's own review say so.** When the summary on a fix PR was the fixer's own review
(`<!-- bugflow-self-review -->`), its findings go to the owner with no round on GitHub, but the status said "Review
findings to fix (the fixer's rounds are done)", as if the fixer had gone through rounds there. It now says "Review
findings to fix (left after the fixer's own review)"; a PR whose rounds on GitHub are spent still says the rounds
are done.
