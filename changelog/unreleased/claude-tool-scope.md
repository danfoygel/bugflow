**Claude in Triage and Review reaches only the job's own files.** Anyone can write a bug report (through BugFiler,
say) or a PR, and either can try to talk Claude into reading the runner's files or writing elsewhere; the job holds
the Claude and GitHub tokens. Read, Glob, Grep and Write had no path limit. Read, Glob and Grep now reach only the
checkout (and, in review, the job's temp folder), and Write only triage's answer files (`triage-*`) or review's temp
folder. `git grep` is gone from both (its `--open-files-in-pager` runs any command: Grep does the search), git's
`--output` (writes any file) is refused, and so is `git diff`: given a path outside the repo it turns into
`git diff --no-index` by itself and prints any file. Review reads its diffs with `git diff-tree`, which takes only
commits.

A triage run that wrote no comment because Claude Code refused Claude's write now fails, rather than only warning,
so tool rules that stop matching its answer files show as a red run, not as triage going quiet in every repo.
