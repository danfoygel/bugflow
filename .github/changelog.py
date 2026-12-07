#!/usr/bin/env python3
"""Folds changelog/unreleased/*.md into CHANGELOG.md's "## Unreleased" section.

Each change adds its entry as a file of its own in changelog/unreleased/ instead of editing CHANGELOG.md, so parallel
branches never conflict on it (GitHub's merge ignores .gitattributes' merge=union, so that can't do it). The Release
workflow runs `fold` on main once its tests pass and pushes the result.

    python3 .github/changelog.py fold [<repo>]   # moves the entries in, newest first; prints what it moved

Entries go in newest first by when each reached main: the first-parent commit that added it (its merge), or now for
one not committed yet; entries added together go in by file name. The folder's README.md stays. Python 3.9, no
packages.

It lives in .github/, not runner/, because it runs with a token that can push to main: a fixer PR that changes
anything under .github/ never merges by itself (GUARDED_DIR in runner/bugflow.py). Tests: runner/test_changelog.py.
"""

import os
import subprocess
import sys
import time

FOLDER = os.path.join("changelog", "unreleased")
HEADING = "## Unreleased"


def fragments(repo):
    folder = os.path.join(repo, FOLDER)
    if not os.path.isdir(folder):
        return []
    return sorted(
        os.path.join(FOLDER, name) for name in os.listdir(folder)
        if name.endswith(".md") and name != "README.md" and os.path.isfile(os.path.join(folder, name))
    )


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
    entries = []
    for path in paths:
        with open(os.path.join(repo, path), encoding="utf-8") as f:
            text = f.read().strip()
        if text:
            entries.append(text)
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


def main(argv):
    if len(argv) < 2 or argv[1] != "fold" or len(argv) > 3:
        sys.stderr.write("usage: changelog.py fold [<repo>]\n")
        return 2
    fold(argv[2] if len(argv) == 3 else ".")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
