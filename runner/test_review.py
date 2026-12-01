"""Tests for runner/review.py: python3 -m unittest discover runner (no network; runner/test_run.sh runs it end to end)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugflow  # noqa: E402
import review  # noqa: E402
from test_bugflow import VALUES, checkout, comment  # noqa: E402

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
    def setUp(self):
        values = dict(VALUES, risk={"paths": "^src/db/", "names": "Keychain|token"})
        self.cfg = bugflow.load(checkout(values))

    def test_claudes_answer(self):
        self.assertEqual(review.rate(self.cfg, "low\n- only a label's wording\n", ["src/ui/a.swift"], ["+text"]),
                         ("low", ["- only a label's wording"]))
        self.assertEqual(review.rate(self.cfg, "**`Low`**\n* wording", [], []), ("low", ["* wording"]))
        self.assertEqual(review.rate(self.cfg, "high\n- deletes rows\n", [], [])[0], "high")

    def test_unclear_is_high(self):
        for answer in ("", "probably low", "medium\n- hmm"):
            rating, reasons = review.rate(self.cfg, answer, [], [])
            self.assertEqual(rating, "high", answer)
            self.assertTrue(reasons)

    def test_the_patterns_win(self):
        rating, reasons = review.rate(self.cfg, "low\n- fine", ["src/db/store.py", "src/ui/a.py"],
                                      ["+let token = read()", "-Keychain.save(x)", "+token again"])
        self.assertEqual(rating, "high")
        self.assertEqual(reasons[-1], "- Touches code where a mistake could affect security, data or privacy: "
                                      "`src/db/store.py`; changes lines naming `Keychain`, `token`")


class MergeTests(unittest.TestCase):
    def pr(self, **changes):
        pr = {"state": "OPEN", "mergeable": "MERGEABLE", "labels": [{"name": "fixer"}],
              "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [], "reviews": []}
        pr.update(changes)
        return pr

    def test_merges_when_nothing_stands_in_the_way(self):
        marked = [comment("me", f"{bugflow.MARK}\n### {bugflow.ADDRESSED}", "2026-01-03T00:00:00Z"),
                  comment("me", f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}", "2026-01-03T00:00:00Z"),
                  comment("me", "/review", "2026-01-03T00:00:00Z"),
                  comment("me", "an old note", "2026-01-01T00:00:00Z"),
                  comment("someone", "merge it!", "2026-01-03T00:00:00Z")]
        inline = [{"user": {"login": "me"}, "body": f"fix this\n\n{bugflow.REVIEW_MARK}", "created_at": "2026-01-03T00:00:00Z"}]
        self.assertIsNone(review.merge_blocker("me", self.pr(comments=marked), inline))

    def test_what_stops_it(self):
        later = "2026-01-03T00:00:00Z"
        for pr, inline, why in [
            (self.pr(state="CLOSED"), [], "Not open."),
            (self.pr(labels=[{"name": "hold"}]), [], "Labeled hold."),
            (self.pr(mergeable="CONFLICTING"), [], "Conflicts with main"),
            (self.pr(comments=[comment("me", "wait", later)]), [], "The owner commented"),
            (self.pr(reviews=[{"author": {"login": "me"}, "body": "hmm", "submittedAt": later}]), [], "The owner"),
            (self.pr(), [{"user": {"login": "me"}, "body": "why?", "created_at": later}], "The owner"),
        ]:
            self.assertIn(why, review.merge_blocker("me", pr, inline))


class PostTests(unittest.TestCase):
    def test_summary_is_marked_and_names_the_commit(self):
        cfg = bugflow.load(checkout())
        text = review.summary_text(cfg, "**Verdict:** merge after fixes\n**Reviewed:** `0000000`\n",
                                   [{"path": "a.py", "line": 9, "body": "off\nby one"}], "abc1234")
        self.assertTrue(text.startswith(f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** merge after fixes"))
        self.assertIn("**On lines outside the diff:**\n- `a.py:9`: off by one", text)
        self.assertIn("**Reviewed:** `abc1234`", text)
        self.assertNotIn("0000000", text)
        self.assertTrue(bugflow.reviewed([comment("me", text, "2026-01-01T00:00:00Z")], "abc1234"))
        self.assertTrue(bugflow.is_summary(comment("me", text, "2026-01-01T00:00:00Z")))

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
        review.write(os.path.join(self.dir, "review", "summary.md"), f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n")
        review.write(os.path.join(self.dir, "risk", "risk.md"), "low\n- wording\n")
        self.calls, self.refuse = [], None
        saved = (review.gh_text, review.gh, review.changes)
        self.addCleanup(lambda: setattr(review, "gh_text", saved[0]) or setattr(review, "gh", saved[1])
                        or setattr(review, "changes", saved[2]))
        review.gh_text = self.gh_text
        review.gh = lambda *args: [[]] if args[0] == "api" else {
            "headRefOid": "abc1234", "state": "OPEN", "mergeable": "MERGEABLE", "labels": [],
            "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [], "reviews": []}
        review.changes = lambda cfg, base, sha: ([], [])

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

    def test_the_fixers_low_risk_fix_says_it_merges(self):
        review.post(self.cfg, self.dir)
        calls = "\n".join(self.calls)
        self.assertIn("--add-label risk-low --remove-label risk-high", calls)
        self.assertIn("merged automatically (add the `hold` label", calls)

    def test_another_pr_is_rated_but_never_merged(self):
        import json
        review.write(os.path.join(self.dir, "meta.json"), json.dumps(
            {"issue": 5, "pr": "9", "sha": "abc1234", "base": "000", "fixer": False, "rounds": 0}))
        self.assertEqual(review.post(self.cfg, self.dir), "left not the fixer's")
        calls = "\n".join(self.calls)
        self.assertIn("--add-label risk-low --remove-label risk-high", calls)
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

    def test_a_high_risk_fix_waits(self):
        review.write(os.path.join(self.dir, "risk", "risk.md"), "high\n- touches the store\n")
        self.assertEqual(review.post(self.cfg, self.dir), "left high risk")
        calls = "\n".join(self.calls)
        self.assertIn("--add-label risk-high --remove-label risk-low", calls)
        self.assertIn("It waits for", calls)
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

    def test_a_summary_github_refuses_is_counted(self):
        self.refuse = "Review (Claude)"
        self.assertTrue(review.post(self.cfg, self.dir).startswith("failed couldn't post"))
        self.assertEqual(self.failures(), 1)
        self.assertFalse(bugflow.locally_reviewed(self.cfg, "abc1234"))
        self.assertIn("state=error", " ".join(self.calls))


class PromptTests(unittest.TestCase):
    def test_prompts_fill_completely(self):
        for values, same, public in [(VALUES, False, True), (dict(VALUES, bugs_repo="me/demo"), True, True),
                                     (dict(VALUES, public=False), False, False)]:
            cfg = bugflow.load(checkout(values))
            filled = dict(review.context(cfg), pr="7", sha="abc", which="the first review", out="/o", **{"in": "/i"})
            for name in ("review", "risk"):
                text = review.fill(name, filled)
                self.assertNotIn("{{", text)
                self.assertIn("Demo", text)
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
