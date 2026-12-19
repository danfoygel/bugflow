**A fix whose session ended while its review was still going is resumed instead of dropped.** The fixer starts its
self-review in the background and is told it's notified when the review ends. A fixer that had nothing else to do
ended its turn to wait, but in a headless run that ends the session, and Claude Code stopped the reviewer with it. The
fix sat committed on the Mac, never pushed, and its issue said only that the run "ended before it finished
(success)". The fixer's instructions now tell it never to end its turn while anything of its own is going in the
background, and to wait in the foreground instead. As a backstop, when a fix or review session still ends with a
subagent or a background command going, the runner resumes it once, in the same log, on what's left of its budget, to
do that work again in the foreground and finish. It does so only while the issue still wants it: not a fix whose PR
already opened, nor a review whose PR closed. A fix that stops short now says how on its issue and in `check.log`, for
example "its session ended while the bugflow-reviewer subagent was still going" or "out of budget", in place of the
result's raw kind. It names only what was stopped, never the description the model wrote for it.
