**The optimizer's proposals for bugflow get bugflow's bug label, so triage plans them.** A proposal another repo's
optimizer filed in bugflow's repo was labeled `bugflow-optimize` alone: the label that makes it a bug report there was
only ever added in the repo's own code repo. Without it triage never planned the issue, the runner never looked for
an approval on it, and the fixer never took it. It now gets bugflow's own report label, read from bugflow's main
`.github/bugflow.json` once a run (the runner's checkout may have no `.github`); when that can't be read, it's filed
as before and the optimizer's report says to add the label.
