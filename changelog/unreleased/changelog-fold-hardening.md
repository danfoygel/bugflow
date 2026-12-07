**A changelog entry the fold would refuse fails its own PR.** The Test workflow runs `.github/changelog.py check`, so
an entry that is a symlink or holds a heading or an HTML comment is caught before it merges, rather than stopping
every fold after it until it's fixed. And the fold's commit, which is what it pushes, is what gets checked for
changing nothing but CHANGELOG.md and the entries it took out.
