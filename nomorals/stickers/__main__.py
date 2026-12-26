"""Stickers standalone entry: ``python -m nomorals.stickers``.

Delegates to the parity query (same composition chat, brain and the
HTTP endpoint use). Examples:
  python -m nomorals.stickers status
  python -m nomorals.stickers list --actor alice@s.whatsapp.net
  python -m nomorals.stickers list --principal-kind group \
      --principal 120363@g.us --actor alice@s.whatsapp.net
  python -m nomorals.stickers save --actor alice@s.whatsapp.net \
      --name cat --pack animals --data-file cat.webp
Reactions use a fake transport and report sent-unverified honestly;
no live WhatsApp/Telegram traffic is sent here.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

from .query import (STICKERS_QUERY_ACTIONS, format_stickers_query,
                    stickers_query)

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nomorals.stickers")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(STICKERS_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--query", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--pack", default="")
    parser.add_argument("--tag", action="append", dest="tags", default=[])
    parser.add_argument("--ref", default="")
    parser.add_argument("--principal-kind", default="")
    parser.add_argument("--principal", dest="principal_id", default="")
    parser.add_argument("--actor", dest="actor_id", default="")
    parser.add_argument("--actor-role", default="")
    parser.add_argument("--animated", choices=("true", "false"),
                        default=None)
    parser.add_argument("--data-b64", default="")
    parser.add_argument("--data-file", default="")
    parser.add_argument("--emoji", action="append", dest="emojis",
                        default=[])
    parser.add_argument("--count", type=int, default=None)
    parser.add_argument("--target", default="")
    parser.add_argument("--sequence-id", default="")
    parser.add_argument("--event", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "data_file")
              and v not in ("", None, [])}
    if "animated" in fields:
        fields["animated"] = fields["animated"] == "true"
    if args.data_file:
        try:
            raw = Path(args.data_file).expanduser().read_bytes()
        except OSError:
            print("Stickers: data file is unreadable", file=sys.stderr)
            return 1
        fields["data_b64"] = base64.b64encode(raw).decode()
    out = stickers_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_stickers_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
