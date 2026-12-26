"""``python -m nomorals.sources [action]``.

Standalone department surface: the parity query actions
(status, actions, specialists, software, alternatives, watchlist,
learning_entries, refresh_all, learn, ...) plus the original
department proof verbs health|doctor|demo|self-test|json with
no query flags (their department proof shapes are preserved).
The local CLI is the owner-sovereign surface, so scoped actions
default to the local owner scope; --tenant/--owner override.
Examples:
  python -m nomorals.sources status --root ~/.nomorals
  python -m nomorals.sources alternatives --name Photoshop
  python -m nomorals.sources watchlist
  python -m nomorals.sources learn --subject economics
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _department_main
from .query import (SOURCES_QUERY_ACTIONS, format_sources_query,
                    sources_query)

__all__ = ["main"]

_PROOF = ("health", "doctor", "demo", "self-test", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--name", "--subject", "--url",
                "--text", "--json-out")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv or (not has_query_flags and argv[0] in _PROOF):
        return _department_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.sources")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(SOURCES_QUERY_ACTIONS))
    for flag in ("text", "name", "url", "kind", "note", "subject",
                 "title", "provider", "format", "level",
                 "description", "provenance", "slug", "platform",
                 "license-tier", "category", "state", "from-slug",
                 "to-slug", "homepage", "license-id"):
        parser.add_argument(f"--{flag}", default="")
    for flag in ("categories", "platforms", "signals"):
        parser.add_argument(f"--{flag}", default="",
                            help="comma-separated list")
    for flag in ("critical", "open-source", "discontinued",
                 "active-only", "critical-only"):
        parser.add_argument(f"--{flag}", action="store_true",
                            default=None)
    parser.add_argument("--owner-lane", dest="owner",
                        action="store_true", default=None)
    for flag in ("since-year", "likes", "comments",
                 "alternatives-count", "workers"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out") or value in ("", None):
            continue
        if key in ("categories", "platforms", "signals"):
            value = [part.strip() for part in value.split(",")
                     if part.strip()]
        fields[key] = value
    out = sources_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_sources_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
