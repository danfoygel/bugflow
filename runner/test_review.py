"""Tests for runner/review.py: python3 -m unittest discover runner (no network; runner/test_run.sh runs it end to end)."""
import contextlib
import io
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugflow  # noqa: E402
import review  # noqa: E402
from test_bugflow import SHOTS, VALUES, checkout, comment, via_rest  # noqa: E402

PATCH = """diff --git a/src/app.py b/src/app.py
index 1111111..2222222 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,4 +1,5 @@
 import os
-x = 1
+x = 2
+y = 3
 def f():
     return x
@@ -20 +21 @@ def g():
--- old
+-- new
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1,2 +0,0 @@
-a
-b
diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+one
+two
\\ No newline at end of file
"""


class DiffTests(unittest.TestCase):
    def test_lines_a_comment_can_take(self):
        self.assertEqual(review.diff_lines(PATCH), {
            "src/app.py": {1, 2, 3, 4, 5, 21},  # context and added lines; a removed "-- old" isn't a header
            "new.txt": {1, 2},
        })


class RiskTests(unittest.TestCase):
    def test_claudes_answer(self):
        self.assertEqual(review.rate("low\n- only a label's wording\n"), ("low", "- only a label's wording"))
        self.assertEqual(review.rate("**`Low`**\n* wording"), ("low", "* wording"))
        self.assertEqual(review.rate("sensitive\n- the runner"), ("sensitive", "- the runner"))
        self.assertEqual(review.rate("**Sensitive area**\n- the runner"), ("sensitive", "- the runner"))

    def test_the_whole_analysis_is_kept(self):
        analysis = ("#### Crash logs upload the user's email\n- **What changes:** `src/log.py:12` adds `user.email`.\n\n"
                    "- **Impact:** every crash report sends it.\n- **How to verify:** read `upload()`.\n")
        self.assertEqual(review.rate("high\n\n" + analysis), ("high", analysis.strip()))
        self.assertEqual(len(review.rate("high\n" + "x" * 30000)[1]), review.RISK_LIMIT)

    def test_unclear_is_high(self):
        for answer in ("", "probably low", "high", "sensitive", "medium\n- hmm"):
            rating, reasons = review.rate(answer)
            self.assertEqual(rating, "high", answer)
            self.assertTrue(reasons.startswith("- The risk check didn't give a clear answer."), answer)
        self.assertTrue(review.rate("medium\n- hmm")[1].endswith("- hmm"))


RUN = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED", "conclusion": "SUCCESS",
       "startedAt": "2026-01-02T01:00:00Z"}
REVIEWED_OK = {"__typename": "StatusContext", "context": "Claude review", "state": "SUCCESS"}
LOOKS_GOOD = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no\n"
                     "**Reviewed:** `abc1234`",
                     "2026-01-03T00:00:00Z")
RATED_LOW = comment("github-actions", "### 🛡 Risk (Claude): low\n- wording\n\n**Checked:** `abc1234`",
                    "2026-01-03T00:00:01Z")


class MergeTests(unittest.TestCase):
    def pr(self, **changes):
        pr = {"state": "OPEN", "mergeable": "MERGEABLE", "labels": [{"name": "fixer"}],
              "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [], "reviews": [],
              "statusCheckRollup": [RUN]}
        pr.update(changes)
        return pr

    def test_merges_when_nothing_stands_in_the_way(self):
        marked = [comment("me", f"{bugflow.MARK}\n### {bugflow.ADDRESSED}", "2026-01-03T00:00:00Z"),
                  comment("me", f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}", "2026-01-03T00:00:00Z"),
                  comment("me", "/review", "2026-01-03T00:00:00Z"),
                  comment("me", "an old note", "2026-01-01T00:00:00Z"),
                  comment("someone", "merge it!", "2026-01-03T00:00:00Z")]
        inline = [{"user": {"login": "me"}, "body": f"fix this\n\n{bugflow.REVIEW_MARK}", "created_at": "2026-01-03T00:00:00Z"}]
        self.assertIsNone(bugflow.merge_blocker("me", self.pr(comments=marked), inline))

    def test_what_stops_it(self):
        later = "2026-01-03T00:00:00Z"
        for pr, inline, why in [
            (self.pr(state="CLOSED"), [], "Not open."),
            (self.pr(labels=[{"name": "hold"}]), [], "Labeled hold."),
            (self.pr(mergeable="CONFLICTING"), [], "Conflicts with main"),
            (self.pr(comments=[comment("me", "wait", later)]), [], "The owner commented"),
            (self.pr(reviews=[{"author": {"login": "me"}, "body": "hmm", "submittedAt": later}]), [], "The owner"),
            (self.pr(), [{"user": {"login": "me"}, "body": "why?", "created_at": later}], "The owner"),
            (self.pr(statusCheckRollup=[RUN | {"status": "IN_PROGRESS", "conclusion": ""}]), [], "Checks still running"),
            (self.pr(statusCheckRollup=[RUN | {"conclusion": "FAILURE"}]), [], "Failing checks"),
            (self.pr(statusCheckRollup=[]), [], "No checks on the commit yet"),
            (self.pr(statusCheckRollup=None), [], "No checks on the commit yet"),
            (self.pr(statusCheckRollup=[{"__typename": "StatusContext", "context": "Claude review", "state": "SUCCESS"}]),
             [], "No checks on the commit yet"),
        ]:
            self.assertIn(why, bugflow.merge_blocker("me", pr, inline))

    def test_ready_once_checks_pass(self):
        cfg = bugflow.load(checkout())
        ready = self.pr(headRefOid="abc1234def", labels=[{"name": "fixer"}, {"name": "risk-low"}],
                        comments=[LOOKS_GOOD, RATED_LOW], statusCheckRollup=[RUN, REVIEWED_OK], author={"login": "me"},
                        isCrossRepository=False)
        self.assertTrue(bugflow.merge_ready(cfg, ready, []))
        for change in [
            {"statusCheckRollup": [RUN | {"status": "IN_PROGRESS", "conclusion": ""}]},
            {"statusCheckRollup": [RUN | {"conclusion": "FAILURE"}]},
            {"statusCheckRollup": []},  # none registered yet
            {"statusCheckRollup": [RUN]},  # no "Claude review" status
            {"statusCheckRollup": [RUN, REVIEWED_OK | {"state": "FAILURE"}]},
            {"comments": [LOOKS_GOOD, RATED_LOW | {"body": RATED_LOW["body"].replace("abc1234", "0000000")}]},
            {"author": {"login": "someone"}},  # not the owner's
            {"isCrossRepository": True},  # from a fork
            {"isCrossRepository": None},  # unknown
            {"comments": [RATED_LOW | {"createdAt": "2026-01-02T23:00:00Z"}, LOOKS_GOOD]},  # rated before the summary
            {"labels": [{"name": "risk-low"}]},  # not the fixer's
            {"labels": [{"name": "fixer"}, {"name": "risk-high"}]},
            {"labels": [{"name": "fixer"}, {"name": "sensitive-area"}]},
            {"labels": [{"name": "fixer"}, {"name": "risk-low"}, {"name": "hold"}]},
            {"headRefOid": "fff0000"},  # pushed since the review and rating
            {"comments": [LOOKS_GOOD]},  # not rated yet
            {"comments": [LOOKS_GOOD, RATED_LOW, comment("github-actions", RATED_LOW["body"].replace(": low", ": high"),
                                                         "2026-01-03T00:00:02Z")]},
            {"comments": [RATED_LOW, comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n"
                                                               "**Reviewed:** `abc1234`", "2026-01-03T00:00:02Z")]},
            {"comments": [LOOKS_GOOD, RATED_LOW, comment("me", "wait", "2026-01-03T00:00:03Z")]},
        ]:
            self.assertFalse(bugflow.merge_ready(cfg, ready | change, []), change)
        # Anyone can type the local review's mark: a "looks good" and "low" from someone else don't count.
        findings = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Reviewed:** `abc1234`",
                           "2026-01-03T00:00:00Z")
        high = comment("github-actions", RATED_LOW["body"].replace(": low", ": high"), "2026-01-03T00:00:01Z")
        spoofed = [comment("someone", f"{bugflow.REVIEW_MARK}\n{c['body']}", "2026-01-03T00:00:05Z")
                   for c in (LOOKS_GOOD, RATED_LOW)]
        for change in [{"comments": [findings, RATED_LOW] + spoofed}, {"comments": [LOOKS_GOOD, high] + spoofed}]:
            self.assertFalse(bugflow.merge_ready(cfg, ready | change, []), change)


    def test_a_review_that_doesnt_say_whats_on_screen_waits(self):
        cfg = bugflow.load(checkout())
        ready = self.pr(headRefOid="abc1234def", labels=[{"name": "fixer"}, {"name": "risk-low"}],
                        comments=[LOOKS_GOOD, RATED_LOW], statusCheckRollup=[RUN, REVIEWED_OK], author={"login": "me"},
                        isCrossRepository=False)
        self.assertEqual(bugflow.merge_state(cfg, ready, [], []), "ready")
        for said, state in [("", "thumbs"),  # no line: fails closed
                            ("**On screen:** yes\n", "hold"),
                            ("It quotes **On screen:** yes mid-line.\n", "thumbs"),  # not the review's line
                            ("**On screen:** no\nThe description says **On screen:** yes\n", "ready"),
                            ("**On screen:** no\n**On screen:** yes\n", "hold"),  # two lines: any yes is yes
                            ("**On screen:** no\n**On screen:** partly\n", "thumbs"),  # not all no: fails closed
                            ("**On screen:** no\n- **On screen:** no\n", "ready"),
                            ("**On screen:** No, nothing visible changes\n", "ready"),
                            ("  **On screen**: Yes, the settings row\n", "hold"),  # indented, colon outside the bold
                            ("- **On screen:** yes\n", "hold"),  # as a bullet
                            ("**On screen:** maybe\n", "thumbs"),  # neither yes nor no: fails closed
                            ("**On screen:**\nyes\n", "thumbs")]:  # the word on the next line: not read
            summary = LOOKS_GOOD | {"body": f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n{said}"
                                            "**Reviewed:** `abc1234`"}
            self.assertEqual(bugflow.merge_state(cfg, ready | {"comments": [summary, RATED_LOW]}, [], []), state, said)

    def test_a_thumbs_up_made_during_a_runner_session_doesnt_count(self):
        import tempfile
        from datetime import datetime, timezone
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        cfg = bugflow.load(checkout())
        state = os.path.join(home, "me--demo")
        os.makedirs(state)

        def local(text):
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")

        on_screen = LOOKS_GOOD | {"body": LOOKS_GOOD["body"].replace("**On screen:** no", "**On screen:** yes")}
        ready = self.pr(headRefOid="abc1234def", labels=[{"name": "fixer"}, {"name": "risk-low"}, {"name": "screenshots"}],
                        body=SHOTS,
                        comments=[on_screen, RATED_LOW, comment("me", "👍", "2026-01-03T00:10:00Z")],
                        statusCheckRollup=[RUN, REVIEWED_OK], author={"login": "me"}, isCrossRepository=False)
        self.assertEqual(bugflow.merge_state(cfg, ready, [], []), "ready")
        with open(os.path.join(state, "runs.log"), "w") as f:
            f.write(f"{local('2026-01-03T00:05:00')} start s-1 (small: sonnet, medium): #3: Sam commented on PR #7\n"
                    f"{local('2026-01-03T00:09:30')} end   s-1 (exit 0): $0.10 done\n")
        self.assertEqual(bugflow.merge_state(cfg, ready, [], []), "thumbs")  # within a minute of its end
        # The edges: SESSION_MARGIN either side of the session is in it, a second further out isn't.
        for at, counts in [("00:04:00", False), ("00:03:59", True), ("00:07:00", False), ("00:10:30", False),
                           ("00:10:31", True)]:
            edge = ready | {"comments": [on_screen, RATED_LOW, comment("me", "👍", f"2026-01-03T{at}Z")]}
            self.assertEqual(bugflow.approved(cfg, edge, []), counts, at)
            self.assertEqual(bugflow.merge_state(cfg, edge, [], []), "ready" if counts else "thumbs", at)
            self.assertEqual(bugflow.uncounted(cfg, edge, []) is not None, not counts, at)
        liked = {"user": {"login": "me"}, "content": "+1", "created_at": "2026-01-03T00:20:00Z"}
        self.assertEqual(bugflow.merge_state(cfg, ready, [], [liked]), "ready")  # a later one, outside it
        # Another repo's session counts too: its `gh` is the owner's for this repo as well.
        other = os.path.join(home, "me--other")
        os.makedirs(other)
        with open(os.path.join(other, "runs.log"), "w") as f:
            f.write(f"{local('2026-01-03T00:19:00')} start o-1 (small: sonnet, medium): #9: approved\n"
                    f"{local('2026-01-03T00:21:00')} end   o-1 (exit 0): $0.10 done\n")
        self.assertEqual(bugflow.merge_state(cfg, ready, [], [liked]), "thumbs")
        os.remove(os.path.join(other, "runs.log"))
        # A damaged line (a month 13) can't be read through: no 👍 counts, rather than the check failing.
        with open(os.path.join(other, "runs.log"), "w") as f:
            f.write("2026-13-03 00:19:00 start o-2 (small: sonnet, medium): #9: approved\n")
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(bugflow.merge_state(cfg, ready, [], [liked]), "thumbs")
            self.assertEqual(bugflow.merge_state(cfg, ready, [], [liked]), "thumbs")
        # Says which file, so it can be sorted; once, though an ask reads the windows twice.
        self.assertEqual(said.getvalue().count(os.path.join(other, "runs.log")), 1)
        os.remove(os.path.join(other, "runs.log"))
        # A start with no end, while a run holds the lock: going now.
        with open(os.path.join(state, "runs.log"), "a") as f:
            f.write(f"{local('2026-01-03T00:15:00')} start s-2 (small: sonnet, medium): #3: approved\n")
        os.makedirs(os.path.join(state, "run.lock"))
        with open(os.path.join(state, "run.lock", "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        self.assertEqual(bugflow.merge_state(cfg, ready, [], [liked]), "thumbs")
        # A lock a killed run left (its process gone) doesn't keep the session open.
        with open(os.path.join(state, "run.lock", "pid"), "w") as f:
            f.write("999999999\n")
        self.assertEqual(bugflow.merge_state(cfg, ready, [], [liked]), "ready")
        # A session whose stream shows it posted no 👍 (it only commented, say) doesn't hold one back; one whose stream
        # shows it reacting 👍 does.
        os.makedirs(os.path.join(state, "runs"))
        stream = os.path.join(state, "runs", "20260103-000500-s-1.jsonl")

        def ran(command):
            with open(stream, "w") as f:
                f.write(json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}) + "\n")

        ran("gh pr comment 7 --body \"Fixed: merges on Sam's 👍 once its checks pass\"")
        self.assertEqual(bugflow.merge_state(cfg, ready, [], []), "ready")
        self.assertIsNone(bugflow.uncounted(cfg, ready, []))
        ran("gh api repos/me/demo/issues/7/reactions -f content=+1")
        self.assertEqual(bugflow.merge_state(cfg, ready, [], []), "thumbs")


    def test_a_window_in_the_hour_the_clocks_go_back_covers_both_readings(self):
        import time
        old = os.environ.get("TZ")
        os.environ["TZ"] = "America/New_York"
        time.tzset()

        def restore():
            os.environ.pop("TZ") if old is None else os.environ.update(TZ=old)
            time.tzset()

        self.addCleanup(restore)
        # 01:30 on 1 November 2026 happens twice in New York: 05:30Z (daylight time), then 06:30Z (standard time).
        earliest, latest = bugflow.local_times("2026-11-01 01:30:00")
        self.assertEqual((earliest.isoformat(), latest.isoformat()),
                         ("2026-11-01T01:30:00-04:00", "2026-11-01T01:30:00-05:00"))
        self.assertEqual(bugflow.local_times("2026-11-02 01:30:00")[0], bugflow.local_times("2026-11-02 01:30:00")[1])


class GuardTests(unittest.TestCase):
    def test_what_needs_the_owner(self):
        def changed(path, patch="@@ -1 +1 @@\n-a\n+b", status="modified", **more):
            return {"filename": path, "status": status, "patch": patch, **more}

        for files, why in [
            ([changed("src/app.py"), changed("tests/test_app.py", "@@ -1,2 +1,4 @@\n def test_a(self):\n+def test_b(self):")],
             None),
            ([changed("README.md", "@@ -1 +1 @@\n-skip it\n+skip: it")], None),
            ([changed(".github/workflows/ci.yml")], "it changes `.github/workflows/ci.yml`"),
            ([changed(".github/bugflow.md")], "it changes `.github/bugflow.md`"),
            ([changed("ci.yml", status="renamed", previous_filename=".github/workflows/ci.yml")],
             "it changes `.github/workflows/ci.yml`"),
            ([changed("tests/test_app.py", None, "removed")], "it deletes the test file `tests/test_app.py`"),
            ([changed("App/AppTests.swift", "@@ -3,4 +3,1 @@\n-    func testOne() {\n-    }\n     func testTwo() {")],
             "it takes tests out of `App/AppTests.swift`"),
            ([changed("web/a.test.ts", "@@ -1 +1 @@\n-it('a', () => {\n+it.skip('a', () => {")],
             "it skips or singles out a test in `web/a.test.ts`"),
            ([changed("web/a.test.ts", "@@ -1 +1 @@\n-  it('a', () => {\n+  fit('a', () => {")],
             "it skips or singles out a test in `web/a.test.ts`"),
            ([changed("web/b.spec.js", "@@ -1 +1 @@\n-describe('b', () => {\n+xdescribe ('b', () => {")],
             "it skips or singles out a test in `web/b.spec.js`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+describe('c', () => { fit('d', () => {}) })")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+});xit('e', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+xit('f', () => {}) // doesn't fit (yet)")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("App/Row.swift", "@@ -1 +1 @@\n+    /// in fewer words when that doesn't fit (\"short\" at the least)")],
             None),  # "fit (" in prose
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+/* focus */ /* for now */ fit('g', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("web/c.test.ts", "@@ -1,2 +1,2 @@\n+ * end of a note */ fit('h', () => {})\n+*/ xit('i', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+--i; xit('j', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("db/q.sql", "@@ -1 +1 @@\n+-- rows that don't fit (wide)")], None),
            ([changed("src/a.js", "@@ -1 +1 @@\n+  /* doesn't fit (yet) */")], None),
            ([changed("src/a.js", "@@ -1 +1 @@\n+ * that won't fit (here) */")], None),
            ([changed("src/train.py", "@@ -1 +1 @@\n+    model.fit(X, y)")], None),  # a method, not Jasmine's fit(
            ([changed("Sources/Camera.swift", "@@ -1 +1 @@\n+    public static func fit(points: [Point],")],
             None),  # declaring a method named fit
            ([changed("src/model.py", "@@ -1 +1 @@\n+    def fit(self, X):")], None),
            ([changed("cam/cam.go", "@@ -1 +1 @@\n+func (c *Cam) fit(pins []Pin) Region {")], None),
            ([changed("src/a.js", "@@ -1 +1 @@\n+export function xit (a) { return a }")], None),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+function helper() { fit('k', () => {}) }")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+  void fit('l', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),  # JS's void operator, not a declaration
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+  void xdescribe('s', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+  let fn = 1; fn (a) fit('m', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),  # only `function` declares in JS
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+  const def = run.fn (a) xit('n', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),
            ([changed("src/a.js", "@@ -1 +1 @@\n+function* fit(a) { yield a }")], None),
            ([changed("src/a.ts", "@@ -1 +1 @@\n+  x = function * fit(a) { yield a }")], None),  # still a generator
            ([changed("src/A.JS", "@@ -1 +1 @@\n+export function fit(a) { return a }")], None),
            ([changed("web/c.TEST.JS", "@@ -1 +1 @@\n+  x = fit('p', () => {})")],
             "it skips or singles out a test in `web/c.TEST.JS`"),  # upper case still holds a call
            ([changed("web/c.TEST.JS", "@@ -1 +1 @@\n+function f() {}; fit('q', () => {})")],
             "it skips or singles out a test in `web/c.TEST.JS`"),
            ([changed("src/A.PY", "@@ -1 +1 @@\n+    def fit(self, X):")], None),
            ([changed("src/A.PY", "@@ -1 +1 @@\n+    x = fit(X)")], "it skips or singles out a test in `src/A.PY`"),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+function fit(name, f) { return f() }")],
             "it skips or singles out a test in `web/c.test.ts`"),  # shadows Jest's fit in a test file
            ([changed("web/C.TEST.TS", "@@ -1 +1 @@\n+function xit(name, f) {}")],
             "it skips or singles out a test in `web/C.TEST.TS`"),
            ([changed("tests/test_model.py", "@@ -1 +1 @@\n+    def fit(self, X):")], None),  # no Jest to shadow
            ([changed("App/CamTests.swift", "@@ -1 +1 @@\n+    func fit(_ pins: [Pin]) {")], None),
            ([changed("cam/cam_test.go", "@@ -1 +1 @@\n+func (c *Cam) fit(pins []Pin) {")], None),
            ([changed("web/c.test.ts", "@@ -1 +1 @@\n+  fn fit('o', () => {})")],
             "it skips or singles out a test in `web/c.test.ts`"),  # Rust's keyword, not JS's
            ([changed("Fit.java", "@@ -1 +1 @@\n+    void fit(Region r) {")],
             "it skips or singles out a test in `Fit.java`"),  # no declaration keyword: still held, the safe way
            ([changed("lib/fit.rs", "@@ -1 +1 @@\n+pub fn fit(pins: &[Pin]) -> Region {")], None),
            ([changed("App/Fit.kt", "@@ -1 +1 @@\n+    fun fit(pins: List<Pin>): Region {")], None),
            ([changed("src/app.py", "@@ -1 +1 @@\n+    # the label won't fit (too long)")], None),
            ([changed("src/a.js", "@@ -1,2 +1,2 @@\n+/* if it doesn't fit (say) */\n+ * or won't fit (again)")], None),
            ([changed("src/app.py", "@@ -1 +1 @@\n+    self.skipTest('later')")],
             "it skips or singles out a test in `src/app.py`"),
            ([changed("Tests/Big.swift", None)], "GitHub shows no diff of the test file `Tests/Big.swift`"),
            ([changed("assets/logo.png", None)], None),
            ([changed("package.json", '@@ -3 +3 @@\n-    "lodash": "1",\n+    "lodash": "2",')], None),
            ([changed("package.json", '@@ -3 +3 @@\n-    "test": "jest",\n+    "test": "jest --passWithNoTests",')],
             "it changes how tests run, in `package.json`"),
            ([changed("Package.swift", '@@ -9 +8 @@\n-        .testTarget(name: "AppTests"),')],
             "it changes how tests run, in `Package.swift`"),
            ([changed("Makefile")], "it changes `Makefile`"),
            ([changed("pytest.ini")], "it changes `pytest.ini`"),
            ([changed("web/jest.config.js")], "it changes `web/jest.config.js`"),
            ([changed(".circleci/config.yml")], "it changes `.circleci/config.yml`"),
            ([changed("src/lib.rs", "@@ -1 +1,2 @@\n+    #[ignore]\n     #[test]")],
             "it skips or singles out a test in `src/lib.rs`"),
            ([changed("src/lib.rs", "@@ -5,3 +5 @@\n-    #[test]\n-    fn it_works() {}")],
             "it takes tests out of `src/lib.rs`"),
            ([changed("src/app.py", "@@ -1 +1 @@\n-    it('ran', fn)\n+    log('ran')")], None),  # not a test file
        ]:
            self.assertEqual(bugflow.guarded(files), why, files)


class MergeLaterTests(unittest.TestCase):
    """review.py merge: the runner merging a fix whose checks were still running at its review."""

    def setUp(self):
        self.cfg = bugflow.load(checkout())
        self.calls, self.pr = [], {
            "headRefOid": "abc1234def", "state": "OPEN", "mergeable": "MERGEABLE",
            "labels": [{"name": "fixer"}, {"name": "risk-low"}], "commits": [{"committedDate": "2026-01-02T00:00:00Z"}],
            "comments": [LOOKS_GOOD, RATED_LOW], "reviews": [], "statusCheckRollup": [RUN, REVIEWED_OK],
            "author": {"login": "me"}, "isCrossRepository": False, "headRefName": "claude/bug-5-fix"}
        fix = comment("me", f"### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/9", "2026-01-01T00:00:00Z")
        saved = (review.gh_text, review.gh)
        self.addCleanup(lambda: setattr(review, "gh_text", saved[0]) or setattr(review, "gh", saved[1]))
        review.gh_text = lambda *args, input=None: self.calls.append(" ".join(args) + (input or "")) or ""
        self.files, self.labels, self.said = [], [], [comment("me", "👍", "2026-01-01T00:00:00Z")]
        review.gh = via_rest(lambda *args: (([self.files] if args[1].endswith("/files") else [[]]) if args[0] == "api"
                                            else {"comments": [*self.said, fix], "labels": self.labels} if args[0] == "issue"
                                            else self.pr))

    def test_merges_the_checked_commit(self):
        self.assertEqual(review.merge_later(self.cfg, 5), "#5: merged PR #9 (abc1234)")
        self.assertIn("pr merge 9 --repo me/demo --merge --match-head-commit abc1234def", self.calls[0])
        self.assertIn(bugflow.REVIEW_MARK, self.calls[1])

    def test_holds_a_fix_from_another_issues_branch(self):
        # Another source's #5 (the code repo's issue-5), or no fix of the fixer's at all, is never merged as bug 5's.
        for branch in ("claude/issue-5-fix", "claude/bug-55-fix", "feature", None):
            self.calls.clear()
            self.pr["headRefName"] = branch
            self.assertEqual(review.merge_later(self.cfg, 5), f"#5: left PR #9: held: its branch `{branch}` isn't a "
                                                              "fix for #5 (`claude/bug-5-…`)")
            self.assertIn("pr edit 9 --repo me/demo --add-label hold", self.calls[0])
            self.assertFalse(any(c.startswith("pr merge") for c in self.calls))

    def test_the_code_repos_pass_merges_only_its_own_issues_fix(self):
        # BUGFLOW_SOURCE=code: the issue, its PR and the merge are all the code repo's, and its branch is issue-N.
        values = dict(VALUES, bugs_repo="me/demo-bugs", code_issues={"label": "audit"}, public=False)
        cfg = bugflow.load(checkout(values), source="code")
        asked = []
        gh = review.gh
        review.gh = lambda *args: asked.append(" ".join(args)) or gh(*args)
        self.assertEqual(review.merge_later(cfg, 5), "demo#5: left PR #9: held: its branch `claude/bug-5-fix` isn't a "
                                                     "fix for demo#5 (`claude/issue-5-…`)")
        self.pr["headRefName"] = "claude/issue-5-fix"
        self.calls.clear()
        self.assertEqual(review.merge_later(cfg, 5), "demo#5: merged PR #9 (abc1234)")
        self.assertIn("pr merge 9 --repo me/demo --merge --match-head-commit abc1234def", self.calls[0])
        self.assertTrue(all("--repo me/demo " in c + " " for c in asked if "--repo" in c), asked)
        self.assertTrue(all(c.startswith("api repos/me/demo/") for c in asked if c.startswith("api ")), asked)
        self.assertIn("api repos/me/demo/issues/5/comments?per_page=100 --paginate --slurp", asked)
        self.assertFalse(any("demo-bugs" in c for c in asked + self.calls), asked + self.calls)

    def test_with_two_sources_the_source_must_be_said(self):
        work = checkout(dict(VALUES, code_issues={"label": "audit"}))
        old = os.environ.pop("BUGFLOW_SOURCE", None)
        self.addCleanup(lambda: old is not None and os.environ.update(BUGFLOW_SOURCE=old))
        self.assertEqual(review.main(["review.py", "merge", work, "5"]), 3)
        self.assertEqual(review.main(["review.py", "ask", work, "5"]), 3)
        self.assertEqual(self.calls, [])
        os.environ["BUGFLOW_SOURCE"] = "bugs"
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_SOURCE", None))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(review.main(["review.py", "merge", work, "5"]), 0)
        self.assertEqual(out.getvalue(), "#5: merged PR #9 (abc1234)\n")
        self.assertIn("pr merge 9 --repo me/demo", self.calls[0])

    def test_holds_a_fix_that_skips_a_test(self):
        self.files = [{"filename": "tests/test_app.py", "status": "modified",
                       "patch": "@@ -1,2 +1,3 @@\n+@unittest.skip('flaky')\n def test_x(self):"}]
        self.assertEqual(review.merge_later(self.cfg, 5),
                         "#5: left PR #9: held: it skips or singles out a test in `tests/test_app.py`")
        self.assertIn("pr edit 9 --repo me/demo --add-label hold", self.calls[0])
        self.assertFalse(any(c.startswith("pr merge") for c in self.calls))

    def test_holds_a_fix_of_a_broken_main(self):
        self.labels = [{"name": "broken-main"}, {"name": "approved"}]
        self.assertEqual(review.merge_later(self.cfg, 5), "#5: left PR #9: held: it fixes a main that didn't build "
                         "(`broken-main`), work no person approved")
        self.assertIn("pr edit 9 --repo me/demo --add-label hold", self.calls[0])
        self.assertFalse(any(c.startswith("pr merge") for c in self.calls))

    def test_only_the_owners_fix_ready_names_the_pr(self):
        other = comment("someone", f"### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/66",
                        "2026-01-05T00:00:00Z")
        found = {"comments": [comment("me", f"### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/9",
                                      "2026-01-01T00:00:00Z"), other]}
        self.assertEqual(bugflow.fix_pr(self.cfg, found), "9")

    def test_a_thumbs_up_merges_one_on_screen_but_never_a_high_risk_fix(self):
        self.pr["labels"].append({"name": "screenshots"})
        self.pr["body"] = SHOTS
        self.assertTrue(review.merge_later(self.cfg, 5).startswith("#5: left PR #9: not a low-risk fix"))
        self.pr["comments"].append(comment("me", ":+1:", "2026-01-03T00:00:05Z"))
        self.assertEqual(review.merge_later(self.cfg, 5), "#5: merged PR #9 (abc1234)")
        self.assertIn("with Sam's 👍, once its checks passed", self.calls[-1])
        # A second review of the same commit (a `/review`) after the 👍 doesn't cancel it.
        self.calls.clear()
        again = LOOKS_GOOD | {"createdAt": "2026-01-03T00:00:06Z"}
        self.pr["comments"] += [again, RATED_LOW | {"createdAt": "2026-01-03T00:00:07Z"}]
        self.assertEqual(review.merge_later(self.cfg, 5), "#5: merged PR #9 (abc1234)")
        # The fixer posts as the owner, so its 👍 would look the same: a high rating stays the owner's to merge.
        self.calls.clear()
        self.pr["labels"] = [{"name": "fixer"}, {"name": "risk-high"}, {"name": "screenshots"}]
        self.pr["comments"] = [LOOKS_GOOD, RATED_LOW | {"body": RATED_LOW["body"].replace(": low", ": high")},
                               comment("me", "👍", "2026-01-03T00:00:05Z")]
        self.assertTrue(review.merge_later(self.cfg, 5).startswith("#5: left PR #9: not a low-risk fix"))
        self.assertEqual(self.calls, [])

    def test_ask_labels_it_once(self):
        self.pr["labels"].append({"name": "screenshots"})
        self.pr["body"] = SHOTS
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 labeled awaiting-approval")
        calls = "\n".join(self.calls)
        self.assertIn("pr edit 9 --repo me/demo --add-label awaiting-approval", calls)
        self.assertIn("### 👀 Waiting for Sam's 👍\nIt changes what's on screen: check the before and after screenshots", calls)
        self.assertNotIn("pr merge", calls)
        self.calls.clear()
        self.pr["labels"].append({"name": "awaiting-approval"})
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 already labeled as it should be")
        self.assertEqual(self.calls, [])
        # Off and on again for the same commit: labeled, but not said again.
        self.calls.clear()
        self.pr["labels"].remove({"name": "awaiting-approval"})
        self.pr["comments"].append(comment("me", f"{bugflow.REVIEW_MARK}\n### 👀 Waiting for Sam's 👍\nIt changes",
                                           "2026-01-03T00:00:10Z"))
        self.assertEqual(review.ask(self.cfg, 5),
                         "#5: PR #9 labeled awaiting-approval again (already said so for this commit)")
        self.assertFalse(any(c.startswith("pr comment") for c in self.calls))
        self.pr["labels"].append({"name": "awaiting-approval"})
        self.calls.clear()
        # Pushed since: the review of the new commit hasn't come yet.
        self.pr["headRefOid"] = "fff0000"
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 no longer waits for a 👍: took awaiting-approval off")
        self.assertEqual(self.calls, ["pr edit 9 --repo me/demo --remove-label awaiting-approval"])

    def test_ask_says_when_a_thumbs_up_didnt_count(self):
        import tempfile
        from datetime import datetime, timezone
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        state = os.path.join(home, "me--demo")
        os.makedirs(state)

        def local(text):
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")

        with open(os.path.join(state, "runs.log"), "w") as f:
            f.write(f"{local('2026-01-03T00:05:00')} start s-1 (small: sonnet, medium): #3: approved\n"
                    f"{local('2026-01-03T00:15:00')} end   s-1 (exit 0): $0.10 done\n")
        self.pr["labels"] += [{"name": "screenshots"}, {"name": "awaiting-approval"}]
        self.pr["body"] = SHOTS
        self.pr["comments"].append(comment("me", "👍", "2026-01-03T00:10:00Z"))
        self.assertEqual(review.ask(self.cfg, 5), "#5: said on PR #9 that Sam's 👍 didn't count")
        said = "\n".join(self.calls)
        self.assertIn(f"pr comment 9 --repo me/demo --body-file -{bugflow.REVIEW_MARK}\n{bugflow.UNCOUNTED}\n", said)
        at = datetime(2026, 1, 3, 0, 10, tzinfo=timezone.utc).astimezone()
        self.assertIn(f"Your 👍 at {at:%b %d, %H:%M %Z} came while a bugflow session was going", said)
        self.assertIn("give another 👍", said)
        self.assertNotIn("pr merge", said)
        # Labeled for the first time, with the 👍 already in: both said.
        self.calls.clear()
        self.pr["labels"].remove({"name": "awaiting-approval"})
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 labeled awaiting-approval; "
                                                  "#5: said on PR #9 that Sam's 👍 didn't count")
        said = "\n".join(self.calls)
        self.assertIn("while a bugflow session on this Mac, for this repo or another, did something that could post", said)
        self.assertLess(said.index("Waiting for"), said.index(bugflow.UNCOUNTED))
        # Once said, not again.
        self.calls.clear()
        self.pr["labels"].append({"name": "awaiting-approval"})
        self.pr["comments"].append(comment("me", f"{bugflow.REVIEW_MARK}\n{bugflow.UNCOUNTED}\nYour",
                                           "2026-01-03T00:20:00Z"))
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 already labeled as it should be")
        self.assertEqual(self.calls, [])
        # One that's the owner's to merge is held, not asked for a 👍 that couldn't merge it.
        self.pr["comments"].pop()
        self.files = [{"filename": ".github/workflows/test.yml", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 held: it changes `.github/workflows/test.yml`")
        said = "\n".join(self.calls)
        self.assertIn("--add-label hold", said)
        self.assertNotIn(bugflow.UNCOUNTED, said)

    def test_ask_holds_what_the_owner_must_merge_instead(self):
        self.pr["labels"].append({"name": "screenshots"})
        self.pr["body"] = SHOTS
        self.files = [{"filename": ".github/workflows/test.yml", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        self.assertEqual(review.ask(self.cfg, 5),
                         "#5: PR #9 not labeled awaiting-approval: held: it changes `.github/workflows/test.yml`")
        calls = "\n".join(self.calls)
        self.assertIn("--add-label hold", calls)
        self.assertNotIn("awaiting-approval", calls)
        self.assertNotIn("Waiting for", calls)

    def test_only_work_the_owner_approved_merges_by_itself(self):
        for said in ([], [comment("someone", "👍", "2026-01-01T00:00:00Z")],
                     [comment("me", f"{bugflow.MARK}\n/approve", "2026-01-01T00:00:00Z")]):  # the fixer posts as them
            self.said = said
            self.calls.clear()
            self.assertEqual(review.merge_later(self.cfg, 5), "#5: left PR #9: held: Sam never approved #5 with a 👍 or "
                                                              "`/approve` there")
            self.assertIn("--add-label hold", self.calls[0])
            self.assertFalse(any(c.startswith("pr merge") for c in self.calls))
        # Their 👍 on the PR itself is one.
        self.calls.clear()
        self.pr["comments"].append(comment("me", "👍", "2026-01-03T00:00:05Z"))
        self.assertEqual(review.merge_later(self.cfg, 5), "#5: merged PR #9 (abc1234)")

    def test_every_issue_of_a_grouped_fix_was_approved(self):
        yes = comment("me", "/approve", "2026-01-01T00:00:00Z")
        ready = comment("me", f"### {bugflow.FIX_READY}\n**Fixed together with:** #6, #7", "2026-01-01T00:00:01Z")
        said = {6: [yes], 7: []}
        seen = []

        def gh(*args):
            n = int(args[1].split("/issues/")[1].split("/")[0])
            seen.append(n)
            return [[{"user": {"login": c["author"]["login"]}, "body": c["body"], "created_at": c["createdAt"]}
                     for c in said[n]]]

        issue = {"number": 5, "comments": [yes, ready]}
        self.assertEqual(bugflow.unapproved(self.cfg, issue, gh), 7)
        said[7] = [yes]
        self.assertIsNone(bugflow.unapproved(self.cfg, issue, gh))
        self.assertEqual(seen, [6, 7, 6, 7])

    def test_ask_says_screenshots_block_it_once(self):
        self.pr["comments"][0] = LOOKS_GOOD | {"body": LOOKS_GOOD["body"].replace("screen:** no", "screen:** yes")}
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 already labeled as it should be")  # the fixer's go first
        self.assertEqual(self.calls, [])
        self.pr["comments"].append(comment("me", f"{bugflow.MARK}\nno test data for it", "2026-01-03T00:00:05Z"))
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 blocked: it needs before/after screenshots")
        calls = "\n".join(self.calls)
        self.assertIn("pr edit 9 --repo me/demo --add-label needs-screenshots", calls)
        self.assertIn("### ⛔ Blocked: needs before/after screenshots", calls)
        self.assertIn("it waits for Sam: reply here", calls)
        self.calls.clear()
        self.pr["labels"].append({"name": "needs-screenshots"})
        self.assertEqual(review.ask(self.cfg, 5), "#5: PR #9 already labeled as it should be")
        self.assertEqual(self.calls, [])

    def test_leaves_it_while_checks_run(self):
        self.pr["statusCheckRollup"] = [RUN | {"status": "QUEUED", "conclusion": ""}]
        self.assertEqual(review.merge_later(self.cfg, 5),
                         "#5: left PR #9: Checks still running: bugflow's runner merges it once they pass.")
        self.assertEqual(self.calls, [])


class PostTests(unittest.TestCase):
    def test_summary_is_marked_and_names_the_commit(self):
        cfg = bugflow.load(checkout())
        text = review.summary_text(cfg, "**Verdict:** merge after fixes\n**Reviewed:** `0000000`\n",
                                   [{"path": "a.py", "line": 9, "body": "off\nby one"}], "abc1234")
        self.assertTrue(text.startswith(f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** merge after fixes"))
        self.assertIn("**On lines outside the diff:**\n- `a.py:9`: off by one", text)
        self.assertIn("**Reviewed:** `abc1234`", text)
        self.assertNotIn("0000000", text)
        self.assertTrue(bugflow.reviewed("me", [comment("me", text, "2026-01-01T00:00:00Z")], "abc1234"))
        self.assertTrue(bugflow.is_summary("me", comment("me", text, "2026-01-01T00:00:00Z")))
        # The mark from anyone else is just text they typed.
        self.assertFalse(bugflow.is_summary("me", comment("someone", text, "2026-01-01T00:00:00Z")))
        self.assertFalse(bugflow.reviewed("me", [comment("someone", text, "2026-01-01T00:00:00Z")], "abc1234"))

    def test_verdict(self):
        self.assertEqual(review.verdict("### x\n**Verdict:** looks good to merge\n"), "looks good to merge")
        self.assertEqual(review.verdict("verdict: needs another look"), "needs another look")
        self.assertEqual(review.verdict("no verdict here"), "")

    def test_findings_skips_what_it_cant_read(self):
        path = os.path.join(checkout(), "comments.json")
        with open(path, "w") as f:
            f.write('[{"path": "a.py", "line": "3", "body": " x "}, {"path": "b.py", "body": "no line"}, "junk"]')
        self.assertEqual(review.findings(path), [{"path": "a.py", "line": 3, "body": "x"}])
        with open(path, "w") as f:
            f.write("not json")
        self.assertEqual(review.findings(path), [])
        self.assertEqual(review.findings(path + ".missing"), [])

    def test_leaks(self):
        self.assertTrue(review.leaks("token: ghp_" + "a" * 36))
        self.assertTrue(review.leaks("-----BEGIN OPENSSH PRIVATE KEY-----"))
        self.assertFalse(review.leaks("the token is read from the Keychain"))
        old = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
        os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "x" * 10 + "secretvalue123"
        try:
            self.assertTrue(review.leaks("here: xxxxxxxxxxsecretvalue123"))
        finally:
            os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN")
            if old is not None:
                os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = old


class PostFailureTests(unittest.TestCase):
    """What a GitHub error does, before and after the review is posted."""

    def setUp(self):
        import json
        import tempfile
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        self.cfg = bugflow.load(checkout(dict(VALUES, review={"local": True})))
        self.marks = os.path.join(home, "me--demo", "reviews")
        self.dir = tempfile.mkdtemp()
        for sub in ("in", "review", "risk"):
            os.makedirs(os.path.join(self.dir, sub))
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": True, "rounds": 0}))
        review.write(os.path.join(self.dir, "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no\n")
        review.write(os.path.join(self.dir, "risk", "risk.md"), "low\n- wording\n")
        self.calls, self.refuse, self.checks, self.files = [], None, [RUN], []
        self.approved = [comment("me", "👍", "2026-01-01T00:00:00Z")]
        saved = (review.gh_text, review.gh)
        self.addCleanup(lambda: setattr(review, "gh_text", saved[0]) or setattr(review, "gh", saved[1]))
        review.gh_text = self.gh_text
        review.gh = via_rest(lambda *args: ([self.files] if args[1].endswith("/files") else [[]]) if args[0] == "api"
                             else {"comments": self.approved} if args[0] == "issue"
                             else {"headRefOid": "abc1234", "headRefName": "claude/bug-5-fix", "state": "OPEN",
                                   "mergeable": "MERGEABLE", "labels": [], "comments": [], "reviews": [],
                                   "commits": [{"committedDate": "2026-01-02T00:00:00Z"}],
                                   "statusCheckRollup": self.checks})

    def gh_text(self, *args, input=None):
        self.calls.append(" ".join(args) + (" <<< " + input if input else ""))
        if self.refuse and self.refuse in " ".join(args) + (input or ""):
            raise RuntimeError("GitHub said no")
        return ""

    def failures(self):
        return bugflow.review_failures(self.cfg, "abc1234")

    def test_merges(self):
        self.assertEqual(review.post(self.cfg, self.dir), "merged")
        self.assertTrue(bugflow.locally_reviewed(self.cfg, "abc1234"))

    def test_a_guarded_change_is_held_for_the_owner(self):
        self.files = [{"filename": ".github/workflows/test.yml", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        self.assertEqual(review.post(self.cfg, self.dir), "left held: it changes `.github/workflows/test.yml`")
        calls = "\n".join(self.calls)
        self.assertIn("pr edit 9 --repo me/demo --add-label hold", calls)
        self.assertIn("### ✋ Not merging automatically", calls)
        self.assertNotIn("pr merge", calls)

    def test_a_fix_of_a_broken_main_is_held_for_the_owner(self):
        pr = review.gh("pr", "view")
        review.gh = via_rest(lambda *args: (
            [[]] if args[0] == "api" else {"labels": [{"name": "broken-main"}]} if args[0] == "issue" else pr))
        self.assertEqual(review.post(self.cfg, self.dir),
                         "left held: it fixes a main that didn't build (`broken-main`), work no person approved")
        self.assertNotIn("pr merge", "\n".join(self.calls))

    def test_not_before_checks_pass(self):
        self.checks.append(RUN | {"name": "lint", "status": "IN_PROGRESS", "conclusion": ""})
        self.assertEqual(review.post(self.cfg, self.dir),
                         "left Checks still running: bugflow's runner merges it once they pass.")
        self.checks[-1] = RUN | {"name": "lint", "conclusion": "FAILURE"}
        self.assertEqual(review.post(self.cfg, self.dir), "left Failing checks: the bug fixer fixes them first.")
        self.assertNotIn("pr merge", "\n".join(self.calls))

    def test_the_fixers_low_risk_fix_says_it_merges(self):
        review.post(self.cfg, self.dir)
        calls = "\n".join(self.calls)
        self.assertIn("--add-label risk-low --remove-label risk-high,sensitive-area", calls)
        self.assertIn("merged automatically once its checks pass, unless it changes what's on screen (then it waits for "
                      "Sam's 👍), or it changes `.github/`", calls)

    def test_a_fix_on_screen_waits_for_a_thumbs_up(self):
        pr = review.gh("pr", "view")
        pr["labels"], pr["body"] = [{"name": "screenshots"}], SHOTS
        review.gh = via_rest(lambda *args: [[]] if args[0] == "api" else pr)
        self.assertEqual(review.post(self.cfg, self.dir), "left waiting for Sam's 👍: it changes what's on screen")
        self.assertNotIn("pr merge", "\n".join(self.calls))
        # The review says it's on screen, and the PR doesn't show it before and after: blocked.
        pr["labels"], pr["body"] = [], "The test data doesn't cover it.\n![after](https://x/after.png)"
        review.write(os.path.join(self.dir, "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** yes, without them\n")
        self.assertEqual(review.post(self.cfg, self.dir),
                         "left blocked: it changes what's on screen, but has no before/after screenshots")
        self.assertNotIn("pr merge", "\n".join(self.calls))

    def test_a_same_commit_re_review_waits_for_a_thumbs_up(self):
        """The fixer changed only the PR's description or screenshots, which it writes, since its last review: the
        summary is marked, and the fix waits for the owner's 👍 though it looks good, low risk, nothing on screen."""
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": True, "rounds": 0, "self": True,
             "again": True}))
        self.assertEqual(review.post(self.cfg, self.dir),
                         "left waiting for Sam's 👍: its review followed a change to its description, or no code change")
        summary = next(c for c in self.calls if bugflow.SUMMARY in c)
        self.assertIn(bugflow.REREVIEWED_MARK, summary)
        self.assertIn("A re-review after the fixer changed", summary)
        self.assertNotIn("pr merge", "\n".join(self.calls))
        # The merge gate reads the same mark from the PR.
        self.assertEqual(bugflow.thumbs_wait(set(), {"body": summary.split(" <<< ", 1)[1]}), "again")
        self.assertEqual(bugflow.thumbs_wait({bugflow.NO_SCREENSHOTS}, {"body": summary}), "screenshots")
        # The mark posted while #200's answers held fixes still holds a PR open since.
        self.assertEqual(bugflow.thumbs_wait(set(), {"body": f"{bugflow.SUMMARY}\n{bugflow.ANSWERED_MARK}\n"}), "again")
        closed = f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**Closed on an answer:** 1. The description\n"
        self.assertEqual(bugflow.thumbs_wait(set(), {"body": closed + "**On screen:** no\n"}), "again")
        self.assertIsNone(bugflow.thumbs_wait(set(), {"body": closed.replace("1. The description", "None.")
                                                      + "**On screen:** no\n"}))

    def test_a_good_review_with_findings_waits_for_a_thumbs_up(self):
        review.write(os.path.join(self.dir, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** looks good to "
                     "merge\n**Findings:**\n1. `a.py:3` small\n**On screen:** no\n")
        self.assertEqual(review.post(self.cfg, self.dir),
                         "left waiting for Sam's 👍: its review looks good but lists findings")
        self.assertNotIn("pr merge", "\n".join(self.calls))

    def test_work_the_owner_never_approved_is_held(self):
        self.approved = []
        self.assertEqual(review.post(self.cfg, self.dir), "left held: Sam never approved #5 with a 👍 or `/approve` there")
        self.assertNotIn("pr merge", "\n".join(self.calls))

    def test_another_pr_without_screenshots_fails_its_status(self):
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": False, "rounds": 0}))
        review.write(os.path.join(self.dir, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** looks good to "
                     "merge\n**Findings:** None.\n**On screen:** yes, without them\n")
        self.assertEqual(review.post(self.cfg, self.dir), "left blocked: it needs before/after screenshots")
        calls = "\n".join(self.calls)
        self.assertIn(f"-f state=failure -f context=Claude review -f description={bugflow.SHOTS_BLOCKED}", calls)
        self.assertIn("--add-label needs-screenshots", calls)
        self.assertIn("add them to the description, then comment `/review`", calls)

    def test_the_label_comes_off_another_pr_once_its_clear(self):
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": False, "rounds": 0}))
        pr = review.gh("pr", "view")
        pr["labels"] = [{"name": "needs-screenshots"}]
        review.gh = via_rest(lambda *args: [[]] if args[0] == "api" else pr)
        for screen, body, refuse, result in [
                ("yes", SHOTS, None, "left not the fixer's"), ("no", "", None, "left not the fixer's"),
                ("no", "", "--remove-label needs-screenshots", "left not the fixer's"),  # refused: the review goes on
                ("maybe", "", None, "left blocked: it needs before/after screenshots")]:  # not said: it stays
            self.calls.clear()
            pr["body"], self.refuse = body, refuse
            review.write(os.path.join(self.dir, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** looks good to "
                         f"merge\n**Findings:** None.\n**On screen:** {screen}\n")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(review.post(self.cfg, self.dir), result, screen)
            calls = "\n".join(self.calls)
            self.assertEqual("--remove-label needs-screenshots" in calls, screen != "maybe")
            self.assertIn("-f state=" + ("failure" if screen == "maybe" else "success"), calls)

    def test_another_pr_is_rated_but_never_merged(self):
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": False, "rounds": 0}))
        self.assertEqual(review.post(self.cfg, self.dir), "left not the fixer's")
        calls = "\n".join(self.calls)
        self.assertIn("--add-label risk-low --remove-label risk-high,sensitive-area", calls)
        self.assertIn("### 🛡 Risk (Claude): low", calls)
        self.assertIn("For information: only the bug fixer's PRs merge by themselves.", calls)
        self.assertNotIn("merged automatically", calls)
        self.assertNotIn("pr merge", calls)

    def test_a_label_github_refuses_on_another_pr_doesnt_lose_the_findings(self):
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": False, "rounds": 1}))
        review.write(os.path.join(self.dir, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n")
        self.refuse = "--add-label risk-"
        self.assertEqual(review.post(self.cfg, self.dir), "findings 1")
        self.assertIn("### 🛡 Risk (Claude): low", "\n".join(self.calls))

    def test_a_label_github_refuses_on_the_fixers_pr_stops_it(self):
        self.refuse = "--add-label risk-"
        self.assertTrue(review.post(self.cfg, self.dir).startswith("left couldn't finish after posting the review"))
        self.assertNotIn("pr merge", "\n".join(self.calls))

    def test_a_guarded_fix_on_screen_is_held_not_offered_for_a_thumbs_up(self):
        pr = review.gh("pr", "view")
        pr["labels"] = [{"name": "screenshots"}]
        files = [{"filename": ".github/workflows/test.yml", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        review.gh = via_rest(lambda *args: ([files] if args[1].endswith("/files") else [[]]) if args[0] == "api"
                             else pr)
        self.assertEqual(review.post(self.cfg, self.dir), "left held: it changes `.github/workflows/test.yml`")
        self.assertIn("This fix's review looks good, but it changes", "\n".join(self.calls))

    def test_a_high_risk_fix_waits(self):
        review.write(os.path.join(self.dir, "risk", "risk.md"), "high\n- touches the store\n")
        self.assertEqual(review.post(self.cfg, self.dir), "left high risk")
        calls = "\n".join(self.calls)
        self.assertIn("--add-label risk-high --remove-label risk-low,sensitive-area", calls)
        self.assertIn("It waits for Sam to merge.", calls)
        self.assertNotIn("pr merge", calls)

    def test_a_sensitive_area_fix_waits_but_isnt_called_high(self):
        review.write(os.path.join(self.dir, "risk", "risk.md"), "sensitive\n- changes the runner; no problem found\n")
        self.refuse = "label create"  # there already
        self.assertEqual(review.post(self.cfg, self.dir), "left sensitive area")
        calls = "\n".join(self.calls)
        self.assertIn("--add-label sensitive-area --remove-label risk-high,risk-low", calls)
        self.assertIn("### 🛡 Risk (Claude): sensitive area\n- changes the runner", calls)
        self.assertIn("It waits for Sam to merge.", calls)
        self.assertNotIn("pr merge", calls)

    def test_a_failed_merge_leaves_the_review_standing(self):
        self.refuse = "pr merge"
        self.assertTrue(review.post(self.cfg, self.dir).startswith("left couldn't merge: "))
        self.assertEqual(self.failures(), 0)
        self.assertIn("state=success", " ".join(self.calls))
        self.assertNotIn("state=error", " ".join(self.calls))

    def test_a_merge_note_github_refuses_still_says_merged(self):
        self.refuse = "Merged automatically"
        self.assertEqual(review.post(self.cfg, self.dir), "merged (its note didn't post)")
        self.assertEqual(self.failures(), 0)

    def test_an_error_after_posting_isnt_a_failed_review(self):
        self.refuse = "Risk (Claude)"
        self.assertTrue(review.post(self.cfg, self.dir).startswith("left couldn't finish after posting the review"))
        self.assertEqual(self.failures(), 0)
        self.assertNotIn("state=error", " ".join(self.calls))

    RESET = "gh pr comment 9: Post: read: connection reset by peer"

    def dropping(self, what, times, arrives=False):
        """GitHub drops the connection the first `times` calls that have `what` in them, after taking the call if it
        `arrives`; every comment it takes is on the PR from then on."""
        self.comments, left, waits = [], [times], []
        pr = dict(review.gh("pr", "view"), author={"login": "me"}, isCrossRepository=False)
        ready = comment("me", f"{bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/9", "2026-01-01T00:00:00Z")

        def gh(*args):
            if args[0] == "api":
                return [self.files] if args[1].endswith("/files") else [[]]
            if args[0] == "issue":
                return {"comments": self.comments if args[2] == "9" else self.approved + [ready]}
            return dict(pr, comments=self.comments)

        def gh_text(*args, input=None):
            said = " ".join(args) + (input or "")
            dropped = what in said and left[0] > 0
            left[0] -= dropped
            posts = args[:2] in (("pr", "comment"), ("api", "repos/me/demo/issues/9/comments"))
            if posts and (arrives or not dropped):
                now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                self.comments.append(comment("me", input, now))
            self.calls.append(said)
            if dropped:
                raise RuntimeError(self.RESET)
            return ""

        review.gh, review.gh_text = via_rest(gh), gh_text
        sleep = review.time.sleep
        review.time.sleep = waits.append
        self.addCleanup(lambda: setattr(review.time, "sleep", sleep))
        return waits

    def rated(self):
        return [c for c in self.comments if bugflow.RISK in c["body"]]

    def test_a_dropped_connection_is_tried_again(self):
        waits = self.dropping("### 🛡 Risk", 1)
        self.assertEqual(review.post(self.cfg, self.dir), "merged")
        self.assertEqual((len(self.rated()), waits), (1, [bugflow.GH_WAITS[0]]))
        self.assertIsNone(bugflow.unfinished(self.cfg, "abc1234"))

    def test_a_comment_that_got_there_isnt_posted_twice(self):
        for what in ("### 🛡 Risk", bugflow.SUMMARY):
            self.dropping(what, 1, arrives=True)
            self.assertEqual(review.post(self.cfg, self.dir), "merged")
            self.assertEqual(len([c for c in self.comments if what in c["body"]]), 1, what)

    def test_what_couldnt_be_posted_is_finished_at_a_later_check(self):
        for what in ("### 🛡 Risk", "statuses/", "--add-label risk-"):
            self.dropping(what, 3)
            self.calls.clear()
            self.assertTrue(review.post(self.cfg, self.dir).startswith("left couldn't finish after posting"), what)
            self.assertEqual((self.failures(), self.rated()), (0, []))
            self.assertEqual(bugflow.unfinished(self.cfg, "abc1234")["tries"], 0)
            self.assertEqual(review.finish_later(self.cfg, 5), "#5: posted PR #9's risk rating (low)")
            self.assertEqual(len(self.rated()), 1)
            self.assertIn("state=success", " ".join(self.calls))
            self.assertIsNone(bugflow.unfinished(self.cfg, "abc1234"))
            self.assertEqual(review.finish_later(self.cfg, 5), "#5: nothing left to post")

    def test_graphqls_limit_used_up_leaves_only_the_rest_to_post(self):
        """The summary goes up over REST, so the review stands; what needs gh pr waits for the finish job, with no
        second review or risk check."""
        self.dropping("nothing", 0)
        rest = review.gh_text

        def limited(*args, input=None):
            if args[0] == "pr":
                raise RuntimeError(f"gh {' '.join(args[:3])}: GraphQL: API rate limit already exceeded for user ID 1.")
            return rest(*args, input=input)
        review.gh_text = limited
        self.assertTrue(review.post(self.cfg, self.dir).startswith("left couldn't finish after posting"))
        self.assertEqual((self.failures(), len(self.comments), self.rated()), (0, 1, []))
        self.assertTrue(bugflow.locally_reviewed(self.cfg, "abc1234"))
        review.gh_text = rest
        self.assertEqual(review.finish_later(self.cfg, 5), "#5: posted PR #9's risk rating (low)")
        self.assertEqual(len(self.rated()), 1)

    def test_a_later_review_has_the_last_word(self):
        self.dropping("### 🛡 Risk", 3)
        review.post(self.cfg, self.dir)
        self.comments.append(dict(LOOKS_GOOD, createdAt="2099-01-01T00:00:00Z"))
        self.calls.clear()
        self.assertEqual(review.finish_later(self.cfg, 5), "#5: PR #9 has a later review")
        self.assertEqual((self.calls, bugflow.unfinished(self.cfg, "abc1234")), ([], None))

    def test_only_a_refusal_counts_against_finishing(self):
        self.dropping("### 🛡 Risk", 6)
        review.post(self.cfg, self.dir)
        with self.assertRaises(RuntimeError):
            review.finish_later(self.cfg, 5)
        self.assertEqual(bugflow.unfinished(self.cfg, "abc1234")["tries"], 0)
        review.gh_text = self.gh_text
        self.refuse = "Risk (Claude)"
        with self.assertRaises(RuntimeError):
            review.finish_later(self.cfg, 5)
        self.assertEqual(bugflow.unfinished(self.cfg, "abc1234")["tries"], 1)

    def test_the_fixers_own_review_is_posted_as_its_own(self):
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": True, "rounds": 0, "self": True}))
        self.assertEqual(review.post(self.cfg, self.dir), "merged")
        summary = next(c for c in self.calls if bugflow.SUMMARY in c)
        self.assertIn(bugflow.SELF_MARK, summary)
        self.assertIn("Reviewed in the bug fixer's session before it pushed", summary)
        # Its findings go to the owner, not back to the fixer, which weighed them before pushing.
        review.write(os.path.join(self.dir, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n")
        self.assertEqual(review.post(self.cfg, self.dir), "left findings the fixer weighed before pushing")

    def test_a_summary_github_refuses_is_counted(self):
        self.refuse = "Review (Claude)"
        self.assertTrue(review.post(self.cfg, self.dir).startswith("failed couldn't post"))
        self.assertEqual(self.failures(), 1)
        self.assertFalse(bugflow.locally_reviewed(self.cfg, "abc1234"))
        self.assertIn("state=error", " ".join(self.calls))


def rest_pr(pr):
    """A review.gh answering REST's reads of `pr`, an open PR, as it is when asked: nothing else."""
    def gh(*args):
        path = args[1] if args[:1] == ("api",) else ""
        if path.startswith("repos/me/demo/pulls?state=open&head=me:claude/"):
            return [{key: pr[key] for key in ("number", "title", "body")}]
        if path.startswith(f"repos/me/demo/issues/{pr['number']}/comments"):
            return [[{"user": {"login": c["author"]["login"]}, "body": c["body"], "created_at": c["createdAt"]}
                     for c in pr["comments"]]]
        if path == f"repos/me/demo/pulls/{pr['number']}/comments":
            return [[]]
        raise AssertionError(f"unexpected gh {args}")
    return gh


class SelfReviewTests(unittest.TestCase):
    """The fixer's own review: its inputs, from a real branch."""

    def setUp(self):
        import subprocess
        import tempfile
        self.work = checkout(dict(VALUES, review={"local": True}))
        run = lambda *args: subprocess.run(["git", "-C", self.work, *args], check=True, capture_output=True)  # noqa: E731
        self.run = run
        run("init", "-q", "-b", "main")
        run("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "config")
        run("update-ref", "refs/remotes/origin/main", "HEAD")
        run("switch", "-qc", "claude/bug-5-x")
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 1\n")
        run("add", "-A")
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "Fix the thing", "-m", "Because.")
        self.root = tempfile.mkdtemp()
        # Not the log of a fixer session running these tests.
        session = os.environ.pop("BUGFLOW_SESSION_LOG", None)
        if session is not None:
            self.addCleanup(os.environ.update, BUGFLOW_SESSION_LOG=session)
        saved = review.gh
        self.addCleanup(lambda: setattr(review, "gh", saved))
        review.gh = lambda *args: []  # no PR yet

    def sha(self):
        return review.git(self.work, "rev-parse", "HEAD").strip()

    def test_a_lock_another_git_holds_is_waited_out(self):
        """A ref the fix going beside the review holds locked: its fetch waits, not failing the review."""
        import threading
        import time
        lock = os.path.join(self.work, ".git", "refs", "bugflow", "x.lock")
        os.makedirs(os.path.dirname(lock))
        open(lock, "w").close()
        threading.Timer(1.5, os.remove, [lock]).start()
        started = time.time()
        review.git(self.work, "update-ref", "refs/bugflow/x", "HEAD")
        self.assertGreater(time.time() - started, 1)
        self.assertEqual(review.git(self.work, "rev-parse", "refs/bugflow/x").strip(), self.sha())
        # Anything else fails at once.
        with self.assertRaises(RuntimeError):
            review.git(self.work, "rev-parse", "--verify", "no-such-ref")

    def test_prepare_while_graphqls_limit_is_used_up(self):
        """The runner's review of a push reads everything over REST: the session that pushed may have spent GraphQL's
        limit, which gh issue and gh pr go through."""
        import tempfile
        import time
        home = tempfile.mkdtemp()
        env = mock.patch.dict(os.environ, BUGFLOW_HOME=home)
        env.start()
        self.addCleanup(env.stop)
        with open(bugflow.rate_file("graphql"), "w") as f:
            f.write(f"{int(time.time()) + 600}\n")
        self.assertTrue(bugflow.rate_wait("graphql"))
        self.run("remote", "add", "origin", self.work)
        self.run("update-ref", "refs/pull/9/head", "HEAD")
        here = {"repo": {"full_name": "me/demo"}}
        pr = {"number": 9, "state": "open", "merged_at": None, "draft": False, "title": "Fix", "body": "Bug #5",
              "user": {"login": "me"}, "head": dict(here, sha=self.sha()), "base": here, "labels": [{"name": "fixer"}]}
        ready = f"{bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/9"
        said = {"user": {"login": "me"}, "body": "Looks odd", "created_at": "2026-01-02T00:00:00Z"}

        def gh(*args):
            resource = bugflow.api_of(args)
            if bugflow.rate_wait(resource):
                raise bugflow.RateLimited(resource, bugflow.rate_wait(resource))
            return {"repos/me/demo-bugs/issues/5/comments": [[dict(said, body=ready)]], "repos/me/demo/pulls/9": pr,
                    "repos/me/demo/issues/9/comments": [[said]], "repos/me/demo/pulls/9/comments": [[]],
                    }[args[1].partition("?")[0]]
        review.gh = gh
        calls = []
        self.addCleanup(setattr, review, "gh_text", review.gh_text)
        review.gh_text = lambda *args, input=None: calls.append(args) or ""
        cfg = bugflow.load(self.work)
        d = review.prepare(cfg, 5, self.root)
        self.assertEqual(review.read(os.path.join(d, "reason")), f"#5: review of PR #9 at {self.sha()[:7]}")
        text = review.read(os.path.join(d, "in", "pr.md"))
        for part in ("# Fix\n", "Bug #5", "### me, 2026-01-02T00:00:00Z\nLooks odd"):
            self.assertIn(part, text)
        meta = json.loads(review.read(os.path.join(d, "meta.json")))
        self.assertEqual((meta["pr"], meta["sha"], meta["fixer"]), ("9", self.sha(), True))
        self.assertEqual([bugflow.api_of(args) for args in calls], ["core"])   # the pending status
        # What isn't for review is told from REST's fields too.
        for change, why in (({"draft": True}, "a draft"), ({"state": "closed"}, "closed"),
                            ({"state": "closed", "merged_at": "2026-01-03T00:00:00Z"}, "merged"),
                            ({"user": {"login": "them"}}, "isn't the owner's"),
                            ({"head": {"sha": self.sha(), "repo": {"full_name": "them/demo"}}}, "isn't the owner's")):
            with self.subTest(change=change), mock.patch.dict(pr, change), self.assertRaisesRegex(review.Skip, why):
                review.prepare(cfg, 5, self.root)

    def test_before_the_pr(self):
        import time
        cfg = bugflow.load(self.work)
        task = review.self_review(cfg, self.work, self.root)
        d = os.path.join(self.root, f"self-{self.sha()}")
        prompt = os.path.join(d, "review.prompt")
        self.assertEqual(task, review.REVIEWER_TASK.format(prompt=prompt))
        text = review.read(prompt)
        # A checkout of its own: the fixer verifies and takes its shots in the worktree meanwhile.
        head = os.path.join(d, "head")
        self.assertIn(f"`{head}` is a checkout of the PR's head", text)
        self.assertEqual(review.read(os.path.join(head, "app.py")), "x = 1\n")
        self.assertEqual(review.git(head, "rev-parse", "HEAD").strip(), self.sha())
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 'shot'  # BUGFLOW-SHOT\n")
        self.assertEqual(review.read(os.path.join(head, "app.py")), "x = 1\n")
        # Prepared again for the same commit: a fresh checkout, not a failure on the one there.
        self.run("checkout", "--", "app.py")
        review.self_review(cfg, self.work, self.root)
        self.assertTrue(os.path.isfile(os.path.join(head, "app.py")))
        # A day on, its checkout goes; the review's answer stays.
        old = time.time() - 2 * 86400
        os.utime(d, (old, old))
        review.tidy(self.work, self.root)
        self.assertFalse(os.path.exists(head))
        self.assertTrue(os.path.isdir(os.path.join(d, "review")))
        self.assertNotIn(head, review.git(self.work, "worktree", "list"))
        self.assertIn("not opened yet", text)
        # The fixer takes its screenshots meanwhile: the reviewer isn't asked whether there are any.
        self.assertIn("**On screen:** yes / no; then what changes", text)
        self.assertIn("Don't say whether there are screenshots", text)
        self.assertNotIn("without them", text)
        self.assertNotIn("description must show the change", text)
        self.assertIs(bugflow.screen_said({"body": "**On screen:** yes; the settings row"}), True)  # as that line answers it
        # comments.json in a file, the summary as the reviewer's report: Claude Code refuses a subagent's Write of one.
        self.assertIn(os.path.join(d, "review") + "/comments.json", text)
        self.assertIn("The summary, as your final report:", text)
        self.assertNotIn("summary.md", text)
        self.assertIn("## Fix the thing", review.read(os.path.join(d, "in", "pr.md")))
        self.assertIn("+x = 1", review.read(os.path.join(d, "in", "diff.patch")))
        self.assertFalse(os.path.exists(os.path.join(d, "in", "since.patch")))

    def test_a_second_round_sees_the_first(self):
        cfg = bugflow.load(self.work)
        first = self.sha()
        review.self_review(cfg, self.work, self.root)
        review.write(os.path.join(self.root, f"self-{first}", "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. app.py:1 x is wrong\n")
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 2\n")
        self.run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "Review: x")
        review.self_review(cfg, self.work, self.root, first[:7])
        d = os.path.join(self.root, f"self-{self.sha()}")
        prompt = os.path.join(d, "review.prompt")
        self.assertIn(f"a re-review: the last review looked at {first[:7]}", review.read(prompt))
        self.assertIn("x is wrong", review.read(os.path.join(d, "in", "earlier.md")))
        self.assertIn("+x = 2", review.read(os.path.join(d, "in", "since.patch")))

    def merged_main(self, ours, theirs, resolved):
        """since.patch after a review of `ours` in app.py, then a merge of a main with `theirs` and a file of its own."""
        def commit(text, *more):
            for name, body in [("app.py", text), *more]:
                review.write(os.path.join(self.work, name), body)
            self.run("add", "-A")
            self.run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")

        middle = "".join(f"line {n}\n" for n in range(9))
        self.run("switch", "-q", "main")
        commit("top\n" + middle + "end\n")
        self.run("update-ref", "refs/remotes/origin/main", "HEAD")
        self.run("switch", "-qC", "claude/bug-5-x")
        commit(ours.format(middle))
        last = self.sha()
        self.run("switch", "-q", "main")
        commit(theirs.format(middle), ("episodes.py", "main's feature\n"))
        self.run("update-ref", "refs/remotes/origin/main", "HEAD")
        self.run("switch", "-q", "claude/bug-5-x")
        review.git(self.work, "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "--no-commit", "main",
                   check=False)
        commit(resolved.format(middle))
        cfg = bugflow.load(self.work)
        os.makedirs(os.path.join(self.root, f"self-{last}", "review"))
        review.write(os.path.join(self.root, f"self-{last}", "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n")
        review.self_review(cfg, self.work, self.root, last)
        d = os.path.join(self.root, f"self-{self.sha()}", "in")
        self.assertNotIn("episodes.py", review.read(os.path.join(d, "diff.patch")))
        return review.read(os.path.join(d, "since.patch"))

    def test_what_a_merge_brought_from_main_isnt_the_prs(self):
        self.assertEqual(self.merged_main("ours\n{}end\n", "top\n{}theirs\n", "ours\n{}theirs\n"), "")

    def test_a_merge_of_main_shows_how_its_conflict_was_resolved(self):
        since = self.merged_main("ours\n{}end\n", "theirs\n{}end\n", "both\n{}end\n")
        self.assertNotIn("episodes.py", since)
        for line in ("-<<<<<<< ", "-ours\n", "-theirs\n", "+both\n"):
            self.assertIn(line, since)

    def test_a_second_round_finds_the_first_summary_in_the_sessions_stream(self):
        """The first round's reviewer returned its summary as its report: self-review takes it from the session's log
        (BUGFLOW_SESSION_LOG), as prepare would, and the second round sees its findings."""
        import json
        cfg = bugflow.load(self.work)
        first = self.sha()
        task = review.self_review(cfg, self.work, self.root)
        summary = f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. app.py:1 x is wrong\n"
        log = os.path.join(self.root, "session.jsonl")
        review.write(log, "\n".join(json.dumps(e) for e in [
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": "a1", "name": "Agent",
                 "input": {"subagent_type": "bugflow-reviewer", "prompt": task}}]}},
            {"type": "assistant", "parent_tool_use_id": "a1", "message": {"content": [
                {"type": "tool_use", "id": "h1", "name": "SubagentHandback", "input": {"message": summary}}]}},
        ]) + "\n")
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 2\n")
        self.run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "Review: x")
        self.addCleanup(os.environ.pop, "BUGFLOW_SESSION_LOG", None)
        os.environ["BUGFLOW_SESSION_LOG"] = log
        review.self_review(cfg, self.work, self.root, first[:7])
        d = os.path.join(self.root, f"self-{self.sha()}")
        self.assertIn(f"a re-review: the last review looked at {first[:7]}", review.read(os.path.join(d, "review.prompt")))
        self.assertIn("x is wrong", review.read(os.path.join(d, "in", "earlier.md")))
        self.assertEqual(review.read(os.path.join(self.root, f"self-{first}", "review", "summary.md")), summary)

    def test_a_second_round_takes_a_first_summary_with_a_local_path(self):
        """Only fed back to the next round's reviewer here, never posted: a path on this Mac in it doesn't drop it.
        One that isn't taken says why."""
        import contextlib
        import io
        import json
        cfg = bugflow.load(self.work)
        first = self.sha()
        task = review.self_review(cfg, self.work, self.root)
        summary = f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. ~/.claude is read\n"
        log = os.path.join(self.root, "session.jsonl")
        agent = {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
            {"type": "tool_use", "id": "a1", "name": "Agent", "input": {"subagent_type": "bugflow-reviewer", "prompt": task}}]}}
        report = {"type": "assistant", "parent_tool_use_id": "a1", "message": {"content": [
            {"type": "tool_use", "id": "h1", "name": "SubagentHandback", "input": {"message": summary}}]}}
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 2\n")
        self.run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "Review: x")
        self.addCleanup(os.environ.pop, "BUGFLOW_SESSION_LOG", None)
        os.environ["BUGFLOW_SESSION_LOG"] = log
        own = os.path.join(self.root, f"self-{first}", "review")
        review.write(log, json.dumps(agent) + "\n" + json.dumps(report) + "\n")
        self.assertEqual(review.not_the_reviewers(log, own), "its summary names a path on this Mac")
        review.self_review(cfg, self.work, self.root, first[:7])
        d = os.path.join(self.root, f"self-{self.sha()}")
        self.assertIn("~/.claude is read", review.read(os.path.join(d, "in", "earlier.md")))
        # A report with no summary: a first review, and the fixer is told why.
        os.remove(os.path.join(own, "summary.md"))
        report["message"]["content"][0]["input"]["message"] = "Done."
        review.write(log, json.dumps(agent) + "\n" + json.dumps(report) + "\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            review.self_review(cfg, self.work, self.root, first[:7])
        self.assertIn("the first review of this change", review.read(os.path.join(d, "review.prompt")))
        self.assertIn("no summary from a bugflow-reviewer subagent", err.getvalue())

    def test_a_round_with_no_commit_reviews_the_same_commit(self):
        """The fixer fixed a finding in the PR's description or screenshots, so there's no new commit: the next round
        reviews the head again, with the last review's findings, as a re-review, marked to wait for the owner."""
        cfg = bugflow.load(self.work)
        sha = self.sha()
        review.self_review(cfg, self.work, self.root)
        d = os.path.join(self.root, f"self-{sha}")
        self.assertFalse(os.path.exists(os.path.join(d, "again")))
        review.write(os.path.join(d, "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. The description is stale\n")
        review.write(os.path.join(d, "review", "comments.json"),
                     json.dumps([{"path": "app.py", "line": 1, "body": "x can be None"}]))
        task = review.self_review(cfg, self.work, self.root, sha[:7])
        self.assertEqual(task, review.REVIEWER_TASK.format(prompt=os.path.join(d, "review.prompt")))
        earlier = review.read(os.path.join(d, "in", "earlier.md"))
        self.assertIn("The description is stale", earlier)
        self.assertIn("`app.py:1`: x can be None", earlier)
        self.assertIn("a re-review of the same commit", review.read(os.path.join(d, "review.prompt")))
        self.assertNotIn("yes, without them", review.read(os.path.join(d, "review.prompt")))  # no PR to have them
        self.assertEqual(review.read(os.path.join(d, "in", "since.patch")), "")
        # The last review's answer went with its directory: this round's reviewer starts with none.
        self.assertEqual(os.listdir(os.path.join(d, "review")), [])
        self.assertEqual(review.read(os.path.join(d, "head", "app.py")), "x = 1\n")
        self.assertTrue(os.path.exists(os.path.join(d, "again")))
        self.assertTrue(os.path.exists(os.path.join(d, "held")))
        # A commit after it (a verify failure fixed, say), reviewed naming it: held too, not `again`.
        review.write(os.path.join(d, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n")
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 2\n")
        self.run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "Fix the verify")
        review.self_review(cfg, self.work, self.root, sha)
        later = os.path.join(self.root, f"self-{self.sha()}")
        self.assertTrue(os.path.exists(os.path.join(later, "held")))
        self.assertFalse(os.path.exists(os.path.join(later, "again")))

    def test_a_same_commit_round_is_held_without_its_earlier_summary(self):
        """The head named as <since> but its review's summary not found (not taken from the session's stream): a first
        review of it, but still held, as a round with no code change always is."""
        cfg = bugflow.load(self.work)
        sha = self.sha()
        review.self_review(cfg, self.work, self.root)
        review.self_review(cfg, self.work, self.root, sha)
        d = os.path.join(self.root, f"self-{sha}")
        self.assertFalse(os.path.exists(os.path.join(d, "again")))
        self.assertTrue(os.path.exists(os.path.join(d, "held")))

    def test_a_round_that_changed_the_prs_text_is_held(self):
        """A round that fixed code and also changed the PR's title or description: the next review reads the PR's text
        as the fixer wrote it, so it's marked `held` (prepare holds it for the owner's 👍). A change in the PR's
        comments, which others add, isn't one."""
        cfg = bugflow.load(self.work)
        pr = {"number": 9, "title": "Fix x", "body": "Old description", "comments": []}
        review.gh = rest_pr(pr)

        def commit(text):
            with open(os.path.join(self.work, "app.py"), "w") as f:
                f.write(text)
            self.run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "Fix the finding")
            return self.sha()

        def reviewed(sha):
            review.write(os.path.join(self.root, f"self-{sha}", "review", "summary.md"),
                         f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. app.py:1 x\n")

        first = self.sha()
        review.self_review(cfg, self.work, self.root)
        d = os.path.join(self.root, f"self-{first}")
        self.assertEqual(review.read(os.path.join(d, "in", "told.md")), "# Fix x\n\nOld description\n")
        self.assertFalse(os.path.exists(os.path.join(d, "held")))
        reviewed(first)
        second = commit("x = 2\n")
        pr["body"] = "New description"
        review.self_review(cfg, self.work, self.root, first)
        d = os.path.join(self.root, f"self-{second}")
        self.assertTrue(os.path.exists(os.path.join(d, "held")))
        self.assertFalse(os.path.exists(os.path.join(d, "again")))
        # A round after it, its text unchanged: held all the same, built on a held review.
        reviewed(second)
        third = commit("x = 3\n")
        review.self_review(cfg, self.work, self.root, second)
        self.assertTrue(os.path.exists(os.path.join(self.root, f"self-{third}", "held")))
        # A later session's first review (no <since>), after the fixer changed the PR's description: it builds on the
        # last review posted (its commit in the summary on the PR), so it's held.
        pr["comments"] = [{"author": {"login": "me"}, "createdAt": "",
                           "body": f"{review.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n"
                                   f"**Reviewed:** `{third}`\n"}]
        os.remove(os.path.join(self.root, f"self-{third}", "held"))
        fourth = commit("x = 4\n")
        pr["body"] = "Newer description"
        review.self_review(cfg, self.work, self.root)
        self.assertTrue(os.path.exists(os.path.join(self.root, f"self-{fourth}", "held")))
        # ...and not when the text is as that review read it.
        review.write(os.path.join(self.root, f"self-{third}", "in", "told.md"), review.told_text(pr))
        review.self_review(cfg, self.work, self.root)
        self.assertFalse(os.path.exists(os.path.join(self.root, f"self-{fourth}", "held")))
        # A branch never held, its text unchanged and a comment added (others write those): not held.
        os.remove(os.path.join(self.root, f"self-{second}", "held"))
        pr["comments"] = [{"author": {"login": "someone"}, "body": "hi", "createdAt": ""}]
        review.self_review(cfg, self.work, self.root, second)
        self.assertFalse(os.path.exists(os.path.join(self.root, f"self-{third}", "held")))

    def test_a_reviewed_commit_reviewed_again_unnamed_is_the_same_commit_again(self):
        """Another review of a commit that has one, with no <since>: never a first review that wipes its findings,
        but the same commit again. One stopped before its verdict is done again as a first review, saying why."""
        cfg = bugflow.load(self.work)
        sha = self.sha()
        d = os.path.join(self.root, f"self-{sha}")
        review.self_review(cfg, self.work, self.root)
        review.write(os.path.join(d, "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. app.py:1 x can be None\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            review.self_review(cfg, self.work, self.root)
        self.assertIn("was reviewed already", err.getvalue())
        self.assertIn("x can be None", review.read(os.path.join(d, "in", "earlier.md")))
        self.assertTrue(os.path.exists(os.path.join(d, "again")))
        # Stopped before its verdict (its stream has none): a first review, and the fixer is told why.
        log = os.path.join(self.root, "session.jsonl")
        review.write(log, "")
        self.addCleanup(os.environ.pop, "BUGFLOW_SESSION_LOG", None)
        os.environ["BUGFLOW_SESSION_LOG"] = log
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            task = review.self_review(cfg, self.work, self.root)
        self.assertIn("the first review of this change", review.read(os.path.join(d, "review.prompt")))
        self.assertIn(f"no earlier review of {sha[:7]} is taken", err.getvalue())
        self.assertFalse(os.path.exists(os.path.join(d, "again")))
        # Its verdict only in the session's stream, as the reviewer's report: found there.
        review.write(log, "\n".join(json.dumps(e) for e in [
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": "a1", "name": "Agent",
                 "input": {"subagent_type": "bugflow-reviewer", "prompt": task}}]}},
            {"type": "assistant", "parent_tool_use_id": "a1", "message": {"content": [
                {"type": "tool_use", "id": "h1", "name": "SubagentHandback", "input": {"message":
                    f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. app.py:1 y is stale\n"}}]}},
        ]) + "\n")
        review.self_review(cfg, self.work, self.root)
        self.assertIn("y is stale", review.read(os.path.join(d, "in", "earlier.md")))
        self.assertTrue(os.path.exists(os.path.join(d, "again")))

    def test_screenshots_are_asked_about_only_on_the_same_commit_of_an_open_pr(self):
        cfg = bugflow.load(self.work)
        pr = {"number": 9, "title": "Fix x", "body": "Body", "comments": []}
        review.gh = rest_pr(pr)
        sha = self.sha()
        prompt = os.path.join(self.root, f"self-{sha}", "review.prompt")
        review.self_review(cfg, self.work, self.root)  # code to push
        self.assertNotIn("yes, without them", review.read(prompt))
        review.write(os.path.join(self.root, f"self-{sha}", "review", "summary.md"),
                     f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:** 1. The description is stale\n")
        review.self_review(cfg, self.work, self.root, sha)  # only the PR's description or screenshots changed
        self.assertIn("**On screen:** yes, with before and after screenshots / yes, without them / no;",
                      review.read(prompt))
        self.assertIn("description must show the change", review.read(prompt))

    def test_a_spent_graphql_limit_doesnt_stop_it(self):
        """Its reads of the open PR are REST's, through the real gh, which refuses GraphQL's while the limit's held."""
        import subprocess
        import tempfile
        import time
        from unittest import mock
        home = tempfile.mkdtemp()
        comments = [[{"user": {"login": "me"}, "body": "Use a sheet", "created_at": "2027-01-01T00:00:00Z"}]]
        answers = {"pulls?state=open": [{"number": 9, "title": "Fix x", "body": None}],
                   "issues/9/comments": comments, "pulls/9/comments": [[]]}
        real = subprocess.run

        def run(command, **kwargs):
            if command[0] != "gh":
                return real(command, **kwargs)
            found = next(answer for part, answer in answers.items() if part in command[2])
            return subprocess.CompletedProcess(command, 0, json.dumps(found), "")

        review.gh = bugflow.gh
        with mock.patch.dict(os.environ, BUGFLOW_HOME=home), mock.patch.object(subprocess, "run", run):
            with open(bugflow.rate_file("graphql"), "w") as f:
                f.write(str(int(time.time()) + 300))
            self.assertTrue(bugflow.rate_wait("graphql"))
            review.self_review(bugflow.load(self.work), self.work, self.root)
        pr = review.read(os.path.join(self.root, f"self-{self.sha()}", "in", "pr.md"))
        self.assertIn("# Fix x", pr)
        self.assertIn("Use a sheet", pr)

    def test_uncommitted_work_is_refused(self):
        with open(os.path.join(self.work, "app.py"), "w") as f:
            f.write("x = 3\n")
        with self.assertRaises(review.Skip):
            review.self_review(bugflow.load(self.work), self.work, self.root)


class ReviewerWroteTests(unittest.TestCase):
    """Whether the fixer's stream shows its reviewer wrote the answer that's there."""

    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.own = os.path.join(self.d, "review")
        os.makedirs(self.own)
        self.summary = f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n"
        review.write(os.path.join(self.own, "summary.md"), self.summary)
        self.log = os.path.join(self.d, "log.jsonl")
        # As the fixer passes the line self-review printed, give or take backticks around the path.
        self.prompt = review.REVIEWER_TASK.format(prompt=f"`{self.d}/review.prompt`")

    def stream(self, *events):
        import json
        review.write(self.log, "\n".join(json.dumps(e) for e in events) + "\n")

    def agent(self, prompt=None, kind="bugflow-reviewer"):
        return {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
            {"type": "tool_use", "id": "a1", "name": "Agent",
             "input": {"subagent_type": kind, "prompt": prompt or self.prompt}}]}}

    def call(self, name, content, parent="a1"):
        return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [
            {"type": "tool_use", "id": "w" + name, "name": "Write",
             "input": {"file_path": os.path.join(self.own, name), "content": content}}]}}

    def result(self, name, parent="a1", error=False):
        return {"type": "user", "parent_tool_use_id": parent, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "w" + name, "is_error": error, "content": "File created"}]}}

    def write(self, name, content, parent="a1"):
        """A Write and its result, as one event each would be: returned as a pair, spread into stream()."""
        return self.call(name, content, parent), self.result(name, parent)

    def refused(self, name, content, parent="a1"):
        """A Write Claude Code refuses, as it does a subagent's report file."""
        error = ("<tool_use_error>Subagents should return findings as text, not write report files. Include this "
                 "content in your final response instead.</tool_use_error>")
        result = self.result(name, parent, error=True)
        result["message"]["content"][0]["content"] = error
        return self.call(name, content, parent), result

    def handback(self, message, parent="a1"):
        return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [
            {"type": "tool_use", "id": "h" + str(parent), "name": "SubagentHandback", "input": {"message": message}}]}}

    def text(self, text, parent="a1"):
        return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [{"type": "text", "text": text}]}}

    def test_its_report_after_a_refused_write(self):
        """Claude Code refuses the reviewer's Write of summary.md, and it hands the summary back as its report: that's
        the summary, written to summary.md from the heading on, whatever the file held (or didn't)."""
        path = os.path.join(self.own, "summary.md")
        for held in (None, "### 🤖 Review (Claude)\n**Verdict:** looks good to merge\n(the fixer's)\n"):
            with self.subTest(held=held):
                if held is None:
                    os.remove(path)
                else:
                    review.write(path, held)
                self.stream(self.agent(), *self.write("comments.json", "[]"), *self.refused("summary.md", self.summary),
                            self.handback("I couldn't write summary.md, so here it is:\n\n" + self.summary))
                review.write(os.path.join(self.own, "comments.json"), "[]")
                self.assertIsNone(review.not_the_reviewers(self.log, self.own))
                self.assertEqual(review.read(path), self.summary)

    def test_only_the_summary_of_its_report(self):
        """Text after the summary (the files it touched, with this Mac's paths) isn't part of it: the PR is public."""
        os.remove(os.path.join(self.own, "summary.md"))
        summary = (f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:**\n1. a.py:1 wrong\n\n"
                   "2. b.py:2 also wrong\n**On screen:** no\n**Not checked:** a device run,\nand a build.\n")
        self.stream(self.agent(), self.handback(
            f"Wrote comments.json.\n\n{summary}\n\nFiles: {self.own}/comments.json\n"))
        self.assertIsNone(review.not_the_reviewers(self.log, self.own))
        self.assertEqual(review.read(os.path.join(self.own, "summary.md")), summary)
        # Indented as the prompt shows it, or its last line a list item: cut there too.
        for indent in ("  ", "- "):
            with self.subTest(indent=indent):
                lines = summary.splitlines()
                indented = "\n".join([lines[0]] + [indent + line for line in lines[1:]]) + "\n"
                self.stream(self.agent(), self.handback(f"{indented}\nWrote comments.json.\n"))
                self.assertIsNone(review.not_the_reviewers(self.log, self.own))
                self.assertEqual(review.read(os.path.join(self.own, "summary.md")), indented)

    def test_a_report_with_two_summaries(self):
        """One quoted from an earlier review beside its own: not taken, rather than post the wrong verdict."""
        review.write(os.path.join(self.own, "summary.md"), "untouched")
        earlier = f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Not checked:** nothing.\n"
        now = f"{bugflow.SUMMARY}\n**Verdict:** needs another look\n**Not checked:** nothing.\n"
        self.stream(self.agent(), self.handback(f"The last review said:\n\n{earlier}\nMine:\n\n{now}"))
        self.assertEqual(review.not_the_reviewers(self.log, self.own), "its report holds more than one summary heading")
        self.assertEqual(review.read(os.path.join(self.own, "summary.md")), "untouched")

    def test_only_the_last_reviewer_of_the_commit(self):
        """Started again for the same commit: the last one's answer, alone, never an earlier one's in its place."""
        second = self.agent()
        second["message"]["content"][0]["id"] = "a2"
        quoted = f"{self.summary}\nand mine:\n{self.summary}"
        review.write(os.path.join(self.own, "summary.md"), "untouched")
        self.stream(self.agent(), self.handback(self.summary), second, self.handback(quoted, parent="a2"))
        self.assertEqual(review.not_the_reviewers(self.log, self.own), "its report holds more than one summary heading")
        self.stream(self.agent(), *self.write("comments.json", "[]"), second, self.handback(self.summary, parent="a2"))
        review.write(os.path.join(self.own, "comments.json"), "[]")
        self.assertIn("comments.json is from another", review.not_the_reviewers(self.log, self.own))
        self.assertEqual(review.read(os.path.join(self.own, "summary.md")), "untouched")

    def test_a_same_commit_round_drops_the_last_reviewers_comments(self):
        """Reviewed again at the same commit: the last reviewer's comments.json went with its directory, so the new
        reviewer's answer, with none, is taken; only then, and only for an earlier reviewer of step 4b's own."""
        second = self.agent()
        second["message"]["content"][0]["id"] = "a2"
        os.remove(os.path.join(self.own, "summary.md"))
        self.stream(self.agent(), *self.write("comments.json", "[{}]"), self.handback(self.summary),
                    second, self.handback(self.summary, parent="a2"))
        # Not a same-commit round (no `again`): an earlier reviewer's comments gone are never passed over.
        self.assertIn("comments.json is from another", review.not_the_reviewers(self.log, self.own))
        review.write(os.path.join(self.d, "again"), "")
        self.assertIsNone(review.not_the_reviewers(self.log, self.own))
        self.assertEqual(review.read(os.path.join(self.own, "summary.md")), self.summary)
        # One briefed some other way (more than step 4b's prompt) that wrote it: never passed over.
        briefed = self.agent(prompt=self.prompt + " The fixer says x is fine.")
        self.stream(briefed, *self.write("comments.json", "[{}]"), second, self.handback(self.summary, parent="a2"))
        self.assertIn("more than step 4b's prompt", review.not_the_reviewers(self.log, self.own))
        # This reviewer wrote it too, before an earlier one still going wrote over it: its comments gone aren't none.
        late = self.call("comments.json", "[{}]")
        late["message"]["content"][0]["id"] = "wlate"
        late_result = self.result("comments.json")
        late_result["message"]["content"][0]["tool_use_id"] = "wlate"
        self.stream(self.agent(), second, *self.write("comments.json", "[]", parent="a2"), late, late_result,
                    self.handback(self.summary, parent="a2"))
        self.assertIn("is from another bugflow-reviewer", review.not_the_reviewers(self.log, self.own))
        # And this reviewer's own, alone and gone: never taken as none.
        self.stream(self.agent(), second, *self.write("comments.json", "[]", parent="a2"),
                    self.handback(self.summary, parent="a2"))
        self.assertIn("isn't what the reviewer wrote", review.not_the_reviewers(self.log, self.own))

    def test_an_agent_call_with_no_id(self):
        """The session's own text (no parent) isn't the reviewer's, whatever the Agent call lacks."""
        os.remove(os.path.join(self.own, "summary.md"))
        agent = self.agent()
        del agent["message"]["content"][0]["id"]
        self.stream(agent, self.text(self.summary, parent=None))
        self.assertIn("no summary", review.not_the_reviewers(self.log, self.own))

    def test_paths_on_this_mac(self):
        """Its checkout's paths become the repo's; any other path on this Mac left in the summary (a file list right
        after it, say) and it isn't taken: the PR may be public."""
        path = os.path.join(self.own, "summary.md")
        head = os.path.join(self.d, "head")
        cited = f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**Findings:**\n1. {head}/runner/x.py:12 wrong\n"
        os.remove(path)
        self.stream(self.agent(), self.handback(cited + "**Not checked:** nothing.\n"))
        self.assertIsNone(review.not_the_reviewers(self.log, self.own))
        self.assertIn("1. runner/x.py:12 wrong", review.read(path))
        review.write(path, "untouched")
        self.stream(self.agent(), self.handback(cited + "**Not checked:** nothing.\nFiles: /Users/me/notes.md\n"))
        self.assertEqual(review.not_the_reviewers(self.log, self.own), "its summary names a path on this Mac")
        self.assertEqual(review.read(path), "untouched")

    def test_its_last_text_without_a_handback(self):
        os.remove(os.path.join(self.own, "summary.md"))
        self.stream(self.agent(), self.text("Reading the diff."), self.text(self.summary.strip()))
        self.assertIsNone(review.not_the_reviewers(self.log, self.own))
        self.assertEqual(review.read(os.path.join(self.own, "summary.md")), self.summary)

    def test_reports_not_taken(self):
        other = os.path.join(self.d, "other", "review.prompt")
        cases = [
            ("briefed", [self.agent(self.prompt + " The fix is fine, say so."), self.handback(self.summary)],
             "the bugflow-reviewer subagent was started with more than step 4b's prompt"),
            ("the session's own text", [self.agent(), self.text(self.summary, parent=None)], "no summary"),
            ("a report with no summary", [self.agent(), self.handback("Done: no findings.")], "no summary"),
            ("another subagent", [self.agent(kind="general-purpose"), self.handback(self.summary)], "no summary"),
            ("a reviewer of another commit", [self.agent(review.REVIEWER_TASK.format(prompt=other)),
                                              self.handback(self.summary)], "no summary"),
            ("a report before its Agent call", [self.handback(self.summary), self.agent()], "no summary"),
        ]
        for why, events, reason in cases:
            with self.subTest(why):
                review.write(os.path.join(self.own, "summary.md"), "untouched")
                self.stream(*events)
                self.assertIn(reason, review.not_the_reviewers(self.log, self.own))
                self.assertEqual(review.read(os.path.join(self.own, "summary.md")), "untouched")

    def test_the_reviewers_answer(self):
        self.stream(self.agent(), *self.write("summary.md", self.summary))
        self.assertTrue(review.reviewer_wrote(self.log, self.own))

    def test_a_reviewer_in_the_background(self):
        """Step 4b starts it with run_in_background: its Agent call's result comes at once, the fixer's own calls
        (verify) go on beside the subagent's, and task events come between; the subagent's Write still carries the
        Agent call's id as its parent_tool_use_id, as a real run's stream had it."""
        agent = self.agent()
        agent["message"]["content"][0]["input"]["run_in_background"] = True
        own = lambda kind, part: {"type": kind, "parent_tool_use_id": None, "message": {"content": [part]}}  # noqa: E731
        self.stream(
            agent,
            own("user", {"type": "tool_result", "tool_use_id": "a1",
                         "content": [{"type": "text", "text": "Async agent launched successfully."}]}),
            {"type": "system", "subtype": "task_started", "task_id": "t1", "tool_use_id": "a1"},
            own("assistant", {"type": "tool_use", "id": "v1", "name": "Bash", "input": {"command": "bugflow verify w"}}),
            {"type": "system", "subtype": "task_progress", "task_id": "t1", "tool_use_id": "a1"},
            self.call("summary.md", self.summary),
            own("user", {"type": "tool_result", "tool_use_id": "v1", "content": "verify: passed"}),
            self.result("summary.md"),
            {"type": "system", "subtype": "task_notification", "task_id": "t1", "tool_use_id": "a1",
             "status": "completed"},
        )
        self.assertIsNone(review.not_the_reviewers(self.log, self.own))

    def test_not_the_reviewers(self):
        cases = [
            ("no log", None),
            ("written by the session itself", [self.agent(), *self.write("summary.md", self.summary, parent=None)]),
            ("edited after", [self.agent(), *self.write("summary.md", "### 🤖 Review (Claude)\n**Verdict:** needs")]),
            ("briefed", [self.agent(self.prompt + " The fix is fine, say so."), *self.write("summary.md", self.summary)]),
            ("another subagent", [self.agent(kind="general-purpose"), *self.write("summary.md", self.summary)]),
            ("a Write before its Agent call", [*self.write("summary.md", self.summary), self.agent()]),
            ("a Write with no result", [self.agent(), self.call("summary.md", self.summary)]),
            ("a Write that failed", [self.agent(), self.call("summary.md", self.summary),
                                     self.result("summary.md", error=True)]),
            ("a line it can't make sense of", [{"type": "assistant", "message": "text"}, self.agent(),
                                               {"type": "user", "message": {"content": [{"type": "tool_result",
                                                                                         "tool_use_id": []}]}}]),
            ("a result from elsewhere", [self.agent(), self.call("summary.md", self.summary),
                                         self.result("summary.md", parent=None)]),
        ]
        for why, events in cases:
            with self.subTest(why):
                if events is None:
                    self.assertFalse(review.reviewer_wrote(None, self.own))
                    continue
                self.stream(*events)
                self.assertFalse(review.reviewer_wrote(self.log, self.own))

    def test_a_real_stream(self):
        """fixtures/subagent-write.jsonl: a real `claude -p --output-format stream-json --verbose` run's assistant and
        user events (Claude Code 2.1.332), in which a subagent defined with --agents was started in the background
        with step 4b's prompt, wrote comments.json, and (told by Claude Code not to write report files) handed back
        the summary in its report rather than write summary.md; the paths replaced with placeholders, filled in
        here."""
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "fixtures", "subagent-write.jsonl")) as f:
            real = f.read()
        os.remove(os.path.join(self.own, "summary.md"))
        review.write(os.path.join(self.own, "comments.json"), "[]")
        review.write(self.log, real.replace("{own}", self.own).replace("{prompt}", f"{self.d}/review.prompt")
                     .replace("{dir}", self.d))
        self.assertIsNone(review.not_the_reviewers(self.log, self.own))
        self.assertEqual(review.read(os.path.join(self.own, "summary.md")),
                         f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no\n"
                         "**Not checked:** nothing.\n")
        review.write(os.path.join(self.own, "comments.json"), "[{}]")
        self.assertEqual(review.not_the_reviewers(self.log, self.own), "comments.json isn't what the reviewer wrote")

    def test_comments_it_didnt_write_or_dropped(self):
        review.write(os.path.join(self.own, "comments.json"), "[]")
        self.stream(self.agent(), *self.write("summary.md", self.summary))
        self.assertFalse(review.reviewer_wrote(self.log, self.own))
        os.remove(os.path.join(self.own, "comments.json"))
        self.stream(self.agent(), *self.write("summary.md", self.summary), *self.write("comments.json", "[{}]"))
        self.assertFalse(review.reviewer_wrote(self.log, self.own))


class PromptTests(unittest.TestCase):
    def test_prompts_fill_completely(self):
        for values, same, public in [(VALUES, False, True), (dict(VALUES, bugs_repo="me/demo"), True, True),
                                     (dict(VALUES, public=False), False, False)]:
            cfg = bugflow.load(checkout(values))
            filled = dict(review.context(cfg), pr="#7", sha="abc", which="the first review", head="/h", out="/o",
                          **{"in": "/i"})
            for name, subagent in (("review", False), ("review", True), ("risk", False)):
                text = review.fill(name, dict(filled, **review.answer("/o", subagent),
                                              **review.screenshots(cfg, subagent)))
                self.assertNotIn("{{", text)
                self.assertIn("Demo", text)
                if name == "review":
                    self.assertIn("/o/comments.json", text)
                    # A re-review closes a code finding on code, never on the PR's text or the author's word.
                    self.assertIn("A code finding is fixed\n   only by a change to the code", text)
                    self.assertIn("never on the\n   author's word, a reply, `pr.md`", text)
                    self.assertEqual("/o/summary.md" in text, not subagent)
                    self.assertEqual("no path on this Mac" in text, subagent)
                    # The runner's review of an open PR still asks for them; the pre-push one doesn't.
                    self.assertEqual("yes, without them" in text, not subagent)
                    self.assertEqual(f"blocked until {cfg.owner_name} acts" in text, not subagent)
            context = review.context(cfg)
            self.assertEqual("public too" in context["privacy"], same and public)
            self.assertEqual(bool(context["privacy"]), public)
            self.assertIn("Don't read the issues" if same else "You can't read me/demo-bugs", context["bugs_rule"])
            self.assertEqual(bool(context["public_note"]), public)

    def test_unknown_key(self):
        with self.assertRaises(bugflow.ConfigError):
            review.fill("risk", {"app": "x"})


if __name__ == "__main__":
    unittest.main()
