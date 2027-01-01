"""bugflow's app installs: development builds of the owner's iOS apps on the family's devices (and of their Mac apps on
this Mac, and their Android apps on Android devices), installed by hand from a worktree, and from main by themselves, the
way the App Store updates an app.
bin/bugflow calls it.

  apps.py devices [list]                      the devices, and which are on the network now; paired ones not listed
  apps.py devices add <name> <udid> [groups]  groups: comma-separated (kids,family). An Android device's udid is
                                              adb:<its serial number>
  apps.py devices remove <name>
  apps.py apps [status] [--json [--contains <commit>…]]
                                              each app and where each of its devices stands (fetches; installs nothing);
                                              --json: as data, with each app's installs, from the last fetch; with
                                              --contains, each device also says which of those commits its build has
  apps.py apps add <checkout> [--to <devices>] [--dir <folder>] [--scheme <s>] [--mac <scheme>]
                [--android <folder>] [--server <folder>] [--test <command>]
                                              register an app; with --to its main goes to those devices by itself
                                              (names, groups or `all`; `--to ""` turns that off). With --mac, the
                                              repo's Mac app (that scheme) goes on this Mac too, as the device `mac`
                                              (`--mac ""` turns that off). With --android, the repo's Android app
                                              (the Gradle project in that folder) goes on those of the devices that
                                              are Android ones (`--android ""` turns that off). With --server, the
                                              repo's server (the npm package in that folder) is deployed when main
                                              changes it (`--server ""` turns that off). --dir: the folder
                                              its Xcode project is in, when that isn't the top of the repo. Again to change it
  apps.py apps remove <checkout>
  apps.py apps install [<devices>…] [--launch] [--wait <min>] [--no-build]
                                              from an app's checkout or worktree: this branch's build, on the app's
                                              devices if none are named
  apps.py apps compile <directory>            in a checkout or worktree of an app: whether every build the updates make
                                              of it compiles (unsigned; installs nothing), for the fixer
  apps.py apps hold|release <device>… [--app <checkout>]
                                              keep the updates off a device, or give it back (the app of the current
                                              directory, or every app)
  apps.py apps release <device>… --install [--app <checkout>]
                                              override the hold: give it back and put main on it now (the updates'
                                              build of it, built first if need be), whatever build it has
  apps.py apps name [<device> "<name>" | <device> --clear] [--app <checkout>]
                                              the name an app shows under its icon on one device, from its next
                                              install (a copy of the build, signed again); with no device, every one
  apps.py apps run [--dry-run] [--wake]       one pass of the updates; --wake: bugflow's launchd job bugflow.apps,
                                              started every minute, which goes ahead a minute after a pass that built
                                              or installed and five after one that didn't (apps.next); skipped
                                              while apps.paused is there (`bugflow pause installs`)

The updates: for each app with devices, its own checkout ($BUGFLOW_HOME/<owner>--<name>/checkout) follows origin's
default branch; each new commit is built once, after the app's --test command passes, and installed on each of its
devices that's behind whenever devicectl sees it on the network and locked, if a developer build of the app is on it
already: a device without it, or with the App Store's copy, is left alone. One that's unlocked (someone may be using
the app) waits for a pass that finds it locked: `apps status` says "waiting for it to be locked". One that can't
say which build it has (a phone restarted and still locked can't be asked anything until it's unlocked once) shows
as "unanswered", with why, and apps.log says so when it starts; one whose connection is still coming up when asked
(after a while asleep, say) is asked a few times, then left to the next pass, not shown as unanswered. The app isn't
launched. A device whose last install
came from a branch is held while that branch is being tested: until the branch is in main, its PR closes or the
branch is gone, or `release`. So is a build with uncommitted changes (until `release` or the next install), a
device with no install from here at all (until its first `release`: it may be testing a build from elsewhere), and
one with a build the install log doesn't know: builds from here number CFBundleVersion by commit count, and Xcode's
own stay at the project's (usually 1); a build of main from here isn't one of those, logged or not (an install
devicectl gave up on can land anyway). Notifies at each install, and
once a day about a device held, or behind and unseen, for 3 days.

This Mac, for an app with --mac, is the device `mac` (never one of `all`): the copy in /Applications (or
~/Applications) is replaced while none of its windows is on screen (a menubar app's popover is one), or the Mac is
locked, and opened again if it was running. It has its own build (build/mac in the checkout) and its own failure
marks, so a commit whose Mac app doesn't build still reaches the devices, and the other way round.

An Android device (adb:<serial>), for an app with --android, is one of its devices like any other, reached with adb over
USB or wireless debugging, through the shared adb server or DeviceSquad's own (adb_servers()). Only a debuggable build is replaced, and only while the screen is off or locked. The build
number (versionCode for an iOS app's CFBundleVersion) can't be the commit count: Android Studio's installs refuse an
older versionCode, so they could never replace a build from here (whose own installs allow it: adb install -d). The build's versionName ends in +bugflow.<count> instead.
It has its own build and failure marks, as the Mac app does.

An app's server (--server <folder>: an npm package with a `deploy` script, a Cloudflare Worker say) is deployed by the
same passes, before the app's own builds, so a phone doesn't get an app ahead of its server: `npm ci`, its tests, then
`npm run deploy`, in the updates' checkout, when the folder on main isn't what was last deployed from here. One that
fails is tried again hourly, and doesn't keep the app from the devices. In `hold` and `release` it's `server`.

State in $BUGFLOW_HOME (default ~/.claude/bugflow): devices (private: never in a repo), installs.log (every install
from here: time, app, device, branch, commit, build number, and `update` or `hand`), apps.log (the updates' events),
apps.paused (`bugflow pause installs`, or the menubar app's Pause installs: when it was paused), and per app
<owner>--<name>/ with app.json, checkout/, hold-<device>, release-<device>, waiting-<device>, unanswered-<device>,
server-deployed and server-failed (update_server()), hold-server,
display-name-<device> (`apps name`: private, like the devices), installed-name-<device> (the name its last install
from here shows), built, build.log, main-builds (each build of main: build number and commit) and tried-<device> (the
installs devicectl gave up on since the device's last install, as their installs.log lines would have been, until the
device shows a build none of them is).
Python 3.9, no packages; macOS's xcrun devicectl, xcodebuild and xcodegen, `gh` for a branch's PR, and for Android
adb, an Android SDK and a JDK.
"""
import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugflow  # noqa: E402  (unpin_packages: the fixer's worktree updates packages the same way)

HOME = os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")
DAYS = 3           # held, or behind and unseen, this long: a reminder a day
WAIT_LOCK = 900    # an install waits this long for another to finish
RECENT = 1800      # seen this recently, a device waiting to be locked shows as waiting (a pass every 1-5 min)
EMPTY_GAP = 1800   # empty devicectl answers further apart than this (passes: 1-5 min) aren't one run: inventory()
WAKE_BUSY = 60     # the next `apps run --wake` goes ahead this long after a pass that built or installed,
WAKE_IDLE = 300    # and this long after one that didn't
NAME = re.compile(r"^[a-z][a-z0-9-]*$")
NOT_ANSWERING = "not answering: wake it, same Wi-Fi, or a cable"
DROPPED = "connection dropped"
MAC = "mac"            # this Mac, as a device: in `apps` commands, installs.log and the state files
MAC_UDID = "this-mac"
MAC_KNOWN = {MAC_UDID: ("This Mac", True)}   # paired()'s answer for it
ANDROID = "android"    # an Android app's `platform`, and its marks' and logs' prefix
DEVICESQUAD_ADB = 5039   # the port of DeviceSquad's own adb server: adb_servers()
ADB = "adb:"           # an Android device's udid: this, then its serial number
SERVER = "server"      # an app's server, in `apps hold` and `release`, and its marks' and log's prefix
ASK_PAUSES = (5, 15)   # a device that didn't answer (NOT_ANSWERING, DROPPED) is asked again after these: install_due()


class Failure(Exception):
    """Something the owner has to sort out: printed, exit 1."""


class NoProject(Failure):
    """No Xcode project where one was looked for."""


# ------------------------------------------------------------------------------------------------------------ shell

def run(cmd, cwd=None, timeout=600, env=None):
    """(exit status, stdout and stderr). env: the whole environment, when not this one's."""
    try:
        done = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL, env=env)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out"
    return done.returncode, done.stdout


def git(checkout, *args):
    code, out = run(["git", "-C", checkout, *args], timeout=120)
    return code, out.strip()


def sleep(seconds):
    time.sleep(seconds)


def now():
    return time.time()


def stamp(at=None):
    return datetime.fromtimestamp(now() if at is None else at).strftime("%Y-%m-%d %H:%M:%S")


def event(text):
    os.makedirs(HOME, exist_ok=True)
    with open(os.path.join(HOME, "apps.log"), "a") as f:
        f.write(f"{stamp()} {text}\n")


def notify(text, target=None):
    """A macOS notification, and the event log. Through bugflow's notifier ($BUGFLOW_HOME/Notifier.app, which
    `bugflow install` builds) when it's there, so a click opens target (a file or URL; apps.log when none);
    osascript's otherwise, or when the notifier fails (a click on that opens Script Editor). Quiet when the owner
    turned the notifier's notifications off (its exit 3)."""
    event(text)
    notifier = os.path.join(HOME, "Notifier.app", "Contents", "MacOS", "notifier")
    if os.access(notifier, os.X_OK):
        code, _ = run([notifier, text, target or os.path.join(HOME, "apps.log")], timeout=90)
        if code in (0, 3):
            return
    script = 'display notification "{}" with title "bugflow"'.format(text.replace("\\", "").replace('"', "'"))
    run(["osascript", "-e", script], timeout=20)


def notify_once(key, text, target=None):
    """notify, once per key (a key with today's date in it: once a day)."""
    path = os.path.join(HOME, "apps.notified")
    keys = read_lines(path)
    if key in keys:
        return
    write_lines(path, (keys + [key])[-300:])
    notify(text, target)


def read_lines(path):
    try:
        with open(path) as f:
            return [line.rstrip("\n") for line in f]
    except FileNotFoundError:
        return []


def write_lines(path, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        f.write("".join(line + "\n" for line in lines))
    os.replace(path + ".tmp", path)


def read_file(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


def title(name):
    return name[:1].upper() + name[1:]


def device_of(name):
    return "this Mac" if name == MAC else f"{title(name)}'s device"


class Lock:
    """A directory lock with its holder's pid; a dead holder's lock is taken over."""

    def __init__(self, path, what):
        self.path, self.what, self.held = path, what, False

    def acquire(self, wait=0, say=print):
        waited = 0
        while True:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                os.mkdir(self.path)
                break
            except FileExistsError:
                holder = read_file(os.path.join(self.path, "pid"))
                if holder and holder.isdigit() and not alive(int(holder)):
                    shutil.rmtree(self.path, ignore_errors=True)
                    continue
                if waited >= wait:
                    return False
                if waited == 0:
                    say(f"Waiting for another install ({read_file(os.path.join(self.path, 'what')) or 'starting'})…")
                sleep(5)
                waited += 5
        with open(os.path.join(self.path, "pid"), "w") as f:
            f.write(str(os.getpid()))
        with open(os.path.join(self.path, "what"), "w") as f:
            f.write(f"{self.what} at {datetime.now().strftime('%H:%M')}")
        self.held = True
        return True

    def release(self):
        if self.held:
            shutil.rmtree(self.path, ignore_errors=True)
            self.held = False


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


# ---------------------------------------------------------------------------------------------------------- devices

def devices():
    """[(name, udid, [groups])] from $BUGFLOW_HOME/devices: a line per device, `name udid groups`."""
    found = []
    for line in read_lines(os.path.join(HOME, "devices")):
        parts = line.split("#")[0].split()
        if len(parts) >= 2:
            groups = [g for g in (parts[2].split(",") if len(parts) > 2 else []) if g]
            found.append((parts[0], parts[1], groups))
    return found


def expand(specs):
    """Device names, groups or `all` → [(name, udid)], each once, in the devices file's order; `mac`, which has to be
    named, last."""
    every = devices()
    wanted = set()
    for spec in specs:
        for part in [p for p in spec.split(",") if p]:
            if part == MAC:
                wanted.add(MAC)
                continue
            hits = [d[0] for d in every if part in ("all", d[0]) or part in d[2]]
            if not hits:
                names = " ".join(d[0] for d in every) or "none: bugflow devices add <name> <udid>"
                raise Failure(f'no device or group "{part}" (devices: {names})')
            wanted.update(hits)
    return [(d[0], d[1]) for d in every if d[0] in wanted] + ([(MAC, MAC_UDID)] if MAC in wanted else [])


def devicectl_json(args, timeout):
    """devicectl with --json-output: (exit status, output, the JSON or None)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "out.json")
        code, out = run(["xcrun", "devicectl", *args, "--json-output", path], timeout=timeout)
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = None
    return code, out, data


def tunnels(timeout=60):
    """{udid: (name, devicectl's tunnelState)} for the physical devices devicectl knows; None if it can't say."""
    code, _, data = devicectl_json(["list", "devices"], timeout)
    if code != 0 or not data:
        return None
    found = {}
    for d in data.get("result", {}).get("devices", []):
        hardware = d.get("hardwareProperties", {})
        if hardware.get("reality") == "simulated" or not hardware.get("udid"):
            continue
        found[hardware["udid"]] = (d.get("deviceProperties", {}).get("name", "?"),
                                   d.get("connectionProperties", {}).get("tunnelState"))
    return found


def paired(connecting=False, timeout=60):
    """{udid: (name, on the network or a cable now)} for the physical devices devicectl knows; None if it can't say.
    connecting: a tunnel still coming up counts too, as it does whenever a device is asked something after a while
    (DeviceSquad's menu, say). Only for the menubar's Install now (status_json()): the updates wait for it to be up,
    so a phone that's never more than connecting doesn't count as seen, or get asked things, pass after pass."""
    found = tunnels(timeout)
    if found is None:
        return None
    known = {udid: (name, state in ("connected", "disconnected") or connecting and state == "connecting")
             for udid, (name, state) in found.items()}
    if any(is_adb(udid) for _, udid, _ in devices()):
        known.update(adb_paired())
    return known


def coming_up(udid):
    """Whether devicectl says a device's tunnel is still coming up (it's on the network, not answering yet)."""
    if is_adb(udid):
        return False
    return ((tunnels(timeout=30) or {}).get(udid) or ("", None))[1] == "connecting"


def developer_apps(data):
    """{bundle ID: CFBundleVersion} of the developer builds in `devicectl device info apps` JSON. An App Store or
    TestFlight copy isn't one: the updates never replace it."""
    return {a["bundleIdentifier"]: str(a.get("bundleVersion", "?"))
            for a in data.get("result", {}).get("apps", [])
            if a.get("bundleIdentifier") and a.get("builtByDeveloper", True) is not False}


class Apps(dict):
    """developer_apps()'s {bundle ID: CFBundleVersion}, with `names`: {bundle ID: the name under its icon}."""
    names = {}


def developer_names(data):
    """{bundle ID: the name devicectl says it shows under its icon} of the developer builds in `devicectl device info
    apps` JSON (an `apps name` copy shows that name, any other build its own). devicectl's `name` is the build's
    CFBundleDisplayName, as bundle_name() takes it: a renamed copy whose CFBundleName is "Demo" and CFBundleDisplayName
    "Sam's 360" reported "Sam's 360" on a real phone. Its fallback to CFBundleName with no display name is unchecked."""
    return {a["bundleIdentifier"]: a["name"] for a in data.get("result", {}).get("apps", [])
            if a.get("bundleIdentifier") and a.get("name") and a.get("builtByDeveloper", True) is not False}


def installed_version(udid, bundle_id):
    """(version, devicectl's output): the CFBundleVersion of the app's developer build on a device, "none" when there
    isn't one (not installed, or only from the App Store), None when the device doesn't answer (the output says why:
    reason())."""
    if is_adb(udid):
        return android_version(udid, bundle_id)
    code, out, data = devicectl_json(["device", "info", "apps", "--device", udid, "--bundle-id", bundle_id,
                                      "--timeout", "60"], 120)
    if code != 0 or not data:
        return None, out
    return developer_apps(data).get(bundle_id, "none"), out


def device_apps(udid):
    """Every developer build on a device, {bundle ID: CFBundleVersion} with their names (Apps), in one call; None when
    it doesn't answer. On an Android device, only the registered apps' are looked for."""
    if is_adb(udid):
        found = Apps()
        for app in all_apps():
            if app.get("android"):
                version, _ = android_version(udid, app["android"]["bundle_id"])
                if version is None:
                    return None
                if version != "none":
                    found[app["android"]["bundle_id"]] = version
        return found
    code, _, data = devicectl_json(["device", "info", "apps", "--device", udid, "--timeout", "60"], 120)
    if code != 0 or not data:
        return None
    found = Apps(developer_apps(data))
    found.names = developer_names(data)
    return found


def locked(udid):
    """Whether a device is locked now (its passcode is needed to use it), so an install can't interrupt whoever's using
    it: True, False, or None when it doesn't answer. A device with no passcode never says it's locked."""
    if is_adb(udid):
        return android_free(udid)
    code, _, data = devicectl_json(["device", "info", "lockState", "--device", udid, "--timeout", "60"], 120)
    if code != 0 or not data:
        return None
    found = data.get("result", {}).get("passcodeRequired")
    return found if isinstance(found, bool) else None


def inventory(targets, here, dry, max_age=3600):
    """What's on each device, as last seen: {name: {"at": seconds, "apps": {bundle ID: version}, "names": {bundle ID:
    the name under its icon}}}, from
    $BUGFLOW_HOME/devices.apps; unless dry, asked again first of each target in `here` (names) whose entry is older
    than max_age, so a pass doesn't wake every phone every few minutes. An install asks the device itself again
    anyway (install_due), so an hour-old answer never decides one.

    devicectl sometimes answers a phone on Wi-Fi with no apps at all, and says it succeeded. An empty answer that
    contradicts what's known (the last look found some, or an install from here came after it) doesn't count until
    the device has answered empty, pass after pass, for max_age: until then the last look stands, still old, so the
    next pass asks again (`empty_since`: the first empty answer of the run, `empty_last`: the latest). A gap of more
    than EMPTY_GAP between empty answers (the phone away, or a real answer in between) starts the run over, so two
    flakes hours apart don't add up. A device really emptied of developer builds reads so an hour late."""
    path = os.path.join(HOME, "devices.apps")
    try:
        with open(path) as f:
            found = json.load(f)
    except (OSError, ValueError):
        found = {}
    if dry:
        return found
    for name, udid in targets:
        last = found.get(name, {})
        if name in here and now() - last.get("at", 0) >= max_age:
            apps = device_apps(udid)
            if apps is None:
                continue
            installed = last_install_at(name)
            if not apps and (last.get("apps") or installed is not None and installed >= int(last.get("at", 0))):
                since = last.get("empty_since", now())
                if now() - last.get("empty_last", 0) > EMPTY_GAP:
                    since = now()
                if now() - since < max_age:
                    found[name] = dict(last, empty_since=since, empty_last=now())
                    continue
            found[name] = {"at": now(), "apps": apps}
            if getattr(apps, "names", None):
                found[name]["names"] = apps.names
    os.makedirs(HOME, exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(found, f)
    os.replace(path + ".tmp", path)
    return found


def reason(out):
    """Why a devicectl (or adb) run failed, in a few words."""
    if re.search(r"\bINSTALL_(PARSE_)?FAILED_UPDATE_INCOMPATIBLE", out):
        return ("signed with another key (built on another Mac?): Android won't replace it, and removing it loses its "
                "data")
    found = re.search(r"\bINSTALL_(PARSE_)?FAILED_\w+", out)
    if found:
        return found.group(0)
    if re.search(r"device (still )?(unauthorized|authorizing)", out):
        return "it hasn't allowed this Mac's USB debugging: allow it on its screen"
    if re.search(r"device offline|no devices/emulators found|device '.*' not found", out):
        return NOT_ANSWERING
    if (re.search(r"12040|developer disk image could not be mounted", out, re.I)
            and re.search(r"locked|10003", out, re.I)):
        # Mounted from Xcode's copy on the device's first use after a restart, and only while it's unlocked; it stays
        # until the next restart. Locked till then, the device answers nothing: its error is the mount's, failed
        # because it's locked. Other disk-image errors (a tunnel dropped mid-mount) are "connection dropped" below.
        return "its developer disk image isn't mounted (restarted?), which needs it unlocked: unlock it once on Wi-Fi"
    if re.search(r"locked|10003", out, re.I):
        return "locked: unlock it"
    if refused(out):
        # The device answered and said no: its own words, not "not answering" for a profile that "was not found".
        lines = [line.strip() for line in out.splitlines() if refused(line)]
        return (lines[0] if lines else out.strip().splitlines()[-1])[:120]
    if re.search(r"4016|unavailable|not (be )?found|no device|timed out|timeout", out, re.I):
        return NOT_ANSWERING
    # A phone on the network whose tunnel is up can still drop each connection as it opens (CoreDeviceError 4000,
    # "The device disconnected immediately after connecting"): it's reachable, so not "not answering".
    if re.search(r"reset by peer|interrupted|NWError|disk image|tunnel|disconnected immediately", out, re.I):
        return DROPPED
    lines = [line for line in out.splitlines() if re.search(r"error|failed", line, re.I)]
    return (lines[0] if lines else out.strip().splitlines()[-1] if out.strip() else "failed")[:120]


def refused(out):
    """Whether devicectl's output is the device refusing what it was sent: iOS's installer errors (0xe80080..) and its
    signature and profile complaints, whatever else they say ("…profile for this executable was not found" isn't a
    device that wasn't found). Never when the connection itself failed: that's reaching the device, asked again."""
    return bool(re.search(r"0xe80080[0-9a-f]{2}|ApplicationVerificationFailed|signature (is )?invalid|invalid (code )?"
                          r"signature|provisioning profile", out, re.I)
                and not re.search(r"error (4000|4016)\b|unavailable|no device|timed out|timeout|reset by peer|"
                                  r"NWError|tunnel|disconnected|could not be established", out, re.I))


def unreachable(why):
    """Whether reason()'s why is about reaching the device (not answering, dropped, locked, its disk image), not
    about what was sent to it."""
    return why in (NOT_ANSWERING, DROPPED) or why.startswith("locked") or "disk image" in why


def attempt(args, deadline, give_up=None):
    """devicectl until it works or the deadline passes, or at once when give_up(output) says another try won't do:
    (worked, output)."""
    pause = 5
    while True:
        code, out = run(["xcrun", "devicectl", *args, "--timeout", "120"], timeout=240)
        if code == 0:
            return True, out
        if now() >= deadline or (give_up and give_up(out)):
            return False, out
        sleep(pause)
        pause = min(pause * 2, 30)


# ----------------------------------------------------------------------------------------------------- Android devices

def is_adb(udid):
    return udid.startswith(ADB)


def sdk_folder():
    """The Android SDK: $ANDROID_HOME, Android Studio's, or Homebrew's android-commandlinetools. None without one."""
    places = [os.environ.get("ANDROID_HOME"), os.path.expanduser("~/Library/Android/sdk"),
              "/opt/homebrew/share/android-commandlinetools", "/usr/local/share/android-commandlinetools"]
    return next((p for p in places if p and os.path.isdir(os.path.join(p, "platforms"))), None)


def java_folder():
    """A JDK for Gradle: $JAVA_HOME, Homebrew's openjdk@17 or 21 (which /usr/libexec/java_home doesn't list), or
    Android Studio's own. None without one."""
    places = [os.environ.get("JAVA_HOME")] + [f"{brew}/opt/openjdk@{version}" for version in (17, 21)
                                              for brew in ("/opt/homebrew", "/usr/local")] \
        + ["/Applications/Android Studio.app/Contents/jbr/Contents/Home"]
    return next((p for p in places if p and os.access(os.path.join(p, "bin", "java"), os.X_OK)), None)


def adb(*args, timeout=60):
    """(exit status, output) of adb: the one on the PATH, else the SDK's."""
    found = shutil.which("adb") or os.path.join(sdk_folder() or "", "platform-tools", "adb")
    return run([found, *args], timeout=timeout)


def adb_server_version(port):
    """The version of the adb server on a port of this Mac, asked without adb, which could start or replace it. None
    with no adb server there."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as server:
            server.sendall(b"000chost:version")
            answer = b""
            while len(answer) < 12:
                more = server.recv(64)
                if not more:
                    break
                answer += more
    except OSError:
        return None
    match = re.fullmatch(rb"OKAY0004([0-9a-fA-F]{4})", answer)
    return int(match.group(1), 16) if match else None


def adb_servers():
    """What picks each adb server to look for devices on: the shared one, and DeviceSquad's own while that's running.
    macOS lets a server onto the local network only if the app that started it has permission: the shared one may say
    "No route to host" for a phone on the Wi-Fi that DeviceSquad's reaches. Only looked for, never started or replaced,
    since one from here wouldn't have that permission either: adb kills a server of another version, so that one is
    left alone, and with -H it doesn't start one where there's none (DeviceSquad quit since)."""
    theirs = adb_server_version(DEVICESQUAD_ADB)
    if theirs is None:
        return [()]
    code, out = adb("version", timeout=20)
    ours = re.search(r"Android Debug Bridge version \d+\.\d+\.(\d+)", out) if code == 0 else None
    if not ours or int(ours.group(1)) != theirs:
        return [()]
    return [(), ("-H", "127.0.0.1", "-P", str(DEVICESQUAD_ADB))]


def adb_devices():
    """{serial number: (the name adb reaches it by, its state, its model, what picks its adb server)}: a USB device's
    name is its serial number, one on wireless debugging's is adb-<serial>-<random>._adb-tls-connect._tcp, or
    <host>:<port> after an `adb connect` (DeviceSquad's way), when the device is asked for its serial number. With more
    than one, the one that's ready, USB first, then the shared server's."""
    found, listed = {}, {udid for _, udid, _ in devices()}
    for server in adb_servers():
        code, out = adb(*server, "devices", "-l", timeout=20)
        for line in out.splitlines() if code == 0 else []:
            match = re.match(r"(\S+)\s+(device|offline|unauthorized|authorizing|connecting)\b(.*)$", line)
            if not match:
                continue
            name, state, rest = match.groups()
            wireless = re.match(r"adb-(.+)-[^-]+\._adb-tls-connect\._tcp", name)
            address = re.search(r":\d+$", name)
            serial = wireless.group(1) if wireless else name
            if address and state == "device" and ADB + name not in listed:   # listed by its address: that's its name
                said, answer = adb(*server, "-s", name, "shell", "getprop", "ro.serialno", timeout=10)
                if said == 0 and re.fullmatch(r"[\w.-]+", answer.strip()):
                    serial = answer.strip()
            model = re.search(r"\bmodel:(\S+)", rest)
            rank = (state == "device", not (wireless or address), not server)
            if serial not in found or rank > found[serial][0]:
                shown = " ".join(model.group(1).replace("_", " ").split()) if model else "Android device"
                found[serial] = (rank, name, state, shown, server)
    return {serial: found[serial][1:] for serial in found}


def adb_paired():
    """paired()'s answer for the Android devices adb knows."""
    return {ADB + serial: (model, state == "device") for serial, (_, state, model, _) in adb_devices().items()}


def on_android(udid, *args, timeout=60):
    """(exit status, output) of an adb command on one device."""
    serial = udid[len(ADB):]
    name, _, _, server = adb_devices().get(serial, (serial, None, None, ()))
    return adb(*server, "-s", name, *args, timeout=timeout)


VERSION_MARK = "+bugflow."   # in a build's versionName, before its build number: android_build()


def android_version(udid, bundle_id):
    """installed_version() for an Android device: the build number in its versionName, "code-<versionCode>" for a
    debuggable build from elsewhere (Android Studio's, `gradlew installDebug`'s), "none" with no debuggable one."""
    code, out = on_android(udid, "shell", "dumpsys", "package", bundle_id)
    if code != 0:
        return None, out
    # Its own section: the output also names it under activities, permissions and, after a Play update, "Hidden system
    # packages".
    section = re.search(r"^Packages:\n  Package \[" + re.escape(bundle_id) + r"\].*?(?=^\S|^  Package \[|\Z)",
                        out.replace("\r", ""), re.M | re.S)
    if not section:
        return ("none" if f"Unable to find package: {bundle_id}" in out else None), out
    text = section.group(0)
    # Uninstalled for this user but kept, or built for release: not one the updates replace.
    if re.search(r"^\s+User 0:.*\binstalled=false", text, re.M) or not re.search(r"^\s+(pkgF|f)lags=\[.*\bDEBUGGABLE\b",
                                                                                text, re.M):
        return "none", out
    name = re.search(r"^\s+versionName=(.*)$", text, re.M)
    mark_ = re.search(re.escape(VERSION_MARK) + r"(\d+)$", name.group(1).strip()) if name else None
    number = re.search(r"\bversionCode=(\d+)", text)
    return mark_.group(1) if mark_ else f"code-{number.group(1) if number else '?'}", out


def android_free(udid):
    """locked() for an Android device: whether its screen is off, or its lock screen is showing."""
    code, out = on_android(udid, "shell", "dumpsys power; dumpsys window policy")
    awake = re.search(r"^\s*mWakefulness=(\w+)", out, re.M)
    if code != 0 or not awake:
        return None
    if awake.group(1) in ("Asleep", "Dozing"):
        return True
    showing = re.search(r"^\s*showing=(true|false)", out, re.M)
    return showing.group(1) == "true" if showing else None


def adb_attempt(udid, args, deadline):
    """attempt() for an Android device: adb until it works or the deadline passes, or at once when Android refuses what
    it was sent (INSTALL_FAILED_…)."""
    pause = 5
    while True:
        code, out = on_android(udid, *args, timeout=240)
        if code == 0:
            return True, out
        if now() >= deadline or "INSTALL_" in out:
            return False, out
        sleep(pause)
        pause = min(pause * 2, 30)


def cmd_devices(args):
    if args.action == "add":
        if not NAME.match(args.name):
            raise Failure("a device's name: lowercase letters, digits and dashes, starting with a letter")
        if args.name == MAC:
            raise Failure(f'"{MAC}" is this Mac (bugflow apps add <checkout> --mac <scheme>): name the device otherwise')
        if args.name == SERVER:
            raise Failure(f'"{SERVER}" is an app\'s server (bugflow apps add <checkout> --server <folder>): name the '
                          "device otherwise")
        if not re.match(r"^([0-9A-Fa-f-]{20,}|adb:[\w.:-]+)$", args.udid):
            raise Failure(f"{args.udid} doesn't look like a UDID (bugflow devices lists the paired ones)")
        lines = [line for line in read_lines(os.path.join(HOME, "devices")) if line.split()[:1] != [args.name]]
        write_lines(os.path.join(HOME, "devices"), lines + [f"{args.name} {args.udid} {args.groups or ''}".rstrip()])
        print(f"{args.name}: {args.udid}" + (f", in {args.groups}" if args.groups else ""))
        # The apps whose updates now reach it hold it until a first release, like any device with no install from here.
        for app in all_apps():
            try:
                reaches = any(args.name in [n for n, _ in targets_of(one)] for one in variants(app))
            except Failure:   # names a device or group that's gone: `bugflow apps` says so
                continue
            if reaches and not last_install(app["repo"], args.name):
                print(f"{app['name']} goes to {args.name} now, if a developer build of it is there; it's held until "
                      f"its first install from here: bugflow apps release {args.name} --app {app['checkout']} to start "
                      "updating it")
        return 0
    if args.action == "remove":
        lines = read_lines(os.path.join(HOME, "devices"))
        kept = [line for line in lines if line.split()[:1] != [args.name]]
        if len(kept) == len(lines):
            raise Failure(f"no device {args.name}")
        write_lines(os.path.join(HOME, "devices"), kept)
        print(f"removed {args.name}")
        return 0
    known = paired()
    if known is not None:
        known.update(adb_paired())   # also with no Android device listed yet
    listed = devices()
    if not listed:
        print("No devices yet: bugflow devices add <name> <udid> [groups]")
    for name, udid, groups in listed:
        here = "?" if known is None else "on the network" if known.get(udid, ("", False))[1] else "not seen"
        print(f"  {name:<10} {','.join(groups) or '-':<12} {here:<15} {udid}")
    others = [(n, u) for u, (n, _) in (known or {}).items() if u not in {d[1] for d in listed}]
    if others:
        print("Paired with this Mac, not listed:")
        for name, udid in others:
            print(f"  {name}: bugflow devices add <name> {udid} [groups]")
    return 0


# ---------------------------------------------------------------------------------------------------------- this Mac

# What macOS says of the app at a path, by its path (another copy has the same bundle ID: a build folder's): its
# processes, whether one has a window on screen (a menubar app's icon isn't one here, its open popover is), and whether
# the Mac is locked. None of it needs a privacy permission. With "quit", asks the app to quit, as its Quit menu does: it
# can refuse (unsaved changes), and is never killed.
MAC_SCRIPT = """
function run(argv) {
  ObjC.import('AppKit'); ObjC.import('CoreGraphics');
  const pids = [], all = $.NSWorkspace.sharedWorkspace.runningApplications;
  for (let i = 0; i < all.count; i++) {
    const app = all.objectAtIndex(i);
    if (app.bundleURL.isNil() || ObjC.unwrap(app.bundleURL.path) !== argv[0]) continue;
    pids.push(app.processIdentifier);
    if (argv[1] === 'quit') app.terminate;
  }
  const windows = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1, 0)));
  const session = ObjC.deepUnwrap(ObjC.castRefToObject($.CGSessionCopyCurrentDictionary()));
  if (!windows || !session) throw new Error('no window list');
  return JSON.stringify({running: pids.length > 0, locked: !!session.CGSSessionScreenIsLocked,
                         window: windows.some(w => pids.includes(w.kCGWindowOwnerPID))});
}
"""


def mac_app(app):
    """The app's Mac app as an app of its own (`apps add --mac`): the same repo, checkout and test, its own scheme,
    product and bundle ID, going to `mac`. None without one."""
    found = app.get("mac")
    return dict(app, platform=MAC, to=[MAC], name=found["scheme"], ios=app, **found) if found else None


def android_app(app):
    """The app's Android app as an app of its own (`apps add --android`), as mac_app() is: the same repo, checkout, test
    and devices (`to`: its Android ones, targets_of()), its own folder, product and application ID. None without one."""
    found = app.get("android")
    return dict(app, platform=ANDROID, name=f"{app['name']} (Android)", ios=app, xcodegen=False, **found) \
        if found else None


def server_app(app):
    """The app's server (`apps add --server`) as an app of its own, for update_server(); it's no device's, so not one of
    variants(). None without one."""
    return dict(app, platform=SERVER, name=f"{app['name']} (server)", **app["server"]) if app.get("server") else None


def is_server(app):
    return app.get("platform") == SERVER


def is_mac(app):
    return app.get("platform") == MAC


def is_android(app):
    return app.get("platform") == ANDROID


def targets_of(app):
    """The devices the updates put the app on, [(name, udid)]: of those its `to` names, the Android ones for an Android
    app, the others for any other."""
    return [(name, udid) for name, udid in expand(app.get("to") or []) if is_adb(udid) == is_android(app)]


def variants(app):
    """The builds the updates make of an app: its iOS one when it goes to some device, its Mac app, its Android app."""
    ios = bool(app.get("to"))
    if ios and app.get("android"):
        try:
            ios = bool(targets_of(app))
        except Failure:
            pass   # names a device or group that's gone: update() says so
    return ([app] if ios else []) + [one for one in (mac_app(app), android_app(app) if app.get("to") else None) if one]


def built_for(app):
    return "the Mac" if is_mac(app) else "Android devices" if is_android(app) else "devices"


def split(app, targets):
    """Targets by the app that goes on them: [(the app, the devices), (its Mac app, this Mac), (its Android app, the
    Android devices)], the empty ones left out. Android devices among others are left out when it has no Android app."""
    androids = [t for t in targets if is_adb(t[1])]
    found = [(app, [t for t in targets if t[0] != MAC and t not in androids])]
    if androids and app.get("android"):
        found.append((android_app(app), androids))
    elif androids and len(androids) == len(targets):
        raise Failure(f"{app['name']} has no Android app here: bugflow apps add {app['checkout']} --android <folder>")
    if any(name == MAC for name, _ in targets):
        if not mac_app(app):
            raise Failure(f"{app['name']} has no Mac app here: bugflow apps add {app['checkout']} --mac <scheme>")
        found.append((mac_app(app), [(MAC, MAC_UDID)]))
    return [(one, some) for one, some in found if some]


def mark(app, short):
    """The name a commit's failure goes by (failed-<mark>, broken-<mark>.log): the Mac and Android apps' are their own."""
    return f"{app['platform']}-{short}" if app.get("platform") else short


def log_path(app):
    return os.path.join(state_dir(app["repo"]), f"build-{app['platform']}.log" if app.get("platform") else "build.log")


def filed_path(app):
    return os.path.join(state_dir(app["repo"]), f"broken-filed-{app['platform']}" if app.get("platform")
                        else "broken-filed")


def nobody_gets_it(app):
    return ("this Mac doesn't get it" if is_mac(app) else "no Android device gets it" if is_android(app)
            else "no device gets it")


def info_plist(product):
    """A built app's Info.plist: in Contents/ in a Mac app, at the top in an iOS one."""
    inside = os.path.join(product, "Contents", "Info.plist")
    return inside if os.path.exists(inside) else os.path.join(product, "Info.plist")


def mac_path(app):
    """Where the Mac app is, or goes: /Applications, or ~/Applications when it's only there."""
    places = [os.path.join(folder, app["product"]) for folder in MAC_FOLDERS]
    return next((path for path in places if os.path.isdir(path)), places[0])


MAC_FOLDERS = ("/Applications", os.path.expanduser("~/Applications"))


def mac_version(app):
    """installed_version() for this Mac: the CFBundleVersion of the app's copy, or "none" with none, or only the App
    Store's, or some other app's of that name."""
    path = mac_path(app)
    try:
        with open(info_plist(path), "rb") as f:
            info = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return "none"
    if info.get("CFBundleIdentifier") != app["bundle_id"] or os.path.exists(os.path.join(path, "Contents", "_MASReceipt")):
        return "none"
    return str(info.get("CFBundleVersion", "?"))


def mac_inventory(app):
    """inventory() for this Mac: always looked at now, as it costs nothing."""
    version = mac_version(app)
    return {MAC: {"at": now(), "apps": {} if version == "none" else {app["bundle_id"]: version}}}


def mac_state(path, quit_=False):
    """{running, window, locked} of the app at path (MAC_SCRIPT), or None when macOS doesn't say."""
    code, out = run(["osascript", "-l", "JavaScript", "-e", MAC_SCRIPT, path] + (["quit"] if quit_ else []), timeout=30)
    try:
        found = json.loads(out) if code == 0 else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def mac_free(path):
    """Whether the app at path can be replaced without interrupting anyone: none of its windows is on screen, or the Mac
    is locked. None when macOS doesn't say."""
    found = mac_state(path)
    return None if found is None else found["locked"] or not found["window"]


def install_on_mac(app, product, launch=False, polite=False):
    """Puts the built Mac app in place of the one there: (worked, what went wrong). The new copy is made and its
    signature checked beside the old one first, so all that happens after the app quits is two renames; when the second
    fails the old one goes back. Opened again (in the background) if it was running. polite: not when a window of it
    has been opened since the updates looked."""
    path = mac_path(app)
    if os.path.isdir(path):
        try:
            with open(info_plist(path), "rb") as f:
                there = plistlib.load(f).get("CFBundleIdentifier")
        except (OSError, ValueError, plistlib.InvalidFileException):
            there = None
        if there != app["bundle_id"]:
            return False, f"{path} is another app ({there or 'it does not say which'}): move it away first"
    folder, name = os.path.split(path)
    new, old = (os.path.join(folder, f".{name}.bugflow-{which}") for which in ("new", "old"))
    if os.path.isdir(old) and not os.path.exists(path):
        os.rename(old, path)   # an install cut off between the two renames
    try:
        for left in (new, old):
            shutil.rmtree(left, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)
        code, out = run(["ditto", product, new], timeout=300)
        if code == 0:
            code, out = run(["codesign", "--verify", "--deep", "--strict", new], timeout=180)
        if code != 0:
            return False, f"couldn't copy it to {folder}: {out.strip()[-200:]}"
        if polite and mac_free(path) is not True:
            return False, "its window was opened meanwhile"
        before = mac_state(path, quit_=True)
        if before is None:
            return False, "macOS didn't say whether it's running"
        for _ in range(30):
            if not before["running"] or not (mac_state(path) or {"running": True})["running"]:
                break
            sleep(0.5)
        else:
            return False, "it didn't quit when asked (unsaved changes?)"
        try:
            if os.path.exists(path):
                os.rename(path, old)
            os.rename(new, path)
        except OSError as error:
            if os.path.isdir(old) and not os.path.exists(path):
                os.rename(old, path)
            if before["running"]:
                run(["open", "-g", path], timeout=60)
            return False, f"couldn't replace {path}: {error.strerror}"
        if before["running"] or launch:
            code, out = run(["open", "-g", path], timeout=60)
            if code != 0:
                notify(f"{app['name']} on this Mac was updated, but didn't open again: {out.strip()[-200:]}")
        return True, ""
    finally:
        shutil.rmtree(new, ignore_errors=True)
        if os.path.exists(path):
            shutil.rmtree(old, ignore_errors=True)


# ------------------------------------------------------------------------------------------------------------- apps

def repo_of(checkout):
    """owner/name from origin's URL, or the directory's name."""
    code, url = git(checkout, "remote", "get-url", "origin")
    found = re.search(r"[:/]([^/:]+/[^/]+?)(\.git)?/?$", url) if code == 0 else None
    return found.group(1) if found else os.path.basename(checkout)


def main_checkout(path):
    """The main checkout of the repository a path is in (a worktree's too), or None."""
    code, common = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if code != 0:
        return None
    return os.path.dirname(os.path.realpath(common)) if os.path.basename(common) == ".git" else os.path.realpath(common)


def state_dir(repo):
    return os.path.join(HOME, repo.replace("/", "--"))


def all_apps():
    found = []
    for entry in sorted(os.listdir(HOME)) if os.path.isdir(HOME) else []:
        path = os.path.join(HOME, entry, "app.json")
        if os.path.isfile(path):
            with open(path) as f:
                found.append(json.load(f))
    return found


def app_for(path):
    """The registered app a directory (its checkout or a worktree) belongs to."""
    checkout = main_checkout(path)
    for app in all_apps():
        if checkout and os.path.realpath(app["checkout"]) == checkout:
            return app
    raise Failure(f"{path} isn't in a registered app: bugflow apps add <checkout>")


def save_app(app):
    path = os.path.join(state_dir(app["repo"]), "app.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(app, f, indent=1)
        f.write("\n")


def default_branch(checkout):
    """origin's default branch, e.g. "main"."""
    code, ref = git(checkout, "rev-parse", "--abbrev-ref", "origin/HEAD")
    if code == 0 and ref.startswith("origin/") and ref != "origin/HEAD":
        return ref[len("origin/"):]
    for name in ("main", "master"):
        if git(checkout, "rev-parse", "--verify", "-q", f"origin/{name}")[0] == 0:
            return name
    return "main"


def choose_scheme(project, schemes):
    """The project's own scheme, or its only one that isn't a watch, test or extension scheme."""
    if project in schemes:
        return project
    plain = [s for s in schemes if not re.search(r"(Watch|Tests|Widgets?|Extension)$", s)]
    return plain[0] if len(plain) == 1 else None


def json_in(out, opener):
    """The JSON document in xcodebuild's output, which also has its log lines (stderr too, run() merges them): the
    first one that parses from a line starting with `opener` ("[" or "{"), whatever follows it. A log line such as
    `xcodebuild[123:456] [MT] IDERunDestination: …` has brackets of its own, so the first bracket won't do."""
    decoder = json.JSONDecoder()
    for found in re.finditer(r"^" + re.escape(opener), out, re.M):
        try:
            return decoder.raw_decode(out, found.start())[0]
        except ValueError:
            continue
    raise ValueError(f"no JSON starting with {opener}")


def project_dir(app, src):
    """The folder of src, a checkout of the app, that its Xcode project is in: src itself, or the app's `dir` in it."""
    return os.path.join(src, app["dir"]) if app.get("dir") else src


def project_folder(checkout, folder):
    """`apps add --dir`'s folder as app.json keeps it: its path in the repo, or "" for the top."""
    path = os.path.normpath(folder or ".")
    if os.path.isabs(path) or path.split(os.sep)[0] == "..":
        raise Failure(f"--dir is a folder in {checkout}, given from its top: {folder}")
    return "" if path == "." else path


def as_git_spells(src, folder):
    """`folder`, a path in src, a checkout, as git spells it (macOS's disk finds `ios` as `IOS` too, but every path git
    gives is compared with it). None when git has no such folder."""
    folders = [path for path in git(src, "ls-tree", "-rdz", "--name-only", "HEAD")[1].split("\0") if path]
    if folder in folders:
        return folder
    return next((path for path in folders if path.lower() == folder.lower()), None)


def project_folders(src):
    """The folders below the top of src, a checkout, with an Xcode project or an XcodeGen spec git tracks."""
    out = git(src, "ls-files", "-z")[1]
    found = set()
    for path in out.split("\0"):
        match = re.match(r"(.+)/(?:project\.yml|[^/]+\.(?:xcodeproj|xcworkspace)/.*)$", path)
        if match and not re.search(r"\.(xcodeproj|xcworkspace)(/|$)", match.group(1)):
            found.add(match.group(1))
    return sorted(found)


def detect(src, scheme=None, platform="iOS"):
    """Where an app's Xcode project is and what it builds: {xcodegen, project or workspace, scheme, product,
    bundle_id}, for iOS or macOS. In a checkout of it, generating the project first when there's a project.yml."""
    found = {"xcodegen": os.path.isfile(os.path.join(src, "project.yml"))}
    if found["xcodegen"]:
        code, out = run(["xcodegen", "generate", "--quiet"], cwd=src, timeout=300)
        if code != 0:
            raise Failure(f"xcodegen failed in {src}: {out.strip()[-300:]}")
    entries = sorted(os.listdir(src))
    workspaces = [e for e in entries if e.endswith(".xcworkspace")]
    projects = [e for e in entries if e.endswith(".xcodeproj")]
    if workspaces:
        found["workspace"] = workspaces[0]
    elif projects:
        found["project"] = projects[0]
    else:
        raise NoProject(f"no Xcode project or workspace in {src}")
    where = ["-workspace", found["workspace"]] if workspaces else ["-project", found["project"]]
    code, out = run(["xcodebuild", "-list", "-json", *where], cwd=src, timeout=120)
    try:
        listing = json_in(out, "{")
    except ValueError:
        raise Failure(f"xcodebuild -list failed in {src}: {out.strip()[-300:]}")
    info = listing.get("workspace") or listing.get("project") or {}
    schemes = info.get("schemes", [])
    chosen = scheme or choose_scheme(info.get("name", ""), schemes)
    if chosen not in schemes:
        raise Failure(f"which scheme? --scheme one of: {', '.join(schemes) or 'none found'}")
    found["scheme"] = chosen
    code, out = run(["xcodebuild", "-showBuildSettings", "-json", *where, "-scheme", chosen,
                     "-destination", f"generic/platform={platform}"], cwd=src, timeout=300)
    try:
        targets = json_in(out, "[")
    except ValueError:
        raise Failure(f"xcodebuild -showBuildSettings failed in {src}: {out.strip()[-300:]}")
    apps = [t["buildSettings"] for t in targets
            if t.get("buildSettings", {}).get("PRODUCT_TYPE") == "com.apple.product-type.application"
            and t["buildSettings"].get("PLATFORM_NAME") == ("macosx" if platform == "macOS" else "iphoneos")]
    if not apps:
        raise Failure(f"scheme {chosen} builds no {platform} app")
    found["product"] = apps[0]["FULL_PRODUCT_NAME"]
    found["bundle_id"] = apps[0]["PRODUCT_BUNDLE_IDENTIFIER"]
    return found


def detect_android(top, folder):
    """An Android app's {dir, module, product, bundle_id}, from the Gradle project in `folder` of top, a checkout: its one
    module with an applicationId. What it says is checked against what's built (android_build())."""
    src = os.path.join(top, folder)
    if not os.path.isfile(os.path.join(src, "gradlew")):
        raise Failure(f"no Gradle project (gradlew) in {folder or 'the top'} of the repo")
    found = []
    for module in sorted(os.listdir(src)):
        for name in ("build.gradle.kts", "build.gradle"):
            text = read_file(os.path.join(src, module, name)) if os.path.isdir(os.path.join(src, module)) else None
            match = re.search(r"""^\s*applicationId\s*=?\s*["']([\w.]+)["']""", text or "", re.M)
            if match:
                found.append({"dir": folder, "module": module, "product": f"{module}-debug.apk",
                              "bundle_id": match.group(1)})
                break
    if len(found) != 1:
        raise Failure(f"{'no module' if not found else 'more than one module'} with an applicationId in {src}"
                      + (f": {', '.join(one['module'] for one in found)}" if found else ""))
    return found[0]


def detect_server(checkout, folder):
    """{dir} of the server in `folder` on origin's default branch: an npm package with a `deploy` script."""
    path = os.path.normpath(folder)
    if os.path.isabs(path) or path.split(os.sep)[0] in ("..", "."):
        raise Failure(f"--server is a folder in {checkout}, given from its top: {folder}")
    main = default_branch(checkout)
    code, out = git(checkout, "show", f"origin/{main}:{path}/package.json")
    try:
        found = code == 0 and json.loads(out).get("scripts", {}).get("deploy")
    except (ValueError, AttributeError):
        found = None
    if not found:
        raise Failure(f"no {path}/package.json with a `deploy` script on origin/{main}")
    return {"dir": path}


def ensure_checkout(app):
    """The updates' own checkout of the app, detached at origin's default branch."""
    path = os.path.join(state_dir(app["repo"]), "checkout")
    if not os.path.exists(os.path.join(path, ".git")):
        git(app["checkout"], "worktree", "prune")
        git(app["checkout"], "fetch", "-q", "origin")
        code, out = git(app["checkout"], "worktree", "add", "-q", "--detach", path,
                        f"origin/{default_branch(app['checkout'])}")
        if code != 0:
            raise Failure(f"couldn't make {path}: {out}")
    return path


def cmd_apps_add(args):
    checkout = main_checkout(args.checkout)
    if not checkout:
        raise Failure(f"{args.checkout} isn't a git checkout")
    repo = repo_of(checkout)
    path = os.path.join(state_dir(repo), "app.json")
    app = {}
    if os.path.isfile(path):
        with open(path) as f:
            app = json.load(f)
    app.update({"repo": repo, "checkout": checkout})
    if args.to is not None:
        app["to"] = [p for p in args.to.split(",") if p]
        if MAC in app["to"]:
            raise Failure("this Mac gets the repo's Mac app: --mac <scheme>, not --to mac")
        expand(app["to"])
    app.setdefault("to", [])
    if args.test is not None:
        app["test"] = args.test
    if args.dir is not None:
        app["dir"] = project_folder(checkout, args.dir)
    top = ensure_checkout(app)
    if app.get("dir"):
        found = as_git_spells(top, app["dir"])
        if not found:
            raise Failure(f"no folder {app['dir']} on {default_branch(checkout)} of {repo}")
        app["dir"] = found
    src = project_dir(app, top)
    try:
        app.update(detect(src, args.scheme or app.get("scheme")))
    except NoProject as failure:
        folders = project_folders(top)
        raise Failure(f"{failure}" + (f". Which folder is it in? --dir one of: {', '.join(folders)}" if folders else ""))
    app["name"] = app["scheme"]
    scheme = args.mac if args.mac is not None else (app.get("mac") or {}).get("scheme")
    if scheme:
        app["mac"] = {key: value for key, value in detect(src, scheme, "macOS").items()
                      if key in ("scheme", "product", "bundle_id")}
    else:
        app.pop("mac", None)
    folder = args.android if args.android is not None else (app.get("android") or {}).get("dir")
    if args.android == "" or folder is None:
        app.pop("android", None)
    else:
        folder = project_folder(checkout, folder)
        spelled = as_git_spells(top, folder) if folder else ""
        if spelled is None:
            raise Failure(f"no folder {folder} on {default_branch(checkout)} of {repo}")
        app["android"] = detect_android(top, spelled)
    if not app.get("android"):
        alone = [name for name, udid in expand(app["to"]) if is_adb(udid) and name in app["to"]]
        if alone:
            raise Failure(f"{', '.join(alone)}: an Android device, which gets the repo's Android app: --android <folder>")
    folder = args.server if args.server is not None else (app.get("server") or {}).get("dir")
    if args.server == "" or folder is None:
        app.pop("server", None)
    else:
        app["server"] = detect_server(checkout, folder)
    save_app(app)
    to = ", ".join(app["to"]) or "nothing by itself (--to <devices> to turn on the updates)"
    print(f"{app['name']} ({repo}): {app['bundle_id']} from scheme {app['scheme']}; main goes to {to}")
    print(f"before each build: {app.get('test') or 'nothing (--test <command> runs one, e.g. the unit tests)'}")
    android = android_app(app)
    if android:
        on = ", ".join(name for name, _ in targets_of(android)) or "nothing by itself (no Android device in --to)"
        print(f"{android['name']}: {android['bundle_id']} from {os.path.join(android['dir'], android['module'])}; main goes "
              f"to {on}")
    server = server_app(app)
    if server:
        print(f"{server['name']}: npm run deploy in {server['dir']}, when main changes it"
              + ("" if read_lines(server_file(server, "deployed")) else "; the next pass deploys it a first time "
                 f"(bugflow apps hold {SERVER} --app {checkout} to stop that)"))
    mac = mac_app(app)
    if mac:
        where = mac_path(mac)
        print(f"{mac['name']}: {mac['bundle_id']}, on this Mac; main goes to {where}")
        if not os.path.isdir(where):
            print(f"It isn't there yet, and the updates never add an app: bugflow apps release {MAC} --install --app "
                  f"{checkout} puts it there")
        elif not last_install(repo, MAC):
            print(f"It's held, as nothing from here put it there: bugflow apps release {MAC} --app {checkout} to start "
                  "updating it")
    if app["to"]:
        print("A device with no install from here is held (it may be testing a build from elsewhere): "
              f"bugflow apps release {','.join(app['to'])} --app {checkout} to start updating it")
    return 0


def cmd_apps_remove(args):
    app = app_for(args.checkout)
    path = os.path.join(state_dir(app["repo"]), "checkout")
    if os.path.exists(path):
        git(app["checkout"], "worktree", "remove", "--force", path)
    os.remove(os.path.join(state_dir(app["repo"]), "app.json"))
    print(f"removed {app['name']} (its install history and holds are kept)")
    return 0


# ------------------------------------------------------------------------------------------------- building, installing

def build_folder(app, src):
    """Where src's build of the app goes (its derived data), beside its project: the Mac app's is beside the devices', in the same ignored
    folder, so neither replaces the other."""
    if is_android(app):
        return os.path.join(project_dir(app, src), app["module"], "build")   # Gradle's own
    build = os.path.join(project_dir(app, src), "build")
    return os.path.join(build, MAC) if is_mac(app) else build


def product_path(app, src):
    if is_android(app):
        return os.path.join(build_folder(app, src), "outputs", "apk", "debug", app["product"])
    if is_mac(app):
        return os.path.join(build_folder(app, src), "Build", "Products", "Debug", app["product"])
    return os.path.join(build_folder(app, src), "Build", "Products", "Debug-iphoneos", app["product"])


def built(app, src):
    """What src/build holds, as the last build here wrote it: {commit, version} or None."""
    try:
        with open(os.path.join(build_folder(app, src), ".bugflow-built")) as f:
            found = json.load(f)
    except (OSError, ValueError):
        return None
    return found if os.path.exists(product_path(app, src)) else None


SIGNING = re.compile(r"No Accounts|[Pp]rovisioning profile .* doesn't (include|support)|No profiles for '|"
                     r"requires a provisioning profile|requires a development team")
SIGNING_FIX = ("build it once in Xcode or from Terminal (xcodebuild -allowProvisioningUpdates), which can, and the "
               "updates try again within the hour")


def signing_failed(text):
    """Whether a build failed on code signing: a provisioning profile the build needs (a new app's, or one with a new
    capability, push say) isn't on this Mac, and xcodebuild under launchd can't reach Xcode's accounts to make it
    ("No Accounts"). Nothing in the commit is wrong: one build from Xcode or Terminal makes the profile. Only when
    every error is a signing one: a build that also fails on the code is a build failure, not retried hourly."""
    errors = [line for line in text.splitlines() if "error:" in line]
    return bool(errors) and all(SIGNING.search(line) for line in errors)


def failure_of(state, short):
    """Why main at `short` is marked failed: "signing", "build" (it didn't build or pass its tests), or None when it
    isn't. A signing failure is tried again hourly (retry_due), since the fix happens outside the repo."""
    lines = read_lines(os.path.join(state, f"failed-{short}"))
    if not lines:
        return None
    return "signing" if "signing" in lines[1:] else "build"


def retry_due(state, short):
    path = os.path.join(state, f"failed-{short}")
    return failure_of(state, short) == "signing" and now() - os.path.getmtime(path) >= 3600


def where_of(app):
    return ["-workspace", app["workspace"]] if app.get("workspace") else ["-project", app["project"]]


def prepare(app, src, say=print):
    """Before a build (and the app's --test command): generates the project when it's XcodeGen's, then updates the
    owner's own Swift packages to the newest versions their requirements allow, every other package staying where it
    is pinned (bugflow.unpin_packages: a checkout kept from build to build would otherwise stay on the versions of
    its first). When they can't be resolved now (no network,
    GitHub down), the pins it had go back and it builds with those: an update is never why a build fails. The
    packages whose versions changed, as "BugFiler 1.0.0 → 1.1.0". Nothing to do for an Android app."""
    if is_android(app):
        return []
    folder = project_dir(app, src)
    if app.get("xcodegen") and os.path.isfile(os.path.join(folder, "project.yml")):
        code, out = run(["xcodegen", "generate", "--quiet"], cwd=folder, timeout=300)
        if code != 0:
            raise Failure(f"xcodegen failed: {out.strip()[-500:]}")
    keep = tempfile.mkdtemp(prefix="bugflow-pins-")
    try:
        moved = bugflow.unpin_packages(src, keep)
        if not moved:
            return []
        before = bugflow.pinned_versions(os.path.join(keep, str(n)) for n, path in enumerate(moved)
                                         if os.path.basename(path) == "Package.resolved")
        resolves = [(["xcodebuild", "-resolvePackageDependencies", *where_of(app), "-scheme", app["scheme"],
                      "-derivedDataPath", os.path.relpath(build_folder(app, src), folder)], folder)]
        # A Swift package of the repo's own (its tests, `swift test`), when its pins or its .build state were moved.
        for path in moved:
            folder = os.path.dirname(path)
            if os.path.basename(folder) == ".build":
                folder = os.path.dirname(folder)
            if os.path.isfile(os.path.join(folder, "Package.swift")) and (["swift", "package", "resolve"],
                                                                          folder) not in resolves:
                resolves.append((["swift", "package", "resolve"], folder))
        for cmd, cwd in resolves:
            code, out = run(cmd, cwd=cwd, timeout=900)
            if code != 0:
                bugflow.restore_packages(moved, keep)
                say(f"Couldn't update the Swift packages ({' '.join(cmd[:2])} in "
                    f"{os.path.relpath(cwd, src)}: {out.strip()[-300:]}): building with the versions it had")
                return []
        after = bugflow.pinned_versions(path for path in moved if os.path.basename(path) == "Package.resolved")
        changed = [f"{name} {before[name]} → {version}" for name, version in sorted(after.items())
                   if before.get(name) not in (None, version)]
        if changed:
            say(f"Swift packages updated: {', '.join(changed)}")
        return changed
    finally:
        shutil.rmtree(keep, ignore_errors=True)


def destination(app):
    """What the app is built for: any device, or this Mac (only its own kind of processor)."""
    return f"platform=macOS,arch={platform.machine()}" if is_mac(app) else "generic/platform=iOS"


# Adds the build number to every debug APK's versionName, whatever the project's build files say.
GRADLE_INIT = """
allprojects {
  plugins.withId('com.android.application') {
    def components = extensions.getByName('androidComponents')
    components.onVariants(components.selector().withBuildType('debug')) { variant ->
      variant.outputs.each { it.versionName.set((it.versionName.getOrNull() ?: '') + '%s') }
    }
  }
}
"""


def gradle(app, src, count):
    """(exit status, output) of building the Android app's debug APK, numbered `count`. No daemon is left running."""
    sdk, java = sdk_folder(), java_folder()
    if not sdk or not java:
        raise Failure("no Android SDK here (brew install --cask android-commandlinetools)" if not sdk else
                      "no JDK here (brew install openjdk@17)")
    with tempfile.TemporaryDirectory(prefix="bugflow-gradle-") as tmp:
        init = os.path.join(tmp, "bugflow.gradle")
        with open(init, "w") as f:
            f.write(GRADLE_INIT % (VERSION_MARK + count))
        return run(["./gradlew", "--no-daemon", "--console=plain", "-I", init, f":{app['module']}:assembleDebug"],
                   cwd=project_dir(app, src), timeout=3600, env=dict(os.environ, ANDROID_HOME=sdk, JAVA_HOME=java))


def gradle_errors(out):
    """What went wrong in a failed Gradle build: the compilers' errors, else its own account."""
    errors = sorted({line.strip() for line in out.splitlines() if re.search(r"^e: |\berror: ", line)})[:20]
    said = re.search(r"^\* What went wrong:\n(.*?)(?=^\* )", out, re.M | re.S)
    return "\n".join(errors) or (said.group(1).strip() if said else out.strip())[-1500:]


def android_build(app, src, count):
    """Builds the Android app and says its build number, once what was built is what was asked for: Failure if not."""
    code, out = gradle(app, src, count)
    if code != 0:
        raise Failure("build failed:\n" + gradle_errors(out))
    listing = os.path.join(os.path.dirname(product_path(app, src)), "output-metadata.json")
    try:
        with open(listing) as f:
            made = json.load(f)
        apks = [(e["outputFile"], e.get("versionName", "")) for e in made["elements"]]
        bundle_id = made["applicationId"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Failure(f"no {listing} after the build")
    if bundle_id != app["bundle_id"] or [name for name, _ in apks] != [app["product"]]:
        raise Failure(f"it built {bundle_id} as {', '.join(name for name, _ in apks)}, not {app['bundle_id']} as "
                      f"{app['product']}")
    if not apks[0][1].endswith(VERSION_MARK + count):
        raise Failure(f"the build's versionName ({apks[0][1]}) has no build number")
    return count


def build(app, src, say=print, prepared=False):
    """Builds src for devices, prepared first (prepare) unless it is already. CFBundleVersion is HEAD's commit count
    (Xcode's own builds keep the project's): the install log records it, so the updates can tell from a device when
    it has a build from somewhere else. The commit is recorded in full (a short hash's length grows with the repo),
    with "-dirty" for uncommitted changes."""
    head = git(src, "rev-parse", "HEAD")[1]
    dirty = git(src, "status", "--porcelain", "--untracked-files=no")[1] != ""
    count = git(src, "rev-list", "--count", "HEAD")[1]
    say(f"Building {app['name']} at {head[:7]}{' (with uncommitted changes)' if dirty else ''}…")
    if not prepared:
        prepare(app, src, say)
    if is_android(app):
        return built_as(app, src, head, dirty, android_build(app, src, count))
    where, folder = where_of(app), project_dir(app, src)
    code, out = run(["xcodebuild", *where, "-scheme", app["scheme"], "-destination", destination(app),
                     "-derivedDataPath", os.path.relpath(build_folder(app, src), folder), "-allowProvisioningUpdates", f"CURRENT_PROJECT_VERSION={count}",
                     "build"], cwd=folder, timeout=3600)
    if code != 0:
        errors = sorted({line.strip() for line in out.splitlines() if "error:" in line})[:20]
        raise Failure("build failed:\n" + ("\n".join(errors) or out.strip()[-1500:]))
    product = product_path(app, src)
    try:
        with open(info_plist(product), "rb") as f:
            version = str(plistlib.load(f).get("CFBundleVersion", "?"))
    except (OSError, plistlib.InvalidFileException, ValueError):
        raise Failure(f"no app at {product} after the build")
    return built_as(app, src, head, dirty, version)


def built_as(app, src, head, dirty, version):
    """Notes what a build made, for built(): {commit, version}."""
    found = {"commit": head + ("-dirty" if dirty else ""), "version": version}
    with open(os.path.join(build_folder(app, src), ".bugflow-built"), "w") as f:
        json.dump(found, f)
    return found


def install(app, src, targets, branch, launch=False, wait=3, lock_wait=WAIT_LOCK, say=print, held=None, how="hand"):
    """Installs src's build on each target (name, udid) at once, retrying for `wait` minutes, and logs each install
    (`how`: "update" from the updates, "hand" from `apps install`). {name: result}, or None when another install held
    the lock past lock_wait. `held`: the install lock, taken already by the caller (and released by it). While it
    installs, the lock's `installing` file names the app's repo and the devices still going (the menubar blinks their
    lights); it goes with the lock."""
    found = built(app, src)
    if not found:
        raise Failure(f"no build of {app['name']} in {src}")
    lock = held or Lock(os.path.join(HOME, "install.lock"), f"{app['name']} from {os.path.basename(src)}")
    if not held and not lock.acquire(lock_wait, say):
        return None
    copies = tempfile.mkdtemp(prefix="bugflow-named-")
    try:
        say(f"Installing {app['name']} on {' '.join(n for n, _ in targets)}…")
        plain = product_path(app, src)
        products = named_products(app, plain, [n for n, _ in targets], copies, say)
        shown = display_names(app)
        deadline = now() + wait * 60
        results = {}
        log = threading.Lock()
        going = [name for name, _ in targets]

        def installing():
            # Only a hint for the menubar's lights: never what stops an install.
            path = os.path.join(lock.path, "installing")
            try:
                with open(path + ".tmp", "w") as f:
                    json.dump({"repo": app.get("repo"), "devices": going}, f)
                os.replace(path + ".tmp", path)
            except OSError:
                pass

        installing()

        def one(name, udid):
            try:
                attempt_one(name, udid)
            finally:
                with log:
                    going.remove(name)
                    installing()

        def attempt_one(name, udid):
            if name == MAC:
                worked, out = install_on_mac(app, plain, launch, polite=how == "update")
                if worked:
                    with log, open(os.path.join(HOME, "installs.log"), "a") as f:
                        f.write(f"{stamp()} {app['repo'].replace('/', '--')} {name} {branch} {found['commit']} "
                                f"{found['version']} {how}\n")
                results[name] = "installed" if worked else f"NOT installed: {out}"
                return
            if is_adb(udid):
                # -d: over a higher versionCode too (a branch that bumped it), which Android allows on a debuggable build.
                worked, out = adb_attempt(udid, ["install", "-r", "-d", plain], deadline)
                shows = None
            else:
                worked, out, shows = send(name, udid)
            finish(name, udid, worked, out, shows)

        def send(name, udid):
            """Puts the build (or its renamed copy) on an iOS device: (worked, output, what went)."""
            copy = products[name] != plain
            sent = ["device", "install", "app", "--device", udid, products[name]]
            worked, out = attempt(sent, deadline, give_up=refused) if copy else attempt(sent, deadline)
            if not worked and copy and (refused(out) or not unreachable(reason(out))):
                # The device refused the renamed copy itself (its signature or profile, say): the build as it is goes
                # instead, so a name is never why a device misses an install.
                why = reason(out)
                sent[-1] = plain
                worked, out = attempt(sent, max(deadline, now() + 60))
                notify(f'{app["name"]} on {title(name)}\'s device: it refused the copy that shows as '
                       f'"{shown.get(name)}" ({why}), so '
                       + ("it got the build as it is" if worked else f"it tried the build as it is: {reason(out)}"))
            return worked, out, sent[-1]

        def finish(name, udid, worked, out, shows):
            line = (f"{stamp()} {app['repo'].replace('/', '--')} {name} {branch} {found['commit']} "
                    f"{found['version']} {how}")
            tried = os.path.join(state_dir(app["repo"]), f"tried-{name}")
            if not worked:
                # It may have landed all the same (the connection dropped at the end): unlogged() goes by what was
                # tried, so a branch's build that landed this way is never taken for main's. Every try since the
                # device's last install is kept: a later one that didn't land says nothing about an earlier one.
                os.makedirs(os.path.dirname(tried), exist_ok=True)
                with log, open(tried, "a") as f:
                    f.write(line + "\n")
                results[name] = f"NOT installed: {reason(out)}"
                return
            with log, open(os.path.join(HOME, "installs.log"), "a") as f:
                f.write(line + "\n")
            # The name it shows now, for `apps status`: the copy's, or the build's own when that's what went.
            if shows:
                write_lines(os.path.join(state_dir(app["repo"]), f"installed-name-{name}"), [bundle_name(app, shows)])
            if os.path.exists(tried):
                os.remove(tried)
            results[name] = "installed"
            if launch and is_adb(udid):
                worked, out = adb_attempt(udid, ["shell", "monkey", "-p", app["bundle_id"], "-c",
                                                 "android.intent.category.LAUNCHER", "1"], deadline)
                results[name] = "installed, launched" if worked else f"installed, not launched: {reason(out)}"
            elif launch:
                worked, out = attempt(["device", "process", "launch", "--device", udid, "--terminate-existing",
                                       app["bundle_id"]], deadline)
                results[name] = "installed, launched" if worked else f"installed, not launched: {reason(out)}"

        threads = [threading.Thread(target=one, args=target) for target in targets]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for name, _ in targets:
            say(f"  {name:<10} {results.get(name, 'NOT installed: no result')}")
        return results
    finally:
        shutil.rmtree(copies, ignore_errors=True)
        try:
            os.remove(os.path.join(lock.path, "installing"))
        except OSError:
            pass
        if not held:
            lock.release()


def display_names(app):
    """{device: the name an app shows under its home-screen icon there}, for each device `apps name` gave one. In
    display-name-<device> files in the app's state folder, never in a repo: they're family names, like the devices."""
    state = state_dir(app["repo"])
    found = {}
    for entry in sorted(os.listdir(state)) if os.path.isdir(state) else []:
        if entry.startswith("display-name-"):
            shown = read_file(os.path.join(state, entry))
            if shown:
                found[entry[len("display-name-"):]] = shown
    return found


def bundle_name(app, product):
    """The name a built app shows under its icon: its Info.plist's CFBundleDisplayName, else CFBundleName, else the
    app's (its scheme's) name."""
    try:
        with open(info_plist(product), "rb") as f:
            info = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        info = {}
    return str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or app["name"])


def own_name(app):
    """The name the app shows by itself, without `apps name`: the updates' last build's, else the app's."""
    return bundle_name(app, product_path(app, os.path.join(state_dir(app["repo"]), "checkout")))


def names_on(app, device, on, own=None):
    """(shown, display_name, pending): the name the app shows under its icon on a device as last known, the newer of
    the last look's (devicectl's) and the last install's from here, or None when neither says; `apps name`'s name for
    it, or None; and the name its next install brings, when that isn't what it shows (a new name, or one cleared since
    its install, or a copy that couldn't be made or was refused), else None."""
    path = os.path.join(state_dir(app["repo"]), f"installed-name-{device}")
    looked = ((on or {}).get("names") or {}).get(app["bundle_id"])
    installed = read_file(path)
    if installed and (not looked or os.path.getmtime(path) >= (on or {}).get("at", 0)):
        shown = installed
    else:
        shown = looked
    wanted = display_names(app).get(device)
    expected = wanted or own or own_name(app)
    return shown, wanted, expected if shown and shown != expected else None


def signer(path):
    """The SHA-1 of the certificate a bundle is signed with, as `codesign --sign` takes it: the identity that signed
    it, whatever else the keychain holds."""
    with tempfile.TemporaryDirectory() as tmp:
        code, out = run(["codesign", "-d", f"--extract-certificates={os.path.join(tmp, 'cert')}", path], timeout=60)
        try:
            with open(os.path.join(tmp, "cert0"), "rb") as f:
                return hashlib.sha1(f.read()).hexdigest().upper()
        except OSError:
            raise Failure(f"no certificate in its signature: {out.strip()[-200:] or 'signed ad hoc'}")


def resign(path):
    """Signs the app bundle at path again, by the identity that signed it, keeping its entitlements, requirements and
    flags: after its Info.plist changed, which its signature covers. Only the outer app: its extensions are sealed by
    their own signatures, which still hold. The same /usr/bin/codesign xcodebuild signs with, under launchd too."""
    identity = signer(path)
    code, out = run(["codesign", "--force", "--sign", identity, "--preserve-metadata=entitlements,requirements,flags",
                     path], timeout=180)
    if code != 0:
        raise Failure(f"codesign couldn't sign it: {out.strip()[-300:]}")
    code, out = run(["codesign", "--verify", "--deep", "--strict", path], timeout=180)
    if code != 0:
        raise Failure(f"its signature doesn't verify: {out.strip()[-300:]}")


def renamed(product, shown, into):
    """A copy of the built app at product, in the folder into, that shows as `shown` under its home-screen icon: its
    Info.plist's CFBundleDisplayName, and the app signed again (resign). Everything else is the build's, its
    CFBundleVersion (the installs' build number) and the extensions included. Failure, with why, when it can't."""
    copy = os.path.join(into, os.path.basename(product))
    try:
        shutil.copytree(product, copy, symlinks=True)
    except OSError as error:
        raise Failure(f"couldn't copy it: {error}")
    plist = os.path.join(copy, "Info.plist")
    try:
        with open(plist, "rb") as f:
            data = f.read()
        info = plistlib.loads(data)
        info["CFBundleDisplayName"] = shown
        # plistlib, not PlistBuddy, whose -c commands can't take a name with a quote or an apostrophe in it.
        with open(plist, "wb") as f:
            plistlib.dump(info, f, fmt=plistlib.FMT_BINARY if data.startswith(b"bplist") else plistlib.FMT_XML)
    except (OSError, ValueError, plistlib.InvalidFileException) as error:
        raise Failure(f"couldn't change its Info.plist: {error}")
    resign(copy)
    return copy


def named_products(app, product, names, into, say=print):
    """{device: the app to install there}, for install(): the build itself, or, for a device `apps name` gave a name,
    a copy showing that name (renamed(), one per name, in the folder into). When a copy can't be made, those devices
    get the build itself, with a notification: a name is never why a device misses an install."""
    shown = display_names(app)
    copies, products = {}, {}
    for name in names:
        wanted = shown.get(name)
        if wanted and wanted not in copies:
            folder = os.path.join(into, str(len(copies)))
            os.makedirs(folder, exist_ok=True)
            try:
                copies[wanted] = renamed(product, wanted, folder)
            except Failure as why:
                copies[wanted] = None
                which = [f"{title(n)}'s device" for n in names if shown.get(n) == wanted]
                notify(f'{app["name"]}: couldn\'t make the copy that shows as "{wanted}" ({why}), so '
                       f'{" and ".join(which)} {"gets" if len(which) == 1 else "get"} it as built')
        products[name] = copies.get(wanted) or product
        if copies.get(wanted):
            say(f'  {name:<10} shown as "{wanted}"')
    return products


def cmd_apps_name(args):
    """`apps name`: set, clear or list the name an app shows under its icon on a device."""
    if args.device is None:
        chosen = [app_for(args.app)] if args.app else all_apps()
        lines = [f'  {app["name"]} on {device}: "{shown}"' for app in chosen
                 for device, shown in display_names(app).items()]
        print("\n".join(lines) if lines else
              'No names: each device shows the app\'s own (bugflow apps name <device> "<name>" --app <checkout>)')
        return 0
    known = {name: udid for name, udid, _ in devices()}
    if args.device not in known:
        raise Failure(f"no device {args.device} (devices: {' '.join(known) or 'none'})")
    if is_adb(known[args.device]):
        raise Failure(f"{args.device} is an Android device: only an iOS app can have a name of its own on one device")
    try:
        app = app_for(args.app or os.getcwd())
    except Failure:
        if args.app:
            raise
        raise Failure("which app? --app <checkout>, or run it from the app's checkout")
    path = os.path.join(state_dir(app["repo"]), f"display-name-{args.device}")
    if args.clear:
        if args.name is not None:
            raise Failure("a name or --clear, not both")
        if os.path.exists(path):
            os.remove(path)
            print(f"{app['name']} on {args.device}: its own name again, from its next install")
        else:
            print(f"{app['name']} on {args.device}: no name to clear")
        return 0
    shown = (args.name or "").strip()
    if not shown or "\n" in shown:
        raise Failure(f'which name? bugflow apps name {args.device} "<name>" (or --clear)')
    write_lines(path, [shown])
    print(f'{app["name"]} on {args.device}: shown as "{shown}" from its next install')
    return 0


def cmd_apps_install(args):
    src = git(os.getcwd(), "rev-parse", "--show-toplevel")[1] or os.getcwd()
    app = app_for(src)
    targets = expand(args.devices or app["to"]) if (args.devices or app["to"]) else None
    chosen = split(app, targets or [])
    if not targets:
        raise Failure(f"which devices? {app['name']} has none: name them, or bugflow apps add <checkout> --to <devices>")
    main = default_branch(src)
    if git(src, "fetch", "-q", "origin", main)[0] != 0:
        print(f"couldn't fetch origin/{main}; checking against the last fetch")
    if git(src, "merge-base", "--is-ancestor", f"origin/{main}", "HEAD")[0] != 0:
        behind = git(src, "rev-list", "--count", f"HEAD..origin/{main}")[1]
        raise Failure(f"this branch is {behind} commits behind origin/{main}: merge {main} first (a stale build "
                      f"undoes {main}'s work on a device)")
    for one, _ in chosen:
        if args.no_build:
            found = built(one, src)
            head = git(src, "rev-parse", "HEAD")[1]
            if not found or found["commit"].split("-")[0] != head:
                raise Failure(f"{os.path.relpath(build_folder(one, src), src)}/ holds "
                              f"{found['commit'][:7] if found else 'no build from here'}, not HEAD "
                              f"({head[:7]}): run without --no-build")
        else:
            build(one, src)
    branch = git(src, "rev-parse", "--abbrev-ref", "HEAD")[1]
    results = {}
    for one, some in chosen:
        done = install(one, src, some, branch, args.launch, args.wait)
        if done is None:
            raise Failure("another install has held the devices for 15 minutes")
        results.update(done)
    return 0 if all(r.startswith("installed") for r in results.values()) else 1


# ---------------------------------------------------------------------------------------------------------- the updates

def install_lines(repo=None, path=None):
    """installs.log's lines (or, with path, a tried-<device>'s, which install() writes the same way), oldest first,
    for one app's repo or all: [{when, slug, device, branch, commit, version, how}]. version and how are None on a
    line from before the log had them. One line is "date time slug device branch commit version how", and none of
    those has a space in it (git refuses one in a branch's name)."""
    slug = repo.replace("/", "--") if repo else None
    found = []
    for line in read_lines(path or os.path.join(HOME, "installs.log")):
        parts = line.split()
        if len(parts) < 6 or (slug and parts[2] != slug):
            continue
        found.append({"when": f"{parts[0]} {parts[1]}", "slug": parts[2], "device": parts[3], "branch": parts[4],
                      "commit": parts[5], "version": parts[6] if len(parts) > 6 else None,
                      "how": parts[7] if len(parts) > 7 else None})
    return found


def last_install_at(device):
    """When anything was last installed on a device from here (seconds, any app), or None."""
    found = [line["when"] for line in install_lines() if line["device"] == device]
    return epoch(found[-1]) if found else None


def last_install(repo, device):
    """A device's last line for an app in installs.log: (time, branch, commit, version or None), or None."""
    found = [line for line in install_lines(repo) if line["device"] == device]
    return (found[-1]["when"], found[-1]["branch"], found[-1]["commit"], found[-1]["version"]) if found else None


def pr_state(repo, branch):
    """A branch's PR: ("OPEN" | "MERGED" | "CLOSED", number), (None, None) if it has none, None if GitHub can't say."""
    code, out = run(["gh", "pr", "list", "--repo", repo, "--head", branch, "--state", "all", "--json",
                     "state,number"], timeout=60)
    if code != 0:
        return None
    try:
        prs = json.loads(out)
    except ValueError:
        return None
    return (prs[0]["state"], prs[0]["number"]) if prs else (None, None)


def branch_exists(checkout, branch):
    if git(checkout, "show-ref", "-q", "--verify", f"refs/heads/{branch}")[0] == 0:
        return True
    return git(checkout, "ls-remote", "--exit-code", "-q", "origin", f"refs/heads/{branch}")[0] == 0


def epoch(when):
    try:
        return datetime.strptime(when, "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        return 0


# What a commit can change without changing the app that's built: GitHub's settings and workflows, Claude Code's, git's
# hooks (a githooks folder, wherever it is), and the Markdown at the top of the repo (README, CHANGELOG, CLAUDE.md).
# Markdown anywhere else may be bundled in the app.
NOT_APP = (".github/", ".claude/")
HOOKS = ("githooks", ".githooks")


def above_hooks(path):
    """The folders a git hook's githooks folder is in (["Tools"] for Tools/githooks/pre-push); None for a path that
    isn't in one."""
    folders = path.split("/")[:-1]
    return next((folders[:i] for i, folder in enumerate(folders) if folder in HOOKS), None)


def outside_app(path, folder=""):
    """Whether a changed file (its path in the repo) isn't part of the app: one NOT_APP says, or, when the app's
    project is in a folder of its own (its `dir`), anything outside that folder: another platform's app, a server."""
    if folder and not path.startswith(folder + "/"):
        return True
    return (path.startswith(NOT_APP) or above_hooks(path) is not None
            or "/" not in path and path.lower().endswith(".md"))


# The files that say what goes into an app: XcodeGen's spec, a Swift package's manifest, Xcode's project.
PROJECT_FILES = ("project.yml", "Package.swift", "project.pbxproj")
# A comment in each: YAML's #, Swift's // (not a URL's https://), the project's /* … */ (which names every file it
# lists).
COMMENT = {"project.yml": re.compile(r"(^|\s)#.*"), "Package.swift": re.compile(r"(?<!:)//.*"),
           "project.pbxproj": re.compile(r"/\*.*?\*/")}


GRADLE_FILES = ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
COMMENT.update({name: COMMENT["Package.swift"] for name in GRADLE_FILES})


def names_whole(text, folder):
    """Whether `text` names `folder` itself (`path: Tools`, `Tools/*`), not only something else in it
    (`Tools/icons.py`) or a longer word (`CreatedOnToolsVersion`)."""
    inside = r"/\.?\w[\w.-]*(?![\w.*?$\[{-])"   # a plain name after it: no wildcard or variable, which could be anything
    return re.search(rf"(?<![\w-]){re.escape(folder)}(?![\w-]|{inside})", text) is not None


def named_by_project(checkout, commit, paths, files=PROJECT_FILES):
    """Whether the app's project files at `commit` (`files`, anywhere in the repo) name any of `paths`, or the
    top folder of one (`.github`, a folder it bundles whole), outside a comment: a project that bundles README.md, or a
    build script that reads .github/, makes them part of the app after all. For a git hook, that's its githooks folder, or a
    folder that one is in named whole: a build script in Tools/ says nothing about Tools/githooks. True when git can't
    say."""
    names, wholes = set(), set()
    for path in paths:
        above = None if path.startswith(NOT_APP) else above_hooks(path)
        if above is None:
            names |= {path, path.split("/")[0]}
        else:
            names.add("githooks")   # .githooks has it too
            wholes |= set(above)    # each by its own name: a project in one of them names the next without it
    args = [arg for name in sorted(names | wholes) for arg in ("-e", name)]
    code, out = git(checkout, "grep", "--null", "-F", *args, commit, "--",
                    *(f":(glob)**/{name}" for name in files))
    if code == 1:
        return False   # no line names any of them
    if code != 0:
        return True
    for line in out.splitlines():
        where, _, text = line.partition("\0")   # where: "<commit>:<path>"
        comment = COMMENT.get(where[len(commit) + 1:].rsplit("/", 1)[-1])
        text = comment.sub("", text) if comment else text
        if any(name in text for name in names) or any(names_whole(text, folder) for folder in wholes):
            return True
    return False


def named_from_folder(checkout, commit, folder, paths):
    """Whether any file in `folder`, the app's `dir`, at `commit` names one of `paths` outside it, or what holds it, by
    the way there (`../shared`): a workspace, a build script, a config file. Comments count too: at worst the app is
    installed once more than it had to be. True when git can't say."""
    names = set()
    for path in paths:
        if not path.startswith(folder + "/"):
            way = os.path.relpath(path, folder).split(os.sep)
            names.add("../" + way[way.count("..")])   # ../../shared has ../shared in it
    if not names:
        return False
    args = [arg for name in sorted(names) for arg in ("-e", name)]
    return git(checkout, "grep", "-q", "-F", *args, commit, "--", f":(top,literal){folder}")[0] != 1


def app_unchanged(checkout, old, new, folder="", files=PROJECT_FILES):
    """Whether commit `new` builds the same app as `old`: every file that differs between them is outside_app(), and
    the app's project doesn't name any of them (named_by_project()), nor, with `folder` (the app's `dir`), does any file
    in it (named_from_folder()). False when git can't say."""
    code, out = git(checkout, "diff", "--name-only", "--no-renames", "-z", old, new, "--")
    if code != 0:
        return False
    paths = [path for path in out.split("\0") if path]
    return all(outside_app(path, folder) for path in paths) and not (
        paths and (named_by_project(checkout, new, paths, files)
                   or bool(folder) and named_from_folder(checkout, new, folder, paths)))


def verdict(app, device, target, main):
    """Where a device stands for an app, given main's commit: (state, why, since). state: current, update or held;
    since: when a hold began (seconds since epoch), else 0. Current when its build has main, or is in main's history
    and every commit since changes nothing in the app (app_unchanged()): building main again would install the same app.

    Whatever it can't account for, it holds: a device with no install from here (it may have a build being tested,
    from Xcode or another tool) until `release`; and a build with uncommitted changes, which no merge or PR can say
    is finished, until `release` or the next install."""
    state = state_dir(app["repo"])
    hold = os.path.join(state, f"hold-{device}")
    if os.path.exists(hold):
        return "held", f"on hold since {read_file(hold)} (release {device})", os.path.getmtime(hold)
    released = read_file(os.path.join(state, f"release-{device}"))
    last = last_install(app["repo"], device)
    if not last:
        if released is not None:
            return "update", "released (no install from here on record)", 0
        # Held since the updates first met it (update() leaves first-<device>), for the daily reminder.
        first = os.path.join(state, f"first-{device}")
        return ("held", f"no install from here on record, so it may be testing something (release {device})",
                os.path.getmtime(first) if os.path.exists(first) else 0)
    when, branch, logged, _ = last
    commit, dirty = logged.split("-")[0], logged.endswith("-dirty")
    short = commit[:7]
    checkout = app["checkout"]
    if not dirty and git(checkout, "merge-base", "--is-ancestor", target, commit)[0] == 0:
        return "current", f"has {short} ({branch})", 0
    if not dirty and git(checkout, "merge-base", "--is-ancestor", commit, target)[0] == 0 \
            and app_unchanged(checkout, commit, target, app.get("dir") or "",
                              GRADLE_FILES if is_android(app) else PROJECT_FILES):
        # main has moved on only outside the app (a workflow, the README): a build of it would be the same app.
        return "current", f"has {short} ({branch}), and {main} since changes nothing in the app", 0
    if released == " ".join(last[:3]):
        return "update", f"released from {branch}", 0
    if dirty:
        return "held", f"a build of {branch} with uncommitted changes since {when[:10]} (release {device})", epoch(when)
    if branch == main:
        return "update", f"has {main} at {short}", 0
    if branch == "HEAD":
        return "held", f"a detached build ({short}) since {when[:10]} (release {device})", epoch(when)
    if git(checkout, "merge-base", "--is-ancestor", commit, target)[0] == 0:
        return "update", f"{branch} ({short}) is in {main}", 0
    pr = pr_state(app["repo"], branch)
    if pr is None:
        return "held", f"testing {branch} since {when[:10]} (couldn't ask GitHub about its PR)", epoch(when)
    if pr[0] in ("MERGED", "CLOSED"):
        return "update", f"{branch}'s PR #{pr[1]} {pr[0].lower()}", 0
    if pr[0] == "OPEN":
        return "held", f"testing {branch} (PR #{pr[1]}) since {when[:10]}", epoch(when)
    if branch_exists(checkout, branch):
        return "held", f"testing {branch} since {when[:10]}", epoch(when)
    return "update", f"{branch} is gone", 0


def hold_server(args, hold):
    """`apps hold|release server`. After a release the next pass deploys main, whatever it
    last deployed: a branch's server may have been put there meanwhile."""
    if getattr(args, "install", False):
        raise Failure(f"--install is for devices: a released {SERVER} is deployed by the next pass")
    server = server_app(app_for(args.app or os.getcwd()))
    if not server:
        raise Failure(f"it has no server here: bugflow apps add {args.app or '<checkout>'} --server <folder>")
    held = server_file(server, "hold")
    if hold:
        write_lines(held, [stamp()])
        print(f"{server['name']}: held until bugflow apps release {SERVER}")
        return
    for path in (held, server_file(server, "failed"), server_file(server, "deployed")):
        if os.path.exists(path):
            os.remove(path)
    print(f"{server['name']}: released; the next pass deploys main")


def cmd_hold(args, hold):
    if SERVER in args.devices:
        hold_server(args, hold)
        args.devices = [name for name in args.devices if name != SERVER]
        if not args.devices:
            return 0
    targets = expand(args.devices)
    names = [n for n, _ in targets]
    androids = [n for n, udid in targets if is_adb(udid)]
    now_ = not hold and getattr(args, "install", False)
    if args.app:
        apps = [app_for(args.app)]
    else:
        try:
            apps = [app_for(os.getcwd())]
        except Failure:
            if now_:
                raise Failure("which app? --app <checkout>, or run it from the app's checkout")
            apps = [app for app in all_apps() if app.get("mac") or names != [MAC]]
    if args.app or len(apps) == 1:
        split(apps[0], targets)   # refuses `mac` for an app with no Mac app
    # With --install, main is fetched and checked first: one that didn't build or pass its tests leaves every hold.
    found = [(one, [n for n, _ in some], main_to_install(one)) for one, some in split(apps[0], targets)] if now_ else []
    for app in apps:
        state = state_dir(app["repo"])
        for name in names:
            if name == MAC and not app.get("mac") or name in androids and not app.get("android"):
                continue
            if hold:
                write_lines(os.path.join(state, f"hold-{name}"), [stamp()])
                if os.path.exists(os.path.join(state, f"release-{name}")):
                    os.remove(os.path.join(state, f"release-{name}"))
                print(f"{app['name']} on {name}: held until bugflow apps release {name}")
            else:
                if os.path.exists(os.path.join(state, f"hold-{name}")):
                    os.remove(os.path.join(state, f"hold-{name}"))
                last = last_install(app["repo"], name)
                write_lines(os.path.join(state, f"release-{name}"), [" ".join(last[:3]) if last else ""])
                print(f"{app['name']} on {name}: released" if now_ else
                      f"{app['name']} on {name}: released; the updates bring it to main when they next see it"
                      if app.get("mac" if name == MAC else "to") else f"{app['name']} on {name}: released (the app has no updates turned on)")
    if not now_:
        return 0
    worst, failures = 0, []
    for one, some, (main, target) in found:
        try:
            worst = max(worst, install_main(one, some, main, target))
        except Failure as failure:
            failures.append(str(failure))   # the Mac app's build is no reason to keep the devices from theirs
    if failures:
        raise Failure("; ".join(failures))
    return worst


def main_to_install(app, say=print):
    """main for `apps release --install`, fetched: (branch, commit). Refused when it's marked as not building or
    passing its tests, before any device is released."""
    checkout = app["checkout"]
    main = default_branch(checkout)
    if git(checkout, "fetch", "-q", "origin", main)[0] != 0:
        say(f"couldn't fetch origin/{main}; installing the last fetch")
    code, target = git(checkout, "rev-parse", "--verify", "-q", f"origin/{main}")
    if code != 0:
        raise Failure(f"no origin/{main} in {checkout}")
    state = state_dir(app["repo"])
    if failure_of(state, mark(app, target[:7])) == "build":
        raise Failure(f"{main} at {target[:7]} didn't build or pass its tests, so there's nothing to install "
                      f"({log_path(app)})")
    return main, target


def install_main(app, names, main, target, say=print):
    """`apps release --install`: main (main_to_install's) on the named devices now, over whatever held them (they're
    released already), from the updates' build of it, built first if need be. Under the updates' own lock, so a pass
    can't be building in that checkout meanwhile. A device left without it (the build failed, the lock wait ran out,
    or the device didn't take it) stays released: the updates bring it to the next main that builds when they next
    see it. A device that got this same main while this waited for the lock (Install now pressed twice, or a pass of
    the updates) isn't installed on again, which would only quit the app once more."""
    state, short = state_dir(app["repo"]), target[:7]
    log = log_path(app)
    before = {name: last_install(app["repo"], name) for name in names}
    lock = Lock(os.path.join(HOME, "apps-run.lock"), f"installing {app['name']} by hand")
    if not lock.acquire(WAIT_LOCK, say):
        raise Failure("the updates have been running for 15 minutes: try again later")
    try:
        say(f"{app['name']}: {main} at {short}")
        results = {}
        for name in names:
            last = last_install(app["repo"], name)
            if last != before[name] and last[1:3] == (main, target):
                results[name] = "installed while this waited"
                say(f"  {name:<10} {results[name]}")
        left = [name for name in names if name not in results]
        src = build_main(app, target, main)[0] if left else None
        if left and not src:
            why = ("couldn't be signed here: it needs a provisioning profile the updates can't make: " + SIGNING_FIX
                   if failure_of(state, mark(app, short)) == "signing" else "didn't build or pass its tests")
            raise Failure(f"{main} at {short} {why} ({log})")
        installed = install(app, src, expand(left), main, say=say) if left else {}
    finally:
        lock.release()
    if installed is None:
        raise Failure("another install has held the devices for 15 minutes")
    results.update(installed)
    for name, result in results.items():
        if result.startswith("installed"):
            release = os.path.join(state, f"release-{name}")
            if os.path.exists(release):
                os.remove(release)
            done_waiting(app, name)
            answered(app, name)
    return 0 if all(r.startswith("installed") for r in results.values()) else 1


def seen(names, here, dry):
    """When each device was last on the network: {name: seconds}. Updated (unless dry) for those here; a device first
    met now counts from now."""
    path = os.path.join(HOME, "devices.seen")
    try:
        with open(path) as f:
            found = json.load(f)
    except (OSError, ValueError):
        found = {}
    for name in names:
        if name in here or name not in found:
            found[name] = now()
    if not dry:
        with open(path + ".tmp", "w") as f:
            json.dump(found, f)
        os.replace(path + ".tmp", path)
    return found


def has_app(app, on):
    """Whether a device has a developer build of the app, from its inventory() entry: None when it hasn't been
    looked at (an entry with no `at` is only an empty answer not believed yet: inventory())."""
    return None if not on or "at" not in on else app["bundle_id"] in on.get("apps", {})


def known_build(app, name, on):
    """What's on a device as best known, from its inventory() entry and installs.log: (has, version). As the last look
    found it, unless an install from here came after it (or with no look yet): then it's there, with the install's
    build number. has is None when there's neither a look nor an install. The updates go by it only after a look
    (update()): a device never looked at still waits for one. installs.log's times are whole seconds, so an
    install in the same second as the look counts as after it: a pass looks before it installs."""
    has = has_app(app, on)
    version = on["apps"][app["bundle_id"]] if has else None
    last = last_install(app["repo"], name)
    if last and epoch(last[0]) >= int((on or {}).get("at", 0)):
        has, version = True, last[3] or version
    return has, version


def main_builds(app):
    """The builds of main made here, as {build number (CFBundleVersion): commits}: main-builds (build_main adds each
    commit of main as it builds) and installs.log's lines that say "update" (the updates only ever install main; a line
    from before the log said how isn't counted, nor a build with uncommitted changes)."""
    builds = {}
    for line in read_lines(os.path.join(state_dir(app["repo"]), "main-builds")):
        parts = line.split()
        if len(parts) >= 2:
            builds.setdefault(parts[0], set()).add(parts[1])
    for line in install_lines(app["repo"]):
        if line["how"] == "update" and line["version"] and not line["commit"].endswith("-dirty"):
            builds.setdefault(line["version"], set()).add(line["commit"])
    return builds


def unlogged(app, name, version, why):
    """Whether a device's build (its CFBundleVersion) isn't the one its last install from here put on, so the updates
    leave it alone: from Xcode's Run button, say. Not after a release (verdict's why "released …"), not when the
    log's line has no build number (from before the log had them), and not when it's a build of main made here: an
    install whose devicectl gave up (the connection dropped) can land all the same, with no line in the log, and main
    is nothing anyone is testing.

    A build number is a commit count, so a branch's build can share one with main's (a squash-merged one-commit PR's
    always does). The only way a build from here lands unlogged is a failed attempt on this device, which leaves
    tried-<device> (every try since its last install): when one's number is the device's, that's what landed, main's
    only if every such try was the updates' install or of a commit main built. With none (a failure from before
    tried-<device> was kept), main's if main had the number and no branch's install on this device since its last
    install of main did: one before that was replaced by main, so it can't hold the device for good."""
    if version is None or why.startswith("released"):
        return False
    last = last_install(app["repo"], name)
    logged = last[3] if last else None
    if not logged or version == logged:
        return False
    builds = main_builds(app)
    mains = {commit for commits in builds.values() for commit in commits}
    tried = [line for line in tries(app, name) if line["version"] == version]
    if tried:
        # Which of them landed, no one knows: main's only if every one was.
        return not all(line["how"] == "update" or line["commit"] in mains for line in tried)
    own = set()
    for line in install_lines(app["repo"]):
        if line["device"] == name:
            own = set() if line["commit"] in mains else own | {line["version"]}
    return version not in builds or version in own


def tries(app, name):
    """A device's tried-<device>: the installs devicectl gave up on since its last install, as install_lines()."""
    return install_lines(path=os.path.join(state_dir(app["repo"]), f"tried-{name}"))


def forget_tries(app, name, version):
    """A device's tried-<device> goes once it has said which build it has and none of the tries is that build: none of
    them landed, so none can say what a later build is (one from Xcode with the same number, say)."""
    tried = tries(app, name)
    if tried and not any(line["version"] == version for line in tried):
        os.remove(os.path.join(state_dir(app["repo"]), f"tried-{name}"))


def elsewhere(app):
    return "Android Studio" if is_android(app) else "Xcode"


def unlogged_hold(app, name, version, state, why):
    """verdict()'s (state, why) as the report says it: held when the device's build is one the install log doesn't
    know, since install_due would leave it, whatever the log says it should have."""
    if state != "held" and unlogged(app, name, version, why):
        return "held", (f"a build the install log doesn't know (build {version}, from {elsewhere(app)}?) "
                        f"(release {name})")
    return state, why


def waiting(app, name, target, seen_at):
    """When the updates first found a device unlocked with main due, still waiting for it to be locked, while main is
    still `target` (seconds), else None: waiting-<device>, the first time it was put off and the commit it was for.
    Only while it's been on the network lately (seen_at, devices.seen's): one that's gone away is just behind, as
    unseen as any other (after DAYS away, update() drops the file, and the wait starts over when it's back)."""
    lines = read_lines(os.path.join(state_dir(app["repo"]), f"waiting-{name}"))
    if not seen_at or now() - seen_at > RECENT:
        return None
    return epoch(lines[0]) if len(lines) > 1 and lines[1] == target else None


def wait_for_lock(app, name, target):
    """Records a device put off because it's unlocked, keeping when it was first put off (for an earlier commit too):
    waiting-<device> is that time, the commit, then each day it was found so. The number of those days, which only
    counts days it was around and unlocked, not days away."""
    path = os.path.join(state_dir(app["repo"]), f"waiting-{name}")
    lines = read_lines(path)
    today = stamp()[:10]
    days = [d for d in lines[2:] if d]
    write_lines(path, [lines[0] if lines else stamp(), target] + days + ([today] if today not in days else []))
    return len(days) + (today not in days)


def done_waiting(app, name):
    path = os.path.join(state_dir(app["repo"]), f"waiting-{name}")
    if os.path.exists(path):
        os.remove(path)


def waiting_why(since, name=None):
    if name == MAC:
        return f"waiting for its window to close, since {stamp(since)[5:16]}: an install would quit it under you"
    return f"waiting for it to be locked, since {stamp(since)[5:16]}: an install would interrupt whoever's using it"


def unanswered(app, name, target, seen_at):
    """When the updates first found a device on the network with main due but unable to say which build it has, and
    why (reason()'s), while main is still `target` and it's been on the network lately (seen_at, devices.seen's):
    (since, why), else None. unanswered-<device>: that time, the commit, then the reason. Kept from pass to pass
    until it answers (or installs, or is current or held: update()), so `apps status` and the menubar say what's in
    the way, not just that it's behind: a phone restarted and still locked can't answer anything until it's unlocked
    once. Only for main's commit it was asked for, as waiting() is: the device is asked again only once main builds
    (install_due), so a newer main that doesn't build shows as that, not as an old answer that may be out of date."""
    lines = read_lines(os.path.join(state_dir(app["repo"]), f"unanswered-{name}"))
    if len(lines) < 3 or lines[1] != target or not seen_at or now() - seen_at > RECENT:
        return None
    return epoch(lines[0]), lines[2]


def no_answer(app, name, target, why):
    """Records a device that didn't say which build it has when the updates went to install main at `target`,
    keeping when that began (for an earlier commit too). apps.log gets a line when it starts, or its reason changes,
    not at every pass while it lasts."""
    path = os.path.join(state_dir(app["repo"]), f"unanswered-{name}")
    lines = read_lines(path)
    write_lines(path, [lines[0] if len(lines) >= 3 else stamp(), target, why])
    if len(lines) < 3 or lines[2] != why:
        event(f"{app['name']}: {name} didn't say which build it has, so main can't go on: {why}")


def answered(app, name):
    path = os.path.join(state_dir(app["repo"]), f"unanswered-{name}")
    if os.path.exists(path):
        os.remove(path)


def update(app, known, dry, say=print, apps_on=None):
    """One pass for one app: where each of its devices stands; unless dry, build main and install it where due. True
    when it built (or tried to) or installed, so the next pass comes sooner.
    apps_on: inventory(); only a device with a developer build of the app on it is updated (an App Store copy, or none,
    is left alone, without a word), and one not yet looked at waits until it has been. An install from here since the
    look counts as a developer build on it, so a first install by hand doesn't wait up to an hour for the next look."""
    checkout = app["checkout"]
    main = default_branch(checkout)
    if git(checkout, "fetch", "-q", "origin", main)[0] != 0:
        say(f"{app['name']}: couldn't fetch origin/{main}: next time")
        return False
    target = git(checkout, "rev-parse", f"origin/{main}")[1]
    short = target[:7]
    targets = [(MAC, MAC_UDID)] if is_mac(app) else targets_of(app)
    here = {name for name, udid in targets if known and known.get(udid, ("", False))[1]}
    last_seen = seen([n for n, _ in targets], here, dry)
    say(f"{app['name']}: {main} at {short}")
    due, behind, today = [], False, datetime.fromtimestamp(now()).strftime("%Y-%m-%d")
    for name, udid in targets:
        on = (apps_on or {}).get(name)
        has = has_app(app, on)
        if has is False and known_build(app, name, on)[0]:
            # The look found none, but an install from here came after it (by hand, between hourly looks): it's there
            # until a look says otherwise. install_due asks the device itself before installing.
            has = True
        if has is False:
            say(f"  {name:<10} {'-':<8} no developer build of it (as of {stamp(on.get('at', 0))[:10]}): left alone")
            continue
        state, why, since = verdict(app, name, target, main)
        unknown = ("" if has is not None else " · what's on it not looked at yet: the next pass does"
                   if name in here else " · what's on it not looked at yet: a pass does once it's on the network")
        # Said as the report says it (a build the log doesn't know is held); what's done below goes by the verdict,
        # and install_due asks the device itself before an install.
        shown, shown_why = unlogged_hold(app, name, known_build(app, name, on)[1], state, why)
        # Not answering comes first: a device that's answered since has had it cleared, so it's the newer news.
        stuck = unanswered(app, name, target, last_seen.get(name)) if shown == "update" else None
        since_wait = waiting(app, name, target, last_seen.get(name)) if shown == "update" and not stuck else None
        if stuck:
            shown, shown_why = "unanswered", f"{shown_why} · not answering since {stamp(stuck[0])[5:16]}: {stuck[1]}"
        elif since_wait:
            shown, shown_why = "waiting", f"{shown_why} · {waiting_why(since_wait, name)}"
        on_icon, wanted, pending = names_on(app, name, on)
        named = (f' · shown as "{on_icon}"' if on_icon and on_icon != own_name(app) else "") + (
            f' · "{pending}" from its next install' if pending else "") + (
            f' · named "{wanted}" (not looked at since)' if wanted and not on_icon else "")
        say(f"  {name:<10} {shown:<8} {shown_why}{named}{' · on the network' if name in here else ''}{unknown}")
        if not dry and (state != "update" or name not in here and now() - last_seen[name] >= DAYS * 86400):
            # Current or held now, nothing to wait for; or away so long the unseen reminder has taken over: the wait
            # starts over when it's back. A shorter trip (a day out, a locked phone off Wi-Fi) keeps its days.
            done_waiting(app, name)
            answered(app, name)
        behind = behind or state == "update"
        if dry or has is None:
            # Not looked at: nothing known of what's on it, so no reminders, and no install until a pass has looked.
            continue
        if state == "held" and not since and why.startswith("no install from here"):
            # First met now: the hold counts from here, so its reminder comes in DAYS like any other's.
            write_lines(os.path.join(state_dir(app["repo"]), f"first-{name}"), [stamp()])
        if state == "update":
            if name in here:
                due.append((name, udid))
            elif now() - last_seen[name] >= DAYS * 86400:
                notify_once(f"unseen {app['repo']} {name} {today}",
                            f"{title(name)}'s device hasn't been on the network for "
                            f"{int((now() - last_seen[name]) // 86400)} days, and its {app['name']} is behind {main}")
        elif state == "held" and since and now() - since >= DAYS * 86400:
            notify_once(f"held {app['repo']} {name} {today}",
                        f"{app['name']} on {device_of(name)}: {why}. {main} has moved on: "
                        f"bugflow apps release {name} gives it back")
    # Build each commit of main once, ahead of the devices turning up, and only pass on one whose tests pass.
    state = state_dir(app["repo"])
    failure = failure_of(state, mark(app, short)) if behind else None
    if failure == "signing" and (dry or not retry_due(state, mark(app, short))):
        say(f"  {main} at {short} couldn't be signed here: it needs a provisioning profile the updates can't make "
            f"(they can't reach Xcode's accounts): {SIGNING_FIX} ({log_path(app)})")
        return False
    if failure == "build":
        say(f"  {main} at {short} didn't build or pass its tests, so {nobody_gets_it(app)}: waiting for the next commit "
            f"({log_path(app)})")
        return False
    if dry or not behind:
        return False
    src, fresh = build_main(app, target, main)
    if not src or not due:
        return fresh

    # Under the install lock from here to the install, so an install from a worktree can't land in between: decide
    # again (one may have landed since the first look), and leave a device that has a build the install log doesn't
    # know (Xcode's) alone too.
    lock = Lock(os.path.join(HOME, "install.lock"), f"the updates for {app['name']}")
    if not lock.acquire(0, say):
        say("  another install holds the devices: next time")
        return fresh
    try:
        return install_due(app, src, due, target, main, lock, say) or fresh
    finally:
        lock.release()


def server_file(app, what):
    """A server's state files: `deployed` (the git tree of its folder that was last deployed from here, main's commit
    then, and when), `failed` (the tree whose last try failed, and when) and `hold`."""
    return os.path.join(state_dir(app["repo"]), f"hold-{SERVER}" if what == "hold" else f"{SERVER}-{what}")


def server_verdict(app, tree):
    """(state, why) of a server whose folder on main is `tree`: current, held, failed (not tried again yet) or update.
    By the folder's contents, not by commit: a change undone needs no deploy, and nothing outside the folder counts."""
    held = read_file(server_file(app, "hold"))
    deployed = read_lines(server_file(app, "deployed"))
    if held is not None:
        return "held", f"on hold since {held} (release {SERVER})"
    if deployed[:1] == [tree]:
        return "current", f"deployed from {deployed[1][:7]} on {deployed[2][:16]}"
    failed = server_file(app, "failed")
    if read_lines(failed)[:1] == [tree] and now() - os.path.getmtime(failed) < 3600:
        return "failed", f"didn't pass its tests or deploy: tried again hourly ({log_path(app)})"
    return "update", (f"{app['dir']} changed since {deployed[1][:7]}" if deployed
                      else "main not deployed from here yet, or since a release")


def update_server(app, dry, say=print):
    """One pass for an app's server: deploys main's when its folder isn't what was last deployed from here. True when it
    deployed or tried to. A failure is tried again hourly, whatever it was (npm or the host not reached, a login that
    ran out), since most aren't the commit's; one notification for each version of the folder. stdin is empty (run()),
    so a deploy that asks something fails instead of waiting."""
    checkout = app["checkout"]
    main = default_branch(checkout)
    if git(checkout, "fetch", "-q", "origin", main)[0] != 0:
        say(f"{app['name']}: couldn't fetch origin/{main}: next time")
        return False
    target = git(checkout, "rev-parse", f"origin/{main}")[1]
    short = target[:7]
    code, tree = git(checkout, "rev-parse", "--verify", "-q", f"{target}:{app['dir']}")
    if code != 0:
        raise Failure(f"no folder {app['dir']} on {main} at {short}")
    state, why = server_verdict(app, tree)
    say(f"{app['name']}: {main} at {short}")
    say(f"  {SERVER:<10} {state:<8} {why}")
    if dry or state != "update":
        return False
    src = ensure_checkout(app)
    for step in (("reset", "-q", "--hard", target), ("clean", "-qfd")):
        code, out = git(src, *step)
        if code != 0:   # never deploy what isn't main
            raise Failure(f"couldn't bring {src} to {short}: {out}")
    event(f"{app['name']}: deploying {main} at {short}")
    lines = []
    for cmd in (["npm", "ci", "--no-audit", "--no-fund"], ["npm", "run", "test", "--if-present"],
                ["npm", "run", "deploy"]):
        code, out = run(cmd, cwd=os.path.join(src, app["dir"]), timeout=900)
        lines += ["$ " + " ".join(cmd), out]
        if code != 0:
            break
    write_lines(log_path(app), lines)
    failed = server_file(app, "failed")
    if code != 0:
        write_lines(failed, [tree, stamp()])
        event(f"{app['name']}: {' '.join(cmd)} failed for {main} at {short}")
        notify_once(f"failed {app['repo']} {SERVER} {tree}", f"{app['name']}: {main} at {short} wasn't deployed: "
                    f"{' '.join(cmd)} failed. It's tried again hourly", log_path(app))
        say(f"  {' '.join(cmd)} failed ({log_path(app)})")
        return True
    write_lines(server_file(app, "deployed"), [tree, target, stamp()])
    if os.path.exists(failed):
        os.remove(failed)
    notify(f"{app['name']}: deployed {main} at {short}", log_path(app))
    say(f"  deployed {main} at {short}")
    return True


def note_main_build(state, version, target):
    """main-builds, for unlogged(): build number `version` is main's at `target`. Once."""
    path = os.path.join(state, "main-builds")
    line = f"{version} {target}"
    if line not in read_lines(path):
        os.makedirs(state, exist_ok=True)
        with open(path, "a") as f:
            f.write(line + "\n")


def build_main(app, target, main):
    """main at `target`, built once per commit in the updates' own checkout, after the app's --test command passes:
    (that checkout, or None when it didn't build or pass its tests, and whether it built, or tried, just now).
    build.log and failed-<short> say why one failed, with one notification for the commit; a signing failure is tried
    again hourly by the updates."""
    state, short = state_dir(app["repo"]), target[:7]
    failed = os.path.join(state, f"failed-{mark(app, short)}")
    src = ensure_checkout(app)
    have = built(app, src)
    if have and have["commit"] == target:
        note_main_build(state, have["version"], target)   # built before main-builds was kept, say
        return src, False
    git(src, "reset", "-q", "--hard", target)
    git(src, "clean", "-qfd")
    event(f"{app['name']}: building {main} at {short}")
    lines = []
    try:
        # The tests run on the packages the build gets.
        changed = prepare(app, src, say=lines.append)
        if changed:
            event(f"{app['name']}: Swift packages updated: {', '.join(changed)}")
        # Passed already for this commit, when another build of it is there.
        others = [built(one, src) for one in variants(app["ios"])] if app.get("platform") else []
        if app.get("test") and not any(one and one["commit"] == target for one in others):
            code, out = run(["/bin/bash", "-c", app["test"]], cwd=src, timeout=3600)
            lines.append(out)
            if code != 0:
                raise Failure(f"{app['test']} failed")
        have = build(app, src, say=lines.append, prepared=True)
    except Failure as failure:
        log = log_path(app)
        write_lines(log, lines + [str(failure)])
        if signing_failed(str(failure)):
            # Not the commit's fault: marked, and tried again hourly until a build from Xcode or Terminal has
            # made the profile. One notification for the commit, however many tries.
            write_lines(failed, [stamp(), "signing"])
            notify_once(f"failed {app['repo']} {mark(app, short)} signing", f"{app['name']}: {main} at {short} couldn't be signed: "
                        f"it needs a provisioning profile the updates can't make (they can't reach Xcode's "
                        f"accounts). To fix, {SIGNING_FIX}", log)
            return None, True
        write_lines(failed, [stamp()])
        filed = file_broken_main(app, src, target, main, "\n".join(lines + [str(failure)]))
        notify_once(f"failed {app['repo']} {mark(app, short)}", f"{app['name']}: {main} at {short} didn't build or pass "
                    f"its tests, so {nobody_gets_it(app)} " + (f"(the fixer has it: {filed})" if filed else f"({log})"),
                    filed or log)
        return None, True
    write_lines(log_path(app), lines)
    if os.path.exists(filed_path(app)):
        os.remove(filed_path(app))   # main builds again: the next failure is handed over anew
    if os.path.exists(failed):
        os.remove(failed)   # a signing failure, fixed since
    note_main_build(state, have["version"], target)
    event(f"{app['name']}: built {main} at {short} (build {have['version']})")
    return src, True


BROKEN = "broken-main"   # the label on the issue the updates file for the fixer when main doesn't build
EXCERPT = 60             # lines of the failed build's log in that issue


def fixer_checkouts():
    """The checkouts bugflow's fixer runs in (`bugflow register`), as real paths."""
    return {os.path.realpath(line.strip()) for line in read_lines(os.path.join(HOME, "repos")) if line.strip()}


def excerpt(text, src):
    """The end of a failed build's log, for an issue: the checkout's path and the home directory taken out, each line
    cut to 300 characters."""
    text = text.replace(src.rstrip("/") + "/", "").replace(os.path.expanduser("~"), "~")
    lines = [line[:300] for line in text.strip().splitlines()]
    return "\n".join(lines[-EXCERPT:])


def cmd_apps_compile(args):
    """`apps compile`: every build the updates make of the app (its devices', its Mac app's, its Android app's), made in a
    checkout or worktree, for the fixer of a broken main: a repo's `verify` often builds only something else (the Simulator's,
    never the Mac app). Unsigned, and nothing is installed or run. What to build comes from this Mac's app.json, so
    the fixer never needs a command from an issue, which others may write on. 0 when they all build."""
    src = git(args.directory, "rev-parse", "--show-toplevel")[1]
    app = app_for(args.directory)
    folder = project_dir(app, src)
    if app.get("xcodegen"):
        code, out = run(["xcodegen", "generate", "--quiet"], cwd=folder, timeout=300)
        if code != 0:
            raise Failure(f"xcodegen failed: {out.strip()[-500:]}")
    failed = 0
    for one in variants(app) or [app]:
        if is_android(one):
            code, out = gradle(one, src, git(src, "rev-list", "--count", "HEAD")[1])
            print(f"{one['name']}: {'builds' if code == 0 else 'does NOT build'}")
            if code != 0:
                failed = 1
                print(gradle_errors(out))
            continue
        code, out = run(["xcodebuild", *where_of(one), "-scheme", one["scheme"], "-destination", destination(one),
                         "-derivedDataPath", os.path.relpath(build_folder(one, src), folder), "CODE_SIGNING_ALLOWED=NO",
                         "build"], cwd=folder, timeout=3600)
        print(f"{one['name']} for {'the Mac' if is_mac(one) else 'devices'}: {'builds' if code == 0 else 'does NOT build'}")
        if code != 0:
            failed = 1
            errors = sorted({line.strip() for line in out.splitlines() if "error:" in line})[:20]
            print("\n".join(errors) or out.strip()[-1500:])
    return failed


def file_broken_main(app, src, target, main, log):
    """Hands main's failed build to bugflow's fixer, when the app's repo has one on this Mac (its checkout registered
    with `bugflow register`, and .github/bugflow.json on main): an issue in the bug repo labeled broken-main, approved
    and size-small, which the triage Action leaves alone and the fixer takes within minutes like any approved fix. Its
    PR is reviewed and risk-rated as theirs are, but never merged automatically (review.held): no person approved it.
    Once per broken stretch: while one is open, a later commit that fails too is left to it (its fix starts from the
    latest main), and after one is closed, nothing more is filed until main builds here again, so a failure that's
    this Mac's (a tool, the disk), which the fixer closes as not the code's, isn't filed for every commit. The whole
    log stays on the Mac (broken-<commit>.log); a public bug repo gets none of it. The issue's URL, or None when nothing
    was handed over (apps.log has why)."""
    short, state = target[:7], state_dir(app["repo"])
    if os.path.realpath(app["checkout"]) not in fixer_checkouts():
        return None
    try:
        with open(os.path.join(src, ".github", "bugflow.json")) as f:
            values = json.load(f)
        bugs = values.get("bugs_repo") or values["code_repo"]
        public = bool(values.get("public")) and bugs == values["code_repo"]
        bug_label = values.get("bug_label") or None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    code, out = run(["gh", "issue", "list", "--repo", bugs, "--state", "open", "--label", BROKEN, "--json", "url"],
                    timeout=60)
    try:
        found = json.loads(out) if code == 0 else None
    except ValueError:
        found = None
    if found is None:
        event(f"{app['name']}: couldn't hand {main} at {short} to the fixer: {out.strip()[-300:]}")
        return None
    if found:
        event(f"{app['name']}: {main} at {short} didn't build either: left to {found[0]['url']}")
        return found[0]["url"]
    filed = filed_path(app)
    if os.path.exists(filed):
        event(f"{app['name']}: {main} at {short} didn't build either, and {main} hasn't built here since "
              f"{(read_lines(filed) or ['the last one'])[0]} was closed: not handed to the fixer again")
        return None
    kept = os.path.join(state, f"broken-{mark(app, short)}.log")
    write_lines(kept, [log])
    kept = kept.replace(os.path.expanduser("~"), "~")
    # Made here, not only by `bugflow labels`: a repo set up before it has the others but not this one.
    run(["gh", "label", "create", BROKEN, "--repo", bugs, "--force", "--color", "b60205", "--description",
         "main doesn't build: filed by bugflow's app updates, approved for the fixer"], timeout=60)
    if public:
        # Anything a build or test prints could land here for good: the fixer reads the log on the Mac instead.
        where = f"The build log is on the Mac that builds the updates, not here (this repo is public): `{kept}`.\n"
    else:
        where = (f"The end of the build log (paths are the checkout's; all of it is on the Mac, in `{kept}`):\n\n"
                 f"````\n{excerpt(log, src)}\n````\n")
    body = (f"<!-- bugflow-broken-main -->\nbugflow's app updates couldn't build {app['name']} for {built_for(app)} at {target}, {main}'s newest commit, or "
            f"its tests didn't pass, so {nobody_gets_it(app)} until {main} builds again.\n\n"
            f"Filed approved, and not triaged. **The plan: make {main} build and pass its tests again**, with the "
            f"smallest change that keeps what each merged PR meant to do (often two PRs that each built alone, and "
            f"don't fit together). Never by reverting a PR wholesale, or by skipping or weakening a test. The fix's "
            f"PR waits for a person to merge it.\n\n"
            + (f"This is the {'Mac' if is_mac(app) else 'Android'} app's build, which `verify` may not make: `bugflow apps "
               f"compile` does.\n\n" if app.get("platform") else "") + where)
    labels = [BROKEN, "approved", "size-small"] + ([bug_label] if bug_label else [])
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
    try:
        code, out = run(["gh", "issue", "create", "--repo", bugs, "--title", f"{main} at {short} doesn't build",
                         "--body-file", f.name] + [arg for label in labels for arg in ("--label", label)], timeout=60)
    finally:
        os.remove(f.name)
    url = out.strip().splitlines()[-1] if code == 0 and out.strip() else ""
    if not url.startswith("https://"):
        event(f"{app['name']}: couldn't hand {main} at {short} to the fixer: {out.strip()[-300:]}")
        return None
    write_lines(filed, [url])
    event(f"{app['name']}: handed {main} at {short} to the fixer: {url}")
    return url


def install_due(app, src, due, target, main, lock, say):
    """The end of an update pass, under the install lock: the due devices that still need main and have a build the
    log knows get it. True when one took: a failed install is tried again at the usual pace, not every minute."""
    state, short = state_dir(app["repo"]), target[:7]
    go = []
    for name, udid in due:
        state_now, why, _ = verdict(app, name, target, main)
        if state_now != "update":
            continue
        version, out = (mac_version(app), "") if name == MAC else installed_version(udid, app["bundle_id"])
        # A phone a while asleep on Wi-Fi often fails the first ask while its tunnel comes back up: asked again a few
        # times. Locked (or its disk image not mounted) won't change in seconds, so isn't.
        for pause in ASK_PAUSES:
            if version is not None or reason(out) not in (NOT_ANSWERING, DROPPED):
                break
            sleep(pause)
            version, out = installed_version(udid, app["bundle_id"])
        if version is None:
            why = reason(out)
            if why in (NOT_ANSWERING, DROPPED) and coming_up(udid):
                # On the network, its tunnel still coming up: nothing for the owner to do. Left to the next pass,
                # which asks once it's up, rather than shown as not answering (and any earlier not answering is over).
                answered(app, name)
                say(f"  {name}: didn't say which build it has (connecting: its connection is still coming up): "
                    "next time")
                continue
            no_answer(app, name, target, why)
            say(f"  {name}: didn't say which build it has ({why}): next time")
            continue
        answered(app, name)
        if version == "none":
            # Deleted since the pass looked, or only the App Store's copy (the updates don't put a developer build
            # on), or devicectl's empty answer (inventory()). Nothing is kept of it: the next pass asks again, and once
            # the hourly look agrees, the device is left alone.
            event(f"{app['name']}: {name} says it has no developer build of it: not installed, asked again next pass")
            continue
        # Only a real build number says no try landed: "none" may be devicectl's empty answer.
        forget_tries(app, name, version)
        if unlogged(app, name, version, why):
            notify_once(f"unlogged {app['repo']} {name} {version}",
                        f"{app['name']} on {device_of(name)} is a build the install log doesn't know "
                        f"(build {version}, from {elsewhere(app)}?), so the updates leave it: bugflow apps release {name}")
            continue
        # Only while it's locked (on this Mac, while no window of the app is open): an install quits the app, under
        # whoever might be using it.
        is_locked = mac_free(mac_path(app)) if name == MAC else locked(udid)
        if is_locked is not True:
            days = wait_for_lock(app, name, target)
            if name == MAC:
                say(f"  {name}: {'its window is open' if is_locked is False else 'macOS did not say whether it is in use'}"
                    ": waiting for it to close")
                if days >= DAYS:
                    notify_once(f"waiting {app['repo']} {name} {datetime.fromtimestamp(now()).strftime('%Y-%m-%d')}",
                                f"{app['name']} on this Mac had a window open whenever the updates went to install it, "
                                f"on {days} days: close it, or bugflow apps release {name} --install puts {main} on now")
                continue
            say(f"  {name}: {'in use (unlocked)' if is_locked is False else 'did not say whether it is locked'}: "
                "waiting for it to be locked")
            if days >= DAYS:
                notify_once(f"waiting {app['repo']} {name} {datetime.fromtimestamp(now()).strftime('%Y-%m-%d')}",
                            f"{app['name']} on {title(name)}'s device was unlocked whenever the updates went to "
                            f"install it, on {days} days (no passcode on it?): bugflow apps release {name} --install "
                            f"puts {main} on it now")
            continue
        go.append((name, udid))
    if not go:
        return False
    results = install(app, src, go, main, say=say, held=lock, how="update") or {}
    for name, _ in go:
        result = results.get(name, "")
        if result.startswith("installed"):
            release = os.path.join(state, f"release-{name}")
            if os.path.exists(release):
                os.remove(release)
            done_waiting(app, name)
            answered(app, name)
            notify(f"{app['name']} on {device_of(name)}: {main} at {short}")
        else:
            event(f"{app['name']} on {name}: {result or 'no result'}")
    return any(results.get(name, "").startswith("installed") for name, _ in go)


def paused():
    """When the owner paused the updates (`bugflow pause installs`), or None: launchd's passes are skipped meanwhile,
    and one going stops before its next app. Installs by hand still go."""
    path = os.path.join(HOME, "apps.paused")
    return (read_file(path) or "?") if os.path.exists(path) else None


def wake_in(seconds):
    """When the next `apps run --wake` goes ahead."""
    os.makedirs(HOME, exist_ok=True)
    write_lines(os.path.join(HOME, "apps.next"), [str(int(now() + seconds))])


def wake_due():
    """Whether `apps run --wake` should go ahead now: its time has come (give or take launchd's few seconds), or
    there's none, or it's further off than any pass sets (the clock moved back)."""
    try:
        at = int(read_file(os.path.join(HOME, "apps.next")) or "")
    except ValueError:
        return True
    return now() >= at - 10 or at - now() > WAKE_IDLE


def cmd_apps_run(args, say=print):
    wake = getattr(args, "wake", False)
    if wake and (paused() or not wake_due()):
        return 0   # resumed, a pass goes ahead at once if its time came meanwhile
    apps = [a for a in all_apps() if a.get("to") or a.get("mac") or a.get("server")]
    if not apps:
        say("No app has devices to update: bugflow apps add <checkout> --to <devices>")
        if wake:
            wake_in(WAKE_IDLE)
        return 0
    lock = Lock(os.path.join(HOME, "apps-run.lock"), "the updates")
    if not args.dry_run and not lock.acquire(0, say):
        return 0   # a pass still going (a long build): it sets the next wake when it ends
    acted = False
    if not args.dry_run:
        wake_in(WAKE_IDLE)
    try:
        known = paired()
        if known is None:
            say("devicectl couldn't list the devices: none counts as on the network")
        # What's on the devices some app goes to, for every app at once (and asked of each at most hourly).
        reached = {}
        for app in apps:
            try:
                reached.update(expand(app.get("to") or []))
            except Failure:
                pass   # update() says so for that app
        here = {name for name, udid in reached.items() if known and known.get(udid, ("", False))[1]}
        apps_on = inventory(sorted(reached.items()), here, args.dry_run)
        for app in [one for a in apps for one in ([server_app(a)] if a.get("server") else []) + variants(a)]:
            if wake and paused():
                break   # paused meanwhile: the app it was on finished, nothing more starts
            on = (MAC_KNOWN, mac_inventory(app)) if is_mac(app) else (known, apps_on)
            try:
                if is_server(app):
                    acted = update_server(app, args.dry_run, say) or acted
                    continue
                acted = update(app, on[0], args.dry_run, say, on[1]) or acted
            except Failure as failure:
                say(f"{app['name']}: {failure}")
                if not args.dry_run:
                    event(f"{app['name']}: {failure}")
        if acted:
            wake_in(WAKE_BUSY)
        return 0
    finally:
        lock.release()


def installs(app):
    """Every install of an app from installs.log, oldest first: [{at (seconds), device, branch, commit, version, how}].
    how: "update" or "hand"; on a line from before the log said, "update" if apps.log has the updates' notification of
    it (install_due's), else "hand". version is None on a line from before the log had it."""
    notified = None
    found = []
    for line in install_lines(app["repo"]):
        how = line["how"]
        if how is None:
            if notified is None:
                notified = {entry[20:] for entry in read_lines(os.path.join(HOME, "apps.log"))}
            text = f"{app.get('name')} on {title(line['device'])}'s device: {line['branch']} at {line['commit'][:7]}"
            how = "update" if text in notified else "hand"
        found.append({"at": epoch(line["when"]), "device": line["device"], "branch": line["branch"],
                      "commit": line["commit"], "version": line["version"], "how": how})
    return found


def build_commit(app, name, version):
    """The commit a device's build of the app was made from, as its last install from here logged it (without a
    "-dirty" mark: uncommitted changes on top still hold that commit), or None: no install from here, or the device's
    build number isn't that install's (from Xcode, say)."""
    last = last_install(app["repo"], name)
    if not last or (version and last[3] and version != last[3]):
        return None
    return last[2].split("-")[0]


_ANCESTORS = {}  # (checkout, build) → the commits `build` descends from: a commit's history never changes


def ancestors(checkout, build):
    """Every commit `build` descends from (itself too), full SHAs: one `git rev-list` (a few hundred commits take
    milliseconds), kept for each build, so devices on the same build ask once. Empty for a build this checkout doesn't
    have (not kept: a fetch may bring it)."""
    key = (checkout, build)
    if key not in _ANCESTORS:
        code, out = git(checkout, "rev-list", build, "--")
        if code != 0:
            return frozenset()
        _ANCESTORS[key] = frozenset(out.split())
    return _ANCESTORS[key]


def containing(checkout, commits, build, main=None):
    """Which of `commits` (full or short SHAs) the commit `build` has (each one it descends from), in `checkout`. The
    menubar asks about every listed fix of every repo at once, hundreds of them: a lookup in the build's ancestors
    each, not a git call each (a `merge-base --is-ancestor` apiece took the answer to over half a minute). `main`: the
    commit of main, for a device that's current (verdict()'s), which has every commit main has: those its build
    doesn't change nothing in the app."""
    if not build:
        return []
    has = ancestors(checkout, build) | (ancestors(checkout, main) if main else frozenset())
    return [c for c in commits if c in has or len(c) < 40 and any(a.startswith(c) for a in has)]


def report(app, apps_on, last_seen, known=None, contains=()):
    """An app's status as data (`apps status --json`): where each of its devices stands against the last fetch of
    main (no fetching, and devicectl only for which devices are on the network: the updates fetch, and look at what's
    on each device, every few minutes), and its installs. A device's state is verdict()'s, or "absent" when the last
    look found no developer build of the app on it, or "held" when its build is one the install log doesn't know (the
    updates leave it: install_due), or "waiting" when it's due but was unlocked when the updates went to install
    main (`since`: when they first found it so), or "unanswered" when it's due but couldn't say which build it has
    when they went to (`why`: what's in the way, reason()'s; `since`: when that began). `installed` and `version`
    are known_build()'s. `android`: an Android device (the menubar's short name for it). `reachable`: on the
    network now (`known`, paired()'s, asked as the report is made: a pass's view is up to 5 minutes old), so an
    install by hand (`apps release <device> --install`) can likely reach it now; only when devicectl can't say
    (`known` None), whether the updates saw it there within RECENT. `seen` is now when it's on the network now. `branch`: its last install's from here (a current one on a
    branch ahead of main is being tested), or None. `failed`: main's commit (short) when it didn't build or pass its
    tests, so no device gets it, with `failed_why` (failure_of()'s "build" or "signing") and `build_log`. `contains`:
    those of the given commits (a fix's merge commit, say) the device's build has (build_commit()'s), so the
    menubar can tell which devices have a fix. `had`: only on a device held by a build the install log doesn't know,
    those its last install from here had, so the menubar can tell what main has brought since, which that build keeps
    from it, from all it had before."""
    checkout = app["checkout"]
    main = default_branch(checkout)
    own = own_name(app)
    entry = {"name": app["name"], "repo": app["repo"], "checkout": checkout, "bundle_id": app["bundle_id"],
             "main": main, "updates": bool(app.get("to") or app.get("mac")), "own_name": own, "devices": [], "installs": installs(app)}
    code, target = git(checkout, "rev-parse", "--verify", "-q", f"origin/{main}")
    if code != 0:
        entry["error"] = f"no origin/{main} in {checkout}"
        return entry
    entry["commit"] = target
    state_path = state_dir(app["repo"])
    failure = failure_of(state_path, mark(app, target[:7]))
    if failure:
        entry.update(failed=target[:7], failed_why=failure, build_log=log_path(app))
    try:
        targets = [(MAC, MAC_UDID)] if is_mac(app) else targets_of(app)
    except Failure as failure:
        entry["error"] = str(failure)
        return entry
    for name, udid in targets:
        on = apps_on.get(name)
        has, version = known_build(app, name, on)
        here = bool(known) and known.get(udid, ("", False))[1]
        seen_at, last = now() if here else last_seen.get(name), last_install(app["repo"], name)
        # devicectl's answer, when it gives one, is the word: a phone that's locked in a pocket on this Mac's Wi-Fi is
        # still listed ("disconnected": no tunnel up, but there), so one it doesn't list has gone, or is too deeply
        # asleep for an install to reach. Only when it can't say does a pass's sighting within RECENT stand in.
        reachable = here if known is not None else bool(seen_at) and now() - seen_at <= RECENT
        on_icon, wanted, pending = names_on(app, name, on, own) if has else (None, None, None)
        device = {"name": name, "android": is_android(app), "installed": has, "version": version,
                  "checked": on.get("at") if on else None,
                  "shown": on_icon, "display_name": wanted, "pending_name": pending,
                  "seen": seen_at, "reachable": reachable, "branch": last[1] if last else None, "contains": []}
        if has is False:
            device.update(state="absent", why="no developer build of it", since=None)
        else:
            state, why, since = verdict(app, name, target, main)
            logged_state = state
            state, why = unlogged_hold(app, name, version, state, why)
            if state != logged_state:
                device["had"] = containing(checkout, contains, last[2].split("-")[0],
                                           target if logged_state == "current" else None)
            stuck = unanswered(app, name, target, seen_at) if state == "update" else None
            since_wait = waiting(app, name, target, seen_at) if state == "update" and not stuck else None
            if stuck:
                state, why, since = "unanswered", stuck[1], stuck[0]
            elif since_wait:
                state, why, since = "waiting", waiting_why(since_wait, name), since_wait
            device.update(state=state, why=why, since=since or None)
            # A current device has all of main, even what its build doesn't (main moved on only outside the app).
            device["contains"] = containing(checkout, contains, build_commit(app, name, version),
                                            target if state == "current" else None)
        entry["devices"].append(device)
    # This Mac and the Android devices are more of the app's devices. `failed` stays the iOS devices' own: the others'
    # rows say when their build is what failed.
    more = [(one, mac_inventory(one), MAC_KNOWN) if is_mac(one) else (one, apps_on, known)
            for one in (mac_app(app), android_app(app)) if one] if not app.get("platform") else []
    for one, on, known_ in more:
        found = report(one, on, last_seen, known_, contains)
        for device in found["devices"]:
            if found.get("failed") and device["state"] == "update":
                device["why"] = (f"{found['main']} at {found['failed']} "
                                 + ("couldn't be signed here" if found["failed_why"] == "signing" else
                                    "didn't build or pass its tests") + f" ({found['build_log']})")
        entry["devices"] += found["devices"]
    return entry


def status_json(contains=()):
    """Every app's report(), each with an `error` instead if it can't be read. devicectl's list of devices is asked
    once for all of them (it wakes no device, and answers in well under a second; 10 seconds at most, so the menubar's
    refresh never waits long): it decides `reachable`, and only when it can't say does that go by the last pass."""
    apps_on = inventory([], set(), True)
    known = paired(connecting=True, timeout=10)
    try:
        with open(os.path.join(HOME, "devices.seen")) as f:
            last_seen = json.load(f)
    except (OSError, ValueError):
        last_seen = {}
    out = []
    for app in all_apps():
        try:
            out.append(report(app, apps_on, last_seen, known, contains))
        except Failure as failure:
            out.append({"name": app.get("name", "?"), "repo": app.get("repo", "?"),
                        "checkout": app.get("checkout", ""), "updates": bool(app.get("to") or app.get("mac")), "devices": [],
                        "installs": installs(app), "error": str(failure)})
    return out


def cmd_apps_status(args):
    if getattr(args, "json", False):
        print(json.dumps(status_json(getattr(args, "contains", None) or ()), indent=1))
        return 0
    apps = all_apps()
    if not apps:
        print("No apps yet: bugflow apps add <checkout> [--to <devices>]")
        return 0
    since = paused()
    if since:
        print(f"The updates are paused (since {since}): bugflow resume installs")
    manual = [a for a in apps if not a.get("to") and not a.get("mac") and not a.get("server")]
    for app in manual:
        print(f"{app['name']}: installed by hand only (bugflow apps add {app['checkout']} --to <devices>)")
    cmd_apps_run(argparse.Namespace(dry_run=True))
    events = read_lines(os.path.join(HOME, "apps.log"))[-8:]
    if events:
        print("Last events:")
        for line in events:
            print(f"  {line}")
    return 0


# -------------------------------------------------------------------------------------------------------------- main

def parser():
    top = argparse.ArgumentParser(prog="bugflow", description="Development builds on the family's devices.")
    sub = top.add_subparsers(dest="area")
    dev = sub.add_parser("devices").add_subparsers(dest="action")
    dev.add_parser("list")
    add = dev.add_parser("add")
    add.add_argument("name")
    add.add_argument("udid")
    add.add_argument("groups", nargs="?")
    dev.add_parser("remove").add_argument("name")
    apps = sub.add_parser("apps").add_subparsers(dest="action")
    status = apps.add_parser("status")
    status.add_argument("--json", action="store_true")
    status.add_argument("--contains", nargs="*", default=[], metavar="COMMIT")
    add = apps.add_parser("add")
    add.add_argument("checkout")
    add.add_argument("--to")
    add.add_argument("--scheme")
    add.add_argument("--dir", metavar="FOLDER")
    add.add_argument("--mac", metavar="SCHEME")
    add.add_argument("--android", metavar="FOLDER")
    add.add_argument("--server", metavar="FOLDER")
    add.add_argument("--test")
    apps.add_parser("remove").add_argument("checkout")
    inst = apps.add_parser("install")
    inst.add_argument("devices", nargs="*")
    inst.add_argument("--launch", action="store_true")
    inst.add_argument("--wait", type=int, default=3)
    inst.add_argument("--no-build", action="store_true")
    apps.add_parser("compile").add_argument("directory")
    for action in ("hold", "release"):
        hold = apps.add_parser(action)
        hold.add_argument("devices", nargs="+")
        hold.add_argument("--app")
        if action == "release":
            hold.add_argument("--install", action="store_true")
    name = apps.add_parser("name")
    name.add_argument("device", nargs="?")
    name.add_argument("name", nargs="?")
    name.add_argument("--clear", action="store_true")
    name.add_argument("--app")
    run_ = apps.add_parser("run")
    run_.add_argument("--dry-run", action="store_true")
    run_.add_argument("--wake", action="store_true")
    return top


def main(argv):
    args = parser().parse_args(argv[1:])
    try:
        if args.area == "devices":
            return cmd_devices(argparse.Namespace(**dict(vars(args), action=args.action or "list")))
        if args.area == "apps":
            action = args.action or "status"
            if action in ("hold", "release"):
                return cmd_hold(args, action == "hold")
            return {"status": cmd_apps_status, "add": cmd_apps_add, "remove": cmd_apps_remove,
                    "install": cmd_apps_install, "compile": cmd_apps_compile, "name": cmd_apps_name, "run": cmd_apps_run}[action](args)
    except Failure as failure:
        print(f"bugflow: {failure}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
