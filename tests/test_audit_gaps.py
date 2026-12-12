"""Regression tests for the audit gaps: reusable workflows, dotnet/docker publishes, guard ordering."""
import os
import tempfile
import textwrap
import unittest

import yaml

from tag_guard.audit import audit_doc, audit_paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def doc(s):
    return yaml.safe_load(textwrap.dedent(s))


def rules(fs):
    return sorted(f.rule for f in fs)


TAG = "on: {push: {tags: ['v*']}}\n"


def wf(jobs_yaml, on=TAG):
    return doc(on + "jobs:\n" + textwrap.indent(textwrap.dedent(jobs_yaml), "  "))


class ReusableWorkflowTests(unittest.TestCase):
    def test_remote_reusable_publish_is_flagged(self):
        fs = audit_doc(wf("""
            release:
              uses: acme/shared/.github/workflows/publish.yml@v1
              secrets: inherit
        """))
        self.assertEqual(rules(fs), ["TG002", "TG005"])
        self.assertIn("INSIDE", [f for f in fs if f.rule == "TG005"][0].message)

    def test_remote_reusable_publish_with_guard_job_only_tg005(self):
        fs = audit_doc(wf("""
            gate:
              runs-on: ubuntu-latest
              steps:
                - uses: actions/checkout@v4
                  with: {fetch-depth: 0}
                - uses: ysskrishna/tag-guard@v1
            release:
              needs: gate
              uses: acme/shared/.github/workflows/publish.yml@v1
        """))
        self.assertEqual(rules(fs), ["TG005"])

    def test_reusable_hint_from_job_name(self):
        fs = audit_doc(wf("""
            publish-to-pypi:
              uses: acme/shared/.github/workflows/build.yml@v1
        """))
        self.assertEqual(rules(fs), ["TG002", "TG005"])

    def test_reusable_non_publish_is_ignored(self):
        fs = audit_doc(wf("""
            lint:
              uses: acme/shared/.github/workflows/lint.yml@v1
        """))
        self.assertEqual(fs, [])

    def _local(self, caller, callee):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = os.path.join(tmp.name, ".github", "workflows")
        os.makedirs(d)
        for name, text in (("release.yml", caller), ("pub.yml", callee)):
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(text))
        return audit_paths([os.path.join(d, "release.yml")])

    CALLER = """
        on: {push: {tags: ['v*']}}
        jobs:
          call:
            uses: ./.github/workflows/pub.yml
    """

    def test_local_reusable_is_resolved_and_checked(self):
        fs = self._local(self.CALLER, """
            on: workflow_call
            jobs:
              pypi:
                runs-on: ubuntu-latest
                steps:
                  - run: uv publish
        """)
        self.assertEqual(rules(fs), ["TG001", "TG002"])
        self.assertTrue(all(f.job == "call > pypi" for f in fs))
        self.assertTrue(fs[0].file.endswith("pub.yml"))

    def test_local_reusable_clean_when_callee_has_env_and_guard(self):
        fs = self._local(self.CALLER, """
            on: workflow_call
            jobs:
              pypi:
                runs-on: ubuntu-latest
                environment: pypi
                steps:
                  - uses: actions/checkout@v4
                    with: {fetch-depth: 0}
                  - uses: ysskrishna/tag-guard@v1
                  - uses: pypa/gh-action-pypi-publish@release/v1
        """)
        self.assertEqual(fs, [])

    def test_local_reusable_guarded_by_caller_needs(self):
        fs = self._local("""
            on: {push: {tags: ['v*']}}
            jobs:
              gate:
                runs-on: ubuntu-latest
                steps: [{run: tag-guard verify}]
              call:
                needs: gate
                uses: ./.github/workflows/pub.yml
        """, """
            on: workflow_call
            jobs:
              pypi:
                runs-on: ubuntu-latest
                environment: pypi
                steps: [{run: twine upload dist/*}]
        """)
        self.assertEqual(fs, [])

    def test_local_reusable_without_publish_is_ignored(self):
        fs = self._local(self.CALLER, """
            on: workflow_call
            jobs:
              build: {runs-on: ubuntu-latest, steps: [{run: python -m build}]}
        """)
        self.assertEqual(fs, [])


class NewPublishCommandTests(unittest.TestCase):
    def one(self, step_yaml, env=False):
        steps = textwrap.indent(textwrap.dedent(step_yaml), "      ")
        envl = "    environment: prod\n" if env else ""
        return audit_doc(doc(TAG + "jobs:\n  p:\n    runs-on: ubuntu-latest\n" + envl + "    steps:\n" + steps))

    def test_dotnet_nuget_push(self):
        self.assertEqual(rules(self.one("- run: dotnet nuget push ./out/*.nupkg -k $KEY -s https://api.nuget.org/v3/index.json")), ["TG001", "TG002"])

    def test_nuget_exe_push(self):
        self.assertEqual(rules(self.one("- run: nuget push pkg.nupkg")), ["TG001", "TG002"])

    def test_docker_push(self):
        self.assertEqual(rules(self.one("- run: docker push ghcr.io/acme/app:1.0")), ["TG001", "TG002"])

    def test_docker_buildx_push_flag_with_continuation(self):
        fs = self.one(r"""
            - run: |
                docker buildx build \
                  --platform linux/amd64 \
                  --push -t ghcr.io/acme/app:1.0 .
        """)
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_docker_build_without_push_is_ignored(self):
        self.assertEqual(self.one("- run: docker build -t app:dev . && docker run app:dev"), [])

    def test_build_push_action_push_true(self):
        fs = self.one("""
            - uses: docker/build-push-action@v6
              with: {push: true, tags: "ghcr.io/acme/app:1.0"}
        """)
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_build_push_action_push_string_true(self):
        fs = self.one("""
            - uses: docker/build-push-action@v6
              with: {push: "true"}
        """)
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_build_push_action_push_expression(self):
        fs = self.one("""
            - uses: docker/build-push-action@v6
              with: {push: "${{ github.event_name != 'pull_request' }}"}
        """)
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_build_push_action_default_is_no_push(self):
        # docker/build-push-action does not push unless push: true (or a registry output) is set
        fs = self.one("""
            - uses: docker/build-push-action@v6
              with: {tags: "app:dev"}
        """)
        self.assertEqual(fs, [])

    def test_build_push_action_registry_output(self):
        fs = self.one("""
            - uses: docker/build-push-action@v6
              with: {outputs: "type=registry,name=ghcr.io/acme/app"}
        """)
        self.assertEqual(rules(fs), ["TG001", "TG002"])

    def test_dotnet_push_clean_with_env_and_guard(self):
        fs = self.one("""
            - uses: ysskrishna/tag-guard@v1
            - run: dotnet nuget push out/*.nupkg
        """, env=True)
        self.assertEqual(fs, [])


class GuardOrderingTests(unittest.TestCase):
    def one(self, steps_yaml):
        steps = textwrap.indent(textwrap.dedent(steps_yaml), "      ")
        return audit_doc(doc(TAG + "jobs:\n  p:\n    runs-on: ubuntu-latest\n    environment: pypi\n    steps:\n" + steps))

    def test_guard_before_publish_is_ok(self):
        self.assertEqual(self.one("""
            - uses: ysskrishna/tag-guard@v1
            - uses: pypa/gh-action-pypi-publish@release/v1
        """), [])

    def test_guard_after_publish_still_flags_tg002(self):
        fs = self.one("""
            - uses: pypa/gh-action-pypi-publish@release/v1
            - uses: ysskrishna/tag-guard@v1
        """)
        self.assertEqual(rules(fs), ["TG002"])
        self.assertIn("after", fs[0].message)

    def test_guard_after_publish_run_step(self):
        fs = self.one("""
            - run: npm publish
            - run: git merge-base --is-ancestor "$GITHUB_SHA" origin/main
        """)
        self.assertEqual(rules(fs), ["TG002"])

    def test_guard_after_publish_in_same_step(self):
        fs = self.one("""
            - run: |
                twine upload dist/*
                tag-guard verify
        """)
        self.assertEqual(rules(fs), ["TG002"])

    def test_guard_before_publish_in_same_step(self):
        self.assertEqual(self.one("""
            - run: |
                tag-guard verify
                twine upload dist/*
        """), [])

    def test_guard_between_two_publishes_leaves_first_unguarded(self):
        fs = self.one("""
            - run: npm publish
            - uses: ysskrishna/tag-guard@v1
            - run: twine upload dist/*
        """)
        self.assertEqual(rules(fs), ["TG002"])

    def test_continue_on_error_guard_does_not_count(self):
        fs = self.one("""
            - uses: ysskrishna/tag-guard@v1
              continue-on-error: true
            - run: uv publish
        """)
        self.assertEqual(rules(fs), ["TG002"])

    def test_swallowed_guard_does_not_count(self):
        fs = self.one("""
            - run: tag-guard verify || true
            - run: uv publish
        """)
        self.assertEqual(rules(fs), ["TG002"])

    def test_commented_out_guard_does_not_count(self):
        fs = self.one("""
            - run: |
                # tag-guard verify
                uv publish
        """)
        self.assertEqual(rules(fs), ["TG002"])

    def test_guard_in_needed_job_counts_regardless_of_step_order(self):
        fs = audit_doc(wf("""
            gate:
              runs-on: ubuntu-latest
              steps: [{run: "tag-guard verify"}]
            publish:
              needs: [gate]
              environment: pypi
              runs-on: ubuntu-latest
              steps: [{run: uv publish}]
        """))
        self.assertEqual(fs, [])

    def test_guard_in_job_that_publish_does_not_need_does_not_count(self):
        fs = audit_doc(wf("""
            gate:
              runs-on: ubuntu-latest
              steps: [{run: "tag-guard verify"}]
            publish:
              environment: pypi
              runs-on: ubuntu-latest
              steps: [{run: uv publish}]
        """))
        self.assertEqual(rules(fs), ["TG002"])


class SelfAuditTests(unittest.TestCase):
    def test_own_workflows_are_clean(self):
        fs = audit_paths([os.path.join(ROOT, ".github", "workflows")])
        self.assertEqual(fs, [], [str(f) for f in fs])


if __name__ == "__main__":
    unittest.main()
