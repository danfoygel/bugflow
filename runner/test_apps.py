"""Tests for runner/apps.py: python3 -m unittest discover runner (no devices, Xcode or GitHub: those are replaced;
git is real, in a temporary directory)."""
import atexit
import json
import os
import re
import socket
import threading
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apps  # noqa: E402


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True).stdout.strip()


def quiet(fn, *args):
    with redirect_stdout(StringIO()):
        return fn(*args)


def quiet_out(fn, *args):
    """What fn printed."""
    out = StringIO()
    with redirect_stdout(out):
        fn(*args)
    return out.getvalue()


def commit(repo, name):
    with open(os.path.join(repo, name), "w") as f:
        f.write(name)
    sh(repo, "git", "add", name)
    sh(repo, "git", "commit", "-qm", name)
    return sh(repo, "git", "rev-parse", "--short", "HEAD")


_demo = None


def demo():
    """Base's repo, made once a run (each test copies it: making it, a dozen git commands, was most of this file's
    time): a temporary directory with origin (me/demo.git, main: a, then b; feature: a, then f) and its clone (demo,
    on main), and those commits."""
    global _demo
    if _demo is None:
        tmp = tempfile.mkdtemp()
        atexit.register(shutil.rmtree, tmp, True)
        origin = os.path.join(tmp, "me", "demo.git")
        os.makedirs(origin)
        sh(origin, "git", "init", "-q", "--bare", "-b", "main")
        co = os.path.join(tmp, "demo")
        sh(tmp, "git", "clone", "-q", origin, co)
        for key, value in (("user.email", "t@example.com"), ("user.name", "T"), ("commit.gpgsign", "false")):
            sh(co, "git", "config", key, value)
        sh(co, "git", "checkout", "-qb", "main")
        a = commit(co, "a")
        sh(co, "git", "push", "-q", "origin", "main")
        sh(co, "git", "checkout", "-qb", "feature")
        f = commit(co, "f")
        sh(co, "git", "push", "-q", "origin", "feature")
        sh(co, "git", "checkout", "-q", "main")
        b = commit(co, "b")
        sh(co, "git", "push", "-q", "origin", "main")
        sh(co, "git", "fetch", "-q")
        _demo = {"dir": tmp, "origin": origin, "a": a, "f": f, "b": b,
                 "target": sh(co, "git", "rev-parse", "origin/main")}
    return _demo


class Base(unittest.TestCase):
    """A temporary $BUGFLOW_HOME with three devices, and a repo whose origin has main (a, then b) and a branch
    `feature` (a, then f) that isn't in main."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = {name: getattr(apps, name) for name in
                      ("HOME", "pr_state", "paired", "installed_version", "locked", "attempt", "build", "notify",
                       "sleep", "run", "coming_up", "resign")}
        apps.HOME = os.path.join(self.tmp, "home")
        apps.sleep = lambda seconds: None
        apps.coming_up = lambda udid: False
        self.notes = []
        apps.notify = lambda text, target=None: self.notes.append(text)
        apps.pr_state = lambda repo, branch: self.prs.get(branch, (None, None))
        self.prs = {}
        os.makedirs(apps.HOME)
        apps.write_lines(os.path.join(apps.HOME, "devices"), [
            "dan 00008150-AAAA0000000000000 parents",
            "sam 00008130-BBBB0000000000000 kids",
            "lee 00008110-CCCC0000000000000 kids,family  # the old phone",
        ])
        repo = demo()
        for name in ("me", "demo"):
            shutil.copytree(os.path.join(repo["dir"], name), os.path.join(self.tmp, name), symlinks=True)
        self.co = os.path.join(self.tmp, "demo")
        # The copy's origin is its own, not the one it was copied from (which every test would push to).
        config = os.path.join(self.co, ".git", "config")
        with open(config) as f:
            text = f.read()
        self.assertIn(repo["origin"], text)
        with open(config, "w") as f:
            f.write(text.replace(repo["origin"], os.path.join(self.tmp, "me", "demo.git")))
        self.a, self.f, self.b, self.target = repo["a"], repo["f"], repo["b"], repo["target"]
        self.app = {"repo": "me/demo", "checkout": self.co, "name": "Demo", "scheme": "Demo", "project": "Demo.xcodeproj",
                    "xcodegen": False, "product": "Demo.app", "bundle_id": "me.demo", "to": ["kids"]}
        apps.save_app(self.app)

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(apps, name, value)

    def log(self, device, branch, commit_, version="", when="2026-11-20 10:00:00"):
        with open(os.path.join(apps.HOME, "installs.log"), "a") as f:
            f.write(f"{when} me--demo {device} {branch} {commit_} {version}".rstrip() + "\n")

    def verdict(self, device="sam"):
        return apps.verdict(self.app, device, self.target, "main")


class DeviceTests(Base):
    def test_names_groups_and_all(self):
        self.assertEqual([n for n, _ in apps.expand(["kids"])], ["sam", "lee"])
        self.assertEqual([n for n, _ in apps.expand(["family,dan"])], ["dan", "lee"])
        self.assertEqual(len(apps.expand(["all", "sam"])), 3)
        self.assertEqual(apps.expand(["lee"]), [("lee", "00008110-CCCC0000000000000")])

    def test_unknown_device(self):
        with self.assertRaisesRegex(apps.Failure, 'no device or group "pat"'):
            apps.expand(["pat"])

    def test_add_replaces_and_remove(self):
        apps.paired = lambda: {}
        args = dict(action="add", name="sam", udid="00008130-DDDD0000000000000", groups="kids,family")
        quiet(apps.cmd_devices, apps.argparse.Namespace(**args))
        self.assertIn(("sam", "00008130-DDDD0000000000000", ["kids", "family"]), apps.devices())
        self.assertEqual(len(apps.devices()), 3)
        quiet(apps.cmd_devices, apps.argparse.Namespace(action="remove", name="dan"))
        self.assertEqual([d[0] for d in apps.devices()], ["lee", "sam"])
        with self.assertRaises(apps.Failure):
            quiet(apps.cmd_devices, apps.argparse.Namespace(action="add", name="Bad Name", udid="x", groups=None))

    def test_paired_reads_devicectl(self):
        listing = {"result": {"devices": [
            {"hardwareProperties": {"udid": "U1", "reality": "physical"}, "deviceProperties": {"name": "Phone"},
             "connectionProperties": {"tunnelState": "disconnected"}},
            {"hardwareProperties": {"udid": "U2", "reality": "physical"}, "deviceProperties": {"name": "Away"},
             "connectionProperties": {"tunnelState": "unavailable"}},
            {"hardwareProperties": {"udid": "U3", "reality": "physical"}, "deviceProperties": {"name": "Waking"},
             "connectionProperties": {"tunnelState": "connecting"}},
            {"hardwareProperties": {"udid": "S1", "reality": "simulated"}, "connectionProperties": {}},
        ]}}
        saved = apps.devicectl_json
        apps.devicectl_json = lambda args, timeout: (0, "", listing)
        try:
            # The updates wait for a connecting tunnel to be up; the menubar's Install now counts it.
            self.assertEqual(apps.paired(), {"U1": ("Phone", True), "U2": ("Away", False), "U3": ("Waking", False)})
            self.assertEqual(apps.paired(connecting=True)["U3"], ("Waking", True))
            self.assertTrue(self.saved["coming_up"]("U3"))
            self.assertFalse(self.saved["coming_up"]("U1"))
            self.assertFalse(self.saved["coming_up"]("nope"))
        finally:
            apps.devicectl_json = saved

    def test_developer_builds_only(self):
        listing = {"result": {"apps": [
            {"bundleIdentifier": "me.dev", "bundleVersion": "540", "builtByDeveloper": True},
            {"bundleIdentifier": "me.store", "bundleVersion": "3", "builtByDeveloper": False},   # the App Store's
            {"bundleIdentifier": "me.old", "bundleVersion": 7},                                # no flag: a dev build
        ]}}
        self.assertEqual(apps.developer_apps(listing), {"me.dev": "540", "me.old": "7"})
        saved = apps.devicectl_json
        apps.devicectl_json = lambda args, timeout: (0, "", listing)
        try:
            self.assertEqual(apps.installed_version("U", "me.store")[0], "none")
            self.assertEqual(apps.installed_version("U", "me.dev")[0], "540")
        finally:
            apps.devicectl_json = saved

    def test_inventory_asks_only_devices_here_and_not_when_dry(self):
        asked = []
        saved = apps.device_apps
        apps.device_apps = lambda udid: asked.append(udid) or {"me.demo": "5"}
        try:
            targets = [(n, u) for n, u, _ in apps.devices()]
            self.assertEqual(apps.inventory(targets, {"sam"}, dry=True), {})
            self.assertEqual(asked, [])
            found = apps.inventory(targets, {"sam"}, dry=False)
            self.assertEqual(asked, ["00008130-BBBB0000000000000"])
            self.assertEqual(found["sam"]["apps"], {"me.demo": "5"})
            self.assertEqual(apps.inventory(targets, set(), dry=True)["sam"]["apps"], {"me.demo": "5"})   # kept
            apps.inventory(targets, {"sam"}, dry=False)
            self.assertEqual(len(asked), 1)                  # not asked again within the hour
            apps.inventory(targets, {"sam"}, dry=False, max_age=0)
            self.assertEqual(len(asked), 2)                  # an old answer is asked again
        finally:
            apps.device_apps = saved

    def test_an_empty_answer_that_contradicts_the_last_look_waits_an_hour(self):
        # devicectl sometimes answers a phone on Wi-Fi with no apps, as a success. It doesn't count until it's been
        # empty pass after pass for an hour: till then the last look stands, and every pass asks again.
        answer, clock = [{"me.demo": "5"}], [apps.epoch("2026-11-20 09:00:00")]
        saved = (apps.device_apps, apps.now)
        apps.device_apps = lambda udid: answer[0]
        apps.now = lambda: clock[0]
        demo = {"bundle_id": "me.demo", "repo": "me/demo"}
        sam = [("sam", "00008130-BBBB0000000000000")]
        try:
            apps.inventory(sam, {"sam"}, dry=False)
            answer[0], clock[0] = {}, clock[0] + 3600
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]
            self.assertEqual(found["apps"], {"me.demo": "5"})                  # not believed
            self.assertEqual(found["empty_since"], clock[0])
            self.assertTrue(apps.has_app(demo, found))
            clock[0] += 600
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]             # asked again, 10 minutes on
            self.assertEqual((found["apps"], found["empty_since"]), ({"me.demo": "5"}, clock[0] - 600))
            answer[0] = {"me.demo": "5"}
            clock[0] += 600
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]             # back: the empty one forgotten
            self.assertEqual(found, {"at": clock[0], "apps": {"me.demo": "5"}})
            # Two empty answers an hour or more apart, the phone away in between: not one run, so not believed.
            answer[0], clock[0] = {}, clock[0] + 3600
            apps.inventory(sam, {"sam"}, dry=False)
            clock[0] += 6 * 3600
            apps.inventory(sam, set(), dry=False)                              # away: not asked
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]
            self.assertEqual((found["apps"], found["empty_since"]), ({"me.demo": "5"}, clock[0]))   # started over
            # Empty pass after pass for an hour: believed.
            for _ in range(5):
                clock[0] += 600
                self.assertEqual(apps.inventory(sam, {"sam"}, dry=False)["sam"]["apps"], {"me.demo": "5"})
            clock[0] += 600
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]
            self.assertEqual(found, {"at": clock[0], "apps": {}})
            self.assertFalse(apps.has_app(demo, found))
            # Empty again, and nothing since says otherwise: believed at once.
            clock[0] += 3600
            self.assertEqual(apps.inventory(sam, {"sam"}, dry=False)["sam"], {"at": clock[0], "apps": {}})
            # An install from here since the last look says otherwise.
            self.log("sam", "main", self.a, "30", when=apps.stamp(clock[0] + 60))
            clock[0] += 3600
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]
            self.assertEqual(found["at"], clock[0] - 3600)
            self.assertEqual(apps.known_build(demo, "sam", found), (True, "30"))
            # Never looked at, but installed on: an empty answer isn't a look yet.
            os.remove(os.path.join(apps.HOME, "devices.apps"))
            found = apps.inventory(sam, {"sam"}, dry=False)["sam"]
            self.assertEqual(found, {"empty_since": clock[0], "empty_last": clock[0]})
            self.assertIsNone(apps.has_app(demo, found))
            # A device with no install from here and no look: an empty answer is believed.
            lee = [("lee", "00008110-CCCC0000000000000")]
            self.assertEqual(apps.inventory(lee, {"lee"}, dry=False)["lee"], {"at": clock[0], "apps": {}})
        finally:
            apps.device_apps, apps.now = saved

    def test_a_pass_asks_only_devices_an_app_goes_to(self):
        asked, passes = [], []
        saved = (apps.device_apps, apps.update)
        apps.device_apps = lambda udid: asked.append(udid) or {}
        apps.update = lambda app, known, dry, say, apps_on: passes.append(app["name"])
        apps.paired = lambda: {u: ("", True) for _, u, _ in apps.devices()}   # everyone's here
        try:
            quiet(apps.cmd_apps_run, apps.argparse.Namespace(dry_run=False))
        finally:
            apps.device_apps, apps.update = saved
        self.assertEqual(passes, ["Demo"])
        self.assertEqual(sorted(asked), ["00008110-CCCC0000000000000", "00008130-BBBB0000000000000"])   # not dan

    def test_wake_comes_a_minute_after_a_pass_that_acted_and_five_after_one_that_did_not(self):
        clock, acts, passes = [1000.0], [True], []
        saved = (apps.device_apps, apps.update, apps.now)
        apps.device_apps = lambda udid: {}
        apps.update = lambda app, known, dry, say, apps_on: passes.append(clock[0]) or acts[0]
        apps.now = lambda: clock[0]
        apps.paired = lambda: {}
        wake = apps.argparse.Namespace(dry_run=False, wake=True)
        next_at = lambda: int(apps.read_file(os.path.join(apps.HOME, "apps.next")))   # noqa: E731
        try:
            quiet(apps.cmd_apps_run, wake)              # none set yet: due
            self.assertEqual((passes, next_at()), ([1000.0], 1060))
            clock[0] = 1030
            quiet(apps.cmd_apps_run, wake)              # not due: nothing
            self.assertEqual(len(passes), 1)
            clock[0] = 1055                             # launchd's few seconds early still counts
            acts[0] = False
            quiet(apps.cmd_apps_run, wake)
            self.assertEqual((len(passes), next_at()), (2, 1355))
            clock[0] = 1300
            quiet(apps.cmd_apps_run, wake)              # five minutes after a pass that did nothing
            self.assertEqual(len(passes), 2)
            clock[0] = 1355
            quiet(apps.cmd_apps_run, wake)
            self.assertEqual(len(passes), 3)
            clock[0] = 0                                # the clock went back: further off than any pass sets
            quiet(apps.cmd_apps_run, wake)
            self.assertEqual(len(passes), 4)
            quiet(apps.cmd_apps_run, apps.argparse.Namespace(dry_run=False))   # by hand: whenever
            self.assertEqual(len(passes), 5)
        finally:
            apps.device_apps, apps.update, apps.now = saved

    def test_a_pause_skips_launchds_passes_and_stops_one_going_before_its_next_app(self):
        passes = []
        saved = (apps.device_apps, apps.update, apps.all_apps)
        demo = apps.all_apps()[0]
        apps.all_apps = lambda: [demo, dict(demo, name="Other")]
        apps.device_apps = lambda udid: {}
        apps.paired = lambda: {}
        paused = os.path.join(apps.HOME, "apps.paused")
        wake = apps.argparse.Namespace(dry_run=False, wake=True)
        try:
            apps.write_lines(paused, ["2026-12-04 10:00:00"])
            self.assertEqual(apps.paused(), "2026-12-04 10:00:00")
            apps.update = lambda app, known, dry, say, apps_on: passes.append(app["name"])
            quiet(apps.cmd_apps_run, wake)
            self.assertEqual(passes, [])
            self.assertFalse(os.path.exists(os.path.join(apps.HOME, "apps.next")))   # resumed, it goes at once
            quiet(apps.cmd_apps_run, apps.argparse.Namespace(dry_run=False))   # by hand: still goes
            self.assertEqual(passes, ["Demo", "Other"])
            os.remove(paused)
            self.assertIsNone(apps.paused())
            # Paused as the pass goes: the app it's on finishes, the next doesn't start.
            passes.clear()
            os.remove(os.path.join(apps.HOME, "apps.next"))   # due
            apps.update = lambda app, known, dry, say, apps_on: passes.append(app["name"]) or apps.write_lines(paused, ["x"])
            quiet(apps.cmd_apps_run, wake)
            self.assertEqual(passes, ["Demo"])
        finally:
            apps.device_apps, apps.update, apps.all_apps = saved

    def test_reasons(self):
        self.assertEqual(apps.reason("ERROR: The device is locked (10003)"), "locked: unlock it")
        # A restarted phone, still locked: its error says locked too, but unlocking it once is what's needed.
        self.assertEqual(apps.reason("ERROR: The developer disk image could not be mounted on this device. "
                                     "(com.apple.dt.CoreDeviceError error 12040 (0x2F08))\n"
                                     "  The operation failed because the device was still locked. (error 10003)"),
                         "its developer disk image isn't mounted (restarted?), which needs it unlocked: "
                         "unlock it once on Wi-Fi")
        # Any other disk-image trouble (the tunnel dropped mid-mount) isn't fixed by unlocking it.
        self.assertEqual(apps.reason("ERROR: The developer disk image could not be mounted on this device. (12040)\n"
                                     "  NWError: connection reset"), "connection dropped")
        self.assertEqual(apps.reason("Failed to load the developer disk image services"), "connection dropped")
        self.assertEqual(apps.reason("error 4016"), "not answering: wake it, same Wi-Fi, or a cable")
        self.assertEqual(apps.reason("Connection reset by peer"), "connection dropped")
        self.assertEqual(apps.reason("ERROR: The device disconnected immediately after connecting. "
                                     "(com.apple.dt.CoreDeviceError error 4000 (0xFA0))\n"
                                     "       DeviceIdentifier = 83D46872-267D-58F5-931E-8298741C5F05"),
                         "connection dropped")
        self.assertEqual(apps.reason("something\nInstall failed: no space"), "Install failed: no space")


class SchemeTests(unittest.TestCase):
    def test_choose_scheme(self):
        self.assertEqual(apps.choose_scheme("Rootine", ["Rootine", "RootineWatch", "RootineUITests"]), "Rootine")
        self.assertEqual(apps.choose_scheme("Proj", ["App", "AppWatch", "AppTests"]), "App")
        self.assertIsNone(apps.choose_scheme("Proj", ["One", "Two"]))

    def test_json_beside_xcodebuild_log_lines(self):
        # What Packyderm's -showBuildSettings gave: a log line with brackets of its own before the JSON.
        out = ("2026-11-30 13:13:36.050 xcodebuild[58769:1052965] [MT] IDERunDestination: Supported platforms "
               "for the buildables in the current scheme is empty.\n"
               '[\n  {\n    "buildSettings" : {"PRODUCT_TYPE" : "x"},\n    "target" : "Packyderm"\n  }\n]\n'
               "** something after **\n")
        self.assertEqual(apps.json_in(out, "[")[0]["target"], "Packyderm")
        self.assertEqual(apps.json_in('note {x}\n{"project": {"name": "P"}}\n', "{")["project"]["name"], "P")
        with self.assertRaises(ValueError):
            apps.json_in("xcodebuild: error: no such scheme [Foo]\n", "[")


class PrepareTests(Base):
    """prepare: the owner's Swift packages updated before a build, every other package left where it's pinned, and
    all of it as it was when they can't be resolved."""

    MINE, THEIRS = "https://github.com/me/bugfiler", "https://github.com/apple/swift-argument-parser"

    def setUp(self):
        super().setUp()
        self.saved_owner = apps.bugflow.repo_owner
        apps.bugflow.repo_owner = lambda directory: "me"   # the test origin is a local path
        self.pins = os.path.join(self.co, "Demo.xcodeproj", "project.xcworkspace", "xcshareddata", "swiftpm",
                                 "Package.resolved")
        os.makedirs(os.path.dirname(self.pins))
        self.write(self.pins, {self.MINE: "1.0.0", self.THEIRS: "1.2.0"})
        self.state = os.path.join(self.co, "build", "SourcePackages", "workspace-state.json")
        os.makedirs(os.path.dirname(self.state))
        with open(self.state, "w") as f:
            f.write("old")
        self.calls, self.fail = [], False

        def run(cmd, cwd=None, timeout=600):
            self.calls.append(cmd[:2])
            if self.fail:
                return 1, "Failed to resolve dependencies: couldn't fetch"
            with open(self.pins) as f:
                pinned = {p["location"]: p["state"]["version"] for p in json.load(f)["pins"]}
            self.write(self.pins, dict(pinned, **{self.MINE: "1.1.0"}))   # what a resolve does: the newest of mine
            return 0, ""
        apps.run = run

    def tearDown(self):
        apps.bugflow.repo_owner = self.saved_owner
        super().tearDown()

    def write(self, path, versions):
        pins = [{"identity": loc.rsplit("/", 1)[-1], "location": loc, "state": {"version": v}}
                for loc, v in versions.items()]
        with open(path, "w") as f:
            json.dump({"pins": pins, "version": 3}, f)

    def versions(self):
        with open(self.pins) as f:
            return {p["identity"]: p["state"]["version"] for p in json.load(f)["pins"]}

    def test_updates_the_owners_packages_only(self):
        out = []
        self.assertEqual(apps.prepare(self.app, self.co, say=out.append), ["bugfiler 1.0.0 → 1.1.0"])
        self.assertEqual(self.calls, [["xcodebuild", "-resolvePackageDependencies"]])
        self.assertEqual(self.versions(), {"bugfiler": "1.1.0", "swift-argument-parser": "1.2.0"})
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual(out, ["Swift packages updated: bugfiler 1.0.0 → 1.1.0"])

    def test_a_resolve_that_fails_leaves_the_versions_it_had(self):
        self.fail = True
        out = []
        self.assertEqual(apps.prepare(self.app, self.co, say=out.append), [])
        self.assertEqual(self.versions(), {"bugfiler": "1.0.0", "swift-argument-parser": "1.2.0"})
        with open(self.state) as f:
            self.assertEqual(f.read(), "old")
        self.assertIn("building with the versions it had", out[0])

    def test_nothing_of_the_owners_nothing_to_do(self):
        self.write(self.pins, {self.THEIRS: "1.2.0"})
        self.assertEqual(apps.prepare(self.app, self.co, say=lambda _: None), [])
        self.assertEqual((self.calls, os.path.exists(self.state)), ([], True))

    def test_a_tracked_package_resolved_is_the_repos_choice(self):
        sh(self.co, "git", "add", "-f", self.pins)
        self.assertEqual(apps.prepare(self.app, self.co, say=lambda _: None), [])
        self.assertEqual((self.calls, self.versions()["bugfiler"]), ([], "1.0.0"))


class VerdictTests(Base):
    def test_which_fixes_a_build_contains(self):
        # The menubar asks which devices have a fix: its merge commit is in the build the device's last install put on.
        self.log("sam", "main", self.a, "11")
        self.assertEqual(apps.build_commit(self.app, "sam", "11"), self.a)
        self.assertEqual(apps.containing(self.co, [self.a, self.b, self.f], apps.build_commit(self.app, "sam", "11")),
                         [self.a])
        self.log("sam", "feature", self.f + "-dirty", "12")
        self.assertEqual(apps.containing(self.co, [self.a, self.b, self.f], apps.build_commit(self.app, "sam", "12")),
                         [self.a, self.f])
        # A build the log doesn't know (from Xcode) has none of them, as far as bugflow can tell; nor does no install.
        self.assertIsNone(apps.build_commit(self.app, "sam", "99"))
        self.assertIsNone(apps.build_commit(self.app, "lee", None))
        self.assertEqual(apps.containing(self.co, [self.a], None), [])
        # A commit this checkout hasn't fetched isn't in it, nor is anything in a build it hasn't.
        self.assertEqual(apps.containing(self.co, ["0" * 40], self.b), [])
        self.assertEqual(apps.containing(self.co, [self.a], "0" * 40), [])
        # A short SHA (a "✅ Fixed" marker's) is found by its prefix; the build itself counts.
        self.assertEqual(apps.containing(self.co, [self.a[:7], self.f[:7]], self.a), [self.a[:7]])
        self.assertEqual(apps.containing(self.co, [self.b], self.b), [self.b])

    def test_containing_asks_git_once_a_build(self):
        # Hundreds of fixes against each device: one rev-list per build, not a git call per fix.
        self.log("sam", "main", self.b, "11")
        calls = []
        apps._ANCESTORS.clear()
        real = apps.git
        apps.git = lambda *a: calls.append(a) or real(*a)
        try:
            for _ in range(2):
                apps.containing(self.co, [self.a, self.b, self.f, "0" * 40] * 50, self.b)
        finally:
            apps.git = real
        self.assertEqual(len(calls), 1)

    def test_no_record_is_held_until_released(self):
        # It may have a build being tested from Xcode or another tool.
        self.assertEqual(self.verdict()[0], "held")
        quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["sam"], app=self.co), False)
        self.assertEqual(self.verdict()[:2], ("update", "released (no install from here on record)"))

    def test_main_behind_and_current(self):
        self.log("sam", "main", self.a)
        self.assertEqual(self.verdict()[:2], ("update", f"has main at {self.a}"))
        self.log("sam", "main", self.b, "12")
        self.assertEqual(self.verdict()[0], "current")

    def test_branch_with_open_pr_is_held(self):
        self.log("sam", "feature", self.f, "11")
        self.prs["feature"] = ("OPEN", 7)
        state, why, since = self.verdict()
        self.assertEqual((state, why), ("held", "testing feature (PR #7) since 2026-11-20"))
        self.assertGreater(since, 0)

    def test_branch_pr_merged_or_closed(self):
        self.log("sam", "feature", self.f)
        for pr, word in ((("MERGED", 7), "merged"), (("CLOSED", 8), "closed")):
            self.prs["feature"] = pr
            self.assertEqual(self.verdict()[:2], ("update", f"feature's PR #{pr[1]} {word}"))

    def test_branch_without_pr(self):
        self.log("sam", "feature", self.f)
        self.assertEqual(self.verdict()[0], "held")      # the branch is still there
        self.log("sam", "gone-branch", self.f)
        self.assertEqual(self.verdict()[:2], ("update", "gone-branch is gone"))

    def test_github_unreadable_holds(self):
        self.log("sam", "feature", self.f)
        apps.pr_state = lambda repo, branch: None
        self.assertEqual(self.verdict()[0], "held")

    def test_branch_merged_into_main(self):
        sh(self.co, "git", "merge", "-q", "--no-edit", "origin/feature")
        sh(self.co, "git", "push", "-q", "origin", "main")
        sh(self.co, "git", "fetch", "-q")
        self.target = sh(self.co, "git", "rev-parse", "origin/main")
        self.log("sam", "feature", self.f)
        self.prs["feature"] = ("OPEN", 7)   # in main even before GitHub says merged
        self.assertEqual(self.verdict()[:2], ("update", f"feature ({self.f}) is in main"))

    def move_main(self, *paths):
        """A commit on origin's main changing `paths` (folders made as needed), fetched: main's new commit."""
        for path in paths:
            os.makedirs(os.path.dirname(os.path.join(self.co, path)), exist_ok=True)
            with open(os.path.join(self.co, path), "w") as f:
                f.write(path)
        sh(self.co, "git", "add", *paths)
        sh(self.co, "git", "commit", "-qm", "move")
        sh(self.co, "git", "push", "-q", "origin", "main")
        sh(self.co, "git", "fetch", "-q")
        self.target = sh(self.co, "git", "rev-parse", "origin/main")
        return self.target

    def test_main_moved_only_outside_the_app(self):
        # A workflow, the README: building main again would install the same app, so the device is current.
        self.log("sam", "main", self.target, "12")
        self.move_main(".github/workflows/audit.yml", ".claude/settings.json")
        self.move_main("README.md", "CLAUDE.md")
        self.assertEqual(self.verdict()[:2],
                         ("current", f"has {self.b} (main), and main since changes nothing in the app"))
        # Markdown below the top may be bundled in the app, as is anything else.
        build = self.b
        for path in ("Demo/Help.md", "Demo/App.swift"):
            with self.subTest(path=path):
                self.move_main(path)
                self.assertEqual(self.verdict()[:2], ("update", f"has main at {build[:7]}"))
                self.log("sam", "main", self.target, "13")
                build = self.target
        # A rename into .github/ takes a file out of the app: that's a change to it.
        sh(self.co, "git", "mv", "Demo/App.swift", ".github/App.swift")
        sh(self.co, "git", "commit", "-qm", "out")
        sh(self.co, "git", "push", "-q", "origin", "main")
        sh(self.co, "git", "fetch", "-q")
        self.target = sh(self.co, "git", "rev-parse", "origin/main")
        self.assertEqual(self.verdict()[0], "update")

    def test_a_file_the_project_names_is_part_of_the_app(self):
        # A comment naming it doesn't count; a project that bundles it, or a build script that reads it, does.
        def project(path, text):
            os.makedirs(os.path.dirname(os.path.join(self.co, path)) or self.co, exist_ok=True)
            with open(os.path.join(self.co, path), "w") as f:
                f.write(text)
            sh(self.co, "git", "add", path)
            sh(self.co, "git", "commit", "-qm", path)
            sh(self.co, "git", "push", "-q", "origin", "main")

        project("project.yml", "# Its notes are in README.md and .github/bugflow.md\ntargets: {}\n")
        project("Kit/Package.swift", "// See CLAUDE.md\nlet package = 1  // .claude too\n")
        project("Demo.xcodeproj/project.pbxproj", "A /* README.md in Resources */ = {isa = PBXBuildFile; };\n")
        build = self.move_main(".github/bugflow.md")
        self.log("sam", "main", build, "12")
        self.move_main("README.md", ".github/bugflow.md", "CLAUDE.md", ".claude/settings.json")
        self.assertEqual(self.verdict()[0], "current")
        for path, text in (("project.yml", "resources:\n  - path: README.md\n"),
                           ("Kit/Package.swift", 'resources: [.copy("../.github")]\n'),
                           # A URL's // isn't a comment: what follows it on the line still counts.
                           ("Kit/Package.swift", '.package(url: "https://example.com/kit"), .copy("../README.md")\n'),
                           ("Demo.xcodeproj/project.pbxproj", "A = {path = CLAUDE.md; };\n")):
            with self.subTest(path=path):
                sh(self.co, "git", "reset", "-q", "--hard", self.target)
                with open(os.path.join(self.co, path), "a") as f:
                    f.write(text)
                sh(self.co, "git", "commit", "-qam", "names it")
                named = sh(self.co, "git", "rev-parse", "HEAD")
                # The project's own change is an app change; the question is the file it names, changed after.
                self.assertTrue(apps.named_by_project(self.co, named, ["README.md", ".github/bugflow.md",
                                                                        "CLAUDE.md"]))
        self.assertFalse(apps.named_by_project(self.co, self.target, ["README.md", ".github/bugflow.md", "CLAUDE.md",
                                                                       ".claude/settings.json"]))

    def test_outside_the_app(self):
        for path in (".github/workflows/x.yml", ".claude/settings.json", "README.md", "CHANGELOG.MD"):
            self.assertTrue(apps.outside_app(path), path)
        for path in ("Demo/Help.md", "docs/guide.md", ".githubx", "project.yml", "Package.swift", ".github"):
            self.assertFalse(apps.outside_app(path), path)
        self.assertFalse(apps.app_unchanged(self.co, "0" * 40, self.b))   # git can't say

    def test_git_hooks_are_outside_the_app(self):
        for path in ("Tools/githooks/pre-push", ".githooks/pre-commit", "githooks/lib/names.sh"):
            self.assertTrue(apps.outside_app(path), path)
        for path in ("Tools/icons.py", "Tools/githooks", "Tools/githooks.py", "Tools/mygithooks/x"):
            self.assertFalse(apps.outside_app(path), path)
        # A build script beside the hooks doesn't make them part of the app.
        with open(os.path.join(self.co, "project.yml"), "w") as f:
            f.write('script: python3 "$SRCROOT/Tools/OwnApps/own_apps.py"   # not Tools/githooks\n')
        sh(self.co, "git", "add", "project.yml")
        build = self.move_main("Tools/OwnApps/own_apps.py")
        self.log("sam", "main", build, "12")
        self.move_main("Tools/githooks/pre-push", "CLAUDE.md")
        self.assertEqual(self.verdict()[0], "current")
        self.move_main("Tools/OwnApps/more.py")
        self.assertEqual(self.verdict()[0], "update")

    def test_a_project_that_names_the_git_hooks(self):
        for text, named in (("path: Tools", True), ("path: ../Tools/", True), ("cp -R Tools/. out", True),
                            ("cp Tools/* out", True), ("cp Tools/git* out", True), ("cp Tools/$X out", True),
                            ("sh Tools/githooks/pre-push", True), ("path = Tools;", True),
                            ("sh Tools/icons.sh", False), ('sh "Tools/a/b.sh"', False), ("sh Tools/.x/y", False),
                            ("CreatedOnToolsVersion = 15.0;", False), ("path: Tools-old", False)):
            with self.subTest(text=text):
                with open(os.path.join(self.co, "project.yml"), "w") as f:
                    f.write(text + "\n")
                sh(self.co, "git", "add", "project.yml")
                sh(self.co, "git", "commit", "-qm", "project")
                self.assertEqual(apps.named_by_project(self.co, "HEAD", ["Tools/githooks/pre-push"]), named)

    def test_a_project_in_a_folder_of_its_own(self):
        # Another platform's app or a server beside it isn't part of the app, unless its project names it.
        self.assertTrue(apps.outside_app("relay/src/index.ts", "ios"))
        self.assertTrue(apps.outside_app("ios.md", "ios"))
        self.assertTrue(apps.outside_app("iosx/App.swift", "ios"))
        self.assertFalse(apps.outside_app("ios/App.swift", "ios"))
        self.assertFalse(apps.outside_app("ios/README.md", "ios"))
        self.app["dir"] = "ios"
        build = self.move_main("ios/App.swift", "ios/project.yml", "relay/index.ts")
        self.log("sam", "main", build, "12")
        with open(os.path.join(self.co, "relay", "index.ts"), "a") as f:
            f.write("more")
        sh(self.co, "git", "commit", "-qam", "relay")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.move_main("android/App.kt")
        self.assertEqual(self.verdict()[0], "current")
        del self.app["dir"]
        self.assertEqual(self.verdict()[0], "update")
        self.app["dir"] = "ios"
        with open(os.path.join(self.co, "ios", "project.yml"), "w") as f:
            f.write("sources:\n  - path: ../shared\n")
        sh(self.co, "git", "add", "-A")
        build = self.move_main("shared/A.swift")
        self.log("sam", "main", build, "13")
        self.move_main("shared/B.swift")
        self.assertEqual(self.verdict()[0], "update")

    def test_a_folder_that_names_what_is_outside_it(self):
        def write(path, text):
            os.makedirs(os.path.dirname(os.path.join(self.co, path)), exist_ok=True)
            with open(os.path.join(self.co, path), "w") as f:
                f.write(text)
            sh(self.co, "git", "add", path)
            sh(self.co, "git", "commit", "-qm", path)
            return sh(self.co, "git", "rev-parse", "HEAD")

        write("apps/ios/App.swift", 'let relay = "shared"\n')
        plain = write("shared/Core/Foo.swift", "1")
        after = write("shared/Core/Foo.swift", "2")
        self.assertTrue(apps.app_unchanged(self.co, plain, after, "apps/ios"))
        for path, text in (("apps/ios/A.xcworkspace/contents.xcworkspacedata",
                            '<FileRef location = "group:../../shared/Core.xcodeproj">'),
                           ("apps/ios/build.sh", 'cp "$SRCROOT/../../shared/x" .')):
            with self.subTest(path=path):
                before = write(path, text)
                after = write("shared/Core/Foo.swift", path)
                self.assertFalse(apps.app_unchanged(self.co, before, after, "apps/ios"))
                write(path, "")
        # A sibling below the same parent, named as the folder sees it.
        before = write("apps/kit/K.swift", "1")
        self.assertTrue(apps.app_unchanged(self.co, before, write("apps/kit/K.swift", "2"), "apps/ios"))
        before = write("apps/ios/build.sh", "cat ../kit/K.swift")
        self.assertFalse(apps.app_unchanged(self.co, before, write("apps/kit/K.swift", "3"), "apps/ios"))

    def test_a_folder_is_kept_as_git_spells_it(self):
        self.move_main("apps/iOS/project.yml")
        self.assertEqual([apps.as_git_spells(self.co, d) for d in ("apps/iOS", "Apps/ios", "ios")],
                         ["apps/iOS", "apps/iOS", None])

    def test_where_a_project_in_a_folder_builds(self):
        app = dict(self.app, dir="ios")
        self.assertEqual(apps.build_folder(app, "/r"), "/r/ios/build")
        self.assertEqual(apps.product_path(app, "/r"), "/r/ios/build/Build/Products/Debug-iphoneos/Demo.app")
        self.assertEqual(apps.product_path(self.app, "/r"), "/r/build/Build/Products/Debug-iphoneos/Demo.app")
        self.assertEqual([apps.project_folder("/r", d) for d in (".", "", "ios/", "./apps/ios")],
                         ["", "", "ios", "apps/ios"])
        for bad in ("/tmp", "..", "../x", "ios/../../x"):
            with self.assertRaisesRegex(apps.Failure, "--dir is a folder in"):
                apps.project_folder("/r", bad)
        self.move_main("ios/project.yml", "mac/M.xcodeproj/project.pbxproj",
                       "mac/M.xcodeproj/project.xcworkspace/contents.xcworkspacedata", "relay/index.ts")
        self.assertEqual(apps.project_folders(self.co), ["ios", "mac"])

    def test_detached_build_is_held(self):
        self.log("sam", "HEAD", self.f)
        self.assertEqual(self.verdict()[0], "held")

    def test_dirty_build_is_held_even_after_main_moves(self):
        # A new branch with edits but no commits: logged at main's commit, -dirty.
        self.log("sam", "fix-x", self.b + "-dirty")
        self.assertEqual(self.verdict()[0], "held")
        self.prs["fix-x"] = ("MERGED", 9)
        sh(self.co, "git", "commit", "-q", "--allow-empty", "-m", "c")
        sh(self.co, "git", "push", "-q", "origin", "main")
        sh(self.co, "git", "fetch", "-q")
        self.target = sh(self.co, "git", "rev-parse", "origin/main")
        state, why, _ = self.verdict()
        self.assertEqual(state, "held")   # not "fix-x is in main", nor its PR merged
        self.assertIn("uncommitted changes", why)
        self.log("lee", "main", self.b + "-dirty")       # from a checkout on main too
        self.assertEqual(self.verdict("lee")[0], "held")
        quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["sam"], app=self.co), False)
        self.assertEqual(self.verdict()[:2], ("update", "released from fix-x"))

    def test_full_and_short_hashes(self):
        full = sh(self.co, "git", "rev-parse", "origin/main")
        self.log("sam", "main", full, "12")
        self.assertEqual(self.verdict()[:2], ("current", f"has {full[:7]} (main)"))

    def test_hold_and_release(self):
        self.log("sam", "main", self.a)
        hold = apps.argparse.Namespace(devices=["sam"], app=self.co)
        quiet(apps.cmd_hold, hold, True)
        self.assertEqual(self.verdict()[0], "held")
        self.log("lee", "feature", self.f)
        self.prs["feature"] = ("OPEN", 7)
        quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["kids"], app=self.co), False)
        self.assertEqual(self.verdict("sam")[0], "update")
        self.assertEqual(self.verdict("lee")[:2], ("update", "released from feature"))
        # A new branch install after the release holds it again.
        self.log("lee", "feature", self.f, when="2026-11-30 12:00:00")
        self.assertEqual(self.verdict("lee")[0], "held")


class UpdateTests(Base):
    """apps.update with devices, builds and installs replaced."""

    def setUp(self):
        super().setUp()
        self.builds, self.installs, self.versions = [], [], {}
        self.here = {"00008130-BBBB0000000000000"}

        def build(app, src, say=print, prepared=False):
            head = sh(src, "git", "rev-parse", "HEAD")   # in full, as apps.build records it
            self.builds.append(head[:7])
            os.makedirs(apps.product_path(app, src), exist_ok=True)
            found = {"commit": head, "version": "42"}
            with open(os.path.join(src, "build", ".bugflow-built"), "w") as f:
                json.dump(found, f)
            return found

        def attempt(args, deadline):
            self.installs.append(args[args.index("--device") + 1])
            return True, ""

        apps.build = build
        apps.attempt = attempt
        apps.installed_version = lambda udid, bundle: (self.versions.get(udid, "1"), "")
        self.unlocked = set()   # devices in use; None for one that doesn't say
        apps.locked = lambda udid: None if udid in self.mute else udid not in self.unlocked
        self.mute = set()
        self.known = lambda: {u: ("", u in self.here) for _, u, _ in apps.devices()}

    def run_update(self, dry=False, apps_on=None):
        """One pass; every device has a developer build of the app unless apps_on says otherwise."""
        out = []
        if apps_on is None:
            apps_on = {name: {"at": time.time(), "apps": {"me.demo": "1"}} for name, _, _ in apps.devices()}
        apps.update(self.app, self.known(), dry, say=out.append, apps_on=apps_on)
        return out

    def test_builds_once_and_installs_on_a_device_that_is_here(self):
        self.log("sam", "main", self.a)
        self.log("lee", "main", self.a)
        out = self.run_update()
        self.assertEqual(self.builds, [self.b])
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])   # lee isn't on the network
        self.assertIn("Demo on Sam's device: main at " + self.b, self.notes)
        self.assertEqual(apps.last_install("me/demo", "sam")[1:], ("main", self.target, "42"))
        self.assertTrue(any("sam" in line and "update" in line for line in out))
        self.run_update()
        self.assertEqual(self.builds, [self.b])                          # built once
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])  # sam is current now

    def test_main_moved_only_outside_the_app_builds_nothing(self):
        self.log("sam", "main", self.target, "42")
        os.makedirs(os.path.join(self.co, ".github"))
        commit(self.co, ".github/audit.yml")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.assertFalse(apps.update(self.app, self.known(), False, say=[].append,
                                     apps_on={"sam": {"at": time.time(), "apps": {"me.demo": "42"}}}))
        self.assertEqual((self.builds, self.installs), ([], []))

    def test_says_whether_it_built_or_installed(self):
        self.log("sam", "main", self.a)
        say = [].append
        self.assertTrue(apps.update(self.app, self.known(), False, say=say,
                                    apps_on={"sam": {"at": time.time(), "apps": {"me.demo": "1"}}}))
        self.assertFalse(apps.update(self.app, self.known(), False, say=say,
                                     apps_on={"sam": {"at": time.time(), "apps": {"me.demo": "42"}}}))
        self.assertEqual(self.builds, [self.b])

    def test_a_failed_install_is_not_counted_as_doing_something(self):
        self.log("sam", "main", self.a)
        apps.attempt = lambda args, deadline: (False, "not answering")
        on = {"sam": {"at": time.time(), "apps": {"me.demo": "1"}}}
        say = [].append
        self.assertTrue(apps.update(self.app, self.known(), False, say=say, apps_on=on))    # built main
        self.assertFalse(apps.update(self.app, self.known(), False, say=say, apps_on=on))   # only the install, failed

    def test_dry_run_does_nothing(self):
        self.log("sam", "main", self.a)
        out = self.run_update(dry=True)
        self.assertEqual((self.builds, self.installs, self.notes), ([], [], []))
        self.assertIn(f"Demo: main at {self.b[:7]}", out)

    def test_held_device_is_left_alone_and_reminded(self):
        self.log("sam", "feature", self.f, "11")
        self.prs["feature"] = ("OPEN", 7)
        self.run_update()
        self.assertEqual(self.installs, [])
        self.assertTrue(any(note.startswith("Demo on Sam's device: testing feature") for note in self.notes))
        self.run_update()
        self.assertEqual(len([n for n in self.notes if "testing feature" in n]), 1)   # once a day

    def test_unlogged_build_is_left_alone_until_released(self):
        self.log("sam", "main", self.a, "30")
        self.versions["00008130-BBBB0000000000000"] = "1"   # from Xcode
        self.run_update()
        self.assertEqual(self.installs, [])
        self.assertTrue(any("doesn't know (build 1" in note for note in self.notes))
        quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["sam"], app=self.co), False)
        self.run_update()
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "release-sam")))

    def test_install_that_landed_though_devicectl_gave_up_is_not_held(self):
        # devicectl gave up on sam (the connection dropped at the end), but main's build 42 landed: not in the log,
        # yet no Xcode build either. The updates go on with it, and the status doesn't call it held.
        self.log("sam", "main", self.a, "30")
        self.versions["00008130-BBBB0000000000000"] = "30"
        apps.attempt = lambda args, deadline: (False, "not answering")
        self.run_update()
        self.assertEqual(self.builds, [self.b])
        self.assertEqual(apps.last_install("me/demo", "sam")[3], "30")   # the failure isn't logged
        self.versions["00008130-BBBB0000000000000"] = "42"                # but it landed
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))
        self.assertTrue(apps.unlogged(self.app, "sam", "1", "has main"))   # Xcode's still is
        apps.attempt = lambda args, deadline: (self.installs.append(args[args.index("--device") + 1]) or True, "")
        self.run_update()
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])
        self.assertFalse(any("doesn't know" in note for note in self.notes))

    def test_build_the_updates_installed_elsewhere_is_known(self):
        # From before main-builds was kept: the updates' line for another device says build 42 is main's.
        self.log("sam", "main", self.a, "30")
        self.assertTrue(apps.unlogged(self.app, "sam", "42", "has main"))
        with open(os.path.join(apps.HOME, "installs.log"), "a") as f:
            f.write(f"2026-11-21 10:00:00 me--demo lee main {self.target} 42 update\n")
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))
        with open(os.path.join(apps.HOME, "installs.log"), "a") as f:
            f.write(f"2026-11-21 10:00:00 me--demo lee feature {self.f} 43 hand\n")
        self.assertTrue(apps.unlogged(self.app, "sam", "43", "has main"))   # a hand install isn't main's
        self.log("lee", "main", self.target, "44")                           # nor a line that doesn't say how
        self.assertTrue(apps.unlogged(self.app, "sam", "44", "has main"))

    def hand_install_that_drops(self, device, branch, commit_, version):
        # `apps install` of a branch's build on a device, which devicectl gives up on.
        src = os.path.join(self.tmp, "hand")
        os.makedirs(apps.product_path(self.app, src), exist_ok=True)
        with open(os.path.join(src, "build", ".bugflow-built"), "w") as f:
            json.dump({"commit": commit_, "version": version}, f)
        apps.attempt = lambda args, deadline: (False, "not answering")
        quiet(apps.install, self.app, src, [(device, "00008130-BBBB0000000000000")], branch)

    def test_branch_build_sharing_mains_number_is_still_held(self):
        # Build numbers are commit counts: a branch's build can have main's number. One that landed though devicectl
        # gave up is held, not taken for main's.
        self.log("sam", "main", self.a, "30")
        works = apps.attempt
        self.versions["00008130-BBBB0000000000000"] = "30"
        self.run_update()                                   # main's build 42, installed on sam
        self.assertEqual(apps.last_install("me/demo", "sam")[1:], ("main", self.target, "42"))
        self.log("sam", "main", self.a, "30")               # say sam had gone back to an older main since
        self.hand_install_that_drops("sam", "feature", self.f, "42")
        self.assertTrue(apps.unlogged(self.app, "sam", "42", "has main"))
        apps.attempt, self.installs[:] = works, []
        self.versions["00008130-BBBB0000000000000"] = "42"
        self.run_update()
        self.assertEqual(self.installs, [])                 # the branch's build isn't overwritten
        self.assertTrue(any("doesn't know (build 42" in note for note in self.notes))

    def test_branch_number_elsewhere_doesnt_stop_mains_dropped_install(self):
        # A squash-merged one-commit PR: its branch build, tested on lee, had the number main has after the merge. Main's
        # install on sam that devicectl gave up on, but that landed, is still main's.
        self.log("sam", "main", self.a, "30")
        self.log("lee", "feature", self.f, "42")
        works = apps.attempt
        self.versions["00008130-BBBB0000000000000"] = "30"
        apps.attempt = lambda args, deadline: (False, "not answering")
        self.run_update()                                   # main's build 42 on sam, dropped
        self.assertEqual(apps.last_install("me/demo", "sam")[3], "30")
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))
        apps.attempt = works
        self.versions["00008130-BBBB0000000000000"] = "42"
        self.run_update()
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])

    def test_later_try_that_didnt_land_keeps_the_earlier_one(self):
        # A branch's 42 landed though devicectl gave up; a later try (another branch's 43) didn't land. 42 is still
        # known for the branch's, not taken for main's.
        self.log("sam", "main", self.a, "30")
        apps.note_main_build(apps.state_dir("me/demo"), "42", self.target)
        self.hand_install_that_drops("sam", "feature", self.f, "42")
        self.hand_install_that_drops("sam", "other", self.f, "43")
        self.assertTrue(apps.unlogged(self.app, "sam", "42", "has main"))

    def test_mains_dropped_try_after_a_logged_branch_install_is_mains(self):
        # sam had feature's 42 logged; since then main's 42 was tried and dropped but landed: that's main's.
        self.log("sam", "feature", self.f, "42")
        self.log("sam", "main", self.a, "30")
        self.versions["00008130-BBBB0000000000000"] = "30"
        apps.attempt = lambda args, deadline: (False, "not answering")
        self.run_update()
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))

    def test_main_build_from_before_main_builds_is_noted_when_reused(self):
        self.log("sam", "main", self.a)
        self.run_update()
        path = os.path.join(apps.state_dir("me/demo"), "main-builds")
        self.assertEqual(apps.read_lines(path), [f"42 {self.target}"])
        os.remove(path)
        quiet(apps.build_main, self.app, self.target, "main")   # already built: reused
        quiet(apps.build_main, self.app, self.target, "main")
        self.assertEqual(apps.read_lines(path), [f"42 {self.target}"])   # once

    def test_tries_that_didnt_land_are_forgotten_once_the_device_answers(self):
        self.log("sam", "main", self.a, "30")
        self.versions["00008130-BBBB0000000000000"] = "30"
        works = apps.attempt
        apps.attempt = lambda args, deadline: (False, "not answering")
        self.run_update()                                   # main's 42 tried, and it didn't land
        tried = os.path.join(apps.state_dir("me/demo"), "tried-sam")
        self.assertTrue(os.path.exists(tried))
        apps.attempt = works
        self.unlocked.add("00008130-BBBB0000000000000")     # answers 30, but isn't installed on (in use)
        self.run_update()
        self.assertFalse(os.path.exists(tried))

    def test_an_empty_answer_doesnt_forget_the_tries(self):
        # A branch's 42 dropped but landed; then devicectl answers empty once (its spurious "none"); then 42.
        self.log("sam", "main", self.a, "30")
        apps.note_main_build(apps.state_dir("me/demo"), "42", self.target)
        works = apps.attempt
        self.hand_install_that_drops("sam", "feature", self.f, "42")
        apps.attempt = works
        self.versions["00008130-BBBB0000000000000"] = "none"
        self.run_update()
        self.assertTrue(os.path.exists(os.path.join(apps.state_dir("me/demo"), "tried-sam")))
        self.versions["00008130-BBBB0000000000000"] = "42"
        self.run_update()
        self.assertEqual(self.installs, [])                 # the branch's build isn't overwritten
        self.assertTrue(apps.unlogged(self.app, "sam", "42", "has main"))

    def test_history_from_before_the_log_said_how_holds(self):
        # A line without "update"/"hand" isn't counted as main's, even when apps.log's notification would make
        # installs() guess "update": a wrong guess would let main overwrite a branch's build. So a device whose only
        # record of 42 is such a line is held (the safe side: `release` gives it back) rather than updated.
        self.log("sam", "main", self.a, "30")
        self.log("lee", "main", self.target, "42")          # no how: from before the log said
        apps.event(f"Demo on Lee's device: main at {self.target[:7]}")
        self.assertEqual(apps.installs(self.app)[-1]["how"], "update")   # installs() guesses it was the updates'
        self.assertNotIn("42", apps.main_builds(self.app))
        self.assertTrue(apps.unlogged(self.app, "sam", "42", "has main"))

    def test_failed_release_install_that_landed_is_mains(self):
        # release --install logs "hand" on main; its build is in main-builds, so a try of it that landed is main's.
        self.log("sam", "feature", self.f, "11")
        self.prs["feature"] = ("OPEN", 7)
        apps.attempt = lambda args, deadline: (False, "not answering")
        self.release_install("sam")
        tried = apps.read_lines(os.path.join(apps.state_dir("me/demo"), "tried-sam"))
        self.assertTrue(tried[0].endswith(f"sam main {self.target} 42 hand"))
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has feature"))

    def test_without_a_try_only_this_devices_branch_installs_count(self):
        # History from before tried-<device>: main had 42, so it's main's, unless this device had a branch's 42.
        self.log("sam", "main", self.a, "30")
        with open(os.path.join(apps.state_dir("me/demo"), "main-builds"), "a") as f:
            f.write(f"42 {self.target}\n")
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))
        self.log("lee", "feature", self.f, "42")             # another device's: can't be what's on sam
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))
        self.log("sam", "feature", self.f, "42")             # this device's own, since its last install of main
        self.log("sam", "other", self.f, "30")
        self.assertTrue(apps.unlogged(self.app, "sam", "42", "has main"))
        self.log("sam", "main", self.target, "45")            # main replaced it since: it can't hold sam for good
        self.assertFalse(apps.unlogged(self.app, "sam", "42", "has main"))

    def release_install(self, *devices):
        args = apps.argparse.Namespace(devices=list(devices), app=self.co, install=True)
        out = StringIO()
        with redirect_stdout(out):
            code = apps.cmd_hold(args, False)
        return code, out.getvalue()

    def test_release_install_overrides_any_hold_now(self):
        # Held by hand, on a branch under test, and with main logged but Xcode's build on it (which a plain release
        # can't give back: the log says current): --install puts main on each at once, building it first.
        state = apps.state_dir("me/demo")
        apps.write_lines(os.path.join(state, "hold-dan"), ["2026-11-20 10:00:00"])
        self.log("sam", "feature", self.f, "11")
        self.prs["feature"] = ("OPEN", 7)
        self.log("lee", "main", self.target, "30")
        code, out = self.release_install("dan", "sam", "lee")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.builds, [self.b])
        self.assertEqual(sorted(self.installs), sorted(u for _, u, _ in apps.devices()))
        for name in ("dan", "sam", "lee"):
            self.assertEqual(apps.last_install("me/demo", name)[1:], ("main", self.target, "42"))
            self.assertFalse(os.path.exists(os.path.join(state, f"release-{name}")))
            self.assertFalse(os.path.exists(os.path.join(state, f"hold-{name}")))
        self.assertEqual(self.verdict()[0], "current")
        self.assertTrue(apps.read_lines(os.path.join(apps.HOME, "installs.log"))[-1].endswith(" hand"))
        self.release_install("sam")
        self.assertEqual(self.builds, [self.b])   # main's build is reused

    def release_install_after(self, meanwhile, *devices):
        """release_install() that waits for the updates' lock, with meanwhile() run before it gets it."""
        acquire = apps.Lock.acquire

        def waited(lock, *args):
            if lock.path.endswith("apps-run.lock"):
                meanwhile()
            return acquire(lock, *args)

        with mock.patch.object(apps.Lock, "acquire", waited):
            return self.release_install(*devices)

    def test_release_install_twice_installs_once(self):
        # Install now pressed again while the first was going: the second waited for its lock, then finds main there.
        self.log("sam", "main", self.a, "30")
        code, out = self.release_install_after(lambda: self.log("sam", "main", self.target, "42"), "sam")
        self.assertEqual(code, 0, out)
        self.assertIn("installed while this waited", out)
        self.assertEqual((self.installs, self.builds), ([], []))
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "release-sam")))
        # Asked for on its own, main goes over itself as before; another device of the same request still gets it.
        self.release_install("sam")
        self.assertEqual(len(self.installs), 1)
        self.release_install_after(lambda: self.log("sam", "main", self.target, "43"), "sam", "lee")
        self.assertEqual(self.installs[1:], [u for n, u, _ in apps.devices() if n == "lee"])

    def test_release_install_goes_on_when_another_build_landed_meanwhile(self):
        self.log("sam", "main", self.a, "30")
        code, out = self.release_install_after(lambda: self.log("sam", "feature", self.f, "11"), "sam")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.installs), 1)

    def test_release_install_that_doesnt_take_leaves_it_released(self):
        self.log("sam", "feature", self.f, "11")
        self.prs["feature"] = ("OPEN", 7)
        apps.attempt = lambda args, deadline: (False, "ERROR: device is locked")
        code, out = self.release_install("sam")
        self.assertEqual(code, 1)
        self.assertIn("NOT installed", out)
        self.assertEqual(self.verdict()[:2], ("update", "released from feature"))

    def test_release_install_refuses_main_that_failed(self):
        self.log("sam", "feature", self.f, "11")
        self.app["test"] = "exit 3"
        apps.save_app(self.app)
        with self.assertRaisesRegex(apps.Failure, "didn't build or pass its tests"):
            self.release_install("sam")
        self.assertEqual(self.installs, [])
        # Marked failed now: refused before any release, so a hold by hand stays.
        apps.write_lines(os.path.join(apps.state_dir("me/demo"), "hold-dan"), ["2026-11-20 10:00:00"])
        with self.assertRaisesRegex(apps.Failure, "nothing to install"):
            self.release_install("dan")
        self.assertEqual(apps.verdict(self.app, "dan", self.target, "main")[0], "held")
        self.assertTrue(os.path.exists(os.path.join(apps.state_dir("me/demo"), "hold-dan")))

    def test_app_deleted_since_the_look_is_not_put_back(self):
        self.log("sam", "main", self.a)
        self.versions["00008130-BBBB0000000000000"] = "none"   # gone by the second look
        self.run_update()
        self.assertEqual((self.installs, self.notes), ([], []))
        events = "\n".join(apps.read_lines(os.path.join(apps.HOME, "apps.log")))
        self.assertIn("sam says it has no developer build of it: not installed, asked again next pass", events)

    def test_device_without_the_app_is_left_alone_silently(self):
        # Behind, on hold for days, unseen for days: none of it matters on a device without a developer build.
        self.log("sam", "main", self.a)
        self.log("lee", "feature", self.f)
        self.prs["feature"] = ("OPEN", 7)
        with open(os.path.join(apps.HOME, "devices.seen"), "w") as f:
            json.dump({"lee": time.time() - 9 * 86400}, f)
        without = {"sam": {"at": time.time(), "apps": {"other.app": "3"}}, "lee": {"at": time.time(), "apps": {}}}
        out = self.run_update(apps_on=without)
        self.assertEqual((self.builds, self.installs, self.notes), ([], [], []))
        self.assertTrue(any(line.startswith("  sam        -") and "no developer build" in line for line in out))

    def test_install_by_hand_since_the_look_gets_updates(self):
        # The hourly look found no developer build; an install by hand came after it. The next pass updates it,
        # rather than leaving it alone until the next look.
        self.log("sam", "main", self.a, "30", when="2026-11-20 10:00:00")
        self.versions["00008130-BBBB0000000000000"] = "30"
        looked = {"sam": {"at": apps.epoch("2026-11-20 09:00:00"), "apps": {}}}
        out = self.run_update(apps_on=looked)
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])
        self.assertFalse(any("no developer build" in line for line in out))
        # An install from before the look doesn't count: the look is newer, and found none.
        self.installs.clear()
        self.log("lee", "main", self.a, "30", when="2026-11-20 08:00:00")
        self.here.add("00008110-CCCC0000000000000")
        looked = {"lee": {"at": apps.epoch("2026-11-20 09:00:00"), "apps": {}}, "sam": {"at": time.time(), "apps": {}}}
        out = self.run_update(apps_on=looked)
        self.assertEqual(self.installs, [])
        self.assertTrue(any(line.startswith("  lee        -") for line in out))

    def test_device_not_looked_at_waits(self):
        self.log("sam", "main", self.a)
        self.log("lee", "main", self.a)
        with open(os.path.join(apps.HOME, "devices.seen"), "w") as f:
            json.dump({"lee": time.time() - 9 * 86400}, f)
        out = self.run_update(apps_on={})
        self.assertEqual(self.installs, [])              # sam is here, but no pass has seen what's on it
        self.assertEqual(self.notes, [])                 # and lee's "unseen" reminder waits too
        self.assertEqual(self.builds, [self.b])          # main is built ahead all the same
        self.assertTrue(any("not looked at yet" in line for line in out))

    def test_failed_test_command_stops_that_commit(self):
        self.app["test"] = "exit 3"
        self.log("sam", "main", self.a)
        self.run_update()
        self.run_update()
        self.assertEqual((self.builds, self.installs), ([], []))
        self.assertEqual(len([n for n in self.notes if "didn't build or pass its tests" in n]), 1)

    def test_dry_run_says_main_failed_and_unknown_builds_are_held(self):
        # What `bugflow apps` prints: the pass's own reasons, not just "update".
        self.app["test"] = "exit 3"
        self.log("sam", "main", self.a, "30")
        self.log("lee", "main", self.a, "30")
        self.run_update()
        on = {"sam": {"at": time.time(), "apps": {"me.demo": "30"}}, "lee": {"at": time.time(), "apps": {"me.demo": "1"}}}
        out = self.run_update(dry=True, apps_on=on)
        self.assertTrue(any(line.startswith("  sam        update") for line in out), out)
        self.assertTrue(any(line.startswith("  lee        held") and "build 1, from Xcode?" in line for line in out), out)
        self.assertTrue(any("didn't build or pass its tests, so no device gets it" in line for line in out), out)

    def test_install_in_the_same_second_as_the_look_counts_as_after_it(self):
        # The pass looked (build 1 on it) and installed main within one second: installs.log's time has no fraction
        # of a second, and the install still came after the look, so status says current, not "a build the log
        # doesn't know".
        self.log("sam", "main", self.target, "2", when="2026-11-20 10:00:00")
        on = {"sam": {"at": apps.epoch("2026-11-20 10:00:00") + 0.6, "apps": {"me.demo": "1"}}}
        self.assertEqual(apps.known_build(self.app, "sam", on["sam"]), (True, "2"))
        out = self.run_update(dry=True, apps_on=on)
        self.assertTrue(any(line.startswith("  sam        current") for line in out), out)

    def test_signing_failure_says_how_to_fix_it_and_is_tried_again_hourly(self):
        self.log("sam", "main", self.a)
        state = apps.state_dir("me/demo")
        failed = os.path.join(state, f"failed-{self.target[:7]}")
        working, tries = apps.build, []   # setUp's fake build

        def unsigned(app, src, say=print, prepared=False):
            tries.append(1)
            raise apps.Failure("build failed:\n/x/Demo.xcodeproj: error: No Accounts: Add a new account in Accounts "
                               "settings. (in target 'Demo' from project 'Demo')\n/x/Demo.xcodeproj: error: "
                               "Provisioning profile \"iOS Team Provisioning Profile: *\" doesn't include the Push "
                               "Notifications capability. (in target 'Demo' from project 'Demo')")
        apps.build = unsigned
        self.run_update()
        self.assertEqual((len(tries), self.installs), (1, []))
        [note] = self.notes
        self.assertIn("couldn't be signed", note)
        self.assertIn("build it once in Xcode or from Terminal (xcodebuild -allowProvisioningUpdates)", note)
        self.assertEqual(apps.failure_of(state, self.target[:7]), "signing")
        out = self.run_update(dry=True)
        self.assertTrue(any("couldn't be signed here" in line for line in out), out)
        self.run_update()
        self.assertEqual(len(tries), 1)                         # not again within the hour
        os.utime(failed, (time.time() - 3700, time.time() - 3700))
        self.run_update()
        self.assertEqual((len(tries), len(self.notes)), (2, 1))  # again after it, but one notification
        os.utime(failed, (time.time() - 3700, time.time() - 3700))
        apps.build = working                                   # the profile is made: it builds now
        self.run_update()
        self.assertEqual(self.builds, [self.b])
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])
        self.assertFalse(os.path.exists(failed))

    def test_a_code_failure_after_the_profile_is_fixed_still_notifies(self):
        # The same commit: first signing, then (profile made) a compile error. Each gets its own notification.
        self.log("sam", "main", self.a)
        state = apps.state_dir("me/demo")
        failed = os.path.join(state, f"failed-{self.target[:7]}")
        errors = ["/x/Demo.xcodeproj: error: No Accounts: Add a new account in Accounts settings."]

        def failing(app, src, say=print, prepared=False):
            raise apps.Failure("build failed:\n" + "\n".join(errors))
        apps.build = failing
        self.run_update()
        errors[:] = ["/x/Demo/App.swift:3:1: error: cannot find 'Foo' in scope"]
        os.utime(failed, (time.time() - 3700, time.time() - 3700))
        self.run_update()
        self.assertEqual(len(self.notes), 2, self.notes)
        self.assertIn("couldn't be signed", self.notes[0])
        self.assertIn("didn't build or pass its tests", self.notes[1])
        self.assertEqual(apps.failure_of(state, self.target[:7]), "build")

    def test_signing_failures_are_told_apart(self):
        self.assertTrue(apps.signing_failed("error: No Accounts: Add a new account in Accounts settings."))
        self.assertTrue(apps.signing_failed("error: No profiles for 'me.demo' were found"))
        self.assertTrue(apps.signing_failed('error: "Demo" requires a provisioning profile.'))
        self.assertFalse(apps.signing_failed("error: cannot find 'Foo' in scope"))
        self.assertFalse(apps.signing_failed("cd Core && swift test failed"))
        # Signing and the code both: a build failure (fixing the profile wouldn't make it build).
        self.assertFalse(apps.signing_failed("build failed:\n/x/Demo.xcodeproj: error: No Accounts: Add a new account "
                                             "in Accounts settings.\n/x/Demo/App.swift:3:1: error: cannot find 'Foo' "
                                             "in scope"))

    def test_unseen_device_reminder(self):
        self.log("lee", "main", self.a)
        with open(os.path.join(apps.HOME, "devices.seen"), "w") as f:
            json.dump({"lee": time.time() - 5 * 86400}, f)
        self.run_update()
        self.assertTrue(any("Lee's device hasn't been on the network for 5 days" in n for n in self.notes))

    def test_install_lock_held_elsewhere(self):
        self.log("sam", "main", self.a)
        lock = apps.Lock(os.path.join(apps.HOME, "install.lock"), "another")
        self.assertTrue(lock.acquire())
        try:
            out = self.run_update()
        finally:
            lock.release()
        self.assertEqual(self.installs, [])
        self.assertIn("  another install holds the devices: next time", out)

    def test_no_record_hold_is_reminded_after_days(self):
        out = self.run_update()     # sam: no install from here, on the network
        self.assertEqual(self.installs, [])
        self.assertTrue(any("sam" in line and "no install from here on record" in line for line in out))
        first = os.path.join(apps.state_dir("me/demo"), "first-sam")
        self.assertTrue(os.path.exists(first))
        self.assertEqual(self.notes, [])
        old = time.time() - 4 * 86400
        os.utime(first, (old, old))
        self.run_update()
        self.run_update()
        reminders = [n for n in self.notes if "Sam's device: no install from here on record" in n]
        self.assertEqual(len(reminders), 1)    # once a day
        self.assertIn("bugflow apps release sam", reminders[0])

    def test_devices_add_says_how_to_release(self):
        apps.paired = lambda: {}
        add = dict(action="add", udid="00008130-EEEE0000000000000")
        said = quiet_out(apps.cmd_devices, apps.argparse.Namespace(name="pat", groups="kids", **add))
        self.assertIn(f"Demo goes to pat now, if a developer build of it is there; it's held until its first install "
                      f"from here: bugflow apps release pat --app {self.co}", said)
        said = quiet_out(apps.cmd_devices, apps.argparse.Namespace(name="kim", groups="grownups", **add))
        self.assertNotIn("Demo goes to", said)

    def test_install_names_the_devices_it_is_installing_on(self):
        # The menubar blinks a device's light only while it's being installed on: the install lock's `installing`
        # file says which, and goes once the install's done.
        self.log("sam", "main", self.a)
        path = os.path.join(apps.HOME, "install.lock", "installing")
        seen = []

        def attempt(args, deadline):
            with open(path) as f:
                seen.append(json.load(f))
            return True, ""

        apps.attempt = attempt
        self.run_update()
        self.assertEqual(seen, [{"repo": "me/demo", "devices": ["sam"]}])
        self.assertFalse(os.path.exists(path))

    def test_install_goes_ahead_when_it_cannot_say_which_devices(self):
        # The `installing` file is only the menubar's hint: failing to write it doesn't stop the install.
        self.log("sam", "main", self.a)
        replace = apps.os.replace

        def refuse(src, dst):
            if dst.endswith("installing"):
                raise OSError("disk full")
            return replace(src, dst)

        apps.os.replace = refuse
        try:
            self.run_update()
        finally:
            apps.os.replace = replace
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])

    def test_second_look_is_under_the_install_lock(self):
        # The device is asked which build it has, and the verdict decided again, only while the pass holds the
        # install lock: a worktree install can't land in between and be overwritten.
        self.log("sam", "main", self.a)
        locked = []

        def version(udid, bundle):
            locked.append(os.path.isdir(os.path.join(apps.HOME, "install.lock")))
            return "1", ""

        apps.installed_version = version
        self.run_update()
        self.assertEqual(locked, [True])
        self.assertEqual(self.installs, ["00008130-BBBB0000000000000"])
        self.assertFalse(os.path.exists(os.path.join(apps.HOME, "install.lock")))

    def test_a_build_already_there_is_not_rebuilt(self):
        # The build's commit is compared in full: a repo big enough for longer short hashes doesn't rebuild every pass.
        self.log("sam", "main", self.a)
        self.here = set()
        self.run_update()
        self.run_update()
        self.assertEqual(self.builds, [self.b])

    def test_an_unlocked_device_waits_until_it_is_locked(self):
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        self.unlocked.add(sam)
        out = self.run_update()
        self.assertEqual(self.installs, [])
        self.assertIn("  sam: in use (unlocked): waiting for it to be locked", out)
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "waiting")
        out = self.run_update(dry=True)
        self.assertTrue(any(line.startswith("  sam        waiting") for line in out), out)
        self.mute.add(sam)   # doesn't say: still waits
        self.run_update()
        self.assertEqual(self.installs, [])
        self.mute.clear()
        self.unlocked.clear()
        self.run_update()
        self.assertEqual(self.installs, [sam])
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "waiting-sam")))
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "current")

    def test_a_device_that_does_not_answer_says_why_until_it_does(self):
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        ddi = ("ERROR: The developer disk image could not be mounted on this device. (error 12040)\n"
               "  The operation failed because the device was still locked. (error 10003)")
        answers = {}
        apps.installed_version = lambda udid, bundle: answers.get(udid, (None, ddi))
        out = self.run_update()
        self.assertEqual(self.installs, [])
        why = apps.reason(ddi)
        self.assertIn(f"  sam: didn't say which build it has ({why}): next time", out)
        status = apps.status_json()[0]["devices"][0]
        self.assertEqual((status["name"], status["state"], status["why"]), ("sam", "unanswered", why))
        self.assertTrue(status["since"])
        out = self.run_update(dry=True)
        self.assertTrue(any(line.startswith("  sam        unanswered") and why in line for line in out), out)
        # apps.log says so once, not at every pass.
        self.run_update()
        logged = [line for line in apps.read_lines(os.path.join(apps.HOME, "apps.log")) if "didn't say" in line]
        self.assertEqual(len(logged), 1, logged)
        self.assertIn(f"Demo: sam didn't say which build it has, so main can't go on: {why}", logged[0])
        # Unlocked once: it answers, and waits for the lock like any other; locked again, it gets main.
        answers[sam] = ("1", "")
        self.unlocked.add(sam)
        self.run_update()
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "waiting")
        self.unlocked.clear()
        self.run_update()
        self.assertEqual(self.installs, [sam])
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "unanswered-sam")))
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "current")

    def test_a_device_that_does_not_answer_at_first_is_asked_again(self):
        # A phone a while asleep often fails the first ask while its tunnel comes back up.
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        answers = [(None, "error 4016"), (None, "Connection reset by peer"), ("1", "")]
        apps.installed_version = lambda udid, bundle: answers.pop(0)
        self.run_update()
        self.assertEqual(answers, [])
        self.assertEqual(self.installs, [sam])
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "unanswered-sam")))

    def test_a_locked_device_is_not_asked_again_at_once(self):
        asked = []
        self.log("sam", "main", self.a)
        apps.installed_version = lambda udid, bundle: asked.append(udid) or (None, "The device is locked (10003)")
        self.run_update()
        self.assertEqual(len(asked), 1)
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "unanswered")

    def test_a_device_still_connecting_is_not_shown_as_not_answering(self):
        # Its tunnel still coming up: nothing for the owner to do, so it's behind (the next pass asks), not red. An
        # earlier not answering is over.
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        asked = []
        apps.installed_version = lambda udid, bundle: asked.append(udid) or (None, "error 4016")
        self.run_update()
        self.assertEqual(len(asked), 1 + len(apps.ASK_PAUSES))
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "unanswered")
        apps.coming_up = lambda udid: udid == sam
        out = self.run_update()
        self.assertIn("  sam: didn't say which build it has (connecting: its connection is still coming up): next time",
                      out)
        self.assertEqual(self.installs, [])
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "unanswered-sam")))
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "update")

    def test_not_answering_is_for_mains_commit(self):
        # Asked again only once main builds: a newer main that doesn't build shows as behind (and the build failure),
        # not as the last commit's not answering.
        self.log("sam", "main", self.a)
        apps.installed_version = lambda udid, bundle: (None, "error 4016")
        self.run_update()
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "unanswered")
        path = os.path.join(apps.state_dir("me/demo"), "unanswered-sam")
        lines = apps.read_lines(path)
        apps.write_lines(path, [lines[0], "0" * 40, lines[2]])
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "update")
        out = self.run_update(dry=True)
        self.assertTrue(any(line.startswith("  sam        update") for line in out), out)
        # Asked for the new commit: still the start it had, and no second log line for the same reason.
        self.run_update()
        self.assertEqual(apps.read_lines(path)[:2], [lines[0], self.target])
        logged = [line for line in apps.read_lines(os.path.join(apps.HOME, "apps.log")) if "didn't say" in line]
        self.assertEqual(len(logged), 1, logged)

    def test_waiting_is_for_mains_commit_and_reminded_after_days(self):
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        self.unlocked.add(sam)
        path = os.path.join(apps.state_dir("me/demo"), "waiting-sam")
        # Found unlocked on two days, for an earlier main; today's makes three.
        apps.write_lines(path, ["2026-11-20 10:00:00", "0" * 40, "2026-11-20", "2026-11-22"])
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "update")
        self.run_update()
        today = apps.stamp()[:10]
        self.assertEqual(apps.read_lines(path), ["2026-11-20 10:00:00", self.target, "2026-11-20", "2026-11-22", today])
        self.assertTrue(any("on 3 days" in n and "bugflow apps release sam --install" in n for n in self.notes))
        self.run_update()   # the same day again: still three
        self.assertEqual(apps.read_lines(path)[-2:], ["2026-11-22", today])
        sam_status = apps.status_json()[0]["devices"][0]
        self.assertEqual((sam_status["state"], sam_status["since"]), ("waiting", apps.epoch("2026-11-20 10:00:00")))
        # By hand, `release --install` doesn't wait for the lock, and clears the wait.
        quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["sam"], app=self.co, install=True), False)
        self.assertEqual(self.installs, [sam])
        self.assertFalse(os.path.exists(path))

    def test_waiting_device_that_leaves_the_network_is_just_behind(self):
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        self.unlocked.add(sam)
        self.run_update()
        self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "waiting")
        self.here = set()
        saved = apps.now
        apps.now = lambda: saved() + 7 * 86400   # gone a week since the last pass found it unlocked
        try:
            out = self.run_update()
            self.assertTrue(any(line.startswith("  sam        update") for line in out), out)
            self.assertEqual(apps.status_json()[0]["devices"][0]["state"], "update")
            # Away a while: the wait starts over when it's back, so time away doesn't count toward the reminder.
            self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "waiting-sam")))
            self.here = {sam}
            self.run_update()
            since = apps.waiting(self.app, "sam", self.target, apps.now())
            self.assertGreater(since, saved())
            self.assertFalse(any("on 3 days" in n or "on 2 days" in n for n in self.notes))
        finally:
            apps.now = saved

    def test_a_day_away_keeps_the_days_found_unlocked(self):
        # A phone with no passcode that leaves home every day: its days found unlocked add up to the reminder.
        sam = "00008130-BBBB0000000000000"
        self.log("sam", "main", self.a)
        self.unlocked.add(sam)
        saved = apps.now
        start = saved()
        try:
            for day in range(3):
                self.here = set()
                apps.now = lambda: start + day * 86400 + 9 * 3600   # out for the day
                self.run_update()
                self.here = {sam}
                apps.now = lambda: start + day * 86400 + 12 * 3600   # home, unlocked
                self.run_update()
        finally:
            apps.now = saved
        self.assertEqual(self.installs, [])
        self.assertTrue(any("on 3 days" in n for n in self.notes), self.notes)

    def test_installs_log_says_how(self):
        self.log("sam", "main", self.a)
        self.run_update()
        quiet(apps.install, self.app, apps.ensure_checkout(self.app), [("lee", "00008110-CCCC0000000000000")], "main")
        # The first line is from before the log said, with no notification of it in apps.log: by hand.
        self.assertEqual([i["how"] for i in apps.installs(self.app)], ["hand", "update", "hand"])
        self.assertTrue(apps.read_lines(os.path.join(apps.HOME, "installs.log"))[1].endswith(" 42 update"))


class NameTests(Base):
    """apps name: the name an app shows under its icon on one device, put on a copy of the build at each install."""

    def setUp(self):
        super().setUp()
        self.product = apps.product_path(self.app, self.co)
        os.makedirs(self.product)
        with open(os.path.join(self.product, "Info.plist"), "wb") as f:
            apps.plistlib.dump({"CFBundleIdentifier": "me.demo", "CFBundleVersion": "42",
                                "CFBundleDisplayName": "Demo"}, f, fmt=apps.plistlib.FMT_BINARY)
        os.makedirs(os.path.join(self.product, "PlugIns", "Ext.appex"))
        with open(os.path.join(self.co, "build", ".bugflow-built"), "w") as f:
            json.dump({"commit": sh(self.co, "git", "rev-parse", "HEAD"), "version": "42"}, f)
        self.signed, self.installed = [], {}   # the copies signed again; {udid: (display name, build) installed}

        def attempt(args, deadline, give_up=None):
            with open(os.path.join(args[-1], "Info.plist"), "rb") as f:
                info = apps.plistlib.load(f)
            self.installed[args[args.index("--device") + 1]] = (info.get("CFBundleDisplayName"),
                                                                info["CFBundleVersion"], args[-1])
            return True, ""

        apps.attempt = attempt
        apps.resign = self.signed.append
        os.chdir(self.co)
        self.addCleanup(os.chdir, os.path.dirname(os.path.abspath(__file__)))

    def name(self, *argv):
        return quiet_out(apps.main, ["bugflow", "apps", "name", *argv])

    def install(self, names=("sam", "lee")):
        return quiet(apps.install, self.app, self.co, apps.expand(names), "main")

    def test_set_list_and_clear(self):
        self.assertIn("No names", self.name())
        self.assertIn('Demo on sam: shown as "Sam\'s 360" from its next install', self.name("sam", " Sam's 360 "))
        # In the app's state folder, never in a repo: a family name is as private as the devices.
        self.assertEqual(apps.read_file(os.path.join(apps.HOME, "me--demo", "display-name-sam")), "Sam's 360")
        self.assertEqual(apps.display_names(self.app), {"sam": "Sam's 360"})
        self.assertIn('Demo on sam: "Sam\'s 360"', self.name())
        self.assertIn("its own name again", self.name("sam", "--clear"))
        self.assertEqual(apps.display_names(self.app), {})
        self.assertIn("no name to clear", self.name("sam", "--clear"))

    def test_refused(self):
        for argv in (("pat", "Pat"), ("kids", "Kids"), ("sam",), ("sam", "  "), ("sam", "Sam", "--clear")):
            with redirect_stdout(StringIO()), self.assertRaises(apps.Failure, msg=argv):
                apps.cmd_apps_name(apps.parser().parse_args(["apps", "name", *argv]))
        self.assertEqual(apps.display_names(self.app), {})

    def test_a_named_device_gets_a_renamed_copy_with_the_same_build(self):
        self.name("sam", "Sam's 360")
        results = self.install()
        self.assertEqual(results, {"sam": "installed", "lee": "installed"})
        shown, version, path = self.installed["00008130-BBBB0000000000000"]
        self.assertEqual((shown, version), ("Sam's 360", "42"))
        self.assertNotEqual(path, self.product)
        self.assertEqual(self.signed, [path])                             # the copy, signed again
        self.assertFalse(os.path.exists(path))                            # gone after the install
        self.assertEqual(self.installed["00008110-CCCC0000000000000"], ("Demo", "42", self.product))
        with open(os.path.join(self.product, "Info.plist"), "rb") as f:
            self.assertEqual(apps.plistlib.load(f)["CFBundleDisplayName"], "Demo")   # the build itself is untouched
        # The install log, and so every check of which build a device has, is the same as without a name.
        self.assertEqual(sorted((i["device"], i["version"]) for i in apps.installs(self.app)),   # at once: any order
                         [("lee", "42"), ("sam", "42")])

    def test_one_copy_per_name(self):
        self.name("sam", "Ours")
        self.name("lee", "Ours")
        self.install()
        self.assertEqual(len(self.signed), 1)
        self.assertEqual(self.installed["00008130-BBBB0000000000000"][:2], ("Ours", "42"))
        self.assertEqual(self.installed["00008110-CCCC0000000000000"][:2], ("Ours", "42"))

    def test_the_copy_keeps_the_plists_format_and_the_extensions(self):
        self.name("sam", "Sam")
        kept = []

        def look(path):
            with open(os.path.join(path, "Info.plist"), "rb") as f:
                kept.append((f.read(8), os.path.isdir(os.path.join(path, "PlugIns", "Ext.appex"))))

        apps.resign = look
        self.install(["sam"])
        self.assertEqual(kept, [(b"bplist00", True)])

    def test_a_copy_that_cant_be_signed_installs_the_build_as_it_is(self):
        self.name("sam", "Sam's 360")

        def refuse(path):
            raise apps.Failure("codesign couldn't sign it: no identity found")

        apps.resign = refuse
        self.assertEqual(self.install(), {"sam": "installed", "lee": "installed"})
        self.assertEqual(self.installed["00008130-BBBB0000000000000"], ("Demo", "42", self.product))
        self.assertEqual(len(self.notes), 1)
        self.assertIn('couldn\'t make the copy that shows as "Sam\'s 360" (codesign couldn\'t sign it', self.notes[0])
        self.assertIn("Sam's device gets it as built", self.notes[0])

    def refuse_copies(self, error, plain_too=False):
        """devicectl refusing the renamed copy with `error` (the build itself too, with plain_too): what was sent."""
        sent = []
        record = apps.attempt

        def attempt(args, deadline, give_up=None):
            sent.append(args[-1])
            if args[-1] != self.product or plain_too:
                return False, error
            return record(args, deadline)

        apps.attempt = attempt
        return sent

    def test_a_copy_the_device_refuses_installs_the_build_as_it_is(self):
        # It verified here, and iOS still said no: the device gets the build itself, with a notification. The profile
        # error says "not found", which isn't a device that wasn't found.
        for error in ("ERROR: The application's signature is invalid (0xe8008001)",
                      "ERROR: A valid provisioning profile for this executable was not found. (0xe8008015)"):
            self.notes.clear()
            self.installed.clear()
            self.name("sam", "Sam")
            sent = self.refuse_copies(error)
            self.assertEqual(self.install(["sam"]), {"sam": "installed"}, error)
            self.assertEqual(len(sent), 2)
            self.assertEqual(self.installed["00008130-BBBB0000000000000"], ("Demo", "42", self.product))
            self.assertEqual(len(self.notes), 1)
            self.assertIn("Sam's device: it refused the copy that shows as \"Sam\"", self.notes[0])
            self.assertIn("so it got the build as it is", self.notes[0])
            self.assertIn(re.search(r"0xe80080\d+", error).group(), self.notes[0])
            self.assertNotIn(apps.NOT_ANSWERING, self.notes[0])
        self.assertEqual(apps.installs(self.app)[-1]["version"], "42")

    def test_a_refused_copy_and_build_say_so(self):
        self.name("sam", "Sam")
        self.refuse_copies("ERROR: The application's signature is invalid (0xe8008001)", plain_too=True)
        self.assertTrue(self.install(["sam"])["sam"].startswith("NOT installed"))
        self.assertIn("it tried the build as it is:", self.notes[0])
        self.assertNotIn(apps.NOT_ANSWERING, self.notes[0])

    def test_a_refusal_is_given_in_the_device_s_words(self):
        error = "ERROR: A valid provisioning profile for this executable was not found. (0xe8008015)"
        self.assertEqual(apps.reason(f"Installing...\n{error}\n"), error)
        self.assertFalse(apps.unreachable(apps.reason(error)))
        self.assertEqual(apps.reason("ERROR: The device was not found."), apps.NOT_ANSWERING)
        # A connection that failed is reaching the device, whatever words come with it: asked again, not a refusal.
        for out in ("ERROR: A connection to this device could not be established. (com.apple.dt.CoreDeviceError "
                    "error 4000 (0xFA0)) while sending the provisioning profile",
                    "ERROR: The device is unavailable (com.apple.dt.CoreDeviceError error 4016): invalid signature?",
                    "ERROR: missing entitlement com.apple.private.coredevice (error 1)"):
            self.assertFalse(apps.refused(out), out)
        self.assertEqual(apps.reason("ERROR: The device disconnected immediately after connecting. (com.apple.dt."
                                     "CoreDeviceError error 4000 (0xFA0)) provisioning profile"), apps.DROPPED)

    def test_a_refusal_isnt_tried_again_until_the_deadline(self):
        # Asking again won't change iOS's mind: the copy's refusal ends its tries at once, not after the whole wait.
        calls = []
        apps.run = lambda cmd, cwd=None, timeout=600: (calls.append(cmd), (1, "Failed (0xe8008015)"))[1]
        self.assertEqual(self.saved["attempt"](["device", "install"], apps.now() + 600, give_up=apps.refused)[0], False)
        self.assertEqual(len(calls), 1)
        self.assertFalse(apps.refused("error 4016: unavailable"))
        self.assertFalse(apps.refused("Connection reset by peer"))

    def test_a_device_that_isnt_there_isnt_sent_the_build_too(self):
        # Not answering says nothing about the copy: no second install, no notification.
        self.name("sam", "Sam")
        sent = []
        apps.attempt = lambda args, deadline, give_up=None: (sent.append(args[-1]),
                                                             (False, "error 4016: unavailable"))[1]
        self.assertEqual(self.install(["sam"]), {"sam": "NOT installed: " + apps.NOT_ANSWERING})
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.notes, [])

    def test_devicectl_says_the_name_each_build_shows(self):
        listing = {"result": {"apps": [
            {"bundleIdentifier": "me.demo", "bundleVersion": "42", "name": "Sam's 360", "builtByDeveloper": True},
            {"bundleIdentifier": "me.store", "bundleVersion": "3", "name": "Store", "builtByDeveloper": False},
        ]}}
        self.assertEqual(apps.developer_names(listing), {"me.demo": "Sam's 360"})
        saved = apps.devicectl_json
        apps.devicectl_json = lambda args, timeout: (0, "", listing)
        try:
            found = apps.device_apps("U")
            self.assertEqual((found, found.names), ({"me.demo": "42"}, {"me.demo": "Sam's 360"}))
            look = apps.inventory([("sam", "U")], {"sam"}, dry=False)["sam"]
            self.assertEqual(look["names"], {"me.demo": "Sam's 360"})
        finally:
            apps.devicectl_json = saved

    def test_what_it_shows_is_the_newer_of_the_look_and_the_install(self):
        look = {"at": time.time() - 60, "apps": {"me.demo": "42"}, "names": {"me.demo": "Old"}}
        self.assertEqual(apps.names_on(self.app, "sam", look), ("Old", None, "Demo"))    # its own name comes next
        self.assertEqual(apps.names_on(self.app, "sam", None), (None, None, None))       # nobody's said
        self.name("sam", "Sam")
        self.install(["sam"])
        self.assertEqual(apps.names_on(self.app, "sam", look), ("Sam", "Sam", None))
        # A later look is the word: the name devicectl reports, whatever was installed.
        self.assertEqual(apps.names_on(self.app, "sam", dict(look, at=time.time() + 60)), ("Old", "Sam", "Sam"))
        self.name("sam", "Sammy")                                    # a new name: shows from the next install
        self.assertEqual(apps.names_on(self.app, "sam", look), ("Sam", "Sammy", "Sammy"))
        self.name("sam", "--clear")
        self.assertEqual(apps.names_on(self.app, "sam", look), ("Sam", None, "Demo"))

    def test_a_refused_copy_records_the_build_s_own_name(self):
        self.name("sam", "Sam")
        self.refuse_copies("ERROR: The application's signature is invalid (0xe8008001)")
        self.install(["sam"])
        self.assertEqual(apps.names_on(self.app, "sam", None), ("Demo", "Sam", "Sam"))

    def test_status_says_each_devices_name(self):
        self.name("sam", "Sam's 360")
        self.install()
        self.name("lee", "Lee")                                       # set since lee's install
        now_ = time.time() - 600
        on = {n: {"at": now_, "apps": {"me.demo": "42"}} for n in ("sam", "lee")}
        entry = apps.report(self.app, on, {})
        self.assertEqual(entry["own_name"], "Demo")
        found = {d["name"]: (d["shown"], d["display_name"], d["pending_name"]) for d in entry["devices"]}
        self.assertEqual(found, {"sam": ("Sam's 360", "Sam's 360", None), "lee": ("Demo", "Lee", "Lee")})
        # The updates' lines say so too.
        self.log("sam", "main", self.a)
        self.log("lee", "main", self.a)
        out = []
        apps.update(self.app, {u: ("", True) for _, u, _ in apps.devices()}, True, say=out.append, apps_on=on)
        sam = next(line for line in out if line.startswith("  sam"))
        lee = next(line for line in out if line.startswith("  lee"))
        self.assertIn('shown as "Sam\'s 360"', sam)
        self.assertNotIn("from its next install", sam)
        self.assertNotIn("shown as", lee)                             # its own name: nothing to say
        self.assertIn('"Lee" from its next install', lee)
        # Named, and nothing has said what it shows: the name it was given.
        os.remove(os.path.join(apps.HOME, "me--demo", "installed-name-lee"))
        out = []
        apps.update(self.app, {u: ("", True) for _, u, _ in apps.devices()}, True, say=out.append, apps_on=on)
        self.assertIn('named "Lee" (not looked at since)', next(line for line in out if line.startswith("  lee")))

    @unittest.skipUnless(shutil.which("codesign"), "macOS only")
    def test_a_build_signed_ad_hoc_has_no_identity_to_sign_with(self):
        # The real codesign: a bundle signed ad hoc (as an unsigned build would be) carries no certificate to sign
        # its copy with, so the device gets the build as it is.
        with open(os.path.join(self.product, "Demo"), "w") as f:
            f.write("#!/bin/sh\n")
        with open(os.path.join(self.product, "Info.plist"), "wb") as f:
            apps.plistlib.dump({"CFBundleIdentifier": "me.demo", "CFBundleVersion": "42", "CFBundleExecutable": "Demo"},
                               f)
        shutil.rmtree(os.path.join(self.product, "PlugIns"))
        sh(self.co, "codesign", "--force", "--sign", "-", self.product)
        apps.resign = self.saved["resign"]
        with self.assertRaisesRegex(apps.Failure, "no certificate in its signature"):
            apps.signer(self.product)
        self.name("sam", "Sam")
        self.install(["sam"])
        self.assertEqual(self.installed["00008130-BBBB0000000000000"][:2], (None, "42"))
        self.assertIn("no certificate in its signature", self.notes[0])


class BrokenMainTests(Base):
    """A main that doesn't build is handed to the fixer: an approved broken-main issue in the bug repo, once."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.co, ".github"))
        with open(os.path.join(self.co, ".github", "bugflow.json"), "w") as f:
            json.dump({"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me"}, f)
        sh(self.co, "git", "add", ".github")
        sh(self.co, "git", "commit", "-qm", "bugflow")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.target = sh(self.co, "git", "rev-parse", "HEAD")
        apps.write_lines(os.path.join(apps.HOME, "repos"), [self.co])   # registered with the fixer
        self.log("sam", "main", self.a)
        self.gh, self.issues, self.bodies = [], [], []   # gh's calls; open broken-main issues; bodies filed
        real = apps.run

        def run(cmd, cwd=None, timeout=600):
            if cmd[0] != "gh":
                return real(cmd, cwd, timeout)
            self.gh.append(cmd[1:3])
            if cmd[1:3] == ["issue", "list"]:
                return 0, json.dumps([{"url": u} for u in self.issues])
            if cmd[1:3] == ["issue", "create"]:
                with open(cmd[cmd.index("--body-file") + 1]) as f:
                    self.bodies.append(f.read())
                self.created = cmd
                return 0, "https://github.com/me/demo-bugs/issues/9\n"
            return 0, ""

        def broken(app, src, say=print, prepared=False):
            say(f"Building {app['name']} at {self.target[:7]}…")
            raise apps.Failure(f"build failed:\n{src}/App/Shot.swift:187:43: error: cannot find 'Gone' in scope\n"
                               f"{os.path.expanduser('~')}/Library/x.swift: error: also")
        apps.run = run
        apps.build = broken

    def run_update(self):
        apps.update(self.app, {u: ("", True) for _, u, _ in apps.devices()}, False, say=[].append,
                    apps_on={n: {"at": time.time(), "apps": {"me.demo": "1"}} for n, _, _ in apps.devices()})

    def test_files_an_approved_issue_for_the_fixer_once(self):
        self.run_update()
        self.assertIn(["issue", "create"], self.gh)
        labels = [self.created[i + 1] for i, a in enumerate(self.created) if a == "--label"]
        self.assertEqual(labels, ["broken-main", "approved", "size-small"])
        self.assertEqual(self.created[self.created.index("--repo") + 1], "me/demo-bugs")
        self.assertEqual(self.created[self.created.index("--title") + 1], f"main at {self.target[:7]} doesn't build")
        [body] = self.bodies
        self.assertIn("App/Shot.swift:187:43: error: cannot find 'Gone' in scope", body)
        self.assertNotIn(self.co + "/", body)                        # no checkout path
        self.assertIn(f"broken-{self.target[:7]}.log", body)          # the whole log is kept on the Mac
        self.assertTrue(body.startswith("<!-- bugflow-broken-main -->\n"))   # triage's gate skips it by this too
        self.assertNotIn(os.path.expanduser("~") + "/", body)        # no home directory
        self.assertIn("~/Library/x.swift", body)
        [note] = self.notes
        self.assertIn("the fixer has it: https://github.com/me/demo-bugs/issues/9", note)
        self.run_update()                                             # the same commit isn't built or filed again
        self.assertEqual(self.gh.count(["issue", "create"]), 1)

    def mac_update(self):
        self.app["mac"] = {"scheme": "DemoMac", "product": "DemoMac.app", "bundle_id": "me.demo"}
        apps.save_app(self.app)
        self.assertIsNone(quiet(apps.build_main, apps.mac_app(self.app), self.target, "main")[0])

    def test_a_mac_build_is_filed_with_no_command_to_copy(self):
        self.mac_update()
        [body] = self.bodies
        self.assertIn("`bugflow apps compile` does", body)
        self.assertIn("this Mac doesn't get it", body)
        self.assertNotIn("xcodebuild", body)

    def test_a_mac_build_broken_too_is_left_to_the_open_issue(self):
        self.run_update()
        self.issues = ["https://github.com/me/demo-bugs/issues/9"]
        self.mac_update()   # its fixer compiles both builds (apps compile)
        self.assertEqual(self.gh.count(["issue", "create"]), 1)

    def bugflow_json(self, **values):
        with open(os.path.join(self.co, ".github", "bugflow.json"), "w") as f:
            json.dump(dict({"app": "Demo", "code_repo": "me/demo", "bugs_repo": "me/demo-bugs", "owner": "me"},
                           **values), f)
        sh(self.co, "git", "commit", "-qam", "values")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.target = sh(self.co, "git", "rev-parse", "HEAD")

    def test_gets_the_bug_label(self):
        self.bugflow_json(bug_label="bug")
        self.run_update()
        labels = [self.created[i + 1] for i, a in enumerate(self.created) if a == "--label"]
        self.assertEqual(labels, ["broken-main", "approved", "size-small", "bug"])

    def test_a_public_bug_repo_gets_no_log(self):
        self.bugflow_json(code_repo="me/demo", bugs_repo="me/demo", public=True)
        self.run_update()
        [body] = self.bodies
        self.assertNotIn("cannot find", body)
        self.assertIn(f"broken-{self.target[:7]}.log", body)
        with open(os.path.join(apps.state_dir("me/demo"), f"broken-{self.target[:7]}.log")) as f:
            self.assertIn("cannot find 'Gone' in scope", f.read())

    def test_once_per_broken_stretch(self):
        self.run_update()
        self.assertEqual(self.gh.count(["issue", "create"]), 1)
        # The fixer closed it (the Mac's fault, say), and the next commit fails too: not filed again.
        commit(self.co, "c")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.run_update()
        self.assertEqual(self.gh.count(["issue", "create"]), 1)
        self.assertIn("not handed to the fixer again", apps.read_file(os.path.join(apps.HOME, "apps.log")))
        # main builds again, then breaks: that's a new stretch.
        working = apps.build
        apps.build = lambda app, src, say=print, prepared=False: (os.makedirs(apps.product_path(app, src), exist_ok=True), {
            "commit": "x", "version": "1"})[1]
        commit(self.co, "d")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.run_update()
        self.assertFalse(os.path.exists(os.path.join(apps.state_dir("me/demo"), "broken-filed")))
        apps.build = working
        commit(self.co, "e")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.run_update()
        self.assertEqual(self.gh.count(["issue", "create"]), 2)

    def test_an_open_one_takes_a_later_failure(self):
        self.issues = ["https://github.com/me/demo-bugs/issues/8"]
        self.run_update()
        self.assertNotIn(["issue", "create"], self.gh)
        [note] = self.notes
        self.assertIn("the fixer has it: https://github.com/me/demo-bugs/issues/8", note)

    def test_nothing_filed_without_the_fixer_or_its_config(self):
        apps.write_lines(os.path.join(apps.HOME, "repos"), [])
        self.run_update()
        self.assertEqual(self.gh, [])
        self.assertIn("didn't build or pass its tests, so no device gets it (", self.notes[0])

    def test_nothing_filed_when_github_says_no(self):
        def no(cmd, cwd=None, timeout=600):
            return (1, "HTTP 401: Bad credentials") if cmd[0] == "gh" else real(cmd, cwd, timeout)
        real, apps.run = apps.run, no
        self.run_update()
        self.assertIn("didn't build or pass its tests, so no device gets it (", self.notes[0])
        with open(os.path.join(apps.HOME, "apps.log")) as f:
            self.assertIn("couldn't hand main at", f.read())

    def test_signing_failure_is_not_filed(self):
        def unsigned(app, src, say=print, prepared=False):
            raise apps.Failure("build failed:\n/x: error: No Accounts: Add a new account in Accounts settings.")
        apps.build = unsigned
        self.run_update()
        self.assertEqual(self.gh, [])

    def test_excerpt_keeps_the_end(self):
        text = "\n".join(f"line {i}" for i in range(100)) + "\n" + "x" * 400
        lines = apps.excerpt(text, "/src").splitlines()
        self.assertEqual(len(lines), apps.EXCERPT)
        self.assertEqual((lines[0], len(lines[-1])), ("line 41", 300))


class ReportTests(Base):
    """apps status --json."""

    def setUp(self):
        super().setUp()
        apps.paired = lambda **kw: None   # devicectl can't say: reachable goes by the last pass (devices.seen) alone

    def test_devices_and_installs(self):
        self.log("sam", "main", self.a, "30", when="2026-11-20 10:00:00")
        self.log("lee", "feature", self.f, "31", when="2026-11-21 10:00:00")
        self.prs["feature"] = ("OPEN", 7)
        apps.event(f"Demo on Sam's device: main at {self.a}")   # the updates' notification of sam's install
        on = {"sam": {"at": apps.epoch("2026-11-25 10:00:00"), "apps": {"me.demo": "30"}},
              "lee": {"at": apps.epoch("2026-11-20 09:00:00"), "apps": {"me.demo": "1"}}}
        with open(os.path.join(apps.HOME, "devices.apps"), "w") as f:
            json.dump(on, f)
        [entry] = apps.status_json()
        self.assertEqual((entry["name"], entry["repo"], entry["main"], entry["commit"], entry["updates"]),
                         ("Demo", "me/demo", "main", self.target, True))
        sam, lee = entry["devices"]   # kids: sam and lee, in the devices file's order
        self.assertEqual((sam["name"], sam["state"], sam["installed"], sam["version"]), ("sam", "update", True, "30"))
        # lee's build is from an install since the last look: the install log's number, not the look's.
        self.assertEqual((lee["name"], lee["state"], lee["installed"], lee["version"]), ("lee", "held", True, "31"))
        self.assertIn("PR #7", lee["why"])
        self.assertEqual((sam["branch"], lee["branch"]), ("main", "feature"))
        self.assertEqual([(i["device"], i["branch"], i["version"], i["how"]) for i in entry["installs"]],
                         [("sam", "main", "30", "update"), ("lee", "feature", "31", "hand")])

    def test_a_current_device_has_main_moved_outside_the_app(self):
        # The menubar asks which devices have a PR that changed only a workflow: the one current has it (there's
        # nothing to install); one that's behind gets it with its next update.
        self.log("sam", "main", self.target, "30")
        self.log("lee", "main", self.a, "31")
        sh(self.co, "git", "checkout", "-q", "main")
        os.makedirs(os.path.join(self.co, ".github"))
        commit(self.co, ".github/audit.yml")
        sh(self.co, "git", "push", "-q", "origin", "main")
        sh(self.co, "git", "fetch", "-q")
        workflow = sh(self.co, "git", "rev-parse", "origin/main")
        sam, lee = apps.status_json([workflow, self.b])[0]["devices"]
        self.assertEqual((sam["state"], sam["contains"]), ("current", [workflow, self.b]))
        self.assertEqual((lee["state"], lee["contains"]), ("update", []))

    def test_absent_and_not_looked_at(self):
        self.log("sam", "main", self.a)
        with open(os.path.join(apps.HOME, "devices.apps"), "w") as f:
            json.dump({"sam": {"at": time.time(), "apps": {"other.app": "1"}}}, f)
        sam, lee = apps.status_json()[0]["devices"]
        self.assertEqual((sam["state"], sam["installed"], sam["version"]), ("absent", False, None))
        self.assertEqual((lee["state"], lee["installed"], lee["branch"]), ("held", None, None))   # no install from here, never looked at

    def test_install_since_the_look_counts_as_there(self):
        # The look found no developer build; a by-hand install since put one on. Until the next look, it's there.
        with open(os.path.join(apps.HOME, "devices.apps"), "w") as f:
            json.dump({"sam": {"at": apps.epoch("2026-11-20 09:00:00"), "apps": {}}}, f)
        self.log("sam", "feature", self.f, "31", when="2026-11-20 10:00:00")
        self.log("lee", "main", self.a, "30", when="2026-11-20 10:00:00")   # never looked at
        self.prs["feature"] = ("OPEN", 7)
        sam, lee = apps.status_json()[0]["devices"]
        self.assertEqual((sam["state"], sam["installed"], sam["version"]), ("held", True, "31"))
        self.assertEqual((lee["state"], lee["installed"], lee["version"]), ("update", True, "30"))

    def test_a_build_the_log_doesnt_know_is_held(self):
        # The last install from here put build 30 on; a look since found build 1 (Xcode's): the updates leave it, so
        # the report says held, not "needs an update" or "up to date". A release gives it back.
        self.log("sam", "main", self.a, "30", when="2026-11-20 10:00:00")
        self.log("lee", "main", self.target, "31", when="2026-11-20 10:00:00")
        with open(os.path.join(apps.HOME, "devices.apps"), "w") as f:
            json.dump({name: {"at": apps.epoch("2026-11-25 10:00:00"), "apps": {"me.demo": "1"}}
                       for name in ("sam", "lee")}, f)
        sam, lee = apps.status_json([self.a, self.target])[0]["devices"]
        self.assertEqual((sam["state"], sam["version"]), ("held", "1"))
        # Which fixes that build has, no one knows; `had` says which its last install from here did.
        self.assertEqual((sam["contains"], sam["had"]), ([], [self.a]))
        self.assertEqual((lee["contains"], lee["had"]), ([], [self.a, self.target]))
        self.assertIn("doesn't know (build 1, from Xcode?) (release sam)", sam["why"])
        self.assertEqual(lee["state"], "held")
        quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["sam"], app=self.co), False)
        sam, _ = apps.status_json()[0]["devices"]
        self.assertEqual((sam["state"], sam["why"]), ("update", "released from main"))
        self.assertNotIn("had", sam)

    def test_a_branch_being_tested_has_no_had(self):
        # Held on purpose: the menubar doesn't keep what merged since listed for it.
        self.log("sam", "feature", self.f, "31", when="2026-11-20 10:00:00")
        self.prs["feature"] = ("OPEN", 7)
        sam = apps.status_json([self.a, self.target])[0]["devices"][0]
        self.assertEqual(sam["state"], "held")
        self.assertNotIn("had", sam)

    def test_main_that_failed_to_build(self):
        self.log("sam", "main", self.a, "30")
        [entry] = apps.status_json()
        self.assertNotIn("failed", entry)
        state = apps.state_dir("me/demo")
        apps.write_lines(os.path.join(state, f"failed-{self.target[:7]}"), ["2026-11-25 10:00:00"])
        [entry] = apps.status_json()
        self.assertEqual((entry["failed"], entry["failed_why"], entry["build_log"]),
                         (self.target[:7], "build", os.path.join(state, "build.log")))
        apps.write_lines(os.path.join(state, f"failed-{self.target[:7]}"), ["2026-11-25 10:00:00", "signing"])
        self.assertEqual(apps.status_json()[0]["failed_why"], "signing")

    def test_reachable_is_seen_on_the_network_lately(self):
        # devicectl can't say (setUp), so Install now goes by the updates' sightings: sam within half an hour, lee hours ago.
        with open(os.path.join(apps.HOME, "devices.seen"), "w") as f:
            json.dump({"sam": time.time() - apps.RECENT + 60, "lee": time.time() - 4 * 3600}, f)
        sam, lee = apps.status_json()[0]["devices"]
        self.assertEqual((sam["reachable"], lee["reachable"]), (True, False))
        os.remove(os.path.join(apps.HOME, "devices.seen"))
        self.assertEqual([d["reachable"] for d in apps.status_json()[0]["devices"]], [False, False])   # never seen

    def test_reachable_when_on_the_network_now(self):
        # The last pass hasn't seen lee for hours, but devicectl lists it on the network as the report is made (it came
        # back since that pass): reachable, seen now. sam, seen by a pass 10 minutes ago but listed away now, has gone:
        # devicectl's answer is the word, so not reachable, and still seen when that pass saw it.
        with open(os.path.join(apps.HOME, "devices.seen"), "w") as f:
            json.dump({"sam": time.time() - 600, "lee": time.time() - 4 * 3600}, f)
        apps.paired = lambda **kw: {"00008130-BBBB0000000000000": ("Sam", False),
                               "00008110-CCCC0000000000000": ("Lee", True)}
        sam, lee = apps.status_json()[0]["devices"]
        self.assertEqual((sam["reachable"], lee["reachable"]), (False, True))
        self.assertLess(time.time() - lee["seen"], 60)
        self.assertLess(sam["seen"], time.time() - 500)
        apps.paired = lambda **kw: {"00008110-CCCC0000000000000": ("Lee", True)}   # sam not listed at all: away too
        self.assertEqual([d["reachable"] for d in apps.status_json()[0]["devices"]], [False, True])

    def test_json_from_the_command_line(self):
        out = quiet_out(apps.main, ["apps.py", "apps", "status", "--json"])
        self.assertEqual([a["name"] for a in json.loads(out)], ["Demo"])



class Notify(unittest.TestCase):
    """notify: through the notifier when it's built (a click opens the target), osascript when it isn't or fails,
    and nothing more when the owner turned the notifier's notifications off."""

    def setUp(self):
        self.saved = (apps.HOME, apps.run)
        apps.HOME = tempfile.mkdtemp()
        self.calls, self.code = [], 0
        apps.run = lambda cmd, timeout=600: (self.calls.append(cmd) or (self.code if "notifier" in cmd[0] else 0), "")

    def tearDown(self):
        apps.HOME, apps.run = self.saved

    def build(self):
        notifier = os.path.join(apps.HOME, "Notifier.app", "Contents", "MacOS", "notifier")
        os.makedirs(os.path.dirname(notifier))
        with open(notifier, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(notifier, 0o755)
        return notifier

    def test_without_the_notifier(self):
        apps.notify('Demo: "x"')
        self.assertEqual([c[0] for c in self.calls], ["osascript"])
        self.assertIn("Demo: 'x'", self.calls[0][2])

    def test_through_the_notifier(self):
        notifier = self.build()
        apps.notify("Demo failed", "/tmp/build.log")
        apps.notify("Demo on Sam's device")
        self.assertEqual(self.calls, [[notifier, "Demo failed", "/tmp/build.log"],
                                      [notifier, "Demo on Sam's device", os.path.join(apps.HOME, "apps.log")]])

    def test_falls_back_or_stays_quiet(self):
        notifier = self.build()
        self.code = 1
        apps.notify("one")
        self.assertEqual([c[0] for c in self.calls], [notifier, "osascript"])
        self.calls, self.code = [], 3
        apps.notify("two")
        self.assertEqual([c[0] for c in self.calls], [notifier])


class MacTests(Base):
    """`apps add --mac`: this Mac as the device `mac`."""

    def setUp(self):
        super().setUp()
        self.app["mac"] = {"scheme": "DemoMac", "product": "DemoMac.app", "bundle_id": "me.demo"}
        apps.save_app(self.app)
        self.mac = apps.mac_app(self.app)
        self.folder = os.path.join(self.tmp, "Applications")
        self.calls, self.state, self.quits = [], {"running": True, "window": False, "locked": False}, True
        self.fail = set()
        for name, value in (("MAC_FOLDERS", (self.folder, os.path.join(self.tmp, "Home"))),
                            ("mac_state", self.mac_state)):
            patch = mock.patch.object(apps, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        apps.run = self.run_
        self.built = []

    def mac_state(self, path, quit_=False):
        before = self.state and dict(self.state)
        if quit_:
            self.calls.append("quit")
            if self.quits and self.state:
                self.state["running"] = False
        return before

    def run_(self, cmd, cwd=None, timeout=600):
        if cmd[0] in ("ditto", "codesign", "open"):
            self.calls.append(cmd[0])
            if cmd[0] in self.fail:
                return 1, "it failed"
            if cmd[0] == "ditto":
                shutil.copytree(cmd[1], cmd[2])
            return 0, ""
        return self.saved["run"](cmd, cwd, timeout)

    def bundle(self, path, version, bundle_id="me.demo"):
        os.makedirs(os.path.join(path, "Contents"), exist_ok=True)
        with open(os.path.join(path, "Contents", "Info.plist"), "wb") as f:
            apps.plistlib.dump({"CFBundleVersion": version, "CFBundleIdentifier": bundle_id}, f)
        return path

    def installed(self, version="1"):
        return self.bundle(os.path.join(self.folder, "DemoMac.app"), version)

    def fake_build(self, broken=()):
        def build(app, src, say=print, prepared=False):
            self.built.append(app["name"])
            if app["name"] in broken:
                raise apps.Failure("build failed:\nerror: no")
            head = apps.git(src, "rev-parse", "HEAD")[1]
            product = apps.product_path(app, src)
            self.bundle(product, "7") if apps.is_mac(app) else os.makedirs(product, exist_ok=True)
            with open(os.path.join(apps.build_folder(app, src), ".bugflow-built"), "w") as f:
                json.dump({"commit": head, "version": "7"}, f)
        def build_and_read(app, src, say=print, prepared=False):
            build(app, src, say, prepared)
            return apps.built(app, src)
        apps.build = build_and_read

    def pass_(self, app=None):
        app = app or self.mac
        return quiet_out(lambda: apps.update(app, apps.MAC_KNOWN, False, print, apps.mac_inventory(app)))

    def release(self):
        apps.write_lines(os.path.join(apps.state_dir("me/demo"), "release-mac"), [""])

    def version(self):
        return apps.mac_version(self.mac)

    def leftovers(self):
        return [name for name in os.listdir(self.folder) if name.startswith(".")]

    def test_mac_has_to_be_named(self):
        self.assertEqual(apps.expand(["mac"]), [("mac", apps.MAC_UDID)])
        self.assertNotIn("mac", [n for n, _ in apps.expand(["all"])])
        with self.assertRaisesRegex(apps.Failure, "is this Mac"):
            quiet(apps.cmd_devices, apps.argparse.Namespace(action="add", name="mac", udid="0" * 24, groups=None))

    def test_held_until_released_then_replaced_and_opened_again(self):
        self.installed()
        self.fake_build()
        self.assertIn("held", self.pass_())
        self.assertEqual((self.version(), self.built), ("1", []))
        self.release()
        self.pass_()
        self.assertEqual(self.version(), "7")
        self.assertEqual(self.calls, ["ditto", "codesign", "quit", "open"])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(apps.last_install("me/demo", "mac")[1:], ("main", self.target, "7"))
        self.assertIn("DemoMac on this Mac: main at", self.notes[-1])
        self.assertIn("current", self.pass_())
        self.assertEqual(self.built, ["DemoMac"])

    def test_not_opened_when_it_was_not_running(self):
        self.installed()
        self.fake_build()
        self.release()
        self.state["running"] = False
        self.pass_()
        self.assertEqual(self.version(), "7")
        self.assertNotIn("open", self.calls)

    def test_waits_while_its_window_is_open(self):
        self.installed()
        self.fake_build()
        self.release()
        self.state["window"] = True
        self.assertIn("waiting for it to close", self.pass_())
        self.assertEqual((self.version(), self.calls), ("1", []))
        device = apps.report(self.app, {}, {"mac": time.time()}, {})["devices"][-1]
        self.assertEqual((device["name"], device["state"], device["reachable"]), ("mac", "waiting", True))
        self.assertIn("window to close", device["why"])
        self.state["locked"] = True   # nobody's at it, whatever is open
        self.pass_()
        self.assertEqual(self.version(), "7")

    def test_waits_when_macos_does_not_say(self):
        self.installed()
        self.fake_build()
        self.release()
        self.state = None
        self.pass_()
        self.assertEqual((self.version(), self.calls), ("1", []))

    def test_an_app_that_is_not_there_is_never_added_by_the_updates(self):
        self.fake_build()
        self.release()
        self.assertIn("left alone", self.pass_())
        self.installed()
        os.makedirs(os.path.join(self.folder, "DemoMac.app", "Contents", "_MASReceipt"))
        self.assertIn("left alone", self.pass_())   # the App Store's
        self.assertEqual(self.built, [])

    def test_the_old_one_stays_when_the_swap_cannot_be_done(self):
        self.installed()
        new = self.bundle(os.path.join(self.tmp, "new.app"), "7")
        for failing in ("ditto", "codesign"):
            self.fail = {failing}
            self.assertFalse(apps.install_on_mac(self.mac, new)[0])
        self.assertNotIn("quit", self.calls)   # a copy that's no good never quits the app
        self.fail, self.quits = set(), False
        self.assertIn("didn't quit", apps.install_on_mac(self.mac, new)[1])
        self.assertEqual((self.version(), self.leftovers()), ("1", []))
        self.quits, rename = True, os.rename
        def refuses(a, b):
            if a.endswith("bugflow-new"):
                raise PermissionError(1, "Operation not permitted")
            rename(a, b)
        with mock.patch.object(apps.os, "rename", refuses):
            worked, why = apps.install_on_mac(self.mac, new)
        self.assertEqual((worked, self.version(), self.leftovers()), (False, "1", []))
        self.assertIn("Operation not permitted", why)
        self.assertEqual(self.calls[-1], "open")

    def test_another_app_of_that_name_is_never_replaced(self):
        self.bundle(os.path.join(self.folder, "DemoMac.app"), "3", "com.other")
        worked, why = apps.install_on_mac(self.mac, self.bundle(os.path.join(self.tmp, "new.app"), "7"))
        self.assertFalse(worked)
        self.assertIn("another app (com.other)", why)
        self.assertEqual(self.calls, [])

    def test_an_install_cut_off_midway_is_put_right(self):
        os.rename(self.installed(), os.path.join(self.folder, ".DemoMac.app.bugflow-old"))
        self.fail = {"ditto"}
        apps.install_on_mac(self.mac, self.bundle(os.path.join(self.tmp, "new.app"), "7"))
        self.assertEqual((self.version(), self.leftovers()), ("1", []))

    def test_a_window_opened_meanwhile_stops_the_updates_not_a_hand_install(self):
        self.installed()
        new = self.bundle(os.path.join(self.tmp, "new.app"), "7")
        self.state["window"] = True
        self.assertFalse(apps.install_on_mac(self.mac, new, polite=True)[0])
        self.assertNotIn("quit", self.calls)
        self.assertTrue(apps.install_on_mac(self.mac, new)[0])

    def test_a_broken_mac_build_is_its_own(self):
        self.installed()
        self.release()
        self.fake_build(broken=("DemoMac",))
        self.pass_()
        state, short = apps.state_dir("me/demo"), self.target[:7]
        self.assertEqual(apps.failure_of(state, f"mac-{short}"), "build")
        self.assertIsNone(apps.failure_of(state, short))
        self.assertIn("this Mac doesn't get it", self.notes[-1])
        self.assertIn("this Mac doesn't get it", self.pass_())   # not built again
        self.assertEqual(self.built, ["DemoMac"])
        entry = apps.report(self.app, {}, {}, {})
        self.assertNotIn("failed", entry)
        self.assertIn("didn't build", entry["devices"][-1]["why"])
        self.assertTrue(quiet(apps.build_main, self.app, self.target, "main")[0])

    def test_the_tests_run_once_for_both_builds(self):
        ran = os.path.join(self.tmp, "ran")
        self.app["test"] = f"echo x >> {ran}"
        with open(os.path.join(self.co, ".git", "info", "exclude"), "a") as f:
            f.write("build/\n")   # as every app's .gitignore says
        self.mac = apps.mac_app(self.app)
        self.fake_build()
        for app in (self.app, self.mac):
            self.assertTrue(quiet(apps.build_main, app, self.target, "main")[1])
        self.assertEqual(self.built, ["Demo", "DemoMac"])
        self.assertEqual(len(apps.read_lines(ran)), 1)
        self.assertFalse(quiet(apps.build_main, self.app, self.target, "main")[1])   # the Mac's build left it

    def test_a_pass_goes_to_the_mac_with_no_device_listed(self):
        self.installed()
        self.fake_build()
        self.release()
        apps.save_app(dict(self.app, to=[]))
        apps.paired = lambda: None
        quiet(apps.cmd_apps_run, apps.argparse.Namespace(dry_run=False), lambda text: None)
        self.assertEqual(self.version(), "7")

    def test_release_install_now_puts_it_on_whatever_is_open(self):
        self.fake_build()
        self.state["window"] = True
        args = apps.argparse.Namespace(devices=["mac"], app=self.co, install=True)
        self.assertEqual(quiet(apps.cmd_hold, args, False), 0)
        self.assertEqual(self.version(), "7")

    def test_an_app_without_a_mac_app_refuses_it(self):
        apps.save_app({k: v for k, v in self.app.items() if k != "mac"})
        with self.assertRaisesRegex(apps.Failure, "has no Mac app"):
            quiet(apps.cmd_hold, apps.argparse.Namespace(devices=["mac"], app=self.co, install=False), False)

    def test_compile_makes_every_build_the_updates_make(self):
        ran, broken = [], set()
        def run(cmd, cwd=None, timeout=600):
            if cmd[0] == "xcodebuild":
                scheme = cmd[cmd.index("-scheme") + 1]
                ran.append((scheme, cmd[cmd.index("-derivedDataPath") + 1], "CODE_SIGNING_ALLOWED=NO" in cmd))
                return (65, "x.swift:1:1: error: no") if scheme in broken else (0, "")
            return self.saved["run"](cmd, cwd, timeout)
        apps.run = run
        self.assertEqual(quiet(apps.main, ["apps.py", "apps", "compile", self.co]), 0)
        self.assertEqual(ran, [("Demo", "build", True), ("DemoMac", os.path.join("build", "mac"), True)])
        broken.add("DemoMac")   # the devices' build passing isn't enough
        self.assertEqual(quiet(apps.main, ["apps.py", "apps", "compile", self.co]), 1)
        self.assertEqual(self.calls, [])   # nothing copied, quit or opened

    def test_built_for_macos_in_its_own_folder(self):
        ran = []
        def run(cmd, cwd=None, timeout=600):
            if cmd[0] == "xcodebuild":
                ran.append(cmd)
                self.bundle(os.path.join(cwd, "build", "mac", "Build", "Products", "Debug", "DemoMac.app"), "2")
                return 0, ""
            return self.saved["run"](cmd, cwd, timeout)
        apps.run = run
        self.assertEqual(quiet(self.saved["build"], self.mac, self.co, print, True)["version"], "2")
        self.assertIn("DemoMac", ran[0])
        self.assertTrue(any(part.startswith("platform=macOS") for part in ran[0]))
        self.assertEqual(ran[0][ran[0].index("-derivedDataPath") + 1], os.path.join("build", "mac"))


PACKAGE = """Activity Resolver Table:
  Non-Data Actions:
    591b6b8 me.demo.android/.Main

Packages:
  Package [me.demo.android] (dee9db0):
    versionCode=1 minSdk=29 targetSdk=35
    versionName=%s
    flags=[ %sHAS_CODE ALLOW_CLEAR_USER_DATA ]
    User 0: ceDataInode=63591 installed=%s hidden=false stopped=false
"""


class AndroidTests(Base):
    """`apps add --android`: an Android device, over adb."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(apps.HOME, "devices"), "a") as f:
            f.write("moto adb:ZT1 parents\n")
        self.app.update(to=["dan", "moto"], android={"dir": "android", "module": "app", "product": "app-debug.apk",
                                                     "bundle_id": "me.demo.android"})
        apps.save_app(self.app)
        self.android = apps.android_app(self.app)
        self.version, self.debuggable, self.there, self.awake, self.showing = "0.1", "DEBUGGABLE ", "true", "Asleep", "true"
        self.calls, self.install, self.built = [], (0, "Success"), []
        self.listing = "List of devices attached\nZT1  device usb:1X product:p model:moto_g device:k transport_id:6\n"
        self.squad = None   # what DeviceSquad's own adb server lists; None: it isn't running
        self.squad_version = 41
        self.saved_server_version = apps.adb_server_version
        for patch in (mock.patch.object(apps, "adb", self.adb),
                      mock.patch.object(apps, "adb_server_version", lambda port: self.squad and self.squad_version)):
            patch.start()
            self.addCleanup(patch.stop)

    def adb(self, *args, timeout=60):
        if args[0] == "devices":
            return 0, self.listing
        if args == ("version",):
            return 0, "Android Debug Bridge version 1.0.41\nVersion 37.0.3-1\n"
        if args[:4] == ("-H", "127.0.0.1", "-P", "5039"):
            self.assertEqual(self.squad_version, 41, "adb would kill DeviceSquad's server")
            args = args[4:]
            if args[0] == "devices":
                return 0, self.squad
            self.assertEqual(args[:2], ("-s", "Android.local:35183"))
            if args[2:] == ("shell", "getprop", "ro.serialno"):
                return self.serialno
            self.through.append(args[2])
        else:
            self.assertEqual(args[:2], ("-s", "ZT1"))
        if args[2:5] == ("shell", "dumpsys", "package"):
            return 0, PACKAGE % (self.version, self.debuggable, self.there)
        if args[2] == "shell" and args[3].startswith("dumpsys power"):
            return 0, f"  mWakefulness={self.awake}\n      showing={self.showing}\n"
        self.calls.append(args[2:])
        if args[2] == "install" and self.install[0] == 0:
            self.version = "0.1+bugflow.7"
        return self.install

    def fake_build(self, broken=()):
        def build(app, src, say=print, prepared=False):
            self.built.append(app["name"])
            if app["name"] in broken:
                raise apps.Failure("build failed:\ne: no")
            product = apps.product_path(app, src)
            if apps.is_android(app):
                os.makedirs(os.path.dirname(product), exist_ok=True)
                apps.write_lines(product, ["apk"])
            else:
                os.makedirs(product, exist_ok=True)
            return apps.built_as(app, src, apps.git(src, "rev-parse", "HEAD")[1], False, "7")
        apps.build = build

    def pass_(self):
        known = apps.adb_paired()
        found = {"moto": {"at": time.time() - 5, "apps": dict(apps.device_apps("adb:ZT1"))}}
        return quiet_out(lambda: apps.update(self.android, known, False, print, found))

    def release(self):
        apps.write_lines(os.path.join(apps.state_dir("me/demo"), "release-moto"), [""])

    def test_each_build_goes_only_to_its_own_kind_of_device(self):
        self.assertEqual([n for n, _ in apps.targets_of(self.app)], ["dan"])
        self.assertEqual([n for n, _ in apps.targets_of(self.android)], ["moto"])
        self.assertEqual([a["name"] for a in apps.variants(self.app)], ["Demo", "Demo (Android)"])
        self.assertEqual([a["name"] for a in apps.variants(dict(self.app, to=["moto"]))], ["Demo (Android)"])
        self.assertEqual([[n for n, _ in some] for _, some in apps.split(self.app, apps.expand(["all"]))],
                         [["dan", "sam", "lee"], ["moto"]])
        plain = {k: v for k, v in self.app.items() if k != "android"}
        self.assertEqual([[n for n, _ in some] for _, some in apps.split(plain, apps.expand(["all"]))],
                         [["dan", "sam", "lee"]])
        with self.assertRaisesRegex(apps.Failure, "has no Android app"):
            apps.split(plain, apps.expand(["moto"]))

    def test_adb_devices_by_usb_and_wireless(self):
        self.listing = ("List of devices attached\n"
                        "adb-ZT1-aBc123._adb-tls-connect._tcp device product:p model:moto_g device:k\n"
                        "ZT2 unauthorized usb:1X\nZT3 offline\n")
        self.assertEqual(apps.adb_devices()["ZT1"][:2], ("adb-ZT1-aBc123._adb-tls-connect._tcp", "device"))
        self.assertEqual(apps.adb_paired(), {"adb:ZT1": ("moto g", True), "adb:ZT2": ("Android device", False),
                                             "adb:ZT3": ("Android device", False)})
        self.listing += "ZT1 device usb:2X model:moto_g\n"
        self.assertEqual(apps.adb_devices()["ZT1"][0], "ZT1")
        with mock.patch.object(apps, "tunnels", lambda timeout: {"U1": ("Phone", "connected")}):
            self.assertEqual(self.saved["paired"]()["adb:ZT1"], ("moto g", True))

    def test_a_phone_only_devicesquads_adb_server_reaches(self):
        self.through, self.serialno = [], (0, "ZT1\r\n")
        self.listing = "List of devices attached\n"
        self.assertEqual(apps.adb_paired(), {})
        self.squad = "List of devices attached\nAndroid.local:35183  device product:p model:moto_g transport_id:1\n"
        self.assertEqual(apps.adb_paired(), {"adb:ZT1": ("moto g", True)})
        self.fake_build()
        apps.locked, apps.installed_version = self.saved["locked"], self.saved["installed_version"]
        self.release()
        self.pass_()
        self.assertEqual(self.version, "0.1+bugflow.7")
        self.assertIn("install", self.through)
        # On a cable too: the shared server's.
        self.listing += "ZT1  device usb:1X model:moto_g\n"
        self.assertEqual(apps.adb_devices()["ZT1"], ("ZT1", "device", "moto g", ()))
        # The cable isn't allowed yet: the one that's ready.
        self.listing = "ZT1  unauthorized usb:1X\n"
        self.assertEqual(apps.adb_devices()["ZT1"][0], "Android.local:35183")
        # It doesn't say its serial number, or isn't ready to be asked: not taken for a listed device.
        self.listing, self.serialno = "", (1, "error: closed")
        self.assertEqual(apps.adb_paired(), {"adb:Android.local:35183": ("moto g", True)})
        self.squad, self.serialno = "Android.local:35183  offline\n", None
        self.assertEqual(apps.adb_paired(), {"adb:Android.local:35183": ("Android device", False)})

    def test_devicesquads_adb_server_of_another_version_is_left_alone(self):
        self.listing, self.squad = "", "Android.local:35183  device model:moto_g\n"
        self.squad_version = 40
        self.assertEqual(apps.adb_paired(), {})   # adb() fails the test if that server is sent anything

    def test_an_adb_servers_version(self):
        ask = self.saved_server_version
        def served(answer):
            with socket.create_server(("127.0.0.1", 0)) as server:
                def serve():
                    client = server.accept()[0]
                    with client:
                        self.assertEqual(client.recv(16), b"000chost:version")
                        client.sendall(answer)
                thread = threading.Thread(target=serve)
                thread.start()
                found = ask(server.getsockname()[1])
                thread.join()
                return found, server.getsockname()[1]
        found, port = served(b"OKAY00040029")
        self.assertEqual(found, 41)
        self.assertIsNone(served(b"HTTP/1.1 400 Bad Request")[0])
        self.assertIsNone(ask(port))   # nothing there any more

    def test_a_device_listed_by_its_address_keeps_it(self):
        with open(os.path.join(apps.HOME, "devices"), "a") as f:
            f.write("tablet adb:10.0.0.5:5555\n")
        self.listing = "10.0.0.5:5555  device model:tab\n"   # asking it for its serial number would fail adb()'s check
        self.assertEqual(apps.adb_paired(), {"adb:10.0.0.5:5555": ("tab", True)})

    def test_which_build_is_on_it(self):
        ask = lambda: self.saved["installed_version"]("adb:ZT1", "me.demo.android")[0]   # noqa: E731
        self.assertEqual(ask(), "code-1")
        self.version = "0.1+bugflow.42"
        self.assertEqual(ask(), "42")
        self.debuggable = ""
        self.assertEqual(ask(), "none")   # a release build, or Play's: left alone
        self.debuggable, self.there = "DEBUGGABLE ", "false"
        self.assertEqual(ask(), "none")   # uninstalled, its data kept
        with mock.patch.object(apps, "adb", lambda *a, **k: (0, "Unable to find package: me.demo.android\n")):
            self.assertEqual(ask(), "none")
        with mock.patch.object(apps, "adb", lambda *a, **k: (0, "")):
            self.assertIsNone(ask())      # said nothing: not taken for an answer
        with mock.patch.object(apps, "adb", lambda *a, **k: (1, "adb: device 'ZT1' not found")):
            self.assertIsNone(ask())

    def test_held_until_released_then_updated_when_the_screen_is_off(self):
        self.fake_build()
        apps.locked, apps.installed_version = self.saved["locked"], self.saved["installed_version"]
        self.assertIn("held", self.pass_())
        self.assertEqual((self.built, self.calls), ([], []))
        self.release()
        self.awake, self.showing = "Awake", "false"
        self.assertIn("in use (unlocked)", self.pass_())
        self.assertEqual(self.calls, [])
        self.showing = "true"
        self.pass_()
        self.assertEqual([c[:3] for c in self.calls], [("install", "-r", "-d")])
        self.assertTrue(self.calls[0][3].endswith("/android/app/build/outputs/apk/debug/app-debug.apk"))
        self.assertEqual(apps.last_install("me/demo", "moto")[1:], ("main", self.target, "7"))
        self.assertIn("Demo (Android) on Moto's device: main at", self.notes[-1])
        self.assertIn("current", self.pass_())
        # Android Studio's build since: left alone.
        os.makedirs(os.path.join(self.co, "android"))
        commit(self.co, "android/c")
        sh(self.co, "git", "push", "-q", "origin", "main")
        self.target = sh(self.co, "git", "rev-parse", "HEAD")
        self.version = "0.1"
        self.pass_()
        self.assertIn("(build code-1, from Android Studio?), so the updates leave it", self.notes[-1])
        self.assertEqual(len(self.calls), 1)

    def test_a_refused_install_is_not_retried_and_says_why(self):
        self.fake_build()
        apps.locked, apps.installed_version = self.saved["locked"], self.saved["installed_version"]
        self.release()
        self.install = (1, "adb: failed to install x.apk: Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures]")
        self.assertIn("signed with another key", self.pass_())
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(apps.last_install("me/demo", "moto"))
        self.assertEqual(apps.reason("adb: Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]"),
                         "INSTALL_FAILED_INSUFFICIENT_STORAGE")
        self.assertEqual(apps.reason("error: device offline"), apps.NOT_ANSWERING)
        self.assertIn("USB debugging", apps.reason("error: device unauthorized."))

    def test_a_broken_android_build_is_its_own(self):
        self.fake_build(broken=("Demo (Android)",))
        self.release()
        self.pass_()
        state, short = apps.state_dir("me/demo"), self.target[:7]
        self.assertEqual(apps.failure_of(state, f"android-{short}"), "build")
        self.assertIsNone(apps.failure_of(state, short))
        self.assertIn("no Android device gets it", self.notes[-1])
        found = {"dan": {"at": time.time(), "apps": {}},
                 "moto": {"at": time.time(), "apps": {"me.demo.android": "code-1"}}}
        entry = apps.report(self.app, found, {}, {})
        self.assertNotIn("failed", entry)
        self.assertEqual([(d["name"], d["android"]) for d in entry["devices"]], [("dan", False), ("moto", True)])
        self.assertIn("didn't build", entry["devices"][1]["why"])

    def test_only_what_changes_the_android_app_counts(self):
        def push(path, text="x"):
            os.makedirs(os.path.join(self.co, os.path.dirname(path)), exist_ok=True)
            with open(os.path.join(self.co, path), "w") as f:
                f.write(text)
            sh(self.co, "git", "add", path)
            sh(self.co, "git", "commit", "-qm", path)
            sh(self.co, "git", "push", "-q", "origin", "main")
            return sh(self.co, "git", "rev-parse", "HEAD")
        push("ios/project.yml", "name: Demo  # not android\n")
        has = push("android/app/build.gradle.kts", "// see ios/\n")
        self.log("moto", "main", has, "7")
        self.log("dan", "main", has, "7")
        self.app["dir"] = "ios"
        ios, android = push("ios/a.swift"), None
        self.assertEqual(apps.verdict(apps.android_app(self.app), "moto", ios, "main")[0], "current")
        self.assertEqual(apps.verdict(self.app, "dan", ios, "main")[0], "update")
        android = push("android/app/A.kt")
        self.assertEqual(apps.verdict(apps.android_app(self.app), "moto", android, "main")[0], "update")

    def test_detects_the_module(self):
        top = os.path.join(self.tmp, "top")
        for path, text in (("gradlew", ""), ("lib/build.gradle", "android {}"),
                           ("app/build.gradle.kts", '    applicationId = "me.demo.android"\n')):
            apps.write_lines(os.path.join(top, "android", path), [text])
        self.assertEqual(apps.detect_android(top, "android"), self.app["android"])
        apps.write_lines(os.path.join(top, "android", "wear", "build.gradle"), ["  applicationId 'me.wear'"])
        with self.assertRaisesRegex(apps.Failure, "more than one module.*app, wear"):
            apps.detect_android(top, "android")
        with self.assertRaisesRegex(apps.Failure, "no Gradle project"):
            apps.detect_android(top, "")

    def test_a_build_has_to_be_what_was_asked_for(self):
        src = os.path.join(self.tmp, "src")
        made = {"applicationId": "me.demo.android",
                "elements": [{"outputFile": "app-debug.apk", "versionName": "0.1+bugflow.7"}]}
        def says(**changed):
            out = os.path.join(os.path.dirname(apps.product_path(self.android, src)), "output-metadata.json")
            apps.write_lines(out, [json.dumps(dict(made, **changed))])
        with mock.patch.object(apps, "gradle", lambda *a: (0, "")):
            says()
            self.assertEqual(apps.android_build(self.android, src, "7"), "7")
            with self.assertRaisesRegex(apps.Failure, "no build number"):
                apps.android_build(self.android, src, "8")
            says(applicationId="me.other")
            with self.assertRaisesRegex(apps.Failure, "it built me.other"):
                apps.android_build(self.android, src, "7")
        failed = "> Task :app:compileDebugKotlin FAILED\ne: file:///A.kt:1:1 Unresolved reference\n"
        with mock.patch.object(apps, "gradle", lambda *a: (1, failed)):
            with self.assertRaisesRegex(apps.Failure, "^build failed:\ne: file:///A.kt:1:1 Unresolved reference$"):
                apps.android_build(self.android, src, "7")

    def test_hold_and_names(self):
        args = apps.argparse.Namespace(devices=["moto"], app=self.co, install=False)
        quiet(apps.cmd_hold, args, True)
        self.assertIn("on hold", apps.verdict(self.android, "moto", self.target, "main")[1])
        with self.assertRaisesRegex(apps.Failure, "is an Android device"):
            apps.cmd_apps_name(apps.argparse.Namespace(device="moto", name="X", clear=False, app=self.co))


class ServerTests(Base):
    """`apps add --server`: an app's server, deployed with npm (replaced here)."""

    def setUp(self):
        super().setUp()
        self.push("relay/package.json", '{"scripts": {"deploy": "wrangler deploy"}}')
        self.app.update(to=[], server={"dir": "relay"})
        apps.save_app(self.app)
        self.server = apps.server_app(self.app)
        self.npm, self.fails = [], None
        real = apps.run

        def run(cmd, cwd=None, timeout=600, env=None):
            if cmd[0] != "npm":
                return real(cmd, cwd=cwd, timeout=timeout, env=env)
            self.npm.append((" ".join(cmd[1:3]), os.path.basename(cwd), sh(cwd, "git", "rev-parse", "HEAD")))
            return (1, "no") if cmd[1:3] == self.fails else (0, "ok")

        apps.run = run

    def push(self, path, text):
        os.makedirs(os.path.dirname(os.path.join(self.co, path)), exist_ok=True)
        apps.write_lines(os.path.join(self.co, path), [text])
        sh(self.co, "git", "add", path)
        sh(self.co, "git", "commit", "-qm", path)
        sh(self.co, "git", "push", "-q", "origin", "main")
        return sh(self.co, "git", "rev-parse", "HEAD")

    def pass_(self, dry=False):
        """(whether it acted, the npm commands it ran)"""
        self.npm.clear()
        return apps.update_server(self.server, dry, lambda text: None), [cmd for cmd, _, _ in self.npm]

    ALL = ["ci --no-audit", "run test", "run deploy"]

    def test_deploys_once_and_again_only_when_its_folder_changes(self):
        self.assertEqual(self.pass_(dry=True), (False, []))
        self.assertEqual(self.pass_(), (True, self.ALL))
        self.assertEqual(self.pass_(), (False, []))
        self.push("ios/a.swift", "app")
        self.assertEqual(self.pass_(), (False, []))
        head = self.push("relay/index.ts", "new")
        self.assertEqual(self.pass_(), (True, self.ALL))
        self.assertEqual({(where, at) for _, where, at in self.npm}, {("relay", head)})   # main's, not a stale checkout
        self.assertEqual(len(self.notes), 2)

    def test_failed_tests_deploy_nothing_and_are_tried_again_hourly(self):
        self.fails = ["run", "test"]
        self.assertEqual(self.pass_(), (True, self.ALL[:2]))
        self.assertEqual(self.pass_(), (False, []))
        failed = apps.server_file(self.server, "failed")
        os.utime(failed, (time.time() - 3700,) * 2)
        self.assertEqual(self.pass_(), (True, self.ALL[:2]))
        self.assertEqual(len(self.notes), 1)   # once for this version, however many tries
        self.fails = None
        self.push("relay/index.ts", "fixed")   # a new version doesn't wait for the hour
        self.assertEqual(self.pass_(), (True, self.ALL))
        self.assertFalse(os.path.exists(failed))

    def test_hold_and_release(self):
        self.pass_()
        args = apps.argparse.Namespace(devices=["server"], app=self.co)
        quiet(apps.cmd_hold, args, True)
        self.push("relay/index.ts", "new")
        self.assertEqual(self.pass_(), (False, []))
        args.devices = ["server"]
        quiet(apps.cmd_hold, args, False)
        self.assertEqual(self.pass_(), (True, self.ALL))
        # Released, it's deployed even with nothing new on main: a branch's may be what's there.
        for hold in (True, False):
            args.devices = ["server"]
            quiet(apps.cmd_hold, args, hold)
        self.assertEqual(self.pass_(), (True, self.ALL))

    def test_a_pass_deploys_the_server_before_the_app_and_a_failure_keeps_nothing_from_it(self):
        self.app["to"] = ["sam"]
        apps.save_app(self.app)
        order = []
        self.fails = ["run", "deploy"]
        with mock.patch.object(apps, "paired", lambda: {}), \
                mock.patch.object(apps, "update", lambda app, *rest: order.append((app["name"], len(self.npm)))):
            quiet(apps.cmd_apps_run, apps.argparse.Namespace(dry_run=False))
        self.assertEqual(order, [("Demo", 3)])

    def test_an_app_with_only_a_server_still_gets_its_pass(self):
        with mock.patch.object(apps, "paired", lambda: {}):
            quiet(apps.cmd_apps_run, apps.argparse.Namespace(dry_run=False))
        self.assertEqual(len(self.npm), 3)

    def test_status_does_not_call_an_app_with_only_a_server_by_hand(self):
        with mock.patch.object(apps, "paired", lambda: {}):
            out = quiet_out(apps.cmd_apps_status, apps.argparse.Namespace())
        self.assertNotIn("by hand", out)
        self.assertIn("server     update", out)
        self.assertEqual(self.npm, [])

    def test_add_checks_the_folder(self):
        self.assertEqual(apps.detect_server(self.co, "relay/"), {"dir": "relay"})
        for folder in ("ios", ".", "../relay", "/relay"):
            with self.assertRaises(apps.Failure):
                apps.detect_server(self.co, folder)

    def test_a_device_cannot_take_its_name(self):
        with self.assertRaisesRegex(apps.Failure, "app's server"):
            apps.cmd_devices(apps.argparse.Namespace(action="add", name="server", udid="adb:ZT1", groups=None))


if __name__ == "__main__":
    unittest.main()
