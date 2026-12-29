---
name: bugflow-setup
description: Set up bugflow (Claude triage of bug reports, an approved-bug fixer on this Mac, Claude PR review with risk-rated auto-merge) for a code repo, or check an existing setup. Use when the owner asks to "set up bugflow", "add the bug workflow", "triage/fix/review bugs like ScreenThyme" or "onboard <repo> to bugflow".
---

# Set up bugflow for a repo

bugflow has three parts, and a repo can take any of them (and a code repo, a scheduled audit: step 8):

| Part | Runs | Needs |
|---|---|---|
| Triage | GitHub Actions in the bug repository (`OWNER/<app>-bugs`, private), or in the code repo when its own issues are the bug reports | `.github/workflows/triage.yml` there (`claude-triage.yml` in the code repo), secret `CLAUDE_CODE_OAUTH_TOKEN` (+ `CODE_REPO_TOKEN` if the code repo is private and separate) |
| Fixer | this Mac, `bin/bugflow run` from launchd, a minute after a check that had work and two after one that didn't, and within a minute of a change to the repo's issues or PRs | the repo registered with `bugflow register`, `gh` logged in as the owner, Claude's token in the keychain |
| Review | GitHub Actions in the code repo | `.github/workflows/claude-review.yml`, secret `CLAUDE_CODE_OAUTH_TOKEN` |

All three read the code repo's `.github/bugflow.json` (values) and `.github/bugflow.md` (notes for each prompt).
bugflow's own checkout is `BUGFLOW` below: find it with `readlink -f "$(command -v bugflow)"` (two levels up), or
`~/Dev/bugflow`; if there's none, `gh repo clone danfoygel/bugflow ~/Dev/bugflow`.

Work in the code repo's checkout. Ask the owner only what the repo can't tell you; say what you'll create before
creating repositories, and leave every token to them.

## 1. Learn the repo
Read its CLAUDE.md (or README), the build and test setup, and `gh repo view --json nameWithOwner,visibility,owner`.
Ask the owner where bug reports should live: a private repository of their own (the default, and the only way to keep
reports private when the code is public), or the code repo's own issues. For the code repo, look at its open issues
(`gh issue list --limit 30`). If the app files reports there with BugFiler (`mode: .shared(label:)`), use that label
(`from-app`) as `bug_label`, so every report from the app is triaged, ideas and questions included. Otherwise, if the
issues hold more than bugs, suggest a `bug_label` (its existing `bug` label, say).
Note: the build command, the unit tests, anything slow, devices or services the fixer must never touch, and the
paths where a mistake would be a security, data or privacy problem (auth, storage formats, sync, migrations,
deletion, workflows, entitlements or permissions).

## 2. Write the config
Copy `BUGFLOW/templates/bugflow.json` and `BUGFLOW/templates/bugflow.md` to the repo's `.github/` and fill them in:
- `bugflow.json`: `app`, `code_repo`, `bugs_repo` (its own repository; leave it out when the bugs are the code repo's
  issues), `bug_label` (BugFiler's shared label when the app files reports; otherwise only if some issues aren't bug reports), `owner` (GitHub login),
  `owner_name` (what the prompts call them), `public` (the code repo's visibility), `verify` (every command a fix
  must pass, in order: a string, or `{"run": …, "if": "<regex>", "parallel": true, "note": …}` for one that runs only
  when the change touches a path matching `if`, or alongside the rest, such as unit tests beside the app's build;
  an iOS app's `generic/platform=iOS Simulator` build takes `ARCHS=arm64`, or it compiles x86_64 too;
  `bugflow verify <dir>` runs them, and is how the fixer checks a fix), `checks_after_merge` (the tests to rerun on main),
  `fixer.large`, `fixer.small` and `fixer.housekeeping` (each a `model`, `effort` and `budget_usd`; the template's
  defaults suit most repos), and `optimize` (the optimizer, which files `bugflow-optimize` issues for what would make
  the fixer faster, cheaper or better, once 10 fixes have merged and a day has passed since its last go; `false` turns
  it off: see the README's "The optimizer").
- `bugflow.md`: keep it short, and point at CLAUDE.md rather than repeating it. `Risk` is all the risk check goes on
  beyond security, data and privacy in general: name the app's sensitive parts (its stored formats, auth, the code that
  guards a rule or runs unattended) by path, as places to read closely: a sound change there is still low. Only its
  "Sensitive areas" list waits for the owner even when it's right (rated "sensitive area", not high), so keep that short
  (an older `bugflow.md` calls the list "always high": reword it). `Fix` says how to run the app from a worktree and screenshot it (every
  fix PR that changes the screen must show it in before and after screenshots, or it's blocked), with which sample data. If the app can't reach its screens there with sample
  data (a simulator that stops at sign-in or onboarding, say), offer to add a debug-only way in (a launch argument that
  opens a named screen with sample data) and name it in `Fix`: without one, each fix works out its own, which costs
  minutes of builds every time. Have it give a sign once the screen is up (a file it writes in its data container, a
  line it logs) and say in `Fix` how to wait on it, so a screenshot waits for the screen rather than a fixed `sleep`. `Privacy` only matters for a public
  code repo. `Ship` is optional: notes for the `shipit` skill (`/bugflow:shipit`, which finishes a session's change:
  merge main, run `verify`, commit, push, open the PR), such as how to resolve the repo's usual merge conflicts.
Check it: `BUGFLOW/bin/bugflow config <checkout>`.

## 3. The bug repository
If `bugs_repo` doesn't exist, ask, then `gh repo create <bugs_repo> --private --description "Bug reports for <app>"`.
Labels in both repos: `BUGFLOW/bin/bugflow labels <checkout>`.
Copy `BUGFLOW/templates/triage.yml` to the bug repository's `.github/workflows/triage.yml` with `code-repo` set
(through a temporary clone in the scratchpad, or `gh api -X PUT repos/<bugs_repo>/contents/.github/workflows/triage.yml`).
Without `bug_label`, take `labeled` out of its issue types (the template's comment says why).
With a bug repository, copy it to the code repo's `.github/workflows/claude-triage.yml` too, without the `code-repo`
line, and commit it with step 7's PR: the optimizer's issues there (`bugflow-optimize`) are reports by default, and
this triages them (unless `"code_issues": false` or `"optimize": false`).
Bugs in the code repo: no new repository; copy it to the code repo's `.github/workflows/claude-triage.yml` instead,
without the `code-repo` line, and commit it with step 7's PR. Tell the owner that a 👍 on any bug report (any issue,
without `bug_label`) approves it for the fixer.
Bugs in both (the README's "Bugs in both": a bug repository, plus the code repo's own issues with a label, such as a
weekly audit's): `code_issues` in `bugflow.json` with that label, and the triage workflow in both repos, the code
repo's without `code-repo`. The label must be one only collaborators add: not one an issue template (`labels:`) or a
workflow puts on anyone's issue (check `.github/ISSUE_TEMPLATE/`).
If the app files reports with BugFiler, its README covers the in-app side and its close-notification workflow.

## 4. Review in the code repo
Copy `BUGFLOW/templates/review.yml` to `.github/workflows/claude-review.yml`. If the repo should only merge reviewed
work, suggest a ruleset on main requiring the "Claude review" status (Settings › Rules); don't change rules yourself.
With the fixer (step 6), recommend `review.local` `true` in `bugflow.json`, as the template has it: the fixer's PRs are
reviewed on this Mac, inside the session that wrote the fix, so a round of findings takes minutes rather than a wait
for Actions and a new session (the README's "Local review of the fixer's PRs"). If you ask the owner, make it the
recommended option, for a public repo too. Say that the owner's own PRs are still reviewed in Actions, so the workflow
is needed either way, and that local reviews are posted, and low-risk fixes merged, through the owner's GitHub account.
Set it `false` if they'd rather have every review in Actions. For a private code repo, set the repository
variable to match, so the Review workflow needn't run a job to read it (README, "GitHub Actions minutes"):
`gh variable set BUGFLOW_REVIEW_LOCAL --body <true or false> -R <code_repo>`.

## 5. The secrets (the owner's step)
Tell the owner to run, in a terminal:
```bash
claude setup-token
gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo <bugs_repo>
gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo <code_repo>
```
(once when the bugs are in the code repo) and, for a private code repo with a separate bug repository, a
fine-grained token with read access to its contents as `CODE_REPO_TOKEN` in the bug repository. Check with
`gh secret list --repo …` (names only).

## 6. The fixer on this Mac
- `BUGFLOW/bin/bugflow register <checkout>` (the main checkout, not a worktree).
- If `launchctl print gui/$(id -u)/bugflow.runner` finds nothing: the owner stores Claude's token for headless runs
  (`claude setup-token`, then `security add-generic-password -U -a "$USER" -s bugflow-claude -w`), and you run
  `BUGFLOW/bin/bugflow install`.
- `BUGFLOW/bin/bugflow check <checkout>` should end "nothing to do" (or list real work).
- For an iOS app, offer the app updates (README, "Apps on the family's devices"): `bugflow devices` for the devices
  (the owner names each, with its groups; names and UDIDs stay in that local file, never in the repo), then
  `bugflow apps add <checkout> --to <devices> --test "<the unit tests>"`. Skip it if the owner doesn't want it.

## 7. Commit and check
Commit the config and the review workflow (and the triage workflow, for bugs in the code repo) on a branch and open a
PR (its own review is the first test: it runs without app notes until the config reaches main). Once merged, file a
test issue in the bug repository: triage should comment within a few minutes, and a 👍 reply should be labeled
`approved` by the fixer's next check (within a minute or so, while this Mac is awake), which then starts the fix. Close the test issue (and its PR) when done. For bugs in the code repo,
the test issue goes there (with `bug_label`, if set), once the PR is merged: triage reads the config from main.

## 8. The audit (optional)
Offer it for a private code repo: each week main has moved, Claude reads the whole repo for security, functionality
and performance problems and files each new one as an issue labeled `audit` (README, "The audit"). A public repo only
if the owner chooses it once told its issues, logs and summaries would be public (`allow-public: true`): it fits code
whose weaknesses are public anyway, such as one with a published security review; give it a `## Privacy` section.
When you ask, say it runs weekly, and only when main has moved (the template's `cron`, on Mondays). For a
public repo, recommend no audit unless its weaknesses are public anyway, and give the reason for this repo ("its issues
would show any weakness before it's fixed"), not that bugflow recommends the audit for private repos.
- Copy `BUGFLOW/templates/audit.yml` to the code repo's `.github/workflows/audit.yml`. Fill in `checks` with what an
  Ubuntu runner can run at main without secrets (unit tests, a type check, `npm audit`; installs with scripts off),
  with `node-version` or `python-version` if they need one, and `skip` with retired, vendored or research folders.
  Leave it out when nothing builds on Linux (an iOS app's Swift and Xcode, say): Claude then reasons from the code.
- Add a `## Audit` section to `.github/bugflow.md`: what the app is for and the failures that matter most, the areas
  to go through, what isn't a bug here (a platform's limits), what each severity means for this app, and what must
  never go into an issue (people's names, device ids).
- To have its issues triaged and fixed: nothing more when the code repo holds the bug reports (each also gets
  `bug_label`); beside a bug repository, `"code_issues": {"label": "audit"}` in `bugflow.json` and `claude-triage.yml`
  in the code repo (step 3).
- Commit them with step 7's PR. Once merged, start it by hand (Actions › Audit › Run workflow) and check the run's
  summary page: its cost, what it filed, and any tool calls it was refused.

## Checking an existing setup
`bugflow config`, `bugflow check` and `bugflow status` for the checkout; `gh workflow list --repo` for both repos;
`gh secret list` for both; `gh label list` for the nine labels in the bug repository (recommend-fix,
recommend-investigate, recommend-close, approved, fixing, pr-open, size-small, size-large, needs-device; and
`bug_label`, if set) and nine in the code repo
(fixer, bugflow-optimize, risk-high, sensitive-area, risk-low, hold, screenshots, needs-screenshots, awaiting-approval), all of them in the code repo when it holds the bugs; `bugflow logs`.
