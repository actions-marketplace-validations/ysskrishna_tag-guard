# Tag Guard

[![Tests](https://github.com/ysskrishna/tag-guard/actions/workflows/test.yml/badge.svg)](https://github.com/ysskrishna/tag-guard/actions/workflows/test.yml)
[![GitHub release](https://img.shields.io/github/v/release/ysskrishna/tag-guard)](https://github.com/ysskrishna/tag-guard/releases)
[![GitHub Marketplace](https://img.shields.io/badge/Marketplace-Tag%20Guard-blue?logo=github)](https://github.com/marketplace/actions/release-tag-guard)
[![PyPI](https://img.shields.io/pypi/v/tag-guard)](https://pypi.org/project/tag-guard/)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/tag-guard?period=total&units=INTERNATIONAL_SYSTEM&left_color=GREY&right_color=BLUE&left_text=downloads)](https://pepy.tech/projects/tag-guard)
[![Context7](https://img.shields.io/badge/Context7-docs-18181B)](https://context7.com/ysskrishna/tag-guard)
[![Ask DeepWiki](https://img.shields.io/badge/DeepWiki-ask-18181B)](https://deepwiki.com/ysskrishna/tag-guard)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/ysskrishna/tag-guard/blob/main/LICENSE)
[![Author site](https://img.shields.io/badge/author-ysskrishna.space-informational)](https://ysskrishna.space)

Stop a pushed tag from publishing an unreviewed commit. `tag-guard audit` finds the GitHub release workflows where a tag alone can publish to PyPI, npm, NuGet or a container registry, and `ysskrishna/tag-guard@v1` is a one-line step that refuses to publish a commit that is not on your default branch.

On 10 Dec 2026, `zotero-mcp-server` 0.18.1 shipped a malware dropper to PyPI and the MCP Registry. A tag pointed at two commits that were never on `main`. The project's own release workflow built and published them, so the release even carried **valid PyPI provenance**. The workflow had a `pypi` environment, but with no required reviewers, so nothing stopped it. ([SafeDep write-up](https://safedep.io/blog/zotero-mcp-server-pypi-compromise), [GHSA-997x-r2vh-w8r5](https://github.com/advisories/GHSA-997x-r2vh-w8r5))

## Features

- **Workflow audit**: flags publish jobs with no `environment:`, no branch check before the publish step, and (with `--repo`) environments that have no required reviewers
- **Publish detection** for PyPI, npm, pnpm, yarn, bun, RubyGems, crates.io, NuGet and Docker registries, including local reusable workflows
- **Release guard**: `tag-guard verify` and the GitHub Action fail unless the released commit is on your default branch (or branches you name)
- **Signed tags**: optionally require an SSH or GPG signature from keys you trust, and nothing else
- **Output for CI**: `--format text|json|github` (GitHub annotations) and `--strict`
- **Small**: Python 3.9+, PyYAML is the only dependency, and the Action installs nothing

## Installation

```bash
pip install tag-guard
```

Or run it without installing:

```bash
pipx run tag-guard audit
```

## Usage

### The security model (read this first)

**A guard step inside the workflow cannot, on its own, stop the attack above.** When a tag is pushed, GitHub runs the workflow file *from the tagged commit*. Someone who can push an arbitrary tag can push a tag whose commit has a workflow with the Tag Guard step deleted or edited, and that version is what runs. The same is true of every other check you put in a workflow file, including this one.

What actually stops it is configuration that the tagged commit cannot change:

1. **GitHub environment required reviewers** (Settings > Environments > your publish environment > *Required reviewers*, and tick *Prevent self-review* if you have a second maintainer). The publish job pauses until a human approves, no matter what the workflow file says. Then **register that environment name in your PyPI / npm trusted publisher**, so a workflow that drops the `environment:` line cannot get a publish token at all.
2. **Tag rulesets and branch protection** (Settings > Rules > Rulesets): a *tag* ruleset on `v*` that restricts who can create, update and delete tags (with an empty or tiny bypass list), plus *Require signed commits*; and branch protection / a branch ruleset on `main` (required PR review, no direct pushes) so that "on main" means "reviewed".

How Tag Guard fits in:

| Tool | Role |
| --- | --- |
| `tag-guard audit` | **Finds the exposed workflows.** Flags publish jobs with no environment, no branch check before the publish step, and (with `--repo`) environments that have no required reviewers. Run it in CI and locally. |
| `tag-guard verify` / `uses: ysskrishna/tag-guard@v1` | **Defence in depth.** Catches honest mistakes (a release tagged from the wrong branch), misconfigured releases, and non-workflow triggers such as a `release` published by a tool or a `workflow_dispatch` run on a feature branch, as long as the workflow file is the one you reviewed. It does **not** protect you against an attacker who controls the tagged commit's workflow. |

Someone with *admin* on the repository can edit environments and rulesets too. These controls defend against a stolen write-level token, a compromised contributor and honest mistakes, not against a fully compromised admin account.

### Audit your workflows

```bash
tag-guard audit                          # scans .github/workflows
tag-guard audit --strict .github/workflows
tag-guard audit --repo me/pkg            # also reads environment protection rules (GITHUB_TOKEN or GH_TOKEN if set)
```

```
.github/workflows/release.yml: [warning] TG002 job 'publish': nothing checks that the released commit is on the default branch, so a tag on an unreviewed commit publishes as-is ...
1 finding(s)
```

Output formats: `--format text|json|github` (GitHub annotations). Exit code 1 on errors, or on warnings too with `--strict`.

| Rule | Level | Meaning |
| --- | --- | --- |
| TG001 | error | a job that publishes on a tag, release or manual run has no `environment:` |
| TG002 | warning | nothing that runs **before** the publish step (in the job, or in a job it `needs`) checks that the commit is on your default branch. A guard placed after the publish step, set to `continue-on-error`, ending in `\|\| true`, or only in a comment does not count |
| TG003 / TG004 | error / warning | (with `--repo`) the environment has no required reviewers, or accepts deployments from any ref |
| TG005 | warning | a job calls a reusable workflow that looks like a release and whose file cannot be read here (see below) |

#### What it detects as a publish

- Actions: `pypa/gh-action-pypi-publish`, `JS-DevTools/npm-publish`, `rubygems/release-gem`, and `docker/build-push-action` / `docker/bake-action` when `push: true` (or an expression, or a `type=registry` output). Their default is *not* to push, so a build without `push` is not flagged.
- `run:` commands: `npm|pnpm|yarn npm|bun publish`, `twine upload`, `uv|poetry|flit|hatch|pdm publish`, `cargo publish`, `gem push`, `changeset publish`, `dotnet nuget push`, `nuget push`, `docker push`, `docker manifest push`, `docker compose push`, `docker [buildx] build|bake ... --push` (also across `\` line continuations).
- **Reusable workflows.** A job that does `uses: ./.github/workflows/publish.yml` is followed into that local file and audited as if its jobs were inline (its environment, its guard, plus any guard in jobs the caller job `needs`). A remote one (`uses: org/repo/.github/workflows/publish.yml@v1`) cannot be read; if its file name or the job name contains publish / release / pypi / npm / nuget / rubygems / crates you get **TG005** (a caller job cannot set `environment:`, so confirm it inside the called workflow and audit that repo too) and **TG002** unless a job it `needs` has the guard.

### Add the guard step

Also listed on the [GitHub Marketplace](https://github.com/marketplace/actions/release-tag-guard). Add it **before** the publish step:

```yaml
jobs:
  publish:
    runs-on: ubuntu-latest
    environment: pypi          # with a required reviewer in Settings > Environments (the real control)
    permissions:
      id-token: write
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0
      - uses: ysskrishna/tag-guard@v1         # fails if the tag points off main
        # with:
        #   branches: "main release-1.x"
      - uses: pypa/gh-action-pypi-publish@release/v1
```

The guard needs full history (`fetch-depth: 0`), or it fetches the branch itself. On the command line the same check is:

```bash
tag-guard verify                       # the commit in GITHUB_SHA (or HEAD) must be on the default branch
tag-guard verify --branch main --branch release-1.x
```

| Input | Default | Description |
|-------|---------|-------------|
| `branches` | repo default branch | Space-separated branches the released commit must be on |
| `require-signed-tag` | `false` | Also require a valid signature on the tag. Fails if the run is not on a tag and no `tag` is given |
| `tag` | pushed or released tag | Tag whose signature is checked |
| `allowed-signers` | | For SSH-signed tags: path to, or content of, a git allowed_signers file |
| `gpg-public-key` | | For GPG-signed tags: path to, or content of, an armored public key |

The action runs with the runner's `python3` (3.9 or newer) and installs nothing.

### Require a signed tag

A signature only proves something if you say **which keys you trust**. The runner does not have your key, so verification fails unless you hand Tag Guard your public key. It then trusts only that key (for GPG, in a throwaway keyring; for SSH, via an allowed-signers file) and ignores anything already on the machine.

**SSH-signed tags** (`git config gpg.format ssh`, `git tag -s v1.2.3`; needs git >= 2.34 and ssh-keygen, both on GitHub's Ubuntu runners). Create an allowed-signers file, one line per trusted signer:

```
you@example.com ssh-ed25519 AAAAC3Nza...
```

```yaml
      - uses: ysskrishna/tag-guard@v1
        with:
          require-signed-tag: "true"
          allowed-signers: ${{ vars.TAG_ALLOWED_SIGNERS }}   # file content, or a path to a file
```

**GPG-signed tags** (export with `gpg --armor --export YOURKEYID`; store the armored block in a repository variable, it is public):

```yaml
      - uses: ysskrishna/tag-guard@v1
        with:
          require-signed-tag: "true"
          gpg-public-key: ${{ vars.TAG_GPG_PUBLIC_KEY }}      # file content, or a path to a file
```

Notes:

- The tag must be an **annotated, signed** tag (`git tag -s`). A lightweight tag cannot carry a signature, and the error says so.
- By default the tag checked is the pushed or released tag. Pass `tag: v1.2.3` to check another one. If `require-signed-tag` is on and the run is not on a tag (for example a `workflow_dispatch` on a branch) the step **fails** instead of silently skipping.
- Prefer a repository *variable* or *secret* over a file checked into the tagged commit: an allowed-signers file in the tag's own tree is controlled by whoever made the tag. The workflow itself is also in the tagged commit, so this check is defence in depth, not a replacement for tag rulesets.
- Command line equivalents: `tag-guard verify --require-signed-tag v1.2.3 --allowed-signers FILE` and `--gpg-public-key FILE`; or the env vars `TAG_GUARD_ALLOWED_SIGNERS` and `TAG_GUARD_GPG_PUBLIC_KEY`.
- When verification fails you get a specific fix: unsigned tag, no allowed-signers configured, signer not in the allowed-signers file, signing key not in the keyring, bad signature, or gpg / ssh-keygen missing.

### Limits

- Detection is pattern-based on the workflow YAML: a publish hidden in a script file (for example inside an npm script) or a remote reusable workflow won't be seen (the latter is reported as TG005).
- A branch check is only as strong as your branch protection. If an attacker can push straight to `main`, protect `main` too.
- Guard recognition is by pattern (`tag-guard verify`, `ysskrishna/tag-guard@`, `git merge-base --is-ancestor`, `git branch --contains`); a guard behind an `if:` condition is still counted.

## Development

```bash
git clone https://github.com/ysskrishna/tag-guard.git
cd tag-guard
uv sync --locked --dev
uv run pytest
uv run tag-guard audit --strict .github/workflows
```

The signed-tag tests need `gpg` and `ssh-keygen`; they are skipped when a tool is missing. See [CONTRIBUTING](CONTRIBUTING.md) for details.

## Project links

- [Package on PyPI](https://pypi.org/project/tag-guard/)
- [Issues](https://github.com/ysskrishna/tag-guard/issues)
- [Security policy](.github/SECURITY.md)
- [SafeDep: zotero-mcp-server PyPI compromise](https://safedep.io/blog/zotero-mcp-server-pypi-compromise)
- [PyPI docs: trusted publishers](https://docs.pypi.org/trusted-publishers/)
- [GitHub docs: deployment environments](https://docs.github.com/en/actions/deployment/targeting-different-environments/using-environments-for-deployment)

## Built and maintained by

Tag Guard is built and maintained by:

| | Name | GitHub | Role |
|---|------|--------|------|
| <img src="https://github.com/ysskrishna.png?size=120" width="60" height="60" alt="Y. Siva Sai Krishna"> | **Y. Siva Sai Krishna** | [@ysskrishna](https://github.com/ysskrishna) | Creator |

## Changelog

See [CHANGELOG](CHANGELOG.md) for release history.

## Support

If you find this tool helpful:

- ⭐ Star the repository
- 🐛 [Report issues](https://github.com/ysskrishna/tag-guard/issues)
- 🔀 Submit pull requests
- 💝 [Sponsor on GitHub](https://github.com/sponsors/ysskrishna)

## License

MIT © [Y. Siva Sai Krishna](https://github.com/ysskrishna) - see [LICENSE](LICENSE) for details.

---

<p align="left">
  <a href="https://github.com/ysskrishna">Author's GitHub</a> •
  <a href="https://linkedin.com/in/ysskrishna">Author's LinkedIn</a> •
  <a href="https://ysskrishna.space">Author's site</a> •
  <a href="https://pypi.org/project/tag-guard/">Package on PyPI</a> •
  <a href="https://github.com/ysskrishna/tag-guard/issues">Report Issues</a>
</p>
