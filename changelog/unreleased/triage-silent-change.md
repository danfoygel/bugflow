**A triage with nothing to say passes again; only a silent change fails.** Since the last change, a triage whose
Claude step finished without writing a comment failed the job, but any owner comment that isn't an approval starts a
triage, and a "thanks" needs no answer: a red run and a failure email for nothing. It now fails only when Claude wrote
a recommendation, size or title but no comment, which would change the labels or title with nothing said; with
nothing written, it's a warning, as before. Each run starts by clearing all of Claude's files, not only the comment,
so a leftover can't count as this run's. `runner/test_workflows.py` runs the cost-marker strip and the triage's
posting step from the workflows' own text.
