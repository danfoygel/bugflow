**A fix whose review was stopped before it finished is resumed instead of dropped.** The fixer starts its self-review
in the background and is told it's notified when the review ends. When the fixer ends its turn to wait, `claude -p`
waits for the review and then gives the fixer another turn, but only for so long. A review that ran about ten minutes
past the fixer's turn was stopped, the session ended, and the fix sat committed on the Mac, never pushed. Its issue
said only that the run "ended before it finished (success)". Now when a fix or review session ends with a subagent or
a background command stopped this way, the runner resumes it once, in the same log, on what's left of its budget, to
do that work again in the foreground and finish. It does so only while the issue still wants it: not a fix whose PR
already opened, nor a review whose PR closed. A fix that stops short now says how on its issue and in `check.log`, for
example "its session ended while the bugflow-reviewer subagent was still going" or "out of budget", in place of the
result's raw kind. It names only what was stopped, never the description the model wrote for it.
