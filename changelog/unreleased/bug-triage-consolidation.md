**Small fixes that go together are one PR, not one each.** A burst of reports about one screen made a fix session,
a PR, a review and risk check, a close-out and often a merge conflict per report, and a 👍 for each one on screen.
Triage now names, on a **Fix with:** line, the open small fixes whose plans change the same screen or files as the
one it's sizing `small`. The runner puts the approved ones triage linked (at most five) into one fix job under the
oldest, `#N: approved, with #M, #K`. The session makes one branch and one PR, with a "Fix ready" on each issue, and
gives back any issue that doesn't fit with a "🧩 Fixed on its own" comment. The PR's review, merge and 👍 jobs are
the lead's alone, and each issue is closed out on its own once the PR merges. A large fix or `broken-main` still
goes alone. Triage also reads the open reports filed in the last day, triaged or not, for duplicates, so two filed a
second apart no longer both get a plan: the newer one is the duplicate. The menubar counts a grouped fix's issues as
taken.
