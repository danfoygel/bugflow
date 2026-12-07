**A fold can't drop a changelog entry.** Before it pushes, the Release workflow's fold now checks that every entry it
took out of `changelog/unreleased/` has its text in the new CHANGELOG.md, so a fold that deleted one without writing it
in would push nothing.
