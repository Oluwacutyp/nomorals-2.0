"""``python -m nomorals.visuals`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: legacy department verbs (default
  ``health`` with no arguments, as before);
- parity query: every other verb, or a department verb with
  query flags. The local CLI is the owner-sovereign surface,
  so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
Examples:
  python -m nomorals.visuals actions
  python -m nomorals.visuals status --json-out
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ('health', 'qa', 'speed', 'demo', 'learning', 'status', 'capabilities', 'parallel', 'backends')
_QUERY_FLAGS = ('--text', '--contains', '--name', '--detail', '--success', '--latency-ms', '--workers', '--home', '--tenant-id', '--owner-id', '--limit', '--offset', '--tenant', '--owner', '--json-out', '--failure') + ('--kind', '--surface', '--nodes', '--edges', '--x1', '--y1', '--x2', '--y2')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'pick': 'profile', 'validate': 'spec', 'frames': 'flight'}


def _query_main(argv: list[str]) -> int:
    from .query import (VISUALS_QUERY_ACTIONS,
                        format_visuals_query, visuals_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.visuals")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(VISUALS_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-") for a in VISUALS_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    parser.add_argument("--text", default="")
    parser.add_argument("--contains", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--detail", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--surface", default="")
    parser.add_argument("--nodes", default="")
    parser.add_argument("--edges", default="")
    parser.add_argument("--x1", type=float, default=None)
    parser.add_argument("--y1", type=float, default=None)
    parser.add_argument("--x2", type=float, default=None)
    parser.add_argument("--y2", type=float, default=None)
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
    action = _ALIASES.get(args.action.replace("-", "_"),
                          args.action.replace("-", "_"))
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words") \
                or value in ("", None):
            continue
        fields[key] = value
    if fields.get("nodes") and isinstance(fields["nodes"], str):
        fields["nodes"] = [w for w in str(fields["nodes"]).replace(
            " ", ",").split(",") if w.strip() != ""]
    if fields.get("edges") and isinstance(fields["edges"], str):
        pairs = []
        for part in str(fields["edges"]).split(","):
            if ">" in part:
                a, _, b = part.partition(">")
                pairs.append([a.strip(), b.strip()])
        fields["edges"] = pairs
    if args.words:
        joined = " ".join(args.words)
        if action in ('command', 'dispatch'):
            fields.setdefault("text", joined)
        elif action in (("specialists", "capabilities", "modules")
                + ('caps',)):
            fields.setdefault("contains", joined)
        elif action == "spec":
            fields.setdefault(
                "nodes",
                [w for w in joined.replace(" ", ",").split(",")
                 if w.strip() != ""])
        elif action == "profile":
            fields.setdefault("kind", joined)
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = visuals_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_visuals_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(not isinstance(arg, str) for arg in args):
        raise TypeError("argv must be a sequence of strings")
    if not args:
        from .department import main as department_main

        return department_main(args)
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in args[1:])
    if not has_query_flags and args[0] in _LEGACY:
        from .department import main as department_main

        return department_main(args)
    return _query_main(args)


main = _main

if __name__ == "__main__":
    raise SystemExit(_main())
