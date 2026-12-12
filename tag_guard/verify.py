"""Runtime check: is the commit being released reachable from an allowed branch (and, optionally, is the tag signed)?"""
import json
import os
import shutil
import subprocess
import tempfile

ENV_ALLOWED_SIGNERS = "TAG_GUARD_ALLOWED_SIGNERS"
ENV_GPG_KEY = "TAG_GUARD_GPG_PUBLIC_KEY"

SIGNING_HELP = (
    "Pass the public key(s) you trust: for an SSH-signed tag use --allowed-signers FILE (a git allowed_signers file, "
    "one line per signer: 'you@example.com ssh-ed25519 AAAA...'), for a GPG-signed tag use --gpg-public-key FILE "
    "(an exported armored public key). In the Action: inputs 'allowed-signers' / 'gpg-public-key'. "
    "Both also accept the file CONTENT, and can be set with the env vars " + ENV_ALLOWED_SIGNERS + " / " + ENV_GPG_KEY + "."
)


def _git(*args, cwd=None, env=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env)


def default_branch(env=None):
    env = os.environ if env is None else env
    if env.get("TAG_GUARD_BRANCH"):
        return env["TAG_GUARD_BRANCH"]
    path = env.get("GITHUB_EVENT_PATH")
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                b = json.load(fh).get("repository", {}).get("default_branch")
            if b:
                return b
        except Exception:  # noqa: BLE001
            pass
    return "main"


# ---- signed tags -----------------------------------------------------------------------------

def explain_signature_failure(tag, stderr):
    """Turn git/gpg/ssh-keygen output into an actionable message."""
    s = (stderr or "").strip()
    low = s.lower()
    short = s.replace("\n", " | ")[:300]
    head = f"tag {tag} failed signature verification"
    if "no signature found" in low:
        return f"{head}: the tag is annotated but not signed. Re-create it with 'git tag -s {tag}' (GPG) or with gpg.format=ssh and user.signingkey set, then push it."
    if "allowedsignersfile" in low and ("needs to be configured" in low or "not set" in low or "must be" in low):
        return f"{head}: no allowed-signers file is configured for SSH signatures. {SIGNING_HELP}"
    if "no principal matched" in low or "could not verify signature" in low or "no matching principal" in low:
        return (f"{head}: the SSH signature is not from a key listed in the allowed-signers file. Add the signer's line "
                f"('principal ssh-ed25519 AAAA...') to it, or sign with a listed key. ({short})")
    if "no public key" in low or "can't check signature" in low or "cannot check signature" in low or "public key not found" in low:
        return f"{head}: the signing key is not in the keyring, so it cannot be checked. {SIGNING_HELP} ({short})"
    if "bad signature" in low:
        return f"{head}: BAD signature - the tag object was modified after signing, or signed by a different key. ({short})"
    if "cannot run gpg" in low or "gpg: command not found" in low or "failed to run gpg" in low or "gpg failed to sign" in low:
        return f"{head}: gpg is not installed or not runnable on this machine. Install gnupg (and openssh-client for SSH signatures). ({short})"
    if "ssh-keygen" in low and ("not found" in low or "no such file" in low):
        return f"{head}: ssh-keygen is not available (needed to verify SSH signatures). Install openssh-client and use git >= 2.34. ({short})"
    return f"{head}: {short or 'git verify-tag returned an error with no output'}. If the key is simply unknown here: {SIGNING_HELP}"


def _materialize(value, tmpdir, name, what):
    """'value' is an existing file path or the file content itself; return a path."""
    value = value.strip()
    if os.path.isfile(value):
        return value
    if "\n" in value or " " in value or value.startswith("-----BEGIN"):
        path = os.path.join(tmpdir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(value + "\n")
        return path
    raise ValueError(f"{what} '{value[:80]}' is not an existing file. {SIGNING_HELP}")


def verify_signed_tag(tag, cwd=None, allowed_signers=None, gpg_public_key=None, env=None):
    """Return (ok, message). Only the keys you pass (or, if you pass none, the machine's own keyring and
    gpg.ssh.allowedSignersFile) are trusted."""
    env = os.environ if env is None else env
    allowed_signers = allowed_signers or env.get(ENV_ALLOWED_SIGNERS) or None
    gpg_public_key = gpg_public_key or env.get(ENV_GPG_KEY) or None

    kind = _git("cat-file", "-t", f"refs/tags/{tag}", cwd=cwd)
    if kind.returncode != 0:
        return False, (f"tag {tag} not found in this checkout. Fetch it first "
                       f"(git fetch --force origin refs/tags/{tag}:refs/tags/{tag}).")
    if kind.stdout.strip() != "tag":
        return False, (f"tag {tag} is a lightweight tag, which cannot carry a signature. "
                       f"Create an annotated signed tag with 'git tag -s {tag}' and push it.")

    tmp = tempfile.mkdtemp(prefix="tag-guard-")
    try:
        cmd, genv = [], dict(env)
        try:
            if allowed_signers:
                path = _materialize(allowed_signers, tmp, "allowed_signers", "allowed-signers")
                cmd += ["-c", f"gpg.ssh.allowedSignersFile={path}"]
            if gpg_public_key:
                keyfile = _materialize(gpg_public_key, tmp, "key.asc", "gpg-public-key")
                home = os.path.join(tmp, "gnupg")
                os.mkdir(home, 0o700)
                genv["GNUPGHOME"] = home
                imp = subprocess.run(["gpg", "--batch", "--no-tty", "--import", keyfile], capture_output=True, text=True, env=genv)
                if imp.returncode != 0:
                    return False, f"could not import gpg-public-key: {imp.stderr.strip()[:200]}. It must be an exported public key ('gpg --armor --export KEYID')."
        except ValueError as e:
            return False, str(e)
        except FileNotFoundError:
            return False, "gpg is not installed, so gpg-public-key cannot be imported. Install gnupg."
        try:
            r = _git(*cmd, "verify-tag", tag, cwd=cwd, env=genv)
        finally:
            if gpg_public_key and shutil.which("gpgconf"):
                subprocess.run(["gpgconf", "--kill", "all"], capture_output=True, env=genv)
        if r.returncode != 0:
            return False, explain_signature_failure(tag, r.stderr + "\n" + r.stdout)
        return True, f"tag {tag} has a valid signature"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify(sha=None, branches=None, remote="origin", fetch=True, require_signed_tag=None, cwd=None,
           allowed_signers=None, gpg_public_key=None):
    """Return (ok, message)."""
    sha = sha or os.environ.get("GITHUB_SHA") or _git("rev-parse", "HEAD", cwd=cwd).stdout.strip()
    branches = branches or [default_branch()]
    if require_signed_tag:
        ok, msg = verify_signed_tag(require_signed_tag, cwd=cwd, allowed_signers=allowed_signers, gpg_public_key=gpg_public_key)
        if not ok:
            return False, msg
    errors = []
    for b in branches:
        ref = f"refs/remotes/{remote}/{b}"
        if fetch:
            _git("fetch", "--no-tags", "--quiet", remote, f"+refs/heads/{b}:{ref}", cwd=cwd)
        if _git("rev-parse", "--verify", "--quiet", ref, cwd=cwd).returncode != 0:
            if _git("rev-parse", "--verify", "--quiet", f"refs/heads/{b}", cwd=cwd).returncode == 0:
                ref = f"refs/heads/{b}"
            else:
                errors.append(f"branch {b} not found")
                continue
        r = _git("merge-base", "--is-ancestor", sha, ref, cwd=cwd)
        if r.returncode == 0:
            return True, f"ok: {sha[:12]} is on {b}"
        if r.returncode != 1:
            errors.append(f"git merge-base failed for {b}: {r.stderr.strip()[:200]} (check out with fetch-depth: 0)")
    if errors:
        return False, "; ".join(errors)
    return False, (f"refusing to release: {sha[:12]} is not on {', '.join(branches)}. "
                   "Merge it through a reviewed PR first, then tag the merge commit.")
