**The menubar keeps a quiet project for 72 hours after a merge or its registration.** A project with nothing listed
was left out once the fixer hadn't run in it for 72 hours, so one just set up, whose fixer had never run, left the menu
as soon as its setup PRs merged. Now a PR merged into it (anyone's) or its `bugflow register` keeps it there for 72
hours too. `bugflow status --json` says when each repo's latest PR merged in the last three days (`last_merged`) and
when it was registered (`registered`): `bugflow register` now leaves a `registered` file in the repo's state
directory, and a repo registered before that counts from when its state directory was made.
