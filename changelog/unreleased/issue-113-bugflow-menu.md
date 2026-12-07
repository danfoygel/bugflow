**A fix GitHub closed at the merge waits for the devices too.** When a fix's bug reports are in a separate repo, the
fixer wrote "Fixes owner/bugs#N" in its PRs, so GitHub closed the issue the moment the PR merged. The close-out only
looks at open issues, so none ran: no "✅ Fixed" comment, `pr-open` left on, and the menubar, which took the fix's
merge commit from that comment, stopped listing the fix even while a device still lacked it. Now the menubar falls
back to the PR in the issue's "Fix ready" comment, for an issue GitHub closed as completed within two minutes of its
PR's merge; the runner closes out such an issue from the last 30 days that the fixer hasn't commented on since (the
check and the "✅ Fixed" comment, without closing it again; if the check fails, a note and the labels off, but it stays
closed for you to decide); and the fixer never writes a closing keyword before an issue reference, in any repo.
Close-outs in one run can share one check of main; a failure is set aside for a fix only when re-running it shows it
fails just before the fix merged or passes at the fix's merge, and a "✅ Fixed" names each one. Fixer sessions can no
longer run `gh issue reopen`.
