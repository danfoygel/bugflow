**A finished fix no longer waits for GitHub's GraphQL limit.** The fixer comments, labels, closes issues and opens PRs
over REST, whose limit is hardly used, where it used to sleep until the GraphQL one reset. And when the review right
after a session can't go ahead, a later check still takes the fixer's own review, rather than paying for a second one. Run
`bugflow update` on the Mac.
