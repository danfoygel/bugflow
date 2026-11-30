#!/bin/bash
# bin/bugflow end to end, without GitHub or Claude: a fake `gh` (answers one approved issue) and a fake `claude`
# (records its arguments and prints a stream-json result). Run: runner/test_run.sh
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/repo/.github" "$T/home"
cat >"$T/repo/.github/bugflow.json" <<'JSON'
{"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me", "owner_name": "Sam",
 "verify": ["make test"], "fixer": {"model": "sonnet", "budget_usd": 3}}
JSON
printf '## About\n\nDemo app.\n' >"$T/repo/.github/bugflow.md"
cat >"$T/bin/gh" <<'SH'
#!/bin/bash
case "$*" in
  *"--label approved"*) echo '[{"number": 5}]' ;;
  *) echo '[]' ;;
esac
SH
cat >"$T/bin/claude" <<SH
#!/bin/bash
[ "\$1" = "--desktop" ] && { echo desktop >>"$T/desktop"; exit 0; }
printf '%s\n' "\$@" >>"$T/claude-args"
echo '{"type": "result", "total_cost_usd": 0.25, "result": "Opened a PR.\nTitle: PR #9 for #5"}'
SH
chmod +x "$T/bin/gh" "$T/bin/claude"
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" BUGFLOW_CLAUDE="$T/bin/claude" BUGFLOW_KEYCHAIN_ITEM=bugflow-test-none
fail() { echo "FAIL: $*"; exit 1; }

"$ROOT/bin/bugflow" register "$T/repo" >/dev/null || fail register
[ "$("$ROOT/bin/bugflow" list)" = "$(cd "$T/repo" && pwd -P)" ] || fail list
"$ROOT/bin/bugflow" check "$T/repo" | grep -q '^#5: approved$' || fail check
"$ROOT/bin/bugflow" run "$T/repo" || fail run
state="$T/home/me--demo"
grep -q 'start .*#5: approved' "$state/runs.log" || fail "runs.log start"
grep -qF "(exit 0): \$0.25 Opened a PR." "$state/runs.log" || fail "runs.log end"
grep -qx sonnet "$T/claude-args" || fail model
grep -qx 3 "$T/claude-args" || fail budget
grep -qx 'Demo · .* · #5' "$T/claude-args" || fail "session name"
grep -q 'gh issue list --repo me/demo-bugs' "$T/claude-args" || fail "rendered skill"
grep -q '/rename Demo · .* · PR #9 for #5' "$T/claude-args" || fail rename
grep -q '{{' "$T/claude-args" && fail "unrendered placeholder"
[ -d "$state/run.lock" ] && fail "lock left behind"
# A held lock: the run leaves without starting Claude.
: >"$T/claude-args"; mkdir "$state/run.lock"; echo $$ >"$state/run.lock/pid"
"$ROOT/bin/bugflow" run "$T/repo"; [ -s "$T/claude-args" ] && fail "ran despite the lock"
rm -rf "$state/run.lock"
# As launchd runs it (no checkout named): each registered repo in the background, still running after `run` exits.
"$ROOT/bin/bugflow" run || fail "background run"
for _ in $(seq 50); do [ "$(grep -c ' end ' "$state/runs.log")" -ge 2 ] && break; sleep 0.2; done
[ "$(grep -c ' end ' "$state/runs.log")" -ge 2 ] || fail "background run didn't finish"
for _ in $(seq 25); do [ -d "$state/run.lock" ] || break; sleep 0.2; done
[ -d "$state/run.lock" ] && fail "background lock left behind"
: >"$T/claude-args"
# Nothing to do: no run.
printf '#!/bin/bash\necho "[]"\n' >"$T/bin/gh"
"$ROOT/bin/bugflow" run "$T/repo"; [ -s "$T/claude-args" ] && fail "ran with nothing to do"
"$ROOT/bin/bugflow" unregister "$T/repo" >/dev/null && [ -z "$("$ROOT/bin/bugflow" list)" ] || fail unregister
echo "test_run.sh: ok"
