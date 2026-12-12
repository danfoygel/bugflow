**A comment BugFiler posts for an app's reporter is theirs, not the owner's.** BugFiler, the in-app bug reporter, posts
in-app replies and reports added to an existing issue with the app's token, which is the owner's, so bugflow read them
as the owner's: an in-app reply woke triage, and one starting with 👍 or containing `/approve` approved the plan,
though its words are whoever typed a name in the app. Each such comment ends with a hidden `bugfiler-from` line naming
that person, and bugflow now takes one with that line as the reporter's, never the owner's or the fixer's, whatever
else it says: the Triage workflow's gate leaves it out as it does anyone else's comment (no approval, no triage of its
own), and triage's prompt reads it as the named person's words, data like the report. The Review workflow takes no
`/review` from one, and the runner (`by_owner`) and the fixer's instructions leave it out of the owner's 👍, notes and
"commented since the last commit", and out of the fixer's and the review's own comments, so the fixer's
`claude-desktop` marker typed in the app doesn't pass for the fixer. The owner approves on GitHub as before.
