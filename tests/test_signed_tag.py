"""Signed-tag verification: SSH allowed-signers, GPG public key, and actionable errors."""
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr

from tag_guard.__main__ import main
from tag_guard.verify import explain_signature_failure, verify, verify_signed_tag


def run(cwd, *a, env=None, input=None):
    return subprocess.run(list(a), cwd=cwd, check=True, capture_output=True, text=True, env=env, input=input).stdout.strip()


def git_version():
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.split()[2].split(".")
    return tuple(int(x) for x in out[:2])


HAVE_SSH = bool(shutil.which("ssh-keygen")) and git_version() >= (2, 34)
HAVE_GPG = bool(shutil.which("gpg"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.work = os.path.join(t, "work")
        self.home = os.path.join(t, "home")
        self.gnupg_empty = os.path.join(t, "gnupg-empty")
        os.mkdir(self.home)
        os.mkdir(self.gnupg_empty, 0o700)
        # hermetic: no user/system git config, empty gpg keyring
        self.env = dict(os.environ, HOME=self.home, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GNUPGHOME=self.gnupg_empty)
        for k in ("TAG_GUARD_ALLOWED_SIGNERS", "TAG_GUARD_GPG_PUBLIC_KEY"):
            self.env.pop(k, None)
        run(t, "git", "init", "-q", "-b", "main", self.work, env=self.env)
        for k, v in (("user.email", "dev@example.com"), ("user.name", "dev"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
            run(self.work, "git", "config", k, v, env=self.env)
        run(self.work, "git", "commit", "-q", "--allow-empty", "-m", "base", env=self.env)
        self.sha = run(self.work, "git", "rev-parse", "HEAD", env=self.env)

    def git(self, *a, env=None):
        return run(self.work, "git", *a, env=env or self.env)


@unittest.skipUnless(HAVE_SSH, "needs ssh-keygen and git >= 2.34")
class SshSignedTagTests(Base):
    def keygen(self, name):
        path = os.path.join(self.tmp.name, name)
        run(self.tmp.name, "ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", path)
        with open(path + ".pub", encoding="utf-8") as fh:
            return path, fh.read().strip()

    def sign_tag(self, tag, keypath):
        self.git("config", "gpg.format", "ssh")
        self.git("config", "user.signingkey", keypath)
        self.git("tag", "-s", "-m", "release", tag)

    def signers_file(self, name, pub):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("dev@example.com " + pub + "\n")
        return p

    def test_trusted_ssh_key_passes(self):
        key, pub = self.keygen("good")
        self.sign_tag("v1.0.0", key)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, allowed_signers=self.signers_file("allowed", pub), env=self.env)
        self.assertTrue(ok, msg)

    def test_allowed_signers_content_and_env_var(self):
        key, pub = self.keygen("good")
        self.sign_tag("v1.0.0", key)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, allowed_signers="dev@example.com " + pub, env=self.env)
        self.assertTrue(ok, msg)
        env = dict(self.env, TAG_GUARD_ALLOWED_SIGNERS=self.signers_file("allowed", pub))
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, env=env)
        self.assertTrue(ok, msg)

    def test_untrusted_ssh_key_fails_with_hint(self):
        key, _ = self.keygen("attacker")
        _, other_pub = self.keygen("maintainer")
        self.sign_tag("v1.0.0", key)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, allowed_signers=self.signers_file("allowed", other_pub), env=self.env)
        self.assertFalse(ok)
        self.assertIn("not from a key listed in the allowed-signers", msg)

    def test_no_allowed_signers_configured_gives_setup_hint(self):
        key, _ = self.keygen("good")
        self.sign_tag("v1.0.0", key)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, env=self.env)
        self.assertFalse(ok)
        self.assertIn("--allowed-signers", msg)
        self.assertIn("allowed_signers", msg)

    def test_missing_allowed_signers_file(self):
        key, _ = self.keygen("good")
        self.sign_tag("v1.0.0", key)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, allowed_signers="/nonexistent/allowed", env=self.env)
        self.assertFalse(ok)
        self.assertIn("not an existing file", msg)

    def test_verify_end_to_end_requires_signature_and_branch(self):
        key, pub = self.keygen("good")
        self.sign_tag("v1.0.0", key)
        signers = self.signers_file("allowed", pub)
        old = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.env)
        try:
            ok, msg = verify(sha=self.sha, branches=["main"], fetch=False, require_signed_tag="v1.0.0", cwd=self.work, allowed_signers=signers)
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertTrue(ok, msg)

    def test_tag_signed_but_commit_off_branch_still_fails(self):
        key, pub = self.keygen("good")
        self.git("checkout", "-q", "-b", "evil")
        self.git("commit", "-q", "--allow-empty", "-m", "evil")
        evil = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.sign_tag("v1.0.1", key)  # signed tag on main commit; verify the evil sha against main
        signers = self.signers_file("allowed", pub)
        old = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.env)
        try:
            ok, msg = verify(sha=evil, branches=["main"], fetch=False, require_signed_tag="v1.0.1", cwd=self.work, allowed_signers=signers)
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertFalse(ok)
        self.assertIn("not on main", msg)


@unittest.skipUnless(HAVE_GPG, "needs gpg")
class GpgSignedTagTests(Base):
    def make_key(self, name):
        home = os.path.join(self.tmp.name, "gnupg-" + name)
        os.mkdir(home, 0o700)
        env = dict(self.env, GNUPGHOME=home)
        run(self.tmp.name, "gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--quick-generate-key",
            f"{name} <{name}@example.com>", "default", "default", "never", env=env)
        pub = run(self.tmp.name, "gpg", "--armor", "--export", f"{name}@example.com", env=env)
        keyid = run(self.tmp.name, "gpg", "--list-keys", "--with-colons", f"{name}@example.com", env=env)
        keyid = [ln.split(":")[4] for ln in keyid.splitlines() if ln.startswith("pub")][0]
        self.addCleanup(lambda: subprocess.run(["gpgconf", "--kill", "all"], env=env, capture_output=True))
        return env, keyid, pub

    def sign_tag(self, tag, env, keyid):
        self.git("config", "user.signingkey", keyid)
        self.git("tag", "-s", "-m", "release", tag, env=env)

    def test_trusted_gpg_key_passes_from_content_and_file(self):
        env, keyid, pub = self.make_key("maintainer")
        self.sign_tag("v1.0.0", env, keyid)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, gpg_public_key=pub, env=self.env)
        self.assertTrue(ok, msg)
        path = os.path.join(self.tmp.name, "pub.asc")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(pub)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, gpg_public_key=path, env=self.env)
        self.assertTrue(ok, msg)

    def test_gpg_key_from_env_var(self):
        env, keyid, pub = self.make_key("maintainer")
        self.sign_tag("v1.0.0", env, keyid)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, env=dict(self.env, TAG_GUARD_GPG_PUBLIC_KEY=pub))
        self.assertTrue(ok, msg)

    def test_only_the_given_key_is_trusted(self):
        env_a, key_a, _ = self.make_key("attacker")
        _, _, pub_b = self.make_key("maintainer")
        self.sign_tag("v1.0.0", env_a, key_a)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, gpg_public_key=pub_b, env=self.env)
        self.assertFalse(ok)
        self.assertIn("--gpg-public-key", msg)

    def test_unknown_key_with_empty_keyring_gives_setup_hint(self):
        env, keyid, _ = self.make_key("maintainer")
        self.sign_tag("v1.0.0", env, keyid)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, env=self.env)
        self.assertFalse(ok)
        self.assertIn("not in the keyring", msg)
        self.assertIn("gpg-public-key", msg)

    def test_garbage_public_key_is_reported(self):
        env, keyid, _ = self.make_key("maintainer")
        self.sign_tag("v1.0.0", env, keyid)
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, gpg_public_key="not a key at all", env=self.env)
        self.assertFalse(ok)
        self.assertIn("could not import gpg-public-key", msg)


class SignedTagBasicsTests(Base):
    def test_lightweight_tag_gives_clear_error(self):
        self.git("tag", "v1.0.0")
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, env=self.env)
        self.assertFalse(ok)
        self.assertIn("lightweight", msg)
        self.assertIn("git tag -s", msg)

    def test_unsigned_annotated_tag(self):
        self.git("tag", "-a", "-m", "release", "v1.0.0")
        ok, msg = verify_signed_tag("v1.0.0", cwd=self.work, env=self.env)
        self.assertFalse(ok)
        self.assertIn("not signed", msg)

    def test_missing_tag(self):
        ok, msg = verify_signed_tag("v9.9.9", cwd=self.work, env=self.env)
        self.assertFalse(ok)
        self.assertIn("not found", msg)
        self.assertIn("git fetch", msg)

    def test_explain_messages(self):
        cases = {
            "error: gpg.ssh.allowedSignersFile needs to be configured and exist for ssh signature verification": "--allowed-signers",
            "Good \"git\" signature ... No principal matched.": "not from a key listed",
            "gpg: Can't check signature: No public key": "not in the keyring",
            "gpg: BAD signature from \"x\"": "BAD signature",
            "error: cannot run gpg: No such file or directory": "gpg is not installed",
            "something unexpected": "something unexpected",
        }
        for stderr, expect in cases.items():
            self.assertIn(expect, explain_signature_failure("v1", stderr), stderr)


class CliTests(Base):
    def test_signer_options_require_signed_tag(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            main(["verify", "--allowed-signers", "x"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--require-signed-tag", err.getvalue())

    def test_cli_unsigned_tag_exit_1_with_hint(self):
        self.git("tag", "-a", "-m", "release", "v1.0.0")
        cwd, old = os.getcwd(), os.environ.copy()
        os.chdir(self.work)
        os.environ.clear()
        os.environ.update(self.env)
        try:
            out = io.StringIO()
            from contextlib import redirect_stdout
            with redirect_stdout(out):
                code = main(["verify", "--branch", "main", "--no-fetch", "--require-signed-tag", "v1.0.0"])
        finally:
            os.chdir(cwd)
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(code, 1)
        self.assertIn("not signed", out.getvalue())


if __name__ == "__main__":
    unittest.main()
