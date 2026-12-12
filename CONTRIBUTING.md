# Contributing to Tag Guard

Thank you for your interest in contributing to `tag-guard`! This document provides guidelines and instructions for contributing.

## Getting Started

### Prerequisites

- Python 3.9 or higher
- git (gpg and ssh-keygen for the signed-tag tests; they are skipped when missing)
- [uv](https://github.com/astral-sh/uv)

### Setting Up the Development Environment

1. **Clone the repository**:
   ```bash
   git clone https://github.com/ysskrishna/tag-guard.git
   cd tag-guard
   ```

2. **Install dependencies**:
   ```bash
   uv sync --locked --dev
   ```

3. **Verify the setup**:
   ```bash
   uv run pytest
   ```

## Development Workflow

### Running Tests

Run the test suite to ensure everything works:

```bash
uv run pytest
```

Run a specific test file:

```bash
uv run pytest tests/test_audit.py
```

### Code Style

- Follow [PEP 8](https://pep8.org/) style guidelines
- Keep PyYAML the only runtime dependency, and keep `tag_guard/verify.py` (what the Action runs) on the standard library alone
- Keep the code working on Python 3.9
- Keep functions simple and focused
- Add docstrings to all public functions

### Changing a check

The audit rules live in `tag_guard/audit.py` (what counts as a publish, what counts as a guard, the TG rules). The release check lives in `tag_guard/verify.py`. The action in `action.yml` only calls `python3 -m tag_guard verify`.

1. Add a failing test in `tests/` (a small workflow in `tests/test_audit_gaps.py`, or a git fixture in `tests/test_verify.py`)
2. Change the check
3. Run `uv run pytest` and `uv run tag-guard audit --strict .github/workflows`
4. Open a pull request into `main`

## Submitting Changes

### Pull Request Process

1. **Create a branch**:
   ```bash
   git checkout -b feature/your-feature-name
   # or
   git checkout -b fix/your-fix-name
   ```

2. **Make your changes**:
   - Write your code
   - Add tests for new functionality
   - Ensure all tests pass
   - Update documentation if needed

3. **Commit your changes**:
   ```bash
   git add .
   git commit -m "Description of your changes"
   ```

   Use clear, descriptive commit messages. Follow the format:
   - `feat: add new feature`
   - `fix: fix bug description`
   - `docs: update documentation`
   - `test: add tests for feature`
   - `refactor: improve code structure`

4. **Push to your fork**:
   ```bash
   git push origin feature/your-feature-name
   ```

5. **Create a Pull Request** into `main`:
   - Go to the repository on GitHub
   - Click "New Pull Request"
   - Select your branch
   - Fill out the PR description with:
     - Description of changes
     - Related issues (if any)
     - Testing instructions

### Pull Request Guidelines

- Keep PRs focused on a single feature or fix
- Ensure all tests pass
- Update documentation if you're adding new features
- Write clear commit messages
- Reference any related issues

## Reporting Issues

When reporting issues, please include:

- Python version
- Package version
- Operating system and version
- Steps to reproduce
- Expected behavior
- Actual behavior
- Any relevant error messages or stack traces

## Code of Conduct

- Be respectful and considerate
- Welcome newcomers and help them learn
- Focus on constructive feedback
- Be open to feedback and suggestions

## Questions?

If you have questions about contributing, feel free to:

- Open an issue on GitHub
- Check existing issues and discussions

Thank you for contributing to `tag-guard`!
