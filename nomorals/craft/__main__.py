"""``python -m nomorals.craft [action]``.

Standalone department surface: the wave-283 parity query actions
plus the original legacy department verbs with no query flags
(their JSON shapes preserved via
``nomorals.craft.department.main``). The local CLI is the
owner-sovereign surface, so scoped actions default to the local
owner scope; --tenant/--owner override. --home names the
NM_HOME root. Examples:
  python -m nomorals.craft status
  python -m nomorals.craft compose --goal "build a site"
  python -m nomorals.craft level L3
  python -m nomorals.craft demo
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import CRAFT_QUERY_ACTIONS, craft_query
from .query import format_craft_query

__all__ = ["main"]

# Legacy-only department verbs (no query action); every other
# verb is the parity query. ``python -m nomorals.craft.department``
# keeps the full legacy JSON surface.
_LEGACY = ("speed", "parallel", "demo")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--goal", "--preset", "--domain", "--occupation",
                "--level", "--json-out", "--offset", "--name",
                "--limit", "--writes")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "domains": "seed_domains", "domain": "seed_domain",
            "plan": "compose", "list": "specialists"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if not argv:
        return _legacy_main(["demo"])
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not has_query_flags and argv[0] in _LEGACY \
            and len(argv) == 1:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.craft")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(CRAFT_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail", "goal",
                 "preset", "domain", "occupation", "level"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--writes", action="append", default=None,
                        help="declared write (repeatable)")
    for flag in ("live-knowledge", "draft-knowledge", "produced",
                 "tool-executed", "operated"):
        parser.add_argument(f"--{flag}", action="store_true",
                            default=None)
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel lanes (0 = sized to work)")
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--home", default=None,
                        help="NM_HOME root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id",
                        default="owner")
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
        if action in ("command", "dispatch", "level"):
            fields.setdefault("text", " ".join(args.words))
        elif action == "compose":
            fields.setdefault("goal", " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "seed_domains", "presets"):
            fields.setdefault("contains", " ".join(args.words))
        elif action in ("seed_domain", "occupations"):
            fields.setdefault("domain", " ".join(args.words))
        elif action == "preset":
            fields.setdefault("preset", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = craft_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_craft_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
