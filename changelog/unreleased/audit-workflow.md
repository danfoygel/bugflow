**A nightly audit any private code repo can turn on.** `audit.yml` is a reusable workflow, called from a code repo on
a schedule ([`templates/audit.yml`](templates/audit.yml)): each night main has moved, Claude reads the whole repo for
security, functionality and performance problems and files each new one as an issue labeled `audit` plus `security`,
`bug` or `performance`, most severe first and at most `max-new` a run. Claude only reads and writes a findings file
(no shell, no token that can write), and a later job checks the findings and files them. Each issue carries an
audit-id, so a finding that's open or was closed as not planned is never filed again, and one closed as completed
that's back is filed as a regression. The caller's `checks` run first in a job with no secrets, and Claude reads their
output. The app-specific guidance goes in a new optional `## Audit` section of `bugflow.md`. When the code repo's
issues are bug reports (it holds them, or `code_issues` beside a bug repository), each new issue starts a triage, and a
👍 on its plan sends it to the fixer. It runs only in a private repo, checking before it audits and again before it
files.
