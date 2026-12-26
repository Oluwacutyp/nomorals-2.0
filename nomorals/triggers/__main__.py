"""``python -m nomorals.triggers [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, templates, list, show, history, create,
enable, run, tick, ...) plus the original proof verbs
demo|doctor|health|json with no scope flags (their department
proof shapes are preserved). Examples:
  python -m nomorals.triggers status --root ~/.nomorals
  python -m nomorals.triggers list --tenant t1 --owner alice
  python -m nomorals.triggers templates --limit 2
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import (TRIGGERS_QUERY_ACTIONS, format_triggers_query,
                    triggers_query)

__all__ = ["main"]

_PROOF = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--ref", "--name", "--source",
                "--template", "--json")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv or (not has_query_flags and argv[0] in _PROOF):
        from .department import main as department_main
        return department_main(argv)
    parser = argparse.ArgumentParser(prog="python -m nomorals.triggers")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(TRIGGERS_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--ref", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--source", default="")
    parser.add_argument("--trigger-action", dest="trigger_action",
                        default="")
    parser.add_argument("--template", default="")
    parser.add_argument("--condition", default="",
                        help="JSON object")
    parser.add_argument("--action-params", dest="action_params",
                        default="", help="JSON object")
    parser.add_argument("--params", default="", help="JSON object")
    parser.add_argument("--mode", default="")
    parser.add_argument("--cooldown-s", dest="cooldown_s",
                        type=float, default=None)
    parser.add_argument("--poll-s", dest="poll_s", type=float,
                        default=None)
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
        if key in ("action", "json") or value in ("", None):
            continue
        if key in ("condition", "action_params", "params"):
            try:
                value = json.loads(value)
            except ValueError:
                print(f"--{key.replace('_', '-')} must be a JSON object",
                      file=sys.stderr)
                return 2
        fields[key] = value
    out = triggers_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_triggers_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
