**Triage and review can run on the Mac, so a private repository's runs stop using its Actions minutes.** In a private
repository each job is billed by the minute, rounded up, and most of triage's and review's jobs run a few seconds, so
a busy bug repository used up a month's included minutes in days. With the repository variable `BUGFLOW_RUNS_ON` set
to a self-hosted runner's label, every triage and review job of that repository runs on that runner instead of
GitHub's. A public repository ignores it, since anyone can open an issue there. The README's "Running the workflows
on your Mac" says how to set the runner up, in a macOS account of its own.
