**The fixer's close-out closes an issue with a command gh has.** The skill told it to close a fixed issue with
`gh issue close … --body-file <file>`, but `gh issue close` only takes `--comment`, so every close-out's first close
failed and the fixer worked around it its own way. One worked around it by taking `pr-open` and `approved` off, as for
a fix it won't close, then putting them back: in between, the menubar showed the merged fix as waiting for approval
again. The close-out now posts its "✅ Fixed" comment with `gh issue comment --body-file`, then closes the issue with
`gh issue close --reason completed`. A command of the close that fails is retried, never a reason to take the labels
off.
