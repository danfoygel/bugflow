#!/bin/bash
# bin/bugflow's devices and apps end to end, without devices, Xcode or GitHub: a fake `xcrun devicectl` (devices on the
# network from $T/here, each one's installed build number in $T/installed-<udid>, locked unless $T/unlocked-<udid>),
# `xcodebuild` (a Demo.app numbered by CURRENT_PROJECT_VERSION), `codesign` (signs anything, unless $T/unsignable),
# `gh` (branch `feature` has an open PR) and `osascript` (records notifications). git is real: a bare origin in $T.
# Run: runner/test_apps.sh
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
T=$(cd "$T" && pwd -P)
mkdir -p "$T/bin" "$T/home" "$T/me"
SAM=00008130-0000000000000A01
DAN=00008150-0000000000000A02

cat >"$T/bin/xcrun" <<SH
#!/bin/bash
[ "\$1" = devicectl ] || exit 1
shift
args="\$*"
out=""; device=""
while [ \$# -gt 0 ]; do
  case "\$1" in --json-output) out=\$2; shift ;; --device) device=\$2; shift ;; esac
  shift
done
case "\$args" in
  "list devices"*)
    python3 - "\$out" "$T/here" <<'PY'
import json, sys
here = open(sys.argv[2]).read().split() if __import__("os").path.exists(sys.argv[2]) else []
devices = [{"hardwareProperties": {"udid": u, "reality": "physical"}, "deviceProperties": {"name": u},
            "connectionProperties": {"tunnelState": "disconnected" if u in here else "unavailable"}}
           for u in ("$SAM", "$DAN")]
json.dump({"result": {"devices": devices}}, open(sys.argv[1], "w"))
PY
    ;;
  "device info apps"*)
    # A developer build of me.demo when installed-<udid> holds its number, and always the App Store's copy of
    # another app (which no listing may count as a developer build).
    grep -qx "\$device" "$T/here" 2>/dev/null || exit 1
    v=\$(cat "$T/installed-\$device" 2>/dev/null)
    store='{"bundleIdentifier": "me.store", "bundleVersion": "9", "builtByDeveloper": false}'
    demo=""
    shown=\$(cat "$T/shown-\$device" 2>/dev/null); [ "\${shown:--}" = - ] && shown=Demo
    [ -n "\$v" ] && demo="{\"bundleIdentifier\": \"me.demo\", \"bundleVersion\": \"\$v\", \"name\": \"\$shown\", \"builtByDeveloper\": true}, "
    echo "{\"result\": {\"apps\": [\$demo\$store]}}" >"\$out" ;;
  "device info lockState"*)
    # Locked unless unlocked-<udid> says it's in use.
    grep -qx "\$device" "$T/here" 2>/dev/null || exit 1
    required=true; [ -e "$T/unlocked-\$device" ] && required=false
    echo "{\"result\": {\"passcodeRequired\": \$required, \"unlockedSinceBoot\": true}}" >"\$out" ;;
  "device install app"*)
    grep -qx "\$device" "$T/here" 2>/dev/null || { echo "error 4016: unavailable"; exit 1; }
    app=\$(echo "\$args" | grep -oE '[^ ]+\.app')
    python3 -c 'import plistlib, sys; print(plistlib.load(open(sys.argv[1] + "/Info.plist", "rb"))["CFBundleVersion"])' \
      "\$app" >"$T/installed-\$device"
    # The name under its icon: - for the app's own.
    python3 -c 'import plistlib, sys; print(plistlib.load(open(sys.argv[1], "rb")).get("CFBundleDisplayName", "-"))' \
      "\$app/Info.plist" >"$T/shown-\$device"
    echo "\$device" >>"$T/installs" ;;
  *) exit 1 ;;
esac
SH
cat >"$T/bin/xcodebuild" <<'SH'
#!/bin/bash
case "$*" in
  *"-list -json"*) echo '{"project": {"name": "Demo", "schemes": ["Demo", "DemoTests"]}}' ;;
  *-showBuildSettings*) echo '[{"target": "DemoTests", "buildSettings": {"PRODUCT_TYPE": "com.apple.product-type.bundle.unit-test"}},
    {"target": "Demo", "buildSettings": {"PRODUCT_TYPE": "com.apple.product-type.application", "PLATFORM_NAME": "iphoneos",
     "FULL_PRODUCT_NAME": "Demo.app", "PRODUCT_BUNDLE_IDENTIFIER": "me.demo"}}]' ;;
  *" build")
    version=$(printf '%s\n' "$@" | sed -n 's/^CURRENT_PROJECT_VERSION=//p')
    mkdir -p build/Build/Products/Debug-iphoneos/Demo.app
    python3 -c 'import plistlib, sys; plistlib.dump({"CFBundleVersion": sys.argv[1]}, open(sys.argv[2], "wb"))' \
      "${version:-1}" build/Build/Products/Debug-iphoneos/Demo.app/Info.plist
    echo "$PWD" >>"$(dirname "$0")/../builds" ;;
  *) exit 1 ;;
esac
SH
cat >"$T/bin/codesign" <<SH
#!/bin/bash
# A certificate for any bundle (-d --extract-certificates=<prefix>), and signing and verifying that work.
[ -e "$T/unsignable" ] && { echo "no identity found"; exit 1; }
for a in "\$@"; do
  case "\$a" in --extract-certificates=*) echo cert >"\${a#*=}0" ;; --sign) echo "\${*: -1}" >>"$T/signed" ;; esac
done
exit 0
SH
cat >"$T/bin/gh" <<'SH'
#!/bin/bash
case "$*" in *"--head feature "*) echo '[{"state": "OPEN", "number": 3}]' ;; *) echo '[]' ;; esac
SH
cat >"$T/bin/osascript" <<SH
#!/bin/bash
echo "\$2" >>"$T/notes"
SH
chmod +x "$T/bin/"*
export BUGFLOW_HOME="$T/home" BUGFLOW_PATH="$T/bin" GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.com \
    GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.com
fail() { echo "FAIL: $*"; exit 1; }
bugflow() { "$ROOT/bin/bugflow" "$@"; }
installs() { grep -c . "$T/installs" 2>/dev/null || echo 0; }

# An app: a bare origin with main, and its checkout.
git init -q --bare -b main "$T/me/demo.git"
git clone -q "$T/me/demo.git" "$T/demo" 2>/dev/null
cd "$T/demo" || fail "no checkout"
git checkout -qb main
mkdir Demo.xcodeproj && echo x >Demo.xcodeproj/project.pbxproj && echo build/ >.gitignore
git add -A && git commit -qm one && git push -q origin main

# Devices.
bugflow devices add sam "$SAM" kids >/dev/null || fail "devices add"
bugflow devices add dan "$DAN" >/dev/null || fail "devices add dan"
echo "$SAM" >"$T/here"
[[ $(bugflow devices) == *"sam        kids         on the network"* ]] || fail "devices list"
bugflow devices add "Not OK" "$SAM" 2>/dev/null && fail "accepted a bad name"

# The app, its main going to every device: dan has no developer build of it (only another app's App Store copy).
out=$(bugflow apps add "$T/demo" --to all --test true) || fail "apps add: $out"
[[ $out == *"Demo (me/demo): me.demo from scheme Demo; main goes to all"* ]] || fail "apps add said: $out"
[ -d "$T/home/me--demo/checkout" ] || fail "no checkout for the updates"
bugflow apps add "$T/demo" --to nobody 2>/dev/null && fail "accepted an unknown device"
printf '%s\n' "$SAM" "$DAN" >"$T/here"

# sam has Xcode's build and no install on record: it may be testing something, so it's held until released.
echo 1 >"$T/installed-$SAM"
bugflow apps run >/dev/null || fail "apps run"
[ "$(installs)" = 0 ] || fail "installed over a build with no record"
[[ $(bugflow apps) == *"sam        held     no install from here on record"* ]] || fail "no-record status"
bugflow apps release all --app "$T/demo" >/dev/null || fail "first release"
# In use (unlocked): it waits for a pass that finds it locked.
touch "$T/unlocked-$SAM"
bugflow apps run >/dev/null || fail "apps run while unlocked"
[ "$(installs)" = 0 ] || fail "installed on an unlocked device"
[[ $(bugflow apps) == *"sam        waiting  released"*"waiting for it to be locked"* ]] || fail "waiting status: $(bugflow apps)"
bugflow apps status --json | grep -q '"state": "waiting"' || fail "waiting in --json"
rm "$T/unlocked-$SAM"
bugflow apps run >/dev/null || fail "apps run after release"
[ "$(installs)" = 1 ] || fail "released device didn't get main"
[ -e "$T/home/me--demo/waiting-sam" ] && fail "still waiting after the install"
[ -e "$T/installed-$DAN" ] && fail "put the app on a device that didn't have it"
[[ $(bugflow apps) == *"dan        -        no developer build of it"* ]] || fail "dan's status: $(bugflow apps)"
[ -e "$T/notes" ] && grep -qi "dan" "$T/notes" && fail "a notification about dan, who doesn't have the app"
echo "$SAM" >"$T/here"
[ "$(cat "$T/installed-$SAM")" = 1 ] || fail "build number isn't the commit count"
grep -q "me--demo sam main $(git rev-parse HEAD) 1" "$T/home/installs.log" || fail "installs.log"
grep -q "Demo on Sam's device: main at" "$T/notes" || fail "install notification"
bugflow apps run >/dev/null || fail "second apps run"
[ "$(installs)" = 1 ] || fail "installed again with nothing new"

# A branch from a worktree: refused while behind main, then installed, and it holds sam.
git worktree add -q -b feature "$T/wt" 2>/dev/null
cd "$T/demo" && echo two >two && git add two && git commit -qm two && git push -q origin main
cd "$T/wt" || fail "no worktree"
bugflow apps install 2>"$T/err" && fail "installed a branch behind main"
grep -q "1 commits behind origin/main" "$T/err" || fail "behind message: $(cat "$T/err")"
git merge -q --no-edit origin/main && echo f >f && git add f && git commit -qm f && git push -q origin feature 2>/dev/null
bugflow apps install sam >/dev/null || fail "apps install from the worktree"
[ "$(installs)" = 2 ] || fail "worktree install"
grep -q "me--demo sam feature" "$T/home/installs.log" || fail "branch install logged"
bugflow apps install --no-build --wait 0 dan >"$T/out" 2>&1 && fail "installed on dan, who isn't on the network"
grep -q "dan        NOT installed: not answering" "$T/out" || fail "off-network message: $(cat "$T/out")"
cd "$T/demo" && echo three >three && git add three && git commit -qm three && git push -q origin main
bugflow apps run >/dev/null; [ "$(installs)" = 3 ] && fail "replaced the branch build being tested"
[[ $(bugflow apps) == *"sam        held     testing feature (PR #3) since"* ]] || fail "status: $(bugflow apps)"

# Released: the next pass brings sam back to main.
bugflow apps release sam --app "$T/demo" >/dev/null || fail release
bugflow apps run >/dev/null
[ "$(installs)" = 3 ] || fail "released device didn't get main"
grep -q "me--demo sam main $(git -C "$T/demo" rev-parse HEAD)" "$T/home/installs.log" || fail "main after release"
[[ $(bugflow apps) == *"sam        current"* ]] || fail "current after release"

# A name of its own on sam: a copy of the build, signed again, shows it; the build number is the build's.
bugflow apps name pat "Pat" --app "$T/demo" 2>/dev/null && fail "named a device that isn't there"
out=$(bugflow apps name sam "Sam's 360" --app "$T/demo")
[[ $out == *"shown as \"Sam's 360\" from its next install"* ]] || fail "apps name: $out"
[ "$(cat "$T/home/me--demo/display-name-sam")" = "Sam's 360" ] || fail "the name isn't in the app's state"
[[ $(bugflow apps name) == *"Demo on sam: \"Sam's 360\""* ]] || fail "apps name's list: $(bugflow apps name)"
echo five >five && git add five && git commit -qm five && git push -q origin main
bugflow apps run >/dev/null
[ "$(installs)" = 4 ] || fail "no install with a name"
[ "$(cat "$T/shown-$SAM")" = "Sam's 360" ] || fail "sam shows $(cat "$T/shown-$SAM")"
[ "$(cat "$T/installed-$SAM")" = "$(git rev-list --count HEAD)" ] || fail "the renamed copy's build number"
grep -q "/Demo.app$" "$T/signed" || fail "the copy wasn't signed again"
[ "$(python3 -c 'import plistlib, sys; print(plistlib.load(open(sys.argv[1], "rb"))["CFBundleDisplayName"])' \
     "$T/home/me--demo/checkout/build/Build/Products/Debug-iphoneos/Demo.app/Info.plist" 2>/dev/null)" = "" ] ||
  fail "the build itself was renamed"
grep -q "me--demo sam main $(git rev-parse HEAD) $(git rev-list --count HEAD) update" "$T/home/installs.log" ||
  fail "installs.log with a name"
bugflow apps run >/dev/null; [ "$(installs)" = 4 ] || fail "a named device installed again with nothing new"
[[ $(bugflow apps) == *"sam        current  "*"shown as \"Sam's 360\""* ]] || fail "status without the name: $(bugflow apps)"
bugflow apps status --json | grep -q '"shown": "Sam'"'"'s 360"' || fail "--json without the name"
# A copy that can't be signed: the build goes on as it is, with a notification.
touch "$T/unsignable"
echo six >six && git add six && git commit -qm six && git push -q origin main
bugflow apps run >/dev/null
[ "$(installs)" = 5 ] || fail "a name that couldn't be signed stopped the install"
[ "$(cat "$T/shown-$SAM")" = - ] || fail "unsignable: sam shows $(cat "$T/shown-$SAM")"
grep -q "couldn't make the copy that shows as" "$T/notes" || fail "no notification of the unsigned copy"
rm "$T/unsignable"
[[ $(bugflow apps name sam --clear --app "$T/demo") == *"its own name again"* ]] || fail "apps name --clear"
bugflow apps name sam "Sam's 360" --app "$T/demo" >/dev/null
[[ $(bugflow apps) == *"\"Sam's 360\" from its next install"* ]] || fail "a name not yet installed: $(bugflow apps)"
bugflow apps name sam --clear --app "$T/demo" >/dev/null
[[ $(bugflow apps name) == *"No names"* ]] || fail "a name left after --clear"

# Held by hand.
bugflow apps hold sam --app "$T/demo" >/dev/null || fail hold
echo four >four && git add four && git commit -qm four && git push -q origin main
bugflow apps run >/dev/null; [ "$(installs)" = 5 ] || fail "installed on a held device"
[ -z "$(ls "$T/home"/*.lock 2>/dev/null)" ] || fail "lock left behind"
bugflow apps remove "$T/demo" >/dev/null || fail "apps remove"
[ -d "$T/home/me--demo/checkout" ] && fail "checkout left after remove"

# A project in a folder of its own: --dir says which, it builds there, and a change outside it installs nothing.
echo "$SAM" >"$T/here"
mkdir ios && git mv Demo.xcodeproj ios/ && mkdir relay && echo r >relay/r && git add -A && git commit -qm move && git push -q origin main
bugflow apps add "$T/demo" --to sam 2>"$T/err" && fail "found a project that isn't at the top"
grep -q -- "--dir one of: ios" "$T/err" || fail "no folder suggested: $(cat "$T/err")"
bugflow apps add "$T/demo" --to sam --dir ../x 2>/dev/null && fail "accepted a folder outside the repo"
bugflow apps add "$T/demo" --to sam --dir nope 2>/dev/null && fail "accepted a folder that isn't there"
bugflow apps add "$T/demo" --to sam --dir IOS >/dev/null || fail "apps add --dir"
grep -q '"dir": "ios"' "$T/home/me--demo/app.json" || fail "the folder isn't as git spells it"
bugflow apps release sam --app "$T/demo" >/dev/null || fail "release with --dir"
bugflow apps run >/dev/null
[ "$(installs)" = 6 ] || fail "no install from a folder"
[ "$(tail -1 "$T/builds")" = "$(cd "$T/home/me--demo/checkout/ios" && pwd)" ] || fail "built in $(tail -1 "$T/builds")"
echo more >>relay/r && git commit -qam relay && git push -q origin main
bugflow apps run >/dev/null
[ "$(installs)" = 6 ] || fail "a change outside the project's folder installed again"
bugflow apps remove "$T/demo" >/dev/null || fail "apps remove with --dir"
echo "test_apps.sh: ok"
