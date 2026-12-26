"""``python -m nomorals.console [action]``.

Standalone department surface: the wave-278 parity query actions
plus the original legacy verbs with no query flags (their JSON
shapes preserved via ``nomorals.console.department.main``; no
argv still runs the legacy demo). The local CLI is the
owner-sovereign surface, so scoped actions default to the local
owner scope; --tenant/--owner override. --home names the
NM_HOME root. Structured content rides --snapshot/--state/
--events/--entries as JSON. Examples:
  python -m nomorals.console status
  python -m nomorals.console themes
  python -m nomorals.console search dash
  python -m nomorals.console demo
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import CONSOLE_QUERY_ACTIONS, console_query
from .query import format_console_query

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json", "tool-spec")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--name", "--json-out", "--offset", "--mode",
                "--snapshot", "--state", "--events", "--entries",
                "--commands", "--queries", "--views", "--style",
                "--format", "--text", "--query")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self-test": "proof", "stats": "store",
            "complete": "search", "theme": "themes",
            "avatar": "banner", "tip": "banner",
            "cockpit": "dashboard", "termux": "dashboard",
            "palette": "widgets", "lanes": "store",
            "events": "store", "event-stats": "store",
            "plain-summary": "dashboard", "run-many": "run",
            "save": "recording_save", "load": "recording_load"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if not argv:
        return _legacy_main([])
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.console")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(CONSOLE_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "query", "name", "detail",
                 "mode", "style", "format", "title", "organ",
                 "severity", "role", "label"):
        parser.add_argument(f"--{flag}", default="")
    json_keys = ("snapshot", "state", "events", "entries",
                 "rows", "values", "commands", "queries",
                 "prefixes", "views", "adapters", "labels",
                 "headers")
    for flag in json_keys:
        parser.add_argument(f"--{flag}", default="",
                            help="JSON value")
    for flag in ("workers", "width", "seed", "tokens"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    for flag in ("value", "ngn", "window-s", "latency-ms"):
        parser.add_argument(f"--{flag}", type=float, default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--color", action="store_true",
                        default=None)
    parser.add_argument("--no-color", dest="color",
                        action="store_false", default=None)
    parser.add_argument("--battery-low", action="store_true",
                        default=None)
    parser.add_argument("--owner-lane", dest="owner",
                        action="store_true", default=None)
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
        if key in ("action", "json_out", "words") + json_keys \
                or value in ("", None):
            continue
        fields[key] = value
    for key in json_keys:
        raw = getattr(args, key)
        if raw:
            try:
                fields[key] = json.loads(raw)
            except ValueError:
                print(f"--{key} must be valid JSON",
                      file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch", "run", "search"):
            fields.setdefault(
                "query" if action == "search" else "text",
                " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "themes", "commands"):
            fields.setdefault("contains", " ".join(args.words))
        elif action in ("theme_set", "export",
                        "recording_save", "recording_load"):
            fields.setdefault("name", args.words[0])
        elif action == "banner":
            fields.setdefault("style", args.words[0])
        elif action == "dashboard":
            fields.setdefault("mode", args.words[0])
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = console_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_console_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
