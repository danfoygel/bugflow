#!/bin/bash
# bin/bugflow end to end, without GitHub or Claude: a fake `gh` (answers two approved issues, one sized small, and one
# that needs device data, and records what it's asked) and a fake `claude` (records its arguments and prints a stream-json result).
# Run: runner/test_run.sh
# Its parts run at once, each in a subshell with its own $T (or $L, $K, $U), BUGFLOW_HOME and BUGFLOW_PATH: what they
# set is meant to stay in them.
# shellcheck disable=SC2030,SC2031
set -uo pipefail
# Run from a fixer session (its own checks), not that session's log: each fixer session here gets its own.
unset BUGFLOW_SESSION_LOG
export BUGFLOW_LID_ROOT=/nonexistent   # not the Mac's own lid helper
ROOT=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/repo/.github" "$T/home" "$T/fast"
# Python and git as bin/bugflow would find them, quicker to start, which is most of what this test spends: each part
# below puts them in its BUGFLOW_PATH (fast_tools), which bugflow puts first on its PATH. `python3 -I`, as bugflow
# runs it, ignores PYTHONPYCACHEPREFIX, and macOS's Python then has nowhere to cache the standard library's bytecode,
# so every call compiles what it imports again (about half of its ~120 ms): this one names a cache. And on a Mac,
# /usr/bin/python3 and /usr/bin/git are launchers that find the developer tools' copies (~8 ms a call): these run those.
found() { PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" command -v "$1"; }
fast() { if [ "$(found "$1")" = "/usr/bin/$1" ] && xcrun -f "$1" 2>/dev/null; then :; else found "$1"; fi; }
printf '#!/bin/sh\nexec %q -X pycache_prefix=%q "$@"\n' "$(fast python3)" "$T/pycache" >"$T/fast/python3"
chmod +x "$T/fast/python3"
fast_git=$(fast git)
# fast_tools <dir>: them in a part's BUGFLOW_PATH; and on the test's own PATH.
fast_tools() { ln -s "$T/fast/python3" "$1/python3" && ln -s "$fast_git" "$1/git"; }
ln -s "$fast_git" "$T/fast/git"
export PATH="$T/fast:$PATH"
fast_tools "$T/bin"
cat >"$T/repo/.github/bugflow.json" <<'JSON'
{"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me", "owner_name": "Sam",
 "verify": ["make test"], "fixer": {"model": "sonnet", "budget_usd": 3, "small": {"model": "haiku", "budget_usd": 2}},
 "code_issues": false}
JSON
printf '## About\n\nDemo app.\n\n## Devices\n\nRun phones.sh pull.\n' >"$T/repo/.github/bugflow.md"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  # The runner's reads, over REST (gh api).
  # With approved.json, those (the lanes part's new work mid-run).
  *"/issues?state=open&labels=approved&"*) cat "$T/approved.json" 2>/dev/null || echo '[{"number": 6, "labels": []}, {"number": 5, "labels": [{"name": "size-small"}]}]' ;;
  *"/issues?state=open&labels=needs-device&"*) echo '[{"number": 4}]' ;;
  # A session stopped for bugflow's update: whether its issue still wants it (issue-state; else open and claimed).
  "api repos/me/demo-bugs/issues/"*" --jq (.state"*) cat "$T/issue-state" 2>/dev/null || printf 'OPEN\napproved\nfixing\n' ;;
  "api repos/me/demo/pulls/9 --jq .state") cat "$T/pr-state" ;;
  # After its run, #5 has its PR; #6 is still labeled fixing (its run stopped), and #4 needs-device.
  "api repos/me/demo-bugs/issues/4 --jq"*) printf 'recommend-investigate\nneeds-device\n' ;;
  "api repos/me/demo-bugs/issues/5 --jq"*) printf 'approved\npr-open\n' ;;
  "api repos/me/demo-bugs/issues/6 --jq"*) printf 'approved\nfixing\n' ;;
  "issue edit "*|"issue comment "*) ;;
  # A refused fixing tried again (retry_fixing): no fixer comment since; once it's on, the issue says so.
  "api repos/me/demo-bugs/issues/"*"/comments?since="*) echo 0 ;;
  "api -X POST repos/me/demo-bugs/issues/5/labels "*)
    [ -e "$T/issue-state" ] && printf 'OPEN\\napproved\\nfixing\\n' >"$T/issue-state"; echo '[]' ;;
  # With merged: #3's fix PR, #12, merged.
  # With merged2 too: #7's, #13, merged as well.
  *"/issues?state=open&labels=pr-open&"*) if [ -e "$T/merged2" ]; then echo '[{"number": 3, "labels": [], "comments": 1}, {"number": 7, "labels": [], "comments": 1}]'; elif [ -e "$T/merged" ]; then echo '[{"number": 3, "labels": [], "comments": 1}]'; else echo '[]'; fi ;;
  "api repos/me/demo-bugs/issues/3/comments"*) echo '[[{"user": {"login": "me"}, "body": "<!-- claude-desktop -->\\n### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/12"}]]' ;;
  "api repos/me/demo-bugs/issues/7/comments"*) echo '[[{"user": {"login": "me"}, "body": "<!-- claude-desktop -->\\n### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/13"}]]' ;;
  # With pause-on-check: the owner pausing the fixer as the check reads the PR.
  "api repos/me/demo/pulls/12"|"api repos/me/demo/pulls/13")
    [ -e "$T/pause-on-check" ] && touch "$T/home/fixer.paused"
    echo '{"state": "closed", "merged_at": "2026-01-01T00:00:00Z"}' ;;
  # run --wake's watch, a conditional request per repo: with watch-etag, its repos' issues and PRs as of that ETag
  # (304 when asked with it); without, no answer.
  "api "*"--include repos/"*)
    e=\$(cat "$T/watch-etag" 2>/dev/null) || { echo '[]'; exit 0; }
    if [[ "\$*" == *"If-None-Match: \$e "* ]]; then printf 'HTTP/2.0 304 Not Modified\\r\\n\\r\\n'; exit 1; fi
    printf 'HTTP/2.0 200 OK\\r\\nEtag: %s\\r\\n\\r\\n[]\\n' "\$e" ;;
  *) echo '[]' ;;
esac
SH
cat >"$T/bin/claude" <<SH
#!/bin/bash
[ "\$1" = "--desktop" ] && { echo "\$PWD \$*" >>"$T/desktop"; exit 0; }
# Side jobs (device data, local reviews) go beside the run's other sessions: one session's record at a time, so two
# never interleave.
until mkdir "$T/claude-log.lock" 2>/dev/null; do sleep 0.05; done
printf '%s\n' "\$@" >>"$T/claude-args"
# A side job's session is in its claim before Claude starts (the 👍 check counts it going by that).
if [[ "\$2" == *"device data for"* ]]; then
  sid=\$(printf '%s\n' "\$@" | grep -A1 -x -- --session-id | tail -1)
  cat "$T/home/me--demo/claims"/*/sessions 2>/dev/null | grep -qx "\$sid" || echo "\$sid" >>"$T/unclaimed-sessions"
fi
echo "source=\${BUGFLOW_SOURCE:-}" >>"$T/claude-sources"
# A close-out's claim as its session starts.
[[ "\$2" == *"close out"* ]] && cat "$T/home/me--demo/claims/closeout/issues" >>"$T/closing"
rmdir "$T/claude-log.lock"
# A slow device data session, for checks racing for its claim; and slow fixes, for fixes side by side.
[[ "\$2" == *"device data for"* ]] && [ -e "$T/slow-device" ] && sleep 2
# With hooked, a slow fix goes on until that's gone (a minute or two at most), running its hook (--settings) all the
# while, as at the end of each tool call, and ends if told to.
if [[ "\$2" == *"Your job this run: fix "* ]] && [ -e "$T/slow-fix" ]; then
  if [ -e "$T/hooked" ]; then
    hook=\$(printf '%s\n' "\$@" | grep -A1 -x -- --settings | tail -1 | python3 -c 'import json, sys
print(json.load(sys.stdin)["hooks"]["PostToolUse"][0]["hooks"][0]["command"])')
    for _ in \$(seq 600); do
      [ -e "$T/hooked" ] || break
      sleep 0.1
      [ -z "\$(sh -c "\$hook")" ] || { echo '{"type": "result", "total_cost_usd": 0.1, "result": ""}'; exit 0; }
    done
  else sleep "\$(cat "$T/slow-fix")"
  fi
fi
# The owner pausing the fixer while this session goes; and whether its run is launchd's.
[ -e "$T/pause-during" ] && touch "$T/home/fixer.paused"
[ -e "$T/home/me--demo/run.lock/launchd" ] && echo launchd >>"$T/launchd-marks"
# What the run still had lined up as each session started (not the /rename after it, nor a side job's session, which
# goes beside them whenever it starts).
[ "\$2" != --resume ] && [[ "\$2" != *"device data for"* ]] && [ -f "$T/home/me--demo/run.lock/queue" ] \
  && { cat "$T/home/me--demo/run.lock/queue"; echo ---; } >>"$T/queues"
# A session whose turn ends with its reviewer still going in the background (cut-short-at's text in its arguments,
# once): Claude Code stops the reviewer as the session ends; with cut-opens-pr, once it had opened its PR. With
# cut-again, its resume (resume_cut_short's) too.
cut_short() {
  printf '%s\n' '{"type": "system", "subtype": "task_started", "task_id": "a1", "task_type": "local_agent", "subagent_type": "bugflow-reviewer", "description": "Review the fix"}' \
    '{"type": "assistant", "parent_tool_use_id": null, "message": {"content": [{"type": "text", "text": "Waiting for the review."}]}}' \
    '{"type": "system", "subtype": "task_notification", "task_id": "a1", "status": "stopped"}' \
    "{\"type\": \"result\", \"subtype\": \"success\", \"total_cost_usd\": \$1, \"result\": \"The reviewer is still reading.\"}"
}
if [ -e "$T/cut-short-at" ] && [[ "\$*" == *"\$(cat "$T/cut-short-at")"* ]]; then
  rm "$T/cut-short-at"; [ -e "$T/cut-opens-pr" ] && touch "$T/pr-opened"; cut_short 1.25; exit 0
fi
if [ -e "$T/cut-again" ] && [[ "\$2" == "Your turn ended while"* ]]; then rm "$T/cut-again"; cut_short 2.5; exit 0; fi
# bugflow update --interrupt while the session whose arguments have interrupt-at's text goes: its hook (--settings)
# runs at the end of its tool call.
if [ -e "$T/interrupt-at" ] && [[ "\$*" == *"\$(cat "$T/interrupt-at")"* ]]; then
  rm "$T/interrupt-at"
  touch "$T/home/me--demo/run.lock/interrupt"
  while [ \$# -gt 0 ] && [ "\$1" != --settings ]; do shift; done
  python3 -c 'import json, sys; print(json.loads(sys.argv[1])["hooks"]["PostToolUse"][0]["hooks"][0]["command"])' \
    "\$2" | sh >>"$T/hook-out"
  # What the session has cost so far (Claude's total_cost_usd, a running total across its goes): \$0.10 unless set.
  echo "{\"type\": \"result\", \"total_cost_usd\": \$(cat "$T/interrupt-cost" 2>/dev/null || echo 0.1), \"result\": \"\"}"
  exit 0
fi
# The optimizer: a proposal in the folder its first message names.
out=\$(sed -n 's/^Proposals go in: //p' <<<"\$2")
[ -n "\$out" ] && printf '# Cache the build\\n\\nWhat happens: slow.\\n' >"\$out/issue-1.md"
[ -n "\$out" ] && printf '# Retry a flaky build once\\n\\nWhat happens: a rerun passes.\\n' >"\$out/bugflow-issue-1.md"
echo '{"type": "result", "total_cost_usd": 0.25, "result": "Opened a PR.\nTitle: PR #9 for #5"}'
SH
# The app's simulator, shut down once no session has had it for a while (sims_idle). devicectl, which the check asks
# whether any device could answer device data, apart: devices.json's answer, when there's one; can't say otherwise.
cat >"$T/bin/xcrun" <<SH
#!/bin/sh
if [ "\$1" = devicectl ]; then
  echo "\$*" >>"$T/devicectl-calls"
  [ -e "$T/devices.json" ] || exit 1
  while [ \$# -gt 1 ] && [ "\$1" != --json-output ]; do shift; done
  cp "$T/devices.json" "\$2"
  exit 0
fi
echo "\$*" >>"$T/xcrun-calls"
SH
# caffeinate, which keeps the Mac awake for each session (bin/bugflow's KEEP_AWAKE), there on Linux too: records a line
# per call in its folder's parent's `caffeinated`, its flags and the session (the id after --session-id or --resume,
# and " rename" for a /rename), then runs the command, as caffeinate does.
cat >"$T/bin/caffeinate" <<'SH'
#!/bin/bash
flags=(); while [ $# -gt 0 ] && [ "${1#-}" != "$1" ]; do flags+=("$1"); shift; done
sid="" prev="" rename=""
for a in "$@"; do
  case $prev in --session-id|--resume) sid=$a ;; esac
  [[ $a == "/rename "* ]] && rename=" rename"
  prev=$a
done
echo "${flags[*]} $sid$rename" >>"$(dirname "$0")/../caffeinated"
exec "$@"
SH
chmod +x "$T/bin/gh" "$T/bin/claude" "$T/bin/xcrun" "$T/bin/caffeinate"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_KEYCHAIN_ITEM=bugflow-test-none
export BUGFLOW_OPTIMIZE_DIR="$T/optimize" BUGFLOW_REPO=me/bugflow BUGFLOW_FIXING_WAIT=0
export BUGFLOW_REVIEW_DIR="$T/local/work"
# One fixer at a time, as the parts below expect (their sessions in order), but the `lanes` part, which runs them side
# by side; and a run with fixes going looks for one that ended every 50 ms, not every second.
export BUGFLOW_FIXERS=1 BUGFLOW_LANE_POLL=0.05
# The Mac's memory pressure, from a file that isn't there (normal), whatever the Mac running this is going through: the
# lanes part sets its own.
export BUGFLOW_PRESSURE_FILE="$T/pressure"
# Its lid, the same way: open, but where the closed part closes it.
export BUGFLOW_LID_FILE="$T/lid-closed"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
# The test's parts (the fixer's runs in four, the local review, the fixer's worktree and bugflow update) share nothing
# but the above: each has its own BUGFLOW_HOME, repos and stand-ins. So they go at once, each in a subshell of its own
# (whose `wait` waits for its own jobs alone), its output kept in $T/<part>.out and shown once all are done. A part
# that gets to its end says so; one that fails stops there (fail).
parts=()
# Each part's subshell ends: echo "<part>: ok, ${SECONDS}s"; ) >"$T/<part>.out" 2>&1 & part <part>
part() { parts+=("$1:$!"); }
fail() { echo "FAIL: $*"; exit 1; }
# repo_settings <claude-args>: every claude call in it (the /renames too) loads the repo's settings and not the owner's
# own, whose hooks would hold it up; but the local review's, which are --restricted (no settings at all).
repo_settings() {
    local calls restricted flagged
    calls=$(grep -cx -- -p "$1"); restricted=$(grep -cx -- --restricted "$1")
    flagged=$(grep -A1 -x -- --setting-sources "$1" | grep -cx project,local)
    { [ "$flagged" -gt 0 ] && [ "$flagged" = $((calls - restricted)) ]; } \
        || fail "$flagged of $((calls - restricted)) claude calls without the owner's own settings"
}
# runs.log without its lines' asleep figures (bin/bugflow's asleep), which vary: for matching a line's parentheses.
# Piped into `grep -q`, which stops at its match: sed can still be writing then, and fails on the closed pipe, which
# pipefail would take for the match's. A runs.log that isn't there still fails the grep.
logged() { sed -E 's/; asleep [0-9]+\)/)/' "$state/runs.log" 2>/dev/null || true; }
# next_in <min> <max>: the next `run --wake` is that many seconds from now.
next_in() { local d=$(($(cat "$T/home/runner.next") - $(date +%s))); [ "$d" -ge "$1" ] && [ "$d" -le "$2" ]; }
# next_from <since> <seconds>: the next `run --wake` is that many seconds after a moment between <since> and now. For a
# wake set as a run starts (run --wake's WAKE_IDLE) and checked once it's done, which on a busy machine (CI, with the
# other parts going) can be many seconds later.
next_from() { local n; n=$(cat "$T/home/runner.next"); [ "$n" -ge $(($1 + $2)) ] && [ "$n" -le $(($(date +%s) + $2)) ]; }

# most <since line>: the most fix sessions going at once in runs.log from that line on.
most() {
    tail -n +"$1" "$state/runs.log" | awk '/ start .*: approved/ { n++; if (n > m) m = n; s[$4] = 1 }
        / end / && ($4 in s) { n--; delete s[$4] } END { print m + 0 }'
}
from() { local n; n=$(wc -l 2>/dev/null <"$state/runs.log") || n=0; echo $((n + 1)); }

# fixer_copy <dir>: another $T, for a part of the fixer's runs below: its repo, and the stand-ins recording there.
fixer_copy() {
    mkdir -p "$1/bin" "$1/home" && cp -R "$T/repo" "$1/" || return 1
    for f in gh claude xcrun caffeinate; do sed "s|$T/|$1/|g" "$T/bin/$f" >"$1/bin/$f" && chmod +x "$1/bin/$f"; done
    fast_tools "$1/bin"
}
fixer_copy "$T/resume" || fail "fixer_copy resume"
fixer_copy "$T/merge" || fail "fixer_copy merge"
fixer_copy "$T/grouped" || fail "fixer_copy grouped"
fixer_copy "$T/device" || fail "fixer_copy device"
fixer_copy "$T/cut" || fail "fixer_copy cut"
fixer_copy "$T/cutreview" || fail "fixer_copy cutreview"
fixer_copy "$T/lanes" || fail "fixer_copy lanes"
fixer_copy "$T/closed" || fail "fixer_copy closed"
fixer_copy "$T/sweep" || fail "fixer_copy sweep"
fixer_copy "$T/login" || fail "fixer_copy login"

# The fixer's runs: a first one, a lock held (side jobs beside a run going), close-outs.
(
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail register
[ "$("$ROOT/bin/bugflow" list)" = "$(cd "$T/repo" && pwd -P)" ] || fail list
# When it was registered, for the menubar (status --json's registered).
[ -f "$T/home/me--demo/registered" ] || fail "register left no registered file"
[ "$("$ROOT/bin/bugflow" check "$T/repo" | tail -n +2)" = $'#4: needs device data\n#5: approved\n#6: approved' ] || fail check
"$ROOT/bin/bugflow" run "$T/repo" || fail run
state="$T/home/me--demo"
# A session per issue, oldest first, each on its tier: #5 small (fixer.small), #6 large (the older fixer.model).
# Each start and end line ends its parentheses with how long the Mac had slept (bin/bugflow's asleep), where there's
# a Mac's clocks to say.
slept='(; asleep [0-9]+)?'
[ "$(uname)" = Darwin ] && slept='; asleep [0-9]+'
grep -qE "start .* \(small: haiku, medium$slept\): #5: approved" "$state/runs.log" || fail "runs.log start #5"
grep -qE "start .* \(large: sonnet, high$slept\): #6: approved" "$state/runs.log" || fail "runs.log start #6"
grep -qE "start .* \(large: sonnet, high$slept\): #4: needs device data" "$state/runs.log" || fail "runs.log start #4"
[ "$(grep -c 'start' "$state/runs.log")" = 3 ] || fail "three sessions"
grep -qE "\(exit 0$slept\): \\\$0\.25 Opened a PR\." "$state/runs.log" || fail "runs.log end"
prompts=("$state"/runs/*.prompt.txt)
[ "${#prompts[@]}" -eq 3 ] || fail "a prompt file per session"
grep -qF 'Your job this run:' "${prompts[0]}" || fail "prompt file has the prompt"
grep -q 'gh issue list --repo me/demo-bugs' "${prompts[0]}" || fail "prompt file has the instructions"
kept=("$state"/runs/*.instructions.txt)
[ "${#kept[@]}" -eq 3 ] || fail "the instructions kept per session, for its resumes"
grep -q 'Your job this run:' "${kept[0]}" && fail "instructions file has the first message"
grep -q '^You fix approved bug reports for Demo' "${kept[0]}" || fail "instructions file has the instructions"
args=$(cat "$T/claude-args")
[[ $args == *$'haiku\n--effort\nmedium'*$'\n2\n'*$'sonnet\n--effort\nhigh'*$'\n3\n'* ]] || fail "models and budgets"
grep -qx 'Demo · .* · #5' "$T/claude-args" || fail "session name"
grep -q 'Your job this run: fix #5 (.*a small run)' "$T/claude-args" || fail "job"
grep -q 'Your job this run: device data for #4 (step 7' "$T/claude-args" || fail "device job"
grep -qx 'Run phones.sh pull.' "$T/claude-args" || fail "Devices notes in the instructions"
grep -q 'gh issue list --repo me/demo-bugs' "$T/claude-args" || fail "rendered skill"
# The instructions in the system prompt, the same prefix from session to session: the prompt cache keeps it.
grep -A8 -x -- --append-system-prompt "$T/claude-args" | grep -q '^You fix approved bug reports for Demo' \
    || fail "instructions in the system prompt"
[ "$(grep -A1 -F 'Closed #56 · PR #141 for #57' "$T/claude-args" | grep -cx -- --model)" = 3 ] \
    || fail "the first message ends with the title line, not the instructions"
[ "$(grep -A1 -x -- --system-prompt-snapshot "$T/claude-args" | grep -cx on)" = 3 ] \
    || fail "every session keeps its system prompt for its resumes"
[ "$(grep -A1 -x -- --disallowedTools "$T/claude-args" | grep -cx Workflow)" = 3 ] || fail "every session without Workflow"
[ "$(grep -A2 -x -- --disallowedTools "$T/claude-args" | grep -cxF 'Bash(gh issue reopen:*)')" = 3 ] \
    || fail "every session without gh issue reopen"
for flag in --strict-mcp-config --exclude-dynamic-system-prompt-sections --disable-slash-commands; do
    [ "$(grep -cx -- "$flag" "$T/claude-args")" = 3 ] || fail "every session has $flag"
done
grep -q '/rename Demo · .* · PR #9 for #5' "$T/claude-args" || fail rename
repo_settings "$T/claude-args"
grep -q '{{' "$T/claude-args" && fail "unrendered placeholder"
# Each session under caffeinate -i -s, so the Mac doesn't sleep while it goes; not the /renames after them.
while read -r sid; do
    grep -qx -- "-i -s $sid" "$T/caffeinated" || fail "session $sid not kept awake: $(cat "$T/caffeinated")"
done < <(grep -A1 -x -- --session-id "$T/claude-args" | grep -vx -e --session-id -e --)
[ "$(wc -l <"$T/caffeinated")" -eq 3 ] || fail "three sessions kept awake: $(cat "$T/caffeinated")"
grep -q rename "$T/caffeinated" && fail "a /rename kept the Mac awake"
# The app's simulator stays up for the next run's fixes, its use noted; shut down once that's half an hour ago, by any
# run, launchd's paused one too, and only once.
[ -s "$T/xcrun-calls" ] && fail "shut the simulator down at the run's end: $(cat "$T/xcrun-calls")"
[ "$(cat "$state/sim.used" 2>/dev/null)" = Demo ] || fail "the simulator's use not noted"
touch "$T/home/fixer.paused"
"$ROOT/bin/bugflow" run --wake || fail "paused wake"
[ -s "$T/xcrun-calls" ] && fail "shut the simulator down a moment after its use: $(cat "$T/xcrun-calls")"
touch -t 202001010000 "$state/sim.used"
"$ROOT/bin/bugflow" run --wake || fail "paused wake"
"$ROOT/bin/bugflow" run --wake || fail "paused wake"
rm "$T/home/fixer.paused"
[ "$(cat "$T/xcrun-calls")" = "simctl shutdown bugflow-Demo" ] || fail "idle simulator not shut down once: $(cat "$T/xcrun-calls")"
[ -e "$state/sim.used" ] && fail "sim.used kept once shut down"
grep -qxF 'api -X POST repos/me/demo-bugs/issues/5/labels -f labels[]=fixing' "$T/gh-calls" || fail "claimed #5"
grep -q '^issue comment 5' "$T/gh-calls" && fail "commented on a finished fix"
grep -qx 'issue comment 6 --repo me/demo-bugs --body <!-- claude-desktop -->' "$T/gh-calls" || fail "comment on #6"
grep -qx '### 🛠 Fix stopped (Claude, desktop)' "$T/gh-calls" || fail "stopped comment on #6"
grep -qx 'issue edit 6 --repo me/demo-bugs --remove-label fixing --remove-label approved' "$T/gh-calls" || fail unstick
grep -qx '### 📱 Device data not reached (Claude, desktop)' "$T/gh-calls" || fail "not reached comment on #4"
grep -qx 'issue edit 4 --repo me/demo-bugs --remove-label needs-device' "$T/gh-calls" || fail "unstick #4"
grep -qF 'issues/4/labels -f labels[]=fixing' "$T/gh-calls" && fail "claimed #4 as a fix"
[ -d "$state/run.lock" ] && fail "lock left behind"
next_in 50 60 || fail "the next wake isn't a minute after a run with work"
# The run's queue: the fixes, oldest first, each off it as its session starts. Device data for #4 writes no code, so
# it's never queued: it started at once, beside them, under a claim on #4 that's gone now it's done.
[ "$(cat "$T/queues")" = $'large\t#6: approved\n---\n---' ] || fail "queue: $(cat "$T/queues")"
grep -q '#4' "$T/queues" && fail "device data queued behind the fixes"
[ -n "$(ls -A "$state/claims" 2>/dev/null)" ] && fail "claims left behind: $(ls "$state/claims")"
[ -e "$T/unclaimed-sessions" ] && fail "a side job's session started before its claim named it"
grep -q 'device data for #4' "$T/claude-args" || fail "no device data session to check the claim of"
# Sessions open in the desktop app only when asked: bugflow open, from the checkout.
[ -e "$T/desktop" ] && fail "opened a session in the desktop app on its own"
session=$(grep -m1 -oE 'start [0-9a-f-]+' "$state/runs.log" | cut -d' ' -f2)
"$ROOT/bin/bugflow" open "$T/repo" "$session" || fail open
[ "$(cat "$T/desktop")" = "$(cd "$T/repo" && pwd -P) --desktop --resume $session" ] || fail "open's arguments"
"$ROOT/bin/bugflow" open "$T/repo" 'not a session' 2>/dev/null && fail "opened a bad session id"
: >"$T/desktop"
"$ROOT/bin/bugflow" open "$T/gone" "$session" 2>/dev/null && fail "opened from a missing checkout"
[ -s "$T/desktop" ] && fail "started claude from a missing checkout"
# A held lock (a fix going): the run starts only the side jobs, here #4's device data, beside it; no fix, and the
# lock is left to its run.
: >"$T/claude-args"; mkdir "$state/run.lock"; echo $$ >"$state/run.lock/pid"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock"
grep -q 'Your job this run: device data for #4' "$T/claude-args" || fail "no device data beside the held lock"
grep -q 'Your job this run: fix' "$T/claude-args" && fail "fixed despite the lock"
[ "$(cat "$state/run.lock/pid")" = $$ ] || fail "took the held lock"
[ -n "$(ls -A "$state/claims" 2>/dev/null)" ] && fail "side job's claim left behind"
# A check a change on GitHub started (watch) before the wake is due: nothing beside the held lock (the change is most
# likely its run's own), so the side jobs wait for the scheduled check.
echo $(($(date +%s) + 60)) >"$T/home/runner.next"; echo '"w1"' >"$T/watch-etag"
"$ROOT/bin/bugflow" run --wake "$T/repo" || fail "first watch beside a held lock"
echo '"w2"' >"$T/watch-etag"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run --wake "$T/repo" || fail "changed watch beside a held lock"
grep -q 'me/demo-bugs "w2"' "$T/home/watch" || fail "watch beside a held lock didn't see the change"
[ -s "$T/claude-args" ] && fail "a change on GitHub started side jobs beside a held lock"
rm "$T/watch-etag"
# A fix merged meanwhile: closed out beside the held lock too, as a side job in the close-out's own worktree, under
# claims/closeout with its issues; not again while one is going.
touch "$T/merged"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock (a merged fix)"
grep -q 'Your job this run: close out beside other sessions (step 1 for each issue above alone' "$T/claude-args" \
    || fail "no close-out beside the held lock"
grep -q '^#3: PR #12 is merged$' "$T/claude-args" || fail "the close-out's prompt doesn't name #3"
grep -q 'worktrees/bugflow-closeout' "$T/claude-args" || fail "the close-out's instructions don't name its worktree"
grep -q 'Your job this run: device data for #4' "$T/claude-args" || fail "no device data beside the close-out"
[ "$(cat "$T/closing")" = bugs-3 ] || fail "the close-out's claim doesn't name its issues: $(cat "$T/closing")"
logged | grep -q 'start .* (housekeeping: sonnet, low): #3: PR #12 is merged' || fail "the close-out isn't housekeeping"
[ -n "$(ls -A "$state/claims" 2>/dev/null)" ] && fail "the close-out's claim left behind"
# What it had is tried: still a close job (its check failed beside the fix, say), it's the next run's, not another
# close-out's beside this one.
[ "$(cat "$state/closeout.tried")" = bugs-3 ] || fail "closeout.tried: $(cat "$state/closeout.tried")"
[ -e "$state/tried.lock" ] && fail "tried.lock left behind"
: >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock (a tried close-out)"
grep -q 'close out' "$T/claude-args" && fail "a tried close-out went beside the held lock again"
rm "$state/closeout.tried"
: >"$T/claude-args"; mkdir -p "$state/claims/closeout"; echo $$ >"$state/claims/closeout/pid"
: >"$state/claims/closeout/side"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock and a close-out going"
grep -q 'close out' "$T/claude-args" && fail "started a close-out beside one going"
rm -rf "$state/claims/closeout"
# `bugflow closeout-wait` (a fix session's, before it runs verify again): at once with none going; with one going,
# until it ends, or past the wait.
[ "$("$ROOT/bin/bugflow" closeout-wait "$T/repo")" = "No close-out is going." ] || fail "closeout-wait with none going"
mkdir -p "$state/claims/closeout"; : >"$state/claims/closeout/side"
sleep 30 & going=$!; disown $going; echo $going >"$state/claims/closeout/pid"
[ "$(BUGFLOW_CLOSEOUT_WAIT=0 "$ROOT/bin/bugflow" closeout-wait "$T/repo")" \
    = "A close-out is still going after 0 minutes: go on without it." ] || fail "closeout-wait past the wait"
# Ended once the wait has seen it going (its `sleep 5` between looks): a fixed second was less than bugflow takes to
# start on a busy machine, which then found none going.
"$ROOT/bin/bugflow" closeout-wait "$T/repo" >"$T/waited" & waiter=$!
for _ in $(seq 300); do pgrep -P $waiter -x sleep >/dev/null && break; sleep 0.1; done
kill $going; wait $waiter
grep -q '^The close-out going has ended' "$T/waited" || fail "closeout-wait until it ends: $(cat "$T/waited")"
wait; rm -rf "$state/claims/closeout"
# The run's own close-out going (the claim without `side`): no side job starts beside it, device data included.
: >"$T/claude-args"; mkdir -p "$state/claims/closeout"; echo $$ >"$state/claims/closeout/pid"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside the run's own close-out"
[ -s "$T/claude-args" ] && fail "a side job went beside the run's own close-out: $(grep 'Your job' "$T/claude-args")"
rm -rf "$state/claims/closeout"
# Every side slot taken: the close-out goes all the same (device data waits).
: >"$T/claude-args"
for n in 90 91 92 93; do mkdir -p "$state/claims/bugs-$n"; echo $$ >"$state/claims/bugs-$n/pid"; : >"$state/claims/bugs-$n/side"; done
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock and full side slots"
grep -q 'Your job this run: close out beside' "$T/claude-args" || fail "the close-out waited for a side slot"
grep -q 'device data for #4' "$T/claude-args" && fail "device data went past SIDE_MAX"
rm -rf "$state"/claims/bugs-9? "$state/closeout.tried"
# With no run going, a tried one is the run's first session, under its lock, nothing beside it; and once it's no
# close job, it's off the list.
mv "$state/run.lock" "$T/run.lock.held"; echo bugs-3 >"$state/closeout.tried"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run (a tried close-out)"
grep -q 'Your job this run: close out and owner notes' "$T/claude-args" || fail "a tried close-out isn't the run's"
grep -q 'close out beside' "$T/claude-args" && fail "a tried close-out went beside the run"
[ -e "$state/claims/closeout" ] && fail "the run's close-out kept its claim"
[ "$(grep -m1 -oE 'Your job this run: (close out and owner notes|fix|device data)' "$T/claude-args")" \
    = 'Your job this run: close out and owner notes' ] || fail "the tried close-out isn't the run's first session"
[ "$(cat "$state/closeout.tried")" = bugs-3 ] || fail "a close job still dropped from closeout.tried"
# Another fix merged meanwhile (#7): the run's close-out has it too, and no close-out goes beside it.
touch "$T/merged2"; : >"$T/claude-args"; : >"$T/closing"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run (a tried close-out and a new one)"
grep -q 'close out beside' "$T/claude-args" && fail "a close-out went beside the run's tried one"
[ "$(grep -cxE '#3: PR #12 is merged|#7: PR #13 is merged' "$T/claude-args")" = 2 ] \
    || fail "the run's close-out doesn't have both"
[ "$(cat "$T/closing")" = $'bugs-3\nbugs-7' ] || fail "the run's close-out claim doesn't name both: $(cat "$T/closing")"
# closeout.tried keeps this source's that are close jobs still, and another source's as they are.
echo code-9 >>"$state/closeout.tried"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" 2>"$T/run.err" || fail "run (closeout.tried with another source's)"
[ "$(sort "$state/closeout.tried")" = $'bugs-3\ncode-9' ] || fail "closeout.tried: $(cat "$state/closeout.tried")"
[ -s "$T/run.err" ] && fail "the run said: $(cat "$T/run.err")"
# Paused once the run has the close-out's claim (before its first session): no close-out, and the claim let go.
touch "$T/pause-on-check"; echo 0 >"$T/home/runner.next"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run --wake "$T/repo"
rm -f "$T/pause-on-check" "$T/home/fixer.paused"
grep -q 'close out' "$T/claude-args" && fail "a close-out went while paused"
[ -e "$state/claims/closeout" ] && fail "a paused run kept the close-out's claim"
# A close-out beside the run going (its claim held): the run's waits for a later run, and none starts beside.
mkdir -p "$state/claims/closeout"; echo $$ >"$state/claims/closeout/pid"; : >"$state/claims/closeout/side"
: >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run (a tried close-out, another going)"
grep -q 'close out' "$T/claude-args" && fail "a close-out went beside the one going"
[ "$(cat "$state/claims/closeout/pid")" = $$ ] || fail "took the close-out going's claim"
rm -rf "$state/claims/closeout" "$T/merged" "$T/merged2"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run (a tried close-out done)"
[ "$(cat "$state/closeout.tried")" = code-9 ] || fail "closeout.tried after: $(cat "$state/closeout.tried")"
rm "$state/closeout.tried"
rm -rf "$state/run.lock"; mv "$T/run.lock.held" "$state/run.lock"
rm -f "$T/closing"
# #4's device data going already (a live claim on it): not started again; nor one for an issue a fix has claimed.
: >"$T/claude-args"; mkdir -p "$state/claims/bugs-4"; echo $$ >"$state/claims/bugs-4/pid"; : >"$state/claims/bugs-4/side"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock and a claim"
[ -s "$T/claude-args" ] && fail "started a side job its claim holds"
rm "$state/claims/bugs-4/side"
"$ROOT/bin/bugflow" run "$T/repo"; [ -s "$T/claude-args" ] && fail "started a side job on an issue a fix has"
# A claim whose process is gone is taken over.
echo 999999 >"$state/claims/bugs-4/pid"
"$ROOT/bin/bugflow" run "$T/repo"
grep -q 'Your job this run: device data for #4' "$T/claude-args" || fail "a dead claim held its issue"
[ -e "$state/claims/bugs-4" ] && fail "a dead claim left behind"
# So is one whose pid another process got once its own was gone (one started after the pid was written).
: >"$T/claude-args"; mkdir -p "$state/claims/bugs-4"; : >"$state/claims/bugs-4/side"
sleep 30 & reused=$!
echo $reused >"$state/claims/bugs-4/pid"; touch -t 202001010000 "$state/claims/bugs-4/pid"
"$ROOT/bin/bugflow" run "$T/repo"
kill $reused 2>/dev/null; wait $reused 2>/dev/null
grep -q 'Your job this run: device data for #4' "$T/claude-args" || fail "a claim with a reused pid held its issue"
# Checks racing for the same side job (launchd's and one by hand, say, beside a held lock), over a claim a killed job
# left: one takes it over (the others find it held, or are kept off by its takeover), and only one device data
# session starts.
: >"$T/claude-args"; touch "$T/slow-device"
mkdir -p "$state/claims/bugs-4"; echo 999999 >"$state/claims/bugs-4/pid"; : >"$state/claims/bugs-4/side"
for _ in 1 2 3 4; do "$ROOT/bin/bugflow" run "$T/repo" & done; wait
rm "$T/slow-device"
[ "$(grep -c 'Your job this run: device data for #4' "$T/claude-args")" = 1 ] \
    || fail "racing checks started $(grep -c 'Your job this run: device data for #4' "$T/claude-args") device sessions for #4"
[ -n "$(ls -A "$state/claims" 2>/dev/null)" ] && fail "racing checks left a claim behind: $(ls "$state/claims")"
# A side job stopped (TERM) while its session goes keeps its claim until that session ends, then lets it go.
# (Once its Claude has started: stopped before that, it has no session to wait for.)
touch "$T/slow-device"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" & stopping=$!
for _ in $(seq 100); do grep -q 'device data for #4' "$T/claude-args" && break; sleep 0.1; done
grep -q 'device data for #4' "$T/claude-args" || fail "no side job to stop"
kill -TERM "$(cat "$state/claims/bugs-4/pid")"; sleep 0.5
[ -d "$state/claims/bugs-4" ] || fail "a stopped side job let its claim go with its session still going"
wait "$stopping"; rm "$T/slow-device"
[ -e "$state/claims/bugs-4" ] && fail "a stopped side job kept its claim once its session ended"
# Paused: no side job starts either. (The next wake a minute on again after, as a run with work leaves it.)
: >"$T/claude-args"; touch "$T/home/fixer.paused"; echo 0 >"$T/home/runner.next"
"$ROOT/bin/bugflow" run --wake; sleep 1
[ -s "$T/claude-args" ] && fail "started a side job while paused"
rm -f "$T/home/fixer.paused"
echo "fixer: ok, ${SECONDS}s"
) >"$T/fixer.out" 2>&1 & part fixer

# A grouped fix: small issues triage linked (**Fix with:**), in one session under the oldest one's claim, all labeled
# fixing but one taken meanwhile (#9, asked again as it starts); the one still labeled fixing after it (#7) given
# back, its comment naming the lead's branch.
(
T="$T/grouped" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  *"/issues?state=open&labels=approved&"*) echo '[{"number": 9, "labels": [{"name": "size-small"}], "comments": 1}, {"number": 7, "labels": [{"name": "size-small"}], "comments": 1}, {"number": 5, "labels": [{"name": "size-small"}], "comments": 0}]' ;;
  # Triage's comments, by the bot as REST names it.
  "api repos/me/demo-bugs/issues/9/comments"*|"api repos/me/demo-bugs/issues/7/comments"*) echo '[[{"user": {"login": "github-actions[bot]"}, "body": "### 🤖 Triage (Claude)\\n**Fix with:** #5"}]]' ;;
  # Asked again as the fix starts: #9 has a PR by then (a run by hand took it), #7 is still the fixer's.
  "api repos/me/demo-bugs/issues/7 --jq (.state"*) printf 'OPEN\\napproved\\n' ;;
  "api repos/me/demo-bugs/issues/9 --jq (.state"*) printf 'OPEN\\napproved\\npr-open\\n' ;;
  "api repos/me/demo-bugs/issues/5 --jq"*) printf 'approved\\npr-open\\n' ;;
  "api repos/me/demo-bugs/issues/7 --jq"*) printf 'approved\\nfixing\\n' ;;
  *) echo '[]' ;;
esac
SH
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (grouped)"
[ "$("$ROOT/bin/bugflow" check "$T/repo" | tail -n +2)" = '#5: approved, with #7, #9' ] || fail "grouped check"
"$ROOT/bin/bugflow" run "$T/repo" || fail "grouped run"
[ "$(grep -c ' start ' "$state/runs.log")" = 1 ] || fail "one session for the group: $(cat "$state/runs.log")"
grep -qE 'start .* \(small: haiku, medium[^)]*\): #5: approved, with #7$' "$state/runs.log" || fail "grouped start line"
grep -q 'Your job this run: fix #5 together with #7 (steps 3 to 6 for them as one fix in one PR' "$T/claude-args" \
    || fail "grouped job"
grep -qxF 'api -X POST repos/me/demo-bugs/issues/5/labels -f labels[]=fixing' "$T/gh-calls" || fail "claimed #5"
grep -qxF 'api -X POST repos/me/demo-bugs/issues/7/labels -f labels[]=fixing' "$T/gh-calls" || fail "claimed #7 with it"
grep -qE '^issue edit 9 |issues/9/labels' "$T/gh-calls" && fail "claimed #9, taken meanwhile"
grep -q 'together with #7, #9' "$T/claude-args" && fail "#9 still in the job"
grep -q '^issue comment 5' "$T/gh-calls" && fail "commented on the finished lead"
grep -qx 'issue edit 7 --repo me/demo-bugs --remove-label fixing --remove-label approved' "$T/gh-calls" \
    || fail "#7 not given back"
grep -q 'claude/bug-5-' "$T/gh-calls" || fail "#7's stopped comment doesn't name the lead's branch"
[ -n "$(ls -A "$state/claims" 2>/dev/null)" ] && fail "claims left behind: $(ls "$state/claims")"
# A fixing label GitHub refuses: tried again a moment on, then left in fixing.retry while the session goes, and gone
# from it once the session is over.
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  *"/issues?state=open&labels=approved&"*) echo '[{"number": 5, "labels": [{"name": "size-small"}]}]' ;;
  "api -X POST "*) exit 1 ;;
  "api repos/me/demo-bugs/issues/5 --jq"*) printf 'approved\\npr-open\\n' ;;
  *) echo '[]' ;;
esac
SH
: >"$T/gh-calls"; : >"$T/claude-args"; rm -f "$state"/jobs*.last
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with fixing refused"
[ "$(grep -cxF 'api -X POST repos/me/demo-bugs/issues/5/labels -f labels[]=fixing' "$T/gh-calls")" = 2 ] \
    || fail "a refused fixing not tried again: $(cat "$T/gh-calls")"
grep -q "couldn't label #5 fixing: trying again at each check while its fix goes" "$state/check.log" \
    || fail "check.log refused fixing"
grep -q 'Your job this run: fix #5 ' "$T/claude-args" || fail "no fix with fixing refused"
[ -e "$state/fixing.retry" ] && fail "fixing.retry kept once the fix was over: $(cat "$state/fixing.retry")"
# Tried again at each check beside the run: put on while the issue still wants it (#7), not once the fixer has
# commented since (#9, handed back on purpose), and kept while GitHub can't say (#5).
mkdir "$state/run.lock"; echo $$ >"$state/run.lock/pid"
printf '%s\n' 'me/demo-bugs 7 2026-01-01T00:00:00Z' 'me/demo-bugs 9 2026-01-01T00:00:00Z' \
    'me/demo-bugs 5 2026-01-01T00:00:00Z' >"$state/fixing.retry"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  "api repos/me/demo-bugs/issues/7 --jq (.state"*|"api repos/me/demo-bugs/issues/9 --jq (.state"*) printf 'OPEN\\napproved\\n' ;;
  "api repos/me/demo-bugs/issues/5 --jq"*) exit 1 ;;
  "api repos/me/demo-bugs/issues/7/comments?since=2026-01-01T00:00:00Z&per_page=100 --jq"*) echo 0 ;;
  "api repos/me/demo-bugs/issues/9/comments?since=2026-01-01T00:00:00Z&per_page=100 --jq"*) echo 1 ;;
  *) echo '[]' ;;
esac
SH
: >"$T/gh-calls"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock (fixing retried)"
grep -qxF 'api -X POST repos/me/demo-bugs/issues/7/labels -f labels[]=fixing' "$T/gh-calls" || fail "#7's fixing not retried"
grep -qF 'issues/9/labels' "$T/gh-calls" && fail "fixing put back on #9, handed back since"
[ "$(cat "$state/fixing.retry")" = 'me/demo-bugs 5 2026-01-01T00:00:00Z' ] || fail "fixing.retry: $(cat "$state/fixing.retry")"
grep -q 'me/demo-bugs#7: labeled fixing, at a later try' "$state/check.log" || fail "check.log retried fixing"
# The session over between the check's look and its label (unstick_fix took the line out, under the lock the label
# goes on under): no label.
echo 'me/demo-bugs 7 2026-01-01T00:00:00Z' >"$state/fixing.retry"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  "api repos/me/demo-bugs/issues/7 --jq (.state"*) printf 'OPEN\\napproved\\n' ;;
  # As the check reads, the session ends: the run's unstick_fix takes #7's line out.
  "api repos/me/demo-bugs/issues/7/comments?since="*) rm -f "$state/fixing.retry"; echo 0 ;;
  *) echo '[]' ;;
esac
SH
: >"$T/gh-calls"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock (fixing retried, session over)"
grep -qF 'issues/7/labels' "$T/gh-calls" && fail "fixing put on #7 after its session was over"
[ "$(grep -c 'me/demo-bugs#7: labeled fixing' "$state/check.log")" = 1 ] || fail "said #7 was labeled again"
rm -rf "$state/run.lock" "$state/fixing.retry"
# A grouped fix going whose companion's fixing GitHub refused: a recheck reads the companion alone (its lead labeled
# fixing), and doesn't start it beside the group's session.
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  *"/issues?state=open&labels=approved&"*) if [ -e "$T/lead-fixing" ]; then echo '[{"number": 7, "labels": [{"name": "size-small"}], "comments": 1}]'
      else echo '[{"number": 7, "labels": [{"name": "size-small"}], "comments": 1}, {"number": 5, "labels": [{"name": "size-small"}], "comments": 0}]'; fi ;;
  "api repos/me/demo-bugs/issues/7/comments"*) echo '[[{"user": {"login": "github-actions[bot]"}, "body": "### 🤖 Triage (Claude)\\n**Fix with:** #5"}]]' ;;
  "api repos/me/demo-bugs/issues/7 --jq (.state"*) printf 'OPEN\\napproved\\n' ;;
  "api -X POST repos/me/demo-bugs/issues/5/labels"*) : >"$T/lead-fixing" ;;
  "api -X POST "*) exit 1 ;;
  "api repos/me/demo-bugs/issues/5 --jq"*) printf 'approved\\npr-open\\n' ;;
  *) echo '[]' ;;
esac
SH
: >"$T/gh-calls"; : >"$T/claude-args"; rm -f "$state"/jobs*.last "$T/lead-fixing"; echo 3 >"$T/slow-fix"
line=$(($(wc -l <"$state/runs.log") + 1))
BUGFLOW_FIXERS=2 BUGFLOW_LANE_RECHECK=1 BUGFLOW_FIXING_WAIT=0 "$ROOT/bin/bugflow" run "$T/repo" \
    || fail "grouped run with a companion's fixing refused"
rm -f "$T/slow-fix"
tail -n +"$line" "$state/runs.log" | grep -q 'start .*#5: approved, with #7$' || fail "no grouped fix to recheck beside"
[ "$(tail -n +"$line" "$state/runs.log" | grep -c ' start ')" = 1 ] \
    || fail "a companion started alone beside its group: $(tail -n +"$line" "$state/runs.log")"
[ "$(grep -c 'labels=approved' "$T/gh-calls")" -ge 2 ] || fail "no recheck while the grouped fix went"
echo "grouped: ok, ${SECONDS}s"
) >"$T/grouped.out" 2>&1 & part grouped

# Device data while devicectl lists the devices bugflow knows and none is on the network: no session, and the check says it waits;
# after a day of waiting, the run gives up on it with no session (runner/bugflow.py's unreachable): labeled
# device-unreachable in place of needs-device, and said so. A device on the network: its session goes.
(
T="$T/device" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  *"/issues?state=open&labels=needs-device&"*) echo '[{"number": 4, "labels": [{"name": "needs-device"}]}]' ;;
  "api repos/me/demo-bugs/issues/4") echo '{"number": 4, "state": "open", "labels": [{"name": "recommend-investigate"}, {"name": "needs-device"}]}' ;;
  "api repos/me/demo-bugs/issues/4 --jq"*) printf 'recommend-investigate\nneeds-device\n' ;;
  *) echo '[]' ;;
esac
SH
device() {
    printf '{"result": {"devices": [{"hardwareProperties": {"udid": "u1", "reality": "physical"}, "deviceProperties": {"name": "Phone"}, "connectionProperties": {"tunnelState": "%s"}}]}}' \
        "$1" >"$T/devices.json"
}
device unavailable
echo 'phone u1' >"$T/home/devices"   # bugflow devices': the one devicectl lists
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (device)"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with no device reachable"
[ -s "$T/claude-args" ] && fail "a session with no device reachable: $(cat "$T/claude-args")"
grep -q '#4 needs device data; no device reachable (waiting)' "$state/check.log" || fail "no waiting warning: $(cat "$state/check.log")"
grep -q '"bugs-4"' "$state/device.waiting" || fail "when #4 began waiting not kept"
[ -s "$T/xcrun-calls" ] && fail "devicectl's calls taken for the simulator's: $(cat "$T/xcrun-calls")"
grep -q '^devicectl list devices' "$T/devicectl-calls" || fail "devicectl not asked"
# A day of it: given up, with no session.
echo '{"bugs-4": 1}' >"$state/device.waiting"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run after a day with no device reachable"
[ -s "$T/claude-args" ] && fail "a session to give up: $(cat "$T/claude-args")"
grep -qx 'issue edit 4 --repo me/demo-bugs --add-label device-unreachable --remove-label needs-device' "$T/gh-calls" \
    || fail "#4 not relabeled: $(cat "$T/gh-calls")"
grep -q '^issue comment 4 --repo me/demo-bugs --body-file -' "$T/gh-calls" || fail "no comment on #4"
grep -q '#4: no device reachable for a day; labeled device-unreachable' "$state/check.log" \
    || fail "the give-up not in check.log: $(cat "$state/check.log")"
[ -d "$state/claims/bugs-4" ] && fail "#4's claim left behind"
# A device on the network, its tunnel still coming up: the session goes (its first question brings the tunnel up),
# and nothing waits.
device connecting
: >"$T/gh-calls"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a device reachable"
grep -q 'Your job this run: device data for #4' "$T/claude-args" || fail "no device data session with a device reachable"
grep -q '^issue edit 4' "$T/gh-calls" && grep -q 'device-unreachable' "$T/gh-calls" && fail "gave up with a device there"
[ -e "$state/device.waiting" ] && fail "device.waiting kept with a device reachable"
echo "device: ok, ${SECONDS}s"
) >"$T/device.out" 2>&1 & part device

# A close-out beside a run going deletes, once it ends, the local fix branches merged or closed PRs left (sweep_branches:
# no Claude), with their -screenshots branches; not one whose PR is open, one out in a worktree, or one with a commit
# that's only here. check.log says how many went.
(
T="$T/sweep" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
g() { git -c user.name=T -c user.email=t@example.com -c commit.gpgsign=false -C "$T/repo" "$@"; }
{ git init -q --bare -b main "$T/origin.git" && git -C "$T/repo" init -q -b main && g add -A && g commit -qm one \
    && g remote add origin "$T/origin.git" && g push -q -u origin main 2>/dev/null; } || fail "the sweep's repo"
g push -q origin main:claude/bug-3-fix-screenshots 2>/dev/null || fail "the sweep's screenshots branch"
g fetch -q origin
for b in claude/bug-3-fix claude/bug-3-fix-screenshots claude/bug-8-open claude/bug-9-out claude/bug-10-here; do
    g branch -q "$b" origin/main || fail "branch $b"
done
g worktree add -q "$T/out" claude/bug-9-out || fail "worktree for bug-9-out"
g branch -qf claude/bug-10-here "$(g commit-tree 'HEAD^{tree}' -p HEAD -m 'only here')"
mv "$T/bin/gh" "$T/bin/gh-base"
cat >"$T/bin/gh" <<SH
#!/bin/bash
case "\$*" in
  "api repos/me/demo/pulls?state=all&per_page=100&head=me:claude/bug-3-fix"|"api repos/me/demo/pulls?state=all&per_page=100&head=me:claude/bug-9-out"|"api repos/me/demo/pulls?state=all&per_page=100&head=me:claude/bug-10-here")
    echo "\$*" >>"$T/gh-calls"; echo '[{"state": "closed", "merged_at": "2026-01-01T00:00:00Z"}]' ;;
  "api repos/me/demo/pulls?state=all&per_page=100&head=me:claude/bug-8-open")
    echo "\$*" >>"$T/gh-calls"; echo '[{"state": "open", "merged_at": null}]' ;;
  *) exec "$T/bin/gh-base" "\$@" ;;
esac
SH
chmod +x "$T/bin/gh"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (sweep)"
touch "$T/merged"; mkdir -p "$state"; mkdir "$state/run.lock"; echo $$ >"$state/run.lock/pid"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a held lock (sweep)"
grep -q 'Your job this run: close out beside other sessions' "$T/claude-args" || fail "no close-out to sweep after"
left=$(g for-each-ref --format='%(refname:short)' 'refs/heads/claude/*' | paste -sd ' ' -)
[ "$left" = "claude/bug-10-here claude/bug-8-open claude/bug-9-out" ] || fail "branches left after the sweep: $left"
grep -q 'deleted 2 local fix branches that merged or closed PRs left: claude/bug-3-fix claude/bug-3-fix-screenshots$' \
    "$state/check.log" || fail "check.log about the sweep: $(cat "$state/check.log")"
# GitHub asked only about the branches the local checks left: its fix branch once for a -screenshots branch too.
[ "$(grep -c 'pulls?state=all' "$T/gh-calls")" = 2 ] || fail "asked GitHub: $(grep pulls "$T/gh-calls")"
[ -e "$state/git.lock" ] && fail "git.lock left behind"
echo "sweep: ok, ${SECONDS}s"
) >"$T/sweep.out" 2>&1 & part sweep

# A fix whose session ended its turn with its reviewer still going in the background (resume_cut_short): resumed once,
# in the same log, to do the review again in the foreground and finish, on what's left of its budget; not again when
# the resume ends the same way, and not at all once its issue no longer wants it (its PR opened).
(
T="$T/cut" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (cut)"
# With pr-opened, #6 has its PR when the runner asks whether it still wants its session.
mv "$T/bin/gh" "$T/bin/gh-base"
cat >"$T/bin/gh" <<SH
#!/bin/bash
case "\$*" in "api repos/me/demo-bugs/issues/6 --jq (.state"*)
  [ -e "$T/pr-opened" ] && { echo "\$*" >>"$T/gh-calls"; printf 'OPEN\\napproved\\nfixing\\npr-open\\n'; exit 0; } ;; esac
exec "$T/bin/gh-base" "\$@"
SH
chmod +x "$T/bin/gh"
echo 'fix #6 (' >"$T/cut-short-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a fix cut short"
session=$(grep -m1 'start .*: #6: approved$' "$state/runs.log" | grep -oE 'start [0-9a-f-]+' | cut -d' ' -f2)
[ -n "$session" ] || fail "no session for #6: $(cat "$state/runs.log")"
[ "$(grep -c "start $session" "$state/runs.log")" = 2 ] || fail "#6's session not resumed once: $(cat "$state/runs.log")"
grep -q "start $session .*: #6: approved (resumed: its turn ended with work going in the background)" \
    "$state/runs.log" || fail "runs.log resume line: $(cat "$state/runs.log")"
grep -q "end   $session .*\\\$1.25 The reviewer is still reading." "$state/runs.log" || fail "the first go's end line"
# Its resume: the same session and log, told what was stopped, on the budget (fixer.budget_usd 3) less the first go's.
grep -A1 -x -- --resume "$T/claude-args" | grep -qx "$session" || fail "resumed another session"
grep -qx -- '- the bugflow-reviewer subagent (Review the fix)' "$T/claude-args" || fail "the resume doesn't say what stopped"
repo_settings "$T/claude-args"
grep -A1 -x 'Your turn ended while you still had this going in the background:' "$T/claude-args" | grep -q 'reviewer' \
    || fail "the resume's prompt"
grep -A1 -x -- --max-budget-usd "$T/claude-args" | grep -qx 1.75 || fail "the resume's budget: $(cat "$T/claude-args")"
[ "$(cat "$state"/runs/*-"$session".jsonl | grep -c '"type": "result"')" = 2 ] || fail "the resume not in the same log"
# Still labeled fixing after (the stand-in's resume opens no PR): given back, saying how it ended.
grep -qx 'issue edit 6 --repo me/demo-bugs --remove-label fixing --remove-label approved' "$T/gh-calls" \
    || fail "#6 not given back"
# The resume ended the same way: resumed no more, and the owner told what was going when it stopped.
: >"$T/claude-args"; rm -f "$state/runs.log"
echo 'fix #6 (' >"$T/cut-short-at"; : >"$T/cut-again"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a fix cut short twice"
[ "$(grep -c 'start .*#6: approved' "$state/runs.log")" = 2 ] || fail "resumed again: $(cat "$state/runs.log")"
[ -e "$T/cut-again" ] && fail "the resume wasn't cut short"
grep -qF 'ended before it finished: its session ended while the bugflow-reviewer subagent was still going, which stopped it.' \
    "$T/gh-calls" || fail "the stopped comment doesn't say how: $(grep -A2 'Fix stopped' "$T/gh-calls")"
grep -q 'Review the fix' "$T/gh-calls" && fail "the stopped comment has the task's description"
grep -qF '#6: the fix run stopped: its session ended while the bugflow-reviewer subagent' "$state/check.log" \
    || fail "check.log doesn't say how: $(cat "$state/check.log")"
# Its PR open by the time it ended (the session saw it through, a hung command left behind): not resumed.
: >"$T/claude-args"; rm -f "$state/runs.log"
echo 'fix #6 (' >"$T/cut-short-at"; : >"$T/cut-opens-pr"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a fix cut short after its PR"
grep -q 'end   .*The reviewer is still reading.' "$state/runs.log" || fail "#6's session wasn't cut short"
grep -q 'resumed: its turn ended' "$state/runs.log" && fail "resumed a fix whose PR is open"
grep -q 'Your turn ended while' "$T/claude-args" && fail "resumed a fix whose PR is open"
echo "cut: ok, ${SECONDS}s"
) >"$T/cut.out" 2>&1 & part cut

# A review session (step 1b: #3's PR #7 conflicts with main) whose turn ended with its reviewer still going: resumed
# once while its PR is open (still_wanted finds PR #7 in its reasons), and not once the PR closed meanwhile.
(
T="$T/cutreview" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
fixrest='{"user": {"login": "me"}, "body": "### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/7", "created_at": "2026-01-01T00:00:00Z"}'
case "\$*" in
  *"/issues?state=open&labels=pr-open&"*) echo '[{"number": 3, "labels": [], "comments": 1}]' ;;
  "api repos/me/demo-bugs/issues/3/comments"*) echo "[[\$fixrest]]" ;;
  *"/issues?"*) echo '[]' ;;
  "api repos/me/demo-bugs/issues/3 --jq (.state"*) printf 'OPEN\\npr-open\\n' ;;
  "api repos/me/demo-bugs/issues/3 --jq"*) printf 'pr-open\\n' ;;
  # Whether the session's PR is still open, as the runner asks once it's ended: pr-state's answer.
  "api repos/me/demo/pulls/7 --jq .state") cat "$T/pr-state" ;;
  "api repos/me/demo/pulls/7") echo '{"state": "open", "merged_at": null}' ;;
  "pr view 7 "*) echo '{"headRefOid": "abc1234def", "headRefName": "claude/bug-3-fix", "state": "OPEN",
    "mergeable": "CONFLICTING", "labels": [{"name": "fixer"}], "reviews": [], "author": {"login": "me"},
    "isCrossRepository": false, "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [],
    "statusCheckRollup": []}' ;;
  "api "*) echo '[[]]' ;;
  *) echo '[]' ;;
esac
SH
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (cutreview)"
echo open >"$T/pr-state"; echo 'review #3 (' >"$T/cut-short-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a review cut short"
grep -q 'Your job this run: review #3 (' "$T/claude-args" || fail "no review session: $(cat "$state/runs.log")"
[ "$(grep -c 'start .*: #3: PR #7 conflicts with main' "$state/runs.log")" = 2 ] \
    || fail "the review not resumed once: $(cat "$state/runs.log")"
grep -q '#3: PR #7 conflicts with main (resumed: its turn ended with work going in the background)' \
    "$state/runs.log" || fail "runs.log review resume line"
grep -qx 'api repos/me/demo/pulls/7 --jq .state' "$T/gh-calls" || fail "didn't ask whether PR #7 is still open"
# Its PR closed by the time it ended: not resumed.
: >"$T/claude-args"; rm -f "$state/runs.log"
echo closed >"$T/pr-state"; echo 'review #3 (' >"$T/cut-short-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a review cut short after its PR closed"
[ "$(grep -c 'start .*: #3: PR #7 conflicts with main' "$state/runs.log")" = 1 ] \
    || fail "resumed a review whose PR closed: $(cat "$state/runs.log")"
grep -q 'Your turn ended while' "$T/claude-args" && fail "resumed a review whose PR closed"
echo "cutreview: ok, ${SECONDS}s"
) >"$T/cutreview.out" 2>&1 & part cutreview

# launchd's runs, pauses, and the sessions bugflow update stops and the next run resumes: in a $T of their own
# (fixer_copy), after a first run like the one above, whose jobs the next runs find again.
(
T="$T/resume" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (resume)"
"$ROOT/bin/bugflow" run "$T/repo" || fail "first run (resume)"
: >"$T/claude-args"; echo $(($(date +%s) + 60)) >"$T/home/runner.next"
# As launchd runs it (--wake, every minute): nothing until the next wake is due.
"$ROOT/bin/bugflow" run --wake || fail "early wake"
sleep 1; [ -s "$T/claude-args" ] && fail "ran before the next wake was due"
# Before it's due, a repo whose issues or PRs changed on GitHub (watch) is checked right away, and the next wake stays.
# A repo's first watch only keeps its ETag, and one that's the same (a 304) is no change.
echo '"e1"' >"$T/watch-etag"
"$ROOT/bin/bugflow" run --wake || fail "first watch"
grep -q 'me/demo-bugs "e1"' "$T/home/watch" || fail "watch kept no ETag: $(cat "$T/home/watch")"
"$ROOT/bin/bugflow" run --wake || fail "unchanged watch"
grep -q 'If-None-Match: "e1" --include repos/me/demo-bugs/issues?state=all' "$T/gh-calls" || fail "watch didn't ask with its ETag"
sleep 1; [ -s "$T/claude-args" ] && fail "ran on a first or unchanged watch"
# A change, but the very jobs the last run had (the first run's above): nothing new, so nothing starts till the
# scheduled check, however often GitHub changes (a failing job's own writes, say), and the next wake stays.
echo '"e2"' >"$T/watch-etag"; next=$(cat "$T/home/runner.next")
"$ROOT/bin/bugflow" run --wake || fail "changed watch, same jobs"
grep -q 'me/demo-bugs "e2"' "$T/home/watch" || fail "watch didn't keep the new ETag"
for _ in $(seq 25); do [ -d "$state/run.lock" ] || break; sleep 0.2; done
sleep 1; [ -s "$T/claude-args" ] && fail "a change started the very jobs the last run had"
[ "$(cat "$T/home/runner.next")" = "$next" ] || fail "a watch's check moved the next wake"
# A change and new jobs: their check now.
echo '"e3"' >"$T/watch-etag"; rm "$state/jobs.last"; ends=$(grep -c ' end ' "$state/runs.log")
"$ROOT/bin/bugflow" run --wake || fail "changed watch"
for _ in $(seq 300); do [ "$(grep -c ' end ' "$state/runs.log")" -ge $((ends + 3)) ] && break; sleep 0.2; done
[ "$(grep -c ' end ' "$state/runs.log")" -ge $((ends + 3)) ] || fail "a change on GitHub didn't start a check"
for _ in $(seq 25); do [ -d "$state/run.lock" ] || [ -n "$(ls -A "$state/claims")" ] || break; sleep 0.2; done
rm "$T/watch-etag"; : >"$T/claude-args"
# bugflow wake (the menubar's refresh): has launchd start its job, which checks every repo before the wake is due, with
# nothing changed on GitHub. The very jobs the last run had still wait, and the next wake stays.
mkdir -p "$T/me/Library/LaunchAgents"
printf '#!/bin/bash\necho "$*" >>"%s"\n' "$T/launchctl-calls" >"$T/bin/launchctl"; chmod +x "$T/bin/launchctl"
HOME="$T/me" "$ROOT/bin/bugflow" wake 2>/dev/null && fail "woke a fixer that isn't installed"
[ -e "$T/home/runner.asked" ] && fail "asked a fixer that isn't installed"
touch "$T/me/Library/LaunchAgents/bugflow.runner.plist"
HOME="$T/me" "$ROOT/bin/bugflow" wake || fail "wake"
grep -qx "kickstart gui/$(id -u)/bugflow.runner" "$T/launchctl-calls" || fail "wake didn't start launchd's job"
next=$(($(date +%s) + 100)); echo $next >"$T/home/runner.next"; : >"$T/gh-calls"
"$ROOT/bin/bugflow" run --wake || fail "asked run, same jobs"
[ -e "$T/home/runner.asked" ] && fail "the ask wasn't taken"
for _ in $(seq 100); do grep -q 'labels=approved' "$T/gh-calls" && [ ! -d "$state/run.lock" ] && break; sleep 0.2; done
grep -q 'labels=approved' "$T/gh-calls" || fail "a wake didn't check the repo"
[ -s "$T/claude-args" ] && fail "a wake started the very jobs the last run had"
[ "$(cat "$T/home/runner.next")" = $next ] || fail "a wake's check moved the next wake"
# With a run going, the ask is passed to it, and no side job starts beside it.
HOME="$T/me" "$ROOT/bin/bugflow" wake || fail "wake beside a run"
mkdir "$state/run.lock"; echo $$ >"$state/run.lock/pid"
"$ROOT/bin/bugflow" run --wake "$T/repo" || fail "asked run beside a held lock"
[ -e "$state/run.lock/asked" ] || fail "a wake didn't ask the run going to look for new work"
[ -s "$T/claude-args" ] && fail "a wake started side jobs beside a held lock"
rm -r "$state/run.lock"
# Paused: nothing asked, nothing started.
: >"$T/launchctl-calls"; touch "$T/home/fixer.paused"
HOME="$T/me" "$ROOT/bin/bugflow" wake >/dev/null || fail "wake while paused"
if [ -e "$T/home/runner.asked" ] || [ -s "$T/launchctl-calls" ]; then fail "woke a paused fixer"; fi
rm "$T/home/fixer.paused" "$T/bin/launchctl"
# Then each registered repo in the background, still running after `run` exits.
echo 0 >"$T/home/runner.next"
ends=$(grep -c ' end ' "$state/runs.log")
since=$(date +%s)
"$ROOT/bin/bugflow" run --wake || fail "background run"
# Up to three minutes: a slow CI runner (the bash 3.2 job's macOS) can take well past ten seconds for it.
for _ in $(seq 900); do [ "$(grep -c ' end ' "$state/runs.log")" -ge $((ends + 3)) ] && break; sleep 0.2; done
[ "$(grep -c ' end ' "$state/runs.log")" -ge $((ends + 3)) ] || fail "background run didn't finish"
# Its side job (#4's device data) may outlast its run: launchd's run doesn't wait for it.
for _ in $(seq 25); do [ -d "$state/run.lock" ] || [ -n "$(ls -A "$state/claims")" ] || break; sleep 0.2; done
[ -d "$state/run.lock" ] && fail "background lock left behind"
[ -n "$(ls -A "$state/claims")" ] && fail "background claims left behind"
# The very jobs the last run had (they didn't clear): two minutes, not one, so a job that keeps coming back doesn't
# start a session every minute.
next_from "$since" 120 || fail "the next wake isn't two minutes after a run with the same jobs again"
# Paused (bugflow pause, the menubar's Pause fixer): launchd's runs don't go, and don't move the next wake.
"$ROOT/bin/bugflow" pause fixer >/dev/null || fail "pause fixer"
[ -e "$T/home/fixer.paused" ] || fail "fixer.paused"
[ -e "$T/home/apps.paused" ] && fail "pausing the fixer paused the installs"
: >"$T/claude-args"; echo 0 >"$T/home/runner.next"
"$ROOT/bin/bugflow" run --wake "$T/repo" || fail "paused wake"
[ -s "$T/claude-args" ] && fail "ran while paused"
[ "$(cat "$T/home/runner.next")" = 0 ] || fail "a paused wake moved the next one"
# A run by hand still goes.
starts=$(grep -c ' start ' "$state/runs.log")
rm -f "$T/launchd-marks"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run by hand while paused"
[ "$(grep -c ' start ' "$state/runs.log")" = $((starts + 3)) ] || fail "a run by hand didn't go while paused"
[ -e "$T/launchd-marks" ] && fail "a run by hand marked as launchd's"
"$ROOT/bin/bugflow" resume fixer >/dev/null || fail "resume fixer"
[ -e "$T/home/fixer.paused" ] && fail "resume left fixer.paused"
# Paused while launchd's run goes: the sessions going finish (#5's fix, and #4's device data, which started beside it)
# and no other starts; the jobs left count as new work.
touch "$T/pause-during"; echo 0 >"$T/home/runner.next"
starts=$(grep -c ' start ' "$state/runs.log")
"$ROOT/bin/bugflow" run --wake "$T/repo" || fail "wake paused during its run"
[ "$(grep -c ' start ' "$state/runs.log")" = $((starts + 2)) ] || fail "started another session once paused"
tail -2 "$state/runs.log" | grep -q '#6' && fail "started #6's fix once paused"
[ -e "$state/jobs.last" ] && fail "jobs.last kept after a pause"
[ -d "$state/run.lock" ] && fail "lock left behind after a pause"
[ -s "$T/launchd-marks" ] || fail "launchd's run not marked in its lock"
rm "$T/pause-during"
# Stopped for bugflow update --interrupt during #5's fix (after #4's device data): its hook ends the session, the run
# starts nothing more and leaves #5 claimed, and the next run resumes the session first, in its log, and nothing else.
echo 'fix #5' >"$T/interrupt-at"; : >"$T/gh-calls"; : >"$T/claude-args"
starts=$(grep -c ' start ' "$state/runs.log")
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run"
[ -e "$T/interrupt-at" ] && fail "the fix wasn't interrupted"
grep -qx -- --settings "$T/claude-args" || fail "sessions run without the interrupt hook"
repo_settings "$T/claude-args"
grep -q '"continue": false' "$T/hook-out" || fail "the hook didn't stop the session"
# A side job's session isn't stopped for the update (its run waits for it instead): no hook.
[ "$(awk '/device data for #4/ { d = 1 } d && s { print; exit } d && $0 == "--settings" { s = 1 }' "$T/claude-args")" = '{}' ] \
    || fail "a side job's session has the interrupt hook"
# The hook itself (the one claude ran, #5's fix's, in fixer slot 1): nothing, quietly, unless a stop was asked for;
# then it leaves its slot's mark, stopped-1.
hook=$(grep -A1 -x -- --settings "$T/claude-args" | grep -m1 hooks | python3 -c \
    'import json, sys; print(json.load(sys.stdin)["hooks"]["PostToolUse"][0]["hooks"][0]["command"])')
H="$state/run.lock" && mkdir "$H"   # its run is over: a lock of the test's own, at the path the hook names
out=$(sh -c "$hook"); code=$?
{ [ $code = 0 ] && [ -z "$out" ] && [ -z "$(ls "$H")" ]; } || fail "the hook did something unasked ($code): $out"
touch "$H/interrupt"
out=$(sh -c "$hook")
{ [ -e "$H/stopped-1" ] \
    && [ "$out" = '{"continue": false, "stopReason": "bugflow is updating itself; it resumes this session after"}' ]; } \
    || fail "the hook didn't stop once asked: $out"
# Or its slot's session alone was, for the closed lid; and not when another slot's was.
rm "$H/interrupt" "$H/stopped-1"; touch "$H/pause-2"
out=$(sh -c "$hook"); [ -z "$out" ] || fail "the hook stopped slot 1's session for slot 2's pause: $out"
touch "$H/pause-1"
out=$(sh -c "$hook")
{ [ "$(cat "$H/stopped-1")" = lid ] && [[ "$out" == '{"continue": false, '*"while the lid is closed"* ]]; } \
    || fail "the hook didn't stop for the closed lid: $out"
rm -rf "$H"
[ "$(grep -c ' start ' "$state/runs.log")" = $((starts + 2)) ] || fail "started another session once interrupted"
grep -q "stopped .* for bugflow's update: the next run resumes it" "$state/runs.log" || fail "runs.log stopped line"
[ -s "$state/resume" ] || fail "nothing saved to resume"
grep -qE '^issue edit 5 .*--remove-label|DELETE repos/me/demo-bugs/issues/5/' "$T/gh-calls" \
    && fail "unclaimed #5 when it was stopped"
grep -q '^issue comment 5' "$T/gh-calls" && fail "said #5's stopped fix had stopped"
[ -d "$state/run.lock" ] && fail "lock left behind after an interrupt"
[ -e "$state/jobs.last" ] && fail "jobs.last kept after an interrupt"
stopped="$(sed -n 's/^session=//p' "$state/resume") $(sed -n 's/^log=//p' "$state/resume")"
# A side job going on #5 (the review of its last push): the resume waits for a later run, so the two never post, rate
# or merge its PR at once; and no run shuts the app's simulator down under it, however long ago its last use.
: >"$T/claude-args"; : >"$T/xcrun-calls"
echo Demo >"$state/sim.used"; touch -t 202001010000 "$state/sim.used"
mkdir -p "$state/claims/bugs-5"; echo $$ >"$state/claims/bugs-5/pid"; : >"$state/claims/bugs-5/side"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run beside a side job on the stopped session's issue"
grep -qx -- --resume "$T/claude-args" && fail "resumed beside a side job on its issue"
[ -s "$state/resume" ] || fail "dropped the resume a side job held up"
[ -s "$T/xcrun-calls" ] && fail "shut the simulator down under a side job: $(cat "$T/xcrun-calls")"
rm -rf "$state/claims/bugs-5" "$state/sim.used"
: >"$T/gh-calls"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "resumed run"
[ -e "$state/resume" ] && fail "resume kept after resuming"
[ "$(grep -c ' start ' "$state/runs.log")" = $((starts + 3)) ] || fail "the resumed run started other sessions"
logged | grep -q "start ${stopped% *} (small: haiku, medium): #5: approved (resumed after bugflow's update)" \
    || fail "runs.log resumed start"
grep -A1 -x -- --resume "$T/claude-args" | grep -qx "${stopped% *}" || fail "didn't resume the stopped session"
grep -q 'bugflow stopped this session to update itself' "$T/claude-args" || fail "resume prompt"
grep -A12 -x -- --resume "$T/claude-args" | grep -qx -- --strict-mcp-config || fail "resume without MCP servers"
grep -A20 -x -- --resume "$T/claude-args" | grep -qx -- --disable-slash-commands || fail "resume with skills"
grep -A20 -x -- --resume "$T/claude-args" | grep -A1 -x -- --system-prompt-snapshot | grep -qx on \
    || fail "resume without its kept system prompt"
# And the instructions again, for after a compaction, when the system prompt is built from this launch's flags.
grep -A26 -x -- --resume "$T/claude-args" | grep -A8 -x -- --append-system-prompt \
    | grep -q '^You fix approved bug reports for Demo' || fail "resume without its instructions"
grep -q '/rename Demo · .* · PR #9 for #5' "$T/claude-args" || fail "resumed session not renamed"
repo_settings "$T/claude-args"
[ "$(grep -c '"result"' "${stopped#* }")" = 2 ] || fail "resumed session not in its log"
grep -q '^api repos/me/demo-bugs/issues/5 --jq' "$T/gh-calls" || fail "#5's fix not checked once it ended"
# On what's left of its budget: small's $2, less the stopped go's $0.10.
grep -A1 -x -- --max-budget-usd "$T/claude-args" | grep -qx 1.90 || fail "resumed on its whole budget"
# Unapproved while it was stopped: dropped, with its claim, and not resumed.
echo 'fix #5' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (to unapprove)"
printf 'OPEN\nfixing\n' >"$T/issue-state"; : >"$T/gh-calls"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run after an unapproval"
rm "$T/issue-state"
[ -s "$T/claude-args" ] && fail "resumed a session whose issue was unapproved"
[ -e "$state/resume" ] && fail "kept a session whose issue was unapproved"
grep -qx 'api -X DELETE repos/me/demo-bugs/issues/5/labels/fixing' "$T/gh-calls" || fail "kept the unapproved claim"
grep -q "#5: didn't resume the fix session bugflow's update stopped .*on a claude/bug-5-… branch" "$state/check.log" \
    || fail "check.log dropped line"
# Its PR open meanwhile (pr-open, claim and all): not resumed, as the check would never start a fix there.
echo 'fix #5' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (to open a PR)"
printf 'OPEN\napproved\nfixing\npr-open\n' >"$T/issue-state"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run after a PR opened"
rm "$T/issue-state"
[ -s "$T/claude-args" ] && fail "resumed a fix whose issue has its PR"
[ -e "$state/resume" ] && fail "kept a fix whose issue has its PR"
# GitHub can't say: kept, tried again, and said once.
echo 'fix #5' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (GitHub down)"
printf '#!/bin/bash\nexit 1\n' >"$T/bin/gh-down"; cp "$T/bin/gh" "$T/bin/gh-up"; cp "$T/bin/gh-down" "$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo"; "$ROOT/bin/bugflow" run "$T/repo"
cp "$T/bin/gh-up" "$T/bin/gh"
[ -s "$state/resume" ] || fail "dropped a resume GitHub couldn't say about"
[ "$(grep -c "couldn't ask GitHub about #5" "$state/check.log")" = 1 ] || fail "GitHub down not said once"
: >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "resumed once GitHub was back"
grep -qx -- --resume "$T/claude-args" || fail "not resumed once GitHub was back"
# Stopped with its fixing refused (left in fixing.retry): the label tried again first, so the session resumes rather
# than being dropped as one its issue no longer wants.
echo 'fix #5' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (fixing refused)"
echo 'me/demo-bugs 5 2026-01-01T00:00:00Z' >"$state/fixing.retry"; printf 'OPEN\napproved\n' >"$T/issue-state"
: >"$T/gh-calls"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "resumed run (fixing refused)"
rm "$T/issue-state"
grep -qxF 'api -X POST repos/me/demo-bugs/issues/5/labels -f labels[]=fixing' "$T/gh-calls" \
    || fail "a resume's refused fixing not tried again"
grep -qx -- --resume "$T/claude-args" || fail "dropped a session whose fixing was refused"
[ -e "$state/fixing.retry" ] && fail "fixing.retry kept after the resumed fix: $(cat "$state/fixing.retry")"
# Its budget spent: not resumed, and what follows its end does.
echo 'fix #5' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (to spend)"
sed -i.bak 's/^spent=.*/spent=2.00/' "$state/resume"
: >"$T/gh-calls"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with the budget spent"
grep -qx -- --resume "$T/claude-args" && fail "resumed a session with its budget spent"
grep -q "not resumed after bugflow's update, its budget spent (\$2.00 of \$2)" "$state/runs.log" \
    || fail "runs.log budget spent line"
grep -q '^api repos/me/demo-bugs/issues/5 --jq' "$T/gh-calls" || fail "#5's fix not checked once its budget was spent"
# Stopped again as it resumed: what it's spent is the session's total so far ($0.30), not that added to the $0.10 it
# had spent before, and the next resume gets the rest of its budget.
echo 'fix #5' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (to stop twice)"
grep -qx 'spent=0.10' "$state/resume" || fail "spent after the first stop"
echo 0.30 >"$T/interrupt-cost"; echo 'bugflow stopped this session to update itself' >"$T/interrupt-at"
"$ROOT/bin/bugflow" run "$T/repo" || fail "resumed run, stopped again"
rm "$T/interrupt-cost"
grep -qx 'spent=0.30' "$state/resume" || fail "spent counted the first go twice: $(grep spent= "$state/resume")"
: >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "resumed after the second stop"
grep -A1 -x -- --max-budget-usd "$T/claude-args" | grep -qx 1.70 || fail "resumed on the rest of its budget"
# Saved by hand (resume <key>=<value> lines): read as data, never run.
resume() {
    printf 'session=s-1\nlog=%s\ntier=small\nmodel=haiku\neffort=low\nbudget=2\nkind=%s\nissue=5\n' "$T/s-1.jsonl" "$1"
    printf 'reasons=#5: PR #9 has failing checks\nstarted=\nspent=0\ncheckout=%s\nstopped=%s\n' \
        "$(cd "$T/repo" && pwd -P)" "$2"
    # shellcheck disable=SC2016 # kept as it is: what a sourced file would run
    printf 'x=$(touch %s/ran)\nr_session=$(touch %s/ran)\n' "$T" "$T"
} >"$state/resume"
# Another checkout's (of the same repo): left for that checkout's run.
mkdir "$T/elsewhere"
resume review "$(date +%s)"; sed -i.bak "s|^checkout=.*|checkout=$T/elsewhere|" "$state/resume"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with another checkout's resume"
grep -A1 -x -- --resume "$T/claude-args" | grep -qx s-1 && fail "resumed another checkout's session"
[ -s "$state/resume" ] || fail "dropped another checkout's resume"
# That checkout gone a moment (a volume unmounted, say): still left be.
rmdir "$T/elsewhere"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a just-gone checkout's resume"
[ -s "$state/resume" ] || fail "gave up a resume whose checkout went a moment ago"
# Gone over an hour: given up from here, the fix back to the owner.
: >"$T/gh-calls"; : >"$T/claude-args"
sed -i.bak -e 's/^kind=.*/kind=fix/' -e "s/^stopped=.*/stopped=$(($(date +%s) - 4000))/" "$state/resume"
printf '#!/bin/bash\necho "$*" >>%q\ncase "$*" in "api repos/me/demo-bugs/issues/5 --jq .labels"*) echo fixing ;; esac\n' \
    "$T/gh-calls" >"$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a gone checkout's resume"
cp "$T/bin/gh-up" "$T/bin/gh"
[ -e "$state/resume" ] && fail "kept a gone checkout's resume"
grep -A1 -x -- --resume "$T/claude-args" | grep -qx s-1 && fail "resumed a gone checkout's session"
grep -q "s-1: not resumed, stopped for bugflow's update in $T/elsewhere, which is gone" "$state/runs.log" \
    || fail "runs.log gone checkout line"
grep -qx 'issue edit 5 --repo me/demo-bugs --remove-label fixing --remove-label approved' "$T/gh-calls" \
    || fail "a gone checkout's fix not given back"
# A review whose PR closed meanwhile (its issue still pr-open): not resumed.
resume review "$(date +%s)"; printf 'OPEN\npr-open\n' >"$T/issue-state"; echo closed >"$T/pr-state"
: >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a review whose PR closed"
[ -s "$T/claude-args" ] && fail "resumed a review whose PR closed"
[ -e "$state/resume" ] && fail "kept a review whose PR closed"
[ -e "$T/ran" ] && fail "ran what the resume file had"
echo open >"$T/pr-state"
resume review "$(date +%s)"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a review whose PR is open"
grep -A1 -x -- --resume "$T/claude-args" | grep -qx s-1 || fail "didn't resume a review whose PR is open"
rm "$T/issue-state" "$T/pr-state"
# Never resumed for over a day, with GitHub down: kept until GitHub can take the fix back.
resume fix $(($(date +%s) - 90000)); : >"$T/claude-args"
cp "$T/bin/gh-down" "$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo"
cp "$T/bin/gh-up" "$T/bin/gh"
[ -s "$state/resume" ] || fail "gave up a day-old fix GitHub couldn't take back"
[ -s "$T/claude-args" ] && fail "resumed a day-old stop with GitHub down"
# Three days on, GitHub still down (an issue deleted, say): dropped anyway, so the repo's runs go on.
sed -i.bak "s/^stopped=.*/stopped=$(($(date +%s) - 300000))/" "$state/resume"
cp "$T/bin/gh-down" "$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo"
cp "$T/bin/gh-up" "$T/bin/gh"
[ -e "$state/resume" ] && fail "kept a resume GitHub couldn't take back for three days"
grep -q "#5: dropped the session bugflow's update stopped (s-1) three days ago" "$state/check.log" \
    || fail "check.log three-day line"
# A day-old one with GitHub back: given up, the fix back to the owner.
resume fix $(($(date +%s) - 90000))
: >"$T/gh-calls"
printf '#!/bin/bash\necho "$*" >>%q\ncase "$*" in "api repos/me/demo-bugs/issues/5 --jq .labels"*) echo fixing ;; esac\n' \
    "$T/gh-calls" >"$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a day-old resume"
cp "$T/bin/gh-up" "$T/bin/gh"
[ -s "$T/claude-args" ] && fail "resumed a day-old stop"
[ -e "$state/resume" ] && fail "kept a day-old stop"
grep -q "s-1: not resumed, stopped for bugflow's update over a day ago" "$state/runs.log" || fail "runs.log day-old line"
grep -qx 'issue edit 5 --repo me/demo-bugs --remove-label fixing --remove-label approved' "$T/gh-calls" \
    || fail "day-old fix not given back: $(cat "$T/gh-calls")"
# None named: all three; a name it doesn't know: nothing.
"$ROOT/bin/bugflow" pause >/dev/null || fail "pause all"
[ -e "$T/home/apps.paused" ] || fail "apps.paused"
[ -e "$T/home/optimizer.paused" ] || fail "pause with none named left the optimizer"
"$ROOT/bin/bugflow" resume fixer bogus 2>/dev/null && fail "resumed something unknown"
[ -e "$T/home/fixer.paused" ] || fail "a bad resume resumed the fixer"
"$ROOT/bin/bugflow" resume >/dev/null || fail "resume all"
[ -e "$T/home/fixer.paused" ] || [ -e "$T/home/apps.paused" ] || [ -e "$T/home/optimizer.paused" ] \
    && fail "resume left a pause"
: >"$T/claude-args"
# Nothing to do: no run, and the next wake two minutes on.
printf '#!/bin/bash\necho "[]"\n' >"$T/bin/gh"
echo 0 >"$T/home/runner.next"
since=$(date +%s)
"$ROOT/bin/bugflow" run --wake "$T/repo"; [ -s "$T/claude-args" ] && fail "ran with nothing to do"
next_from "$since" 120 || fail "the next wake isn't two minutes after a run with nothing to do"
# Forced: one housekeeping session.
"$ROOT/bin/bugflow" run --force "$T/repo" || fail "forced run"
logged | grep -q 'start .* (housekeeping: sonnet, low): forced test run' || fail "forced housekeeping"
grep -q 'Your job this run: close out and owner notes' "$T/claude-args" || fail "forced job"
echo "resume: ok, ${SECONDS}s"
) >"$T/resume.out" 2>&1 & part resume

# Merges with no session, code_issues and the optimizer: in a $T of their own too.
(
T="$T/merge" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (merge)"
# A low-risk fix that looks good, its checks passed since its review: merged with no session.
: >"$T/claude-args"; : >"$T/gh-calls"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
# The owner pausing the fixer while launchd's run checks.
[ -e "$T/pause-during" ] && touch "$T/home/fixer.paused"
fix='{"author": {"login": "me"}, "body": "### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/7", "createdAt": "2026-01-01T00:00:00Z"}'
good='{"author": {"login": "github-actions"}, "body": "### 🤖 Review (Claude)\\n**Verdict:** looks good to merge\\n**Findings:** None.\\n**On screen:** no\\n**Reviewed:** \`abc1234\`", "createdAt": "2026-01-03T00:00:00Z"}'
low='{"author": {"login": "github-actions"}, "body": "### 🛡 Risk (Claude): low\\n**Checked:** \`abc1234\`", "createdAt": "2026-01-03T00:00:01Z"}'
# The local review's summary, not the Review workflow's.
[ -e "$T/own" ] && good=\$(sed 's/github-actions/me/; s/### 🤖/<!-- bugflow-review --> &/' <<<"\$good")
fixrest='{"user": {"login": "me"}, "body": "### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/7", "created_at": "2026-01-01T00:00:00Z"}'
case "\$*" in
  *"/issues?state=open&labels=pr-open&"*) echo '[{"number": 3, "labels": [], "comments": 1}]' ;;
  "api repos/me/demo-bugs/issues/3/comments"*) echo "[[{\"user\": {\"login\": \"me\"}, \"body\": \"👍\", \"created_at\": \"2025-12-31T00:00:00Z\"}, \$fixrest]]" ;;
  *"/issues?"*) echo '[]' ;;
  "api repos/me/demo/pulls/7") echo '{"state": "open", "merged_at": null}' ;;
  "api repos/me/demo-bugs/issues/3") echo '{"number": 3, "state": "open", "labels": [{"name": "pr-open"}], "comments": 1}' ;;
  "pr view 7 "*) echo "{\"headRefOid\": \"abc1234def\", \"headRefName\": \"claude/bug-3-fix\", \"state\": \"OPEN\",
    \"mergeable\": \"MERGEABLE\", \"body\": \"\$(cat "$T/pr-body" 2>/dev/null)\",
    \"labels\": [{\"name\": \"fixer\"}, {\"name\": \"risk-low\"}\$(cat "$T/more-labels" 2>/dev/null)], \"reviews\": [],
    \"author\": {\"login\": \"me\"}, \"isCrossRepository\": false,
    \"commits\": [{\"committedDate\": \"2026-01-02T00:00:00Z\"}], \"comments\": [\$good, \$low],
    \"statusCheckRollup\": [{\"__typename\": \"CheckRun\", \"name\": \"test\", \"status\": \"COMPLETED\",
    \"conclusion\": \"SUCCESS\"}, {\"__typename\": \"StatusContext\", \"context\": \"Claude review\",
    \"state\": \"SUCCESS\"}]}" ;;
  "api "*) echo '[[]]' ;;
  "pr merge "*|"pr comment "*) cat >/dev/null ;;
  *) echo '[]' ;;
esac
SH
# Paused as launchd's run checks: it merges nothing.
touch "$T/pause-during"; echo 0 >"$T/home/runner.next"
"$ROOT/bin/bugflow" run --wake "$T/repo" || fail "merge run paused"
grep -q '^pr view 7 ' "$T/gh-calls" || fail "the paused merge run didn't check"
grep -q '^pr merge ' "$T/gh-calls" && fail "merged after a pause"
rm "$T/pause-during" "$T/home/fixer.paused"
"$ROOT/bin/bugflow" run "$T/repo" || fail "merge run"
grep -qx 'pr merge 7 --repo me/demo --merge --match-head-commit abc1234def' "$T/gh-calls" || fail "merged once checks passed"
grep -q '#3: PR #7 is ready to merge .*: #3: merged PR #7 (abc1234)' "$state/reviews.log" || fail "reviews.log merge"
[ -s "$T/claude-args" ] && fail "started Claude to merge"
# One with screenshots waits for the owner's 👍 instead: labeled awaiting-approval and said so, with no session.
: >"$T/gh-calls"; printf ', {"name": "screenshots"}' >"$T/more-labels"
printf '![before](https://x/1.png) ![after](https://x/2.png)' >"$T/pr-body"
"$ROOT/bin/bugflow" run "$T/repo" || fail "ask run"
grep -qx 'pr edit 7 --repo me/demo --add-label awaiting-approval' "$T/gh-calls" || fail "labeled awaiting-approval"
grep -q '^pr merge ' "$T/gh-calls" && fail "merged without a 👍"
grep -q "#3: PR #7 is ready but for Sam's 👍: #3: PR #7 labeled awaiting-approval" "$state/reviews.log" \
    || fail "reviews.log ask"
[ -s "$T/claude-args" ] && fail "started Claude to ask"
# What a dropped connection left of a local review is posted, with no session.
: >"$T/gh-calls"; touch "$T/own"; rm -f "$state"/jobs*.last; mkdir -p "$state/reviews"
printf '%s\n' '{"pr": "7", "sha": "abc1234def", "fixer": true, "since": 1767400000, "answer": "sensitive\n- the runner", "tries": 0,
  "state": "success", "said": "looks good to merge"}' >"$state/reviews/unfinished-abc1234def"
"$ROOT/bin/bugflow" run "$T/repo" || fail "finish run"
grep -q '^pr edit 7 --repo me/demo --add-label sensitive-area ' "$T/gh-calls" || fail "finish: labeled"
grep -q '^pr comment 7 ' "$T/gh-calls" || fail "finish: rating posted"
grep -q "#3: the risk rating of PR #7 is still to post (abc1234): #3: posted PR #7's risk rating (sensitive)" \
    "$state/reviews.log" || fail "reviews.log finish"
[ -e "$state/reviews/unfinished-abc1234def" ] && fail "finish: kept what it posted"
[ -s "$T/claude-args" ] && fail "started Claude to finish a review"
rm "$T/own"
rm "$T/more-labels" "$T/pr-body"
# With code_issues, the code repo's own issues are bug reports too: a pass of their own after the bug repository's,
# its sessions told so (BUGFLOW_SOURCE=code), on issue-N branches, and named demo#N in the logs and session names.
# Both repos have an approved #6: each pass claims, fixes and names only its own.
: >"$T/claude-args"; : >"$T/gh-calls"; : >"$T/claude-sources"; rm -f "$state"/jobs*.last
cp "$T/repo/.github/bugflow.json" "$T/bugflow.json.saved"
python3 -c 'import json, sys; v = json.load(open(sys.argv[1])); v["code_issues"] = {"label": "audit"}
json.dump(v, open(sys.argv[1], "w"))' "$T/repo/.github/bugflow.json"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  "api repos/me/demo/issues?state=open&labels=approved&"*) echo '[{"number": 6, "labels": [{"name": "size-small"}]}]' ;;
  "api repos/me/demo-bugs/issues?state=open&labels=approved&"*)
    if [ -e "$T/bugs-six" ]; then echo '[{"number": 6, "labels": [{"name": "size-small"}]}]'; else echo '[]'; fi ;;
  "api repos/me/demo/issues/6 --jq"*|"api repos/me/demo-bugs/issues/6 --jq"*) printf 'approved\npr-open\n' ;;
  "issue edit "*|"issue comment "*) ;;
  *) echo '[]' ;;
esac
SH
touch "$T/bugs-six"
[ "$("$ROOT/bin/bugflow" sources "$T/repo")" = $'bugs\ncode' ] || fail "bugflow sources"
[ "$("$ROOT/bin/bugflow" check "$T/repo" | tail -n +2)" = $'#6: approved\ndemo#6: approved' ] \
    || fail "check of both sources: $("$ROOT/bin/bugflow" check "$T/repo")"
"$ROOT/bin/bugflow" run "$T/repo" || fail "code issues run"
grep -qF 'api repos/me/demo-bugs/issues?state=open&labels=approved&' "$T/gh-calls" || fail "bug repository's pass"
logged | grep -q 'start .* (small: haiku, medium): demo#6: approved' || fail "runs.log start demo#6"
grep -q 'Your job this run: fix demo#6 (steps 3 to 6' "$T/claude-args" || fail "code issue's job"
grep -qx 'Demo · .* · demo#6' "$T/claude-args" || fail "code issue's session name"
grep -q 'claude/issue-N-<short-slug>' "$T/claude-args" || fail "code issue's instructions"
grep -q 'gh issue list --repo me/demo ' "$T/claude-args" || fail "code issue's instructions name the code repo"
grep -qxF 'api -X POST repos/me/demo/issues/6/labels -f labels[]=fixing' "$T/gh-calls" || fail "claimed demo#6"
grep -qxF 'api -X POST repos/me/demo-bugs/issues/6/labels -f labels[]=fixing' "$T/gh-calls" \
    || fail "claimed the bug repository's #6"
[ "$(grep -cF 'issues/6/labels -f labels[]=fixing' "$T/gh-calls")" = 2 ] || fail "claimed a #6 twice: $(cat "$T/gh-calls")"
logged | grep -q 'start .* (small: haiku, medium): #6: approved' || fail "runs.log start #6"
grep -q 'claude/bug-N-<short-slug>' "$T/claude-args" || fail "the bug repository's #6 instructions"
[ "$(sort -u "$T/claude-sources")" = $'source=bugs\nsource=code' ] \
    || fail "sessions' BUGFLOW_SOURCE: $(cat "$T/claude-sources")"
[ "$(head -1 "$T/claude-sources")" = source=bugs ] || fail "the bug repository's pass goes first"
[ -s "$state/jobs.code.last" ] || fail "the code repo's pass keeps its own jobs.last"
[ -s "$state/jobs.last" ] || fail "the bug repository's pass keeps its own jobs.last"
rm "$T/bugs-six"
# A session the update stopped in the code repo's pass: its issue is the code repo's (here no longer wanting it).
resume_file() {
    printf '%s\n' session=s1 "log=$T/none.jsonl" tier=small model=haiku effort=medium budget=2 kind=fix issue=6 \
        "reasons=demo#6: approved" started= spent=0 "checkout=$(cd "$T/repo" && pwd -P)" "stopped=$(date +%s)" \
        source=code >"$state/resume"
}
resume_file; : >"$T/gh-calls"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with the code repo's resume"
grep -qF 'api repos/me/demo/issues/6 --jq (.state' "$T/gh-calls" || fail "asked the wrong repo about demo#6"
grep -qx 'api -X DELETE repos/me/demo/issues/6/labels/fixing' "$T/gh-calls" || fail "demo#6's claim not dropped"
grep -q "demo#6: didn't resume the fix session" "$state/check.log" || fail "check.log about demo#6's resume"
grep -qE '^issue (view|edit|comment) 6 --repo me/demo-bugs|repos/me/demo-bugs/issues/6' "$T/gh-calls" \
    && fail "touched the bug repository's #6"
cp "$T/bugflow.json.saved" "$T/repo/.github/bugflow.json"
# And one with code_issues taken out since: dropped, said once, and nothing resumed.
resume_file; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with a resume from a source gone"
[ -e "$state/resume" ] && fail "kept a resume whose source is gone"
grep -q "dropped the session bugflow's update stopped (s1): it was for the code source" "$state/check.log" \
    || fail "check.log about the resume whose source is gone"
grep -qx -- --resume "$T/claude-args" && fail "resumed a session whose source is gone"
# The optimizer: never so far (no fix merged), and GitHub asked at most hourly while it isn't due.
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  # The fixer's merged PRs, for the optimizer's count and inputs (none unless the test says).
  "pr list --repo me/demo --state merged --label fixer "*) cat "$T/merged" 2>/dev/null || echo '[]' ;;
  "issue create --repo me/bugflow "*) echo https://github.com/me/bugflow/issues/7 ;;
  "issue create "*) echo https://github.com/me/demo/issues/50 ;;
  *) echo '[]' ;;
esac
SH
[ -e "$T/optimize" ] && fail "the optimizer ran with no fixes merged"
grep -q '(optimize: ' "$state/runs.log" && fail "an optimize session with no fixes merged"
[ -s "$state/optimize.checked" ] || fail "the optimizer's count not marked"
: >"$T/gh-calls"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run after the optimizer's count"
grep -q '^pr list .*--label fixer' "$T/gh-calls" && fail "counted the merged fixes again within the hour"
# Ten merged in the last week, and an hour since it asked: a session at the end of the run (here with no fixes).
now=$(python3 -c 'import datetime; print(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))')
python3 -c 'import json, sys; print(json.dumps([{"number": n, "mergedAt": sys.argv[1]} for n in range(10)]))' "$now" \
    >"$T/merged"
echo $(($(date +%s) - 3700)) >"$state/optimize.checked"
mkdir -p "$T/repo/.claude/worktrees/bugflow-fixer"   # main, as the fixer's worktree has it (no origin here)
# Paused (bugflow pause optimizer, the menubar's Pause optimizer): due, but no run starts it, by hand either, nor asks
# GitHub; the fixer's pause stays off. Resumed, the next run starts it.
"$ROOT/bin/bugflow" pause optimizer >/dev/null || fail "pause optimizer"
[ -e "$T/home/optimizer.paused" ] || fail "optimizer.paused"
[ -e "$T/home/fixer.paused" ] && fail "pausing the optimizer paused the fixer"
shown=$("$ROOT/bin/bugflow" status "$T/repo" 2>&1)
grep -q '^The optimizer is paused (since ' <<<"$shown" || fail "status about the optimizer's pause: $shown"
: >"$T/gh-calls"; starts=$(grep -c ' start ' "$state/runs.log")
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with the optimizer paused"
[ "$(grep -c ' start ' "$state/runs.log")" = "$starts" ] || fail "the optimizer ran while paused"
grep -q '^pr list .*--label fixer' "$T/gh-calls" && fail "the optimizer counted while paused"
"$ROOT/bin/bugflow" resume optimizer >/dev/null || fail "resume optimizer"
[ -e "$T/home/optimizer.paused" ] && fail "resume left optimizer.paused"
: >"$T/gh-calls"; : >"$T/claude-args"; starts=$(grep -c ' start ' "$state/runs.log")
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with the optimizer due"
[ "$(grep -c ' start ' "$state/runs.log")" = $((starts + 1)) ] || fail "the optimizer's session"
# (Its lines whole before grep, which under pipefail would otherwise fail the pipe when grep -q quits early.)
grep -q 'start .* (optimize: opus, high): 10 fixes merged since ' <<<"$(logged | tail -2)" \
    || fail "runs.log optimize start: $(tail -2 "$state/runs.log")"
grep -q 'merged:>=' "$T/gh-calls" || fail "the optimizer's count"
grep -q '^label create bugflow-optimize --repo me/demo ' "$T/gh-calls" || fail "the optimizer's label"
grep -q '^label create bugflow-optimize --repo me/bugflow ' "$T/gh-calls" || fail "the optimizer's label in bugflow's repo"
digest=("$T"/optimize/me--demo/*/digest.md)
grep -q "^# Demo: the fixer's sessions since" "${digest[0]}" || fail "the optimizer's digest"
grep -qF " · small: haiku, medium · \$0.25 · " "${digest[0]}" || fail "the digest's sessions"
# Read-only: file tools confined to its inputs, the streams and the fixer's worktree, Write only to its proposals.
grep -qx 'Read,Glob,Grep,Write' "$T/claude-args" || fail "the optimizer's tools"
grep -A1 -x -- --permission-mode "$T/claude-args" | grep -qx dontAsk || fail "the optimizer asks nothing"
# (every session's --disallowedTools names a Bash rule: a denial, not Bash)
grep -vxF 'Bash(gh issue reopen:*)' "$T/claude-args" | grep -q '^Bash' && fail "the optimizer has Bash"
grep -qx "Edit(/$T/optimize/me--demo/.*/out/\*\*)" "$T/claude-args" || fail "the optimizer writes only its proposals"
grep -qx "Read(/$T/home/me--demo/runs/\*\*)" "$T/claude-args" || fail "the optimizer reads the streams"
grep -qx "Read(/$(cd "$T/repo" && pwd -P)/.claude/worktrees/bugflow-fixer/\*\*)" "$T/claude-args" \
    || fail "the optimizer reads main in the fixer's worktree"
grep -qx "Read(/$ROOT/runner/\*\*)" "$T/claude-args" || fail "the optimizer reads bugflow's own code"
grep -qx "Read(/$ROOT/\*\*)" "$T/claude-args" && fail "the optimizer reads all of bugflow's checkout"
grep -q "^Your inputs are in $T/optimize/me--demo/" "$T/claude-args" || fail "the optimizer's first message names its inputs"
for input in digest.md filed.json filed-bugflow.json fixes.json; do [ -s "${digest[0]%/*}/$input" ] || fail "the optimizer's $input"; done
# The runner files its proposal, labeled, and says so.
grep -qx 'issue create --repo me/demo --label bugflow-optimize --title Optimizer: Cache the build --body-file -' "$T/gh-calls" \
    || fail "the optimizer's proposal filed: $(grep 'issue create' "$T/gh-calls")"
grep -q 'the optimizer: opened https://github.com/me/demo/issues/50: Optimizer: Cache the build' "$state/check.log" \
    || fail "check.log about the optimizer's issue"
# What only bugflow could fix goes to bugflow's own repo.
grep -qx 'issue create --repo me/bugflow --label bugflow-optimize --title Optimizer: Retry a flaky build once --body-file -' \
    "$T/gh-calls" || fail "the optimizer's proposal for bugflow filed: $(grep 'issue create' "$T/gh-calls")"
grep -q 'opened https://github.com/me/bugflow/issues/7: Optimizer: Retry a flaky build once' "$state/check.log" \
    || fail "check.log about the optimizer's issue for bugflow"
grep -A2 -x -- --append-system-prompt "$T/claude-args" | grep -q "^You are bugflow's optimizer for Demo" \
    || fail "the optimizer's instructions in its system prompt"
# shellcheck disable=SC2016 # the backticks are the prompt's
grep -qF 'bugflow-optimize` and, in `me/demo`, the label that makes it a' "$T/claude-args" \
    || fail "the optimizer's rendered rules"
grep -qx 'Demo · .* · optimize' "$T/claude-args" || fail "the optimizer's session name"
repo_settings "$T/claude-args"
grep -q '{{' "$T/claude-args" && fail "unrendered placeholder in the optimizer's"
last=$(cat "$state/optimize.last")
[ $(($(date +%s) - last)) -lt 60 ] || fail "the optimizer's go not marked"
# Done for a day: the next run doesn't even ask GitHub.
rm -f "$state/optimize.checked"; : >"$T/gh-calls"; starts=$(grep -c ' start ' "$state/runs.log")
"$ROOT/bin/bugflow" run "$T/repo" || fail "run the optimizer just ran in"
grep -q '(optimize: ' <(tail -n +$((starts + 1)) <(grep ' start ' "$state/runs.log")) && fail "the optimizer ran twice in a day"
grep -q '^pr list .*--label fixer' "$T/gh-calls" && fail "counted the merged fixes within the day"
# The owner's 👍 on a plan: labeled approved and said so with no session, then the jobs read again, so its fix starts
# in the same run (once labeled, the approved list has it and the search for approvals doesn't).
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
plan='{"author": {"login": "github-actions"}, "body": "### 🤖 Triage (Claude) · small fix", "createdAt": "2026-01-01T00:00:00Z"}'
yes='{"author": {"login": "me"}, "body": "👍 and the dark one", "createdAt": "2026-01-02T00:00:00Z", "url": "https://github.com/me/demo-bugs/issues/8#issuecomment-1"}'
case "\$*" in
  "issue edit 8 "*"--add-label approved"*) touch "$T/approved-8" ;;
  *"/issues?state=open&labels=approved&"*)
    if [ -e "$T/approved-8" ]; then echo '[{"number": 8, "labels": [{"name": "size-small"}, {"name": "approved"}]}]'; else echo '[]'; fi ;;
  "issue list "*"commenter:me "*)
    if [ -e "$T/approved-8" ]; then echo '[]'; else echo "[{\"number\": 8, \"labels\": [{\"name\": \"recommend-close\"}], \"comments\": [\$plan, \$yes]}]"; fi ;;
  "api repos/me/demo-bugs/issues/8 --jq (.state"*) printf 'OPEN\\napproved\\nfixing\\n' ;;
  "api repos/me/demo-bugs/issues/8 --jq"*) printf 'approved\\npr-open\\n' ;;
  "api repos/me/demo-bugs/issues/8") echo '{"number": 8, "state": "open", "labels": [{"name": "recommend-close"}], "comments": 2}' ;;
  "api repos/me/demo-bugs/issues/8/comments"*) echo '[[{"user": {"login": "github-actions[bot]"}, "body": "### 🤖 Triage (Claude) · small fix", "created_at": "2026-01-01T00:00:00Z"}, {"user": {"login": "me"}, "body": "👍 and the dark one", "created_at": "2026-01-02T00:00:00Z", "html_url": "https://github.com/me/demo-bugs/issues/8#issuecomment-1"}]]' ;;
  "issue comment "*) cat >>"$T/approved-comment" ;;
  *) echo '[]' ;;
esac
SH
: >"$T/gh-calls"; : >"$T/claude-args"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with an approval"
grep -qx 'issue edit 8 --repo me/demo-bugs --add-label approved --add-label recommend-fix' "$T/gh-calls" \
    || fail "approval labels: $(grep '^issue edit' "$T/gh-calls")"
grep -qx 'issue edit 8 --repo me/demo-bugs --remove-label recommend-close' "$T/gh-calls" || fail "approval's recommendation"
grep -q 'issuecomment-1' "$T/approved-comment" || fail "approval comment: $(cat "$T/approved-comment")"
grep -q '<!-- bugflow-approved -->' "$T/approved-comment" || fail "approval comment's mark"
grep -q '#8: approved (approved, recommend-fix; took off recommend-close)' "$state/check.log" || fail "check.log approval"
logged | grep -q 'start .* (small: haiku, medium): #8: approved$' || fail "the approved fix didn't start in the same run"
grep -q '^Your job this run: fix #8 ' "$T/claude-args" || fail "the approved fix's job"
# Turned off in bugflow.json: never.
python3 -c 'import json, sys; c = json.load(open(sys.argv[1])); c["optimize"] = False; json.dump(c, open(sys.argv[1], "w"))' \
    "$T/repo/.github/bugflow.json"
echo $(($(date +%s) - 90000)) >"$state/optimize.last"; : >"$T/gh-calls"
"$ROOT/bin/bugflow" run "$T/repo" || fail "run with the optimizer off"
grep -q '^pr list .*--label fixer' "$T/gh-calls" && fail "the optimizer counted while off"
cp "$T/bugflow.json.saved" "$T/repo/.github/bugflow.json"; rm -f "$T/merged"
"$ROOT/bin/bugflow" unregister "$T/repo" >/dev/null || fail unregister
[ -z "$("$ROOT/bin/bugflow" list)" ] || fail "still listed after unregister"
echo "merge: ok, ${SECONDS}s"
) >"$T/merge.out" 2>&1 & part merge

# The local review (review.local): a real origin, with main and the fix as PR #9's head (a symlink in it, too); the
# fixer's session "opens" it, the review finds something, the fixer is resumed and pushes, the second review looks
# good and the risk is low, so it merges.
(
L="$T/local"
mkdir -p "$L/bin" "$L/home"
fast_tools "$L/bin"
git init -q --bare "$L/origin.git"
git clone -q "$L/origin.git" "$L/repo" 2>/dev/null
mkdir -p "$L/repo/.github"
cat >"$L/repo/.github/bugflow.json" <<'JSON'
{"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me", "owner_name": "Sam",
 "verify": ["make test"], "review": {"local": true}, "code_issues": false}
JSON
printf 'one\n' >"$L/repo/app.txt"
git -C "$L/repo" add -A && git -C "$L/repo" commit -qm main && git -C "$L/repo" push -q origin HEAD:refs/heads/main
git -C "$L/repo" checkout -qb claude/bug-5-x
printf 'two\n' >"$L/repo/app.txt"
ln -s /etc/hosts "$L/repo/link"
git -C "$L/repo" add -A && git -C "$L/repo" commit -qm fix && git -C "$L/repo" push -q origin HEAD:refs/pull/9/head
git -C "$L/repo" rev-parse HEAD >"$L/head"
first=$(cat "$L/head")
git -C "$L/repo" checkout -q --detach origin/main 2>/dev/null || git -C "$L/repo" checkout -q main
cat >"$L/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$L/gh-calls"
fix='{"author": {"login": "me"}, "body": "<!-- claude-desktop -->\\n### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/9", "createdAt": "2026-01-01T00:00:00Z"}'
fixrest='{"user": {"login": "me"}, "body": "<!-- claude-desktop -->\\n### 🛠 Fix ready (Claude, desktop)\\n**PR:** https://github.com/me/demo/pull/9", "created_at": "2026-01-01T00:00:00Z"}'
case "\$*" in
  *"/issues?state=open&labels=approved&"*) echo '[{"number": 5, "labels": [{"name": "size-small"}]}]' ;;
  *"/issues?state=open&labels=pr-open&"*) if [ -e "$L/pr-open" ]; then echo '[{"number": 5, "labels": [], "comments": 1}]'; else echo '[]'; fi ;;
  *"/issues?"*) echo '[]' ;;
  "api repos/me/demo-bugs/issues/5 --jq"*) echo pr-open ;;
  "api repos/me/demo-bugs/issues/5") echo '{"number": 5, "state": "open", "labels": [{"name": "pr-open"}], "comments": 1}' ;;
  "api repos/me/demo-bugs/issues/5/comments"*) echo "[[{\"user\": {\"login\": \"me\"}, \"body\": \"👍\", \"created_at\": \"2025-12-31T00:00:00Z\"}, \$fixrest]]" ;;
  "api repos/me/demo/pulls/9") echo "{\"number\": 9, \"state\": \"open\", \"merged_at\": null, \"draft\": false,
    \"user\": {\"login\": \"me\"}, \"head\": {\"sha\": \"\$(cat "$L/head")\", \"repo\": {\"full_name\": \"me/demo\"}},
    \"base\": {\"repo\": {\"full_name\": \"me/demo\"}}, \"labels\": [{\"name\": \"fixer\"}], \"title\": \"Fix\",
    \"body\": \"Bug #5\"}" ;;
  "api repos/me/demo/issues/9/comments?per_page=100 --paginate --slurp") echo '[[]]' ;;
  "pr view 9 "*) echo "{\"number\": 9, \"state\": \"OPEN\", \"isDraft\": false, \"isCrossRepository\": false,
    \"author\": {\"login\": \"me\"}, \"headRefOid\": \"\$(cat "$L/head")\", \"headRefName\": \"claude/bug-5-x\",
    \"labels\": [{\"name\": \"fixer\"}],
    \"title\": \"Fix\", \"body\": \"Bug #5\", \"comments\": [], \"reviews\": [], \"mergeable\": \"MERGEABLE\",
    \"commits\": [{\"committedDate\": \"2026-01-02T00:00:00Z\"}],
    \"statusCheckRollup\": [{\"__typename\": \"CheckRun\", \"name\": \"test\", \"status\": \"COMPLETED\",
    \"conclusion\": \"SUCCESS\"}]}" ;;
  "api repos/me/demo/pulls/9/comments --paginate --slurp"|"api repos/me/demo/issues/9/reactions --paginate --slurp") echo '[[]]' ;;
  "api repos/me/demo/pulls/9/files --paginate --slurp") echo '[[{"filename": "app.txt", "status": "modified", "patch": "@@ -1 +1 @@\n-one\n+two"}]]' ;;
  "api repos/me/demo/pulls/9/reviews "*|"api repos/me/demo/issues/9/comments -F body=@- "*|"pr comment 9 "*) { echo "== \$*"; cat; echo; } >>"$L/posted" ;;
  "issue list "*) echo '[]' ;;
esac
SH
cat >"$L/bin/claude" <<SH
#!/bin/bash
{ printf '%s\n' "\$@"; echo "-- in \$PWD"; } >>"$L/claude-args"
# Every session on #5 (a fix, its review rounds, the local review and risk check after its push, a side job's review)
# goes under #5's claim, held from the fix's start until its local review is done (not a /rename).
[ "\$2" = --resume ] && [[ "\$3" == /rename* ]] || [ -d "$L/home/me--demo/claims/bugs-5" ] || echo "\$*" >>"$L/unclaimed"
case " \$* " in
  *" --restricted "*)
    dirs=() adding=0
    for a in "\$@"; do
      if [ "\$a" = --add-dir ]; then adding=1; continue; fi
      if [ \$adding = 1 ]; then case \$a in --*) adding=0 ;; *) dirs+=("\$a"); continue ;; esac; fi
    done
    out=\${dirs[1]}
    { [ -f link ] && [ ! -L link ]; } || echo "link isn't a plain file in \$PWD" >>"$L/bad"
    case \$out in
      */review)
        n=\$(( \$(cat "$L/reviews" 2>/dev/null || echo 0) + 1 )); echo \$n >"$L/reviews"
        if [ \$n = 1 ]; then
          printf '### 🤖 Review (Claude)\\n**Verdict:** merge after fixes\\n**Findings:**\\n1. app.txt:1 wrong\\n' >"\$out/summary.md"
          echo '[{"path": "app.txt", "line": 1, "body": "wrong value"}, {"path": "app.txt", "line": 99, "body": "far"}]' >"\$out/comments.json"
        else
          printf '### 🤖 Review (Claude)\\n**Verdict:** looks good to merge\\n**Findings:** None.\\n**On screen:** no\\n' >"\$out/summary.md"
          echo '[]' >"\$out/comments.json"
        fi ;;
      */risk) printf 'low\\n- wording only\\n' >"\$out/risk.md" ;;
    esac
    echo '{"type": "result", "total_cost_usd": 0.5, "result": "Answered."}' ;;
  *"/rename "*) ;;
  *" --resume "*)
    # A fixer session's own log, for a second round's self-review to find the first's summary in (and a fix's below).
    [ -f "\${BUGFLOW_SESSION_LOG:-}" ] || echo "a resumed fixer session without its log as BUGFLOW_SESSION_LOG" >>"$L/bad"
    w="$L/push"; rm -rf "\$w"
    git clone -q "$L/origin.git" "\$w" 2>/dev/null && git -C "\$w" fetch -q origin refs/pull/9/head \\
      && git -C "\$w" checkout -q FETCH_HEAD && echo three >"\$w/app.txt" && git -C "\$w" commit -qam review \\
      && git -C "\$w" push -q origin HEAD:refs/pull/9/head && git -C "\$w" rev-parse HEAD >"$L/head"
    echo '{"type": "result", "total_cost_usd": 0.1, "result": "Addressed the review."}' ;;
  *)
    # A fix session that pushes after its own review (step 4b): the reviewer subagent's Write of comments.json and its
    # report, holding the summary, are in its stream, as Claude Code logs them for one started in the background (it
    # refuses the subagent's Write of summary.md, a report file); or, with self-forged, the answer is the session's
    # own, with no reviewer; with self-stale, the review is of the commit before the one pushed; with self-retold,
    # the review read the PR's text as it was before the session changed it.
    # With hold-branch (once), it leaves its branch out in the fixer's worktree, as a real fix does (step 4): a commit
    # on it, pushed, and a warm build folder.
    if [ -e "$L/hold-branch" ]; then
      rm "$L/hold-branch"; fw="$L/repo/.claude/worktrees/bugflow-fixer"
      git -C "\$fw" switch -qc claude/bug-5-held && echo held >"\$fw/held.txt" && git -C "\$fw" add held.txt \\
        && git -C "\$fw" commit -qm held && git -C "\$fw" push -q origin HEAD 2>/dev/null \\
        && mkdir -p "\$fw/build" && echo warm >"\$fw/build/cache"
    fi
    if [ -e "$L/self-during" ]; then
      [ -f "\${BUGFLOW_SESSION_LOG:-}" ] || echo "a fixer session without its log as BUGFLOW_SESSION_LOG" >>"$L/bad"
      w="$L/push"; rm -rf "\$w"
      git clone -q "$L/origin.git" "\$w" 2>/dev/null && git -C "\$w" fetch -q origin refs/pull/9/head \\
        && git -C "\$w" checkout -q FETCH_HEAD && echo six >>"\$w/app.txt" && git -C "\$w" commit -qam six \\
        && git -C "\$w" push -q origin HEAD:refs/pull/9/head && git -C "\$w" rev-parse HEAD >"$L/head"
      reviewed=\$(cat "$L/head"); [ -e "$L/self-stale" ] && reviewed=\$(git -C "\$w" rev-parse HEAD~1)
      python3 - "$L/work/me--demo/self-\$reviewed" "\$([ -e "$L/self-forged" ] && echo forged)" \\
        "\$([ -e "$L/self-retold" ] && echo retold)" <<'PY'
import json, os, sys
d, forged, retold = sys.argv[1:4]
os.makedirs(d + "/review", exist_ok=True)
os.makedirs(d + "/in", exist_ok=True)
# The PR's title and description as self-review gave them to the reviewer (the stand-in gh's PR #9 is "Fix", "Bug #5").
open(d + "/in/told.md", "w").write("# Fix\n\n" + ("Bug #5, before the session's edit" if retold else "Bug #5") + "\n")
summary = "### 🤖 Review (Claude)\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no\n"
open(d + "/review/comments.json", "w").write("[]")
if forged:
    open(d + "/review/summary.md", "w").write(summary)
agent = {"type": "tool_use", "id": "toolu_a", "name": "Agent", "input": {"subagent_type": "bugflow-reviewer",
         "run_in_background": True,
         "prompt": f"Review the change as {d}/review.prompt says: read it first, and follow it exactly."}}
write = {"type": "tool_use", "id": "toolu_w", "name": "Write",
         "input": {"file_path": d + "/review/comments.json", "content": "[]"}}
refused = {"type": "tool_use", "id": "toolu_s", "name": "Write",
           "input": {"file_path": d + "/review/summary.md", "content": summary}}
handback = {"type": "tool_use", "id": "toolu_h", "name": "SubagentHandback",
            "input": {"message": "Wrote comments.json; Claude Code refused summary.md, so here it is:\n\n" + summary}}
print(json.dumps({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [agent]}}))
# Started in the background: the Agent call's result comes at once, and the fixer goes on (verify) as it reads.
print(json.dumps({"type": "user", "parent_tool_use_id": None, "message": {"content": [
    {"type": "tool_result", "tool_use_id": "toolu_a", "content": [{"type": "text", "text": "Async agent launched"}]}]}}))
print(json.dumps({"type": "system", "subtype": "task_started", "task_id": "t1", "tool_use_id": "toolu_a"}))
print(json.dumps({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
    {"type": "tool_use", "id": "toolu_v", "name": "Bash", "input": {"command": "bugflow verify w"}}]}}))
done = {"type": "tool_result", "tool_use_id": "toolu_w", "content": "File created successfully"}
no = {"type": "tool_result", "tool_use_id": "toolu_s", "is_error": True,
      "content": "<tool_use_error>Subagents should return findings as text, not write report files.</tool_use_error>"}
if not forged:
    for call, result in ((write, done), (refused, no)):
        print(json.dumps({"type": "assistant", "parent_tool_use_id": "toolu_a", "message": {"content": [call]}}))
        print(json.dumps({"type": "user", "parent_tool_use_id": "toolu_a", "message": {"content": [result]}}))
    print(json.dumps({"type": "assistant", "parent_tool_use_id": "toolu_a", "message": {"content": [handback]}}))
print(json.dumps({"type": "user", "parent_tool_use_id": None, "message": {"content": [
    {"type": "tool_result", "tool_use_id": "toolu_v", "content": "verify: passed"}]}}))
print(json.dumps({"type": "system", "subtype": "task_notification", "task_id": "t1", "tool_use_id": "toolu_a",
                  "status": "completed"}))
PY
    fi
    # The owner pausing the fixer as a fix session that reviewed its push ends: the run after it posts that review.
    [ -e "$L/self-paused" ] && touch "$L/home/fixer.paused"
    # The owner pausing the fixer as a fix session pushes.
    if [ -e "$L/pause-during" ]; then
      w="$L/push"; rm -rf "\$w"
      git clone -q "$L/origin.git" "\$w" 2>/dev/null && git -C "\$w" fetch -q origin refs/pull/9/head \\
        && git -C "\$w" checkout -q FETCH_HEAD && echo four >"\$w/app.txt" && git -C "\$w" commit -qam again \\
        && git -C "\$w" push -q origin HEAD:refs/pull/9/head && git -C "\$w" rev-parse HEAD >"$L/head"
      touch "$L/home/fixer.paused"
    fi
    echo '{"type": "result", "total_cost_usd": 0.25, "result": "Opened PR #9.\\nTitle: PR #9 for #5"}' ;;
esac
SH
cp "$T/bin/caffeinate" "$L/bin/caffeinate"
chmod +x "$L/bin/gh" "$L/bin/claude"
export BUGFLOW_HOME="$L/home" BUGFLOW_PATH="$L/bin" BUGFLOW_CLAUDE="$L/bin/claude"
"$ROOT/bin/bugflow" register "$L/repo" >/dev/null || fail "register (local)"
echo build/ >>"$L/repo/.git/info/exclude"
touch "$L/hold-branch"
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (local)"
[ -e "$L/hold-branch" ] && fail "the fix session didn't leave its branch out"
state="$L/home/me--demo"
second=$(cat "$L/head")
[ "$first" != "$second" ] || fail "the resumed fixer didn't push"
[ -e "$L/bad" ] && fail "$(cat "$L/bad")"
# Two reviews and two risk checks, side by side, restricted, each in its own checkout of the PR's head.
[ "$(logged | grep -c " start .* (review: claude-opus-5-5, high): #5: review of PR #9 at ${first:0:7}")" = 1 ] \
    || fail "first review in runs.log"
logged | grep -q " start .* (risk: claude-opus-5-5, high): #5: review of PR #9 at ${second:0:7}" \
    || fail "second risk check in runs.log"
[ "$(grep -c ' end ' "$state/runs.log")" = 6 ] || fail "six sessions ended (fix, 2 reviews, 2 risk checks, the resume)"
# The reviews and risk checks kept the Mac awake too, as the fix and its resume did.
while read -r sid; do
    grep -qx -- "-i -s $sid" "$L/caffeinated" || fail "session $sid not kept awake: $(cat "$L/caffeinated")"
done < <(sed -n 's/^.* start \([^ ]*\) (.*/\1/p' "$state/runs.log")
args=$(cat "$L/claude-args")
for flag in --restricted --strict-mcp-config --no-session-persistence Read,Glob,Grep,Write dontAsk; do
    grep -qx -- "$flag" <<<"$args" || fail "review sessions lack $flag"
done
grep -qE "^Edit\(/$L/work/me--demo/9-[0-9a-f]{12}/review/\*\*\)$" <<<"$args" || fail "review's write rule"
grep -qE "^-- in .*/work/me--demo/9-${first:0:12}/head$" <<<"$args" || fail "review ran in the PR's checkout"
[ "$(stat -c %a "$L/work/me--demo" 2>/dev/null || stat -f %Lp "$L/work/me--demo")" = 700 ] || fail "review dir is private"
# The findings went back to the fixer's own session, which pushed; the second review merged that commit.
fixer=$(grep -m1 -oE 'start [0-9a-f-]+ \(small' "$state/runs.log" | cut -d' ' -f2)
logged | grep -q "start $fixer (small: sonnet, medium): #5: review of PR #9 has findings (round 1)" \
    || fail "resume in runs.log"
{ grep -qx -- "--resume" <<<"$args" && grep -qx "$fixer" <<<"$args"; } || fail "resumed the fixer's session"
grep -A26 -x -- --resume <<<"$args" | grep -qx -- --append-system-prompt || fail "review round without its instructions"
grep -q 'this is round 1 of 2' <<<"$args" || fail "resume prompt"
repo_settings "$L/claude-args"
grep -q 'app.txt:1`: wrong value' <<<"$args" || fail "resume prompt has the findings"
# Every fixer session (and its resumes) has the reviewer subagent for its own review (step 4b), on the review's model.
grep -q '"bugflow-reviewer": {.*"tools": \["Read", "Glob", "Grep", "Write"\], "model": "claude-opus-5-5"' <<<"$args" \
    || fail "the fixer session has no reviewer subagent"
[ "$(grep -c '^{"bugflow-reviewer": ' <<<"$args")" = 2 ] || fail "the fix session and its resume both have the reviewer"
# ...and its budget has the review's in it, since the reviewer spends from it: small's $20 and the review's $10.
grep -A1 -x -- --max-budget-usd <<<"$args" | grep -qx 30.00 || fail "the fix session's budget lacks the review's"
calls=$(cat "$L/gh-calls")
grep -q "^api repos/me/demo/statuses/$first -f state=pending" <<<"$calls" || fail "pending status"
grep -q "^api repos/me/demo/statuses/$first -f state=failure .*merge after fixes" <<<"$calls" || fail "failure status"
grep -q "^api repos/me/demo/statuses/$second -f state=success .*looks good to merge" <<<"$calls" || fail "success status"
grep -qx "pr edit 9 --repo me/demo --add-label risk-low --remove-label risk-high,sensitive-area" <<<"$calls" || fail "risk label"
grep -qx "pr merge 9 --repo me/demo --merge --match-head-commit $second" <<<"$calls" || fail merge
[ "$(grep -c '^pr merge' <<<"$calls")" = 1 ] || fail "merged once"
posted=$(cat "$L/posted")
[ "$(grep -c '^== api repos/me/demo/pulls/9/reviews' <<<"$posted")" = 1 ] || fail "one inline review"
grep -q '"path": "app.txt", "line": 1, "side": "RIGHT", "body": "wrong value\\n\\n<!-- bugflow-review -->"' <<<"$posted" \
    || fail "inline comment"
# shellcheck disable=SC2016 # the backticks are the summary's
grep -qF -- '- `app.txt:99`: far' <<<"$posted" || fail "a comment off the diff goes in the summary"
grep -qx "\*\*Reviewed:\*\* \`$first\`" <<<"$posted" || fail "first summary names its commit"
grep -qx '### 🛡 Risk (Claude): low' <<<"$posted" || fail "risk comment"
grep -q '^Merged automatically' <<<"$posted" || fail "merge comment"
# Two summaries, two risk comments and the merge note (the inline review's marks are in its JSON).
[ "$(grep -c '^<!-- bugflow-review -->$' <<<"$posted")" = 5 ] || fail "every comment marked"
grep -q "#5: review of PR #9 at ${first:0:7}: findings 0" "$state/reviews.log" || fail "reviews.log findings"
grep -q "#5: review of PR #9 at ${second:0:7}: merged" "$state/reviews.log" || fail "reviews.log merged"
[ -e "$state/reviews/done-$second" ] || fail "done mark"
# The checkout and the fixer's own worktree, made for the fix session and kept: no review checkouts left behind.
fw="$L/repo/.claude/worktrees/bugflow-fixer"
[ "$(git -C "$L/repo" worktree list | wc -l | tr -d ' ')" = 2 ] || fail "review checkouts left behind"
# The fix session's branch put down once it and its local review (and the round it resumed for) were done: detached
# at the commit it was on, its files untouched (the build folder still warm), so a close-out beside the next run can
# delete the branch.
[ "$(git -C "$fw" rev-parse HEAD~1)" = "$(git -C "$L/repo" rev-parse origin/main)" ] || fail "fixer worktree off origin/main"
[ "$(git -C "$fw" rev-parse HEAD)" = "$(git -C "$L/repo" rev-parse claude/bug-5-held)" ] \
    || fail "the fixer worktree wasn't left at the fix session's commit"
git -C "$fw" symbolic-ref -q HEAD >/dev/null && fail "the fix session's branch was left out in the fixer's worktree"
[ "$(cat "$fw/build/cache")" = warm ] || fail "putting the fix's branch down cleaned the build folder"
git -C "$L/repo" branch -qD claude/bug-5-held || fail "a close-out couldn't delete the fix's branch"
# What a session leaves there (a branch out, edits, new files, shot code) is gone before the next session; the build
# folders (git-ignored) stay, so the next fix's build is warm.
git -C "$fw" switch -qc claude/bug-7-left && echo edited >"$fw/app.txt" && echo new >"$fw/new.txt"
mkdir -p "$fw/build" && echo warm >"$fw/build/cache"
# The Swift packages its last build resolved (an ignored project's pins, the build folder's state): the owner's own
# (me/, code_repo's) unpinned, so the next session's build takes their newest allowed versions; a third party's kept.
echo '*.xcodeproj' >>"$L/repo/.git/info/exclude"
pins="$fw/Demo.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"
mkdir -p "$(dirname "$pins")" "$fw/build/SourcePackages"
echo '{"pins": [{"identity": "kit", "location": "https://github.com/me/kit", "state": {"version": "1.0.0"}},
  {"identity": "dep", "location": "https://github.com/them/dep", "state": {"version": "2.0.0"}}], "version": 3}' >"$pins"
echo '{}' >"$fw/build/SourcePackages/workspace-state.json"
# Paused between a fix session's push and its local review (launchd's run): no review starts, and once resumed the
# next check finds the push to review.
touch "$L/pause-during"; echo 0 >"$L/home/runner.next"
starts=$(grep -c ' start ' "$state/runs.log")
"$ROOT/bin/bugflow" run --wake "$L/repo" || fail "local run paused after its push"
third=$(cat "$L/head")
[ "$third" != "$second" ] || fail "the paused fix session didn't push"
[ "$(grep -c ' start ' "$state/runs.log")" = $((starts + 1)) ] || fail "a review started after the pause"
[ -z "$(git -C "$fw" status --short)" ] || fail "the fixer worktree wasn't cleaned for the next session"
git -C "$fw" symbolic-ref -q HEAD >/dev/null && fail "the fixer worktree was left on the last session's branch"
[ "$(cat "$fw/build/cache")" = warm ] || fail "the fixer worktree's build folder was cleaned"
grep -q github.com/me/kit "$pins" && fail "the fixer worktree kept the owner's package pinned"
grep -q github.com/them/dep "$pins" || fail "the fixer worktree dropped a third party's pin"
[ -e "$fw/build/SourcePackages/workspace-state.json" ] && fail "the fixer worktree kept its build's package state"
# ...but not lost: the edits and new file are kept under refs/bugflow-left/, and check.log says where; the branch's
# commits stay on it.
left=$(git -C "$L/repo" for-each-ref --format='%(refname)' refs/bugflow-left/)
[ -n "$left" ] || fail "the uncommitted work wasn't kept"
{ [ "$(git -C "$L/repo" show "$left:app.txt")" = edited ] && [ "$(git -C "$L/repo" show "$left:new.txt")" = new ]; } \
    || fail "what was kept isn't what was left"
git -C "$L/repo" show "$left:build/cache" >/dev/null 2>&1 && fail "kept the ignored build folder too"
grep -q "uncommitted work on claude/bug-7-left: kept as $left" "$state/check.log" || fail "check.log doesn't say where"
git -C "$L/repo" rev-parse -q --verify claude/bug-7-left >/dev/null || fail "the branch was deleted"
rm "$L/pause-during"
"$ROOT/bin/bugflow" resume fixer >/dev/null
touch "$L/pr-open"
"$ROOT/bin/bugflow" check "$L/repo" | grep -qF "#5: PR #9 has a push to review (${third:0:7})" \
    || fail "the next check doesn't find the paused push to review"
# That push gets the runner's review (the session that pushed it never reviewed it); then a fix session pushes after
# reviewing its change itself (step 4b), and its reviewer's answer is the review: the runner posts it as it is, marked as the
# fixer's own, and runs only the risk check.
# The review of that push is a side job: it goes at once, and #5's fix, which would push to the same PR, waits for the
# next run rather than go beside it.
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (the push no session reviewed)"
logged | grep -q " start .* (review: claude-opus-5-5, high): #5: review of PR #9 at ${third:0:7}" \
    || fail "the push no session reviewed didn't get the runner's review"
[ "$(cat "$L/head")" = "$third" ] || fail "#5's fix went beside the review of its PR's last push"
touch "$L/self-during"; : >"$L/posted"
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (the fixer's own review)"
fourth=$(cat "$L/head")
logged | grep -q " start .* (risk: claude-opus-5-5, high): #5: risk check of PR #9 at ${fourth:0:7}" \
    || fail "no risk check of the fixer-reviewed push"
grep -q " start .* (review: .*) .*${fourth:0:7}" "$state/runs.log" && fail "the runner reviewed a push the fixer had"
grep -qx '<!-- bugflow-self-review -->' "$L/posted" || fail "the fixer's own review isn't marked as such"
grep -q "Reviewed in the bug fixer's session before it pushed" "$L/posted" || fail "the summary doesn't say whose"
grep -q "#5: risk check of PR #9 at ${fourth:0:7}: merged" "$state/reviews.log" || fail "the fixer-reviewed fix didn't merge"
[ -e "$L/unclaimed" ] && fail "a session on #5 went without #5's claim: $(head -c 300 "$L/unclaimed")"
# The same, but the review right after the session didn't go (paused here; GitHub refusing its read does the same): the
# later check that picks the push up finds the session's log (push_log), so it takes the fixer's own review too.
touch "$L/self-paused"; echo 0 >"$L/home/runner.next"
"$ROOT/bin/bugflow" run --wake "$L/repo" || fail "run (paused after the fixer's own review)"
picked=$(cat "$L/head")
[ "$picked" != "$fourth" ] || fail "the fix session paused after its own review didn't push"
grep -q " start .*${picked:0:7}" "$state/runs.log" && fail "a review started after the pause"
[ -f "$(cat "$state/reviews/session-bugs-5")" ] || fail "the session's log isn't kept for a later check"
rm "$L/self-paused"
"$ROOT/bin/bugflow" resume fixer >/dev/null
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (the fixer's own review, at a later check)"
logged | grep -q " start .* (risk: claude-opus-5-5, high): #5: risk check of PR #9 at ${picked:0:7}" \
    || fail "a later check didn't take the fixer's own review: $(tail -3 "$state/reviews.log")"
grep -q " start .* (review: .*) .*${picked:0:7}" "$state/runs.log" && fail "a later check reviewed a push the fixer had"
# An answer the session wrote itself, with no reviewer's Write of it in its stream, isn't taken: the runner reviews.
touch "$L/self-forged"
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (a forged review)"
fifth=$(cat "$L/head")
logged | grep -q " start .* (review: claude-opus-5-5, high): #5: review of PR #9 at ${fifth:0:7}" \
    || fail "a review the fixer wrote itself was taken"
grep -q "${fifth:0:7}: the fixer's own review isn't taken: no summary from a bugflow-reviewer subagent" \
    "$state/reviews.log" || fail "reviews.log doesn't say why the fixer's own review wasn't taken"
rm "$L/self-forged"
# A review of the commit before the one pushed (a commit after the review ended, or while it ran) isn't the push's:
# the runner reviews it.
touch "$L/self-stale"
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (a review of the commit before the push)"
sixth=$(cat "$L/head")
logged | grep -q " start .* (review: claude-opus-5-5, high): #5: review of PR #9 at ${sixth:0:7}" \
    || fail "a review of the commit before the push was taken for it"
[ -d "$L/work/me--demo/self-$(git -C "$L/origin.git" rev-parse "$sixth~1")/review" ] \
    || fail "the stale review wasn't where the test meant it"
rm "$L/self-stale"
# The session changed the PR's description after its own review read it (for that review's findings, say): the review
# is of text that's gone, so the runner reviews the push itself, with the text as it is, and holds the fix for the 👍.
touch "$L/self-retold"; : >"$L/posted"
"$ROOT/bin/bugflow" run "$L/repo" || fail "run (a review of the PR's text before the session changed it)"
seventh=$(cat "$L/head")
logged | grep -q " start .* (review: claude-opus-5-5, high): #5: review of PR #9 at ${seventh:0:7}" \
    || fail "a review of the PR's text before the session changed it was taken"
grep -q "${seventh:0:7}: the fixer's own review isn't taken: the PR's title or description changed after it" \
    "$state/reviews.log" || fail "reviews.log doesn't say the PR's text changed after the fixer's own review"
grep -qx '<!-- bugflow-rereviewed -->' "$L/posted" || fail "the review after the text changed isn't held for the 👍"
grep -q "#5: review of PR #9 at ${seventh:0:7}: left waiting for .*'s 👍: its review followed a change" \
    "$state/reviews.log" || fail "the review after the text changed didn't leave the fix for the 👍"
rm "$L/self-during" "$L/self-retold"
[ -e "$L/bad" ] && fail "$(cat "$L/bad")"
# `bugflow self-review` prepares that review for the fixer, in its worktree: the prompt, for the branch's head.
git -C "$fw" switch -qc claude/bug-8-y origin/main && echo five >"$fw/app.txt" && git -C "$fw" commit -qam five
task=$("$ROOT/bin/bugflow" self-review "$fw") || fail "self-review"
own="$L/work/me--demo/self-$(git -C "$fw" rev-parse HEAD)/review.prompt"
[ "$task" = "Review the change as $own says: read it first, and follow it exactly." ] || fail "self-review's line: $task"
# The reviewer's own checkout of that commit, not the worktree, where the fixer verifies and takes its shots meanwhile.
grep -qF "\`${own%/review.prompt}/head\` is a checkout of the PR's head" "$own" || fail "self-review's prompt names its checkout"
[ "$(git -C "${own%/review.prompt}/head" rev-parse HEAD)" = "$(git -C "$fw" rev-parse HEAD)" ] \
    || fail "self-review's checkout isn't the branch's head"
# A round with no commit (the fixer fixed the PR's description): the same commit again, a re-review of it.
printf '%s\n**Verdict:** merge after fixes\n**Findings:** 1. The description is stale\n' "### 🤖 Review (Claude)" \
    >"${own%/review.prompt}/review/summary.md"
"$ROOT/bin/bugflow" self-review "$fw" HEAD >/dev/null || fail "self-review of the same commit"
grep -qF "The description is stale" "${own%/review.prompt}/in/earlier.md" \
    || fail "the same commit's re-review lacks the last review's findings"
grep -qF "a re-review of the same commit" "$own" || fail "self-review of the same commit isn't a re-review"
[ -e "${own%/review.prompt}/again" ] || fail "self-review of the same commit isn't marked"
git -C "$fw" switch -q --detach origin/main
[ -z "${BUGFLOW_TEST_KEEP:-}" ] || cp -R "$L" "$BUGFLOW_TEST_KEEP"
echo "local: ok, ${SECONDS}s"
) >"$T/local.out" 2>&1 & part local

# The fixer's worktree when what a session left isn't simply kept, in a repo of its own with nothing to do: each forced
# run (one housekeeping session) prepares the worktree first.
(
K="$T/keep"
mkdir -p "$K/bin" "$K/home"
printf '#!/bin/bash\necho "[]"\n' >"$K/bin/gh"
# The fixer's stand-in claude, xcrun and caffeinate, recording in $K, not in the fixer's runs' $T beside it.
sed "s|$T/|$K/|g" "$T/bin/claude" >"$K/bin/claude-stand-in"
# ...first doing what session-does says in the fixer's worktree, as a session would (not for a /rename).
cat >"$K/bin/claude" <<SH
#!/bin/bash
[ "\$2" != --resume ] && [ -e "$K/session-does" ] && bash "$K/session-does"
exec "$K/bin/claude-stand-in" "\$@"
SH
sed "s|$T/|$K/|g" "$T/bin/xcrun" >"$K/bin/xcrun"
cp "$T/bin/caffeinate" "$K/bin/caffeinate"
chmod +x "$K/bin/gh" "$K/bin/claude" "$K/bin/claude-stand-in" "$K/bin/xcrun" "$K/bin/caffeinate"
fast_tools "$K/bin"
git init -q --bare "$K/origin.git"
git clone -q "$K/origin.git" "$K/repo" 2>/dev/null
mkdir -p "$K/repo/.github"
echo '{"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me"}' \
    >"$K/repo/.github/bugflow.json"
printf 'one\n' >"$K/repo/app.txt"
mkdir -p "$K/repo/src/gen" && echo main >"$K/repo/src/main.swift" && echo old >"$K/repo/src/gen/tracked"
git -C "$K/repo" add -A && git -C "$K/repo" commit -qm main && git -C "$K/repo" push -q origin HEAD:refs/heads/main
export BUGFLOW_HOME="$K/home" BUGFLOW_PATH="$K/bin" BUGFLOW_CLAUDE="$K/bin/claude" BUGFLOW_KEEP_MAX=5
kw="$K/repo/.claude/worktrees/bugflow-fixer" kstate="$K/home/me--demo"
# The ref the last "kept as" line in check.log names (two kept in the same second sort by their commit, not by time).
kept() { grep -o 'kept as refs/bugflow-left/[^ ]*' "$kstate/check.log" | tail -1 | cut -d' ' -f3; }
# The checkout's git one worktree reset at a time (git.lock): a lock whose process is gone is taken over.
mkdir -p "$kstate/git.lock"; echo 999999 >"$kstate/git.lock/pid"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (keep)"
[ -e "$kstate/git.lock" ] && fail "git.lock left behind"
[ -e "$kw/.git" ] || fail "no fixer worktree for the forced run"
# One held (a close-out's reset going): no session in the fixer's worktree until it's had, here past the wait.
mkdir "$kstate/git.lock"; echo $$ >"$kstate/git.lock/pid"; before=$(grep -c ' start ' "$kstate/runs.log")
BUGFLOW_LOCK_WAIT=1 "$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
[ "$(grep -c ' start ' "$kstate/runs.log")" = "$before" ] || fail "a session went without the git lock"
[ "$(cat "$kstate/git.lock/pid")" = $$ ] || fail "took a live git lock"
rm -rf "$kstate/git.lock"
# Nor one just made, its pid not written yet (an empty pid file): it's the maker's, not a dead holder's.
mkdir "$kstate/git.lock"; : >"$kstate/git.lock/pid"; before=$(grep -c ' start ' "$kstate/runs.log")
BUGFLOW_LOCK_WAIT=1 "$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
[ "$(grep -c ' start ' "$kstate/runs.log")" = "$before" ] || fail "took over a git lock with its pid not written yet"
rm -rf "$kstate/git.lock"
# Nor one with no pid file yet, under a minute old (made a moment ago); one older than that is a killed maker's.
mkdir "$kstate/git.lock"; before=$(grep -c ' start ' "$kstate/runs.log")
BUGFLOW_LOCK_WAIT=1 "$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
[ "$(grep -c ' start ' "$kstate/runs.log")" = "$before" ] || fail "took over a git lock just made, with no pid file"
touch -t 202001010000 "$kstate/git.lock"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (an old git lock with no pid)"
[ "$(grep -c ' start ' "$kstate/runs.log")" = $((before + 1)) ] || fail "an old git lock with no pid held the worktree"
[ -e "$kstate/git.lock" ] && fail "git.lock left behind"
# The runner's render names its own worktree; anything else's, the one for a session by hand.
grep -qxF "W=$(cd "$K/repo" && pwd -P)/.claude/worktrees/bugflow-fixer" "$K/claude-args" \
    || fail "the runner's sessions aren't told its worktree"
# Leftovers kept more than 30 days ago (by the time in their ref's name) go at the next reset; newer ones stay.
recent="refs/bugflow-left/$(date +%Y%m%d-%H%M%S)-recent"
git -C "$K/repo" update-ref refs/bugflow-left/20010101-000000-old "$(git -C "$K/repo" commit-tree 'HEAD^{tree}' -m old)"
git -C "$K/repo" update-ref "$recent" "$(git -C "$K/repo" commit-tree 'HEAD^{tree}' -m recent)"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (prune)"
git -C "$K/repo" rev-parse -q --verify refs/bugflow-left/20010101-000000-old >/dev/null && fail "an old leftover stayed"
git -C "$K/repo" rev-parse -q --verify "$recent" >/dev/null || fail "a recent leftover went"
grep -qE "dropped 1 kept leftovers older than 30 days: 20010101-000000-old=[0-9a-f]{40}$" "$kstate/check.log" \
    || fail "check.log doesn't say what went, with its commit"
git -C "$K/repo" update-ref -d "$recent"
# More new files than BUGFLOW_KEEP_MAX: the folder holding them (src/gen/, not all of src/) is a build folder the repo
# doesn't ignore, its new files left out; every tracked change (in it too) and the real new file beside it are kept.
echo edited >"$kw/app.txt"
echo edited >"$kw/src/gen/tracked"
echo 'new code' >"$kw/src/New.swift"
for i in 1 2 3 4 5 6; do echo "$i" >"$kw/src/gen/$i"; done
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (build folder)"
[ "$(git -C "$K/repo" show "$(kept):app.txt")" = edited ] || fail "the tracked change wasn't kept"
[ "$(git -C "$K/repo" show "$(kept):src/gen/tracked")" = edited ] \
    || fail "the tracked change in the build folder was lost"
[ "$(git -C "$K/repo" show "$(kept):src/New.swift")" = 'new code' ] \
    || fail "the new file beside the build folder was lost"
git -C "$K/repo" show "$(kept):src/gen/1" >/dev/null 2>&1 && fail "kept the build folder's new files"
grep -q "but not the new files in src/gen/: a build folder" "$kstate/check.log" || fail "no word about the build folder"
[ -z "$(git -C "$kw" status --short)" ] || fail "not reset after keeping the tracked change"
# A commit made on a detached HEAD (shot code, say), on no branch: kept, and not dropped at once for being an old
# commit (it's 30 days from when it was kept).
GIT_COMMITTER_DATE="2001-01-01T00:00:00Z" git -C "$kw" commit -q --allow-empty -m shot
shot=$(git -C "$kw" rev-parse HEAD)
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (detached commit)"
git -C "$K/repo" for-each-ref --format='%(objectname)' refs/bugflow-left/ | grep -qx "$shot" \
    || fail "the detached commit wasn't kept"
grep -q "had commits on a detached HEAD, on no branch: kept as refs/bugflow-left/" "$kstate/check.log" \
    || fail "check.log doesn't name the detached commit"
[ "$(grep -c "dropped .* kept leftovers" "$kstate/check.log")" = 1 ] || fail "dropped the old detached commit at once"
# Too many new files even without the deepest big folders (an unignored node_modules/ with one package over the line
# among many small ones): the top-most big folder is left out instead, and the rest kept, rather than stuck.
echo edited-again >"$kw/app.txt"
mkdir -p "$kw/nm/big" && for i in 1 2 3; do echo "$i" >"$kw/nm/big/$i"; done
for p in a b c d e f g h i j k l m n o p q r s t u; do mkdir "$kw/nm/$p" && echo "$p" >"$kw/nm/$p/index.js"; done
BUGFLOW_KEEP_MAX=20 "$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (node_modules)"
[ "$(git -C "$K/repo" show "$(kept):app.txt")" = edited-again ] || fail "stuck on a folder of many small ones"
git -C "$K/repo" show "$(kept):nm/a/index.js" >/dev/null 2>&1 && fail "kept the node_modules-like folder"
grep -q "but not the new files in nm/: a build folder" "$kstate/check.log" || fail "no word about nm/"
[ -z "$(git -C "$kw" status --short)" ] || fail "not reset after leaving out nm/"
# A conflicted merge a session didn't finish: kept as it stood (markers and all), then aborted by the reset.
git -C "$kw" switch -qc conflict-a && echo a >"$kw/app.txt" && git -C "$kw" commit -qam a
git -C "$kw" switch -q --detach origin/main && echo b >"$kw/app.txt" && git -C "$kw" commit -qam b
git -C "$kw" merge conflict-a >/dev/null 2>&1 && fail "the test's merge didn't conflict"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (conflicted merge)"
git -C "$K/repo" show "$(kept):app.txt" | grep -q '^<<<<<<<' || fail "the conflicted merge wasn't kept as it stood"
{ [ -z "$(git -C "$kw" status --short)" ] && [ ! -e "$(git -C "$kw" rev-parse --git-dir)/MERGE_HEAD" ]; } \
    || fail "the unfinished merge wasn't cleared"
# Keeping fails (git can't write objects): no reset, and no session starts in the worktree, run after run, with one
# line in check.log; once it can be kept, the next run resets it and its session goes.
echo again >"$kw/app.txt"
chmod -R a-w "$K/repo/.git/objects"
starts=$(grep -c ' start ' "$kstate/runs.log")
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
chmod -R u+w "$K/repo/.git/objects"
[ "$(cat "$kw/app.txt")" = again ] || fail "reset what it couldn't keep"
[ "$(grep -c ' start ' "$kstate/runs.log")" = "$starts" ] || fail "a session started in a worktree it couldn't reset"
[ "$(grep -c "couldn't keep what the last session left in .*, so it's left as it is" "$kstate/check.log")" = 1 ] \
    || fail "check.log doesn't say once that the worktree wasn't reset"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (kept at last)"
[ "$(grep -c ' start ' "$kstate/runs.log")" = $((starts + 1)) ] || fail "no session once the worktree was reset"
[ -z "$(git -C "$kw" status --short)" ] || fail "not reset once the work could be kept"
# Kept, but the reset fails (a folder clean can't empty): what's there isn't kept again run after run, and it's said
# once; once the reset works, sessions go again.
mkdir "$kw/stuck" && echo x >"$kw/stuck/file" && chmod 555 "$kw/stuck"
refs=$(git -C "$K/repo" for-each-ref refs/bugflow-left/ | wc -l | tr -d ' ')
starts=$(grep -c ' start ' "$kstate/runs.log")
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null
chmod 755 "$kw/stuck"
[ "$(git -C "$K/repo" for-each-ref refs/bugflow-left/ | wc -l | tr -d ' ')" = $((refs + 1)) ] \
    || fail "kept the same leftovers again"
[ "$(grep -c "couldn't reset .*/keep/repo/.claude/worktrees/bugflow-fixer:" "$kstate/check.log")" = 1 ] \
    || fail "check.log doesn't say once that it couldn't reset"
[ "$(grep -c ' start ' "$kstate/runs.log")" = "$starts" ] || fail "a session started in a worktree it couldn't reset"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (reset at last)"
[ "$(grep -c ' start ' "$kstate/runs.log")" = $((starts + 1)) ] || fail "no session once the reset worked"
[ ! -e "$kw/stuck" ] || fail "not reset once it could be"
# A session that leaves a branch out, committed and pushed: put down as the session ends, at the same commit, its
# ignored build folder kept, so a close-out beside the next run can delete the branch.
echo build/ >>"$K/repo/.git/info/exclude"
cat >"$K/session-does" <<SH
git -C "$kw" switch -qc claude/bug-3-done && echo done >"$kw/done.txt" && git -C "$kw" add done.txt \
    && git -C "$kw" commit -qm done && git -C "$kw" push -q origin HEAD 2>/dev/null \
    && mkdir -p "$kw/build" && echo warm >"$kw/build/cache"
SH
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (a branch left out)"
git -C "$kw" symbolic-ref -q HEAD >/dev/null && fail "the session's branch was left out in the fixer's worktree"
[ "$(git -C "$kw" rev-parse HEAD)" = "$(git -C "$K/repo" rev-parse claude/bug-3-done)" ] \
    || fail "the branch wasn't put down at the session's commit"
[ "$(cat "$kw/build/cache")" = warm ] || fail "putting the branch down cleaned the build folder"
git -C "$K/repo" branch -qD claude/bug-3-done || fail "a close-out couldn't delete the session's branch"
# One that leaves uncommitted work on its branch: left as it is, for the next run to keep before its reset.
cat >"$K/session-does" <<SH
git -C "$kw" switch -qc claude/bug-3-dirty && echo dirty >"$kw/app.txt"
SH
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (uncommitted work on a branch)"
{ [ "$(git -C "$kw" branch --show-current)" = claude/bug-3-dirty ] && [ "$(cat "$kw/app.txt")" = dirty ]; } \
    || fail "a worktree with uncommitted work was changed as its session ended"
rm "$K/session-does"
"$ROOT/bin/bugflow" run --force "$K/repo" >/dev/null || fail "forced run (after uncommitted work)"
grep -q "uncommitted work on claude/bug-3-dirty: kept as" "$kstate/check.log" || fail "the uncommitted work wasn't kept"
git -C "$kw" symbolic-ref -q HEAD >/dev/null && fail "the dirty worktree's branch wasn't put down by the next run"
echo "keep: ok, ${SECONDS}s"
) >"$T/keep.out" 2>&1 & part keep

# update_repo <dir>: $U, for the parts about bugflow update: a copy of bugflow with an origin of its own, and stand-ins.
update_repo() {
U=$1
mkdir -p "$U/bin" "$U/seed/bin" "$U/seed/menubar" "$U/home"
fast_tools "$U/bin"
g() { git -c user.name=T -c user.email=t@example.com -c commit.gpgsign=false "$@"; }
# HOME a stand-in too: an update rewrites launchd's plists under it that differ from what the new version writes.
up() { HOME="$U/me" BUGFLOW_HOME="$U/home" BUGFLOW_PATH="$U/bin" "$U/bugflow/bin/bugflow" update "$@" 2>&1; }
cp "$ROOT/bin/bugflow" "$U/seed/bin/"
# shellcheck disable=SC2016 # expanded by the stand-ins, not here
printf '#!/bin/bash\necho "build $*" >>"%s/calls"\nexit "${UPDATE_BUILD_EXIT:-0}"\n' "$U" >"$U/seed/menubar/build.sh"
printf '#!/bin/bash\necho "pkill $*" >>"%s/calls"\nexit 1\n' "$U" >"$U/bin/pkill"   # 1: nothing was running
chmod +x "$U/seed/menubar/build.sh" "$U/bin/pkill"
git init -q -b main "$U/seed" && g -C "$U/seed" add -A && g -C "$U/seed" commit -qm one
git init -q --bare -b main "$U/origin.git" && git -C "$U/seed" push -q "$U/origin.git" main
git clone -q "$U/origin.git" "$U/bugflow"
# With $U/owner-pauses, the owner pauses the app updates while it pulls.
printf '#!/bin/bash\n[ -e "%s/home/fixer.paused" ] && echo "pulled, fixer paused" >>"%s/calls"
[ -e "%s/owner-pauses" ] && "%s/bugflow/bin/bugflow" pause installs >/dev/null\nexit 0\n' "$U" "$U" "$U" "$U" \
    >"$U/bugflow/.git/hooks/post-merge"
chmod +x "$U/bugflow/.git/hooks/post-merge"
push() { echo "$1" >"$U/seed/$1" && g -C "$U/seed" add "$1" && g -C "$U/seed" commit -qm "$1" && git -C "$U/seed" push -q "$U/origin.git" main; }
}

# bugflow update: a copy of bugflow with an origin of its own, a stand-in menubar build and pkill, and a post-merge hook
# saying whether launchd's fixer runs were paused while it pulled. The app is quit first, main fast-forwards, then the
# build installs; a pull or build that fails leaves the app off; a fixer run going stops it before anything changes.
(
update_repo "$T/update"
push two
git -C "$U/bugflow" switch -q -c elsewhere   # left on another branch: update goes back to main
out=$(up) || fail "update: $out"
[ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$(git -C "$U/seed" rev-parse HEAD)" ] || fail "update didn't fast-forward"
[ "$(git -C "$U/bugflow" branch --show-current)" = main ] || fail "update isn't on main"
grep -q -- '-> ' <<<"$out" || fail "update doesn't say where it moved: $out"
grep -q ' two$' <<<"$out" || fail "update doesn't list what came in: $out"
[ "$(cat "$U/calls")" = "$(printf 'pkill -x BugflowBar\npulled, fixer paused\nbuild --install')" ] \
    || fail "update's order, and the pause while it pulls: $(cat "$U/calls")"
[ -e "$U/home/fixer.paused" ] && fail "update left the fixer paused"
[ -e "$U/home/apps.paused" ] && fail "update left the app updates paused"
ls "$U/home"/*.update >/dev/null 2>&1 && fail "update left its pause marks"
[ -L "$U/home/update.lock" ] && fail "update left its lock"
# The owner pausing the app updates while it pulls: that pause stays, the fixer's (the update's alone) goes.
touch "$U/owner-pauses"; push owner
out=$(up) || fail "update with the owner pausing meanwhile: $out"
[ -e "$U/home/apps.paused" ] || fail "update lifted a pause the owner made while it ran"
[ -e "$U/home/fixer.paused" ] && fail "update left its own pause of the fixer"
rm "$U/owner-pauses" "$U/home/apps.paused"; : >"$U/calls"
# A killed update's mark: its pause is kept, and said so; the mark goes.
echo "2026-01-01 00:00:00" >"$U/home/apps.paused"; : >"$U/home/apps.paused.update"; push killed
out=$(up) || fail "update after a killed one: $out"
grep -q "kept apps.paused, left by an update that didn't finish" <<<"$out" || fail "update doesn't say it kept a killed update's pause: $out"
[ "$(cat "$U/home/apps.paused" 2>/dev/null)" = "2026-01-01 00:00:00" ] || fail "update lifted a killed update's pause"
[ -e "$U/home/apps.paused.update" ] && fail "update kept a killed update's mark"
[ -e "$U/home/fixer.paused" ] && fail "update left its own pause of the fixer"
rm "$U/home/apps.paused"; : >"$U/calls"
# Another update still going (its lock's pid alive), whatever it has paused (here: nothing of its own, the owner's
# pauses there already): this one stops, changing nothing.
# A lock names its update by pid and start time (update_id), whatever its command line.
id_of() { printf '%s@%s' "$1" "$(ps -o lstart= -p "$1" | tr -s ' ' | sed 's/^ //; s/ $//')"; }
sleep 60 & other=$!
ln -s "$(id_of "$other")" "$U/home/update.lock"
echo "2026-01-01 00:00:00" >"$U/home/apps.paused"; echo "2026-01-01 00:00:00" >"$U/home/fixer.paused"; push overlap
head=$(git -C "$U/bugflow" rev-parse HEAD)
out=$(up) && fail "update went ahead beside another one going: $out"
grep -q "another bugflow update is going (pid $other).*Nothing changed" <<<"$out" || fail "update beside another says: $out"
[ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$head" ] || fail "update pulled beside another one going"
[ "$(readlink "$U/home/update.lock")" = "$(id_of "$other")" ] || fail "update took a going update's lock"
kill "$other"; wait "$other" 2>/dev/null
ls "$U/home"/*.update >/dev/null 2>&1 && fail "a refused update left pause marks"
rm "$U/home/apps.paused" "$U/home/fixer.paused"
# A killed update's lock whose pid is now a process started since (another start time): taken over.
rm "$U/home/update.lock"; ln -s "$$@Thu Jan 1 00:00:00 1970" "$U/home/update.lock"
out=$(up) || fail "update after a killed one's lock, its pid reused: $out"
[ -L "$U/home/update.lock" ] && fail "update left its lock"
# A killed update's lock (its process gone): taken over, and let go at the end.
# A folder-style lock (an older bugflow's): cleared, not taken for this update's.
mkdir -p "$U/home/update.lock" && echo 1 >"$U/home/update.lock/pid"
out=$(up) || fail "update over a folder-style lock: $out"
[ -e "$U/home/update.lock" ] && fail "update left a folder-style lock"
(exit 0) & gone=$!; wait "$gone"; ln -s "$gone@Thu Jan 1 00:00:00 1970" "$U/home/update.lock"
# Another update taking that lock over at this moment (its update.lock.takeover new): this one stops.
mkdir "$U/home/update.lock.takeover"
out=$(up) && fail "update took a lock over beside another taking it over: $out"
grep -q "another bugflow update is starting.*Nothing changed" <<<"$out" || fail "update beside a takeover says: $out"
[ "$(readlink "$U/home/update.lock")" = "$gone@Thu Jan 1 00:00:00 1970" ] || fail "update took a lock under another's takeover"
# A takeover a killed update left (over a minute old): cleared, and the lock taken over and let go.
touch -t 202001010000 "$U/home/update.lock.takeover"
out=$(up) || fail "update after a killed one's lock: $out"
[ -L "$U/home/update.lock" ] && fail "update left its lock"
[ -e "$U/home/update.lock.takeover" ] && fail "update left a takeover"
: >"$U/calls"
: >"$U/calls"
out=$(up) || fail "update when current: $out"
grep -q 'already up to date' <<<"$out" || fail "update when current says: $out"
# A pause of the owner's stays.
: >"$U/calls"; echo "2026-01-01 00:00:00" >"$U/home/fixer.paused"; push paused
out=$(up) || fail "update while paused: $out"
[ "$(cat "$U/home/fixer.paused" 2>/dev/null)" = "2026-01-01 00:00:00" ] || fail "update lifted the owner's pause"
rm "$U/home/fixer.paused"
# A fixer run going (its process alive): nothing changes, the app included, unless --force. A lock whose process is
# gone doesn't count.
: >"$U/calls"; push busy
mkdir -p "$U/home/me--demo/run.lock" "$U/home/me--gone/run.lock"
echo $$ >"$U/home/me--demo/run.lock/pid"
(exit 0) & gone=$!; wait "$gone"; echo "$gone" >"$U/home/me--gone/run.lock/pid"
head=$(git -C "$U/bugflow" rev-parse HEAD)
out=$(up) && fail "update went ahead under a fixer run"
grep -q 'a fixer run is going (me/demo).*Nothing changed' <<<"$out" || fail "update's refusal under a run says: $out"
[ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$head" ] || fail "update pulled under a fixer run"
[ -s "$U/calls" ] && fail "update touched the app under a fixer run: $(cat "$U/calls")"
[ -e "$U/home/fixer.paused" ] && fail "update's refusal left the fixer paused"
out=$(up --force) || fail "update --force: $out"
grep -q ' busy$' <<<"$out" || fail "update --force didn't pull: $out"
rm -rf "$U/home/me--demo" "$U/home/me--gone"
# --interrupt: a run from before bugflow could stop one (no interruptible in its lock) isn't asked, and nothing changes.
: >"$U/calls"; push interrupted
dl="$U/home/me--demo/run.lock"
mkdir -p "$dl"; echo $$ >"$dl/pid"
head=$(git -C "$U/bugflow" rev-parse HEAD)
out=$(up --interrupt) && fail "update --interrupt went ahead under a run it can't stop"
grep -q 'me/demo started before bugflow could stop one.*Nothing changed' <<<"$out" || fail "old run refusal says: $out"
[ -e "$dl/interrupt" ] && fail "asked a run that can't stop"
[ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$head" ] || fail "update --interrupt pulled under an old run"
[ -e "$U/home/fixer.paused" ] && fail "update --interrupt's refusal left the fixer paused"
# One that can: asked (its lock's interrupt), waited for until it ends (here, leaving a session to resume in a
# checkout that isn't registered), then the update, and launchd's next run brought forward to resume it.
: >"$dl/interruptible"
(
    while [ ! -e "$dl/interrupt" ]; do sleep 0.1; done
    [ -e "$U/home/fixer.paused" ] && echo "stopped, fixer paused" >>"$U/calls"
    printf 'checkout=%s\n' "$U/elsewhere" >"$U/home/me--demo/resume"
    rm -rf "$dl"
) &
echo $! >"$dl/pid"
out=$(up --interrupt) || fail "update --interrupt: $out"
grep -q 'asked the fixer run in me/demo to stop' <<<"$out" || fail "update --interrupt says: $out"
grep -q ' interrupted$' <<<"$out" || fail "update --interrupt didn't pull: $out"
[ "$(cat "$U/calls")" = "$(printf 'stopped, fixer paused\npkill -x BugflowBar\npulled, fixer paused\nbuild --install')" ] \
    || fail "update --interrupt's order: $(cat "$U/calls")"
[ "$(cat "$U/home/runner.next")" -le "$(date +%s)" ] || fail "update --interrupt didn't bring the next run forward"
grep -q "$U/elsewhere isn't registered: bugflow run" <<<"$out" || fail "unregistered checkout not said: $out"
[ -e "$U/home/fixer.paused" ] && fail "update --interrupt left the fixer paused"
wait
rm -rf "$U/home/me--demo"
# A side job going (device data, a local review: a live claim) is a run going too. --interrupt asks it (its claim's
# interrupt: no further round starts) and waits for it to end; it leaves nothing to resume.
: >"$U/calls"; push side
sc="$U/home/me--demo/claims/bugs-4"
mkdir -p "$sc"; : >"$sc/side"; echo $$ >"$sc/pid"
out=$(up) && fail "update went ahead under a side job"
grep -q 'a fixer run is going (me/demo).*Nothing changed' <<<"$out" || fail "update's refusal under a side job says: $out"
(
    while [ ! -e "$sc/interrupt" ]; do sleep 0.1; done
    rm -rf "$sc"
) &
echo $! >"$sc/pid"
out=$(up --interrupt) || fail "update --interrupt under a side job: $out"
grep -q ' side$' <<<"$out" || fail "update --interrupt didn't pull once the side job ended: $out"
grep -q 'resumes the stopped sessions' <<<"$out" && fail "update --interrupt had a side job resumed: $out"
wait
rm -rf "$U/home/me--demo"
up --force --interrupt >/dev/null && fail "took both --force and --interrupt"
# Commits of its own: no merge, no build, and the app is left off.
: >"$U/calls"; push three
echo mine >"$U/bugflow/mine" && g -C "$U/bugflow" add mine && g -C "$U/bugflow" commit -qm mine
head=$(git -C "$U/bugflow" rev-parse HEAD)
out=$(up) && fail "update merged a checkout with its own commits"
grep -q "couldn't fast-forward .*the menubar app is left off" <<<"$out" || fail "update's refusal says: $out"
[ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$head" ] || fail "update moved a checkout it refused"
[ "$(cat "$U/calls")" = "pkill -x BugflowBar" ] || fail "update built after a failed pull: $(cat "$U/calls")"
[ -e "$U/home/fixer.paused" ] && fail "update's failed pull left the fixer paused"
g -C "$U/bugflow" reset -q --hard origin/main
# A fetch that fails (another fetch moving origin/main under it) is tried again; one that keeps failing says so, not
# that the checkout has commits of its own. $U/fetch-fails: how many fetches fail from here.
mkdir -p "$U/flaky"
cat >"$U/flaky/git" <<EOF
#!/bin/bash
if [ "\$3" = fetch ] && n=\$(cat "$U/fetch-fails") && [ "\$n" -gt 0 ]; then
    echo \$((n - 1)) >"$U/fetch-fails"; echo "error: fetching ref refs/remotes/origin/main failed" >&2; exit 1
fi
exec $(printf %q "$fast_git") "\$@"
EOF
chmod +x "$U/flaky/git"
flaky() { HOME="$U/me" BUGFLOW_HOME="$U/home" BUGFLOW_PATH="$U/flaky:$U/bin" BUGFLOW_FETCH_WAIT=0 \
    "$U/bugflow/bin/bugflow" update 2>&1; }
push flaky; echo 2 >"$U/fetch-fails"
out=$(flaky) || fail "update with a fetch failing twice: $out"
[ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$(git -C "$U/seed" rev-parse HEAD)" ] || fail "update didn't fetch again"
: >"$U/calls"; push gone; echo 3 >"$U/fetch-fails"
out=$(flaky) && fail "update went ahead without a fetch"
grep -q "couldn't fetch origin's main .*the menubar app is left off" <<<"$out" || fail "update's failed fetch says: $out"
[ "$(cat "$U/calls")" = "pkill -x BugflowBar" ] || fail "update built after a failed fetch: $(cat "$U/calls")"
# A build that fails says the app is left off.
out=$(UPDATE_BUILD_EXIT=1 up) && fail "update ignored a failed build"
grep -q "didn't build, so it's left off" <<<"$out" || fail "update's failed build says: $out"
# launchd's jobs: the new version rewrites each installed plist that differs from what it writes (one from before
# `run --wake`, which every pause let through), keeping the BUGFLOW_HOME and keychain item it was installed with, and
# reloads it while the fixer's still paused. One that isn't installed stays that way; one that's current isn't touched.
agents="$U/me/Library/LaunchAgents"; mkdir -p "$agents"
# The stand-in launchctl: a job named in $U/unloaded isn't loaded, one in $U/going has a process (print shows its pid);
# bootout and bootstrap are recorded, with whether both of launchd's jobs were paused; with $U/no-wake a bootstrap of a
# plist with --wake in it fails, and with $U/no-load every bootstrap does; with $U/no-gui the gui domain can't be reached.
cat >"$U/bin/launchctl" <<EOF
#!/bin/bash
if [ "\$1" = list ]; then   # the legacy view: a PID only for a job in $U/going-list
    grep -qx "\$2" "$U/going-list" 2>/dev/null && printf '\t"PID" = 123;\n'
    printf '\t"Socket" = {\n\t\t"PID" = 9;\n\t};\n'   # a nested one isn't the job's
    exit 0
fi
if [ "\$1" = print ]; then
    [ -e "$U/no-gui" ] && exit 113
    case "\$2" in gui/*/*) [ -e "$U/print-fails" ] && exit 5 ;; esac
    if grep -qx "\${2##*/}" "$U/not-found" 2>/dev/null; then   # unloaded, under another exit code
        printf 'Bad request.\nCould not find service "%s" in domain for user gui: 501\n' "\${2##*/}" >&2; exit 3
    fi
    grep -qx "\${2##*/}" "$U/unloaded" 2>/dev/null && exit 113
    printf 'gui/501/%s = {\n\tstate = not running\n' "\${2##*/}"
    grep -qx "\${2##*/}" "$U/going" 2>/dev/null && printf '\tpid = 123\n'
    printf '\tendpoints = {\n\t\tpid = 9\n\t}\n}\n'
    exit 0
fi
[ -e "$U/home/fixer.paused" ] && [ -e "$U/home/apps.paused" ] && p=", paused"
echo "launchctl \$1 \$(basename "\${3:-\$2}")\${p:-}" >>"$U/calls"
[ "\$1" = bootstrap ] && [ -e "$U/no-load" ] && exit 37
[ "\$1" = bootstrap ] && [ -e "$U/no-wake" ] && grep -q -- --wake "\$3" && exit 5
exit 0
EOF
chmod +x "$U/bin/launchctl"
mine=$(cd "$U/bugflow" && pwd -P)/bin/bugflow
old_plist() {
    cat <<EOF
<plist version="1.0"><dict>
    <key>ProgramArguments</key><array><string>$1</string><string>run</string></array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>BUGFLOW_HOME</key>
        <string>$U/home</string>
        <key>BUGFLOW_KEYCHAIN_ITEM</key>
        <string>my-item</string>
    </dict>
</dict></plist>
EOF
}
# Going now: left for later (a reload would stop it partway), and update says so.
old_plist "$mine" >"$agents/bugflow.runner.plist"; echo bugflow.runner >"$U/going"
: >"$U/calls"
out=$(up) || fail "update with an old plist whose job is going: $out"
grep -q 'bugflow.runner is going' <<<"$out" || fail "update doesn't say it left a job that's going: $out"
grep -q launchctl "$U/calls" && fail "update reloaded a job that was going: $(cat "$U/calls")"
grep -q '<string>--wake</string>' "$agents/bugflow.runner.plist" && fail "update rewrote a job that was going"
rm "$U/going"
# Going by `launchctl list` alone: left too.
echo bugflow.runner >"$U/going-list"
out=$(up) || fail "update with a job going by launchctl list: $out"
grep -q 'bugflow.runner is going' <<<"$out" || fail "update doesn't take launchctl list's PID for a job going: $out"
grep -q launchctl "$U/calls" && fail "update reloaded a job launchctl list had going: $(cat "$U/calls")"
rm "$U/going-list"
# launchd's gui domain out of reach (not logged in at the Mac): an error, not every job taken for unloaded.
touch "$U/no-gui"
out=$(up) && fail "update went on without launchd's gui domain: $out"
grep -q "couldn't reach launchd's gui/" <<<"$out" || fail "update doesn't say it couldn't reach launchd: $out"
grep -q launchctl "$U/calls" && fail "update reloaded a job without launchd's gui domain: $(cat "$U/calls")"
[ -e "$U/home/fixer.paused" ] || [ -e "$U/home/apps.paused" ] && fail "update left launchd's jobs paused"
rm "$U/no-gui"; : >"$U/calls"
# launchd failing otherwise on a job (not 113, "no such service"): an error, not the job taken for unloaded.
touch "$U/print-fails"
out=$(up) && fail "update went on when launchd couldn't say about a job: $out"
grep -q "couldn't ask launchd about bugflow.runner (launchctl print: 5)" <<<"$out" || fail "update doesn't say launchd failed: $out"
grep -q launchctl "$U/calls" && fail "update reloaded a job launchd couldn't say about: $(cat "$U/calls")"
rm "$U/print-fails"; : >"$U/calls"
# Unloaded by the owner: stays unloaded.
echo bugflow.runner >"$U/unloaded"
out=$(up) || fail "update with an unloaded job: $out"
grep -q "left bugflow.runner as it is: it isn't loaded" <<<"$out" || fail "update doesn't say it left an unloaded job: $out"
grep -q launchctl "$U/calls" && fail "update loaded a job the owner had unloaded: $(cat "$U/calls")"
rm "$U/unloaded"
# Unloaded, said by launchd's message under an exit code other than 113: the same.
echo bugflow.runner >"$U/not-found"
out=$(up) || fail "update with an unloaded job (by its message): $out"
grep -q "left bugflow.runner as it is: it isn't loaded" <<<"$out" || fail "update doesn't take launchd's message for unloaded: $out"
grep -q launchctl "$U/calls" && fail "update loaded a job launchd couldn't find: $(cat "$U/calls")"
rm "$U/not-found"
# A new plist that won't load: the old one goes back (and is loaded again), the update says so, and the next tries again.
touch "$U/no-wake"; : >"$U/calls"
out=$(up) && fail "update went on after a job wouldn't load: $out"
grep -q "couldn't reinstall bugflow.runner" <<<"$out" || fail "update doesn't say a job wouldn't load: $out"
[ "$(old_plist "$mine")" = "$(cat "$agents/bugflow.runner.plist")" ] || fail "a plist that wouldn't load wasn't put back"
# Three tries of the new one (a bootstrap right after a bootout can fail for a moment), then the old one.
[ "$(grep -c '^launchctl bootstrap bugflow.runner.plist' "$U/calls")" = 4 ] || fail "the old job wasn't loaded again: $(cat "$U/calls")"
grep -q "is off now" <<<"$out" && fail "update says a job is off when its old plist loaded: $out"
[ -e "$U/home/fixer.paused" ] || [ -e "$U/home/apps.paused" ] && fail "a failed reload left launchd's jobs paused"
rm "$U/no-wake"
# Neither loads: the job is off, and update says so (a later update would take it for one the owner unloaded).
touch "$U/no-load"
out=$(up) && fail "update went on after a job was left off: $out"
grep -q "bugflow.runner is off now.*bugflow install loads it" <<<"$out" || fail "update doesn't say a job is off: $out"
[ "$(old_plist "$mine")" = "$(cat "$agents/bugflow.runner.plist")" ] || fail "a job left off doesn't keep its old plist"
rm "$U/no-load"
# Another checkout's: left to it.
old_plist /elsewhere/bin/bugflow >"$agents/bugflow.runner.plist"
: >"$U/calls"
out=$(up) || fail "update with another checkout's plist: $out"
grep -q 'left bugflow.runner as it is: it runs /elsewhere/bin/bugflow' <<<"$out" \
    || fail "update doesn't say it left another checkout's job: $out"
grep -q launchctl "$U/calls" && fail "update reloaded another checkout's job: $(cat "$U/calls")"
grep -q '<string>/elsewhere/bin/bugflow</string>' "$agents/bugflow.runner.plist" \
    || fail "update moved launchd to its own checkout"
# One whose keychain item can't be read: left as it is, not given the update's own.
old_plist "$mine" | grep -v 'KEYCHAIN_ITEM\|my-item' >"$agents/bugflow.runner.plist"
out=$(up) || fail "update with an unreadable plist: $out"
grep -q "left bugflow.runner as it is: couldn't read" <<<"$out" || fail "update doesn't say it left an unreadable plist: $out"
grep -q launchctl "$U/calls" && fail "update reloaded an unreadable job: $(cat "$U/calls")"
grep -q '<string>--wake</string>' "$agents/bugflow.runner.plist" && fail "update rewrote an unreadable plist"
# This checkout's, stopped: rewritten.
old_plist "$mine" >"$agents/bugflow.runner.plist"
: >"$U/calls"
out=$(up) || fail "update with an old plist: $out"
grep -q 'reinstalled bugflow.runner' <<<"$out" || fail "update doesn't say it reinstalled the fixer's job: $out"
grep -q '<string>--wake</string>' "$agents/bugflow.runner.plist" || fail "update didn't rewrite the old plist"
grep -q "<string>$mine</string>" "$agents/bugflow.runner.plist" \
    || fail "the rewritten plist's bugflow"
grep -q '<string>my-item</string>' "$agents/bugflow.runner.plist" || fail "the rewrite lost the keychain item"
grep -q "<string>$U/home</string>" "$agents/bugflow.runner.plist" || fail "the rewrite lost BUGFLOW_HOME"
[ -e "$agents/bugflow.apps.plist" ] && fail "update installed a job that wasn't"
[ "$(cat "$U/calls")" = "$(printf '%s\n' "pkill -x BugflowBar" "launchctl bootout bugflow.runner, paused" \
    "launchctl bootstrap bugflow.runner.plist, paused" "build --install")" ] \
    || fail "update didn't reload the job while both jobs were paused: $(cat "$U/calls")"
: >"$U/calls"
out=$(up) || fail "update with a current plist: $out"
grep -q launchctl "$U/calls" && fail "update reloaded a current job: $(cat "$U/calls")"
echo "update: ok, ${SECONDS}s"
) >"$T/update.out" 2>&1 & part update

# launchd's every-minute run updates bugflow when origin's main moved and its tests passed (self_update): only as the
# installed job.
(
update_repo "$(cd "$T" && pwd -P)/selfupdate"   # its real path, as bugflow names its own checkout
mkdir -p "$U/me/Library/LaunchAgents"
: >"$U/calls"
wake() { : >"$U/calls"; HOME="$U/me" BUGFLOW_HOME="${1:-$U/home}" BUGFLOW_PATH="$U/bin" \
    "$U/bugflow/bin/bugflow" run --wake >"$U/wake.log" 2>&1 || fail "self-update wake: $(cat "$U/wake.log")"; }
# The update is a process of its own, done once its lock is gone and it has built.
updated() {
    local i
    for i in $(seq 150); do
        grep -q '^build' "$U/calls" && [ ! -L "$U/home/update.lock" ] && break; sleep 0.2
    done
    [ "$(git -C "$U/bugflow" rev-parse HEAD)" = "$(git -C "$U/seed" rev-parse HEAD)" ] || fail "$1: $(cat "$U/wake.log")"
}
# None started: run --wake says so itself, before it returns.
still() { grep -q ': updating$' "$U/wake.log" && fail "$1: $(cat "$U/wake.log")"; return 0; }
# gh, asked for main's test runs: $U/conclusion, if asked about the seed's commit; with $U/lands, a commit lands just then.
cat >"$U/bin/gh" <<EOF
#!/bin/bash
case "\$*" in *"/workflows/test.yml/runs?branch=main&event=push&head_sha=\$(git -C "$U/seed" rev-parse HEAD) "*) ;; *) exit 1 ;; esac
cat "$U/conclusion"
[ ! -e "$U/lands" ] || git -C "$U/seed" push -q "$U/origin.git" later:main
EOF
chmod +x "$U/bin/gh"; echo success >"$U/conclusion"
push self
wake; still "updated itself without launchd's job"
self_plist="$U/me/Library/LaunchAgents/bugflow.runner.plist"
printf '<string>%s</string>\n<key>BUGFLOW_HOME</key>\n<string>%s</string>\n' "$U/bugflow/bin/bugflow" "$U/home" >"$self_plist"
mkdir -p "$U/other-home"; wake "$U/other-home"; still "updated itself with another BUGFLOW_HOME than the job's"
echo "2026-01-01 00:00:00" >"$U/home/fixer.paused"; wake; still "updated itself while paused"
rm "$U/home/fixer.paused"
git -C "$U/bugflow" switch -q -c elsewhere; wake; still "updated a checkout on another branch"
git -C "$U/bugflow" switch -q main
for c in "" null failure cancelled; do echo "$c" >"$U/conclusion"; wake; still "updated itself with main's tests '$c'"; done
echo success >"$U/conclusion"
wake; updated "didn't update itself"
grep -q "origin's main is at .*, its tests passed: updating" "$U/wake.log" || fail "self-update says: $(cat "$U/wake.log")"
wake; still "updated itself with nothing new"
# One that fails is tried once, and the next commit again.
g -C "$U/bugflow" commit -q --allow-empty -m own; push self-fails; wake
for _ in $(seq 150); do grep -q "couldn't fast-forward" "$U/wake.log" && [ ! -L "$U/home/update.lock" ] && break; sleep 0.2; done
grep -q "couldn't fast-forward" "$U/wake.log" || fail "self-update over own commits: $(cat "$U/wake.log")"
wake; still "tried a failed self-update again"
g -C "$U/bugflow" reset -q --hard origin/main; push self-again
wake; updated "didn't update itself after a failed one"
# A commit that lands once the tests were asked about isn't brought in: only the one that passed.
push tested; g -C "$U/seed" switch -q -c later; g -C "$U/seed" commit -q --allow-empty -m untested
git -C "$U/seed" switch -q main; touch "$U/lands"
wake; updated "didn't update itself to the tested commit alone"
[ "$(git -C "$U/bugflow" rev-parse origin/main)" = "$(git -C "$U/seed" rev-parse later)" ] || fail "nothing landed meanwhile"
rm "$U/lands"; git -C "$U/seed" merge -q --ff-only later
wake; updated "didn't update itself to the later commit"
# Unpushed commits on top of main: nothing to bring in, and no update every minute.
g -C "$U/bugflow" commit -q --allow-empty -m mine; rm "$U/home/updated"
wake; for _ in $(seq 150); do grep -q '^build' "$U/calls" && [ ! -L "$U/home/update.lock" ] && break; sleep 0.2; done
[ "$(cat "$U/home/updated")" = "$(git -C "$U/seed" rev-parse HEAD)" ] || fail "updated isn't main's commit"
wake; still "updated itself again over unpushed commits"
echo "selfupdate: ok, ${SECONDS}s"
) >"$T/selfupdate.out" 2>&1 & part selfupdate

# Fixes side by side (run_lanes): each in a fixer slot of its own, at most BUGFLOW_FIXERS on the Mac, a slot left to a
# repo that has nothing going, new work started beside the fixes going, and a session stopped for bugflow's update in
# its slot resumed there.
(
T="$T/lanes" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
export BUGFLOW_PRESSURE_FILE="$T/pressure"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (lanes)"
checkout=$(cd "$T/repo" && pwd -P)
slots_left() { find "$T/home/slots" -mindepth 1 -maxdepth 1 -name '[0-9]*' 2>/dev/null; }
# #5's and #6's fixes at once, each in its own slot: its worktree and simulator. They go on (hooked) until both have
# started: on a busy machine (CI) the second can take longer to get ready than any fixed time the first would last.
echo 1 >"$T/slow-fix"; touch "$T/hooked"
line=$(from)
BUGFLOW_FIXERS=2 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
for _ in $(seq 600); do [ "$(most "$line" 2>/dev/null)" = 2 ] && break; sleep 0.1; done
rm "$T/hooked"
wait $run || fail "run with two fixer slots"
[ "$(most "$line")" = 2 ] || fail "two slots didn't fix two issues at once: $(cat "$state/runs.log")"
grep -q "W=$checkout/.claude/worktrees/bugflow-fixer\$" "$T/claude-args" || fail "slot 1's worktree"
grep -q "W=$checkout/.claude/worktrees/bugflow-fixer-2\$" "$T/claude-args" || fail "slot 2's worktree"
grep -q 'xcrun simctl boot "bugflow-Demo-2"' "$T/claude-args" || fail "slot 2's simulator"
[ -z "$(slots_left)" ] || fail "fixer slots left behind: $(slots_left)"
[ -d "$state/run.lock" ] && fail "lock left behind (lanes)"
[ -n "$(ls -A "$state/claims")" ] && fail "claims left behind (lanes)"
# Every slot on the Mac but one held by another repo's fix: one at a time.
sleep 60 & holder=$!
mkdir -p "$T/home/slots/1" && echo $holder >"$T/home/slots/1/pid"
line=$(from)
BUGFLOW_FIXERS=2 "$ROOT/bin/bugflow" run "$T/repo" || fail "run with a slot held"
[ "$(most "$line")" = 1 ] || fail "fixed two at once with one slot free: $(tail -n +"$line" "$state/runs.log")"
[ -d "$T/home/slots/1" ] || fail "took another repo's slot"
# Two free, but another repo waits with nothing going: the second goes to it, so one at a time here.
sleep 60 & waiter=$!
mkdir -p "$T/home/slots/waiting/me--other" && echo $waiter >"$T/home/slots/waiting/me--other/pid"
line=$(from)
BUGFLOW_FIXERS=3 "$ROOT/bin/bugflow" run "$T/repo" || fail "run with another repo waiting"
[ "$(most "$line")" = 1 ] || fail "took a second slot while another repo waited: $(tail -n +"$line" "$state/runs.log")"
{ kill $waiter $holder; wait $waiter $holder; } 2>/dev/null; rm -rf "$T/home/slots"
# New work while a fix goes, with a slot free: started beside it, not once it's done.
echo '[{"number": 5, "labels": [{"name": "size-small"}]}]' >"$T/approved.json"
echo 4 >"$T/slow-fix"
line=$(from)
BUGFLOW_FIXERS=2 BUGFLOW_LANE_RECHECK=1 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
for _ in $(seq 100); do tail -n +"$line" "$state/runs.log" | grep -q 'start .*#5: approved' && break; sleep 0.05; done
echo '[{"number": 6, "labels": []}, {"number": 5, "labels": [{"name": "size-small"}]}]' >"$T/approved.json"
wait $run || fail "run that found new work"
[ "$(most "$line")" = 2 ] || fail "new work waited for the fix going: $(tail -n +"$line" "$state/runs.log")"
[ "$(tail -n +"$line" "$state/runs.log" | grep -c 'start .*#5: approved')" = 1 ] || fail "started the fix going again"
# The same with its next recheck far off, but asked (bugflow wake beside the run): right away.
echo '[{"number": 5, "labels": [{"name": "size-small"}]}]' >"$T/approved.json"
line=$(from)
BUGFLOW_FIXERS=2 BUGFLOW_LANE_RECHECK=600 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
for _ in $(seq 100); do tail -n +"$line" "$state/runs.log" | grep -q 'start .*#5: approved' && break; sleep 0.05; done
echo '[{"number": 6, "labels": []}, {"number": 5, "labels": [{"name": "size-small"}]}]' >"$T/approved.json"
touch "$state/run.lock/asked"
wait $run || fail "run asked for new work"
[ "$(most "$line")" = 2 ] || fail "an asked run didn't look for new work: $(tail -n +"$line" "$state/runs.log")"
# bugflow update --interrupt stops #6's fix in slot 2: saved in slot 2's resume, and the next run resumes it there.
echo 1 >"$T/slow-fix"; echo 'fix #6' >"$T/interrupt-at"
BUGFLOW_FIXERS=2 "$ROOT/bin/bugflow" run "$T/repo" || fail "interrupted run (lanes)"
[ -e "$T/interrupt-at" ] && fail "#6's fix wasn't interrupted"
[ -s "$state/resume-2" ] || fail "slot 2's session wasn't saved to resume-2: $(ls "$state")"
[ -e "$state/resume" ] && fail "saved slot 2's session as slot 1's"
stopped=$(sed -n 's/^session=//p' "$state/resume-2")
: >"$T/claude-args"
BUGFLOW_FIXERS=2 "$ROOT/bin/bugflow" run "$T/repo" || fail "run resuming slot 2"
[ -e "$state/resume-2" ] && fail "resume-2 kept after resuming"
logged | grep -q "start $stopped (.*(resumed after bugflow's update)" || fail "slot 2's session not resumed"
grep -qx "$stopped" "$T/claude-args" || fail "the resume isn't of slot 2's session"
grep -q 'Your job this run' "$T/claude-args" && fail "a run that resumed started new work"
# Memory pressure up (warning): no fix starts, the run holds them (in slots/memory, for the menubar) and says so once;
# held, it still reads its jobs again (its 👍s and merges don't wait on memory), adding none it has waiting already;
# eased, they start, and the hold goes. Held, it shuts down the simulators nothing is using, once each: its own
# slots' and another repo's, but not those of a repo with a run going, nor its own while a side job goes.
held="$T/home/slots/memory/me--demo"
echo "2 19" >"$T/pressure"; echo 1 >"$T/slow-fix"; : >"$T/claude-args"; : >"$T/gh-calls"; : >"$T/xcrun-calls"
sleep 60 & busy=$!
mkdir -p "$T/home/me--idle" "$T/home/me--busy/run.lock" "$state/claims/bugs-99"
echo Idle >"$T/home/me--idle/sim.used"; echo Busy >"$T/home/me--busy/sim.used"
echo $busy >"$T/home/me--busy/run.lock/pid"; echo $busy >"$state/claims/bugs-99/pid"; : >"$state/claims/bugs-99/side"
line=$(from)
BUGFLOW_FIXERS=2 BUGFLOW_LANE_RECHECK=1 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
for _ in $(seq 100); do [ -s "$held/pid" ] && break; sleep 0.05; done
[ -s "$held/pid" ] || fail "memory pressure didn't hold the fixes"
for _ in $(seq 100); do grep -q 'bugflow-Idle-2' "$T/xcrun-calls" && break; sleep 0.05; done
sleep 1.2
grep -q 'bugflow-Demo' "$T/xcrun-calls" && fail "shut its simulators down under a side job: $(cat "$T/xcrun-calls")"
rm -rf "$state/claims/bugs-99"
sleep 2.5
[ "$(sort "$T/xcrun-calls")" = "$(printf 'simctl shutdown bugflow-%s\n' Demo Demo-2 Idle Idle-2)" ] \
    || fail "held for memory, didn't shut each idle simulator down once: $(cat "$T/xcrun-calls")"
{ kill $busy; wait $busy; } 2>/dev/null; rm -rf "$T/home/me--idle" "$T/home/me--busy"
grep -q 'Your job this run: fix' "$T/claude-args" && fail "a fix started under memory pressure"
[ "$(grep -c 'labels=approved' "$T/gh-calls")" -ge 2 ] || fail "a run held for memory didn't read its jobs again"
[ "$(cut -d' ' -f2 "$held/held")" = 2 ] || fail "the hold doesn't say two sessions wait: $(cat "$held/held")"
[ "$(grep -c 'memory pressure is warning' "$state/check.log")" = 1 ] || fail "check.log doesn't say the hold, once"
# Critical holds them however much is free; at warning with 20% free they start.
echo "4 60" >"$T/pressure"
sleep 1.5
grep -q 'Your job this run: fix' "$T/claude-args" && fail "a fix started at critical memory pressure"
: >"$T/xcrun-calls"
echo "2 20" >"$T/pressure"
wait $run || fail "run held for memory"
[ "$(most "$line")" = 2 ] || fail "the held fixes didn't start once memory was normal again"
[ -e "$held" ] && fail "the memory hold was left behind"
grep -q 'memory pressure has eased' "$state/check.log" || fail "check.log doesn't say the hold ended"
# At warning with enough free from the start: never held, and the idle simulators are shut down all the same (another
# repo's here: this one's are left while a side job goes).
: >"$T/xcrun-calls"
mkdir -p "$T/home/me--idle"; echo Idle >"$T/home/me--idle/sim.used"
line=$(from)
BUGFLOW_FIXERS=2 "$ROOT/bin/bugflow" run "$T/repo" || fail "run at a memory warning with enough free"
[ "$(most "$line")" = 2 ] || fail "a memory warning with enough free held the fixes"
[ "$(grep -c 'memory pressure is warning' "$state/check.log")" = 1 ] || fail "held at a warning with enough free"
grep -qx 'simctl shutdown bugflow-Idle' "$T/xcrun-calls" || fail "idle simulators kept at a memory warning"
rm -rf "$T/pressure" "$T/home/me--idle"
echo "lanes: ok, ${SECONDS}s"
) >"$T/lanes.out" 2>&1 & part lanes

# One fixer session at a time with the lid closed (lid_full, lid_pauses), from a file that stands in for it.
(
T="$T/closed" && state="$T/home/me--demo"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
export BUGFLOW_LID_FILE="$T/lid-closed"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (closed)"
: >>"$state/runs.log"
echo '[{"number": 6, "labels": []}, {"number": 5, "labels": [{"name": "size-small"}]}]' >"$T/approved.json"
# The lid closed with two fixes going: slot 2's is stopped, slot 1's goes on, and the same run resumes slot 2's once
# it's done, in its own slot. The fixes go on until the test lets them end (hooked), however slow the machine.
# until_log <text>: that's in runs.log, from $line on (up to a minute, or several on a busy machine).
until_log() {
    for _ in $(seq 1200); do tail -n +"$line" "$state/runs.log" | grep -c "$1" >/dev/null && return 0; sleep 0.05; done
    fail "no '$1' in runs.log: $(tail -n +"$line" "$state/runs.log")"
}
# at <text>: the line it's on in runs.log, from $line on.
at() { tail -n +"$line" "$state/runs.log" | grep -n "$1" | head -1 | cut -d: -f1; }
two_going() { for _ in $(seq 1200); do [ "$(most "$line")" = 2 ] && return 0; sleep 0.05; done; fail "two fixes didn't start"; }
touch "$T/hooked"; echo 1 >"$T/slow-fix"; : >"$T/claude-args"
line=$(from)
BUGFLOW_FIXERS=3 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
two_going
touch "$T/lid-closed"
until_log 'stopped .* for the lid closing: it resumes once'
[ -s "$state/resume-2" ] || fail "the lid didn't stop slot 2's session: $(ls "$state")"
stopped=$(sed -n 's/^session=//p' "$state/resume-2")
sleep 1   # time for a resume that shouldn't come yet
rm "$T/hooked"
wait $run || fail "run with the lid closed"
[ -z "$(find "$state" -maxdepth 1 -name 'resume*')" ] || fail "a session stopped for the lid wasn't resumed by its run"
[ "$(tail -n +"$line" "$state/runs.log" | grep -c ' stopped ')" = 1 ] || fail "the lid didn't stop just one session"
# other: the fix that wasn't stopped.
other() { tail -n +"$line" "$state/runs.log" | awk -v s="$stopped" '/ start .*: approved/ && $4 != s { print $4; exit }'; }
[ "$(at "end   $(other) ")" -lt "$(at "start $stopped .*resumed after the lid closing")" ] \
    || fail "resumed beside the session going, lid closed: $(tail -n +"$line" "$state/runs.log")"
grep -q "to run one at a time with this Mac's lid closed" "$T/claude-args" || fail "the resume doesn't say why it stopped"
# Closed from the start: one at a time, and none beside another repo's fix or side job.
sleep 300 & holder=$!
mkdir -p "$T/home/slots/3" && echo $holder >"$T/home/slots/3/pid"
echo 1 >"$T/slow-fix"
line=$(from)
BUGFLOW_FIXERS=3 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
sleep 1.5
[ "$(from)" = "$line" ] || fail "started beside another repo's fix, lid closed"
mkdir -p "$T/home/me--other/claims/bugs-1" && echo $holder >"$T/home/me--other/claims/bugs-1/pid"
touch "$T/home/me--other/claims/bugs-1/side"; rm -rf "$T/home/slots/3"
sleep 1
[ "$(from)" = "$line" ] || fail "started beside another repo's side job, lid closed"
rm -rf "$T/home/me--other"
{ kill $holder; wait $holder; } 2>/dev/null
wait $run || fail "run started with the lid closed"
[ "$(most "$line")" = 1 ] || fail "not one at a time with the lid closed: $(tail -n +"$line" "$state/runs.log")"
[ "$(tail -n +"$line" "$state/runs.log" | grep -c 'start .*: approved')" = 2 ] || fail "the lid closed left a fix out"
rm "$T/lid-closed"
# Opened again with the first still going: the one stopped resumes beside it at once.
touch "$T/hooked"
line=$(from)
BUGFLOW_FIXERS=3 "$ROOT/bin/bugflow" run "$T/repo" & run=$!
two_going
touch "$T/lid-closed"
until_log 'stopped .* for the lid closing'
rm "$T/lid-closed"
until_log 'resumed after the lid closing'
rm "$T/hooked"
wait $run || fail "run with the lid opened again"
rm "$T/slow-fix"
echo "closed: ok, ${SECONDS}s"
) >"$T/closed.out" 2>&1 & part closed

# --- lid: the root helper (runner/lid.sh) with stand-ins for pmset and ioreg, then `bugflow lid` with ones for sudo and
# launchctl: nothing here touches the Mac's own sleep, launchd or /Library.
(
T="$T/lid"; mkdir -p "$T/bin" "$T/home"
export BUGFLOW_LID_ROOT="$T/root" BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin"
fast_tools "$T/bin"
cat >"$T/bin/pmset" <<SH
#!/bin/bash
case "\$*" in
  "-g batt") cat "$T/power" ;;
  "-g") echo " SleepDisabled		\$(cat "$T/disabled" 2>/dev/null || echo 0)" ;;
  "-a disablesleep "*) echo "\$*" >>"$T/calls"; [ -e "$T/refuse" ] && exit 1; echo "\$3" >"$T/disabled" ;;
  *) echo "\$*" >>"$T/calls" ;;
esac
SH
cat >"$T/bin/ioreg" <<SH
#!/bin/bash
case "\$*" in
  *AppleClamshellState*) echo "  \"AppleClamshellState\" = \$(cat "$T/lid")" ;;
  *DCPAVServiceProxy*) echo '  "Location" = "Embedded"'; [ ! -e "$T/display" ] || echo '  "Location" = "External"' ;;
esac
SH
# The Mac's processes, for the helper's pattern to find work in.
cat >"$T/bin/pgrep" <<SH
#!/bin/bash
[ "\$1" = -f ] && grep -E -- "\$2" "$T/ps"
SH
# The real install can't make a file root's: without the owner.
cat >"$T/bin/sudo" <<SH
#!/bin/bash
echo "sudo \$*" >>"$T/calls"
exec "\$@"
SH
cat >"$T/bin/install" <<SH
#!/bin/bash
echo "install \$*" >>"$T/calls"
[ "\$1 \$2 \$3 \$4" = "-o root -g wheel" ] && shift 4
exec /usr/bin/install "\$@"
SH
# macOS's password dialog, off a terminal: the script it's given, run; or cancelled.
cat >"$T/bin/osascript" <<SH
#!/bin/bash
echo "osascript" >>"$T/calls"
[ -e "$T/cancel" ] && { echo "execution error: User canceled. (-128)" >&2; exit 1; }
exec sh -c "\$3"
SH
cat >"$T/bin/launchctl" <<SH
#!/bin/bash
case "\$1" in
  print) [ -e "$T/loaded" ] ;;
  bootstrap) [ ! -e "$T/no-load" ] && touch "$T/loaded" ;;
  bootout) rm -f "$T/loaded" ;;
esac
SH
# macOS's thermal pressure, and the power log a thermal emergency goes in.
cat >"$T/bin/notifyutil" <<SH
#!/bin/bash
echo "\$2 \$(cat "$T/heat" 2>/dev/null || echo 0)"
SH
mkdir -p "$T/powerlogs"
emergency() { printf "\\0Entering Sleep state due to 'Dark Wake Thermal Emergency'\\0" >>"$T/powerlogs/$(date +%Y.%m.%d).asl"; }
chmod +x "$T/bin"/{pmset,ioreg,pgrep,sudo,launchctl,notifyutil,install,osascript}
ac() { echo "Now drawing from 'AC Power'" >"$T/power"; }
battery() { printf "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t%s%%; discharging\n" "${1:-80}" >"$T/power"; }
# wait_calls <calls>: the helper's pmset calls come to exactly these (up to 5s), and no more follow.
wait_calls() {
    local want _; want=$(printf '%s\n' "$@")
    for _ in $(seq 100); do [ "$(cat "$T/calls")" = "$want" ] && break; sleep 0.05; done
    sleep 0.2
    [ "$(cat "$T/calls")" = "$want" ] || fail "lid.sh called pmset: $(cat "$T/calls"), not: $want"
}
on="-a disablesleep 1"; off="-a disablesleep 0"; dim=displaysleepnow
work() { echo "caffeinate -i -s claude -p Fix it" >"$T/ps"; }
idle() { echo "claude -p Run caffeinate -i -s make" >"$T/ps"; }   # a session's words aren't work of their own
# start <linger> [<grace>] [<linger plugged in>] [<seconds between looks>]
start() { : >"$T/calls"; BUGFLOW_LID_PAUSED="$T/home/lid.paused" PATH="$T/bin:$PATH" "$ROOT/runner/lid.sh" "$T/sessions" "${4:-0.05}" "$1" "${2:-0}" 2 "$T/powerlogs" "${3:-0}" >>"$T/log" 2>&1 & helper=$!; }
trap 'kill $helper 2>/dev/null' EXIT
# macOS takes a moment over a new script's first run, seconds for all of them on a busy Mac: done before the waits count.
for f in "pmset -g" ioreg notifyutil pgrep; do PATH="$T/bin:$PATH" $f >/dev/null 2>&1 & done; wait
# Plugged in, closed, no work: left to sleep. A session starts: held awake, the screen off, each once and not at each look.
echo Yes >"$T/lid"; ac; idle; start 0
wait_calls "$off"
work; wait_calls "$off" "$on" "$dim"
# No answer about the power: nothing changes.
echo "?" >"$T/power"; wait_calls "$off" "$on" "$dim"
# The work done: normal sleep back, then asleep.
: >"$T/calls"; ac; idle; wait_calls "$off" sleepnow
# Not with an external display, nor with the lid open: someone may be using it.
: >"$T/calls"; touch "$T/display"; work; wait_calls "$on"
idle; wait_calls "$on" "$off"; rm "$T/display"
: >"$T/calls"; echo No >"$T/lid"; work; wait_calls "$on"
# The lid closed while it's held: the screen goes off, once a closing.
echo Yes >"$T/lid"; wait_calls "$on" "$dim"
echo No >"$T/lid"; wait_calls "$on" "$dim"
echo Yes >"$T/lid"; wait_calls "$on" "$dim" "$dim"
echo No >"$T/lid"; idle; wait_calls "$on" "$dim" "$dim" "$off"
kill $helper; wait $helper
# Paused: let go, and put to sleep if it's closed, work or not; on again, held.
echo Yes >"$T/lid"; ac; work; start 0; wait_calls "$on" "$dim"
touch "$T/home/lid.paused"; wait_calls "$on" "$dim" "$off" sleepnow
rm "$T/home/lid.paused"; wait_calls "$on" "$dim" "$off" sleepnow "$on" "$dim"
kill $helper; wait $helper
# Too hot with the lid closed (macOS's pressure at trapping, or a thermal emergency logged since it was held): let go and
# put to sleep, work or not, and held again only once it's had time to cool. Heavy, a long build's, isn't too hot; nor
# does an emergency from before count, nor anything with the lid open.
emergency; echo 2 >"$T/heat"; echo Yes >"$T/lid"; ac; work; start 0; wait_calls "$on" "$dim"
echo 3 >"$T/heat"; wait_calls "$on" "$dim" "$off" sleepnow
echo 0 >"$T/heat"; sleep 0.5; wait_calls "$on" "$dim" "$off" sleepnow
wait_calls "$on" "$dim" "$off" sleepnow "$on" "$dim"
: >"$T/calls"; emergency; wait_calls "$off" sleepnow
wait_calls "$off" sleepnow "$on" "$dim"
echo No >"$T/lid"; sleep 0.3; echo 4 >"$T/heat"; : >"$T/calls"; sleep 0.3; [ -s "$T/calls" ] && fail "let go for heat, lid open: $(cat "$T/calls")"
rm "$T/heat"; kill $helper; wait $helper
# An emergency while it's closed and not held counts too: a session that starts right after it waits for the cooldown.
echo Yes >"$T/lid"; ac; idle; start 0; wait_calls "$off"
emergency; sleep 0.5; work; wait_calls "$off"
wait_calls "$off" "$on" "$dim"
kill $helper; wait $helper
# Plugged in, held a while after the work, to cool before it sleeps; but not after a session that started closed.
echo No >"$T/lid"; ac; work; start 0 0 3; wait_calls "$on"
echo Yes >"$T/lid"; wait_calls "$on" "$dim"
idle; sleep 0.8; wait_calls "$on" "$dim"
sleep 2; wait_calls "$on" "$dim" "$off" sleepnow
: >"$T/calls"; work; wait_calls "$on" "$dim"
idle; sleep 0.5; [ "$(tail -1 "$T/calls")" = sleepnow ] || fail "held to cool after a session that started closed"
sleep 3; : >"$T/calls"; echo No >"$T/lid"; sleep 0.3; echo Yes >"$T/lid"; sleep 0.3; work; wait_calls "$on" "$dim"
idle; sleep 0.5; [ "$(tail -1 "$T/calls")" = sleepnow ] || fail "held to cool after a session that started once it closed"
# Unplugged while it cools: asleep right away. Too hot meanwhile: the same.
: >"$T/calls"; echo No >"$T/lid"; work; wait_calls "$on"
echo Yes >"$T/lid"; wait_calls "$on" "$dim"
idle; battery; sleep 0.5; [ "$(tail -1 "$T/calls")" = sleepnow ] || fail "held to cool on battery"
: >"$T/calls"; ac; echo No >"$T/lid"; work; wait_calls "$on"
echo Yes >"$T/lid"; wait_calls "$on" "$dim"
idle; emergency; sleep 0.5; [ "$(tail -1 "$T/calls")" = sleepnow ] || fail "held to cool after an emergency"
kill $helper; wait $helper
# The lid closed before the look after the one that first saw the session: held to cool after it all the same.
echo No >"$T/lid"; ac; idle; start 0 0 6 1; wait_calls "$off"
work; for _ in $(seq 100); do grep -qx -- "$on" "$T/calls" && break; sleep 0.05; done; echo Yes >"$T/lid"
wait_calls "$off" "$on" "$dim"
idle; sleep 2; wait_calls "$off" "$on" "$dim"
kill $helper; wait $helper
# A session going as it closed, let go past the grace on battery and held again once plugged in: held to cool after it.
echo No >"$T/lid"; battery; work; start 0 1 3; wait_calls "$on"
echo Yes >"$T/lid"; wait_calls "$on" "$dim" "$off" sleepnow
: >"$T/calls"; ac; wait_calls "$on" "$dim"
idle; sleep 0.8; wait_calls "$on" "$dim"
sleep 2; wait_calls "$on" "$dim" "$off" sleepnow
kill $helper; wait $helper
echo No >"$T/lid"
# A desktop session in a turn is work; an idle one, one waiting for an answer, a terminal's, and one whose process is
# gone (or whose pid is another program's now) aren't.
mkdir -p "$T/sessions"; idle; start 0; wait_calls "$off"
bash -c 'exec -a claude sleep 60' & claude=$!
trap 'kill $helper $claude 2>/dev/null' EXIT
session() { echo "{\"pid\":$1,\"entrypoint\":\"$2\",\"status\":\"$3\"}" >"$T/sessions/new" && mv "$T/sessions/new" "$T/sessions/$1.json"; }
session $claude claude-desktop idle; wait_calls "$off"
session $claude claude-desktop waiting; wait_calls "$off"
session $claude cli busy; wait_calls "$off"
session $helper claude-desktop busy; wait_calls "$off"
session 99999999 claude-desktop busy; wait_calls "$off"
session $claude claude-desktop busy; wait_calls "$off" "$on"
session $claude claude-desktop idle; wait_calls "$off" "$on" "$off"
session $claude claude-desktop busy; wait_calls "$off" "$on" "$off" "$on"
kill $claude; wait $claude 2>/dev/null; wait_calls "$off" "$on" "$off" "$on" "$off"
kill $helper; wait $helper; rm -rf "$T/sessions"
trap 'kill $helper 2>/dev/null' EXIT
# Closed on battery with no work: a session that starts then (in a brief wake) gets no grace. Plugged in, it's held.
echo Yes >"$T/lid"; battery; idle; start 0 60; wait_calls "$off"
work; sleep 1; wait_calls "$off"
ac; wait_calls "$off" "$on" "$dim"
kill $helper; wait $helper
# Started after a helper that was killed holding it, closed on battery: let go, and put to sleep.
echo 1 >"$T/disabled"; battery; work; start 0; wait_calls "$off" sleepnow
kill $helper; wait $helper
# Closed on battery with work going: held already as the lid closes, and on through the grace. Plugged in within it, held
# for good; unplugged again, for one more grace, then asleep, and no other while the lid stays closed.
echo No >"$T/lid"; battery; work; start 0 4; wait_calls "$on"
echo Yes >"$T/lid"; sleep 1; ac; sleep 4; wait_calls "$on" "$dim"
battery; sleep 1; wait_calls "$on" "$dim"
sleep 2; wait_calls "$on" "$dim" "$off" sleepnow
# Plugged in after that (it wakes for a moment): held. A low battery: let go, grace or not, lid open or not.
: >"$T/calls"; ac; wait_calls "$on" "$dim"
battery 10; wait_calls "$on" "$dim" "$off" sleepnow
: >"$T/calls"; echo No >"$T/lid"; battery 11; wait_calls "$on"
battery 9; wait_calls "$on" "$off"
kill $helper; wait $helper
# Within the linger it's held on after the work; past the grace (none here), it sleeps on battery, work or not.
echo Yes >"$T/lid"; ac; work; start 60
wait_calls "$on" "$dim"
idle; wait_calls "$on" "$dim"
work; battery; wait_calls "$on" "$dim" "$off" sleepnow
kill $helper; wait $helper
start 0; wait_calls "$off"
# A setting that didn't take is tried again.
touch "$T/refuse"; : >"$T/calls"; ac
for _ in $(seq 100); do [ "$(grep -c -- "$on" "$T/calls")" -ge 2 ] && break; sleep 0.05; done
[ "$(grep -c -- "$on" "$T/calls")" -ge 2 ] || fail "lid.sh didn't try a refused disablesleep again"
rm "$T/refuse"
for _ in $(seq 100); do [ "$(cat "$T/disabled")" = 1 ] && break; sleep 0.05; done
[ "$(cat "$T/disabled")" = 1 ] || fail "lid.sh didn't hold once disablesleep took"
# Stopped while plugged in: sleep goes back on.
kill $helper; wait $helper || fail "lid.sh stopped with $?"
[ "$(cat "$T/disabled")" = 0 ] || fail "lid.sh stopped and left sleep disabled"

lid() { "$ROOT/bin/bugflow" lid "$@" 2>&1; }
helper_file="$T/root/Library/PrivilegedHelperTools/bugflow.lid"; plist="$T/root/Library/LaunchDaemons/bugflow.lid.plist"
: >"$T/calls"
lid | grep -q '^Off: ' || fail "lid isn't off to start with"
lid off | grep -q '^Off already' || fail "lid off with nothing installed"
[ -s "$T/calls" ] && fail "asked for root with nothing to do: $(cat "$T/calls")"
touch "$T/cancel"; out=$(lid on); code=$?
{ [ $code = 130 ] && [ ! -e "$helper_file" ] && [[ "$out" == *cancelled* ]]; } || fail "lid on, cancelled ($code): $out"
rm "$T/cancel"; : >"$T/calls"
out=$(lid on) || fail "lid on: $out"
[ "$(grep -c '^osascript' "$T/calls")" = 1 ] || fail "lid on off a terminal didn't ask once: $(cat "$T/calls")"
cmp -s "$ROOT/runner/lid.sh" "$helper_file" || fail "lid on didn't install the helper"
if [ ! -x "$helper_file" ] || [ ! -e "$T/loaded" ]; then fail "lid on didn't start the helper"; fi
grep -qF "<string>$helper_file</string>" "$plist" || fail "the plist doesn't run root's copy: $(cat "$plist")"
grep -qF "<string>${CLAUDE_CONFIG_DIR:-$HOME/.claude}/sessions</string>" "$plist" || fail "the plist doesn't name the sessions: $(cat "$plist")"
grep -qF "$ROOT" "$plist" && fail "root's plist names the checkout: $(cat "$plist")"
grep -q '^install -o root -g wheel -m 755' "$T/calls" || fail "the helper isn't root's: $(cat "$T/calls")"
if command -v plutil >/dev/null; then plutil -lint -s "$plist" || fail "the plist isn't valid"; fi
lid | grep -q 'letting this Mac sleep' || fail "lid on battery says: $(lid)"
echo 1 >"$T/disabled"; lid | grep -q 'holding this Mac awake' || fail "lid plugged in says: $(lid)"
# Paused and on again: no password.
: >"$T/calls"
out=$(lid pause) || fail "lid pause: $out"
[ -e "$T/home/lid.paused" ] || fail "lid pause didn't pause it"
grep -qF "<string>$T/home/lid.paused</string>" "$plist" || fail "the helper doesn't know the pause: $(cat "$plist")"
lid | grep -q '^Paused: ' || fail "lid paused says: $(lid)"
out=$(lid on) || fail "lid on again: $out"
[ -e "$T/home/lid.paused" ] && fail "lid on left it paused"
grep -q '^osascript\|^sudo' "$T/calls" && fail "asked for root to pause: $(cat "$T/calls")"
# An update that brings a new helper says so.
echo "# old" >>"$helper_file"
HOME="$T/me" "$ROOT/bin/bugflow" install --refresh 2>&1 | grep -q 'bugflow lid on brings it up to date' \
    || fail "an old helper isn't mentioned"
out=$(lid pause) && fail "paused a helper that may not know how: $out"
# From a terminal, with sudo.
: >"$T/calls"
python3 -c 'import pty, subprocess, sys; sys.exit(subprocess.call(sys.argv[1:], stdin=pty.openpty()[1]))' \
    "$ROOT/bin/bugflow" lid on >"$T/pty.out" 2>&1 || fail "lid on in a terminal: $(cat "$T/pty.out")"
{ grep -q '^sudo sh -c' "$T/calls" && ! grep -q '^osascript' "$T/calls"; } || fail "a terminal's lid on: $(cat "$T/calls")"
cmp -s "$ROOT/runner/lid.sh" "$helper_file" || fail "lid on didn't bring the helper up to date"
out=$(lid off) || fail "lid off: $out"
if [ -e "$helper_file" ] || [ -e "$plist" ] || [ -e "$T/loaded" ]; then fail "lid off left the helper"; fi
[ "$(cat "$T/disabled")" = 0 ] || fail "lid off left sleep disabled"
touch "$T/no-load"; out=$(lid on) && fail "lid on when launchd refuses it: $out"
out=$(lid) && fail "lid is fine with an unloaded helper: $out"
grep -q "launchd isn't running it" <<<"$out" || fail "an unloaded helper says: $out"
lid nonsense >/dev/null && fail "took lid nonsense"
echo "lid: ok, ${SECONDS}s"
) >"$T/lid.out" 2>&1 & part lid

# Claude can't log in: home/login.failed says since when, for the menubar, until Claude has answered in a session since
# (one still going too). A session that failed on a login of the app's own, Claude answering, doesn't count.
(
T="$T/login" && state="$T/home/me--demo" && failed="$T/home/login.failed"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_OPTIMIZE_DIR="$T/optimize"
printf '#!/bin/sh\necho "$*" >>"%s/notified"\n' "$T" >"$T/bin/osascript" && chmod +x "$T/bin/osascript"
# Each session: an assistant message by claude-model's, then claude-says as its error.
cat >"$T/bin/claude" <<SH
#!/bin/bash
echo "{\"type\":\"assistant\",\"message\":{\"model\":\"\$(cat "$T/claude-model")\",\"content\":[]}}"
echo "{\"type\": \"result\", \"is_error\": true, \"total_cost_usd\": 0, \"result\": \"\$(cat "$T/claude-says")\"}"
exit 1
SH
echo '[{"number": 6, "labels": []}]' >"$T/approved.json"
"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail "register (login)"
echo claude-opus >"$T/claude-model"; echo "The app's login screen still fails" >"$T/claude-says"
"$ROOT/bin/bugflow" run "$T/repo"
grep -q 'end .*login screen' "$state/runs.log" || fail "no session ran (login)"
[ -e "$failed" ] && fail "a session Claude answered in counted as a failed login"
echo '<synthetic>' >"$T/claude-model"; echo 'Failed to authenticate: run claude auth login' >"$T/claude-says"
before=$(date +%s)
"$ROOT/bin/bugflow" run "$T/repo"
[ "$(cat "$failed" 2>/dev/null || echo 0)" -ge "$before" ] || fail "no login.failed after a failed login"
grep -q "couldn't log in" "$T/notified" || fail "no notification of the failed login"
# Failing again keeps when it began.
echo 1000 >"$failed"
"$ROOT/bin/bugflow" run "$T/repo"
[ "$(cat "$failed")" = 1000 ] || fail "a second failed login changed since when: $(cat "$failed")"
# launchd's next start, with nothing due and the fixer paused: still failed, until a session's stream has an answer.
touch "$T/home/fixer.paused"
"$ROOT/bin/bugflow" run --wake || fail "run --wake (login)"
[ -e "$failed" ] || fail "login.failed gone with no session logged in"
sleep 0.05
echo '{"type":"assistant","message":{"model":"claude-opus","content":[]}}' >"$state/runs/going.jsonl"
"$ROOT/bin/bugflow" run --wake || fail "run --wake after a login"
[ -e "$failed" ] && fail "login.failed kept once Claude answered"
# The fixer's token: token.missing names the keychain item while there's none, and stays as it was when the keychain
# can't say (locked).
missing="$T/home/token.missing"
cat >"$T/bin/security" <<SH
#!/bin/sh
exit "\$(cat "$T/security-exit")"
SH
chmod +x "$T/bin/security"
wake() { echo "$1" >"$T/security-exit"; "$ROOT/bin/bugflow" run --wake || fail "run --wake (keychain $1)"; }
rm -f "$missing"
wake 36; [ -e "$missing" ] && fail "a locked keychain counted as no token"
wake 44; [ "$(cat "$missing" 2>/dev/null)" = "$BUGFLOW_KEYCHAIN_ITEM" ] || fail "no token.missing without a token"
wake 36; [ -e "$missing" ] || fail "a locked keychain counted as a token"
echo old-item >"$missing"
wake 44; [ "$(cat "$missing")" = "$BUGFLOW_KEYCHAIN_ITEM" ] || fail "token.missing kept another item's name"
wake 0; [ -e "$missing" ] && fail "token.missing kept with a token there"
echo "login: ok, ${SECONDS}s"
) >"$T/login.out" 2>&1 & part login

# Each part's output once it's done, and whether all passed.
failed=""
for p in "${parts[@]}"; do
    wait "${p#*:}" || failed+=" ${p%%:*}"
    cat "$T/${p%%:*}.out"
done
[ -z "$failed" ] || { echo "test_run.sh: failed:$failed"; exit 1; }
echo "test_run.sh: ok"
