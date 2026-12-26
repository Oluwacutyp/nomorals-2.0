"""``python -m nomorals.legacy [action]``.

Standalone department surface: the wave-285 parity query actions
plus the original legacy department verbs with no query flags
(their JSON shapes preserved via
``nomorals.legacy.department.main``; no arguments still runs
the legacy demo). The local CLI is the owner-sovereign surface,
so scoped actions default to the local owner scope;
--tenant/--owner override. --home names the NM_HOME root.
--will/--watch take JSON objects (counts/arithmetic only out;
seal/reveal stay on ``/legacy`` with the vault).
Examples:
  python -m nomorals.legacy status
  python -m nomorals.legacy will-summary
  python -m nomorals.legacy watch-check --days 30
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import LEGACY_QUERY_ACTIONS, format_legacy_query
from .query import legacy_query

__all__ = ["main"]

# Legacy-only department verbs (no query flags = legacy JSON
# surface); demo/json are legacy-only, doctor/health are query
# actions only when query flags ride along.
_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--will", "--watch", "--days", "--today",
                "--json-out", "--offset", "--name", "--limit")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "summary": "will_summary", "show": "will_summary",
            "watch": "watch_status", "validate": "will_validate",
            "list": "specialists"}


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
        prog="python -m nomorals.legacy")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(LEGACY_QUERY_ACTIONS) + list(_ALIASES)
        + [a.replace("_", "-") for a in LEGACY_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail", "today"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--will", default="",
                        help="will row JSON object")
    parser.add_argument("--watch", default="",
                        help="watch row JSON object")
    parser.add_argument("--days", type=int, default=None,
                        help="watch silence window in days")
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel lanes (0 = sized to work)")
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--home", default=None,
                        help="NM_HOME root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id",
                        default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    action = _ALIASES.get(args.action.replace("-", "_"),
                          args.action.replace("-", "_"))
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words", "will",
                   "watch") or value in ("", None):
            continue
        fields[key] = value
    for key in ("will", "watch"):
        raw = getattr(args, key)
        if raw:
            try:
                fields[key] = json.loads(raw)
            except ValueError:
                print(f"--{key} must be JSON", file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch"):
            fields.setdefault("text", " ".join(args.words))
        elif action in ("specialists", "capabilities"):
            fields.setdefault("contains", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = legacy_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_legacy_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
