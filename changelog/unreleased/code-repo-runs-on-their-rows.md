**A fixer run on one of the code repo's own issues shows on that issue's row.** The menu matched runs going now to
rows by bug-repo issue number, so a run on a code repo issue (`<app>#N` in runs.log) got a card of its own above the
repos while its row had no Watch button or "Fixer: …" line, and that row's red steps still counted in "N for you". Now
runs and rows are matched by the ref the status names them by (`#N` or `<app>#N`, a grouped fix's others included):
the code repo's #9 and the bug repo's #9 are told apart, and bug-repo issues show as before.
