#!/bin/bash
# Builds bugflow's menubar app as menubar/build/Bugflow.app; --install also copies it to ~/Applications and opens it.
# The app runs this checkout's `bin/bugflow status --json` (the installed launchd job's if this checkout is gone), so
# build it from the checkout you keep.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$root/plugin/.claude-plugin/plugin.json")

swift build -c release --package-path "$here"
bin=$(swift build -c release --package-path "$here" --show-bin-path)

app="$here/build/Bugflow.app"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS"
cp "$bin/BugflowBar" "$app/Contents/MacOS/BugflowBar"
cat >"$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>bugflow.menubar</string>
    <key>CFBundleName</key><string>Bugflow</string>
    <key>CFBundleExecutable</key><string>BugflowBar</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>$version</string>
    <key>CFBundleVersion</key><string>$version</string>
    <key>LSMinimumSystemVersion</key><string>14.0</string>
    <key>LSUIElement</key><true/>
    <key>BugflowBin</key><string>$root/bin/bugflow</string>
</dict>
</plist>
EOF
codesign --force --sign - "$app" >/dev/null
echo "Built $app"

if [ "${1:-}" = "--install" ]; then
    pkill -x BugflowBar 2>/dev/null || true
    mkdir -p "$HOME/Applications"
    rm -rf "$HOME/Applications/Bugflow.app"
    cp -R "$app" "$HOME/Applications/"
    open "$HOME/Applications/Bugflow.app"
    echo "Installed ~/Applications/Bugflow.app"
fi
