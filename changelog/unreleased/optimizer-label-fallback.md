**An optimizer proposal isn't lost when the code repo lacks its report label.** The optimizer now adds the code repo's
report label to the issues it files, and `gh issue create` fails outright when a label isn't in the repo (`bugflow
labels` never ran there), which dropped the proposal with only a "couldn't post" in `check.log`. It's now filed again
with `bugflow-optimize` alone, as before the report label, and `check.log` says it was filed without the label and to
add it (or run `bugflow labels`) to have it triaged.
