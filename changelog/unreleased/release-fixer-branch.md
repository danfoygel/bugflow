**Close-outs can delete a merged fix's local branch again.** The fixer's worktree kept its last session's branch
checked out until the next session reset it, so a close-out in between couldn't delete the branch (git refuses while a
worktree has it out), and local fix branches piled up. Now the runner detaches the worktree at the same commit as soon
as a review, fix or housekeeping session (and its local review) is done, leaving its files and build folders as they
are, unless it has uncommitted work or was stopped for an update. The fixer skill's step 1 also deletes the fix
branches left behind so far: those whose PR merged or closed, that no worktree has out and that have nothing that
isn't on GitHub.
