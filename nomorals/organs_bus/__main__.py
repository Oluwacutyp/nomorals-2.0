"""Standalone entry: ``python -m nomorals.organs_bus [action] [flags]``.

Legacy department actions keep their exact shapes with no flags
(``demo|doctor|health|json`` — the standalone proof / doctor).
Every parity-query action, and any legacy action given query
flags, delegates to
:func:`nomorals.organs_bus.query.organs_bus_query` — the same
composition the brain tool and ``GET/POST /v1/devon/organs_bus``
use. Examples:
  python -m nomorals.organs_bus status
  python -m nomorals.organs_bus pending --dst organ-a --limit 5
  python -m nomorals.organs_bus publish --kind finding --dst organ-a
  python -m nomorals.organs_bus dead --json
Reads create nothing; the store is ``$NM_HOME/organ_events.jsonl``
(owner override ``NM_ORGAN_BUS_PATH``).
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _department_main
from .query import (ORGANS_BUS_QUERY_ACTIONS, format_organs_bus_query,
                    organs_bus_query)

__all__ = ["main"]

_LEGACY = {"demo", "doctor", "health", "json"}


def main(argv: list[str] | None = None) -> int:
    if isinstance(argv, (str, bytes)):
        print("organs_bus: argv must be a list of arguments",
              file=sys.stderr)
        return 2
    args_list = list(sys.argv[1:] if argv is None else argv)
    if not args_list or (args_list[0] in _LEGACY
                         and len(args_list) == 1):
        return _department_main(args_list)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.organs_bus")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(ORGANS_BUS_QUERY_ACTIONS)
                        + ["doctor", "dead-letters", "stats"])
    parser.add_argument("--text", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--src", default="")
    parser.add_argument("--dst", default="")
    parser.add_argument("--topic", default="")
    parser.add_argument("--event-id", default="")
    parser.add_argument("--reason", default="")
    parser.add_argument("--payload", default="")
    parser.add_argument("--priority", type=float, default=None)
    parser.add_argument("--owner", action="store_true")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--max-pending", type=int, default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(args_list)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "payload")
              and v not in ("", None, False)}
    if args.payload:
        try:
            fields["payload"] = json.loads(args.payload)
        except ValueError:
            print("organs_bus: --payload must be a JSON object",
                  file=sys.stderr)
            return 2
    out = organs_bus_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_organs_bus_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
