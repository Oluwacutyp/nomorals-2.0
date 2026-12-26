"""``python -m nomorals.context [action]``.

Standalone department surface: the wave-277 parity query actions
plus the original legacy verbs with no query flags (their JSON
shapes preserved via ``nomorals.context.department.main``; no
argv still runs the legacy doctor). The local CLI is the
owner-sovereign surface, so scoped actions default to the local
owner scope; --tenant/--owner override. --home names the
NM_HOME root. Structured content rides --sections/--records/
--history/--rooms as JSON. Examples:
  python -m nomorals.context status
  python -m nomorals.context snapshots --limit 5
  python -m nomorals.context tokens hello world
  python -m nomorals.context demo
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import CONTEXT_QUERY_ACTIONS, context_query
from .query import format_context_query

__all__ = ["main"]

_LEGACY = ("doctor", "capabilities", "stats", "self-test",
           "demo", "speed-proof", "status", "qa")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--name", "--json-out", "--offset", "--chat-key",
                "--sections", "--records", "--history", "--rooms",
                "--profile", "--ordering", "--max-tokens")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self-test": "proof", "stats": "store",
            "list": "snapshots", "describe": "snapshot",
            "save": "snapshot_save", "delete": "snapshot_delete",
            "prune": "snapshot_prune", "load": "snapshot_load",
            "scope": "scope_check", "cache": "cache_plan"}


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
        prog="python -m nomorals.context")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(CONTEXT_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail", "other",
                 "profile", "profile-kind", "ordering", "mode",
                 "chat-key", "platform", "kind", "sender-id",
                 "focus"):
        parser.add_argument(f"--{flag}", default="")
    for flag in ("sections", "records", "history", "rooms",
                 "keep"):
        parser.add_argument(f"--{flag}", default="",
                            help="JSON value")
    for flag in ("workers", "budget-tokens", "max-tokens",
                 "keep-last-n", "keep-n", "breakpoints"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--owner-chat", dest="is_owner_chat",
                        action="store_true", default=None)
    parser.add_argument("--owner-override",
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
        if key in ("action", "json_out", "words", "sections",
                   "records", "history", "rooms", "keep") \
                or value in ("", None):
            continue
        fields[key] = value
    for key in ("sections", "records", "history", "rooms", "keep"):
        raw = getattr(args, key)
        if raw:
            try:
                fields[key] = json.loads(raw)
            except ValueError:
                print(f"--{key} must be valid JSON",
                      file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch", "tokens",
                      "compress"):
            fields.setdefault("text", " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "sections", "profiles", "caps",
                        "snapshots"):
            fields.setdefault("contains", " ".join(args.words))
        elif action in ("snapshot", "snapshot_load",
                        "snapshot_delete", "snapshot_save"):
            fields.setdefault("name", args.words[0])
        elif action == "budget":
            fields.setdefault("profile", args.words[0])
        elif action == "sizing":
            fields.setdefault("profile_kind", args.words[0])
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = context_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_context_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
