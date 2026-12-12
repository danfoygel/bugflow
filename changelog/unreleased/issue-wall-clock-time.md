**Menubar: each row shows how long its runs took beside what they cost.** The figure under a report's or a PR's strip
now reads "$19.10 · 1h 12m": the time of its Claude runs on GitHub and its fixer runs on this Mac, added up (each Mac
run's time awake, start to end), and the tooltip gives each step's time beside its cost. The triage, review and risk
workflows end their comments with a second hidden marker, `bugflow-time` (the step, its seconds and the run), from
the run's `duration_ms`; the cost marker is unchanged, so a bugflow from before this still reads it. Runs on GitHub from
before the marker add no time.
