"""Audiosticker standalone entry: ``python -m nomorals.audiosticker``.

Delegates to the parity query (same composition chat, brain and the
HTTP endpoint use). Examples:
  python -m nomorals.audiosticker status
  python -m nomorals.audiosticker claims
  python -m nomorals.audiosticker arm --tenant t1 --user alice \\
      --chat 120363@g.us
  python -m nomorals.audiosticker submit_photo --tenant t1 \\
      --user alice --chat 120363@g.us --image-file cat.png
Builds convert with real ffmpeg when present and send over a fake
transport; proto field claims stay unverified, sent-unverified at best.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

from .query import (AUDIOSTICKER_QUERY_ACTIONS,
                    audiosticker_query, format_audiosticker_query)

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nomorals.audiosticker")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(AUDIOSTICKER_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--user", dest="user_id", default="")
    parser.add_argument("--chat", dest="chat_id", default="")
    parser.add_argument("--pack-name", default="")
    parser.add_argument("--pack-author", default="")
    parser.add_argument("--image-file", default="")
    parser.add_argument("--audio-file", default="")
    parser.add_argument("--video-file", default="")
    parser.add_argument("--webp-file", default="")
    parser.add_argument("--ogg-file", default="")
    parser.add_argument("--seconds", type=float, default=None)
    parser.add_argument("--platform", default="")
    parser.add_argument("--state-filter", default="")
    parser.add_argument("--session-id", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "image_file", "audio_file",
                           "video_file", "webp_file", "ogg_file")
              and v not in ("", None)}
    for flag, field in (("image_file", "image_b64"),
                        ("audio_file", "audio_b64"),
                        ("video_file", "video_b64"),
                        ("webp_file", "webp_b64"),
                        ("ogg_file", "ogg_b64")):
        path = getattr(args, flag)
        if path:
            try:
                raw = Path(path).expanduser().read_bytes()
            except OSError:
                print("Audiosticker: media file is unreadable",
                      file=sys.stderr)
                return 1
            fields[field] = base64.b64encode(raw).decode()
    out = audiosticker_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_audiosticker_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
