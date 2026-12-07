**A step's tooltip says where it stands.** The menubar's step tooltips named each step as if it were done ("Reviewed:
Claude reviews the latest push" while the review was still going). Now the name follows the light: "Reviewed" once
it's done, "Reviewing" while it's under way, "Review, left to bugflow" when it's yellow but only waiting on bugflow
(the fixer's turn, or its next check: "Merge, left to bugflow: The fixer merges main in"), "Review, waiting on you",
"Review, not yet" or "Review, skipped", and the same for every step. The runner marks the steps under way (`going` in
`bugflow status --json`).
