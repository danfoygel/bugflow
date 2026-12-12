#!/bin/bash
# Sets up a GitHub Actions runner on this Mac for each private repository named, so bugflow's triage and review jobs
# there run here instead of on GitHub's runners (README's "Running the workflows on your Mac"):
#
#     runner/actions-runner.sh <owner>/<repo> [<owner>/<repo>...]
#
# Run it as yourself, with gh signed in to the repositories' owner: it asks for your password (sudo) for the steps
# that need it. Each step checks what's there first, so running it again (another repository, a lost runner) is safe.
#
# 1. A standard macOS account of its own, ACCOUNT, hidden from the login window, with a random password nobody keeps
#    (nothing logs in as it).
# 2. Your home folder closed to other accounts (chmod 700), so that account can't read your files.
# 3. The latest actions/runner for macOS, checked against the checksum in its release notes, in a folder per
#    repository under that account's home, registered to the repository with the label LABEL.
# 4. A LaunchDaemon per runner that runs it as that account, at boot, without anyone logged in.
# 5. Once the runner shows online, the repository variable BUGFLOW_RUNS_ON=LABEL, which moves its jobs here.
#
# To undo one: sudo launchctl bootout system/<daemon label>, delete its plist in /Library/LaunchDaemons, remove the
# runner in the repository's Settings › Actions › Runners and `gh variable delete BUGFLOW_RUNS_ON -R <repo>`.
set -euo pipefail

ACCOUNT=${BUGFLOW_RUNNER_ACCOUNT:-bugflow-runner}
LABEL=${BUGFLOW_RUNNER_LABEL:-bugflow}
HOME_DIR=/Users/$ACCOUNT
# What the jobs need on PATH: gh (Homebrew), jq, git and python3 (the Mac's own).
JOB_PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

die() { echo "actions-runner: $*" >&2; exit 1; }

[ $# -gt 0 ] || die "usage: $0 <owner>/<repo> [<owner>/<repo>...]"
[ "$(uname -s)" = Darwin ] || die "macOS only"
[ "$(id -u)" != 0 ] || die "run it as yourself, not with sudo: it uses your gh sign-in"
for tool in gh jq git /usr/bin/python3; do
  command -v "$tool" >/dev/null || die "$tool isn't installed"
done
for repo in "$@"; do
  case $repo in */*) ;; *) die "$repo: expected <owner>/<repo>" ;; esac
  private=$(gh api "repos/$repo" --jq .private) || die "can't read $repo with gh"
  # bugflow's workflows ignore the variable in a public repository, and a runner there would take anyone's events.
  [ "$private" = true ] || die "$repo is public: its Actions minutes are free, and a runner on this Mac would run jobs anyone can start"
done

# 1. The account.
if ! id "$ACCOUNT" >/dev/null 2>&1; then
  echo "Creating the macOS account $ACCOUNT (standard, hidden)…"
  password=$(openssl rand -base64 24)
  sudo sysadminctl -addUser "$ACCOUNT" -fullName "bugflow runner" -home "$HOME_DIR" -shell /bin/zsh \
    -password "$password" >/dev/null 2>&1 || true
  unset password
  id "$ACCOUNT" >/dev/null 2>&1 || die "couldn't create the account $ACCOUNT"
  sudo dscl . -create "/Users/$ACCOUNT" IsHidden 1
fi
if [ ! -d "$HOME_DIR" ]; then
  sudo createhomedir -c -u "$ACCOUNT" >/dev/null
fi
[ -d "$HOME_DIR" ] || die "$ACCOUNT has no home folder at $HOME_DIR"
if dseditgroup -o checkmember -m "$ACCOUNT" admin >/dev/null 2>&1; then
  die "$ACCOUNT is an admin: the runner needs a standard account"
fi
as_runner() { sudo -u "$ACCOUNT" -H env HOME="$HOME_DIR" PATH="$JOB_PATH" "$@"; }

# 2. Your home folder.
mode=$(stat -f %Lp "$HOME")
if [ "$mode" != 700 ]; then
  echo "Closing $HOME to other accounts (was $mode, now 700)…"
  chmod 700 "$HOME"
fi

# 3. The runner package, verified.
release=$(gh api repos/actions/runner/releases/latest)
version=$(jq -r .tag_name <<<"$release")
version=${version#v}
package=actions-runner-osx-arm64-$version.tar.gz
[ "$(uname -m)" = arm64 ] || package=actions-runner-osx-x64-$version.tar.gz
arch=${package#actions-runner-}
arch=${arch%-"$version".tar.gz}
sha=$(jq -r .body <<<"$release" | sed -n "s/.*<!-- BEGIN SHA $arch -->\([0-9a-f]\{64\}\)<!-- END SHA $arch -->.*/\1/p" | head -1)
[ -n "$sha" ] || die "no checksum for $package in the runner's release notes"
# In /tmp, not your own temp folder, which other accounts can't enter.
download=$(mktemp -d /tmp/bugflow-runner.XXXXXX)
trap 'rm -rf "$download"' EXIT
echo "Downloading actions/runner $version ($arch)…"
curl -fsSL -o "$download/$package" "https://github.com/actions/runner/releases/download/v$version/$package"
[ "$(shasum -a 256 "$download/$package" | cut -d' ' -f1)" = "$sha" ] || die "$package doesn't match its checksum"
chmod 755 "$download"
chmod 644 "$download/$package"

host=$(scutil --get LocalHostName 2>/dev/null || hostname -s)
for repo in "$@"; do
  slug=${repo//\//-}
  dir=$HOME_DIR/runners/$slug
  daemon=com.github.actions-runner.$slug
  plist=/Library/LaunchDaemons/$daemon.plist

  if ! sudo test -f "$dir/.runner"; then
    echo "Registering a runner for $repo in $dir…"
    as_runner mkdir -p "$dir"
    as_runner tar xzf "$download/$package" -C "$dir"
    token=$(gh api -X POST "repos/$repo/actions/runners/registration-token" --jq .token)
    # shellcheck disable=SC2016  # $0 and $@ are the inner shell's
    as_runner /bin/bash -c 'cd "$0" && exec ./config.sh "$@"' "$dir" --unattended --replace \
      --url "https://github.com/$repo" --token "$token" --name "$host-$slug" --labels "$LABEL" --work _work >/dev/null
    unset token
  else
    echo "$repo already has a runner in $dir."
  fi

  # 4. The LaunchDaemon: run.sh restarts the runner after its own updates; launchd restarts run.sh.
  tmp=$(mktemp)
  cat > "$tmp" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$daemon</string>
  <key>UserName</key><string>$ACCOUNT</string>
  <key>ProgramArguments</key><array><string>$dir/run.sh</string></array>
  <key>WorkingDirectory</key><string>$dir</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HOME</key><string>$HOME_DIR</string>
    <key>PATH</key><string>$JOB_PATH</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>$dir/_diag/launchd.log</string>
  <key>StandardErrorPath</key><string>$dir/_diag/launchd.log</string>
</dict>
</plist>
EOF
  if ! sudo cmp -s "$tmp" "$plist" 2>/dev/null; then
    echo "Installing the LaunchDaemon $daemon…"
    sudo launchctl bootout "system/$daemon" 2>/dev/null || true
    sudo install -m 644 -o root -g wheel "$tmp" "$plist"
    sudo launchctl bootstrap system "$plist"
  elif ! sudo launchctl print "system/$daemon" >/dev/null 2>&1; then
    sudo launchctl bootstrap system "$plist"
  fi
  rm -f "$tmp"

  # 5. Online? Then move the repository's jobs here.
  name=$host-$slug
  status=""
  for _ in $(seq 1 30); do
    status=$(gh api "repos/$repo/actions/runners" --jq ".runners[] | select(.name == \"$name\") | .status" 2>/dev/null || true)
    [ "$status" = online ] && break
    sleep 2
  done
  if [ "$status" = online ]; then
    gh variable set BUGFLOW_RUNS_ON --body "$LABEL" -R "$repo"
    echo "$repo: runner $name is online; BUGFLOW_RUNS_ON=$LABEL."
  else
    echo "$repo: runner $name isn't online yet (${status:-not listed}): see $dir/_diag/. BUGFLOW_RUNS_ON not set." >&2
  fi
done
