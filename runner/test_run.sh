#!/bin/bash
# bin/bugflow end to end, without GitHub or Claude: a fake `gh` (answers two approved issues, one sized small, and
# records what it's asked) and a fake `claude` (records its arguments and prints a stream-json result).
# Run: runner/test_run.sh
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/repo/.github" "$T/home"
cat >"$T/repo/.github/bugflow.json" <<'JSON'
{"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me", "owner_name": "Sam",
 "verify": ["make test"], "fixer": {"model": "sonnet", "budget_usd": 3, "small": {"model": "haiku", "budget_usd": 2}}}
JSON
printf '## About\n\nDemo app.\n' >"$T/repo/.github/bugflow.md"
cat >"$T/bin/gh" <<SH
#!/bin/bash
echo "\$*" >>"$T/gh-calls"
case "\$*" in
  *"--label approved"*) echo '[{"number": 6, "labels": []}, {"number": 5, "labels": [{"name": "size-small"}]}]' ;;
  # After its run, #5 has its PR; #6 is still labeled fixing (its run stopped).
  "issue view 5 "*) printf 'approved\npr-open\n' ;;
  "issue view 6 "*) printf 'approved\nfixing\n' ;;
  "issue edit "*|"issue comment "*) ;;
  *) echo '[]' ;;
esac
SH
cat >"$T/bin/claude" <<SH
#!/bin/bash
[ "\$1" = "--desktop" ] && { echo "\$PWD \$*" >>"$T/desktop"; exit 0; }
printf '%s\n' "\$@" >>"$T/claude-args"
echo '{"type": "result", "total_cost_usd": 0.25, "result": "Opened a PR.\nTitle: PR #9 for #5"}'
SH
chmod +x "$T/bin/gh" "$T/bin/claude"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_KEYCHAIN_ITEM=bugflow-test-none
fail() { echo "FAIL: $*"; exit 1; }

"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail register
[ "$("$ROOT/bin/bugflow" list)" = "$(cd "$T/repo" && pwd -P)" ] || fail list
[ "$("$ROOT/bin/bugflow" check "$T/repo" | tail -n +2)" = $'#5: approved\n#6: approved' ] || fail check
"$ROOT/bin/bugflow" run "$T/repo" || fail run
state="$T/home/me--demo"
# A session per issue, oldest first, each on its tier: #5 small (fixer.small), #6 large (the older fixer.model).
grep -q 'start .* (small: haiku, medium): #5: approved' "$state/runs.log" || fail "runs.log start #5"
grep -q 'start .* (large: sonnet, high): #6: approved' "$state/runs.log" || fail "runs.log start #6"
[ "$(grep -c 'start' "$state/runs.log")" = 2 ] || fail "two sessions"
grep -qF "(exit 0): \$0.25 Opened a PR." "$state/runs.log" || fail "runs.log end"
prompts=("$state"/runs/*.prompt.txt)
[ "${#prompts[@]}" -eq 2 ] || fail "a prompt file per session"
grep -qF 'Your job this run:' "${prompts[0]}" || fail "prompt file has the prompt"
args=$(cat "$T/claude-args")
[[ $args == *$'haiku\n--effort\nmedium'*$'\n2\n'*$'sonnet\n--effort\nhigh'*$'\n3\n'* ]] || fail "models and budgets"
grep -qx 'Demo · .* · #5' "$T/claude-args" || fail "session name"
grep -q 'Your job this run: fix #5 (.*a small run)' "$T/claude-args" || fail "job"
grep -q 'gh issue list --repo me/demo-bugs' "$T/claude-args" || fail "rendered skill"
grep -q '/rename Demo · .* · PR #9 for #5' "$T/claude-args" || fail rename
grep -q '{{' "$T/claude-args" && fail "unrendered placeholder"
grep -qx 'issue edit 5 --repo me/demo-bugs --add-label fixing' "$T/gh-calls" || fail "claimed #5"
grep -q '^issue comment 5' "$T/gh-calls" && fail "commented on a finished fix"
grep -qx 'issue comment 6 --repo me/demo-bugs --body <!-- claude-desktop -->' "$T/gh-calls" || fail "comment on #6"
grep -qx '### 🛠 Fix stopped (Claude, desktop)' "$T/gh-calls" || fail "stopped comment on #6"
grep -qx 'issue edit 6 --repo me/demo-bugs --remove-label fixing --remove-label approved' "$T/gh-calls" || fail unstick
[ -d "$state/run.lock" ] && fail "lock left behind"
# Sessions open in the desktop app only when asked: bugflow open, from the checkout.
[ -e "$T/desktop" ] && fail "opened a session in the desktop app on its own"
session=$(grep -m1 -oE 'start [0-9a-f-]+' "$state/runs.log" | cut -d' ' -f2)
"$ROOT/bin/bugflow" open "$T/repo" "$session" || fail open
[ "$(cat "$T/desktop")" = "$(cd "$T/repo" && pwd -P) --desktop --resume $session" ] || fail "open's arguments"
"$ROOT/bin/bugflow" open "$T/repo" 'not a session' 2>/dev/null && fail "opened a bad session id"
: >"$T/desktop"
"$ROOT/bin/bugflow" open "$T/gone" "$session" 2>/dev/null && fail "opened from a missing checkout"
[ -s "$T/desktop" ] && fail "started claude from a missing checkout"
# A held lock: the run leaves without starting Claude.
: >"$T/claude-args"; mkdir "$state/run.lock"; echo $$ >"$state/run.lock/pid"
"$ROOT/bin/bugflow" run "$T/repo"; [ -s "$T/claude-args" ] && fail "ran despite the lock"
rm -rf "$state/run.lock"
# As launchd runs it (no checkout named): each registered repo in the background, still running after `run` exits.
"$ROOT/bin/bugflow" run || fail "background run"
for _ in $(seq 50); do [ "$(grep -c ' end ' "$state/runs.log")" -ge 4 ] && break; sleep 0.2; done
[ "$(grep -c ' end ' "$state/runs.log")" -ge 4 ] || fail "background run didn't finish"
for _ in $(seq 25); do [ -d "$state/run.lock" ] || break; sleep 0.2; done
[ -d "$state/run.lock" ] && fail "background lock left behind"
: >"$T/claude-args"
# Nothing to do: no run.
printf '#!/bin/bash\necho "[]"\n' >"$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo"; [ -s "$T/claude-args" ] && fail "ran with nothing to do"
# Forced: one housekeeping session.
"$ROOT/bin/bugflow" run --force "$T/repo" || fail "forced run"
grep -q 'start .* (housekeeping: sonnet, low): forced test run' "$state/runs.log" || fail "forced housekeeping"
grep -q 'Your job this run: close out' "$T/claude-args" || fail "forced job"
"$ROOT/bin/bugflow" unregister "$T/repo" >/dev/null || fail unregister
[ -z "$("$ROOT/bin/bugflow" list)" ] || fail "still listed after unregister"
echo "test_run.sh: ok"
