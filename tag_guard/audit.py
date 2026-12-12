"""Static audit of GitHub Actions workflows that publish packages.

Rules
  TG001 error    publish job has no 'environment:'
  TG002 warning  nothing that runs BEFORE the publish step checks that the released commit is on the default branch
  TG003 error/warning  (with --repo) environment has no required reviewers / cannot be read
  TG004 warning  (with --repo) environment accepts deployments from any branch or tag
  TG005 warning  publish job calls a reusable workflow that cannot be read here, so its environment cannot be checked
  TG000 warning  workflow file could not be parsed
"""
import json
import os
import re
import urllib.request

import yaml

# ---- what counts as "publishing" -------------------------------------------------------------

PUBLISH_USES = re.compile(
    r"^(pypa/gh-action-pypi-publish|JS-DevTools/npm-publish|rubygems/release-gem)@", re.I)
# actions that publish only when their 'with.push' input is on (their default is off)
PUSH_ACTIONS = re.compile(r"^(docker/build-push-action|docker/bake-action)@", re.I)
_CONT = r"(?:[^\n\\]|\\\n)*?"  # same shell command, including backslash line continuations
PUBLISH_RUN = re.compile(
    r"(^|[\s;&|(])("
    r"npm\s+publish|pnpm\s+(-r\s+)?publish|yarn\s+npm\s+publish|bun\s+publish|"
    r"twine\s+upload|uv\s+publish|poetry\s+publish|flit\s+publish|hatch\s+publish|pdm\s+publish|"
    r"cargo\s+publish|gem\s+push|(npx\s+)?changeset\s+publish|"
    r"dotnet\s+nuget\s+push|nuget(\.exe)?\s+push|"
    r"docker\s+(image\s+)?push|docker\s+manifest\s+push|docker[\s-]compose\s+push|"
    r"docker\s+(buildx\s+)?build" + _CONT + r"\s--push|"
    r"docker\s+(buildx\s+)?(build|bake)" + _CONT + r"(type=registry|push=true)|"
    r"docker\s+buildx\s+imagetools\s+create"
    r")(\b|$)",
    re.M,
)
GUARD = re.compile(
    r"(tag-guard\s+verify|tag_guard\s+verify|ysskrishna/tag-guard@|merge-base\s+--is-ancestor|git\s+branch\s+(-r\s+)?--contains)",
    re.I,
)
# a guard whose failure is swallowed is not a guard
_SWALLOWED = re.compile(r"\|\|\s*(true|:|exit\s+0)\b|;\s*(true|:)\s*$")
# job-level 'uses:' of a reusable workflow, or the job's own name, that looks like a release
PUBLISH_HINT = re.compile(r"publish|release|pypi|npm|nuget|rubygems|crates", re.I)
MAX_DEPTH = 3


class Finding:
    def __init__(self, rule, level, file, job, message):
        self.rule, self.level, self.file, self.job, self.message = rule, level, file, job, message

    def as_dict(self):
        return dict(rule=self.rule, level=self.level, file=self.file, job=self.job, message=self.message)

    def __str__(self):
        return f"{self.file}: [{self.level}] {self.rule} job '{self.job}': {self.message}"


# ---- triggers --------------------------------------------------------------------------------

def _triggers(doc):
    on = doc.get("on", doc.get(True))  # YAML 1.1 parses a bare 'on' key as True
    if on is None:
        return {}
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {k: None for k in on}
    return dict(on)


def _release_triggers(on):
    found = []
    if "push" in on:
        push = on["push"]
        if push is None or (isinstance(push, dict) and (
                "tags" in push or not any(k in push for k in ("branches", "branches-ignore", "paths", "paths-ignore", "tags-ignore")))):
            found.append("push: tags")
    for k in ("release", "workflow_dispatch", "registry_package"):
        if k in on:
            found.append(k)
    return found


# ---- step analysis ---------------------------------------------------------------------------

def _truthy(v):
    return v is True or (isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "on"))


def _blank_comments(text):
    """Blank out whole-line shell comments, keeping offsets stable."""
    return "\n".join(" " * len(ln) if ln.lstrip().startswith("#") else ln for ln in text.split("\n"))


def _step_texts(step):
    return str(step.get("uses", "") or ""), _blank_comments(str(step.get("run", "") or ""))


def _step_guard_pos(step):
    """Offset of a working guard in this step, or None. A guard set to continue-on-error does not count."""
    if _truthy(step.get("continue-on-error")):
        return None
    uses, run = _step_texts(step)
    if GUARD.search(uses):
        return 0
    for m in GUARD.finditer(run):
        eol = run.find("\n", m.end())
        rest = run[m.end(): eol if eol != -1 else len(run)]
        if not _SWALLOWED.search(rest):
            return m.start()
    return None


def _docker_push_action(step, uses):
    if not PUSH_ACTIONS.search(uses):
        return False
    w = step.get("with") or {}
    if not isinstance(w, dict):
        return False
    push = w.get("push")
    if _truthy(push) or (isinstance(push, str) and "${{" in push):  # an expression may well be true on a release
        return True
    outs = " ".join(str(w.get(k, "")) for k in ("outputs", "output"))
    return "type=registry" in outs or "push=true" in outs


def _step_publish_pos(step):
    """Offset of a publish command in this step, or None."""
    uses, run = _step_texts(step)
    if PUBLISH_USES.search(uses) or _docker_push_action(step, uses):
        return 0
    m = PUBLISH_RUN.search(run)
    return m.start(2) if m else None


def _steps(job):
    return [s for s in (job.get("steps") or []) if isinstance(s, dict)]


def _publish_info(job):
    """(publishes, unguarded, late_guard): does the job publish, does some publish step run with no guard
    before it in this job, and is there a guard in the job that only runs after (or alongside) a publish."""
    publishes = unguarded = any_guard = False
    guard_before = False
    for step in _steps(job):
        g, p = _step_guard_pos(step), _step_publish_pos(step)
        if p is not None:
            publishes = True
            if not (guard_before or (g is not None and g < p)):
                unguarded = True
        if g is not None:
            any_guard = True
            guard_before = True
    return publishes, unguarded, unguarded and any_guard


def _job_has_guard(job):
    if GUARD.search(str(job.get("uses", "") or "")):
        return True
    return any(_step_guard_pos(s) is not None for s in _steps(job))


def _needs(job):
    n = job.get("needs") or []
    return [n] if isinstance(n, str) else list(n)


def _needs_guarded(jobs, name):
    """True when any job that must finish before 'name' contains a guard."""
    seen, stack = set(), list(_needs(jobs[name]))
    while stack:
        j = stack.pop()
        if j in seen or not isinstance(jobs.get(j), dict):
            continue
        seen.add(j)
        if _job_has_guard(jobs[j]):
            return True
        stack.extend(_needs(jobs[j]))
    return False


# ---- reusable workflows ----------------------------------------------------------------------

def _is_reusable(job):
    return isinstance(job.get("uses"), str) and not job.get("steps")


def _looks_like_publish(job_id, job):
    base = job["uses"].split("@")[0].rsplit("/", 1)[-1]
    return bool(PUBLISH_HINT.search(base) or PUBLISH_HINT.search(str(job_id)) or PUBLISH_HINT.search(str(job.get("name", ""))))


def _load_local(root, uses):
    """Load a './.github/workflows/x.yml' reusable workflow; (path, doc) or (None, None)."""
    if not uses.startswith("./"):
        return None, None
    path = os.path.join(root or ".", uses.split("@")[0][2:])
    try:
        with open(path, encoding="utf-8") as fh:
            d = yaml.safe_load(fh)
    except Exception:  # noqa: BLE001
        return None, None
    return (path, d) if isinstance(d, dict) and isinstance(d.get("jobs"), dict) else (None, None)


# ---- environment protection (online) ---------------------------------------------------------

def fetch_environment(repo, name, token=None):
    """GET /repos/{repo}/environments/{name}; returns dict or None when unreadable."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/environments/{name}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "tag-guard"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except Exception:  # noqa: BLE001
        return None


def _env_name(env):
    if isinstance(env, dict):
        return str(env.get("name", ""))
    return str(env or "")


def check_environment(file, job, env, repo, fetch, token=None):
    name = _env_name(env)
    if "{{" in name:
        return [Finding("TG003", "warning", file, job, f"environment name '{name}' is an expression; check its protection rules by hand.")]
    data = fetch(repo, name, token)
    if data is None:
        return [Finding("TG003", "warning", file, job,
                        f"could not read environment '{name}' of {repo} (it may not exist, or the token lacks access). "
                        "An environment that doesn't exist is created on first use with no protection.")]
    rules = [r.get("type") for r in data.get("protection_rules") or []]
    out = []
    if "required_reviewers" not in rules:
        out.append(Finding("TG003", "error", file, job,
                           f"environment '{name}' has no required reviewers, so it does not stop a pushed tag from publishing "
                           "(zotero-mcp-server's 'pypi' environment was like this). Add a reviewer in Settings > Environments."))
    if not data.get("deployment_branch_policy"):
        out.append(Finding("TG004", "warning", file, job,
                           f"environment '{name}' accepts deployments from any branch or tag. Limit it to your release tags."))
    return out


# ---- the audit -------------------------------------------------------------------------------

_NO_ENV = ("publishes on {how} with no 'environment:'. Anyone who can push a tag, or a stolen maintainer token, can release. "
           "Add a protected environment with required reviewers (and register that environment name in PyPI/npm trusted publishing).")
_NO_GUARD = ("nothing checks that the released commit is on the default branch, so a tag on an unreviewed commit "
             "publishes as-is (the zotero-mcp-server 0.18.1 pattern, 10 Dec 2026). Add 'uses: ysskrishna/tag-guard@v0' "
             "or 'git merge-base --is-ancestor' BEFORE the publish step, or in a job it needs. This is defence in depth: "
             "a tag push runs the workflow from the tagged commit, so the step can be edited away; required reviewers on the "
             "environment are what actually stop it.")
_LATE_GUARD = ("a branch check exists in this job but runs after (or later in the same step as) the publish command, "
               "so it cannot stop the release. Move it before the publish step, or into a job that the publish job needs.")


def _audit_jobs(jobs, file, how, ctx, pre_guarded=False, label="", depth=0):
    findings = []
    for name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        shown = f"{label}{name}"
        guarded_by_needs = pre_guarded or _needs_guarded(jobs, name)

        if _is_reusable(job):
            path, callee = _load_local(ctx["root"], job["uses"])
            if callee is not None:
                if depth < MAX_DEPTH:
                    findings += _audit_jobs(callee["jobs"], path, how, ctx, pre_guarded=guarded_by_needs,
                                            label=f"{shown} > ", depth=depth + 1)
                continue
            if not _looks_like_publish(name, job):
                continue
            findings.append(Finding("TG005", "warning", file, shown,
                f"calls reusable workflow '{job['uses']}' on {how}, which looks like a publish/release, but its steps cannot be read here, "
                "so its environment and guard cannot be verified. A caller job cannot set 'environment:' for a reusable workflow; "
                "make sure the publish job INSIDE it has an environment with required reviewers, and audit that file too."))
            if not guarded_by_needs:
                findings.append(Finding("TG002", "warning", file, shown,
                    "calls a reusable publish workflow but no job it needs checks that the released commit is on the default branch. "
                    "Add a guard job and 'needs:' it, or put the guard before the publish step inside the called workflow."))
            continue

        publishes, unguarded, late = _publish_info(job)
        if not publishes:
            continue
        if not job.get("environment"):
            findings.append(Finding("TG001", "error", file, shown, _NO_ENV.format(how=how)))
        elif ctx["repo"]:
            findings += check_environment(file, shown, job.get("environment"), ctx["repo"], ctx["fetch"], ctx["token"])
        if unguarded and not guarded_by_needs:
            findings.append(Finding("TG002", "warning", file, shown, _LATE_GUARD if late else _NO_GUARD))
    return findings


def audit_doc(doc, file="<workflow>", repo=None, fetch=None, token=None, root=None):
    if not isinstance(doc, dict):
        return []
    trig = _release_triggers(_triggers(doc))
    if not trig:
        return []
    ctx = {"repo": repo, "fetch": fetch or fetch_environment, "token": token, "root": root}
    return _audit_jobs(doc.get("jobs") or {}, file, ", ".join(trig), ctx)


def _repo_root(path):
    """Directory that contains the .github folder of 'path', so './.github/workflows/x.yml' calls resolve."""
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.basename(d) == ".github":
            return os.path.dirname(d)
        parent = os.path.dirname(d)
        if parent == d:
            return os.getcwd()
        d = parent


def audit_paths(paths, repo=None, fetch=None, token=None):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                files += [os.path.join(root, n) for n in sorted(names) if n.endswith((".yml", ".yaml"))]
        else:
            files.append(p)
    out = []
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                doc = yaml.safe_load(fh)
        except Exception as e:  # noqa: BLE001
            out.append(Finding("TG000", "warning", f, "-", f"could not parse YAML: {e}"))
            continue
        out += audit_doc(doc, f, repo=repo, fetch=fetch, token=token, root=_repo_root(f))
    return out
