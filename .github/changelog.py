#!/usr/bin/env python3
"""Folds changelog/unreleased/*.md into CHANGELOG.md's "## Unreleased" section.

Each change adds its entry as a file of its own in changelog/unreleased/ instead of editing CHANGELOG.md, so parallel
branches never conflict on it (GitHub's merge ignores .gitattributes' merge=union, so that can't do it). The Release
workflow runs `fold` on main once its tests pass and pushes the result.

    python3 .github/changelog.py fold [<repo>]    # moves the entries in, newest first; prints what it moved
    python3 .github/changelog.py check [<repo>]   # fails on an entry fold would refuse (the Test workflow runs it)

Entries go in newest first by when each reached main: the first-parent commit that added it (its merge), or now for
one not committed yet; entries added together go in by file name. The folder's README.md stays. Python 3.9, no
packages.

It lives in .github/, not runner/, because it runs with a token that can push to main: a fixer PR that changes
anything under .github/ never merges by itself (GUARDED_DIR in runner/bugflow.py). Tests: runner/test_changelog.py.
"""

import os
import re
import subprocess
import sys
import time

FOLDER = os.path.join("changelog", "unreleased")
HEADING = "## Unreleased"


def fragments(repo):
    folder = os.path.join(repo, FOLDER)
    if not os.path.isdir(folder):
        return []
    # A link counts whatever it points at, so that check() refuses it rather than it being left behind.
    return sorted(
        os.path.join(FOLDER, name) for name in os.listdir(folder)
        if name.endswith(".md") and name != "README.md"
        and (os.path.islink(os.path.join(folder, name)) or os.path.isfile(os.path.join(folder, name)))
    )


# A markdown heading, or an HTML comment, in an entry would move where the next fold puts entries (insert() looks for
# the "## Unreleased" line and the comment under it), so an entry may have neither.
STRUCTURE = re.compile(r"^\s{0,3}#{1,6}(\s|$)|<!--", re.M)


def check(repo, path):
    """The entry's text, or SystemExit, before anything is changed: a symlink (the fold runs unattended with its
    output pushed to a public file, so it reads only files the entry's PR added as files), or an entry with a heading
    or an HTML comment in it."""
    full = os.path.join(repo, path)
    if os.path.islink(full):
        raise SystemExit("%s is a symlink: an entry must be a file of its own. The fold refuses it (and every entry "
                         "with it)." % path)
    with open(full, encoding="utf-8") as f:
        text = f.read().strip()
    match = STRUCTURE.search(text)
    if match:
        raise SystemExit("%s has %r in it: an entry can't hold a heading or an HTML comment. The fold refuses it "
                         "(and every entry with it)." % (path, match.group(0).strip()))
    return text


def added_at(repo, path):
    """When `path` reached the branch checked out: the first-parent commit that added it, or now if none has."""
    out = subprocess.run(
        ["git", "-C", repo, "log", "--first-parent", "--diff-filter=A", "-1", "--format=%ct", "--", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return int(out) if out else int(time.time())


def insert(changelog, entries):
    """CHANGELOG.md's text with `entries` (newest first) at the top of its Unreleased section, after any HTML comment
    that opens it."""
    lines = changelog.split("\n")
    try:
        at = lines.index(HEADING) + 1
    except ValueError:
        raise SystemExit("CHANGELOG.md has no %r heading" % HEADING)
    # Past the blank lines and the comment (one or more lines) that open the section.
    while at < len(lines) and lines[at].strip() == "":
        at += 1
    if at < len(lines) and lines[at].lstrip().startswith("<!--"):
        while at < len(lines) and "-->" not in lines[at]:
            at += 1
        if at == len(lines):
            raise SystemExit("CHANGELOG.md's comment under %r never closes (no -->)" % HEADING)
        at += 1
        while at < len(lines) and lines[at].strip() == "":
            at += 1
    block = "\n\n".join(entry.strip() for entry in entries).split("\n") + [""]
    return "\n".join(lines[:at] + block + lines[at:])


def fold(repo):
    paths = fragments(repo)
    if not paths:
        print("No changelog entries to fold.")
        return []
    # Newest first; entries that came in together, by name.
    paths.sort(key=lambda p: (-added_at(repo, p), p))
    # Every entry is checked before CHANGELOG.md or any entry changes: one that's refused stops the whole fold.
    entries = [text for text in (check(repo, path) for path in paths) if text]
    changelog_path = os.path.join(repo, "CHANGELOG.md")
    with open(changelog_path, encoding="utf-8") as f:
        changelog = f.read()
    if entries:
        with open(changelog_path, "w", encoding="utf-8") as f:
            f.write(insert(changelog, entries))
    for path in paths:
        os.remove(os.path.join(repo, path))
        print("Folded %s" % path)
    return paths


def check_all(repo):
    """Checks every entry as fold would, changing nothing: so a PR's tests catch an entry fold would refuse, rather
    than the fold after its merge (which then folds nothing until it's fixed)."""
    paths = fragments(repo)
    for path in paths:
        check(repo, path)
    print("%d changelog entr%s fine." % (len(paths), "y" if len(paths) == 1 else "ies"))
    return paths


def main(argv):
    if len(argv) < 2 or argv[1] not in ("fold", "check") or len(argv) > 3:
        sys.stderr.write("usage: changelog.py fold|check [<repo>]\n")
        return 2
    repo = argv[2] if len(argv) == 3 else "."
    if argv[1] == "fold":
        fold(repo)
    else:
        check_all(repo)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
