#!/usr/bin/env python3
"""Folds changelog/unreleased/*.md into CHANGELOG.md's "## Unreleased" section.

Each change adds its entry as a file of its own in changelog/unreleased/ instead of editing CHANGELOG.md, so parallel
branches never conflict on it (GitHub's merge ignores .gitattributes' merge=union, so that can't do it). The Release
workflow runs `fold` on main once its tests pass and pushes the result.

    python3 .github/changelog.py fold [<repo>]    # moves the entries in, newest first; prints what it moved
    python3 .github/changelog.py check [<repo>]   # fails on an entry fold would refuse (the Test workflow runs it)
    python3 .github/changelog.py guard <base> [<repo>]   # fails unless HEAD only folded entries in since <base>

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


def stray(repo, base):
    """What the commits from `base` to HEAD change beyond a fold: anything but CHANGELOG.md modified and entries
    (files directly in changelog/unreleased/, never its README) deleted, as "<status> <path>" lines, and any entry
    taken out whose text isn't in HEAD's CHANGELOG.md ("lost <path>"), so a fold can't drop one. The Release workflow
    pushes the fold's commit only when this is empty. Read with -z, so no path is quoted or escaped."""
    out = subprocess.run(
        ["git", "-C", repo, "diff", "--name-status", "--no-renames", "-z", base, "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout
    fields = out.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 2:
        raise SystemExit("Can't read git diff's output: %r" % out)
    found = []
    folded = None  # HEAD's CHANGELOG.md, read once if an entry was taken out; "" if HEAD has none
    for status, path in zip(fields[0::2], fields[1::2]):
        folder, name = os.path.split(path)
        entry = folder == FOLDER.replace(os.sep, "/") and name.endswith(".md") and name != "README.md"
        if not ((status == "M" and path == "CHANGELOG.md") or (status == "D" and entry)):
            found.append("%s %s" % (status, path))
        elif status == "D":
            if folded is None:
                folded = show(repo, "HEAD", "CHANGELOG.md") or ""
            text = show(repo, base, path)
            if text is None or text.strip() not in folded:
                found.append("lost %s" % path)
    return found


def show(repo, commit, path):
    """`path`'s text at `commit`, or None if it has none there."""
    result = subprocess.run(["git", "-C", repo, "show", "%s:%s" % (commit, path)], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def main(argv):
    args = argv[2:]
    if len(argv) < 2 or argv[1] not in ("fold", "check", "guard") or len(args) > (2 if argv[1] == "guard" else 1) \
            or (argv[1] == "guard" and not args):
        sys.stderr.write("usage: changelog.py fold|check [<repo>], or guard <base> [<repo>]\n")
        return 2
    if argv[1] == "fold":
        fold(args[0] if args else ".")
    elif argv[1] == "check":
        check_all(args[0] if args else ".")
    else:
        found = stray(args[1] if len(args) == 2 else ".", args[0])
        if found:
            sys.stderr.write("The fold changed more than CHANGELOG.md and changelog/unreleased/:\n%s\n"
                             % "\n".join(found))
            return 1
        print("The fold's commit changes only CHANGELOG.md and the entries it took out.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
