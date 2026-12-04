"""Tests for runner/bot.py: python3 -m unittest discover runner (no network: GitHub's API is replaced; a throwaway
key signs the JWTs)."""
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot  # noqa: E402
import bugflow  # noqa: E402
from test_bugflow import VALUES, checkout  # noqa: E402


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class BotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.mkdtemp()
        cls.key = os.path.join(cls.keys, "app.pem")
        subprocess.run(["openssl", "genrsa", "-out", cls.key, "2048"], check=True, capture_output=True)
        cls.public = os.path.join(cls.keys, "app.pub")
        subprocess.run(["openssl", "rsa", "-in", cls.key, "-pubout", "-out", cls.public], check=True,
                       capture_output=True)

    def setUp(self):
        self.home = tempfile.mkdtemp()
        saved = {k: os.environ.get(k) for k in ("BUGFLOW_HOME", "BUGFLOW_BOT_KEY_FILE")}
        os.environ.update(BUGFLOW_HOME=self.home, BUGFLOW_BOT_KEY_FILE=self.key)

        def restore():
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.addCleanup(restore)
        self.calls = []
        self.expires = "2099-01-01T00:00:00Z"
        api = bot.api
        self.addCleanup(lambda: setattr(bot, "api", api))
        bot.api = self.fake_api

    def fake_api(self, method, path, token, body=None):
        self.calls.append((method, path, body))
        if path == "/app":
            return {"slug": "demo-bot", "name": "Demo bot"}
        if path.endswith("/installation"):
            if "/nope/" in path:
                raise bot.BotError(f"GitHub said 404 to GET {path}: Not Found")
            return {"id": 42}
        if path == "/app/installations/42/access_tokens":
            return {"token": f"ghs_token{len(self.calls)}", "expires_at": self.expires}
        raise AssertionError(path)

    def set_up_app(self):
        with contextlib.redirect_stdout(io.StringIO()):
            bot.setup("123", self.key)

    def test_jwt_is_signed_by_the_key(self):
        with open(self.key) as f:
            token = bot.jwt(123, f.read(), now=1_000_000)
        head, claims, signature = token.split(".")
        self.assertEqual(json.loads(unb64(head)), {"alg": "RS256", "typ": "JWT"})
        self.assertEqual(json.loads(unb64(claims)), {"iat": 999_940, "exp": 1_000_540, "iss": "123"})
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "sig"), "wb") as f:
                f.write(unb64(signature))
            with open(os.path.join(d, "data"), "w") as f:
                f.write(f"{head}.{claims}")
            out = subprocess.run(["openssl", "dgst", "-sha256", "-verify", self.public, "-signature",
                                  os.path.join(d, "sig"), os.path.join(d, "data")], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_setup_keeps_the_apps_name(self):
        self.set_up_app()
        self.assertEqual(bot.settings(), {"app_id": 123, "slug": "demo-bot"})
        self.assertEqual(os.stat(bot.settings_path()).st_mode & 0o777, 0o600)
        with self.assertRaises(bot.BotError):
            bot.setup("Demo", self.key)

    def test_token_is_for_the_repos_and_cached(self):
        self.set_up_app()
        first = bot.token(["me/demo", "me/demo-bugs"])
        self.assertEqual(self.calls[-1], ("POST", "/app/installations/42/access_tokens",
                                          {"repositories": ["demo", "demo-bugs"]}))
        self.assertEqual(bot.token(["me/demo-bugs", "me/demo"]), first)
        cache = bot.cache_path(["me/demo", "me/demo-bugs"])
        self.assertEqual(os.stat(cache).st_mode & 0o777, 0o600)
        # Under half an hour left: a new one.
        soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 20 * 60))
        with open(cache, "w") as f:
            json.dump({"token": "ghs_old", "expires_at": soon}, f)
        self.assertNotEqual(bot.token(["me/demo", "me/demo-bugs"]), "ghs_old")
        with self.assertRaises(bot.BotError):
            bot.token(["me/demo", "someone/else"])

    def test_no_app_no_token(self):
        with self.assertRaises(bot.BotError) as caught:
            bot.token(["me/demo"])
        self.assertIn("bugflow bot setup", str(caught.exception))

    def test_check_repo(self):
        self.assertIsNone(bot.check_repo(bugflow.load(checkout())))
        named = bugflow.load(checkout(dict(VALUES, bot="demo-bot")))
        with self.assertRaises(bot.BotError):
            bot.check_repo(named)  # no App on this Mac yet
        self.set_up_app()
        self.assertEqual(bot.check_repo(named)["slug"], "demo-bot")
        with self.assertRaises(bot.BotError) as caught:
            bot.check_repo(bugflow.load(checkout(dict(VALUES, bot="other-bot"))))
        self.assertIn("this Mac's App is demo-bot", str(caught.exception))

    def test_not_installed(self):
        self.set_up_app()
        with self.assertRaises(bot.BotError) as caught:
            bot.token(["nope/demo"])
        self.assertIn("isn't installed on nope/demo", str(caught.exception))

    def test_login_writes_a_gh_config_gh_reads(self):
        self.set_up_app()
        directory = os.path.join(self.home, "gh")
        code, out = self.main("login", directory, checkout(dict(VALUES, bot="demo-bot")))
        self.assertEqual((code, out), (0, "demo-bot[bot]\n"))
        self.assertEqual(os.stat(directory).st_mode & 0o777, 0o700)
        with open(os.path.join(directory, "hosts.yml")) as f:
            hosts = f.read()
        self.assertIn("    user: demo-bot[bot]\n", hosts)
        token = bot.token(["me/demo", "me/demo-bugs"])
        self.assertIn(f"    oauth_token: {token}\n", hosts)
        try:
            env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
            read = subprocess.run(["gh", "auth", "token"], env=dict(env, GH_CONFIG_DIR=directory),
                                  capture_output=True, text=True)
        except FileNotFoundError:
            self.skipTest("no gh")
        self.assertEqual(read.stdout.strip(), token)
        # A repo that names no bot: exit 1, nothing written; one this Mac can't act as: 2.
        self.assertEqual(self.main("login", os.path.join(self.home, "none"), checkout())[0], 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "none")))
        self.assertEqual(self.main("login", directory, checkout(dict(VALUES, bot="other-bot")))[0], 2)

    def test_an_unexpected_error_isnt_no_bot(self):
        self.set_up_app()
        bot.api = lambda *args, **kwargs: {}  # an answer with no installation id: a KeyError in mint
        repo = checkout(dict(VALUES, bot="demo-bot"))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = bot.main(["bot.py", "login", os.path.join(self.home, "gh"), repo])
        self.assertEqual(code, 2)
        self.assertIn("KeyError", err.getvalue())

    def main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = bot.main(["bot.py", *argv])
        return code, out.getvalue()


if __name__ == "__main__":
    unittest.main()
