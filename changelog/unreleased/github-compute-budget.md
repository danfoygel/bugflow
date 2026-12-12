**Triage and review can run on the Mac, so a private repository's runs stop using its Actions minutes.** In a private
repository each job is billed by the minute, rounded up, and most of triage's and review's jobs run a few seconds, so
a busy bug repository used up a month's included minutes in days. With the repository variable `BUGFLOW_RUNS_ON` set
to a self-hosted runner's label, every triage and review job of that repository runs on that runner instead of
GitHub's. A public repository ignores it, since anyone can open an issue there. The README's "Running the workflows
on your Mac" says how to set the runner up, in a macOS account of its own.

**Claude in triage and review reaches only the job's own files.** Triage's Read, Glob, Grep and Write had no path
limit, and its `git -C code grep` and `git show` let a session run a command (`--open-files-in-pager`) or write any
file (`--output`). On GitHub's runners the machine is thrown away after each job, but on the Mac it isn't, so a bug
report that talked Claude into it could change what later jobs run. Read, Glob and Grep now reach only the job's
checkout (and review's temp folder), writes only triage's answer files and review's temp folder, `git grep` is gone
(Grep does the search) and git's `--output` is refused. Review's `base64 -w0`, which older macOS doesn't take, is now
`base64 | tr -d '\n'`.
