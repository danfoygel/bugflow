**Triage's defaulted questions no longer make it recommend investigate.** A plan whose questions all have defaults is
written for them and approved by a 👍, so it's now `recommend-fix`, not `recommend-investigate` with the menubar
asking the owner to answer them. A question about a fact only the owner knows (what they saw, which build) gets no
default, since one there would be a guess, and still makes triage recommend investigate. If the owner approves
such a plan anyway, the fixer asks again rather than guessing, unless the fix is the same whatever the answer.
