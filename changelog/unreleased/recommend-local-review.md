**Setup recommends reviewing the fixer's PRs on the Mac.** `bugflow-setup` left `review.local` off unless the owner asked
for it; now it recommends it, and `templates/bugflow.json` sets it, since a round of findings takes minutes inside the
fixer's session instead of a wait for GitHub Actions. Repos already set up keep what their `bugflow.json` says, and one
that doesn't set it still has its reviews in Actions.
