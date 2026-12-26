"""``python -m nomorals.tui [action]``.

Standalone department surface: the wave-274 parity query actions
plus the original legacy verbs with no query flags (their JSON
shapes preserved via ``nomorals.tui.department.main``). The
local CLI is the owner-sovereign surface, so scoped actions
default to the local owner scope; --tenant/--owner override.
--home names the NM_HOME root. Examples:
  python -m nomorals.tui status
  python -m nomorals.tui themes --limit 5
  python -m nomorals.tui demo
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import TUI_QUERY_ACTIONS, tui_query
from .query import format_tui_query

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json", "metrics", "learning", "specialists", "themes")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains", "--name", "--json-out", "--offset", "--width", "--height")
_ALIASES = {"demo": "proof", "selftest": "proof", "list": "themes", "keys": "keybindings"}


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
        prog="python -m nomorals.tui")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(TUI_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "theme", "notation", "query", "detail"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel lanes (0 = sized to work)")
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--height", type=int, default=None)
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--success", action="store_true", default=None)
    parser.add_argument("--failure", dest="success", action="store_false", default=None)
    parser.add_argument("--home", default=None,
                        help="NM_HOME root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    action = _ALIASES.get(args.action, args.action)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words") \
                or value in ("", None):
            continue
        fields[key] = value
    if args.words:
        if action in ("command", "dispatch", "search", "fuzzy"):
            fields.setdefault("text", " ".join(args.words))
        elif action in ("theme", "themes", "specialists", "capabilities"):
            fields.setdefault("contains", " ".join(args.words))
        elif action == "parse_key":
            fields.setdefault("notation", args.words[0])
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = tui_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_tui_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
