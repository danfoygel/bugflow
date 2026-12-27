**Device data is pulled with main's scripts.** The fixer ran the repo's device scripts from the Mac's own checkout, which
can be far behind main, so a pull could fail on an option the old script didn't have. It now runs them from a temporary
worktree at `origin/main`, removed when it's done, and leaves the checkout as it is. Run `bugflow update` on the Mac.
