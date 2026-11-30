#!/bin/bash
# Builds bugflow's notifier (main.swift) as the app bundle <out>.app: `bugflow install` builds it as
# $BUGFLOW_HOME/Notifier.app, and bin/bugflow and runner/apps.py post through it when it's there (osascript when not).
# Needs the Swift compiler (Xcode or its command line tools).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=${1:?usage: build.sh <out>.app}
version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' \
    "$here/../plugin/.claude-plugin/plugin.json")

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/Notifier.app/Contents/MacOS"
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos13.0" -o "$tmp/Notifier.app/Contents/MacOS/notifier" \
    "$here/main.swift"
cat >"$tmp/Notifier.app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>bugflow.notifier</string>
    <key>CFBundleName</key><string>Bugflow</string>
    <key>CFBundleExecutable</key><string>notifier</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>$version</string>
    <key>CFBundleVersion</key><string>$version</string>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    <key>LSUIElement</key><true/>
</dict>
</plist>
EOF
codesign --force --sign - "$tmp/Notifier.app" >/dev/null 2>&1
rm -rf "$app"
mkdir -p "$(dirname "$app")"
mv "$tmp/Notifier.app" "$app"
# So a click on a notification finds the app to launch, even before it has posted one.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$app"
echo "Built $app"
