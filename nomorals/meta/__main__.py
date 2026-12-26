"""``python -m nomorals.meta [action]``.

Standalone department surface: the parity query actions (status,
entries, find, verify, scan, reconcile, snapshot, diff, health,
proof, ...) plus the original department verbs demo|doctor|json
and the legacy dispatch actions scan|catalogue|verify|reconcile|
snapshot|diff|health|metrics|learning|qa with no query flags
(their JSON shapes are preserved). The local CLI is the
owner-sovereign surface, so scoped actions default to the local
owner scope; --tenant/--owner override. --root names the tree to
scan (legacy meaning), --home the NM_HOME root, --path the
snapshot file. Examples:
  python -m nomorals.meta status
  python -m nomorals.meta entries --limit 5
  python -m nomorals.meta doctor
  python -m nomorals.meta catalogue --status dormant
  python -m nomorals.meta scan --limit 5
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import META_QUERY_ACTIONS, format_meta_query, meta_query

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "json", "scan", "catalogue",
           "verify", "reconcile", "snapshot", "diff", "health",
           "metrics", "learning", "qa")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--limit",
                "--offset", "--contains", "--workers",
                "--scan-limit", "--text", "--json-out")
_ALIASES = {"catalogue": "entries", "catalog": "entries",
            "list": "entries", "doctor": "health",
            "demo": "proof", "verify_all": "verify",
            "learning_stats": "learning", "counts": "status_counts"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if not argv:
        return _legacy_main(["demo"])
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(prog="python -m nomorals.meta")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(META_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/find/dispatch: plain words")
    for flag in ("text", "contains", "keyword", "status"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--full", action="store_true", default=None)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--scan-limit", type=int, default=None)
    parser.add_argument("--root", dest="scan_root", default=None,
                        help="tree to scan (contains nomorals/)")
    parser.add_argument("--path", default=None,
                        help="snapshot file inside the home")
    parser.add_argument("--home", dest="root", default=None,
                        help="NM_HOME root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    action = _ALIASES.get(args.action, args.action)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words") \
                or value in ("", None):
            continue
        fields[key] = value
    if args.words:
        if action in ("command", "dispatch"):
            fields.setdefault("text", " ".join(args.words))
        elif action == "find":
            fields.setdefault("keyword", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = meta_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_meta_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
