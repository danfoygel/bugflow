# Changelog

## Unreleased

A macOS menubar app (`menubar/`): open bug reports and PRs across every registered repo, what waits on you with a
link to each, each repo's last run, and while the fixer runs, the issues it's working on and a window that follows
its stream live. `bin/bugflow status --json` gives it the report as data.

## 0.2.2

When an app files reports in the code repo with BugFiler, its shared label (`from-app`) is the default `bug_label`,
so the app's ideas and questions are triaged as well as its bugs (the setup skill and README). Triage answers a
report filed as a question and treats one filed as an idea as a request.

## 0.2.1

The review works in a private code repo: its fetch of main, from a checkout that keeps no credentials, now uses the
job's token.

## 0.2.0

Bug reports can be the code repo's own issues: leave `bugs_repo` out of `bugflow.json` (or set it to `code_repo`) and
call the triage workflow from the code repo, whose `code-repo` input is now optional. `bug_label` (optional, either
layout) makes only the issues with that label bug reports, for triage, approval and `bugflow status`; an issue is
triaged when it's given the label (add `labeled` to the caller's `issues` types, as `templates/triage.yml` now does).
Triage reads the config in a first `gate` job, which also keeps it off comments on PRs. When the issue is in the same
repo, the fixer's PRs say `Bug #N` rather than a closing keyword, and the review doesn't read issues.

## 0.1.1

`bugflow config` and `register` check origin/main's config when the checkout's working tree has none (a main
checkout that hasn't pulled yet).

## 0.1.0

Extracted from ScreenThyme: the triage and review workflows as reusable workflows, the launchd fixer as `bin/bugflow`
(any number of repos, one run at a time each), the fixer's instructions and a setup guide as a Claude Code plugin,
and each repo's details in `.github/bugflow.json` and `.github/bugflow.md`. Comment headings, labels and the
`<!-- claude-desktop -->` marker are unchanged, so issues and PRs already in flight carry on.
