**Your own PR's findings are a Claude session's while its Auto-fix is on.** The menubar showed "Review findings for
you" in red on every one of your own PRs with findings, even one whose Claude Code session had Auto-fix on and was
already addressing them. bugflow now reads the desktop app's session files on this Mac and, for a PR bound to a session
with Auto-fix on (not archived, touched in the last week, its last turn not waiting for you, the app running), shows
its findings, failing checks and conflicts as the session's: yellow, "Its Claude session's Auto-fix addresses the
review's findings", its tooltip "left to its Claude session" rather than to bugflow, left out of "N for you", and in `bugflow status` under "Waiting on a Claude session's Auto-fix".
Findings or failing checks the session hasn't been active since, 30 minutes after they came, are yours again, and so
are conflicts once it's been idle for a day (GitHub doesn't say when they came); a PR with any of these left to you
is yours in `bugflow status` too, as the menubar counts it. What's still yours now says what to do: "Review findings to fix", with
why when a session is bound ("its Claude session is waiting for you", "seems idle").
