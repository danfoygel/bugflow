**The fixer's next review hears what it did about the last one's findings.** A fixer that dealt with a finding without a
new commit left its PR stuck. It might have updated the PR's description and screenshots, or shown that the finding
didn't apply. It pushed anyway, and the review posted at the head still said "merge after fixes". That red "Claude
review" status kept the owner from merging, and a 👍 didn't help either. On one PR, the next round's reviewer raised the
same finding again because the fixer's reason was only on the issue, so it read as having "no reply". Now `bugflow
self-review <worktree> <since> -` takes the fixer's answer to each finding on stdin (or from a file) and gives it to the
next reviewer as a claim to check, never as evidence. An answer closes a finding about the PR's description or
screenshots once the PR has it right. It closes a code finding only when the reviewer reads code that shows the finding
doesn't apply, never on the fixer's word, the PR's description or what the reviewer can't read (git history, a device
run), and the summary lists each one on a **Closed on an answer:** line. A fix whose reviews the fixer's answers
reached, or that had a commit reviewed again without changing it, waits for the owner's 👍, even when it's low risk with
nothing on screen, and so does the rest of its branch, amended or not: the runner marks its posted summary so, rather
than trusting the reviewer to list what it closed. Any other finding stays, with the fixer's answer beside it, for the
owner, and answers reach at most two rounds' reviews (`self-review` drops them after that, and says so). `<since>` can
be the head itself, so a round where the fixer changed no code reviews the same commit again. Step 4b no longer pushes
straight after a review whose findings the fixer fixed or answered. Within its two rounds, the next review clears them
first.
