"""Tests for runner/bugflow.py: python3 -m unittest discover runner (no network: `gh` is replaced)."""
import base64
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from unittest import mock
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugflow  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VALUES = {
    "app": "Demo",
    "code_repo": "me/demo",
    "bugs_repo": "me/demo-bugs",
    "owner": "me",
    "owner_name": "Sam",
    "public": True,
    "verify": ["make build", "make test   # always"],
}
NOTES = "# notes\n\n## About\n\nDemo is a test app.\n\n## Fix\n\n- Never deploy.\n\n## Privacy\n\nNo names.\n"


def checkout(values=VALUES, notes=NOTES):
    path = tempfile.mkdtemp()
    os.makedirs(os.path.join(path, ".github"))
    with open(os.path.join(path, bugflow.CONFIG), "w") as f:
        json.dump(values, f)
    if notes is not None:
        with open(os.path.join(path, bugflow.NOTES), "w") as f:
            f.write(notes)
    return path


def comment(login, text, at):
    return {"author": {"login": login}, "body": text, "createdAt": at}


def rest_comment(c):
    """A comment as gh --json has it (comment()), the way REST gives it."""
    return {"user": c.get("author"), "body": c.get("body"), "created_at": c.get("createdAt"), "html_url": c.get("url")}


def rest_issue(item):
    """An issue as gh --json has it, the way REST gives it: its comments only counted."""
    return {"number": item["number"], "title": item.get("title"), "state": (item.get("state") or "OPEN").lower(),
            "state_reason": (item.get("stateReason") or "").lower() or None, "closed_at": item.get("closedAt"),
            "labels": item.get("labels") or [], "comments": len(item.get("comments") or [])}


SHOTS = "**Screenshots**\n\n| Before | After |\n|---|---|\n| ![before](https://x/before.png) | ![after](https://x/after.png) |"


def via_rest(fake):
    """A stand-in for gh that answers the runner's REST reads (bugflow.labeled, issue_view, issue_comments,
    pr_open_state) from `fake`, a stand-in for gh that answers gh issue list, gh issue view and gh pr view --json
    state in gh's --json shapes, turned into REST's; any other call goes to `fake` as it is. A list's or issue's
    comments are the ones it gave, for the comments call that follows it; any other comments call asks `fake` for the
    issue's."""
    given = {}

    def gh(*args):
        if args[:1] != ("api",) or len(args) < 2:
            return fake(*args)
        path, _, query = args[1].partition("?")
        params = dict(urllib.parse.parse_qsl(query))
        repo, rest = (re.fullmatch(r"repos/([^/]+/[^/]+)/(.*)", path) or re.match("()(.*)", path)).groups()
        if rest == "issues":
            listed = fake("issue", "list", "--repo", repo, "--state", params["state"], "--label", params["labels"],
                          "--json", "number,labels,comments") or []
            given.update(((repo, item["number"]), item["comments"]) for item in listed if item.get("comments"))
            return [rest_issue(item) for item in listed]
        found = re.fullmatch(r"issues/(\d+)(/comments)?", rest)
        if found and found.group(2):
            comments = given.pop((repo, int(found.group(1))), None)
            if comments is None:
                comments = (fake("issue", "view", found.group(1), "--repo", repo, "--json", "comments") or {}).get(
                    "comments") or []
            return [[rest_comment(c) for c in comments]]
        if found:
            item = dict(fake("issue", "view", found.group(1), "--repo", repo, "--json", "state,labels,comments") or {},
                        number=int(found.group(1)))
            if item.get("comments"):
                given[(repo, item["number"])] = item["comments"]
            return rest_issue(item)
        found = re.fullmatch(r"pulls/(\d+)", rest)
        if found:
            state = fake("pr", "view", found.group(1), "--repo", repo, "--json", "state")["state"]
            return {"number": int(found.group(1)), "state": "open" if state == "OPEN" else "closed",
                    "merged_at": "2026-01-01T00:00:00Z" if state == "MERGED" else None}
        return fake(*args)

    return gh


# No test reaches GitHub: the status's fast way (curl, with gh's real token) never answers, so every GraphQL query
# goes through `gh`, which the tests replace.
REAL_GQL_CURL = bugflow.gql_curl   # for GqlCurlTests, which runs it with a stand-in curl
bugflow.gql_curl = lambda queries: [None] * len(queries)
# Nor reads this Mac's Claude desktop sessions: AutofixTests makes its own.
bugflow.DESKTOP_SESSIONS = tempfile.mkdtemp()


def graphql_node(item):
    """A gh --json issue or PR as GraphQL gives it to the status (status_gh's input)."""
    node = dict(item)
    node["labels"] = {"nodes": item.get("labels") or []}
    node["comments"] = {"totalCount": len(item.get("comments") or []), "nodes": item.get("comments") or []}
    node["commits"] = {"nodes": [{"commit": c} for c in item.get("commits") or []]}
    checks = [dict(c, createdAt=c.get("startedAt")) if c.get("__typename") == "StatusContext"
              else dict(c, checkSuite={"workflowRun": {"workflow": {"name": c.get("workflowName")}}})
              for c in item.get("statusCheckRollup") or []]
    node["head"] = {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": checks}}}}]}
    node["reactions"] = {"nodes": [{"content": "THUMBS_UP", "createdAt": r["created_at"], "user": r["user"]}
                                   for r in item.get("reactions") or []]}
    return node


def fake_graphql(open_issues=None, prs=(), closed=None, updated=None, merged=None, merged_prs=(), asked=None,
                 by_number_error="NOT_FOUND"):
    """A stand-in for gh that answers the status's GraphQL queries: `open_issues` and `closed` (search) by repo,
    `updated` (the issues' delta read) by repo, `prs` the code repo's, `merged` PR number → node, `merged_prs`
    the merged PRs' search (merged_read); each a gh --json item. Every query goes in `asked`. An issue or PR asked
    for by number that isn't there is null with an error of type `by_number_error`, as GitHub answers."""
    import re

    def nodes(items):
        return [graphql_node(item) for item in items]

    def gh(*args):
        assert args[:2] == ("api", "graphql"), args
        query = args[-1]
        if asked is not None:
            asked.append(query)
        repo = re.search(r'owner: "([^"]+)", name: "([^"]+)"', query)
        repo = repo and f"{repo.group(1)}/{repo.group(2)}"
        if "number: " in query:   # by_number
            field = "pullRequest" if "pullRequest(" in query else "issue"
            issues = {item["number"]: graphql_node(item) for item in (closed or {}).get(repo, [])}
            found = {f"n{n}": (merged or {}).get(int(n)) if field == "pullRequest" else issues.get(int(n))
                     for n in re.findall(r"number: (\d+)", query)}
            errors = [{"type": by_number_error, "path": ["repository", key], "message": f"{key}: {by_number_error}"}
                      for key, node in found.items() if node is None]
            return dict({"data": {"repository": found}}, **({"errors": errors} if errors else {}))
        if "pullRequests(" in query:
            listed = nodes(prs)
        elif "issues(states: OPEN" in query:
            listed = nodes((open_issues or {}).get(repo, []))
        elif "filterBy: {since" in query:
            listed = nodes((updated or {}).get(repo, []))
        elif "is:pr is:merged" in query:
            listed = nodes(merged_prs)
        else:
            searched = re.search(r"repo:([\w.-]+/[\w.-]+)", query).group(1)
            listed = [{key: item.get(key) for key in bugflow.CLOSED_FIELDS.split()}
                      for item in (closed or {}).get(searched, [])]
        page = {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": listed}
        return {"data": {"repository": {"list": page}, "list": page}}

    return gh


class ConfigTests(unittest.TestCase):
    def test_loads_values_and_sections(self):
        cfg = bugflow.load(checkout())
        self.assertEqual(cfg.bugs_repo, "me/demo-bugs")
        self.assertEqual(cfg.notes["About"], "Demo is a test app.")
        self.assertEqual(cfg.notes["Fix"], "- Never deploy.")
        self.assertIsNone(cfg.get("fixer.model"))

    def test_owner_name_defaults_to_login(self):
        cfg = bugflow.load(checkout(dict(VALUES, owner_name="")))
        self.assertEqual(cfg.owner_name, "me")

    def test_rejects_bad_configs(self):
        for broken, problem in [
            ({k: v for k, v in VALUES.items() if k != "code_repo"}, "code_repo"),
            (dict(VALUES, code_repo="demo"), "owner/name"),
            (dict(VALUES, bugs_repo=["me/demo-bugs"]), "owner/name"),
            (dict(VALUES, bug_label=" "), "label's name"),
            (dict(VALUES, verify="make"), "list of commands"),
            (dict(VALUES, verify=[{"if": "^a/"}]), "list of commands"),
            (dict(VALUES, verify=[{"run": "make", "if": "("}]), "list of commands"),
            (dict(VALUES, verify=[{"run": "make", "parallel": "yes"}]), "list of commands"),
            (dict(VALUES, checks_after_merge=[{"run": "make", "when": "^a/"}]), "list of commands"),
        ]:
            with self.assertRaises(bugflow.ConfigError) as caught:
                bugflow.load(checkout(broken))
            self.assertIn(problem, str(caught.exception))

    def test_review_settings(self):
        self.assertEqual(bugflow.load(checkout()).fixer("review"), bugflow.REVIEW)
        self.assertFalse(bugflow.load(checkout()).local_review)
        cfg = bugflow.load(checkout(dict(VALUES, review={"local": True, "model": "sonnet"})))
        self.assertTrue(cfg.local_review)
        self.assertEqual(cfg.fixer("review"), dict(bugflow.REVIEW, model="sonnet"))
        for review, problem in [
            ([], "`review` should be an object"),
            ({"local": "yes"}, "`review.local` should be true or false"),
            ({"budget_usd": 0}, "`review.budget_usd` should be a number"),
            ({"effort": "huge"}, "`review.effort` should be one of"),
        ]:
            with self.assertRaises(bugflow.ConfigError) as caught:
                bugflow.load(checkout(dict(VALUES, review=review)))
            self.assertIn(problem, str(caught.exception))

    def test_fixer_tiers(self):
        cfg = bugflow.load(checkout())
        self.assertEqual(cfg.fixer("large"), bugflow.TIERS["large"])
        self.assertEqual(cfg.fixer("housekeeping")["model"], "sonnet")
        # The older fixer.model / fixer.budget_usd are the large tier's; fixer.<tier> wins over both.
        old = bugflow.load(checkout(dict(VALUES, fixer={"model": "sonnet", "budget_usd": 3})))
        self.assertEqual(old.fixer("large"), {"model": "sonnet", "effort": "high", "budget_usd": 3})
        self.assertEqual(old.fixer("small"), bugflow.TIERS["small"])
        new = bugflow.load(checkout(dict(VALUES, fixer={"model": "sonnet", "small": {"model": "haiku", "effort": "low"},
                                                        "large": {"model": "claude-opus-5-5[1m]"}})))
        self.assertEqual(new.fixer("small"), {"model": "haiku", "effort": "low", "budget_usd": 20})
        self.assertEqual(new.fixer("large")["model"], "claude-opus-5-5[1m]")
        for fixer, problem in [
            ([], "`fixer` should be an object"),
            ({"small": "sonnet"}, "`fixer.small` should be an object"),
            ({"large": {"effort": "huge"}}, "`fixer.large.effort` should be one of"),
            ({"budget_usd": "80"}, "`fixer.budget_usd` should be a number"),
            ({"housekeeping": {"budget_usd": 0}}, "`fixer.housekeeping.budget_usd` should be a number"),
            ({"model": "opus; rm"}, "`fixer.model` should be a model's name"),
        ]:
            problems = bugflow.check_values(dict(VALUES, fixer=fixer))
            self.assertTrue(any(p.startswith(problem) for p in problems), (fixer, problems))

    def test_bugs_in_the_code_repo(self):
        separate = bugflow.load(checkout())
        self.assertFalse(separate.same_repo)
        self.assertIsNone(separate.bug_label)
        for values in ({k: v for k, v in VALUES.items() if k != "bugs_repo"}, dict(VALUES, bugs_repo="me/demo")):
            cfg = bugflow.load(checkout(dict(values, bug_label="bug")))
            self.assertEqual(cfg.bugs_repo, "me/demo")
            self.assertEqual(cfg.get("bugs_repo"), "me/demo")
            self.assertIs(cfg.get("same_repo"), True)
            self.assertEqual(cfg.bug_label, "bug")

    def test_with_two_sources_what_names_the_issues_must_say_which(self):
        import contextlib
        import io
        work = checkout(dict(VALUES, code_issues={"label": "audit"}, public=False))
        old = os.environ.pop("BUGFLOW_SOURCE", None)
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_SOURCE", None) or old is not None
                        and os.environ.update(BUGFLOW_SOURCE=old))

        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = bugflow.main(["bugflow.py", *args])
            return code, out.getvalue(), err.getvalue()

        for args in (("jobs", work), ("check", work), ("render", work, "x"), ("config", work, "bugs_repo"),
                     ("config", work, "issue_prefix"), ("config", work, "bug_label")):
            code, _, err = run(*args)
            self.assertEqual(code, 3, args)
            self.assertIn("set BUGFLOW_SOURCE", err)
        # What's the same for both, or covers both, still answers.
        self.assertEqual(run("config", work, "code_repo")[:2], (0, "me/demo\n"))
        self.assertEqual(run("sources", work)[:2], (0, "bugs\ncode\n"))
        self.assertEqual(run("config", work)[0], 0)
        os.environ["BUGFLOW_SOURCE"] = "code"
        self.assertEqual(run("config", work, "bugs_repo")[:2], (0, "me/demo\n"))
        # One source: as before, the bug repository's.
        os.environ.pop("BUGFLOW_SOURCE")
        self.assertEqual(run("config", checkout(dict(VALUES, code_issues=False)), "bugs_repo")[:2],
                         (0, "me/demo-bugs\n"))

    def test_code_issues_are_a_second_source(self):
        values = dict(VALUES, bug_label="from-app", code_issues={"label": "audit"})
        bugs = bugflow.load(checkout(values))
        self.assertEqual(bugs.sources, ["bugs", "code"])
        self.assertEqual((bugs.source, bugs.bugs_repo, bugs.bug_label, bugs.same_repo), ("bugs", "me/demo-bugs",
                                                                                          "from-app", False))
        self.assertEqual((bugs.get("issue_prefix"), bugs.ref(5)), ("bug", "#5"))
        code = bugflow.load(checkout(values), source="code")
        self.assertEqual((code.source, code.bugs_repo, code.bug_label, code.same_repo), ("code", "me/demo", "audit",
                                                                                          True))
        self.assertEqual((code.get("issue_prefix"), code.get("ref_prefix"), code.ref(5)), ("issue", "demo", "demo#5"))
        # Every issue of the code repo, with no label (a private repo's only).
        self.assertIsNone(bugflow.load(checkout(dict(VALUES, public=False, code_issues={})), source="code").bug_label)
        # bin/bugflow's pass says which in BUGFLOW_SOURCE, and the sessions inherit it.
        os.environ["BUGFLOW_SOURCE"] = "code"
        try:
            self.assertEqual(bugflow.load(checkout(values)).bugs_repo, "me/demo")
            self.assertEqual(bugflow.load(checkout(values), source="bugs").bugs_repo, "me/demo-bugs")
            with self.assertRaises(bugflow.ConfigError):
                bugflow.load(checkout(dict(VALUES, code_issues=False)))  # code_issues off: no such source
        finally:
            del os.environ["BUGFLOW_SOURCE"]
        self.assertEqual(bugflow.load(checkout(dict(VALUES, code_issues=False))).sources, ["bugs"])

    def test_the_optimizers_issues_are_reports_by_default(self):
        # A bug repository of its own and no code_issues: the code repo's bugflow-optimize issues (the optimizer's)
        # are reports, so they're triaged and reach the fixer, while the optimizer is on.
        code = bugflow.load(checkout(), source="code")
        self.assertEqual((code.bugs_repo, code.bug_label, code.ref(5)), ("me/demo", "bugflow-optimize", "demo#5"))
        self.assertEqual(bugflow.load(checkout()).sources, ["bugs", "code"])
        self.assertEqual(bugflow.check_values(dict(VALUES, code_issues=False)), [])
        for values in (dict(VALUES, code_issues=False), dict(VALUES, optimize=False),
                       {k: v for k, v in VALUES.items() if k != "bugs_repo"}, dict(VALUES, bugs_repo="me/demo")):
            self.assertEqual(bugflow.load(checkout(values)).sources, ["bugs"], values)
        # code_issues of its own wins.
        self.assertEqual(bugflow.load(checkout(dict(VALUES, code_issues={"label": "audit"})), source="code").bug_label,
                         "audit")

    def test_rejects_bad_code_issues(self):
        for broken, problem in [
            (dict(VALUES, code_issues="audit"), '`code_issues` should be {"label"'),
            (dict(VALUES, code_issues={"labels": ["audit"]}), '`code_issues` should be {"label"'),
            (dict(VALUES, code_issues={"label": " "}), "`code_issues.label` should be a label's name"),
            (dict(VALUES, code_issues={}), "`code_issues` in a public repo needs a `label`"),
            (dict(VALUES, bugs_repo="me/demo", code_issues={}), "`code_issues` is for a repo whose bug reports"),
            ({k: v for k, v in VALUES.items() if k != "bugs_repo"} | {"code_issues": {}},
             "`code_issues` is for a repo whose bug reports"),
        ]:
            problems = bugflow.check_values(broken)
            self.assertTrue(any(p.startswith(problem) for p in problems), (broken, problems))

    def test_missing_config(self):
        with self.assertRaises(bugflow.ConfigError):
            bugflow.load(tempfile.mkdtemp())

    def test_reads_main_before_the_working_tree(self):
        import subprocess
        path = checkout()
        git = lambda *a: subprocess.run(["git", "-C", path, *a], check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "config")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        with open(os.path.join(path, bugflow.CONFIG), "w") as f:
            json.dump(dict(VALUES, app="Edited"), f)
        self.assertEqual(bugflow.load(path).app, "Demo")
        self.assertEqual(bugflow.load(path, from_main=False).app, "Edited")
        os.remove(os.path.join(path, bugflow.CONFIG))
        self.assertEqual(bugflow.load(path, from_main=False).app, "Demo")

    def test_notes_are_optional(self):
        self.assertEqual(bugflow.load(checkout(notes=None)).notes, {})

    def test_the_templates_config_is_valid(self):
        with open(os.path.join(ROOT, "templates", "bugflow.json")) as f:
            self.assertEqual(bugflow.check_values(json.load(f)), [])
        with open(os.path.join(ROOT, "templates", "bugflow.md")) as f:
            self.assertEqual(set(bugflow.sections(f.read())), set(bugflow.SECTIONS + bugflow.OPTIONAL_SECTIONS))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.cfg = bugflow.load(checkout())

    def test_values_sections_lists_and_blocks(self):
        text = bugflow.render(self.cfg, "\n".join([
            "<!-- template: a note\n   over two lines -->",
            "Fix {{app}} in {{bugs_repo}} for {{owner_name}} at {{checkout}}.",
            "{{section:About}}",
            "  {{list:verify}}",
            "{{#public}}PUBLIC{{/public}}{{^public}}PRIVATE{{/public}}",
            "{{section:Missing}}|{{list:checks_after_merge}}",
        ]))
        lines = text.split("\n")
        self.assertEqual(lines[0], f"Fix Demo in me/demo-bugs for Sam at {self.cfg.checkout}.")
        self.assertEqual(lines[1], "Demo is a test app.")
        self.assertEqual(lines[2:4], ["  - `make build`", "  - `make test   # always`"])
        self.assertEqual(lines[4], "PUBLIC")
        self.assertEqual(lines[5], "|{{list:checks_after_merge}}")  # a list only stands alone on its line
        self.assertNotIn("template", text)
        self.assertEqual(bugflow.render(self.cfg, "{{list:checks_after_merge}}"), "- (none)")

    def test_command_objects(self):
        cfg = bugflow.load(checkout(dict(VALUES, verify=[
            "make gen   # if files were added",
            {"run": "make test", "parallel": True},
            {"run": "make relay", "if": "^relay/", "note": "needs npm"},
        ])))
        self.assertEqual(bugflow.render(cfg, "{{list:verify}}").split("\n"), [
            "- `make gen   # if files were added`",
            "- `make test` (alongside the others)",
            "- `make relay` (only when the change touches a path matching `^relay/`; needs npm)",
        ])

    def test_nested_blocks(self):
        template = "{{#public}}P{{^same_repo}}-sep{{/same_repo}}{{#same_repo}}-same{{/same_repo}}{{/public}}."
        self.assertEqual(bugflow.render(self.cfg, template), "P-sep.")
        same = bugflow.load(checkout(dict(VALUES, bugs_repo="me/demo")))
        self.assertEqual(bugflow.render(same, template), "P-same.")

    def test_the_fixer_skill_names_the_bugs_repo_only_where_private(self):
        # Fix PRs never carry a closing keyword, and name the report by the bugs repo only when the code repo is
        # private: a public one's PRs say nothing of the private bugs repo.
        with open(os.path.join(ROOT, "plugin", "skills", "fix-approved-bugs", "SKILL.md")) as f:
            template = bugflow.strip_front_matter(f.read())
        public = bugflow.render(bugflow.load(checkout(dict(VALUES, public=True))), template)
        private = bugflow.render(bugflow.load(checkout(dict(VALUES, public=False))), template)
        same = bugflow.render(bugflow.load(checkout(dict(VALUES, bugs_repo="me/demo"))), template)
        self.assertNotIn("Bug me/demo-bugs#N", public)
        self.assertIn("Bug me/demo-bugs#N", private)
        self.assertIn("say `Bug #N` in the PR body", same)
        for text in (public, private, same):
            self.assertIn('Never "Fixes", "Closes" or "Resolves"', text)

    def test_the_fixer_skill_for_code_issues(self):
        with open(os.path.join(ROOT, "plugin", "skills", "fix-approved-bugs", "SKILL.md")) as f:
            template = bugflow.strip_front_matter(f.read())
        values = dict(VALUES, public=False, code_issues={"label": "audit"})
        bugs = bugflow.render(bugflow.load(checkout(values)), template)
        code = bugflow.render(bugflow.load(checkout(values), source="code"), template)
        self.assertIn("claude/bug-N-<short-slug>", bugs)
        self.assertIn(".claude/worktrees/bug-N-screenshots", bugs)
        self.assertNotIn("issue-N", bugs)
        self.assertNotIn("this run is for", bugs)
        self.assertIn("claude/issue-N-<short-slug>", code)
        self.assertIn(".claude/worktrees/issue-N-screenshots", code)
        self.assertNotIn("bug-N", code)
        self.assertIn("this run is for `me/demo`'s issues alone, so name them\n`demo#N`", code)
        self.assertIn("(only the ones labeled\n`audit`)", code)
        self.assertIn("gh issue list --repo me/demo ", code)

    def test_unknown_key_is_an_error(self):
        with self.assertRaises(bugflow.ConfigError):
            bugflow.render(self.cfg, "{{bug_repo}}")

    def test_a_fixer_slot_has_its_own_worktree_and_simulator(self):
        # Fixes side by side (bin/bugflow's run_lanes) each in a slot of their own: its worktree and its simulator,
        # named by the runner, never anything else it might be handed.
        template = "{{worktree}} {{simulator}}"
        base = os.path.join(self.cfg.checkout, ".claude", "worktrees")
        cases = [
            ({}, f"{base}/bugflow-fixer-hand bugflow-Demo-hand"),
            ({"BUGFLOW_RUNNER": "1"}, f"{base}/bugflow-fixer bugflow-Demo"),
            ({"BUGFLOW_RUNNER": "1", "BUGFLOW_WORKTREE": "bugflow-fixer-3", "BUGFLOW_SIMULATOR": "bugflow-Demo-3"},
             f"{base}/bugflow-fixer-3 bugflow-Demo-3"),
            ({"BUGFLOW_RUNNER": "closeout"}, f"{base}/bugflow-closeout bugflow-Demo"),
            # Not the runner's render: a session by hand keeps its own.
            ({"BUGFLOW_WORKTREE": "bugflow-fixer-3", "BUGFLOW_SIMULATOR": "bugflow-Demo-3"},
             f"{base}/bugflow-fixer-hand bugflow-Demo-hand"),
            # Nothing that isn't a slot's.
            ({"BUGFLOW_RUNNER": "1", "BUGFLOW_WORKTREE": "../../elsewhere", "BUGFLOW_SIMULATOR": "iPhone 17"},
             f"{base}/bugflow-fixer bugflow-Demo"),
        ]
        for env, want in cases:
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                for key in ("BUGFLOW_RUNNER", "BUGFLOW_WORKTREE", "BUGFLOW_SIMULATOR"):
                    if key not in env:
                        os.environ.pop(key, None)
                self.assertEqual(bugflow.render(self.cfg, template), want)

    def test_the_shipit_skill_is_for_any_repo(self):
        # Run by hand in any repo, never rendered by the runner: no placeholders, and named so it isn't hidden by
        # Claude Code's own /ship.
        with open(os.path.join(ROOT, "plugin", "skills", "shipit", "SKILL.md")) as f:
            text = f.read()
        self.assertTrue(text.startswith("---\nname: shipit\ndescription: "))
        self.assertNotIn("{{", bugflow.strip_front_matter(text))
        self.assertIn("## Ship", text)
        self.assertIn("never `--no-verify`", text)

    def test_the_fixer_skill_renders_completely(self):
        with open(os.path.join(ROOT, "plugin", "skills", "fix-approved-bugs", "SKILL.md")) as f:
            template = bugflow.strip_front_matter(f.read())
        for public in (True, False):
            for same in (False, True):
                bugs = {"bugs_repo": "me/demo", "bug_label": "bug"} if same else {}
                cfg = bugflow.load(checkout(dict(VALUES, public=public, checks_after_merge=["make test"], **bugs)))
                os.environ["BUGFLOW_RUNNER"] = "1"
                try:
                    text = bugflow.render(cfg, template)
                finally:
                    del os.environ["BUGFLOW_RUNNER"]
                self.assertNotIn("{{", text)
                self.assertNotIn("<!-- template", text)
                self.assertIn("gh issue list --repo " + ("me/demo " if same else "me/demo-bugs "), text)
                self.assertIn("- Never deploy.", text)
                self.assertIn("     - `make test`", text)
                self.assertIn('/bin/bugflow" verify "$W"', text)
                self.assertIn(f"W={cfg.checkout}/.claude/worktrees/bugflow-fixer\n", text)
                self.assertNotIn("bugflow-fixer-hand", text)  # the template note's, for a session by hand
                # Rendered by anything but the runner: the worktree the runner never resets.
                self.assertIn(f"W={cfg.checkout}/.claude/worktrees/bugflow-fixer-hand\n", bugflow.render(cfg, template))
                # For the runner's close-out, which goes beside its other sessions: its own.
                os.environ["BUGFLOW_RUNNER"] = "closeout"
                try:
                    self.assertIn(f"W={cfg.checkout}/.claude/worktrees/bugflow-closeout\n",
                                  bugflow.render(cfg, template))
                finally:
                    del os.environ["BUGFLOW_RUNNER"]
                self.assertEqual("No names." in text, public)
                self.assertEqual("PUBLIC code repo" in text, public)
                self.assertEqual("PRIVATE repo" in text, not same)
                self.assertEqual("no mention of the bugs repo" in text, public and not same)
                self.assertEqual("say `Bug #N` in the PR body" in text, same)
                self.assertEqual("only the ones labeled\n`bug`" in text, same)
                self.assertIn("'labels[]=size-large' --silent && for l in size-small fixing; do", text)
                # Every write is a REST call: gh issue and gh pr spend GraphQL's limit, which a session may find used up.
                self.assertEqual(re.findall(r"gh (?:issue|pr) (?:comment|close|edit|create) [^`\n]*", text), [])
                self.assertIn(f"### ⚠️ {bugflow.CONFLICTS_LEFT}", text)
                self.assertIn(f"### {bugflow.MERGED_MAIN}", text)
                self.assertIn(f"### ⚠️ {bugflow.CHECKS_LEFT}", text)
                self.assertIn(f"### {bugflow.CHECKS_FIXED}", text)

    def test_front_matter(self):
        self.assertEqual(bugflow.strip_front_matter("---\nname: x\n---\nbody\n"), "body\n")
        self.assertEqual(bugflow.strip_front_matter("body\n"), "body\n")


class VerifyTests(unittest.TestCase):
    """bugflow verify, in a real git checkout with an origin/main and a change on top."""

    def repo(self, verify, change="b.txt"):
        import subprocess
        path = tempfile.mkdtemp()
        git = lambda *a: subprocess.run(["git", "-C", path, *a], check=True, capture_output=True)
        git("init", "-q")
        os.makedirs(os.path.join(path, ".github"))
        with open(os.path.join(path, bugflow.CONFIG), "w") as f:
            json.dump(dict(VALUES, verify=verify), f)
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        os.makedirs(os.path.dirname(os.path.join(path, change)) or path, exist_ok=True)
        with open(os.path.join(path, change), "w") as f:
            f.write("changed\n")
        return path

    def run_verify(self, path, **kwargs):
        import io
        out = io.StringIO()
        code = bugflow.verify(path, out=out, **kwargs)
        return code, out.getvalue()

    def test_runs_each_kind(self):
        path = self.repo([
            {"run": "sleep 1.5; touch parallel-done", "parallel": True},
            "touch gen-done   # always",
            {"run": "touch relay-done", "if": "^relay/"},
            {"run": "touch app-done", "if": "^b\\.txt$"},
            "touch spikes-done   # only if the change touched Spikes/",
            "test -e gen-done && test ! -e parallel-done",
        ])
        code, out = self.run_verify(path)
        self.assertEqual(code, 2, out)  # passed, but one left to the session: not a full pass
        done = lambda name: os.path.exists(os.path.join(path, name))
        self.assertTrue(done("parallel-done") and done("gen-done") and done("app-done"))
        self.assertFalse(done("relay-done") or done("spikes-done"))
        self.assertIn("skipped         touch relay-done  (the change touches no path matching `^relay/`)", out)
        self.assertIn("yours           touch spikes-done  (its note says when it applies", out)
        self.assertIn("verify: passed (4 of 4 passed; 1 skipped; 1 left to you)", out)
        # The parallel one was still going when the last ran, and ended last.
        self.assertTrue(out.index("test -e gen-done") < out.index("sleep 1.5"), out)

    def test_a_failure_stops_the_rest_and_shows_its_log(self):
        path = self.repo(["echo building; echo 'error: no such thing'; exit 65", "touch never"])
        code, out = self.run_verify(path)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"FAILED +\d+s  echo building; .*\(exit 65\)")
        self.assertIn("not run         touch never  (an earlier command failed)", out)
        self.assertIn("error: no such thing", out)
        self.assertFalse(os.path.exists(os.path.join(path, "never")))
        self.assertIn("verify: FAILED (0 of 1 passed)", out)

    def test_a_parallel_failure_stops_the_rest_too(self):
        path = self.repo([{"run": "exit 1", "parallel": True}, "sleep 0.5", {"run": "touch never", "parallel": True},
                          "touch never-either"])
        code, out = self.run_verify(path)
        self.assertEqual(code, 1, out)
        for name in ("never", "never-either"):
            self.assertFalse(os.path.exists(os.path.join(path, name)), name)
        self.assertIn("not run         touch never  (an earlier command failed)", out)

    def test_a_command_past_its_time_is_stopped(self):
        path = self.repo(["sleep 30 & wait"])
        code, out = self.run_verify(path, timeout=1)
        self.assertEqual(code, 1)
        self.assertIn("(ran past 0 minutes, stopped)", out)

    def test_one_at_a_time_in_a_worktree(self):
        """A second verify in the same worktree waits for the first. The first's command holds until the test says
        go, once the second has said whether it waits: no fixed sleep for a slow runner to outlast."""
        import subprocess
        import time
        path = self.repo(["n=$(ls running-* 2>/dev/null | wc -l); touch running-$$; "
                          "while [ ! -e go ]; do sleep 0.05; done; rm running-$$; [ $n -eq 0 ]"])
        command = [sys.executable, "-I", os.path.join(ROOT, "runner", "bugflow.py"), "verify", path]
        first = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
        deadline = time.time() + 30
        while not any(name.startswith("running-") for name in os.listdir(path)) and time.time() < deadline:
            time.sleep(0.02)
        second = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
        said = second.stdout.readline()   # "waiting for it", or, not waiting, its "verify in" line
        open(os.path.join(path, "go"), "w").close()
        first_out = first.communicate()[0]
        second_out = said + second.communicate()[0]
        self.assertEqual((first.returncode, second.returncode), (0, 0), (first_out, second_out))
        self.assertIn("waiting for it", second_out)

    def test_a_file_moved_out_counts_for_where_it_was(self):
        import subprocess
        path = self.repo([{"run": "touch menubar-tests", "if": "^menubar/"}], change="menubar/a.swift")
        git = lambda *a: subprocess.run(["git", "-C", path, *a], check=True, capture_output=True)
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "add")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        git("mv", "menubar/a.swift", "a.swift")
        self.assertEqual(self.run_verify(path)[0], 0)
        self.assertTrue(os.path.exists(os.path.join(path, "menubar-tests")))

    def test_no_telling_what_changed_runs_every_if_command(self):
        path = self.repo([{"run": "touch relay-tests", "if": "^relay/"}])
        with open(os.path.join(path, ".git", "index"), "w") as f:
            f.write("not an index")
        self.assertIsNone(bugflow.changed_paths(path))
        self.assertEqual(self.run_verify(path)[0], 0)
        self.assertTrue(os.path.exists(os.path.join(path, "relay-tests")))

    def test_an_if_command_runs_when_nothing_changed(self):
        path = self.repo([{"run": "touch relay-tests", "if": "^relay/"}])
        os.remove(os.path.join(path, "b.txt"))
        self.assertEqual(bugflow.changed_paths(path), [])
        self.assertEqual(self.run_verify(path)[0], 0)
        self.assertTrue(os.path.exists(os.path.join(path, "relay-tests")))

    def test_a_branch_cant_change_its_own_checks(self):
        path = self.repo(["touch main-check"])
        with open(os.path.join(path, bugflow.CONFIG), "w") as f:
            json.dump(dict(VALUES, verify=["touch branch-check   # when it suits"]), f)
        code, out = self.run_verify(path)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(path, "main-check")))
        self.assertFalse(os.path.exists(os.path.join(path, "branch-check")))

    def test_no_config_on_main_is_an_error(self):
        import subprocess
        path = self.repo(["touch ran"])
        subprocess.run(["git", "-C", path, "update-ref", "-d", "refs/remotes/origin/main"], check=True)
        with self.assertRaises(bugflow.ConfigError):
            self.run_verify(path)
        self.assertFalse(os.path.exists(os.path.join(path, "ran")))

    def test_nothing_to_verify(self):
        path = self.repo([])
        self.assertEqual(self.run_verify(path), (0, f"{bugflow.CONFIG} has no verify commands: nothing to run.\n"))


# A PR's description, and whether it shows a change before and after: test_workflows holds review.yml's copy to these.
SHOWN = [
    (SHOTS, True),
    ("![before](https://x/1.png)\n![after](https://x/2.png)", True),
    ("![](https://x/before.png?raw=true) ![](https://x/after-dark.png?raw=true)", True),
    ("### Before\n<img src='https://x/1.png' width=300>\n### After\n<img src='https://x/2.png' width=300>", True),
    ("**Before:**\nhttps://github.com/user-attachments/assets/aa-1\n**After:**\n"
     "https://github.com/user-attachments/assets/bb-2", True),
    ('Before:\r\n<img width="300" alt="Image" src="https://github.com/user-attachments/assets/aaa" />\r\n\r\nAfter:\r\n'
     '<img width="300" alt="Image" src="https://github.com/user-attachments/assets/bbb" />\r\n', True),
    ("before\n![](https://x/1.png)\nafter (dark): ![](https://x/2.png)", True),
    ("Before <code>x</code> broke.\nAfter https://x/y it works.\n![](https://x/1.png)\n![](https://x/2.png)", False),
    ("Before this change it was wrong.\nAfter this fix.\n![](https://x/1.png)\n![](https://x/2.png)", False),
    ("[before](https://x/1.mp4) and [after](https://x/2.mp4)", True),
    ("![before and after, side by side](https://x/both.png)", True),
    ("", False), (None, False),
    ("Before this it was wrong; after, it's right.", False),
    ("![after](https://x/after.png)", False),
    ("Before this change it was wrong.\n![after](https://x/1.png)\n![after, dark](https://x/2.png)", False),
    ("| Before | After |\n|---|---|\n| ![](https://x/1.png) | ![](https://x/1.png) |", False),  # the same one twice
    ("| Before | After |\n|---|---|\n| not possible: the test data doesn't cover it | ![](https://x/1.png) |", False),
    ("<!-- ![before](https://x/1.png) ![after](https://x/2.png) -->", False),
    ("```\n![before](https://x/1.png)\n![after](https://x/2.png)\n```", False),
]


class ScreenshotTests(unittest.TestCase):
    def test_shows_before_after(self):
        for text, shown in SHOWN:
            self.assertEqual(bugflow.shows_before_after(text), shown, text)


class WorkTests(unittest.TestCase):
    """find_work and open_pr_work against canned `gh` answers."""

    def setUp(self):
        own_home(self)
        self.cfg = bugflow.load(checkout())
        self.answers = {}
        self.real_gh = bugflow.gh
        bugflow.gh = via_rest(self.fake_gh)
        # Never this Mac's own devices: devicectl can't say, as on a Mac with none paired (tests below say otherwise).
        self.reachable, self.real_reachable = None, bugflow.devices_reachable
        patcher = mock.patch.object(bugflow, "devices_reachable", side_effect=lambda: self.reachable)
        self.asked_devices = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        bugflow.gh = self.real_gh

    def reasons(self):
        return [job["reason"] for job in bugflow.find_work(self.cfg)[0]]

    def fake_gh(self, *args):
        for key, answer in self.answers.items():
            if all(part in args for part in key):
                return answer
        # The issues the owner commented on lately, for approvals: none unless a test says (APPROVALS).
        if any(str(arg).startswith("commenter:") for arg in args):
            return []
        raise AssertionError(f"unexpected gh {args}")

    def pr(self, comments=(), inline=(), state="OPEN", mergeable="MERGEABLE", head="abc1234def", checks=(), text=""):
        fix = comment("me", f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/7",
                      "2026-01-01T00:00:00Z")
        self.answers = {
            ("closed", "pr-open"): [],
            ("pr-open",): [{"number": 3, "comments": [fix], "labels": [{"name": "size-small"}]}],
            ("approved",): [{"number": 6, "labels": []}, {"number": 5, "labels": [{"name": "size-small"}]}],
            ("fixing",): [],
            (bugflow.NEEDS_DEVICE,): [],
            ("pr", "view", "7", "state"): {"state": state},
            ("pr", "view", "7"): {"mergeable": mergeable, "commits": [{"committedDate": "2026-01-02T00:00:00Z"}],
                                  "comments": list(comments), "reviews": [], "headRefOid": head,
                                  "statusCheckRollup": list(checks), "state": "OPEN", "labels": [{"name": "fixer"}],
                                  "body": text,
                                  "author": {"login": "me"}, "isCrossRepository": False},
            ("api",): [list(inline)],
            ("issue", "view", "3"): {"comments": []},
        }

    def test_the_code_repos_pass(self):
        self.cfg = bugflow.load(checkout(dict(VALUES, code_issues={"label": "audit"})), source="code")
        self.pr(state="MERGED")
        asked = []
        fake = bugflow.gh
        bugflow.gh = lambda *args: asked.append(args) or fake(*args)
        self.assertEqual(self.reasons(), ["demo#3: PR #7 is merged", "demo#5: approved", "demo#6: approved"])
        # Every issue and PR it reads is the code repo's: none of the bug repository's (me/demo-bugs) numbers.
        repos = [args[args.index("--repo") + 1] if "--repo" in args else re.match(r"repos/([^/]+/[^/]+)/", args[1])[1]
                 for args in asked if "--repo" in args or args[0] == "api"]
        self.assertTrue(repos and set(repos) == {"me/demo"}, asked)
        self.assertTrue(any("/issues" in args[1] for args in asked) and any("/pulls/" in args[1] for args in asked),
                        asked)

    def test_a_spent_graphql_limit_holds_every_job(self):
        # Used up during the check (an open PR's read, the searches): each is skipped, said once, and nothing found
        # starts, as every job needs GraphQL (its session's gh issue and gh pr, a merge, an approval's labels).
        self.pr()
        limited = bugflow.RateLimited("graphql", int(time.time()) + 600)
        fake = self.fake_gh

        def gh(*args):
            if (args[:2] == ("pr", "view") and args[-1] != "state" or "closed" in args
                    or any(str(arg).startswith("commenter:") for arg in args)):
                raise limited
            return fake(*args)

        bugflow.gh = via_rest(gh)
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual(jobs, [])
        self.assertEqual(warnings, [f"couldn't look for approvals: {limited}",
                                    f"{limited}: PR #7 not looked at till then",
                                    f"{limited}: fixes GitHub closed at the merge not looked for till then",
                                    f"{limited}: nothing starts till then"])
        # Used up already (gh noted when it resets): the check asks GitHub nothing at all.
        with open(bugflow.rate_file("graphql"), "w") as f:
            f.write(f"{limited.until}\n")
        asked = []
        bugflow.gh = lambda *args: asked.append(args)
        self.assertEqual(bugflow.find_work(self.cfg), ([], [f"{limited}: nothing starts till then"]))
        self.assertEqual(asked, [])
        # A spent REST limit leaves nothing to go on with: the check can't read GitHub.
        os.remove(bugflow.rate_file("graphql"))

        def rest_spent(*args):
            if "approved" in args:
                raise bugflow.RateLimited("core", 2000000000)
            return fake(*args)

        bugflow.gh = via_rest(rest_spent)
        with self.assertRaises(bugflow.RateLimited):
            bugflow.find_work(self.cfg)

    def test_merged_and_approved(self):
        self.pr(state="MERGED")
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual([(j["kind"], j["issue"], j["tier"], j["reason"]) for j in jobs], [
            ("close", 3, "housekeeping", "#3: PR #7 is merged"),
            ("fix", 5, "small", "#5: approved"),
            ("fix", 6, "large", "#6: approved"),  # no size label: large; oldest first
        ])
        self.assertEqual(warnings, [])

    def test_open_pr_with_nothing_new(self):
        self.pr()
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_owner_comment_after_the_last_commit(self):
        self.pr(comments=[comment("me", "please rename it", "2026-01-03T00:00:00Z")])
        job = bugflow.find_work(self.cfg)[0][0]
        self.assertEqual((job["kind"], job["tier"], job["reason"]), ("review", "small", "#3: Sam commented on PR #7"))

    def test_fixer_reply_and_bare_review_are_not_the_owner(self):
        self.pr(comments=[comment("me", "/review", "2026-01-03T00:00:00Z"),
                          comment("me", f"{bugflow.MARK}\nanswered", "2026-01-03T00:00:00Z")])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_review_findings_count_rounds(self):
        summary = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes",
                          "2026-01-03T00:00:00Z")
        self.pr(comments=[summary])
        self.assertIn("#3: review of PR #7 has findings (round 1)", self.reasons())
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge", "2026-01-03T00:00:00Z")
        self.pr(comments=[good])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        rounds = [comment("me", f"/review\n{bugflow.MARK}\n### {bugflow.ADDRESSED}", "2026-01-01T12:00:00Z")] * 2
        self.pr(comments=rounds + [summary])
        job = bugflow.find_work(self.cfg)[0][0]
        self.assertIn("still has findings after two rounds", job["reason"])
        self.assertEqual((job["kind"], job["tier"]), ("notify", "housekeeping"))

    def test_conflicts_with_main(self):
        self.pr(mergeable="CONFLICTING")
        job = bugflow.find_work(self.cfg)[0][0]
        self.assertEqual((job["kind"], job["tier"], job["reason"]), ("review", "small", "#3: PR #7 conflicts with main"))
        # The owner's words come first; the same run merges main too.
        self.pr(mergeable="CONFLICTING", comments=[comment("me", "please rename it", "2026-01-03T00:00:00Z")])
        self.assertEqual(self.reasons()[0], "#3: Sam commented on PR #7")
        # Not while GitHub is still working it out.
        self.pr(mergeable="UNKNOWN")
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_conflicts_left_for_the_owner_until_a_new_commit(self):
        left = f"{bugflow.MARK}\n### ⚠️ {bugflow.CONFLICTS_LEFT}\nneeds a decision"
        self.pr(mergeable="CONFLICTING", comments=[comment("me", left, "2026-01-03T00:00:00Z")])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        # A note from before the PR's last commit doesn't count.
        self.pr(mergeable="CONFLICTING", comments=[comment("me", left, "2026-01-01T12:00:00Z")])
        self.assertIn("#3: PR #7 conflicts with main", self.reasons())

    def test_failing_checks_are_the_fixers(self):
        failed = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED",
                  "conclusion": "FAILURE", "startedAt": "2026-01-02T01:00:00Z"}
        self.pr(checks=[failed])
        job = bugflow.find_work(self.cfg)[0][0]
        self.assertEqual((job["kind"], job["tier"], job["reason"]), ("review", "small", "#3: PR #7 has failing checks"))
        # Not while they're still running, nor for the review's own status (its findings are the summary's).
        self.pr(checks=[dict(failed, status="IN_PROGRESS", conclusion="")])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        self.pr(checks=[{"__typename": "StatusContext", "context": "Claude review", "state": "FAILURE"}])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        # Conflicts come first; the same run fixes both.
        self.pr(checks=[failed], mergeable="CONFLICTING")
        self.assertEqual(self.reasons()[0], "#3: PR #7 conflicts with main")
        # Left for the owner until a new commit, and after three tries.
        left = comment("me", f"{bugflow.MARK}\n### ⚠️ {bugflow.CHECKS_LEFT}\nneeds a decision", "2026-01-03T00:00:00Z")
        self.pr(checks=[failed], comments=[left])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        self.pr(checks=[failed], comments=[dict(left, createdAt="2026-01-01T12:00:00Z")])
        self.assertIn("#3: PR #7 has failing checks", self.reasons())
        tried = comment("me", f"{bugflow.MARK}\n### {bugflow.CHECKS_FIXED}", "2026-01-01T12:00:00Z")
        self.pr(checks=[failed], comments=[tried] * 2)
        self.assertIn("#3: PR #7 has failing checks", self.reasons())
        self.pr(checks=[failed], comments=[tried] * 3)
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_merges_once_checks_pass(self):
        ok = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED",
              "conclusion": "SUCCESS", "startedAt": "2026-01-02T01:00:00Z"}
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no\n**Reviewed:** `abc1234`",
                       "2026-01-03T00:00:00Z")
        low = comment("github-actions", "### 🛡 Risk (Claude): low\n**Checked:** `abc1234`", "2026-01-03T00:00:01Z")
        reviewed = {"__typename": "StatusContext", "context": "Claude review", "state": "SUCCESS"}
        self.pr(comments=[good, low], checks=[ok, reviewed])
        view = self.answers[("pr", "view", "7")]
        view["labels"].append({"name": "risk-low"})
        jobs = bugflow.find_work(self.cfg)[0]
        self.assertEqual([(j["kind"], j["issue"], j["tier"], j["reason"]) for j in jobs][0],
                         ("merge", 3, "none", "#3: PR #7 is ready to merge (low risk, looks good, checks passed)"))
        view["statusCheckRollup"] = [dict(ok, status="IN_PROGRESS", conclusion="")]
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_screenshots_wait_for_a_thumbs_up(self):
        ok = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED",
              "conclusion": "SUCCESS", "startedAt": "2026-01-02T01:00:00Z"}
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** yes\n"
                       "**Reviewed:** `abc1234`", "2026-01-03T00:00:00Z")
        low = comment("github-actions", "### 🛡 Risk (Claude): low\n**Checked:** `abc1234`", "2026-01-03T00:00:01Z")
        reviewed = {"__typename": "StatusContext", "context": "Claude review", "state": "SUCCESS"}

        def first(labels, comments=(), reactions=(), text=SHOTS):
            self.pr(comments=[good, low, *comments], checks=[ok, reviewed], text=text)
            self.answers[("pr", "view", "7")]["labels"] += [{"name": name} for name in ["risk-low", *labels]]
            self.answers = {("api", "repos/me/demo/issues/7/reactions"): [list(reactions)], **self.answers}
            job = bugflow.find_work(self.cfg)[0][0]
            return job["kind"], job["reason"]

        self.assertEqual(first(["screenshots"]), ("ask", "#3: PR #7 is ready but for Sam's 👍"))
        self.assertEqual(first(["screenshots", "awaiting-approval"]), ("fix", "#5: approved"))
        # A 👍 since the last commit merges it, as a comment or a reaction from the owner.
        thumbs = comment("me", "👍🏽", "2026-01-03T00:00:02Z")
        self.assertEqual(first(["screenshots", "awaiting-approval"], [thumbs])[0], "merge")
        liked = {"user": {"login": "me"}, "content": "+1", "created_at": "2026-01-03T00:00:02Z"}
        self.assertEqual(first(["screenshots"], reactions=[liked])[0], "merge")
        self.assertEqual(first(["screenshots"], reactions=[liked | {"user": {"login": "someone"}}])[0], "ask")
        self.assertEqual(first(["screenshots"], reactions=[liked | {"created_at": "2026-01-01T00:00:00Z"}])[0], "ask")
        # After the last commit's date but before the review of it: given to other code (a clock behind, a date set).
        self.assertEqual(first(["screenshots"], reactions=[liked | {"created_at": "2026-01-02T12:00:00Z"}])[0], "ask")
        # A high rating isn't lifted by a 👍.
        self.pr(comments=[good, comment("github-actions", "### 🛡 Risk (Claude): high\n**Checked:** `abc1234`",
                                        "2026-01-03T00:00:01Z"), thumbs], checks=[ok, reviewed])
        self.answers[("pr", "view", "7")]["labels"] += [{"name": "risk-high"}, {"name": "screenshots"}]
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        # Without screenshots it's blocked, not waiting for a 👍: the label comes off.
        self.assertEqual(first(["needs-screenshots", "awaiting-approval"]),
                         ("ask", "#3: PR #7 no longer waits for Sam's 👍"))
        self.assertEqual(first(["needs-screenshots"]), ("fix", "#5: approved"))
        self.assertEqual(first(["needs-screenshots"], [thumbs])[0], "merge")  # the owner's 👍 is the input it waited for
        # On screen by the review's word, and not shown before and after, whatever its label says: back to the fixer.
        missing = ("review", "#3: PR #7 changes what's on screen but has no before/after screenshots")
        self.assertEqual(first([], text=""), missing)
        self.assertEqual(first(["screenshots"], text=""), missing)
        self.assertEqual(first(["screenshots"], text="![after](https://x/after.png)"), missing)
        # Once per PR: then it's blocked for the owner, whatever the fixer answered, and labeled so once.
        answered = comment("me", f"{bugflow.MARK}\nthe test data doesn't cover it", "2026-01-03T00:00:03Z")
        blocked = ("ask", "#3: PR #7 is blocked: it needs before/after screenshots")
        self.assertEqual(first([], [answered], text=""), blocked)
        self.assertEqual(first(["needs-screenshots"], [answered], text=""), ("fix", "#5: approved"))
        again = good | {"createdAt": "2026-01-04T00:00:00Z"}
        self.assertEqual(first([], [answered, again], text=""), blocked)
        self.assertEqual(first([], [answered, thumbs | {"createdAt": "2026-01-03T00:00:04Z"}], text="")[0], "merge")
        # A review with findings goes the findings' way, with their two-round cap.
        findings = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes\n**On screen:** yes\n"
                           "**Reviewed:** `abc1234`", "2026-01-03T00:00:02Z")
        self.assertEqual(first([], [findings], text=""), ("review", "#3: review of PR #7 has findings (round 1)"))

    def test_missing_screenshots_on_a_high_risk_fix(self):
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n"
                       "**On screen:** yes\n**Reviewed:** `abc1234`", "2026-01-03T00:00:00Z")
        high = comment("github-actions", "### 🛡 Risk (Claude): high\n**Checked:** `abc1234`", "2026-01-03T00:00:01Z")
        self.pr(comments=[good, high])
        self.answers[("pr", "view", "7")]["labels"].append({"name": "risk-high"})
        self.assertEqual(self.reasons()[0], "#3: PR #7 changes what's on screen but has no before/after screenshots")

    def test_findings_in_a_good_review_wait_for_a_thumbs_up(self):
        ok = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED",
              "conclusion": "SUCCESS", "startedAt": "2026-01-02T01:00:00Z"}
        low = comment("github-actions", "### 🛡 Risk (Claude): low\n**Checked:** `abc1234`", "2026-01-03T00:00:01Z")
        reviewed = {"__typename": "StatusContext", "context": "Claude review", "state": "SUCCESS"}
        for findings, kind in [("**Findings:** None.\n", "merge"), ("**Findings:** None\n", "merge"),
                               ("- **Findings**: none. Finding 1 is fixed.\n", "merge"),
                               ("**Findings:**\nNone.\n", "merge"), ("**Findings:**\n- None.\n", "merge"),
                               ("**Findings:**\n1. `a.py:3` small\n", "ask"), ("**Findings:** 1. `a.py:3` small\n", "ask"),
                               ("**Findings:** None of the earlier ones is fixed.\n", "ask"), ("**Findings:**\n", "ask"),
                               ("**Findings:** None.\n" + bugflow.OFF_DIFF + "\n- `a.py:9`: far\n", "ask"), ("", "ask")]:
            good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n{findings}"
                           "**On screen:** no\n**Reviewed:** `abc1234`", "2026-01-03T00:00:00Z")
            self.pr(comments=[good, low], checks=[ok, reviewed])
            self.answers[("pr", "view", "7")]["labels"].append({"name": "risk-low"})
            self.assertEqual(bugflow.find_work(self.cfg)[0][0]["kind"], kind, findings)

    def test_a_thumbs_up_that_didnt_count_is_said(self):
        from datetime import datetime, timezone
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        other = os.path.join(home, "me--other")  # another repo's session: its `gh` is the owner's here too
        os.makedirs(other)

        def local(text):
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")

        with open(os.path.join(other, "runs.log"), "w") as f:
            f.write(f"{local('2026-01-03T00:05:00')} start o-1 (small: sonnet, medium): #9: approved\n"
                    f"{local('2026-01-03T00:15:00')} end   o-1 (exit 0): $0.10 done\n")
        ok = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED",
              "conclusion": "SUCCESS", "startedAt": "2026-01-02T01:00:00Z"}
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** yes\n"
                       "**Reviewed:** `abc1234`", "2026-01-03T00:00:00Z")
        low = comment("github-actions", "### 🛡 Risk (Claude): low\n**Checked:** `abc1234`", "2026-01-03T00:00:01Z")
        reviewed = {"__typename": "StatusContext", "context": "Claude review", "state": "SUCCESS"}
        during = comment("me", "👍", "2026-01-03T00:10:00Z")

        def first(comments=(), reactions=()):
            self.pr(comments=[good, low, *comments], checks=[ok, reviewed], text=SHOTS)
            self.answers[("pr", "view", "7")]["labels"] += [{"name": n} for n in ("risk-low", "screenshots", AWAITING)]
            self.answers = {("api", "repos/me/demo/issues/7/reactions"): [list(reactions)], **self.answers}
            job = bugflow.find_work(self.cfg)[0][0]
            return job["kind"], job["reason"]

        AWAITING = bugflow.AWAITING
        self.assertEqual(first([during]), ("ask", "#3: Sam's 👍 on PR #7 came while a bugflow session was going"))
        liked = {"user": {"login": "me"}, "content": "+1", "created_at": "2026-01-03T00:12:00Z"}
        self.assertEqual(first(reactions=[liked])[0], "ask")  # a reaction too
        self.assertEqual(first([during], [liked | {"created_at": "2026-01-03T00:20:00Z"}])[0], "merge")  # one counted
        self.assertEqual(first()[0], "fix")  # no 👍 at all: nothing to say
        # Said once: the runner's note after the latest 👍 settles it, until another 👍 that doesn't count either.
        note = comment("me", f"{bugflow.REVIEW_MARK}\n{bugflow.UNCOUNTED}\nYour 👍", "2026-01-03T00:30:00Z")
        self.assertEqual(first([during, note])[0], "fix")
        self.assertEqual(first([during, comment("someone", note["body"], "2026-01-03T00:30:00Z")])[0], "ask")
        with open(os.path.join(other, "runs.log"), "a") as f:
            f.write(f"{local('2026-01-03T00:40:00')} start o-2 (small: sonnet, medium): #9: approved\n"
                    f"{local('2026-01-03T00:45:00')} end   o-2 (exit 0): $0.10 done\n")
        self.assertEqual(first([during, note, comment("me", "👍", "2026-01-03T00:41:00Z")])[0], "ask")
        # Not while a session is going now: a 👍 then wouldn't count either.
        with open(os.path.join(other, "runs.log"), "a") as f:
            f.write(f"{local('2026-01-03T00:50:00')} start o-3 (small: sonnet, medium): #9: approved\n")
        os.makedirs(os.path.join(other, "run.lock"))
        with open(os.path.join(other, "run.lock", "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        self.assertEqual(first([during])[0], "fix")
        # Nor while a side job goes (device data, a local review), beside the run holding the lock or with none: its
        # claim names its sessions, though another session started after it.
        with open(os.path.join(other, "runs.log"), "a") as f:
            f.write(f"{local('2026-01-03T01:00:00')} end   o-3 (exit 0): $0.10 done\n"
                    f"{local('2026-01-03T01:10:00')} start o-4 (large: sonnet, high): #8: needs device data\n"
                    f"{local('2026-01-03T01:11:00')} start o-5 (small: sonnet, medium): #9: approved\n"
                    f"{local('2026-01-03T01:12:00')} end   o-5 (exit 0): $0.10 done\n")
        shutil.rmtree(os.path.join(other, "run.lock"))
        late = comment("me", "👍", "2026-01-03T01:30:00Z")
        claim = os.path.join(other, "claims", "bugs-8")
        os.makedirs(claim)
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        with open(os.path.join(claim, "sessions"), "w") as f:
            f.write("o-4\n")
        self.assertEqual(first([during, note, late])[0], "fix")
        # Its process gone: only until its stream was last written (none here: its start), so the 👍 counts.
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write("999999\n")
        self.assertEqual(first([during, note, late])[0], "merge")

    def test_a_run_s_session_before_a_side_job_s_start_is_going(self):
        """The run's housekeeping (or fix), no longer its log's last start once a side job's starts beside it, still
        lasts until now while the run holds the lock: a quiet build in it leaves no gap a 👍 could fall in."""
        import time
        state = tempfile.mkdtemp()
        os.makedirs(os.path.join(state, "runs"))
        lock = os.path.join(state, "run.lock")
        os.makedirs(lock)
        with open(os.path.join(lock, "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        taken = int(time.time()) - 1200
        os.utime(os.path.join(lock, "pid"), (taken, taken))

        def stamp(at):
            return datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M:%S")

        with open(os.path.join(state, "runs.log"), "w") as f:
            f.write(f"{stamp(taken - 3600)} start old (large: opus, high): #1: approved\n"
                    f"{stamp(taken)} start h (housekeeping: sonnet, low): #2: PR #9 is merged\n"
                    f"{stamp(taken + 300)} start s (large: opus, high): #4: needs device data\n"
                    f"{stamp(taken + 400)} end   s (exit 0): $0.10 done\n")
        quiet = time.time() - 600
        for name in ("old", "h"):
            path = os.path.join(state, "runs", f"20260101-000000-{name}.jsonl")
            open(path, "w").close()
            os.utime(path, (quiet, quiet))
        windows = dict(zip(("old", "h", "s"), sorted(bugflow.repo_windows(state))))
        self.assertGreater(windows["h"][1].timestamp(), time.time() - 5)
        # One an earlier run left without an end, before this run took the lock: only until its stream's last write.
        self.assertLess(windows["old"][1].timestamp(), quiet + 1)
        # The run gone: the housekeeping's window too ends at its stream's last write.
        with open(os.path.join(lock, "pid"), "w") as f:
            f.write("999999\n")
        windows = sorted(bugflow.repo_windows(state))
        self.assertLess(windows[1][1].timestamp(), quiet + 1)
        # A side job's session going with no run at all, another session started and ended after it: going until now
        # while its claim's process is alive, and only to its stream's last write once it's gone.
        shutil.rmtree(lock)
        with open(os.path.join(state, "runs.log"), "a") as f:
            f.write(f"{stamp(taken + 500)} start d (large: opus, high): #7: needs device data\n"
                    f"{stamp(taken + 600)} start r (review: opus, high): #8: review of PR #10 at abc1234\n"
                    f"{stamp(taken + 700)} end   r (exit 0): $0.10 done\n")
        path = os.path.join(state, "runs", "20260101-000000-d.jsonl")
        open(path, "w").close()
        os.utime(path, (quiet, quiet))
        claim = os.path.join(state, "claims", "bugs-7")
        os.makedirs(claim)
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        with open(os.path.join(claim, "sessions"), "w") as f:
            f.write("d\n")

        def window(session):
            starts = [line.split()[3] for line in open(os.path.join(state, "runs.log")) if " start " in line]
            return sorted(bugflow.repo_windows(state))[starts.index(session)]

        self.assertGreater(window("d")[1].timestamp(), time.time() - 5)
        # Its pid another process's, started after it was written: the claim's process is gone.
        os.utime(os.path.join(claim, "pid"), (0, 0))
        self.assertLess(window("d")[1].timestamp(), quiet + 1)
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write("999999\n")
        self.assertLess(window("d")[1].timestamp(), quiet + 1)
        # Its job killed outright (-9) or its claim taken over, but its Claude session still going: a process naming
        # it keeps it going.
        import subprocess
        sid = "d-5b0e7c1a-live"
        with open(os.path.join(state, "runs.log"), "a") as f:
            f.write(f"{stamp(taken + 800)} start {sid} (large: opus, high): #11: needs device data\n")
        path = os.path.join(state, "runs", f"20260101-000000-{sid}.jsonl")
        open(path, "w").close()
        written = time.time() - 100
        os.utime(path, (written, written))
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "--session-id", sid])
        self.addCleanup(proc.kill)
        self.assertGreater(window(sid)[1].timestamp(), time.time() - 5)
        proc.kill()
        proc.wait()
        self.assertLess(window(sid)[1].timestamp(), written + 1)

    def local(self):
        """review.local on, with a state directory of its own."""
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        self.cfg = bugflow.load(checkout(dict(VALUES, review={"local": True})))
        reviews = os.path.join(home, "me--demo", "reviews")
        os.makedirs(reviews)
        return reviews

    def test_local_review_of_a_push_nothing_reviewed(self):
        self.local()
        self.pr()
        job = bugflow.find_work(self.cfg)[0][0]
        self.assertEqual((job["kind"], job["issue"], job["tier"], job["reason"]),
                         ("localreview", 3, "review", "#3: PR #7 has a push to review (abc1234)"))
        # Off, the Review workflow reviews it.
        self.cfg = bugflow.load(checkout())
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        # Reviewed: by the local review (its summary, posted as the owner but marked, isn't the owner's words) or the
        # Action, at that commit.
        reviews = self.local()
        good = f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Reviewed:** `abc1234def`"
        self.pr(comments=[comment("me", good, "2026-01-03T00:00:00Z")])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        action = f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Reviewed:** abc1234"
        self.pr(comments=[comment("github-actions", action, "2026-01-03T00:00:00Z")])
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])
        # A newer push is reviewed again; the owner's own words naming a commit aren't a review.
        self.pr(comments=[comment("me", good, "2026-01-03T00:00:00Z")], head="fff0000")
        self.assertEqual(bugflow.find_work(self.cfg)[0][0]["kind"], "localreview")
        self.pr(comments=[comment("me", f"{bugflow.SUMMARY}\n**Reviewed:** `fff0000`", "2026-01-03T00:00:00Z")],
                head="fff0000")
        self.assertEqual(bugflow.find_work(self.cfg)[0][0]["kind"], "review")
        # Findings in a local review start a round, as the Action's do.
        findings = good.replace("looks good to merge", "merge after fixes")
        self.pr(comments=[comment("me", findings, "2026-01-03T00:00:00Z")])
        self.assertIn("#3: review of PR #7 has findings (round 1)", self.reasons())
        # The fixer's own review, from before it pushed: it weighed those findings then, so they're the owner's.
        own = findings.replace(bugflow.SUMMARY, f"{bugflow.SELF_MARK}\n{bugflow.SUMMARY}")
        self.pr(comments=[comment("me", own, "2026-01-03T00:00:00Z")])
        job = bugflow.find_work(self.cfg)[0][0]
        self.assertEqual(job["kind"], "notify")
        self.assertIn("still has findings after the fixer's own review", job["reason"])
        # Posted, by review.py's mark, though GitHub doesn't list the summary yet.
        open(os.path.join(reviews, "done-fff0000"), "w").close()
        self.pr(head="fff0000")
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_the_rest_of_a_local_review_github_couldnt_be_reached_for(self):
        reviews = self.local()
        good = f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Reviewed:** `abc1234def`"
        for tries, kinds in ((0, ["finish", "fix", "fix"]), (bugflow.FINISH_TRIES, ["fix", "fix"])):
            with open(os.path.join(reviews, "unfinished-abc1234def"), "w") as f:
                json.dump({"tries": tries}, f)
            self.pr(comments=[comment("me", good, "2026-01-03T00:00:00Z")])
            self.assertEqual([j["kind"] for j in bugflow.find_work(self.cfg)[0]], kinds)
        # Its summary never got there: reviewed again.
        self.pr()
        self.assertEqual(bugflow.find_work(self.cfg)[0][0]["kind"], "localreview")

    def test_local_review_failed_twice_is_the_owners(self):
        reviews = self.local()
        with open(os.path.join(reviews, "failed-abc1234def"), "w") as f:
            f.write("no summary\nno summary\n")
        self.pr()
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual([j["kind"] for j in jobs], ["fix", "fix"])
        self.assertIn("failed twice at abc1234", warnings[0])

    def test_device_data_before_fixes(self):
        self.cfg = bugflow.load(checkout(notes=NOTES + "\n## Devices\n\nTools/phones.sh pull <phone>\n"))
        self.pr()
        self.answers[(bugflow.NEEDS_DEVICE,)] = [{"number": 9}, {"number": 8}]
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual([(j["kind"], j["issue"], j["tier"], j["reason"]) for j in jobs], [
            ("device", 8, "large", "#8: needs device data"),
            ("device", 9, "large", "#9: needs device data"),
            ("fix", 5, "small", "#5: approved"),
            ("fix", 6, "large", "#6: approved"),
        ])
        self.assertEqual(warnings, [])
        # Without a Devices section the fixer has no way to get it: the owner hears instead.
        self.cfg = bugflow.load(checkout())
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual([j["kind"] for j in jobs], ["fix", "fix"])
        self.assertIn("#9 is labeled needs-device, but .github/bugflow.md has no Devices section", warnings[1])
        # Nor with an empty one, which triage counts as none too.
        self.cfg = bugflow.load(checkout(notes=NOTES + "\n## Devices\n\n"))
        self.assertEqual([j["kind"] for j in bugflow.find_work(self.cfg)[0]], ["fix", "fix"])

    def test_device_data_waits_while_no_device_is_reachable(self):
        self.cfg = bugflow.load(checkout(notes=NOTES + "\n## Devices\n\nTools/phones.sh pull <phone>\n"))
        self.pr()
        self.answers[(bugflow.NEEDS_DEVICE,)] = [{"number": 9}, {"number": 8}]
        path = os.path.join(bugflow.state_dir(self.cfg), bugflow.DEVICE_WAITING)

        def device_jobs():
            jobs, warnings = bugflow.find_work(self.cfg)
            return ([(j["kind"], j["issue"], j["reason"]) for j in jobs if j["kind"] in ("device", "unreachable")],
                    [w for w in warnings if "device" in w])

        # Paired devices, none on the network: no session, a warning each, and when each began waiting kept.
        self.reachable = False
        self.assertEqual(device_jobs(), ([], ["#8 needs device data; no device reachable (waiting)",
                                              "#9 needs device data; no device reachable (waiting)"]))
        self.assertEqual(self.asked_devices.call_count, 1)   # once a check, not once an issue
        with open(path) as f:
            began = json.load(f)
        self.assertEqual(set(began), {"bugs-8", "bugs-9"})
        # The next check keeps when it began: the day isn't started again.
        os.utime(path, (0, 0))
        device_jobs()
        with open(path) as f:
            self.assertEqual(json.load(f), began)
        # A day of it for #9: the runner gives up on it, with no session; #8 still waits.
        bugflow.keep_device_waiting(self.cfg, {"bugs-8": time.time() - 3600, "bugs-9": time.time() - 86400 - 1})
        self.assertEqual(device_jobs(), ([("unreachable", 9, "#9: no device reachable for a day")],
                                         ["#8 needs device data; no device reachable (waiting)"]))
        jobs = bugflow.find_work(self.cfg)[0]
        self.assertEqual([j["kind"] for j in jobs], ["unreachable", "fix", "fix"])
        self.assertEqual(jobs[0]["tier"], "none")
        # No longer labeled needs-device (given up, or taken off by hand): dropped, so adding it again starts the day
        # again. Another source's waits are kept as they are.
        with open(path) as f:
            others = json.load(f) | {"code-9": 5}
        with open(path, "w") as f:
            json.dump(others, f)
        self.answers[(bugflow.NEEDS_DEVICE,)] = [{"number": 8}]
        device_jobs()
        with open(path) as f:
            self.assertEqual(set(json.load(f)), {"bugs-8", "code-9"})
        # A device on the network: the session goes, and nothing waits any more.
        self.reachable = True
        self.assertEqual(device_jobs(), ([("device", 8, "#8: needs device data")], []))
        with open(path) as f:
            self.assertEqual(json.load(f), {"code-9": 5})
        # devicectl can't say, or knows no devices (the Devices section may name one it doesn't): as before.
        self.reachable = None
        self.assertEqual(device_jobs(), ([("device", 8, "#8: needs device data")], []))
        # Nothing labeled needs-device: devicectl isn't asked at all.
        self.asked_devices.reset_mock()
        self.answers[(bugflow.NEEDS_DEVICE,)] = []
        bugflow.find_work(self.cfg)
        self.asked_devices.assert_not_called()

    def test_devices_reachable(self):
        import apps
        phone, pad, other = ("Phone", "u1", []), ("Pad", "u2", ["kids"]), ("Other", "u3", [])
        for found, known, reachable in (
                (None, [phone], None), ({}, [phone], None),
                # Every device bugflow knows of off the network: none could answer.
                ({"u1": ("Phone", False), "u2": ("Pad", False)}, [phone, pad], False),
                ({"u1": ("Phone", False), "u9": ("Watch", False)}, [phone], False),
                # One on the network, whichever it is: it may be the one.
                ({"u1": ("Phone", False), "u2": ("Pad", True)}, [phone, pad], True),
                ({"u1": ("Phone", False), "u9": ("Mac's own", True)}, [phone], True),
                # Only devices bugflow doesn't know off the network (or none it knows of): the Devices section may get
                # the data some way devicectl doesn't see, so it can't say.
                ({"u9": ("Away", False)}, [phone, other], None), ({"u1": ("Phone", False)}, [], None)):
            with self.subTest(found=found, known=known), \
                    mock.patch.object(apps, "paired", return_value=found) as paired, \
                    mock.patch.object(apps, "devices", return_value=known):
                self.assertIs(self.real_reachable(), reachable)
                # A tunnel still coming up counts: a session's first question would bring it up.
                paired.assert_called_once_with(connecting=True, timeout=30)

    def test_closed_by_github_at_the_merge(self):
        # A closing keyword in the PR closed the issue at the merge: no close-out ran, so no "✅ Fixed" comment. Closed
        # out now; not once it has the comment, nor one closed as not planned, nor one whose PR didn't merge.
        self.pr()
        fix = comment("me", f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/8",
                      "2026-01-01T00:00:00Z")
        done = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\nFixed by https://github.com/me/demo/pull/9",
                       "2026-01-02T00:00:00Z")
        at = "2026-01-03T00:00:02Z"
        self.answers[("closed", "pr-open")] = [
            {"number": 4, "comments": [fix], "stateReason": "COMPLETED", "closedAt": at},
            {"number": 10, "comments": [fix, done], "stateReason": "COMPLETED", "closedAt": at},
            {"number": 11, "comments": [fix], "stateReason": "NOT_PLANNED", "closedAt": at},
            {"number": 12, "comments": [], "stateReason": "COMPLETED", "closedAt": at},
            {"number": 13, "comments": [fix], "closedAt": at},  # no reason: not taken for completed
            {"number": 14, "comments": [fix], "stateReason": "COMPLETED", "closedAt": "2026-01-03T01:00:00Z"},  # by hand
            # Closed before its PR merged (by hand, just ahead of the merge): GitHub never closes it before.
            {"number": 16, "comments": [fix], "stateReason": "COMPLETED", "closedAt": "2026-01-03T00:00:00Z"},
            # The fixer left a note on it since it closed ("Merged, but not closing"): the owner's now.
            {"number": 15, "comments": [fix, comment("me", f"{bugflow.MARK}\n### ⚠️ Merged, but not closing",
                                                      "2026-01-03T02:00:00Z")], "stateReason": "COMPLETED", "closedAt": at},
        ]
        self.answers[("pr", "list", "merged")] = [{"number": 8, "mergedAt": "2026-01-03T00:00:01Z"}]
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual([(j["kind"], j["issue"], j["tier"], j["reason"]) for j in jobs], [
            ("close", 4, "housekeeping", "#4: PR #8 is merged, and GitHub closed it at the merge"),
            ("fix", 5, "small", "#5: approved"),
            ("fix", 6, "large", "#6: approved"),
        ])
        self.assertEqual(warnings, [])
        self.answers[("pr", "list", "merged")] = []  # closed unmerged
        self.assertEqual(self.reasons(), ["#5: approved", "#6: approved"])

    def test_grouped_fixes(self):
        # Small fixes triage linked go in one job under the oldest, either way round and through each other; a large
        # one, broken-main, one the owner hasn't approved and a link from anyone but triage don't pull one in.
        self.pr()

        def triage(text, at="2026-01-01T00:00:00Z", login=bugflow.TRIAGE_BOT):
            return comment(login, f"{bugflow.TRIAGE}\n**Bug** · high confidence · recommend fix · small fix\n{text}", at)

        small = [{"name": "size-small"}]
        self.answers[("approved",)] = [
            {"number": 12, "labels": small, "comments": [triage("**Fix with:** #8, #11 (the same screen)")]},
            {"number": 11, "labels": small, "comments": []},
            {"number": 9, "labels": small, "comments": [triage("**Fix with:** #5")]},
            {"number": 8, "labels": small, "comments": [triage("**Plan:** one line")]},
            {"number": 6, "labels": [], "comments": [triage("**Fix with:** #5")]},   # large: alone
            {"number": 5, "labels": small, "comments": []},
            {"number": 14, "labels": small + [{"name": bugflow.BROKEN}], "comments": [triage("**Fix with:** #5")]},
            {"number": 15, "labels": small, "comments": [triage("**Fix with:** #13")]},   # #13 isn't approved
            # Only the triage's word counts; and a later triage without the line leaves it alone.
            {"number": 16, "labels": small, "comments": [comment("me", "**Fix with:** #5", "2026-01-02T00:00:00Z")]},
            {"number": 17, "labels": small, "comments": [triage("**Fix with:** #5"),
                                                         triage("**Plan:** changed", "2026-01-02T00:00:00Z")]},
            # A later triage saying "none" ungroups.
            {"number": 18, "labels": small, "comments": [triage("**Fix with:** #5"),
                                                         triage("**Fix with:** none", "2026-01-02T00:00:00Z")]},
            # The same token's comment without triage's heading (another workflow's) doesn't count.
            {"number": 19, "labels": small, "comments": [triage("**Plan:** x"), comment(
                bugflow.TRIAGE_BOT, "Pulled twice already.\n**Fix with:** #5", "2026-01-02T00:00:00Z")]},
        ]
        jobs = bugflow.find_work(self.cfg)[0]
        self.assertEqual([(j["kind"], j["issue"], j["tier"], j["reason"]) for j in jobs], [
            ("fix", 5, "small", "#5: approved, with #9"),
            ("fix", 6, "large", "#6: approved"),
            ("fix", 8, "small", "#8: approved, with #11, #12"),
            ("fix", 14, "small", "#14: approved"),
            ("fix", 15, "small", "#15: approved"),
            ("fix", 16, "small", "#16: approved"),
            ("fix", 17, "small", "#17: approved"),
            ("fix", 18, "small", "#18: approved"),
            ("fix", 19, "small", "#19: approved"),
        ])
        # At most GROUP_MAX to a group, the rest in groups of their own.
        self.answers[("approved",)] = [{"number": n, "labels": small, "comments": [triage(f"**Fix with:** #{n - 1}")]}
                                       for n in range(20, 20 + bugflow.GROUP_MAX + 2)]
        self.assertEqual(self.reasons(), [
            "#20: approved, with " + ", ".join(f"#{n}" for n in range(21, 20 + bugflow.GROUP_MAX)),
            f"#{20 + bugflow.GROUP_MAX}: approved, with #{21 + bugflow.GROUP_MAX}"])

    def test_waiting_issues(self):
        # An issue whose triage says another lands first (**After:**, or a "⏳ Waits for" notice from the other's
        # **Before:**) is held, approved or not, until that one's fix PR merges or it's closed as fixed.
        self.pr()   # #3 is pr-open, its PR #7 open

        def triage(text, at="2026-01-01T00:00:00Z"):
            return comment(bugflow.TRIAGE_BOT, f"{bugflow.TRIAGE}\n**Request** · recommend fix · large fix\n{text}", at)

        def waits(n, at="2026-01-02T00:00:00Z", login=bugflow.TRIAGE_BOT):
            return comment(login, f"{bugflow.WAITS} #{n} (Triage)\n#{n}'s plan has to land first.\n"
                                  f"<!-- bugflow-after: {n} -->", at)

        later = "2026-01-03T00:00:00Z"
        self.answers[("approved",)] = [
            {"number": 20, "labels": [], "comments": [triage("**After:** #3")]},       # its PR is open
            {"number": 21, "labels": [], "comments": [triage("- **After:** #22 (adds the setting)")]},
            {"number": 22, "labels": [], "comments": []},                              # approved, not fixed yet
            {"number": 23, "labels": [], "comments": [triage("**After:** #40")]},      # open
            {"number": 24, "labels": [], "comments": [triage("**After:** #41")]},      # closed by the fixer's close-out
            {"number": 25, "labels": [], "comments": [triage("**After:** #42")]},      # closed without a fix
            {"number": 36, "labels": [], "comments": [triage("**After:** #44")]},      # closed "completed", by hand
            # A later triage without the line keeps the wait; only "none" drops it.
            {"number": 26, "labels": [], "comments": [triage("**After:** #3"), triage("**Plan:** changed", later)]},
            {"number": 27, "labels": [], "comments": [triage("**After:** #3"), triage("**After:** none", later)]},
            # The other's triage said **Before:**: the workflow's notice holds it, unless a later **After:** says not.
            {"number": 28, "labels": [], "comments": [triage("**Plan:** x"), waits(22)]},
            {"number": 29, "labels": [], "comments": [triage("**Plan:** x"), waits(22, login="me")]},  # not triage's
            {"number": 30, "labels": [], "comments": [waits(22), triage("**After:** none", later)]},
            # Only the triage's word counts.
            {"number": 31, "labels": [], "comments": [comment("me", "**After:** #22", later)]},
            # Each waiting for the other: neither goes, with a warning.
            {"number": 32, "labels": [], "comments": [triage("**After:** #33")]},
            {"number": 33, "labels": [], "comments": [triage("**After:** #32")]},
        ]
        fixed = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\nFixed by …", "2026-01-02T00:00:00Z")
        self.answers[("view", "40")] = {"state": "OPEN", "comments": []}
        self.answers[("view", "41")] = {"state": "CLOSED", "comments": [fixed]}
        self.answers[("view", "42")] = {"state": "CLOSED", "comments": []}
        # Only the fixer's own "✅ Fixed" says the change is on main: not a closing by hand, whatever its reason.
        copied = comment("someone", f"{bugflow.MARK}\n### {bugflow.FIXED}", "2026-01-02T00:00:00Z")
        self.answers[("view", "44")] = {"state": "CLOSED", "comments": [copied]}
        fake = self.fake_gh

        def slow(*args):   # gh timing out on one issue holds what waits for it, and the check goes on
            if "43" in args:
                raise subprocess.TimeoutExpired("gh", 60)
            return fake(*args)

        bugflow.gh = via_rest(slow)
        self.answers[("approved",)] += [
            {"number": 34, "labels": [], "comments": [triage("**After:** #43")]},
            # Another repo's issue, or a link's anchor, isn't one of this repo's to wait for.
            {"number": 35, "labels": [], "comments": [triage("**After:** other/repo#3, https://example.com/a#3")]}]
        # #45 GitHub closed at its PR's merge: its close-out goes now, and what waits for it is held till the next
        # check, but without a warning (it isn't closed without a fix).
        ready = self.answers[("pr-open",)][0]["comments"][0]   # its "Fix ready", for PR #7
        self.answers[("closed", "pr-open")] = [{"number": 45, "comments": [ready], "stateReason": "COMPLETED",
                                                "closedAt": "2026-01-03T00:00:01Z"}]
        self.answers[("pr", "list", "merged")] = [{"number": 7, "mergedAt": "2026-01-03T00:00:00Z"}]
        self.answers[("approved",)].append({"number": 37, "labels": [], "comments": [triage("**After:** #45")]})
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertIn(("close", 45), [(j["kind"], j["issue"]) for j in jobs])
        self.assertEqual([j["issue"] for j in jobs if j["kind"] == "fix"], [22, 24, 27, 29, 30, 31, 35])
        for n, m in ((25, 42), (36, 44)):
            self.assertIn(f"#{n} waits for #{m} to land first, but it was closed without the fixer's fix (or couldn't "
                          f"be read): tell triage on #{n} whether it still waits", warnings)
        self.assertIn("#32, #33 each wait for another of them to land first (triage's **After:**), so none is fixed: "
                      "tell triage on one of them which goes first", warnings)
        self.assertIn("#34 waits for #43 to land first, but it was closed without the fixer's fix (or couldn't be "
                      "read): tell triage on #34 whether it still waits", warnings)
        self.assertEqual(len(warnings), 4, warnings)
        # #3's PR closed unmerged: its change isn't on main, so what waits for it stays held.
        self.answers[("pr", "view", "7", "state")] = {"state": "CLOSED"}
        jobs = bugflow.find_work(self.cfg)[0]
        self.assertEqual([j["issue"] for j in jobs if j["kind"] == "fix"], [22, 24, 27, 29, 30, 31, 35])
        # #3's PR merged: what waited for it goes.
        self.answers[("pr", "view", "7", "state")] = {"state": "MERGED"}
        jobs = bugflow.find_work(self.cfg)[0]
        self.assertEqual([j["issue"] for j in jobs if j["kind"] == "fix"], [20, 22, 24, 26, 27, 29, 30, 31, 35])

    def test_a_wait_splits_a_group(self):
        # Small fixes linked by **Fix with:**, one waiting for an issue not landed: the rest go without it.
        self.pr()

        def triage(text):
            return comment(bugflow.TRIAGE_BOT, f"{bugflow.TRIAGE}\n**Bug** · small fix\n{text}", "2026-01-01T00:00:00Z")

        small = [{"name": "size-small"}]
        self.answers[("approved",)] = [
            {"number": 8, "labels": small, "comments": []},
            {"number": 9, "labels": small, "comments": [triage("**Fix with:** #8, #10")]},
            {"number": 10, "labels": small, "comments": [triage("**After:** #3")]},
        ]
        self.assertEqual([r for r in self.reasons() if "approved" in r], ["#8: approved, with #9"])

    def test_one_pr_for_a_group(self):
        # Two issues fixed in one PR: the PR's work (a review, here) is the oldest one's job alone; once it merges,
        # each issue is closed out, from one look at the PR's state.
        self.pr(comments=[comment("me", "Rename it", "2026-01-03T00:00:00Z")])
        fix = self.answers[("pr-open",)][0]["comments"][0]
        self.answers[("pr-open",)] = [{"number": 4, "comments": [fix], "labels": [{"name": "size-small"}]},
                                      {"number": 3, "comments": [fix], "labels": [{"name": "size-small"}]}]
        self.answers[("approved",)] = []
        self.assertEqual(self.reasons(), ["#3: Sam commented on PR #7"])
        self.answers[("pr", "view", "7", "state")] = {"state": "MERGED"}
        asked = []
        fake = self.fake_gh
        bugflow.gh = via_rest(lambda *args: asked.append(args) or fake(*args))
        self.assertEqual(self.reasons(), ["#3: PR #7 is merged", "#4: PR #7 is merged"])
        self.assertEqual(sum(args[:2] == ("pr", "view") for args in asked), 1, asked)

    def test_pr_open_without_a_link_warns(self):
        self.pr()
        self.answers[("pr-open",)] = [{"number": 3, "comments": []}]
        reasons = self.reasons()
        warnings = bugflow.find_work(self.cfg)[1]
        self.assertEqual(reasons, ["#5: approved", "#6: approved"])
        self.assertIn("#3 is pr-open", warnings[0])

    def test_another_repos_pr_link_doesnt_count(self):
        other = comment("me", f"### {bugflow.FIX_READY}\n**PR:** https://github.com/me/other/pull/7", "2026-01-01T00:00:00Z")
        self.assertIsNone(bugflow.fix_pr(self.cfg, {"comments": [other]}))


def from_app(text, at="2026-01-03T00:00:00Z"):
    """A comment as BugFiler posts it, an in-app reply: with the owner's login, signed by whoever typed the name."""
    return comment("me", f'{text}\n\n<sub>From Emma, in Demo</sub>\n\n<!-- bugfiler-from {{"name":"Emma"}} -->\n',
                   at)


class BugFilerTests(unittest.TestCase):
    """BugFiler's comments post with the owner's token but are the reporter's: never the owner's, the fixer's or a
    review's, whatever they say."""

    def setUp(self):
        self.cfg = bugflow.load(checkout())

    def test_not_the_owners_words(self):
        for text in ["👍", "please make it bigger", "/approve", "/review"]:
            self.assertFalse(bugflow.from_owner(self.cfg, from_app(text)), text)
            self.assertFalse(bugflow.feedback(self.cfg, from_app(text)), text)
        self.assertTrue(bugflow.feedback(self.cfg, comment("me", "please make it bigger", "2026-01-03T00:00:00Z")))

    def test_not_the_fixers_or_a_reviews(self):
        fake = from_app(f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/8")
        real = comment("me", f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/7",
                       "2026-01-01T00:00:00Z")
        self.assertEqual(bugflow.fix_pr(self.cfg, {"comments": [real, fake]}), "7")
        device = from_app(f"{bugflow.MARK}\n### {bugflow.DEVICE_DATA}\nnothing there")
        self.assertIsNone(bugflow.device_said(self.cfg, {"comments": [device]}))
        fixed = from_app(f"{bugflow.MARK}\n### {bugflow.FIXED}")
        self.assertIsNone(bugflow.fixed_comment(self.cfg, {"comments": [fixed]}))
        self.assertFalse(bugflow.said_since_closed(
            self.cfg, {"closedAt": "2026-01-02T00:00:00Z", "comments": [fixed]}))
        summary = from_app(f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** looks good to merge")
        self.assertFalse(bugflow.from_review("me", summary))
        self.assertFalse(bugflow.is_summary("me", summary))

    def test_doesnt_hold_a_merge_or_approve_one(self):
        run = {"__typename": "CheckRun", "workflowName": "Test", "name": "test", "status": "COMPLETED",
               "conclusion": "SUCCESS"}
        commits = [{"committedDate": "2026-01-02T00:00:00Z"}]
        pr = {"state": "OPEN", "mergeable": "MERGEABLE", "labels": [], "commits": commits,
              "comments": [from_app("wait, it's still broken")], "reviews": [], "statusCheckRollup": [run]}
        self.assertIsNone(bugflow.merge_blocker("me", pr, []))
        pr["comments"].append(comment("me", "wait", "2026-01-03T00:00:00Z"))
        self.assertIn("The owner commented", bugflow.merge_blocker("me", pr, []))
        thumbs = {"comments": [from_app("👍")], "commits": commits, "headRefOid": ""}
        self.assertEqual(bugflow.thumbs_given(self.cfg, thumbs, []), [])


APPROVALS = ("issue", "list", "open", "number,labels,comments")
TRIAGED = comment("github-actions", f"{bugflow.TRIAGE} · small fix\n**Plan:** make it blue", "2026-01-01T00:00:00Z")


class ApprovalTests(unittest.TestCase):
    """The owner's 👍 (or /approve) on a plan, which the runner takes: pending_approval, find_work's approve job and
    approve(), which labels the issue and says so."""

    def setUp(self):
        own_home(self)
        self.cfg = bugflow.load(checkout())
        self.real_gh, self.real_write = bugflow.gh, bugflow.gh_write
        self.addCleanup(setattr, bugflow, "gh", self.real_gh)
        self.addCleanup(setattr, bugflow, "gh_write", self.real_write)
        self.written = []
        bugflow.gh_write = lambda *args, input=None: self.written.append((args, input)) or ""

    def pending(self, *comments, labels=()):
        issue = {"number": 5, "labels": [{"name": n} for n in labels], "comments": list(comments)}
        return bugflow.pending_approval(self.cfg, issue)

    def test_the_owners_thumbs_up_or_approve_after_the_plan(self):
        for text in ("👍", "👍🏾 but make it red", "  :+1:", ":thumbsup:", "fine by me /approve"):
            with self.subTest(text=text):
                yes = comment("me", text, "2026-01-02T00:00:00Z")
                self.assertIs(self.pending(TRIAGED, yes), yes)

    def test_not_an_approval(self):
        for who, text in [("me", "make it blue"), ("me", "is 👍 the right icon?"), ("someone", "👍"),
                          ("me", f"{bugflow.MARK}\n👍"), ("me", f"👍{bugflow.BUGFILER}{{\"name\": \"Emma\"}} -->"),
                          ("me", f"{bugflow.REVIEW_MARK}\n👍")]:
            with self.subTest(who=who, text=text):
                self.assertIsNone(self.pending(TRIAGED, comment(who, text, "2026-01-02T00:00:00Z")))

    def test_answered_or_overtaken(self):
        yes = comment("me", "👍", "2026-01-02T00:00:00Z")
        # Acted on: the runner's "Approved", or the workflow's from before the runner took approvals.
        mine = comment("me", f"{bugflow.MARK}\n{bugflow.APPROVED_MARK}\n{bugflow.APPROVED}", "2026-01-02T00:01:00Z")
        self.assertIsNone(self.pending(TRIAGED, yes, mine))
        old = comment("github-actions", "Approved, with any notes in that comment as part of the plan.",
                      "2026-01-02T00:01:00Z")
        self.assertIsNone(self.pending(TRIAGED, yes, old))
        # Taken off later, by hand or by reopening the issue after its fix (the fixer's comments between): that
        # approval is spent, and only a new one counts.
        fixed = comment("me", f"{bugflow.MARK}\n### 🛠 Fix ready (Claude, desktop)", "2026-01-02T01:00:00Z")
        self.assertIsNone(self.pending(TRIAGED, yes, mine))
        self.assertIsNone(self.pending(TRIAGED, yes, mine, fixed))
        # Another issue's triage saying it waits for this one changes no plan here: the approval still stands.
        waits = comment("github-actions", f"{bugflow.WAITS} #9 (Triage)\nx\n<!-- bugflow-after: 9 -->",
                        "2026-01-02T00:00:30Z")
        self.assertIs(self.pending(TRIAGED, yes, waits), yes)
        # A plan posted after it needs its own approval.
        self.assertIsNone(self.pending(TRIAGED, yes, TRIAGED | {"createdAt": "2026-01-03T00:00:00Z"}))
        # Another after the runner's "Approved" (a fix stopped, and the owner approves again) counts.
        again = comment("me", "👍", "2026-01-04T00:00:00Z")
        self.assertIs(self.pending(TRIAGED, yes, mine, again), again)
        # The fixer has it already.
        for label in ("approved", "fixing", "pr-open"):
            self.assertIsNone(self.pending(TRIAGED, yes, labels=[label]))

    def test_find_work_lines_up_an_approve_job_first(self):
        yes = comment("me", "👍", "2026-01-02T00:00:00Z")
        asked = []

        def fake(*args):
            asked.append(args)
            if all(part in args for part in APPROVALS) and any(str(a).startswith("commenter:me ") for a in args):
                return [{"number": 8, "labels": [{"name": "recommend-fix"}], "comments": [TRIAGED, yes]},
                        {"number": 4, "labels": [], "comments": [TRIAGED]}]
            return []
        bugflow.gh = via_rest(fake)
        jobs, _ = bugflow.find_work(self.cfg)
        self.assertEqual(jobs, [{"kind": "approve", "issue": 8, "tier": "none", "reason": "#8: Sam approved it"}])
        search = next(a for a in asked if "--search" in a and str(a[a.index("--search") + 1]).startswith("commenter:"))
        self.assertIn("-label:approved -label:fixing -label:pr-open sort:updated-desc", search[search.index("--search") + 1])
        self.assertNotIn("--label", search)   # no bug_label: every issue is a report

    def test_a_search_github_wont_answer_holds_up_only_the_approvals(self):
        def fake(*args):
            if any(str(a).startswith("commenter:") for a in args):
                raise RuntimeError("gh issue list: API rate limit exceeded")
            if "--label" in args and "approved" in args:
                return [{"number": 3, "labels": [], "comments": []}]
            return []
        bugflow.gh = via_rest(fake)
        jobs, warnings = bugflow.find_work(self.cfg)
        self.assertEqual([(j["kind"], j["issue"]) for j in jobs], [("fix", 3)])
        self.assertIn("couldn't look for approvals: gh issue list: API rate limit exceeded", warnings)

    def test_approve_labels_then_says_so(self):
        yes = comment("me", "👍 and the dark mode one", "2026-01-02T00:00:00Z") | {"url": "https://x/5#c1"}
        bugflow.gh = via_rest(lambda *args: {"state": "OPEN", "comments": [TRIAGED, yes],
                                             "labels": [{"name": "recommend-close"}, {"name": "size-small"}]})
        self.assertEqual(bugflow.approve(self.cfg, 5), "#5: approved (approved, recommend-fix; took off recommend-close)")
        (add, _), (remove, _), (said, text) = self.written
        self.assertEqual(add, ("issue", "edit", "5", "--repo", "me/demo-bugs", "--add-label", "approved",
                               "--add-label", "recommend-fix"))
        self.assertEqual(remove, ("issue", "edit", "5", "--repo", "me/demo-bugs", "--remove-label", "recommend-close"))
        self.assertEqual(said[:2], ("issue", "comment"))
        self.assertTrue(text.startswith(f"{bugflow.MARK}\n{bugflow.APPROVED_MARK}\n") and "https://x/5#c1" in text)
        # Its own comment ends the approval.
        self.assertIsNone(self.pending(TRIAGED, yes, comment("me", text, "2026-01-02T00:01:00Z")))

    def test_approve_while_it_needs_device_data_keeps_the_recommendation(self):
        yes = comment("me", "👍", "2026-01-02T00:00:00Z")
        labels = [{"name": "recommend-investigate"}, {"name": bugflow.NEEDS_DEVICE}]
        bugflow.gh = via_rest(lambda *args: {"state": "OPEN", "comments": [TRIAGED, yes], "labels": labels})
        self.assertEqual(bugflow.approve(self.cfg, 5), "#5: approved (approved)")
        self.assertEqual(len(self.written), 2)   # the label, and the comment

    def test_approve_changes_nothing_once_its_gone(self):
        for issue in ({"state": "CLOSED", "labels": [], "comments": []},
                      {"state": "OPEN", "labels": [{"name": "approved"}], "comments": []},
                      {"state": "OPEN", "labels": [], "comments": [TRIAGED]}):
            bugflow.gh = via_rest(lambda *args, issue=issue: issue)
            bugflow.approve(self.cfg, 5)
        self.assertEqual(self.written, [])


class UnreachableTests(unittest.TestCase):
    """unreachable(), the runner's give-up on device data no device was reachable for a day: no session."""

    def setUp(self):
        own_home(self)
        self.cfg = bugflow.load(checkout())
        self.real_gh, self.real_write = bugflow.gh, bugflow.gh_write
        self.addCleanup(setattr, bugflow, "gh", self.real_gh)
        self.addCleanup(setattr, bugflow, "gh_write", self.real_write)
        self.written = []
        bugflow.gh_write = lambda *args, input=None: self.written.append((args, input)) or ""
        patcher = mock.patch.object(bugflow, "devices_reachable", return_value=False)
        self.reachable = patcher.start()
        self.addCleanup(patcher.stop)

    def issue(self, state="OPEN", labels=("recommend-investigate", bugflow.NEEDS_DEVICE)):
        bugflow.gh = via_rest(lambda *args: {"state": state, "comments": [], "labels": [{"name": n} for n in labels]})

    def test_labels_then_says_so(self):
        self.issue()
        bugflow.keep_device_waiting(self.cfg, {"bugs-5": datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc).timestamp()})
        self.assertEqual(bugflow.unreachable(self.cfg, 5), "#5: no device reachable for a day; labeled "
                                                          "device-unreachable in place of needs-device, and said so")
        (create, _), (edit, _), (said, text) = self.written
        self.assertEqual(create[:3], ("label", "create", bugflow.DEVICE_UNREACHABLE))
        self.assertEqual(edit, ("issue", "edit", "5", "--repo", "me/demo-bugs", "--add-label", "device-unreachable",
                                "--remove-label", "needs-device"))   # recommend-investigate kept
        self.assertEqual(said[:5], ("issue", "comment", "5", "--repo", "me/demo-bugs"))
        self.assertTrue(text.startswith(f"{bugflow.MARK}\n### {bugflow.DEVICE_NOT_REACHED}\n"), text)
        self.assertIn("since 2026-01-02 03:04 UTC", text)
        # The menubar reads it as the fixer's own "not reached".
        self.assertEqual(bugflow.device_said(self.cfg, {"comments": [comment("me", text, "2026-01-03T00:00:00Z")]}),
                         bugflow.DEVICE_NOT_REACHED)

    def test_the_label_already_there(self):
        self.issue()

        def write(*args, input=None):
            if args[:2] == ("label", "create"):
                raise RuntimeError("gh label create: already exists")
            self.written.append((args, input))
            return ""
        bugflow.gh_write = write
        bugflow.unreachable(self.cfg, 5)
        self.assertEqual([args[:2] for args, _ in self.written], [("issue", "edit"), ("issue", "comment")])

    def test_changes_nothing_once_its_gone(self):
        for state, labels, said in (("CLOSED", [bugflow.NEEDS_DEVICE], "closed"),
                                    ("OPEN", ["recommend-investigate"], "no longer labeled needs-device")):
            self.issue(state, labels)
            self.assertIn(said, bugflow.unreachable(self.cfg, 5))
        # A device on the network again (or devicectl can't say): its device data job goes at the next check.
        self.issue()
        for reachable in (True, None):
            self.reachable.return_value = reachable
            self.assertIn("its device data job goes at the next check", bugflow.unreachable(self.cfg, 5))
        self.assertEqual(self.written, [])


class StatusTests(unittest.TestCase):
    def test_groups_and_lines(self):
        cfg = bugflow.load(checkout(dict(VALUES, code_issues=False)))
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-01T00:00:00Z")
        issues = [
            {"number": 1, "labels": [{"name": "recommend-fix"}], "comments": []},
            {"number": 2, "labels": [], "comments": []},
            {"number": 3, "labels": [{"name": "pr-open"}], "comments": [fix]},
            {"number": 4, "labels": [{"name": "approved"}, {"name": "size-small"}], "comments": []},
            {"number": 5, "labels": [{"name": "approved"}], "comments": []},
            {"number": 6, "labels": [{"name": "recommend-investigate"}, {"name": "needs-device"}], "comments": []},
        ]
        summary = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no",
                          "2026-01-03T00:00:00Z")
        prs = [
            {"number": 7, "isDraft": False, "mergeable": "MERGEABLE", "labels": [{"name": "fixer"}, {"name": "risk-low"}],
             "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [summary]},
            {"number": 8, "isDraft": False, "mergeable": "MERGEABLE", "labels": [],
             "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": []},
        ]
        text = "\n".join(bugflow.status_lines(cfg, issues, prs))
        self.assertIn("**Bug reports: 6 open** (me/demo-bugs)", text)
        self.assertIn("- Waiting on the fixer: device data for triage (needs-device): 1 (#6)", text)
        self.assertIn("- Waiting on the fixer (approved, by size): 2 (#4 small, #5 large)", text)
        self.assertIn("- Waiting on Sam to approve (recommend-fix): 1 (#1)", text)
        self.assertIn("- Waiting on triage: 1 (#2)", text)
        self.assertIn("- Waiting on their PR (pr-open): 1 (#3 (PR #7))", text)
        self.assertIn("- Merging automatically (the fixer's, low risk, nothing on screen and no findings, or a 👍): "
                      "1 (#7)", text)
        self.assertIn("- Waiting on Claude's review (pushed since the last one): 1 (#8)", text)

        data = bugflow.status_data(cfg, issues, prs)
        self.assertEqual([(i["number"], i["group"], i["pr"], i["size"]) for i in data["issues"]],
                         [(1, "approve", None, None), (2, "triage", None, None), (3, "pr", 7, None),
                          (4, "fixer", None, "small"), (5, "fixer", None, "large"), (6, "device", None, None)])
        self.assertEqual([(p["number"], p["group"], p["issue"]) for p in data["prs"]],
                         [(7, "automerge", 3), (8, "review", None)])
        owners = {g["key"] for g in data["issue_groups"] + data["pr_groups"] if g["owner"]}
        self.assertEqual(owners, {"approve", "answer", "close", "thumbs", "screenshots", "merge", "findings", "conflicts",
                                  "failing"})

    def test_a_grouped_fixs_issues_share_its_pr(self):
        cfg = bugflow.load(checkout())
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-01T00:00:00Z")
        issues = [{"number": n, "labels": [{"name": "pr-open"}], "comments": [fix]} for n in (4, 3)]
        prs = [{"number": 7, "isDraft": False, "mergeable": "MERGEABLE", "labels": [{"name": "fixer"}],
                "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": []}]
        data = bugflow.status_data(cfg, issues, prs)
        self.assertEqual([(i["number"], i["pr"]) for i in data["issues"]], [(3, 7), (4, 7)])
        self.assertEqual([p["issue"] for p in data["prs"]], [3])
        self.assertEqual(sorted((i["number"], i["pr"]) for i in data["items"]), [(3, 7), (4, 7)])

    def test_what_waits_for_a_thumbs_up(self):
        cfg = bugflow.load(checkout())
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-01T00:00:00Z")
        issues = [{"number": 3, "labels": [{"name": "pr-open"}], "comments": [fix]}]
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no",
                       "2026-01-03T00:00:00Z")
        on_screen = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** yes",
                            "2026-01-03T00:00:00Z")

        def state(labels, comments=(good,), text=SHOTS, number=7):
            pr = {"number": number, "body": text, "isDraft": False, "mergeable": "MERGEABLE", "comments": list(comments),
                  "labels": [{"name": name} for name in (["fixer"] if number == 7 else []) + labels],
                  "commits": [{"committedDate": "2026-01-02T00:00:00Z"}]}
            return [(p["group"], p["note"]) for p in bugflow.status_data(cfg, issues, [pr])["prs"]][0]

        self.assertEqual(state(["risk-low"], text="Wording"), ("automerge", ""))
        self.assertEqual(state(["risk-low"]), ("thumbs", ""))  # it has screenshots, whatever the review says
        self.assertEqual(state(["risk-low", "screenshots"]), ("thumbs", ""))
        self.assertEqual(state(["risk-high"]), ("merge", "high risk"))
        self.assertEqual(state(["risk-high", "screenshots"]), ("merge", "high risk"))
        self.assertEqual(state(["sensitive-area", "screenshots"]), ("merge", "sensitive area"))
        self.assertEqual(state(["risk-low", "needs-screenshots"]), ("screenshots", ""))
        missing = ("fixer", "before/after screenshots, for bugs #3")
        self.assertEqual(state(["risk-low"], [on_screen], ""), missing)  # the review says so; no screenshots
        self.assertEqual(state(["risk-high"], [on_screen], ""), missing)  # whatever its risk
        tried = comment("me", f"{bugflow.MARK}\nno test data for it", "2026-01-03T00:00:01Z")
        self.assertEqual(state(["risk-low"], [on_screen, tried], ""), ("screenshots", ""))
        # The owner's own PR is blocked on them the same way.
        self.assertEqual(state([], [on_screen], "", number=8), ("screenshots", ""))
        self.assertEqual(state([], [on_screen], number=8), ("merge", ""))
        self.assertEqual(state([], [good], "", number=8), ("merge", ""))
        self.assertEqual(state(["risk-low", "screenshots"], [on_screen]), ("thumbs", ""))
        self.assertEqual(state(["risk-low", "screenshots", "hold"]), ("merge", "on hold"))
        unsaid = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge", "2026-01-03T00:00:00Z")
        self.assertEqual(state(["risk-low"], [unsaid]), ("thumbs", ""))  # the review didn't say: fails closed
        thumbs = comment("me", "👍", "2026-01-03T00:00:01Z")
        self.assertEqual(state(["risk-low", "screenshots"], [good, thumbs]), ("automerge", ""))
        # Measured from the head's first review: a second review of it after the 👍 (a /review) doesn't cancel it.
        reviewed = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** yes\n"
                           "**Reviewed:** `abc1234`", "2026-01-03T00:00:00Z")
        again = reviewed | {"createdAt": "2026-01-03T00:00:05Z"}
        pr = {"number": 7, "isDraft": False, "mergeable": "MERGEABLE", "headRefOid": "abc1234def", "body": SHOTS,
              "comments": [reviewed, thumbs, again], "labels": [{"name": n} for n in ("fixer", "risk-low", "screenshots")],
              "commits": [{"committedDate": "2026-01-02T00:00:00Z"}]}
        self.assertEqual(bugflow.status_data(cfg, issues, [pr])["prs"][0]["group"], "automerge")
        # A 👍 never lifts a high rating: the fixer posts as the owner too.
        self.assertEqual(state(["risk-high", "screenshots"], [good, thumbs]), ("merge", "high risk"))
        # A 👍 isn't feedback for the fixer; anything more is.
        self.assertEqual(state(["risk-low", "screenshots"], [good, comment("me", "👍 but bigger", "2026-01-03T00:00:01Z")]),
                         ("fixer", "Sam's comment, for bugs #3"))

    def test_conflicts(self):
        cfg = bugflow.load(checkout())
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-01T00:00:00Z")
        issues = [{"number": 3, "labels": [{"name": "pr-open"}], "comments": [fix]}]
        left = comment("me", f"{bugflow.MARK}\n### ⚠️ {bugflow.CONFLICTS_LEFT}", "2026-01-03T00:00:00Z")

        def state(number, comments=()):
            pr = {"number": number, "isDraft": False, "mergeable": "CONFLICTING", "labels": [{"name": "fixer"}],
                  "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": list(comments)}
            return [(p["group"], p["note"]) for p in bugflow.status_data(cfg, issues, [pr])["prs"]][0]

        self.assertEqual(state(7), ("fixer", "conflicts with main, for bugs #3"))
        self.assertEqual(state(7, [left]), ("conflicts", ""))
        self.assertEqual(state(8), ("conflicts", ""))  # not a fix PR: the fixer doesn't touch it
        text = "\n".join(bugflow.status_lines(cfg, issues, [
            {"number": 7, "isDraft": False, "mergeable": "CONFLICTING", "labels": [], "comments": [],
             "commits": [{"committedDate": "2026-01-02T00:00:00Z"}]}]))
        self.assertIn("- Waiting on the fixer: review findings, screenshots, Sam's comments, conflicts or failing checks: 1 "
                      "(#7 conflicts with main, for bugs #3)", text)

    def test_nothing_waits_on_the_owner_while_checks_run(self):
        cfg = bugflow.load(checkout())
        good = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge", "2026-01-03T00:00:00Z")

        def run(name, status="COMPLETED", conclusion="SUCCESS", started="2026-01-02T01:00:00Z"):
            return {"__typename": "CheckRun", "workflowName": "Review", "name": name, "status": status,
                    "conclusion": conclusion if status == "COMPLETED" else "", "startedAt": started}

        def status(context, state):
            return {"__typename": "StatusContext", "context": context, "state": state,
                    "startedAt": "2026-01-02T01:00:00Z"}

        def state(checks, mergeable="MERGEABLE", comments=(good,), draft=False):
            pr = {"number": 8, "isDraft": draft, "mergeable": mergeable, "labels": [{"name": "risk-high"}],
                  "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": list(comments),
                  "statusCheckRollup": checks}
            return bugflow.status_data(cfg, [], [pr])["prs"][0]["group"]

        passed = [run("bugflow / where"), run("bugflow / review"), run("bugflow / merge", conclusion="SKIPPED"),
                  status("Claude review", "SUCCESS")]
        self.assertEqual(state(passed), "merge")
        self.assertEqual(state([]), "merge")  # no checks at all
        running = [run("bugflow / where"), run("bugflow / wait", status="IN_PROGRESS")]
        self.assertEqual(state(running), "checks")
        self.assertEqual(state(running, mergeable="CONFLICTING"), "checks")
        self.assertEqual(state(running, draft=True), "draft")
        self.assertEqual(state([run("test", status="QUEUED")]), "checks")
        self.assertEqual(state([status("Claude review", "PENDING")]), "checks")
        self.assertEqual(state([run("test")], mergeable="CONFLICTING"), "conflicts")
        # Finished without passing: the owner's to look at (after conflicts, which come first).
        self.assertEqual(state([run("test", conclusion="FAILURE")]), "failing")
        self.assertEqual(state([run("test", conclusion="TIMED_OUT")], comments=()), "failing")
        self.assertEqual(state([status("ci/build", "ERROR")]), "failing")
        self.assertEqual(state([run("test", conclusion="FAILURE")], mergeable="CONFLICTING"), "conflicts")
        # A fix PR's failing checks are the fixer's, until it gives up on them.
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/8", "2026-01-01T00:00:00Z")
        issues = [{"number": 3, "labels": [{"name": "pr-open"}], "comments": [fix]}]
        pr = {"number": 8, "isDraft": False, "mergeable": "MERGEABLE", "labels": [{"name": "fixer"}],
              "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [good],
              "statusCheckRollup": [run("test", conclusion="FAILURE")]}
        found = bugflow.status_data(cfg, issues, [pr])["prs"][0]
        self.assertEqual((found["group"], found["note"]), ("fixer", "failing checks, for bugs #3"))
        left = comment("me", f"{bugflow.MARK}\n### ⚠️ {bugflow.CHECKS_LEFT}", "2026-01-03T00:00:00Z")
        self.assertEqual(bugflow.status_data(cfg, issues, [dict(pr, comments=[good, left])])["prs"][0]["group"],
                         "failing")
        # The review's own failing status is its findings, not a failing check.
        findings = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** needs changes", "2026-01-03T00:00:00Z")
        self.assertEqual(state([status("Claude review", "FAILURE")], comments=(findings,)), "findings")
        # A run cancelled by a later run of the same check counts by the later one.
        self.assertEqual(state([run("bugflow / wait", conclusion="CANCELLED", started="2026-01-02T01:00:00Z"),
                                run("bugflow / wait", started="2026-01-02T02:00:00Z")]), "merge")
        self.assertEqual(state([run("bugflow / wait", started="2026-01-02T01:00:00Z"),
                                run("bugflow / wait", conclusion="CANCELLED", started="2026-01-02T02:00:00Z")]),
                         "failing")

    def test_items_name_the_fix_group(self):
        # The approved issues the fixer will fix together (fix_groups) each name the group's first; one alone, or one
        # fixing already, none.
        cfg = bugflow.load(checkout())

        def triage(text):
            return comment(bugflow.TRIAGE_BOT, f"{bugflow.TRIAGE}\n**Bug** · small fix\n{text}", "2026-01-01T00:00:00Z")

        def issue(n, labels, fix_with=None):
            return {"number": n, "title": f"Bug {n}", "url": f"u{n}", "createdAt": f"2026-01-0{n}T00:00:00Z",
                    "labels": [{"name": x} for x in ["approved", "size-small"] + labels],
                    "comments": [triage(f"**Fix with:** {fix_with}")] if fix_with else []}

        issues = [issue(1, []), issue(2, [], "#1, #4"), issue(3, []), issue(4, []), issue(5, ["fixing"], "#3")]
        found = {i["number"]: i["fix_group"] for i in bugflow.status_data(cfg, issues, [])["items"]}
        self.assertEqual(found, {1: "#1", 2: "#1", 3: None, 4: "#1", 5: None})

    def test_items_show_a_wait(self):
        # An approved issue that waits for another is in the `waits` group, not the fixer's (the menubar's History
        # lists the fixer's as starting at the next check), says so, and isn't in a fix group meanwhile. As the runner
        # holds it (lands_first): one it waits for has landed once its fix PR isn't open any more, or when the status
        # has it closed with the fixer's "✅ Fixed"; one closed otherwise, or that the status doesn't list, holds it.
        cfg = bugflow.load(checkout())

        def issue(n, labels, text=None):
            triage = comment(bugflow.TRIAGE_BOT, f"{bugflow.TRIAGE}\n**Bug** · small fix\n{text}", "2026-01-01T00:00:00Z")
            return {"number": n, "title": f"Bug {n}", "url": f"u{n}", "createdAt": f"2026-01-{n:02}T00:00:00Z",
                    "labels": [{"name": x} for x in labels], "comments": [triage] if text else []}

        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/70", "2026-01-01T00:00:00Z")
        approved = ["approved", "size-small"]
        issues = [issue(1, approved, "**After:** #2\n**Fix with:** #3"),
                  issue(2, ["recommend-fix"]),
                  issue(3, approved),
                  issue(4, approved, "**After:** #9"),              # not listed: closed long ago, or no bug label
                  issue(5, approved, "**After:** #6, #2"),          # #6's PR isn't open any more
                  dict(issue(6, ["approved", "pr-open"]), comments=[fix]),
                  issue(7, approved, "**After:** #10"),             # closed as fixed
                  issue(8, approved, "**After:** #11, #2"),         # closed without a fix
                  issue(9, approved, "**After:** #12"),             # closed "completed" by hand: no "✅ Fixed"
                  issue(13, approved, "**After:** #14"),            # pr-open, but no PR to tell by
                  issue(14, ["approved", "pr-open"]),
                  issue(16, approved, "**After:** #15"),            # GitHub closed it at its PR's merge
                  issue(18, approved, "**After:** #17")]            # … and its close-out said it doesn't hold
        done = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\nFixed by …", "2026-01-02T00:00:00Z")
        closed = [dict(issue(10, []), stateReason="COMPLETED", comments=[done]),
                  dict(issue(11, []), stateReason="NOT_PLANNED"), dict(issue(12, []), stateReason="COMPLETED"),
                  dict(issue(15, []), stateReason="COMPLETED", fixMerge={"commit": "abc", "mergedAt": "x"},
                       closedAt="2026-01-02T00:00:00Z"),
                  dict(issue(17, []), stateReason="COMPLETED", fixMerge={"commit": "abc", "mergedAt": "x"},
                       closedAt="2026-01-02T00:00:00Z", comments=[comment(
                           "me", f"{bugflow.MARK}\n### ⚠️ Merged, but not closing", "2026-01-03T00:00:00Z")])]
        data = bugflow.status_data(cfg, issues, [], closed)
        self.assertEqual({i["number"]: i["group"] for i in data["issues"]},
                         {1: "waits", 2: "approve", 3: "fixer", 4: "waits", 5: "waits", 6: "pr", 7: "fixer",
                          8: "waits", 9: "waits", 13: "waits", 14: "pr", 16: "waits", 18: "waits"})
        found = {i["number"]: i for i in data["items"]}
        fix_step = {n: next(s for s in item["steps"] if s["key"] == "fix") for n, item in found.items()}
        self.assertEqual(fix_step[1], {"key": "fix", "state": "auto",
                                       "why": "Waits for #2 to land first: the fixer starts it once that's merged"})
        self.assertEqual(found[1]["caption"], "Waits for #2 to land first: the fixer starts it once that's merged")
        self.assertEqual((found[1]["fix_group"], found[3]["fix_group"]), (None, None))
        self.assertEqual(fix_step[4]["why"], "Waits for #9 to land first: the fixer starts it once that's merged")
        self.assertEqual(fix_step[5]["why"], "Waits for #2 to land first: the fixer starts it once that's merged")
        self.assertEqual(fix_step[7]["why"], "The fixer starts it at its next check (a small fix)")
        self.assertEqual(fix_step[16], {"key": "fix", "state": "auto",
                                        "why": "Waits for #15 to land first: the fixer starts it once that's merged"})
        for n, m in ((8, 11), (9, 12), (18, 17)):
            self.assertEqual(fix_step[n], {"key": "fix", "state": "you", "why": f"Waits for #{m}, closed without the "
                                           "fixer's fix: tell triage on this one whether it still waits"})

    def test_a_fix_pr_opened_before_its_fix_ready_is_its_issues(self):
        # The fixer opens its PR, then posts "Fix ready" and labels the issue pr-open: a status read in between lists
        # the PR with its issue (by its branch and the fixer label), not alone as the owner's beside it.
        cfg = bugflow.load(checkout())

        def issue(n, labels, source=None):
            return dict({"number": n, "title": f"Bug {n}", "url": f"u{n}", "labels": [{"name": x} for x in labels],
                         "comments": [], "createdAt": f"2026-01-0{n}T00:00:00Z"}, **({"source": source} if source else {}))

        def pr(n, branch, labels=("fixer",)):
            return {"number": n, "title": f"Fix {n}", "url": f"p{n}", "isDraft": False, "mergeable": "MERGEABLE",
                    "headRefName": branch, "labels": [{"name": x} for x in labels], "createdAt": "2026-01-09T00:00:00Z",
                    "commits": [{"committedDate": "2026-01-09T00:00:00Z"}], "comments": []}

        fixing = ["recommend-fix", "approved", "fixing"]
        issues = [issue(4, fixing), issue(5, fixing), issue(6, ["recommend-fix", "approved"]), issue(7, fixing, "code")]
        prs = [pr(40, "claude/bug-4-call-button"), pr(50, "claude/bug-5-mine", labels=()),
               pr(51, "claude/bug-50-other"), pr(60, "claude/bug-6-early"), pr(70, "claude/issue-7-audit"),
               pr(71, "claude/bug-7-not-this-source")]
        data = bugflow.status_data(cfg, issues, prs)
        found = {(i["kind"], i["number"]): i["pr"] for i in data["items"]}
        # #4's and the code repo's #7's PRs are theirs; the owner's PR on a bug-5 branch (no fixer label), one on
        # another issue's branch, one for an issue the fixer isn't on and one of the other source's stay alone.
        self.assertEqual(found, {("issue", 4): 40, ("issue", 5): None, ("issue", 6): None, ("issue", 7): 70,
                                 ("pr", 50): 50, ("pr", 51): 51, ("pr", 60): 60, ("pr", 71): 71})
        item = next(i for i in data["items"] if i["number"] == 4)
        self.assertEqual(item["pr_url"], "https://github.com/me/demo/pull/40")
        self.assertEqual([(s["key"], s["state"]) for s in item["steps"]][2],
                         ("fix", "auto"))   # still the fixer's run: it says "Fix ready" before it ends
        self.assertEqual({p["number"]: p["issue"] for p in data["prs"]}, {40: 4, 50: None, 51: None, 60: None, 70: 7,
                                                                           71: None})
        self.assertEqual({i["number"]: i["pr"] for i in data["issues"]}, {4: 40, 5: None, 6: None, 7: 70})

    def test_items_step_by_step(self):
        cfg = bugflow.load(checkout())
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-01T00:00:00Z")
        blocked = comment("me", f"{bugflow.MARK}\n### 🛠 Fix blocked (Claude, desktop)\nWhich one?", "2026-01-01T00:00:00Z")
        fixed = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\nFixed by …\n"
                        '<!-- bugfiler-fix {"commit":"abc1234def","mergedAt":"2026-01-04T00:00:00Z"} -->',
                        "2026-01-05T00:00:00Z")

        def issue(n, labels, comments=(), created=None):
            return {"number": n, "title": f"Bug {n}", "url": f"u{n}", "labels": [{"name": x} for x in labels],
                    "comments": list(comments), "createdAt": created or f"2026-01-0{n}T00:00:00Z"}

        issues = [issue(1, []), issue(2, ["recommend-fix", "size-small"]), issue(3, ["recommend-investigate"]),
                  issue(4, ["recommend-fix", "approved", "fixing"]), issue(5, ["recommend-fix"], [blocked]),
                  issue(6, ["pr-open", "approved", "recommend-fix"], [fix]), issue(8, ["broken-main", "approved"]),
                  issue(9, ["pr-open", "approved"], [fix | {"body": fix["body"].replace("/7", "/70")}])]
        summary = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** yes",
                          "2026-01-03T00:00:00Z")
        rating = comment("github-actions", f"{bugflow.RISK} low\n- wording only", "2026-01-03T00:00:01Z")
        pr7 = {"number": 7, "title": "Fix 6", "url": "p7", "isDraft": False, "mergeable": "MERGEABLE",
               "labels": [{"name": n} for n in ("fixer", "risk-low", "screenshots")], "createdAt": "2026-01-06T01:00:00Z",
               "body": SHOTS,
               "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [summary, rating]}
        mine = {"number": 10, "title": "Mine", "url": "p10", "body": SHOTS, "isDraft": False, "mergeable": "MERGEABLE", "labels": [],
                "createdAt": "2026-01-07T00:00:00Z", "commits": [{"committedDate": "2026-01-02T00:00:00Z"}],
                "comments": [summary, rating]}
        closed = [issue(11, [], [fixed], "2025-12-01T00:00:00Z"), issue(12, [], [], "2025-12-02T00:00:00Z")]
        found = bugflow.status_data(cfg, issues, [pr7, mine], closed)["items"]

        def states(n, kind="issue", items=None):
            item = next(i for i in items or found if i["number"] == n and i["kind"] == kind)
            return "".join({"done": "d", "auto": "a", "you": "y", "todo": "-", "skip": "s"}[s["state"]]
                           for s in item["steps"]), item["caption"]

        def states_of(pr):
            return states(6, items=bugflow.status_data(cfg, issues, [pr], closed)["items"])

        # Newest first, PRs among the issues; a closed issue without the fixer's ✅ comment isn't one waiting.
        self.assertEqual([(i["kind"], i["number"]) for i in found],
                         [("issue", 9), ("issue", 8), ("pr", 10), ("issue", 6), ("issue", 5), ("issue", 4),
                          ("issue", 3), ("issue", 2), ("issue", 1), ("issue", 11)])
        self.assertEqual(states(1), ("a-------", "Triage reads it"))
        # A step under way says so (the menubar's "Triaging"); one only left to bugflow doesn't.
        self.assertEqual(bugflow.step("auto", "Triage reads it", going=True)["going"], True)
        self.assertNotIn("going", bugflow.step("auto", "The fixer merges main in"))
        self.assertTrue(next(i for i in found if i["number"] == 1)["steps"][0].get("going"))
        self.assertEqual(states(2), ("dy------", "Approve the plan: 👍 or /approve"))
        self.assertEqual(states(3), ("y-------", "Triage has questions for you: answer them in a comment"))
        self.assertEqual(states(4), ("dda-----", "The fixer is working on it"))
        self.assertEqual(states(5), ("dy------", "Fix blocked: answer its questions, then 👍"))
        self.assertEqual(states(6), ("ddddddy-", "👍 to merge: check its screenshots"))
        self.assertEqual(states(8), ("ssa-----", "The fixer starts it at its next check (a large fix)"))
        self.assertEqual(states(9)[0], "ddddddda")  # its PR isn't open: the fixer closes it out

        def merge_step(n, items=None):
            item = next(i for i in items or found if i["number"] == n and i["kind"] == "issue")
            return next(s for s in item["steps"] if s["key"] == "merge")

        self.assertEqual(merge_step(9)["why"],
                         "Its PR is merged or closed: the fixer closes out the issue at its next check")
        self.assertNotIn("going", merge_step(9))
        # A close-out going (bin/bugflow's claims/closeout, its process alive): under way for its issues; the others
        # wait for it to end.
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        claim = os.path.join(home, "me--demo", "claims", "closeout")
        os.makedirs(claim)
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        for closing, why, going in (("bugs-9\n", "The fixer is closing out the issue: checking main", True),
                                    ("bugs-6\ncode-9\n", "Its PR is merged or closed: the fixer closes out the issue "
                                                         "once the close-out going now ends", None)):
            with open(os.path.join(claim, "issues"), "w") as f:
                f.write(closing)
            step = merge_step(9, bugflow.status_data(cfg, issues, [pr7, mine], closed)["items"])
            self.assertEqual((step["why"], step.get("going")), (why, going))
        # Its process gone: none going.
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write("999999\n")
        step = merge_step(9, bugflow.status_data(cfg, issues, [pr7, mine], closed)["items"])
        self.assertEqual(step["why"], "Its PR is merged or closed: the fixer closes out the issue at its next check")
        # One a close-out beside the run left: the next run's first.
        with open(os.path.join(home, "me--demo", "closeout.tried"), "w") as f:
            f.write("bugs-9\n")
        step = merge_step(9, bugflow.status_data(cfg, issues, [pr7, mine], closed)["items"])
        self.assertEqual(step["why"], "Its PR is merged or closed: a check failed beside another session, so the "
                                      "fixer's next run closes out the issue first, with nothing beside it")
        self.assertEqual(states(10, "pr"), ("ddddy", "Ready: merge it"))
        item = next(i for i in found if i["number"] == 11)
        self.assertEqual((states(11)[0], item["fixed"]), ("dddddddd", {"commit": "abc1234def",
                                                                      "merged_at": "2026-01-04T00:00:00Z"}))
        self.assertEqual(next(i for i in found if i["number"] == 6)["pr_url"], "https://github.com/me/demo/pull/7")

        # GitHub's merge commit for the PR the comment names wins over the marker's (the fixer writes that one).
        named = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\nFixed by https://github.com/me/demo/pull/12, "
                        'merged as `abc1234`.\n<!-- bugfiler-fix {"commit":"abc1234def","mergedAt":"x"} -->', "2026-01-05")
        mine = issue(11, [], [named])
        self.assertEqual(bugflow.fixed_pr(cfg, mine), 12)
        self.assertEqual(bugflow.fixed_commit(cfg, mine), {"commit": "abc1234def", "merged_at": "x"})
        mine["fixMerge"] = {"commit": "abc1234999", "mergedAt": "y"}
        self.assertEqual(bugflow.fixed_commit(cfg, mine), {"commit": "abc1234999", "merged_at": "y"})
        self.assertIsNone(bugflow.fixed_pr(cfg, issue(11, [], [fixed])))
        self.assertIsNone(bugflow.fixed_commit(cfg, issue(11, [])))
        # GitHub closed it at the merge (a closing keyword in the PR), so no "✅ Fixed" comment: its "Fix ready"
        # comment's PR, and GitHub's merge commit for it.
        ready = comment("me", f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/13",
                        "2026-01-05")
        by_github = dict(issue(11, [], [ready]), stateReason="COMPLETED")
        self.assertEqual(bugflow.fixed_pr(cfg, by_github), 13)
        self.assertIsNone(bugflow.fixed_commit(cfg, by_github))  # its PR didn't merge in the window
        by_github["fixMerge"] = {"commit": "abc1234777", "mergedAt": "z"}
        self.assertEqual(bugflow.fixed_commit(cfg, by_github), {"commit": "abc1234777", "merged_at": "z"})
        # Closed as not planned (say after a failed close-out): the owner's call, not a fix for the devices.
        by_github["stateReason"] = "NOT_PLANNED"
        self.assertIsNone(bugflow.fixed_pr(cfg, by_github))
        self.assertIsNone(bugflow.fixed_commit(cfg, by_github))
        by_github["stateReason"] = "COMPLETED"
        self.assertEqual(bugflow.fixed_pr(cfg, by_github), 13)
        del by_github["stateReason"]  # no reason: not taken for completed
        self.assertIsNone(bugflow.fixed_pr(cfg, by_github))

        # A 👍 on it (a reaction counts) leaves it to bugflow; a high rating doesn't.
        liked = dict(pr7, reactions=[{"user": {"login": "me"}, "content": "+1", "created_at": "2026-01-03T00:00:01Z"}])
        self.assertEqual(states_of(liked), ("ddddddda", "bugflow merges it at its next check"))
        risky = comment("github-actions", f"{bugflow.RISK} high\n- deletes data", "2026-01-03T00:00:01Z")
        high = dict(liked, labels=[{"name": n} for n in ("fixer", "risk-high", "screenshots")],
                    comments=[summary, risky])
        self.assertEqual(states_of(high), ("dddddydy", "High risk: read why on the PR, then merge it yourself"))
        # One in a sensitive area waits the same way, under its own name.
        sensitive = comment("github-actions", f"{bugflow.RISK} sensitive area\n- the runner", "2026-01-03T00:00:01Z")
        self.assertEqual(states_of(dict(high, comments=[summary, sensitive])),
                         ("dddddydy", "Sensitive area: read why on the PR, then merge it yourself"))
        # Conflicting too: the rating is redone once the fixer merges main in, so nothing waits on the owner yet,
        # until the fixer gives up on the conflicts.
        self.assertEqual(states_of(dict(high, mergeable="CONFLICTING")), ("ddddd-da", "The fixer merges main in"))
        gave_up = comment("me", f"{bugflow.MARK}\n### ⚠️ {bugflow.CONFLICTS_LEFT}", "2026-01-05T00:00:00Z")
        self.assertEqual(states_of(dict(high, mergeable="CONFLICTING", comments=[summary, risky, gave_up])),
                         ("dddddydy", "Conflicts with main · High risk: read why on the PR"))
        # Nor while the fixer adds missing screenshots, until it's had its go at them.
        bare = dict(high, body="", reactions=[])
        self.assertEqual(states_of(bare), ("ddddd-a-", "The fixer adds before/after screenshots"))
        answer = comment("me", f"{bugflow.MARK}\nCouldn't.", "2026-01-04T00:00:00Z")
        self.assertEqual(states_of(dict(bare, comments=[summary, risky, answer]))[0], "dddddyy-")
        # Findings left after the fixer's rounds are the owner's: it isn't adding the screenshots then either.
        addressed = comment("me", f"{bugflow.MARK}\n### {bugflow.ADDRESSED}", "2026-01-02T12:00:00Z")
        unsound = dict(summary, body=summary["body"].replace("looks good to merge", "merge after fixes"))
        self.assertEqual(states_of(dict(bare, comments=[addressed, addressed, unsound, risky]))[0], "dddydy--")
        self.assertEqual(states_of(dict(bare, comments=[addressed, unsound, risky]))[0], "dddad-a-")
        # Nor while a push is being reviewed: what's missing is the last review's.
        self.assertEqual(states_of(dict(bare, commits=[{"committedDate": "2026-01-04T00:00:00Z"}])),
                         ("dddad---", "Claude reviews the latest push"))
        # The owner's comment is the fixer's until it answers, with a push or without: then the PR is the owner's again.
        asked = dict(high, comments=[summary, risky, comment("me", "Why delete these?", "2026-01-04T00:00:00Z")])
        self.assertEqual(states_of(asked)[0], "dddad-d-")
        answered = dict(asked, comments=asked["comments"] + [
            comment("me", f"{bugflow.MARK}\nThey're unused.", "2026-01-04T01:00:00Z")])
        self.assertEqual(states_of(answered), ("dddddydy", "High risk: read why on the PR, then merge it yourself"))
        group = lambda pr: bugflow.status_data(cfg, issues, [pr], closed)["prs"][0]["group"]
        self.assertEqual((group(asked), group(answered)), ("fixer", "merge"))
        # The rating, not the label: a risk-low label without a rating since the latest review is still being rated.
        self.assertEqual(states_of(dict(liked, comments=[summary])),
                         ("dddddad-", "Claude rates its risk"))
        self.assertTrue(next(i for i in bugflow.status_data(cfg, issues, [dict(liked, comments=[summary])], closed)
                             ["items"] if i["number"] == 6)["steps"][5].get("going"))
        # Rated, but GitHub couldn't be reached to post it: the next check does, or it's the owner's.
        unfinished = bugflow.unfinished
        for tries, said in ((0, ("dddddad-", "bugflow posts its risk rating at its next check")),
                            (bugflow.FINISH_TRIES,
                             ("dddddyd-", "Couldn't post its risk rating: comment /review on the PR"))):
            bugflow.unfinished = lambda cfg, sha: {"tries": tries}
            try:
                self.assertEqual(states_of(dict(liked, comments=[summary])), said)
            finally:
                bugflow.unfinished = unfinished
        # One from before the latest review is the last push's.
        early = dict(rating, createdAt="2026-01-02T12:00:00Z")
        self.assertEqual(states_of(dict(liked, comments=[early, summary]))[0], "dddddad-")
        # Checks running, then failing: the fixer's to fix first.
        running = dict(pr7, statusCheckRollup=[{"__typename": "CheckRun", "workflowName": "CI", "name": "test",
                                                "status": "IN_PROGRESS", "startedAt": "2026-01-02T01:00:00Z"}])
        self.assertEqual(states_of(running), ("ddddad--", "Checks running"))
        failing = dict(pr7, statusCheckRollup=[{"__typename": "CheckRun", "workflowName": "CI", "name": "test",
                                                "status": "COMPLETED", "conclusion": "FAILURE",
                                                "startedAt": "2026-01-02T01:00:00Z"}])
        self.assertEqual(states_of(failing), ("ddddad--", "The fixer fixes the failing checks"))
        # Not reviewed since its last push; then findings, the fixer's for two rounds.
        pushed = dict(pr7, commits=[{"committedDate": "2026-01-04T00:00:00Z"}])
        self.assertEqual(states_of(pushed), ("dddad---", "Claude reviews the latest push"))
        # Conflicting too: GitHub starts no review on it, so the review isn't reached until main is merged in, by the
        # fixer, or, once it gives up (or on the owner's own PR), by the owner.
        conflicting = dict(pushed, mergeable="CONFLICTING")
        self.assertEqual(states_of(conflicting), ("ddd-d--a", "The fixer merges main in"))
        left = comment("me", f"{bugflow.MARK}\n### ⚠️ {bugflow.CONFLICTS_LEFT}", "2026-01-05T00:00:00Z")
        self.assertEqual(states_of(dict(conflicting, comments=[summary, left])),
                         ("ddd-d--y", "Conflicts with main"))
        theirs = dict(conflicting, number=10, title="Mine", url="p10", labels=[])  # the owner's own

        def own(pr):
            return states(10, "pr", bugflow.status_data(cfg, issues, [pr], closed)["items"])

        # bugflow merges main only into the fixer's PRs: the owner's own says to run shipit in its session.
        self.assertEqual(own(theirs), ("-d-sy", "Conflicts with main: run shipit in its session"))
        self.assertEqual(own(dict(theirs, mergeable="MERGEABLE")), ("ad-s-", "Claude reviews the latest push"))
        # The owner's own is rated too: a high rating is theirs to read, beside the merge that's theirs anyway.
        reviewed = dict(theirs, mergeable="MERGEABLE", commits=pr7["commits"])
        self.assertEqual(own(dict(reviewed, comments=[summary, risky])), ("ddydy", "High risk: read why on the PR"))
        self.assertEqual(own(dict(reviewed, comments=[summary, risky], mergeable="CONFLICTING")),
                         ("ddydy", "Conflicts with main: run shipit in its session · High risk: read why on the PR"))
        self.assertEqual(own(dict(reviewed, comments=[summary, rating])), ("ddddy", "Ready: merge it"))
        # Changed on screen and not shown before and after: that's what blocks it, said first, whatever its rating.
        why = f"{bugflow.SHOTS_BLOCKED}. Add them to its description, then comment /review"
        self.assertEqual(own(dict(reviewed, comments=[summary, rating], body="")), ("dddy-", why))
        self.assertEqual(own(dict(reviewed, comments=[summary, risky], body="")), ("ddyy-", why))
        bad = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes", "2026-01-03T00:00:00Z")
        self.assertEqual(states_of(dict(pr7, comments=[bad]))[1],
                         "The fixer addresses the review's findings (round 1)")
        nothing = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge\n**Findings:** None.\n**On screen:** no",
                          "2026-01-03T00:00:00Z")
        plain = dict(pr7, comments=[nothing, rating], body="Wording", labels=[{"name": "fixer"}, {"name": "risk-low"}])
        self.assertEqual(states_of(plain), ("ddddddsa", "bugflow merges it at its next check"))
        held = dict(pr7, labels=[{"name": n} for n in ("fixer", "risk-low", "needs-screenshots")])
        self.assertEqual(states_of(held)[1],
                         f"{bugflow.SHOTS_BLOCKED}. Reply on the PR with how, or 👍 to go without")
        self.assertEqual(states_of(dict(pr7, body="")), ("dddddda-", "The fixer adds before/after screenshots"))
        listed = dict(nothing, body=nothing["body"].replace("None.", "\n1. `a.py:3` small"))
        self.assertEqual(states_of(dict(plain, comments=[listed, rating])),
                         ("ddddddy-", "👍 to merge: its review looks good but lists findings"))
        # A 👍 reaction counts there too, and on one whose review doesn't say whether it's on screen.
        self.assertEqual(states_of(dict(held, reactions=liked["reactions"])),
                         ("ddddddda", "bugflow merges it at its next check"))
        unsaid = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge", "2026-01-03T00:00:00Z")
        unsure = dict(plain, comments=[unsaid, rating])
        self.assertEqual(states_of(unsure),
                         ("ddddddy-", "👍 to merge: the review didn't say whether it changes the screen"))
        self.assertEqual(states_of(dict(unsure, reactions=liked["reactions"])),
                         ("ddddddda", "bugflow merges it at its next check"))

    def test_status_json_keeps_going_past_a_bad_repo(self):
        good, bad = checkout(), tempfile.mkdtemp()
        real_gh = bugflow.gh
        bugflow.gh = fake_graphql()
        try:
            data = bugflow.status_json([bad, good], "/home")
        finally:
            bugflow.gh = real_gh
        self.assertIn("error", data[0])
        self.assertNotIn("error", data[1])
        self.assertEqual(data[1]["state_dir"], "/home/me--demo")
        self.assertIs(data[1]["optimizes"], True)   # on unless bugflow.json says "optimize": false
        self.assertEqual((data[1]["issues"], data[1]["prs"]), ([], []))
        self.assertNotIn("running", data[1])   # not bugflow's own repo
        self.assertIsNone(data[1]["last_merged"])   # no PR merged lately
        self.assertIsNone(data[1]["registered"])   # no state directory under /home

    def test_status_json_says_when_a_repo_last_merged_and_was_registered(self):
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, "me--demo"))
        stamp = os.path.join(home, "me--demo", "registered")
        open(stamp, "w").close()
        os.utime(stamp, (1798000000, 1798000000))
        older = {"number": 3, "title": "Older", "url": "p3", "labels": [], "createdAt": "2026-01-01T00:00:00Z",
                 "mergedAt": "2026-01-04T00:00:00Z", "mergeCommit": {"oid": "a" * 40}}
        newer = dict(older, number=4, url="p4", mergedAt="2026-01-05T00:00:00Z")
        real_gh, real_running = bugflow.gh, bugflow.running_checkout
        bugflow.gh = fake_graphql(merged_prs=[newer, older])
        bugflow.running_checkout = lambda: tempfile.mkdtemp()
        try:
            data = bugflow.status_json([checkout()], home)
        finally:
            bugflow.gh, bugflow.running_checkout = real_gh, real_running
        self.assertEqual(data[0]["last_merged"], "2026-01-05T00:00:00Z")
        self.assertEqual(data[0]["registered"], "2026-12-23T04:26:40Z")
        self.assertEqual(list(data[0])[-1], "state_dir")
        # Registered before register said: when its state directory was made, where the system keeps that.
        os.remove(stamp)
        made = getattr(os.stat(os.path.join(home, "me--demo")), "st_birthtime", None)
        self.assertEqual(bugflow.registered_at(os.path.join(home, "me--demo")), made and datetime.fromtimestamp(
            made, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertIsNone(bugflow.latest_merge([]))
        # A failed merge search leaves last_merged out of it, not the whole repo.
        answers = fake_graphql(merged_prs=[newer])

        def failing(*args):
            if "sort:updated-desc" in args[-1]:
                raise RuntimeError("Something went wrong")
            return answers(*args)
        bugflow.gh = failing
        try:
            data = bugflow.status_json([checkout()], home)
        finally:
            bugflow.gh = real_gh
        self.assertNotIn("error", data[0])
        self.assertIsNone(data[0]["last_merged"])
        self.assertEqual(data[0]["items"], [])

    def test_bugflow_itself_says_which_changes_it_runs(self):
        import subprocess
        # The checkout launchd runs: a git repo whose origin is the registered repo's code repo, at its second commit.
        here = tempfile.mkdtemp()

        def git(*args):
            return subprocess.run(["git", "-C", here, *args], check=True, capture_output=True, text=True).stdout.strip()

        git("init", "-q")
        git("remote", "add", "origin", "git@github.com:Me/Demo.git")
        for n in (1, 2, 3):
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", str(n))
        old, running, ahead = git("rev-list", "--reverse", "HEAD").split()
        git("reset", "-q", "--hard", running)
        self.assertEqual(bugflow.origin_repo(here), "me/demo")

        mine = {"number": 20, "title": "Mine", "url": "p20", "labels": [], "createdAt": "2026-01-03T00:00:00Z",
                "mergedAt": "2026-01-04T00:00:00Z", "mergeCommit": {"oid": running}}
        later = dict(mine, number=21, url="p21", createdAt="2026-01-05T00:00:00Z", mergeCommit={"oid": ahead})
        unfetched = dict(mine, number=22, url="p22", createdAt="2026-01-01T00:00:00Z", mergeCommit={"oid": "f" * 40})
        fix = dict(mine, number=23, labels=[{"name": "fixer"}], mergeCommit={"oid": old})
        asked = []
        real_gh, real_running, real_plist = bugflow.gh, bugflow.running_checkout, bugflow.RUNNER_PLIST
        bugflow.RUNNER_PLIST = os.path.join(here, "none.plist")
        bugflow.gh = fake_graphql(merged_prs=[mine, later, unfetched, fix], asked=asked)
        bugflow.running_checkout = lambda: here
        try:
            own, other = checkout(), checkout(dict(VALUES, code_repo="me/other"))
            data = bugflow.status_json([own, other], "/home")
        finally:
            bugflow.gh, bugflow.running_checkout, bugflow.RUNNER_PLIST = real_gh, real_running, real_plist
        # Its other merged PRs are listed (the fixer's is its issue's), each by its merge commit, newest first.
        self.assertEqual([(i["kind"], i["number"], i["caption"], i["fixed"]["commit"]) for i in data[0]["items"]],
                         [("pr", 21, "Merged", ahead), ("pr", 20, "Merged", running), ("pr", 22, "Merged", "f" * 40)])
        self.assertEqual([s["state"] for s in data[0]["items"][0]["steps"]], ["done", "done", "done", "skip", "done"])
        # The running checkout has its HEAD's and older; not one ahead of it, nor one it never fetched.
        self.assertEqual(data[0]["running"], {"checkout": here, "commit": running, "contains": [running],
                                              "update": "off"})   # not launchd's checkout
        # Another repo: no column, and no merged PRs asked for.
        self.assertNotIn("running", data[1])
        self.assertEqual(data[1]["items"], [])
        self.assertEqual(sum("is:pr is:merged" in q and "sort:created-desc" in q for q in asked), 1)   # merged_read
        self.assertEqual(sum("sort:updated-desc" in q for q in asked), 2)   # latest_merge_read: each

    def test_an_apps_merged_prs_wait_for_its_devices(self):
        # An app whose updates are on: its own merged PRs are listed, as its fixes are, until the devices have them.
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, "me--demo"))
        with open(os.path.join(home, "me--demo", "app.json"), "w") as f:
            json.dump({"repo": "me/demo", "to": ["list1"]}, f)
        os.makedirs(os.path.join(home, "me--off"))
        with open(os.path.join(home, "me--off", "app.json"), "w") as f:
            json.dump({"repo": "me/off", "to": []}, f)   # updates off: nothing goes to the devices by itself
        mine = {"number": 30, "title": "Mine", "url": "p30", "labels": [], "createdAt": "2026-01-03T00:00:00Z",
                "mergedAt": "2026-01-04T00:00:00Z", "mergeCommit": {"oid": "a" * 40}}
        fix = dict(mine, number=31, labels=[{"name": "fixer"}], mergeCommit={"oid": "b" * 40})
        asked = []
        real_gh, real_running = bugflow.gh, bugflow.running_checkout
        bugflow.gh = fake_graphql(merged_prs=[mine, fix], asked=asked)
        bugflow.running_checkout = lambda: tempfile.mkdtemp()   # no origin: none of these is bugflow's own
        try:
            app, off = checkout(), checkout(dict(VALUES, code_repo="me/off"))
            data = bugflow.status_json([app, off], home)
        finally:
            bugflow.gh, bugflow.running_checkout = real_gh, real_running
        self.assertEqual([(i["kind"], i["number"], i["fixed"]["commit"]) for i in data[0]["items"]],
                         [("pr", 30, "a" * 40)])
        self.assertNotIn("running", data[0])   # its devices' column, not bugflow's
        self.assertEqual(data[1]["items"], [])
        self.assertEqual(sum("is:pr is:merged" in q and "sort:created-desc" in q for q in asked), 1)   # merged_read
        self.assertEqual(sum("sort:updated-desc" in q for q in asked), 2)   # latest_merge_read: each
        self.assertFalse(bugflow.updates_on(os.path.join(home, "none")))

    def test_bugflow_itself_says_where_its_update_stands(self):
        import subprocess
        here, home = tempfile.mkdtemp(), tempfile.mkdtemp()

        def git(*args):
            return subprocess.run(["git", "-C", here, *args], check=True, capture_output=True, text=True).stdout.strip()

        def put(name, text=""):
            with open(os.path.join(home, name), "w") as f:
                f.write(text)

        git("init", "-q")
        git("symbolic-ref", "HEAD", "refs/heads/main")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "1")
        head, new = git("rev-parse", "HEAD"), "f" * 40
        run = {"head_sha": new, "status": "in_progress", "conclusion": None}
        answer = {"workflow_runs": [run]}

        def gh(*args):
            self.assertIn("repos/me/demo/actions/workflows/test.yml/runs?", args[1])
            if isinstance(answer, Exception):
                raise answer
            return answer

        def state():
            return bugflow.update_state(here, "me/demo", home)

        real_gh, real_plist = bugflow.gh, bugflow.RUNNER_PLIST
        bugflow.gh, bugflow.RUNNER_PLIST = gh, os.path.join(home, "runner.plist")
        try:
            self.assertEqual(state(), "off")   # launchd's job isn't installed
            put("runner.plist", "<string>/elsewhere/bin/bugflow</string>")
            self.assertEqual(state(), "off")   # it runs another checkout
            put("runner.plist", f"<string>{here}/bin/bugflow</string>")
            self.assertEqual(state(), "waiting")
            run.update(status="completed", conclusion="success")
            self.assertEqual(state(), "passed")
            for conclusion in ("failure", "cancelled", "timed_out"):
                run["conclusion"] = conclusion
                self.assertEqual(state(), "tests")
            # The newest run is of a commit that's here: the newer commit's run isn't made yet.
            run["head_sha"] = head
            self.assertEqual(state(), "waiting")
            run.update(head_sha=new, conclusion="success")
            put("updated", new + "\n")
            self.assertEqual(state(), "failed")
            put("updated", head + "\n")
            self.assertEqual(state(), "passed")
            for answer in ({"workflow_runs": []}, RuntimeError("HTTP 502")):
                self.assertEqual(state(), "waiting")
            put("fixer.paused")
            self.assertEqual(state(), "paused")
            # An update going has paused the fixer itself; a killed one's lock says nothing.
            lock = os.path.join(home, "update.lock")
            # Its id as bin/bugflow's update_id writes it.
            update_id = subprocess.run(
                ["bash", "-c", "eval \"$(sed -n '/^update_id() {/,/^}/p' \"$1\")\"; update_id \"$2\"", "-",
                 os.path.join(ROOT, "bin", "bugflow"), str(os.getpid())],
                check=True, capture_output=True, text=True).stdout.strip()
            self.assertTrue(update_id.startswith(f"{os.getpid()}@"), update_id)
            os.symlink(update_id, lock)
            self.assertEqual(state(), "updating")
            os.remove(lock)
            # A killed update's pid, now another process's.
            os.symlink(f"{os.getpid()}@Thu Jan 1 00:00:00 1970", lock)
            self.assertEqual(state(), "paused")
            os.remove(lock)
            ended = subprocess.Popen(["true"])
            ended.wait()
            os.symlink(f"{ended.pid}@Sat Jan 2 09:00:00 2027", lock)
            self.assertEqual(state(), "paused")
            os.remove(os.path.join(home, "fixer.paused"))
            git("switch", "-q", "-c", "elsewhere")
            self.assertEqual(state(), "off")
        finally:
            bugflow.gh, bugflow.RUNNER_PLIST = real_gh, real_plist

    def test_the_running_checkout_is_launchds(self):
        folder = tempfile.mkdtemp()
        plist = os.path.join(folder, "bugflow.runner.plist")
        import plistlib
        with open(plist, "wb") as f:
            plistlib.dump({"ProgramArguments": ["/bin/bash", "/Users/x/bugflow/bin/bugflow", "run", "--wake"]}, f)
        real = bugflow.RUNNER_PLIST
        try:
            bugflow.RUNNER_PLIST = plist
            self.assertEqual(bugflow.running_checkout(), "/Users/x/bugflow")
            bugflow.RUNNER_PLIST = os.path.join(folder, "none.plist")
            self.assertEqual(bugflow.running_checkout(), ROOT)   # not installed: this one
        finally:
            bugflow.RUNNER_PLIST = real


    def test_bug_label_filters_the_issues(self):
        cfg = bugflow.load(checkout(dict(VALUES, bugs_repo="me/demo", bug_label="bug")))
        asked = []
        real_gh = bugflow.gh
        bugflow.gh = fake_graphql(asked=asked)
        try:
            text = "\n".join(bugflow.status(cfg))
        finally:
            bugflow.gh = real_gh
        self.assertTrue(any('issues(states: OPEN, first: 50, labels: ["bug"]' in q for q in asked), asked)
        self.assertTrue(any('label:\\"bug\\"' in q for q in asked), asked)   # the closed ones' search
        self.assertIn("**Bug reports: 0 open** (me/demo, label bug)", text)

    def test_cloud_cost(self):
        """What a report's or a PR's Claude runs in GitHub Actions cost, by step: the markers the workflows end the
        comments they post with, on github-actions' comments only, each step's run once (a copy doesn't count twice),
        none without a run. A report's adds its fix PR's; a closed issue's comes from the cache, and a PR that isn't
        open, from what status_finish kept of it. How long they took (`secs`) is the time markers' beside them, from
        github-actions only, for the runs that have one: none from before the workflows wrote it."""
        cfg = bugflow.load(checkout())

        def marked(login, step, cost, run, text="### 🤖 Triage (Claude)\nA plan.", secs=None):
            time = "" if secs is None else f"\n<!-- bugflow-time: {step} {secs} run={run} -->"
            return comment(login, f"{text}\n\n<!-- bugflow-cost: {step} {cost} run={run} -->{time}",
                           "2026-01-01T00:00:00Z")

        def issue(n, comments, created, labels=()):
            return {"number": n, "title": f"Bug {n}", "url": f"u{n}", "labels": [{"name": x} for x in labels],
                    "comments": comments, "createdAt": created}

        def pr(n, comments, labels=(), created="2026-01-06T00:00:00Z"):
            return {"number": n, "title": f"PR {n}", "url": f"p{n}", "isDraft": False, "mergeable": "MERGEABLE",
                    "labels": [{"name": x} for x in labels], "createdAt": created,
                    "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": comments}

        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-03T00:00:00Z")
        triaged = issue(1, [marked("github-actions", "triage", "0.4012", "100-1", secs=60),
                            comment("me", "Why?", "2026-01-02T00:00:00Z"),
                            marked("github-actions", "triage", "0.2", "101-2"),   # from before the time marker
                            marked("github-actions", "triage", "999", "100-1", secs=999),   # a copy of the first's run
                            comment("github-actions", "<!-- bugflow-cost: triage 999 -->", "2026-01-03T00:00:00Z"),
                            comment("reporter", "<!-- bugflow-time: triage 5000 run=101-2 -->", "2026-01-03T00:00:00Z"),
                            marked("reporter", "triage", "50", "102-1"), marked("me", "triage", "50", "103-1"), fix],
                        "2026-01-02T00:00:00Z", ["pr-open", "approved"])
        untriaged = issue(2, [marked("reporter", "triage", "50", "104-1")], "2026-01-03T00:00:00Z")
        # The fix PR's review and risk check: the same run, each step once; a second review run.
        pr7 = pr(7, [marked("github-actions", "review", "1.25", "200-1", "### 🤖 Review (Claude)", 300),
                     marked("github-actions", "risk", "0.5", "200-1", "### 🛡 Risk (Claude): low", 40),
                     marked("github-actions", "review", "0.75", "201-1", "### 🤖 Review (Claude)", 200)], ["fixer"])
        mine = pr(8, [marked("github-actions", "review", "2", "300-1", "### 🤖 Review (Claude)")])
        node = dict(issue(3, None, "2026-01-01T00:00:00Z"), updatedAt="x", closedAt="2026-01-05T00:00:00Z",
                    stateReason="COMPLETED")
        fixed = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\nFixed by https://github.com/me/demo/pull/5\n"
                        '<!-- bugfiler-fix {"commit":"abc1234def","mergedAt":"2026-01-04T00:00:00Z"} -->',
                        "2026-01-05T00:00:00Z")
        closed = bugflow.closed_entry(cfg, "me/demo-bugs", node,
                                      {"totalCount": 2, "nodes": [marked("github-actions", "triage", "1.5", "105-1",
                                                                         secs=90), fixed]})
        self.assertEqual([c["body"] for c in closed["comments"]], [fixed["body"]])   # the marker's comment isn't kept
        self.assertEqual(closed["cloud"], {"triage": {"cost": 1.5, "runs": 1, "secs": 90}})
        merged = {"number": 9, "title": "Merged", "url": "p9", "createdAt": "2026-01-07T00:00:00Z",
                  "mergedAt": "2026-01-08T00:00:00Z", "mergeCommit": {"oid": "f" * 40}, "labels": []}
        kept = {"5": {"review": {"cost": 0.3, "runs": 1, "secs": 30}}, "9": {"review": {"cost": 0.9, "runs": 1}}}

        found = {(i["kind"], i["number"]): i.get("cloud") for i in bugflow.status_data(
            cfg, [triaged, untriaged], [pr7, mine], [closed], merged=[merged], cloud=kept)["items"]}
        self.assertEqual(found, {
            ("issue", 1): {"triage": {"cost": 0.6012, "runs": 2, "secs": 60},
                           "review": {"cost": 2.0, "runs": 2, "secs": 500}, "risk": {"cost": 0.5, "runs": 1, "secs": 40}},
            ("issue", 2): None,
            ("issue", 3): {"triage": {"cost": 1.5, "runs": 1, "secs": 90},
                           "review": {"cost": 0.3, "runs": 1, "secs": 30}},
            ("pr", 8): {"review": {"cost": 2.0, "runs": 1}},
            ("pr", 9): {"review": {"cost": 0.9, "runs": 1}}})

class AutofixTests(unittest.TestCase):
    """A Claude desktop session with Auto-fix on the owner's own PR addresses its findings, checks and conflicts."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.now = 1_800_000_000

    def session(self, name, prs, archived=False, active=1_799_999_000_000, summary="completed", age=0, raw=None):
        folder = os.path.join(self.root, "account", "org")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"local_{name}.json")
        with open(path, "w") as f:
            f.write(raw if raw is not None else json.dumps({
                "sessionId": f"local_{name}", "title": f"Session {name}", "isArchived": archived,
                "lastActivityAt": active, "postTurnSummary": {"status_category": summary}, "prs": prs}))
        os.utime(path, (self.now - age, self.now - age))

    def bound(self, number, repo="Me/Demo", state="OPEN", auto=True):
        return {"prNumber": number, "repo": repo, "state": state, "autoFix": auto}

    def test_sessions(self):
        self.session("a", [self.bound(1), self.bound(2, state="MERGED"), self.bound(3, auto=False)])
        self.session("b", [self.bound(4)], archived=True)
        self.session("c", [self.bound(5)], age=8 * 86400)   # untouched for over a week
        self.session("d", [self.bound(6)], summary="blocked")
        self.session("e", [self.bound(1)], active=1_799_000_000_000)   # an older session on #1
        self.session("f", [], raw="{not json")
        self.session("g", [self.bound(7, repo="me/other")])
        found = bugflow.autofix_sessions(self.root, self.now, running=True)
        self.assertEqual(sorted(found), [("me/demo", 1), ("me/demo", 6), ("me/other", 7)])
        self.assertEqual(found[("me/demo", 1)], {"session": "local_a", "title": "Session a",
                                                 "active": "2027-01-15T07:43:20Z", "blocked": False})
        self.assertTrue(found[("me/demo", 6)]["blocked"])
        self.assertEqual(bugflow.autofix_sessions(self.root, self.now, running=False), {})   # the app isn't running
        self.assertEqual(bugflow.autofix_sessions(os.path.join(self.root, "none"), self.now, running=True), {})

    def test_desktop_running(self):
        def ps(lines):
            return mock.patch.object(bugflow.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=lines))

        with ps("/sbin/launchd\n/Applications/Claude.app/Contents/MacOS/Claude\n"):
            self.assertTrue(bugflow.desktop_running())
        with ps("/Applications/Claude.app/Contents/Frameworks/Claude Helper.app/Contents/MacOS/Claude Helper\n"):
            self.assertFalse(bugflow.desktop_running())

    def test_device_data_light(self):
        """Device data is a step only for a report triage asked it for: under way while it's labeled needs-device
        (going while its job holds the claim), then as the fixer's latest "📱 Device data" comment left it: one not
        reached waits on the owner until the report is approved."""
        cfg = bugflow.load(checkout())
        pulled = comment("me", f"{bugflow.MARK}\n### {bugflow.DEVICE_DATA}\n**From:** the phone", "2026-01-02T00:00:00Z")
        missed = comment("me", f"{bugflow.MARK}\n### {bugflow.DEVICE_NOT_REACHED}\nAsleep", "2026-01-01T00:00:00Z")
        quoted = comment("someone", f"{bugflow.MARK}\n### {bugflow.DEVICE_DATA}\nNot the fixer's", "2026-01-01")
        fixed = comment("me", f"{bugflow.MARK}\n### {bugflow.FIXED}\n"
                        '<!-- bugfiler-fix {"commit":"abc1234def","mergedAt":"2026-01-04T00:00:00Z"} -->',
                        "2026-01-05T00:00:00Z")

        def issue(n, labels, comments=()):
            return {"number": n, "title": f"Bug {n}", "url": f"u{n}", "labels": [{"name": x} for x in labels],
                    "comments": list(comments), "createdAt": f"2026-01-{n:02d}T00:00:00Z"}

        issues = [issue(1, ["recommend-investigate", "needs-device"]), issue(2, [], [pulled]),
                  issue(3, ["recommend-investigate"], [missed]), issue(4, ["recommend-fix"], [missed, pulled]),
                  issue(5, ["recommend-fix"], [missed]), issue(6, ["recommend-fix"], [quoted]),
                  issue(10, ["recommend-close"], [missed]), issue(11, ["recommend-fix", "approved"], [missed]),
                  issue(12, [], [missed])]
        closed = [issue(7, [], [pulled, fixed]), issue(8, [], [fixed]), issue(9, [], [missed, fixed])]

        def seen(n, items=None):
            item = next(i for i in items or bugflow.status_data(cfg, issues, [], closed)["items"] if i["number"] == n)
            device = next((s for s in item["steps"] if s["key"] == "device"), None)
            return "".join(s["state"][0] for s in item["steps"]), device and device["why"], device and device.get("going")

        self.assertEqual(seen(1), ("aa" + "t" * 7, "The fixer pulls the data from the device triage named", None))
        self.assertEqual(seen(2), ("ad" + "t" * 7, "Pulled from the device: triage plans from it", None))
        self.assertEqual(seen(3), ("yy" + "t" * 7, "Not reached: wake the device and add needs-device again, or "
                                                   "answer triage's questions", None))
        self.assertEqual(seen(4)[0], "ddy" + "t" * 6)   # pulled on the retry
        # Triage planned without it: the owner can still retry until they approve or close it, but the caption is
        # triage's verdict.
        retry = "Not reached: wake the device and add needs-device again, or go on without it"
        self.assertEqual(seen(5)[:2], ("dyy" + "t" * 6, retry))
        self.assertEqual(seen(10)[:2], ("dyy" + "t" * 6, retry))
        items = bugflow.status_data(cfg, issues, [], closed)["items"]
        self.assertEqual({i["number"]: i["caption"] for i in items if i["number"] in (5, 10)},
                         {5: "Approve the plan: 👍 or /approve", 10: "Triage says close it: close it, or 👍 to fix it"})
        self.assertEqual(seen(11, items)[:2], ("dsda" + "t" * 5, "Not reached"))   # approved: going on without it
        # Triage reading it again after the owner's answers: no verdict to go on with yet, so not the owner's.
        self.assertEqual(seen(12, items)[:2], ("as" + "t" * 7, "Not reached"))
        self.assertEqual(next(i["caption"] for i in items if i["number"] == 12), "Triage reads it")
        # Triage never asked (a heading in someone else's comment doesn't count): no step, so the slot stays empty.
        self.assertEqual(seen(6), ("dy" + "t" * 6, None, None))
        self.assertEqual(seen(7)[0], "d" * 9)
        self.assertEqual(seen(8)[0], "d" * 8)
        self.assertEqual(seen(9)[:2], ("ds" + "d" * 7, "Not reached"))   # fixed from the owner's answers instead

        # Its job going (bin/bugflow's claims/bugs-1, its process alive): under way.
        home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        claim = os.path.join(home, "me--demo", "claims", "bugs-1")
        os.makedirs(claim)
        with open(os.path.join(claim, "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        self.assertTrue(seen(1)[2])

    def test_steps_and_groups(self):
        cfg = bugflow.load(checkout())
        findings = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes", "2026-01-03T00:00:00Z")
        pr = {"number": 10, "title": "Mine", "url": "p10", "isDraft": False, "mergeable": "MERGEABLE", "labels": [],
              "createdAt": "2026-01-01T00:00:00Z", "commits": [{"committedDate": "2026-01-02T00:00:00Z"}],
              "comments": [findings, comment("github-actions", f"{bugflow.RISK} low", "2026-01-03T00:00:01Z")]}
        working = {"session": "local_a", "title": "Mine", "active": "2026-01-04T00:00:00Z", "blocked": False}

        def seen(pr):
            data = bugflow.status_data(cfg, [], [pr])
            item = data["items"][0]
            return ("".join(s["state"][0] for s in item["steps"]), item["caption"],
                    data["prs"][0]["group"], data["prs"][0]["note"])

        self.assertEqual(seen(pr), ("yddst", "Review findings to fix", "findings", ""))
        # A fix PR's: the owner's after the fixer's two rounds, or at once from its own review, saying which.
        addressed = comment("me", f"{bugflow.MARK}\n### {bugflow.ADDRESSED}", "2026-01-02T12:00:00Z")
        rounds = dict(pr, comments=[addressed, addressed] + pr["comments"])
        self.assertEqual(bugflow.pr_steps(cfg, rounds, 3)["review"]["why"],
                         "Review findings to fix (the fixer's rounds are done)")
        own = dict(findings, body=findings["body"].replace(bugflow.SUMMARY, f"{bugflow.SELF_MARK}\n{bugflow.SUMMARY}"))
        self.assertEqual(bugflow.pr_steps(cfg, dict(pr, comments=[own]), 3)["review"]["why"],
                         "Review findings to fix (left after the fixer's own review)")
        self.assertEqual(seen(dict(pr, autofix=working)),
                         ("addst", "Its Claude session's Auto-fix addresses the review's findings", "autofix",
                          "review findings"))
        review = bugflow.status_data(cfg, [], [dict(pr, autofix=working)])["items"][0]["steps"][0]
        self.assertEqual((review["key"], review.get("by")), ("review", "session"))   # the session's, not bugflow's
        self.assertNotIn("by", bugflow.status_data(cfg, [], [pr])["items"][0]["steps"][0])
        self.assertEqual(seen(dict(pr, autofix=dict(working, blocked=True)))[:3],
                         ("yddst", "Review findings to fix: its Claude session is waiting for you", "findings"))
        # A high rating isn't the owner's to read while the session (or the fixer) is on the findings, since its push
        # is rated again; it is once nobody is.
        risky = dict(pr, comments=[findings, comment("github-actions", f"{bugflow.RISK} high", "2026-01-03T00:00:01Z")])
        self.assertEqual(seen(dict(risky, autofix=working))[:3],
                         ("adtst", "Its Claude session's Auto-fix addresses the review's findings", "autofix"))
        self.assertEqual(bugflow.pr_steps(cfg, risky, 3)["risk"]["state"], "todo")
        self.assertEqual(bugflow.pr_steps(cfg, dict(risky, comments=[addressed, addressed] + risky["comments"]),
                                          3)["risk"]["state"], "you")
        self.assertEqual(seen(dict(risky, autofix=dict(working, blocked=True)))[0], "ydyst")
        self.assertEqual(seen(risky)[0], "ydyst")
        # Not active since the findings came, and they're long past the grace: stalled.
        self.assertEqual(seen(dict(pr, autofix=dict(working, active="2026-01-02T00:00:00Z")))[:3],
                         ("yddst", "Review findings to fix: its Claude session seems idle", "findings"))
        # Within the grace, it may not have woken yet.
        just = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        fresh = dict(pr, comments=[dict(findings, createdAt=just)], autofix=dict(working, active="2026-01-02T00:00:00Z"))
        self.assertEqual(seen(fresh)[2], "autofix")

        failing = dict(pr, statusCheckRollup=[{"__typename": "CheckRun", "workflowName": "CI", "name": "test",
                                               "status": "COMPLETED", "conclusion": "FAILURE",
                                               "startedAt": "2026-01-02T01:00:00Z",
                                               "completedAt": "2026-01-02T02:00:00Z"}])
        self.assertEqual(seen(dict(failing, autofix=working))[1:],
                         ("Its Claude session's Auto-fix addresses the review's findings", "autofix", "failing checks"))
        self.assertEqual(seen(dict(failing, autofix=dict(working, blocked=True)))[2], "failing")
        # Not active since the checks failed: they're the owner's, as findings are.
        clean = comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** looks good to merge", "2026-01-03T00:00:00Z")
        idle = dict(failing, comments=[clean], autofix=dict(working, active="2026-01-02T01:30:00Z"))
        self.assertEqual(seen(idle)[1:3], ("Failing checks: its Claude session seems idle", "failing"))
        # Failing checks it's on, but findings it isn't: the owner's, in the status as in the menubar.
        stalled = dict(failing, autofix=dict(working, active="2026-01-02T03:00:00Z"))
        self.assertEqual(seen(stalled)[:3], ("yadst", "Review findings to fix: its Claude session seems idle",
                                             "failing"))
        conflicting = dict(pr, mergeable="CONFLICTING", commits=[{"committedDate": "2026-01-04T00:00:00Z"}])
        self.assertEqual(seen(conflicting),
                         ("tdtsy", "Conflicts with main: run shipit in its session", "conflicts", ""))
        recent = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(seen(dict(conflicting, autofix=dict(working, active=recent))),
                         ("tdtsa", "Its Claude session's Auto-fix merges main in", "autofix", "conflicts with main"))
        # A sensitive area rating isn't the owner's to read while the session merges main in, but is once it's blocked.
        rated = dict(pr, mergeable="CONFLICTING", comments=[
            clean, comment("github-actions", f"{bugflow.RISK} sensitive area", "2026-01-03T00:00:01Z")])
        self.assertEqual(seen(dict(rated, autofix=dict(working, active=recent)))[:3],
                         ("ddtsa", "Its Claude session's Auto-fix merges main in", "autofix"))
        self.assertEqual(seen(dict(rated, autofix=dict(working, active=recent, blocked=True)))[0], "ddysy")
        # Findings left after the fixer's rounds wait too while it merges main in, or fixes the checks.
        for more in ({"mergeable": "CONFLICTING"}, {"statusCheckRollup": failing["statusCheckRollup"]}):
            states = {k: s["state"] for k, s in bugflow.pr_steps(cfg, dict(rounds, **more), 3).items()}
            self.assertNotIn("you", states.values())
            self.assertEqual(states["review"], "todo")
        # GitHub doesn't say when the conflicts came: a session idle for over a day isn't merging main in.
        self.assertEqual(seen(dict(conflicting, autofix=working))[1:3],
                         ("Conflicts with main: its Claude session seems idle", "conflicts"))
        text = "\n".join(bugflow.status_lines(cfg, [], [dict(pr, autofix=working)]))
        self.assertIn("- Waiting on a Claude session's Auto-fix: review findings, screenshots, conflicts or failing checks: 1 "
                      "(#10 review findings)", text)

    def test_status_json_reads_them(self):
        self.session("a", [self.bound(10)], active=int(time.time() * 1000))
        findings = {"number": 10, "title": "Mine", "url": "p10", "isDraft": False, "mergeable": "MERGEABLE",
                    "labels": [], "createdAt": "2026-01-01T00:00:00Z", "author": {"login": "me"},
                    "commits": [{"committedDate": "2026-01-02T00:00:00Z"}],
                    "comments": [comment("github-actions", f"{bugflow.SUMMARY}\n**Verdict:** merge after fixes",
                                         "2026-01-03T00:00:00Z")]}
        real_gh = bugflow.gh
        bugflow.gh = fake_graphql(prs=[findings])
        try:
            with mock.patch.object(bugflow, "DESKTOP_SESSIONS", self.root), \
                    mock.patch.object(bugflow, "desktop_running", return_value=True):
                data = bugflow.status_json([checkout()], "/home")
        finally:
            bugflow.gh = real_gh
        self.assertEqual(data[0]["prs"][0]["group"], "autofix")


def own_home(test):
    """A BUGFLOW_HOME of the test's own, so gh()'s rate limits (rate_file) are never this Mac's real ones."""
    home, old = tempfile.mkdtemp(), os.environ.get("BUGFLOW_HOME")
    os.environ["BUGFLOW_HOME"] = home
    test.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
    test.addCleanup(shutil.rmtree, home, True)
    return home


class WatchTests(unittest.TestCase):
    """watch(): which checkouts' repos had an issue or PR change since the last watch, by a conditional request per repo
    (probe) that's free when nothing did."""

    def setUp(self):
        self.home = own_home(self)
        self.real_probe = bugflow.probe
        self.addCleanup(setattr, bugflow, "probe", self.real_probe)
        # GitHub's ETag now for each repo, or None for one it doesn't answer.
        self.now, self.asked = {"me/demo": '"a1"', "me/demo-bugs": '"b1"', "me/other": '"c1"'}, []

        def fake(repo, etag):
            self.asked.append((repo, etag))
            now = self.now[repo]
            return None if now is None else (304, now) if etag == now else (200, now)
        bugflow.probe = fake
        self.demo = checkout()
        # Another checkout whose bug reports are its own issues, in the same code repo's bug repository as demo's.
        self.other = checkout(dict(VALUES, code_repo="me/other", bugs_repo="me/demo-bugs"))

    def test_first_sight_only_keeps_the_etags(self):
        self.assertEqual(bugflow.watch([self.demo, self.other]), [])
        self.assertEqual(self.asked, [("me/demo", None), ("me/demo-bugs", None), ("me/other", None)])
        with open(os.path.join(self.home, "watch")) as f:
            self.assertEqual(f.read(), 'me/demo "a1"\nme/demo-bugs "b1"\nme/other "c1"\n')

    def test_a_change_names_every_checkout_on_that_repo(self):
        bugflow.watch([self.demo, self.other])
        self.asked.clear()
        self.assertEqual(bugflow.watch([self.demo, self.other]), [])
        self.assertIn(("me/demo-bugs", '"b1"'), self.asked)
        self.now["me/other"] = '"c2"'
        self.assertEqual(bugflow.watch([self.demo, self.other]), [self.other])
        # A shared repo's change is both checkouts', each named once.
        self.now.update({"me/demo": '"a2"', "me/demo-bugs": '"b2"'})
        self.assertEqual(bugflow.watch([self.demo, self.other]), [self.demo, self.other])
        self.assertEqual(bugflow.watch([self.demo, self.other]), [])

    def test_no_answer_is_no_change_and_keeps_the_etag(self):
        bugflow.watch([self.demo])
        self.now["me/demo"] = None
        self.assertEqual(bugflow.watch([self.demo]), [])
        self.now["me/demo"] = '"a1"'
        self.assertEqual(bugflow.watch([self.demo]), [])

    def test_nothing_while_cores_limit_is_used_up_or_without_a_config(self):
        with open(bugflow.rate_file("core"), "w") as f:
            f.write(f"{int(time.time()) + 600}\n")
        self.assertEqual(bugflow.watch([self.demo]), [])
        self.assertEqual(self.asked, [])
        os.remove(bugflow.rate_file("core"))
        self.assertEqual(bugflow.watch([tempfile.mkdtemp()]), [])
        self.assertEqual(self.asked, [])

    def test_probe_reads_the_status_and_etag(self):
        bugflow.probe = self.real_probe
        calls, answers = [], []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return bugflow.subprocess.CompletedProcess(cmd, *answers.pop(0))
        real_run = bugflow.subprocess.run
        bugflow.subprocess.run = fake_run
        self.addCleanup(setattr, bugflow.subprocess, "run", real_run)
        answers += [(0, 'HTTP/2.0 200 OK\r\nEtag: W/"x"\r\nX-Other: 1\r\n\r\n[{"etag: no"}]', ""),
                    (1, 'HTTP/2.0 304 Not Modified\r\nEtag: "x"\r\n\r\n', "gh: HTTP 304"),
                    (1, "", "error connecting to api.github.com")]
        self.assertEqual(bugflow.probe("me/demo", None), (200, 'W/"x"'))
        self.assertEqual(calls[-1], ["gh", "api", "--include", bugflow.WATCH_PATH.format("me/demo")])
        self.assertEqual(bugflow.probe("me/demo", 'W/"x"'), (304, '"x"'))
        self.assertEqual(calls[-1][2:4], ["--header", 'If-None-Match: W/"x"'])
        self.assertIsNone(bugflow.probe("me/demo", 'W/"x"'))


class TimedStatusTests(unittest.TestCase):
    """status_json's `timed`: a repo nothing changed in isn't read again for a while."""

    def setUp(self):
        self.home = own_home(self)
        for name in ("probe", "gh", "running_checkout"):
            self.addCleanup(setattr, bugflow, name, getattr(bugflow, name))
        self.etags = {"me/demo": '"a1"', "me/demo-bugs": '"b1"'}

        def probe(repo, etag):
            now = self.etags[repo]
            return None if now is None else (304, now) if etag == now else (200, now)
        bugflow.probe = probe
        bugflow.running_checkout = lambda: self.home   # no origin: not bugflow's own repo
        self.checkout, self.asked = checkout(), []
        self.answer()

    def answer(self, title="Crash", prs=()):
        issue = {"number": 5, "title": title, "url": "u5", "labels": [], "comments": [], "state": "OPEN",
                 "createdAt": "2026-01-01T00:00:00Z"}
        bugflow.gh = fake_graphql(open_issues={"me/demo-bugs": [issue]}, updated={"me/demo-bugs": [issue]}, prs=prs,
                                  asked=self.asked)

    def status(self, timed=True, path=None):
        """The status's entry, and whether GitHub was asked for it."""
        self.asked.clear()
        [entry] = bugflow.status_json([path or self.checkout], self.home, timed=timed)
        self.assertNotIn("error", entry)
        return entry, bool(self.asked)

    def settle(self):
        first, asked = self.status()
        self.assertTrue(asked)
        self.assertTrue(self.status()[1])   # GitHub's search may have lagged behind the first
        return first

    def test_a_quiet_repo_gives_its_last_answer(self):
        first = self.settle()
        self.assertEqual(self.status(), (first, False))
        self.assertEqual([i["title"] for i in first["issues"]], ["Crash"])
        # The owner's own refresh always reads.
        self.answer("Renamed")
        self.assertEqual(self.status(timed=False)[0]["issues"][0]["title"], "Renamed")

    def test_a_change_in_either_repo_is_read_until_it_settles(self):
        self.settle()
        for repo in self.etags:
            self.etags[repo] += "x"
            self.answer(repo)
            entry, asked = self.status()
            self.assertEqual((entry["issues"][0]["title"], asked), (repo, True))
            self.assertTrue(self.status()[1])
            self.assertFalse(self.status()[1])

    def test_no_etag_an_old_answer_or_another_config_is_read(self):
        self.settle()
        self.etags["me/demo"] = None
        self.assertTrue(self.status()[1])
        self.etags["me/demo"] = '"a1"'
        self.settle()
        self.assertTrue(self.status(path=checkout(dict(VALUES, owner_name="Someone")))[1])
        self.settle()
        path = os.path.join(self.home, "me--demo", "status.quiet")
        saved = bugflow.read_cache(path)
        old = datetime.now(timezone.utc) - bugflow.QUIET_FOR
        bugflow.write_cache(path, dict(saved, read=old.strftime(bugflow.ISO)))
        self.assertTrue(self.status()[1])
        self.assertFalse(self.status()[1])   # the same ETags as before: settled already

    def test_an_open_pr_is_always_read(self):
        # Its checks, conflicts and 👍 reactions change without a new ETag.
        self.answer(prs=[{"number": 7, "title": "Fix", "url": "p7", "isDraft": False, "mergeable": "MERGEABLE",
                          "createdAt": "2026-01-02T00:00:00Z", "headRefOid": "a" * 40, "headRefName": "x", "body": "",
                          "commits": [{"committedDate": "2026-01-02T00:00:00Z"}]}])
        self.settle()
        entry, asked = self.status()
        self.assertEqual(([pr["number"] for pr in entry["prs"]], asked), ([7], True))

    def test_the_owners_own_refresh_is_the_last_answer_too(self):
        # It lists the open issues afresh (one deleted is gone), and the refreshes after it don't bring back the old.
        self.settle()
        bugflow.gh = fake_graphql(asked=self.asked)
        entry, asked = self.status(timed=False)
        self.assertEqual((entry["issues"], asked), ([], True))
        self.assertTrue(any("issues(states: OPEN" in q for q in self.asked))
        self.assertEqual(self.status(), (entry, False))

    def test_a_used_up_limit_gives_the_last_answer(self):
        until = int(time.time()) + 600

        def spend():
            with open(bugflow.rate_file("graphql"), "w") as f:
                f.write(f"{until}\n")

        def limited(*args):
            raise bugflow.RateLimited("graphql", until)
        pr = {"number": 7, "title": "Fix", "url": "p7", "isDraft": False, "mergeable": "MERGEABLE",
              "createdAt": "2026-01-02T00:00:00Z", "headRefOid": "a" * 40, "headRefName": "x", "body": "",
              "commits": [{"committedDate": "2026-01-02T00:00:00Z"}]}
        # Nothing read yet: an error, and until when.
        real, bugflow.gh = bugflow.gh, limited
        [entry] = bugflow.status_json([self.checkout], self.home, timed=True)
        self.assertIn("rate limit is used up", entry["error"])
        self.assertEqual(entry["limited_until"], until)
        bugflow.gh = real
        self.answer(prs=[pr])
        first, _ = self.status()
        self.assertNotIn("limited_until", first)
        # However old, and its open PRs too; the button's refresh as well.
        path = os.path.join(self.home, "me--demo", "status.quiet")
        bugflow.write_cache(path, dict(bugflow.read_cache(path), read="2026-01-01T00:00:00Z"))
        bugflow.gh = limited
        spend()
        for timed in (True, False):
            [entry] = bugflow.status_json([self.checkout], self.home, timed=timed)
            self.assertEqual(entry, dict(first, limited_until=until))
        self.assertEqual([p["number"] for p in entry["prs"]], [7])

    def test_a_failed_read_isnt_kept(self):
        def fails(*args):
            raise RuntimeError("HTTP 502")
        bugflow.gh = fails
        for _ in range(3):
            [entry] = bugflow.status_json([self.checkout], self.home, timed=True)
            self.assertIn("HTTP 502", entry["error"])
        self.assertFalse(os.path.exists(os.path.join(self.home, "me--demo", "status.quiet")))


class GhRetryTests(unittest.TestCase):
    """gh() asks again when the network or GitHub blips, and not when the request itself is wrong."""

    def setUp(self):
        own_home(self)

    def run_gh(self, results):
        calls, slept = [], []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            code, stdout, stderr = result
            return bugflow.subprocess.CompletedProcess(cmd, code, stdout, stderr)

        real_run, real_sleep = bugflow.subprocess.run, bugflow.time.sleep
        bugflow.subprocess.run, bugflow.time.sleep = fake_run, slept.append
        try:
            return bugflow.gh("pr", "view", "95"), calls, slept
        finally:
            bugflow.subprocess.run, bugflow.time.sleep = real_run, real_sleep

    def test_a_timeout_is_asked_again(self):
        timeout = (1, "", 'Post "https://api.github.com/graphql": read tcp …: read: operation timed out')
        value, calls, slept = self.run_gh([timeout, (0, '{"number": 95}', "")])
        self.assertEqual(value, {"number": 95})
        self.assertEqual((len(calls), slept), (2, [2]))

    def test_a_failure_to_reach_github_is_asked_again(self):
        # What gh says, and only that, when the DNS lookup of api.github.com times out.
        unreachable = (1, "", "error connecting to api.github.com\ncheck your internet connection or "
                              "https://githubstatus.com")
        value, calls, slept = self.run_gh([unreachable, unreachable, (0, '{"number": 95}', "")])
        self.assertEqual(value, {"number": 95})
        self.assertEqual((len(calls), slept), (3, [2, 5]))

    def test_the_failure_names_the_command_not_its_flags(self):
        def fail(cmd, **kwargs):
            return bugflow.subprocess.CompletedProcess(cmd, 1, "", "HTTP 401: Bad credentials")

        real_run = bugflow.subprocess.run
        bugflow.subprocess.run = fail
        try:
            with self.assertRaisesRegex(RuntimeError, r"^gh api graphql: HTTP 401"):
                bugflow.gh("api", "graphql", "-f", "query={q}")
            with self.assertRaisesRegex(RuntimeError, r"^gh pr view 95: HTTP 401"):
                bugflow.gh("pr", "view", "95", "--json", "number")
        finally:
            bugflow.subprocess.run = real_run

    def test_a_killed_gh_is_asked_again(self):
        value, calls, _ = self.run_gh([bugflow.subprocess.TimeoutExpired("gh", 60), (0, "[]", "")])
        self.assertEqual((value, len(calls)), ([], 2))

    def test_it_gives_up_after_the_retries(self):
        flaky = (1, "", "HTTP 502: Bad Gateway")
        with self.assertRaisesRegex(RuntimeError, "502"):
            self.run_gh([flaky, flaky, flaky])

    def test_graphql_errors_beside_data_go_to_gql(self):
        # gh exits 1 when a GraphQL answer has errors, even a NOT_FOUND beside the rest of the data.
        answer = {"data": {"repository": {"n9": None}}, "errors": [{"type": "NOT_FOUND", "message": "no 9"}]}
        calls, slept = [], []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return bugflow.subprocess.CompletedProcess(cmd, 1, json.dumps(answer), "gh: no 9")

        real_run, real_sleep = bugflow.subprocess.run, bugflow.time.sleep
        bugflow.subprocess.run, bugflow.time.sleep = fake_run, slept.append
        try:
            self.assertEqual(bugflow.gql("q", missing_ok=True), answer["data"])
            with self.assertRaisesRegex(RuntimeError, "no 9"):
                bugflow.gql("q")
            # Any other caller of gh gets the failure, never the partial data.
            with self.assertRaisesRegex(RuntimeError, "no 9"):
                bugflow.gh("api", "graphql", "-f", "query={q}")
        finally:
            bugflow.subprocess.run, bugflow.time.sleep = real_run, real_sleep
        self.assertEqual((len(calls), slept), (3, []))   # none asked again

    def test_a_graphql_timeout_is_asked_again(self):
        # gh exits 1 with the answer's errors on stderr: a timeout among them is asked again, like any other.
        timeout = {"data": None, "errors": [{"message": "Something went wrong: timeout"}]}
        answer = {"data": {"viewer": {"login": "x"}}}
        calls, slept = [], []
        results = [(1, json.dumps(timeout), "gh: Something went wrong: timeout"), (0, json.dumps(answer), "")]

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return bugflow.subprocess.CompletedProcess(cmd, *results.pop(0))

        real_run, real_sleep = bugflow.subprocess.run, bugflow.time.sleep
        bugflow.subprocess.run, bugflow.time.sleep = fake_run, slept.append
        try:
            self.assertEqual(bugflow.gql("q"), answer["data"])
        finally:
            bugflow.subprocess.run, bugflow.time.sleep = real_run, real_sleep
        self.assertEqual((len(calls), slept), (2, [2]))

    def test_a_real_error_is_not_asked_again(self):
        results = [(1, "", "GraphQL: Could not resolve to a PullRequest with the number of 95.")]
        with self.assertRaisesRegex(RuntimeError, "Could not resolve"):
            self.run_gh(results)
        self.assertEqual(results, [])


class RateLimitTests(unittest.TestCase):
    """gh() stops asking GitHub through an API whose rate limit is used up, until GitHub says it resets."""

    GRAPHQL_SPENT = (1, "", "GraphQL: API rate limit already exceeded for user ID 1.")
    REST_SPENT = (1, "", "gh: API rate limit exceeded for user ID 1. (HTTP 403)")

    def setUp(self):
        self.home = own_home(self)
        self.calls, self.slept, self.limits = [], [], {"graphql": (0, 2000000000), "core": (4000, 2000000000)}
        self.answers = []
        real_run, real_sleep = bugflow.subprocess.run, bugflow.time.sleep
        self.addCleanup(setattr, bugflow.subprocess, "run", real_run)
        self.addCleanup(setattr, bugflow.time, "sleep", real_sleep)
        bugflow.subprocess.run, bugflow.time.sleep = self.fake_run, self.slept.append

    def fake_run(self, cmd, **kwargs):
        self.calls.append(cmd[1:])
        if cmd[1:] == ["api", "rate_limit"]:
            if self.limits is None:
                return bugflow.subprocess.CompletedProcess(cmd, 1, "", "HTTP 502")
            resources = {key: {"limit": 5000, "remaining": left, "reset": reset}
                         for key, (left, reset) in self.limits.items()}
            return bugflow.subprocess.CompletedProcess(cmd, 0, json.dumps({"resources": resources}), "")
        code, out, err = self.answers.pop(0)
        return bugflow.subprocess.CompletedProcess(cmd, code, out, err)

    def test_a_spent_limit_is_waited_out(self):
        self.answers = [self.GRAPHQL_SPENT]
        with self.assertRaises(bugflow.RateLimited) as caught:
            bugflow.gh("issue", "list", "--repo", "me/demo")
        self.assertEqual((caught.exception.resource, caught.exception.until), ("graphql", 2000000000))
        clock = datetime.fromtimestamp(2000000000).strftime("%H:%M")
        self.assertEqual(str(caught.exception),
                         f"GitHub's GraphQL rate limit is used up until {clock}; not asking it till then")
        self.assertIsInstance(caught.exception, RuntimeError)   # whatever tolerates a failed read tolerates this
        self.assertEqual(self.slept, [])   # not asked again
        # Till it resets, nothing more is asked through GraphQL: gh issue, gh pr and gh api graphql alike.
        self.calls.clear()
        for args in (("pr", "view", "7"), ("api", "graphql", "-f", "query={x}")):
            with self.assertRaises(bugflow.RateLimited):
                bugflow.gh(*args)
        self.assertEqual(self.calls, [])
        # REST has a limit of its own, still there.
        self.answers = [(0, "[]", "")]
        self.assertEqual(bugflow.gh("api", "repos/me/demo/issues?state=open"), [])
        # Once the reset has come, GraphQL is asked again.
        with open(bugflow.rate_file("graphql"), "w") as f:
            f.write(f"{int(time.time()) - 1}\n")
        self.answers = [(0, '{"state": "OPEN"}', "")]
        self.assertEqual(bugflow.gh("pr", "view", "7"), {"state": "OPEN"})

    def test_rest_and_search_have_limits_of_their_own(self):
        calls = [("issue", "list"), ("pr", "view", "7"), ("api", "graphql", "-f", "q"), ("api", "repos/me/demo/issues"),
                 ("api", "search/issues?q=x")]
        self.assertEqual([bugflow.api_of(args) for args in calls], ["graphql", "graphql", "graphql", "core", "search"])
        self.limits["core"] = (3, 2000000100)
        self.answers = [self.REST_SPENT]
        with self.assertRaises(bugflow.RateLimited) as caught:
            bugflow.gh("api", "repos/me/demo/issues/5")
        self.assertEqual((caught.exception.resource, caught.exception.until), ("core", 2000000100))
        self.assertIn("GitHub's REST rate limit", str(caught.exception))
        self.assertFalse(os.path.exists(bugflow.rate_file("graphql")))

    def test_a_refusal_is_believed_over_a_limit_with_plenty_left(self):
        # GitHub's rate_limit can count less than the API that refused, but its reset is the same one. Only when that's
        # an hour off may it have just reset: then it's asked again in a while.
        for ahead, wait in ((3600, bugflow.RATE_WAIT), (1500, 1500), (60, 60)):
            before = int(time.time())
            self.limits["graphql"] = (2948, before + ahead)
            self.answers = [self.GRAPHQL_SPENT]
            with self.assertRaises(bugflow.RateLimited) as caught:
                bugflow.gh("issue", "list")
            self.assertTrue(before + wait <= caught.exception.until <= time.time() + wait)
            self.assertEqual(bugflow.rate_wait("graphql"), caught.exception.until)
            os.remove(bugflow.rate_file("graphql"))

    def test_a_spent_limit_stops_the_statuss_curl_too(self):
        asked, real = [], bugflow.gql_curl
        self.addCleanup(setattr, bugflow, "gql_curl", real)
        bugflow.gql_curl = lambda queries: asked.append(queries) or [None] * len(queries)
        with open(bugflow.rate_file("graphql"), "w") as f:
            f.write(f"{int(time.time()) + 600}\n")
        answers = bugflow.gql_many(["a", "b"])
        self.assertEqual([type(answer) for answer in answers], [bugflow.RateLimited] * 2)
        self.assertEqual((asked, self.calls), ([], []))

    def test_queries_refused_at_once_ask_when_it_resets_once(self):
        self.answers = [self.GRAPHQL_SPENT]
        with self.assertRaises(bugflow.RateLimited):
            bugflow.gh("issue", "list")
        self.calls.clear()
        self.assertEqual((bugflow.rate_spent("graphql"), self.calls), (2000000000, []))

    def test_limits_github_wont_tell_are_waited_a_while(self):
        self.limits = None
        self.answers = [self.GRAPHQL_SPENT]
        before = int(time.time())
        with self.assertRaises(bugflow.RateLimited) as caught:
            bugflow.gh("issue", "list")
        self.assertTrue(before + bugflow.RATE_WAIT <= caught.exception.until <= time.time() + bugflow.RATE_WAIT)

    def test_a_secondary_limit_is_asked_again(self):
        self.answers = [(1, "", "HTTP 403: You have exceeded a secondary rate limit."), (0, "[]", "")]
        self.assertEqual(bugflow.gh("issue", "list"), [])
        self.assertNotIn(["api", "rate_limit"], self.calls)


class RestReadTests(unittest.TestCase):
    """The runner's polls over REST, shaped as gh issue … --json has them."""

    ISSUE = {"number": 5, "title": "Crash", "state": "open", "state_reason": None, "closed_at": None, "comments": 2,
             "labels": [{"name": "approved", "color": "x"}, {"name": "size-small"}], "user": {"login": "me"}}
    COMMENTS = [[{"user": {"login": "me"}, "body": "first", "created_at": "2026-01-01T00:00:00Z",
                  "html_url": "https://github.com/me/demo-bugs/issues/5#issuecomment-1"}],
                [{"user": None, "body": None, "created_at": "2026-01-02T00:00:00Z", "html_url": "u2"}]]

    def test_a_bots_login_is_graphqls(self):
        # REST says github-actions[bot] where GraphQL (and so gh issue view) says github-actions: triage's comments
        # are known by the latter.
        triage = {"user": {"login": "github-actions[bot]", "type": "Bot"}, "created_at": "2026-01-01T00:00:00Z",
                  "body": f"{bugflow.TRIAGE}\n**Fix with:** #4", "html_url": "u"}
        found = bugflow.rest_comment(triage)
        self.assertEqual(bugflow.author(found), bugflow.TRIAGE_BOT)
        self.assertEqual(bugflow.fix_with({"number": 5, "comments": [found]}), {4})

    def setUp(self):
        self.asked = []
        self.real_gh = bugflow.gh
        self.addCleanup(setattr, bugflow, "gh", self.real_gh)

    def answer(self, answers):
        def gh(*args):
            self.asked.append(args)
            return next(value for prefix, value in answers if args[1].startswith(prefix))
        bugflow.gh = gh

    def test_labeled_lists_issues_not_prs(self):
        pr = dict(self.ISSUE, number=9, comments=0, pull_request={"url": "x"})
        taken = dict(self.ISSUE, number=6, comments=0, labels=[{"name": "approved"}, {"name": "fixing"}])
        quiet = dict(self.ISSUE, number=4, comments=0)
        self.answer([("repos/me/demo-bugs/issues/5/comments", self.COMMENTS),
                     ("repos/me/demo-bugs/issues?", [self.ISSUE, pr, taken, quiet])])
        found = bugflow.labeled("me/demo-bugs", "approved", without=("fixing", "pr-open"), comments=True)
        self.assertEqual(self.asked, [
            ("api", "repos/me/demo-bugs/issues?state=open&labels=approved&per_page=100"),
            # Comments asked for only where there are some: #4 has none.
            ("api", "repos/me/demo-bugs/issues/5/comments?per_page=100", "--paginate", "--slurp")])
        self.assertEqual(found, [
            {"number": 5, "title": "Crash", "state": "OPEN", "stateReason": None, "closedAt": None,
             "labels": [{"name": "approved"}, {"name": "size-small"}],
             "comments": [{"author": {"login": "me"}, "body": "first", "createdAt": "2026-01-01T00:00:00Z",
                           "url": "https://github.com/me/demo-bugs/issues/5#issuecomment-1"},
                          {"author": {"login": ""}, "body": "", "createdAt": "2026-01-02T00:00:00Z", "url": "u2"}]},
            {"number": 4, "title": "Crash", "state": "OPEN", "stateReason": None, "closedAt": None,
             "labels": [{"name": "approved"}, {"name": "size-small"}], "comments": []}])
        # Read as gh's own would be: the latest comment's author, the labels' names.
        self.assertEqual(bugflow.author(found[0]["comments"][0]), "me")
        self.assertEqual(bugflow.labels_of(found[0]), {"approved", "size-small"})

    def test_a_label_is_quoted(self):
        self.answer([("repos/", [])])
        bugflow.labeled("me/demo", "needs device")
        self.assertEqual(self.asked, [("api", "repos/me/demo/issues?state=open&labels=needs%20device&per_page=100")])

    def test_issue_view_and_its_state(self):
        closed = dict(self.ISSUE, state="closed", state_reason="completed", closed_at="2026-01-03T00:00:00Z",
                      comments=0)
        self.answer([("repos/me/demo-bugs/issues/5", closed)])
        found = bugflow.issue_view("me/demo-bugs", 5, comments=True)
        self.assertEqual((found["state"], found["stateReason"], found["closedAt"], found["comments"]),
                         ("CLOSED", "COMPLETED", "2026-01-03T00:00:00Z", []))
        self.assertEqual(self.asked, [("api", "repos/me/demo-bugs/issues/5")])

    def test_issue_comments_from_another_gh(self):
        asked = []
        found = bugflow.issue_comments("me/demo", 7, lambda *args: asked.append(args) or self.COMMENTS)
        self.assertEqual([c["body"] for c in found], ["first", ""])
        self.assertEqual(asked, [("api", "repos/me/demo/issues/7/comments?per_page=100", "--paginate", "--slurp")])

    def test_a_prs_state(self):
        for pr, state in (({"state": "open", "merged_at": None}, "OPEN"),
                          ({"state": "closed", "merged_at": None}, "CLOSED"),
                          ({"state": "closed", "merged_at": "2026-01-01T00:00:00Z"}, "MERGED")):
            self.answer([("repos/me/demo/pulls/7", pr)])
            self.assertEqual(bugflow.pr_open_state("me/demo", "7"), state)

    def test_a_pr_as_gh_pr_view_has_it(self):
        here = {"repo": {"full_name": "me/demo"}}
        pr = {"number": 7, "state": "open", "merged_at": None, "draft": False, "title": "Fix", "body": None,
              "user": {"login": "me"}, "head": dict(here, sha="abc1234"), "base": here,
              "labels": [{"name": "fixer", "color": "x"}]}
        asked = []

        def read(found):
            return lambda *args: asked.append(args[1]) or (self.COMMENTS if "/comments" in args[1] else found)
        found = bugflow.rest_pr("me/demo", "7", read(pr))
        self.assertEqual([c["body"] for c in found.pop("comments")], ["first", ""])
        self.assertEqual(found, {"number": 7, "state": "OPEN", "isDraft": False, "isCrossRepository": False,
                                 "author": {"login": "me"}, "headRefOid": "abc1234", "labels": [{"name": "fixer"}],
                                 "title": "Fix", "body": ""})
        self.assertEqual(asked, ["repos/me/demo/pulls/7", "repos/me/demo/issues/7/comments?per_page=100"])
        # A fork's, one whose fork is gone included.
        for repo in ({"full_name": "them/demo"}, None):
            found = bugflow.rest_pr("me/demo", "7", read(dict(pr, head={"sha": "abc1234", "repo": repo})))
            self.assertIs(found["isCrossRepository"], True)


class ClosedAtMergeStatusTests(unittest.TestCase):
    """fetch_status's fixMerge for a closed issue with no "✅ Fixed" comment: only one GitHub closed at the merge."""

    def test_only_closed_at_the_merge(self):
        cfg = bugflow.load(checkout(), source="bugs")
        ready = comment("me", f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/7",
                        "2026-01-01T00:00:00Z")
        declined = comment("me", f"{bugflow.MARK}\n### ⚠️ Merged, but not closing (Claude, desktop)",
                           "2026-01-02T01:00:00Z")

        def closed(number, at, comments=(ready,)):
            return {"number": number, "title": f"Bug {number}", "url": f"u{number}", "createdAt": "2026-01-01T00:00:00Z",
                    "updatedAt": at, "closedAt": at, "stateReason": "COMPLETED", "comments": list(comments)}

        bugflow.gh, real = fake_graphql(
            closed={"me/demo-bugs": [closed(3, "2026-01-02T00:00:03Z"), closed(4, "2026-01-02T05:00:00Z"),
                                     closed(5, "2026-01-02T00:00:03Z", (ready, declined))]},
            merged={7: {"state": "MERGED", "mergedAt": "2026-01-02T00:00:01Z", "mergeCommit": {"oid": "abc1234def"}}},
        ), bugflow.gh
        try:
            fixed = bugflow.fetch_status(cfg, now=datetime(2026, 1, 10, tzinfo=timezone.utc))[2]
        finally:
            bugflow.gh = real
        found = {i["number"]: bugflow.fixed_commit(cfg, i) for i in fixed}
        # #3 closed two seconds after the merge (GitHub, from a closing keyword); #4 hours later, by hand; #5 at the
        # merge too, but its close-out turned the fix down ("Merged, but not closing", left closed): not followed.
        self.assertEqual(found, {3: {"commit": "abc1234def", "merged_at": "2026-01-02T00:00:01Z"}, 4: None, 5: None})


class TwoSourcesStatusTests(unittest.TestCase):
    """The status of a repo with code_issues: both sources' issues, told apart."""

    def test_both_sources(self):
        cfg = bugflow.load(checkout(dict(VALUES, bug_label="from-app", code_issues={"label": "audit"})), source="code")
        fix = comment("me", f"### {bugflow.FIX_READY}\nhttps://github.com/me/demo/pull/7", "2026-01-01T00:00:00Z")
        listed = {"me/demo-bugs": [{"number": 3, "labels": [{"name": "approved"}], "comments": []}],
                  "me/demo": [{"number": 3, "labels": [{"name": "pr-open"}], "comments": [fix]},
                              {"number": 9, "labels": [], "comments": []}]}
        pr = {"number": 7, "isDraft": False, "mergeable": "CONFLICTING", "labels": [],
              "commits": [{"committedDate": "2026-01-02T00:00:00Z"}], "comments": [], "url": "pr7"}
        asked = []
        real, bugflow.gh = bugflow.gh, fake_graphql(open_issues=listed, prs=[pr], asked=asked)
        try:
            issues, prs, fixed = bugflow.fetch_status(bugflow.load(cfg.checkout, source="bugs"))
        finally:
            bugflow.gh = real
        self.assertEqual(fixed, [])
        self.assertTrue(any('name: "demo-bugs") {list: issues(states: OPEN, first: 50, labels: ["from-app"]' in q
                            for q in asked))
        self.assertTrue(any('name: "demo") {list: issues(states: OPEN, first: 50, labels: ["audit"]' in q
                            for q in asked))
        text = "\n".join(bugflow.status_lines(cfg, issues, prs))
        self.assertIn("**Bug reports: 3 open** (me/demo-bugs, label from-app; and me/demo's own issues, label audit)",
                      text)
        self.assertIn("- Waiting on the fixer (approved, by size): 1 (#3 large)", text)
        self.assertIn("- Waiting on their PR (pr-open): 1 (demo#3 (PR #7))", text)
        self.assertIn("- Waiting on triage: 1 (demo#9)", text)
        data = bugflow.status_data(cfg, issues, prs)
        self.assertEqual([(i["ref"], i["group"], i["pr"]) for i in data["issues"]],
                         [("#3", "fixer", None), ("demo#3", "pr", 7), ("demo#9", "triage", None)])
        self.assertEqual([(p["number"], p["issue"]) for p in data["prs"]], [(7, 3)])
        self.assertEqual(data["code_issues"], "audit")
        # The menubar's items: each by its ref, demo#3 with its PR (a fix, so not an item of its own).
        self.assertEqual(sorted((i["kind"], i["ref"], i["pr"]) for i in data["items"]),
                         [("issue", "#3", None), ("issue", "demo#3", 7), ("issue", "demo#9", None)])


class GraphQLStatusTests(unittest.TestCase):
    """fetch_status's GraphQL: shaped as gh's --json, a PR's parts put together, the closed issues read whole only
    now and then and kept in a cache, with the merged PRs they name."""

    NOW = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)

    def setUp(self):
        self.real_gh = bugflow.gh
        self.addCleanup(setattr, bugflow, "gh", self.real_gh)
        self.cfg = bugflow.load(checkout())
        self.cache = os.path.join(tempfile.mkdtemp(), "state", "status.cache")

    def fixed(self, number, pr, closed="2026-02-27T00:00:00Z", updated="2026-02-27T00:00:00Z"):
        text = f"{bugflow.MARK}\n### {bugflow.FIXED}\nhttps://github.com/me/demo/pull/{pr}"
        return {"number": number, "title": f"bug {number}", "url": f"u{number}",
                "createdAt": f"2026-02-{number:02d}T00:00:00Z", "updatedAt": updated, "closedAt": closed, "state": "CLOSED", "labels": [],
                "comments": [comment("me", "thanks", "2026-02-26T00:00:00Z"),
                             comment("me", text, "2026-02-27T00:00:00Z")]}

    def fetch(self, asked=None, **answers):
        bugflow.gh = fake_graphql(asked=asked, **answers)
        return bugflow.fetch_status(self.cfg, now=self.NOW, cache=self.cache)

    def test_an_entry_cached_before_close_reasons_is_read_again(self):
        # Kept by a bugflow before this change: no stateReason, and only a "✅ Fixed" comment (none here). Read again
        # once, so an issue GitHub closed at the merge gets its "Fix ready" PR followed though it hasn't changed.
        at = "2026-02-27T00:00:03Z"
        ready = comment("me", f"{bugflow.MARK}\n### {bugflow.FIX_READY}\n**PR:** https://github.com/me/demo/pull/7",
                        "2026-02-26T00:00:00Z")
        issue = {"number": 3, "title": "bug 3", "url": "u3", "createdAt": "2026-02-03T00:00:00Z", "updatedAt": at,
                 "closedAt": at, "stateReason": "COMPLETED", "state": "CLOSED", "labels": [], "comments": [ready]}
        old = {k: issue[k] for k in ("number", "title", "url", "createdAt", "updatedAt", "closedAt")}
        bugflow.write_cache(self.cache, {"closed": {"me/demo-bugs ": {
            "full": "2026-03-01T09:00:00Z", "read": "2026-03-01T09:00:00Z", "issues": {"3": dict(old, comments=[])}}},
            "merged": {}})
        asked = []
        _, _, fixed = self.fetch(asked=asked, closed={"me/demo-bugs": [issue]}, merged={7: {
            "state": "MERGED", "mergedAt": "2026-02-27T00:00:01Z", "mergeCommit": {"oid": "abc1234def"}}})
        self.assertTrue(any("issue(number: 3)" in q for q in asked), asked)
        self.assertEqual(bugflow.fixed_commit(self.cfg, fixed[0]),
                         {"commit": "abc1234def", "merged_at": "2026-02-27T00:00:01Z"})

    def test_shaped_as_gh_gives_it(self):
        pr = {"number": 4, "title": "t", "url": "u", "body": "b", "isDraft": False, "mergeable": "MERGEABLE", "createdAt": "c",
              "headRefOid": "abc", "headRefName": "claude/bug-3-x", "labels": [{"name": "fixer"}], "comments": [comment("me", "hi", "x")],
              "commits": [{"committedDate": "2026-01-01T00:00:00Z"}],
              "statusCheckRollup": [{"__typename": "CheckRun", "name": "test", "status": "COMPLETED",
                                     "conclusion": "SUCCESS", "startedAt": "s", "completedAt": "e",
                                     "workflowName": "CI"},
                                    {"__typename": "StatusContext", "context": "Claude review", "state": "PENDING",
                                     "startedAt": "t"}],
              "reactions": [{"content": "+1", "user": {"login": "me"}, "created_at": "r"}]}
        _, prs, _ = self.fetch(prs=[pr])
        self.assertEqual(prs, [pr])
        _, prs, _ = self.fetch(prs=[dict(pr, labels=[])])
        self.assertNotIn("reactions", prs[0])   # only a fixer PR's: as gh's status read them

    def test_an_open_prs_cloud_cost_is_kept(self):
        # What an open PR's runs in the cloud cost, kept in the cache for once it's merged (its comments aren't read
        # then), for FIXED_DAYS after it was last seen open.
        review = comment("github-actions", "### 🤖 Review (Claude)\n\n<!-- bugflow-cost: review 1.5 run=1-1 -->", "x")
        pr = {"number": 4, "title": "t", "url": "u", "isDraft": False, "mergeable": "MERGEABLE", "createdAt": "c",
              "headRefOid": "abc", "labels": [], "comments": [review],
              "commits": [{"committedDate": "2026-01-01T00:00:00Z"}], "statusCheckRollup": []}
        old = {"review": {"cost": 0.5, "runs": 1}}
        bugflow.write_cache(self.cache, {"cloud": {"2": {"seen": "2026-01-01", "cloud": old},
                                                   "6": {"seen": "2026-02-20", "cloud": old}, "7": "junk"}})
        bugflow.gh = fake_graphql(prs=[pr])
        plan = bugflow.status_plan(self.cfg, now=self.NOW, cache=self.cache)
        bugflow.status_finish(self.cfg, plan, bugflow.gql_many([bugflow.list_fields(*part[:3])
                                                                for part in plan["lists"]]))
        self.assertEqual(plan["cloud"], {"4": {"review": {"cost": 1.5, "runs": 1}}, "6": old})
        self.assertEqual(bugflow.read_cache(self.cache)["cloud"]["4"],
                         {"seen": "2026-03-01", "cloud": {"review": {"cost": 1.5, "runs": 1}}})

    def test_a_pr_missing_from_a_part_is_left_out(self):
        pr = {"number": 4, "isDraft": False, "mergeable": "MERGEABLE", "labels": [], "comments": [],
              "commits": [{"committedDate": "2026-01-01T00:00:00Z"}]}
        calls = []
        base = fake_graphql(prs=[pr, dict(pr, number=5)])

        def gh(*args):
            answer = base(*args)
            calls.append(args[-1])
            if "pullRequests(" in args[-1] and "mergeable" in args[-1]:   # opened after this part was read
                answer["data"]["repository"]["list"]["nodes"] = answer["data"]["repository"]["list"]["nodes"][:1]
            return answer

        bugflow.gh = gh
        _, prs, _ = bugflow.fetch_status(self.cfg, now=self.NOW)
        self.assertEqual([p["number"] for p in prs], [4])
        self.assertEqual(sum("pullRequests(" in q for q in calls), len(bugflow.PR_PARTS))

    def test_closed_issues_then_only_what_changed(self):
        searched = {"me/demo-bugs": [self.fixed(20, 9), self.fixed(21, 8)]}
        merged = {9: {"state": "MERGED", "mergedAt": "2026-02-27T01:00:00Z", "mergeCommit": {"oid": "a" * 40}},
                  8: {"state": "OPEN", "mergedAt": None, "mergeCommit": None}}
        asked = []
        _, _, fixed = self.fetch(asked=asked, closed=searched, merged=merged)
        self.assertEqual([(i["number"], i.get("fixMerge")) for i in fixed],
                         [(21, None), (20, {"commit": "a" * 40, "mergedAt": "2026-02-27T01:00:00Z"})])
        self.assertEqual([c["body"].split("\n")[1] for c in fixed[1]["comments"]], [f"### {bugflow.FIXED}"])
        self.assertTrue(any("search(" in q for q in asked))
        self.assertTrue(any("issue(number: 20)" in q for q in asked))   # its comments: it's new

        # A minute on: only the issues updated since (21 reopened), none of the search; 20's merge is kept.
        asked.clear()
        self.NOW += timedelta(minutes=1)
        _, _, fixed = self.fetch(asked=asked, updated={"me/demo-bugs": [dict(self.fixed(21, 8), state="OPEN")]},
                                 merged={})
        self.assertEqual([(i["number"], i["fixMerge"]["commit"]) for i in fixed], [(20, "a" * 40)])
        self.assertFalse(any("search(" in q or "number: " in q for q in asked))
        delta = next(q for q in asked if "filterBy" in q)
        self.assertIn('since: "2026-03-01T11:55:00Z"', delta)   # the last read, less CLOSED_OVERLAP

        # A newly fixed one in the delta read: in, and its PR asked about.
        asked.clear()
        merged = {7: {"state": "MERGED", "mergedAt": "2026-03-01T11:00:00Z", "mergeCommit": {"oid": "b" * 40}},
                  6: {"state": "CLOSED", "mergedAt": None, "mergeCommit": None}}
        _, _, fixed = self.fetch(asked=asked, updated={"me/demo-bugs": [self.fixed(22, 7), self.fixed(23, 6),
                                                                        self.fixed(24, 5)]}, merged=merged)
        self.assertEqual([(i["number"], "fixMerge" in i) for i in fixed],
                         [(24, False), (23, False), (22, True), (20, True)])
        self.assertTrue(any("pullRequest(number: 5) {state" in q and "pullRequest(number: 7)" in q for q in asked))

        # 6 closed without merging and 5 isn't a PR: settled, so not asked about again.
        asked.clear()
        _, _, fixed = self.fetch(asked=asked, merged={})
        self.assertEqual(len(fixed), 4)
        self.assertFalse(any("number: " in q for q in asked))

        # An hour after the last whole read: the search again, and an issue it no longer finds is gone. A merged PR
        # stays known; one that wasn't merged (6) is asked about again, in case GitHub's answer was wrong for a while.
        asked.clear()
        self.NOW += bugflow.CLOSED_FULL_EVERY
        _, _, fixed = self.fetch(asked=asked, closed={"me/demo-bugs": [self.fixed(22, 7), self.fixed(23, 6)]},
                                 merged=merged)
        self.assertEqual([i["number"] for i in fixed], [23, 22])
        self.assertTrue(any("search(" in q for q in asked))
        by_number = [q for q in asked if "number: " in q]   # 22 and 23 unchanged: no comments asked
        self.assertEqual(len(by_number), 1)
        self.assertIn("pullRequest(number: 6)", by_number[0])
        self.assertNotIn("pullRequest(number: 7)", by_number[0])

    def test_open_issues_then_only_what_changed(self):
        def issue(number, **more):
            return dict({"number": number, "title": f"bug {number}", "url": f"u{number}", "state": "OPEN", "labels": [],
                         "createdAt": f"2026-02-{number:02d}T00:00:00Z", "updatedAt": "2026-02-27T00:00:00Z",
                         "comments": []}, **more)
        asked = []
        issues, _, _ = self.fetch(asked=asked, open_issues={"me/demo-bugs": [issue(3), issue(2), issue(1)]})
        self.assertEqual([i["number"] for i in issues], [3, 2, 1])
        # A minute on, the open ones aren't listed: 1 changed, 2 closed and 4 is new, as the updated ones say.
        asked.clear()
        self.NOW += timedelta(minutes=1)
        closed = dict(self.fixed(2, 9), stateReason="COMPLETED")
        said = comment("me", "more", "2026-03-01T12:00:30Z")
        issues, _, fixed = self.fetch(asked=asked, updated={"me/demo-bugs": [
            issue(4), closed, issue(1, title="renamed", labels=[{"name": "approved"}], comments=[said])]})
        self.assertFalse(any("states: OPEN, first: 50" in q and "issues(" in q for q in asked))
        self.assertEqual([(i["number"], i["title"]) for i in issues], [(4, "bug 4"), (3, "bug 3"), (1, "renamed")])
        self.assertEqual((issues[2]["labels"], issues[2]["comments"], issues[2]["source"]),
                         ([{"name": "approved"}], [said], "bugs"))
        self.assertEqual([i["number"] for i in fixed], [2])
        # Listed again with `fresh`, a cache from before it kept them, and the hourly whole read.
        def listed(**more):
            plan = bugflow.status_plan(self.cfg, now=self.NOW, cache=self.cache, **more)
            return any("issues(states: OPEN" in part[1] for part in plan["lists"])
        self.assertFalse(listed())
        self.assertTrue(listed(fresh=True))
        saved = bugflow.read_cache(self.cache)
        bugflow.write_cache(self.cache, {"closed": {key: {k: v for k, v in entry.items() if k != "open"}
                                                    for key, entry in saved["closed"].items()}})
        self.assertTrue(listed())
        bugflow.write_cache(self.cache, saved)
        self.NOW += bugflow.CLOSED_FULL_EVERY
        self.assertTrue(listed())

    def test_an_open_issue_that_lost_its_label_is_gone(self):
        self.cfg = bugflow.load(checkout(dict(VALUES, bug_label="from-app")))
        issue = {"number": 1, "title": "t", "url": "u", "state": "OPEN", "labels": [{"name": "from-app"}],
                 "createdAt": "2026-02-01T00:00:00Z", "updatedAt": "2026-02-27T00:00:00Z", "comments": []}
        self.assertEqual(len(self.fetch(open_issues={"me/demo-bugs": [issue]})[0]), 1)
        other = dict(issue, number=2, labels=[])   # another app's
        self.assertEqual(len(self.fetch(updated={"me/demo-bugs": [other]})[0]), 1)
        self.assertEqual(self.fetch(updated={"me/demo-bugs": [dict(issue, labels=[]), other]})[0], [])

    def test_an_error_beside_the_data_is_not_cached(self):
        # GitHub answers part of a query with nulls and an error that isn't NOT_FOUND (an outage, a timeout): that
        # refresh fails, and nothing it didn't get is kept as known.
        searched = {"me/demo-bugs": [self.fixed(20, 9)]}
        bugflow.gh = fake_graphql(closed=searched, merged={}, by_number_error="SERVICE_UNAVAILABLE")
        with self.assertRaisesRegex(RuntimeError, "SERVICE_UNAVAILABLE"):
            bugflow.fetch_status(self.cfg, now=self.NOW, cache=self.cache)
        self.assertFalse(os.path.exists(self.cache))
        # The next refresh, answered: PR 9 isn't there (NOT_FOUND), which is settled; the issue's fix is found.
        asked = []
        _, _, fixed = self.fetch(asked=asked, closed=searched)
        self.assertEqual([c["body"].split("\n")[1] for c in fixed[0]["comments"]], [f"### {bugflow.FIXED}"])
        self.assertTrue(any("pullRequest(number: 9)" in q for q in asked))
        asked.clear()
        self.fetch(asked=asked, closed=searched)
        self.assertFalse(any("number: " in q for q in asked))

    def test_no_cache_reads_whole_every_time(self):
        for _ in range(2):
            asked = []
            bugflow.gh = fake_graphql(asked=asked, closed={"me/demo-bugs": [self.fixed(20, 9)]})
            bugflow.fetch_status(self.cfg, now=self.NOW)
            self.assertTrue(any("search(" in q for q in asked))
        self.assertFalse(os.path.exists(self.cache))

    def test_old_closed_issues_drop_out(self):
        old = self.fixed(20, 9, closed="2026-01-01T00:00:00Z")
        _, _, fixed = self.fetch(closed={"me/demo-bugs": [old]})
        self.assertEqual(fixed, [])

    def test_a_bad_cache_is_read_whole(self):
        os.makedirs(os.path.dirname(self.cache))
        for broken in ("not json", json.dumps({"closed": {"me/demo-bugs ": {"full": "x"}}}), json.dumps([1])):
            with open(self.cache, "w") as f:
                f.write(broken)
            asked = []
            self.fetch(asked=asked, closed={"me/demo-bugs": [self.fixed(20, 9)]})
            self.assertTrue(any("search(" in q for q in asked))


class GraphQLTests(unittest.TestCase):
    """gql_list's pages, and gql_many's fallback to gh."""

    def setUp(self):
        self.addCleanup(setattr, bugflow, "gh", bugflow.gh)
        self.addCleanup(setattr, bugflow, "gql_curl", bugflow.gql_curl)

    def test_pages_up_to_most(self):
        asked = []

        def gh(*args):
            asked.append(args[-1])
            page = len(asked)
            nodes = [{"number": page * 10 + i} for i in range(3)]
            return {"data": {"repository": {"list": {"pageInfo": {"hasNextPage": True, "endCursor": f"c{page}"},
                                                     "nodes": nodes}}}}

        bugflow.gh = gh
        found = bugflow.gql_list("me/demo", "issues(first: 3{after})", "number", 7)
        self.assertEqual([n["number"] for n in found], [10, 11, 12, 20, 21, 22, 30])
        self.assertNotIn("after", asked[0])
        self.assertIn('issues(first: 3, after: "c1")', asked[1])

    def test_no_repository(self):
        bugflow.gh = lambda *args: {"data": {"repository": None}}
        with self.assertRaisesRegex(RuntimeError, "no repository me/gone"):
            bugflow.gql_list("me/gone", "issues(first: 3{after})", "number", 7)

    def test_what_curl_doesnt_get_gh_does(self):
        own_home(self)   # this Mac's limit may be used up
        bugflow.gql_curl = lambda queries: [{"curl": q} if q == "a" else None for q in queries]
        bugflow.gh = lambda *args: ({"data": {"gh": args[-1]}} if "b" in args[-1]
                                    else {"errors": [{"message": "nope"}]})
        answers = bugflow.gql_many(["a", "b", "c"])
        self.assertEqual(answers[:2], [{"curl": "a"}, {"gh": "query={b}"}])
        self.assertIsInstance(answers[2], RuntimeError)
        self.assertIn("nope", str(answers[2]))


class GqlCurlTests(unittest.TestCase):
    """gql_curl hands gh's token to curl only on its stdin, only for GITHUB_GRAPHQL, and with nothing that would show
    it or send it elsewhere."""

    TOKEN = "gho_" + "t0ken" * 6

    def run_curl(self, queries, token=TOKEN, answers=None):
        runs = []
        # The owner's environment might send it through a proxy, log its TLS keys or read another curlrc.
        environ = mock.patch.dict(os.environ, {"SSLKEYLOGFILE": "/tmp/keys", "HTTPS_PROXY": "http://127.0.0.1:9",
                                               "CURL_HOME": "/tmp"})
        environ.start()
        self.addCleanup(environ.stop)

        def fake_run(cmd, **kwargs):
            runs.append((cmd, kwargs))
            if cmd[0] == bugflow.CURL:
                for path in re.findall(r'^output = "(.*)"$', kwargs.get("input", ""), re.M):
                    i = int(os.path.basename(path).split(".")[0])
                    with open(path, "w") as f:
                        json.dump((answers or {}).get(i, {"data": {"n": i}}), f)
            return bugflow.subprocess.CompletedProcess(cmd, 0, "", "")

        real_run, real_token = bugflow.subprocess.run, bugflow.gh_token
        bugflow.subprocess.run, bugflow.gh_token = fake_run, lambda: token
        try:
            return REAL_GQL_CURL(queries), runs
        finally:
            bugflow.subprocess.run, bugflow.gh_token = real_run, real_token

    def test_the_token_only_in_the_header_on_stdin(self):
        answers, runs = self.run_curl(["a", "b"], answers={1: {"data": None, "errors": [{"message": "x"}]}})
        self.assertEqual(answers, [{"n": 0}, None])
        # -q first: ~/.curlrc isn't read.
        self.assertEqual(bugflow.CURL, "/usr/bin/curl")   # by its path: not whichever curl PATH finds first
        self.assertEqual([cmd for cmd, _ in runs], [[bugflow.CURL, "-q", "--config", "-"]])
        config = runs[0][1]["input"]
        # Only an allowlisted environment: no proxy, TLS key log or curl home from the owner's.
        self.assertLessEqual(set(runs[0][1]["env"]), set(bugflow.CURL_ENV))
        self.assertIn("PATH", runs[0][1]["env"])
        self.assertTrue(all(self.TOKEN not in arg for cmd, _ in runs for arg in cmd))
        self.assertTrue(bugflow.GITHUB_GRAPHQL.startswith("https://api.github.com/"))
        lines = [line for line in config.split("\n") if line]
        transfers = "\n".join(lines).split("\nnext\n")
        self.assertEqual(len(transfers), 2)
        for transfer in transfers:
            urls = re.findall(r'^url = "(.*)"$', transfer, re.M)
            self.assertEqual(urls, [bugflow.GITHUB_GRAPHQL])
            self.assertEqual(transfer.count(self.TOKEN), 1)
            self.assertIn(f'header = "Authorization: bearer {self.TOKEN}"', transfer)
            self.assertIn('proto = "=https"', transfer)
            self.assertIn('noproxy = "*"', transfer)
        keys = {re.split(r"[ =]", line, 1)[0] for line in lines}
        self.assertEqual(keys, {"silent", "parallel", "parallel-max", "next", "http2", "proto", "noproxy", "max-time", "url",
                                "header", "data-binary", "output"})
        # Nothing it writes holds the token: only the queries go to files.
        self.assertTrue(all("Authorization" not in line for line in lines if line.startswith(("data-binary", "output"))))

    def test_a_token_that_could_break_the_config_isnt_used(self):
        for token in ("", 'gho_x"\nurl = "https://elsewhere"', "gho x"):
            answers, runs = self.run_curl(["a", "b"], token=token)
            self.assertEqual((answers, runs), ([None, None], []))

    def test_a_curl_that_fails_says_nothing(self):
        # Its error never carries the config (and so the token) anywhere: gql_curl answers None, and gh asks.
        real_run, real_token = bugflow.subprocess.run, bugflow.gh_token
        self.addCleanup(setattr, bugflow.subprocess, "run", real_run)
        self.addCleanup(setattr, bugflow, "gh_token", real_token)
        bugflow.gh_token = lambda: self.TOKEN
        for error in (OSError("no curl"), bugflow.subprocess.TimeoutExpired(["curl"], 60)):
            def fake_run(cmd, error=error, **kwargs):
                raise error
            bugflow.subprocess.run = fake_run
            self.assertEqual(REAL_GQL_CURL(["a", "b"]), [None, None])

    def test_gh_token_checks_what_gh_gives(self):
        real_run = bugflow.subprocess.run
        self.addCleanup(setattr, bugflow.subprocess, "run", real_run)
        asked = []
        for given, kept in ((self.TOKEN + "\n", self.TOKEN), ('bad"token', ""), ("", "")):
            bugflow.gh_token.cache_clear()
            bugflow.subprocess.run = lambda cmd, **kw: asked.append(cmd) or bugflow.subprocess.CompletedProcess(
                cmd, 0, given, "")
            self.assertEqual(bugflow.gh_token(), kept)
        bugflow.gh_token.cache_clear()
        # github.com's token, whatever host gh is set to: it's sent only to github.com.
        self.assertEqual(asked[0], ["gh", "auth", "token", "--hostname", "github.com"])


class PackagesTests(unittest.TestCase):
    """unpin_packages: the pins of the owner's own packages go from a checkout's untracked Package.resolved files,
    with the package state of the builds each is for, so its next build takes their newest allowed versions; every
    other package's pin, a tracked Package.resolved, and packages' own stay."""

    def setUp(self):
        import subprocess
        self.saved = bugflow.XCODE_DERIVED
        bugflow.XCODE_DERIVED = tempfile.mkdtemp()
        self.path = tempfile.mkdtemp()
        self.git = lambda *a: subprocess.run(["git", "-C", self.path, *a], check=True, capture_output=True)
        self.git("init", "-q")
        self.git("remote", "add", "origin", "git@github.com:Me/demo.git")

    def tearDown(self):
        bugflow.XCODE_DERIVED = self.saved

    def write(self, rel, text="{}"):
        path = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def resolved(self, rel, *packages):
        """A Package.resolved pinning each (location, version)."""
        pins = [{"identity": loc.rsplit("/", 1)[-1], "kind": "remoteSourceControl", "location": loc,
                 "state": {"revision": "abc1234def", "version": version}} for loc, version in packages]
        return self.write(rel, json.dumps({"originHash": "h", "pins": pins, "version": 3}))

    def pins(self, path):
        with open(path) as f:
            return [p["location"] for p in json.load(f)["pins"]]

    MINE, THEIRS = "https://github.com/me/bugfiler", "https://github.com/apple/swift-argument-parser"

    def test_only_the_owners_pins_go(self):
        project = self.resolved("App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved",
                                (self.MINE, "1.0.0"), (self.THEIRS, "1.2.0"))
        state = self.write("build/SourcePackages/workspace-state.json")
        # A package of the repo's own pinning only a third party's: nothing of it changes, its .build included.
        kit = self.resolved("Kit/Package.resolved", (self.THEIRS, "1.2.0"))
        self.write("Kit/Package.swift", "// swift-tools-version:5.9")
        kit_state = self.write("Kit/.build/workspace-state.json")
        self.assertEqual(bugflow.unpin_packages(self.path), [project, state])
        self.assertEqual(self.pins(project), [self.THEIRS])
        self.assertFalse(os.path.exists(state))
        self.assertTrue(os.path.exists(kit_state))
        self.assertEqual(self.pins(kit), [self.THEIRS])
        self.assertEqual(bugflow.unpin_packages(self.path), [])   # nothing of the owner's left to drop

    def test_what_is_left_alone(self):
        rel = "Tool/Package.resolved"
        chosen = self.resolved(rel, (self.MINE, "1.0.0"))
        self.git("add", rel)
        # A package's own pins in the build folder, a nested repo or worktree, node_modules: none of the checkout's.
        others = [self.resolved(r, (self.MINE, "1.0.0")) for r in (
            "build/SourcePackages/checkouts/dep/Package.resolved", ".claude/worktrees/x/Package.resolved",
            "vendor/Package.resolved", "relay/node_modules/p/Package.resolved")]
        self.write(".claude/worktrees/x/.git", "gitdir: elsewhere")
        self.write("vendor/.git/HEAD", "ref: refs/heads/main")
        self.assertEqual(bugflow.unpin_packages(self.path), [])
        self.assertTrue(all(self.pins(p) == [self.MINE] for p in [chosen] + others))

    def test_no_owner_no_change(self):
        self.git("remote", "remove", "origin")
        project = self.resolved("App.xcworkspace/xcshareddata/swiftpm/Package.resolved", (self.MINE, "1.0.0"))
        self.assertEqual(bugflow.unpin_packages(self.path), [])
        self.assertEqual(self.pins(project), [self.MINE])

    def test_xcodes_own_derived_data_for_the_project(self):
        import plistlib
        project = self.resolved("App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved",
                                (self.MINE, "1.0.0"))
        for name, workspace in (("App-abc", os.path.join(self.path, "App.xcodeproj")), ("Other-def", "/elsewhere/O"),
                                ("Fixer-ghi", os.path.join(self.path, ".claude/worktrees/f/App.xcodeproj"))):
            folder = os.path.join(bugflow.XCODE_DERIVED, name)
            os.makedirs(os.path.join(folder, "SourcePackages"))
            with open(os.path.join(folder, "info.plist"), "wb") as f:
                plistlib.dump({"WorkspacePath": workspace}, f)
            with open(os.path.join(folder, "SourcePackages", "workspace-state.json"), "w") as f:
                f.write("{}")
        own = os.path.join(bugflow.XCODE_DERIVED, "App-abc", "SourcePackages", "workspace-state.json")
        self.assertEqual(bugflow.package_pins(self.path), [(project, [own])])

    def test_kept_aside_and_put_back(self):
        project = self.resolved("App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved",
                                (self.MINE, "1.0.0"), (self.THEIRS, "1.2.0"))
        state = self.write("build/SourcePackages/workspace-state.json", "old state")
        keep = tempfile.mkdtemp()
        changed = bugflow.unpin_packages(self.path, keep)
        self.assertEqual(changed, [project, state])
        self.write("build/SourcePackages/workspace-state.json", "half a failed resolve")
        bugflow.restore_packages(changed, keep)
        self.assertEqual(self.pins(project), [self.MINE, self.THEIRS])
        with open(state) as f:
            self.assertEqual(f.read(), "old state")

    def test_the_older_format(self):
        project = self.write("App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved", json.dumps(
            {"object": {"pins": [{"package": "BugFiler", "repositoryURL": self.MINE + ".git", "state": {}},
                                 {"package": "AP", "repositoryURL": self.THEIRS, "state": {}}]}, "version": 1}))
        self.assertEqual(bugflow.unpin_packages(self.path), [project])
        with open(project) as f:
            self.assertEqual([p["package"] for p in json.load(f)["object"]["pins"]], ["AP"])

    def test_pinned_versions_of_each_format(self):
        v2 = self.write("a", json.dumps({"pins": [{"identity": "bugfiler", "state": {"version": "1.0.0"}},
                                                  {"identity": "edge", "state": {"revision": "abcdef123456"}}]}))
        v1 = self.write("b", json.dumps({"object": {"pins": [{"package": "Old", "state": {"version": "2.0.0"}}]}}))
        self.assertEqual(bugflow.pinned_versions([v2, v1, self.write("c", "not json")]),
                         {"bugfiler": "1.0.0", "edge": "abcdef1", "Old": "2.0.0"})


class MayThumbTests(unittest.TestCase):
    """may_thumb: whether a runner session's stream shows a tool call that could post the owner's 👍."""

    def setUp(self):
        self.state = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.state, "runs"))
        self.stream = os.path.join(self.state, "runs", "20260103-000500-s-1.jsonl")

    def calls(self, *inputs, sub=False, tail=""):
        with open(self.stream, "w") as f:
            f.write(json.dumps({"type": "system", "subtype": "init"}) + "\n")
            for name, given in inputs:
                f.write(json.dumps({"type": "assistant", "parent_tool_use_id": "t" if sub else None,
                                    "message": {"content": [{"type": "text", "text": "👍"},
                                                            {"type": "tool_use", "name": name, "input": given}]}}) + "\n")
            f.write(tail)
        return bugflow.may_thumb(self.state, "s-1")

    def test_posting_a_thumbs_up(self):
        for command in ['gh pr comment 7 --body "👍"', "gh pr comment 7 --body 👍", "gh pr comment 7 -b '👍🏽'",
                        'gh issue comment 7 --body="👍"', "gh pr comment 7 --body :+1:",
                        "gh api repos/me/demo/issues/7/comments -f body=👍",
                        "echo 👍 | gh pr comment 7 --body-file -", "printf '%s\\n' 👍 > /tmp/b",
                        "gh pr comment 7 --body-file - <<< 👍", "gh pr comment 7 --body-file - <<EOF\n👍\nEOF",
                        "gh pr comment 7 --body $'\\U0001F44D'", "gh pr comment 7 --body \"$(printf '\\xf0\\x9f\\x91\\x8d')\"",
                        "gh api repos/me/demo/issues/7/reactions -f content=+1",
                        "gh api repos/me/demo/issues/7/reactions --input - <<< '{\"content\": \"+1\"}'",
                        "gh api graphql -f query='mutation{addReaction(input:{subjectId:\"x\",content:THUMBS_UP}){reaction{id}}}'",
                        # A variable, an argument list, a code point.
                        "T='👍'; gh pr comment 7 --body \"$T\"", "T=👍 && gh pr comment 7 --body \"$T\"",
                        "subprocess.run([\"gh\", \"pr\", \"comment\", \"7\", \"--body\", \"👍\"])",
                        "python3 -c 'print(chr(0x1F44D))' | gh pr comment 7 --body-file -",
                        "python3 -c 'print(\"\\N{THUMBS UP SIGN}\")'", "python3 -c 'print(chr(128077))'",
                        # A reaction whose field is built, or read from a file it didn't write here.
                        "c=content; gh api repos/me/demo/issues/7/reactions -f \"$c=+1\"",
                        "gh api repos/me/demo/issues/7/reactions --input body.json",
                        "gh api repos/me/demo/issues/7/reactions -F content=@thumb.txt",
                        "gh api repos/me/demo/issues/7/reactions -f content=\"+$((1))\"",
                        "python3 -c 'print(bytes([240, 159, 145, 141]).decode())' | gh pr comment 7 --body-file -"]:
            self.assertTrue(self.calls(("Bash", {"command": command})), command)
        # A file it wrote to post from, a subagent's call, any tool's.
        self.assertTrue(self.calls(("Write", {"file_path": "/tmp/body.md", "content": "👍\n"})))
        self.assertTrue(self.calls(("Write", {"file_path": "/tmp/r.json", "content": '{"content":"+1"}'})))
        self.assertTrue(self.calls(("Bash", {"command": "gh pr comment 7 --body 👍"}), sub=True))
        self.assertTrue(self.calls(("Agent", {"prompt": "React with addReaction on PR 7"})))
        self.assertTrue(self.calls(("mcp__github__comment", {"issue": 7, "fields": {"👍": True}})))  # a key
        self.assertTrue(self.calls(("mcp__github__react", {"issue": 7, "content": "+1"})))  # a field of its own

    def test_not_posting_one(self):
        self.assertFalse(self.calls(
            ("Bash", {"command": "gh pr create --body \"It changes the screen, so it merges on Sam's 👍.\""}),
            ("Bash", {"command": "gh pr comment 7 --body-file - <<'EOF'\nReact 👍 to the PR, or comment just 👍.\nEOF"}),
            ("Edit", {"file_path": "a.swift", "old_string": "i + 1", "new_string": "count += 1; n+1"}),
            ("Bash", {"command": "gh api repos/me/demo/issues/7/reactions"}),  # reading them
            ("Bash", {"command": "gh api repos/me/demo/issues/7/comments -F body=@reply.md"}),
            ("Write", {"file_path": "notes.md", "content": "It waits for Sam's 👍 once its checks pass (a 👍 merges)."}),
            ("Write", {"file_path": "summary.md", "content": "Sam has 👍'd the PR. Read as Sam's 👍 \"eval bar\" says."}),
            ("Bash", {"command": "gh issue view 9 --comments | grep -iE \"agreed|plan|👍\" | head"}),
            ("Read", {"file_path": "/tmp/x"})))
        # A 👍 in what the session said (not a tool call) isn't one either: calls writes one in each message.
        self.assertFalse(self.calls())

    def test_unsure_counts_as_maybe(self):
        self.assertTrue(bugflow.may_thumb(self.state, "s-2"))  # no stream
        self.assertTrue(bugflow.may_thumb(self.state, None))  # a runs.log it couldn't read
        # A line that isn't JSON (the last, half written, or damaged): any 👍 or reaction in it at all.
        self.assertTrue(self.calls(tail='{"type":"assistant","message":{"content":[{"type":"tool_use","input":{"c":"x 👍'))
        self.assertFalse(self.calls(tail='{"type":"assistant","message":{"content":[{"type":"tool_use","input":{"c":"ls'))

    def test_a_session_going_clears_a_thumbs_up_once_written_past_it(self):
        """A call is written before it runs, but only a later write shows it's there: a go without its end line in
        runs.log holds back a 👍 until its stream is written SESSION_MARGIN after it; one with its end line doesn't. A
        resume (after bugflow's update, or for a review's findings) appends to the first go's stream and is a go of its
        own: going, though the stream holds the first go's result."""
        result = json.dumps({"type": "result", "subtype": "success"}) + "\n"
        self.calls(("Bash", {"command": "ls"}), tail=result)
        now = datetime.now(timezone.utc)
        self.assertFalse(bugflow.may_thumb(self.state, "s-1"))  # not asked about a time
        self.assertFalse(bugflow.may_thumb(self.state, "s-1", now - timedelta(seconds=61)))
        self.assertTrue(bugflow.may_thumb(self.state, "s-1", now - timedelta(seconds=30)))

        def stamp(at):
            return at.astimezone().strftime("%Y-%m-%d %H:%M:%S")

        first, resumed = now - timedelta(hours=2), now - timedelta(minutes=5)
        with open(os.path.join(self.state, "runs.log"), "w") as f:
            f.write(f"{stamp(first)} start s-1 (small: sonnet, medium): #9: approved\n"
                    f"{stamp(first + timedelta(minutes=10))} end   s-1 (exit 0): $0.10 done\n"
                    f"{stamp(resumed)} start s-1 (small: sonnet, medium): #9: review of PR #7 has findings (round 1)\n")
        lock = os.path.join(self.state, "run.lock")
        os.makedirs(lock)
        with open(os.path.join(lock, "pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        windows = [(start, end, self.state, session, ended)
                   for start, end, session, ended in bugflow.repo_windows(self.state)]
        self.assertEqual(sorted(ended for *_, ended in windows), [False, True])
        # In the first go, ended: its calls are all in the stream.
        self.assertFalse(bugflow.in_session(first + timedelta(minutes=5), windows))
        # In the resume, going: the stream wasn't written a minute past the 👍.
        self.assertTrue(bugflow.in_session(now - timedelta(seconds=30), windows))
        self.assertFalse(bugflow.in_session(now - timedelta(seconds=30), windows, given=False))

    def test_a_go_stopped_for_an_update_keeps_its_window(self):
        """A session stopped for bugflow's update writes a stopped line, not an end, then starts again: the go before
        lasts until the resume's start, as one that didn't end."""
        with open(os.path.join(self.state, "runs.log"), "w") as f:
            f.write("2026-01-03 00:05:00 start s-1 (small: sonnet, medium): #9: approved\n"
                    "2026-01-03 00:09:00 s-1: stopped for bugflow's update\n"
                    "2026-01-03 00:20:00 start s-1 (small: sonnet, medium): #9: approved (resumed after bugflow's update)\n"
                    "2026-01-03 00:30:00 end   s-1 (exit 0): $0.10 done\n")
        open(self.stream, "w").close()
        windows = sorted(bugflow.repo_windows(self.state))
        self.assertEqual([(w[2], w[3], (w[1] - w[0]).total_seconds()) for w in windows],
                         [("s-1", False, 900), ("s-1", True, 600)])

    def test_a_stream_it_cant_read_through(self):
        with open(self.stream, "w") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}}) + "\n")
            f.write("[" * 100000 + "]" * 100000 + "\n")   # nested past what json and texts() can follow
        self.assertTrue(bugflow.may_thumb(self.state, "s-1"))

    def test_read_again_once_it_grows(self):
        self.assertFalse(self.calls(("Bash", {"command": "ls"})))
        self.assertTrue(self.calls(("Bash", {"command": "ls"}), ("Bash", {"command": "gh pr comment 7 --body 👍"})))

    def test_an_old_start_line_s_colon(self):
        """Older runs.logs put a colon after the session on its start line: still the same session as its end."""
        with open(os.path.join(self.state, "runs.log"), "w") as f:
            f.write("2026-01-03 00:05:00 start s-1: #9: approved\n2026-01-03 00:09:00 end   s-1 (exit 0): $0.10 done\n")
        open(self.stream, "w").close()
        (start, end, session, ended), = bugflow.repo_windows(self.state)
        self.assertEqual((session, ended, (end - start).total_seconds()), ("s-1", True, 240))


class ResultTests(unittest.TestCase):
    def test_summary_and_title(self):
        path = os.path.join(tempfile.mkdtemp(), "run.jsonl")
        with open(path, "w") as f:
            f.write('not json\n{"type": "assistant"}\n')
            f.write(json.dumps({"type": "result", "total_cost_usd": 1.5,
                                "result": "Did things.\nTitle: `Closed #1 · PR #2 for #3`"}) + "\n")
        self.assertEqual(bugflow.result("summary", path), "$1.50 Did things. Title: `Closed #1 · PR #2 for #3`")
        self.assertEqual(bugflow.result("title", path), "Closed #1 · PR #2 for #3")
        self.assertEqual(bugflow.result("status", path), "no result")  # a result without a subtype
        with open(path, "a") as f:
            f.write(json.dumps({"type": "result", "subtype": "error_max_budget_usd"}) + "\n")
        self.assertEqual(bugflow.result("status", path), "error_max_budget_usd")
        empty = os.path.join(tempfile.mkdtemp(), "none.jsonl")
        open(empty, "w").close()
        self.assertEqual(bugflow.result("summary", empty), "no result")
        self.assertEqual(bugflow.result("title", empty), "")


class CutShortTests(unittest.TestCase):
    """result cut-short, how and go-cost: what a session's turn left going in the background as it ended."""
    def stream(self, *events):
        path = os.path.join(tempfile.mkdtemp(), "run.jsonl")
        with open(path, "w") as f:
            for event in events:
                f.write((event if isinstance(event, str) else json.dumps(event)) + "\n")
        return path

    @staticmethod
    def started(task, kind="local_agent", what="Review the fix", **more):
        return {"type": "system", "subtype": "task_started", "task_id": task, "task_type": kind, "description": what,
                **more}

    @staticmethod
    def ended(task, status):
        return {"type": "system", "subtype": "task_notification", "task_id": task, "status": status}

    @staticmethod
    def said(text="Waiting for the review.", parent=None):
        return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [{"type": "text", "text": text}]}}

    @staticmethod
    def done(cost=1.0, subtype="success", index=None):
        event = {"type": "result", "subtype": subtype, "total_cost_usd": cost, "result": "done"}
        return event if index is None else {**event, "result_index": index}

    def test_a_reviewer_stopped_as_the_turn_ended(self):
        # As a fixer's run that was cut short: the reviewer started in the background, verify done, the turn ended
        # to wait, the reviewer read on a while and was stopped.
        path = self.stream(self.said("Reviewing."), self.started("a1", subagent_type="bugflow-reviewer"),
                           self.started("b1", "local_bash", "Run verify"), self.ended("b1", "completed"),
                           self.said(), self.said("Reading…", parent="toolu_1"), "not json",
                           self.ended("a1", "stopped"), self.done(6.09))
        self.assertEqual(bugflow.cut_short(path), [("the bugflow-reviewer subagent", "Review the fix")])
        self.assertEqual(bugflow.result("cut-short", path), "the bugflow-reviewer subagent (Review the fix)")
        # For the issue's comment, which may be public: what it was, not the description the model wrote.
        self.assertEqual(bugflow.result("how", path), "its session ended while the bugflow-reviewer subagent was "
                         "still going, which stopped it")
        self.assertEqual(bugflow.result("go-cost", path), "6.09")

    def test_tasks_that_ended_while_the_session_went_on_dont_count(self):
        # A build stopped at its time limit, then the session went on; one it stopped itself; one done; a reviewer
        # that reported. Then the session ended with nothing going.
        path = self.stream(self.started("b1", "local_bash", "Build"), self.ended("b1", "stopped"),
                           self.started("b2", "local_bash", "Tests"), self.ended("b2", "completed"),
                           self.started("a1"), self.ended("a1", "completed"), self.said("Done."), self.done())
        self.assertEqual(bugflow.cut_short(path), [])
        self.assertEqual(bugflow.result("how", path), "its session ended without finishing its job")

    def test_a_command_never_ended_and_two_at_once(self):
        path = self.stream(self.started("b1", "local_bash", "git push\nand more"), self.started("a1", what=""),
                           self.started("b2", "local_bash", "Build"), self.said(), self.done())
        self.assertEqual(bugflow.result("cut-short", path), "a background command (git push and more)\n"
                         "the general-purpose subagent (no description)\na background command (Build)")
        self.assertEqual(bugflow.how(path), "its session ended while a background command and the general-purpose "
                         "subagent were still going, which stopped them")

    def test_only_a_session_that_chose_to_end(self):
        # Out of budget: what it had going went with it, but a resume has nothing to spend.
        path = self.stream(self.started("a1"), self.said(), self.done(subtype="error_max_budget_usd"))
        self.assertEqual(bugflow.cut_short(path), [])
        self.assertEqual(bugflow.how(path), "out of budget")
        self.assertEqual(bugflow.how(self.stream(self.said())), "no result")  # killed before its result

    def test_the_last_go_of_a_resumed_session(self):
        # The first go was cut short; the resume did the review in the foreground and finished. Its cost: the
        # running total less the first go's.
        first = [self.started("a1"), self.said(), self.ended("a1", "stopped"), self.done(2.0)]
        path = self.stream(*first, self.said("Reviewing again."), self.said("Pushed."), self.done(2.75))
        self.assertEqual(bugflow.cut_short(path), [])
        self.assertEqual(bugflow.go_cost(path), 0.75)
        # Cut short again: the resume's own task, not the first go's.
        path = self.stream(*first, self.started("a2", what="Again"), self.said(), self.done(3.0))
        self.assertEqual(bugflow.cut_short(path), [("the general-purpose subagent", "Again")])
        self.assertEqual(bugflow.result("go-cost", self.stream("not json")), "0.00")

    def test_a_go_that_waited_for_its_reviewer(self):
        # The turn ended with the reviewer going; `claude -p` waited for it and gave the session another turn: a
        # result for each turn (result_index 0, then 1), the go's running total in each, the extra turn's events
        # between them or none. Not cut short, and one go: its cost is less the go before's.
        def waited(between):
            extra = [self.said("Pushed.")] if between else []
            return [self.started("a2"), self.said("Waiting for the review."), self.done(1.5, index=0),
                    self.ended("a2", "completed"), *extra, self.done(3.5, index=1)]
        for between in (True, False):
            go = waited(between)
            path = self.stream(self.started("a1"), self.said(), self.ended("a1", "completed"), self.done(1.0, index=0),
                               *go)
            self.assertEqual(bugflow.cut_short(path), [])
            self.assertEqual(bugflow.go_cost(path), 2.5)
            self.assertEqual(len(bugflow.last_go(bugflow.stream_events(path))), len(go))
        # Its reviewer started in the first turn, stopped once the wait ran out: cut short, in the same go.
        path = self.stream(self.done(1.0, index=0), self.started("a3", what="Long"), self.said("Waiting."),
                           self.done(2.0, index=0), self.said("Still waiting."), self.ended("a3", "stopped"),
                           self.done(4.0, index=1))
        self.assertEqual(bugflow.cut_short(path), [("the general-purpose subagent", "Long")])
        self.assertEqual(bugflow.go_cost(path), 3.0)
        # A log from before result_index: each result ends a go.
        path = self.stream(self.done(1.0), self.started("a4"), self.said(), self.done(4.0))
        self.assertEqual(bugflow.cut_short(path), [("the general-purpose subagent", "Review the fix")])
        self.assertEqual(bugflow.go_cost(path), 3.0)


class OptimizeTests(unittest.TestCase):
    """The optimizer's settings, when it's due, and its digest of the sessions."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        old = os.environ.get("BUGFLOW_HOME")
        os.environ["BUGFLOW_HOME"] = self.home
        self.addCleanup(lambda: os.environ.pop("BUGFLOW_HOME") if old is None else os.environ.update(BUGFLOW_HOME=old))
        self.cfg = bugflow.load(checkout())
        self.state = bugflow.state_dir(self.cfg)
        os.makedirs(os.path.join(self.state, "runs"))
        self.asked = []
        self.merged = []
        real = bugflow.gh
        bugflow.gh = lambda *args: self.asked.append(args) or self.merged
        self.addCleanup(setattr, bugflow, "gh", real)
        self.now = int(datetime(2026, 12, 5, 12, tzinfo=timezone.utc).timestamp())

    def merges(self, count, hours_ago=1):
        at = datetime.fromtimestamp(self.now - hours_ago * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.merged = [{"number": n, "mergedAt": at} for n in range(count)]

    def test_settings(self):
        self.assertEqual(self.cfg.optimize(), bugflow.OPTIMIZE)
        self.assertEqual(self.cfg.fixer("optimize")["budget_usd"], 15)
        cfg = bugflow.load(checkout(dict(VALUES, optimize={"min_fixes": 3, "model": "sonnet"})))
        self.assertEqual((cfg.optimize()["min_fixes"], cfg.optimize()["min_hours"]), (3, 24))
        self.assertEqual(cfg.fixer("optimize")["model"], "sonnet")
        self.assertIsNone(bugflow.load(checkout(dict(VALUES, optimize=False))).optimize())
        for broken in ("yes", True, {"min_fixes": -1}, {"min_hours": "a day"}, {"often": 1}, {"model": "a b"},
                       {"budget_usd": 0}, {"effort": "huge"}):
            with self.assertRaisesRegex(bugflow.ConfigError, "optimize"):
                bugflow.load(checkout(dict(VALUES, optimize=broken)))

    def test_first_go_looks_back_a_week(self):
        self.merges(10)
        self.assertEqual(bugflow.optimize_due(self.cfg, self.now), (self.now - 7 * 86400, 10))
        args = self.asked[0]
        self.assertEqual(args[args.index("--repo") + 1], "me/demo")
        self.assertIn("fixer", args)
        self.assertIn("merged:>=2026-11-28T12:00:00Z", args)

    def test_needs_the_fixes(self):
        self.merges(9)
        self.assertIsNone(bugflow.optimize_due(self.cfg, self.now))
        # Asked again only an hour on, not at every wake.
        self.merges(10)
        self.assertIsNone(bugflow.optimize_due(self.cfg, self.now + 600))
        self.assertEqual(len(self.asked), 1)
        self.assertIsNotNone(bugflow.optimize_due(self.cfg, self.now + 3600))

    def test_first_stretch_stays_put(self):
        # Nine in the first week, then one more a week on: due, counting all ten from the first check's anchor.
        self.merges(9)
        self.assertIsNone(bugflow.optimize_due(self.cfg, self.now))
        anchor = self.now - 7 * 86400
        self.assertEqual(bugflow.read_epoch(os.path.join(self.state, "optimize.since")), anchor)
        later = self.now + 7 * 86400
        self.merged = self.merged + [{"number": 99, "mergedAt": datetime.fromtimestamp(
            later - 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}]
        self.assertEqual(bugflow.optimize_due(self.cfg, later), (anchor, 10))
        self.assertIn("merged:>=2026-11-28T12:00:00Z", self.asked[-1])

    def test_needs_the_hours(self):
        bugflow.write_epoch(os.path.join(self.state, "optimize.last"), self.now - 23 * 3600)
        self.merges(30)
        self.assertIsNone(bugflow.optimize_due(self.cfg, self.now))
        self.assertEqual(self.asked, [])   # no GitHub call before the hours are up
        bugflow.write_epoch(os.path.join(self.state, "optimize.last"), self.now - 25 * 3600)
        self.assertEqual(bugflow.optimize_due(self.cfg, self.now), (self.now - 25 * 3600, 30))

    def test_counts_only_merges_since(self):
        bugflow.write_epoch(os.path.join(self.state, "optimize.last"), self.now - 25 * 3600)
        self.merges(10, hours_ago=26)   # what the search's day-wide match let through
        self.assertIsNone(bugflow.optimize_due(self.cfg, self.now))

    def test_off(self):
        self.merges(50)
        self.assertIsNone(bugflow.optimize_due(bugflow.load(checkout(dict(VALUES, optimize=False))), self.now))
        self.assertEqual(self.asked, [])

    def test_inputs(self):
        folder = tempfile.mkdtemp()
        review = comment("me", f"{bugflow.REVIEW_MARK}\n{bugflow.SUMMARY}\n**Verdict:** looks good", "2026-12-04T00:00:00Z")
        chat = comment("me", "Thanks!", "2026-12-04T00:00:00Z")
        answers = {"issue": [{"number": 3, "title": "Old idea", "state": "OPEN"}],
                   "pr": [{"number": 7, "title": "Fix it", "mergedAt": "2026-12-04T00:00:00Z",
                           "labels": [{"name": "fixer"}], "comments": [review, chat]}]}
        bugflow.gh = lambda *args: self.asked.append(args) or answers[args[0]]
        bugflow.optimize_inputs(self.cfg, folder, self.now - 86400)
        self.assertTrue(os.path.isdir(os.path.join(folder, "out")))
        with open(os.path.join(folder, "digest.md")) as f:
            self.assertIn("# Demo: the fixer's sessions since", f.read())
        for name in ("filed.json", "filed-bugflow.json"):
            with open(os.path.join(folder, name)) as f:
                self.assertEqual(json.load(f)[0]["title"], "Old idea")
        self.assertEqual([args[args.index("--repo") + 1] for args in self.asked if args[0] == "issue"],
                         ["me/demo", bugflow.BUGFLOW_REPO])
        with open(os.path.join(folder, "fixes.json")) as f:
            fix = json.load(f)[0]
        self.assertEqual((fix["number"], fix["labels"]), (7, ["fixer"]))
        self.assertEqual(len(fix["reviews"]), 1)   # the review summary, not the chat
        self.assertIn(bugflow.OPTIMIZE_LABEL, self.asked[0])

    def test_post(self):
        folder = tempfile.mkdtemp()
        out = os.path.join(folder, "out")
        os.makedirs(out)
        proposals = {
            "issue-1.md": "# Skip UI tests when only Kit/ changed\n\nWhat happens: 12 minutes a fix.",
            "issue-2.md": "Old idea\n\nSaid again.",
            "issue-3.md": "# Leaky\n\nUses gho_" + "a" * 36,
            "issue-4.md": "# Pathy\n\nSee /Users/someone/Library/Caches/x.",
            "issue-45.md": "# Mailer\n\nReported by sam.smith@example.com.",
            "issue-5.md": "# Second\n\n" + bugflow.OPTIMIZE_MARK + "\nBody.",
            "issue-6.md": "# Optimizer: Third\n\nBody.",
            "issue-7.md": "# Fourth\n\nBody.",
            "comment-3.md": "Worse now: 20 minutes.",
            "comment-9.md": "On a closed one.",
            "notes.txt": "scratch",
        }
        for name, text in proposals.items():
            with open(os.path.join(out, name), "w") as f:
                f.write(text)
        filed = [{"number": 3, "title": "Old idea", "state": "OPEN"},
                 {"number": 9, "title": "Gone", "state": "CLOSED", "closedAt": "2026-01-01T00:00:00Z"}]
        bugflow.gh = lambda *args: filed
        posted = []
        real = bugflow.subprocess.run

        def run(command, **kw):
            posted.append((command, kw.get("input")))
            return real(["echo", f"https://github.com/me/demo/issues/{40 + len(posted)}"], capture_output=True,
                        text=True)
        bugflow.subprocess.run = run
        self.addCleanup(setattr, bugflow.subprocess, "run", real)
        said = bugflow.optimize_post(self.cfg, folder, datetime(2026, 12, 5, tzinfo=timezone.utc))
        creates = [(c, body) for c, body in posted if c[1:3] == ["issue", "create"]]
        self.assertEqual([c[c.index("--title") + 1] for c, _ in creates],
                         ["Optimizer: Skip UI tests when only Kit/ changed", "Optimizer: Second", "Optimizer: Third"])
        for command, text in creates:
            self.assertEqual(command[command.index("--label") + 1], "bugflow-optimize")
            self.assertEqual(command.count("--label"), 1)
            self.assertEqual(command[command.index("--repo") + 1], "me/demo")
            self.assertTrue(text.startswith(bugflow.OPTIMIZE_MARK + "\n"))
            self.assertEqual(text.count(bugflow.OPTIMIZE_MARK), 1)
        comments = [(c, body) for c, body in posted if c[1:3] == ["issue", "comment"]]
        self.assertEqual([c[3] for c, _ in comments], ["3"])
        self.assertEqual(comments[0][1], bugflow.OPTIMIZE_MARK + "\nWorse now: 20 minutes.")
        text = "\n".join(said)
        self.assertIn("issue-2.md: not posted, an issue with that title is open", text)
        self.assertIn("issue-3.md: not posted, it looks like it holds a token or key", text)
        self.assertIn("issue-4.md: not posted, it names a path on this Mac", text)
        self.assertIn("issue-45.md: not posted, it holds an email address", text)
        self.assertIn("issue-7.md: not posted, over the 3 new issues a go", text)
        self.assertIn("comment-9.md: not posted, me/demo#9 isn't an open bugflow-optimize issue", text)
        self.assertIn("notes.txt: not a proposal", text)
        self.assertIn("opened https://github.com/me/demo/issues/", text)

    def test_post_to_bugflow(self):
        # What only bugflow can change goes to bugflow's repo, with its own list and count, and never names this one.
        self.addCleanup(setattr, bugflow, "BUGFLOW_REPO", bugflow.BUGFLOW_REPO)
        bugflow.BUGFLOW_REPO = "me/bugflow"
        folder = tempfile.mkdtemp()
        out = os.path.join(folder, "out")
        os.makedirs(out)
        proposals = {
            "issue-1.md": "# Note the test target in CLAUDE.md\n\nBody.",
            "bugflow-issue-1.md": "# Cache the fixer's build between sessions\n\nEvery fix rebuilds.",
            "bugflow-issue-2.md": "# Demo's builds are slow\n\nBody.",
            "bugflow-issue-3.md": "# Faster checks\n\nSeen in me/demo-bugs#4.",
            "bugflow-issue-4.md": "# Skip the risk check for docs\n\nThe demo-bugs triage too.",
            "bugflow-issue-5.md": "# Old bugflow idea\n\nAgain.",
            "bugflow-issue-6.md": "# Cite fewer files\n\nAs in #12 and PR #13.",
            "bugflow-comment-8.md": "Seen again: 4 more sessions.",
            "bugflow-comment-3.md": "Not an open one there.",
        }
        for name, text in proposals.items():
            with open(os.path.join(out, name), "w") as f:
                f.write(text)
        lists = {"me/demo": [{"number": 3, "title": "Ours", "state": "OPEN"}],
                 "me/bugflow": [{"number": 8, "title": "Optimizer: Old bugflow idea", "state": "OPEN"}]}
        bugflow.gh = lambda *args: lists[args[args.index("--repo") + 1]]
        posted = []
        real = bugflow.subprocess.run

        def run(command, **kw):
            posted.append(command)
            return real(["echo", "https://github.com/x/y/issues/1"], capture_output=True, text=True)
        bugflow.subprocess.run = run
        self.addCleanup(setattr, bugflow.subprocess, "run", real)
        said = "\n".join(bugflow.optimize_post(self.cfg, folder))
        creates = {c[c.index("--title") + 1]: c[c.index("--repo") + 1] for c in posted if c[1:3] == ["issue", "create"]}
        self.assertEqual(creates, {"Optimizer: Note the test target in CLAUDE.md": "me/demo",
                                   "Optimizer: Cache the fixer's build between sessions": "me/bugflow"})
        labels = [c[c.index("--repo") + 1] for c in posted if c[1:3] == ["label", "create"]]
        self.assertEqual(sorted(labels), ["me/bugflow", "me/demo"])
        comments = [(c[3], c[c.index("--repo") + 1]) for c in posted if c[1:3] == ["issue", "comment"]]
        self.assertEqual(comments, [("8", "me/bugflow")])
        self.assertIn("bugflow-issue-2.md: not posted, it names demo, and it's for me/bugflow", said)
        self.assertIn("bugflow-issue-3.md: not posted, it names me/demo-bugs", said)
        self.assertIn("bugflow-issue-4.md: not posted, it names demo-bugs", said)
        self.assertIn("bugflow-issue-5.md: not posted, an issue with that title is open", said)
        self.assertIn("bugflow-issue-6.md: not posted, it has a #N, which in me/bugflow would link to its own", said)
        self.assertIn("bugflow-comment-3.md: not posted, me/bugflow#3 isn't an open bugflow-optimize issue", said)
        # The code repo's own may cite its numbers.
        self.assertIsNone(bugflow.proposal_problem("Faster checks", "As in #12.", ()))

    def test_post_labels_code_repo_reports(self):
        # A new issue in the code repo is a bug report there too, so triage plans it: code_issues' label, or
        # bug_label when the reports are the code repo's own issues. None where the code repo's issues aren't reports
        # or every one is. In bugflow's repo, bugflow's own, from its main's bugflow.json: never the app's.
        self.assertEqual(bugflow.code_report_label(self.cfg), "bugflow-optimize")  # code_issues' default
        self.assertIsNone(bugflow.code_report_label(bugflow.load(checkout(dict(VALUES, code_issues=False)))))
        both = bugflow.load(checkout(dict(VALUES, code_issues={"label": "audit"})))
        self.assertEqual(bugflow.code_report_label(both), "audit")
        self.assertEqual(bugflow.code_report_label(bugflow.load(checkout(dict(VALUES, public=False, code_issues={})))),
                         "")
        same = bugflow.load(checkout(dict(VALUES, bugs_repo=None, bug_label="bug")))
        self.assertEqual(bugflow.code_report_label(same), "bug")
        self.assertEqual(bugflow.code_report_label(bugflow.load(checkout(dict(VALUES, bugs_repo=None)))), "")
        self.addCleanup(setattr, bugflow, "BUGFLOW_REPO", bugflow.BUGFLOW_REPO)
        bugflow.BUGFLOW_REPO = "me/bugflow"
        folder = tempfile.mkdtemp()
        out = os.path.join(folder, "out")
        os.makedirs(out)
        for name, title in [("issue-1.md", "Ours"), ("bugflow-issue-1.md", "Theirs"), ("comment-3.md", "")]:
            with open(os.path.join(out, name), "w") as f:
                f.write(f"# {title}\n\nBody." if title else "Again.")
        theirs = {"app": "bugflow", "code_repo": "me/bugflow", "owner": "me", "bug_label": "bug"}
        reads = []

        def gh(*args):
            if args[0] == "api":
                reads.append(args[1])
                return {"content": base64.b64encode(json.dumps(theirs).encode()).decode()}
            return [{"number": 3, "title": "Older", "state": "OPEN"}]
        bugflow.gh = gh
        posted = []
        real = bugflow.subprocess.run

        def run(command, **kw):
            posted.append(command)
            return real(["echo", "https://github.com/x/y/issues/1"], capture_output=True, text=True)
        bugflow.subprocess.run = run
        self.addCleanup(setattr, bugflow.subprocess, "run", real)
        bugflow.optimize_post(both, folder)
        labels = {c[c.index("--title") + 1]: [c[i + 1] for i, a in enumerate(c) if a == "--label"]
                  for c in posted if c[1:3] == ["issue", "create"]}
        self.assertEqual(labels, {"Optimizer: Ours": ["bugflow-optimize", "audit"],
                                  "Optimizer: Theirs": ["bugflow-optimize", "bug"]})
        self.assertEqual(reads, ["repos/me/bugflow/contents/.github/bugflow.json?ref=main"])
        comments = [c for c in posted if c[1:3] == ["issue", "comment"]]
        self.assertEqual(len(comments), 1)
        self.assertNotIn("--label", comments[0])
        # code_issues' default: its label is bugflow-optimize itself, put on once.
        posted.clear()
        folder = tempfile.mkdtemp()
        os.makedirs(os.path.join(folder, "out"))
        with open(os.path.join(folder, "out", "issue-1.md"), "w") as f:
            f.write("# Default\n\nBody.")
        bugflow.optimize_post(self.cfg, folder)
        self.assertEqual([[c[i + 1] for i, a in enumerate(c) if a == "--label"] for c in posted
                          if c[1:3] == ["issue", "create"]], [["bugflow-optimize"]])
        # bugflow's config unread: filed with bugflow-optimize alone, and said, rather than lost; read once a run.
        folder = tempfile.mkdtemp()
        os.makedirs(os.path.join(folder, "out"))
        for n in (1, 2):
            with open(os.path.join(folder, "out", f"bugflow-issue-{n}.md"), "w") as f:
                f.write(f"# Theirs {n}\n\nBody.")
        posted.clear()

        def gh(*args):
            if args[0] == "api":
                reads.append(args[1])
                raise RuntimeError("gh api: HTTP 404: Not Found")
            return []
        bugflow.gh = gh
        reads.clear()
        said = "\n".join(bugflow.optimize_post(both, folder))
        self.assertEqual(len(reads), 1)
        self.assertEqual([c.count("--label") for c in posted if c[1:3] == ["issue", "create"]], [1, 1])
        self.assertIn("couldn't read me/bugflow's .github/bugflow.json (gh api: HTTP 404: Not Found)", said)
        # The code repo's pass (BUGFLOW_SOURCE=code) reads bugflow's label all the same.
        theirs = {"app": "bugflow", "code_repo": "me/bugflow", "owner": "me", "bug_label": "bug"}
        bugflow.gh = lambda *args: {"content": base64.b64encode(json.dumps(theirs).encode()).decode()}
        with mock.patch.dict(os.environ, {"BUGFLOW_SOURCE": "code"}):
            self.assertEqual(bugflow.bugflow_report_label("me/bugflow"), ("bug", None))
        # A config that's JSON but not what Config expects (a key of the wrong type): the same, not a stop.
        theirs = {"app": "bugflow", "code_repo": "me/bugflow", "owner": "me", "code_issues": "audit"}
        bugflow.gh = lambda *args: ({"content": base64.b64encode(json.dumps(theirs).encode()).decode()}
                                    if args[0] == "api" else [])
        self.assertEqual(bugflow.bugflow_report_label("me/bugflow"),
                         (None, "'str' object has no attribute 'get'"))
        # Nothing to post there (a title already open): no read, and no warning about issues not filed.
        folder = tempfile.mkdtemp()
        os.makedirs(os.path.join(folder, "out"))
        with open(os.path.join(folder, "out", "bugflow-issue-1.md"), "w") as f:
            f.write("# Older\n\nBody.")
        reads.clear()
        bugflow.gh = lambda *args: (reads.append(args) or {}) if args[0] == "api" else \
            [{"number": 3, "title": "Older", "state": "OPEN"}]
        said = "\n".join(bugflow.optimize_post(both, folder))
        self.assertEqual(reads, [])
        self.assertNotIn("couldn't read", said)
        self.assertIn("bugflow-issue-1.md: not posted, an issue with that title is open", said)
        bugflow.gh = lambda *args: [{"number": 3, "title": "Older", "state": "OPEN"}]
        # A report label the repo hasn't: filed again without it, and said, rather than lost.
        folder = tempfile.mkdtemp()
        os.makedirs(os.path.join(folder, "out"))
        with open(os.path.join(folder, "out", "issue-1.md"), "w") as f:
            f.write("# Ours again\n\nBody.")
        posted.clear()

        def run(command, **kw):
            posted.append(command)
            if "audit" in command:
                return real(["sh", "-c", "echo \"could not add label: 'audit' not found\" >&2; exit 1"],
                            capture_output=True, text=True)
            return real(["echo", "https://github.com/me/demo/issues/2"], capture_output=True, text=True)
        bugflow.subprocess.run = run
        said = "\n".join(bugflow.optimize_post(both, folder))
        creates = [c for c in posted if c[1:3] == ["issue", "create"]]
        self.assertEqual([c.count("--label") for c in creates], [2, 1])
        self.assertIn("issue-1.md: filed without audit (could not add label: 'audit' not found)", said)
        self.assertIn("opened https://github.com/me/demo/issues/2: Optimizer: Ours again", said)
        self.assertNotIn("couldn't post", said)
        # Any other failure isn't retried: GitHub may have made the issue anyway, and a second would be a duplicate.
        posted.clear()

        def run(command, **kw):
            posted.append(command)
            return real(["sh", "-c", "echo 'HTTP 502: Bad Gateway' >&2; exit 1"], capture_output=True, text=True)
        bugflow.subprocess.run = run
        said = "\n".join(bugflow.optimize_post(both, folder))
        self.assertEqual(len([c for c in posted if c[1:3] == ["issue", "create"]]), 1)
        self.assertIn("issue-1.md: couldn't post: HTTP 502: Bad Gateway", said)

    def test_private_names_skip_generic_words(self):
        # A repo or app called by an ordinary word would refuse nearly every proposal: those words are left, but
        # the repos in full aren't.
        cfg = bugflow.load(checkout(dict(VALUES, app="Support", code_repo="me/app", bugs_repo="me/bugs")))
        self.assertEqual(bugflow.private_names(cfg), ["me/bugs", "me/app"])

    def test_post_from_bugflow_itself(self):
        # bugflow's own optimizer: both kinds go to the one repo, which it may name.
        cfg = bugflow.load(checkout(dict(VALUES, app="bugflow", code_repo=bugflow.BUGFLOW_REPO, bugs_repo=None)))
        self.assertEqual({repo for _, repo, _ in bugflow.optimize_targets(cfg)}, {bugflow.BUGFLOW_REPO})
        self.assertIsNone(bugflow.proposal_problem("bugflow's verify", "In bugflow's runner.", ()))
        # One repo, one count and one set of titles, whichever prefix a proposal has.
        folder = tempfile.mkdtemp()
        out = os.path.join(folder, "out")
        os.makedirs(out)
        for name, title in [("issue-1.md", "One"), ("bugflow-issue-1.md", "One"), ("issue-2.md", "Two"),
                            ("bugflow-issue-2.md", "Three"), ("bugflow-issue-3.md", "Four")]:
            with open(os.path.join(out, name), "w") as f:
                f.write(f"# {title}\n\nBody, as in #12.")
        bugflow.gh = lambda *args: []
        posted = []
        real = bugflow.subprocess.run

        def run(command, **kw):
            posted.append(command)
            return real(["echo", "https://github.com/x/y/issues/1"], capture_output=True, text=True)
        bugflow.subprocess.run = run
        self.addCleanup(setattr, bugflow.subprocess, "run", real)
        said = "\n".join(bugflow.optimize_post(cfg, folder))
        creates = [c[c.index("--title") + 1] for c in posted if c[1:3] == ["issue", "create"]]
        self.assertEqual(creates, ["Optimizer: One", "Optimizer: Three", "Optimizer: Four"])   # in the files' order: bugflow-issue-* first
        self.assertIn("\nissue-1.md: not posted, an issue with that title is open", said)
        self.assertIn(f"\nissue-2.md: not posted, over the 3 new issues a go in {bugflow.BUGFLOW_REPO}", said)

    def test_digest(self):
        worktree = os.path.join(self.cfg.checkout, bugflow.WORKTREE)
        with open(os.path.join(self.state, "runs.log"), "w") as f:
            f.write("2026-11-01 10:00:00 start old1 (large: opus, high): #1: approved\n"
                    "2026-11-01 10:30:00 end   old1 (exit 0): $9.00 Long ago.\n"
                    "2026-12-04 10:00:00 start abc (large: opus, high): #7: approved\n"
                    "2026-12-04 10:20:00 end   abc (exit 0): $2.00 First go.\n"
                    "2026-12-04 10:25:00 start abc (large: opus, high): #7: review of PR #9 has findings (round 1)\n"
                    "2026-12-04 10:35:00 end   abc (exit 0): $3.50 Addressed.\n"
                    "2026-12-04 11:00:00 start def (housekeeping: sonnet, low): #7: PR #9 is merged\n"
                    "2026-12-04 11:01:00 end   def (exit 0): $0.20 Closed #7.\n"
                    # An hour on the clock, 40 minutes of it with the Mac asleep.
                    "2026-12-04 12:00:00 start ghi (small: sonnet, medium; asleep 1000): #8: approved\n"
                    "2026-12-04 13:00:00 end   ghi (exit 0; asleep 3400): $0.50 Opened PR #10.\n"
                    # A reboot in between (the figure went down): the clock's time stands.
                    "2026-12-04 14:00:00 start jkl (optimize: opus, high; asleep 5000): weekly\n"
                    "2026-12-04 14:10:00 end   jkl (exit 1; asleep 20): $0.10 Stopped.\n")
        with open(os.path.join(self.state, "check.log"), "w") as f:
            f.write("2026-11-01 10:00:00 an old warning\n2026-12-04 10:40:00 #8: the fix run stopped\n")

        def use(n, command, at):
            return {"type": "assistant", "timestamp": at, "message": {"id": f"m{n}", "content": [
                {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": command}}]}}

        def done(n, at, error=None):
            return {"type": "user", "timestamp": at, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"t{n}", "is_error": bool(error), "content": error or "ok"}]}}

        build = f"cd {worktree} && make build"
        events = [use(1, build, "2026-12-04T10:01:00Z"), done(1, "2026-12-04T10:05:00Z"),
                  # In fixer slot 3's worktree: shown as any slot's is.
                  use(2, f"cd {worktree}-3 && make test", "2026-12-04T10:06:00Z"),
                  done(2, "2026-12-04T10:06:05Z", "Exit code 1\nboom"),
                  use(3, build, "2026-12-04T10:07:00Z"), done(3, "2026-12-04T10:08:00Z"),
                  use(4, build, "2026-12-04T10:09:00Z"), done(4, "2026-12-04T10:10:00Z"),
                  {"type": "result", "subtype": "success", "total_cost_usd": 2.0, "num_turns": 9, "result": "x"},
                  {"type": "result", "subtype": "error_max_budget_usd", "total_cost_usd": 3.5, "num_turns": 3,
                   "result": "Ran out.", "modelUsage": {"claude-opus-5-5": {
                       "outputTokens": 27000, "cacheReadInputTokens": 4900000, "costUSD": 3.5}},
                   "permission_denials": [{"tool_name": "Write"}]}]
        with open(os.path.join(self.state, "runs", "20261204-100000-abc.jsonl"), "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events))
        text = bugflow.digest(self.cfg, int(datetime(2026, 12, 1).timestamp()))
        self.assertNotIn("Long ago", text)
        self.assertNotIn("an old warning", text)
        self.assertIn("| large | 1 | $3.50 | 30 |", text)
        self.assertIn("| housekeeping | 1 | $0.20 | 1 |", text)
        self.assertIn("| small | 1 | $0.50 | 20 |", text)
        # Its minutes without the sleep, and the sleep beside them.
        self.assertIn("## 2026-12-04 12:00 · small: sonnet, medium · $0.50 · 20 min · 40 min asleep · 1 go", text)
        # No sleep to show: none counted (no figures), or a reboot's.
        self.assertIn("## 2026-12-04 14:00 · optimize: opus, high · $0.10 · 10 min · 1 go", text)
        self.assertIn("- said at the end: Opened PR #10.", text)
        self.assertIn("| optimize | 1 | $0.10 | 10 |", text)
        self.assertIn("## 2026-12-04 10:00 · large: opus, high · $3.50 · 30 min · 2 goes", text)
        self.assertIn("- job: #7: approved; #7: review of PR #9 has findings (round 1)", text)
        self.assertIn("- ended: success, error_max_budget_usd; turns 12; permission denials: {'Write': 1}", text)
        self.assertIn("4.9M cache read", text)
        self.assertIn("27k out", text)
        self.assertIn("- slowest: 240s Bash `cd <worktree> && make build`; 60s Bash", text)
        self.assertIn("- failed calls (1): Bash `cd <worktree> && make test` → Exit code 1", text)
        self.assertIn("- repeated: 3× `cd <worktree> && make build`", text)
        self.assertIn("- said at the end: Ran out.", text)
        self.assertIn("#8: the fix run stopped", text)
        self.assertNotIn(self.cfg.checkout, text)
        # A session with no stream still counts, from runs.log.
        self.assertIn("- said at the end: Closed #7.", text)


class SweepBranchesTests(unittest.TestCase):
    """sweep_branches: a local fix branch (claude/<issue_prefix>-*, and its -screenshots branch) goes when it's the
    head of a merged or closed PR and of no open one, no worktree has it out, and every commit on it is on a remote;
    every other branch stays. GitHub is asked only about those the local checks leave."""

    def setUp(self):
        from test_apps import demo   # its repo, made once a run: a copy of it, not a git init of our own
        repo = demo()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in ("me", "demo"):
            shutil.copytree(os.path.join(repo["dir"], name), os.path.join(self.tmp, name), symlinks=True)
        self.co = os.path.join(self.tmp, "demo")
        self.git("remote", "set-url", "origin", os.path.join(self.tmp, "me", "demo.git"))
        self.cfg = bugflow.Config(self.co, dict(VALUES), NOTES, source="bugs")
        self.prs = {}   # head branch: the states of its PRs
        self.asked = []
        self.real_gh = bugflow.gh
        bugflow.gh = self.fake_gh
        self.addCleanup(setattr, bugflow, "gh", self.real_gh)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.co, *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def fake_gh(self, *args):
        self.assertEqual(args[0], "api")
        path, query = args[1].split("?")
        self.assertEqual(path, "repos/me/demo/pulls")
        params = urllib.parse.parse_qs(query)
        self.assertEqual(params["state"], ["all"])
        owner, branch = params["head"][0].split(":", 1)
        self.assertEqual(owner, "me")
        self.asked.append(branch)
        return [{"state": "closed" if state != "OPEN" else "open",
                 "merged_at": "2026-12-20T10:00:00Z" if state == "MERGED" else None}
                for state in self.prs.get(branch, ())]

    def branches(self):
        return set(self.git("for-each-ref", "--format=%(refname:short)", "refs/heads/").split())

    def test_finds_only_what_merged_or_closed_prs_left(self):
        on_github = self.git("rev-parse", "origin/main")
        self.prs = {"claude/bug-1-merged": {"MERGED"}, "claude/bug-2-open": {"OPEN"}, "claude/bug-3-out": {"MERGED"},
                    "claude/bug-4-local": {"MERGED"}, "claude/bug-6-both": {"CLOSED", "OPEN"},
                    "claude/bug-7-closed": {"CLOSED"}, "claude/issue-8-other": {"MERGED"},
                    "other-9": {"MERGED"}, "claude/bug-10-no-screenshots": {"MERGED"}}
        for branch in self.prs:
            self.git("branch", branch, on_github)
        self.git("branch", "claude/bug-5-none", on_github)
        self.git("branch", "claude/bug-1-merged-screenshots", "origin/feature")
        self.git("branch", "claude/bug-2-open-screenshots", "origin/feature")
        # Out in a worktree (the fixer's, still on it after its session).
        self.git("worktree", "add", "-q", os.path.join(self.tmp, "fixer"), "claude/bug-3-out")
        # A commit that's only here.
        only_here = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "only here")
        self.git("branch", "-f", "claude/bug-4-local", only_here)
        before = self.branches()

        found = bugflow.sweep_branches(self.cfg)

        # A fix branch whose slug ends in -screenshots, with no fix branch it's the screenshots of: by its own PRs.
        self.assertEqual(sorted(found), ["claude/bug-1-merged", "claude/bug-1-merged-screenshots",
                                         "claude/bug-10-no-screenshots", "claude/bug-7-closed"])
        self.assertEqual(self.branches(), before, "finding them deletes none")
        # GitHub asked once a fix branch (its screenshots branch's too), and not about a branch out in a worktree, one
        # with commits only here, or another source's.
        self.assertEqual(sorted(self.asked), ["claude/bug-1-merged", "claude/bug-10-no", "claude/bug-10-no-screenshots",
                                              "claude/bug-2-open", "claude/bug-5-none", "claude/bug-6-both",
                                              "claude/bug-7-closed"])

        self.asked = []
        self.assertEqual(bugflow.sweep_delete(self.cfg, found), found)
        self.assertEqual(self.branches(), before - set(found))
        self.assertEqual(self.asked, [], "deleting asks GitHub nothing")

    def test_delete_checks_each_branch_again(self):
        on_github = self.git("rev-parse", "origin/main")
        for branch in ("claude/bug-1-a", "claude/bug-2-b", "claude/bug-3-c", "claude/bug-4-d"):
            self.git("branch", branch, on_github)
        self.prs = {branch: {"MERGED"} for branch in ("claude/bug-1-a", "claude/bug-2-b", "claude/bug-3-c")}
        found = bugflow.sweep_branches(self.cfg)
        self.assertEqual(found, ["claude/bug-1-a", "claude/bug-2-b", "claude/bug-3-c"])
        # Meanwhile, outside the lock: one taken out in a worktree, one given a commit that's only here.
        self.git("worktree", "add", "-q", os.path.join(self.tmp, "fixer"), "claude/bug-2-b")
        self.git("branch", "-f", "claude/bug-3-c",
                 self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "only here"))
        # And one it wasn't given, another source's, or one not here at all: none of them deleted.
        self.assertEqual(bugflow.sweep_delete(self.cfg, found + ["main", "claude/bug-9-gone"]), ["claude/bug-1-a"])
        self.assertLessEqual({"main", "claude/bug-2-b", "claude/bug-3-c", "claude/bug-4-d"}, self.branches())
        self.assertNotIn("claude/bug-1-a", self.branches())

    def test_code_source_sweeps_its_own_branches(self):
        on_github = self.git("rev-parse", "origin/main")
        self.prs = {"claude/bug-1-x": {"MERGED"}, "claude/issue-1-x": {"MERGED"}}
        for branch in self.prs:
            self.git("branch", branch, on_github)
        values = dict(VALUES, code_issues={"label": "bug"})
        cfg = bugflow.Config(self.co, values, NOTES, source="code")
        self.assertEqual(bugflow.sweep_branches(cfg), ["claude/issue-1-x"])
        self.assertEqual(bugflow.sweep_delete(cfg, ["claude/bug-1-x", "claude/issue-1-x"]), ["claude/issue-1-x"])
        self.assertIn("claude/bug-1-x", self.branches())

    def test_a_read_that_fails_finds_none(self):
        on_github = self.git("rev-parse", "origin/main")
        for branch in ("claude/bug-1-a", "claude/bug-2-b"):
            self.git("branch", branch, on_github)
        self.prs = {"claude/bug-1-a": {"MERGED"}}

        def failing(*args):
            if "bug-2-b" in args[1]:
                raise RuntimeError("gh api: HTTP 502")
            return self.fake_gh(*args)
        bugflow.gh = failing
        with self.assertRaises(RuntimeError):
            bugflow.sweep_branches(self.cfg)
        self.assertLessEqual({"claude/bug-1-a", "claude/bug-2-b"}, self.branches())

    def test_no_fix_branches_asks_nothing(self):
        self.assertEqual(bugflow.sweep_branches(self.cfg), [])
        self.assertEqual(self.asked, [])

    def test_command_finds_then_deletes(self):
        self.git("branch", "claude/bug-1-merged", "origin/main")
        self.prs = {"claude/bug-1-merged": {"MERGED"}}

        def command(*args):
            out = io.StringIO()
            # VALUES has two sources (the optimizer's issues): bin/bugflow's pass says which.
            with mock.patch.object(bugflow, "load", return_value=self.cfg), contextlib.redirect_stdout(out), \
                    mock.patch.dict(os.environ, {"BUGFLOW_SOURCE": "bugs"}):
                self.assertEqual(bugflow.main(["bugflow.py", "sweep-branches", self.co, *args]), 0)
            return out.getvalue()
        self.assertEqual(command(), "claude/bug-1-merged\n")
        self.assertIn("claude/bug-1-merged", self.branches())
        self.assertEqual(command("claude/bug-1-merged"), "claude/bug-1-merged\n")
        self.assertNotIn("claude/bug-1-merged", self.branches())


class ProjectStatsTests(unittest.TestCase):
    NOW = datetime(2026, 2, 1, 12, tzinfo=timezone.utc)

    def setUp(self):
        self.cache = os.path.join(tempfile.mkdtemp(), "stats.cache")
        self.asked, self.lists = [], {}

    def stats(self, now=NOW, values=VALUES, gh=None):
        def answer(*args):
            self.asked.append(args[1])
            self.assertIn("--paginate", args)
            return [self.lists.get(args[1].split("?")[0], [])]
        with mock.patch.object(bugflow, "gh", gh or answer):
            return bugflow.project_stats(bugflow.load(checkout(values), source="bugs"), self.cache, now)

    @staticmethod
    def item(number, at, labels=(), pr=False):
        return dict({"number": number, "created_at": at, "labels": [{"name": n} for n in labels]},
                    **({"pull_request": {}} if pr else {}))

    @staticmethod
    def said(number, step, cost, run, secs=None, login="github-actions[bot]", at="2026-01-20T00:00:00Z"):
        text = f"Done.\n<!-- bugflow-cost: {step} {cost} run={run} -->"
        if secs:
            text += f"\n<!-- bugflow-time: {step} {secs} run={run} -->"
        return {"user": {"login": login}, "body": text, "created_at": at,
                "issue_url": f"https://api.github.com/repos/me/x/issues/{number}"}

    def test_both_repos_and_the_cache(self):
        self.lists = {
            "repos/me/demo/issues": [self.item(1, "2026-01-10T00:00:00Z"), self.item(2, "2026-01-11T00:00:00Z", pr=True),
                                     self.item(3, "2025-06-01T00:00:00Z", pr=True)],   # updated lately, opened long ago
            "repos/me/demo-bugs/issues": [self.item(1, "2026-01-12T00:00:00Z")],
            "repos/me/demo/issues/comments": [self.said(2, "review", 1.5, "7-1", secs=60),
                                              self.said(2, "review", 9, "8-1", login="stranger")],
            "repos/me/demo-bugs/issues/comments": [self.said(1, "triage", 0.5, "9-1")]}
        first = self.stats()
        self.assertEqual(first["issues"], ["2026-01-10T00:00:00Z", "2026-01-12T00:00:00Z"])
        self.assertEqual(first["prs"], ["2026-01-11T00:00:00Z"])
        self.assertEqual(sorted((r["cost"], r["secs"]) for r in first["runs"]), [(0.5, 0), (1.5, 60)])
        self.assertEqual(len(self.asked), 4)
        self.assertTrue(all("since=2026-01-01T12:00:00Z" in path for path in self.asked))

        # Kept: nothing is asked for again for ten minutes.
        self.asked.clear()
        self.assertEqual(self.stats(self.NOW + timedelta(minutes=9)), first)
        self.assertEqual(self.asked, [])

        # Then only what was updated since, added to what's kept; a run read twice counts once.
        self.lists = {"repos/me/demo/issues": [self.item(4, "2026-02-01T12:05:00Z", pr=True)],
                      "repos/me/demo/issues/comments": [self.said(2, "review", 1.5, "7-1", secs=60)]}
        later = self.stats(self.NOW + timedelta(minutes=11))
        self.assertTrue(all("since=2026-02-01T11:55:00Z" in path for path in self.asked))
        self.assertEqual(later["prs"], ["2026-01-11T00:00:00Z", "2026-02-01T12:05:00Z"])
        self.assertEqual(later["issues"], first["issues"])
        self.assertEqual(len(later["runs"]), 2)

        # GitHub can't be read: what's kept. And what's older than the window goes.
        def failing(*args):
            raise RuntimeError("down")
        self.assertEqual(self.stats(self.NOW + timedelta(hours=1), gh=failing), later)
        self.lists = {}
        self.assertEqual(self.stats(self.NOW + timedelta(days=40)), {"issues": [], "prs": [], "runs": []})

    def test_nothing_kept_and_no_github(self):
        def failing(*args):
            raise RuntimeError("down")
        self.assertIsNone(self.stats(gh=failing))

    def test_a_shared_bug_repository_counts_only_its_label(self):
        self.lists = {
            "repos/me/demo-bugs/issues": [self.item(1, "2026-01-12T00:00:00Z", ["demo"]),
                                          self.item(2, "2026-01-13T00:00:00Z", ["other"])],
            "repos/me/demo-bugs/issues/comments": [self.said(1, "triage", 0.5, "1-1"), self.said(2, "triage", 4, "2-1")]}
        found = self.stats(values=dict(VALUES, bug_label="demo"))
        self.assertEqual(found["issues"], ["2026-01-12T00:00:00Z"])
        self.assertEqual([run["cost"] for run in found["runs"]], [0.5])

    def test_one_repo_is_read_once(self):
        self.lists = {"repos/me/demo/issues": [self.item(1, "2026-01-12T00:00:00Z")]}
        found = self.stats(values={k: v for k, v in VALUES.items() if k != "bugs_repo"})
        self.assertEqual((len(self.asked), len(found["issues"])), (2, 1))


if __name__ == "__main__":
    unittest.main()
