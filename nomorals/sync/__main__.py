"""``python -m nomorals.sync [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, list, show, namespaces, put, push, pull,
preview, ...) plus the original proof verbs demo|doctor|health|
json with no scope flags (their department proof shapes are
preserved). Examples:
  python -m nomorals.sync status --root ~/.nomorals
  python -m nomorals.sync list --tenant t1 --owner alice
  python -m nomorals.sync namespaces --tenant t1 --owner alice
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import SYNC_QUERY_ACTIONS, format_sync_query, sync_query

__all__ = ["main"]

_PROOF = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--key", "--name", "--peer-db",
                "--hub-url", "--json")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv or (not has_query_flags and argv[0] in _PROOF):
        from .department import main as department_main
        return department_main(argv)
    parser = argparse.ArgumentParser(prog="python -m nomorals.sync")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(SYNC_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--key", default="")
    parser.add_argument("--value", default="", help="JSON value")
    parser.add_argument("--records", default="",
                        help="JSON object of objects")
    parser.add_argument("--name", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--amount", type=int, default=None)
    parser.add_argument("--direction", default="")
    parser.add_argument("--peer-db", dest="peer_db", default="")
    parser.add_argument("--hub-url", dest="hub_url", default="")
    parser.add_argument("--hub", action="store_true")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--owner", dest="owner_id", default="")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json") or value in ("", None, False):
            continue
        if key in ("value", "records"):
            try:
                value = json.loads(value)
            except ValueError:
                print(f"--{key} must be JSON", file=sys.stderr)
                return 2
        fields[key] = value
    out = sync_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_sync_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
