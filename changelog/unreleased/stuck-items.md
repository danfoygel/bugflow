**The fixer's next review hears what it did about the last one's findings.** A fixer that dealt with a finding without
a new commit left its PR stuck. It might have updated the PR's description and screenshots, or shown that the finding
didn't apply. It pushed anyway, and the review posted at the head still said "merge after fixes". That red "Claude
review" status kept the owner from merging, and a 👍 didn't help either. On one PR, the next round's reviewer raised
the same finding again because the fixer's reason was only on the issue, so it read as having "no reply". Now
`bugflow self-review <worktree> <since> -` takes the fixer's answer to each finding on stdin (or from a file) and
gives it to the next reviewer, which checks each answer against the code and the PR's text: it closes a finding the
answer settles, and keeps one it doesn't, saying why. `<since>` can be the head itself, so a round where the fixer
changed no code reviews the same commit again. Step 4b no longer pushes straight after a review whose findings the
fixer fixed or answered. Within its two rounds, the next review clears them first.
