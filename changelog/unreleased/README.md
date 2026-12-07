# Unreleased changelog entries

Each change's CHANGELOG entry goes here, as a file of its own, never in CHANGELOG.md itself: every branch that
inserted its entry at the top of `## Unreleased` conflicted with every other branch doing the same, and GitHub's merge
doesn't honor `merge=union`.

- One file per change, named for it (`menu-tooltips.md`, say: the branch's name without `claude/` does), holding the
  entry exactly as it should read in CHANGELOG.md: a paragraph or a few, starting with a bold summary, wrapped at 120.
  No headings or HTML comments (they'd move where the next entries go), and a plain file, not a symlink: the fold
  refuses those and folds nothing until they're fixed.
- To change an entry before it merges, edit its file. Once it's in CHANGELOG.md, edit it there.
- After a merge, once main's tests pass, the Release workflow moves every file here into CHANGELOG.md's `## Unreleased`,
  newest first by when each merged, and deletes them (`python3 .github/changelog.py fold` does the same by hand). This
  README stays.
