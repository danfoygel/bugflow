**The runner deletes the local fix branches merged or closed PRs left, after every close-out.** The close-out deletes a
fix's branch as it closes it, but git refuses while the fixer's worktree still has it out, and the step meant to come
back for those ran only in the rare close-out with nothing beside it: close-outs beside other sessions are told to do
their issues and nothing else, so the branches piled up in every checkout. Now, once any close-out session ends,
`bugflow.py sweep-branches` (no Claude) deletes each local `claude/bug-*` branch (`claude/issue-*` in the code repo's
pass), with its `-screenshots` branch, that heads a merged or closed PR and no open one, that no worktree has out, and
whose commits are all on a remote. It asks GitHub (over REST) only about the branches that pass those local checks,
outside the repo's git lock, then deletes them under it, checking each again; `check.log` says how many went. The
fixer's instructions no longer have that step.
