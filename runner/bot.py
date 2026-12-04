"""bugflow's bot: the owner's GitHub App, which the fixer, the local review and the shipit skill post as, so GitHub
counts their PRs, comments and merges as the bot's and doesn't email the owner about each one (it emails a PR's author
about every comment, review and merge on it). bin/bugflow calls it.

  bot.py setup <app-id> <private-key.pem>
        checks the App's ID and key with GitHub, keeps the key in the keychain item $BUGFLOW_BOT_KEYCHAIN_ITEM
        (default bugflow-github-app) and the App's ID and name in $BUGFLOW_HOME/bot.json. The .pem can be deleted after
  bot.py status [<checkout>…]
        the App set up here, and for each checkout whether the bot posts there: its bugflow.json on main names the App
        (`"bot": "<its name>"`) and the App is installed on its code and bug repos
  bot.py login <dir> <checkout>
        for the runner: a gh config directory in <dir> (GH_CONFIG_DIR) logged in as the bot, for the checkout's code
        and bug repos alone, with at least half an hour left on its token (the runner calls it again every ten
        minutes while sessions run: a token lasts an hour, a fix can take two). Prints the bot's login. Exit 1 when the
        repo's bugflow.json names no bot, 2 when it names one this Mac can't act as (said on stderr)
  bot.py ready
        exit 0 (printing the bot's login) when the shipit skill should open and update PRs in the current checkout as
        the bot, 1 when not (why on stderr)
  bot.py gh <gh arguments…>
        runs gh as the bot for the current checkout's code repo (only that repo): what shipit runs for `gh pr create`,
        `gh pr comment`, `gh pr edit` and `gh pr merge --auto`, so the token never shows

A token is an installation token for the App: an hour long, for the named repos only, with the App's permissions
(see the README). Tokens are cached in $BUGFLOW_HOME/bot/ (mode 0600) until they have under half an hour left. The JWT that asks for one is signed with
`openssl`. Python 3.9, no packages.
"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bugflow  # noqa: E402

API = os.environ.get("BUGFLOW_GITHUB_API", "https://api.github.com")
KEYCHAIN_ITEM = os.environ.get("BUGFLOW_BOT_KEYCHAIN_ITEM", "bugflow-github-app")
# A token with less than this left is replaced: the runner renews every ten minutes, so a session's never has under
# twenty left.
FRESH_FOR = 30 * 60


class BotError(Exception):
    pass


def home():
    return os.environ.get("BUGFLOW_HOME") or os.path.expanduser("~/.claude/bugflow")


def settings_path():
    return os.path.join(home(), "bot.json")


def settings():
    """The App set up on this Mac ({"app_id", "slug"}), or None."""
    try:
        with open(settings_path()) as f:
            found = json.load(f)
    except (FileNotFoundError, ValueError):
        return None
    return found if isinstance(found, dict) and found.get("app_id") and found.get("slug") else None


def login_of(slug):
    return f"{slug}[bot]"


# ------------------------------------------------------------------------------------------------------------- keys

def read_key():
    """The App's private key (PEM text): from the file $BUGFLOW_BOT_KEY_FILE when set (tests, and Macs without a
    keychain item), else the keychain, where `setup` keeps it base64-encoded (the keychain hands back a value with
    newlines as hex)."""
    path = os.environ.get("BUGFLOW_BOT_KEY_FILE")
    if path:
        with open(path) as f:
            return f.read()
    out = subprocess.run(["security", "find-generic-password", "-a", os.environ.get("USER", ""), "-s", KEYCHAIN_ITEM,
                          "-w"], capture_output=True, text=True)
    if out.returncode != 0:
        raise BotError(f"no key in the keychain item {KEYCHAIN_ITEM} (bugflow bot setup)")
    try:
        return base64.b64decode(out.stdout.strip()).decode()
    except ValueError:
        raise BotError(f"the keychain item {KEYCHAIN_ITEM} doesn't hold a key bugflow stored")


def store_key(pem):
    if os.environ.get("BUGFLOW_BOT_KEY_FILE"):
        return
    encoded = base64.b64encode(pem.encode()).decode()
    out = subprocess.run(["security", "add-generic-password", "-U", "-a", os.environ.get("USER", ""), "-s",
                          KEYCHAIN_ITEM, "-w", encoded], capture_output=True, text=True)
    if out.returncode != 0:
        raise BotError(f"couldn't keep the key in the keychain: {out.stderr.strip()[:200]}")


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def jwt(app_id, pem, now=None):
    """The App's JWT (RS256): ten minutes, back-dated one for clock drift, as GitHub asks. The key goes to openssl on
    its stdin, never to disk."""
    now = int(time.time() if now is None else now)
    head = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = b64url(json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}, separators=(",", ":")).encode())
    signing = f"{head}.{claims}"
    with tempfile.NamedTemporaryFile("w", delete=False) as f:
        f.write(signing)
    try:
        out = subprocess.run(["openssl", "dgst", "-sha256", "-binary", "-sign", "/dev/stdin", f.name],
                             input=pem.encode(), capture_output=True)
    finally:
        os.unlink(f.name)
    if out.returncode != 0 or not out.stdout:
        raise BotError(f"openssl couldn't sign with the App's key: {out.stderr.decode(errors='replace').strip()[:200]}")
    return f"{signing}.{b64url(out.stdout)}"


# ----------------------------------------------------------------------------------------------------------- GitHub

def api(method, path, token, body=None):
    """GitHub's REST API, with a JWT or a token (both go as Bearer). Raises BotError with GitHub's message."""
    request = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {token}",
                                              "Accept": "application/vnd.github+json",
                                              "X-GitHub-Api-Version": "2022-11-28",
                                              "User-Agent": "bugflow"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        try:
            message = json.loads(error.read()).get("message", "")
        except ValueError:
            message = ""
        raise BotError(f"GitHub said {error.code} to {method} {path}{': ' + message if message else ''}")
    except (urllib.error.URLError, OSError) as error:
        raise BotError(f"couldn't reach GitHub: {error}")


def split(repos):
    """(owner, [names]) for repos under one account: one installation token covers only one account's repos."""
    owners = {repo.split("/")[0] for repo in repos}
    if len(owners) != 1:
        raise BotError(f"{', '.join(sorted(repos))} aren't under one account: one App token can't cover them")
    return owners.pop(), sorted({repo.split("/")[1] for repo in repos})


def mint(app, pem, repos):
    """A new installation token for `repos` (owner/name each): {"token", "expires_at"}."""
    owner, names = split(repos)
    key = jwt(app["app_id"], pem)
    try:
        installation = api("GET", f"/repos/{owner}/{names[0]}/installation", key)
    except BotError as error:
        raise BotError(f"the App {app['slug']} isn't installed on {owner}/{names[0]} ({error})")
    found = api("POST", f"/app/installations/{installation['id']}/access_tokens", key, {"repositories": names})
    return {"token": found["token"], "expires_at": found["expires_at"]}


def cache_path(repos):
    owner, names = split(repos)
    return os.path.join(home(), "bot", f"{owner}--{'+'.join(names)}.json")


def write_private(path, text):
    """Writes a file only this user can read, whole or not at all (concurrent runs share the cache)."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def token(repos, now=None):
    """An installation token for `repos` with at least FRESH_FOR left: the cached one, or a new one."""
    app = settings()
    if not app:
        raise BotError("no GitHub App set up on this Mac (bugflow bot setup)")
    now = time.time() if now is None else now
    path = cache_path(repos)
    try:
        with open(path) as f:
            cached = json.load(f)
        if bugflow.when(cached["expires_at"]).timestamp() - now >= FRESH_FOR:
            return cached["token"]
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    found = mint(app, read_key(), repos)
    write_private(path, json.dumps(found))
    return found["token"]


# ------------------------------------------------------------------------------------------------------- the repos

def repos_of(cfg):
    return sorted({cfg.code_repo, cfg.bugs_repo})


def check_repo(cfg):
    """The App's settings when the bot posts for this repo; raises BotError saying why not. None when the repo's
    bugflow.json names no bot (it stays the owner's)."""
    if not cfg.bot:
        return None
    app = settings()
    if not app:
        raise BotError(f"bugflow.json names the bot {cfg.bot}, but no GitHub App is set up on this Mac (bugflow bot setup)")
    if app["slug"] != cfg.bot:
        raise BotError(f"bugflow.json names the bot {cfg.bot}, but this Mac's App is {app['slug']}")
    return app


def gh_config(directory, slug, value):
    """A gh config directory logged in as the bot with `value`: gh reads it at every call, so a renewal reaches a
    session that's already running."""
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    login = login_of(slug)
    write_private(os.path.join(directory, "config.yml"), 'version: "1"\ngit_protocol: https\n')
    write_private(os.path.join(directory, "hosts.yml"),
                  f"github.com:\n    users:\n        {login}:\n            oauth_token: {value}\n"
                  f"    oauth_token: {value}\n    user: {login}\n    git_protocol: https\n")
    return login


# ------------------------------------------------------------------------------------------------------------ main

def setup(app_id, key_path):
    if not re.fullmatch(r"\d+", app_id):
        raise BotError("the App ID is the number on the App's settings page (About › App ID)")
    with open(key_path) as f:
        pem = f.read()
    if "PRIVATE KEY" not in pem:
        raise BotError(f"{key_path} isn't a private key (the .pem GitHub gave you)")
    app = api("GET", "/app", jwt(app_id, pem))
    store_key(pem)
    write_private(settings_path(), json.dumps({"app_id": int(app_id), "slug": app["slug"]}) + "\n")
    print(f"Set up {app['name']} ({login_of(app['slug'])}); its key is in the keychain item {KEYCHAIN_ITEM}.")
    print(f"Next: install it on each repo bugflow works in, and add \"bot\": \"{app['slug']}\" to its .github/bugflow.json.")


def status(checkouts):
    app = settings()
    if not app:
        print("No GitHub App set up on this Mac: everything posts as the owner (bugflow bot setup).")
        return 0
    print(f"GitHub App {app['slug']} (ID {app['app_id']}): posts as {login_of(app['slug'])}")
    for checkout in checkouts:
        try:
            cfg = bugflow.load(checkout)
        except bugflow.ConfigError as error:
            print(f"- {checkout}: {error}")
            continue
        try:
            if check_repo(cfg) is None:
                print(f"- {cfg.code_repo}: posts as {cfg.owner} (bugflow.json on main names no bot)")
                continue
            token(repos_of(cfg))
            print(f"- {cfg.code_repo}: posts as {login_of(cfg.bot)} ({', '.join(repos_of(cfg))})")
        except BotError as error:
            print(f"- {cfg.code_repo}: posts as {cfg.owner}: {error}")
    return 0


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    try:
        if command == "setup" and len(argv) == 4:
            setup(argv[2], argv[3])
            return 0
        if command == "status":
            return status(argv[2:])
        if command == "login" and len(argv) == 4:
            cfg = bugflow.load(argv[3])
            app = check_repo(cfg)
            if app is None:
                return 1
            print(gh_config(argv[2], app["slug"], token(repos_of(cfg))))
            return 0
        if command == "ready":
            cfg = bugflow.load(".")
            app = check_repo(cfg)
            if app is None:
                print("bugflow.json on main names no bot", file=sys.stderr)
                return 1
            token([cfg.code_repo])
            print(login_of(app["slug"]))
            return 0
        if command == "gh" and len(argv) > 2:
            cfg = bugflow.load(".")
            if check_repo(cfg) is None:
                raise BotError("bugflow.json on main names no bot")
            env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN")}
            env["GH_TOKEN"] = token([cfg.code_repo])
            os.execvpe("gh", ["gh", *argv[2:]], env)
    except bugflow.ConfigError as error:
        print(f"bugflow: {error}", file=sys.stderr)
        return 1 if command == "ready" else 2
    except BotError as error:
        print(f"bugflow bot: {error}", file=sys.stderr)
        return 1 if command == "ready" else 2
    except Exception as error:  # anything else (an odd answer from GitHub, a disk error) mustn't read as "no bot"
        print(f"bugflow bot: {type(error).__name__}: {error}", file=sys.stderr)
        return 1 if command == "ready" else 2
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
