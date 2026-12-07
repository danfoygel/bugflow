**A fix GitHub closed at the merge waits for the devices too.** When a fix's bug reports are in a separate repo, the
fixer wrote "Fixes owner/bugs#N" in its PRs, so GitHub closed the issue the moment the PR merged. The close-out only
looks at open issues, so none ran: no "✅ Fixed" comment, `pr-open` left on, and the menubar, which took the fix's
merge commit from that comment, stopped listing the fix even while a device still lacked it. Now the menubar falls
back to the PR in the issue's "Fix ready" comment; the runner closes out a closed `pr-open` issue that GitHub closed
as completed within two minutes of its PR's merge, in the last 30 days, and that has no "✅ Fixed" comment (the check and comment, without closing it again; reopened if the
check fails); and the fixer never writes a closing keyword before an issue reference, in any repo. Close-outs in one
run check main once between them.
