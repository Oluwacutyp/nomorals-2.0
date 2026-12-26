"""Themes standalone entry: ``python -m nomorals.themes``.

Delegates to the parity query (same composition chat, brain and the
HTTP endpoint use). Examples:
  python -m nomorals.themes presets
  python -m nomorals.themes status --json
  python -m nomorals.themes check --tenant t1 --chat 123@g.us
  python -m nomorals.themes set_preset --tenant t1 --chat 123@g.us \
      --actor u1 --actor-role admin --name emerald
Writes use the department's fake transport and report
sent-unverified honestly; no live WhatsApp traffic is sent here.
"""
from __future__ import annotations

import argparse
import json
import sys

from .query import THEMES_QUERY_ACTIONS, format_themes_query, themes_query

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nomorals.themes")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(THEMES_QUERY_ACTIONS))
    parser.add_argument("--name", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--light", default="")
    parser.add_argument("--dark", default="")
    parser.add_argument("--dim", type=float, default=None)
    parser.add_argument("--stock-id", default="")
    parser.add_argument("--animated-id", default="")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--chat", dest="chat_id", default="")
    parser.add_argument("--chat-kind", default="")
    parser.add_argument("--actor", dest="actor_id", default="")
    parser.add_argument("--actor-role", default="")
    parser.add_argument("--sender-role", default="")
    parser.add_argument("--edit-info", default="")
    parser.add_argument("--route", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json") and v not in ("", None)}
    out = themes_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_themes_query(out), file=sys.stdout if out.get("ok")
              else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
