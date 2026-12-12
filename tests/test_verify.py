import os
import subprocess
import tempfile
import unittest

from tag_guard.verify import default_branch, verify


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.origin = os.path.join(self.tmp.name, "origin.git")
        self.work = os.path.join(self.tmp.name, "work")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True)
        for k, v in (("user.email", "t@example.com"), ("user.name", "t"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
            git(self.work, "config", k, v)
        git(self.work, "remote", "add", "origin", self.origin)
        git(self.work, "commit", "-q", "--allow-empty", "-m", "base")
        git(self.work, "push", "-q", "origin", "main")
        self.main_sha = git(self.work, "rev-parse", "HEAD")
        git(self.work, "checkout", "-q", "-b", "evil")
        git(self.work, "commit", "-q", "--allow-empty", "-m", "fix(cli): detach startup work")
        self.evil_sha = git(self.work, "rev-parse", "HEAD")
        git(self.work, "tag", "v0.18.1")
        git(self.work, "push", "-q", "origin", "v0.18.1")
        git(self.work, "checkout", "-q", "main")
        git(self.work, "update-ref", "-d", "refs/remotes/origin/main")

    def tearDown(self):
        self.tmp.cleanup()

    def test_commit_on_main_passes(self):
        ok, msg = verify(sha=self.main_sha, branches=["main"], cwd=self.work)
        self.assertTrue(ok, msg)

    def test_tag_off_main_fails(self):
        ok, msg = verify(sha=self.evil_sha, branches=["main"], cwd=self.work)
        self.assertFalse(ok)
        self.assertIn("not on main", msg)

    def test_other_allowed_branch(self):
        git(self.work, "push", "-q", "origin", "evil:release-0.x")
        ok, msg = verify(sha=self.evil_sha, branches=["main", "release-0.x"], cwd=self.work)
        self.assertTrue(ok, msg)

    def test_missing_branch(self):
        ok, msg = verify(sha=self.main_sha, branches=["trunk"], cwd=self.work)
        self.assertFalse(ok)
        self.assertIn("not found", msg)

    def test_unsigned_tag_rejected(self):
        ok, msg = verify(sha=self.evil_sha, branches=["main"], require_signed_tag="v0.18.1", cwd=self.work)
        self.assertFalse(ok)
        self.assertIn("signature", msg)

    def test_default_branch_from_event(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            fh.write('{"repository": {"default_branch": "trunk"}}')
        try:
            self.assertEqual(default_branch({"GITHUB_EVENT_PATH": fh.name}), "trunk")
            self.assertEqual(default_branch({"TAG_GUARD_BRANCH": "dev"}), "dev")
            self.assertEqual(default_branch({}), "main")
        finally:
            os.unlink(fh.name)


if __name__ == "__main__":
    unittest.main()
