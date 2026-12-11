**A cost marker hidden inside another no longer survives, and a missing triage or review fails.** The triage and
review workflows take any `bugflow-cost` marker out of what Claude wrote before posting it with their own, but in one
pass, so a marker inside a marker (taking out the inner one leaves the outer one whole) got through and was counted.
They now repeat until none is left. A triage or review whose Claude step finishes without writing its comment now
fails the job instead of passing quietly; for triage, that also keeps the labels from changing with nothing said. The
triage prompt says "write" where it said "post", as Claude can no longer post.
