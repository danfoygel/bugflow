**The optimizer's issues reach the fixer in apps with a bug repository of their own.** It files its proposals in the
code repo, labeled `bugflow-optimize`, but without `code_issues` the code repo's issues weren't reports there: never
triaged, never fixed. `code_issues` now defaults to `{"label": "bugflow-optimize"}` in such an app while the optimizer
is on, so its issues are a second source like an audit's, triaged by the code repo's `claude-triage.yml` (add it if
the repo hasn't one) and fixed once approved; `"code_issues": false` turns that off. The optimizer puts the label on
once, not twice, when it's the report label too.
