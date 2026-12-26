"""Richmsg standalone entry: ``python -m nomorals.richmsg``.

Delegates to the parity query (same composition chat and the HTTP
endpoint use). Examples:
  python -m nomorals.richmsg catalog
  python -m nomorals.richmsg status --json
  python -m nomorals.richmsg build --kind poll \\
      --fields '{"question":"Lunch?","options":["Sushi","Pizza"]}'
  python -m nomorals.richmsg card --amount-minor 25000 \\
      --currency USD --request-from owner --note thanks
Writes use the studio's fake transport and say so honestly; commerce
specs confirm before any send and no live traffic is sent here.
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import RICHMSG_QUERY_ACTIONS, format_richmsg_query, richmsg_query

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nomorals.richmsg")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(RICHMSG_QUERY_ACTIONS))
    parser.add_argument("--kind", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--occasion", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--palette", default="")
    parser.add_argument("--animation", default="")
    parser.add_argument("--seed", default="")
    parser.add_argument("--count", type=int, default=None)
    parser.add_argument("--amount-minor", type=int, default=None)
    parser.add_argument("--currency", default="")
    parser.add_argument("--request-from", default="")
    parser.add_argument("--note", default="")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--chat", dest="chat_id", default="")
    parser.add_argument("--to", default="")
    parser.add_argument("--sender", dest="sender_id", default="")
    parser.add_argument("--sender-name", default="")
    parser.add_argument("--chat-kind", default="")
    parser.add_argument("--mode", default="")
    parser.add_argument("--relation", default="")
    parser.add_argument("--intent", dest="intent_id", default="")
    parser.add_argument("--idempotency-key", default="")
    parser.add_argument("--confirm-token", default="")
    parser.add_argument("--fields", default="")
    parser.add_argument("--spec", default="")
    parser.add_argument("--design", default="")
    parser.add_argument("--personal", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json") or value in ("", None):
            continue
        if key in ("fields", "spec", "design", "personal"):
            try:
                value = json.loads(value)
            except ValueError:
                print(f"Rich messages: --{key} must be a JSON object",
                      file=sys.stderr)
                return 1
        fields[key] = value
    out = richmsg_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_richmsg_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
