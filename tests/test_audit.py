import os
import textwrap
import unittest

import yaml

from tag_guard.audit import audit_doc, audit_paths

HERE = os.path.dirname(__file__)


def doc(s):
    return yaml.safe_load(textwrap.dedent(s))


def rules(fs):
    return sorted(f.rule for f in fs)


class AuditTests(unittest.TestCase):
    def test_zotero_release_flags_missing_guard(self):
        fs = audit_paths([os.path.join(HERE, "fixtures", "zotero_mcp_v0180_release.yml")])
        self.assertEqual(rules(fs), ["TG002"])
        self.assertEqual(fs[0].job, "publish")

    def test_zotero_env_without_reviewers_online(self):
        fake = lambda repo, name, token: {"protection_rules": [], "deployment_branch_policy": None}
        fs = audit_paths([os.path.join(HERE, "fixtures", "zotero_mcp_v0180_release.yml")], repo="54yyyu/zotero-mcp", fetch=fake)
        self.assertEqual(rules(fs), ["TG002", "TG003", "TG004"])
        self.assertIn("pypi", [f for f in fs if f.rule == "TG003"][0].message)

    def test_protected_env_online_is_clean(self):
        fake = lambda repo, name, token: {"protection_rules": [{"type": "required_reviewers"}], "deployment_branch_policy": {"custom_branch_policies": True}}
        fs = audit_paths([os.path.join(HERE, "fixtures", "zotero_mcp_v0180_release.yml")], repo="x/y", fetch=fake)
        self.assertEqual(rules(fs), ["TG002"])

    def test_unreadable_env_warns(self):
        fs = audit_paths([os.path.join(HERE, "fixtures", "zotero_mcp_v0180_release.yml")], repo="x/y", fetch=lambda *a: None)
        self.assertEqual(rules(fs), ["TG002", "TG003"])
        self.assertEqual([f.level for f in fs if f.rule == "TG003"], ["warning"])

    def test_npm_publish_no_env(self):
        fs = audit_doc(doc("""
            on:
              push:
                tags: ['v*']
            jobs:
              release:
                runs-on: ubuntu-latest
                steps:
                  - uses: actions/checkout@v4
                  - run: npm ci && npm publish --provenance --access public
        """))
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_guarded_with_action_in_needed_job(self):
        fs = audit_doc(doc("""
            on:
              release:
                types: [published]
            jobs:
              gate:
                runs-on: ubuntu-latest
                steps:
                  - uses: actions/checkout@v4
                    with: {fetch-depth: 0}
                  - uses: ysskrishna/tag-guard@v1
              build:
                needs: gate
                runs-on: ubuntu-latest
                steps: [{run: python -m build}]
              publish:
                needs: build
                environment: pypi
                runs-on: ubuntu-latest
                steps:
                  - uses: pypa/gh-action-pypi-publish@release/v1
        """))
        self.assertEqual(fs, [])

    def test_guard_with_merge_base(self):
        fs = audit_doc(doc("""
            on: {push: {tags: ['*']}}
            jobs:
              publish:
                environment: release
                runs-on: ubuntu-latest
                steps:
                  - run: git merge-base --is-ancestor "$GITHUB_SHA" origin/main
                  - run: uv publish
        """))
        self.assertEqual(fs, [])

    def test_branch_only_push_is_ignored(self):
        fs = audit_doc(doc("""
            on:
              push:
                branches: [main]
            jobs:
              p:
                runs-on: ubuntu-latest
                steps: [{run: twine upload dist/*}]
        """))
        self.assertEqual(fs, [])

    def test_pull_request_only_ignored(self):
        fs = audit_doc(doc("""
            on: pull_request
            jobs:
              p: {runs-on: ubuntu-latest, steps: [{run: npm publish --dry-run}]}
        """))
        self.assertEqual(fs, [])

    def test_workflow_dispatch_counts(self):
        fs = audit_doc(doc("""
            on: [workflow_dispatch]
            jobs:
              p: {runs-on: ubuntu-latest, steps: [{run: "pnpm -r publish"}]}
        """))
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_non_publish_jobs_ignored(self):
        fs = audit_doc(doc("""
            on: {push: {tags: ['v*']}}
            jobs:
              docs: {runs-on: ubuntu-latest, steps: [{run: echo "npm publishing guide"}, {run: mkdocs build}]}
        """))
        self.assertEqual(fs, [])

    def test_bad_yaml_reported(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as fh:
            fh.write("on: [\n")
        try:
            self.assertEqual(rules(audit_paths([fh.name])), ["TG000"])
        finally:
            os.unlink(fh.name)


if __name__ == "__main__":
    unittest.main()
