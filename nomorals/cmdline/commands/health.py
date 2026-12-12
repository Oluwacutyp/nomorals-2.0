"""``nm health`` — the health organ on the console.

    nm health [status] [--json]
    nm health caps | help | failures [--limit N]
    nm health log <text...> | search <text...> | ask <question...>
    nm health timeline [n] | summary [days]      (0 = all)
    nm health readiness | week | patterns [--days N]
    nm health route <symptoms...> | costs | prep [symptoms...]
    nm health visited <notes...> | exercise <tail...>
    nm health meal <photo> | proof <photo>
    nm health form <video> <exercise> | gait <video>
    nm health gate | burnout | family

Same service layer chat ``/health`` and the ``health`` brain tool
run (``nomorals.health.service.health_action``) over the same
owner-scoped timeline. Tracking/coaching only — not a doctor.
Exit 0 on success, 1 when the action reports not-ok (honest gaps
included: no synced biometrics, vision unavailable, empty usage).
"""

from __future__ import annotations

import argparse
import json
from typing import Any

__all__ = ["_cmd_health", "add_health_parser"]


def add_health_parser(sub: Any, aliases: list[str] | None = None) -> None:
    """Parser wiring (called from cmdline/parser.py at integration)."""
    p = sub.add_parser(
        "health", aliases=aliases or [],
        help="health organ: timeline, readiness, patterns, form, caps",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("health_query", nargs="*", default=[],
                   help="action and its arguments (see nm health help)")
    p.add_argument("--days", type=int, default=None,
                   help="summary/patterns window in days (0 = all)")
    p.add_argument("--limit", type=int, default=None,
                   help="timeline/search/failures rows (0 = all)")
    p.add_argument("--json", action="store_true", help="Output as JSON")


def _cmd_health(args: argparse.Namespace, context: Any = None) -> int:
    from ...health.service import health_action, strip_markup

    words = list(getattr(args, "health_query", None) or [])
    action = words[0].lower() if words else "status"
    rest = words[1:]
    kwargs: dict[str, Any] = {}
    if getattr(args, "days", None) is not None:
        kwargs["days"] = int(args.days)
    if getattr(args, "limit", None) is not None:
        kwargs["limit"] = int(args.limit)
    if action == "summary" and rest and rest[0].isdigit():
        kwargs.setdefault("days", int(rest[0]))
    elif action == "timeline" and rest and rest[0].isdigit():
        kwargs.setdefault("limit", int(rest[0]))
    elif action in ("meal", "gait", "proof"):
        kwargs["path"] = rest[0] if rest else ""
    elif action == "form":
        kwargs["path"] = rest[0] if rest else ""
        kwargs["exercise"] = rest[1] if len(rest) > 1 else ""
    else:
        kwargs["text"] = " ".join(rest)
    result = health_action(action, **kwargs)
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
    else:
        print(strip_markup(result.get("text", "")))
    return 0 if result.get("ok") else 1
