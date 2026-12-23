**bugflow's own `swift test` check runs only when `menubar/` changes.** It was a plain string in `verify` and
`checks_after_merge`, so fixers left it to the session, and a close-out ran it after every merge. It's now a command
with an `if` of `^menubar/` and a note on reading its test count: `bugflow verify` runs it itself when `menubar/`
changes and skips it otherwise, and the after-merge check narrows the same way.
