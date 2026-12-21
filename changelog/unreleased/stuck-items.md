**A fixer that fixes its PR's description or screenshots has that checked before it pushes.** A finding from the
fixer's own review about the PR's description or screenshots isn't fixed by a commit, so no new review ran after the
fixer fixed it, and the review posted at the head still said "merge after fixes". That red "Claude review" status
kept the owner from merging, and a 👍 didn't help either. Now step 4b has the fixer review the same commit again after
such a fix (`bugflow self-review <worktree> <head>`; any review of a commit that has one already is the same), and
never push straight after a review whose findings it fixed. That re-review closes a finding about the description or
screenshots once the PR has it right; every other finding stands, whatever the PR's text now says. Its summary is
marked `<!-- bugflow-rereviewed -->`, so the fix waits for the owner's 👍 even when it's low risk with nothing on
screen: the fixer writes the PR's text, so its word there doesn't merge a fix by itself.
