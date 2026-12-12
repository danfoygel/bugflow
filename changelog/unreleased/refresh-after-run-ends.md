**A fix PR no longer shows in the menubar as a row of its own for minutes after the fixer opens it.** When a fixer
run ends, the menubar asks GitHub again. If it was already asking, it dropped that request, and what the earlier one
read could be from mid-run: the new PR, but not yet the `pr-open` label and "Fix ready" comment on its issue. The PR
then showed as one of the owner's own, beside an issue still "being worked on", until the next poll three minutes
later. A run that ends during a refresh now makes it read again once it's done.
