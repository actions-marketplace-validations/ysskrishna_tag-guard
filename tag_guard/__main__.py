import argparse
import json
import os
import sys

from . import __version__
from .verify import verify


def main(argv=None):
    p = argparse.ArgumentParser(prog="tag-guard", description="Stop a pushed tag from publishing an unreviewed commit.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="scan workflows for publish jobs with no environment or no tag-on-branch guard")
    a.add_argument("paths", nargs="*", default=[".github/workflows"])
    a.add_argument("--format", choices=["text", "json", "github"], default="text")
    a.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    a.add_argument("--repo", help="owner/name: also read each publish environment's protection rules from the GitHub API "
                   "(uses GITHUB_TOKEN or GH_TOKEN if set)")
    v = sub.add_parser("verify", help="in CI: fail unless the commit is on the default (or a given) branch")
    v.add_argument("--sha")
    v.add_argument("--branch", action="append", help="allowed branch (repeatable); default: the repo default branch")
    v.add_argument("--remote", default="origin")
    v.add_argument("--no-fetch", action="store_true")
    v.add_argument("--require-signed-tag", metavar="TAG", help="also require TAG to carry a valid signature")
    v.add_argument("--allowed-signers", metavar="FILE", help="git allowed_signers file (or its content) that decides which SSH-signing keys are "
                   "trusted; env TAG_GUARD_ALLOWED_SIGNERS")
    v.add_argument("--gpg-public-key", metavar="FILE", help="exported armored GPG public key (or its content) that is the only key trusted for "
                   "a GPG-signed tag; env TAG_GUARD_GPG_PUBLIC_KEY")
    args = p.parse_args(argv)
    if args.cmd == "verify" and (args.allowed_signers or args.gpg_public_key) and not args.require_signed_tag:
        p.error("--allowed-signers / --gpg-public-key only apply together with --require-signed-tag TAG")

    if args.cmd == "audit":
        from .audit import audit_paths  # needs PyYAML; verify (the Action) runs on the stdlib alone

        fs = audit_paths(args.paths, repo=args.repo, token=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
        if args.format == "json":
            print(json.dumps([f.as_dict() for f in fs], indent=2))
        elif args.format == "github":
            for f in fs:
                print(f"::{f.level} file={f.file},title=tag-guard {f.rule}::job {f.job}: {f.message}")
        else:
            for f in fs:
                print(f)
            print(f"{len(fs)} finding(s)" if fs else "no findings")
        bad = [f for f in fs if f.level == "error" or (args.strict and f.level == "warning")]
        return 1 if bad else 0

    ok, msg = verify(sha=args.sha, branches=args.branch, remote=args.remote, fetch=not args.no_fetch,
                     require_signed_tag=args.require_signed_tag, allowed_signers=args.allowed_signers,
                     gpg_public_key=args.gpg_public_key)
    if not ok and os.environ.get("GITHUB_ACTIONS"):
        msg = "::error title=tag-guard::" + msg
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
