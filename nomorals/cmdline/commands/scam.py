"""``nm scam`` — general scam assessment from the console.

    nm scam assess <message/text/link> [--mode strict] [--links feeds] [--json]
    nm scam listing <link or listing text> [--json]
    nm scam status | caps [--json]

Same organ and composition as chat /scam and the scam_assess
brain tool: descriptor + structural URL scoring, listing checks
delegated to property.scam, feed evidence (links=feeds) delegated
to the group scam-link ladder. Exit code: 0 ok/review, 1
suspicious, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_scam"]


def _cmd_scam(args: argparse.Namespace, context: Any) -> int:
    from ...scam.surface import format_assessment, format_caps, format_status
    from ...tools.scam import composed_assess

    parts = list(getattr(args, "target", None) or [])
    verb = parts[0].lower() if parts else ""
    if verb not in ("assess", "listing", "status", "caps"):
        # Bare text is the message to assess.
        verb, body = "assess", " ".join(parts).strip()
    else:
        body = " ".join(parts[1:]).strip()
    as_json = bool(getattr(args, "json", False))
    try:
        result = composed_assess(
            verb, body,
            threshold_mode=str(getattr(args, "mode", "") or ""),
            link_mode=str(getattr(args, "links", "") or ""))
    except ValueError as exc:
        print(f"scam: {exc} — nm scam assess <message> | "
              f"nm scam listing <link> | nm scam status | nm scam caps",
              file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    elif verb == "status":
        print(format_status(result))
    elif verb == "caps":
        print(format_caps(result))
    else:
        print(format_assessment(
            result,
            title="LISTING ASSESSMENT" if verb == "listing"
            else "MESSAGE ASSESSMENT"))
    return 1 if result.get("verdict") == "suspicious" else 0
