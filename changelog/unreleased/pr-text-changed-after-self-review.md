**A fix whose PR text changed after the fixer's own review gets a fresh review instead of stalling.** When the fixer
updated a PR's description or screenshots after its last self-review (for that review's own findings, say), the runner
still posted that review, findings and all. A review with findings that the fixer had already weighed went to the
owner ("Review still has findings … Left to Dan"), and the owner's 👍 couldn't merge it, because the latest review
didn't look good. Now, before posting the fixer's own review, the runner compares the PR's title and description with
what that review read. If they've changed, it reviews the push itself with the current text, and holds the fix for the
owner's 👍, the same as a re-review after the fixer edits the text. The fixer's skill also says to edit the PR text
before its last review, never after.
