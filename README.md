# bugflow

Bug reports triaged by Claude, approved ones fixed as pull requests, every pull request reviewed, the low-risk
fixes merged by themselves, and the ones that change what's on screen shown in screenshots and merged on your 👍.
Extracted from ScreenThyme, where it runs.

![bugflow's state machine: a bug report goes from filed to triaged, approved, fixing and PR open, and its fix PR from pushed to reviewed and rated, then needs work, on hold, waiting for your 👍, yours to merge, or merged; each step is marked as yours, GitHub Actions' or the Mac's](docs/state-machine.svg)

Each box is a state, named by its labels; each arrow is a step, coloured by who takes it: you, GitHub Actions in the
cloud, or bugflow's runner on the Mac (✦ where a Claude session does it).

| Part | Where | What |
|---|---|---|
| [`triage.yml`](.github/workflows/triage.yml) | reusable workflow, called from the bug repository (or the code repo) | Claude reads the report and the code, posts a plan, labels `recommend-fix` / `-investigate` / `-close` and sizes it `size-small` / `size-large`, retitling the issue when its title no longer fits (not when it's close enough, or someone with write access renamed it); a 👍 or `/approve` from the owner approves it: the runner on the Mac labels it `approved` and `recommend-fix` at its next check, with no Action run for it (never one in a comment BugFiler posted for an app's reporter, [which is theirs](#the-fixer-on-the-mac)). When the answer is on a device, it [hands the report to the fixer](#device-data) for the data first (`needs-device`) |
| [`review.yml`](.github/workflows/review.yml) | reusable workflow, called from the code repo | Claude reviews each of the owner's PRs and, separately, rates its risk (`risk-low` / `sensitive-area` / `risk-high`, in a comment that says, for a high one, what the impact is, why, and how to verify and mitigate it; sensitive area: no real problem found, but on `bugflow.md`'s sensitive areas list, so it waits for you too); the fixer's PRs are merged by bugflow's runner when low risk, the review looks good and the other checks have passed (never one that changes `.github/` or deletes or skips a test), or, when they change what's on screen, [on your 👍](#screenshots-and-your-); your own never do (or, with `review.local`, the fixer's PRs are [reviewed on the Mac](#local-review-of-the-fixers-prs)) |
| [`audit.yml`](.github/workflows/audit.yml) | reusable workflow, called from a code repo on a schedule (a private one, unless it opts in) | [the audit](#the-audit): each week main has moved, Claude reads the whole code repo and files each new security, functionality or performance problem it finds as an issue (`audit`), a bug report for triage and the fixer when the code repo's issues are reports |
| [`bin/bugflow`](bin/bugflow) | this Mac, from launchd | checks GitHub for work (no tokens spent) and starts Claude headless with the fixer's instructions, a session per job on its tier's model: the ones that write code one at a time per repo, the rest beside them |
| [`fix-approved-bugs`](plugin/skills/fix-approved-bugs/SKILL.md) | the plugin's skill, and the fixer's instructions | close out merged fixes, address reviews, pull device data for triage, implement approved plans in worktrees |
| [`bugflow-setup`](plugin/skills/bugflow-setup/SKILL.md) | the plugin's skill | onboards a repo: config, bug repository, labels, workflows, secrets, the fixer |
| [`shipit`](plugin/skills/shipit/SKILL.md) | the plugin's skill, run by hand | [finishes a session's change](#shipping-a-change-shipit): makes the fix it proposed, merges main, runs `verify`, commits, pushes, opens or updates the PR |
| [`runner/apps.py`](runner/apps.py) | this Mac, from launchd | [app updates](#apps-on-the-familys-devices): each app's new main built once and installed on its devices whenever they're on the network, like App Store updates for development builds; any iOS app, with or without the rest of bugflow |

## A repo's config

Each code repo has two files, read from `main` by every part (a PR can't change its own review or risk rating):

- **`.github/bugflow.json`**: the app's name, `code_repo`, `bugs_repo` (a repository of its own, or left out when the
  bug reports are the code repo's own issues: see below), `bug_label` (optional: only issues with this label are bug
  reports), `code_issues` (with a `bugs_repo`: which of the code repo's own issues are reports too, by default the
  optimizer's, [see below](#bugs-in-both)), `owner` (the GitHub login whose comments count) and `owner_name`, `public`, `verify` (the commands a fix
  must pass: see [verify](#verify)), `checks_after_merge`, `fixer.large` / `fixer.small` / `fixer.housekeeping`, each a `model`, `effort` and
  `budget_usd` (see [the fixer](#the-fixer-on-the-mac)), and `review`: `local` (the fixer's PRs reviewed on the Mac:
  [see below](#local-review-of-the-fixers-prs)) and each of its sessions' `model`, `effort` and `budget_usd` (the
  fixer's own reviewer takes the `model` and `effort`, and spends from the fixer session's budget)
  (`claude-opus-5-5`, `high`, $10), and `optimize`: [the optimizer](#the-optimizer)'s `min_fixes`, `min_hours`,
  `model`, `effort` and `budget_usd` (10, 24, `opus`, `high`, $15), or `false` to turn it off. Start from
  [`templates/bugflow.json`](templates/bugflow.json).
- **`.github/bugflow.md`**: short notes per prompt, under `## About`, `## Triage`, `## Review`, `## Risk`, `## Fix`
  and `## Privacy`, and optionally `## Ship` for [`shipit`](#shipping-a-change-shipit), `## Devices` for
  [device data](#device-data) and `## Audit` for [the audit](#the-audit). The repo's CLAUDE.md stays the source for
  how the app works. Start from [`templates/bugflow.md`](templates/bugflow.md). `Risk` can list the app's sensitive
  areas: a change there always waits for you, rated "sensitive area" when it looks right and high only for a real
  problem (older notes' "always high" is read as that list).

## Bugs in the code repo itself

Bug reports can live in the code repo's own issues instead of a repository of their own: leave `bugs_repo` out of
`bugflow.json` (or set it to `code_repo`) and put the triage workflow in the code repo too, without its `code-repo`
line. Everything else works the same, with these differences:

- `bug_label` picks which issues are reports: only issues with that label are triaged, approved with a 👍 and counted
  by `bugflow status`, and an issue is triaged when it's given the label. When the app files reports with BugFiler
  (`mode: .shared(label:)`), it's that label (`"from-app"`), so every report the app sends is triaged, whether a bug,
  an idea or a question; issues you file by hand are triaged once you add it. Without an app, set it to `"bug"` if
  the issues hold more than bug reports. Without `bug_label`, every issue is a report, and a 👍 from you on any issue
  approves it for the fixer.
- The fixer's PRs name their issue as `Bug #N`, never "Fixes #N": GitHub would close the issue at the merge, before the
  fixer checks main and closes it itself.
- In a public repo the reports are public, so nothing is hidden from the code side; the fixer and the review still
  keep what reporters shared (the `## Privacy` notes) out of the code. Anyone can open an issue there, and each one
  starts a triage on your Claude token: `bug_label` limits that to the issues you (or an issue form) label.
- The review doesn't read the issues a PR mentions: their text is from whoever filed them, and the review can lead to
  an automatic merge.
- No `CODE_REPO_TOKEN`: the workflow's own token reads the code.

## Bugs in both

An app whose reports have a repository of their own can take some of the code repo's own issues as reports too: the
ones [the audit](#the-audit) files, say. `"code_issues": {"label": "audit"}` in `bugflow.json` makes the code repo's issues
with that label reports (`{}`: every issue, in a private code repo only: a public one needs the label, since anyone
can open an issue there), beside the bug repository's. Only collaborators (triage access or more) can label an issue, so
the label is what keeps strangers' issues out of triage and the fixer: never use one an issue template (`labels:`) or
another workflow adds to anyone's issue.

Without `code_issues`, an app with a bug repository of its own takes the optimizer's issues in the code repo as reports
(`{"label": "bugflow-optimize"}`, while [the optimizer](#the-optimizer) is on), so what it files there is triaged and,
once you approve it, fixed like any report. That needs the triage workflow in the code repo, as below; `"code_issues":
false` turns it off, and the code repo's issues aren't reports at all.

- Triage: put the triage workflow in the code repo too, as for [bugs in the code repo](#bugs-in-the-code-repo)
  (`claude-triage.yml`, without `code-repo`). Called from the code repo, it triages only the issues with
  `code_issues`' label; the bug repository's goes on as before. `bugflow labels` creates the reports' labels in both.
- The fixer: each run goes through the bug repository's reports, then the code repo's, each pass as if it were the
  only source (`bugflow sources <checkout>` lists them; `BUGFLOW_SOURCE=code` is the code repo's pass, and its sessions
  inherit it). The code repo's pass is a same-repo setup: its PRs say `Bug #N`, and its issues are named
  `<repo>#N` in the logs, the session names and the status, and get `claude/issue-N-…` branches and `issue-N`
  worktrees, so their numbers never meet the bug repository's `#N` and `bug-N`. What would act on one source's issues
  (`runner/bugflow.py` `jobs`, `check`, `render` and `config` of `bugs_repo`, `bug_label` and the like; `review.py`
  but its self-review) refuses to run unless `BUGFLOW_SOURCE` says which, rather than taking the bug repository's.
- `bugflow status` and the menubar app list both sources' reports together, the code repo's as `<repo>#N`.

## The audit

[`audit.yml`](.github/workflows/audit.yml) has Claude read the whole code repo on a schedule, for security,
functionality and performance problems, and file each new one as an issue there, labeled `audit` plus `security`,
`bug` or `performance`. Only in a private code repo, unless it opts in: the issues list weaknesses with file and line,
so it checks that the repo is private before it audits and again before it files.

- **A public repo** (or an internal one) opts in with `allow-public: true` in the caller, for code whose weaknesses
  are public anyway, such as one that publishes its own security review. Its issues, run logs and summary page are
  then public. Anyone can comment on a public issue, so Claude reads only the issues the audit opened, and only the
  owner's comments on them (not the bot's: triage's can carry what others wrote). It's told the issues are public, to
  keep to `bugflow.md`'s `## Privacy`, and to describe a weakness only as far as fixing it needs. The run keeps no
  session record, shows a refused tool call's name but not its input, and a last job deletes the findings artifact
  once they're filed (it would otherwise hold any finding held back for a secret); a delete that fails, fails the run.
  A repo made public while an audit runs gets nothing filed, and its artifacts are deleted.

- **Setting it up:** [`templates/audit.yml`](templates/audit.yml) in the code repo as `.github/workflows/audit.yml`,
  with the `CLAUDE_CODE_OAUTH_TOKEN` secret the review uses. Keep the file's name once it has run: its last successful
  run is the last audit.
- **When:** each week, on Monday (the template's `cron`: change it for another day, or `17 9 * * *` for nightly), but
  only when main has moved since the last successful run; a failed one doesn't count, so the next one retries. Run it by
  hand (Actions › Audit) to audit anyway, or to retry sooner, with an optional focus.
- **What Claude goes on:** CLAUDE.md, `bugflow.md`'s About, Review and Risk for the hazards, and its `## Audit`: what
  the app is for and what's worst for it, the areas to go through, what to skip, what isn't a bug here, what each
  severity means, and what must never go into an issue. It wins where it differs from the general prompt. Claude also
  gets every earlier audit issue with its comments, and the commits and diff since the last audit.
- **`checks`** (the caller's input): commands, one a line, run at main first, in a job with no secrets, such as the
  tests, a type check and a dependency audit of the parts the runner can build; Claude reads their output, and a
  failure there is a finding, not a reason to stop. `node-version` and `python-version` set up those runtimes. `skip`
  lists paths left out of the audit and its diff; `max-new` caps the issues a run files (10); `model` and `max-turns`
  (`claude-opus-5-5`, 300).
- **Safe with its own output:** Claude reads, and writes only a findings file: no shell, no agents, and no token that
  can write. A later job checks the findings and files them, most severe first, up to `max-new`, holding back any
  that looks like it holds a token (Anthropic, GitHub, AWS, Slack, a private key) and keeping it off the summary page:
  the run's `audit-findings` and `audit-session` artifacts still have it, for 30 and 7 days. A session that runs
  out of turns still has what it wrote by then filed, and its run fails, so the next run audits again.
- **Titles:** `Audit: [<severity>] <title>`.
- **Never twice:** each issue ends with `<!-- audit-id: <slug> -->`, and Claude reuses an earlier issue's slug for the
  same problem. A slug that's open, or closed as not planned or a duplicate, isn't filed again: close an issue as
  *not planned* to silence it for good. One closed as completed whose problem is back is filed again, as a regression.
- **Bug reports:** when the code repo's issues are reports (it holds them, with no `bugs_repo`, and each new issue gets
  `bug_label` too; or `"code_issues": {"label": "audit"}` beside a bug repository), each new issue starts a triage in
  the code repo's `claude-triage.yml`, and a 👍 on its plan sends it to the fixer. Otherwise they're filed for you to
  read, and the run's summary says how to make them reports.
- **Cost:** the run's summary page has what the session cost, its turns and time, and any tool calls it was refused,
  and keeps the session and the findings as artifacts. A run when main hasn't moved is one short job.

## Setting up a repo

In Claude Code: add this repo as a plugin marketplace, install the plugin and ask for the setup:

```bash
claude plugin marketplace add danfoygel/bugflow
claude plugin install bugflow@bugflow
```

Then, in the app's checkout, "set up bugflow for this repo" (the `bugflow-setup` skill walks through it). By hand:

1. `.github/bugflow.json` and `.github/bugflow.md` in the code repo, from `templates/`; `bin/bugflow config <checkout>`
   checks them.
2. A private bug repository (unless the bugs stay in the code repo), and the labels: `bin/bugflow labels <checkout>`.
3. [`templates/triage.yml`](templates/triage.yml) in the bug repository (or in the code repo as
   `.github/workflows/claude-triage.yml`, without `code-repo`), [`templates/review.yml`](templates/review.yml) in the
   code repo as `.github/workflows/claude-review.yml`.
4. Secrets: `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token`) in both; `CODE_REPO_TOKEN` (read access to the code) in
   the bug repository if the code repo is private and a repository of its own.
   For a private repository, [fewer Actions minutes](#github-actions-minutes): the repository variable
   `BUGFLOW_REVIEW_LOCAL` in the code repo, and no `labeled` in a bug repository's triage without `bug_label`.
5. The fixer: `bin/bugflow register <checkout>`, and once per Mac `bin/bugflow install`.
6. Optionally, [the audit](#the-audit) (in a private code repo, or a public one that opts in): [`templates/audit.yml`](templates/audit.yml) as
   `.github/workflows/audit.yml`.

### GitHub Actions minutes

GitHub runs Actions in a public repository for free, but in a private one each job is billed by the minute, rounded
up, against the account's included minutes, so a job that runs five seconds costs a minute. Most of what triage and
review do for an event is that short: deciding there's nothing to do. So they keep it to as few jobs as they can:

- **Triage is one job** an event: its first step says what the event asks for, and the rest do it. Events that ask for
  nothing start no job at all where the workflow's `if:` can tell: the fixer's comments, bugflow's own labels, and
  approvals. Each comment BugFiler posts for an app's reporter is a triage, with what Claude costs for it.
- **An issue's triages take turns.** One runs at a time and the others wait, none cancelled, so a few comments in a row
  are a run each. This is in bugflow's `triage.yml`: a copy of `templates/triage.yml` that still has a `concurrency:`
  block of its own should lose it, as there any event on the issue, a 👍 included, can cancel a waiting triage.
- **Approvals are the Mac's.** A 👍 or `/approve` starts no run: the runner finds it at its next check (an issue you
  commented on in the last 30 days, not yet approved), labels the issue `approved` and `recommend-fix`, and says so
  on it ("👍 Approved"), and reads the jobs again, so the fixer starts on it in that same run. Only the fixer acts on an
  approval, and only while the Mac is awake, so it waits no longer than before. An approval counts once, and only
  for the latest plan: a triage comment posted after your 👍 needs a 👍 of its own, which `bugflow status` and the
  menubar show as still waiting on you.
- **`labeled` only with `bug_label`.** A label given to an issue triages it only when it's `bug_label`, which the
  workflow's `if:` can't read from `bugflow.json`. Without one, take `labeled` out of the bug repository's
  `templates/triage.yml` types: each label an issue is filed with (BugFiler's `bug`, say) would otherwise be a job.
- **`BUGFLOW_REVIEW_LOCAL`**, a repository variable in the code repo, says what `review.local` says (`true` or
  `false`), so the Review workflow needn't run a job to read it: with it set, a push to the fixer's PR (its `fixer`
  label) starts no job, and your own PRs go straight to their review. The one `where` left is for a PR on one of
  the fixer's `claude/bug-<n>-…` or `claude/issue-<n>-…` branches without the label, as it opens, waiting a moment
  for the label: one of yours on a branch named like that is still reviewed. Keep it in step with `bugflow.json`: `true` while `review.local` is off leaves the
  fixer's PRs unreviewed (the menubar shows them waiting for a review).

  ```bash
  gh variable set BUGFLOW_REVIEW_LOCAL --body true -R <owner>/<code repo>
  ```

## Shipping a change: `shipit`

When you've worked out a change with Claude in a session, in any repo with the plugin installed, "ship it" (or
`/bugflow:shipit`) finishes it: it makes the fix the session proposed if it isn't made yet (stopping to ask if that
turns up a trade-off you'd notice), checks the PR (a merged PR's branch is never pushed to: it branches from main and
opens a new PR), merges the latest main and resolves the conflicts, runs `verify` from `bugflow.json` and fixes what
fails, commits only the change's files (hooks apply, never `--no-verify`), pushes, and opens or updates the PR, which
the Review workflow then reviews and rates. Your words can pick the steps ("merge from main and update the PR"), and
it turns on auto-merge only when you say so ("ship it and merge"). There's no install step: an app with
[app updates](#apps-on-the-familys-devices) gets its new main on its devices after the merge.

A repo's own rules go in a `## Ship` section of `.github/bugflow.md` (how to resolve its usual conflicts, what a
commit needs); its `## Fix` notes apply too. It's named `shipit` because Claude Code has a built-in `/ship`, which
hides a skill of that name.

## The fixer on the Mac

```bash
bin/bugflow check                 # what a check finds now, per registered repo
bin/bugflow status [--json]       # the open bug reports and PRs, and what each is waiting for
bin/bugflow stats                 # each repo's last 30 days on GitHub, as data for the menubar app
bin/bugflow run --force <checkout>  # a run even with nothing to do (it should end "Nothing to close or fix.")
bin/bugflow logs                  # the last runs and warnings
bin/bugflow list                  # the registered checkouts
bin/bugflow unregister <checkout> # take a checkout out of the runs
bin/bugflow config <checkout>     # check a repo's config and print what it says
bin/bugflow verify [<dir>]        # run the repo's verify commands in a worktree, as the fixer does
bin/bugflow install | uninstall   # the launchd job, bugflow.runner
bin/bugflow lid [on | pause | off]  # lid closed: sleep only once the sessions are done
bin/bugflow open <checkout> <session>  # a run's session in the Claude desktop app, to read or continue
bin/bugflow wake                       # have launchd's fixer check now (the menubar's refresh)
bin/bugflow pause | resume [fixer]     # stop or restart launchd's runs (the menubar's Pause fixer)
bin/bugflow pause | resume optimizer   # stop or restart the optimizer (the menubar's Pause optimizer)
```

launchd starts `bugflow run --wake` every minute, and it checks GitHub a minute after a check that had new work
(once that work is done) and two minutes after one that didn't, or that found the very jobs the last run had, so a
busy stretch (a fix, its review, the merge) moves along quickly. In between, every minute, it asks GitHub whether any
registered repo's issues or PRs changed since it last asked (a comment, a 👍 approval among them, a label, a push, a
review, a merge; not a 👍 reaction on a PR, which GitHub doesn't count as an update, so the scheduled checks find it),
and checks those repos right away: one conditional request per repo, which GitHub answers with "not modified" when
nothing changed, and that answer counts against no rate limit. So an approval starts its fix within a minute or so,
and a quiet stretch costs almost nothing. Opening the [menubar app](#the-menubar-app)'s menu, or its refresh button, has
the fixer check every repo right away (`bugflow wake`), and a run with fixes going look for new work; jobs the last run
had already still wait for the scheduled check. `bugflow run` on its own checks right away.
Each Claude session runs under `caffeinate -i -s`, so the Mac doesn't idle-sleep while one goes (and, on AC power,
holds off system sleep too): a launchd job in the background isn't activity that keeps it awake. Closing a laptop's
lid still sleeps it, unless it's running closed on power with an external display, or `bugflow lid on` is set.

`bugflow lid on` delays that sleep on a laptop until the Claude sessions going are done, bugflow's and the ones working
in the Claude desktop app. Close the lid on battery and you have a minute to plug it in: it then stays awake until
they're done, and five minutes more for its fans to cool it (macOS wakes a Mac now and then as it sleeps, and one that
went to sleep hot can overheat then), and goes to sleep (unless it has an external display). Not plugged in by then, it
sleeps; unplugged later, it sleeps within a minute. The screen goes off as the lid closes, so the Mac locks as your
settings say (System Settings > Lock Screen). Plugged in later than that, it picks up where it was. It asks for your
password, to install a small root launchd job, `bugflow.lid` (a root-owned copy of [`runner/lid.sh`](runner/lid.sh)),
which sets `pmset disablesleep` while there's a session, and for that long after it, so until then the Mac doesn't sleep
from the Apple menu either, plugged in or not; at 10% battery or less it lets go. So it does when the closed Mac gets
too hot (macOS rates its thermal pressure as trapping heat, or logs a thermal emergency): it sleeps, even partway
through a session (with an external display it's let go, but not put to sleep), and isn't held awake again for ten
minutes; nor is it after an emergency in one of those brief wakes. A desktop session that's open but idle, or waiting
for your answer, doesn't count. `disablesleep` isn't in `pmset`'s manual, nor the file Claude Code keeps a session's
status in (`~/.claude/sessions`) in its docs, so an update of either could change them. `bugflow lid` says whether it's
on and holding, `/var/log/bugflow.lid.log` has each switch, and `bugflow lid pause` stops it until the next `bugflow lid
on`, neither asking for a password, and `bugflow lid off` (or `bugflow uninstall`) removes it. The laptop button at the
top right of the [menubar app](#the-menubar-app) says where it stands and switches it: off, on, on and holding the Mac
awake (green), or its helper needing an update or not running (orange). It pauses rather than removes it, so only the
first click, and one after an update that changes the helper, asks for your password. An update that changes the helper
says to run `bugflow lid on` again.

**With the lid closed, the fixer runs one session at a time**, across all repos, as a closed Mac cools badly (with an
external display too, and with `bugflow lid` on or off). Closing it with several going stops all but one, each at the
end of the tool call it's on, as `bugflow update --interrupt` does; they resume where they were, one after another, or
all at once when you open it. A side job (device data, a local review, a close-out) can't be stopped partway, so one
going finishes, and no other starts beside a session. A fix's own review and risk check still go together, and the
owner notes and the optimizer don't wait for another repo's session. The desktop app's sessions aren't limited.

**Pause fixer** in the [menubar app](#the-menubar-app) (or `bugflow pause fixer`) stops launchd's runs: a session
going finishes, and no other starts, so a run with more jobs lined up leaves them for later: merges of low-risk fixes
and [local reviews](#local-review-of-the-fixers-prs) wait for the resume too. `bugflow run` by hand
still goes. **Resume fixer** (`bugflow resume fixer`) lets the next check go ahead within a minute.

Each run that finds work starts one Claude session per job. The ones that work in a fixer worktree go side by side,
each in a worktree of its own so their changes don't collide: a session for each open PR with review feedback, merge
conflicts or failing checks, then one for each approved issue, oldest first. **At most four of these go at once on the
Mac, across all repos** (one with the lid closed). `FIXERS` in `bin/bugflow` sets that: lower it on a Mac with less than
24 GB of memory, where four Xcode builds with their simulators would swap. Each takes a slot (`$BUGFLOW_HOME/slots`) as it starts and gives it back as it
ends, and a run with work waiting starts the next as soon as a slot frees up. A repo with nothing going gets the next
free slot before a repo that has a fix going already takes another, so one busy repo can't keep the rest waiting. While a
fix goes and a slot is free, the run checks GitHub for new work every two minutes (and on a menubar refresh) and starts it beside the fixes going,
so a new approval no longer waits behind a fix that takes an hour. That stops once the owner notes or a close-out to
retry turn up: those want nothing beside them, so the run leaves the sessions it hasn't started yet, and the next run
does them first, once the fixes going have ended.
**None starts while the Mac's memory is tight**: macOS rates its memory pressure critical, or warning with less than
20% free (`MEMORY_FREE_MIN` in `bin/bugflow`). The run holds them until it eases, and says so in `check.log`. The
menubar's ladybug gets a red dot, and the menu says at its top how many sessions wait, since when, and how the Mac's
memory stands. The sessions already going carry on. With sessions to start and the pressure at warning or critical,
held or not, the run also shuts down the simulators no session is using, its own and other repos', since each holds 3
to 4 GB while booted. Waiting for a slot or for memory, a run still checks GitHub every two minutes and does its 👍s,
merges and labels at once, so those never wait on another repo's fixes.
Running fixes side by side doesn't make merge conflicts more likely: each fix starts from the latest `origin/main`
either way, and the PR before it has almost never merged by then. The rest (they take no slot) start at once, beside
them: a housekeeping session
that closes out every merged or closed fix (it builds and tests main in a worktree of its own,
`.claude/worktrees/bugflow-closeout`), one for each issue that needs [device data](#device-data), and with
`review.local` the review of a push no review has looked at. Those don't wait for a run going either: while a fix
holds the repo for an hour or two, each scheduled check (every two minutes) starts the new ones it finds, so a fix's issue
closes within minutes of its PR's merge. A check that fails in a close-out beside a fix's build and tests decides
nothing (they share the simulators and caches): that issue is left as it is, and the next run closes it out first,
with every other close-out waiting and nothing beside it. Each goes under a claim (`claims/` in the repo's state: on its issue, or the close-out's on
its worktree, one close-out at a time), so no check starts it twice, and no review or fix of the same issue starts
beside it (that job waits for a later run); at most four go at once per repo, besides the close-out.
Each session gets its tier's `model`, `effort` and `budget_usd` from `bugflow.json`'s `fixer`:

| Tier | For | Default |
|---|---|---|
| `housekeeping` | closing out merged fixes | `sonnet`, `low`, $10 |
| `small` | a fix or review of an issue triage labeled `size-small` | `sonnet`, `medium`, $20 |
| `large` | everything else, including issues with no size and device data | `opus`, `high`, $80 (or the older `fixer.model` / `fixer.budget_usd`) |

A small run that finds the fix bigger than sized relabels it `size-large` and stops; the next run takes it as a
large one. A fix session that ends with its issue still `fixing` (out of budget, say) leaves a "Fix stopped" comment
saying how it ended and takes `approved` off, so it waits for the owner instead of retrying at every check. One
exception: a fix or review session whose turn ended with work still going in the background (its self-review's
reviewer, a build), and that work was stopped. `claude -p` waits for such work after the turn ends and gives the
session another turn once it's done, but only for so long (about ten minutes): a review that runs longer is stopped,
the session ends, and nothing is pushed. The runner resumes such a session once, in the same log and on what's left
of its budget, to do that work again in the foreground and finish. It only does so while the issue still wants it:
not a fix whose PR opened meanwhile, nor a review whose PR closed. The comment names only what was stopped ("the
bugflow-reviewer subagent"), never the description the model gave it.

**Small fixes that go together** are one session and one PR. Each PR costs a review, a risk check, a close-out, often
a merge conflict with the next one to touch the same file, and your 👍 when it changes what's on screen, so a burst
of small changes to one screen is cheaper and quicker as one. Triage, when it sizes a plan `small`, names the open
small fixes that change the same screen or files on a **Fix with:** line in its comment. The runner puts the approved
ones triage linked (either way round, at most five) into one fix job under the oldest, the lead: `#141: approved, with
#142, #144`, labeling them all `fixing`. Only approved ones go in, so your 👍 on each still decides; a large fix or
`broken-main` always goes alone. The session makes one branch (named for the lead) and one PR, with a "Fix ready" on
each issue linking it, and takes out any issue that doesn't fit after all (you said to fix it on its own, it needs
your decision, or together they're too big for a small run): that one gets a "🧩 Fixed on its own" comment and goes
back on the list. The PR's reviews, merge and 👍 go by the lead's claim, and once it merges each issue is closed out
on its own. To keep one out, say so on it: triage answers with `**Fix with:** none`. Triage also reads the reports
filed in the last day, which may not have a triage yet, for duplicates: of two the same, the newer is the duplicate.

**A fix that builds on another waits for it.** When a plan needs another open issue's change first (it reads a setting
that one adds, say), triage says so on an **After:** line (`**After:** #N`), and the runner holds the issue, approved or
not, until each one it names has its fix PR merged or is closed out by the fixer as fixed, then fixes it off the main
that has it. When it's the other issue's triage that sees the link (an older issue's triage can't name a newer one), it
writes **Before:** there instead, and the Triage workflow posts a "⏳ Waits for #N" comment on the one that waits, which
holds it the same way (at most three issues a triage, and never one that issue already waits for). The menubar shows a
held issue as waiting for the other. To fix one without waiting, say so on it: triage answers with `**After:** none`. A
later triage that leaves the line out doesn't drop the wait; only `none` does. Issues that wait for each other, or for
one closed without the fixer's fix, are held with a warning in `check.log`.

Sessions start with `--permission-mode auto` in the repo's main checkout, and work in one of the fixer's own
worktrees: `.claude/worktrees/bugflow-fixer` for a repo's first fixer slot, `bugflow-fixer-2` to `bugflow-fixer-4` for
the others, each made the first time two (or three, or four) fixes go at once there. They're kept from run to run, each
fix on a branch of its own (the fixer started by hand uses `bugflow-fixer-hand` beside them, which the runner never
touches). Each slot has its own simulator too, `bugflow-<app>` for the first and `bugflow-<app>-2` and so on for the
others, so fixes side by side never share a screen; the runner shuts each down once it's been idle half an
hour, or at once when a fix is to start under memory pressure. The fixer started by hand uses `bugflow-<app>-hand`,
which the runner never shuts down. A
`verify` command that names a simulator itself (`-destination 'platform=iOS Simulator,name=iPhone 17'`) is shared by
every fix going in that repo: use `generic/platform=iOS Simulator` for builds where you can. Before each session the
runner resets its worktree to a clean, detached `origin/main`, which leaves its git-ignored build folders alone, so a fix's
build only redoes what the fix changed instead of the whole app (a new worktree per fix built from nothing: a couple
of minutes per fix, more on a busy Mac). Once a session (and its local review) is done, the runner detaches the
worktree at the commit it's on, files untouched, so a close-out can delete the merged fix's local branch; not while it
has uncommitted work, or holds a session stopped for an update that's still to resume. Once each close-out ends, the
runner itself deletes the local fix branches a close-out couldn't (with their `-screenshots` branches): only those of
merged or closed PRs, none out in a worktree or with commits that are only on the Mac, and `check.log` says how many. What a stopped session left
there is kept first, for 30 days, under `refs/bugflow-left/`, and `check.log` names it (if it can't be kept, the
worktree isn't reset, and no session starts there until it's clean). Every fix PR that changes what's on screen shows the fix working in screenshots of the app (a
box around the part that changed where it's easy to miss, a before and after where it only shows next to how it was,
and rarely a short video; [required](#screenshots-and-your-)), taken as `bugflow.md`'s `Fix` notes say and kept on a `<fix branch>-screenshots` branch of their own so they
never reach main. `gh` must be logged in as the owner: the fixer's comments post as them, marked `<!-- claude-desktop
-->` so triage ignores them and the checks can tell them apart. BugFiler's comments (an app's in-app replies, and
reports added to an existing issue) post as the owner too, with the app's token, but end with `<!-- bugfiler-from
{"name": …} -->`: they're the words of whoever typed that name in the app, so bugflow takes them as the reporter's,
never the owner's or the fixer's. Each one starts a triage, which reads it as more of the report and, when it changes
the plan, posts the new one (taking `approved` off, as for any changed plan). But a 👍 or `/approve` in one approves
nothing, a `/review` asks for nothing, and it doesn't steer the fixer or hold up a merge. You approve on GitHub as before.

### Screenshots and your 👍

A PR that changes what the app shows must show it: screenshots (or short recordings) from before and after in its
description, from the fixer and from [`shipit`](#shipping-a-change-shipit) alike. The review decides from the code
whether a PR changes the screen, on its summary's **On screen:** line. Whether the description shows it is checked in
code, not by Claude or by a label: two different images or recordings at least, with "before" and "after" in their
labels, file names, a table row, a heading or a line of their own. So no explanation stands in for them. Test data that doesn't cover the case
is no reason either: the fixer and `shipit` add to it.

- **Blocked: needs before/after screenshots:** a fix without them goes back to the fixer once. If it still has none, or
  the fixer says it can't take them (a "⛔ Blocked" comment with what it tried and what would help), the PR is labeled
  `needs-screenshots`, says so in a comment, and stops there: `bugflow status` and the menubar show it as blocked,
  waiting on you. Reply on the PR and the next run takes them as you say; or 👍 it to go ahead without them (a low-risk
  one merges then).
- **Your own PRs** are held to the same: without them the "Claude review" status fails with that same line, whatever the
  review's verdict, with the label and a comment. Add them to the description and comment `/review`.
- **GitHub not answering:** a dropped connection while a local review is being posted is retried. If that doesn't
  help, the runner keeps the rest (the review's status, the risk rating) and posts it at a later check, with no Claude.
- **GitHub's GraphQL limit used up:** every session on your account spends it, and `gh issue` and `gh pr` need it. So
  the fixer comments, labels, closes and opens PRs over REST (`gh api`), and the runner reads a PR to review and posts the
  review's summary that way, so a finished fix doesn't wait for the limit to reset. What's left of the review then
  goes up at a later check, as above.
- **Waiting for you:** once a PR on screen has its screenshots, its review looks good and its checks have passed, the
  runner labels it `awaiting-approval` and comments "👀 Waiting for your 👍" (`bugflow status` and the menubar show
  it as waiting on you). React 👍 to the PR, or comment just 👍, and the runner merges it within minutes; anything
  more in a comment ("👍 but bigger") goes to the fixer instead. After a push (a merge of main, say), comment 👍
  again once it's been reviewed.
- A 👍 counts only after the first review of the PR's latest commit (GitHub's time, not the commit's date), never
  one made while one of the runner's sessions that may have made it was going, for any repo (from their `runs.log`,
  give or take a minute: the fixer posts as you everywhere, so it could have made that one; 👍 again). A session may
  have made it when its log (`runs/*-<session>.jsonl`, its subagents' included) shows a tool call that could post a
  bare 👍 or a 👍 reaction, anywhere, or there's no log to tell (one still going holds it until its log is written a
  minute past it); one that only fixed, reviewed or commented doesn't hold your 👍 back. That catches a session doing it plainly, not one bent on hiding it; and only the runner's
  sessions are logged: a fixer you start by hand, `shipit` or any other Claude session of yours isn't, so only its
  instructions keep it from a 👍. Never on a high-risk or sensitive-area fix either: a 👍 merges only what a low rating would have let
  through anyway. When none of a PR's 👍s counted that way, the runner says so on it ("👍 That didn't count") once no
  such session is going, so you know to give another.
- A review whose summary doesn't say **On screen:** (an older one, or one that left it out) fails closed: the PR
  waits for your 👍 as if it changed the screen. So does one whose review looks good but lists findings, or doesn't
  say **Findings:** None. High-risk and sensitive-area fixes and `hold` (a change to `.github/`, a skipped test, a fix of a
  broken main) stay yours to merge.
**What merges by itself** is a fix that meets all of these: you approved its issue (each of them, in a grouped fix) with
a 👍 or `/approve`, not only the label; its review looks good to merge and lists no findings; it's rated low risk; and
nothing on screen changes and the PR has no screenshots. Its checks must have passed too, with no conflicts, no comment
of yours since its last commit, and none of the holds here (`hold`, a changed `.github/`, a skipped test, a re-review
after the fixer reworded the PR).

### Verify

`bugflow verify [<dir>]` runs `bugflow.json`'s `verify` commands in a worktree (the current directory by default),
and is how the fixer checks each fix. It reads them from `origin/main`, as every part of bugflow reads its config, so
a fix can't change what checks it (never the working tree's: with none on main, it refuses). Each command's output
goes to a log of its own; it prints a line per command as it ends, then the end of each failing one's log, and exits
0 only when every command ran and passed (1: one failed; 2: those it ran passed, but some were left to the session,
below). Its last line counts what passed, was skipped and was left to the session; the fixer quotes it in its PR
comments. After a failure nothing more starts (commands already going finish), a command that runs past 45 minutes is
stopped, and a second `verify` in the same worktree waits for the first, since they'd share its build folder. A
command is a string, or an object:

```json
"verify": [
  { "run": "(cd Kit && swift test)", "parallel": true },
  "xcodegen generate",
  "xcodebuild -project App.xcodeproj -scheme App -destination 'generic/platform=iOS Simulator' -derivedDataPath build ARCHS=arm64 build",
  { "run": "(cd relay && npm ci && npm test)", "if": "^relay/", "note": "the relay's own checks" }
]
```

`parallel` starts it at once, alongside the commands after it (tests beside the app's build); `if` runs it only when
the change touches a path matching that regex (against `origin/main`, including uncommitted and new files, and a
moved file's old path; when git can't tell what changed, it runs); `note` is for the fixer. A string runs as it is,
in order, unless its `# note` says when it applies (`# if the change touched relay/`, `# when menubar/ changes`):
`verify` can't judge that, so it leaves that command to the session, and says so.

A build for `generic/platform=iOS Simulator` compiles every simulator architecture, x86_64 as well as arm64, so on an
Apple silicon Mac `ARCHS=arm64` compiles half as much; the fixer's screenshots run that build in the Mac's own (arm64) simulator.

### Device data

Some reports turn on something only a device holds: which app a vague alert was about, what a phone stored, synced or
logged. Triage runs on GitHub and can't see it, so rather than guess it hands the report to the fixer, which runs on the
Mac next to the devices. It posts **Needs device data** with which device, what to pull and the questions to answer,
labeled `recommend-investigate` and `needs-device`. The fixer's next run pulls the data, comments "📱 Device data" with
the answers, and takes both labels off; losing `recommend-investigate` runs triage again, which plans from the findings.
No session starts while no device can answer: when `devicectl` lists the devices you added with `bugflow devices` and
none of its devices is on the network, the job waits (`check.log`: "no device reachable (waiting)"), labeled
`needs-device`, and goes at the first check that finds one. After a day of that, the runner gives up by itself, with no
session: "📱 Device data not reached", and `device-unreachable` in place of `needs-device`, so you can find those
reports; to retry, swap it back for `needs-device`. When `devicectl` can't say, or lists none of `bugflow devices`' (the
Devices section may get the data some other way), the job goes as before. A device the fixer's session can't reach
(asleep, locked, not trusted) gets "📱 Device data not reached" too, and the issue stays with you: add `needs-device`
again to retry. Triage plans again without the data, and the menubar's device light stays red until you approve or close
the report. Triage asks at most twice per issue.

It's on once the code repo's `.github/bugflow.md` has a `## Devices` section: which devices, the commands that copy
and read their data, where copies go and when to delete them, and what the fixer must never do to a device. The fixer
runs the repo's scripts from a temporary worktree at `origin/main`, so a checkout that's behind doesn't matter. Without
the section, triage only says in its plan what to pull.

### Local review of the fixer's PRs

With `"review": {"local": true}` in `bugflow.json` (on main), the fixer's PRs are reviewed and risk-checked on the Mac
instead of in GitHub Actions. It's recommended for a repo with the fixer, and what the template sets; without the
setting, it's off. The review happens inside the fixer session, before it pushes: once its fix is
committed, it has a reviewer subagent read the change afresh, fixes what it judges real (up to two rounds of fixes,
each reviewed again, so the last review is of the commit it pushes), and only then pushes. As soon as that session ends, the runner posts the review and runs the risk check, in a session of its
own. Before, each round went through GitHub: the Action's review, then up to five minutes until the next check, then
a new session reading the issue, PR and code all over again; then, a separate review session on the Mac and a resume
of the fixer for each round. Now a round is a few minutes inside the session that wrote the fix.

- **The fixer's review** ([SKILL.md](plugin/skills/fix-approved-bugs/SKILL.md)'s step 4b): `bugflow self-review
  <worktree>` prepares the same inputs and the Review workflow's prompt as the runner's review (the PR's text, or the
  branch's commit messages before there's a PR; its diff; earlier findings, and a round's own earlier review) under
  `~/Library/Caches/bugflow/reviews/<repo>/self-<sha>/`, and the fixer starts the `bugflow-reviewer` subagent on it:
  defined by the runner (`--agents`) with only Read, Glob, Grep and Write, on `review`'s model and effort, and told
  nothing but the prompt file, so it judges the change rather than the fixer's account of it. Its cost is the fixer
  session's, so with `review.local` a fix or review session's budget is its tier's plus `review`'s `budget_usd`. The runner posts its answer only for the exact commit it reviewed, as the reviewer wrote it, marked
  `<!-- bugflow-self-review -->`: the fixer has weighed those findings already, so findings left in it go to you, not
  back to the fixer. A finding about the PR's description or screenshots the fixer fixes there, with no commit, and has
  the same commit reviewed again (`bugflow self-review <worktree> <head>`, as is any review of a commit that has one):
  that review closes only such findings. Its summary is marked `<!-- bugflow-rereviewed -->`, as is a re-review after
  the fixer changed the PR's title or description beside a code fix, and any later review built on one, so the fix
  waits for your 👍 even when it's low risk with nothing on screen. It's taken only when the stream of the session that
  pushed shows the `bugflow-reviewer` subagent
  gave that answer (its summary as its final report, which the runner writes to `summary.md` since Claude Code refuses
  a subagent's Write of a report file; `comments.json` exactly as a Write after the Agent call that started it, with a
  successful result), started with step 4b's one-line prompt and nothing more, and `reviews.log` says why when it
  isn't; otherwise the runner reviews the
  push itself. A push a later check picks up rather than the run that pushed it (one paused between the push and its
  review, or when GitHub refused the runner's read) is held to the same: the repo's state folder keeps the log of the
  last session on each issue (`reviews/session-…`). That still trusts the fixer not to change the review's inputs before starting the reviewer, or to
  add lines of its own to its stream (it has Bash, and it has read the bug report), so the merge doesn't rest on the
  review alone: the risk rating that also decides it comes from a session that never sees the fixer's.
- **What the runner runs:** the risk check, and, for a push whose own review it doesn't take (yours, or one from a
  session that stopped short), the review too, side by side, each its own `claude -p` session with the Review
  workflow's prompts ([`runner/prompts/`](runner/prompts)), in a detached checkout of the PR's head under
  `~/Library/Caches/bugflow/reviews/` (outside `~/.claude`, where Claude Code guards writes). Each is `--restricted`: Read, Glob and Grep confined to that checkout
  and its inputs (the PR's text, its diff and the earlier review, prepared as files), Write only to its own answer,
  no Bash, MCP servers, user or project settings or hooks, and symlinks checked out as plain files. Claude posts
  nothing: [`runner/review.py`](runner/review.py) posts the inline comments, the summary, the 🛡 risk comment and its
  label and the "Claude review" status, refusing an answer that looks like it holds a token or key.
- **Through your account:** it posts and merges with `gh`, as you; each of its comments carries
  `<!-- bugflow-review -->`, so the checks and the fixer tell them from your own words. A merge needs a low-risk
  rating with nothing on screen and no findings listed (or [your 👍](#screenshots-and-your-)), "looks good to merge", no `hold` label, no conflicts, no comment from you since the last commit, every check
  on the commit finished and passed, and only the commit that was reviewed. A fix whose checks were still running at
  its review (or one the Review workflow reviewed: it no longer merges) is merged by the runner's next check once
  they've passed (`reviews.log` says so); failing ones go to the fixer. A fix that changes `.github/` or deletes or
  skips a test, or whose branch isn't its issue's (`claude/bug-N-…`, or `claude/issue-N-…` for a code repo issue), or whose issue you never
  approved in a comment, is labeled `hold` for you instead, with a comment saying why.
- **Rounds:** the fixer's own review has its two rounds inside the session; the runner's review's findings go back
  to the fixer session (resumed) up to its two rounds; after that the PR is yours, as before. A
  push the review hasn't seen (yours, or a run that stopped before its review) gets a review at the next check. A
  review that fails twice on the same commit is left to you (`check.log` says so): comment `/review` for the
  Action's. Once a review is posted it stands: a merge that fails afterwards leaves the PR to you, with its status.
- **The Action** skips the fixer's PRs (its `where` job reads `review.local` from main and looks for the `fixer`
  label) but still reviews your own PRs,
  and any PR you comment `/review` on. Nothing reviews the fixer's PRs while the Mac is off, but nothing fixes them
  then either.
  With the repository variable `BUGFLOW_REVIEW_LOCAL` it doesn't run `where` at all ([GitHub Actions
  minutes](#github-actions-minutes)).
- Each review's outcome is in `reviews.log`; the runner's sessions are runs of their own (tiers `risk`, and `review`
  when it reviews) in `runs.log`, shown in the menubar app's Fixer runs as rows of their own, though they can't be
  opened in the desktop app. The fixer's reviewer is part of the fixer's run.

### The optimizer

Every so often the fixer looks back at itself. Once at least `min_fixes` of its PRs (label `fixer`, either source's)
have merged since the optimizer last ran, and at least `min_hours` have passed (10 and 24 by default: `optimize` in
`bugflow.json`), the run that finds it due ends with one more session: on `optimize`'s model and budget (`opus`,
`high`, $15), it reads the repo's sessions since its last go and proposes issues, labeled `bugflow-optimize`, for what
would make the fixer faster, cheaper or better, each in the repo whose change it is. In the code repo: a `CLAUDE.md` or
`bugflow.md` note that would save every fix the same exploration, a `verify` command to skip with an `if` or run
`parallel`, a flaky test, a tier that doesn't fit the fixes it gets, review findings a note or a test would catch before
the push. In bugflow's own repo (`danfoygel/bugflow`): what only the runner, its prompts or the fixer's skill could
change, and every repo would gain from, such as a prompt that sends every session down the same dead end, or a step
the runner could do once instead of each session doing it. Each issue says what it found, in which sessions and at
what cost, the change, and what it would save; at most three a go in each repo, none that's open or was closed in the
last 60 days, and nothing from the bug reports themselves (numbers only: in a public repo the issues are public).
bugflow's repo is public, so its issues don't name the app, its repos or its files either, nor cite an issue or PR by
number (there a `#12` would link to bugflow's own). An issue in the code repo also gets the label that makes it a
bug report there (`code_issues`' label, `bugflow-optimize` itself by default, or `bug_label` when the reports are
the code repo's own issues), so triage
plans it like any report and your 👍 sends it to the fixer; nothing is fixed until you approve it (if the repo hasn't
that label, the issue is filed without it and `check.log` says so: `bugflow labels` makes it). An issue in bugflow's
repo from another repo's optimizer gets bugflow's own report label, read from bugflow's main `.github/bugflow.json`;
when that can't be read, it's filed with `bugflow-optimize` alone, `check.log` says so, and it waits for you to add
the label. With a bug repository of its own and `"code_issues": false`, the code repo's issues aren't reports at
all, so its optimizer issues wait for you.

The session reads text reporters wrote (it's in the streams), so it's read-only, like the local review's sessions:
Read, Glob and Grep, confined to its inputs, the streams, main in the fixer's worktree (reset first) and this
bugflow checkout's `bin`, `runner` and `plugin`, and Write only
to its proposals; no Bash and no GitHub (`--permission-mode dontAsk`: anything else is refused, never asked). The runner
fetches what it needs from GitHub first (the issues filed so far in both repos, and the fixes merged since, with their
review summaries) and files its proposals once it ends, as you, through `gh`: an `issue-<n>.md` a new issue in the code
repo (its first line the title, after "Optimizer: "), a `comment-<N>.md` a comment on its open
`bugflow-optimize` issue N, and
`bugflow-issue-<n>.md` and `bugflow-comment-<N>.md` the same in bugflow's repo (creating the label in a repo that hasn't
it). It refuses a proposal that holds a token or key, an email address or a path on this Mac, or repeats the title of an
issue that's open or was closed in the last 60 days, one for bugflow's repo that names the app or its repos (by a name
alone too, unless it's an ordinary word like `bugs` or `support`) or has a `#N`, and files no more than three issues in
each repo (one count when the code repo is bugflow's); `check.log` says what it filed and what it refused.

It's part of the fixer's runs rather than a schedule of its own, so it goes whenever the Mac is awake, however long
it slept: launchd's every-minute wake checks it at the end of each run, in the run's lock (never beside one of the
repo's fixer sessions, and only once a run's fixes are done; paused with the fixer). **Pause optimizer** in the
menubar (or `bugflow pause optimizer`) stops it alone, in every run, by hand too, while the fixes go on: one going
finishes, and the first run after **Resume optimizer** (`bugflow resume optimizer`) starts it if it's due. The check costs nothing until
the hours are up, then a GitHub query at most hourly until enough fixes have merged. Before its first go it counts
from a week before its first check (`optimize.since`), so the fixes add up from there however slowly they come.
It starts from a digest of the sessions (`runner/bugflow.py digest`: each session's job, cost, minutes, tokens, tools,
its slowest and failed calls and repeated commands, how it ended; those that didn't succeed and the costliest 60 in
full, all in the totals) and reads their streams where the digest points; the digests are kept 30 days in
`~/Library/Caches/bugflow/optimize/` (`BUGFLOW_OPTIMIZE_DIR`). It's in `runs.log` and the menubar's Fixer runs as tier
`optimize`. A go that couldn't log in, or that `bugflow update --interrupt` stopped, isn't counted and files nothing:
the next due check starts another, as does one whose fixer's worktree isn't clean.

**Watching a run:** each run's stream is written to `runs/<time>-<session>.jsonl` as it happens, so
`tail -f` follows it, and the prompt it started with to `runs/<time>-<session>.prompt.txt`; the menubar app below
shows both readably.

**Claude's login:** a long-lived token in the keychain, item `bugflow-claude` (or `BUGFLOW_KEYCHAIN_ITEM` when you ran
`bin/bugflow install`). To make or renew it, in Terminal (not inside a Claude session):

```bash
claude setup-token
security add-generic-password -U -a "$USER" -s bugflow-claude -w
```

The second command asks for the token twice. A run that can't log in posts a macOS notification, and until a session gets
an answer from Claude again the menubar's ladybug has a red dot and the menu says at its top since when the fixer has been
stopped (`login.failed` in `~/.claude/bugflow`). With no token under that name, sessions use the Mac's own `claude` login,
which ends on a set date and stops them all: the menu says so in orange, with no dot, until there's one (`token.missing`).

**Your own Claude Code settings** (`~/.claude/settings.json`) don't apply to the fixer's sessions or the optimizer's:
they load only the repo's (`--setting-sources project,local`: `.claude/settings.json` and `.claude/settings.local.json`
in the checkout), so a hook meant for sessions you're at, such as a Stop hook that waits for you, never holds one up.
Your plugins, `env`, permission rules and `~/.claude/CLAUDE.md` stay out too: what the fixer needs of them goes in the
repo's own settings or CLAUDE.md. So do your `autoMode` rules, which have no such place: Claude Code doesn't read them
from a repo's settings, so the fixer runs on auto mode's defaults.

**Notifications** (a run that can't log in; the app updates below) come from bugflow's notifier, a small app that
`bin/bugflow install` builds from [`notifier/`](notifier) as `~/.claude/bugflow/Notifier.app` (it needs Swift: Xcode
or `xcode-select --install`). It shows up as **Bugflow** in System Settings › Notifications. Install posts a first
notification so macOS asks, while you're there, whether it may post; a question left unanswered counts as no, and
then it's off until you turn it on there. A click on one of its notifications opens what it's about: the README's login steps, an app's build log, or
`apps.log`. Without it they go through `osascript`, whose notifications come from Script Editor, so clicking one
opens Script Editor's Open dialog.

**State** lives in `~/.claude/bugflow` (`BUGFLOW_HOME`): `repos`, and per repo `<owner>--<name>/` with `runs.log`,
`runs/<time>-<session>.jsonl` and `.prompt.txt` (one each per session), `resume` and `resume-<n>` (a session
`bugflow update --interrupt` stopped, in fixer slot 1 or `<n>`, which the next run resumes there), `optimize.last`, `optimize.since` and
`optimize.checked` (when [the optimizer](#the-optimizer) last started, where its count starts before its first go, and
when it last counted the merged fixes), `check.log`, `run.lock` (with `queue`:
the sessions the run going now still has lined up, each taken off as it starts) and `claims/` (a folder per job going,
`<source>-<issue>`, with its process's pid and its sessions); with
`review.local`, `reviews.log` and `reviews/` (each commit's done or failed mark); each review's inputs and answers are
in `~/Library/Caches/bugflow/reviews/` (`BUGFLOW_REVIEW_DIR`), kept 30 days.

## Apps on the family's devices

Development builds don't update by themselves the way App Store apps do, and the devices that need them (the kids'
phones) are rarely around when the change is made. bugflow's app updates fill that gap for any iOS app on this Mac,
whether or not the rest of bugflow is set up for it: each app's main, built once per commit, goes to its devices
whenever they're on the same network as the Mac. Together with the fixer, a bug filed from a phone comes back to that
phone fixed, with no one at the Mac.

```bash
bin/bugflow devices                                     # the devices, and which are on the network; paired ones not listed
bin/bugflow devices add sam 00008130-0001… kids         # name, UDID, groups (comma-separated)
bin/bugflow apps add ~/Dev/MyApp --to all --test "cd Core && swift test"
bin/bugflow apps release all --app ~/Dev/MyApp          # once: start updating devices that have no install from here
bin/bugflow apps                                        # each app's devices: current, update, waiting, held or - (not there), and why
bin/bugflow apps status --json --contains <commit>…     # the same as data, each device saying which of those commits it has
bin/bugflow apps install [<devices>…] [--launch]        # from an app's worktree: this branch's build, by hand
bin/bugflow apps hold sam | release sam                 # keep the updates off a device, or give it back
bin/bugflow apps release sam --install --app ~/Dev/MyApp # override the hold: main on it now (Install now, in the app)
bin/bugflow apps name sam "Sam's App" --app ~/Dev/MyApp  # the name under its icon on sam, from its next install
bin/bugflow apps name sam --clear --app ~/Dev/MyApp     # its own name again; `apps name` alone lists them
bin/bugflow apps add ~/Dev/MyApp --mac MyAppMac         # its Mac app too, on this Mac: the device `mac`
bin/bugflow devices add pixel adb:39121FDJH0 parents     # an Android device: adb: and its serial number
bin/bugflow apps add ~/Dev/MyApp --to dan,pixel --android android # its Android app too: the Gradle project in android/
bin/bugflow apps add ~/Dev/MyApp --server relay          # its server too: `npm run deploy` in relay/ when main changes it
bin/bugflow pause | resume installs                     # stop or restart the updates (the menubar's Pause installs)
bin/bugflow install                                     # the launchd jobs, bugflow.apps among them
```

- **What's built:** `apps add` finds the app's scheme, product and bundle ID with `xcodebuild` (after `xcodegen
  generate` when there's a `project.yml`); `--scheme` picks one when it can't tell, and `--dir ios` says which folder
  the project is in when it isn't the top of the repo (the build goes in that folder's `build/`, so ignore it in git;
  `--test` still runs at the top).
  The updates build in a checkout of their own (`~/.claude/bugflow/<owner>--<name>/checkout`), following origin's default branch, and a commit is built
  only after `--test` passes (any shell command; a project's `verify` usually builds for the Simulator, which this
  doesn't need). Before the test and the build, your own Swift packages (from the GitHub account the repo is in) are
  updated to the newest versions their requirements allow (`apps install` does the same in your worktree): an
  untracked `Package.resolved` and the build folder's package state would otherwise keep a checkout on the versions
  of its first build. Every other package stays where it's pinned, so a third-party release reaches a build only when
  you update it in the repo. A `Package.resolved` the repo commits is its choice and stays whole; when the packages
  can't be resolved (no network), it builds with the versions it had. Each fixer worktree is updated the same way
  before each session. A commit that fails waits for the next one, with one notification. When the repo has the fixer
  here too (`bugflow register`, and `.github/bugflow.json` on main), the failure goes to it straight away: an issue
  in the bug repo labeled `broken-main` (and `bug_label`, if set), already approved and `size-small`, with the end
  of the build log (paths relative to the checkout; none of it when the bug repo is public, where the issue only
  names the whole log's path on the Mac, `broken-<commit>.log`). Triage leaves it alone, the fixer makes main build
  again within minutes (fixing forward, never reverting a PR or weakening a test), and its PR is reviewed and
  risk-rated like any fix, but never merged automatically: no person approved it, so it's labeled `hold` for you.
  One per broken stretch: a later commit that fails while it's open is left to it, and once it's closed nothing more
  is filed until main builds here again (a failure that's the Mac's, not the code's, isn't filed for every commit).
  The notification opens it. Except when it fails on code
  signing: a new app, or a new capability (push, say), needs a provisioning profile, and `xcodebuild` under launchd
  can't reach Xcode's accounts to make one ("No Accounts"). Then the notification says so, and the commit is tried
  again hourly: build it once in Xcode or from Terminal (`xcodebuild … -allowProvisioningUpdates`), which makes the
  profile, and the next try installs it.
- **When it installs:** `bugflow.apps` makes a pass a minute after one that built or installed, and five minutes
  after one that didn't (a failed install included) (`bugflow install`; launchd starts it every minute, and it's its own job, so a long fix
  session doesn't hold it up). A commit that changes nothing in the app (only `.github/`, `.claude/`, git hooks in a
  `githooks/` or `.githooks/` folder, or Markdown at the top of the repo: README, CHANGELOG, CLAUDE.md; or, with `--dir`, only files outside that folder that nothing in it names) isn't built
  or installed: a device whose build is in main's
  history with only such commits since is current, and the menubar counts such a PR as on it already. A file the
  app's `project.yml`, a `Package.swift` or the `.xcodeproj` names outside a comment (a bundled README, a build
  script reading `.github/`) is part of the app after all, and gets the usual build and install. A device
  that's behind gets the build when `devicectl` sees it on the network, **only
  if a developer build of the app is on it already**: like an App Store update, it updates what's there and never
  adds an app. A device without the app, or with the App Store's or TestFlight's copy, is left alone without a word,
  so `--to all` is fine for every app. A pass asks a device on the network what's on it, for all apps at once, if
  some app goes to it and it wasn't asked in the last hour (an install asks it again first); a device no pass has
  looked at yet waits until one has. **It installs only while the device is locked** (`devicectl device info
  lockState`), since an install quits the app under whoever's using it: a device that's unlocked, or doesn't say,
  shows as **waiting for the device to be locked** (`bugflow apps`, and the menubar's App installs) while it's on
  the network, and gets it at the first pass that finds it locked. A device with no passcode never says it's locked,
  so once it's been found unlocked on 3 different days a daily notification says so (days away don't count, and
  after 3 days away the wait starts over); `release --install` (the menubar's **Install now** on a waiting device)
  installs now anyway, as do installs by hand. A device that can't say which build it has shows as **not answering**,
  with why, and `apps.log` says so when it starts: most often a phone that restarted (an iOS update overnight, say)
  and hasn't been unlocked since. Until it's unlocked once, its developer disk image isn't mounted, and it answers
  nothing, locked or not; unlocked once on the Mac's Wi-Fi, it answers until its next restart. The app isn't
  launched. The Mac has to be awake and on the same network.
- **A Mac app, on this Mac:** when a repo also builds a Mac app, `apps add <checkout> --mac <scheme>` has the updates
  keep this Mac's copy on main too (`--mac ""` turns that off). This Mac is then one more of the app's devices, `mac`:
  in `bugflow apps`, the menubar's App installs, `hold`, `release` and `apps install`, but never one of `all`. The copy
  is the one in `/Applications` (or `~/Applications`, when it's only there); like a device's, it's only ever replaced,
  never added, except by `release mac --install`. An App Store copy is left alone. It's held until a first
  `bugflow apps release mac`. The updates replace it **only while none of its windows is on screen** (a menubar app's
  open popover is a window, its icon isn't), or while the Mac is locked; until then it shows as **waiting for its window
  to close**. The new copy is made and its signature checked next to the old one, then the app is asked to quit, as its
  Quit menu does (one that won't, over unsaved changes say, is left alone and tried again next pass), swapped, and
  opened again in the background if it was running. Being in the same place, it stays a login item, and its data isn't
  touched. It has a build of its own, in `build/mac` of the updates' checkout, and a commit that fails there still
  reaches the devices, and the other way round. Every new main that changes any app code replaces it, the iOS app's
  included. `verify` may not build the Mac app, so the fixer of a `broken-main` issue also runs `bugflow apps compile
  <worktree>`, which makes every build the updates make (unsigned, installing nothing). What to build comes from this
  Mac's settings, never from the issue.
- **An Android app, on Android devices:** when a repo with an iOS app also has an Android one, `apps add <checkout>
  --android <folder>` names the folder its Gradle project (`gradlew`) is in, and the Android devices among its `--to` get
  that app while the others get the iOS one (`--android ""` turns that off). An Android device is listed as
  `adb:<serial number>` (`bugflow devices` shows the ones `adb` knows). It's reached over USB, or over Wi-Fi once wireless
  debugging is on and paired with this Mac (`adb pair`), or connected in DeviceSquad while that's running. It shows in `bugflow apps`, the menubar's App installs, `hold`,
  `release` and `apps install` like any other device, and is held until a first `release`. The updates build the debug APK
  (`:<module>:assembleDebug`, with the SDK and JDK in `ANDROID_HOME` and `JAVA_HOME`, Android Studio's or Homebrew's), replace only a
  debuggable build that's there already, and install **only while its screen is off or locked**. Android quits the app as
  it's replaced, and the updates don't open it: an app that should carry on by itself handles `MY_PACKAGE_REPLACED`.
  Android Studio's installs refuse a lower `versionCode` than the one on the phone, so the build number isn't there,
  where they could then never replace a build from here (whose own installs allow a lower one): the build's `versionName` ends in `+bugflow.<commit count>`, and a build
  without that is one from elsewhere. A build signed with another Mac's debug key can't be replaced; nothing is ever
  uninstalled to get around that. It has its own failure marks, so a commit whose Android app doesn't build still reaches
  the other devices, and the other way round, and `bugflow apps compile` builds it too. `apps name` is for iOS only.
- **The app's server:** when the repo also holds the server its app talks to, `apps add <checkout> --server <folder>`
  has the updates deploy it too (`--server ""` turns that off). The folder is an npm package with a `deploy` script (a
  Cloudflare Worker's `wrangler deploy`, say). When its contents on main aren't what was last deployed from here, a pass
  runs `npm ci`, its `test` script if it has one, then `npm run deploy`, in the updates' checkout; so the first pass
  after `--server` deploys it once. It goes before the app's own builds, so the phones don't get an app ahead of its
  server, but a server that fails doesn't keep the app from them. Phones update later than the server, some by days: a
  change to it has to keep working with the app they have. What reaches main in the folder is live within minutes, so
  list the whole folder under the sensitive areas in the repo's `.github/bugflow.md`: a fix there then waits for you
  instead of merging, and deploying, by itself. Only the folder counts: a file elsewhere in the repo that the
  server uses doesn't start a deploy. A failure is tried again hourly, with one notification for each version of the
  folder, and its log is `build-server.log`. The deploy uses this Mac's own login (`wrangler login`) and can't answer a
  question, so do a first deploy, and any secrets, by hand. bugflow doesn't see deploys made elsewhere: while testing a
  branch's server, `bugflow apps hold server --app <checkout>`, then `release server`, after which the next pass
  deploys main again whether it changed or not (so it also has a failed deploy tried again sooner). `bugflow apps` shows
  where it stands; the menubar doesn't.
- **What it won't overwrite:** a device whose last install came from a branch is **held** while that branch is being
  tested: until the branch is in main, its PR merges or closes, the branch is deleted, or `bugflow apps release`. So
  install branch builds with `bugflow apps install` (it refuses a branch behind main, which would undo main's work on
  the device). Also held, whatever it can't account for: a build with uncommitted changes (until `release` or the
  next install: no merge or PR says it's finished); a device with no install from here at all (until its first
  `release`: it may be testing a build from Xcode or another tool); and, once a device has an install from here, a
  build on it the install log doesn't know, from Xcode's Run button say. Builds from here number `CFBundleVersion` by
  commit count, and the log records it, while Xcode's keep the project's (usually 1). A build of main from here is
  never one of those, logged or not: an install `devicectl` gave up on (the connection dropped) can land anyway.
  A branch's build can share a number with main's (a squash-merged one-commit PR's always does), so it goes by what
  could have landed on that device: the installs `devicectl` gave up on since its last install, if any had that number
  (main's only if each was main), else main's unless a branch's install on that device since its last install of main
  had the number. `hold` holds a device by hand.
  `release --install` (the menubar's **Install now** on a held device, in App installs) overrides any hold at once:
  it releases the device and installs the updates' build of main on it now, building it first if need be. It
  refuses a main that didn't build or pass its tests, leaving the hold; a device the install doesn't reach after
  that stays released, and the updates bring it to main when they next see it.
  A device that got the same main while the request waited its turn (pressed twice, say) isn't installed on again. App
  installs shows **Installing…** in place of the button for any install going on a device, whoever started it.
- **A name of its own on one device:** iOS shows an app under its `CFBundleDisplayName`, which is fixed when it's
  signed, and one build goes to every device. So `apps name <device> "<name>"` has each install on that device (the
  updates', `apps install` and `release --install` alike) put on a copy of the build: its `Info.plist`'s
  `CFBundleDisplayName` set, and the outer app signed again by the identity that signed the build (`codesign
  --preserve-metadata=entitlements,requirements,flags`, the same `codesign` that `xcodebuild` signs with under
  launchd). The extensions in `PlugIns/` aren't touched, and their signatures still hold. Everything else is the
  build's, its build number included, so the install log and every check of which build a device has are as
  before. When the copy can't be made or signed, or the device refuses it where the build would do (not when it's
  just not answering), the device gets the build as it is, with a notification: a name is never why a device misses
  an install. A new name shows from the device's next install. `bugflow apps` (and `--json`, and each device's row
  in the menubar's App installs) says what each device shows when it isn't the app's own name, going by the newer of
  what `devicectl` last reported and the last install from here, and the name its next install brings when that
  differs (a name set or cleared since, or a copy that didn't go on): `shown as "Sam's 360"`, `"Lee360" from its
  next install`.
- **Notifications:** at each install; once a day for a device held, or behind and unseen, for 3 days, or found
  unlocked on 3 days while waiting to be locked (only where the app is on the device); and once when a commit doesn't build or pass its tests (or can't be
  signed here).
- **Privacy:** device names and UDIDs live only in `~/.claude/bugflow/devices`, and `apps name`'s names only in the
  app's state folder, never in a repo.

**State**, in `~/.claude/bugflow`: `devices`, `installs.log` (every install from here: time, app, device, branch,
commit, build number, and `update` or `hand`), `apps.log` (the updates' events), `devices.seen`, `devices.apps` (the developer builds on
each device when a pass last looked, and the name each shows), and per app `<owner>--<name>/` with
`app.json`, `checkout/`, `hold-<device>` / `release-<device>`, `display-name-<device>` (`apps name`'s name for
it), `installed-name-<device>` (the name its last install from here shows), `waiting-<device>` (since when, for
which commit of main and on which days the updates have waited for it to be locked), `unanswered-<device>` (since when a device due
main hasn't said which build it has, for which commit of main, and why), `first-<device>` (when a device with no install from
here was first met, for its reminder), `failed-<commit>`, `build.log`, `server-deployed` and `server-failed` (which version of the server's
folder was last deployed, or failed to be, and when), `main-builds` (each build of main: its build
number and commit) and `tried-<device>` (the installs `devicectl` gave up on since the
device's last install, as their `installs.log` lines would have been, until the device shows a build none of them is). Errors from the
launchd job go to `apps-launchd.log`.

## The menubar app

[`menubar/`](menubar) is a macOS menubar app (14 or later) over every registered repo. A repo with nothing listed
is left out once 72 hours have passed since its last fixer run, its last merged PR (anyone's) and its `bugflow register`
(one whose status can't be read, whose app has a device behind or not answering, or that has a Claude session open, shows
either way). Each repo lists its open bug
reports and its own PRs (ones that aren't fixes), newest first, each as a strip of the [state machine](docs/state-machine.svg)'s
steps: triaged, device data, approved, fixed (a PR), reviewed, checks, risk check, screenshots and merged. Device data
is a step only for a report triage asked it for ([above](#device-data)); the rest leave its slot empty. A PR's strip
leaves the first four out; one of the code repo's own issues (`code_issues`) is marked `</>`. **Green** is done, **yellow** is under way, and blinks
(triage reading it, the fixer at work, Claude reviewing or rating the risk, checks running), or left to bugflow, steady (the fixer starting it or a merge at the next check)
or to your own PR's Claude session (below), **red** waits on you (approve, answer triage, close, 👍 the screenshots,
read a high risk or sensitive area rating, merge your own PR or a high-risk, sensitive-area or held fix, findings after two rounds, checks or conflicts the fixer couldn't fix),
and a dashed outline isn't reached yet. Nothing on a PR is red while the fixer or your PR's Claude session
still has work to do on it (the review's findings, your comment, failing checks, conflicts with main or, for the fixer,
missing screenshots), since its push
is reviewed and rated again: a high rating, say, is dashed until that's dealt with, or nobody is on it.
Your own PR's findings, failing checks and conflicts are yellow, not red, while
a Claude Code session in the desktop app has Auto-fix on for it: bugflow reads the app's session files on this Mac
(`~/Library/Application Support/Claude/claude-code-sessions`), and counts a session that isn't archived, was touched in
the last week, and whose last turn didn't end waiting for you, while the app is running. Findings or failing checks it
hasn't been active since, 30 minutes after they came, are red again, and so are conflicts once it's been idle for a day.
bugflow merges main only into the fixer's PRs, so your own PR's conflicts with main stay yours: its line says to run
[`shipit`](#shipping-a-change-shipit) in its session ("Conflicts with main: run shipit in its session").
The app's files are its own, not a documented format: if they change, these are simply red, as before. Each step's
tooltip names where it stands ("Reviewing", "Reviewed", "Merge, left to bugflow", "Merge, waiting on you") and says why,
and the line under the title says what it waits on; at its right end, a row shows what it has cost in all and how long
its runs took ("$19.10 · 1h 12m"): its Claude runs on GitHub (a report's triage and its fix PR's review and risk check,
a PR's review and risk check: Claude writes each comment and the workflow posts it, ending with that run's cost and
time as hidden markers) and a report's fixer runs on this Mac (runs.log's figures, and each run's time awake, start to
end). The time is each run's added up, so a review and its risk check side by side both count. The tooltip breaks
both down by step (triage, review and risk check on GitHub; fix, review, risk check, address review, close-out and
device data on this Mac). A merged PR's figure is the one last seen while it was open (`status.cache`), as its
comments aren't read once it's merged. Approval runs no Claude and costs nothing; runs on GitHub from before the
workflows recorded their cost, or their time, aren't counted in it. While a fixer run on it is going, the figure
includes that run's time so far (the Mac's sleep left out), updated every 30 seconds while the menu is open, and its
cost so far, marked `~` ("~$4.63 · 23m"): Claude Code gives a session's cost only when it ends, so the
menu estimates it from the session's stream (each response's input and cache tokens at its model's list price, its
output from the length of its text and tool calls and the stream's thinking-token counts), and the end line's figure
replaces it. The estimate is usually within a few percent, and reads 15 to 25% low for a session with subagents, whose responses
are only partly in the stream. A click opens the issue, or its PR when what's red is there. For an app with [updates](#apps-on-the-familys-devices),
the strip ends with a light for each device that has the app, marked with the device's short name (its first letters, or "An" for the only Android one): once a fix is
merged it stays listed, green on each device whose build has the merge commit, yellow on one the updates will get to (blinking only while it's being installed on; one off the network says "once it's back on the network"),
red on one only you can (on the network but not answering, or held by a build bugflow didn't install, from Xcode say, when the
fix merged since its last install from here), and grayed out on any other held one, until every device not grayed out has it. So
does every other PR merged in the last 30 days (yours, a bot's): it's on its way to the devices just the same.
bugflow's own repo gets one more column, marked with a laptop: the bugflow running on this Mac (the checkout launchd's
jobs run, which the menubar app is built from too). Each change merged in the last 30 days, a fix or any other PR (yours, a bot's),
stays listed until that checkout's HEAD has its merge commit, then goes green and off the list. Until then it's yellow while bugflow is
due to [update itself](#versions) ("updates itself once main's tests pass"), blinking while it does, and red when that
takes you: main's tests or the update failed, the fixer is paused, or the checkout doesn't update itself (on another
branch, say), where `bugflow update` does it.
The issues the fixer fixes together, in one session and one PR (small fixes that go together: [the fixer](#the-fixer-on-the-mac)), share a box,
the others pulled up under the newest, from when the fixer lines them up until the PR merges.
Beside each repo's name are its last 30 days: a sparkline of its activity (issues opened, PRs opened and agent runs, a
day at a time, to its own scale), the issues opened (the bug repository's and the code repo's own, when it has both),
the PRs opened, and how long bugflow's agents ran and what they cost, on GitHub and on this Mac (the same figures as the
rows', so your own Claude sessions aren't in them); its tooltip breaks them down. The GitHub side comes from
`bin/bugflow stats`, kept in each repo's `stats.cache`: asked for at most every 10 minutes, and then only for what
changed since. The menu works the totals out only when a run ends, GitHub's side changes or a day passes.
With anything red, **N for you** and **Open all** next to the repo's name open each in its own browser tab (bug
reports fixed together share a PR, which opens once). With nothing listed, the repo is just its name, figures and
links, unless its app's status can't be read: then that error shows under it in red.
Each repo also lists your Claude Code sessions running in the desktop app in its checkout or a worktree inside it, with how
long each has been working, waiting for you or idle; a click opens the session in the app. A session that opened a listed
PR (or has Auto-fix on for it) is under that PR's row, or under the bug report's when the PR fixes one; the rest, those on
an issue with no PR yet among them, are at the end, the latest started first. A session's PRs are in the app's session
files (above); the sessions come from the files Claude Code keeps for its processes (`~/.claude/sessions`), so a session whose process
has ended isn't listed until you open it again, nor are ones in a terminal or the fixer's own. Those files and the link
that opens a session (`claude://claude.ai/epitaxy/<session>`) aren't documented: if they change, the list is empty or a
click only brings up the app.
While a fixer run is going the ladybug icon fills in, and the list shows a blinking yellow ladybug for each session
going (device data and local reviews go beside the fixes): beside the latest step on the rows of the issues it's
working on (every row of a grouped fix's box, even when the session names only its first issue, as its PR's review and
the fixer's rounds on it do; none of the box's steps shows red while it goes), or on a card of its own at the top when it's on none of them, whose header gives how long it's been going and its
cost so far (`~`, as above); **Watch** opens a window that follows the run's stream live (its prompt,
messages, the subagents it starts and the result; every tool call is in the Log). Each repo's **Runs** opens every fixer run it has had,
newest first (or every repo's, or just the optimizer's across them all, with their total cost): when, which step of the state machine (close out,
address review, fix, device data, review, risk check, optimize), which tier, how long, what it cost (for a run going
now, its estimate so far, marked `~` as above), the issues it's on (`#N`, or `<app>#N` for one of the code repo's own
issues, with titles in the tooltip), and what it said at the end. Above the runs are the sessions still to come: **Queued**, the ones the run going now has lined up (the next
just above it), and **Next check**, approved issues it didn't find, which the next check starts. **View** opens a
run's stream; **Open** opens its session in the Claude desktop app, to read or continue (finished sessions no longer
open there on their own). For a repo whose app is registered for [app
updates](#apps-on-the-familys-devices) (while any of its devices needs an update, the ladybug icon has an orange dot;
a red one, while [Claude can't log in](#the-fixer-on-the-mac) or memory pressure holds fixes back, comes first),
**Installs** opens every install of it from this Mac, newest first:
when, which device, by the updates or by hand, the build number, commit and branch, with each device's state above.
**Pause fixer**, **Pause installs** and **Pause optimizer**, under the menu's title, stop launchd's fixer runs, app
updates and [the optimizer](#the-optimizer) (`bugflow pause`): a session or install going finishes, and nothing new
starts until you click **Resume** (each says, in orange, that it's paused). While some are going, the button says how
many ("Pause 3 fixers"). Running the fixer
or installing by hand still works; a run by hand doesn't start a paused optimizer. Pause installs shows only with an
app that gets the updates, and Pause optimizer only with a repo the optimizer is on for (or while either is paused).
⌘+ (or ⌘=) makes the text bigger in the menu and every window, ⌘− smaller and ⌘0 puts it back, from 80% to 200%;
the lights and the menu's width grow with it, and the size is kept across launches (the `fontScale` default).

```bash
menubar/build.sh --install   # builds Bugflow.app into ~/Applications and opens it ("Open at login" is in its menu)
```

It asks GitHub through `bin/bugflow status --json` each time the menu opens (which wakes the fixer too), every 3 minutes, and when a run ends
(about a second: every repo's lists at once over one connection, the issues kept in each repo's `status.cache`
between hourly whole reads, and only those updated since read; a repo with no open PR is read only when its issues or
PRs changed, or every 15 minutes, to spare the GraphQL limit, `--timed`; its refresh button reads them all. While
that limit is used up, the menu says until when, over what it last read), and the app updates through `bin/bugflow apps status --json` (local: the last fetch of
main, and what the updates last saw on each
device), and reads the runs from
`~/.claude/bugflow` every few seconds. It runs the `bin/bugflow` of the checkout it was built from, so build it from
the one you keep (it falls back to the launchd job's). `Bugflow.app/Contents/MacOS/BugflowBar --snapshot <dir>` draws
the menu (and `menu-paused.png`, as it shows a pause, without pausing anything, and `menu-large.png`, its text at
135%), the latest run's window and the status item (`menubar.png`, the icon as the menubar draws it) to PNGs, then opens the real menu for a moment and draws that too
(`menu-live.png`, the size the menubar gives it), and quits: a way to check the layout without clicking.

## Labels

| Bug repository (or the code repo) | | Code repo | |
|---|---|---|---|
| `recommend-fix` / `-investigate` / `-close` | triage's recommendation (an approval makes it `recommend-fix`); removing it re-runs triage (not the runner's own swap as it approves) | `fixer` | opened by the fixer |
| `approved` | the owner approved the plan; a changed plan or a reopen takes it off | `risk-low` / `sensitive-area` / `risk-high` | the risk check's rating (every reviewed PR; only the fixer's act on it) |
| `fixing` | a fixer run has claimed it | `hold` | never merge automatically |
| `pr-open` | its fix PR is open | `screenshots` | the fixer put before and after screenshots in its body |
| `size-small` / `size-large` | triage's size of the fix: the fixer's model; swap it to override | `needs-screenshots` | blocked: changes what's on screen, but has no before/after screenshots; waits for the owner |
| `needs-device` | triage needs data from a device: the fixer pulls it, then triage plans again; add it to retry | `awaiting-approval` | ready but for the owner's 👍, which merges it |
| `device-unreachable` | no device was on the network for a day, so the runner gave up on its device data; swap it for `needs-device` to retry | | |
| `bug_label`, if set | a bug report | `bugflow-optimize` | [the optimizer](#the-optimizer)'s: a change that would make the fixer faster, cheaper or better |
| | | `audit` | filed by [the audit](#the-audit), with `security`, `bug` or `performance` |

## Versions

Callers use `@v1`. [`release.yml`](.github/workflows/release.yml) moves it to main each time main's tests pass, so
a merged change reaches every code repo within minutes. It only moves forward, and a PR labeled `breaking` (one
callers must adapt to) freezes it, however many merges follow: tag `v2`, move the callers by hand, and point
`release.yml` at it. The plugin's version is in [`plugin/.claude-plugin/plugin.json`](plugin/.claude-plugin/plugin.json).

The Mac runs the fixer, the app updates and the menubar app from its bugflow checkout, which **updates itself when main
changes**: launchd's every-minute run asks origin for main's commit, and when it's a new one whose tests passed on main
([`test.yml`](.github/workflows/test.yml)), runs `bugflow update --interrupt` (below) to that commit, its output in
`launchd.log`. A main whose tests fail is never brought in by itself. Not while the fixer is paused
(**Pause fixer** holds the updates too, and the resume lets them go) or the checkout is on another branch. Each commit
is tried once: an update that fails partway leaves the menubar app off, as by hand, and waits for you to run `bugflow
update` or for main's next commit.

By hand, `bugflow update` does it now: it quits the menubar app, switches the checkout to main and fast-forwards it to origin's (merging
nothing: a checkout with commits of its own stops there), says what came in, then rebuilds and reopens the app. A fetch
that fails is tried twice more (another fetch moving origin/main at the same moment fails it). A pull or build that
fails leaves the app off, so you notice. Not while a fixer run is going: its bash would go on with the new
Python and skill, so `update` says which repo's run and changes nothing (`--force` goes ahead anyway); for the pull,
launchd's fixer runs and app updates are paused, so none starts under it. `bugflow update --interrupt` stops the run
instead: it asks the run's session to stop, and a hook ends it at the end of the tool call it's on (between two steps,
never inside one); the run starts nothing more, leaving the issue labeled `fixing`, and `update` waits until it has
ended (Ctrl-C takes the ask back), then updates. launchd's next run, brought forward to within a minute, resumes that
session (`claude --resume`, in the same log) before anything else, and the run after it carries on with what's left.
Only while its issue still wants it (a fix's still open, approved and claimed, with no `pr-open` yet; device data's
still labeled `needs-device`; a review's PR still open): one that changed meanwhile is dropped, a fix's `fixing` with
it, and `check.log` says so. One not resumed within a day (the fixer paused, the update failed) is given up, and its
issue goes back to you as a stopped fix does. Only the checkout it ran in resumes it (a session belongs to its folder);
another checkout of the same repo gives it up once it's a day old, or once it's an hour old and its own checkout is
gone. And only on what's left of its budget: a session that has spent it isn't resumed, and ends as one out of budget
does. The session goes on with the instructions it started with, which the update may have changed. A local review
going, which can't be resumed, is waited for. Only a run started by a bugflow that has `--interrupt` can be stopped this
way. The launchd jobs need no restart, but a version that starts them differently gets them rewritten: each installed
plist that differs from what the new version's `bugflow install` would write is rewritten and reloaded, keeping its
`BUGFLOW_HOME` and keychain item (a plist from before `run --wake` started every run as one by hand, which Pause fixer
and Pause installs don't stop). A job that's going is left for the next update (reloading it would stop it partway); one
that runs another checkout's bugflow, or that you unloaded, is left as it is; and if a new plist won't load, the old one
goes back so the next update tries again. Only launchd's "no such service" counts as unloaded: any other failure to ask
launchd about a job stops the update. A pause you make while it runs stays, as does one an update left when it was
killed (it says so: `bugflow resume` lifts it).

## Tests

```bash
python3 runner/tests.py   # config, rendering, check, status; the app updates' holds and passes (a process per file)
runner/test_run.sh        # bin/bugflow end to end, with stand-ins for gh and claude
runner/test_apps.sh       # devices and apps end to end, with stand-ins for devicectl, xcodebuild and gh
actionlint .github/workflows/*.yml templates/*.yml
```

Python 3.9 and the bash 3.2 that macOS ships, no packages. CI ([`test.yml`](.github/workflows/test.yml)) runs all
three on Linux, and `runner/test_run.sh` on macOS as well when a change touches `bin/bugflow`, the test or the
workflow, for bash 3.2.
