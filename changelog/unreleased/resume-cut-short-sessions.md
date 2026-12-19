**A fix whose session ended while its review was still going is resumed instead of dropped.** The fixer starts its
self-review in the background and is told it's notified when the review ends. A fixer that had nothing else to do
ended its turn to wait, but in a headless run that ends the session, and Claude Code stopped the reviewer with it. The
fix sat committed on the Mac, never pushed, and its issue said only that the run "ended before it finished
(success)". Now when a fix or review session ends with a subagent or a background command still going, the runner
resumes it once, in the same log, on what's left of its budget, to do that work again in the foreground and finish. A
fix whose issue no longer wants it (its PR already opened) isn't resumed. And a fix that stops short says how on its
issue and in `check.log`, such as "its session ended while the bugflow-reviewer subagent (…) was still going", or
"out of budget", in place of the result's raw kind.
