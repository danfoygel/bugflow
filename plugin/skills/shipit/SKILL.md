---
name: shipit
description: Finish the change this session is on, in any repo - make the fix it proposed, merge the latest main, run the repo's checks, commit, push and open or update its PR for Claude's review. Use when the owner says "ship it", "shipit", or any mix of "merge from main", "commit", "open/update the PR". (Named shipit because Claude Code has a built-in /ship.)
---

# Ship it

The owner's words pick the steps: "ship it" (or `/bugflow:shipit` alone) is all of them; "merge from main and update
the PR" is just those, in this order. Don't stop between steps to ask, except where a step says to; report once at the
end.

The repo's own rules come first: its CLAUDE.md, and in `.github/bugflow.md` on main (`git show
origin/main:.github/bugflow.md`) the `## Ship` section (how to resolve its usual conflicts, what a commit needs) and
the `## Fix` section (what never to touch, slow builds to run in the background), when it has them.

0. **The proposed change.** If this session proposed a fix or change that isn't made yet, "ship it" approves it: make
   it as proposed, with its tests. If making it turns up a trade-off the owner would notice (behaviour they'd see,
   something dropped, a bigger change than proposed), stop and ask before going on. If nothing was proposed, nothing is
   changed or unpushed and the owner didn't ask for a step like "merge from main", say so and stop. Changed:
   `git status --short`. Unpushed: `git log @{u}..`, or with no upstream `git log origin/main..`; but when the
   branch's PR has merged or closed (step 1), only commits after the PR's head count (`git log <headRefOid>..`, once
   it's fetched as in step 1): a squash or rebase merge leaves the PR's own commits out of main by sha, so they'd
   still show against main.
1. **The PR's state.** `gh pr view --json number,state,url,headRefName,headRefOid 2>/dev/null`. If it's `MERGED` (or
   `CLOSED`), never push to that branch: its work is in main or set aside. Fetch its head (`git fetch -q origin
   pull/<number>/head`: it may have been pushed from elsewhere and its branch deleted), branch from the latest main
   (`git fetch -q origin && git switch -c claude/<slug> origin/main`, carrying the uncommitted work along) and carry
   over only the commits made after the PR's head: `git cherry-pick <headRefOid>..<old branch>`, if there are any.
   Never cherry-pick the PR's own commits: after a squash or rebase merge main has their changes under other shas.
   Open a new PR in step 6. If you're on main itself, branch the same way: never commit to main.
2. **Merge the latest main.** `git fetch -q origin && git merge origin/main`. Resolve each conflict by reading both
   sides and keeping what each meant (never take a side wholesale, never `-X ours`/`theirs`), following the `## Ship`
   notes. Then look for conflict markers left anywhere (`git diff --check`, `git grep -n '^<<<<<<< '`).
3. **Check.** Run every command in `.github/bugflow.json`'s `verify`
   (`jq -r '.verify[] | if type == "string" then . else .run + "   # if: " + (.if // "always") end' .github/bugflow.json`);
   one with a `# note` runs when the note applies (`# when menubar/ changes`), one with an `if` when the change touches
   a path matching it. No `verify`: the build and test commands in
   CLAUDE.md. Anything long runs in the background. Fix what fails and run it again; if you can't fix it, stop and say
   so: never push a broken build.
4. **Commit.** `git status --short` first, then stage only this change's files: no scratch files, build output or
   unrelated edits. A message saying what changed and why, in the repo's style. The repo's hooks apply: if one refuses
   the commit, fix what it found and commit again; never `--no-verify`.
5. **Screenshots.** A change to what's shown on screen (a screen, text, layout, colour, image or animation) MUST have
   screenshots from before and after, or short recordings where stills can't show it, in the PR: the same screen, data
   and size, the before from a build of `origin/main` (in a temporary worktree), and for something new, the place it
   goes, without it. The review blocks a PR without both, and takes no reason for it. Take them from this
   worktree's build the way the `## Fix` notes say (or the way the project runs: a simulator's `xcrun simctl io
   <device> screenshot`, `screencapture -l <window id>`, a headless browser), with test or sample data, cropped to the
   part that changed. When that data doesn't cover the case, add to it (the sample data, a fixture, a debug way in to the
   screen) until it does: that's part of this change, never a reason to go without. Capture the app's window
   or the simulator, never the whole screen (other windows, notifications). Read each one back for personal data (names,
   emails, messages, accounts, anything not sample data) as well as for the change: the branch, and in a public repo
   the world, keeps them even after it's deleted. Retake or crop out what shouldn't be there; if you can't, ask the
   owner before pushing. Push them on a branch of their own, never this one (they'd reach main): `git worktree add --orphan -b <branch>-screenshots
   <dir>`, copy them in, commit `Screenshots for <branch> [skip ci]` and push. A change with nothing on screen has
   none. If you still can't get them, for a reason more data can't fix, don't leave them out quietly: the PR goes
   up in step 6 with a **Screenshots** section saying what you tried and why it didn't work, labeled
   `needs-screenshots` (`gh label create needs-screenshots --color d93f0b --description "Blocked: changes what's
   on screen, needs before/after screenshots" 2>/dev/null` first), and it's blocked: stop there, no auto-merge, whatever
   the owner said, and your report opens with **Blocked: needs before/after screenshots**, what you tried and what you
   need from the owner. Once they're in, take the label off and comment `/review` on the PR.
6. **Push and PR.** `git push -u origin HEAD`. No PR yet: `gh pr create --base main` with a title and a body: what
   changed, why, how it was tested, what needs a device or a person to confirm, and a **Screenshots** section (each
   image by its commit's full sha, `![after](https://github.com/<owner>/<repo>/blob/<sha>/after.png?raw=true)`, the
   before and after side by side in a `| Before | After |` table, which the review looks for), labeled `screenshots` when it has them. An open PR
   whose screen changed again gets new screenshots and its **Screenshots** section replaced (`gh pr edit
   --body-file`). An open PR: the push updates it;
   add a PR comment only when the new commits change something the description says. bugflow's Review workflow
   reviews it a couple of minutes after the push (and rates its risk, and says on its **On screen:** line whether it
   changes the screen and shows it). Turn on auto-merge (`gh pr merge --auto --merge`) only when the owner said so,
   and never on a PR blocked on its screenshots ("ship it and merge", "auto-merge"): with a ruleset requiring the "Claude
   review" status it merges once the review looks good; without one, as soon as the required checks pass.

There's no install step. If the repo's app gets bugflow's app updates (there's an `app.json` with a `to` in
`${BUGFLOW_HOME:-$HOME/.claude/bugflow}/<owner>--<repo>/`, named from `gh repo view --json nameWithOwner`), its
devices get the new main by themselves once the PR merges. A branch build on a device before then is
`<bugflow's checkout>/bin/bugflow apps install <devices>`, run in this worktree, only when the owner asks for it.

## Report

One short message: the PR link and whether it's new or updated; what merged in from main and the conflicts you
resolved, if any; what you ran and its results; the screenshots (or why there are none, and what you need from the
owner to take them); and what's left for the owner (the review to read, something to try
on a device, a decision you stopped for). When the app gets bugflow's app updates, say its devices get it after the
merge.
