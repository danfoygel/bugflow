**The menubar refreshes in about a second.** A refresh (`bugflow status --json`) took around 40 seconds with five
repos: it made each repo's GitHub reads one after another, ~37 `gh` calls in all, with a `gh pr view` and a reactions
call per PR. Now it asks GraphQL for each list (open issues, open PRs in three parts, closed issues), every repo's at
once over one HTTP/2 connection (curl, with gh's token; gh for whatever curl doesn't get). The closed issues and the
merged PRs their fixes name are kept in `status.cache` in each repo's state directory: between whole reads, once an
hour, only the issues updated since the last refresh are read. And the app updates' status is read alongside, not
after. What the menu shows is unchanged.
