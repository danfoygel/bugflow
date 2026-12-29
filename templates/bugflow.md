# AppName's notes for bugflow

bugflow (github.com/danfoygel/bugflow) triages bug reports, fixes approved ones and reviews PRs. Each `##` section
below goes into one of its prompts, read from main; `.github/bugflow.json` has the values. CLAUDE.md stays the source
for how the app works: these notes only say what each step should look at. Keep them short.

## About

One to three sentences: what the app is, who uses it, how bug reports get filed, and who writes and merges the PRs.

## Triage

- What a report's body holds, if the app files them (its table, its log).
- Which docs to read for which kind of report, beyond `code/CLAUDE.md`.
- Reports that are requests rather than bugs, and what to say about them.
- What data would settle a report, and where `code/CLAUDE.md` says to get it (with a Devices section below, triage
  hands reports that need device data to the fixer instead).

## Review

- Which design docs to read for which parts.
- The hazards a reviewer should check, beyond CLAUDE.md's.
- Conventions a change must follow (tests, generated files, help text).

## Risk

Where a mistake would hurt most in this app, for the risk check to read closely: the stored formats, the parts that
guard a rule, the parts that run unattended, named by path. A correct change there is still low risk.

Sensitive areas, which always wait for you even when the change looks right: list them here, or delete this line. A
change there is rated "sensitive area", not high, unless it has a real problem. Keep the list short.

## Fix

- Anything the fixer must or must not do beyond CLAUDE.md: devices it mustn't touch, slow builds to run in the
  background, what the "Fix ready" comment's **To try it** should say.
- How to run the app from a worktree and screenshot it for the PR (a simulator and its device, a dev server and
  browser, a snapshot command), before and after, which sample data to show, and where to add to it when it doesn't
  cover a case. Best is a quick way to open any screen with sample
  data, past sign-in and onboarding (a debug-only launch argument, a preview, a story), so a fix doesn't have to
  write its own.

## Devices

Optional: how the fixer on the Mac reads the app's devices, for reports whose answer is on one (which app or record it
was, what a phone stored or logged). With it, triage hands such a report to the fixer (`needs-device`), which pulls
the data, comments what it found, and has triage plan from that; without it, triage only says what to pull. Which
devices there are, the commands that copy their data and read it, where the copies go and when to delete them, and
what the fixer must never do to a device (install, launch, anything needing the owner's hands).

## Ship

Optional, for the `shipit` skill (`/bugflow:shipit`): how to resolve this repo's usual merge conflicts (a version to
bump past main's, a numbered list to renumber) and anything a commit needs beyond CLAUDE.md.

## Audit

Optional, for the audit (`templates/audit.yml`, a private code repo only): what the app is for and what's worst for
it (the failures that matter most), the areas to go through, what to skip (retired or vendored code), what isn't a
bug here (a platform's limits), what each severity means for this app, and what must never go into an issue.

## Privacy

Only for a public code repo: what from a bug report must never appear in it (names, usage, device ids, locations,
screenshots, quotes, log lines).
