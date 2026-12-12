**Fixer runs lists a code repo issue the run has lined up once, not twice.** With bugflow.json's code_issues, an
approved issue of the code repo (`<name>#N`) the run going now had queued, or had started on, also showed as waiting
for the next check: the menubar matched what the run had taken by bug repo number only. The two rows had the same ID,
so the table drew both as the queued one, and selecting either selected both. It now matches each issue by its ref,
as the runner's reasons name it.
