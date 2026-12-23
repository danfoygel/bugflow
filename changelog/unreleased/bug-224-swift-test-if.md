**bugflow's own `swift test` check runs only when `menubar/` changes.** It was a plain string in `verify` and
`checks_after_merge`, so fixers and close-outs decided for themselves whether to run it. It's now a command with an
`if` of `^menubar/` and a note on reading its test count.
