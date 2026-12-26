"""``python -m nomorals.system_profile [action]``.

Standalone department surface: the parity query actions (status,
show, line, gaps, cached, live, apps, audit, history, health,
refresh, proof, ...) plus the original department verbs
demo|doctor|health|json with no query flags (their JSON shapes
are preserved). The local CLI is the owner-sovereign surface, so
scoped actions default to the local owner scope; --tenant/--owner
override. --home names the NM_HOME root, --path the ledger file
inside it. Examples:
  python -m nomorals.system_profile status
  python -m nomorals.system_profile apps --limit 5
  python -m nomorals.system_profile doctor
  python -m nomorals.system_profile gaps
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import (SYSTEM_PROFILE_QUERY_ACTIONS,
                    format_system_profile_query,
                    system_profile_query)

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--limit",
                "--offset", "--contains", "--query", "--workers",
                "--max-age", "--probe-timeout", "--text",
                "--public-ip", "--full", "--json-out")
_ALIASES = {"demo": "proof", "doctor": "health",
            "learning_stats": "learning", "snapshots": "history",
            "speed_proof": "proof", "list": "apps"}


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
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.system_profile")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(SYSTEM_PROFILE_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/dispatch/apps: plain words")
    for flag in ("text", "contains", "query", "configured-kind"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--full", action="store_true", default=None)
    parser.add_argument("--public-ip", action="store_true",
                        default=None)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--max-age", dest="max_age_s", type=float,
                        default=None)
    parser.add_argument("--probe-timeout", dest="probe_timeout_s",
                        type=float, default=None)
    parser.add_argument("--path", default=None,
                        help="ledger file inside the home")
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
        elif action == "apps":
            fields.setdefault("query", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = system_profile_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_system_profile_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
