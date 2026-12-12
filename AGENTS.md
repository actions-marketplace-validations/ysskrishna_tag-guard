# tag-guard

Workflow audit and GitHub Action that stop a pushed tag from publishing an unreviewed commit. Distribution name `tag-guard`, import name `tag_guard`. Runtime dependency: PyYAML (audit only). Python 3.9+. MIT. The version lives in `pyproject.toml` and `tag_guard/__init__.py`; keep them equal.

## Scope

- `tag-guard audit` statically scans workflow YAML for jobs that publish on a tag, release or manual run, and reports TG001 to TG005.
- `tag-guard verify` and the Action fail unless the released commit is on an allowed branch, and optionally check a tag signature against keys passed in.
- Out of scope: fetching remote reusable workflows, reading scripts that a workflow calls, and changing repository settings. The README is honest that a guard in the tagged commit's workflow is defence in depth; environment required reviewers and tag rulesets are the real controls. Keep it that way.

## Architecture

| Path | Role |
| --- | --- |
| `tag_guard/__main__.py` | CLI (`audit`, `verify`). Imports `audit` lazily so `verify` runs without PyYAML. |
| `tag_guard/audit.py` | Publish and guard patterns (`PUBLISH_USES`, `PUSH_ACTIONS`, `PUBLISH_RUN`, `GUARD`), job and `needs` analysis, reusable workflows, `--repo` environment checks. |
| `tag_guard/verify.py` | Branch-ancestry check and signed-tag verification. Standard library only. |
| `action.yml` | Composite action; runs `python3 -m tag_guard verify` from the action path. Description stays under 125 characters (Marketplace limit). |
| `tests/` | `unittest`-style tests run with pytest. Signed-tag tests need gpg and ssh-keygen and skip without them. `test_own_workflows_are_clean` audits this repo's workflows. |

## Checks

```bash
uv sync --locked --dev
uv run pytest
uv run tag-guard audit --strict .github/workflows
uv build && uvx twine check --strict dist/*
```

CI (`.github/workflows/test.yml`) runs pytest on Python 3.9, 3.11, 3.13 and 3.14, then builds the package, installs the wheel in a fresh venv, audits this repo, and runs the Action from the checkout (`uses: ./`) against a branch that holds the commit and one that does not.

## Releases

1. Bump the version in `pyproject.toml` and `tag_guard/__init__.py`, run `uv lock`, and add a `## [x.y.z] - YYYY-MM-DD` section to `CHANGELOG.md` with its compare link.
2. Merge to `main`.
3. Tag the merge commit `vX.Y.Z` and push it. `.github/workflows/publish.yml` refuses a tag that is not on `main`, builds with uv, publishes to PyPI with trusted publishing (environment `pypi`, no token in the repo) and PEP 740 attestations, then creates the GitHub Release from the changelog.
4. Move the `v1` tag to the same commit so `ysskrishna/tag-guard@v1` picks it up.

The workflow file name `publish.yml` and the environment name `pypi` are registered with PyPI; do not rename them.

## Boundaries

- Do not commit secrets, tokens or local environment files.
- Do not publish, push tags or change the publish flow unless asked.
- Do not add runtime dependencies, and never to `verify.py`.
