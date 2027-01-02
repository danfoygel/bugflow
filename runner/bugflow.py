"""bugflow's runner, the parts that need no Claude. bin/bugflow calls it; every command takes a code repo's checkout.

  bugflow.py config <checkout> [key]     the working tree's .github/bugflow.json (main's if it has none), checked;
                                         with a key, one value of main's (app; bugs_repo and owner_name with their
                                         defaults); exit 1 if it has none
  bugflow.py check <checkout>            is there work for the fixer? One reason per line; exit 0 work, 1 none, 2
                                         GitHub unreadable. Warnings (things only the owner can sort out) go to stderr
  bugflow.py jobs <checkout>             the same check as the runner's jobs, one per line, tab-separated: kind
                                         (approve, finish, merge, ask, unreachable, close, notify, review, localreview,
                                         device or fix),
                                         issue number, tier and reason
  bugflow.py watch <checkout>…           which of them had an issue or PR change on GitHub since the last watch, a
                                         line each: a conditional request per repo, free when nothing changed
                                         (watch()); keeps their ETags in BUGFLOW_HOME's watch
  bugflow.py approve <checkout> <issue>  the owner's approval of the issue's plan (pending_approval): labeled
                                         approved and said so on it, through `gh`; a line saying what it did
  bugflow.py unreachable <checkout> <issue>
                                         give up on the issue's device data, no device reachable for a day
                                         (unreachable()): labeled device-unreachable in place of needs-device and
                                         said so on it, through `gh`; a line saying what it did
  bugflow.py fixer <checkout> <tier>     a tier's (small, large, housekeeping) settings: "model effort budget_usd";
                                         the tier `review` is the local review's (review.model and so on), and
                                         `optimize` the optimizer's
  bugflow.py optimize-due <checkout>     whether the optimizer is due (optimize_due): "<since> <fixes>", the epoch
                                         seconds its stretch starts and the fixer's PRs merged since; exit 1 not due
                                         (or off), 2 GitHub unreadable. Writes the state's optimize.checked
  bugflow.py digest <checkout> <since>   the repo's sessions since <since> (epoch seconds), a few lines each, for the
                                         optimizer (runner/prompts/optimize.md)
  bugflow.py optimize-inputs <checkout> <dir> <since>
                                         the optimizer session's inputs in <dir>: the digest, the issues it has filed
                                         (in the code repo and bugflow's) and the fixes merged since (optimize_inputs)
  bugflow.py optimize-post <checkout> <dir>
                                         file what it proposed in <dir>/out, as issues and comments in the code repo
                                         or bugflow's, through `gh`;
                                         a line per proposal (optimize_post)
  bugflow.py sources <checkout>          where its bug reports are: "bugs" (bugs_repo, or the code repo's issues when
                                         it has none), and "code" too with code_issues; a line each. Every command
                                         below works on one, BUGFLOW_SOURCE's (default bugs); status, on them all
  bugflow.py status <checkout>           every open bug report and PR, and what each is waiting for
  bugflow.py status-json [--timed] <checkout>…
                                         the same as JSON, for each checkout (bugflow's menubar app reads it); a repo
                                         that can't be read has an `error`. --timed (the menubar's refreshes, but for its
                                         button's): a repo nothing changed in isn't read again (quiet_status)
  bugflow.py stats <checkout>…           each checkout's last 30 days on GitHub, as JSON (stats_json): the issues and PRs
                                         opened and the Claude runs in GitHub Actions; one that can't be read is left out
  bugflow.py sweep-branches <checkout> [branch…]
                                         the local fix branches (claude/bug-*, or issue-* in the code repo's pass)
                                         merged or closed PRs left, none out in a worktree or with commits only here,
                                         a line each (sweep_branches; deletes none); with branches, delete those (no
                                         GitHub: git's checks again, sweep_delete), a line per branch deleted
  bugflow.py render <checkout> <file>    a template (the fixer's SKILL.md) with the repo's values filled in
  bugflow.py verify <dir>                run origin/main's `verify` commands in <dir> (a fix's worktree) in one
                                         go: a line per command, the end of each failing one's log; exit 0 all ran and
                                         passed, 1 one failed, 2 passed but some left to the session (see verify())
  bugflow.py unpin-packages <dir>        drop the pins of the owner's own Swift packages from <dir>'s untracked
                                         Package.resolved files, and its builds' package states, so its next build
                                         takes their newest allowed versions (see unpin_packages); a line per file
  bugflow.py result summary|title|status|how|cut-short|go-cost <log>
                                         a run's stream (claude -p --output-format stream-json): "$cost last
                                         words", its "Title: …" line, how it ended (success, an error kind; how: in
                                         words for the owner), what its last go left going in the background as it
                                         ended (cut_short, a line each), or what that go cost

Every command but `config` alone reads the config from the checkout's origin/main (the working tree's when main has
none); `config` alone prefers the working tree. Read-only but for `verify`, which runs the repo's own commands, `optimize-due`'s marks, `optimize-inputs`'s files,
`optimize-post`, which files the optimizer's issues, `unpin-packages`, `sweep-branches` given branches, `watch`'s ETags, `status-json`'s cache of issues (status.cache in each
repo's state directory) and its last answers (status.quiet beside it), `stats`'s cache (stats.cache beside it), and when a GitHub rate limit that ran out resets (BUGFLOW_HOME's ratelimit.*: see gh): it
only asks GitHub (through `gh`, logged in as the owner; status's lists with curl and gh's token, over one
connection) and reads files. Python 3.9, no packages.
"""
import base64
import functools
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from glob import glob

CONFIG = ".github/bugflow.json"
NOTES = ".github/bugflow.md"
HERE = os.path.dirname(os.path.abspath(__file__))
SECTIONS = ("About", "Triage", "Review", "Risk", "Fix", "Privacy")
# Not every repo has these: `bugflow config` doesn't ask for them. Ship is for plugin/skills/shipit; Devices, how the
# fixer reads the app's devices, turns on triage's device handoff (needs-device) and goes into the fixer's step 7;
# Audit is the owner's instructions for the audit workflow (.github/workflows/audit.yml), which reads it from main.
OPTIONAL_SECTIONS = ("Ship", "Devices", "Audit")

# What the fixer's comments carry, so the triage Action ignores them and these checks can tell them from the owner's
# own (the fixer posts as the owner, through `gh`). The same strings are in the workflows and the fixer's SKILL.md.
MARK = "<!-- claude-desktop -->"
FIX_READY = "🛠 Fix ready (Claude, desktop)"
ADDRESSED = "🛠 Review addressed (Claude, desktop)"
STILL_FINDINGS = "Review still has findings (Claude, desktop)"
MERGED_MAIN = "🛠 Merged main (Claude, desktop)"
CONFLICTS_LEFT = "Conflicts not resolved (Claude, desktop)"
CONFLICTS = "Conflicts with main"  # what the menubar says of a PR that does
SHIPIT = ": run shipit in its session"  # and, of the owner's own, what to do about it
CHECKS_FIXED = "🛠 Checks fixed (Claude, desktop)"
CHECKS_LEFT = "Checks not fixed (Claude, desktop)"
CHECKS_ROUNDS = 3  # "Checks fixed" comments on a PR before its failing checks are the owner's
# Triage's handoff: an issue whose answer is on a device, for the fixer to pull (step 7).
NEEDS_DEVICE = "needs-device"
# A device data job waits, with no session, while devicectl lists paired devices and none is on the network
# that `bugflow devices` names (devices_reachable); after DEVICE_WAIT of that, the runner gives up on its own (unreachable()), labeling it this in
# place of needs-device, so the owner can find those reports. When each began waiting: DEVICE_WAITING in the state.
DEVICE_UNREACHABLE = "device-unreachable"
DEVICE_WAIT = timedelta(days=1)
DEVICE_WAITING = "device.waiting"
BROKEN = "broken-main"   # an issue the app updates filed, approved, when main didn't build (runner/apps.py)
# Small fixes triage says belong together (the same screen or files) go in one session and one PR: its **Fix with:**
# line names the others. The same strings are in the Triage workflow and SKILL.md.
TRIAGE = "### 🤖 Triage (Claude)"
TRIAGE_BOT = "github-actions"   # who posts triage's comments: the Triage workflow's token
FIX_WITH = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\*\*Fix with:?\*\*:?(.*)$", re.I | re.M)
GROUP_MAX = 5    # issues in one grouped fix: past that a PR is too big to review, and one blocked issue holds up more
WITH = ", with "   # a grouped fix job's reason: "<lead>: approved, with <ref>, <ref>" (bin/bugflow and the menubar read it)
# A plan that builds on another issue's (reads a setting it adds, say) waits for that one to land: triage's **After:**
# line names the issues to land first, and the fixer holds the issue, approved or not, until each is closed as fixed
# or its PR is merged (waits_for, held_back). The latest triage with the line decides, and `**After:** none` lets it
# go. When the other issue's triage finds the link (an older issue can't be named by a newer one's triage otherwise),
# it writes **Before:**, and the Triage workflow posts a WAITS notice with its marker on each issue it names: one posted
# since that issue's latest **After:** line adds to it. The same strings are in the Triage workflow and SKILL.md.
AFTER = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\*\*After:?\*\*:?(.*)$", re.I | re.M)
WAITS = "### ⏳ Waits for"
WAITS_MARK = re.compile(r"<!-- bugflow-after: (\d+) -->")
SUMMARY = "### 🤖 Review (Claude)"
# What the local review's comments carry (runner/review.py posts them as the owner, through `gh`), so they don't count
# as the owner's own words. The same string is in the fixer's SKILL.md and the Review workflow.
REVIEW_MARK = "<!-- bugflow-review -->"
# What BugFiler (the in-app bug reporter apps add, danfoygel/bugfiler) ends its comments with: an in-app reply, or a
# report added to an existing issue, `<!-- bugfiler-from {"name": "<who wrote it>"} -->`. It posts them with the app's
# token, which is the owner's, but they're the words of whoever typed that name in the app: never the owner's (no 👍
# or feedback), nor the fixer's or a review's whatever markers they contain, so by_owner leaves them out. The same
# string is in the Triage and Review workflows and the fixer's SKILL.md.
BUGFILER = "<!-- bugfiler-from "
# On a summary of the fixer's own review (it ran it in its session before pushing; the local review posts it): the
# fixer has weighed its findings already, so they're the owner's, not another run's. The same string is in SKILL.md.
SELF_MARK = "<!-- bugflow-self-review -->"
REVIEWED = re.compile(r"\*\*Reviewed:\*\*\s*`?([0-9a-f]{7,40})")
# What a Claude run in GitHub Actions cost, as the hidden marker the workflow ends the comment it posts for the run
# with (triage.yml's "Post the triage", review.yml's "Post the review" and "Decide the risk": the same string as there):
# its step (triage, review or risk), its cost and its run (id and attempt). Claude writes those comments, but the
# workflows post them, taking out any marker in what it wrote; only TRIAGE_BOT's comments count, as anyone else can
# write one, and each step's run once.
CLOUD_COST = re.compile(r"<!-- bugflow-cost: (triage|review|risk) ([0-9]+(?:\.[0-9]+)?) run=([0-9]+-[0-9]+) -->")
# How long that run took, in seconds, as a marker of its own beside it (CLOUD_COST stays as it was, so a bugflow from
# before this still reads it); none on comments from before the workflows wrote it.
CLOUD_TIME = re.compile(r"<!-- bugflow-time: (triage|review|risk) ([0-9]+) run=([0-9]+-[0-9]+) -->")

# A PR that changes what's on screen shows it in before and after screenshots (or recordings), and a fix that does
# merges only on the owner's 👍. The review says which PRs change the screen, in its summary's **On screen:** line, and
# shows_before_after reads whether the description has both, so neither the author's word nor the `screenshots` label
# stands in for them. One without them is blocked, labeled `needs-screenshots`: by the fixer when it can't take them, by
# the runner once the fixer has had its go (review.py ask), or by the review on the owner's own PR. Once a fix is ready
# but for the 👍, the runner labels it `awaiting-approval` (review.py ask).
SCREENSHOTS = "screenshots"
NO_SCREENSHOTS = "needs-screenshots"
AWAITING = "awaiting-approval"
SHOTS_BLOCKED = "Blocked: needs before/after screenshots"  # also the review's status, there and in the Review workflow
# An image or recording in a PR's description: ![alt](url), <img> or <video>, a link to a video, a bare attachment.
# The same rules are in the Review workflow's "Check the screenshots", which test_workflows holds to these.
MEDIA = re.compile(r"!\[(?P<alt>[^\]\n]*)\]\((?P<url>[^)\s]+)[^)\n]*\)|<(?:img|video)\b(?P<tag>[^>]*)>|"
                   r"\[(?P<text>[^\]\n]*)\]\((?P<video>[^)\s]+\.(?:mp4|mov|webm|gif)[^)\s]*)\)|"
                   r"(?P<bare>https://github\.com/user-attachments/assets/[\w-]+)", re.I)
NOT_SHOWN = re.compile(r"<!--.*?-->|^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.S | re.M)  # comments and code blocks
# A table row, a heading or a bold label, or a line of just the word (a `:` or `(dark)` after it), an image after it or not.
SHOT_LABEL = re.compile(r"^[ \t]*(?:(?:\||#|(?:[-*][ \t]+)?\*\*).*$|"
                        r"(?:[-*][ \t]+)?[*_]*(?:before|after)\b[*_]*[ \t]*(?:\([^)\n]*\))?[ \t]*:?[*_]*[ \t\r]*"
                        r"(?:$|!\[|<(?:img|video)\b|https://github\.com/user-attachments/))", re.I | re.M)
# The review's **Findings:** entry, from its first word (on the next line when it's a list), and what says there are none.
FINDINGS = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\*\*Findings:?\*\*:?\s*(.*)$", re.I | re.M)
NO_FINDINGS = re.compile(r"[-*_ \t]*(?:none|no findings)\b[*_]*[ \t]*(?:$|[.,;:(–—-])", re.I)
OFF_DIFF = "**On lines outside the diff:**"  # review.py's summary_text: findings that fit on no line of the diff
# The review's line, at the start of a line or a bullet (a quote of it mid-line isn't one), with the colon in or
# after the bold:
# its first word, yes or no.
ON_SCREEN = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\*\*On screen:?\*\*:?[ \t]*(\w*)", re.I | re.M)
# On the fixer's own re-review of the same commit, or after the PR's title or description changed (review.py's
# summary_text): the fixer writes that text, so the fix waits for the owner's 👍 whatever the review says.
REREVIEWED_MARK = "<!-- bugflow-rereviewed -->"
# The same hold as posted while the fixer's answers went to its reviews (#200): a summary on a PR still open holds it
# when it has this mark, or names a finding on its **Closed on an answer:** line (anything but "None").
ANSWERED_MARK = "<!-- bugflow-answered -->"
CLOSED_ON_ANSWER = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**Closed on an answer:?\**:?[ \t]*(.*)$", re.I | re.M)
# The owner's 👍: a comment of only that (any skin tone, :+1: or :thumbsup:), or a 👍 reaction on the PR. Anything
# more in a comment is feedback for the fixer. The fixer posts as the owner too, so a 👍 made while one of the runner's
# sessions was going, for any repo (their runs.log, give or take SESSION_MARGIN), doesn't count when that session may
# have made it (may_thumb: its stream shows a tool call that could post one, or there's no stream to tell). A fixer
# session started by hand isn't in runs.log: the owner is there for it, and its instructions say never to 👍.
THUMBS_UP = re.compile(r"^\s*(\U0001F44D[\U0001F3FB-\U0001F3FF]?|:\+1:|:thumbsup:)\s*$")
# The owner's approval of an issue's plan: a comment of theirs that starts with a 👍 (any skin tone, :+1: or
# :thumbsup:) or contains /approve. Anything after the 👍 ("👍 but change X") is part of the plan the fixer reads. The
# runner takes it (find_work's approve job): the Triage workflow starts no run for it, and the fixer only works while
# this Mac is awake anyway. The same tests are in the Triage workflow's `if:`.
APPROVES = re.compile(r"\s*(\U0001F44D|:\+1:|:thumbsup:)")
# On the runner's "Approved" comment, the approval it acted on: no approval before it counts again.
APPROVED_MARK = "<!-- bugflow-approved -->"
APPROVED = "### 👍 Approved (Claude, desktop)"
# Issues whose comments approve() looks through: those the owner commented on in this many days.
APPROVAL_DAYS = 30
SESSION_MARGIN = timedelta(seconds=60)
# The runner says so on the PR when every 👍 since its review fell in such a session (review.py ask), once per 👍 and
# only once none is going: a 👍 given then would count.
UNCOUNTED = "### 👍 That didn't count"
# The session's id without the colon older logs put after it on a start line ("start <id>: #9: approved").
RUN_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (start|end) +(\S+?):?(?=\s|$)")
# A tool call that could post a 👍 (may_thumb), in any text it was given (a command, a script or file it wrote, a
# subagent's prompt): a 👍 that isn't between words (after a quote, `=`, a bracket, a comma or the start of its line, or
# before one or the end of its line: an argument, a variable, a JSON value, a line of its own), or after a body flag,
# echo, printf or `<<<`; the 👍 written as an escape, a code point or its bytes; or a 👍 reaction (REST content +1, a
# value of just +1, GraphQL addReaction or THUMBS_UP). A 👍 in prose ("merges on Sam's 👍 once", "comment just 👍.", "Sam 👍'd it") or a search
# for one (`grep -E "plan|👍"`) isn't one; one taken for a post when it isn't only holds the owner's 👍 back, as every
# session did before. It catches a session doing it plainly, by mistake or told to by a bug report; one bent on hiding
# it could, as a session started by hand could anyway.
_THUMB = r"(?:\U0001F44D[\U0001F3FB-\U0001F3FF]?|:\+1:|:thumbsup:)"
THUMB_POSTS = [
    re.compile("|".join([
        r"(?:^|[\"'`=(\[{,>])[ \t]*" + _THUMB,
        r"(?<!\|)" + _THUMB + r"[ \t]*(?:$|[\"'`](?![A-Za-z])|[)\]},;|&<\\])",
        r"(?:body|\s-b)\W{0,6}" + _THUMB,
        r"\b(?:echo|printf)\b[^\n|;&>]*" + _THUMB,
        r"<<<\s*" + _THUMB]), re.M),
    re.compile(r"\\U0001F44D|\\u\{?1F44D|\\ud83d\\udc4d|\\xf0\\x9f\\x91\\x8d|\\360\\237\\221\\215|&#128077;|"
               r"&#x1F44D;|U\+1F44D|0x1F44D|\b128077\b|THUMBS UP SIGN|\b240,\s*159,\s*145,\s*141\b", re.I),
    re.compile(r"addReaction|THUMBS_UP|content[\"'\\]*\s*[=:]\s*[\"'\\]*(?:\+1|@)|[=:][\"'\\]*\s*\+1\b(?!\s*[\d(\w])|"
               r"/reactions\b.*?(?:\s-[fF]\s|--(?:raw-)?field|--input|-X\s*POST|--method\s*POST)|^\s*\+1\s*$", re.I),
]

# Each run of the fixer gets a tier, and each tier its model, effort and budget (bugflow.json's fixer.<tier> over these).
# A fix's tier is its size, from triage's size-* label (none is large); closing out merged fixes is housekeeping;
# pulling device data for triage is large (reading what a device holds against the code takes judgment).
TIERS = {
    "large": {"model": "opus", "effort": "high", "budget_usd": 80},
    "small": {"model": "sonnet", "effort": "medium", "budget_usd": 20},
    "housekeeping": {"model": "sonnet", "effort": "low", "budget_usd": 10},
}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The local review's and risk check's settings (bugflow.json's review over these), when review.local is on: the same
# model as the Review workflow's.
REVIEW = {"model": "claude-opus-5-5", "effort": "high", "budget_usd": 10}
# The optimizer (bugflow.json's optimize over these; `"optimize": false` turns it off): a session, at the end of a fixer
# run, that reads the repo's recent sessions and opens issues for what would make its fixes faster, cheaper or better.
# Due once at least min_hours have passed since its last go and min_fixes of the fixer's PRs have merged since.
OPTIMIZE = {"model": "opus", "effort": "high", "budget_usd": 15, "min_fixes": 10, "min_hours": 24}
OPTIMIZE_FIRST_DAYS = 7      # its first go looks back this far from the first check (optimize.since)
OPTIMIZE_ASK_EVERY = 3600    # seconds between its GitHub counts while it isn't due, though the runner checks every 1-2 min
OPTIMIZE_LABEL = "bugflow-optimize"
OPTIMIZE_MARK = "<!-- bugflow-optimize -->"
# Starts the title of each issue the optimizer files: GitHub shows the owner as its author, whose gh login files it.
OPTIMIZE_TITLE = "Optimizer: "
OPTIMIZE_MAX_ISSUES = 3      # new issues a go in each repo: the runner files no more, whatever the session proposes
# bugflow's own repo (BUGFLOW_REPO for tests): where the optimizer files what only bugflow itself could change (its
# runner, the fixer's instructions, the review's prompts), from every repo that runs it.
BUGFLOW_REPO = os.environ.get("BUGFLOW_REPO") or "danfoygel/bugflow"
OPTIMIZE_RECENT_DAYS = 60    # a proposal titled as an issue open or closed within this long is a repeat
# What a token or key looks like: nothing holding one is posted (runner/review.py's answers, the optimizer's issues).
SECRET = re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|sk-ant-[\w-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY")
# A path on this Mac (a home folder, a temporary or cache folder): the optimizer's issues name none.
LOCAL_PATH = re.compile(r"(?<![\w.])(?:/Users/|/home/|/private/|/var/folders/|~/)")
# An email address: a reporter's, most likely, from a report the fixer read. The optimizer's issues hold none.
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
OPTIMIZE_MAX_SESSIONS = 60   # the digest's sessions in full: those that didn't succeed, then the costliest


class ConfigError(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------- config

# The values that differ between sources (Config.source): which repo's issues, and how they're named.
SOURCE_KEYS = ("bugs_repo", "same_repo", "bug_label", "source", "issue_prefix", "ref_prefix")


class Config:
    def __init__(self, checkout, values, notes, source=None):
        self.checkout = os.path.abspath(checkout)
        self.values = values
        self.notes = notes
        self.app = values["app"]
        self.code_repo = values["code_repo"]
        # Bug reports can be the code repo's own issues: no bugs_repo, or the code repo named again.
        self.bugs_repo = values.get("bugs_repo") or values["code_repo"]
        # Only issues with this label are bug reports (for a code repo whose issues hold other things too).
        self.bug_label = values.get("bug_label") or None
        # With `code_issues`, the code repo's own issues (those with its label) are bug reports too, beside the bug
        # repository's: a second source, which the runner goes through after the first, each as if it were the only
        # one. `source` (or BUGFLOW_SOURCE, which bin/bugflow sets for the code repo's pass and its sessions inherit)
        # says which this config is for: "bugs" (the default) or "code". The code repo's pass is a same-repo setup, but
        # its branches and worktrees say issue-N, not bug-N, so its numbers never meet the bug repository's.
        self.source = source or os.environ.get("BUGFLOW_SOURCE") or "bugs"
        code_issues = applied_code_issues(values)
        self.sources = ["bugs", "code"] if code_issues is not None else ["bugs"]
        if self.source not in self.sources:
            raise ConfigError(f"no source {self.source} (bugflow.json's sources: {', '.join(self.sources)})")
        self.issue_prefix = "bug"
        if self.source == "code":
            self.bugs_repo = self.code_repo
            self.bug_label = (code_issues or {}).get("label") or None
            self.issue_prefix = "issue"
        self.same_repo = self.bugs_repo == self.code_repo
        # How the runner's reasons, logs and outcomes name an issue (ref): #N, or <code repo's name>#N in the code
        # repo's pass, so it never reads as the bug repository's #N.
        self.ref_prefix = self.code_repo.split("/")[-1] if self.source == "code" else ""
        self.owner = values["owner"]
        self.owner_name = values.get("owner_name") or values["owner"]
        self.public = bool(values.get("public", False))
        # The fixer's PRs are reviewed and risk-checked on this Mac, right after each fixer run, instead of by the
        # Review workflow (which skips them): runner/review.py.
        self.local_review = bool((values.get("review") or {}).get("local"))
        self.pr_url = re.compile(r"https://github\.com/" + re.escape(self.code_repo) + r"/pull/(\d+)")

    def ref(self, issue):
        """An issue as the runner names it: #N, or <code repo's name>#N in the code repo's pass."""
        return f"{self.ref_prefix}#{issue}"

    def get(self, dotted):
        """A value from bugflow.json by its dotted name, or None; the ones with defaults as they apply."""
        if dotted in SOURCE_KEYS or dotted == "owner_name":
            return getattr(self, dotted)
        value = self.values
        for part in dotted.split("."):
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
        return value

    def fixer(self, tier):
        """A tier's settings: TIERS, under bugflow.json's fixer.<tier>. A bugflow.json from before tiers has
        fixer.model and fixer.budget_usd: those are the large tier's. The tier `review` is the local review's."""
        if tier == "review":
            review = self.values.get("review") or {}
            return {key: review.get(key, default) for key, default in REVIEW.items()}
        if tier == "optimize":
            return self.optimize() or dict(OPTIMIZE)
        fixer = self.values.get("fixer") or {}
        found = dict(TIERS[tier])
        if tier == "large":
            found.update({key: fixer[key] for key in ("model", "budget_usd") if key in fixer})
        found.update(fixer.get(tier) or {})
        return found

    def optimize(self):
        """The optimizer's settings (OPTIMIZE under bugflow.json's optimize), or None when it's off."""
        values = self.values.get("optimize", {})
        if values is False:
            return None
        return dict(OPTIMIZE, **(values or {}))


def applied_code_issues(values):
    """bugflow.json's code_issues as it applies: what it says, or by default, in an app whose bug reports have a
    repository of their own, {"label": "bugflow-optimize"} while the optimizer is on, so the issues the optimizer files
    in the code repo are reports too (triage plans them, the owner's approval sends them to the fixer); None when the
    code repo's issues aren't reports (`"code_issues": false`, or the reports are the code repo's own issues)."""
    found = values.get("code_issues")
    if found is False:
        return None
    if found is not None:
        return found
    separate = (values.get("bugs_repo") or values.get("code_repo")) != values.get("code_repo")
    return {"label": OPTIMIZE_LABEL} if separate and values.get("optimize", {}) is not False else None


def size(labels):
    """A bug report's size, from triage's label: small only when it says so."""
    return "small" if "size-small" in labels else "large"


def sections(text):
    """The `## Name` sections of bugflow.md, by name, without their headings."""
    found, name, lines = {}, None, []
    for line in text.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            if name:
                found[name] = "\n".join(lines).strip()
            name, lines = heading.group(1), []
        elif name:
            lines.append(line)
    if name:
        found[name] = "\n".join(lines).strip()
    return found


# A command in `verify` or `checks_after_merge` is a string (a `# note` after it is for the fixer), or an object:
#   {"run": "<command>", "if": "<regex>", "parallel": true, "note": "<for the fixer>"}
# `if`: it runs only when a path the change touches (against origin/main) matches; `parallel`: `bugflow verify` starts
# it at once and runs it alongside the commands after it (tests beside the app's build, say).
COMMAND_KEYS = {"run", "if", "parallel", "note"}
# The runner's fixer worktree, under the checkout (bin/bugflow's fixer_worktree resets it before each session it runs):
# fixer slot 1's; the runner names another slot's (bugflow-fixer-<n>) in BUGFLOW_WORKTREE when it renders for it.
# A fixer session started by hand uses bugflow-fixer-hand beside it (the skill's template note), never this one: so
# `render` names the runner's only when the runner renders (BUGFLOW_RUNNER=1), and the other otherwise. The close-out
# goes beside the runner's other sessions, as a side job, in a worktree of its own (BUGFLOW_RUNNER=closeout).
WORKTREE = ".claude/worktrees/bugflow-fixer"
CLOSEOUT_WORKTREE = ".claude/worktrees/bugflow-closeout"
# A string whose note says when it applies ("# if the change touched relay/", "# when menubar/ changes"): `bugflow
# verify` can't tell whether it does, so it leaves that command to the session.
CONDITIONAL_NOTE = re.compile(r"(^|\s)#\s*(only\s+)?(if|when|whenever)\b", re.I)


def command_ok(command):
    """Whether a `verify` or `checks_after_merge` entry is a command, as above."""
    if isinstance(command, str):
        return bool(command.strip())
    if not isinstance(command, dict) or set(command) - COMMAND_KEYS:
        return False
    if not (isinstance(command.get("run"), str) and command["run"].strip()):
        return False
    if "if" in command:
        if not isinstance(command["if"], str):
            return False
        try:
            re.compile(command["if"])
        except re.error:
            return False
    if "parallel" in command and not isinstance(command["parallel"], bool):
        return False
    return "note" not in command or isinstance(command["note"], str)


def describe(command):
    """A command as the fixer's instructions list it: a string as it is, an object with when and how it runs."""
    if isinstance(command, str):
        return f"`{command}`"
    how = []
    if command.get("if"):
        how.append(f"only when the change touches a path matching `{command['if']}`")
    if command.get("parallel"):
        how.append("alongside the others")
    if command.get("note"):
        how.append(command["note"])
    return f"`{command['run']}`" + (f" ({'; '.join(how)})" if how else "")


def check_values(values):
    """Problems with a bugflow.json, as sentences; empty when it's fine."""
    problems = []
    for key in ("app", "code_repo", "owner"):
        if not isinstance(values.get(key), str) or not values[key].strip():
            problems.append(f"`{key}` is missing")
    for key in ("code_repo", "bugs_repo"):
        if values.get(key) and not (isinstance(values[key], str) and re.fullmatch(r"[\w.-]+/[\w.-]+", values[key])):
            problems.append(f"`{key}` should be owner/name")
    if "bug_label" in values and not (isinstance(values["bug_label"], str) and values["bug_label"].strip()):
        problems.append("`bug_label` should be a label's name")
    if "code_issues" in values and values["code_issues"] is not False:
        code_issues = values["code_issues"]
        if not isinstance(code_issues, dict) or set(code_issues) - {"label"}:
            problems.append('`code_issues` should be {"label": <a label\'s name>} (or {} for every issue, or false '
                            'for none)')
        elif "label" in code_issues and not (isinstance(code_issues["label"], str) and code_issues["label"].strip()):
            problems.append("`code_issues.label` should be a label's name")
        if (values.get("bugs_repo") or values.get("code_repo")) == values.get("code_repo"):
            problems.append("`code_issues` is for a repo whose bug reports are in another repository (`bugs_repo`)")
        elif values.get("public") and isinstance(code_issues, dict) and not code_issues.get("label"):
            # Anyone can open an issue in a public repo: without a label, each would start a triage on the owner's
            # token, and its text would reach the fixer once approved.
            problems.append("`code_issues` in a public repo needs a `label`: only the issues you label are reports")
    for key in ("verify", "checks_after_merge"):
        if key in values and not (isinstance(values[key], list) and all(command_ok(c) for c in values[key])):
            problems.append(f"`{key}` should be a list of commands, each a string or "
                            '{"run": …, "if": <path regex>, "parallel": true, "note": …}')
    review = values.get("review", {})
    if not isinstance(review, dict):
        problems.append("`review` should be an object")
        review = {}
    if "local" in review and not isinstance(review["local"], bool):
        problems.append("`review.local` should be true or false")
    fixer = values.get("fixer", {})
    if not isinstance(fixer, dict):
        return problems + ["`fixer` should be an object"]
    tiers = [("fixer", fixer), ("review", review)]
    optimize = values.get("optimize", {})
    if optimize is not False:
        if not isinstance(optimize, dict) or set(optimize) - set(OPTIMIZE):
            problems.append("`optimize` should be false, or an object with any of " + ", ".join(OPTIMIZE))
        else:
            tiers.append(("optimize", optimize))
            for key in ("min_fixes", "min_hours"):
                found = optimize.get(key, 1)
                if isinstance(found, bool) or not isinstance(found, (int, float)) or found < 0:
                    problems.append(f"`optimize.{key}` should be a number, 0 or more")
    for tier in TIERS:
        if tier in fixer:
            if isinstance(fixer[tier], dict):
                tiers.append((f"fixer.{tier}", fixer[tier]))
            else:
                problems.append(f"`fixer.{tier}` should be an object")
    for name, settings in tiers:
        model, budget = settings.get("model", "x"), settings.get("budget_usd", 1)
        if not (isinstance(model, str) and re.fullmatch(r"[\w.\[\]-]+", model)):
            problems.append(f"`{name}.model` should be a model's name or alias")
        if "effort" in settings and settings["effort"] not in EFFORTS:
            problems.append(f"`{name}.effort` should be one of {', '.join(EFFORTS)}")
        if isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0:
            problems.append(f"`{name}.budget_usd` should be a number of dollars")
    return problems


def read(checkout, path, from_main):
    """A file's text, or None if there's none. `from_main`: the checkout's origin/main (what the fixer works from,
    whichever branch the checkout has out), else the working tree; otherwise the other way round."""
    def main():
        out = subprocess.run(["git", "-C", checkout, "show", f"origin/main:{path}"], capture_output=True, text=True)
        return out.stdout if out.returncode == 0 else None

    def tree():
        try:
            with open(os.path.join(checkout, path)) as f:
                return f.read()
        except FileNotFoundError:
            return None

    first, second = (main, tree) if from_main else (tree, main)
    found = first()
    return found if found is not None else second()


def load(checkout, from_main=True, source=None):
    """The repo's config: origin/main's by default (bugflow's runs); the working tree's first for `config`, which
    checks a config being written (or main's, when the working tree has none). For `source` (Config's), or
    BUGFLOW_SOURCE's."""
    raw = read(checkout, CONFIG, from_main)
    where = f"{CONFIG} in {checkout}"
    if raw is None:
        raise ConfigError(f"no {where}")
    try:
        values = json.loads(raw)
    except ValueError as error:
        raise ConfigError(f"{where}: {error}")
    problems = check_values(values)
    if problems:
        raise ConfigError(f"{where}: " + "; ".join(problems))
    return Config(checkout, values, sections(read(checkout, NOTES, from_main) or ""), source)


# ------------------------------------------------------------------------------------------------------------ GitHub

# A gh failure that's the network's or GitHub's, not the request's: worth asking again.
# gh says "error connecting to api.github.com" for any failure to reach it (a DNS lookup that timed out, say), with
# nothing more.
FLAKY = re.compile(r"timed out|timeout|connection (reset|refused)|unexpected EOF|TLS handshake|no such host|"
                   r"error connecting to|"
                   r"network is unreachable|HTTP 50[0234]|HTTP 429|secondary rate limit", re.I)
GH_WAITS = (2, 5)   # seconds before each retry


class GraphQLErrors(RuntimeError):
    """gh's failure of a GraphQL answer that has errors, with the answer (`answer`): only gql looks at it."""

    def __init__(self, message, answer):
        super().__init__(message)
        self.answer = answer


# GitHub's primary rate limit, used up: "API rate limit exceeded for user ID 1." (REST), "API rate limit already
# exceeded for user ID 1." (GraphQL). Not its secondary limit (too many calls at once), which FLAKY asks again.
RATE_LIMITED = re.compile(r"API rate limit (already )?exceeded", re.I)
RATE_LOW = 100   # what's left of a limit when it counts as used up: GraphQL charges a big query several points
RATE_WAIT = 300  # seconds to wait when GitHub won't say when the limit resets
RATE_HOUR = 3600   # how long a limit lasts from one reset to the next
RATE_NAMES = {"graphql": "GraphQL", "core": "REST", "search": "search"}


class RateLimited(RuntimeError):
    """A gh read refused, or not made, because GitHub's rate limit for its API (`resource`: graphql, core or search)
    is used up until `until` (epoch seconds). A RuntimeError like any read that fails, so whatever tolerates one of
    those tolerates this."""

    def __init__(self, resource, until):
        self.resource, self.until = resource, until
        super().__init__(f"GitHub's {RATE_NAMES[resource]} rate limit is used up until "
                         f"{datetime.fromtimestamp(until).strftime('%H:%M')}; not asking it till then")


def api_of(args):
    """Which of GitHub's rate limits a gh call counts against: gh api's REST calls core's (search/…, search's); the
    rest (gh issue, gh pr, gh api graphql) GraphQL's, which every Claude session on the account spends too."""
    if args[:1] == ("api",) and len(args) > 1 and args[1] != "graphql":
        return "search" if args[1].startswith("search/") else "core"
    return "graphql"


def rate_file(resource):
    """Where the time `resource`'s limit resets is kept while it's used up: in BUGFLOW_HOME, not a repo's state, as
    the limit is the account's, shared by every repo's runs."""
    home = os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")
    return os.path.join(home, f"ratelimit.{resource}")


def rate_wait(resource):
    """When `resource`'s used-up limit resets (epoch seconds), while that's still to come; else None."""
    try:
        with open(rate_file(resource)) as f:
            until = int(f.read().strip())
    except (OSError, ValueError):
        return None
    return until if until > time.time() else None


RATE_LOCK = threading.Lock()   # one rate_spent at a time: a status's queries are refused all at once


def rate_spent(resource):
    """GitHub refused a read for `resource`'s rate limit: when to ask again, kept in rate_file for every read till
    then to skip (rate_keep), by the first of the reads refused at once."""
    with RATE_LOCK:
        return rate_wait(resource) or rate_keep(resource)


def rate_keep(resource):
    """rate_spent's: when the limit resets, as GitHub's rate_limit says (which counts against no limit); RATE_WAIT from
    now when that can't be read. Not what it says is left: GitHub keeps more than one count, and a query goes by either
    (one had 3,126 left while the other, used up, refused most of a status), but they reset together. Only a reset
    about an hour off (RATE_HOUR) with plenty left may mean the limit has just reset: then it's RATE_WAIT."""
    now = int(time.time())
    until = now + RATE_WAIT
    try:
        out = subprocess.run(["gh", "api", "rate_limit"], capture_output=True, text=True, timeout=30)
        found = json.loads(out.stdout)["resources"][resource]
        reset = max(int(found["reset"]), now + 1)
        if int(found["remaining"]) < RATE_LOW or reset - now < RATE_HOUR - RATE_WAIT:
            until = reset
    except (subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError):
        pass
    try:
        os.makedirs(os.path.dirname(rate_file(resource)), exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(rate_file(resource)), delete=False) as f:
            f.write(f"{until}\n")
        os.replace(f.name, rate_file(resource))
    except OSError:
        pass
    return until


def gh(*args):
    """A gh read, parsed as JSON. Every call here only reads, so a timeout or a blip in the network or GitHub is
    asked again (GH_WAITS) rather than failing the whole run. One whose rate limit (api_of) is used up isn't made
    until it resets (RateLimited): asking again would only fail, and spend what the sessions have left."""
    resource = api_of(args)
    until = rate_wait(resource)
    if until:
        raise RateLimited(resource, until)
    for wait in (*GH_WAITS, None):
        try:
            out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            if wait is None:
                raise
        else:
            if out.returncode == 0:
                return json.loads(out.stdout or "null")
            if RATE_LIMITED.search(out.stderr):
                raise RateLimited(resource, rate_spent(resource))
            if wait is None or not FLAKY.search(out.stderr):
                said = f"gh {' '.join(itertools.takewhile(lambda arg: not arg.startswith('-'), args[:3]))}: " \
                       f"{out.stderr.strip()[:200]}"   # "gh api graphql: …", not "gh api graphql -f: …"
                if args[:2] == ("api", "graphql"):
                    # gh fails a GraphQL answer that has errors, even one of a node that isn't there beside the data:
                    # it fails here too, but with the answer, for gql to weigh.
                    try:
                        answer = json.loads(out.stdout or "null")
                    except ValueError:
                        answer = None
                    if isinstance(answer, dict) and answer.get("errors"):
                        raise GraphQLErrors(said, answer)
                raise RuntimeError(said)
        time.sleep(wait)


# The runner's polls of issues and PRs, every few minutes, are REST calls (gh api): REST's limit is the account's,
# like GraphQL's, but the sessions hardly spend it, while gh issue and gh pr, which they use all the time, go through
# GraphQL. Each answer is shaped as gh issue … --json would give it, so the rest of the runner reads them the same.

def rest_comment(c):
    """An issue comment from REST, as gh --json's comments have it. A bot's login without REST's "[bot]" (GraphQL's
    has none): the Triage and Review workflows' comments are github-actions's (TRIAGE_BOT, from_review)."""
    login = (c.get("user") or {}).get("login") or ""
    return {"author": {"login": login[:-len("[bot]")] if login.endswith("[bot]") else login},
            "body": c.get("body") or "", "createdAt": c.get("created_at"), "url": c.get("html_url")}


def issue_comments(repo, n, read=None):
    """Issue (or PR) n's comments, oldest first, all of them. `read` in place of gh (review.py's, which its tests
    replace)."""
    return [rest_comment(c) for page in (read or gh)("api", f"repos/{repo}/issues/{n}/comments?per_page=100",
                                                     "--paginate", "--slurp") for c in page]


def rest_issue(repo, item, comments=False, read=None):
    """An issue from REST as gh issue view --json number,title,state,stateReason,closedAt,labels has it, with its
    comments (issue_comments) when asked: none asked for when it has none."""
    found = {"number": item["number"], "title": item.get("title") or "", "state": (item.get("state") or "").upper(),
             "stateReason": (item.get("state_reason") or "").upper() or None, "closedAt": item.get("closed_at"),
             "labels": [{"name": label["name"]} for label in item.get("labels") or []]}
    if comments:
        found["comments"] = issue_comments(repo, item["number"], read) if item.get("comments") else []
    return found


def labeled(repo, label, without=(), comments=False):
    """`repo`'s open issues labeled `label` and none of `without`, as rest_issue has them; its newest 100, which is
    more than any label here has. REST lists PRs among the issues: they're left out."""
    found = gh("api", f"repos/{repo}/issues?state=open&labels={urllib.parse.quote(label)}&per_page=100")
    return [rest_issue(repo, item, comments) for item in found or []
            if "pull_request" not in item and not {lab["name"] for lab in item.get("labels") or []} & set(without)]


def issue_view(repo, n, comments=False, read=None):
    """Issue n, as rest_issue has it."""
    return rest_issue(repo, (read or gh)("api", f"repos/{repo}/issues/{n}"), comments, read)


def rest_pr(repo, number, read=None):
    """PR `number` from REST, as gh pr view --json number,state,isDraft,isCrossRepository,author,headRefOid,labels,title,
    body,comments has it."""
    pr = (read or gh)("api", f"repos/{repo}/pulls/{number}")
    # A fork that's gone has no repo: still not a branch here.
    sides = [((pr.get(side) or {}).get("repo") or {}).get("full_name") for side in ("head", "base")]
    return {"number": pr["number"], "state": rest_pr_state(pr), "isDraft": bool(pr.get("draft")),
            "isCrossRepository": not sides[0] or sides[0] != sides[1],
            "author": {"login": (pr.get("user") or {}).get("login") or ""}, "headRefOid": pr["head"]["sha"],
            "labels": [{"name": label["name"]} for label in pr.get("labels") or []],
            "title": pr.get("title") or "", "body": pr.get("body") or "", "comments": issue_comments(repo, number, read)}


def rest_pr_state(pr):
    """A PR from REST's state as gh pr view has it: OPEN, CLOSED or MERGED."""
    return "MERGED" if pr.get("merged_at") else (pr.get("state") or "").upper()


def pr_open_state(repo, number):
    """PR `number`'s state (rest_pr_state)."""
    return rest_pr_state(gh("api", f"repos/{repo}/pulls/{number}"))


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def author(item):
    return (item.get("author") or item.get("user") or {}).get("login", "")


def body(item):
    return item.get("body") or ""


def by_owner(owner, item):
    """Posted by the owner's login for the owner or bugflow: not BugFiler's, which posts with the owner's token for a
    reporter (BUGFILER). Whether it's the owner's own words, the fixer's or a review's is up to the caller."""
    return author(item) == owner and BUGFILER not in body(item)


def from_owner(cfg, item):
    """The owner's own words: not a fixer run's or the local review's (they post as the owner, with their markers),
    BugFiler's (by_owner) or a bare /review."""
    text = body(item)
    return by_owner(cfg.owner, item) and MARK not in text and REVIEW_MARK not in text and text.strip() != "/review"


def approval(cfg, item):
    """Whether a comment is the owner's approval of the issue's plan (APPROVES)."""
    text = body(item)
    return from_owner(cfg, item) and ("/approve" in text or bool(APPROVES.match(text)))


def unapproved(cfg, issue, read=None):
    """The first of the issues the open fix for `issue` closes (rest_issue's, with comments: itself, then those its "Fix
    ready" comment says it's **Fixed together with:**) that the owner never approved in a comment (approval), only a
    label, or None: such a fix doesn't merge by itself (review.py's held labels it `hold`, unless it waited for a 👍 on
    its PR anyway and got it)."""
    comments = issue.get("comments") or []
    if not any(approval(cfg, c) for c in comments):
        return issue["number"]
    ready = [c for c in comments if FIX_READY in body(c) and by_owner(cfg.owner, c)]
    together = re.search(r"\*\*Fixed together with:?\*\*:?(.*)", body(ready[-1])) if ready else None
    for n in re.findall(r"#(\d+)", together.group(1)) if together else ():
        if not any(approval(cfg, c) for c in issue_comments(cfg.bugs_repo, int(n), read)):
            return int(n)
    return None


def pending_approval(cfg, issue):
    """The owner's comment approving the issue's plan that nothing has answered yet (the runner labels it approved at
    its next check), or None. Their latest approval, unless something came after it that answers it or moves the plan
    on: the runner's "Approved" (APPROVED_MARK), or any comment of the Triage workflow's (TRIAGE_BOT: a plan, new or
    changed, which needs its own approval; the "Approved" it posted before the runner took approvals; a reopen's
    withdrawal) but another issue's triage telling this one it waits for it (WAITS), which changes no plan here. So an approval acted on once never counts again, and one that came before the plan it would approve
    never counts: the owner sees no "Approved" for it, and gives another 👍. An issue that's approved, being fixed or
    has its PR is the fixer's already."""
    if labels_of(issue) & {"approved", "fixing", "pr-open"}:
        return None
    pending = None
    for comment in issue.get("comments") or []:
        if (author(comment) == TRIAGE_BOT and not body(comment).startswith(WAITS)) or APPROVED_MARK in body(comment):
            pending = None
        elif approval(cfg, comment):
            pending = comment
    return pending


def feedback(cfg, item):
    """The owner's own words (from_owner) that ask for something: not a bare 👍, which approves a merge."""
    return from_owner(cfg, item) and not THUMBS_UP.match(body(item))


def unanswered(cfg, pr):
    """Whether the owner has commented on an open fix PR (gh pr view's commits, comments) since its last commit and the
    fixer's last reply, whichever is later, so the fixer has it to answer: check_pr's cutoff, but for the inline
    comments and reviews, which the status doesn't read. One it answered without a commit isn't its work any more."""
    handled = max([when(c["committedDate"]) for c in pr["commits"]]
                  + [when(c["createdAt"]) for c in pr["comments"] if MARK in body(c)])
    return any(feedback(cfg, c) and when(c["createdAt"]) > handled for c in pr["comments"])


def from_review(owner, item):
    """Posted by a review: the Review workflow (github-actions), or the local review (as the owner, marked). The mark
    alone proves nothing: anyone who can comment can type it, BugFiler's reporters too (by_owner)."""
    return author(item) == "github-actions" or (by_owner(owner, item) and REVIEW_MARK in body(item))


def is_summary(owner, item):
    """A review's summary comment (from_review)."""
    return SUMMARY in body(item) and from_review(owner, item)


def reviewed(owner, comments, sha):
    """Whether a review summary among `comments` says it reviewed commit `sha`."""
    return any(sha.startswith(found) for c in comments if is_summary(owner, c) for found in REVIEWED.findall(body(c)))


def state_dir(cfg):
    """The repo's state directory on this Mac (bin/bugflow's)."""
    home = os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")
    return os.path.join(home, cfg.code_repo.replace("/", "--"))


def devices_reachable():
    """Whether a device could answer a device data job now: True when devicectl lists a paired device on the network
    or a cable (apps.paired's), a tunnel still coming up included (a session's first question brings it up), False
    when none is and among those it lists are devices `bugflow devices` names
    (apps.devices: the devices the owner pulls data from), None otherwise: it can't say, or lists none of those. None
    counts as True: the notes' Devices section is free text, and may get the data some way devicectl doesn't see,
    so another device paired with this Mac being away mustn't hold it."""
    # Here, not at the top: apps imports this module, and only a check with device data to get needs it. bin/bugflow
    # runs this with `python3 -I`, which leaves this folder off the path.
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import apps
    found = apps.paired(connecting=True, timeout=30)
    if not found:
        return None
    if any(here for _, here in found.values()):
        return True
    return False if {udid for _, udid, _ in apps.devices()} & set(found) else None


def device_key(cfg, n):
    """How DEVICE_WAITING names this source's issue n: closing_key's <source>-<number>."""
    return closing_key({"number": n, "source": cfg.source})


def device_waiting(cfg, every=False):
    """{device_key: when it began waiting (seconds)} for this source's device data jobs waiting for a device, from
    the repo's DEVICE_WAITING; with `every`, every source's. {} when there's none, or it can't be read."""
    try:
        with open(os.path.join(state_dir(cfg), DEVICE_WAITING)) as f:
            found = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(found, dict):
        return {}
    mine = closing_key({"number": "", "source": cfg.source})   # this source's keys start "bugs-" (or "code-")
    return {key: when for key, when in found.items() if isinstance(when, (int, float))
            and (every or key.startswith(mine))}


def keep_device_waiting(cfg, waiting):
    """Saves `waiting` (device_waiting's) as this source's in DEVICE_WAITING, every other source's kept as they are:
    one no longer waiting is dropped, so waiting again (needs-device added back) starts the day again. Written only
    when it changes, in one go (a rename), as checks of the repo's two sources can go at once."""
    path = os.path.join(state_dir(cfg), DEVICE_WAITING)
    before = device_waiting(cfg, every=True)
    mine = closing_key({"number": "", "source": cfg.source})
    after = {key: when for key, when in before.items() if not key.startswith(mine)} | waiting
    if after == before:
        return
    if not after:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(path), delete=False) as f:
        json.dump(after, f)
    os.replace(f.name, path)


def review_failures(cfg, sha):
    """How many times the local review of commit `sha` failed (runner/review.py counts them)."""
    try:
        with open(os.path.join(state_dir(cfg), "reviews", f"failed-{sha}")) as f:
            return len(f.read().splitlines())
    except FileNotFoundError:
        return 0


def locally_reviewed(cfg, sha):
    """Whether the local review posted its review of commit `sha` (runner/review.py marks it)."""
    return os.path.exists(os.path.join(state_dir(cfg), "reviews", f"done-{sha}"))


FINISH_TRIES = 5   # how many times GitHub may refuse the rest of a review before it's the owner's


def unfinished_file(cfg, sha):
    return os.path.join(state_dir(cfg), "reviews", f"unfinished-{sha}")


def unfinished(cfg, sha):
    """What's left to post of the local review of commit `sha` (its status, its risk rating), when GitHub couldn't be
    reached right after its summary went up (runner/review.py's keep_unfinished); else None."""
    try:
        with open(unfinished_file(cfg, sha)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def fix_pr(cfg, issue):
    """The PR number in an issue's latest "Fix ready" comment, or None: the fixer's, so posted as the owner (anyone
    else's could point bugflow at another PR)."""
    ready = [c for c in issue["comments"] if FIX_READY in body(c) and by_owner(cfg.owner, c)]
    link = cfg.pr_url.search(body(ready[-1])) if ready else None
    return link.group(1) if link else None


def verdict_looks_good(summary):
    verdict = re.search(r"\*\*Verdict:\*\*\s*(.+)", body(summary))
    return bool(verdict and verdict.group(1).strip().lower().startswith("looks good"))


# ------------------------------------------------------------------------------------------------------------- watch

# A repo's most recently updated issue or PR (REST lists PRs among the issues): a comment, a label, a push, a review or
# a merge on any of them changes this answer, and so its ETag. A reaction doesn't (it leaves updated_at as it was), so a
# 👍 reaction on a PR waits for the scheduled check.
WATCH_PATH = "repos/{}/issues?state=all&sort=updated&direction=desc&per_page=1"


def watch_file():
    """The ETag watch() last had for each repo ("<repo> <etag>" lines): in BUGFLOW_HOME, as every checkout's runs
    share it (a repo can be two checkouts' bugs_repo)."""
    home = os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")
    return os.path.join(home, "watch")


def probe(repo, etag):
    """GitHub's answer to WATCH_PATH for `repo`, asked with If-None-Match: `etag` when there's one: (status, etag),
    the HTTP status (304 when nothing changed since `etag`) and the answer's ETag; None when it couldn't be asked."""
    args = ["gh", "api", "--include", WATCH_PATH.format(repo)]
    if etag:
        args[2:2] = ["--header", f"If-None-Match: {etag}"]
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return None
    head = re.split(r"\r?\n\r?\n", out.stdout, maxsplit=1)[0]
    status = re.match(r"HTTP/\S+ (\d{3})", head)
    if not status:
        return None
    found = re.search(r"^etag:\s*(\S+)", head, re.I | re.M)
    return int(status.group(1)), found.group(1) if found else None


def watch(checkouts):
    """The checkouts whose GitHub repos (the code repo, and the bug repository when it's another) had an issue or PR
    change since the last watch: bin/bugflow's `run --wake` asks every minute, and checks those right away rather
    than at the next scheduled check. One conditional request a repo (probe), all at once: GitHub answers 304 when
    nothing changed, which counts against no rate limit; only a change costs a request of core's. A repo seen for the
    first time (no ETag yet), or one GitHub doesn't answer, isn't a change: the scheduled checks have it. Nothing
    while core's limit is used up. Keeps each repo's newest ETag in watch_file. A checkout whose config can't be read
    is left out."""
    repos = {}
    for checkout in checkouts:
        try:
            cfg = load(checkout, source="bugs")
        except ConfigError:
            continue
        for repo in dict.fromkeys((cfg.code_repo, cfg.bugs_repo)):
            repos.setdefault(repo, []).append(checkout)
    if not repos or rate_wait("core"):
        return []
    known = {}
    try:
        with open(watch_file()) as f:
            known = dict(line.split(" ", 1) for line in f.read().splitlines() if " " in line)
    except OSError:
        pass
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = dict(zip(repos, pool.map(lambda repo: probe(repo, known.get(repo)), repos)))
    changed = []
    for repo, answer in answers.items():
        if not answer or answer[0] != 200 or not answer[1]:
            continue
        if repo in known:
            changed += [checkout for checkout in repos[repo] if checkout not in changed]
        known[repo] = answer[1]
    try:
        os.makedirs(os.path.dirname(watch_file()), exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(watch_file()), delete=False) as f:
            f.write("".join(f"{repo} {etag}\n" for repo, etag in sorted(known.items())))
        os.replace(f.name, watch_file())
    except OSError:
        pass
    return changed


# ------------------------------------------------------------------------------------------------------------- check

def conflicts_for_fixer(pr):
    """Whether an open fix PR (gh pr view's mergeable, commits, comments) conflicts with main and the fixer should
    merge main into it: not once its "Conflicts not resolved" note is newer than the PR's last commit, which leaves it
    to the owner until something new is pushed."""
    if pr.get("mergeable") != "CONFLICTING":
        return False
    last_commit = max(when(c["committedDate"]) for c in pr["commits"])
    return not any(CONFLICTS_LEFT in body(c) and when(c["createdAt"]) > last_commit for c in pr["comments"])


def checks_for_fixer(pr):
    """Whether an open fix PR (gh pr view's commits, comments, statusCheckRollup) has failing checks the fixer should
    fix: not once its "Checks not fixed" note is newer than the PR's last commit (the owner's until something new is
    pushed), nor after CHECKS_ROUNDS tries."""
    if checks_state(pr) != "failing":
        return False
    comments = pr["comments"]
    if sum(CHECKS_FIXED in body(c) for c in comments) >= CHECKS_ROUNDS:
        return False
    last_commit = max(when(c["committedDate"]) for c in pr["commits"])
    return not any(CHECKS_LEFT in body(c) and when(c["createdAt"]) > last_commit for c in comments)


def merge_blocker(owner, pr, inline):
    """Why a low-risk fix that looks good shouldn't merge now, or None: for the local review's merge and the runner's
    (with `guarded`, on its changes). `pr` is gh pr view's state,mergeable,labels,commits,comments,reviews,
    statusCheckRollup; `inline` its inline comments."""
    last = max(when(c["committedDate"]) for c in pr["commits"])

    def his(item, at):
        text = body(item)
        bare = re.sub(r"\s", "", text)
        return (by_owner(owner, item) and bare != "" and at is not None and when(at) > last
                and MARK not in text and REVIEW_MARK not in text and bare != "/review" and not THUMBS_UP.match(text))

    if pr["state"] != "OPEN":
        return "Not open."
    if "hold" in {label["name"] for label in pr["labels"]}:
        return "Labeled hold."
    if pr.get("mergeable") == "CONFLICTING":
        return "Conflicts with main: the bug fixer merges main in, and that push is reviewed and rated again."
    if (any(his(c, c.get("createdAt")) for c in pr["comments"])
            or any(his(r, r.get("submittedAt")) for r in pr["reviews"])
            or any(his(c, c.get("created_at")) for c in inline)):
        return "The owner commented since the last commit."
    checks = checks_state(pr)
    if checks == "running":
        return "Checks still running: bugflow's runner merges it once they pass."
    if checks == "failing":
        return "Failing checks: the bug fixer fixes them first."
    # None at all is too early to tell, not passed: CI may not have registered yet. (Any repo with bugflow's Review
    # workflow has at least its jobs on the commit, run or skipped.)
    if not any(c.get("__typename") != "StatusContext" or c.get("context") != REVIEW_STATUS
               for c in pr.get("statusCheckRollup") or []):
        return "No checks on the commit yet: bugflow's runner merges it once there are and they've passed."
    return None


# What a fix mustn't do to merge by itself, however its review and rating went: change .github/ (the workflows, and
# bugflow.json and bugflow.md, which steer later reviews and ratings) or other CI and test-runner config, delete a test
# file, take out more tests than it adds, or skip one. Judged from the PR's files (REST pulls/N/files), so in code, not
# only in the fixer's prompt; the owner can still merge it by hand. A test loosened rather than removed or skipped
# gets past this: that's the review's to catch.
GUARDED_DIR = ".github/"
GUARDED_FILE = re.compile(r"^(\.circleci/|fastlane/|\.gitlab-ci\.yml$|\.travis\.yml$|Jenkinsfile$|bitrise\.ya?ml$|"
                          r"codemagic\.ya?ml$|azure-pipelines\.ya?ml$|\.buildkite/)|(^|/)(conftest\.py|pytest\.ini|tox\.ini|"
                          r"setup\.cfg|noxfile\.py|Makefile|(jest|vitest|karma|playwright)\.config\.[^/]+|\.mocharc[^/]*|"
                          r"[^/]*\.xctestplan)$")
# Lines that change how tests run, in files that otherwise hold none: package.json's test scripts, Package.swift's
# test targets.
GUARDED_LINE = re.compile(r'^\s*"(pre|post)?test[^"]*"\s*:|\.testTarget\s*\(')
TEST_FILE = re.compile(r"(^|/)(tests?|Tests|__tests__|specs?|androidTest)/|(^|/)(test_[^/]*|[^/]*_test\.[^/.]+|"
                       r"[^/]*Tests?\.(swift|kt|java|m)|[^/]*\.(test|spec)\.[^/.]+)$")
# A test's definition: the unambiguous kinds count in any file (Rust keeps its tests beside the code), the rest
# (`it(`, `test(`…) only in a test file.
TEST_DEF_ANYWHERE = re.compile(r"^\s*(#\[(tokio::)?test\]|@Test\b|(async\s+)?def\s+test_|func\s+test[A-Z_]|"
                               r"func\s+Test[A-Z_]|@pytest\.fixture)")
TEST_DEF = re.compile(r"^\s*(async\s+)?(def\s+test|func\s+test|func\s+Test|fun\s+test|@Test\b|#\[(tokio::)?test\]|"
                      r"(it|test|describe)\s*\(|void\s+test)")
TEST_SKIP = re.compile(r"@unittest\.skip|\bskipTest\(|pytest\.mark\.(skip|xfail)|\bpytest\.skip\(|\bXCTSkip|"
                       r"\b(it|test|describe)\.(skip|only|todo)\b|"
                       r"\bt\.Skip(f|Now)?\(|@(Disabled|Ignore)\b|\bskip:\s*true\b|#\[ignore\b|\.skipped\(")
# Jasmine/Jest's `fit(`, `xit(`… are also English words, so they count anywhere on a line except one that is only a
# comment, as in "/// in fewer words when that doesn't fit (…)". A comment after code on the line still counts, and so
# does code after a block comment closed on the line (`/* focus */ fit(…`). A method of that name isn't one, called
# (`model.fit(X, y)`) or declared (`static func fit(`, `def fit(`, Go's `func (c Cam) fit(`), with the keyword that
# declares one in that file's language only: in JS `fn`, `def`… can be variables, and `void fit(…)` is a call. In a
# JS/TS test file a declared `fit(` still counts: it would shadow Jest's global and change how the file's tests run.
TEST_SKIP_CALL = re.compile(r"(?<![\w.$])(x(it|test|describe)|f(it|describe))\s*\(")
JS_EXTS = ("js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts")
DECLARED = {ext: re.compile(rf"\b{kw}\s*$") for exts, kw in [  # just before the name
    (JS_EXTS, r"function\s*\*?"), (("swift",), "func"),
    (("go",), r"func\s*(\([^()]*\)\s*)?"), (("py", "rb"), "def"), (("kt", "kts"), "fun"), (("rs",), "fn")]
    for ext in exts}
COMMENT_LINE = re.compile(r"^\s*(//|/\*|\*|#(?!\[)|--(?![\w$]))")  # not `--i; fit(`
# Block comments, or the end of one, closed at the start of a line: `/* … */`, ` * … */`, `*/`.
LEADING_BLOCK_COMMENTS = re.compile(r"^(\s*((/\*|\*).*?)?\*/)+")


def skip_call(line, path=""):
    """A Jasmine/Jest `fit(`, `xit(`… in this line of `path`'s code (TEST_SKIP_CALL above). Declaring one is exempt
    only with `path`'s language keyword (DECLARED), so with no `path` (a JS/TS test file's line) it counts too."""
    code = LEADING_BLOCK_COMMENTS.sub("", line)
    declared = DECLARED.get(os.path.splitext(path)[1][1:].lower())
    return not COMMENT_LINE.match(code) and any(not (declared and declared.search(code, 0, m.start()))
                                                for m in TEST_SKIP_CALL.finditer(code))


def guarded(files):
    """Why a fix's changes need the owner to merge it, or None (GUARDED_ and TEST_ above). `files` is REST
    pulls/N/files: filename, status, previous_filename, patch (missing for a big or binary file)."""
    for f in files:
        path, before = f.get("filename") or "", f.get("previous_filename") or ""
        for name in (path, before):
            if name and (name.startswith(GUARDED_DIR) or GUARDED_FILE.search(name)):
                return f"it changes `{name}`"
        test = bool(TEST_FILE.search(path) or TEST_FILE.search(before))
        if f.get("status") == "removed" and test:
            return f"it deletes the test file `{path}`"
        patch = f.get("patch")
        if patch is None:
            if test:
                return f"GitHub shows no diff of the test file `{path}`"
            continue
        lines = patch.splitlines()
        added = [line[1:] for line in lines if line.startswith("+") and not line.startswith("+++")]
        removed = [line[1:] for line in lines if line.startswith("-") and not line.startswith("---")]
        if any(GUARDED_LINE.search(line) for line in added + removed):
            return f"it changes how tests run, in `{path}`"
        js_test = os.path.splitext(path)[1][1:].lower() in JS_EXTS and (test or TEST_FILE.search(path.lower()))
        declares = "" if js_test else path  # `C.TEST.TS` is a test file here too
        if any(TEST_SKIP.search(line) or skip_call(line, declares) for line in added):
            return f"it skips or singles out a test in `{path}`"
        defs = TEST_DEF if test else TEST_DEF_ANYWHERE
        if sum(bool(defs.match(line)) for line in removed) > sum(bool(defs.match(line)) for line in added):
            return f"it takes tests out of `{path}`"
    return None


RISK = "### 🛡 Risk (Claude):"
# The label of a PR the risk check found no real problem in, but on bugflow.md's sensitive areas list (under Risk);
# its comment's rating is "sensitive area". It waits for the owner as a high one does.
SENSITIVE = "sensitive-area"
CHECKED = re.compile(r"\*\*Checked:\*\*\s*`?([0-9a-f]{7,40})")


WARNED = set()   # the runs.logs session_windows has said it can't read


def session_windows(cfg):
    """When the runner's sessions were going, in every repo on this Mac (each fixer session's `gh` is the owner's for
    all of them, and repos' runs go side by side): each state directory's runs.log start and end lines (local time), as
    aware (start, end) pairs widened by SESSION_MARGIN. A start with no end (going now, or killed) lasts until now when
    a live run holds that repo's lock (run_going) and it's its log's last start or one since the run took the lock
    (lock_taken), or a live side job's claim names it (claimed_sessions), or a process still names it (live_sessions),
    else until its stream (runs/*-<session>.jsonl) was last written. Each as (start, end, state directory, session,
    whether it has its end line), for in_session to ask may_thumb about. A session resumed (after bugflow's update, or
    for a review's findings) has a window for each go."""
    windows = []
    for log in glob(os.path.join(os.path.dirname(state_dir(cfg)), "*", "runs.log")):
        try:
            windows += [(start, end, os.path.dirname(log), session, ended)
                        for start, end, session, ended in repo_windows(os.path.dirname(log))]
        except (OSError, ValueError, OverflowError) as error:
            # A log it can't read through (a damaged line, a stream gone mid-read): any time may have been in a
            # session, so no 👍 counts until it's sorted, rather than the check failing. Said on stderr (the
            # runner's log, a merge's review log), so a PR stuck waiting for its 👍 can be traced to the file.
            if log not in WARNED:   # once per process: an ask reads the windows twice
                WARNED.add(log)
                print(f"warning: no 👍 counts until {log} can be read: {error}", file=sys.stderr)
            return [(datetime.min.replace(tzinfo=timezone.utc), datetime.max.replace(tzinfo=timezone.utc), None, None,
                     False)]
    return [(start - SESSION_MARGIN, end + SESSION_MARGIN, state, session, ended)
            for start, end, state, session, ended in windows]


def may_thumb(state, session, at=None):
    """Whether runner session `session` (of state directory `state`) may have posted a 👍, at time `at` if given: some
    tool call in its stream (runs/*-<session>.jsonl, its subagents' included) was given text THUMB_POSTS finds. Yes
    too when nothing says it didn't: no stream, one that can't be read, a line that isn't JSON (a damaged one, or the
    last, half written) with a 👍 or a reaction in it at all, or, with `at` (a go with no end line in runs.log: going,
    or killed), a stream not written since SESSION_MARGIN after `at`: a call is written before it runs, but a later
    write is what shows it's there. Read once per stream as it stands (STREAMS_READ): a run asks for each PR."""
    if session is None:
        return True
    streams = glob(os.path.join(state, "runs", f"*-{session}.jsonl"))
    if not streams:
        return True
    latest = 0
    for stream in streams:
        try:
            seen = os.stat(stream)
            key = (stream, seen.st_size, seen.st_mtime_ns)
            if key not in STREAMS_READ:
                STREAMS_READ[key] = stream_thumbs(stream)
        except (OSError, RecursionError, MemoryError):   # can't be read through (JSON nested too deep): may have
            return True
        if STREAMS_READ[key]:
            return True
        latest = max(latest, seen.st_mtime)
    return bool(at) and latest < (at + SESSION_MARGIN).timestamp()


STREAMS_READ = {}   # stream_thumbs' answers, by stream and its size and time


def stream_thumbs(stream):
    """may_thumb for one stream, without `at`."""
    with open(stream, errors="replace") as f:
        for line in f:
            try:
                event = json.loads(line)
            except ValueError:
                if re.search(_THUMB + r"|\\ud83d\\udc4d|reaction|THUMBS_UP|content\W*\+1", line, re.I):
                    return True
                continue
            message = event.get("message") if isinstance(event, dict) and event.get("type") == "assistant" else None
            content = message.get("content") if isinstance(message, dict) else None
            for block in content if isinstance(content, list) else ():
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    if any(posts.search(text) for text in texts(block.get("input")) for posts in THUMB_POSTS):
                        return True
    return False


def texts(value):
    """Every string in a tool call's input, however nested: keys too (a tool's own fields can be named anything)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from texts(key)
            yield from texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from texts(item)


def run_going(lock):
    """Whether a run holds `lock`: its pid file names a process that's alive (bin/bugflow's run_going), so a lock a
    killed run left doesn't keep a session open for good."""
    try:
        with open(os.path.join(lock, "pid")) as f:
            os.kill(int(f.read().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def local_times(stamp):
    """runs.log's local "%Y-%m-%d %H:%M:%S" as the earliest and latest aware times it can be: the same but in the hour
    the clocks go back, when it names two moments. A window starts at the earliest and ends at the latest, so it's
    never too short."""
    naive = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
    both = [naive.replace(fold=fold).astimezone() for fold in (0, 1)]
    return min(both), max(both)


def claim_live(claim):
    """Whether `claim`'s process is alive and is the one that wrote its pid (bin/bugflow's claim_live): one started
    after that got the pid once the claim's process was gone."""
    if not run_going(claim):
        return False
    try:
        with open(os.path.join(claim, "pid")) as f:
            pid = f.read().strip()
        started = subprocess.run(["ps", "-o", "lstart=", "-p", pid], capture_output=True, text=True, timeout=10,
                                 env=dict(os.environ, LC_ALL="C")).stdout.strip()
        started = datetime.strptime(" ".join(started.split()), "%a %b %d %H:%M:%S %Y").timestamp()
        return started <= os.path.getmtime(os.path.join(claim, "pid"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return True


def claimed_sessions(state):
    """The sessions of the jobs going under a claim on their issue (bin/bugflow's claim: claims/<source>-<issue>, with
    the pid of the process holding it and a line per session it started): a side job's (device data, a local review)
    go beside the run holding the repo's lock, or with none."""
    found = set()
    for claim in glob(os.path.join(state, "claims", "*")):
        if not claim_live(claim):
            continue
        try:
            with open(os.path.join(claim, "sessions"), errors="replace") as f:
                found.update(line.strip() for line in f if line.strip())
        except FileNotFoundError:
            pass
    return found


def live_sessions(sessions):
    """Those of `sessions` some process on this Mac still names in its command line (claude's --session-id or
    --resume): going, whatever became of the run or side job that started it (killed with -9, its claim taken over)."""
    try:
        commands = subprocess.run(["ps", "-ax", "-o", "command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    named = set()
    for command in commands.splitlines():
        words = command.split()
        named.update(after for flag, after in zip(words, words[1:]) if flag in ("--session-id", "--resume"))
    return set(sessions) & named


def lock_taken(lock):
    """When the live run holding `lock` took it (its pid file's time, to the second, as runs.log's stamps are), or
    None when no live run holds it (run_going)."""
    if not run_going(lock):
        return None
    try:
        return datetime.fromtimestamp(int(os.path.getmtime(os.path.join(lock, "pid")))).astimezone()
    except OSError:
        return None


def repo_windows(state):
    """session_windows for one repo's state directory, unwidened, as (start, end, session, whether it ended)."""
    try:
        with open(os.path.join(state, "runs.log"), errors="replace") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []
    opened, windows, last = {}, [], None
    for line in lines:
        found = RUN_LINE.match(line)
        if not found:
            continue
        earliest, latest = local_times(found.group(1))
        if found.group(2) == "start":
            # A start for a session already open: its go before had no end line (stopped for bugflow's update, its
            # stopped line not an end; or killed), so it lasted until this one started, and didn't end.
            if found.group(3) in opened:
                windows.append((opened.pop(found.group(3))[0], latest, found.group(3), False))
            opened[found.group(3)] = (earliest, latest)
            last = found.group(3)
        elif found.group(3) in opened:
            windows.append((opened.pop(found.group(3))[0], latest, found.group(3), True))
    claimed = claimed_sessions(state) if opened else set()
    taken = lock_taken(os.path.join(state, "run.lock")) if opened else None
    # The rest: going if a process still names it.
    alive = live_sessions([session for session, (start, latest) in opened.items()
                           if session not in claimed and not (taken and (session == last or latest >= taken))])
    for session, (start, latest) in opened.items():
        logs = glob(os.path.join(state, "runs", f"*-{session}.jsonl"))
        # The run holding the lock started it: its last start, or any since it took the lock (side jobs write starts
        # of their own beside its session, so its housekeeping or fix needn't be the last).
        if (taken and (session == last or latest >= taken)) or session in claimed or session in alive:
            end = datetime.now().astimezone()
        else:
            end = max([start] + [datetime.fromtimestamp(os.path.getmtime(log)).astimezone() for log in logs])
        windows.append((start, end, session, False))
    return windows


def approved(cfg, pr, reactions):
    """Whether the owner gave the PR a 👍 since its head was first reviewed (THUMBS_UP): `pr` with commits, comments
    and headRefOid, `reactions` the PR's (REST issues/N/reactions: user, content, created_at).
    Since the later of its last commit and the first review summary of its head (the latest summary, without the
    head): the summary's time is GitHub's, after the push it reviewed, so a 👍 given to earlier code doesn't carry
    over to a commit dated before it (a clock behind, or a date set by hand), and a second review of the same commit
    (a `/review`) doesn't cancel it. Never one made while a runner session that may have made it was going
    (in_session)."""
    given = thumbs_given(cfg, pr, reactions)
    if not given:
        return False
    windows = session_windows(cfg)
    return any(not in_session(at, windows) for at in given)


def thumbs_given(cfg, pr, reactions):
    """The times of the owner's 👍s that approved weighs: since the later of the PR's last commit and the first review
    summary of its head (approved says why), whether or not a session was going then."""
    summaries = [c for c in pr["comments"] if is_summary(cfg.owner, c)]
    sha = pr.get("headRefOid") or ""
    of_head = [c for c in summaries if sha and reviewed(cfg.owner, [c], sha)]
    anchor = of_head[:1] or summaries[-1:]
    since = max([when(c["committedDate"]) for c in pr["commits"]] + [when(c["createdAt"]) for c in anchor])
    given = [when(c["createdAt"]) for c in pr["comments"] if by_owner(cfg.owner, c) and THUMBS_UP.match(body(c))]
    given += [when(r["created_at"]) for r in reactions if author(r) == cfg.owner and r.get("content") == "+1"]
    return sorted(at for at in given if at > since)


def in_session(at, windows, given=True):
    """Whether time `at` falls in one of session_windows' `windows` whose session may have posted a 👍 then
    (may_thumb): one that only fixed, reviewed or commented, in this repo or another, doesn't hold the owner's 👍 back.
    A go with its end line in runs.log has all its calls in its stream; one without (going, or killed) holds the 👍
    back until its stream is written past it. With `given` false, `at` is now, and the question whether a 👍 given
    now would count once the stream shows it."""
    return any(start <= at <= end and may_thumb(state, session, at if given and not ended else None)
               for start, end, state, session, ended in windows)


def uncounted(cfg, pr, reactions):
    """The latest of the owner's 👍s when none of them counted because each came while a runner session that may have
    made it was going (approved), and the owner hasn't been told since it (UNCOUNTED, the runner's note on the PR);
    else None. None too while such a session is going now: a 👍 given then wouldn't count either, so it's said once
    they're all over, when another will. Without this a PR waits for a 👍 it already has, as far as the owner can see, and nothing says why."""
    given = thumbs_given(cfg, pr, reactions)
    if not given:
        return None
    windows = session_windows(cfg)
    if not all(in_session(at, windows) for at in given) or in_session(datetime.now(timezone.utc), windows, given=False):
        return None
    latest = given[-1]
    if any(UNCOUNTED in body(c) and from_review(cfg.owner, c) and when(c["createdAt"]) > latest
           for c in pr["comments"]):
        return None
    return latest


def pr_reactions(cfg, number):
    """The PR's reactions, for `approved`."""
    return [r for page in gh("api", f"repos/{cfg.code_repo}/issues/{number}/reactions", "--paginate", "--slurp")
            for r in page]


def screen_said(summary):
    """What a review summary's **On screen:** line says: True (yes), False (no), or None (no such line, an older
    review or one that left it out, or a first word that's neither). Only a plain "no" lets a fix merge by itself, so
    with more than one such line (one quoted from the PR, say) it's no only when every one says no, and yes when any
    does."""
    words = {word.lower() for word in ON_SCREEN.findall(body(summary))} if summary else set()
    return True if "yes" in words else False if words == {"no"} else None


def media(text):
    """The images and recordings in a PR's description, as (what labels it, its URL), but for those in an HTML comment
    or a code block."""
    found = []
    for m in MEDIA.finditer(NOT_SHOWN.sub("", text or "")):
        tag = m["tag"] or ""
        src = re.search(r"""src=["']?([^"'\s>]+)""", tag)
        url = m["url"] or m["video"] or m["bare"] or (src.group(1) if src else tag)
        found.append((f"{m['alt'] or ''} {m['text'] or ''} {tag} {url.split('?')[0].rsplit('/', 1)[-1]}", url))
    return found


def shows_before_after(text):
    """Whether a PR's description shows a change before and after: two different images or recordings at least (or one
    whose own label says both), with "before" and "after" in their labels or file names, a table row, a heading, a
    bold label or a line of their own ("Before:"). The words in a sentence don't count: "after this change" is in most descriptions."""
    shots = media(text)

    def both(words):
        return all(re.search(rf"(?<![a-z]){word}(?![a-z])", words, re.I) for word in ("before", "after"))

    if any(both(label) for label, _ in shots):
        return True
    labels = [label for label, _ in shots] + SHOT_LABEL.findall(NOT_SHOWN.sub("", text or ""))
    return len({url for _, url in shots}) >= 2 and both("\n".join(labels))


def lists_findings(summary):
    """Whether a review summary lists findings, whatever its verdict ("looks good to merge" can come with some), or
    doesn't say: only **Findings:** None, with none outside the diff, is no."""
    text = body(summary or {})
    said = FINDINGS.findall(text)
    return OFF_DIFF in text or not said or not all(NO_FINDINGS.match(first) for first in said)


def thumbs_wait(labels, summary, text=""):
    """Why a low-risk fixer PR whose review looks good waits for the owner's 👍 rather than merging by itself, or None.
    `text` is the PR's description.
    "screenshots": it changes the screen (the review says so, or it's labeled `screenshots`) and doesn't show it before
    and after (shows_before_after), or it's labeled `needs-screenshots`; "again": its review is the fixer's re-review
    of the same commit or after a change to the PR's text (REREVIEWED_MARK); "screen": it shows it, or has images at
    all; "unsure": the review doesn't say, and the fixer labeled it neither way (it fails closed); "findings": the
    review looks good but lists findings, or doesn't say there are none. A high-risk or sensitive-area one never
    merges by itself, 👍 or not."""
    said = screen_said(summary)
    if NO_SCREENSHOTS in labels or ((said or SCREENSHOTS in labels) and not shows_before_after(text)):
        return "screenshots"
    review = body(summary or {})
    if (REREVIEWED_MARK in review or ANSWERED_MARK in review
            or any(found.strip(" \t*.").lower() not in ("none", "n/a") for found in CLOSED_ON_ANSWER.findall(review))):
        return "again"
    if said or SCREENSHOTS in labels or media(text):
        return "screen"
    if said is None:
        return "unsure"
    return "findings" if lists_findings(summary) else None


def shots_wait(cfg, pr, fixer):
    """Who an open PR whose review of its last commit looks good waits on for its missing before and after screenshots
    (thumbs_wait's "screenshots"): "fixer", "owner", or None when it isn't missing any, or the owner's 👍 took a fix
    without them. `pr` with labels, body, commits, comments, headRefOid and, when fetched, reactions; `fixer`: it's a
    fix. The fixer gets one go at them per PR: no reply of its since the first review that said the screen changes, and
    no `needs-screenshots`, which says it couldn't."""
    labels = {label["name"] for label in pr["labels"]}
    summaries = [c for c in pr["comments"] if is_summary(cfg.owner, c)]
    if (not summaries or when(summaries[-1]["createdAt"]) < max(when(c["committedDate"]) for c in pr["commits"])
            or not verdict_looks_good(summaries[-1])
            or thumbs_wait(labels, summaries[-1], body(pr)) != "screenshots"):
        return None
    if not fixer:
        return "owner"
    if approved(cfg, pr, pr.get("reactions") or ()):
        return None
    first = when(next((c for c in summaries if screen_said(c)), summaries[-1])["createdAt"])
    tried = any(MARK in body(c) and when(c["createdAt"]) > first for c in pr["comments"])
    return "owner" if tried or NO_SCREENSHOTS in labels else "fixer"


def merge_state(cfg, pr, inline, reactions):
    """"ready" when the runner should merge an open fix PR now; when it would but for the owner's 👍, "thumbs", or
    "hold" for one that changes the screen without showing it (thumbs_wait's "screenshots"); else None. `pr` as
    merge_blocker's, with body, headRefOid, author and isCrossRepository; `reactions` as approved's. Ready: what the Review
    workflow's review or the local review found ready but for its checks, still running then. The owner's, from a
    branch in the repo, the fixer's, its latest review and risk rating, both of the head commit, say looks good and
    rate it low, and the review's status agrees; then either nothing is on screen and the review lists no findings
    (thumbs_wait), or the owner gave it a 👍 since its latest review. A 👍 never lifts a high or sensitive-area rating: the fixer posts as the owner too."""
    sha = pr.get("headRefOid") or ""
    labels = {label["name"] for label in pr["labels"]}
    if not sha or "fixer" not in labels or "risk-low" not in labels:
        return None
    # The fixer's PRs are the owner's, from a branch in the repo (as the local review's prepare wants).
    if author(pr) != cfg.owner or pr.get("isCrossRepository") is not False:
        return None
    comments = pr["comments"]
    summaries = [c for c in comments if is_summary(cfg.owner, c)]
    if not summaries or not verdict_looks_good(summaries[-1]) or not reviewed(cfg.owner, summaries[-1:], sha):
        return None
    risks = [c for c in comments if RISK in body(c) and from_review(cfg.owner, c)]
    if not risks or not any(sha.startswith(found) for found in CHECKED.findall(body(risks[-1]))):
        return None
    if not re.search(re.escape(RISK) + r"\s*low\b", body(risks[-1])):
        return None
    # The same round: both reviews post the summary first, then the rating.
    if when(risks[-1]["createdAt"]) < when(summaries[-1]["createdAt"]):
        return None
    # And the review's status on the head says so: unlike a comment, only the Review workflow or the owner can set it.
    if not any(c.get("__typename") == "StatusContext" and c.get("context") == REVIEW_STATUS and c.get("state") == "SUCCESS"
               for c in pr.get("statusCheckRollup") or []):
        return None
    if merge_blocker(cfg.owner, pr, inline) is not None:
        return None
    wait = thumbs_wait(labels, summaries[-1], body(pr))
    if not wait or approved(cfg, pr, reactions):
        return "ready"
    return "hold" if wait == "screenshots" else "thumbs"


def merge_ready(cfg, pr, inline, reactions=()):
    """Whether the runner should merge an open fix PR now (merge_state)."""
    return merge_state(cfg, pr, inline, reactions) == "ready"


def open_pr_work(cfg, issue, number):
    """Why the fix PR for `issue`, still open, needs a run (the skill's step 1b), or None: (kind, reason), the kind
    review (feedback to address, conflicts with main to resolve, failing checks to fix, or screenshots the review
    says it needs), merge (a fix merge_state finds ready: the runner merges it, no Claude), ask (one ready but for
    the owner's 👍 to label `awaiting-approval`, one no longer so to unlabel, one whose 👍 didn't count to say so on, or
    one blocked on its screenshots to label `needs-screenshots`: the runner does it, no Claude),
    localreview (a push the local review hasn't looked at), finish (the rest of a local review GitHub couldn't be
    reached for: the runner posts it, no Claude), notify (only telling the owner it's theirs now) or warning (only telling the owner, in check.log)."""
    pr = gh("pr", "view", number, "--repo", cfg.code_repo, "--json",
            "headRefOid,state,body,mergeable,labels,commits,comments,reviews,statusCheckRollup,author,isCrossRepository")
    inline = gh("api", f"repos/{cfg.code_repo}/pulls/{number}/comments", "--paginate", "--slurp")
    inline = [c for page in inline for c in page]
    comments, reviews = pr["comments"], pr["reviews"]
    # Handled up to the PR's last commit or the last fixer reply, whichever is later: feedback a run answered without
    # a commit (a question, a finding it declined) mustn't start a run at every check.
    marks = [when(c["createdAt"]) for c in comments if MARK in body(c)]
    marks += [when(c["created_at"]) for c in inline if MARK in body(c)]
    cutoff = max([when(c["committedDate"]) for c in pr["commits"]] + marks)

    newer = [c for c in comments if when(c["createdAt"]) > cutoff and feedback(cfg, c)]
    newer += [r for r in reviews
              if r.get("submittedAt") and when(r["submittedAt"]) > cutoff and feedback(cfg, r) and body(r).strip()]
    newer += [c for c in inline if when(c["created_at"]) > cutoff and feedback(cfg, c)]
    if newer:
        return "review", f"{cfg.ref(issue)}: {cfg.owner_name} commented on PR #{number}"
    # A sibling fix merged first and touched the same lines: the fixer merges main in, and the push is reviewed and
    # rated again before anything merges.
    if conflicts_for_fixer(pr):
        return "review", f"{cfg.ref(issue)}: PR #{number} conflicts with main"
    # CI the PR broke (or that broke under it) is the fixer's to fix, before anything is reviewed or merged.
    if checks_for_fixer(pr):
        return "review", f"{cfg.ref(issue)}: PR #{number} has failing checks"
    # Normally reviewed right after the fixer run that pushed; this catches a push from anyone else, and a run that
    # stopped before its review. Twice failed, it's the owner's: a `/review` has the Review workflow look at it.
    sha = pr.get("headRefOid") or ""
    if cfg.local_review and sha and not reviewed(cfg.owner, comments, sha) and not locally_reviewed(cfg, sha):
        if review_failures(cfg, sha) >= 2:
            return "warning", (f"{cfg.ref(issue)}: the local review of PR #{number} failed twice at {sha[:7]}; "
                               "comment /review on it for the Review workflow's")
        return "localreview", f"{cfg.ref(issue)}: PR #{number} has a push to review ({sha[:7]})"
    # Its summary went up, then GitHub couldn't be reached: the rest is posted now, before anything goes by it.
    left = unfinished(cfg, sha)
    if left and left["tries"] < FINISH_TRIES:
        return "finish", f"{cfg.ref(issue)}: the risk rating of PR #{number} is still to post ({sha[:7]})"

    # A low-risk fix that looks good, left unmerged while its checks ran, or one the owner gave a 👍: merged now.
    state, liked = merge_state(cfg, pr, inline, ()), ()
    if state in ("thumbs", "hold"):  # only then can a 👍 reaction change it: asked for only then
        liked = pr_reactions(cfg, number)
        state = merge_state(cfg, pr, inline, liked)
    if state == "ready":
        return "merge", f"{cfg.ref(issue)}: PR #{number} is ready to merge (low risk, looks good, checks passed)"
    labels = {label["name"] for label in pr["labels"]}
    # The owner's 👍 came while a session that may have made it was going, so it didn't count: told so on the PR, to
    # give another.
    if state in ("thumbs", "hold") and uncounted(cfg, pr, liked):
        return "ask", f"{cfg.ref(issue)}: {cfg.owner_name}'s 👍 on PR #{number} came while a bugflow session was going"
    # Ready but for the owner's 👍: labeled so (and told, once); the label comes off again if that changes.
    if (state == "thumbs") != (AWAITING in labels):
        return "ask", (f"{cfg.ref(issue)}: PR #{number} " + ("is ready but for" if state == "thumbs" else "no longer waits for")
                       + f" {cfg.owner_name}'s 👍")
    summaries = [c for c in comments if is_summary(cfg.owner, c)]
    # The review looks good, but the PR changes what's on screen and doesn't show it before and after: back to the fixer
    # once per PR (it answers with the screenshots or `needs-screenshots`), then it's blocked for the owner, labeled and
    # said so on it, whatever the fixer answered. A review with findings goes the findings' way below, with their
    # two-round cap, and the fixer sees the screenshots there too.
    shots = shots_wait(cfg, dict(pr, reactions=liked), True)
    if shots == "fixer":
        return "review", f"{cfg.ref(issue)}: PR #{number} changes what's on screen but has no before/after screenshots"
    if shots and NO_SCREENSHOTS not in labels:
        return "ask", f"{cfg.ref(issue)}: PR #{number} is blocked: it needs before/after screenshots"
    if not summaries or when(summaries[-1]["createdAt"]) <= cutoff or verdict_looks_good(summaries[-1]):
        return None
    rounds = sum(ADDRESSED in body(c) for c in comments)
    own = SELF_MARK in body(summaries[-1])
    if rounds < 2 and not own:
        return "review", f"{cfg.ref(issue)}: review of PR #{number} has findings (round {rounds + 1})"
    # After two rounds, or the fixer's own review (it weighed those findings before it pushed), the run leaves it to
    # the owner, saying so once on the issue.
    notes = issue_comments(cfg.bugs_repo, issue)
    if not any(STILL_FINDINGS in body(c) for c in notes):
        after = "the fixer's own review" if own else "two rounds"
        return "notify", f"{cfg.ref(issue)}: PR #{number} still has findings after {after}; {cfg.owner_name} needs telling"
    return None


def find_work(cfg):
    """(jobs, warnings): each job a dict of kind, issue, tier and reason, in the order the runner takes them (each
    kind together: approve first, with no session, then close in one close-out beside the run, notify in one housekeeping run, then each review, then each
    issue that needs device data, then each fix, oldest first). Raises RuntimeError when GitHub can't be read. The menubar's Fixer runs names
    each session's step from its tier and these reasons' wording (RunStep, in menubar's Runs.swift)."""
    jobs, warnings = [], []

    def job(kind, issue, tier, reason):
        jobs.append({"kind": kind, "issue": issue, "tier": tier, "reason": reason})

    # GitHub's GraphQL limit used up (gh, RateLimited): every job waits till it resets, as each needs it (the sessions'
    # gh issue and gh pr, the merges, the approvals' labels and comments), and this check asks GitHub nothing more.
    # Used up during the check, what needs it is skipped, and the jobs found wait all the same.
    spent = [rate_wait("graphql")]

    def graphql_spent(error):
        if isinstance(error, RateLimited) and error.resource == "graphql":
            spent[0] = error.until

    if spent[0]:
        return [], [f"{RateLimited('graphql', spent[0])}: nothing starts till then"]

    # The owner's approvals no one has acted on (pending_approval), among the open issues they've commented on lately
    # that the fixer doesn't have yet: each labeled approved now, and then the runner reads the jobs again, so its fix
    # starts in the same run. The latest updated first: a new 👍 updates its issue, so past 50 such issues it's the old
    # ones that are left out.
    lately = (datetime.now(timezone.utc) - timedelta(days=APPROVAL_DAYS)).strftime("%Y-%m-%d")
    # A search GitHub won't answer (its own rate limit, say) holds up only the approvals, till a check it answers.
    label = ["--label", cfg.bug_label] if cfg.bug_label else []
    try:
        commented = gh("issue", "list", "--repo", cfg.bugs_repo, "--state", "open", *label, "--search",
                       f"commenter:{cfg.owner} updated:>={lately} -label:approved -label:fixing -label:pr-open "
                       "sort:updated-desc", "--json", "number,labels,comments", "--limit", "50") or []
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        warnings.append(f"couldn't look for approvals: {error}")
        graphql_spent(error)
        commented = []
    for issue in sorted(commented, key=lambda i: i["number"]):
        if pending_approval(cfg, issue):
            job("approve", issue["number"], "none", f"{cfg.ref(issue['number'])}: {cfg.owner_name} approved it")
    # Oldest first, so a grouped fix's PR (one PR for several issues, each with its "Fix ready") is its lead's: one
    # review, merge or ask for the PR, under the lead's claim, and a close-out for each of its issues.
    states = {}
    landed = {}   # issue → whether its change is on main, as far as this check has read (lands_first)
    # An open PR's own read is GraphQL's (gh pr view): with that limit used up, it's skipped, said in one warning.
    unread, limit = [], None
    for issue in sorted(labeled(cfg.bugs_repo, "pr-open", comments=True), key=lambda i: i["number"]):
        n = issue["number"]
        number = fix_pr(cfg, issue)
        if not number:
            warnings.append(f"{cfg.ref(n)} is pr-open but has no Fix ready comment with a PR link")
            continue
        if number in states:
            if states[number] == "OPEN":
                landed[n] = False
                continue   # the lead's job is the PR's
            state = states[number]
        else:
            state = states[number] = pr_open_state(cfg.code_repo, number)
        landed[n] = state == "MERGED"
        if state != "OPEN":
            job("close", n, "housekeeping", f"{cfg.ref(n)}: PR #{number} is {state.lower()}")
        else:
            try:
                why = open_pr_work(cfg, n, number)
            except RateLimited as error:
                unread.append(f"PR #{number}")
                limit = error
                graphql_spent(error)
                continue
            if why and why[0] == "warning":
                warnings.append(why[1])
            elif why:
                kind, reason = why
                tier = {"review": size(labels_of(issue)), "localreview": "review", "merge": "none", "ask": "none",
                        "finish": "none"}.get(
                    kind, "housekeeping")
                job(kind, n, tier, reason)
    if unread:
        warnings.append(f"{limit}: {', '.join(unread)} not looked at till then")
    # A fix whose issue GitHub closed at the merge (a closing keyword in its PR): no close-out ran, so it has no
    # "✅ Fixed" comment and keeps pr-open. Closed out now as an open one would be, the comment checked and posted, in
    # the last FIXED_DAYS (the menubar follows fixes that long). Only one closed as completed within CLOSED_AT_MERGE of
    # its PR's merge: GitHub closes it a second or so after; one the owner closed by hand later (or as not planned) is
    # theirs. Once the fixer has said anything on it since it closed (its "✅ Fixed", or a "Merged, but not closing"
    # it leaves closed for the owner), it's done: a run that said nothing doesn't make every later one take it up again
    # past that. A normal close-out leaves pr-open on too, so this lists every fix closed in that time: a high limit,
    # so a busy month doesn't push the oldest of these past it.
    # Their PRs' merges in one call for all of them, only when there are any (GitHub's quota is shared with the
    # menubar and every other run).
    # A GraphQL search, one call for all of them (REST would need a call per issue for its comments): with that limit
    # used up, they wait till it resets, said in a warning.
    since = (datetime.now(timezone.utc) - timedelta(days=FIXED_DAYS)).strftime("%Y-%m-%d")
    try:
        waiting = [(issue, fix_pr(cfg, issue)) for issue in gh(
            "issue", "list", "--repo", cfg.bugs_repo, "--state", "closed", "--label", "pr-open", "--search",
            f"closed:>={since}", "--json", "number,comments,stateReason,closedAt", "--limit", "200")]
    except RateLimited as error:
        warnings.append(f"{error}: fixes GitHub closed at the merge not looked for till then")
        graphql_spent(error)
        waiting = []
    waiting = [(issue, number) for issue, number in waiting
               if number and issue.get("stateReason") == "COMPLETED" and issue.get("closedAt")
               and not fixed_comment(cfg, issue) and not said_since_closed(cfg, issue)]
    if waiting:
        # A day further back than the issues: an issue closed just after midnight, its PR merged just before.
        before = (datetime.now(timezone.utc) - timedelta(days=FIXED_DAYS + 1)).strftime("%Y-%m-%d")
        try:
            merged = {str(p["number"]): p.get("mergedAt") for p in gh(
                "pr", "list", "--repo", cfg.code_repo, "--state", "merged", "--search", f"merged:>={before}",
                "--json", "number,mergedAt", "--limit", "500")}
        except RateLimited as error:
            warnings.append(f"{error}: fixes GitHub closed at the merge not looked for till then")
            graphql_spent(error)
            merged = {}
        for issue, number in waiting:
            if closed_at_merge(issue, merged.get(number)):
                n = issue["number"]
                job("close", n, "housekeeping", f"{cfg.ref(n)}: PR #{number} is merged, and GitHub closed it at the merge")
                # Not landed till this close-out's "✅ Fixed" (lands_first), but not closed without a fix either: what
                # waits for it is held without a warning, and goes at the next check.
                landed[n] = False
    # Device data, once the notes say how to get it: a session for each, unless no device could answer it
    # (devices_reachable, asked once a check, only when there's one to ask for). Then it waits, labeled needs-device,
    # for the first check that finds a device, and after DEVICE_WAIT of waiting the runner gives up on it with no
    # session (unreachable()).
    needing = sorted(labeled(cfg.bugs_repo, NEEDS_DEVICE), key=lambda i: i["number"])
    has_devices = bool(cfg.notes.get("Devices"))  # an empty section is none, as triage takes it
    reachable = devices_reachable() if needing and has_devices else None
    since = device_waiting(cfg) if reachable is False else {}
    for issue in needing:
        n = issue["number"]
        if not has_devices:
            warnings.append(f"{cfg.ref(n)} is labeled {NEEDS_DEVICE}, but {NOTES} has no Devices section saying how to get it")
        elif reachable is not False:
            job("device", n, "large", f"{cfg.ref(n)}: needs device data")
        elif time.time() - since.setdefault(device_key(cfg, n), time.time()) >= DEVICE_WAIT.total_seconds():
            job("unreachable", n, "none", f"{cfg.ref(n)}: no device reachable for a day")
        else:
            warnings.append(f"{cfg.ref(n)} needs device data; no device reachable (waiting)")
    keep_device_waiting(cfg, {key: since[key] for key in (device_key(cfg, i["number"]) for i in needing)
                              if key in since})
    approved = labeled(cfg.bugs_repo, "approved", without=("fixing", "pr-open"), comments=True)
    tiers = {issue["number"]: size(labels_of(issue)) for issue in approved}
    fixing = labeled(cfg.bugs_repo, "fixing")
    landed.update((issue["number"], False) for issue in approved + fixing)
    held = held_back(approved, lambda n: lands_first(cfg, n, landed))
    for group in fix_groups([issue for issue in approved if issue["number"] not in held]):
        reason = f"{cfg.ref(group[0])}: approved"
        if group[1:]:
            reason += WITH + ", ".join(cfg.ref(n) for n in group[1:])
        job("fix", group[0], tiers[group[0]], reason)
    for n, waiting in held.items():
        gone = [cfg.ref(m) for m in waiting if landed[m] is None]
        if gone:
            warnings.append(f"{cfg.ref(n)} waits for {', '.join(gone)} to land first, but it was closed without the "
                            f"fixer's fix (or couldn't be read): tell triage on {cfg.ref(n)} whether it still waits")
    for cycle in wait_cycles(held):
        warnings.append(f"{', '.join(cfg.ref(n) for n in sorted(cycle))} each wait for another of them to land first "
                        "(triage's **After:**), so none is fixed: tell triage on one of them which goes first")
    for issue in fixing:
        warnings.append(f"{cfg.ref(issue['number'])} is labeled fixing (fine while a run is going; stuck otherwise)")
    if spent[0]:
        return [], warnings + [f"{RateLimited('graphql', spent[0])}: nothing starts till then"]
    order = ("approve", "finish", "merge", "ask", "unreachable", "close", "notify", "review", "localreview", "device", "fix")
    return sorted(jobs, key=lambda j: order.index(j["kind"])), warnings


def labels_of(issue):
    return {label["name"] for label in issue.get("labels") or []}


def gh_write(*args, input=None):
    """A gh call that changes something on GitHub: never asked again (it may have gone through), a RuntimeError when
    it fails."""
    out = subprocess.run(["gh", *args], capture_output=True, text=True, input=input, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])}: {out.stderr.strip()[:200]}")
    return out.stdout


def approve(cfg, n):
    """The runner's approve job: the owner's approval of issue n's plan (pending_approval), read again here, labels it
    approved, as the Triage workflow's approve job did. Its recommendation becomes recommend-fix, whatever triage said:
    a 👍 on a recommend-close answer with "👍 remove it" turns it into a fix without another triage. Not while it's
    needs-device: the fixer takes recommend-investigate off after pulling the data, which runs triage again. The
    labels go first, the "Approved" comment (APPROVED_MARK, MARK so triage ignores it) after: an approval whose labels
    didn't go on is still waiting at the next check. Removing a recommend-* label (once `approved` and recommend-fix are
    on: the Triage workflow ignores that removal then) and the comment start no triage. A line saying what it did."""
    ref = cfg.ref(n)
    issue = issue_view(cfg.bugs_repo, n, comments=True)
    if issue.get("state") != "OPEN":
        return f"{ref}: closed, so not approved"
    comment = pending_approval(cfg, issue)
    if not comment:
        return f"{ref}: no approval waiting (approved already, or a newer plan came after it)"
    labels = labels_of(issue)
    add, remove = ["approved"], []
    if NEEDS_DEVICE not in labels:
        add.append("recommend-fix")
        remove = [label for label in ("recommend-investigate", "recommend-close") if label in labels]
    gh_write("issue", "edit", str(n), "--repo", cfg.bugs_repo, *itertools.chain(*(["--add-label", a] for a in add)))
    if remove:
        gh_write("issue", "edit", str(n), "--repo", cfg.bugs_repo,
                 *itertools.chain(*(["--remove-label", r] for r in remove)))
    link = comment.get("url") or "that comment"
    gh_write("issue", "comment", str(n), "--repo", cfg.bugs_repo, "--body-file", "-",
             input=f"{MARK}\n{APPROVED_MARK}\n{APPROVED}\nApproved by {link}, with any notes in that comment as part of "
                   "the plan. The bug fixer starts on it now, once it's done with any work lined up before it, "
                   "and links the PR here.\n")
    return f"{ref}: approved ({', '.join(add)}" + (f"; took off {', '.join(remove)}" if remove else "") + ")"


def unreachable(cfg, n):
    """The runner's unreachable job: issue n's device data has waited DEVICE_WAIT with no device on the network
    (find_work), so it gives up as the fixer's step 7 does when it can't reach one, with no session: labeled
    DEVICE_UNREACHABLE in place of needs-device (recommend-investigate kept, so triage waits for the owner), then the
    "📱 Device data not reached" comment. Nothing while it's closed, no longer labeled needs-device, or a device is
    on the network again (its device data job goes at the next check). The labels go first: a comment whose labels
    didn't change would be posted again at the next check. A line saying what it did."""
    ref = cfg.ref(n)
    issue = issue_view(cfg.bugs_repo, n)
    if issue.get("state") != "OPEN":
        return f"{ref}: closed, so left as it is"
    if NEEDS_DEVICE not in labels_of(issue):
        return f"{ref}: no longer labeled {NEEDS_DEVICE}, so left as it is"
    if devices_reachable() is not False:
        return f"{ref}: a device may be reachable now, so its device data job goes at the next check"
    began = device_waiting(cfg).get(device_key(cfg, n))
    # A repo set up before the label existed doesn't have it, and gh refuses a label that isn't there: made first
    # (an error only means it's there already).
    try:
        gh_write("label", "create", DEVICE_UNREACHABLE, "--repo", cfg.bugs_repo, "--color", "e99695", "--description",
                 "No device was reachable for a day: swap it for needs-device to retry")
    except RuntimeError:
        pass
    gh_write("issue", "edit", str(n), "--repo", cfg.bugs_repo, "--add-label", DEVICE_UNREACHABLE,
             "--remove-label", NEEDS_DEVICE)
    when = (f" since {datetime.fromtimestamp(began, timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC"
            if began else " for a day")
    gh_write("issue", "comment", str(n), "--repo", cfg.bugs_repo, "--body-file", "-",
             input=f"{MARK}\n### {DEVICE_NOT_REACHED}\n"
                   f"No device has been reachable{when}: the devices paired with the fixer's Mac were all off "
                   "the network the whole time, so bugflow's runner started no session to pull the data, and has "
                   f"given up for now. It's labeled `{DEVICE_UNREACHABLE}` in place of `{NEEDS_DEVICE}`.\n"
                   f"**To retry:** wake the device (or plug it in), then replace `{DEVICE_UNREACHABLE}` with "
                   f"`{NEEDS_DEVICE}`. Or answer triage's questions in a comment.\n")
    return f"{ref}: no device reachable for a day; labeled {DEVICE_UNREACHABLE} in place of {NEEDS_DEVICE}, and said so"


def lands_first(cfg, n, landed):
    """Whether issue n, which another waits for (waits_for), has landed: its fix PR merged, or the issue closed with
    the fixer's "✅ Fixed" (its close-out checked the merge on main). `landed` has what find_work read already (the
    pr-open issues' PRs, the approved and fixing issues); any other is looked up once a check. One closed without that
    comment (by hand, as a duplicate, or not planned, whatever its reason says), or that can't be read, is None there:
    not landed, as the other's plan was written on top of its change, so the owner (through triage) says what now.
    One GitHub closed at its PR's merge (find_work's close-out for it sets it False first) gets its "✅ Fixed" from
    that close-out: it lands at the next check."""
    if n not in landed:
        try:
            found = issue_view(cfg.bugs_repo, n, comments=True)
        except (RuntimeError, subprocess.TimeoutExpired, ValueError):
            found = {"state": "UNREAD"}   # held this check, with find_work's warning; the rest of the check goes on
        if found.get("state") == "OPEN":
            landed[n] = False
        else:
            landed[n] = True if found.get("state") == "CLOSED" and fixed_comment(cfg, found) else None
    return bool(landed[n])


def fix_with(issue):
    """The issue numbers triage says to fix together with this one: the **Fix with:** line of its latest triage
    comment (none there, or "none": on its own). Only a triage, the Triage workflow's comment with its heading: anyone
    else's, or another workflow's posting with the same token, could pull an issue into another's fix."""
    for comment in reversed(issue.get("comments") or []):
        text = body(comment)
        if author(comment) != TRIAGE_BOT or TRIAGE not in text:
            continue
        line = FIX_WITH.search(text)
        if not line:
            return set()
        return issue_numbers(line.group(1)) - {issue["number"]}
    return set()


def issue_numbers(text):
    """The #N references in a line of triage's (not owner/repo#N, not a URL's #anchor)."""
    return {int(n) for n in re.findall(r"(?<![\w/])#(\d+)\b", text)}


def waits_for(issue):
    """The issues that must land before this one (gh issue's number,comments): the **After:** line of its latest
    triage that has one ("none": none), and every WAITS notice posted since (each another issue's triage's **Before:**).
    Only the Triage workflow's comments count, as for fix_with. A later triage without the line leaves it standing:
    only `none` drops a wait, so an answer to a question that doesn't repeat it can't let an issue go too soon."""
    found = set()
    for comment in reversed(issue.get("comments") or []):
        text = body(comment)
        if author(comment) != TRIAGE_BOT:
            continue
        if TRIAGE in text:
            line = AFTER.search(text)
            if line:
                found |= issue_numbers(line.group(1))
                break
        elif text.startswith(WAITS):
            found |= {int(n) for n in WAITS_MARK.findall(text)}
    return found - {issue["number"]}


def held_back(issues, landed):
    """The issues of `issues` (number,comments) that wait for another to land first, each with those it still waits
    for, sorted: {number: [numbers]}. `landed(n)` says whether issue n's change is on main."""
    held = {}
    for issue in issues:
        waiting = sorted(n for n in waits_for(issue) if not landed(n))
        if waiting:
            held[issue["number"]] = waiting
    return held


def wait_cycles(held):
    """The sets of issues in `held` (held_back's) that wait for each other, so none ever lands first."""
    cycles = []
    for start in sorted(held):
        ahead = reach(held, start)
        cycle = {n for n in ahead if start in reach(held, n)}
        if start in cycle and cycle not in cycles:
            cycles.append(cycle)
    return cycles


def reach(held, start):
    """Every issue `start` waits for, through the others it waits for (held: held_back's)."""
    seen, todo = set(), list(held.get(start, ()))
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo.extend(held.get(n, ()))
    return seen


def fix_groups(approved):
    """The approved issues waiting for a fix (gh issue list's number,labels,comments) as the fix jobs' issues: lists
    of numbers, the oldest first in each, the groups oldest first. Small fixes that triage linked with **Fix with:**
    (either way round: an issue triaged earlier can't name a later one) go together, at most GROUP_MAX to a group,
    and only ones in `approved`: the owner's 👍 still decides what's fixed. A large fix, or `broken-main`, goes alone."""
    small = {i["number"]: i for i in approved if size(labels_of(i)) == "small" and BROKEN not in labels_of(i)}
    links = {n: set() for n in small}
    for n, issue in small.items():
        for m in fix_with(issue) & small.keys():
            links[n].add(m)
            links[m].add(n)
    groups, seen = [], set()
    for n in sorted(i["number"] for i in approved):
        if n in seen:
            continue
        together, todo = set(), [n]
        while todo:
            m = todo.pop()
            if m not in together:
                together.add(m)
                todo.extend(links.get(m, ()))
        seen |= together
        members = sorted(together)
        groups += [members[at:at + GROUP_MAX] for at in range(0, len(members), GROUP_MAX)]
    return sorted(groups)


# ------------------------------------------------------------------------------------------------------------ status

def issue_ref(cfg, issue):
    """How the status names an issue: #N, or <code repo's name>#N for one of the code repo's own issues when they're
    a second source (code_issues; fetch_status tags them `source`)."""
    n = issue["number"]
    return f"{cfg.code_repo.split('/')[-1]}#{n}" if issue.get("source") == "code" else f"#{n}"


def issue_groups(cfg, issues):
    """Each open issue in one group, by its labels (each group a list of issue_refs), and the fix PRs (PR number →
    the issue; a grouped fix's, the oldest of its issues: fix_pr_of has each issue's PR)."""
    groups = {key: [] for key in ("approve", "answer", "close", "triage", "device", "fixer", "waits", "fixing", "pr")}
    fix_prs = {}
    for issue in sorted(issues, key=lambda i: (i.get("source") == "code", i["number"])):
        n, labels = issue_ref(cfg, issue), labels_of(issue)
        if "pr-open" in labels:
            number = fix_pr(cfg, issue)
            if number:
                fix_prs.setdefault(int(number), issue)   # a grouped fix's PR is its oldest issue's
            groups["pr"].append(n)
        elif "fixing" in labels:
            groups["fixing"].append(n)
        elif "approved" in labels:
            groups["fixer"].append(n)
        elif NEEDS_DEVICE in labels:
            groups["device"].append(n)
        elif "recommend-fix" in labels:
            groups["approve"].append(n)
        elif "recommend-investigate" in labels:
            groups["answer"].append(n)
        elif "recommend-close" in labels:
            groups["close"].append(n)
        else:
            groups["triage"].append(n)
    return groups, fix_prs


def fix_pr_of(cfg, issues, prs=()):
    """Each pr-open issue's fix PR, by its issue_ref (a grouped fix's issues share one); with `prs` (the open ones),
    each fixing issue's too that has one already (opening_fix_prs)."""
    out = {}
    for issue in issues:
        number = "pr-open" in labels_of(issue) and fix_pr(cfg, issue)
        if number:
            out[issue_ref(cfg, issue)] = int(number)
    out.update((issue_ref(cfg, issue), number) for number, issue in opening_fix_prs(cfg, issues, prs).items())
    return out


def opening_fix_prs(cfg, issues, prs):
    """The fix PRs of `prs` (the open ones, with headRefName) that the fixer has opened but not said yet (PR number →
    the issue): it opens one, then posts its "Fix ready" and labels the issue pr-open, and a status read in between
    (or after a run stopped there) would list the PR alone, as the owner's, beside its issue. One is the fixer's
    (its `fixer` label) on a fixing issue's branch (claude/bug-N-…, or claude/issue-N-… for a code repo issue: a
    grouped fix's names its first issue)."""
    out = {}
    for issue in issues:
        labels = labels_of(issue)
        if "fixing" not in labels or "pr-open" in labels:
            continue
        branch = f"claude/{'issue' if issue.get('source') == 'code' else 'bug'}-{issue['number']}-"
        for pr in prs:
            if (pr.get("headRefName") or "").startswith(branch) and "fixer" in labels_of(pr):
                out.setdefault(pr["number"], issue)
    return out


# -------------------------------------------------------------------------------------- Claude sessions with Auto-fix
#
# The owner's own PRs aren't the fixer's, so their review findings, failing checks and conflicts are the owner's. But
# a PR that a Claude Code session in the desktop app opened is often bound to that session with Auto-fix on, and then
# the session addresses them itself: the app wakes it on the PR's new comments, failing checks and conflicts. The app
# keeps each session as a JSON file on this Mac, with the PRs it's bound to (`prs`: repo, prNumber, state, autoFix),
# so the status can tell. That's the app's own format, not a documented one: a file or field that's missing or
# unreadable is no session, and the step is the owner's as before.

DESKTOP_SESSIONS = os.path.expanduser("~/Library/Application Support/Claude/claude-code-sessions")
DESKTOP_APP = re.compile(r"/Claude\.app/Contents/MacOS/Claude$")  # the app's main process: Auto-fix runs in it
AUTOFIX_ON = re.compile(rb'"autoFix"\s*:\s*true')
AUTOFIX_IDLE = timedelta(days=7)        # a session file untouched this long isn't working on anything
AUTOFIX_GRACE = timedelta(minutes=30)   # what its session hasn't been active since, this long after, is stalled
# GitHub says nothing of when a PR started conflicting with main: a session not active in this long isn't merging it in.
AUTOFIX_CONFLICTS = timedelta(days=1)


def desktop_running():
    """Whether the Claude desktop app is running here (Auto-fix only works while it is)."""
    try:
        ps = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True)
    except OSError:
        return False
    return ps.returncode == 0 and any(DESKTOP_APP.search(line.strip()) for line in ps.stdout.splitlines())


def autofix_sessions(root=None, now=None, running=None):
    """{(repo, lowercased; PR number): {session, title, active (a GitHub-style time), blocked}} for each PR an
    unarchived desktop session is bound to with Auto-fix on, from the session files under `root` (DESKTOP_SESSIONS:
    <account>/<org>/local_<id>.json), the most recently active session's when there are several. None at all while
    the app isn't running (`running`, else desktop_running). `blocked`: the session's last turn ended waiting for the
    owner. Only files touched in the last AUTOFIX_IDLE are read, and only those that say "autoFix": true parsed."""
    if not (desktop_running() if running is None else running):
        return {}
    now = now if now is not None else time.time()
    out = {}
    for path in glob(os.path.join(root or DESKTOP_SESSIONS, "*", "*", "local_*.json")):
        try:
            if now - os.path.getmtime(path) > AUTOFIX_IDLE.total_seconds():
                continue
            with open(path, "rb") as f:
                raw = f.read()
            if not AUTOFIX_ON.search(raw):
                continue
            session = json.loads(raw)
            active = datetime.fromtimestamp(float(session.get("lastActivityAt") or 0) / 1000, timezone.utc)
        except (OSError, ValueError, TypeError, OverflowError, AttributeError):
            continue
        if not isinstance(session, dict) or session.get("isArchived"):
            continue
        summary = session.get("postTurnSummary") if isinstance(session.get("postTurnSummary"), dict) else {}
        found = {"session": str(session.get("sessionId") or ""), "title": str(session.get("title") or ""),
                 "active": active.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "blocked": summary.get("status_category") == "blocked" or bool(session.get("interruptedAwaitingPerson"))}
        for pr in session.get("prs") if isinstance(session.get("prs"), list) else ():
            if not isinstance(pr, dict) or pr.get("autoFix") is not True or pr.get("state") not in ("OPEN", None):
                continue
            if not isinstance(pr.get("prNumber"), int):
                continue
            key = (str(pr.get("repo") or "").lower(), pr["prNumber"])
            if key not in out or found["active"] > out[key]["active"]:
                out[key] = found
    return out


def with_autofix(cfg, prs, sessions):
    """`prs` (open PRs of cfg's code repo), each one an Auto-fix session is bound to (autofix_sessions') with it as
    its `autofix`."""
    for pr in prs:
        found = sessions.get((cfg.code_repo.lower(), pr["number"]))
        if found:
            pr["autofix"] = found
    return prs


def autofix(pr, since=None):
    """The Auto-fix session that addresses what an open PR waits on (its `autofix`, with_autofix's), or None: none
    is bound to it, its session is waiting for the owner, or what it waits on turned up at `since` (a GitHub time:
    the review's findings, checks_since, conflicts_since) more than AUTOFIX_GRACE ago and the session hasn't been
    active since."""
    found = pr.get("autofix")
    if not found or found.get("blocked"):
        return None
    if since and when(found["active"]) < when(since) and datetime.now(timezone.utc) - when(since) > AUTOFIX_GRACE:
        return None
    return found


def checks_since(pr):
    """When an open PR's checks on its head last finished (a GitHub time): what a failing one turned up at."""
    times = [c.get("completedAt") or c.get("startedAt") or "" for c in pr.get("statusCheckRollup") or []]
    return max(times, default="") or None


def conflicts_since():
    """What a PR's conflicts with main count as having turned up at, for autofix: AUTOFIX_CONFLICTS ago."""
    return (datetime.now(timezone.utc) - AUTOFIX_CONFLICTS).strftime("%Y-%m-%dT%H:%M:%SZ")


def stalled_findings(cfg, pr, fix):
    """Whether an open PR bound to an Auto-fix session has review findings at its head that the session hasn't taken
    up (pr_steps' review step, red), with `fix` whether it's a fix PR (whose findings are the fixer's for its rounds,
    and whose owner's comments it answers): then its failing checks or conflicts aren't left to the session either."""
    if not pr.get("autofix"):
        return False
    comments = pr["comments"]
    summaries = [c for c in comments if is_summary(cfg.owner, c)]
    last_commit = max(when(c["committedDate"]) for c in pr["commits"])
    if not summaries or when(summaries[-1]["createdAt"]) < last_commit or verdict_looks_good(summaries[-1]):
        return False
    if fix and (unanswered(cfg, pr)
                or (sum(ADDRESSED in body(c) for c in comments) < 2 and SELF_MARK not in body(summaries[-1]))):
        return False
    return not autofix(pr, summaries[-1]["createdAt"])


def left_by_autofix(pr):
    """Why a PR bound to an Auto-fix session still waits on the owner, after a colon, or ""."""
    found = pr.get("autofix")
    if not found:
        return ""
    return ": its Claude session is waiting for you" if found.get("blocked") else ": its Claude session seems idle"


# A check run's status (or a commit status's state) while it hasn't finished, and the conclusions (or states) that pass.
CHECK_RUNNING = {"QUEUED", "IN_PROGRESS", "WAITING", "PENDING", "REQUESTED", "EXPECTED"}
CHECK_PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
REVIEW_STATUS = "Claude review"  # the status the review sets on the head commit (here and in the Review workflow)


def checks_state(pr):
    """"running" while any of an open PR's checks on its head commit (gh pr view's statusCheckRollup) hasn't
    finished, "failing" when one finished without passing, else "" (all passed, or none). A check that ran more than
    once counts by its latest run, so an older run cancelled by a newer one doesn't fail it. The "Claude review"
    status counts only while pending: its failure is the review's findings, which pr_state reads from the summary."""
    latest = {}
    for check in pr.get("statusCheckRollup") or []:
        if check.get("__typename") == "StatusContext":
            key, state = ("status", check.get("context")), check.get("state") or "PENDING"
            if check.get("context") == REVIEW_STATUS and state != "PENDING":
                continue
        else:
            key = ("check", check.get("workflowName"), check.get("name"))
            state = (check.get("conclusion") or "FAILURE") if check.get("status") == "COMPLETED" \
                else check.get("status") or "PENDING"
        started = check.get("startedAt") or ""
        if key not in latest or started >= latest[key][0]:
            latest[key] = (started, state)
    states = {state for _, state in latest.values()}
    if states & CHECK_RUNNING:
        return "running"
    return "failing" if states - CHECK_PASSED else ""


def pr_state(cfg, pr, fix_prs):
    """What an open PR (gh pr view's number,isDraft,mergeable,commits,comments,labels,statusCheckRollup,
    headRefOid; and autofix, with_autofix's) waits for: a key and a note. Nothing waits on the owner while its checks
    are still running, or on what a Claude session's Auto-fix addresses."""
    labels = {label["name"] for label in pr["labels"]}
    if pr["isDraft"]:
        return "draft", ""
    checks = checks_state(pr)
    if checks == "running":
        return "checks", ""
    issue = fix_prs.get(pr["number"])
    issue = issue and issue_ref(cfg, issue)
    if pr["mergeable"] == "CONFLICTING":
        if issue and conflicts_for_fixer(pr):
            return "fixer", f"conflicts with main, for bugs {issue}"
        if autofix(pr, conflicts_since()) and not stalled_findings(cfg, pr, bool(issue)):
            return "autofix", "conflicts with main"
        return "conflicts", ""
    if checks == "failing":
        if issue and checks_for_fixer(pr):
            return "fixer", f"failing checks, for bugs {issue}"
        if autofix(pr, checks_since(pr)) and not stalled_findings(cfg, pr, bool(issue)):
            return "autofix", "failing checks"
        return "failing", ""
    comments = pr["comments"]
    summaries = [c for c in comments if is_summary(cfg.owner, c)]
    last_commit = max(when(c["committedDate"]) for c in pr["commits"])
    if not summaries or when(summaries[-1]["createdAt"]) < last_commit:
        return "review", ""
    if issue and unanswered(cfg, pr):
        return "fixer", f"{cfg.owner_name}'s comment, for bugs {issue}"
    if verdict_looks_good(summaries[-1]):
        shots = shots_wait(cfg, pr, bool(issue) or "fixer" in labels)
        if shots == "fixer" and issue:
            return "fixer", f"before/after screenshots, for bugs {issue}"
        if shots:
            if not issue and autofix(pr, summaries[-1]["createdAt"]):
                return "autofix", "before/after screenshots"
            return "screenshots", ""
        # bugflow's runner merges the fixer's low-risk PRs itself (unless labeled hold): with nothing on screen and
        # no findings at once, any other on the owner's 👍 (a reaction counts too: fetch_status gets them).
        if "fixer" in labels and "risk-low" in labels and "hold" not in labels:
            if thumbs_wait(labels, summaries[-1], body(pr)) and not approved(cfg, pr, pr.get("reactions") or ()):
                return "thumbs", ""
            return "automerge", ""
        return "merge", ("high risk" if "risk-high" in labels else "sensitive area" if SENSITIVE in labels
                         else "on hold" if "hold" in labels else "")
    rounds = sum(ADDRESSED in body(c) for c in comments)
    if issue and rounds < 2:
        return "fixer", f"round {rounds + 1}, for bugs {issue}"
    if autofix(pr, summaries[-1]["createdAt"]):
        return "autofix", "review findings" + (f", for bugs {issue}" if issue else "")
    return "findings", f"after 2 rounds, for bugs {issue}" if issue else ""


# Each group of open issues and PRs: its key (issue_groups / pr_state), what it waits for ({who}: the owner's name),
# and whether that's the owner. The order is the report's.
ISSUE_GROUPS = (
    ("approve", "Waiting on {who} to approve (recommend-fix)", True),
    ("answer", "Waiting on {who}'s answers (recommend-investigate)", True),
    ("close", "Waiting on {who} to close (recommend-close)", True),
    ("triage", "Waiting on triage", False),
    ("device", "Waiting on the fixer: device data for triage (needs-device)", False),
    ("fixer", "Waiting on the fixer (approved, by size)", False),
    ("waits", "Waiting for another issue to land first (approved, triage's **After:**)", False),
    ("fixing", "Being fixed (fixing)", False),
    ("pr", "Waiting on their PR (pr-open)", False),
)
PR_GROUPS = (
    ("thumbs", "Waiting on {who}'s 👍 to merge (the fixer's, low risk, on screen with screenshots or with findings listed)",
     True),
    ("screenshots", "Blocked, waiting on {who}: needs before/after screenshots of what it changes on screen", True),
    ("merge", "Waiting on {who} to merge (review looks good)", True),
    ("automerge", "Merging automatically (the fixer's, low risk, nothing on screen and no findings, or a 👍)", False),
    ("findings", "Waiting on {who}: review findings to fix", True),
    ("autofix", "Waiting on a Claude session's Auto-fix: review findings, screenshots, conflicts or failing checks", False),
    ("fixer", "Waiting on the fixer: review findings, screenshots, {who}'s comments, conflicts or failing checks", False),
    ("review", "Waiting on Claude's review (pushed since the last one)", False),
    ("conflicts", "Waiting on {who}: merge conflicts with main", True),
    ("failing", "Waiting on {who}: failing checks", True),
    ("checks", "Waiting on the checks (still running)", False),
    ("draft", "Drafts", False),
)


# ------------------------------------------------------------------------------------------------------------- steps
#
# The menubar shows each bug report, and each PR of the owner's that isn't a fix, as a strip of steps, in the order the
# workflow takes them (README's state machine). Each step is one of:
#   done   finished
#   auto   in progress, or waiting on something bugflow does by itself (triage, the fixer, a review, checks running)
#   you    waiting on the owner: an approval, an answer, a 👍, a merge, or something bugflow gave up on
#   todo   not reached yet
#   skip   not needed for this one (no screenshots for a change with nothing on screen, no triage for broken-main)
# with a line saying why. Device data is a step only for a report triage asked it for (needs-device, or the fixer's
# "📱 Device data" comment since): the rest leave it out, and the menubar leaves its slot empty. A fix that's merged
# and closed stays in the list (`fixed`, with its merge commit) until the app's devices have it: the menubar asks the
# app updates which do (`apps status --json --contains`). So does every other PR merged into an app whose updates are
# on (merged_prs), since main takes it to the devices just the same.

STEPS = ("triage", "device", "approve", "fix", "review", "checks", "risk", "screenshots", "merge")
PR_STEPS = STEPS[4:]   # a PR's: no triage, device data, approval or fix of its own
DEVICE_DATA = "📱 Device data (Claude, desktop)"
DEVICE_NOT_REACHED = "📱 Device data not reached (Claude, desktop)"
FIXED = "✅ Fixed (Claude, desktop)"
FIX_MARKER = re.compile(r"<!-- bugfiler-fix (\{.*?\}) -->")
FIXED_DAYS = 30  # how long a fixed issue can wait for the devices in the menubar
CLOSED_AT_MERGE = timedelta(minutes=2)  # an issue closed this close to its PR's merge was closed by it
# The fixer's last word on an issue that's back with the owner, and what the owner does about it.
BACK_TO_OWNER = (
    ("Fix blocked (Claude, desktop)", "Fix blocked: answer its questions, then 👍"),
    ("Fix stopped (Claude, desktop)", "Fix stopped before it was done: 👍 to try again"),
    ("Merged, but not closing (Claude, desktop)", "Its PR merged but didn't fix it: decide what's next"),
    ("PR closed unmerged (Claude, desktop)", "Its PR was closed unmerged: decide what's next"),
)


def step(state, why="", going=False, by=None):
    """A step's light and why. `going`: an "auto" step that's under way now (the menubar names it "Reviewing", say),
    not one only left to bugflow (the fixer's turn, or its next check). `by`: "session", an "auto" step left to the
    PR's Claude session (its Auto-fix), not to bugflow."""
    return {"state": state, "why": why, **({"going": True} if going else {}), **({"by": by} if by else {})}


def caption(steps, conflicting=False):
    """What an item waits on, in a line: its first step waiting on the owner, else its first step in progress. With
    `conflicting` (its PR conflicts with main), led by that, unless the line is already the merge step's (which says
    who merges main in): a line from an earlier step (a high risk rating, say) would hide it. On the owner's own PR
    with no Claude session at them, that says what to do about them (SHIPIT). A device data step leads only when no
    other step waits the same way, and missing screenshots (SHOTS_BLOCKED) lead whenever they're what blocks it."""
    conflicts = CONFLICTS + SHIPIT if any(s["why"] == CONFLICTS + SHIPIT for s in steps) else CONFLICTS
    for state in ("you", "auto"):
        # A device not reached is the owner's to retry, but not the line: what triage made of the report is.
        found = sorted((s for s in steps if s["state"] == state and s["why"]),
                       key=lambda s: (s.get("key") == "device", not s["why"].startswith(SHOTS_BLOCKED)))
        if found:
            lead = conflicts + " · " if conflicting and found[0].get("key") != "merge" else ""
            return lead + found[0]["why"]
    return conflicts if conflicting else ""


def pr_steps(cfg, pr, issue):
    """The review, checks, risk, screenshots and merge steps of an open PR (pr_state's fields, with author and, when
    fetched, reactions and autofix), the fix for bug report `issue` or, with None, one of the owner's own."""
    labels = {label["name"] for label in pr["labels"]}
    fixer = issue is not None
    checks = checks_state(pr)
    comments = pr["comments"]
    summaries = [c for c in comments if is_summary(cfg.owner, c)]
    last_commit = max(when(c["committedDate"]) for c in pr["commits"])
    reviewed_head = bool(summaries) and when(summaries[-1]["createdAt"]) >= last_commit
    good = reviewed_head and verdict_looks_good(summaries[-1])
    # GitHub starts no workflow on a PR that conflicts with main, so no review comes until main is merged in: by the
    # fixer, on a fix PR it hasn't given up on, else by the owner (stuck).
    conflicting = pr.get("mergeable") == "CONFLICTING"
    stuck = conflicting and not (fixer and conflicts_for_fixer(pr))
    out = {}

    if pr.get("isDraft"):
        out["review"] = step("todo", "A draft: reviewed once it's ready")
    elif not reviewed_head and conflicting:
        out["review"] = step("todo", "Reviewed once " + ("the fixer merges main in" if not stuck
                                                         else "its Claude session merges main in"
                                                         if autofix(pr, conflicts_since())
                                                         else "its conflicts with main are resolved"))
    elif not reviewed_head:
        out["review"] = step("auto", "Claude reviews the latest push", going=True)
    elif fixer and unanswered(cfg, pr):
        out["review"] = step("auto", f"The fixer answers {cfg.owner_name}'s comment")
    elif good:
        out["review"] = step("done", "Claude's review: looks good to merge")
    elif fixer and sum(ADDRESSED in body(c) for c in comments) < 2 and SELF_MARK not in body(summaries[-1]):
        rounds = sum(ADDRESSED in body(c) for c in comments)
        out["review"] = step("auto", f"The fixer addresses the review's findings (round {rounds + 1})")
    elif autofix(pr, summaries[-1]["createdAt"]):
        out["review"] = step("auto", "Its Claude session's Auto-fix addresses the review's findings", by="session")
    else:
        # A fix PR's findings reach the owner after the fixer's rounds on GitHub or, with no round there, straight
        # from its own review (SELF_MARK), weighed in its session before it pushed.
        why = (" (left after the fixer's own review)" if SELF_MARK in body(summaries[-1])
               else " (the fixer's rounds are done)")
        out["review"] = step("you", "Review findings to fix" + (left_by_autofix(pr) or (why if fixer else "")))

    if checks == "running":
        out["checks"] = step("auto", "Checks running", going=True)
    elif checks == "failing":
        if fixer and checks_for_fixer(pr):
            out["checks"] = step("auto", "The fixer fixes the failing checks")
        elif autofix(pr, checks_since(pr)):
            out["checks"] = step("auto", "Its Claude session's Auto-fix fixes the failing checks", by="session")
        else:
            out["checks"] = step("you", "Failing checks" + (left_by_autofix(pr)
                                                            or (": the fixer couldn't fix them" if fixer else "")))
    else:
        out["checks"] = step("done", "Checks passed")

    # The risk check runs after each review (the Review workflow's, or the local review's), on every reviewed PR: its
    # rating counts once it comes after the latest review, which is of the latest push. Only the fixer's PRs act on
    # it (merge_state reads the same comment); on the owner's own a high or sensitive-area one is still theirs to read.
    risks = [c for c in comments if RISK in body(c) and from_review(cfg.owner, c)]
    rated = reviewed_head and bool(risks) and when(risks[-1]["createdAt"]) >= when(summaries[-1]["createdAt"])
    low = rated and re.search(re.escape(RISK) + r"\s*low\b", body(risks[-1])) is not None
    sensitive = rated and re.search(re.escape(RISK) + r"\s*sensitive\b", body(risks[-1])) is not None
    rating = "Sensitive area" if sensitive else "High risk"
    if pr.get("isDraft") or not reviewed_head:
        out["risk"] = step("todo", "Rated after its review")
    elif not rated:
        # Rated, but GitHub couldn't be reached to post it.
        left = unfinished(cfg, pr.get("headRefOid") or "")
        out["risk"] = (step("auto", "Claude rates its risk", going=True) if not left
                       else step("auto", "bugflow posts its risk rating at its next check")
                       if left["tries"] < FINISH_TRIES
                       else step("you", "Couldn't post its risk rating: comment /review on the PR"))
    elif low:
        out["risk"] = step("done", "Low risk")
    else:
        # Not merged while it conflicts with main: once main is merged in, that push is reviewed and rated again.
        out["risk"] = step("you", f"{rating}: read why on the PR" + (", then merge it yourself"
                                                                     if fixer and not conflicting else ""))

    summary = summaries[-1] if summaries else None
    wait = thumbs_wait(labels, summary, body(pr))
    thumbs = fixer and approved(cfg, pr, pr.get("reactions") or ())
    if not fixer:
        # The owner's own: shown before and after too, or its review's status fails (review.yml).
        if NO_SCREENSHOTS not in labels and (not reviewed_head or not (screen_said(summary) or wait == "screenshots")):
            out["screenshots"] = step("skip", "Your own PR")
        elif wait != "screenshots":
            out["screenshots"] = step("done", "Shown before and after")
        elif summary and autofix(pr, summary["createdAt"]):
            out["screenshots"] = step("auto", "Its Claude session adds before/after screenshots", by="session")
        else:
            out["screenshots"] = step("you", f"{SHOTS_BLOCKED}. Add them to its description, then comment /review")
    elif thumbs and wait is not None:
        out["screenshots"] = step("done", f"{cfg.owner_name} gave it a 👍")
    elif NO_SCREENSHOTS in labels or shots_wait(cfg, pr, True) == "owner":
        out["screenshots"] = step("you", f"{SHOTS_BLOCKED}. Reply on the PR with how, or 👍 to go without")
    elif not reviewed_head and SCREENSHOTS not in labels:
        out["screenshots"] = step("todo", "Once it's reviewed")
    elif wait is None or (wait == "findings" and not (good and low)):
        out["screenshots"] = step("skip", "Nothing on screen")
    elif wait == "screenshots":
        # The fixer's in its go at them, or with the findings it's addressing; not with findings left to the owner, nor
        # while Claude reviews a push (`going`).
        addressing = out["review"]["state"] == "auto" and not out["review"].get("going")
        out["screenshots"] = (step("auto", "The fixer adds before/after screenshots")
                              if shots_wait(cfg, pr, True) == "fixer" or addressing
                              else step("todo", "Once its review looks good"))
    elif good and checks == "" and low and "hold" not in labels and pr.get("mergeable") != "CONFLICTING":
        out["screenshots"] = step("you", "👍 to merge: check its screenshots" if wait == "screen"
                                  else "👍 to merge: its review followed a change to its description" if wait == "again"
                                  else "👍 to merge: its review looks good but lists findings" if wait == "findings"
                                  else "👍 to merge: the review didn't say whether it changes the screen")
    else:
        out["screenshots"] = step("todo", "On " + cfg.owner_name + "'s 👍, once it's reviewed and checked")

    if pr.get("mergeable") == "CONFLICTING":
        if not stuck:
            out["merge"] = step("auto", "The fixer merges main in")
        elif autofix(pr, conflicts_since()):
            out["merge"] = step("auto", "Its Claude session's Auto-fix merges main in", by="session")
        else:
            # bugflow merges main only into the fixer's PRs: the owner's own are theirs, with shipit in its session.
            out["merge"] = step("you", CONFLICTS + (left_by_autofix(pr) or ("" if fixer else SHIPIT)))
    elif not good or checks != "" or pr.get("isDraft"):
        out["merge"] = step("todo", "Once it's reviewed and its checks pass")
    elif wait == "screenshots" and out["screenshots"]["state"] in ("you", "auto"):
        out["merge"] = step("todo", "Once it shows before/after screenshots")
    elif not fixer:
        out["merge"] = step("you", "Ready: merge it")
    elif "hold" in labels:
        out["merge"] = step("you", "On hold (hold): merge it yourself")
    elif rated and out["risk"]["state"] == "you":
        out["merge"] = step("you", f"{rating}: merge it yourself")
    elif not low:
        out["merge"] = step("todo", "Once it's rated low risk")
    elif out["screenshots"]["state"] in ("done", "skip"):
        out["merge"] = step("auto", "bugflow merges it at its next check")
    else:
        out["merge"] = step("todo", f"On {cfg.owner_name}'s 👍")

    who = worked_on(out)
    if who:
        for key, found in out.items():
            if found["state"] == "you":
                out[key] = step("todo", (f"{rating}: " if key == "risk" and rated else "") + f"Waits for {who} to finish with the PR")
    return out


def worked_on(steps):
    """Who still has work to do on an open PR with `steps` (pr_steps'), "the fixer" or "its Claude session", or None:
    the review's findings or the owner's comment, failing checks, conflicts with main, or (the fixer) missing
    screenshots. Nothing on the PR waits on the owner until they're done, since a push is reviewed and rated again. Not
    a session that has left findings or failing checks (stalled_findings): it isn't counted on for the rest."""
    # A step `going` is a review or the checks running, not work on the PR; merge is also "auto" when bugflow is about
    # to merge it, but then nothing waits on the owner.
    left = [s for s in (steps["review"], steps["checks"], steps["merge"]) if s["state"] == "auto" and not s.get("going")]
    shots = steps["screenshots"]
    if any(s.get("by") != "session" for s in left) or (shots["state"] == "auto" and shots.get("by") != "session"):
        return "the fixer"
    if left and "you" not in (steps["review"]["state"], steps["checks"]["state"]):
        return "its Claude session"
    return None


def issue_steps(cfg, issue, group, pr, closing=None, tried=(), held=None):
    """Every step of an open bug report in `group` (issue_groups'), with `pr` its open fix PR, if it has one,
    `closing` the issues of the close-out going (closing_out), if one is, `tried` those a close-out beside the
    run's sessions left (closeout_tried), and `held` what it waits for to land first (status_held's)."""
    labels = labels_of(issue)
    broken = BROKEN in labels
    has_pr = "pr-open" in labels
    out = {}
    if broken:
        out["triage"] = step("skip", "Filed by the app updates: main doesn't build")
    elif group == "triage":
        out["triage"] = step("auto", "Triage reads it", going=True)
    elif group == "device":
        out["triage"] = step("auto", "Triage plans again once the fixer pulls the device data")
    elif group == "answer":
        out["triage"] = step("you", "Triage has questions for you: answer them in a comment")
    else:
        out["triage"] = step("done", "Triaged" + (f": a {size(labels)} fix" if "recommend-fix" in labels else ""))
    device = device_step(cfg, issue, group)
    if device:
        out["device"] = device

    back = [c for c in issue.get("comments") or [] if MARK in body(c) and by_owner(cfg.owner, c)]
    back = next((why for mark, why in BACK_TO_OWNER if back and mark in body(back[-1])), None)
    if broken:
        out["approve"] = step("skip", "Filed approved")
    elif "approved" in labels or has_pr:
        out["approve"] = step("done", "Approved")
    elif pending_approval(cfg, issue):
        out["approve"] = step("auto", "Approved: the fixer labels it at its next check")
    elif group == "approve":
        out["approve"] = step("you", back or "Approve the plan: 👍 or /approve")
    elif group == "close":
        out["approve"] = step("you", back or "Triage says close it: close it, or 👍 to fix it")
    else:
        out["approve"] = step("todo", "Once the plan is ready")

    if has_pr:
        out["fix"] = step("done", f"PR #{pr['number']}" if pr else "PR opened")
    elif "fixing" in labels:
        out["fix"] = step("auto", "The fixer is working on it", going=True)
    elif group == "waits" and held["gone"]:
        out["fix"] = step("you", f"Waits for {', '.join(held['gone'])}, closed without the fixer's fix: tell "
                                 "triage on this one whether it still waits")
    elif group == "waits":
        waits = held["waits"]
        out["fix"] = step("auto", f"Waits for {', '.join(waits)} to land first: the fixer starts it once "
                                  + ("that's" if len(waits) == 1 else "they're") + " merged")
    elif group == "fixer":
        out["fix"] = step("auto", f"The fixer starts it at its next check (a {size(labels)} fix)")
    else:
        out["fix"] = step("todo", "Once it's approved")

    if pr:
        out.update(pr_steps(cfg, pr, issue["number"]))
    elif has_pr:
        # Its PR isn't open: merged or closed since, and the fixer's close-out sees to the issue, beside any run.
        out.update({key: step("done") for key in ("review", "checks", "risk", "screenshots")})
        if closing is not None and closing_key(issue) in closing:
            out["merge"] = step("auto", "The fixer is closing out the issue: checking main", going=True)
        elif closing_key(issue) in tried:
            out["merge"] = step("auto", "Its PR is merged or closed: a check failed beside another session, so the "
                                        "fixer's next run closes out the issue first, with nothing beside it")
        elif closing is None:
            out["merge"] = step("auto", "Its PR is merged or closed: the fixer closes out the issue at its next check")
        else:
            out["merge"] = step("auto", "Its PR is merged or closed: the fixer closes out the issue once the close-out "
                                        "going now ends")
    else:
        out.update({key: step("todo") for key in ("review", "checks", "risk", "screenshots", "merge")})
    return out


def device_step(cfg, issue, group):
    """An open report's device data step, or None for one triage never asked it for: under way while it's labeled
    needs-device (going while a device data job holds its claim), else as the fixer's latest "📱 Device data" comment
    left it. One not reached waits on the owner while triage has questions or a verdict for them (until the report is
    approved): they can wake the device and retry, or go on without the data. Not while triage reads it again: there's
    nothing to go on with yet."""
    if NEEDS_DEVICE in labels_of(issue):
        going = claim_live(os.path.join(state_dir(cfg), "claims", closing_key(issue)))
        return step("auto", "The fixer pulls the data from the device triage named", going=going)
    said = device_said(cfg, issue)
    if said == DEVICE_DATA:
        return step("done", "Pulled from the device: triage plans from it")
    if said == DEVICE_NOT_REACHED:
        if group == "answer":
            return step("you", "Not reached: wake the device and add needs-device again, or answer triage's questions")
        if group in ("approve", "close"):
            return step("you", "Not reached: wake the device and add needs-device again, or go on without it")
        return step("skip", "Not reached")
    return None


def device_said(cfg, issue):
    """The heading of the fixer's latest device data comment on `issue` (DEVICE_DATA or DEVICE_NOT_REACHED), or None."""
    for c in reversed(issue.get("comments") or []):
        if MARK in body(c) and by_owner(cfg.owner, c):
            for heading in (DEVICE_NOT_REACHED, DEVICE_DATA):
                if heading in body(c):
                    return heading
    return None


def closing_key(issue):
    """How the close-out's claim names an issue (bin/bugflow's side_jobs): <source>-<number>."""
    return f"{'code' if issue.get('source') == 'code' else 'bugs'}-{issue['number']}"


def closing_out(cfg):
    """The issues of the close-out going in the repo (bin/bugflow's claims/closeout, while its process is: its
    `issues`, closing_key's each), or None when none is going."""
    claim = os.path.join(state_dir(cfg), "claims", "closeout")
    if not claim_live(claim):
        return None
    try:
        with open(os.path.join(claim, "issues"), errors="replace") as f:
            return {line.strip() for line in f if line.strip()}
    except OSError:
        return set()


def closeout_tried(cfg):
    """The issues a close-out beside the run's sessions had and left (bin/bugflow's closeout.tried: closing_key's
    each), which the next run closes out under its lock."""
    try:
        with open(os.path.join(state_dir(cfg), "closeout.tried"), errors="replace") as f:
            return {line.strip() for line in f if line.strip()}
    except OSError:
        return set()


def cloud_cost(comments):
    """What the Claude runs in GitHub Actions that posted among `comments` (gh's) cost, by step: {step: {cost, runs}}
    (CLOUD_COST), and `secs`, how long those of them with a time took (CLOUD_TIME), when any has one; None without
    any."""
    ours = [body(c) for c in comments or [] if author(c) == TRIAGE_BOT]
    times = {}
    for text in ours:
        for step, secs, run in CLOUD_TIME.findall(text):
            times.setdefault((step, run), int(secs))
    seen, out = set(), {}
    for text in ours:
        for step, cost, run in CLOUD_COST.findall(text):
            if (step, run) not in seen:
                seen.add((step, run))
                part = out.setdefault(step, {"cost": 0.0, "runs": 0})
                part["cost"], part["runs"] = round(part["cost"] + float(cost), 4), part["runs"] + 1
                if (step, run) in times:
                    part["secs"] = part.get("secs", 0) + times[(step, run)]
    return out or None


def plus(*costs):
    """cloud_cost's figures (or None) added up, by step; None without any."""
    out = {}
    for cost in costs:
        for step, part in (cost or {}).items():
            mine = out.setdefault(step, {"cost": 0.0, "runs": 0})
            mine["cost"], mine["runs"] = round(mine["cost"] + part["cost"], 4), mine["runs"] + part["runs"]
            if "secs" in part:
                mine["secs"] = mine.get("secs", 0) + part["secs"]
    return out or None


def issue_cloud(issue):
    """What an issue's own comments say its runs in the cloud cost (its triage's: cloud_cost). A closed issue the
    cache keeps (closed_entry) has it as `cloud` already, as the cache keeps only some of its comments."""
    return issue["cloud"] if "cloud" in issue else cloud_cost(issue.get("comments"))


def fixed_comment(cfg, issue):
    """The fixer's "✅ Fixed" comment on a closed issue, or None."""
    for c in reversed(issue.get("comments") or []):
        if FIXED in body(c) and MARK in body(c) and by_owner(cfg.owner, c):
            return c
    return None


def closed_at_merge(issue, merged_at):
    """Whether GitHub closed `issue` (gh's number,stateReason,closedAt) at its PR's merge (`merged_at`), from a closing
    keyword in the PR: closed as completed within CLOSED_AT_MERGE after it (GitHub closes it a second or so after,
    never before). One the owner closed by hand later, or before the merge, isn't."""
    if not (issue.get("stateReason") == "COMPLETED" and issue.get("closedAt") and merged_at):
        return False
    return timedelta(0) <= when(issue["closedAt"]) - when(merged_at) <= CLOSED_AT_MERGE


def said_since_closed(cfg, issue):
    """Whether the fixer has commented on a closed issue (gh's comments,closedAt) since it closed: a close-out of an
    issue GitHub closed at the merge, which posts its "✅ Fixed", or a "Merged, but not closing" and leaves it closed."""
    closed = issue.get("closedAt")
    return bool(closed) and any(MARK in body(c) and by_owner(cfg.owner, c) and when(c["createdAt"]) > when(closed)
                                for c in issue.get("comments") or [])


def fixed_pr(cfg, issue):
    """The number of the PR a closed issue's "✅ Fixed" comment says fixed it; without one (GitHub closed it at the
    merge, from a closing keyword in the PR, before any close-out), the PR its latest "Fix ready" comment names, unless
    it was closed as anything but completed (the owner's call: not a fix to follow) or the fixer has commented since it
    closed (with no "✅ Fixed", that's a "Merged, but not closing": a fix its close-out turned down); or None."""
    c = fixed_comment(cfg, issue)
    if not c:
        if issue.get("stateReason") != "COMPLETED" or said_since_closed(cfg, issue):
            return None
        number = fix_pr(cfg, issue)
        return int(number) if number else None
    found = re.search(rf"github\.com/{re.escape(cfg.code_repo)}/pull/(\d+)", body(c))
    return int(found.group(1)) if found else None


def fixed_commit(cfg, issue):
    """A closed issue's fix: {commit, merged_at}, the commit GitHub merged its PR as (fetch_status's `fixMerge`, for
    the PR fixed_pr names), else the one the fixer's "✅ Fixed" comment's marker names (the fixer writes it, and has
    been known to get all but the short SHA wrong); None without either."""
    c = fixed_comment(cfg, issue)
    if not c and fixed_pr(cfg, issue) is None:
        return None
    found = c and FIX_MARKER.search(body(c))
    try:
        marker = json.loads(found.group(1)) if found else {}
    except ValueError:
        marker = {}
    merge = issue.get("fixMerge") or {}
    commit = merge.get("commit") or marker.get("commit", "")
    if re.fullmatch(r"[0-9a-f]{7,40}", str(commit)):
        return {"commit": commit, "merged_at": merge.get("mergedAt") or marker.get("mergedAt")}
    return None


def items(cfg, issues, prs, fixed, group_of, fix_prs, merged=(), cloud=None, held=None):
    """The menubar's list: each open bug report, each fixed one still waiting for the devices, each open PR that
    isn't a fix, and each of `merged` (merged_prs: the other PRs merged lately, for an app whose updates are on
    and for bugflow's own repo, which the menubar keeps listed until the devices, or the bugflow running here, have
    them), newest first, with its steps (in STEPS order: device data only where triage asked for it, PR_STEPS for a
    PR), a caption, and what its runs in the cloud cost (`cloud`: a bug report's triage, and its fix PR's review and
    risk check; a PR's review and risk check), from their comments, or for a PR that isn't open, `cloud`
    (status_finish's: PR number → its cloud_cost, as last seen open). `held`: the issues in the `waits` group, with
    what they wait for (status_held's)."""
    cloud, held = cloud or {}, held or {}

    def pr_cloud(number):
        pr = open_prs.get(number)
        return cloud_cost(pr["comments"]) if pr else cloud.get(str(number))

    open_prs = {pr["number"]: pr for pr in prs}
    pr_of = fix_pr_of(cfg, issues, prs)
    pr_link = f"https://github.com/{cfg.code_repo}/pull/"
    out = []
    closing, tried = closing_out(cfg), closeout_tried(cfg)
    # The fixes the fixer will make together (fix_groups, as find_work has them, a source at a time): each of a
    # group's issues names its first, the job's, in `fix_group` (the menubar puts them in one box). None alone.
    lead_of = {}
    for source in {issue.get("source") for issue in issues}:
        waiting = [i for i in issues if i.get("source") == source and group_of[issue_ref(cfg, i)] == "fixer"]
        ref_of = {i["number"]: issue_ref(cfg, i) for i in waiting}
        for group in fix_groups(waiting):
            if len(group) > 1:
                lead_of.update((ref_of[n], ref_of[group[0]]) for n in group)
    for issue in issues:
        ref = issue_ref(cfg, issue)
        number = pr_of.get(ref)
        steps = issue_steps(cfg, issue, group_of[ref], open_prs.get(number), closing, tried, held.get(ref))
        listed = [dict(steps[key], key=key) for key in STEPS if key in steps]
        out.append({"kind": "issue", "number": issue["number"], "ref": ref, "title": issue.get("title", ""),
                    "url": issue.get("url", ""), "created": issue.get("createdAt"), "pr": number,
                    "pr_url": pr_link + str(number) if number else None, "fix_group": lead_of.get(ref),
                    "steps": listed, "fixed": None,
                    "caption": caption(listed, open_prs.get(number, {}).get("mergeable") == "CONFLICTING"),
                    "cloud": plus(issue_cloud(issue), pr_cloud(number) if number else None)})
    for issue in fixed:
        fix = fixed_commit(cfg, issue)
        if not fix:
            continue
        said = device_said(cfg, issue)
        listed = [dict(step("skip", "Not reached") if key == "device" and said == DEVICE_NOT_REACHED else step("done"),
                       key=key) for key in STEPS if key != "device" or said]
        out.append({"kind": "issue", "number": issue["number"], "ref": issue_ref(cfg, issue),
                    "title": issue.get("title", ""), "url": issue.get("url", ""), "created": issue.get("createdAt"),
                    "pr": None, "pr_url": None, "steps": listed, "caption": "Fixed", "fixed": fix,
                    "cloud": plus(issue_cloud(issue), cloud.get(str(fixed_pr(cfg, issue))))})
    for pr in prs:
        if pr["number"] in fix_prs:
            continue
        steps = pr_steps(cfg, pr, None)
        listed = [dict(steps[key], key=key) for key in PR_STEPS]
        out.append({"kind": "pr", "number": pr["number"], "ref": f"#{pr['number']}", "title": pr.get("title", ""),
                    "url": pr.get("url", ""), "created": pr.get("createdAt"), "pr": pr["number"],
                    "pr_url": pr.get("url", ""), "steps": listed, "fixed": None,
                    "caption": caption(listed, pr.get("mergeable") == "CONFLICTING"),
                    "cloud": cloud_cost(pr["comments"])})
    for pr in merged:
        listed = [dict(step("skip", "Your own PR") if key == "screenshots" else step("done"), key=key)
                  for key in PR_STEPS]
        out.append({"kind": "pr", "number": pr["number"], "ref": f"#{pr['number']}", "title": pr.get("title", ""),
                    "url": pr.get("url", ""), "created": pr.get("createdAt"), "pr": pr["number"],
                    "pr_url": pr.get("url", ""), "steps": listed, "caption": "Merged",
                    "fixed": {"commit": pr["mergeCommit"]["oid"], "merged_at": pr.get("mergedAt")},
                    "cloud": cloud.get(str(pr["number"]))})
    return sorted(out, key=lambda item: item["created"] or "", reverse=True)


def primary(cfg):
    """`cfg` for the bug repository's source (the status is every source's, but its bug repository is that one)."""
    return cfg if cfg.source == "bugs" else Config(cfg.checkout, cfg.values, cfg.notes, "bugs")


def status_held(cfg, waiting, issues, pr_of, open_prs, closed=()):
    """The issues of `waiting` (approved, for the fixer) that wait for another to land first (held_back, as find_work
    holds them), by issue_ref: each with the refs of those it waits for, and of those the ones closed without the
    fixer's fix (`gone`). As find_work's lands_first: an open one of `issues` has landed once it has a fix PR
    (`pr_of`) that isn't in `open_prs` any more, and one that isn't open only when `closed` (fetch_status's closed
    issues) has it with the fixer's "✅ Fixed". Any other is held, as the runner holds it: closed otherwise, or not
    one the status lists (no bug label, or closed before the closed list goes back, which the runner lets go at its
    next check). One GitHub closed at its PR's merge (`fixMerge`) that the fixer hasn't said anything on since
    (said_since_closed, as find_work picks its close-out) waits for that close-out, and isn't `gone`; once it has (a
    "Merged, but not closing"), it is."""
    held = {}
    for source in {issue.get("source") for issue in waiting}:
        mine = {i["number"]: i for i in issues if i.get("source") == source}
        gone = {i["number"]: i for i in closed if i.get("source") == source}
        ref_of = {n: issue_ref(cfg, i) for n, i in mine.items()}

        def ref(n):
            return ref_of.get(n) or issue_ref(cfg, {"number": n, "source": source})

        def landed(n):
            if n in mine:
                number = pr_of.get(ref_of[n])
                return "pr-open" in labels_of(mine[n]) and bool(number) and number not in open_prs
            return n in gone and bool(fixed_comment(cfg, gone[n]))

        for n, after in held_back([i for i in waiting if i.get("source") == source], landed).items():
            pending = {m for m, i in gone.items() if i.get("fixMerge") and not said_since_closed(cfg, i)}
            held[ref_of[n]] = {"waits": [ref(m) for m in after], "gone": [ref(m) for m in after
                                                                          if m in gone and m not in pending]}
    return held


def status_data(cfg, issues, prs, fixed=(), merged=(), cloud=None):
    """The status as data (`status --json`): `issues` from gh issue list (number,title,url,labels,comments,
    createdAt; a code repo issue tagged `source` "code", as fetch_status does), `prs` from gh pr view
    (number,title,url,isDraft,mergeable,commits,comments,labels,statusCheckRollup,headRefOid,headRefName,createdAt),
    `fixed` the issues closed lately (fetch_status), `merged` the other PRs merged lately (merged_prs) and `cloud` what
    the PRs that aren't open cost in the cloud (status_finish's), for `items`."""
    cfg = primary(cfg)
    groups, fix_prs = issue_groups(cfg, issues)
    fix_prs.update(opening_fix_prs(cfg, issues, prs))
    pr_of = fix_pr_of(cfg, issues, prs)
    held = status_held(cfg, [i for i in issues if issue_ref(cfg, i) in groups["fixer"]], issues, pr_of,
                       {pr["number"] for pr in prs}, fixed)
    groups["waits"] = [ref for ref in groups["fixer"] if ref in held]
    groups["fixer"] = [ref for ref in groups["fixer"] if ref not in held]
    group_of = {ref: key for key, refs in groups.items() for ref in refs}

    def described(table):
        return [{"key": key, "label": label.format(who=cfg.owner_name), "owner": owner} for key, label, owner in table]

    out_prs = []
    for pr in sorted(prs, key=lambda p: p["number"]):
        key, note = pr_state(cfg, pr, fix_prs)
        issue = fix_prs.get(pr["number"])
        out_prs.append({"number": pr["number"], "title": pr.get("title", ""), "url": pr.get("url", ""),
                        "group": key, "note": note, "issue": issue and issue["number"]})
    out_issues = []
    for i in sorted(issues, key=lambda i: (i.get("source") == "code", i["number"])):
        ref = issue_ref(cfg, i)
        out_issues.append({"number": i["number"], "title": i.get("title", ""), "url": i.get("url", ""),
                           "group": group_of[ref], "pr": pr_of.get(ref),
                           "size": size(labels_of(i)) if group_of[ref] == "fixer" else None,
                           # How the status names it (issue_ref): #N, or <code repo's name>#N for a code repo issue.
                           "ref": ref})
    return {
        "app": cfg.app, "checkout": cfg.checkout, "code_repo": cfg.code_repo, "bugs_repo": cfg.bugs_repo,
        "bug_label": cfg.bug_label, "owner_name": cfg.owner_name, "code_issues": code_issues_label(cfg),
        "issue_groups": described(ISSUE_GROUPS), "pr_groups": described(PR_GROUPS),
        "issues": out_issues,
        "prs": out_prs,
        "items": items(cfg, issues, prs, fixed, group_of, fix_prs, merged, cloud, held),
    }


def status_lines(cfg, issues, prs, fixed=()):
    """The status report, from the same `issues` and `prs` as status_data."""
    cfg = primary(cfg)
    data = status_data(cfg, issues, prs, fixed)

    def lines(groups, items, name):
        for group in groups:
            names = [name(item) for item in items if item["group"] == group["key"]]
            if names:
                yield f"- {group['label']}: {len(names)} ({', '.join(names)})"

    where = cfg.bugs_repo + (f", label {cfg.bug_label}" if cfg.bug_label else "")
    if "code" in cfg.sources:
        label = code_issues_label(cfg)
        where += f"; and {cfg.code_repo}'s own issues" + (f", label {label}" if label else "")
    out = [f"**Bug reports: {len(issues)} open** ({where})"]
    out += lines(data["issue_groups"], data["issues"],
                 lambda i: i["ref"] + (f" {i['size']}" if i["size"] else "")
                 + (f" (PR #{i['pr']})" if i["pr"] else ""))
    out += ["", f"**Pull requests: {len(prs)} open** ({cfg.code_repo})"]
    out += lines(data["pr_groups"], data["prs"], lambda p: f"#{p['number']}" + (f" {p['note']}" if p["note"] else ""))
    return out


def code_issues_label(cfg):
    """With code_issues: the label that makes a code repo issue a bug report ("" for every issue); else None."""
    if "code" not in cfg.sources:
        return None
    return (applied_code_issues(cfg.values) or {}).get("label") or ""


def code_report_label(cfg):
    """The label that makes one of the code repo's issues a bug report: code_issues' label, or bug_label when the
    reports are the code repo's own issues; "" when every issue there is one, and None when none is (a bug
    repository of its own, without code_issues)."""
    label = code_issues_label(cfg)
    if label is not None:
        return label
    if (cfg.values.get("bugs_repo") or cfg.code_repo) == cfg.code_repo:
        return cfg.values.get("bug_label") or ""
    return None


# What fetch_status asks GraphQL for: each node's fields, which status_gh turns into gh's --json shapes. Nested lists
# are the last NESTED (the latest comments, commits); an item with more comments than that is read again with gh
# (status_gh).
NESTED = 100
COMMENTS = f"comments(last: {NESTED}) {{totalCount nodes {{author {{login}} body createdAt}}}}"
LABELS = f"labels(first: {NESTED}) {{nodes {{name}}}}"
ISSUE_FIELDS = f"number title url createdAt {LABELS} {COMMENTS}"
# A PR's, in parts asked for at once and put together by number: GitHub works out one query's fields one after the
# other, and a PR's comments (long reviews), checks and mergeable take it the longest.
PR_PARTS = (f"number title url isDraft createdAt headRefOid headRefName {LABELS} "
            f"commits(last: {NESTED}) {{nodes {{commit {{committedDate}}}}}} "
            f"reactions(last: {NESTED}, content: THUMBS_UP) {{nodes {{content createdAt user {{login}}}}}}",
            f"number body {COMMENTS}",
            "number mergeable head: commits(last: 1) {nodes {commit {statusCheckRollup {contexts(first: 100) {nodes {"
            "__typename ... on CheckRun {name status conclusion startedAt completedAt checkSuite {workflowRun {workflow {name}}}} "
            "... on StatusContext {context state createdAt}}}}}}}")
# The closed issues, for the fixes the devices may not have yet (fetch_status): the CLOSED_MOST newest of a source,
# kept in a cache with their "✅ Fixed" comments, and read whole every CLOSED_FULL_EVERY; in between, only the issues
# updated since the last read (and CLOSED_OVERLAP before it, for a clock that's off). Its open ones are kept there too.
CLOSED_FIELDS = "number title url createdAt updatedAt closedAt stateReason"
CLOSED_MOST = 100
CLOSED_FULL_EVERY = timedelta(hours=1)
CLOSED_OVERLAP = timedelta(minutes=5)
# Page sizes. GraphQL's rate limit charges a list by its page size times the lists in each of its nodes (comments,
# labels…), so a list with them asks for fewer at a time: few repos have more open than that, and more is a page more.
PAGE = 100   # GraphQL's most per page: a search's, which has no lists in its nodes
ISSUE_PAGE = 50
PR_PAGE = 25
NEWEST = "{field: CREATED_AT, direction: DESC}"   # as gh lists them, so a list cut short drops the oldest


GITHUB_ERRORS = (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError)   # what a read of GitHub raises


def gql(fields, missing_ok=False):
    """`fields` (GraphQL, the root's) asked of GitHub with gh: the data. Any error fails it, but with `missing_ok`
    one that only says a node isn't there (NOT_FOUND: an issue or PR number there's no such one of), whose node is
    then null. Never another kind: GitHub can answer a big query with some nodes null for a timeout or an outage, and
    a caller would take those for missing (and cache it)."""
    try:
        answer = gh("api", "graphql", "-f", "query={" + fields + "}")
    except GraphQLErrors as failed:
        answer = failed.answer
    errors = (answer.get("errors") if isinstance(answer, dict) else None) or []
    missing = missing_ok and all(isinstance(e, dict) and e.get("type") == "NOT_FOUND" for e in errors)
    if not isinstance(answer, dict) or not isinstance(answer.get("data"), dict) or (errors and not missing):
        said = "; ".join(str(e.get("message") if isinstance(e, dict) else e) for e in errors) or "no data"
        raise RuntimeError(f"gh api graphql: {said[:200]}")
    return answer["data"]


GITHUB_GRAPHQL = "https://api.github.com/graphql"   # gql_curl sends gh's token here, and only here


def gql_many(queries):
    """Each of `queries` (gql's fields) asked of GitHub at once: its data, or the error that stopped it. First all
    together over one HTTP/2 connection with curl (gql_curl: a gh per query pays for its own process and TLS
    handshake, a good part of the menubar's refresh), then with gh, each on its own thread, whichever curl didn't
    get (gh asks again when the network blips). With GraphQL's limit used up (rate_wait), neither asks: each is gh's
    RateLimited."""
    answers = gql_curl(queries) if len(queries) > 1 and not rate_wait("graphql") else [None] * len(queries)

    def one(query, answer):
        if answer is not None:
            return answer
        try:
            return gql(query)
        except GITHUB_ERRORS as error:
            return error

    return in_parallel(lambda query=query, answer=answer: one(query, answer) for query, answer in zip(queries, answers))


@functools.lru_cache(maxsize=None)
def gh_token():
    """gh's token for github.com, for gql_curl ("" without one), asked once: status_json asks for it alongside the
    repos' configs, so it isn't waited for after them. github.com's even when gh is set to another host (GH_HOST), as
    it's sent only there."""
    try:
        token = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return token if re.fullmatch(r"[\w.-]+", token) else ""


CURL = "/usr/bin/curl"   # macOS's own: never another found first on PATH
CURL_ENV = ("PATH", "HOME", "TMPDIR")   # all of the environment gql_curl's curl gets


def gql_curl(queries):
    """gql_many's fast way: `queries` with curl, all at once over one connection, with gh's token (on curl's stdin,
    so no other process sees it): each one's data, or None where it didn't answer with data and no errors (gh asks
    again, and says why).

    The token can push to every repo gh can reach, so it goes nowhere but GITHUB_GRAPHQL's Authorization header, by
    curl's config on stdin: never in an argument (any process can read those), a file, the output or a message
    (curl's own stdout and stderr are dropped, never shown), and never with an option that would show it or send it
    elsewhere (`verbose`, `trace`, `include`, `location`: no redirect is followed; `proto` holds it to https). `-q`
    comes first so the owner's ~/.curlrc, whatever it sets (a trace, a proxy), is never read for it; `noproxy` and an
    environment of only CURL_ENV (no *_PROXY, SSLKEYLOGFILE, CURL_HOME) keep it from a proxy (gh answers where one is
    needed) and its TLS keys off disk.
    GqlCurlTests checks all of it."""
    token = gh_token()
    if not re.fullmatch(r"[\w.-]+", token or ""):   # here too, where it goes into the config: nothing that ends a line
        return [None] * len(queries)
    with tempfile.TemporaryDirectory() as directory:
        config = ["silent", "parallel", "parallel-max = 50"]
        for i, query in enumerate(queries):
            with open(os.path.join(directory, f"{i}.query"), "w") as f:
                json.dump({"query": "{" + query + "}"}, f)
            config += ["next"] * (i > 0) + [
                "http2", 'proto = "=https"', 'noproxy = "*"', "max-time = 50", f'url = "{GITHUB_GRAPHQL}"',
                f'header = "Authorization: bearer {token}"', 'header = "Content-Type: application/json"',
                f'data-binary = "@{os.path.join(directory, f"{i}.query")}"',
                f'output = "{os.path.join(directory, f"{i}.answer")}"']
        try:
            subprocess.run([CURL, "-q", "--config", "-"], input="\n".join(config) + "\n", capture_output=True, text=True,
                           timeout=60, env={k: v for k, v in os.environ.items() if k in CURL_ENV})
        except (OSError, subprocess.TimeoutExpired):
            return [None] * len(queries)
        answers = []
        for i in range(len(queries)):
            try:
                with open(os.path.join(directory, f"{i}.answer")) as f:
                    answer = json.load(f)
            except (OSError, ValueError):
                answer = None
            ok = isinstance(answer, dict) and isinstance(answer.get("data"), dict) and not answer.get("errors")
            answers.append(answer["data"] if ok else None)
        return answers


def list_fields(repo, connection, nodes, after=None):
    """gql's fields for a page of a GraphQL list (gql_list's arguments), from the cursor `after`."""
    conn = (connection.replace("{after}", f", after: {json.dumps(after)}" if after else "")
            + f" {{pageInfo {{hasNextPage endCursor}} nodes {{{nodes}}}}}")
    if repo is None:
        return f"list: {conn}"
    owner, name = repo.split("/", 1)
    return f"repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{list: {conn}}}"


def gql_list(repo, connection, nodes, most, first=None):
    """Up to `most` nodes of a GraphQL list, a page a query: `connection` a field of `repo` (owner/name), or of the
    root when None (search), with its arguments, `{after}` among them for the cursor. `first`: the first page's data
    when it's been asked for already (gql_many's: an error is raised)."""
    out, after, data = [], None, first
    while True:
        if isinstance(data, Exception):
            raise data
        data = data if data is not None else gql(list_fields(repo, connection, nodes, after))
        if repo is None:
            found = data["list"]
        elif data.get("repository") is None:
            raise RuntimeError(f"GitHub has no repository {repo}")
        else:
            found = data["repository"]["list"]
        out += [node for node in found["nodes"] if node]
        if not found["pageInfo"]["hasNextPage"] or len(out) >= most:
            return out[:most]
        after, data = found["pageInfo"]["endCursor"], None


def in_parallel(calls):
    """Each of `calls` (no-argument functions) at once, each on its own thread: their results, in order. The first
    to fail fails it, once they've all ended."""
    calls = list(calls)
    if len(calls) <= 1:
        return [call() for call in calls]
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(lambda call: call(), calls))


def status_gh(node, repo, pr=False):
    """A GraphQL issue or PR (ISSUE_FIELDS, PR_PARTS together) as gh issue list's or gh pr view's --json gives it,
    with a fixer PR's 👍 reactions as REST's (user, content, created_at). One with more comments than NESTED is read
    again with gh, for all of them."""
    out = {key: node.get(key) for key in ("number", "title", "url", "createdAt")}
    out["labels"] = [{"name": label["name"]} for label in node["labels"]["nodes"]]
    comments = node["comments"]
    if comments["totalCount"] > len(comments["nodes"]):
        out["comments"] = gh("pr" if pr else "issue", "view", str(node["number"]), "--repo", repo,
                             "--json", "comments")["comments"]
    else:
        out["comments"] = comments["nodes"]
    if not pr:
        return out
    out.update({key: node.get(key) for key in ("body", "isDraft", "mergeable", "headRefOid", "headRefName")})
    out["commits"] = [{"committedDate": c["commit"]["committedDate"]} for c in node["commits"]["nodes"]]
    head = node["head"]["nodes"]
    rollup = head and head[0]["commit"]["statusCheckRollup"]
    checks = []
    for check in (rollup or {}).get("contexts", {}).get("nodes") or []:
        if check.get("__typename") == "StatusContext":
            checks.append({"__typename": "StatusContext", "context": check.get("context"),
                           "state": check.get("state"), "startedAt": check.get("createdAt")})
        else:
            run = ((check.get("checkSuite") or {}).get("workflowRun") or {}).get("workflow") or {}
            checks.append({"__typename": "CheckRun", "name": check.get("name"), "status": check.get("status"),
                           "conclusion": check.get("conclusion"), "startedAt": check.get("startedAt"),
                           "completedAt": check.get("completedAt"), "workflowName": run.get("name", "")})
    out["statusCheckRollup"] = checks
    if "fixer" in {label["name"] for label in out["labels"]}:
        out["reactions"] = [{"content": "+1", "user": r.get("user"), "created_at": r.get("createdAt")}
                            for r in node["reactions"]["nodes"]]
    return out


def read_cache(path):
    try:
        with open(path) as f:
            found = json.load(f)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def write_cache(path, data):
    """Written whole or not at all (a temp file renamed), so two reads at once can't leave half of one."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp = f"{path}.{os.getpid()}.{threading.get_ident()}"
        with open(temp, "w") as f:
            json.dump(data, f)
        os.replace(temp, path)
    except OSError:
        pass


def closed_entry(cfg, repo, node, comments):
    """A closed issue as the cache keeps it: its fields, and of its comments (GraphQL's COMMENTS, or None) only those
    `items` reads: the "✅ Fixed" one; without it (GitHub closed it at the merge), the latest "Fix ready" and the
    fixer's since it closed (fixed_pr, said_since_closed); and what its runs in the cloud cost (cloud_cost), as
    `cloud`. More comments than NESTED: all of them read again with gh."""
    comments = comments or {"totalCount": 0, "nodes": []}
    if comments["totalCount"] > len(comments["nodes"]):
        comments = {"nodes": gh("issue", "view", str(node["number"]), "--repo", repo, "--json", "comments")["comments"]}
    nodes = comments["nodes"]
    mine = fixed_comment(cfg, {"comments": nodes})
    if mine:
        kept = [mine]
    else:
        ready = [c for c in nodes if FIX_READY in body(c) and by_owner(cfg.owner, c)][-1:]
        closed = node.get("closedAt")
        kept = ready + [c for c in nodes if c not in ready and closed and MARK in body(c) and by_owner(cfg.owner, c)
                        and when(c["createdAt"]) > when(closed)]
    return dict({key: node.get(key) for key in ("number", "title", "url", "createdAt", "updatedAt", "closedAt",
                                                "stateReason")}, comments=kept, cloud=cloud_cost(nodes))


def recent(prior, now):
    """Whether a source's closed issues' cache entry (closed_issues') was read whole less than CLOSED_FULL_EVERY
    ago; False for no entry, or one that isn't what closed_issues writes."""
    try:
        return (isinstance(prior.get("issues"), dict) and bool(when(prior["read"]))
                and now - when(prior["full"]) < CLOSED_FULL_EVERY)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def closed_read(repo, label, since, prior, now):
    """What fetch_status asks for a source's closed issues (gql_list's arguments): with `prior` (its cache entry) less
    than CLOSED_FULL_EVERY old, only the repo's issues updated since the last read (and CLOSED_OVERLAP before it),
    open or closed, with their labels and comments (which keep its open issues up to date too: open_issues); else a search for those closed since `since`, the CLOSED_MOST
    newest, without comments (closed_issues reads those of the ones that changed)."""
    if recent(prior, now):
        after = (when(prior["read"]) - CLOSED_OVERLAP).strftime("%Y-%m-%dT%H:%M:%SZ")
        return (repo, f"issues(first: {ISSUE_PAGE}, filterBy: {{since: {json.dumps(after)}}}, "
                      f"orderBy: {{field: UPDATED_AT, direction: DESC}}{{after}})",
                f"{CLOSED_FIELDS} state {LABELS} {COMMENTS}", 1000)
    search = (f"repo:{repo} is:issue is:closed closed:>={since} sort:created-desc"
              + (f" label:{json.dumps(label)}" if label else ""))
    return (None, f"search(type: ISSUE, first: {PAGE}, query: {json.dumps(search)}{{after}})",
            "... on Issue {" + CLOSED_FIELDS + "}", CLOSED_MOST)


def closed_issues(cfg, repo, label, since, prior, found, now):
    """A source's closed issues' cache entry, from `prior` (its entry, or None) and `found`, what closed_read's list
    gave: {full, read (when the last whole search and the last read started), issues (number → closed_entry))}."""
    old = (prior or {}).get("issues") or {}
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    if recent(prior, now):
        issues = dict(old)
        for node in found:
            names = {label["name"] for label in node["labels"]["nodes"]}
            if node["state"] == "CLOSED" and (not label or label in names):
                issues[str(node["number"])] = closed_entry(cfg, repo, node, node["comments"])
            else:
                issues.pop(str(node["number"]), None)
        full = prior["full"]
    else:
        # Changed since, or kept before the cache had a close's reason (and the comments fixed_pr falls back on).
        stale = {node["number"] for node in found if (old.get(str(node["number"])) or {}).get("updatedAt")
                 != node["updatedAt"] or "stateReason" not in (old.get(str(node["number"])) or {})}
        comments = by_number(repo, "issue", stale, COMMENTS)
        issues = {str(node["number"]): closed_entry(cfg, repo, node, (comments[node["number"]] or {}).get("comments"))
                  if node["number"] in stale else dict(old[str(node["number"])], **node) for node in found}
        full = stamp
    issues = {n: issue for n, issue in issues.items() if (issue.get("closedAt") or "")[:10] >= since}
    return {"full": full, "read": stamp, "issues": issues}


def open_kept(prior, now):
    """Whether a source's open issues can come from its cache entry (`prior`) and what was updated since
    (closed_read's list), rather than a list of their own."""
    return recent(prior, now) and isinstance(prior.get("open"), dict)


def open_issues(repo, label, prior, updated):
    """A source's open issues (number → status_gh's), from `prior`'s and the `updated` ones (closed_read's list). One
    deleted or moved to another repo isn't among those, so it stays till they're next listed (status_plan)."""
    issues = dict(prior["open"])
    for node in updated:
        names = {name["name"] for name in node["labels"]["nodes"]}
        if node["state"] == "OPEN" and (not label or label in names):
            issues[str(node["number"])] = status_gh(node, repo)
        else:
            issues.pop(str(node["number"]), None)
    return issues


def by_number(repo, field, numbers, fields):
    """`field` (issue, pullRequest) number N of `repo` for each of `numbers`, in one query: number → the node, or
    None where there's no such one (gql's missing_ok: any other error raises, so nothing is cached from it)."""
    if not numbers:
        return {}
    owner, name = repo.split("/", 1)
    asks = " ".join(f"n{n}: {field}(number: {n}) {{{fields}}}" for n in sorted(numbers))
    found = gql(f"repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{{asks}}}", missing_ok=True)
    found = found.get("repository") or {}
    return {n: found.get(f"n{n}") for n in numbers}


def fetch_status(cfg, now=None, cache=None):
    """(issues, prs, fixed) for status_data and status_lines: the open bug reports of every source (cfg.sources),
    each a code repo issue tagged `source` "code", whatever source `cfg` is for; `fixed` the bug reports closed in the
    last FIXED_DAYS (each source's CLOSED_MOST newest), for the fixes the devices may not have yet, each with
    `fixMerge` ({commit, mergedAt}) when the PR its "✅ Fixed" comment names was merged in that time. A fix PR gets its
    `reactions` too: a 👍 on it counts (approved), as the runner's merge counts it.
    The menubar's refresh waits on this, so it's GraphQL, shaped as gh's --json (status_gh), with every list's first
    page asked at once (gql_many); and with `cache`, a file, the closed issues are kept there, and read whole only
    every CLOSED_FULL_EVERY (closed_read), the open ones kept up to date from the same read and listed only as often
    (open_issues), and the merged PRs the closed name too, which don't change. status_json asks
    for every repo's at once: status_plan, then status_finish."""
    plan = status_plan(cfg, now, cache)
    return status_finish(cfg, plan, gql_many([list_fields(*part[:3]) for part in plan["lists"]]))


OPEN_MOST = 200   # how many of a source's open issues are listed, the newest


def status_plan(cfg, now=None, cache=None, fresh=False):
    """What fetch_status asks for: its lists (gql_list's arguments), and what status_finish needs to make sense of
    them. `fresh`: the open issues are listed even when the cache could give them."""
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=FIXED_DAYS)).strftime("%Y-%m-%d")
    saved = read_cache(cache) if cache else {}
    lists, sources = [], []
    for source in cfg.sources:
        repo = cfg.code_repo if source == "code" else cfg.values.get("bugs_repo") or cfg.code_repo
        label = code_issues_label(cfg) if source == "code" else cfg.values.get("bug_label")
        key = f"{repo} {label or ''}"   # what a source's closed issues are: another key is read whole
        prior = (saved.get("closed") or {}).get(key) if cache else None
        listed = fresh or not open_kept(prior, now)
        sources.append((source, repo, label, key, prior, listed))
        lists.append(closed_read(repo, label, since, prior, now))
        if listed:
            only = f", labels: [{json.dumps(label)}]" if label else ""
            lists.append((repo, f"issues(states: OPEN, first: {ISSUE_PAGE}{only}, orderBy: {NEWEST}{{after}})",
                          ISSUE_FIELDS, OPEN_MOST))
    lists += [(cfg.code_repo, f"pullRequests(states: OPEN, first: {PR_PAGE}, orderBy: {NEWEST}{{after}})", part, 200)
              for part in PR_PARTS]
    return {"now": now, "since": since, "cache": cache, "saved": saved, "sources": sources, "lists": lists}


def status_finish(cfg, plan, firsts):
    """fetch_status's (issues, prs, fixed), from a status_plan and its lists' first pages (gql_many's)."""
    now, since, cache, saved = plan["now"], plan["since"], plan["cache"], plan["saved"]
    found = [gql_list(*part, first=first) for part, first in zip(plan["lists"], firsts)]

    issues, fixed, closed = [], [], {}
    pages = iter(found)
    for source, repo, label, key, prior, listed in plan["sources"]:
        updated = next(pages)   # what closed_read asked for
        opened = ({str(node["number"]): status_gh(node, repo) for node in next(pages)} if listed
                  else open_issues(repo, label, prior, updated))
        issues += [dict(issue, source=source) for issue in
                   sorted(opened.values(), key=lambda issue: issue["createdAt"] or "", reverse=True)[:OPEN_MOST]]
        closed[key] = dict(closed_issues(cfg, repo, label, since, prior, updated, now), open=opened)
        newest = sorted(closed[key]["issues"].values(), key=lambda issue: issue["createdAt"] or "", reverse=True)
        fixed += [dict({k: v for k, v in issue.items() if k != "updatedAt"}, source=source)
                  for issue in newest[:CLOSED_MOST]]
    # A PR in every part (one opened or closed between them isn't), its parts as one node.
    parts = [{node["number"]: node for node in nodes} for nodes in found[-len(PR_PARTS):]]
    prs = [status_gh(dict(pair for part in parts for pair in part[n].items()), cfg.code_repo, pr=True)
           for n in sorted(set.intersection(*(set(part) for part in parts)))]

    merges = dict(saved.get("merged") or {}) if cache else {}
    if not all(recent(prior, now) for *_, prior, _ in plan["sources"]):
        # With the closed issues read whole, a PR that wasn't merged or wasn't there is asked about again too: once an
        # hour, in case GitHub's answer was wrong for a while.
        merges = {n: merge for n, merge in merges.items() if merge}
    wanted = {fixed_pr(cfg, issue) for issue in fixed} - {None}
    unknown = {n for n in wanted if str(n) not in merges}
    # Kept once it's settled: merged, or (till the next whole read) closed without, or no such PR ({}); one still
    # open is asked about again.
    for n, pr in by_number(cfg.code_repo, "pullRequest", unknown, "state mergedAt mergeCommit {oid}").items():
        if pr and pr.get("state") == "MERGED" and (pr.get("mergeCommit") or {}).get("oid"):
            merges[str(n)] = {"commit": pr["mergeCommit"]["oid"], "mergedAt": pr.get("mergedAt")}
        elif not pr or pr.get("state") == "CLOSED":
            merges[str(n)] = {}
    for issue in fixed:
        merge = merges.get(str(fixed_pr(cfg, issue)))
        # Without a "✅ Fixed" comment, only a fix GitHub closed at the merge: not one the owner closed by hand.
        if (merge and (merge.get("mergedAt") or "")[:10] >= since
                and (fixed_comment(cfg, issue) or closed_at_merge(issue, merge.get("mergedAt")))):
            issue["fixMerge"] = dict(merge)
    # What each open PR's runs in the cloud cost (its comments' markers), kept for FIXED_DAYS after it was last seen
    # open: a merged one's comments aren't read, and its fix or itself stays listed that long (plan["cloud"], for
    # status_data).
    seen = dict(saved.get("cloud") or {}) if cache else {}
    for pr in prs:
        cost = cloud_cost(pr["comments"])
        if cost:
            seen[str(pr["number"])] = {"seen": now.strftime("%Y-%m-%d"), "cloud": cost}
    seen = {n: entry for n, entry in seen.items() if isinstance(entry, dict) and str(entry.get("seen")) >= since}
    plan["cloud"] = {n: entry.get("cloud") for n, entry in seen.items()}
    if cache:
        write_cache(cache, {"closed": closed, "merged": {str(n): merges[str(n)] for n in wanted if str(n) in merges},
                            "cloud": seen})
    return issues, prs, fixed


def status(cfg):
    issues, prs, fixed = fetch_status(cfg)
    return status_lines(cfg, issues, with_autofix(cfg, prs, autofix_sessions()), fixed)


# ----------------------------------------------------------------------------------------------- bugflow, running here
#
# bugflow's own repo gets a column of its own in the menubar, as an app's devices do: whether the bugflow running on
# this Mac has each change. That's the checkout launchd's fixer job runs (its bin/bugflow, read afresh each run, and
# the menubar app's build, both brought up to date by `bugflow update`, which launchd's runs start by themselves:
# update_state), at its HEAD. Its merged changes stay listed
# until it has them: the fixes, as any repo's, and every other merged PR too, the owner's or a bot's (merged_prs), as an
# app's devices do theirs.

RUNNER_PLIST = os.path.expanduser("~/Library/LaunchAgents/bugflow.runner.plist")


def running_checkout():
    """The bugflow checkout launchd's fixer job runs (its plist's bin/bugflow, read as bin/bugflow's
    installed_bugflow reads it: the plist's comment has `--` in it, which plistlib's XML parser refuses), else this
    one."""
    try:
        with open(RUNNER_PLIST) as f:
            found = re.search(r"<string>(.*/bin/bugflow)</string>", f.read())
    except (OSError, UnicodeDecodeError):
        found = None
    return os.path.dirname(os.path.dirname(found.group(1))) if found else os.path.dirname(HERE)


def origin_repo(directory):
    """`directory`'s origin as owner/name, lowercased, or None."""
    url = subprocess.run(["git", "-C", directory, "remote", "get-url", "origin"], capture_output=True, text=True)
    found = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url.stdout.strip()) if url.returncode == 0 else None
    return found.group(1).lower() if found else None


def running_state(checkout, commits):
    """The bugflow running in `checkout`: {checkout, commit (its HEAD), contains (which of `commits` HEAD has: one
    it hasn't fetched isn't in it)}, or None when its HEAD can't be read. HEAD's history read once (a git per commit
    was most of the menubar's refresh), a short SHA (a fix's marker can give one) matched by its start."""
    head = subprocess.run(["git", "-C", checkout, "rev-parse", "HEAD"], capture_output=True, text=True)
    if head.returncode != 0:
        return None
    history = subprocess.run(["git", "-C", checkout, "rev-list", "HEAD"], capture_output=True, text=True)
    known = set(history.stdout.split()) if history.returncode == 0 else set()
    has = [c for c in sorted(set(commits))
           if c in known or (len(c) < 40 and any(sha.startswith(c) for sha in known))]
    return {"checkout": checkout, "commit": head.stdout.strip(), "contains": has}


def update_going(home):
    """Whether a `bugflow update` holds its lock: a link to "<pid>@<its start time>" (bin/bugflow's update_id). One a
    killed update left doesn't count, though its pid may be another process's by now: that one started later."""
    try:
        holder = os.readlink(os.path.join(home, "update.lock"))
    except OSError:
        return False
    pid, _, start = holder.partition("@")
    if not pid.isdigit():
        return False
    found = subprocess.run(["ps", "-o", "lstart=", "-p", pid], capture_output=True, text=True)
    return bool(start) and " ".join(found.stdout.split()) == start


def update_state(checkout, repo, home):
    """Where bugflow's own update (bin/bugflow's self_update) stands, for a `checkout` behind `repo`'s main:
    "updating" (one is going), "off" (not launchd's checkout, or not on main: only `bugflow update` brings it up to
    date), "paused" (with the fixer), "waiting" (for main's tests), "passed" (the next run starts it), "tests" (they
    failed) or "failed" (the update to main's commit did, and isn't tried again). One REST call, for the newest of
    main's test runs; when GitHub doesn't say, "waiting"."""
    if update_going(home):
        return "updating"
    branch = subprocess.run(["git", "-C", checkout, "branch", "--show-current"], capture_output=True, text=True)
    if not os.path.exists(RUNNER_PLIST) or running_checkout() != checkout or branch.stdout.strip() != "main":
        return "off"
    if os.path.exists(os.path.join(home, "fixer.paused")):
        return "paused"
    try:
        runs = gh("api", f"repos/{repo}/actions/workflows/test.yml/runs?branch=main&event=push&per_page=1")
        run = runs["workflow_runs"][0]
        commit, ended, conclusion = run["head_sha"], run["status"] == "completed", run["conclusion"]
    except (*GITHUB_ERRORS, LookupError, TypeError):
        return "waiting"
    # A run for a commit that's here already: the newer commit's hasn't been made yet.
    if running_state(checkout, [commit])["contains"]:
        return "waiting"
    try:
        with open(os.path.join(home, "updated")) as f:
            tried = f.read().strip()
    except OSError:
        tried = None
    if tried == commit:
        return "failed"
    if not ended:
        return "waiting"
    return "passed" if conclusion == "success" else "tests"


MERGED_FIELDS = f"... on PullRequest {{number title url createdAt mergedAt mergeCommit {{oid}} {LABELS}}}"


def merged_read(cfg, now=None):
    """The PRs merged into the code repo in the last FIXED_DAYS, the 100 newest, as a list for status_json's batch
    (gql_list's arguments), for merged_prs."""
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=FIXED_DAYS)).strftime("%Y-%m-%d")
    search = f"repo:{cfg.code_repo} is:pr is:merged merged:>={since} sort:created-desc"
    return (None, f"search(type: ISSUE, first: {PAGE}, query: {json.dumps(search)}{{after}})", MERGED_FIELDS, 100)


def merged_prs(nodes):
    """Of merged_read's PRs, those that aren't the fixer's (a fix is listed as its issue), each with its
    mergeCommit, as gh pr list's --json gives them (number,title,url,labels,createdAt,mergedAt,mergeCommit)."""
    prs = [dict({key: node.get(key) for key in ("number", "title", "url", "createdAt", "mergedAt", "mergeCommit")},
                labels=[{"name": label["name"]} for label in node["labels"]["nodes"]]) for node in nodes]
    return [pr for pr in prs if (pr.get("mergeCommit") or {}).get("oid")
            and "fixer" not in {label["name"] for label in pr["labels"]}]


LATELY_DAYS = 3   # how far back latest_merge_read looks: the menubar keeps a quiet repo 72 hours after a merge


def latest_merge_read(cfg, now=None):
    """The PRs merged into the code repo lately (LATELY_DAYS), a few last updated (GitHub's search can't sort by
    merge time; a merge updates its PR), as a list for status_json's batch, for latest_merge."""
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=LATELY_DAYS)).strftime("%Y-%m-%d")
    search = f"repo:{cfg.code_repo} is:pr is:merged merged:>={since} sort:updated-desc"
    return (None, f"search(type: ISSUE, first: 10, query: {json.dumps(search)}{{after}})",
            "... on PullRequest {mergedAt}", 10)


def latest_merge(nodes):
    """When the latest of latest_merge_read's PRs merged (GitHub's ISO time), or None with none lately."""
    return max((node["mergedAt"] for node in nodes if node.get("mergedAt")), default=None)


def registered_at(state_dir):
    """When the repo was registered (`bugflow register` touches its state directory's `registered`), else when its
    state directory was made (a repo registered before that), as an ISO time; None when neither is there."""
    for path, field in ((os.path.join(state_dir, "registered"), "st_mtime"), (state_dir, "st_birthtime")):
        try:
            when = getattr(os.stat(path), field, None)
        except OSError:
            continue
        if when is not None:
            return datetime.fromtimestamp(when, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def updates_on(state_dir):
    """Whether the app registered in `state_dir` (its app.json, apps.py's) has its updates on: main goes to its
    devices by itself (`to`), so every PR merged into it, the owner's as much as a fix, is on its way to them."""
    try:
        with open(os.path.join(state_dir, "app.json")) as f:
            return bool(json.load(f).get("to"))
    except (OSError, ValueError, AttributeError):
        return False


# The menubar's refreshes, but for its button's (status_json's `timed`), skip a repo nothing changed in: most of them,
# most of the time, and reading each costs several points of GraphQL's limit, which the fixer and every Claude session
# share. Each repo's last answer is also what the menu shows while that limit is used up.
QUIET_FOR = timedelta(minutes=15)   # how long a quiet repo goes without being read


def quiet_key(cfg, wanted):
    """What a status.quiet answer depends on besides GitHub: another config, or another version's fields, is read
    afresh. `wanted`: whether its merged PRs are asked for."""
    return repr((cfg.values, wanted, ISSUE_FIELDS, CLOSED_FIELDS, MERGED_FIELDS, PR_PARTS))


def quiet_file(home, cfg):
    """A repo's last answer: beside its status.cache."""
    return os.path.join(home, cfg.code_repo.replace("/", "--"), "status.quiet")


def quiet_status(saved, key, etags, now):
    """Whether a timed status can use a repo's last answer (`saved`, its status.quiet) instead of reading it: read less
    than QUIET_FOR ago, with no PR open (its checks, conflicts and 👍 reactions change without GitHub calling it
    updated), and with `etags` (its repos', probe's) the same now, at that read and at the read before it
    (`settled`: GitHub's search can lag behind a change, so the first read after one isn't relied on)."""
    try:
        age = now - when(saved["read"])
        return (saved["key"] == key and saved["settled"] and not saved["open_prs"] and all(etags.values())
                and saved["etags"] == etags and timedelta(0) <= age < QUIET_FOR)
    except (KeyError, TypeError, ValueError):
        return False


def current_etags(known):
    """The ETag of each repo's latest update now (probe), None where GitHub didn't say: `known` is each repo's last
    one, or None. Free for a repo that hasn't changed, like watch()'s, which keeps its own."""
    if not known or rate_wait("core"):
        return dict.fromkeys(known)

    def ask(repo):
        answer = probe(repo, known[repo])
        if not answer:
            return None
        return known[repo] if answer[0] == 304 else answer[1] if answer[0] == 200 else None

    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(known, pool.map(ask, known)))


def status_json(checkouts, home, timed=False):
    """Every checkout's status_data, plus its state directory under `home`; a repo that can't be read gets an
    `error` instead, so one bad repo doesn't hide the others. bugflow's own repo (the one the bugflow running here
    is a checkout of) also gets `running` (running_state), with `update` (update_state) while it lacks a change. It, and every repo whose app's updates are on
    (updates_on), gets its other merged PRs among its items, so each stays listed until it's everywhere it goes.
    Each also says when its latest PR merged lately (`last_merged`, latest_merge) and when it was registered
    (`registered`, registered_at), which keep a quiet repo in the menubar for a while. Every repo's lists are asked
    for at once (one gql_many), then each repo's is finished on its own thread (what
    more it asks for: a next page, a new fix's PR). `timed`: a repo nothing changed in gives its last answer from
    GitHub (quiet_status), with what's read on this Mac as it is now; without it, every repo is read, its open issues
    listed afresh (status_plan). A repo GraphQL's used-up limit keeps from being read gives its last answer too,
    however old, or an `error` with none; either way `limited_until` says when the limit resets (epoch seconds)."""
    def config(checkout):
        try:
            return load(checkout, source="bugs")   # every source's issues, whichever pass a caller is in
        except ConfigError as error:
            return error

    here = running_checkout()
    found = in_parallel([gh_token, lambda: origin_repo(here), autofix_sessions]
                        + [lambda checkout=checkout: config(checkout) for checkout in checkouts])
    own, sessions, configs = found[1], found[2], found[3:]
    entries, plans = [], []
    now = datetime.now(timezone.utc)
    quiet, known = {}, {}   # code repo → its status.quiet; repo → its ETag there
    for cfg in configs:
        if not isinstance(cfg, ConfigError):
            saved = quiet[cfg.code_repo] = read_cache(quiet_file(home, cfg))
            last = saved.get("etags") if isinstance(saved.get("etags"), dict) else {}
            for repo in (cfg.code_repo, cfg.bugs_repo):
                known[repo] = known.get(repo) or last.get(repo)
    etags = current_etags(known)   # asked before anything is read
    for checkout, cfg in zip(checkouts, configs):
        entry = {"checkout": os.path.abspath(checkout)}
        entries.append(entry)
        if isinstance(cfg, ConfigError):
            entry["error"] = str(cfg)
            continue
        entry.update(app=cfg.app, code_repo=cfg.code_repo, optimizes=cfg.optimize() is not None,
                     state_dir=os.path.join(home, cfg.code_repo.replace("/", "--")))
        plan = status_plan(cfg, cache=os.path.join(entry["state_dir"], "status.cache"), fresh=not timed)
        is_own = own is not None and cfg.code_repo.lower() == own
        wanted = is_own or updates_on(entry["state_dir"])
        saved = quiet[cfg.code_repo]
        mine = {repo: etags[repo] for repo in (cfg.code_repo, cfg.bugs_repo)}
        key = quiet_key(cfg, wanted)
        if timed and quiet_status(saved, key, mine, now):
            plan.update(lists=[], quiet=saved)
            plans.append((entry, cfg, plan, is_own, []))
            continue
        plan["last"] = saved if saved.get("key") == key else None
        plan["keep"] = {"key": key, "etags": mine, "read": now.strftime(ISO),
                        "settled": all(mine.values()) and saved.get("etags") == mine and saved.get("key") == key}
        plans.append((entry, cfg, plan, is_own, plan["lists"] + [latest_merge_read(cfg, plan["now"])]
                      + ([merged_read(cfg, plan["now"])] if wanted else [])))
    firsts = iter(gql_many([list_fields(*part[:3]) for _, _, _, _, lists in plans for part in lists]))
    jobs = [(entry, cfg, plan, is_own, lists, [next(firsts) for _ in lists])
            for entry, cfg, plan, is_own, lists in plans]

    def read(entry, cfg, plan, lists, pages):
        """(issues, prs, fixed, merged) from GitHub, and the entry's last_merged."""
        mine, keep = len(plan["lists"]), plan.get("keep")
        try:
            entry["last_merged"] = latest_merge(gql_list(*lists[mine], first=pages[mine]))
        except GITHUB_ERRORS:
            entry["last_merged"] = None   # only a hint for the menubar: the rest of the status stands without it
            keep = None
        merged = merged_prs(gql_list(*lists[mine + 1], first=pages[mine + 1])) if len(lists) > mine + 1 else []
        issues, prs, fixed = status_finish(cfg, plan, pages[:mine])
        if keep:
            write_cache(quiet_file(home, cfg), dict(
                keep, open_prs=len(prs), prs=prs, last_merged=entry["last_merged"], issues=issues, fixed=fixed, merged=merged,
                cloud=plan.get("cloud")))
        return issues, prs, fixed, merged

    def finish(entry, cfg, plan, is_own, lists, pages):
        try:
            saved = plan.get("quiet")
            if not saved:
                try:
                    issues, prs, fixed, merged = read(entry, cfg, plan, lists, pages)
                except RateLimited as error:
                    if error.resource == "graphql":
                        entry["limited_until"] = error.until
                        saved = plan["last"]
                    if not saved:
                        raise
            if saved:
                entry["last_merged"], plan["cloud"] = saved["last_merged"], saved["cloud"]
                issues, prs, fixed, merged = saved["issues"], saved["prs"], saved["fixed"], saved["merged"]
            entry.update(status_data(cfg, issues, with_autofix(cfg, prs, sessions), fixed, merged=merged,
                                     cloud=plan.get("cloud")))
            if is_own:
                commits = {i["fixed"]["commit"] for i in entry["items"] if i["fixed"]}
                entry["running"] = running_state(here, commits)
                if entry["running"] and commits - set(entry["running"]["contains"]):
                    entry["running"]["update"] = update_state(here, cfg.code_repo, home)
        except ConfigError as error:
            entry["error"] = str(error)
        except GITHUB_ERRORS as error:
            entry["error"] = f"can't read GitHub: {error}"
        entry["registered"] = registered_at(entry["state_dir"])
        entry["state_dir"] = entry.pop("state_dir")   # last, where it's always been

    in_parallel(lambda job=job: finish(*job) for job in jobs)
    return entries


# --------------------------------------------------------------------------------------------- a project's last month
#
# The menubar's figures beside each repo's name: the issues and PRs opened in the last STATS_DAYS and the Claude runs in
# GitHub Actions (the runs on this Mac are runs.log's, which the menubar reads itself). Kept in stats.cache in the
# repo's state directory, asked for at most every STATS_EVERY, and after the first time only for what was updated since:
# two REST lists a repository, whose limit the Claude sessions hardly spend.

STATS_DAYS = 30
STATS_EVERY = timedelta(minutes=10)
STATS_OVERLAP = timedelta(minutes=5)   # for a clock that's off
ISO = "%Y-%m-%dT%H:%M:%SZ"


def stats_read(repo, label, prior, now):
    """`repo`'s stats.cache entry, from `prior` (its entry, or None) and what was updated since: {read, items (number →
    {at, pr}: every issue and PR opened in the window), runs ("<step> <run>" → {at, cost, secs}: CLOUD_COST's)}. With
    `label` (a bug repository several apps may share), only that label's issues and their runs."""
    # A day more than the window, whose days are the Mac's, not UTC's.
    start = (now - timedelta(days=STATS_DAYS + 1)).strftime(ISO)
    prior = prior or {"read": start, "items": {}, "runs": {}}
    since = max(start, (when(prior["read"]) - STATS_OVERLAP).strftime(ISO))
    asked = f"since={since}&per_page=100"
    pages, comments = in_parallel([
        lambda: gh("api", f"repos/{repo}/issues?state=all&{asked}", "--paginate", "--slurp"),
        lambda: gh("api", f"repos/{repo}/issues/comments?{asked}", "--paginate", "--slurp")])
    items, runs, others = dict(prior["items"]), dict(prior["runs"]), set()
    for item in (item for page in pages or [] for item in page):
        number = str(item["number"])
        if label and label not in {found["name"] for found in item.get("labels") or []}:
            others.add(number)
            items.pop(number, None)
        else:
            items[number] = {"at": item["created_at"], "pr": "pull_request" in item}
    for comment in (comment for page in comments or [] for comment in page):
        # A comment updates its issue, so another app's issue is among those just read.
        if (comment.get("issue_url") or "").rsplit("/", 1)[-1] in others:
            continue
        shaped = rest_comment(comment)
        if author(shaped) != TRIAGE_BOT:
            continue
        times = {(step, run): int(secs) for step, secs, run in CLOUD_TIME.findall(body(shaped))}
        for step, cost, run in CLOUD_COST.findall(body(shaped)):
            runs[f"{step} {run}"] = {"at": shaped["createdAt"], "cost": float(cost), "secs": times.get((step, run), 0)}
    return {"read": now.strftime(ISO), "items": {n: item for n, item in items.items() if item["at"] >= start},
            "runs": {key: run for key, run in runs.items() if run["at"] >= start}}


def project_stats(cfg, cache, now=None):
    """A repo's last month on GitHub, for the menubar: {issues, prs (when each was opened: the issues of the bug
    repository and the code repo's own), runs (its Claude runs in GitHub Actions: {at, cost, secs})}. From `cache` while
    that's less than STATS_EVERY old, or when GitHub can't be read; None when it can't and nothing is kept."""
    now = now or datetime.now(timezone.utc)
    # The bug repository's label says whose its issues are; the code repo's are all this project's.
    repos = {cfg.code_repo: None}
    if cfg.bugs_repo != cfg.code_repo:
        repos[cfg.bugs_repo] = cfg.bug_label
    key = [f"{repo} {label or ''}" for repo, label in repos.items()]
    saved = read_cache(cache)
    if saved.get("key") != key:   # none yet, or bugflow.json names other repos since
        saved = {}
    kept = saved.get("repos") or {}
    if not saved or not timedelta(0) <= now - when(saved["read"]) < STATS_EVERY:
        try:
            found = in_parallel(lambda repo=repo, label=label: stats_read(repo, label, kept.get(repo), now)
                                for repo, label in repos.items())
            kept = dict(zip(repos, found))
            write_cache(cache, {"key": key, "read": now.strftime(ISO), "repos": kept})
        except GITHUB_ERRORS:
            if not kept:
                return None
    return {"issues": sorted(i["at"] for repo in kept.values() for i in repo["items"].values() if not i["pr"]),
            "prs": sorted(i["at"] for i in kept[cfg.code_repo]["items"].values() if i["pr"]),
            "runs": sorted((run for repo in kept.values() for run in repo["runs"].values()), key=lambda run: run["at"])}


def stats_json(checkouts, home):
    """Every checkout's project_stats, by its path; one whose config or GitHub can't be read is left out."""
    def one(checkout):
        try:
            cfg = load(checkout, source="bugs")
        except ConfigError:
            return None
        return project_stats(cfg, os.path.join(home, cfg.code_repo.replace("/", "--"), "stats.cache"))

    found = in_parallel(lambda checkout=checkout: one(checkout) for checkout in checkouts)
    return {os.path.abspath(checkout): stats for checkout, stats in zip(checkouts, found) if stats}


# ------------------------------------------------------------------------------------------------------------ render

def render(cfg, template):
    """Fills in a template:
      {{key}} / {{a.b}}         a value from bugflow.json, `checkout` (the checkout's absolute path), `bugflow`
                                (this runner's bin/bugflow), `bugflow_repo` (bugflow's own repo, BUGFLOW_REPO) or
                                `worktree` (the fixer's worktree: WORKTREE when the runner renders, with
                                BUGFLOW_RUNNER=1, or the fixer slot's it names in BUGFLOW_WORKTREE;
                                CLOSEOUT_WORKTREE for its close-out, with BUGFLOW_RUNNER=closeout, else WORKTREE-hand,
                                for a session by hand) or `simulator` (the app's own, "bugflow-<app>", or the fixer
                                slot's the runner names in BUGFLOW_SIMULATOR, so fixes side by side never share one;
                                "bugflow-<app>-hand" for a session by hand, which the runner never shuts down)
      {{list:key}}              a list of commands, one "- `command`" line each, indented as the placeholder is
                                (alone on its line)
      {{section:Name}}          bugflow.md's `## Name` section (empty if it has none)
      {{#key}}…{{/key}}         kept when the value is true, {{^key}}…{{/key}} when it's false (blocks of
                                different keys can nest)
      <!-- template: … -->      dropped: a note for whoever reads the template itself
    `bugs_repo`, `same_repo` and `owner_name` are as they apply (Config.get). An unknown key is an error, so a typo
    in a template can't reach Claude as a blank."""
    def value(key):
        if key == "checkout":
            return cfg.checkout
        if key == "worktree":
            runner = os.environ.get("BUGFLOW_RUNNER")
            path = {"1": WORKTREE, "closeout": CLOSEOUT_WORKTREE}.get(runner, WORKTREE + "-hand")
            slot = os.environ.get("BUGFLOW_WORKTREE")
            if runner == "1" and slot and re.fullmatch(r"bugflow-fixer(-\d+)?", slot):
                path = os.path.join(os.path.dirname(WORKTREE), slot)
            return os.path.join(cfg.checkout, path)
        if key == "simulator":
            app = cfg.get("app")
            runner = os.environ.get("BUGFLOW_RUNNER")
            if not runner:
                return f"bugflow-{app}-hand"
            slot = os.environ.get("BUGFLOW_SIMULATOR") if runner == "1" else None
            return slot if slot and re.fullmatch(rf"bugflow-{re.escape(str(app))}(-\d+)?", slot) else f"bugflow-{app}"
        if key == "bugflow":
            return os.environ.get("BUGFLOW_BIN") or os.path.join(os.path.dirname(HERE), "bin", "bugflow")
        if key == "bugflow_repo":
            return BUGFLOW_REPO
        found = cfg.get(key)
        if found is None:
            raise ConfigError(f"the template names {{{{{key}}}}}, which {CONFIG} doesn't have")
        return found

    def block(match):
        kind, key, inner = match.group(1), match.group(2), match.group(3)
        on = bool(cfg.get(key))
        return inner if on == (kind == "#") else ""

    text = re.sub(r"<!-- template:.*?-->\n*", "", template, flags=re.S)
    # Until nothing changes, so a block can hold another key's block.
    while True:
        done = re.sub(r"\{\{([#^])([\w.]+)\}\}(.*?)\{\{/\2\}\}", block, text, flags=re.S)
        if done == text:
            break
        text = done
    text = re.sub(r"\{\{section:(\w+)\}\}", lambda m: cfg.notes.get(m.group(1), ""), text)
    def commands(match):
        indent, items = match.group(1), cfg.get(match.group(2)) or []
        return "\n".join(f"{indent}- {describe(c)}" for c in items) or f"{indent}- (none)"

    text = re.sub(r"^([ \t]*)\{\{list:([\w.]+)\}\}", commands, text, flags=re.M)
    return re.sub(r"\{\{([\w.]+)\}\}", lambda m: str(value(m.group(1))), text)


# ------------------------------------------------------------------------------------------------------------ verify

VERIFY_TIMEOUT = 45 * 60   # seconds: a command that runs longer is stopped (a hung build, a test waiting on nothing)


def changed_paths(directory, base="origin/main"):
    """The paths the change in `directory` touches against `base` (committed, staged, unstaged and new files; a moved
    file's old path as well as its new one), or None when there's no telling (no `base`, or git failed): then every
    `if` command runs."""
    def git(*args):
        out = subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True)
        return out.stdout if out.returncode == 0 else None

    fork = (git("merge-base", base, "HEAD") or "").strip()
    diff = git("diff", "--name-only", "--no-renames", fork) if fork else None
    new = git("ls-files", "--others", "--exclude-standard")
    if diff is None or new is None:
        return None
    return sorted(p for p in set(diff.splitlines()) | set(new.splitlines()) if p)


def verify(directory, out=None, timeout=VERIFY_TIMEOUT):
    """Runs the `verify` commands of origin/main's bugflow.json (never the working tree's: none on main is an error) in
    `directory` (a fix's worktree), as the fixer would one by one, but in one go: each command's output to a log of its
    own; the `parallel` ones started at once and run alongside the rest; an `if` one only when the change touches a path
    it matches; a string whose `# note` says when it applies left to the session, which can read the note. After a
    command fails, none after it starts (those already going finish). One line per command as it ends, then the end of
    each failing one's log. Never two at once in one directory: a second waits for the first, as they'd share a build
    folder. 0 when every command ran and passed, 1 when one failed or ran past `timeout` seconds, 2 when every command
    it ran passed but some were left to the session (so it can't pass for a full pass)."""
    import fcntl
    import signal
    import tempfile
    import threading

    out = out or sys.stdout
    directory = os.path.abspath(directory)

    def say(text):
        print(text, file=out, flush=True)

    def short(run):
        run = re.split(r"\s+#\s", run, maxsplit=1)[0].strip()
        return run if len(run) <= 110 else run[:107] + "…"

    # Main's, as everywhere else in bugflow: a fix can't change what checks it (drop a command, narrow an `if`). Only
    # main's: with none there, a branch's own config would be the one checking it.
    on_main = subprocess.run(["git", "-C", directory, "cat-file", "-e", f"origin/main:{CONFIG}"], capture_output=True)
    if on_main.returncode != 0:
        raise ConfigError(f"origin/main in {directory} has no {CONFIG}: verify only runs main's commands")
    cfg = load(directory)
    commands = cfg.values.get("verify") or []
    if not commands:
        say(f"{CONFIG} has no verify commands: nothing to run.")
        return 0
    changed = changed_paths(directory) if any(isinstance(c, dict) and c.get("if") for c in commands) else []

    gitdir = subprocess.run(["git", "-C", directory, "rev-parse", "--absolute-git-dir"], capture_output=True,
                            text=True).stdout.strip()
    lock = open(os.path.join(gitdir or tempfile.gettempdir(), "bugflow-verify.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        say("Another bugflow verify is running in this worktree (they'd share its build folder): waiting for it.")
        fcntl.flock(lock, fcntl.LOCK_EX)

    logs = tempfile.mkdtemp(prefix="bugflow-verify-")
    say(f"verify in {directory} (each command's output: {logs}/<n>.log)")
    entries = []
    for n, command in enumerate(commands, 1):
        entry = {"n": n, "parallel": False, "state": "waiting", "why": ""}
        if isinstance(command, str):
            entry["run"] = command
            if CONDITIONAL_NOTE.search(command):
                entry["state"], entry["why"] = "yours", "its note says when it applies: run it yourself where it does"
        else:
            entry["run"], entry["parallel"] = command["run"], bool(command.get("parallel"))
            pattern = command.get("if")
            # Skipped only when some change is known and none matches: with no telling, or none, it runs.
            if pattern and changed and not any(re.search(pattern, p) for p in changed):
                entry["state"], entry["why"] = "skipped", f"the change touches no path matching `{pattern}`"
        entries.append(entry)

    running = []

    def stop(entry):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(entry["proc"].pid, sig)
            except ProcessLookupError:
                return
            try:
                entry["proc"].wait(timeout=5)
                return
            except subprocess.TimeoutExpired:
                pass

    def interrupted(signum, _frame):
        for entry in running:
            stop(entry)
        say(f"verify: stopped (signal {signum}); logs in {logs}")
        sys.exit(130)

    def start(entry):
        entry["log"] = os.path.join(logs, f"{entry['n']}.log")
        with open(entry["log"], "w") as log:
            # A session of its own, so a timeout can stop the whole command (a build's compilers too).
            entry["proc"] = subprocess.Popen(["/bin/bash", "-c", entry["run"]], cwd=directory, stdin=subprocess.DEVNULL,
                                             stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        entry["began"], entry["state"] = time.monotonic(), "running"
        running.append(entry)

    def finish(entry, code):
        running.remove(entry)
        secs = time.monotonic() - entry["began"]
        if code == 0:
            entry["state"] = "ok"
        else:
            entry["state"] = "FAILED"
            entry["why"] = f"ran past {timeout // 60} minutes, stopped" if code is None else f"exit {code}"
        say(f"{entry['state']:<7}{secs:6.0f}s  {short(entry['run'])}" + (f"  ({entry['why']})" if entry["why"] else ""))

    def wait_for(entry=None):
        """Until `entry` ends (or, with none, every command going), ending the others as they do meanwhile."""
        while running:
            for going in list(running):
                code = going["proc"].poll()
                if code is None and time.monotonic() - going["began"] > timeout:
                    stop(going)
                    finish(going, None)
                elif code is not None:
                    finish(going, code)
            if entry is not None and entry["state"] != "running":
                return
            time.sleep(0.2)

    def run_all():
        for entry in entries:
            if entry["state"] != "waiting":
                continue
            # Any failure so far, a parallel command's included: nothing new starts.
            if any(e["state"] == "FAILED" for e in entries):
                entry["state"], entry["why"] = "not run", "an earlier command failed"
                continue
            start(entry)
            if not entry["parallel"]:
                wait_for(entry)
        wait_for()

    # Stopped (the session's tool gave up on it, say): the commands going stop too, rather than build on unseen.
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            previous[sig] = signal.signal(sig, interrupted)
    try:
        run_all()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        lock.close()

    for entry in entries:
        if entry["state"] in ("yours", "skipped", "not run"):
            say(f"{entry['state']:<14}  {short(entry['run'])}  ({entry['why']})")
    bad = [e for e in entries if e["state"] == "FAILED"]
    for entry in bad:
        with open(entry["log"], errors="replace") as log:
            tail = log.read().splitlines()[-40:]
        say(f"\n--- {short(entry['run'])}: the end of {entry['log']}")
        say("\n".join(tail))
    ran = [e for e in entries if e["state"] in ("ok", "FAILED")]
    yours = sum(e["state"] == "yours" for e in entries)
    skipped = sum(e["state"] == "skipped" for e in entries)
    # Every command not run is counted here, as the fixer's PR comments quote this line for the review to see.
    say(f"\nverify: {'FAILED' if bad else 'passed'} ({len(ran) - len(bad)} of {len(ran)} passed"
        f"{f'; {skipped} skipped' if skipped else ''}{f'; {yours} left to you' if yours else ''})")
    return 1 if bad else 2 if yours else 0


def strip_front_matter(text):
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + 5:]
    return text


# ---------------------------------------------------------------------------------------------------------- packages

# Swift packages are built at the versions Package.resolved pins, and with none, at the versions the build folder's
# workspace-state.json last checked out: either one keeps a checkout on the versions of its first build. Before a
# build the runner drops the pins of the owner's own packages (github.com/<owner>/…, the owner of the repo's origin)
# from each Package.resolved git doesn't track, and the package state of the builds it's for, so the build takes each
# of the owner's packages at the newest version its requirement allows (an app taking every BugFiler 1.x). Every
# other package keeps its pin: a third-party release reaches a build only when someone updates it in the repo. A
# Package.resolved git tracks is the repo's choice and stays whole, as do packages' own (in build folders).
PRUNE = {".git", ".claude", "node_modules", "Pods", "Carthage", "build", ".build", "DerivedData"}
XCODE_DERIVED = os.path.expanduser("~/Library/Developer/Xcode/DerivedData")


def repo_owner(directory):
    """The GitHub account of `directory`'s origin, else of its bugflow.json's code_repo, lowercased; or None."""
    url = subprocess.run(["git", "-C", directory, "remote", "get-url", "origin"], capture_output=True, text=True)
    found = re.search(r"github\.com[:/]([^/]+)/", url.stdout) if url.returncode == 0 else None
    if found:
        return found.group(1).lower()
    try:
        with open(os.path.join(directory, CONFIG)) as f:
            repo = json.load(f).get("code_repo") or ""
    except (OSError, ValueError, AttributeError):
        return None
    return repo.split("/")[0].lower() if "/" in repo else None


def owners_package(location, owner):
    found = re.search(r"github\.com[:/]([^/]+)/", location or "")
    return bool(found) and found.group(1).lower() == owner


def package_pins(directory):
    """[(Package.resolved, [the workspace-state.json files of the builds it's for])] for each Package.resolved in
    `directory` git doesn't track. A package's (<folder>/Package.resolved beside its Package.swift) is for its
    .build/; a project's or workspace's, for the build folders beside it (build/ and DerivedData/, as
    `-derivedDataPath` names them) and Xcode's own DerivedData folder for it. Nested repos and worktrees are left
    out."""
    import plistlib

    directory = os.path.abspath(directory)
    found = []
    for root, dirs, files in os.walk(directory):
        if root != directory and (".git" in dirs or ".git" in files):
            dirs[:] = []
            continue
        if "Package.resolved" in files:
            found.append(os.path.join(root, "Package.resolved"))
        dirs[:] = [d for d in dirs if d not in PRUNE]
    if not found:
        return []
    tracked = subprocess.run(["git", "-C", directory, "ls-files", "-z", "--",
                              *[os.path.relpath(p, directory) for p in found]], capture_output=True, text=True)
    if tracked.returncode != 0:
        return []   # no telling which the repo chose: none is touched
    chosen = {os.path.join(directory, p) for p in tracked.stdout.split("\0") if p}
    derived = {}
    try:
        names = os.listdir(XCODE_DERIVED)
    except OSError:
        names = []
    for name in names:
        try:
            with open(os.path.join(XCODE_DERIVED, name, "info.plist"), "rb") as f:
                workspace = plistlib.load(f).get("WorkspacePath")
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
        if workspace:
            derived.setdefault(os.path.realpath(workspace), []).append(os.path.join(XCODE_DERIVED, name))
    pins = []
    for resolved in sorted(set(found) - chosen):
        folder = os.path.dirname(resolved)
        project = re.match(r"(.*?\.(xcodeproj|xcworkspace))/", resolved)
        if project:
            beside = os.path.dirname(project.group(1))
            builds = [os.path.join(beside, d, "SourcePackages") for d in ("build", "DerivedData")]
            builds += [os.path.join(d, "SourcePackages") for d in derived.get(os.path.realpath(project.group(1)), [])]
        elif os.path.isfile(os.path.join(folder, "Package.swift")):
            builds = [os.path.join(folder, ".build")]
        else:
            builds = []
        states = [os.path.join(b, "workspace-state.json") for b in builds]
        pins.append((resolved, [s for s in states if os.path.isfile(s)]))
    return pins


def pinned_versions(paths):
    """{package: version, or a short revision} from the Package.resolved files in `paths`."""
    found = {}
    for path in paths:
        try:
            with open(path) as f:
                resolved = json.load(f)
        except (OSError, ValueError):
            continue
        for pin in resolved.get("pins") or resolved.get("object", {}).get("pins") or []:
            state = pin.get("state") or {}
            name = pin.get("identity") or pin.get("package") or "?"
            found[name] = state.get("version") or (state.get("revision") or "?")[:7]
    return found


def unpin_packages(directory, keep=None, owner=None):
    """Drops the pins of `owner`'s packages (the origin's owner by default) from `directory`'s untracked
    Package.resolved files, and the package state of the builds each is for (package_pins), so its next build takes
    each of them at the newest version its requirement allows and keeps the rest. What it changes goes into `keep`,
    a folder, first, so restore_packages can put it back (when that resolve fails, say). The paths changed: each
    rewritten Package.resolved, then the states it removed."""
    import shutil

    owner = (owner or repo_owner(directory) or "").lower()
    if not owner:
        return []
    changed = []

    def kept():
        return os.path.join(keep, str(len(changed)))

    for resolved, states in package_pins(directory):
        try:
            with open(resolved) as f:
                document = json.load(f)
        except (OSError, ValueError):
            continue
        holder = document if "pins" in document else document.get("object", {})
        pins = holder.get("pins") or []
        others = [p for p in pins if not owners_package(p.get("location") or p.get("repositoryURL"), owner)]
        if len(others) == len(pins):
            continue
        try:
            if keep:
                shutil.copy2(resolved, kept())
            changed.append(resolved)
            holder["pins"] = others
            with open(resolved, "w") as f:
                f.write(json.dumps(document, indent=2, separators=(",", " : ")) + "\n")
            for state in states:
                if keep:
                    shutil.move(state, kept())
                else:
                    os.remove(state)
                changed.append(state)
        except OSError:
            continue
    return changed


def restore_packages(changed, keep):
    """Puts back what unpin_packages(…, keep) changed, over anything a failed resolve wrote there."""
    import shutil

    for n, path in enumerate(changed):
        kept = os.path.join(keep, str(n))
        if os.path.exists(kept):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.move(kept, path)


# -------------------------------------------------------------------------------------------------- merged branches

SHOTS_BRANCH = "-screenshots"   # a fix branch's screenshots branch: <fix branch>-screenshots (the skill's step 5)


def git_lines(directory, *args):
    """A git command's output lines in `directory`; a RuntimeError when it fails."""
    out = subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise RuntimeError(f"git {args[0]}: {out.stderr.strip()[:200]}")
    return out.stdout.splitlines()


def branch_prs(cfg, branch):
    """The states (OPEN, MERGED or CLOSED) of the code repo's PRs whose head is `branch`, from REST (the sessions
    spend GraphQL)."""
    head = urllib.parse.quote(f"{cfg.code_repo.split('/')[0]}:{branch}", safe=":/")
    found = gh("api", f"repos/{cfg.code_repo}/pulls?state=all&per_page=100&head={head}")
    return {"MERGED" if pr.get("merged_at") else (pr.get("state") or "").upper() for pr in found or []}


def fix_branches(cfg):
    """This source's local fix branches (claude/<issue_prefix>-*, their -screenshots branches among them) that no
    worktree has out and whose every commit is on a remote: those the sweep may delete, as far as git can say."""
    checkout = cfg.checkout
    branches = git_lines(checkout, "for-each-ref", "--format=%(refname:short)",
                         f"refs/heads/claude/{cfg.issue_prefix}-*")
    if not branches:
        return []
    out = {line[len("branch refs/heads/"):] for line in git_lines(checkout, "worktree", "list", "--porcelain")
           if line.startswith("branch refs/heads/")}
    return [branch for branch in branches if branch not in out
            and not git_lines(checkout, "rev-list", "-n1", f"refs/heads/{branch}", "--not", "--remotes")]


def sweep_branches(cfg):
    """This source's local fix branches that merged or closed PRs left, to delete (sweep_delete), reading GitHub but
    changing nothing. The close-out deletes a fix's branch as it closes it, but git refuses while a worktree has it out
    (the fixer's, still on it after its session), and nothing came back for it. A branch goes only when all of these
    hold: it's the head of a MERGED or CLOSED PR and of no OPEN one; no worktree has it out; and every commit on it is
    on a remote (fix_branches). A <fix branch>-screenshots branch is judged by its fix branch's PRs, or, where that has
    none, by its own (a fix branch whose slug ends that way). Every other branch is left be: one in use, or with work
    that's only here. GitHub is asked only about those that pass the local checks."""
    states = {}

    def prs(branch):
        if branch not in states:
            states[branch] = branch_prs(cfg, branch)
        return states[branch]
    found = []
    for branch in fix_branches(cfg):
        judged = prs(branch[:-len(SHOTS_BRANCH)]) if branch.endswith(SHOTS_BRANCH) else set()
        judged = judged or prs(branch)
        if judged and judged <= {"MERGED", "CLOSED"}:
            found.append(branch)
    return found


def sweep_delete(cfg, branches):
    """Deletes those of `branches` (sweep_branches's) that fix_branches still has, and returns them: bin/bugflow runs it
    under the repo's git.lock, apart from the GitHub reads (which can take minutes when GitHub is slow, and would hold
    up the fixer's worktree reset meanwhile), so a branch taken out in a worktree since, or given a commit that's only
    here, stays. One git refuses stays too, and the rest still go."""
    still = set(fix_branches(cfg))
    return [branch for branch in branches if branch in still
            and subprocess.run(["git", "-C", cfg.checkout, "branch", "-D", branch], capture_output=True,
                               timeout=60).returncode == 0]


# ---------------------------------------------------------------------------------------------------------- optimize

def read_epoch(path):
    try:
        with open(path) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def write_epoch(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        f.write(f"{int(value)}\n")
    os.replace(path + ".tmp", path)


def merged_fixes(cfg, since):
    """How many of the fixer's PRs (label fixer) merged at or after `since` (epoch seconds), either source's."""
    stamp = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    prs = gh("pr", "list", "--repo", cfg.code_repo, "--state", "merged", "--label", "fixer",
             "--search", f"merged:>={stamp}", "--json", "number,mergedAt", "--limit", "500") or []
    start = datetime.fromtimestamp(since, timezone.utc)
    return sum(1 for pr in prs if pr.get("mergedAt") and when(pr["mergedAt"]) >= start)


def optimize_due(cfg, now=None):
    """Whether the optimizer is due: (since, fixes), the start of the stretch it looks at (its last go's start, in
    epoch seconds, from the state's optimize.last) and how many of the fixer's PRs merged since; else None. Before its
    first go, the stretch starts OPTIMIZE_FIRST_DAYS before the first check, kept in optimize.since so the fixes add up
    from there as they do after a go (a stretch that moved with each check would never reach min_fixes in a repo
    with fewer a week). Never before min_hours have passed since `since`; after that GitHub is asked at most every
    OPTIMIZE_ASK_EVERY (optimize.checked), since the runner checks every minute or two."""
    settings = cfg.optimize()
    if settings is None:
        return None
    now = int(datetime.now().timestamp() if now is None else now)
    state = state_dir(cfg)
    since = read_epoch(os.path.join(state, "optimize.last"))
    if since is None:
        anchor = os.path.join(state, "optimize.since")
        since = read_epoch(anchor)
        if since is None:
            since = now - OPTIMIZE_FIRST_DAYS * 86400
            write_epoch(anchor, since)
    if now - since < settings["min_hours"] * 3600:
        return None
    checked = os.path.join(state, "optimize.checked")
    asked = read_epoch(checked)
    if asked is not None and 0 <= now - asked < OPTIMIZE_ASK_EVERY:
        return None
    fixes = merged_fixes(cfg, since)
    write_epoch(checked, now)
    return (since, fixes) if fixes >= settings["min_fixes"] else None


def leaks(text):
    """Whether text holds a token or key: one SECRET matches, or the runner's own tokens appear in it."""
    if SECRET.search(text):
        return True
    return any(len(v) >= 20 and v in text for v in (os.environ.get(k, "") for k in ("CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN")))


def optimize_targets(cfg):
    """Where the optimizer files its findings, by the prefix of a proposal's file name: the repo's own code repo
    (issue-<n>.md, comment-<N>.md) for what that repo can change, and bugflow's (bugflow-issue-<n>.md,
    bugflow-comment-<N>.md) for what only bugflow can. With the inputs' list of what's been filed in each."""
    return [("", cfg.code_repo, "filed.json"), ("bugflow-", BUGFLOW_REPO, "filed-bugflow.json")]


def optimize_inputs(cfg, folder, since):
    """What the optimizer's session reads besides the repo and the streams, written into `folder` by the runner (the
    session has no Bash or GitHub): digest.md (digest), filed.json and filed-bugflow.json (the bugflow-optimize
    issues so far, open and closed, in the code repo and in bugflow's: optimize_targets) and fixes.json (the fixer's
    PRs merged since `since`, with the review summaries on each), and out/, for its proposals (optimize_post)."""
    os.makedirs(os.path.join(folder, "out"), exist_ok=True)
    with open(os.path.join(folder, "digest.md"), "w") as f:
        f.write(digest(cfg, since) + "\n")
    lists = {}
    for _, repo, name in optimize_targets(cfg):
        if repo not in lists:
            lists[repo] = gh("issue", "list", "--repo", repo, "--label", OPTIMIZE_LABEL, "--state", "all", "--limit",
                             "100", "--json", "number,title,state,stateReason,closedAt,body") or []
        with open(os.path.join(folder, name), "w") as f:
            json.dump(lists[repo], f, indent=1)
    stamp = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    prs = gh("pr", "list", "--repo", cfg.code_repo, "--state", "merged", "--label", "fixer", "--search",
             f"merged:>={stamp}", "--json", "number,title,mergedAt,labels,comments", "--limit", "200") or []
    fixes = [{"number": pr.get("number"), "title": pr.get("title"), "mergedAt": pr.get("mergedAt"),
              "labels": [label.get("name") for label in pr.get("labels") or []],
              "reviews": [body(c)[:3000] for c in pr.get("comments") or [] if is_summary(cfg.owner, c)]}
             for pr in prs]
    with open(os.path.join(folder, "fixes.json"), "w") as f:
        json.dump(fixes, f, indent=1)


def plain_title(title):
    """An issue's title less OPTIMIZE_TITLE, which ones filed before it lack and the session may copy."""
    title = (title or "").strip()
    prefix = OPTIMIZE_TITLE.strip()
    return title[len(prefix):].strip() if title.lower().startswith(prefix.lower()) else title


def proposal(path):
    """A proposal file's (title, body): its first line, less a leading #, and the rest."""
    with open(path, errors="replace") as f:
        lines = f.read().strip().splitlines()
    title = lines[0].lstrip("#").strip() if lines else ""
    return title, "\n".join(lines[1:]).strip()


def proposal_problem(title, text, names=()):
    """Why a proposal can't be posted, or None. `names`: what it mustn't name (the repo's, for one bound for bugflow's
    public repo from another repo: it mustn't have a #N either, which there would link to bugflow's own N)."""
    if not title or not text:
        return "it has no title or no body"
    if len(title) > 120:
        return "its title is over 120 characters"
    if leaks(title + "\n" + text):
        return "it looks like it holds a token or key"
    if LOCAL_PATH.search(title + "\n" + text):
        return "it names a path on this Mac"
    if EMAIL.search(title + "\n" + text):
        return "it holds an email address"
    for name in names:
        if re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", title + "\n" + text, re.I):
            return f"it names {name}, and it's for {BUGFLOW_REPO}"
    if names and re.search(r"(?<![\w/&])#\d+\b", title + "\n" + text):
        return f"it has a #N, which in {BUGFLOW_REPO} would link to its own issue N"
    return None


# Names too ordinary to refuse a proposal for (a repo or app called these would refuse nearly every one): its repos
# in full are refused still.
GENERIC_NAMES = {"app", "apps", "api", "backend", "bug", "bugs", "client", "code", "core", "docs", "feedback",
                 "frontend", "ios", "issues", "main", "mobile", "reports", "server", "site", "support", "web",
                 "website"}


def private_names(cfg):
    """What a proposal for bugflow's repo from another repo mustn't name: the app and its repos, each in full and by
    its name alone, so the issue reads the same whichever repo found it, and a private one stays unnamed."""
    names = {cfg.app.lower()} - GENERIC_NAMES
    for repo in {cfg.code_repo, cfg.bugs_repo}:
        names |= {repo.lower()} | ({repo.split("/")[-1].lower()} - GENERIC_NAMES)
    # The longest first, so a refusal names the most of what it found; never bugflow's own owner or name.
    return sorted((n for n in names if n and n not in BUGFLOW_REPO.lower().split("/")), key=lambda n: (-len(n), n))


def bugflow_report_label(repo):
    """(label, problem): the label that makes an issue in `repo` (bugflow's) a bug report, read from its main's
    bugflow.json (main, as every config read here, whatever the default branch) (code_report_label), for a proposal another repo's optimizer files there; (None, why) when it can't
    be read. The runner's own checkout may have no .github (a plugin install), so GitHub's copy is the one."""
    try:
        values = json.loads(base64.b64decode(gh("api", f"repos/{repo}/contents/{CONFIG}?ref=main")["content"]))
        # Source "bugs" whatever BUGFLOW_SOURCE says here: bugflow's own config needn't have this repo's sources.
        return code_report_label(Config(HERE, values, None, source="bugs")), None
    except Exception as error:   # noqa: BLE001: only a label rides on it; a config gone wrong anyhow (a key of the
        # wrong type: AttributeError) files the issue without one, said, rather than stop the posting partway
        return None, str(error)[:200] or type(error).__name__


def optimize_post(cfg, folder, now=None):
    """Files what the optimizer's session proposed in `folder`/out (it writes files; this posts them, as the owner,
    through `gh`), each in its repo (optimize_targets: the code repo's, or with a bugflow- prefix bugflow's):
    issue-<n>.md, a new issue each (its first line the title, after OPTIMIZE_TITLE, the rest the body), at most
    OPTIMIZE_MAX_ISSUES a repo,
    labeled bugflow-optimize (made if it isn't there) and the label that makes it a bug report in its repo
    (code_report_label: code_issues' or bug_label; bugflow's own, from its main, in bugflow's repo from another's:
    bugflow_report_label), so triage plans it and it waits only for the owner's approval;
    and comment-<N>.md, a comment on issue N,
    only one of that repo's open bugflow-optimize issues (asked again now). Each body starts with OPTIMIZE_MARK. One
    that holds a token or key, an email address or a path on this Mac, or repeats an issue's title (open, or closed in
    the last OPTIMIZE_RECENT_DAYS) isn't posted, and nor is one for bugflow's repo from another that names the app or
    its repos (private_names) or has a #N. A line per proposal, saying what became of it."""
    out = os.path.join(folder, "out")
    now = datetime.now(timezone.utc) if now is None else now
    # A repo's state, its prefixes' both when they're the same repo (bugflow's own optimizer): one count, one set of
    # titles.
    repos, targets = {}, {}
    for prefix, repo, _ in optimize_targets(cfg):
        targets[prefix] = repos.setdefault(repo, {"repo": repo, "opened": 0, "filed": None,
                                                  "names": private_names(cfg) if repo != cfg.code_repo else (),
                                                  "report": code_report_label(cfg) if repo == cfg.code_repo else None,
                                                  "theirs": repo != cfg.code_repo})
    said = []
    names = sorted(os.listdir(out)) if os.path.isdir(out) else []
    for name in names:
        path = os.path.join(out, name)
        found = re.fullmatch(r"(bugflow-)?(?:(issue)-\d+|comment-(\d+))\.md", name)
        if not found or not os.path.isfile(path):
            said.append(f"{name}: not a proposal ([bugflow-]issue-<n>.md or [bugflow-]comment-<N>.md), left")
            continue
        target = targets[found.group(1) or ""]
        repo, issue, number = target["repo"], bool(found.group(2)), found.group(3)
        if target["filed"] is None:
            filed = gh("issue", "list", "--repo", repo, "--label", OPTIMIZE_LABEL, "--state", "all", "--limit", "200",
                       "--json", "number,title,state,closedAt") or []
            target["recent"] = {plain_title(i.get("title")).lower() for i in filed
                                if i.get("state") == "OPEN" or (i.get("closedAt") and now - when(i["closedAt"])
                                                                < timedelta(days=OPTIMIZE_RECENT_DAYS))}
            target["open"] = {i.get("number") for i in filed if i.get("state") == "OPEN"}
            target["filed"] = filed
        title, text = proposal(path)
        if issue:
            title = plain_title(title)
        else:
            text = "\n".join(filter(None, [title, text])).strip()
            title = "comment"
        problem = proposal_problem(title, text, target["names"])
        if problem is None and issue and title.lower() in target["recent"]:
            problem = "an issue with that title is open, or was closed recently"
        if problem is None and issue and target["opened"] >= OPTIMIZE_MAX_ISSUES:
            problem = f"over the {OPTIMIZE_MAX_ISSUES} new issues a go in {repo}"
        if problem is None and not issue and int(number) not in target["open"]:
            problem = f"{repo}#{number} isn't an open {OPTIMIZE_LABEL} issue"
        if problem:
            said.append(f"{name}: not posted, {problem}")
            continue
        if not text.startswith(OPTIMIZE_MARK):
            text = f"{OPTIMIZE_MARK}\n{text}"
        if issue and target["theirs"]:
            # bugflow's repo from another's optimizer: bugflow's own report label (bugflow_report_label), read once,
            # for the first issue that's posted.
            target["theirs"] = False
            target["report"], unread = bugflow_report_label(repo)
            if unread:
                said.append(f"couldn't read {repo}'s {CONFIG} ({unread}): its issues are filed without a report "
                            "label, add one to have them triaged")
        if issue and not target.get("labeled"):
            # Made the first time it's needed in a repo; already there, this fails quietly.
            subprocess.run(["gh", "label", "create", OPTIMIZE_LABEL, "--repo", repo, "--color", "5319e7",
                            "--description", "bugflow's optimizer: a change that would make the fixer faster, cheaper "
                            "or better"], capture_output=True, text=True, timeout=60)
            target["labeled"] = True
        # The repo's report label too, when it has one (bugflow labels made it): triage plans the proposal, and the
        # owner's 👍 sends it to the fixer.
        # Not when that's bugflow-optimize itself (code_issues' default).
        report = ["--label", target["report"]] if issue and target["report"] not in (None, "", OPTIMIZE_LABEL) else []

        def post(labels):
            command = (["issue", "create", "--repo", repo, "--label", OPTIMIZE_LABEL, *labels, "--title",
                        OPTIMIZE_TITLE + title]
                       if issue else ["issue", "comment", number, "--repo", repo])
            return subprocess.run(["gh", *command, "--body-file", "-"], input=text, capture_output=True, text=True,
                                  timeout=60)
        posted = post(report)
        if (posted.returncode != 0 and report and target["report"] in posted.stderr
                and "not found" in posted.stderr.lower()):
            # The report label isn't in the repo (bugflow labels never ran; gh checks the labels before it makes the
            # issue, so nothing was made): filed without it, the proposal waits for the owner to add one, as it did
            # before, rather than being lost. Only then: after any other failure the issue may have been made.
            unlabeled = post([])
            if unlabeled.returncode == 0:
                said.append(f"{name}: filed without {target['report']} ({posted.stderr.strip()[:200]}): add it, or "
                            "run bugflow labels, to have it triaged")
            posted = unlabeled
        if posted.returncode != 0:
            said.append(f"{name}: couldn't post: {posted.stderr.strip()[:200]}")
            continue
        if issue:
            target["opened"] += 1
            target["recent"].add(title.lower())
            said.append(f"opened {posted.stdout.strip()}: {OPTIMIZE_TITLE}{title}")
        else:
            said.append(f"commented on {repo}#{number}: {posted.stdout.strip()}")
    return said


RUN_START = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) start +(\S+)(?: \(([^)]*)\))?: (.*)$")
RUN_END = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) end +(\S+) \(exit ([^;)\s]+)(?:; asleep (\d+))?\): (.*)$")
# The end of a start line's parentheses: how long the Mac had slept since it booted (bin/bugflow's asleep).
ASLEEP = re.compile(r"; asleep (\d+)$")


def slept_minutes(slept_start, slept_end):
    """How long the Mac slept during a run: its start and end lines' asleep figures, when both have one and they count
    from the same boot (a later figure that's smaller would be a reboot's); else 0."""
    if slept_start is not None and slept_end is not None and slept_end >= slept_start:
        return (slept_end - slept_start) / 60
    return 0


def awake_minutes(start, end, slept_start, slept_end):
    """A run's minutes from its start and end lines (epoch seconds), less the time the Mac slept in between
    (slept_minutes)."""
    return max(0, (end - start) / 60 - slept_minutes(slept_start, slept_end))


def stamp_epoch(stamp):
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp()


def event_time(event):
    try:
        return when(event["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def stream_stats(path, tidy):
    """What a session's stream (its runs/*.jsonl, every go of it) shows: its tool calls (each with how long it took and
    whether it failed), its tokens (each API message once, subagents' too), and its result events."""
    stats = {"tools": Counter(), "calls": [], "tokens": Counter(), "models": {}, "results": [],
             "denials": Counter(), "subagents": 0}
    pending = {}
    try:
        f = open(path, errors="replace")
    except OSError:
        return stats
    with f:
        for line in f:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            kind, message = event.get("type"), event.get("message") or {}
            if kind == "result":
                stats["results"].append(event)
                for denial in event.get("permission_denials") or []:
                    stats["denials"][(denial or {}).get("tool_name", "?")] += 1
                continue
            content = message.get("content") if isinstance(message, dict) else None
            if kind == "assistant":
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        name = block.get("name", "?")
                        stats["tools"][name] += 1
                        if name in ("Agent", "Task"):
                            stats["subagents"] += 1
                        pending[block.get("id")] = (name, tidy(call_text(name, block.get("input") or {})),
                                                    event_time(event), bool(event.get("parent_tool_use_id")))
            elif kind == "user":
                for block in content if isinstance(content, list) else []:
                    if not (isinstance(block, dict) and block.get("type") == "tool_result"):
                        continue
                    call = pending.pop(block.get("tool_use_id"), None)
                    if not call:
                        continue
                    name, text, started, sub = call
                    ended = event_time(event)
                    seconds = ended - started if started is not None and ended is not None else None
                    error = ""
                    if block.get("is_error"):
                        error = tidy(first_line(block.get("content")))
                    stats["calls"].append({"tool": name, "what": text, "seconds": seconds, "error": error,
                                           "subagent": sub})
    # The last result's modelUsage is the session's so far, every go of it and its subagents (its `usage` is only the
    # last go's, and the stream's messages carry no final counts).
    for model, usage in ((stats["results"][-1].get("modelUsage") or {}) if stats["results"] else {}).items():
        stats["models"][model] = round(usage.get("costUSD") or 0, 2)
        for key, name in (("inputTokens", "input_tokens"), ("outputTokens", "output_tokens"),
                          ("cacheReadInputTokens", "cache_read_input_tokens"),
                          ("cacheCreationInputTokens", "cache_creation_input_tokens")):
            stats["tokens"][name] += usage.get(key) or 0
    return stats


def call_text(name, given):
    """A tool call in a few words: a command's first line, a file's path, a search's pattern."""
    for key in ("command", "file_path", "pattern", "path", "subagent_type", "url", "description"):
        if isinstance(given.get(key), str) and given[key].strip():
            text = given[key].strip().splitlines()[0]
            return text[:160] + ("…" if len(text) > 160 or "\n" in given[key].strip() else "")
    return ""


def first_line(content):
    if isinstance(content, list):
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    lines = [line for line in str(content or "").splitlines() if line.strip()]
    return lines[0].strip()[:160] if lines else ""


def digest(cfg, since, limit=OPTIMIZE_MAX_SESSIONS):
    """The optimizer's starting point: the repo's sessions since `since` (epoch seconds), from runs.log and each
    session's stream, in a few lines each (its job, cost, time, tokens, slowest and failed tool calls, repeats, how
    it ended), with totals per tier and check.log's and reviews.log's lines from the same stretch. Markdown. Paths in
    the fixer's worktree and the checkout are shown relative to them, and the home folder as ~."""
    state = state_dir(cfg)
    # Any fixer slot's worktree (bugflow-fixer, bugflow-fixer-<n>).
    worktree = re.compile(re.escape(os.path.join(cfg.checkout, WORKTREE)) + r"(-\d+)?(?![\w-])")
    home = os.path.expanduser("~")

    def tidy(text):
        return worktree.sub("<worktree>", text or "").replace(cfg.checkout, "<checkout>").replace(home, "~")

    sessions, order = {}, []
    try:
        with open(os.path.join(state, "runs.log"), errors="replace") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        start, end = RUN_START.match(line), RUN_END.match(line)
        if start:
            at = stamp_epoch(start.group(1))
            if at < since:
                continue
            session = sessions.get(start.group(2))
            if session is None:
                session = sessions[start.group(2)] = {"id": start.group(2), "start": start.group(1), "goes": [],
                                                      "settings": ASLEEP.sub("", start.group(3) or ""), "ends": []}
                order.append(start.group(2))
            slept = ASLEEP.search(start.group(3) or "")
            session["goes"].append([at, None, start.group(4), int(slept.group(1)) if slept else None, None])
        elif end and end.group(2) in sessions:
            session = sessions[end.group(2)]
            if session["goes"] and session["goes"][-1][1] is None:
                session["goes"][-1][1] = stamp_epoch(end.group(1))
                session["goes"][-1][4] = int(end.group(4)) if end.group(4) else None
            session["ends"].append((end.group(3), end.group(5)))
    out = [f"# {cfg.app}: the fixer's sessions since {datetime.fromtimestamp(since):%Y-%m-%d %H:%M}", ""]
    totals, blocks, ranks = {}, {}, {}
    for sid in order:
        session = sessions[sid]
        tier = session["settings"].split(":")[0].strip() or "untiered"
        logs = sorted(glob(os.path.join(state, "runs", f"*-{sid}.jsonl")))
        stats = stream_stats(logs[0], tidy) if logs else stream_stats("", tidy)
        costs = [r.get("total_cost_usd") or 0 for r in stats["results"]]
        costs += [float(m.group(1)) for _, text in session["ends"] for m in [re.match(r"\$([\d.]+)", text)] if m]
        cost = max(costs or [0])
        # Time it was going, not the Mac's sleep: a run started before the lid closed waits until it opens.
        minutes = sum(awake_minutes(start, end, slept, woke)
                      for start, end, _, slept, woke in session["goes"] if end is not None)
        # And the sleep beside it: a session that slept through its work took hours on the clock for minutes of it.
        slept = sum(slept_minutes(before, after) for _, end, _, before, after in session["goes"] if end is not None)
        total = totals.setdefault(tier, [0, 0.0, 0.0])
        total[0] += 1
        total[1] += cost
        total[2] += minutes
        reasons = "; ".join(dict.fromkeys(go[2] for go in session["goes"]))
        ended = ", ".join(r.get("subtype", "?") for r in stats["results"]) or "no result"
        tokens = stats["tokens"]
        block = [f"## {session['start'][:16]} · {session['settings'] or 'untiered'} · ${cost:.2f} · "
                 f"{minutes:.0f} min{f' · {slept:.0f} min asleep' if round(slept) else ''} · "
                 f"{len(session['goes'])} go{'es' if len(session['goes']) > 1 else ''}",
                 f"- job: {tidy(reasons)[:300]}",
                 f"- ended: {ended}; turns {sum(r.get('num_turns') or 0 for r in stats['results'])}"
                 + (f"; permission denials: {dict(stats['denials'])}" if stats["denials"] else "")]
        if stats["models"]:
            block.append(f"- tokens: {tokens['cache_read_input_tokens'] / 1e6:.1f}M cache read, "
                         f"{tokens['cache_creation_input_tokens'] / 1e3:.0f}k cache write, "
                         f"{tokens['input_tokens'] / 1e3:.0f}k uncached in, {tokens['output_tokens'] / 1e3:.0f}k out; "
                         f"cost by model {stats['models']}; subagents {stats['subagents']}")
        if stats["tools"]:
            block.append("- tools: " + ", ".join(f"{name} {n}" for name, n in stats["tools"].most_common()))
        timed = sorted((c for c in stats["calls"] if c["seconds"] is not None), key=lambda c: -c["seconds"])
        slow = [c for c in timed[:6] if c["seconds"] >= 20]
        if slow:
            block.append("- slowest: " + "; ".join(f"{c['seconds']:.0f}s {c['tool']} `{c['what']}`" for c in slow))
        failed = [c for c in stats["calls"] if c["error"]]
        if failed:
            block.append(f"- failed calls ({len(failed)}): " + "; ".join(
                f"{c['tool']} `{c['what']}` → {c['error']}" for c in failed[:6]))
        repeats = Counter(c["what"] for c in stats["calls"] if c["tool"] == "Bash" and c["what"])
        repeats = [(what, n) for what, n in repeats.most_common(4) if n >= 3]
        if repeats:
            block.append("- repeated: " + "; ".join(f"{n}× `{what}`" for what, n in repeats))
        # The stream's last words, or runs.log's (after their cost) for a session with no stream.
        last = (stats["results"][-1].get("result") if stats["results"] else None) \
            or (re.sub(r"^\$[\d.]+ ", "", session["ends"][-1][1]) if session["ends"] else "")
        last = tidy(" ".join((last or "").split()))[:400]
        block.append(f"- said at the end: {last}")
        if logs:
            block.append(f"- stream: {tidy(logs[0])}")
        blocks[sid] = block + [""]
        ranks[sid] = (all(r.get("subtype") == "success" for r in stats["results"]) and bool(stats["results"]), -cost)
    # The sessions in full, in order: every one, or with more than `limit`, those that didn't end well, then the costliest.
    shown = set(sorted(order, key=lambda sid: ranks[sid])[:limit])
    if len(order) > len(shown):
        out += [f"{len(order)} sessions: below are {len(shown)}, those that didn't succeed and then the costliest; "
                "the rest are only in the totals (and runs.log).", ""]
    out += ["| tier | sessions | cost | minutes |", "|---|---|---|---|"]
    for tier, (n, cost, minutes) in sorted(totals.items(), key=lambda t: -t[1][1]):
        out.append(f"| {tier} | {n} | ${cost:.2f} | {minutes:.0f} |")
    out.append("")
    for sid in order:
        if sid in shown:
            out += blocks[sid]
    stamp = datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S")
    for name in ("check.log", "reviews.log"):
        try:
            with open(os.path.join(state, name), errors="replace") as f:
                found = [line for line in f.read().splitlines() if line[:19] >= stamp]
        except FileNotFoundError:
            found = []
        if found:
            out += [f"## {name} since then" + (f" (the last 40 of {len(found)})" if len(found) > 40 else ""), ""]
            out += [f"    {tidy(line)[:300]}" for line in found[-40:]] + [""]
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------------------ result

def result_event(path):
    found = {}
    with open(path, errors="replace") as f:
        for line in f:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "result":
                found = event
    return found


def stream_events(path):
    """The stream-json log's events, in order: its lines that are JSON objects."""
    events = []
    with open(path, errors="replace") as f:
        for line in f:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.append(event)
    return events


def last_go(events):
    """The events of a stream's last go, up to and with its own results: those after the go before it. A resumed
    session's stream goes on in the same log, each go ending in its results. A go whose turn ended with work going in
    the background has more than one: `claude -p` waits for that work and gives the session another turn, and each
    turn's result counts on (result_index 0, 1, …, the extra turns' events before theirs, or none between, and
    total_cost_usd the running total). So a go starts after the result before its result_index 0 (a log from before
    result_index: before its last result)."""
    ends = [i for i, event in enumerate(events) if event.get("type") == "result"]
    if not ends:
        return events
    first = len(ends) - 1
    while first > 0 and (events[ends[first]].get("result_index") or 0) > 0:
        first -= 1
    start = ends[first - 1] + 1 if first > 0 else 0
    return events[start:ends[-1] + 1]


def cut_short(path):
    """What the stream's last go had going in the background when it ended, as (what, description) pairs: what is
    "the <subagent type> subagent" or "a background command"; none when nothing was. After the turn ends, `claude -p`
    waits for what the session started in the background (a reviewer started with run_in_background, a build the Bash
    tool moved there) and gives it another turn once that's done, but only for so long: a review that ran about ten
    minutes past the fixer's turn was stopped, the session ended, and nothing was pushed. Only a go that ended as the
    session chose to
    (success) counts, its tasks stopped after its own last message or never ended at all; one it stopped itself
    (TaskStop), or one stopped at its time limit, while the session went on, doesn't."""
    events = last_go(stream_events(path))
    if not events or events[-1].get("type") != "result" or events[-1].get("subtype") != "success":
        return []
    last_own = max((i for i, event in enumerate(events)
                    if event.get("type") == "assistant" and not event.get("parent_tool_use_id")), default=-1)
    started, ended = {}, {}
    for i, event in enumerate(events):
        if event.get("type") != "system" or not event.get("task_id"):
            continue
        if event.get("subtype") == "task_started":
            started[event["task_id"]] = event
        elif event.get("subtype") == "task_notification":
            ended[event["task_id"]] = (i, event.get("status"))
    found = []
    for task, event in started.items():
        at, status = ended.get(task, (None, None))
        if at is not None and (status != "stopped" or at < last_own):
            continue
        description = str(event.get("description") or "").replace("\n", " ")[:200] or "no description"
        if event.get("task_type") == "local_agent":
            found.append((f"the {event.get('subagent_type') or 'general-purpose'} subagent", description))
        else:
            found.append(("a background command", description))
    return found


def go_cost(path):
    """What the stream's last go cost, in dollars: a resumed session's total_cost_usd is all it has cost so far, so
    its last result's less the go before's (last_go: a go may have a result for each of its turns)."""
    events = stream_events(path)
    go = last_go(events)
    totals = [float(event.get("total_cost_usd") or 0) for event in go if event.get("type") == "result"]
    if not totals:
        return 0.0
    before = [float(event.get("total_cost_usd") or 0) for event in events[:len(events) - len(go)]
              if event.get("type") == "result"]
    return max(totals[-1] - (before[-1] if before else 0.0), 0.0)


STOPS = {"error_max_budget_usd": "out of budget", "error_max_turns": "out of turns",
         "error_during_execution": "its session failed"}


def how(path):
    """How the stream's session ended, in words for the owner (a fix run that stopped short, unstick's comment): what
    it left going in the background (cut_short, without their descriptions), or its result's kind."""
    going = list(dict.fromkeys(kind for kind, _ in cut_short(path)))
    # Only what they were, never their descriptions: the model wrote those, and this goes in a comment on the issue,
    # which may be public (as the session titles name issues by number only).
    if going:
        return (f"its session ended while {' and '.join(going)} {'was' if len(going) == 1 else 'were'} still going, "
                f"which stopped {'it' if len(going) == 1 else 'them'}")
    status = result_event(path).get("subtype")
    if status == "success":
        return "its session ended without finishing its job"
    return STOPS.get(status, status or "no result")


def result(what, path):
    if what == "how":
        return how(path)
    if what == "cut-short":
        return "\n".join(f"{kind} ({description})" for kind, description in cut_short(path))
    if what == "go-cost":
        return f"{go_cost(path):.2f}"
    event = result_event(path)
    text = (event.get("result") or "").strip()
    if what == "status":
        return event.get("subtype") or "no result"
    if what == "summary":
        if not event:
            return "no result"
        words = (text or event.get("subtype") or "").replace("\n", " ")
        # A resumed session's total_cost_usd is all it has cost so far, not this round's: the menubar takes each
        # round's own from the difference (Runs.parse).
        return f"${event.get('total_cost_usd') or 0:.2f} {words[:300]}"
    titles = re.findall(r"^\W*Title:\s*(.+)$", text, re.M)
    return titles[-1].strip(" `*")[:80] if titles else ""


# -------------------------------------------------------------------------------------------------------------- main

def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 64
    command = argv[1]
    try:
        if command == "result":
            print(result(argv[2], argv[3]))
            return 0
        if command == "verify":
            return verify(argv[2])
        if command == "unpin-packages":
            for path in unpin_packages(argv[2]):
                print(path)
            return 0
        if command == "status-json":
            home = os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")
            timed = argv[2] == "--timed"
            print(json.dumps(status_json(argv[3 if timed else 2:], home, timed=timed), indent=1))
            return 0
        if command == "stats":
            home = os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")
            print(json.dumps(stats_json(argv[2:], home)))
            return 0
        if command == "sources":
            print("\n".join(load(argv[2], source="bugs").sources))
            return 0
        if command == "watch":
            for checkout in watch(argv[2:]):
                print(checkout)
            return 0
        # `config` alone checks the working tree's config (one being written); everything else reads main's. The
        # status is every source's, whichever pass a caller is in.
        cfg = load(argv[2], from_main=not (command == "config" and len(argv) == 3),
                   source="bugs" if command == "status" else None)
        # What says which repo's #N to act on (the jobs, the fixer's instructions, the values that name the issues'
        # repo): with two sources, the caller must say which (bin/bugflow's passes export it), never left to default
        # to the bug repository's.
        if (command in ("check", "jobs", "render", "approve", "unreachable", "sweep-branches")
                or command == "config" and len(argv) > 3 and argv[3] in SOURCE_KEYS) \
                and len(cfg.sources) > 1 and not os.environ.get("BUGFLOW_SOURCE"):
            raise ConfigError(f"bugflow.json has {' and '.join(cfg.sources)} sources: set BUGFLOW_SOURCE to say "
                              f"which one {command} is for")
        if command == "config":
            if len(argv) > 3:
                found = cfg.get(argv[3])
                if found is None:
                    return 1
                print(json.dumps(found) if isinstance(found, (dict, list, bool)) else found)
            else:
                missing = [s for s in SECTIONS if s not in cfg.notes]
                bugs = "its own issues" if cfg.same_repo else cfg.bugs_repo
                label = f" labeled {cfg.bug_label}" if cfg.bug_label else ""
                if "code" in cfg.sources and cfg.source == "bugs":
                    also = code_issues_label(cfg)
                    label += f", and in its own issues" + (f" labeled {also}" if also else "")
                print(f"{cfg.app}: {cfg.code_repo}, bugs in {bugs}{label}, owner {cfg.owner}")
                if missing:
                    print(f"{NOTES} has no section for: {', '.join(missing)}")
            return 0
        if command == "optimize-due":
            due = optimize_due(cfg)
            if due is None:
                return 1
            print(*due)
            return 0
        if command == "digest":
            print(digest(cfg, int(argv[3])))
            return 0
        if command == "optimize-inputs":
            optimize_inputs(cfg, argv[3], int(argv[4]))
            return 0
        if command == "optimize-post":
            for line in optimize_post(cfg, argv[3]):
                print(line)
            return 0
        if command == "fixer":
            if argv[3] not in TIERS and argv[3] not in ("review", "optimize"):
                print(f"bugflow.py: no tier {argv[3]} (one of {', '.join(TIERS)}, review or optimize)",
                      file=sys.stderr)
                return 64
            settings = cfg.fixer(argv[3])
            print(settings["model"], settings["effort"], settings["budget_usd"])
            return 0
        if command == "approve":
            print(approve(cfg, int(argv[3])))
            return 0
        if command == "unreachable":
            print(unreachable(cfg, int(argv[3])))
            return 0
        if command in ("check", "jobs"):
            jobs, warnings = find_work(cfg)
            for warning in warnings:
                print(f"warning: {warning}", file=sys.stderr)
            for job in jobs:
                print(job["reason"] if command == "check" else
                      "\t".join(str(job[key]) for key in ("kind", "issue", "tier", "reason")))
            return 0 if jobs else 1
        if command == "status":
            print("\n".join(status(cfg)))
            return 0
        if command == "sweep-branches":
            for branch in sweep_delete(cfg, argv[3:]) if len(argv) > 3 else sweep_branches(cfg):
                print(branch)
            return 0
        if command == "render":
            with open(argv[3]) as f:
                print(render(cfg, strip_front_matter(f.read())), end="")
            return 0
    except ConfigError as error:
        print(f"bugflow: {error}", file=sys.stderr)
        return 3
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        print(f"can't read GitHub: {error}", file=sys.stderr)
        return 2
    print(f"bugflow.py: unknown command {command}", file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
