**A review round brings main in when main has changed the PR's files.** A fix PR whose branch was cut before a
sibling fix merged could pass verify on its own, show no conflict, merge, and leave main failing: the sibling had
changed something the PR's own test relied on. A round of step 1b (review feedback, failing checks, screenshots) now
merges `origin/main` into the branch whenever main has commits touching files the PR changes, and verifies the merge
before pushing, fixing a failure from the combination as it would a conflict.
