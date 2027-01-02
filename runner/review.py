"""bugflow's local review: Claude's review and risk check of the bug fixer's PRs on this Mac, when the repo's
bugflow.json (on main) has `"review": {"local": true}`. The Review workflow skips the fixer's PRs then (it still
reviews the owner's own, and any PR on `/review`). The fixer reviews its own change before it pushes, with a reviewer
subagent in its session (`self`); right after the run that pushed, bin/bugflow's local_review posts that review and
runs the risk check, a Claude session of its own (and the review too, for a push whose own review it can't take).
This is everything around the Claude sessions, with no Claude:

  review.py self <worktree> <reviews dir> [<since>]
        the fixer's own review of its branch's head (everything committed), for a subagent of its session: a directory
        <reviews dir>/self-<sha> with head/, a detached checkout of that commit (so the fixer can go on working in
        its worktree while the review runs), in/ (as prepare's: the PR's text, or the branch's commit messages before there's
        a PR) and review/ for the answer (comments.json: the reviewer returns its summary as its report, which
        prepare writes there), and review.prompt; it prints the line the fixer gives its reviewer subagent
        as its whole prompt (REVIEWER_TASK, naming review.prompt). <since>: the commit an earlier
        review in the session looked at, whose findings it has addressed since (its summary from the session's
        stream, $BUGFLOW_SESSION_LOG): the head itself when the fixer changed only the PR's description or
        screenshots, a re-review of the same commit (marked `again`), as is any review of a commit that has one
        already. That, a re-review after the PR's title or description changed (the fixer writes them), and every
        review built on one, are marked `held`: the fix waits for the owner's 👍. Exit 1 when it can't (said on
        stderr)

  review.py prepare <checkout> <issue> <reviews dir> [<fixer log>]
        whether the issue's fix PR has a push to review. If so, a directory for it (printed): head/, a detached checkout
        of the PR's head (symlinks checked out as plain files); in/, what the sessions read (pr.md, diff.patch,
        earlier.md, since.patch on a re-review); review.prompt and risk.prompt; review/ and risk/, where each session
        writes its answer; reason, for runs.log. When the fixer reviewed that commit itself (self-<sha> has its
        prompt, and <fixer log>, the stream of the session that pushed, shows the bugflow-reviewer subagent gave
        that answer, its summary as its report and comments.json as it is, started with step 4b's prompt and nothing
        else: reviewer_wrote), and the PR's title and description are still what it read (self-<sha>/in/told.md;
        changed, the runner reviews the push, held for the owner's 👍), the summary is written to self-<sha>/review
        and the answer copied to review/, and `self` is there: only the risk check runs; why it isn't taken goes on
        stderr. <reviews dir> is
        outside ~/.claude, where Claude Code guards writes (bin/bugflow's REVIEW_DIR); the done-<sha> and failed-<sha>
        marks go in the repo's state directory. Sets the "Claude review" status pending. Exit 1 when there's nothing to review (said on stderr), 2 when GitHub can't
        be read
  review.py post <checkout> <dir>
        posts what the sessions wrote (the inline comments, the summary, the risk rating, its label and the status),
        merges a fix from the fixer (label `fixer`) whose review looks good, when it's low risk with nothing on screen
        or the owner gave it a 👍 (bugflow.merge_state), removes head/, and prints the
        outcome: `merged`, `findings <rounds addressed so far>`, `left <why>` or `failed <why>` (counted: only a review
        that wasn't posted). The fixer's own review with findings is `left`: it weighed them before it pushed. findings.md in <dir> holds the review, for the fixer session that addresses it. A fix
        whose checks haven't finished (or passed) isn't merged: `left Checks still running…`
  review.py merge <checkout> <issue>
        the runner's merge job, with review.local on or off: merges the issue's fix PR once its checks have passed,
        when it's the fixer's, its review of the head commit looks good, and it's rated low with nothing on screen or
        the owner gave it a 👍 (bugflow.merge_ready), and prints what it did. Exit 2 when GitHub can't be read or the
        merge fails
  review.py ask <checkout> <issue>
        the runner's ask job, with review.local on or off: labels the issue's fix PR `awaiting-approval` and says so
        on it when it's ready but for the owner's 👍 (bugflow.merge_state), or takes the label off one no longer so;
        and says on it when the owner's 👍 didn't count, given while a session that may have made it was going
        (bugflow.uncounted)
  review.py finish <checkout> <issue>
        the runner's finish job: posts what a dropped connection left of a review whose summary is up (its status, the
        risk rating's label and comment, kept in the state directory's unfinished-<sha>), with no Claude. Exit 2 when
        GitHub still can't be reached: the next check tries again

The runner's sessions get only Read, Glob, Grep and Write, confined to head/, in/ and their own answer directory (the
fixer's reviewer subagent, Read, Glob, Grep and Write, in its own checkout of the commit, self-<sha>/head), and Claude posts nothing itself: this posts, as the owner through `gh`, with bugflow.REVIEW_MARK on each comment so the checks
and the fixer don't take it for the owner's own words. Like the Review workflow, it reads the config from main, so a
PR can't change its own review or rating. Python 3.9, no packages.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugflow  # noqa: E402
from bugflow import ADDRESSED, REVIEW_MARK, SELF_MARK, SUMMARY, author, body, gh  # noqa: E402

WAITING = "### 👀 Waiting for"  # the ask job's comment, once per head
PROMPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
STATUS = bugflow.REVIEW_STATUS
KEEP_DAYS = 30
# What a token or key looks like: an answer holding one is never posted (the sessions can read only the PR's checkout
# and their inputs, but the checkout is the fixer's work, and the fixer reads bug reports).
SECRET = bugflow.SECRET
# git's word for a ref, index or config another git holds locked (a fetch, a worktree add going beside it).
LOCKED = re.compile(r"cannot lock ref|Unable to create '[^']*\.lock'|Another git process seems to be running")


class Skip(Exception):
    """Nothing to review, and why."""


def git(checkout, *args, check=True):
    # The checkout is shared with the fix going beside a local review (and other reviews): a ref or index another git
    # holds locked for the moment is waited out, not counted as the review failing.
    for wait in (1, 2, 4, 8, 0):
        out = subprocess.run(["git", "-C", checkout, *args], capture_output=True, text=True)
        if out.returncode == 0 or not wait or not LOCKED.search(out.stderr):
            break
        time.sleep(wait)
    if check and out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])}: {out.stderr.strip()[:200]}")
    return out.stdout


def has_commit(checkout, sha):
    return subprocess.run(["git", "-C", checkout, "cat-file", "-e", f"{sha}^{{commit}}"],
                          capture_output=True).returncode == 0


def since_diff(checkout, last, base, sha):
    """The PR's own changes since `last`, the commit the last review looked at. What it took from main since (`base` is
    its merge base with main now) is left out: a plain diff from `last` shows main's work as the PR's. So the diff is
    from `last` with `base` merged in by git, and where that conflicts, it shows how the conflict was resolved."""
    # Exit 1 is a merge with conflicts, its tree written with their markers. No tree (unrelated histories): `last`.
    merged = git(checkout, "merge-tree", "--write-tree", last, base, check=False).split("\n", 1)[0]
    start = merged if re.fullmatch(r"[0-9a-f]{40,64}", merged) else last
    return git(checkout, "diff", "--no-color", "--no-ext-diff", "--no-textconv", start, sha)


def gh_text(*args, input=None):
    out = subprocess.run(["gh", *args], capture_output=True, text=True, input=input, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {out.stderr.strip()[:200]}")
    return out.stdout


def blip(error):
    """Whether a gh_text failure is the network's or GitHub's for now (bugflow.FLAKY), not an answer to the call."""
    return isinstance(error, subprocess.TimeoutExpired) or bool(bugflow.FLAKY.search(str(error)))


def insist(*args, landed=None, input=None):
    """gh_text, asked again after a blip (bugflow.GH_WAITS). For a call that's safe to make twice; one that isn't (a
    comment) gives `landed`, asked before each retry: a connection that dropped may have dropped after GitHub took it."""
    for wait in (*bugflow.GH_WAITS, None):
        try:
            return gh_text(*args, input=input)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            if not blip(error):
                raise
            if wait is not None:
                time.sleep(wait)
            try:
                there = landed and landed()
            except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
                raise error   # can't tell whether it's there: posting it again might make two
            if there:
                return ""
            if wait is None:
                raise


def posted_since(cfg, number, since, matches):
    """Whether PR `number` has a review's comment that `matches`, from `since` (epoch seconds) on, give or take a
    minute between this Mac's clock and GitHub's."""
    return any(bugflow.from_review(cfg.owner, c) and bugflow.when(c["createdAt"]).timestamp() >= since - 60
               and matches(c) for c in bugflow.issue_comments(cfg.code_repo, number, gh))


def read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


# ----------------------------------------------------------------------------------------------------------- prompts

def context(cfg):
    """What the prompts say about the app and its privacy rules: the Review workflow's config step, from main."""
    notes, bugs = cfg.notes, cfg.bugs_repo
    extra = (": " + notes["Privacy"]) if notes.get("Privacy") else "."
    privacy = ""
    if cfg.public and cfg.same_repo:
        privacy = ("- Privacy: this repo's bug reports are public too, but flag what a reporter shared (beyond what the "
                   "fix needs) in code, comments, tests, fixtures or the PR text" + extra)
    elif cfg.public:
        privacy = ("- Privacy: this repo is public. Flag anything from a private bug report in code, comments, tests, "
                   f"fixtures or the PR text{extra} Referring to a report as `{bugs}#<n>` is fine.")
    if cfg.same_repo:
        bugs_rule = "Don't read the issues a PR mentions: review the change itself."
    else:
        bugs_rule = f"You can't read {bugs}, and don't try."
        if cfg.public:
            bugs_rule += " Never write anything from a bug report in a comment: they're public."
    return {
        "app": cfg.app, "owner_name": cfg.owner_name, "repo": cfg.code_repo, "about": notes.get("About", ""),
        "review": notes.get("Review", "") or "(none)", "risk": notes.get("Risk", ""), "privacy": privacy,
        "bugs_rule": bugs_rule, "public_note": ", which is public, so no personal data" if cfg.public else "",
    }


def answer(out, subagent):
    """How review.md asks for the answer in `out`: two files from the runner's review session; from the fixer's
    reviewer subagent, comments.json and the summary as its final report, since Claude Code refuses a subagent's Write
    of a report file (not_the_reviewers takes it from the session's stream)."""
    if subagent:
        return {"answer": f"Write `{out}/comments.json` with Write, the only file you may write (never write in the "
                          "checkout), and give the summary as your final report: exactly the summary below, from its "
                          "heading on, with nothing before or after it. Don't write the summary to a file (Claude Code "
                          "refuses a subagent's Write of a report): bugflow's runner takes it from your report. Name "
                          "files by their path in the repo, and no path on this Mac (`~/…`, `/Users/…`): a summary "
                          "with one isn't posted.",
                "summary_at": "The summary, as your final report"}
    return {"answer": "Write these two files with Write, the only files you may write (never write in the checkout).",
            "summary_at": f"`{out}/summary.md`"}


def screenshots(cfg, pushing):
    """What review.md says about screenshots. `pushing`: the fixer's review before a push, which reads while the fixer
    takes them, so what it's given can't say whether the PR will have them, and its summary is posted as written."""
    if pushing:
        return {"shots": "The fixer takes screenshots of such a change while you read, and adds them when it opens or updates "
                         "the PR:\n  that they're missing or out of date isn't a finding, and doesn't change your verdict.",
                "on_screen": "yes / no; then what changes on screen, if anything. Don't say whether there are screenshots: "
                             "the fixer\n  is taking them while you read, and adds them when it opens or updates the PR."}
    return {"shots": f"""If it does, its
  description must show the change in screenshots (or recordings) from before and after, of the same screen and data. No
  reason to leave them out will do: when the test or sample data doesn't cover the case, the data has to be added to so
  it does. Name there the screen and state they must show and, if that's what's missing, the data to add. A PR without
  them is blocked until {cfg.owner_name} acts: bugflow checks the description for them itself, and they may be going in
  while you read, so missing ones don't change your verdict and aren't a finding. Ones that show something other than
  the change, going by their labels, are.""",
            "on_screen": "yes, with before and after screenshots / yes, without them / no; then what changes on screen, "
                         "if anything."}


def fill(name, values):
    """runner/prompts/<name>.md with each {{key}} filled in; an unknown key is an error."""
    def value(match):
        if match.group(1) not in values:
            raise bugflow.ConfigError(f"prompts/{name}.md names {{{{{match.group(1)}}}}}, which isn't filled in")
        return str(values[match.group(1)])
    return re.sub(r"\{\{(\w+)\}\}", value, read(os.path.join(PROMPTS, name + ".md")))


# ----------------------------------------------------------------------------------------------------------- prepare

def tidy(checkout, root):
    """Review directories older than KEEP_DAYS go, with any checkout left in them; a fixer's own review's checkout
    (self-<sha>/head) goes once it's a day old, long after its review ended."""
    cutoff = time.time() - KEEP_DAYS * 86400
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if (name.startswith("self-") and os.path.isdir(os.path.join(path, "head"))
                and os.path.getmtime(path) < time.time() - 86400):
            git(checkout, "worktree", "remove", "--force", os.path.join(path, "head"), check=False)
        if os.path.getmtime(path) < cutoff:
            if os.path.isdir(path):
                git(checkout, "worktree", "remove", "--force", os.path.join(path, "head"), check=False)
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.remove(path)
    git(checkout, "worktree", "prune", check=False)


def earlier(cfg, pr, inline, checkout):
    """(the commit the last review looked at or None, earlier.md's text)."""
    last = None
    summaries = [c for c in pr["comments"] if bugflow.is_summary(cfg.owner, c)]
    found = bugflow.REVIEWED.findall(body(summaries[-1])) if summaries else []
    if found and has_commit(checkout, found[-1]):
        last = found[-1]
    lines = [f"Last reviewed commit: {last}" if last else
             "Last reviewed commit: " + ("unknown (review the whole diff)" if summaries else "none, a first review"),
             "", "Earlier inline comments (path:line, the commit each was made on, then the text):"]
    for c in inline:
        reply = " (reply)" if c.get("in_reply_to_id") else ""
        where = f"{c.get('path')}:{c.get('original_line') or c.get('line') or '?'}"
        text = body(c).replace(REVIEW_MARK, "").strip().replace("\n", " ")
        lines.append(f"- {author(c)}{reply} on `{where}` at {(c.get('original_commit_id') or '')[:7]}: {text}")
    if not inline:
        lines.append("(none)")
    return last, "\n".join(lines) + "\n"


def told_text(pr):
    """The PR's own text as a review read it: its title and description, which the fixer writes (not its comments,
    which others add). self_review holds a re-review for the owner when it changed since the review it builds on."""
    return f"# {pr.get('title', '')}\n\n{body(pr).strip()}\n"


def pr_text(pr):
    lines = [f"# {pr.get('title', '')}", "", body(pr).strip() or "(no description)", "", "## Comments"]
    for c in pr["comments"]:
        lines += ["", f"### {author(c)}, {c.get('createdAt', '')}", body(c).strip()]
    if not pr["comments"]:
        lines.append("(none)")
    return "\n".join(lines) + "\n"


def reviewer_wrote(log, own):
    """Whether the answer in `own` is the fixer's reviewer's (not_the_reviewers says why not)."""
    return not not_the_reviewers(log, own)


def unexpected(check):
    """`check`, whose reason-or-None it returns, with any error turned into a reason: a stream it can't make sense of
    gets the runner's review, rather than stopping the local review."""
    def checked(*args, **kwargs):
        try:
            return check(*args, **kwargs)
        except Exception as error:  # noqa: BLE001: whatever a strange stream line raises
            return f"couldn't read the session's stream: {type(error).__name__}: {error}"
    checked.__doc__ = check.__doc__
    checked.__name__ = check.__name__
    return checked


@unexpected
def not_the_reviewers(log, own, public=True):
    """Why the answer in `own` (self-<sha>/review) isn't taken as the fixer's reviewer's, or None when it is, with its
    summary then in summary.md. It's taken when the stream-json `log` of the session that pushed shows a
    bugflow-reviewer subagent, started by an Agent call with step 4b's one-line prompt naming this review's prompt
    file, nothing else, gave it:
    - the summary: the one its final report holds (its SubagentHandback, or else its last text), from the review's
      heading (bugflow.SUMMARY) to the end of its last paragraph (reported). Claude Code refuses a subagent's Write of a report file, so the reviewer returns
      the summary instead, and this writes it to summary.md. A report without one: the content of its last Write to
      summary.md that succeeded (as Claude Code allowed before), which must be what the file holds.
    - comments.json, if it's there: the content of its last Write to it that succeeded (its tool result, after it,
      not an error), made after the Agent call.
    Events are taken in the stream's order. So an answer the fixer wrote or edited itself, or a reviewer it briefed,
    isn't taken as the review: the runner reviews the push instead. Anything unexpected in the stream is a reason too
    (unexpected). `public`: for posting on the PR, so a summary naming a path on this Mac isn't taken; self_review's,
    only fed back to the next round's reviewer here, takes it."""
    agents, pending, writes, handbacks, texts, wrote = {}, {}, {}, {}, {}, set()
    if not log:
        return "no stream of a session that may have pushed it"
    try:
        with open(log, errors="replace") as f:
            lines = f.readlines()
    except OSError as error:
        return f"couldn't read the session's stream: {error}"
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") not in ("assistant", "user"):
            continue
        parent = event.get("parent_tool_use_id")
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if event["type"] == "user":
                # A Write's result: it took, from the same subagent.
                found = pending.pop(part.get("tool_use_id"), None) if part.get("type") == "tool_result" else None
                if found and found[1] == parent and part.get("is_error") is not True:
                    writes[found[0]] = (found[1], found[2])
                    wrote.add((found[0], found[1]))  # every one, not only the last: who wrote each file at all
                continue
            if part.get("type") == "text" and parent in agents:
                texts[parent] = str(part.get("text") or "")
            if part.get("type") != "tool_use":
                continue
            given = part.get("input")
            if not isinstance(given, dict):
                continue
            if (part.get("name") in ("Agent", "Task") and given.get("subagent_type") == "bugflow-reviewer"
                    and part.get("id")):  # none: the session's own events (no parent) would count as the reviewer's
                agents[part.get("id")] = str(given.get("prompt") or "")
            elif part.get("name") == "SubagentHandback" and parent in agents:  # its final report, to the fixer
                handbacks[parent] = str(given.get("message") or "")
            elif part.get("name") == "Write" and parent in agents:  # a subagent started earlier in the stream
                pending[part.get("id")] = (given.get("file_path"), parent, given.get("content"))
    prompt = os.path.join(os.path.dirname(own), "review.prompt")
    bare = lambda text: re.sub(r"[\s`'\"]", "", text)  # noqa: E731: give or take quotes around the path
    expected = bare(REVIEWER_TASK.format(prompt=prompt))

    def reported(agent):
        """The summary in the agent's report: from its heading to the end of its **Not checked:** paragraph (where
        it has one), so nothing the reviewer adds after it (the files it touched, as Claude Code's subagents are told
        to list, with this Mac's paths) is posted on the PR; its checkout's paths made the repo's."""
        text = handbacks.get(agent, texts.get(agent, ""))
        at = text.find(SUMMARY)
        if at < 0 or text.count(SUMMARY) > 1:  # one quoted (an earlier review's) beside its own: which is it?
            return ""
        # Its checkout's files by their path in the repo, as the prompt names them.
        text = text[at:].replace(os.path.join(os.path.dirname(own), "head") + "/", "")
        last = re.search(r"(?im)^[ \t>*-]*not checked:", text)  # as the prompt shows it, indented, or as a list item
        if last:
            end = re.search(r"\n[ \t]*\n", text[last.start():])
            text = text[:last.start() + end.start()] if end else text
        return text.strip() + "\n"

    summary_path = os.path.join(own, "summary.md")
    ours = [agent for agent in agents if bare(agents[agent]) == expected]  # in the order they started
    # The last one started for this commit, alone: an earlier one's answer isn't a fallback for one it turned down.
    reviewer = ours[-1] if ours else None
    summary = reported(reviewer) if reviewer else ""
    if not summary:
        if reviewer and handbacks.get(reviewer, texts.get(reviewer, "")).count(SUMMARY) > 1:
            return "its report holds more than one summary heading"
        if any(reported(agent) for agent in agents if bare(prompt) in bare(agents[agent])):
            return "the bugflow-reviewer subagent was started with more than step 4b's prompt"
        if summary_path not in writes:
            return (f"no summary from a bugflow-reviewer subagent of this commit, in its report or a Write of "
                    f"summary.md ({len(agents)} started, {len(ours)} with step 4b's prompt for it)")
    for name in ("summary.md", "comments.json"):
        path = os.path.join(own, name)
        if name == "summary.md" and summary:
            continue
        written = writes.get(path)
        # On a re-review of the same commit (self_review's `again`), an earlier reviewer's comments.json went with
        # that review's directory: none there now is none, when it was a reviewer started earlier with step 4b's own
        # prompt for this commit, and this one never wrote it.
        earlier = (written is not None and os.path.exists(os.path.join(os.path.dirname(own), "again"))
                   and written[0] in ours and ours.index(written[0]) < ours.index(reviewer)
                   and (path, reviewer) not in wrote)
        if name == "comments.json" and not os.path.exists(path) and (written is None or earlier):
            continue
        if written is None:
            return (f"the session's stream has no successful Write of {name} by a bugflow-reviewer subagent "
                    f"({len(agents)} started)")
        parent, content = written
        if bare(agents[parent]) != expected:
            return "the bugflow-reviewer subagent was started with more than step 4b's prompt"
        if parent != reviewer:
            return f"{name} is from another bugflow-reviewer of this commit than the last one started"
        if not os.path.exists(path) or read(path) != content:
            return f"{name} isn't what the reviewer wrote"
    if public and summary and bugflow.LOCAL_PATH.search(summary):
        # The PR may be public: a path on this Mac (its user's name) left in the report isn't posted.
        return "its summary names a path on this Mac"
    if summary:
        write(summary_path, summary)
    return None


def prepare(cfg, issue, root, log=None):
    """The directory for a review of `issue`'s fix PR (see the module's docstring), or Skip."""
    number = bugflow.fix_pr(cfg, {"comments": bugflow.issue_comments(cfg.bugs_repo, issue, gh)})
    if not number:
        raise Skip("no Fix ready comment with a PR link")
    # Over REST, as everything here is: the session that pushed may have used up GraphQL's limit, which gh pr spends.
    pr = bugflow.rest_pr(cfg.code_repo, number, gh)
    if pr["state"] != "OPEN" or pr["isDraft"]:
        raise Skip(f"PR #{number} is {'a draft' if pr['isDraft'] else pr['state'].lower()}")
    # Only the owner's, from a branch here: the fixer's always are.
    if pr["isCrossRepository"] or author(pr) != cfg.owner:
        raise Skip(f"PR #{number} isn't the owner's from a branch in {cfg.code_repo}")
    sha = pr["headRefOid"]
    if bugflow.reviewed(cfg.owner, pr["comments"], sha) or bugflow.locally_reviewed(cfg, sha):
        raise Skip(f"PR #{number} is reviewed at {sha[:7]} already")
    if bugflow.review_failures(cfg, sha) >= 2:
        raise Skip(f"the review of PR #{number} failed twice at {sha[:7]}")

    checkout = cfg.checkout
    os.makedirs(root, exist_ok=True)
    os.chmod(root, 0o700)  # the PR's code and text, the owner's alone
    tidy(checkout, root)
    tidy(checkout, marks(cfg))
    git(checkout, "fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main",
        f"+refs/pull/{number}/head:refs/bugflow/pr-{number}")
    if not has_commit(checkout, sha):
        git(checkout, "fetch", "--quiet", "origin", sha)
    base = git(checkout, "merge-base", "origin/main", sha).strip()

    d = os.path.join(root, f"{number}-{sha[:12]}")
    if os.path.exists(d):
        git(checkout, "worktree", "remove", "--force", os.path.join(d, "head"), check=False)
        shutil.rmtree(d)
    for sub in ("in", "review", "risk"):
        os.makedirs(os.path.join(d, sub))
    # Symlinks as plain files holding their target: the sessions' file tools stay inside the checkout.
    git(checkout, "-c", "core.symlinks=false", "worktree", "add", "--quiet", "--detach", os.path.join(d, "head"), sha)

    diff = ("diff", "--no-color", "--no-ext-diff", "--no-textconv")
    inline = [c for page in gh("api", f"repos/{cfg.code_repo}/pulls/{number}/comments", "--paginate", "--slurp")
              for c in page]
    last, earlier_text = earlier(cfg, pr, inline, checkout)
    write(os.path.join(d, "in", "pr.md"), pr_text(pr))
    write(os.path.join(d, "in", "told.md"), told_text(pr))
    write(os.path.join(d, "in", "diff.patch"), git(checkout, *diff, base, sha))
    write(os.path.join(d, "in", "earlier.md"), earlier_text)
    if last:
        write(os.path.join(d, "in", "since.patch"), since_diff(checkout, last, base, sha))

    which = f"a re-review: the last review looked at {last[:7]}" if last else (
        "a re-review (the commit the last review looked at is unknown)"
        if any(bugflow.is_summary(cfg.owner, c) for c in pr["comments"]) else "the first review of this PR")
    values = dict(context(cfg), pr=f"#{number}", sha=sha, which=which, head=os.path.join(d, "head"),
                  **{"in": os.path.join(d, "in")})
    write(os.path.join(d, "review.prompt"), fill("review", dict(values, out=os.path.join(d, "review"),
                                                                **answer(os.path.join(d, "review"), False),
                                                                **screenshots(cfg, False))))
    write(os.path.join(d, "risk.prompt"), fill("risk", dict(values, out=os.path.join(d, "risk"))))
    labels = {label["name"] for label in pr["labels"]}
    # The fixer reviewed this very commit in its session before pushing it: that's the review, and only the risk
    # check runs.
    # self-<sha> is there when the fixer prepared a review of this commit (self-review): whether it's taken, and why
    # not, goes in reviews.log (bin/bugflow), so a stream format that never matches (a reviewer whose summary Claude
    # Code stopped it from writing, say) shows rather than only costing a second review every time.
    own = os.path.join(root, f"self-{sha}", "review")
    reviewed_by_fixer = retold = False
    if "fixer" in labels and os.path.isdir(own):
        why = not_the_reviewers(log, own)
        if not why and not verdict(read(os.path.join(own, "summary.md"))):
            why = "its summary has no verdict"
        # The PR's title or description as that review read it (self_review's told.md, there once the PR is open),
        # changed since: the fixer rewrote it after the review (for its findings, often), so the review is of text
        # that's gone, findings and all. Posted, it would leave the PR for the owner over findings already dealt with;
        # this reviews the push with the text as it is, held for the owner's 👍 as self_review holds such a round.
        told = os.path.join(root, f"self-{sha}", "in", "told.md")
        if not why and os.path.exists(told) and read(told) != told_text(pr):
            why, retold = "the PR's title or description changed after it", True
        if why:
            print(f"{cfg.ref(issue)}: PR #{number} at {sha[:7]}: the fixer's own review isn't taken: {why}", file=sys.stderr)
        reviewed_by_fixer = not why
    if reviewed_by_fixer:
        for name in ("summary.md", "comments.json"):
            if os.path.exists(os.path.join(own, name)):
                shutil.copyfile(os.path.join(own, name), os.path.join(d, "review", name))
        write(os.path.join(d, "self"), "")
    write(os.path.join(d, "reason"), f"{cfg.ref(issue)}: {'risk check' if reviewed_by_fixer else 'review'} of PR #{number} "
                                     f"at {sha[:7]}")
    meta = {"issue": issue, "pr": number, "sha": sha, "base": base, "fixer": "fixer" in labels,
            "rounds": sum(ADDRESSED in body(c) for c in pr["comments"]), "self": reviewed_by_fixer,
            "again": retold or (reviewed_by_fixer and os.path.exists(os.path.join(root, f"self-{sha}", "held")))}
    write(os.path.join(d, "meta.json"), json.dumps(meta))
    set_status(cfg, sha, "pending", "Reviewing on the Mac…")
    return d


def self_review(cfg, worktree, root, since=None):
    """The fixer's own review of its branch's head in `worktree` (see the module's docstring): the line the fixer
    gives its reviewer, naming the review's prompt file. `since` may be the head itself: the fixer fixed the last
    review's findings about the PR's description or screenshots, with no commit."""
    if git(worktree, "status", "--porcelain").strip():
        raise Skip("the worktree has uncommitted changes: commit everything first, so the review sees what's pushed")
    sha = git(worktree, "rev-parse", "HEAD").strip()
    branch = git(worktree, "branch", "--show-current").strip()
    if not branch:
        raise Skip("the worktree isn't on a branch: switch to the fix's")
    base = git(worktree, "merge-base", "origin/main", sha).strip()
    if base == sha:
        raise Skip(f"{branch} has nothing that main doesn't")
    # The PR from REST, as its comments are: the sessions spend GraphQL's limit, which gh pr goes through, and the
    # review goes on though it's used up.
    head = urllib.parse.quote(f"{cfg.code_repo.split('/')[0]}:{branch}", safe=":/")
    open_prs = gh("api", f"repos/{cfg.code_repo}/pulls?state=open&head={head}")
    number = str(open_prs[0]["number"]) if open_prs else None

    os.makedirs(root, exist_ok=True)
    os.chmod(root, 0o700)
    session = os.environ.get("BUGFLOW_SESSION_LOG")
    since = git(worktree, "rev-parse", since).strip() if since and has_commit(worktree, since) else None
    # This commit has a review already (a verdict, in summary.md or the session's stream): another one, named so or
    # not, is the same commit again, with that review's findings, never a first review that wipes them. A review
    # stopped before its verdict is done again as it was (bin/bugflow's resume).
    here = os.path.join(root, f"self-{sha}", "review")
    if since != sha and os.path.isdir(here):
        if session and not verdict(read(os.path.join(here, "summary.md"))):
            why = not_the_reviewers(session, here, public=False)
            if why:
                print(f"review.py: no earlier review of {sha[:7]} is taken, so this is a first review of it: {why}",
                      file=sys.stderr)
        if verdict(read(os.path.join(here, "summary.md"))):
            print(f"review.py: {sha[:7]} was reviewed already, so this is a re-review of the same commit: the fix "
                  f"waits for {cfg.owner_name}'s 👍", file=sys.stderr)
            since = sha
    # An earlier review in this session, of a commit since built on (or of this one): its findings are what this round
    # addressed. Read before this review's directory is made, which for the same commit is that review's.
    own = os.path.join(root, f"self-{since}", "review") if since else ""
    # Its reviewer gave the summary as its report, in this session's stream (bin/bugflow's BUGFLOW_SESSION_LOG), not
    # in summary.md: the runner's not_the_reviewers writes it there, as prepare's does once the session has pushed
    # (prepare's checks it again, for a path on this Mac, before it posts it). Why not, for the fixer to see.
    if since and session and os.path.isdir(own) and not verdict(read(os.path.join(own, "summary.md"))):
        why = not_the_reviewers(session, own, public=False)
        if why:
            print(f"review.py: the review of {since[:7]}'s summary isn't taken for this round, so it's a first review: "
                  f"{why}", file=sys.stderr)
    before = ""
    if since and verdict(read(os.path.join(own, "summary.md"))):
        inline = findings(os.path.join(own, "comments.json"))
        before = (f"\nThis session's earlier review, of {since[:7]} (the fixer has worked on its findings since):\n\n"
                  f"{read(os.path.join(own, 'summary.md')).strip()}\n\nIts inline comments:\n"
                  + ("\n".join(f"- `{c['path']}:{c['line']}`: {c['body']}" for c in inline) or "(none)") + "\n")
    # The PR's own text as the earlier review read it (its title and description, which the fixer writes; not its
    # comments, which others add): a re-review after it changed is held for the owner, code fixed beside it or not.
    told = read(os.path.join(root, f"self-{since}", "in", "told.md")) if before else ""
    # A review built on a held one is held too: what that one closed on the fixer's text still stands in it.
    # The head named as <since> is a round with no code change, held whether or not that review's summary is found.
    held = since == sha or (bool(before) and os.path.exists(os.path.join(root, f"self-{since}", "held")))
    d = os.path.join(root, f"self-{sha}")
    git(worktree, "worktree", "remove", "--force", os.path.join(d, "head"), check=False)
    shutil.rmtree(d, ignore_errors=True)
    for sub in ("in", "review"):
        os.makedirs(os.path.join(d, sub))
    if before and since == sha:
        # The same commit again: what changed isn't code, so the reviewer's word alone can't let the fix merge
        # (prepare holds it for the owner's 👍); and the last review's answer went with its directory
        # (not_the_reviewers).
        write(os.path.join(d, "again"), "")
    if held:
        write(os.path.join(d, "held"), "")
    # The reviewer reads a checkout of its own, not the worktree: the fixer verifies and takes its screenshots there
    # while the review runs (SKILL.md step 4b), with code just for the shots in it for a while. Symlinks as plain
    # files, as prepare's.
    git(worktree, "-c", "core.symlinks=false", "worktree", "add", "--quiet", "--detach", os.path.join(d, "head"), sha)
    diff = ("diff", "--no-color", "--no-ext-diff", "--no-textconv")
    if number:
        pr = dict(open_prs[0], comments=bugflow.issue_comments(cfg.code_repo, number, gh))
        inline = [c for page in gh("api", f"repos/{cfg.code_repo}/pulls/{number}/comments", "--paginate", "--slurp")
                  for c in page]
        last, earlier_text = earlier(cfg, pr, inline, worktree)
        text = pr_text(pr)
        now = told_text(pr)
        write(os.path.join(d, "in", "told.md"), now)
        if not before and last and last != sha:
            # A later session's first review (a feedback round, say): it builds on the last review posted, whose
            # inputs are on this Mac when it ran here, the fixer's (self-<last>) or the runner's own (<pr>-<last>).
            prior = [p for p in (os.path.join(root, f"self-{last}"), os.path.join(root, f"{number}-{last[:12]}"))
                     if os.path.exists(os.path.join(p, "in", "told.md"))]
            if prior:
                told = read(os.path.join(prior[0], "in", "told.md"))
                if os.path.exists(os.path.join(prior[0], "held")):
                    write(os.path.join(d, "held"), "")
        if told and told != now:
            write(os.path.join(d, "held"), "")
    else:
        last, earlier_text = None, "Last reviewed commit: none, a first review\n"
        text = ("# (No PR yet)\n\nThe bug fixer's change, before it opens its PR. Its commits:\n\n"
                + git(worktree, "log", "--format=## %s%n%n%b", f"{base}..{sha}"))
    if before:
        last = since
        earlier_text += before
    write(os.path.join(d, "in", "pr.md"), text)
    write(os.path.join(d, "in", "diff.patch"), git(worktree, *diff, base, sha))
    write(os.path.join(d, "in", "earlier.md"), earlier_text)
    if last:
        write(os.path.join(d, "in", "since.patch"), since_diff(worktree, last, base, sha))
    which = ("a re-review of the same commit: since the last review the fixer changed no code, only the PR's "
             "description or screenshots" if last == sha
             else f"a re-review: the last review looked at {last[:7]}" if last
             else "the first review of this change")
    values = dict(context(cfg), pr=f"#{number}" if number else "not opened yet (the fixer reviews before it pushes)",
                  sha=sha, which=which, head=os.path.join(d, "head"), out=os.path.join(d, "review"), **{"in": os.path.join(d, "in")},
                  **answer(os.path.join(d, "review"), True),
                  # The same commit of an open PR again: only its description or screenshots changed, and pr.md has them.
                  **screenshots(cfg, pushing=not (number and last == sha)))
    write(os.path.join(d, "review.prompt"), fill("review", values))
    return REVIEWER_TASK.format(prompt=os.path.join(d, "review.prompt"))


# -------------------------------------------------------------------------------------------------------------- post

def set_status(cfg, sha, state, description):
    insist("api", f"repos/{cfg.code_repo}/statuses/{sha}", "-f", f"state={state}", "-f", f"context={STATUS}",
            "-f", f"description={description[:100]}")


def verdict(summary):
    found = re.search(r"(?im)verdict:\**\s*(.+)", summary)
    return found.group(1).strip(" *").strip()[:100] if found else ""


def diff_lines(patch):
    """{path: the line numbers in the new version that a review comment can take}: the lines each hunk adds or shows
    as context."""
    found, path, new, old_left, new_left = {}, None, 0, 0, 0
    for line in patch.splitlines():
        if old_left > 0 or new_left > 0:
            if line.startswith("\\"):
                continue
            if line.startswith("-"):
                old_left -= 1
                continue
            if path is not None:
                found.setdefault(path, set()).add(new)
            if line.startswith("+"):
                new_left -= 1
            else:
                old_left -= 1
                new_left -= 1
            new += 1
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            hunk = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if hunk:
                old_left = int(hunk.group(1)) if hunk.group(1) is not None else 1
                new = int(hunk.group(2))
                new_left = int(hunk.group(3)) if hunk.group(3) is not None else 1
    return found


def findings(path):
    """The review's inline comments: a list of {path, line, body}, the ones it couldn't parse left out."""
    try:
        raw = json.loads(read(path) or "[]")
    except ValueError:
        return []
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("body"), str):
            try:
                out.append({"path": item["path"], "line": int(item.get("line")), "body": item["body"].strip()})
            except (TypeError, ValueError):
                continue
    return out


leaks = bugflow.leaks


# The fixer's whole prompt to its reviewer subagent (SKILL.md's step 4b), naming the review's prompt file: `self`
# prints it, and not_the_reviewers takes the review only from a reviewer started with it. Here alone, so the two
# can't drift apart.
REVIEWER_TASK = "Review the change as {prompt} says: read it first, and follow it exactly."
# The label of each rating (rate); a PR has one of them.
RISK_LABELS = {"high": "risk-high", "low": "risk-low", "sensitive": bugflow.SENSITIVE}
RISK_LIMIT = 20000  # characters of the risk check's analysis posted; GitHub takes 65536 in a comment


def rate(answer):
    """(low, sensitive or high, the analysis to post): the risk check's answer, made high when it's missing or unclear;
    as the Review workflow's "Decide the risk" step."""
    lines = answer.strip().splitlines()
    word = re.sub(r"[\s*`]", "", lines[0] if lines else "").lower()
    body = "\n".join(lines[1:]).strip()[:RISK_LIMIT]
    if word == "low":
        return "low", body
    if word in ("sensitive", "sensitivearea") and body:
        return "sensitive", body
    if word != "high" or not body:
        body = ("- The risk check didn't give a clear answer.\n\n" + body).strip()
    return "high", body


def marks(cfg):
    """Where the done-<sha> and failed-<sha> marks go: the repo's state directory, which bugflow.py reads."""
    path = os.path.join(bugflow.state_dir(cfg), "reviews")
    os.makedirs(path, exist_ok=True)
    return path


def fail(cfg, meta, why):
    """A review that didn't get posted: counted (twice, and it's the owner's), with an error status."""
    with open(os.path.join(marks(cfg), f"failed-{meta['sha']}"), "a") as f:
        f.write(why + "\n")
    try:
        set_status(cfg, meta["sha"], "error", "The local review didn't finish: comment /review")
    except RuntimeError:
        pass
    return f"failed {why}"


def post_inline(cfg, meta, comments):
    """Posts the comments that fall on the diff's lines as one review; returns the ones it couldn't place."""
    if not comments:
        return []
    marked = [{"path": c["path"], "line": c["line"], "side": "RIGHT", "body": f"{c['body']}\n\n{REVIEW_MARK}"}
              for c in comments]
    review = {"commit_id": meta["sha"], "event": "COMMENT", "comments": marked,
              "body": f"{REVIEW_MARK}\nClaude's review, line by line; the summary follows."}
    try:
        gh_text("api", f"repos/{cfg.code_repo}/pulls/{meta['pr']}/reviews", "--method", "POST", "--input", "-",
                input=json.dumps(review))
        return []
    except RuntimeError:
        pass
    # One at a time, so one GitHub won't take doesn't lose the rest.
    left = []
    for c, m in zip(comments, marked):
        try:
            gh_text("api", f"repos/{cfg.code_repo}/pulls/{meta['pr']}/comments", "--method", "POST", "--input", "-",
                    input=json.dumps(dict(m, commit_id=meta["sha"])))
        except RuntimeError:
            left.append(c)
    return left


def summary_text(cfg, summary, off, sha, own=False, again=False):
    text = re.sub(r"(?m)^\s*\*\*Reviewed:\*\*.*\n?", "", summary).strip()
    if SUMMARY not in text:
        text = f"{SUMMARY}\n{text}"
    if off:
        text += f"\n{bugflow.OFF_DIFF}\n" + "\n".join(
            f"- `{c['path']}:{c['line']}`: {c['body'].replace(chr(10), ' ')}" for c in off)
    if own:
        # SELF_MARK: the fixer has weighed these findings already, so they don't start another run of it.
        # REREVIEWED_MARK: a re-review of the same commit, or after the PR's title or description changed, which
        # waits for the owner's 👍 (bugflow.thumbs_wait).
        note = (f"{bugflow.REREVIEWED_MARK}\n_A re-review after the fixer changed the PR's description or "
                "screenshots, or no code at all, for its last review's findings: the fixer writes that text, so it "
                f"waits for {cfg.owner_name}'s 👍._\n\n" if again else "")
        return (f"{REVIEW_MARK}\n{SELF_MARK}\n{text}\n**Reviewed:** `{sha}`\n\n{note}"
                f"_Reviewed in the bug fixer's session before it pushed, by a reviewer that read only the change; the "
                f"fixer fixed what it judged worth fixing first, and the risk check ran on its own on "
                f"{cfg.owner_name}'s Mac. Comment `/review` for the Review workflow's._\n")
    # In place of the fixer's own review, which read the PR's title or description before the fixer changed it
    # (prepare's `retold`): held as that review's re-review would have been.
    note = (f"{bugflow.REREVIEWED_MARK}\n_The bug fixer changed the PR's title or description after its own review "
            f"read it, so this review is of the text as it is now; the fixer writes that text, so it waits for "
            f"{cfg.owner_name}'s 👍._\n\n" if again else "")
    return (f"{REVIEW_MARK}\n{text}\n**Reviewed:** `{sha}`\n\n{note}"
            f"_Reviewed on {cfg.owner_name}'s Mac by bugflow after each push from the bug fixer; comment `/review` "
            "for the Review workflow's._\n")


def after_rating(cfg, fixer, rating):
    """What the risk comment says happens next: as the Review workflow's "Decide the risk" step."""
    if not fixer:
        return "For information: only the bug fixer's PRs merge by themselves."
    if rating == "low":
        return ("If Claude's review says it looks good to merge, with no findings, it's merged automatically once its "
                f"checks pass, unless it changes what's on screen (then it waits for {cfg.owner_name}'s 👍), or it changes `.github/` or "
                "deletes or skips a test (add the `hold` label to stop that).")
    return f"It waits for {cfg.owner_name} to merge."


def held(cfg, number, issue, branch, thumbs=False):
    """Why the fix in PR `number` (from `branch`), for issue `issue`, needs the owner to merge it (a branch that isn't
    this issue's, a fix of a main that didn't build, one of an issue the owner never approved in a comment, unless the
    merge rests on their 👍 on the PR anyway, `thumbs`, or bugflow.guarded), after labeling it `hold` and saying so; None
    when it doesn't. Asked before it merges and before it's offered for the owner's 👍. The label keeps every merge path
    off it, and puts it with the owner's to merge."""
    found = bugflow.issue_view(cfg.bugs_repo, issue, comments=True, read=gh)
    own = f"claude/{cfg.issue_prefix}-{issue}-"
    if not (branch or "").startswith(own):
        # The fixer names every fix's branch for its issue and source (bug-N, or issue-N for the code repo's own
        # issues): one that isn't may be another source's #N, which no merge here should touch.
        why = f"its branch `{branch}` isn't a fix for {cfg.ref(issue)} (`{own}…`)"
    elif bugflow.BROKEN in {label["name"] for label in found.get("labels") or []}:
        # Filed approved by the app updates, not by the owner: nobody has said yes to this work, so a person merges it.
        why = f"it fixes a main that didn't build (`{bugflow.BROKEN}`), work no person approved"
    else:
        files = [f for page in gh("api", f"repos/{cfg.code_repo}/pulls/{number}/files", "--paginate", "--slurp")
                 for f in page]
        why = bugflow.guarded(files)
        never = None if why or thumbs else bugflow.unapproved(cfg, found, read=gh)
        if never:
            why = f"{cfg.owner_name} never approved {cfg.ref(never)} with a 👍 or `/approve` there"
    if not why:
        return None
    gh_text("pr", "edit", number, "--repo", cfg.code_repo, "--add-label", "hold")
    gh_text("pr", "comment", number, "--repo", cfg.code_repo, "--body-file", "-",
            input=f"{REVIEW_MARK}\n### ✋ Not merging automatically\nThis fix's review looks good, but {why}: that's "
                  f"for {cfg.owner_name} to merge, not bugflow. Labeled `hold`; merge it by hand if it's right.\n")
    return f"held: {why}"


def block_on_shots(cfg, number, labels, fixer):
    """Labels PR `number` (with `labels` now) `needs-screenshots` and says on it that before and after screenshots are
    all it waits for, and what to do; nothing when it has the label already, so it's said once."""
    if bugflow.NO_SCREENSHOTS in labels:
        return
    # A repo set up before the label existed may not have it, and gh refuses a label that isn't there.
    try:
        gh_text("label", "create", bugflow.NO_SCREENSHOTS, "--repo", cfg.code_repo, "--color", "d93f0b", "--description",
                f"Blocked: changes what's on screen, needs before/after screenshots; waits for {cfg.owner_name}")
    except (RuntimeError, subprocess.TimeoutExpired):
        pass  # there already
    gh_text("pr", "edit", number, "--repo", cfg.code_repo, "--add-label", bugflow.NO_SCREENSHOTS)
    gh_text("pr", "comment", number, "--repo", cfg.code_repo, "--body-file", "-",
            input=f"{REVIEW_MARK}\n### ⛔ {bugflow.SHOTS_BLOCKED}\nThis changes what's on screen, and its description "
                  "doesn't show that in a before and an after (two images or recordings, with \"Before\" and "
                  "\"After\" as a line above each, a table's headings, or in their alt text or file names). That's what "
                  "blocks it, and it waits for "
                  + (f"{cfg.owner_name}: reply here with how to take them (what sample data to add, say) and the bug "
                     "fixer does, or 👍 to go ahead without them.\n" if fixer else
                     f"{cfg.owner_name}: add them to the description, then comment `/review`. Test data that doesn't "
                     "cover the case isn't a reason to leave them out: add to it.\n"))


def keep_unfinished(cfg, left):
    """Keeps what's left to post of a review after its summary, for bugflow.unfinished."""
    marks(cfg)   # makes the directory
    path = bugflow.unfinished_file(cfg, left["sha"])
    write(path + ".new", json.dumps(left))
    os.replace(path + ".new", path)


def drop_unfinished(cfg, sha):
    try:
        os.remove(bugflow.unfinished_file(cfg, sha))
    except FileNotFoundError:
        pass


def finish_review(cfg, left):
    """Posts the rest of a review whose summary is up (`left`, keep_unfinished's): its status, then the risk rating's
    label and comment, the comment last, so once it's there the rest is. Returns the rating."""
    repo, number, sha, fixer = cfg.code_repo, left["pr"], left["sha"], left["fixer"]
    set_status(cfg, sha, left["state"], left["said"])
    # Every PR reviewed here is rated, as in the Review workflow; only the fixer's merge on it.
    rating, reasons = rate(left["answer"])
    label = RISK_LABELS[rating]
    others = ",".join(name for name in RISK_LABELS.values() if name != label)
    try:
        # A repo labeled before there was this label has none, and gh refuses to add or remove a label the repo hasn't
        # got. Fails when it's there already.
        gh_text("label", "create", bugflow.SENSITIVE, "--repo", repo, "--color", "fbca04", "--description",
                f"Risk check: no real problem found, but in a sensitive area; waits for {cfg.owner_name}")
    except (RuntimeError, subprocess.TimeoutExpired):
        pass
    try:
        insist("pr", "edit", number, "--repo", repo, "--add-label", label, "--remove-label", others)
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        # The fixer's PR can't merge without its label; on anyone else's (one missing the `fixer` label, most likely
        # in a repo without bugflow's labels) the rest still goes on, as in the Review workflow.
        if fixer:
            raise
        print(f"review.py: couldn't label PR #{number} {label}: {error}", file=sys.stderr)
    insist("pr", "comment", number, "--repo", repo, "--body-file", "-", landed=lambda: rated_since(cfg, left),
           input=f"{REVIEW_MARK}\n### 🛡 Risk (Claude): {'sensitive area' if rating == 'sensitive' else rating}\n{reasons}"
           + f"\n\n{after_rating(cfg, fixer, rating)}\n**Checked:** `{sha}`\n")
    drop_unfinished(cfg, sha)
    return rating


def rated_since(cfg, left):
    """Whether the PR has a risk rating of the commit since its review: this one, or a later review's."""
    return posted_since(cfg, left["pr"], left["since"], lambda c: bugflow.RISK in body(c) and any(
        left["sha"].startswith(found) for found in bugflow.CHECKED.findall(body(c))))


def finish_later(cfg, issue):
    """Posts what a dropped connection left of the review of issue `issue`'s open fix PR (the runner's finish job), and
    says what it did in a line. A failure that isn't a blip or a rate limit counts: after bugflow.FINISH_TRIES it's the
    owner's."""
    number, pr, _, _ = fix_pr_view(cfg, issue)
    left = bugflow.unfinished(cfg, pr["headRefOid"]) if number else None
    if not left:
        return f"{cfg.ref(issue)}: nothing left to post"
    summaries = [c for c in pr["comments"] if bugflow.is_summary(cfg.owner, c)]
    if not summaries or not bugflow.by_owner(cfg.owner, summaries[-1]):
        # The Review workflow has reviewed it since (a `/review`): its status and rating are the ones that count.
        drop_unfinished(cfg, left["sha"])
        return f"{cfg.ref(issue)}: PR #{number} has a later review"
    if rated_since(cfg, left):
        drop_unfinished(cfg, left["sha"])
        return f"{cfg.ref(issue)}: PR #{number} already has its risk rating"
    try:
        rating = finish_review(cfg, left)
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        if not blip(error) and not bugflow.RATE_LIMITED.search(str(error)):
            keep_unfinished(cfg, dict(left, tries=left["tries"] + 1))
        raise
    return f"{cfg.ref(issue)}: posted PR #{number}'s risk rating ({rating})"


def post(cfg, d):
    meta = json.loads(read(os.path.join(d, "meta.json")))
    try:
        return post_review(cfg, d, meta)
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        # Once the summary is up, the review stands: what's left of it (its status, the risk rating) is kept, and the
        # runner's finish job posts it at a later check (bugflow.unfinished).
        if meta.get("posted"):
            return f"left couldn't finish after posting the review: {error}"
        # Counted, so a GitHub that keeps refusing doesn't start a review at every check.
        return fail(cfg, meta, f"couldn't post: {error}")
    finally:
        git(cfg.checkout, "worktree", "remove", "--force", os.path.join(d, "head"), check=False)
        git(cfg.checkout, "update-ref", "-d", f"refs/bugflow/pr-{meta['pr']}", check=False)


def post_review(cfg, d, meta):
    repo, number, sha = cfg.code_repo, meta["pr"], meta["sha"]
    summary = read(os.path.join(d, "review", "summary.md")).strip()
    said = verdict(summary)
    if not said:
        return fail(cfg, meta, "the review wrote no summary with a verdict")
    comments = findings(os.path.join(d, "review", "comments.json"))
    answer = read(os.path.join(d, "risk", "risk.md")).strip()
    if leaks("\n".join([summary, json.dumps(comments), answer])):
        return fail(cfg, meta, "the answer looked like it held a token or key, so nothing was posted")

    looks_good = said.lower().startswith("looks good")
    # Anyone else's PR with no before and after of what it changes on screen fails its status, as in the Review workflow.
    # The fixer's keeps the verdict: the runner merges it by its own rules (bugflow.shots_wait).
    # Read before anything is posted, so a GitHub that refuses leaves nothing a retry would post twice.
    blocked = None
    if looks_good and not meta["fixer"]:
        pr = gh("pr", "view", number, "--repo", repo, "--json", "body,labels")
        labels = {label["name"] for label in pr["labels"]}
        screen = bugflow.screen_said({"body": summary})
        labeled = bugflow.NO_SCREENSHOTS in labels
        if not bugflow.shows_before_after(pr.get("body")) and (screen or (labeled and screen is None)):
            blocked = labels
        elif labeled:  # shown now, or no longer a change on screen
            try:
                gh_text("pr", "edit", number, "--repo", repo, "--remove-label", bugflow.NO_SCREENSHOTS)
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                print(f"review.py: couldn't take {bugflow.NO_SCREENSHOTS} off PR #{number}: {error}", file=sys.stderr)

    lines = diff_lines(read(os.path.join(d, "in", "diff.patch")))
    on = [c for c in comments if c["line"] in lines.get(c["path"], ())]
    off = [c for c in comments if c not in on] + post_inline(cfg, meta, on)
    posted = summary_text(cfg, summary, off, sha, meta.get("self"), meta.get("again"))
    # What follows the summary is kept before it's posted: a summary that got there though nothing said so has its rest
    # posted by the finish job, and one that didn't is reviewed again (open_pr_work looks for the summary first).
    since = time.time()
    left = {"pr": number, "sha": sha, "fixer": meta["fixer"], "since": since, "answer": answer, "tries": 0,
            "state": "success" if looks_good and blocked is None else "failure",
            "said": said if blocked is None else bugflow.SHOTS_BLOCKED}
    keep_unfinished(cfg, left)
    # Over REST, so it's up though GraphQL's limit is used up: the rest then waits for the finish job, where a summary
    # refused would have the whole review, and its risk check, done again.
    insist("api", f"repos/{repo}/issues/{number}/comments", "-F", "body=@-", "--silent", input=posted,
           landed=lambda: posted_since(cfg, number, since, lambda c: bugflow.reviewed(cfg.owner, [c], sha)))
    write(os.path.join(marks(cfg), f"done-{sha}"), said + "\n")
    meta["posted"] = True
    write(os.path.join(d, "findings.md"), summary + "\n\nInline comments:\n" + "\n".join(
        f"- `{c['path']}:{c['line']}`: {c['body']}" for c in comments) + ("\n" if comments else "(none)\n"))

    rating = finish_review(cfg, left)

    if not looks_good:
        # The fixer's own: it weighed them before pushing, and the PR is the owner's now (bugflow.open_pr_work).
        return "left findings the fixer weighed before pushing" if meta.get("self") else f"findings {meta['rounds']}"
    if blocked is not None:
        block_on_shots(cfg, number, blocked, False)
        return "left blocked: it needs before/after screenshots"
    if not meta["fixer"]:
        return "left not the fixer's"
    if rating != "low":
        return "left sensitive area" if rating == "sensitive" else "left high risk"
    pr = gh("pr", "view", number, "--repo", repo, "--json",
            "headRefOid,headRefName,state,body,mergeable,labels,commits,comments,reviews,statusCheckRollup")
    inline = [c for page in gh("api", f"repos/{repo}/pulls/{number}/comments", "--paginate", "--slurp") for c in page]
    if pr["headRefOid"] != sha:
        return "left pushed again since the review"
    wait = bugflow.thumbs_wait({label["name"] for label in pr["labels"]}, {"body": posted}, pr.get("body"))
    # What's for the owner to merge is held first, so it's never offered for a 👍 that couldn't merge it.
    try:
        hold = held(cfg, number, meta["issue"], pr.get("headRefName"), thumbs=bool(wait))
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        return f"left couldn't vet its changes: {error}"
    if hold:
        return f"left {hold}"
    # Something on screen, or a finding, waits for the owner's 👍 (the runner's ask job says so on the PR). The summary
    # was just posted, so no 👍 can be newer than it yet: a 👍 merges it through the merge job.
    if wait:
        return "left " + {"screenshots": "blocked: it changes what's on screen, but has no before/after screenshots",
                          "findings": f"waiting for {cfg.owner_name}'s 👍: its review looks good but lists findings",
                          "screen": f"waiting for {cfg.owner_name}'s 👍: it changes what's on screen",
                          "again": f"waiting for {cfg.owner_name}'s 👍: its review followed a change to its "
                                   "description, or no code change",
                          "unsure": f"waiting for {cfg.owner_name}'s 👍: the review didn't say whether it changes what's "
                                    "on screen"}[wait]
    why = bugflow.merge_blocker(cfg.owner, pr, inline)
    if why:
        return f"left {why}"
    # Only the commit that was reviewed and rated: a newer push gets its own review.
    try:
        gh_text("pr", "merge", number, "--repo", repo, "--merge", "--match-head-commit", sha)
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        return f"left couldn't merge: {error}"
    try:
        gh_text("pr", "comment", number, "--repo", repo, "--body-file", "-",
                input=f"{REVIEW_MARK}\nMerged automatically: {merged_why(cfg, False)} (`{sha[:7]}`).\n")
    except (RuntimeError, subprocess.TimeoutExpired):
        return "merged (its note didn't post)"
    return "merged"


def reactions(cfg, number):
    """PR `number`'s reactions, for bugflow.approved."""
    return [r for page in gh("api", f"repos/{cfg.code_repo}/issues/{number}/reactions", "--paginate", "--slurp")
            for r in page]


def merged_why(cfg, thumbs):
    """What the note after an automatic merge says it was."""
    if thumbs:
        return f"a low-risk fix from the bug fixer whose review looks good to merge, with {cfg.owner_name}'s 👍"
    return "a low-risk fix from the bug fixer whose review looks good to merge"


def fix_pr_view(cfg, issue):
    """(number, pr, inline, reactions) for issue `issue`'s open fix PR, as merge_state wants them; number None when
    the issue names none."""
    number = bugflow.fix_pr(cfg, {"comments": bugflow.issue_comments(cfg.bugs_repo, issue, gh)})
    if not number:
        return None, None, None, None
    pr = gh("pr", "view", number, "--repo", cfg.code_repo, "--json",
            "headRefOid,headRefName,state,body,mergeable,labels,commits,comments,reviews,statusCheckRollup,author,"
            "isCrossRepository")
    inline = [c for page in gh("api", f"repos/{cfg.code_repo}/pulls/{number}/comments", "--paginate", "--slurp")
              for c in page]
    return number, pr, inline, reactions(cfg, number)


def merge_later(cfg, issue):
    """Merges issue `issue`'s open fix PR if bugflow.merge_ready says so (the runner's merge job, in either review
    mode: a fix whose review, here or the Review workflow's, found its checks still running, or one the owner gave a
    👍), and says what happened in a line."""
    number, pr, inline, liked = fix_pr_view(cfg, issue)
    if not number:
        return f"{cfg.ref(issue)}: no fix PR to merge"
    if not bugflow.merge_ready(cfg, pr, inline, liked):
        why = bugflow.merge_blocker(cfg.owner, pr, inline) or ("not a low-risk fix whose review of its last commit "
                                                               "looks good, with nothing on screen and no "
                                                               "findings, or a 👍 since")
        return f"{cfg.ref(issue)}: left PR #{number}: {why}"
    thumbs = bugflow.approved(cfg, pr, liked)
    hold = held(cfg, number, issue, pr.get("headRefName"), thumbs)
    if hold:
        return f"{cfg.ref(issue)}: left PR #{number}: {hold}"
    sha = pr["headRefOid"]
    # Only the commit that was reviewed, rated and checked.
    gh_text("pr", "merge", number, "--repo", cfg.code_repo, "--merge", "--match-head-commit", sha)
    gh_text("pr", "comment", number, "--repo", cfg.code_repo, "--body-file", "-",
            input=f"{REVIEW_MARK}\nMerged automatically: {merged_why(cfg, thumbs)}, once "
                  f"its checks passed (`{sha[:7]}`).\n")
    return f"{cfg.ref(issue)}: merged PR #{number} ({sha[:7]})"


def ask(cfg, issue):
    """Labels issue `issue`'s open fix PR `awaiting-approval` when bugflow.merge_state finds it ready but for the
    owner's 👍, saying on it what to look at and how to approve; takes the label off one no longer so (a push since,
    or merged by hand). Says what it did in a line (the runner's ask job)."""
    number, pr, inline, liked = fix_pr_view(cfg, issue)
    if not number:
        return f"{cfg.ref(issue)}: no fix PR"
    labels = {label["name"] for label in pr["labels"]}
    state = bugflow.merge_state(cfg, pr, inline, liked)
    waits = state == "thumbs"
    if waits == (bugflow.AWAITING in labels):
        # A 👍 that came while a session was going: said so, to give another (once no session is going, when one counts).
        told = state in ("thumbs", "hold") and tell_uncounted(cfg, issue, number, pr, liked)
        if not told and (bugflow.NO_SCREENSHOTS not in labels
                         and bugflow.shots_wait(cfg, dict(pr, reactions=liked), True) == "owner"):
            block_on_shots(cfg, number, labels, True)
            return f"{cfg.ref(issue)}: PR #{number} blocked: it needs before/after screenshots"
        return told or f"{cfg.ref(issue)}: PR #{number} already labeled as it should be"
    if not waits:
        gh_text("pr", "edit", number, "--repo", cfg.code_repo, "--remove-label", bugflow.AWAITING)
        return f"{cfg.ref(issue)}: PR #{number} no longer waits for a 👍: took {bugflow.AWAITING} off"
    # One that's the owner's to merge (held labels it `hold` and says why) isn't offered for a 👍 that couldn't merge it.
    hold = held(cfg, number, issue, pr.get("headRefName"), thumbs=True)
    if hold:
        return f"{cfg.ref(issue)}: PR #{number} not labeled {bugflow.AWAITING}: {hold}"
    # A repo set up before the label existed may not have it, and gh refuses a label that isn't there.
    try:
        gh_text("label", "create", bugflow.AWAITING, "--repo", cfg.code_repo, "--color", "5319e7", "--description",
                "Ready but for the owner's 👍, which merges it")
    except RuntimeError:
        pass  # there already
    gh_text("pr", "edit", number, "--repo", cfg.code_repo, "--add-label", bugflow.AWAITING)
    summaries = [c for c in pr["comments"] if bugflow.is_summary(cfg.owner, c)]
    # Said once per head: a label that came off and goes back on (its state read differently between two checks) adds
    # no second comment. Since the head's first review, as bugflow.approved counts a 👍.
    of_head = [c for c in summaries if bugflow.reviewed(cfg.owner, [c], pr["headRefOid"])] or summaries[-1:]
    if any(WAITING in body(c) and bugflow.from_review(cfg.owner, c)
           and bugflow.when(c["createdAt"]) > bugflow.when(of_head[0]["createdAt"]) for c in pr["comments"]):
        return f"{cfg.ref(issue)}: PR #{number} labeled {bugflow.AWAITING} again (already said so for this commit)"
    what = {"screen": "It changes what's on screen: check the before and after screenshots in its description.",
            "again": "Its review followed the bug fixer's change to its description or screenshots (or no code "
                     "change) for an earlier review's findings: check what the review closed, and the screenshots if "
                     "it has any.",
            "findings": "Claude's review looks good but lists findings, or doesn't say there are none: read them.",
            }.get(bugflow.thumbs_wait(labels, summaries[-1], pr.get("body")),
                  "The review didn't say whether it changes what's on screen: check whether it does, and that it's "
                  "right.")
    gh_text("pr", "comment", number, "--repo", cfg.code_repo, "--body-file", "-",
            input=f"{REVIEW_MARK}\n{WAITING} {cfg.owner_name}'s 👍\n{what} Claude's review looks good and "
                  "its checks have passed. React 👍 to the PR, or comment just 👍, and bugflow merges it within a few "
                  "minutes; anything else you comment goes back to the bug fixer. A push after your 👍 needs another, and so "
                  "does a 👍 given while a bugflow session on this Mac, for this repo or another, did something that "
                  "could post one (a session posts as you, so bugflow can't tell them apart): bugflow says so here when "
                  "that happens.\n")
    labeled = f"{cfg.ref(issue)}: PR #{number} labeled {bugflow.AWAITING}"
    told = tell_uncounted(cfg, issue, number, pr, liked, checked=True)
    return f"{labeled}; {told}" if told else labeled


def tell_uncounted(cfg, issue, number, pr, liked, checked=False):
    """Says on issue `issue`'s fix PR `number` that the owner's latest 👍 didn't count, when bugflow.uncounted finds
    one, and to give another; the line for the runner's log, or None. One that's the owner's to merge (held, unless
    `checked` already) is held instead: no 👍 would merge it."""
    at = bugflow.uncounted(cfg, pr, liked)
    if not at:
        return None
    hold = None if checked else held(cfg, number, issue, pr.get("headRefName"), thumbs=True)
    if hold:
        return f"{cfg.ref(issue)}: PR #{number} {hold}"
    gh_text("pr", "comment", number, "--repo", cfg.code_repo, "--body-file", "-",
            input=f"{REVIEW_MARK}\n{bugflow.UNCOUNTED}\nYour 👍 at {at.astimezone():%b %d, %H:%M %Z} came while a bugflow "
                  "session was going on this Mac, for this repo or another (or within a minute of one), that may have "
                  "posted a 👍 itself (its log shows a command that could, or there's no log to tell), so it didn't "
                  "count: a session posts as you, so bugflow can't tell your 👍 from one it made. None like it is going "
                  "now: give another 👍 and bugflow merges it within a few minutes.\n")
    return f"{cfg.ref(issue)}: said on PR #{number} that {cfg.owner_name}'s 👍 didn't count"


# -------------------------------------------------------------------------------------------------------------- main

def main(argv):
    commands = ("prepare", "post", "merge", "ask", "finish", "self")
    if len(argv) < 4 or argv[1] not in commands or (argv[1] == "prepare" and len(argv) < 5):
        print(__doc__, file=sys.stderr)
        return 64
    try:
        cfg = bugflow.load(argv[2])
        # Each acts on one issue's fix PR: with two sources, which repo's #N must be said (bin/bugflow's passes export
        # it), never taken to be the bug repository's. The self-review reads only the worktree.
        if argv[1] != "self" and len(cfg.sources) > 1 and not os.environ.get("BUGFLOW_SOURCE"):
            raise bugflow.ConfigError(f"bugflow.json has {' and '.join(cfg.sources)} sources: set BUGFLOW_SOURCE "
                                      f"to say which one's #{argv[3]} this is")
        if argv[1] in ("merge", "ask", "finish"):
            print({"merge": merge_later, "ask": ask, "finish": finish_later}[argv[1]](cfg, int(argv[3])))
            return 0
        if not cfg.local_review:
            print("review.local is off in bugflow.json on main", file=sys.stderr)
            return 1
        if argv[1] == "self":
            try:
                print(self_review(cfg, argv[2], argv[3], argv[4] if len(argv) > 4 else None))
            except Skip as why:
                print(f"bugflow: can't review it yet: {why}", file=sys.stderr)
                return 1
        elif argv[1] == "prepare":
            try:
                print(prepare(cfg, int(argv[3]), argv[4], argv[5] if len(argv) > 5 else None))
            except Skip as why:
                print(f"{cfg.ref(argv[3])}: nothing to review: {why}", file=sys.stderr)
                return 1
        else:
            print(post(cfg, argv[3]))
        return 0
    except bugflow.ConfigError as error:
        print(f"bugflow: {error}", file=sys.stderr)
        return 3
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        print(f"review.py: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
