"""Tests for .github/changelog.py: python3 -m unittest discover runner."""
import os
import subprocess
import sys
import tempfile
import unittest

# The script lives in .github/ (its docstring says why), beside nothing else importable.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, ".github"))
import changelog  # noqa: E402

HEAD = (
    "# Changelog\n\n## Unreleased\n\n<!-- Add entries as files in changelog/unreleased/.\n-->\n\n"
    "Old entry.\n\n## 0.1.0\n\nFirst.\n"
)


def git(repo, *args, env=None):
    subprocess.run(["git", "-C", repo] + list(args), check=True, capture_output=True, env=env)


def dated(when):
    """An environment that dates a commit `when` seconds into the test's timeline."""
    date = "@%d +0000" % (1700000000 + when)
    return dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)


class InsertTest(unittest.TestCase):
    def test_after_the_opening_comment(self):
        out = changelog.insert(HEAD, ["**New.** Two\nlines.", "Older new."])
        self.assertEqual(
            out,
            "# Changelog\n\n## Unreleased\n\n<!-- Add entries as files in changelog/unreleased/.\n-->\n\n"
            "**New.** Two\nlines.\n\nOlder new.\n\nOld entry.\n\n## 0.1.0\n\nFirst.\n",
        )

    def test_without_a_comment(self):
        out = changelog.insert("## Unreleased\n\nOld.\n", ["New."])
        self.assertEqual(out, "## Unreleased\n\nNew.\n\nOld.\n")

    def test_empty_section(self):
        out = changelog.insert("## Unreleased\n\n## 0.1.0\n", ["New."])
        self.assertEqual(out, "## Unreleased\n\nNew.\n\n## 0.1.0\n")

    def test_unclosed_comment(self):
        # Not at the end of the file: nothing goes in.
        with self.assertRaises(SystemExit):
            changelog.insert("## Unreleased\n\n<!-- never closed\n\nOld.\n", ["New."])

    def test_no_heading(self):
        with self.assertRaises(SystemExit):
            changelog.insert("# Changelog\n", ["New."])


class FoldTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        self.write("CHANGELOG.md", HEAD)
        self.write("changelog/unreleased/README.md", "How to add one.\n")
        self.write(".gitignore", "")
        self.commit("start", 1000)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full) or self.repo, exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    def read(self, path):
        with open(os.path.join(self.repo, path)) as f:
            return f.read()

    def commit(self, message, when):
        env = dated(when)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message, env=env)

    def branch(self, name, path, text, when):
        git(self.repo, "checkout", "-q", "-b", name, "main")
        self.write(path, text)
        self.commit(name, when)
        git(self.repo, "checkout", "-q", "main")

    def merge(self, name, when):
        env = dated(when)
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge " + name, name, env=env)

    def test_nothing_to_fold(self):
        self.assertEqual(changelog.fold(self.repo), [])
        self.assertEqual(self.read("CHANGELOG.md"), HEAD)

    def test_newest_merge_first_and_readme_stays(self):
        # b was written first but merged last: it goes on top.
        self.branch("b", "changelog/unreleased/b.md", "**B.** Merged last.\n", 2000)
        self.branch("a", "changelog/unreleased/a.md", "**A.** Merged first.\n", 3000)
        self.merge("a", 4000)
        self.merge("b", 5000)
        folded = changelog.fold(self.repo)
        self.assertEqual(sorted(folded), ["changelog/unreleased/a.md", "changelog/unreleased/b.md"])
        text = self.read("CHANGELOG.md")
        self.assertIn("-->\n\n**B.** Merged last.\n\n**A.** Merged first.\n\nOld entry.\n", text)
        self.assertEqual(sorted(os.listdir(os.path.join(self.repo, "changelog/unreleased"))), ["README.md"])

    def test_uncommitted_goes_on_top(self):
        self.branch("a", "changelog/unreleased/a.md", "A.\n", 2000)
        self.merge("a", 3000)
        self.write("changelog/unreleased/z.md", "Z.\n")
        changelog.fold(self.repo)
        self.assertIn("-->\n\nZ.\n\nA.\n\nOld entry.\n", self.read("CHANGELOG.md"))

    def refused(self, name, text=None, link_to=None):
        """Adds entry `name` beside a good one; fold must refuse and change nothing."""
        self.write("changelog/unreleased/good.md", "Good.\n")
        path = os.path.join(self.repo, "changelog/unreleased", name)
        if link_to:
            os.symlink(link_to, path)
        else:
            self.write("changelog/unreleased/" + name, text)
        with self.assertRaises(SystemExit):
            changelog.fold(self.repo)
        self.assertEqual(self.read("CHANGELOG.md"), HEAD)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "changelog/unreleased/good.md")))
        self.assertTrue(os.path.lexists(path))

    def test_check_changes_nothing(self):
        self.write("changelog/unreleased/a.md", "A.\n")
        self.assertEqual(changelog.check_all(self.repo), ["changelog/unreleased/a.md"])
        self.assertEqual(self.read("CHANGELOG.md"), HEAD)
        self.assertEqual(self.read("changelog/unreleased/a.md"), "A.\n")
        self.write("changelog/unreleased/b.md", "B. <!-- no\n")
        with self.assertRaises(SystemExit):
            changelog.check_all(self.repo)

    def test_symlink_refused(self):
        self.write("secret.txt", "not for the changelog\n")
        self.refused("link.md", link_to=os.path.join(self.repo, "secret.txt"))

    def test_heading_refused(self):
        self.refused("h.md", "**A.** Text.\n\n## Unreleased\n")

    def test_comment_refused(self):
        self.refused("c.md", "**A.** Text <!-- unclosed\n")

    def test_issue_number_at_line_start_is_fine(self):
        # Wrapped text can start a line with a reference: not a heading.
        self.write("changelog/unreleased/a.md", "**A.** Fixes\n#12 and\n#13.\n")
        changelog.fold(self.repo)
        self.assertIn("**A.** Fixes\n#12 and\n#13.\n\nOld entry.", self.read("CHANGELOG.md"))

    def guarded(self, change):
        """What stray() finds in a commit that folds entry a.md in, plus `change` (a function on the repo)."""
        self.write("changelog/unreleased/a.md", "A.\n")
        self.commit("entry", 2000)
        base = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        changelog.fold(self.repo)
        change()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "fold", env=dated(3000))
        return changelog.stray(self.repo, base)

    def test_guard_passes_a_fold(self):
        self.assertEqual(self.guarded(lambda: None), [])

    def test_guard_finds_what_a_fold_mustnt_do(self):
        def remove(path):
            return lambda: os.remove(os.path.join(self.repo, path))
        cases = {
            "A evil.yml": lambda: self.write("evil.yml", "x\n"),
            "A runner/x.py": lambda: self.write("runner/x.py", "x\n"),
            "M .gitignore": lambda: self.write(".gitignore", "x\n"),
            "D changelog/unreleased/README.md": remove("changelog/unreleased/README.md"),
            "A changelog/unreleased/b.md": lambda: self.write("changelog/unreleased/b.md", "B.\n"),
            "A changelog/unreleased/x/y.md": lambda: self.write("changelog/unreleased/x/y.md", "Y.\n"),
            "A changelog/unreleased/odd\tname.md": lambda: self.write("changelog/unreleased/odd\tname.md", "O.\n"),
            "D CHANGELOG.md": remove("CHANGELOG.md"),
        }
        for expected, change in cases.items():
            with self.subTest(expected):
                self.tearDown()
                self.setUp()
                self.assertIn(expected, self.guarded(change))

    def test_guard_finds_an_entry_changed_not_taken_out(self):
        self.write("changelog/unreleased/keep.md", "Keep.\n")
        self.commit("keep", 1500)
        found = self.guarded(lambda: self.write("changelog/unreleased/keep.md", "Changed.\n"))
        # fold took keep.md out too; writing it back makes it modified, not deleted.
        self.assertIn("M changelog/unreleased/keep.md", found)

    def test_guard_finds_an_entry_taken_out_but_not_folded_in(self):
        # A fold that deletes the entry but leaves CHANGELOG.md as it was: the text would be gone.
        found = self.guarded(lambda: self.write("CHANGELOG.md", HEAD + "\nSomething else.\n"))
        self.assertEqual(found, ["lost changelog/unreleased/a.md"])

    def test_guard_cli(self):
        self.write("changelog/unreleased/a.md", "A.\n")
        self.commit("entry", 2000)
        self.assertEqual(changelog.main(["changelog.py", "guard", "HEAD", self.repo]), 0)
        self.write("evil.yml", "x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "evil", env=dated(3000))
        self.assertEqual(changelog.main(["changelog.py", "guard", "HEAD~1", self.repo]), 1)
        self.assertEqual(changelog.main(["changelog.py", "guard"]), 2)

    def test_parallel_branches_merge_without_conflicts(self):
        # The point of it all: two branches that each add an entry merge cleanly, in either order, also after a fold.
        self.branch("a", "changelog/unreleased/a.md", "A.\n", 2000)
        self.branch("b", "changelog/unreleased/b.md", "B.\n", 2000)
        self.merge("a", 3000)
        changelog.fold(self.repo)
        self.commit("Fold", 3100)
        self.merge("b", 4000)  # check=True: raises on a conflict
        changelog.fold(self.repo)
        self.assertIn("-->\n\nB.\n\nA.\n\nOld entry.\n", self.read("CHANGELOG.md"))


if __name__ == "__main__":
    unittest.main()
