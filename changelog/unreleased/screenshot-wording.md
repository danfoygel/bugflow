**The fixer no longer skips screenshots for want of sample data.** The fixer skill's wording on screenshots said both
to write your own way in to a screen and that missing data or an unreachable state was a reason to hold the PR with
`needs-screenshots`, which a lighter model could read as permission to skip them. Now it always writes a
`BUGFLOW-SHOT` way in first, holds the PR only when the simulator truly can't get past (a device, account or
entitlement, or a build or launch failure), and shot-only code no longer counts as a sign a small run is too big.
