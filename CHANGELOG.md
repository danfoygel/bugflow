# Changelog

## Unreleased

<!-- Don't add entries here: add a file to changelog/unreleased/ (its README says how). The Release workflow moves
those here, newest first, once they're on main, so branches in parallel never conflict on this file. -->

**Device data is pulled with main's scripts.** The fixer ran the repo's device scripts from the Mac's own checkout, which
can be far behind main, so a pull could fail on an option the old script didn't have. It now runs them from a temporary
worktree at `origin/main`, removed when it's done, and leaves the checkout as it is. Run `bugflow update` on the Mac.

**Opening the menubar's menu, or refreshing it, wakes the fixer.** It checks every repo right away rather than at its next
scheduled check, and a run with fixes going looks for new work then too, so a 👍 you just gave is picked up in seconds
instead of a minute or two. The menubar's own refreshes, every 3 minutes, don't, and a job that keeps coming back still
waits its two minutes. `bugflow wake` does the same by hand. Run `bugflow update` on the Mac.

**The menubar lists each project's Claude sessions.** Your Claude Code sessions running in the desktop app in a project's
checkout or its worktrees are in the menu, each with how long it's been working, waiting for you or idle; a click opens
it in the app. One that opened a listed PR is under that PR's row (or under the bug report the PR fixes), the others at
the end of the project. A project with a session open shows even when it has nothing else to list. Run `bugflow update`
on the Mac.

**The audit is weekly by default.** `templates/audit.yml`, which `bugflow-setup` copies, now runs it on Mondays rather
than each night, still only when main has moved. A repo that already has the audit keeps its own `cron`: change it to
`17 9 * * 1` to go weekly. `bugflow-setup` says how often it runs when it asks about the audit, and when it recommends
none for a public repo it gives that repo's reason, rather than "bugflow recommends the audit for private code repos".

**Setup recommends reviewing the fixer's PRs on the Mac.** `bugflow-setup` left `review.local` off unless the owner asked
for it; now it recommends it, and `templates/bugflow.json` sets it, since a round of findings takes minutes inside the
fixer's session instead of a wait for GitHub Actions. Repos already set up keep what their `bugflow.json` says, and one
that doesn't set it still has its reviews in Actions.

**Install now pressed twice installs once.** The menubar forgot an install that was going when it was relaunched (an
update of bugflow, say), so its button came back and a second press installed the same build again, quitting the app
once more. App installs now shows "Installing…" for any install going on a device, whoever started it, and
`bugflow apps release --install` leaves out a device that got the same main while it waited its turn. Run
`bugflow update` on the Mac.

**Fixes no longer wait for memory while there's enough free, or on bugflow's own idle simulators.** Any memory pressure
macOS rated warning or critical held every new fix back, and it warns early, often with 30 to 45% of memory free. Now a
warning holds them only with less than 20% free (`MEMORY_FREE_MIN` in `bin/bugflow`); critical always does. Each fixer
slot's simulator also stays booted for half an hour after a fix, so the next one skips the boot, and it was never shut
down while a run was going in its repo, one held for memory included: three finished fixes' simulators (3 to 4 GB each)
could keep the pressure up, and the next fixes waiting, with nothing running. Now a run with fixes to start under memory
pressure shuts down every simulator no session is using, its own and other repos', and says so in `check.log`. The next
fix in that slot boots its simulator again. A fixer started by hand now has a simulator of its own,
`bugflow-<app>-hand`, which the runner never shuts down. Run `bugflow update` on the Mac.

**The menubar shows each project's last 30 days beside its name.** A sparkline of its activity (issues opened, PRs
opened and agent runs a day), the issues opened (across the bug repository and the code repo, when it has both), the PRs
opened, and how long bugflow's agents ran and what they cost, on GitHub and on this Mac; the tooltip breaks them down.
The GitHub side is the new `bugflow stats`, kept in each repo's `stats.cache` and asked for at most every 10 minutes,
then only for what changed. Run `bugflow update` on the Mac.

**A click anywhere in a menubar row opens its link.** Only the title's line did: a click on the line under it (what the
row waits on, its cost) or at the row's edge did nothing, though the whole row lit up. The Watch button still opens the
run.

**The risk check rates a PR high only for a real risk.** It asked how bad a mistake in the change could be, so nearly
anything near stored data or a control came out high, even when its reasons said "I read the logic and it looks right".
High now takes a specific problem that would do serious harm, seen in the code or resting on one named thing it couldn't
check, or a change you should decide on even when the code is right: loosening a control, deleting data for good,
sending private data somewhere new. A `## Risk` section in `bugflow.md` now says where to read closely, and only what it
calls "always high" waits for you regardless. More of the fixer's PRs will merge by themselves. **To do in each repo:**
reread `bugflow.md`'s `## Risk`, since notes written before this no longer hold a fix back by themselves, and write
"always high" on whatever should still wait for you even when it looks right. Then run `bugflow update` on the Mac.

**The Fixer runs window can show just the optimizer's runs.** Its repo menu has an Optimizer option, under All repos:
the optimizer's runs across every repo, with their count and cost in all. Run `bugflow update` on the Mac.

**A high risk rating no longer waits on you while the review's findings are being fixed.** The menubar showed the risk
step in red, and counted the PR under "for you", as soon as a push was rated high, even with the fixer or the PR's
Claude session (Auto-fix) already on the findings, whose push is reviewed and rated again. The step now stays a dashed
outline until the findings are dealt with, and is red then, or when nobody is on them. Run `bugflow update` on the Mac.

**bugflow's own `swift test` check runs only when `menubar/` changes.** It was a plain string in `verify` and
`checks_after_merge`, so fixers left it to the session, and a close-out ran it after every merge. It's now a command
with an `if` of `^menubar/` and a note on reading its test count: `bugflow verify` runs it itself when `menubar/`
changes and skips it otherwise, and the after-merge check narrows the same way.

**The fixer's launchd job no longer runs as a background process.** It runs at a lower priority (`Nice 10`) instead,
as the app updates' job does, so the sessions and checks it starts aren't slowed to a crawl. The job reloads on the
next `bugflow update`.

**Fixes run side by side, up to four at once on the Mac.** A run used to fix one issue at a time in each repo, so an
approved fix waited behind every review and fix lined up ahead of it, sometimes for hours. Now each review or fix
session gets a fixer slot as it starts: at most four go at once across all repos (`FIXERS` in `bin/bugflow`), each in a
worktree of its own (`bugflow-fixer`, then `bugflow-fixer-2` to `-4`, made the first time they're needed) with its own
simulator (`bugflow-<app>`, then `bugflow-<app>-2` and so on). A repo with nothing going gets the next free slot ahead
of a repo that already has a fix going. While a fix goes and a slot is free, the run checks GitHub for new work every
two minutes and starts it beside the fixes going. Close-outs, owner notes, device data, local reviews and risk checks
take no slot, as before. Merge conflicts aren't any likelier: in the runs logs, the fix before one in line had never
merged by the time the next started, so each already started from the same main it would have had side by side. A
session `bugflow update --interrupt` stops is saved in its slot's own `resume-<n>`, and the next run resumes each
stopped session in its own slot. None starts while the Mac's memory pressure is up (warning or critical): the run
holds them until it's back to normal, the menubar's ladybug gets a red dot, and the menu says at its top what's waiting
and how the Mac's memory stands. Run `bugflow update` on the Mac.

**Triage's defaulted questions no longer make it recommend investigate.** A plan whose questions all have defaults is
written for them and approved by a 👍, so it's now `recommend-fix`, not `recommend-investigate` with the menubar
asking the owner to answer them. A question about a fact only the owner knows (what they saw, which build) gets no
default, since one there would be a guess, and still makes triage recommend investigate. If the owner approves
such a plan anyway, the fixer asks again rather than guessing, unless the fix is the same whatever the answer.

**The runner deletes the local fix branches merged or closed PRs left, after every close-out.** The close-out deletes a
fix's branch as it closes it, but git refuses while the fixer's worktree still has it out, and the step meant to come
back for those ran only in the rare close-out with nothing beside it: close-outs beside other sessions are told to do
their issues and nothing else, so the branches piled up in every checkout. Now, once any close-out session ends,
`bugflow.py sweep-branches` (no Claude) deletes each local `claude/bug-*` branch (`claude/issue-*` in the code repo's
pass), with its `-screenshots` branch, that heads a merged or closed PR and no open one, that no worktree has out, and
whose commits are all on a remote. It asks GitHub (over REST) only about the branches that pass those local checks,
outside the repo's git lock, then deletes them under it, checking each again; `check.log` says how many went. The
fixer's instructions no longer have that step.

**Triage's questions come with a default answer.** Each question triage asks the owner, in a triage's **Questions:**
or a reply, now says the answer Claude would go with (**Default:** …), and the plan is written for those defaults. So
a 👍 approves the plan with them, and the owner answers only the ones to change; the fixer takes an unanswered
question at its default.

**Fixer runs leaves out the Repo column for one repo.** With one repo picked (or only one registered) every row named
the same repo; now the column shows only when the rows come from more than one.

**The menubar keeps a quiet project for 72 hours after a merge or its registration.** A project with nothing listed
was left out once the fixer hadn't run in it for 72 hours, so one just set up, whose fixer had never run, left the menu
as soon as its setup PRs merged. Now a PR merged into it (anyone's) or its `bugflow register` keeps it there for 72
hours too. `bugflow status --json` says when each repo's latest PR merged in the last three days (`last_merged`) and
when it was registered (`registered`): `bugflow register` now leaves a `registered` file in the repo's state
directory, and a repo registered before that counts from when its state directory was made.

**The menubar leaves out quiet projects.** Every registered repo had a section, even one with nothing listed, so the
menu filled with empty headers. Now a repo with nothing open (nor a fix still on its way to the devices) and no fixer
run going or ended in the last 72 hours has no section. One whose status or app status can't be read, or whose app has
a device behind or not answering, still shows, and if every repo is quiet the menu says so.

**The fixer starts sooner after an approval or any change on GitHub.** An approved plan used to wait for two checks:
one, up to five minutes later, to label the issue `approved`, and the next, a minute after that, to start the fix.
Now the check that labels it reads the jobs again and starts the fix itself. The fixer also checks every two minutes
when it has nothing to do, not every five. And every minute, `bugflow run --wake` asks GitHub whether any registered
repo's issues or PRs changed (a comment, a 👍 approval among them, a label, a push, a review, a merge; not a 👍
reaction on a PR, which the scheduled checks find), and checks those repos right away.
That's one conditional request per repo (`bugflow.py watch`, with the ETags kept in BUGFLOW_HOME's `watch`), and
GitHub's "not modified" answer when nothing changed counts against no rate limit. So a 👍 approving a plan now starts
its fix within a minute or so while the Mac is awake.

**The menubar's runs window links each run's issues and PRs.** Its Issues column showed the issues as plain text, and
nothing showed the PR a run was on. Now each issue is a link to its page on GitHub, shown by its number alone (a code
repo issue's link goes to the code repo, its tooltip names it), and a new PRs column links the code repo's PRs a run is
on: those its reasons name (a review, a risk check, a close-out), and for a fix, the PR it opened, taken from the next
run that names one for its issue, or from the status while the issue is open. Each PR goes to one fix (an earlier fix
on the same issue, or a stopped one, doesn't borrow it), and to every round of that fix's session (one resumed after
bugflow's update, say). Each link's tooltip is the issue's or PR's title when the status lists it, and a cell too narrow
for all its links shows as many as fit, then "+N".

**Close-outs can delete a merged fix's local branch again.** The fixer's worktree kept its last session's branch
checked out until the next session reset it, so a close-out in between couldn't delete the branch (git refuses while a
worktree has it out), and local fix branches piled up. Now the runner detaches the worktree at the same commit as soon
as a review, fix or housekeeping session (and its local review) is done, leaving its files and build folders as they
are, unless it has uncommitted work or was stopped for an update. The fixer skill's step 1 also deletes the fix
branches left behind so far: those whose PR merged or closed, that no worktree has out and that have nothing that
isn't on GitHub.

**The fixer no longer skips screenshots for want of sample data.** The fixer skill's wording on screenshots said both
to write your own way in to a screen and that missing data or an unreachable state was a reason to hold the PR with
`needs-screenshots`, which a lighter model could read as permission to skip them. Now it always writes a
`BUGFLOW-SHOT` way in first, holds the PR only if the shots still can't be taken, and shot-only code no longer counts
as a sign a small run is too big.

**The menubar says to run shipit when your own PR conflicts with main.** bugflow merges main only into the fixer's
PRs, so a conflict on one of your own PRs stays yours, but its line said only "Conflicts with main", which read as
something the fixer would get to. It now says "Conflicts with main: run shipit in its session", ahead of anything else
the PR waits on (its review findings, say). That line is cut off when it's long, so its tooltip now shows all of it.

**A fix whose PR text changed after the fixer's own review gets a fresh review instead of stalling.** When the fixer
updated a PR's description or screenshots after its last self-review (for that review's own findings, say), the runner
still posted that review, findings and all. A review with findings that the fixer had already weighed went to the
owner ("Review still has findings … Left to Dan"), and the owner's 👍 couldn't merge it, because the latest review
didn't look good. Now, before posting the fixer's own review, the runner compares the PR's title and description with
what that review read. If they've changed, it reviews the push itself with the current text, and holds the fix for the
owner's 👍, the same as a re-review after the fixer edits the text. The fixer's skill also says to edit the PR text
before its last review, never after.

**A fixer run on one of the code repo's own issues shows on that issue's row.** The menu matched runs going now to
rows by bug-repo issue number, so a run on a code repo issue (`<app>#N` in runs.log) got a card of its own above the
repos while its row had no Watch button or "Fixer: …" line, and that row's red steps still counted in "N for you". Now
runs and rows are matched by the ref the status names them by (`#N` or `<app>#N`, a grouped fix's others included):
the code repo's #9 and the bug repo's #9 are told apart, and bug-repo issues show as before.

**The menubar shows what a run going now is on and what it's cost so far.** The runs window's Issues column was
blank for a run on one of the code repo's own issues (`app#231`): it listed only the bug repo's `#N`. It now lists
every issue a run or a queued session is on, as the runner names them, with each one's title in its tooltip, and the
menu's card for a run going now lists them by title too. A run going now showed "–" for its cost until it ended, since
Claude Code gives a session's cost only when it finishes. Now the runs window's Cost, the card's header and the cost
under the issue's row in the menu include an estimate so far, marked `~` (`~$4.29`), which the end line's figure
replaces. The estimate comes from the session's stream: each response's input and cache tokens at its model's list
price, and its output from the length of its text and tool calls plus the stream's thinking-token counts. Against
finished sessions it comes within a few percent, or 15 to 25% low for a session with subagents, whose responses are
only partly in the stream. A resumed round counts only what it added, and the menu reads only what the stream has added
since its last read.

**The Mac stays awake while a fixer session runs.** Sessions kept running into the Mac's idle sleep: a launchd job in
the background isn't activity that keeps a Mac awake, so it slept mid-session and the session moved only in the dark
wakes, a few seconds every 15 minutes. Twenty minutes of work took all night, and a device data pull lost the network
and gave up with "not reached". Now `bin/bugflow` starts every Claude session (fixes, resumes, local reviews and risk
checks, the optimizer) under `caffeinate -i -s` where there is one. The Mac doesn't idle-sleep while a session lives,
and on AC power holds off system sleep too; its builds and simulator runs are covered as well. A closed lid still
sleeps a laptop unless it runs closed on power with a display. The optimizer's digest now shows how long the Mac slept
during each session beside its minutes, so sleep like this shows there.

**A fixer that fixes its PR's description or screenshots has that checked before it pushes.** A finding from the fixer's
own review about the PR's description or screenshots isn't fixed by a commit, so no new review ran after the fixer fixed
it, and the review posted at the head still said "merge after fixes". That red "Claude review" status kept the owner
from merging, and a 👍 didn't help either. Now step 4b has the fixer review the same commit again after such a fix
(`bugflow self-review <worktree> <head>`; any review of a commit that has one already is the same), and never push
straight after a review whose findings it fixed. That re-review closes a finding about the description or screenshots
once the PR has it right; every other finding stands, whatever the PR's text now says. Its summary is marked as a
re-review, as is one after the fixer changed the PR's title or description beside a code fix, and any later review built
on one, so the fix waits for the owner's 👍 even when it's low risk with nothing on screen: the fixer writes the PR's
text, so its word there doesn't merge a fix by itself.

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

**A file the app's project names still goes to the devices when only it changes.** Merges that change only
`.github/`, `.claude/` or the Markdown at the top of the repo skip the build and install, but an app may bundle one of
those (a README for a "What's new" screen) or have a build script that reads `.github/`, and its devices would have
stayed on the old build while the menubar said they had it. Such a file counts as part of the app again when the app's
`project.yml`, a `Package.swift` or the `.xcodeproj` names it, or its top folder, outside a comment.

**A public repo can opt in to the audit.** `allow-public: true` in the caller audits a public (or internal) code repo,
for code whose weaknesses are public anyway, such as one that publishes its own security review; without it the audit
still refuses any repo that isn't private. Anyone can comment on a public issue, so there Claude reads only the issues
the audit opened and only the owner's comments on them. It's told the issues are public, to keep to `bugflow.md`'s
`## Privacy` and to describe a weakness only as far as fixing it needs. The run keeps no session record, shows refused
tool calls without their input, and a last job deletes its artifacts once the findings are filed. A visibility that
can't be read still stops it, and a repo made public during a run gets nothing filed.

**The audit denies the other tools its session is offered by name.** A first real run offered Claude `ToolSearch`,
`ListAgents`, `TaskStop`, `DesignSync` and `ReportFindings` beside Read, Glob, Grep, Write and Edit. It used none of
them, and the permission mode should refuse them, but they're now on the deny list too, so that doesn't rest on the
mode alone (`ToolSearch` could load still more).

**A merge that changes nothing in the app no longer goes to the devices.** The updates counted a device as behind
whenever main moved, so a PR that changed only a workflow had main rebuilt and installed on every device, quitting the
app under whoever had it open for the same app, and the menubar kept the PR listed as "next update" until it had. A
device whose build is in main's history, with only changes to `.github/`, `.claude/` or the Markdown at the top of the
repo since, is now current: nothing is built or installed for it, and the menubar shows those PRs as on it already.
Markdown anywhere else may be bundled in the app, so it still counts as a change to it.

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

**`bugflow update` tries its fetch again, and says when the fetch is what failed.** A fetch of origin's main that
something else (a worktree of the checkout being made, another fetch) raced failed with "incorrect old value provided",
and `update` then said the checkout couldn't fast-forward because of "commits of its own?", which it didn't have. The
fetch is now apart from the fast-forward and tried up to three times, and one that keeps failing says so.

**The optimizer's issues reach the fixer in apps with a bug repository of their own.** It files its proposals in the
code repo, labeled `bugflow-optimize`, but without `code_issues` the code repo's issues weren't reports there: never
triaged, never fixed. `code_issues` now defaults to `{"label": "bugflow-optimize"}` in such an app while the optimizer
is on, so its issues are a second source like an audit's, triaged by the code repo's `claude-triage.yml` (add it if
the repo hasn't one) and fixed once approved; `"code_issues": false` turns that off. The optimizer puts the label on
once, not twice, when it's the report label too.

**A fix PR is listed with its bug report from the moment the fixer opens it.** The fixer opens its PR, then posts
"Fix ready" and labels the issue `pr-open`; a status read in between (or after a run stopped there) listed the PR on
its own, as the owner's, beside its issue, until the next read. The status now also reads each PR's branch, and a
`fixer` PR on a fixing issue's branch (`claude/bug-N-…`, or `claude/issue-N-…` for a code repo issue) is that issue's
fix already.

**The menubar no longer re-reads a run's stream for its model on every refresh when the stream has none.** A session
that ended before Claude started has no init event in its stream, so the history's Model column read and parsed up to
64 KB of it every few seconds. The menubar now remembers the stream's size and reads it again only once it has grown.

**The menubar's watch window shows a run's progress, not its tool calls.** A fixer run's window now lists what the
run says as it goes (its prompt, its messages, the subagents it starts, how it ended) and leaves out the row per Bash, Read or Edit call, which
buried the messages. The working line at the bottom still shows it's busy between messages, and the Log button shows
the stream file, which has every call, in Finder.

**The menubar's fixer runs show the model each run ran on.** The history window's Tier column, which repeated what
the Step column already says, is now Model: the model from the run's stream ("Opus 5.5", "Sonnet 5.5"), where runs.log
has only the tier's alias (opus, sonnet) for fixer sessions. A run whose stream is gone shows runs.log's alias
("Opus"). The tier moves to the column's tooltip and the selected run's detail line, and the watch window's header
names the model the same way.

**A fix PR's findings from the fixer's own review say so.** When the summary on a fix PR was the fixer's own review
(marked `bugflow-self-review`), its findings go to the owner with no round on GitHub, but the status said "Review
findings to fix (the fixer's rounds are done)", as if the fixer had gone through rounds there. It now says "Review
findings to fix (left after the fixer's own review)"; a PR whose rounds on GitHub are spent still says the rounds
are done.

**The menubar's repos take less room.** Each repo's section ended with up to four lines of their own: "Nothing open:
every change is merged and on every device", how many merged in the last 30 days were on every device, how many devices
have the app, and the last run. They're gone, so a repo with nothing listed is just its name and links: **Installs**
says where each device stands and **Runs** has every run, the last one first. An error reading the app's status still
shows, in red, as it hides the devices' columns and so would make the repo look done.

**`bugflow apps` and the menubar's App installs say the name each device shows the app under.** With `bugflow apps
name`, one app can show a different name on each device, and the status said only "Demo". Each device's line in
`bugflow apps` (and `--json`'s `shown`, `display_name` and `pending_name`, and its row in App installs) now says
`shown as "Sam's 360"` when it shows a name other than the app's own, going by the newer of what `devicectl` last
reported (the updates' look now keeps each app's name) and the last install from here (`installed-name-<device>`),
so a copy that didn't go on shows. When the next install will change it (a name set or cleared since, or a refused
copy), it adds `"Lee360" from its next install`.

**An app can show a name of its own on one device.** iOS shows an app under its `CFBundleDisplayName`, fixed when
it's signed, and the updates put one build on every device. `bugflow apps name <device> "<name>" [--app <checkout>]`
gives one device its own name (`--clear` takes it away; `bugflow apps name` lists them): each install there, by the
updates or by hand, puts on a copy of the build with that name in its `Info.plist`, the outer app signed again by the
identity that signed the build, its extensions untouched. The build number is the build's, so the install log and
the checks of which build a device has are unchanged. A copy that can't be made or signed, or that the device refuses,
leaves the device with the build as it is, and a notification. The names are kept only in the app's state folder
(`~/.claude/bugflow/<owner>--<name>/display-name-<device>`), never in a repo.

**Device data waits for a device, with no session, while none is reachable.** A `needs-device` report used to start a
large Claude session at once, which found every phone off the network, posted "📱 Device data not reached" and gave the
report back to the owner. Now the runner asks `devicectl` first: when it lists the devices `bugflow devices` names and
none is on the network, the job waits ("no device reachable (waiting)" in `check.log`) and goes at the first check that
finds one. After a day of waiting the runner gives up by itself, with no session: the "not reached" comment, and
`device-unreachable` in place of `needs-device` (swap it back to retry). When `devicectl` can't say, or lists none of
those devices, the job goes as before.

**A review round brings main in when main has changed the PR's files.** A fix PR whose branch was cut before a
sibling fix merged could pass verify on its own, show no conflict, merge, and leave main failing: the sibling had
changed something the PR's own test relied on. A round of step 1b (review feedback, failing checks, screenshots) now
merges `origin/main` into the branch whenever main has commits touching files the PR changes, and verifies the merge
before pushing, fixing a failure from the combination as it would a conflict.

**The fixer is told its shell tool is `Bash`.** Tool names are case-sensitive, and a session that followed a repo's
docs and called `bash` got "No such tool available". The fixer's instructions now say to use `Bash` (capital B).

**The runner spends far less of GitHub's GraphQL rate limit, and waits it out when it runs out.** Every fixer and
review session on the account spends the same hourly GraphQL budget (`gh issue` and `gh pr` go through it), and in a
busy stretch it ran out: the runner then couldn't label approved issues `fixing`, couldn't review their PRs, and its
checks failed every five minutes until the hour reset, each failure spending more. Its checks now read issues and PRs
over REST (`gh api`), which has a budget of its own the sessions hardly touch: the `approved`, `fixing`, `pr-open` and
`needs-device` lists, each issue's comments and labels, and each fix PR's state, in the checks, the reviews and
`bin/bugflow`. When GitHub says a limit is used up, the runner asks GitHub when it resets (`gh api rate_limit`) and
asks nothing more through that API until then. While GraphQL's is used up, nothing starts (every session, merge and
approval needs it), said once in check.log. The `fixing` label goes on over REST too, is tried again a few seconds
later if GitHub refuses it, and then at each check while the fix runs, unless the fixer has commented on the issue
since.

**A phone just waking up no longer shows as "not answering".** Before installing, the updates ask each device which
build it has, and a phone a while asleep on Wi-Fi often fails that first ask while its connection comes back up. One
failure showed it as "not answering: wake it, same Wi-Fi, or a cable" in the menubar (red, the owner's to sort out),
even as DeviceSquad showed it on the network, until a later pass got an answer. A device that doesn't answer, or whose
connection drops, is now asked twice more within about 20 seconds; locked won't change that fast, so isn't. If it
still hasn't answered and devicectl says its connection is still coming up, it stays "needs an update" for the next
pass, and the pass says "connecting", rather than not answering.

**The optimizer's proposals for bugflow get bugflow's bug label, so triage plans them.** A proposal another repo's
optimizer filed in bugflow's repo was labeled `bugflow-optimize` alone: the label that makes it a bug report there was
only ever added in the repo's own code repo. Without it triage never planned the issue, the runner never looked for
an approval on it, and the fixer never took it. It now gets bugflow's own report label, read from bugflow's main
`.github/bugflow.json` once a run (the runner's checkout may have no `.github`); when that can't be read, it's filed
as before and the optimizer's report says to add the label.

**The fixer's own review is taken again.** Claude Code now refuses a subagent's Write of a report file, so the
`bugflow-reviewer` subagent couldn't write `summary.md`, and the runner reviewed almost every fixer push a second time.
The reviewer now writes only `comments.json` and gives its summary as its final report, and the runner takes it from
the fixer session's stream (the same check as before: a `bugflow-reviewer` started with step 4b's prompt alone) and
writes `summary.md` itself. A second round's `bugflow self-review` finds the first round's summary the same way, through
the session's log (`BUGFLOW_SESSION_LOG`), and `reviews.log` now says why whenever a commit the fixer prepared a review
of doesn't get its review taken.

**Triage and review use far fewer GitHub Actions minutes in a private repository.** GitHub bills each job there by
the minute, rounded up, and most of triage's and review's jobs ran a few seconds only to decide there was nothing to
do, so a busy bug repository used up a month's included minutes in days. Triage is now one job an event instead of
a gate job plus a job for its work. An approval (a 👍 or `/approve`) starts no run: the runner on the Mac finds it
at its next check, labels the issue `approved` and `recommend-fix` and says so on it ("👍 Approved"), and the fixer
starts it at the check after; only the fixer acts on an approval, and only while the Mac is awake. With the
repository variable `BUGFLOW_REVIEW_LOCAL` set to match `review.local`, the Review workflow skips its `where` job,
and a push to the fixer's PR starts no job when its review is the Mac's. Without `bug_label`, the triage template's
`labeled` event can go, since no label triages an issue then. The README's "GitHub Actions minutes" has the details.

**Claude in Triage and Review reaches only the job's own files.** Anyone can write a bug report (through BugFiler,
say) or a PR, and either can try to talk Claude into reading the runner's files or writing elsewhere; the job holds
the Claude and GitHub tokens. Read, Glob, Grep and Write had no path limit. Read, Glob and Grep now reach only the
checkout (and, in review, the job's temp folder), and Write only triage's answer files (`triage-*`) or review's temp
folder. `git grep` is gone from both (its `--open-files-in-pager` runs any command: Grep does the search), git's
`--output` (writes any file) is refused, and so is `git diff`: given a path outside the repo it turns into
`git diff --no-index` by itself and prints any file. Review reads its diffs with `git diff-tree`, which takes only
commits.

A triage run that wrote no comment because Claude Code refused Claude's write now fails, rather than only warning,
so tool rules that stop matching its answer files show as a red run, not as triage going quiet in every repo.

**Fix runs no longer wait for the self-review and the simulator's boot one after the other.** A small fix spent most of
its time in three steps that ran in turn: verify's build, booting the simulator for the screenshots, and the pre-push
review. The fixer now commits the fix and starts its reviewer in the background before verify, and the review reads
while verify builds and the shots are taken. `bugflow self-review` gives the reviewer a checkout of the commit of its
own (`self-<sha>/head`, removed after a day), so verify and the code for the shots in the fixer's worktree never
reach it. The fixer also starts booting the app's simulator before verify. And the runner no longer shuts the
simulator down at each run's end: it stays booted until no session has used it for half an hour, so the next run's
fix skips the boot as well.

**Fixer runs lists a code repo issue the run has lined up once, not twice.** With bugflow.json's code_issues, an
approved issue of the code repo (`<name>#N`) the run going now had queued, or had started on, also showed as waiting
for the next check: the menubar matched what the run had taken by bug repo number only. The two rows had the same ID,
so the table drew both as the queued one, and selecting either selected both. It now matches each issue by its ref,
as the runner's reasons name it.

**A fix PR no longer shows in the menubar as a row of its own for minutes after the fixer opens it.** When a fixer
run ends, the menubar asks GitHub again. If it was already asking, it dropped that request, and what the earlier one
read could be from mid-run: the new PR, but not yet the `pr-open` label and "Fix ready" comment on its issue. The PR
then showed as one of the owner's own, beside an issue still "being worked on", until the next poll three minutes
later. A run that ends during a refresh now makes it read again once it's done.

**A phone that drops each connection as it opens shows "connection dropped", not devicectl's raw error.** A phone
on the network with its tunnel up can still drop every connection to it as soon as it opens (devicectl's "The device
disconnected immediately after connecting", CoreDeviceError 4000). The updates didn't recognise that error, so
`apps status` and the menubar showed devicectl's own line, cut off mid-word. It now reads "connection dropped", as
other dropped connections do.

**A comment BugFiler posts for an app's reporter is theirs, not the owner's.** BugFiler, the in-app bug reporter, posts
in-app replies and reports added to an existing issue with the app's token, which is the owner's, so bugflow read them
as the owner's: an in-app reply woke triage, and one starting with 👍 or containing `/approve` approved the plan,
though its words are whoever typed a name in the app. Each such comment ends with a hidden `bugfiler-from` line naming
that person, and bugflow now takes one with that line as the reporter's, never the owner's or the fixer's, whatever
else it says: the Triage workflow's gate leaves it out as it does anyone else's comment (no approval, no triage of its
own), and triage's prompt reads it as the named person's words, data like the report. The Review workflow takes no
`/review` from one, and the runner (`by_owner`) and the fixer's instructions leave it out of the owner's 👍, notes and
"commented since the last commit", and out of the fixer's and the review's own comments, so the fixer's
`claude-desktop` marker typed in the app doesn't pass for the fixer. The owner approves on GitHub as before.

**Menubar: each row shows how long its runs took beside what they cost.** The figure under a report's or a PR's strip
now reads "$19.10 · 1h 12m": the time of its Claude runs on GitHub and its fixer runs on this Mac, added up (each Mac
run's time awake, start to end), and the tooltip gives each step's time beside its cost. The triage, review and risk
workflows end their comments with a second hidden marker, `bugflow-time` (the step, its seconds and the run), from
the run's `duration_ms`; the cost marker is unchanged, so a bugflow from before this still reads it. Runs on GitHub from
before the marker add no time.

**A fix that builds on another issue's waits for it to land.** Triage could only say "land #N first" in a plan bullet,
which the fixer never read: it took approved issues oldest first, and built a plan on a setting the other issue hadn't
added yet. Triage now writes it on a line of its own, `**After:** #N`, and the runner holds the issue, approved or not,
until each issue named there has its fix PR merged or is closed out by the fixer ("✅ Fixed"), then fixes it off the main
that has it. When it's the other issue's triage that sees the link (an older issue's triage can't name a newer one), it
writes `**Before:** #M` instead, and the Triage workflow posts a "⏳ Waits for #N" comment on #M, which holds it the same
way (at most three issues a triage, as triage reads reporters' text, and never one #N already waits for). A later triage
that leaves the line out doesn't drop the wait; `**After:** none` does, so to fix one without waiting, say so on it. The
menubar lists a held issue under "Waiting for another issue to land first", not as starting at the next check, and its
fix step names what it waits for. Issues that wait for each other, or for one closed without the fixer's fix, stay held
with a warning in `check.log`.

**Menubar: a device not reached stays red until the report is approved.** When the fixer couldn't reach a device
("📱 Device data not reached") and triage then planned without the data (recommend-fix or recommend-close), the device
light showed as skipped, a grey dash, though you could still wake the device and add `needs-device` again. It now waits
on you ("wake the device and add needs-device again, or go on without it") until the report is approved or closed, but
not while triage reads it again. The item's caption stays triage's verdict.

**A fix just closed shows in the menubar as checking, not hidden, and the devices answer in half a second.** A fixed
issue stays listed until every device has its merge commit, but one the devices' last answer wasn't asked about (closed
since, or every fix at startup) was left out of the list until the next answer, with only a "Checking which devices
have N fixes…" line to say so. That answer took over half a minute: `apps status --contains` ran a
`git merge-base --is-ancestor` for every listed fix of every repo against every device, over 300 fixes. It now runs one
`git rev-list` per build and looks each fix up in it, the same answer in about half a second. While a fix isn't
known yet, it's listed with gray lights and "Merged · checking which devices have it", and the hourglass line is gone.
The menubar's first refresh asks the devices after the status, so at startup their answer covers every listed fix
rather than none.

**A PR that conflicts with main says so in the menubar, whatever else it waits on.** An item's line under its strip
takes the first step waiting on the owner, so a fix PR rated high risk read "High risk: read why on the PR, then merge it
yourself" while it also conflicted with main, and only the merge step's tooltip said so. Now the line leads with
"Conflicts with main · " when its PR conflicts (unless the line is the merge step's own), and a high rating no longer
says "then merge it yourself" while it conflicts: once main is merged in, that push is reviewed and rated again.

**The menubar's text gets bigger and smaller with ⌘+ and ⌘−.** In the menu and in the run, history and installs
windows, ⌘+ (or ⌘=) makes the text bigger, ⌘− smaller and ⌘0 puts it back, in steps from 80% to 200%, as in other Mac
apps. It's one size for the whole app, kept across launches. The strip's lights, the number column, the tooltips and the
menu's width grow with the text, so a row still lines up. macOS doesn't scale SwiftUI's text styles itself, so the views
take their fonts from `scaledFont`, which sizes a text style by the app's scale. `--snapshot` also draws the menu at a
bigger size, to `menu-large.png`.

**A triage with nothing to say passes again; only a silent change fails.** Since the last change, a triage whose
Claude step finished without writing a comment failed the job, but any owner comment that isn't an approval starts a
triage, and a "thanks" needs no answer: a red run and a failure email for nothing. It now fails only when Claude wrote
a recommendation, size or title but no comment, which would change the labels or title with nothing said; with
nothing written, it's a warning, as before. Each run starts by clearing all of Claude's files, not only the comment,
so a leftover can't count as this run's. `runner/test_workflows.py` runs the cost-marker strip and the triage's
posting step from the workflows' own text.

**The fixer's close-out closes an issue with a command gh has.** The skill told it to close a fixed issue with
`gh issue close … --body-file <file>`, but `gh issue close` only takes `--comment`, so every close-out's first close
failed and the fixer worked around it its own way. One worked around it by taking `pr-open` and `approved` off, as for
a fix it won't close, then putting them back: in between, the menubar showed the merged fix as waiting for approval
again. The close-out now posts its "✅ Fixed" comment with `gh issue comment --body-file`, then closes the issue with
`gh issue close --reason completed`. A command of the close that fails is retried, never a reason to take the labels
off.

**The menubar draws a box around the bug reports fixed together.** A grouped fix's issues each showed as a row of
their own, so the session fixing them looked like several at once, and once its PR was open, a session on it showed
on the lead's row alone. The rows of one grouped fix now share a box, from when the fixer lines it up to its merge:
the status names each approved issue's group by its first issue (`fix_group`, from the same `fix_groups` the jobs
use), a session going now fixes `#N: approved, with #M`, or the issues share one fix PR. The box goes where its newest
issue is, the others pulled up under it. A session on any issue of a box is on all of it: each row shows it with its
Watch button, and nothing in the box waits on the owner while it goes.

**The risk check has a slot of its own in the menubar's strip.** It was folded into the merge step, whose yellow
"Waiting for its risk check" looked like a merge under way. Between checks and screenshots, a shield is now dashed
until the PR's latest push is reviewed, blinks yellow while Claude rates it, and turns green for low risk or red for
high, with the reasons on the PR. It goes by the latest risk comment after the latest review, as the merge itself
does, not by the `risk-low` / `risk-high` label, which still says the last push's rating until the new one comes.
Merge is then grey until a fix is rated low. The owner's own PRs get the slot too: their rating acts on nothing, but
a high one is red so it gets read. A menubar from before this leaves the new step out, and a new menubar with an
older bugflow leaves the slot empty. The menu is 23 points wider for the new column.

**A cost marker hidden inside another no longer survives, and a missing triage or review fails.** The triage and
review workflows take any `bugflow-cost` marker out of what Claude wrote before posting it with their own, but in one
pass, so a marker inside a marker (taking out the inner one leaves the outer one whole) got through and was counted.
They now repeat until none is left. A triage or review whose Claude step finishes without writing its comment now
fails the job instead of passing quietly; for triage, that also keeps the labels from changing with nothing said. The
triage prompt says "write" where it said "post", as Claude can no longer post.

**Device data has its own light in the menubar.** A report triage hands to the fixer for device data showed it only as
a yellow triage light, and its cost as "Device data" in a tooltip with no light to match. The strip now has an
`iphone` light between triage and approval: yellow while the issue is labeled `needs-device` (blinking while the
fixer pulls the data), green once its "📱 Device data" comment is in, red when the device wasn't reached and triage
still has questions, and skipped when triage planned without it. A report triage never asked for device data leaves
that slot empty, as a PR leaves its triage and approval slots, so the columns still line up. The menu is 23 points
wider for the new column.

**The menubar counts what Claude costs on GitHub.** A row's cost was only a report's fixer runs on this Mac, so one
that had only been triaged showed none, and nothing counted the review and risk check that run on each PR in GitHub
Actions. Each of those three runs (triage, review, risk check) now ends the comment it leaves with what it cost, as
a hidden `bugflow-cost` marker naming the step and the run, read from the action's execution file. Claude no longer
posts its triage or review summary itself: it writes it, and the workflow posts it with the marker, taking out any
marker Claude wrote (`gh issue comment` and `gh pr comment` are gone from its tools), so nothing is ever edited after
it's posted. `bugflow status --json` gives each item's `cloud` costs by step, from the markers on github-actions'
comments (anyone else's don't count, and each step's run counts once): a report's triage plus its fix PR's review
and risk check, a PR's own. It reads no more from GitHub than before: a merged PR's figure is kept in `status.cache`
from when it was last seen open. The menubar adds them to the row's total, a PR's row now has one, and the tooltip
lists each step on GitHub first. Runs from before this aren't counted. Callers get it at `@v1` once it moves.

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

**bugflow's Python calls start in about half the time.** `bin/bugflow` starts `python3 -I` about 20 times a run, and
for every `bugflow status --json` the menubar asks for. Under `-I`, macOS's `/usr/bin/python3` ignores the bytecode
cache its launcher names and writes none, so each call compiled the standard library it imports again: about 130 ms a
call. Every call now names a cache of bugflow's own (`-X pycache_prefix`, which `-I` doesn't turn off), in
`~/Library/Caches/bugflow/pycache`: about 65 ms. `bugflow config` takes 60 ms, not 116; `bugflow apps status --json`
171, not 264. The few calls that ran without `-I` now run with it too.

**A branch's build that shares main's build number stays held.** Build numbers are commit counts, so a branch's build
can have the same number as a build of main (a squash-merged one-commit PR's always does). Since an unlogged build of
main no longer holds a device, such a branch build that landed though `devicectl` gave up would have been taken for
main's and overwritten. A failed install now adds to `tried-<device>` (cleared at the device's next install, or once
it shows a build none of the tries is), and an unlogged build whose number matches a try there is main's only if every
such try was main; with no such try, the number is main's unless a branch's install on that same device since its last
install of main had it. Only installs.log lines that say `update` count as main's, not ones whose kind is guessed from
apps.log.

**`runner/test_run.sh` takes about 40s on a Mac, not 3½ minutes.** Most of its time was Python starting: each
`bugflow run` starts `python3 -I` about 20 times, and under `-I` macOS's Python has nowhere to cache the standard
library's bytecode, so every call compiled what it imports again (~120 ms a call). The test now puts a `python3` on
bugflow's PATH that names a bytecode cache (about half that), and on a Mac runs the developer tools' `python3` and
`git` directly rather than through `/usr/bin`'s launchers. And its six parts, which share no state (the fixer's runs in
three, each with its own copy of the repo and stand-ins; the local review; the fixer's worktree; `bugflow update`),
now run at once, each part's output shown when all are done. What it tests is unchanged.

**The Python tests take about 15s, not 70.** Each of `runner/test_apps.py`'s 78 repo tests built the same demo repo
(a bare origin, a clone, three commits, a dozen `git` commands) in its own `setUp`: 31s of the suite. It's now made
once a run and copied for each test. And the four test files, which ran one after another, now run at once with
`python3 runner/tests.py` (a process per `test_*.py`, so a new file is picked up without a change). `verify`,
`checks_after_merge` and CI use it, and `verify`'s commands other than the menubar's run in parallel. A new
`CLAUDE.md` says how to run the checks without waiting on them twice.

**A moment without GitHub is asked again, not shown red on every repo.** When this Mac couldn't reach api.github.com
(a DNS lookup that timed out, say), gh said only "error connecting to api.github.com", which bugflow didn't count as
a blip: every repo in the menubar went red at once with "can't read GitHub", and a fixer check failed the same way. It's
now asked again after 2 and 5 seconds, like a timeout or a 502, and the message names the command (`gh api graphql:`)
without its flags.

**An install that landed though `devicectl` gave up no longer holds the device.** When the connection dropped at the
end of an install, the updates logged it as not installed, but the build could land all the same. The next look found
a build the install log didn't know and held the device as "from Xcode?", until `bugflow apps release`. Now a build
number the updates made of main (recorded in the app's new `main-builds` as each commit builds, and in installs.log's
`update` lines for builds from before) is never taken for an Xcode build, so the device just goes on getting main.

**The Fixer runs window is one flat list, newest first.** Risk checks and reviews no longer fold under the run whose
push they checked: every session is a row of its own, in the order it started.

**Each report's row in the menu shows what its runs cost.** Under the strip, a report's row gives the total of every
fixer run on this Mac that named it (runs.log's figures, a resumed round's own part), and its tooltip breaks that down
by step: fix, review, risk check, address review, close-out and device data, with how many runs each took. A run going
now counts once it ends, a run cut short has no figure to count, an old session that took several reports is split
evenly among them, and triage and approval happen on GitHub, which reports no cost, so they aren't in it. A code
repo's own issues are matched by their `<repo>#N` name; the owner's own PRs have no runs and show no cost.

**Only what's under way blinks.** In the menubar, every yellow step light blinked, so a row whose fix the fixer only
starts at its next check, or whose merge waits for the next check, blinked just like triage reading a report or checks
running, and a list of approved issues was a wall of blinking hammers. Now a step's light blinks only while it's under
way (triage reading it, the fixer at work, Claude reviewing, checks running, the close-out checking main), as a
device's already did only while it's being installed on; one only left to bugflow or to a PR's Claude session is steady
yellow, its tooltip saying so as before.

**An optimizer proposal isn't lost when the code repo lacks its report label.** The optimizer now adds the code repo's
report label to the issues it files, and `gh issue create` fails outright when a label isn't in the repo (`bugflow
labels` never ran there), which dropped the proposal with only a "couldn't post" in `check.log`. It's now filed again
with `bugflow-optimize` alone, as before the report label, and `check.log` says it was filed without the label and to
add it (or run `bugflow labels`) to have it triaged.

**The optimizer's proposals go to triage by themselves.** Its issues in the code repo were labeled
`bugflow-optimize` alone, and that isn't a report label, so none was triaged or reached the fixer until you added the
report label by hand. Each new issue it files in the code repo now also gets the label that makes it a bug report
there: `code_issues`' label (`audit`, say), or `bug_label` when the reports are the code repo's own issues. Triage
plans it like any report, and your 👍 sends it to the fixer; nothing is fixed before you approve it. Issues it files in
bugflow's repo, and comments, are unchanged.

**A merged fix's issue closes within minutes, even while the fixer is busy.** The close-out was the first session of
a run, but only a run that found the merge when it started: a PR that merged while a run was working through its
fixes waited until every fix that run had lined up was done (half an hour or more on a busy evening), then a minute
for the next check. The close-out is now a side job, like device data and local reviews: every check (every five
minutes, a minute after a run with work) starts it as soon as it finds a merged or closed fix, beside any run going.
It builds and tests main in a worktree of its own, `.claude/worktrees/bugflow-closeout`, kept from one close-out to the
next like the fixer's, so it never collides with a fix's; one goes at a time per repo, under `claims/closeout`, and
it never waits for one of the four side job slots. A fix's build and tests can still share the Mac with it (one
simulator, the caches), so a check that fails beside them decides nothing: the close-out leaves that issue as it is,
and the next run closes it out first, under its lock with nothing beside it (every other close-out waiting goes in
that same session, and no side job starts beside it), where a failure counts against the fix as before (so a good
fix is never handed back over a busy simulator). The two worktrees' resets take turns on the checkout's git
(`git.lock` in the repo's state). The menubar's merge step says "The fixer is
closing out the issue: checking main" while one is going for the issue, that it waits for the close-out going now
when another one has it, and that the next run closes it out first when a check failed beside another session. The
in-run housekeeping session is left with those close-outs and the owner notes (a PR still with findings after two
rounds).

**Pause optimizer shows only where the optimizer is on.** Like Pause installs, the menubar's Pause optimizer button
now shows only when some repo has the optimizer on (or while it's paused), as `bugflow status --json` now says per
repo (`optimizes`: bugflow.json's `optimize` isn't false).

**The optimizer files what only bugflow could fix in bugflow's own repo.** Its findings about the runner, its prompts
or the fixer's skill, which every repo would gain from, went only into its summary; now it proposes them as
`bugflow-optimize` issues in `danfoygel/bugflow` (`bugflow-issue-<n>.md`, `bugflow-comment-<N>.md`), as it does the code
repo's in the code repo: up to three a go in each, none repeating an open or recent one. It reads this bugflow
checkout's `bin`, `runner` and `plugin` to ground them, and since bugflow's repo is public, the runner refuses one that
names the app or its repos, or cites a `#N` (which there would link to bugflow's own).

**`bugflow update` no longer misses a runner job that `launchctl list` alone says is going, now and then.** Under
`pipefail`, `grep -q` quitting at the job's `PID` line could fail the pipe, so the job was reloaded partway.

**Pause optimizer.** The menubar's pause row has a third button, **Pause optimizer** (`bugflow pause optimizer`),
beside Pause fixer and Pause installs: it stops the optimizer alone, while the fixes go on. An optimizer session
going finishes, and no run starts another, by hand or launchd's, nor asks GitHub whether it's due, until **Resume
optimizer** (`bugflow resume optimizer`); the first run after that starts it if it's due. `bugflow status` says it's
paused, and so does the menubar icon's tooltip. `bugflow pause` and `resume` with nothing named now cover all three.

**The menubar no longer lists every merged fix as missing from every device at startup.** Its first read of the
devices runs before `bugflow status` has named any fix, so it answers which builds have none of them; until the next
read (after a status that can take minutes, then the devices' check of every listed fix), each merged fix of the last
30 days showed "next update" on every device, even ones that had it. The menubar now keeps which fixes each devices
answer was asked about: a fix it wasn't asked about, and that merged before it, is neither listed nor counted as
everywhere, and a "Checking which devices have N fixes…" line stands in for it until the answer comes. A fix merged
after the devices answered is still listed at once, since none of them could have had it.

**A 👍 counts unless a session may have made it.** A 👍 given while any of the runner's sessions was going, in any
repo on the Mac, didn't count, since a session posts as you: so while the fixer was busy on another bug, your 👍
failed, and "👍 That didn't count" came only once every session was over, half an hour later on a busy morning. Now a
session holds a 👍 back only when its log (its subagents' included) shows a tool call that could post a bare 👍 or a
👍 reaction, anywhere, or there's no log to tell (one still going, until its log is written a minute past the 👍);
one that only fixed, reviewed or commented doesn't. Start lines in older `runs.log`s, with a colon after the session,
now pair with their end lines and logs.

**Your own PR's findings are a Claude session's while its Auto-fix is on.** The menubar showed "Review findings for
you" in red on every one of your own PRs with findings, even one whose Claude Code session had Auto-fix on and was
already addressing them. bugflow now reads the desktop app's session files on this Mac and, for a PR bound to a session
with Auto-fix on (not archived, touched in the last week, its last turn not waiting for you, the app running), shows
its findings, failing checks and conflicts as the session's: yellow, "Its Claude session's Auto-fix addresses the
review's findings", its tooltip "left to its Claude session" rather than to bugflow, left out of "N for you", and in `bugflow status` under "Waiting on a Claude session's Auto-fix".
Findings or failing checks the session hasn't been active since, 30 minutes after they came, are yours again, and so
are conflicts once it's been idle for a day (GitHub doesn't say when they came); a PR with any of these left to you
is yours in `bugflow status` too, as the menubar counts it. What's still yours now says what to do: "Review findings to fix", with
why when a session is bound ("its Claude session is waiting for you", "seems idle").

**Your own merged PRs stay in an app's list until its devices have them.** The menubar kept a merged change listed
only when it was a fix (as its bug report), or in bugflow's own repo: in an app whose updates are on, a PR of your own
left the list the moment it merged, though the devices didn't have it yet, so the device line said some needed an
update with nothing listed to say which change. Now every PR merged into such an app in the last 30 days (yours, a
bot's) stays listed with its device lights, as a fix does, until every device that isn't held has its merge commit.
The menu counts these as "merged", not "fixed". It's one more list in the menubar's one GitHub query per refresh, for
apps with updates on only.

**A step's tooltip says where it stands.** The menubar's step tooltips named each step as if it were done ("Reviewed:
Claude reviews the latest push" while the review was still going). Now the name follows the light: "Reviewed" once
it's done, "Reviewing" while it's under way, "Review, left to bugflow" when it's yellow but only waiting on bugflow
(the fixer's turn, or its next check: "Merge, left to bugflow: The fixer merges main in"), "Review, waiting on you",
"Review, not yet" or "Review, skipped", and the same for every step. The runner marks the steps under way (`going` in
`bugflow status --json`).

**A fold can't drop a changelog entry.** Before it pushes, the Release workflow's fold now checks that every entry it
took out of `changelog/unreleased/` has its text in the new CHANGELOG.md, so a fold that deleted one without writing it
in would push nothing.

**A changelog entry the fold would refuse fails its own PR.** The Test workflow runs `.github/changelog.py check`, so
an entry that is a symlink or holds a heading or an HTML comment is caught before it merges, rather than stopping
every fold after it until it's fixed. And the fold's commit, which is what it pushes, is what gets checked for
changing nothing but CHANGELOG.md and the entries it took out.

**A fix GitHub closed at the merge waits for the devices too.** When a fix's bug reports are in a separate repo, the
fixer wrote "Fixes owner/bugs#N" in its PRs, so GitHub closed the issue the moment the PR merged. The close-out only
looks at open issues, so none ran: no "✅ Fixed" comment, `pr-open` left on, and the menubar, which took the fix's
merge commit from that comment, stopped listing the fix even while a device still lacked it. Now the menubar falls
back to the PR in the issue's "Fix ready" comment, for an issue GitHub closed as completed within two minutes after
its PR's merge; the runner closes out such an issue from the last 30 days that the fixer hasn't commented on since (the
check and the "✅ Fixed" comment, without closing it again; if the check fails, a note and the labels off, but it stays
closed for you to decide); and the fixer never writes a closing keyword before an issue reference, in any repo.
Close-outs in one run can share one check of main; a failure is set aside for a fix only when re-running it twice shows
the same failure just before the fix merged, or that it passes at the fix's merge (a flaky result, a different failure,
or an old commit that won't build counts against the fix; only checks that test are re-run, never one that installs or
deploys), and a "✅ Fixed" names each one. Fixer sessions can no longer run `gh issue reopen`.

**The menubar refreshes in about a second.** A refresh (`bugflow status --json`) took around 40 seconds with five
repos: it made each repo's GitHub reads one after another, ~37 `gh` calls in all, with a `gh pr view` and a reactions
call per PR. Now it asks GraphQL for each list (open issues, open PRs in three parts, closed issues), every repo's at
once over one HTTP/2 connection (curl, with gh's token; gh for whatever curl doesn't get). The closed issues and the
merged PRs their fixes name are kept in `status.cache` in each repo's state directory: between whole reads, once an
hour, only the issues updated since the last refresh are read. And the app updates' status is read alongside, not
after. What the menu shows is unchanged.

**Changelog entries no longer conflict.** Every branch put its entry at the top of CHANGELOG.md's Unreleased list, so
branches made in parallel conflicted there whichever merged first. Each change now adds its entry as a file of its own
in `changelog/unreleased/`, and the Release workflow moves them into CHANGELOG.md, newest first, once main's tests pass
(`.github/changelog.py fold`).

**Only the sessions that write code wait their turn.** A fixer run went through its jobs one at a time, and while it
went (a fix can take an hour or two) later checks did nothing, so device data and local reviews sat queued behind
fixes they had nothing to do with. Now only housekeeping, reviews of open PRs and fixes, which work in the fixer's
worktree, go one after another. Device data and the local review of a push nobody reviewed start as soon as a check
finds them, beside the run's sessions or a run already going, each under a claim on its issue (`claims/` in the
repo's state): a check never starts one twice, a review or fix of the same issue waits for a later run rather than
go beside it, and at most four go at once per repo. The menubar shows every session going, and `bugflow update`
waits for these too (`--interrupt` lets them finish rather than stop them).

**A device's light blinks only while it's being installed on.** In the menubar, a device's yellow light blinked
whenever the fix wasn't on it yet, though usually it was only waiting: for the next update, to be locked, to come
back on the Wi-Fi. Now that light is steady yellow, and it blinks only while an install (the updates', or one by
hand) is putting a build on that device; its tooltip says "installing now". The install lock names the devices it's
installing on, and the menubar reads it every few seconds.

**The menu's tooltips show, every time and quickly.** In the menubar window, hovering a step's light, a device's
light, an item's number or title, an app's line or the last run showed nothing, or AppKit's tooltip only some of the
time and a second or more late: the window is a panel of an app that isn't active, where SwiftUI's `.help` shows
nothing (except on a button). Those tips now show in a small window of their own under the pointer, after 0.3 s, and
at once when moving from one to the next.

**A PR that conflicts with main doesn't blink "reviewing".** In the menubar, a PR pushed since its last review showed
a yellow, blinking review light ("Claude reviews the latest push") even when it conflicted with main, beside the red
"Conflicts with main" that made it yours. But GitHub starts no workflow on a PR with conflicts, so no review was
coming. Now its review light is not reached yet: "Reviewed once its conflicts with main are resolved", or, on a fix PR
the fixer is merging main into, "Reviewed once the fixer merges main in".

**No icon row over a repo's items.** The menu no longer puts a row of step symbols (and the phone for the devices,
the Mac for bugflow running here) above each repo's strips: every light already carries its symbol and names it in
its tooltip.

**bugflow shows what's running here.** In the menubar, bugflow's own repo has a column, as an app's devices do, for
the bugflow running on this Mac: the checkout launchd runs. A merged fix, or any other merged PR (yours, a bot's), stays
listed after it merges, red ("not running here yet: bugflow update") until `bugflow update` brings that checkout to a main with its
merge commit, then leaves the list. Its tooltip names the checkout and the commit it's at.

**Nothing the fixer is on waits on you.** In the menubar, an item the fixer was running on could still show a red
step and a red caption, and count toward "for you" and the menubar icon's number: GitHub's side, asked every few
minutes, said it waited on the owner (conflicts with main, say) while the run was dealing with it. While a run is on
an item, its red steps now show as in progress ("The fixer is on it", with what they said before in the tooltip),
and it isn't counted as waiting on you. The menu asks GitHub again when the run ends, so whatever is still yours
turns red again then.

**Run times leave out the Mac's sleep.** With the lid closed, a run goes on only in Power Nap's short wakes (about 45
seconds every 15 minutes), so a review that took two minutes of work showed as 31 minutes in the menubar, and a fix as
over an hour and a half. Each start and end line in runs.log now says how long the Mac had slept since it booted
(`; asleep <seconds>`), and the menubar's run times (Took, the ticking clock of a run going now, "Running …") and the
optimizer's digest take the sleep out. Runs from before this still show the clock's time.

**Fixer runs name their step.** The menubar's Fixer runs window has a Step column: the state machine's step each
session took or will take, Close out, Address review, Fix, Device data, Review, Risk check or Optimize, with the
arrow it is in its tooltip. Only the tier said it before, and a small or large tier is a fix, a device-data pull or
an answer to a review alike. The selected session's header and the menu's last-run line name it too.

**The menu asks GitHub each time it opens.** It asked only every 3 minutes, so a PR could show "Checks passed" and
"Ready: merge it" for minutes after a push started its checks again. Now opening the menu refreshes it too, and
"Updated" counts from when it began asking GitHub, not when the last repo answered (a status of several repos takes
a while).

**Each light's tooltip shows again.** In the menubar, hovering a step's light, a device's light or an item's number
showed the issue's link instead of its own tooltip (the step's name and why, where the device stands). Each now shows
its own; only the title shows the link, and a click anywhere on the row still opens it.

**A fixer run going blinks.** In the menubar, the card for a fixer run going had a still orange ladybug, and a row
the fixer was on had only its hammer light, which blinks the same when the fixer just hasn't started it yet. Now the
run's ladybug is yellow and blinking, like the lights of a step bugflow is on: on the card, and beside the caption of
the row it's working on.

**Triage started by another workflow runs.** A code repo's nightly audit starts triage for each issue it files (an
issue its token opens starts no workflow), but `claude-code-action` refused those runs: a manual run started with a
workflow's token comes from the `github-actions` bot. Triage now allows that bot, for manual runs only, so the
audit's issues get a plan to 👍 and reach the fixer. A run a bot starts triages only an issue that bot opened (with
the bug label, if there is one): never one someone else wrote.

**A held device no longer keeps a fix listed.** In the menubar, a merged fix's light for a held device was red and
kept the fix on the list ("held: dan") after every other device had it. Now a held device's light is grayed out (its
tooltip still says it's held), the caption leaves it out, and the fix leaves the list once every device that isn't
held has it. While a device is held, the count of fixes on every device, and the empty list's line, say "every
device that isn't held".

**A 👍 that didn't count says so.** A 👍 given while any of the runner's sessions was going, in this repo or another
on the Mac, doesn't count (a session posts as you), but nothing said so: the PR just sat at "Waiting for your 👍". Now,
once no session is going, the runner comments "👍 That didn't count" on the PR, with the 👍's time, so you give
another; once per 👍. The "Waiting for your 👍" comment says the rule covers every repo's sessions, not only a fixer
run of this one.

**The fixer looks for its own optimizations.** Once 10 of the fixer's PRs have merged since its last go and a day has
passed (`optimize` in `bugflow.json`: `min_fixes`, `min_hours`, and its `model`, `effort` and `budget_usd`; `false`
turns it off), a fixer run ends with an optimizer session. It reads a digest of the repo's sessions since then
(`runner/bugflow.py digest`) and their streams, and proposes up to three issues in the code repo, each a change in that
repo that would make the fixer faster, cheaper or better, with the sessions and costs behind it. The session is
read-only (Read, Glob and Grep, and Write only to its proposals; no Bash or GitHub): the runner fetches its inputs and
files its proposals, labeled `bugflow-optimize`, refusing any that hold a token, an email address or a path on this Mac, or repeat a
recent one. It runs as part of the fixer's wakes, so it goes whenever the Mac is awake rather than at a set time; its
issues reach triage only when you label them. `bugflow labels` makes the label.

**A GitHub blip no longer fails a run.** When a `gh` read times out, drops its connection or gets a 5xx/429 from
GitHub, the runner waits a few seconds and asks again (twice) before giving up, so one slow API call no longer turns a
repo red in the menubar ("can't read GitHub: … operation timed out") or skips the fixer's check. An error in the
request itself (a PR that isn't there, no access) still fails at once.

**Bug reports in both repos.** An app with a bug repository can take some of its code repo's own issues as reports
too (the issues a nightly audit files, say): `"code_issues": {"label": "audit"}` in `bugflow.json`. Triage, called from
the code repo (`claude-triage.yml`), takes the issues with that label; the fixer's runs go through the bug repository's
reports and then the code repo's, each pass as if it were the only source (`bugflow sources`, `BUGFLOW_SOURCE`). The
code repo's issues are `<repo>#N` in the logs, session names, `bugflow status` and the menubar, and their fixes go on
`claude/issue-N-…` branches, so their numbers never meet the bug repository's. A fix PR merges by itself only from
its issue's own branch (`claude/bug-N-…` or `claude/issue-N-…`); one from any other is labeled `hold` for the owner.
`bugflow labels` and `bugflow check` cover both.

Triage called from a code repo whose `bugs_repo` is another repository now triages nothing there unless `bugflow.json`
has `code_issues` (with a `label`, in a public repo), and says so in its log. Before, it triaged every issue there as a
bug report. A repo that relied on that adds `code_issues`.

**The menubar shows each bug report as its steps.** Each repo lists its open bug reports and your own PRs, newest
first, each as a strip of the workflow's steps (triaged, approved, fixed, reviewed, checks, screenshots, merged):
green done, blinking yellow under way or left to bugflow, red waiting on you, with why in each tooltip and what it
waits on under its title. For an app with updates, a light per device follows: a merged fix stays listed until every
device's build has its merge commit (taken from the merged PR on GitHub, not the fixer's comment, whose full SHA can
be wrong), then drops off. `bugflow status --json` gains `items` (each with its `steps`, `caption` and, for a fix
closed in the last 30 days, `fixed`), and `apps status --json --contains <commit>…` says which of those commits each
device's build has. The menu is wider (540 points) for the strips.

**Triage retitles issues that outgrow their titles.** When a report's title is vague ("Crash"), names a symptom
the cause turned out not to be, or no longer fits after the thread changed the scope, triage writes a better one
(`./triage-title`) and the workflow retitles the issue. A title that's close enough stays, and so does one that
anyone with write access set by renaming the issue (a reporter's rename doesn't count). One over 100 characters, or
with more than words and plain punctuation (an @, a link, a domain), is left out, and the run's log says each old and
new title.

**A device the updates can't ask says why.** A phone restarted and not unlocked since can't be asked anything
(its developer disk image mounts only while it's unlocked), so the updates never installed on it, and said only
"needs an update": why went to launchd's `/dev/null`. It now shows as **not answering**, with the reason
(`bugflow apps`, `apps status --json`'s `unanswered` state, the menubar's App installs, with an orange dot), and
`apps.log` gets a line when it starts or its reason changes. A restarted phone's reason says to unlock it once on Wi-Fi.

**With `review.local`, the fixer reviews its own fix before it pushes.** The review was a session of its own after the
fixer's ended, and a round of findings resumed the fixer to address them. Now the fixer session prepares the review
(`bugflow self-review <worktree>`: the same inputs and prompt) and has a `bugflow-reviewer` subagent read the change
afresh (defined with `--agents`: only the file tools, on `review`'s model and effort, given nothing but the prompt
file), fixes what's real, up to two rounds of fixes with a review after each, and pushes the commit the last review
looked at. Those sessions' budget is their tier's plus `review`'s `budget_usd`, since the reviewer spends from it. The runner posts that review for the commit it looked at,
marked `<!-- bugflow-self-review -->` (its findings left go to the owner, not back to the fixer), once the pushing
session's stream shows the reviewer wrote that answer exactly from step 4b's one-line prompt, and runs only the risk
check, still a restricted session that never sees the fixer's, since its rating decides the merge. Any other push
(the owner's, a session cut short, or one a later check picks up, with no session stream to check) gets the runner's
review as before. The menubar's Fixer runs shows
the runner's checks under the run whose push they checked, and needs macOS 14 for it.

PRs that change what's on screen show it, and merge only on the owner's 👍:
- **Screenshots are required.** A PR that changes what the app shows has screenshots of it working (or a recording),
  from the fixer and from `shipit` alike. One that can't get any, for whatever reason, isn't opened without them
  quietly: it's labeled `needs-screenshots` and put on hold with a "⏸ No screenshots" comment saying why and what
  would help, and waits for the owner. Their reply sends it back to the fixer to take them as it says.
- **The review says which PRs change the screen**, on a new **On screen:** line in its summary (yes, with
  screenshots / yes, with no screenshots / no), so a fix the fixer didn't label still waits: one the review calls on
  screen with neither label goes back to the fixer once, then stays on hold. A summary without the line fails
  closed: the PR waits for the owner's 👍.
- **A 👍 merges.** A low-risk fixer PR on screen, once its review looks good and its checks have passed, is labeled
  `awaiting-approval` with a "👀 Waiting for your 👍" comment, and the runner merges it once the owner reacts 👍 to
  the PR or comments just 👍 (anything more is feedback for the fixer). The same 👍 merges a fix on hold without its
  screenshots. A 👍 counts only after the first review of the PR's latest commit, never one made while a runner
  session was going, for any repo (the fixer posts as the owner; a session started by hand isn't logged, and only its
  instructions keep it from a 👍), and never on a high-risk fix:
  those, and `hold` (a change to `.github/`, a skipped
  test, a fix of a broken main), stay the owner's to merge. Low-risk fixes with nothing on screen merge by
  themselves as before.
- `bugflow status` and the menubar show the two new waits on the owner, "👍 to merge" and "On hold" (no
  screenshots), and `bugflow labels` makes the two labels.

Fixer sessions cost less and wait less:
- **No skills or Workflow tool in fixer sessions** (`--disable-slash-commands --disallowedTools Workflow`). Every
  session's first message listed every skill on the Mac, about 10,000 tokens it wrote to the cache afresh each time,
  and no fix had used one. With skills off, the Workflow tool's description takes in most of that instead, so it goes
  too (the fixer had never used it): about 9,000 tokens less per session, measured.
- **The instructions are read from the prompt cache.** Each session's ~11,000 tokens of instructions came after the
  lines that name its job, so the cache never matched them, and every session wrote them (and its tools) afresh:
  about 32,000 tokens at the cache-write price before its first step. They now go at the end of the system prompt,
  with its per-machine parts (git status, the date) moved to the first message (`--exclude-dynamic-system-prompt-sections`),
  so a session within the hour of another reads them. A resume keeps them: Claude Code reuses a session's system
  prompt (`--system-prompt-snapshot on`, so a setting can't turn that off) until the conversation is compacted, and the
  resumes pass them again, from the session's `.instructions.txt` beside its log, for after that. The saved
  `.prompt.txt` still has both.
- **A session stopped twice for bugflow's update kept its budget.** Its spending added the second go's cost to the
  first's, but Claude's figure for a resumed session is its total so far, so the first go counted twice and the next
  resume got too little of its budget, or none.
- **No MCP servers in fixer sessions** (`--strict-mcp-config`, as the local review's already had): they work through
  Bash, and the owner's connectors (mail, drive, calendar, the Xcode server) only lengthened the prompt and made its
  tools vary from session to session, which broke the cache too.
- **The simulator stays booted from fix to fix.** The fixer left `bugflow-<app>` shut down after each fix's
  screenshots, so the next booted it again; the runner now shuts it down once the run ends.
- **No disk-wide searches.** The fixer is told where dependencies' code already is (the build folder's
  `SourcePackages/checkouts`, `node_modules`); a fix had spent four minutes on two `find /` runs looking for a Swift
  package's source.
- The README's `verify` example, and `bugflow-setup`, build the simulator app with `ARCHS=arm64`: a build for
  `generic/platform=iOS Simulator` compiles x86_64 as well.

The menubar's Fixer runs counted a resumed session's cost again at every round: Claude's result gives a session's
total so far, so a fix with two review rounds at $0.49, $0.55 and $0.62 added up to $1.66 for a session that cost
$0.62. Each round now shows what it added ($0.49, $0.06, $0.07), and the totals, past runs' included, add those.

Fixes take less time: most of a fix's was waiting on builds, not on Claude (in a small fix, Claude's own share was
about a tenth). Three changes:
- **Warm builds.** The fixer works in one worktree per repo, `.claude/worktrees/bugflow-fixer`, kept from run to run,
  each fix on a branch of its own in it, instead of a new `bug-<n>` worktree per fix that built the whole app from
  nothing (a first build took a median of two minutes, against seconds for a warm one). Before each session the
  runner resets it to a clean, detached `origin/main`, which leaves its git-ignored build folders alone; the fixer
  started by hand uses `bugflow-fixer-hand` instead, so the runner never resets a worktree from under it. What a
  stopped session left there (uncommitted work, or commits on a detached HEAD) is kept under `refs/bugflow-left/`
  before the reset (for 30 days), and `check.log` says so; if it can't be kept, there's no reset, and no
  housekeeping, review or fix session starts until it's clean (`check.log` says so, once). With thousands of new
  files, the top-level folders holding most of them are taken for a build folder the repo doesn't ignore and left out
  (`check.log` says to ignore them); every other new file is kept. Reviews, conflict merges and the check of main
  after a merge use it too; an older fix's `bug-<n>` worktree is removed when its branch is next needed, or when its
  issue closes, and only when nothing on it is uncommitted (or unpushed, for a review); a review leaves a PR whose
  old worktree holds such work to the owner.
- **`bugflow verify [<dir>]`** runs the repo's `verify` commands (main's, so a fix can't change its own) in one go,
  each command's output to a log, with a line per command, the end of each failing one's log and one exit code, and
  never two at once in a worktree (they'd share its build folder). A `verify` entry can now be an object, `{"run": …,
  "if": "<path regex>", "parallel": true, "note": …}`: `if` runs it only when the change touches a matching path,
  `parallel` runs it alongside the commands after it (tests beside the app's build). Run `bugflow update` on the Mac
  before a repo's `bugflow.json` uses the object form: an older runner rejects it, and stops fixing that repo
  (bugflow's own config stays strings for now, for that reason). A string whose `# note` says when it applies is left
  to the session, as before, and then verify exits 2, not 0: a pass with checks still to run isn't a pass. An `if`
  counts a moved file's old path too, and when git can't tell what changed, the command runs. The fixer verifies with
  it in the foreground and waits for the tool's notice when a build runs long, rather than polling: a poll loop
  waiting for an app that a failed build never made had cost a run ten minutes, and waiting on `pgrep xcodebuild`
  waited on other sessions' builds too.
- **Screenshots without the waiting.** A before shot comes from the same worktree, taken at `origin/main` before the
  fix (or after it, by switching back), instead of a second worktree that built from nothing. A screenshot waits on
  the app's sign that the screen is up where the `Fix` notes give one, not a fixed `sleep`, and `bugflow-setup` asks
  for that sign along with the launch argument that opens a screen.

Builds take each of your own Swift packages at its newest version: an app that depends on a package of yours by
`upToNextMajor` (BugFiler, say) gets each new minor and patch version at its next build, as it means to. Before, the
updates' checkout and the fixer's worktree, kept from build to build, stayed on the versions their first build
resolved: the untracked `Package.resolved` pinned them, and with that gone, the build folder's `workspace-state.json`
still did. Before each update's test and build, and each `apps install` build, the pins of packages from the repo's
own GitHub account (its origin's, else `code_repo`'s) are dropped from each untracked `Package.resolved`, with the
build state it's for, and the packages resolved anew (`apps.log` says which changed). Every other package keeps its
pin: a third-party release, which would run its code on the Mac and reach the family's devices with no commit to
review, comes in only when you update it in the repo. When the packages can't be resolved (no network, GitHub down),
everything goes back and it builds with the versions it had, so an update never makes main look broken. The fixer's
worktree is updated the same way after its reset before each session. A `Package.resolved` the repo commits is its
own choice of versions and stays whole.

In the Fixer runs window, a fix's review round shows as its own run. A fix whose local review has findings is resumed
in the same session, and the window took both for one: the round that was going showed the fix's start time,
duration, cost and summary, not "Running…". Each start in `runs.log` is its own row now, with its own end. A run's
watch window shows the whole session, each resumed round under a "Round N" line, and shows it as running while any
round of it is going. Rebuild the menubar app (`menubar/build.sh --install`) to get it.

In the Fixer runs window, a run that's going shows how long it's been at it in the Took column, ticking each
second ("6m 12s"), instead of "–".

`bugflow update` brings the Mac's bugflow up to date: it quits the menubar app, fast-forwards the checkout to origin's
main (never merging: a checkout with commits of its own stops, and says so), lists what came in, and rebuilds and
reopens the menubar app. If the pull or the build fails, the app stays off, so the failure is visible rather than the
old app carrying on. It won't update under a fixer run that's going (that run would mix old and new code): it says which
repo's and changes nothing, unless `--force`. While it pulls, launchd's fixer runs and app updates are paused. It also
rewrites and reloads each launchd job whose plist differs from what the new version writes, keeping its `BUGFLOW_HOME`
and keychain item; a job that's going is left for the next update, one that runs another checkout's bugflow or that you
unloaded is left as it is, and a plist that won't load is put back so the next update tries again. Only launchd's "no
such service" counts as unloaded: any other failure to ask launchd about a job stops the update. A pause you make while
it runs stays, as does one an update left when it was killed (it says so: `bugflow resume` lifts it); a second update
while one is going stops and changes nothing. `bugflow install` now says what a job that won't load was left as: the old
one back, not loaded (a first install), or off. A Mac installed before `run --wake` still started every fixer run and
app update as one by hand, so Pause fixer and Pause installs didn't stop them: run `bugflow install` once (an update
from an older version can't do it for you), and from then on `bugflow update` keeps the jobs current.
`bugflow update --interrupt` doesn't wait for the run to end on its own: it asks the session going to stop, and a hook
ends it at the end of its current tool call; once it has, `update` goes ahead, and launchd's next run (within a minute)
resumes the session where it left off before anything else. The issue stays labeled `fixing` meanwhile, so nothing else
picks it up. A session whose issue was closed or unapproved meanwhile isn't resumed (`check.log` says so), nor is a fix
whose issue got its PR (`pr-open`), and a resumed session gets only what's left of its budget. A session not resumed
within a day (the fixer paused, the update failed) is given up: its issue goes back to you with the usual "Fix stopped"
comment, once GitHub can be reached. Only the checkout it ran in resumes it; another checkout of the same repo gives it
up once it's a day old, or once it's an hour old and that checkout is gone. It works on runs started after this change,
not on one already going.

The menubar app has **Pause fixer** and **Pause installs** buttons, under its title, and `bugflow pause | resume
[fixer|installs]` does the same from the command line (both when neither is named). Paused, launchd's fixer runs or
app updates don't go: a session or install that's going finishes, and nothing new starts (a run with more jobs lined
up leaves them for the next one, merges of low-risk fixes and local reviews included) until you resume. Running the
fixer or installing by hand still works. A pause is a file in `$BUGFLOW_HOME`, `fixer.paused` or `apps.paused`;
`bugflow status` and `bugflow apps` say when one is there.

A main that doesn't build goes to the fixer straight away. When the app updates can't build main (or its tests fail),
and the repo has the fixer on this Mac, they file an issue in the bug repo labeled `broken-main`, already approved and
`size-small` (and with the repo's `bug_label`), with the end of the build log, or in a public bug repo only where
the whole log is on the Mac. Triage leaves it alone; the fixer makes main build again, fixing forward (two PRs that
each built alone and don't fit together, usually). Its PR is reviewed and risk-rated like any fix, but never merges by
itself: nobody approved the work, so it's labeled `hold` for you. If main builds again before the fixer gets there, or
the failure is the Mac's rather than the code's, the fixer closes the issue. One per broken stretch: nothing more is
filed until main builds here again, and the notification about the failed build opens it. `bugflow labels` creates
the label, and the updates do if it's missing.

A fix whose code says "doesn't fit (…)" in a comment merges by itself again. The check for a skipped or singled-out
test read the words "fit (" as Jasmine/Jest's `fit(` and held the PR for the owner; `fit(`, `xit(`, `xtest(`,
`fdescribe(` and `xdescribe(` no longer count on a line that is only a comment, or as a method, called
(`model.fit(X, y)`) or declared with the file's own language's keyword (`func fit(` in Swift or Go, `def fit(` in
Python or Ruby, `fun` in Kotlin, `fn` in Rust, `function` in JS/TS). Anywhere else on a line, including after other
code or after a block comment that closes on it, they still hold the PR, and so does declaring one in a JS/TS test
file, where it would shadow Jest's own.

A fix PR with screenshots of the fix in its body is labeled `screenshots`, so you can find or filter the ones to look
at. The fixer adds it when it opens the PR, or when a review round adds the first screenshots, and creates the label
if the code repo doesn't have it yet; `bugflow labels` creates it too.

Fix screenshots take less time. The fixer takes the after shots from the fix's own worktree, reusing the build its
checks just made, instead of from a copy that builds from nothing; it starts a before shot's build in the background
as soon as it knows it needs one; and it keeps a simulator of its own per app, `bugflow-<app>`, shut down between
fixes rather than created and deleted each time. `bugflow-setup` now asks for a quick way to open any screen with
sample data (a debug-only launch argument, say) in `bugflow.md`'s `Fix` notes, and offers to add one where the app
has none; a fix that has to work out its own says in its issue comment what would have saved it the trouble. The
shots are taken on a detached HEAD after the whole fix is committed, so code added only for them (marked
`BUGFLOW-SHOT`, reset away after them, and checked for before every push) can't reach a fix branch; and the simulator gets a clean install of the app for each fix.

The fixer and the app updates pace themselves: each checks again a minute after a check that did something, and five
minutes after one that didn't (they were every 5 and every 10 minutes). For the fixer, doing something is a repo
having work, and its minute counts from when that work ends, so a fix's review and merge follow it closely (the very
jobs the last run had, which didn't clear, wait the five minutes: a job that keeps coming back doesn't start a session
every minute); for the updates, it's a pass that built main or installed it (a failed install is tried again at the
five-minute pace). launchd now starts both every minute with `--wake`, and
each goes ahead only once the time in `runner.next` or `apps.next` (in `$BUGFLOW_HOME`) has come; `bugflow run` and
`bugflow apps run` without it still run right away. Run `bugflow install` again to switch over.

The menubar's **Install now** no longer stays greyed out on a phone that's back on the network: `apps status --json`
asks devicectl which devices are on the network as it reads (a quick list that wakes no phone), instead of going only
by the last pass of the updates, up to 10 minutes old, and a device on the network now shows as seen now. A device
whose connection is still coming up ("connecting", as it does when DeviceSquad or anything else asks it something)
counts as on the network for Install now too (not for the updates, which wait for it to be up). devicectl's answer
also turns Install now off: a phone it doesn't list has left (a locked one on the same Wi-Fi is still listed), even
if the updates saw it within the half hour, which now counts only when devicectl can't say.

Every device in the menubar's App installs window has an **Install now** button (it was **Install main**, on held
and waiting devices only): after asking, it puts main on that device at once, whatever's on it, through `bugflow apps
release <device> --install`. It's greyed out on a device the updates haven't seen on the network in the last half
hour (a held one keeps it, since the release counts either way); `apps status --json` gives each device a
`reachable` for it.

Every fix PR shows the fix working in screenshots of the app, in a **Screenshots** section of its body: cropped to
what matters, with a red box around the change where it's easy to miss, a before (from main) and after side by side
where the fix only shows next to how it was, and a short video or GIF only when stills can't show it. They live on a
branch of their own beside the fix's, `<fix branch>-screenshots` (pushed with `[skip ci]`), so they never reach main,
and the fixer retakes them when review changes what's on screen. Say in `bugflow.md`'s `Fix` notes how to run your
app from a worktree and screenshot it, and with which sample data; without that the fixer works it out from the
project. A change with nothing on screen shows its effect another way (the command's output) and says why.

A phone no longer drops off the updates, as "not installed", on one bad answer: devicectl sometimes answers a phone on
Wi-Fi with no apps at all and calls it a success. An empty answer that contradicts the last look (which found apps,
or came before an install from here) now only counts once the phone has answered empty for an hour; until then the
last look stands and each pass asks again. The log line when a phone says it lacks the app just before an install now
reads "not installed, asked again next pass" (it always was), not "left alone".

A PR waits on you only once its GitHub checks have finished: while any is still running (the Review workflow's
two-minute wait included), `bugflow status` and the menubar show it as **Waiting on the checks**, not as yours to
merge, fix or resolve. The "Claude review" status's own failure is still read as review findings.

The fixer fixes its PRs' failing checks: a check on a fix PR's head commit that finished without passing gets a
review session (after any merge conflicts, which come first), which reads the failed logs and fixes the cause in the
code or tests (never by skipping or weakening a test or editing a workflow), or reruns a failure the PR didn't cause
once, and says what it did in a **🛠 Checks fixed** comment. When it can't, a **⚠️ Checks not fixed** comment leaves
the PR to you until something new is pushed, as do 3 tries. Failing checks on your own PRs, or ones the fixer left,
show as yours: **failing checks**.

A low-risk fix no longer merges by itself before its checks pass, and bugflow's runner on your Mac is now what merges
it. The Review workflow no longer merges at all (its `merge` job is gone: its token can't read check runs without a
`checks: read` that callers don't grant, and asking for it would fail their runs). The local review merges a fix
right away only if its checks have already passed; otherwise the runner's 5-minute check merges it once they all have,
with no Claude session, provided it's still the fixer's (your PR, from a branch in the repo, named by your **Fix
ready** comment), labeled `risk-low`, its latest review and then its risk rating are both of the head commit and say
looks good and low, and its "Claude review" status on the head is a success (`reviews.log` records it). A commit with no checks on it yet, besides "Claude review", is too
early to tell, not passed. Only reviews posted by the Review workflow (`github-actions`) or by you with the local
review's mark count, there and wherever bugflow reads a review: the mark alone, which anyone who can comment could
type, no longer does.

A fix never merges by itself when it changes anything under `.github/` (workflows, and `bugflow.json` and
`bugflow.md`, which steer later reviews) or other CI and test-runner config (`.circleci/`, `.gitlab-ci.yml`,
`fastlane/`, `Makefile`, `conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg`, jest/vitest/karma config, Xcode test
plans, a `test` script in `package.json`, a `testTarget` in `Package.swift`), deletes a test file, takes out more test definitions than it adds, or adds a
skip or focus marker (`@unittest.skip`, `skipTest`, `pytest.mark.skip`, `XCTSkip`, `it.skip`, `.only`, `xit`,
`t.Skip`, Rust's `#[ignore]`, `@Disabled` and the like), however its review and rating went. A test loosened
rather than removed or skipped still gets past it: that's the review's to catch. Checked in code from the PR's files, not
only asked of the fixer: such a fix gets the `hold` label and a **✋ Not merging automatically** comment saying why,
and shows as yours to merge. Nothing to change in the callers; the workflow's half reaches them when `v1` moves (by
itself, once main's tests pass). Rebuild the menubar app (`menubar/build.sh --install`) to see the new groups by
name.

The Review workflow checks out the PR's head commit by sha, as the local review does, not `refs/pull/N/head`, which
can still be the previous push for a few seconds after a new one. A `/review` posted right after a push (as the fixer
does) reviewed the new code but set the "Claude review" status, rated the risk and tried the merge on the old commit;
the merge was refused ("Head branch was modified") and, with the push's own run standing down for the `/review`,
nothing retried, so a low-risk fix that looked good to merge sat open. The review and risk prompts now read the diff
with `git diff origin/main...HEAD` rather than `gh pr diff`, which shows the live head, so the verdict is about the
commit it's recorded on; and the merge job skips quietly, instead of failing, when the head has moved past the
reviewed commit (that push gets its own run).

The app updates install only while a device is locked, so they never quit an app under someone using it. A device
that's due but unlocked (or doesn't say) shows as **waiting for the device to be locked** in `bugflow apps` and the
menubar's App installs, and gets main at the first pass (every 10 minutes) that finds it locked. **Install main** on a
waiting device, or `bugflow apps release <device> --install`, installs now anyway; installs by hand never wait. Once a
device has been found unlocked on 3 different days (one with no passcode never reads as locked) a daily notification
says so. Rebuild the menubar
app (`menubar/build.sh --install`) to see the waiting state.

The menubar's Fixer runs window lists the sessions still to come above the runs: **Queued**, the ones the run going
now has lined up (in the order it'll take them, the next just above the run going), and **Next check**, approved
issues it didn't find (approved since it checked, or with no run going), which the next check will start. The runner
keeps its lineup in `run.lock/queue`, taking each off as its session starts. Rebuild the menubar app
(`menubar/build.sh --install`) to get it; the queue shows from the first run after the update.

The risk check is Claude's call alone: `risk.paths`, `risk.names` and `risk.names_skip` in `bugflow.json` are gone, so
a change no longer rates high just for touching a sensitive path or naming a sensitive identifier. That includes
`.github/` and `.claude`: a fixer PR that changes a workflow or Claude's settings merges by itself if Claude rates it
low (the prompt says to rate workflows and build settings high, but nothing enforces it). Leftover `risk` keys are
ignored without a warning, so before moving `v1` or pulling this into the local review, move what your patterns
covered into the `## Risk` section of `.github/bugflow.md`, by path. A missing or unclear answer still rates high, and
so does every PR in a repo with no `bugflow.json` on main.

A high risk rating now explains itself. Instead of a line saying a change could affect privacy, the 🛡 risk comment
has a section per concern: what the code did before and does now (`file:line`), the concrete impact (which data,
whose, where it ends up, who could see or change it), why it's risky, how to verify it and how to mitigate it. The
risk check is told to trace the change through its callers and data rather than rate from file names, and gets as many
turns as the review (80) in the Review workflow. The comment carries the whole analysis, not just three bullets.

An approval now relabels the issue `recommend-fix`, whatever triage recommended: a 👍 with a change ("👍 remove it")
on a question triage recommended closing used to leave it `recommend-close` while the fixer built it. Not while it's
`needs-device`, whose `recommend-investigate` the fixer takes off to re-run triage.

The menubar shows **Open all** next to an app's name whenever any of its items are waiting for you: it opens
each of them (the issues, then the PRs) in its own tab of your default browser. Rebuild the menubar app
(`menubar/build.sh --install`) to get it.

Triage can hand a report to the fixer when the answer is on a device: which app it was, what a phone stored or logged.
Instead of guessing (or asking you to go and look), it posts **Needs device data** with what to pull, labeled
`recommend-investigate` and `needs-device`; the fixer on the Mac pulls it, comments "📱 Device data" with what it found,
and takes both labels off, which runs triage again to plan from the findings. If the device can't be reached it says
so and leaves the issue to you (add `needs-device` again to retry). It's on for a repo once its `.github/bugflow.md`
has a `## Devices` section saying how to read the devices (in [`templates/bugflow.md`](templates/bugflow.md)), and
needs the new label: run `bugflow labels <checkout>`. Plugin 0.5.0, for running the fixer by hand.

A held device in the menubar's App installs window has an **Install main** button: after asking, it overrides the
hold, whatever it is (a branch under test, a hold by hand, a build from Xcode), releasing the device and installing
the updates' build of main on it right away (built first if need be). From Terminal: `bugflow apps release <device>
--install --app <checkout>`. Rebuild the menubar app (`menubar/build.sh --install`) to get the button.

A `shipit` skill in the plugin (`/bugflow:shipit`, or "ship it" in a session), for any repo: it makes the fix the
session proposed, merges the latest main (never pushing to a merged PR's branch), runs the repo's `verify`, commits,
pushes and opens or updates the PR for Claude's review. A repo's conflict and commit rules go in an optional `## Ship`
section of `.github/bugflow.md` (in [`templates/bugflow.md`](templates/bugflow.md)). It replaces ScreenThyme's own
`ship` skill, which Claude Code's built-in `/ship` now hides; there's no install step, since the app updates install
main on the devices after the merge. Plugin 0.4.0: run `claude plugin marketplace update bugflow` and `claude plugin
update bugflow@bugflow` to get it.

Every PR the Review workflow reviews now gets the risk check too, not just the fixer's: your own PRs are labeled
`risk-low` or `risk-high`, with the reasons in a 🛡 Risk comment, so you know how closely to look. On them the rating is
for information; what merges by itself is unchanged (only the fixer's PRs, when low risk, the review looks good and
nothing holds them). It's a second Claude session on each of your PRs' reviews. The label descriptions say so after
`bugflow labels`. Nothing to change in the callers; it reaches them when `v1` moves.

The menubar's ladybug gets an orange dot when a device needs an update (any app's line in the menu would say so),
and its tooltip says so too. `BugflowBar --snapshot` also draws the status item, to `menubar.png`.

An approval is for one plan. A triage that posts a new or changed plan on an `approved` issue takes `approved` off and
says so (while the earlier plan's PR is open, `pr-open`, it keeps the label and says the new plan waits for that PR
to merge or close), and reopening an issue takes off `approved` and `pr-open`, so a fixed issue reopened as "still broken" waits
for a 👍 on its new plan instead of being fixed again on the first round's approval (or closed again against the
merged PR). The fixer's "Merged, but not closing" also takes `approved` off now. The reopen part needs `reopened` in
the triage caller's issue types: add it to `.github/workflows/triage.yml` (or `claude-triage.yml`) as in
[`templates/triage.yml`](templates/triage.yml).

The app updates' status (`bugflow apps` and the menubar's line) no longer says a device "needs an update" when the
updates won't give it one. A device with a build the install log doesn't know (from Xcode's Run button, say) shows as
held, with `bugflow apps release <device>` to give it back. When main didn't build or pass its tests, the menubar says
"main at <commit> didn't build, so N can't update", with the build log in the tooltip, and `bugflow apps` says so too
(it used to say this only in an update pass).

A main that fails on code signing in the app updates (a new app, or a new capability like push, needs a provisioning
profile, and the 10-minute job can't reach Xcode's accounts to make one) now gets its own notification: build it once
in Xcode or from Terminal (`xcodebuild -allowProvisioningUpdates`). Such a commit is tried again hourly instead of
waiting for the next one, so once the profile exists the devices get it with nothing more to do. The menubar says
"can't be signed here".

The fixer's PRs can be reviewed on the Mac: with `"review": {"local": true}` in `bugflow.json`, the runner reviews and
risk-checks each push to a fixer PR as soon as the session that pushed ends (two restricted Claude sessions side by
side, with the Review workflow's prompts), posts the same comments, label and "Claude review" status, merges a
low-risk fix that looks good, and gives findings straight back to the fixer session, which still has the fix in mind.
A review round no longer waits for the Action and the next five-minute check, or starts a new session from scratch.
The Review workflow skips the fixer's PRs then, but still reviews the owner's own and any PR on `/review`. Off by
default; see the README's "Local review of the fixer's PRs". Update the Mac's bugflow checkout before turning it on.

bugflow's notifications open what they're about when clicked (the README's login steps, an app's build log, or
`apps.log`), instead of Script Editor's Open dialog: `bin/bugflow install` builds a small notifier app,
`~/.claude/bugflow/Notifier.app` ("Bugflow" in System Settings › Notifications), from [`notifier/`](notifier). Without
Swift to build it, notifications go through `osascript` as before.

The fixer's "✅ Fixed" comment ends with a hidden `<!-- bugfiler-fix {"commit":…,"mergedAt":…} -->` line: the
merge commit and when it reached main (the commit's date when GitHub made it, else the PR's merge time). The fixer
closes with `--body-file`, so the line's quotes survive. BugFiler 0.4.0 reads it to tell when a reporter's phone has a build with the fix, so the
report says "Fix coming" until then and "Fixed" after. Without it, BugFiler goes by when the issue was closed, a few
minutes after the merge.

The menubar app shows the app updates: for a repo whose app is registered, how many of its devices have the app and
how many need an update, and an **Installs** link to every install of it, newest first (when, which device, by the
updates or by hand, build, commit, branch), with where each device stands. `bin/bugflow apps status --json` gives it
the data, and `installs.log` now records whether each install came from the updates or by hand (older lines are told
apart by the updates' notifications in `apps.log`).

The menubar app keeps every fixer run, not only the last: each repo's **Runs** opens a window listing them all, newest
first (or every repo's, with their total cost), with each run's tier, duration, cost, issues and closing summary.
Finished sessions no longer open in the Claude desktop app on their own; each run has an **Open** action instead (in
the run list, on a repo's last run and in the watch window), and `bin/bugflow open <checkout> <session>` does the
same from a terminal. The menubar window closes when it opens the run list or a run's watch window, which used to
open behind it.

App updates for development builds: `bin/bugflow apps add <checkout> --to <devices>` and each new commit of the
app's main is built once (after its `--test` command passes) and installed on those devices whenever they're on the
Mac's network, the way the App Store updates an app: only where a developer build of the app is on the device
already (never over the App Store's or TestFlight's copy, and never adding an app), so `--to all` suits every app.
Any iOS app, with or without the rest of bugflow. A device whose last install came from a branch is held until that
branch is in main or its PR closes, so a build being tested isn't overwritten, and so is one with uncommitted
changes, or with no install from here yet (until a first `release`); `bin/bugflow apps install` installs a branch
from a worktree, and `hold` / `release` hold a device by hand. Devices are listed privately in
`~/.claude/bugflow/devices` (`bin/bugflow devices`). A second launchd job, `bugflow.apps`, runs every 10 minutes:
run `bin/bugflow install` again to get it.

The fixer resolves merge conflicts on its own PRs. When a fix PR conflicts with main (usually because a sibling
fix merged first and touched the same lines), the runner gives it a review session that merges main into the branch
(never a rebase or force-push), combines both changes, runs the verify commands and pushes with `/review`, so the PR
is reviewed and risk-rated again against the new main and merges by itself only if it's still low risk and looks
good. If it can't see how the two changes combine, or verify fails, it pushes nothing and comments "⚠️ Conflicts not
resolved" on the PR, which leaves it to the owner until a new commit; after three merges of main it stops too. The
Review workflow's merge job now skips a conflicting PR with a note instead of failing.

`v1` moves by itself: `release.yml` moves the tag to main once main's tests pass, forward only, so merged changes
reach callers without a manual release. A PR labeled `breaking` anywhere since `v1` freezes it.

A macOS menubar app (`menubar/`): open bug reports and PRs across every registered repo, what waits on you with a
link to each, each repo's last run, and while the fixer runs, the issues it's working on and a window that follows
its stream live, starting with the prompt the session was given (saved beside the stream as
`runs/<time>-<session>.prompt.txt`). `bin/bugflow status --json` gives it the report as data. With the menubar
showing it, fixer sessions no longer end by printing `bugflow status`, only their line per issue.

## 0.3.0

The fixer starts one Claude session per job instead of one per run: a housekeeping session closes out every merged
or closed fix, then each open PR with review feedback and each approved issue (oldest first) gets a session of its
own, one at a time. Each session starts from a fresh context, so a long queue no longer slows down or compacts, and
each fix has its own budget and its own entry in the desktop app.

Triage sizes each plan it recommends fixing, `size-small` or `size-large`, and says so in its heading. The runner
picks each session's model, effort and budget by tier from `bugflow.json`'s `fixer.small`, `fixer.large` and
`fixer.housekeeping` (defaults: Sonnet at medium effort with $20, Opus at high effort with $80, Sonnet at low effort
with $10). An issue without a size is large, and the old `fixer.model` / `fixer.budget_usd` still set the large tier.
A small run that finds the fix bigger than sized relabels it `size-large` and stops, and the next run takes it on as
a large one. Swap the label to override triage; triage keeps a size you set unless the plan's size changes.

A fix session that ends with its issue still labeled `fixing` (out of budget, say) now gets a "Fix stopped" comment
and loses `approved` and `fixing`, rather than staying stuck. `bugflow status` shows the approved issues' sizes.

Upgrading: run `bin/bugflow labels <checkout>` for each repo to create the two size labels.

## 0.2.2

When an app files reports in the code repo with BugFiler, its shared label (`from-app`) is the default `bug_label`,
so the app's ideas and questions are triaged as well as its bugs (the setup skill and README). Triage answers a
report filed as a question and treats one filed as an idea as a request.

## 0.2.1

The review works in a private code repo: its fetch of main, from a checkout that keeps no credentials, now uses the
job's token.

## 0.2.0

Bug reports can be the code repo's own issues: leave `bugs_repo` out of `bugflow.json` (or set it to `code_repo`) and
call the triage workflow from the code repo, whose `code-repo` input is now optional. `bug_label` (optional, either
layout) makes only the issues with that label bug reports, for triage, approval and `bugflow status`; an issue is
triaged when it's given the label (add `labeled` to the caller's `issues` types, as `templates/triage.yml` now does).
Triage reads the config in a first `gate` job, which also keeps it off comments on PRs. When the issue is in the same
repo, the fixer's PRs say `Bug #N` rather than a closing keyword, and the review doesn't read issues.

## 0.1.1

`bugflow config` and `register` check origin/main's config when the checkout's working tree has none (a main
checkout that hasn't pulled yet).

## 0.1.0

Extracted from ScreenThyme: the triage and review workflows as reusable workflows, the launchd fixer as `bin/bugflow`
(any number of repos, one run at a time each), the fixer's instructions and a setup guide as a Claude Code plugin,
and each repo's details in `.github/bugflow.json` and `.github/bugflow.md`. Comment headings, labels and the
`<!-- claude-desktop -->` marker are unchanged, so issues and PRs already in flight carry on.
