# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Removed CLAUDE.md, which only pointed at AGENTS.md, so Claude Code loads the repository rules.

## [1.0.2] - 2026-12-22

### Added

- Add Context7 and DeepWiki documentation badges to the README.

## [1.0.1] - 2026-12-13

### Changed

- Use the Title Case product name in the Action and package listings

## [1.0.0] - 2026-12-13

### Added

- `tag-guard audit` scans GitHub Actions workflows for jobs that publish on a tag, release or manual run and reports: no `environment:` (TG001), no branch check before the publish step (TG002), and, with `--repo`, environments without required reviewers or limited deployment refs (TG003, TG004)
- Publish detection for PyPI, npm, pnpm, yarn, bun, RubyGems, crates.io, NuGet and Docker registries, including `docker/build-push-action` and `docker/bake-action` only when they push
- Local reusable workflows are followed and audited inline; remote reusable release workflows are reported (TG005)
- A guard only counts when it runs before the publish step and can fail the job (not after the publish, not `continue-on-error`, not `|| true`, not in a comment)
- `tag-guard verify` fails unless the released commit is on the default branch or the branches passed with `--branch`
- Signed-tag check with `--require-signed-tag`, trusting only the keys passed with `--allowed-signers` (SSH) or `--gpg-public-key` (GPG)
- GitHub Action (`ysskrishna/tag-guard@v1`) with `branches`, `require-signed-tag`, `tag`, `allowed-signers` and `gpg-public-key` inputs
- `--format text|json|github` and `--strict` for the audit
- Python 3.9+

[Unreleased]: https://github.com/ysskrishna/tag-guard/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/ysskrishna/tag-guard/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/ysskrishna/tag-guard/releases/tag/v1.0.1
[1.0.0]: https://github.com/ysskrishna/tag-guard/releases/tag/v1.0.0
