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
- What data would settle a report, and where `code/CLAUDE.md` says to get it.

## Review

- Which design docs to read for which parts.
- The hazards a reviewer should check, beyond CLAUDE.md's.
- Conventions a change must follow (tests, generated files, help text).

## Risk

What makes a fix high risk in this app, beyond security, data loss and privacy in general: the stored formats, the
parts that guard a rule, the parts that run unattended.

## Fix

- Anything the fixer must or must not do beyond CLAUDE.md: devices it mustn't touch, slow builds to run in the
  background, what the "Fix ready" comment's **To try it** should say.

## Ship

Optional, for the `shipit` skill (`/bugflow:shipit`): how to resolve this repo's usual merge conflicts (a version to
bump past main's, a numbered list to renumber) and anything a commit needs beyond CLAUDE.md.

## Privacy

Only for a public code repo: what from a bug report must never appear in it (names, usage, device ids, locations,
screenshots, quotes, log lines).
