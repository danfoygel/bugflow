# Changelog

## 0.1.1

`bugflow config` and `register` check origin/main's config when the checkout's working tree has none (a main
checkout that hasn't pulled yet).

## 0.1.0

Extracted from ScreenThyme: the triage and review workflows as reusable workflows, the launchd fixer as `bin/bugflow`
(any number of repos, one run at a time each), the fixer's instructions and a setup guide as a Claude Code plugin,
and each repo's details in `.github/bugflow.json` and `.github/bugflow.md`. Comment headings, labels and the
`<!-- claude-desktop -->` marker are unchanged, so issues and PRs already in flight carry on.
