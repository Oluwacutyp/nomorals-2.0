"""``python -m nomorals.archives [action]``.

Standalone department surface: the wave-280 parity query
actions plus the original legacy verbs with no query flags
(their shapes preserved via
``nomorals.archives.department.main``; no argv still runs
the legacy demo proof). The local CLI is the owner-sovereign
surface, so scoped actions default to the local owner scope;
--tenant/--owner override. --home names the NM_HOME root.
Examples:
  python -m nomorals.archives status
  python -m nomorals.archives bundles
  python -m nomorals.archives bundle_create demo --members '[{"name":"a.txt","text":"hi"}]'
  python -m nomorals.archives demo
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import ARCHIVES_QUERY_ACTIONS, archives_query
from .query import format_archives_query

__all__ = ["main"]

_LEGACY = ("demo", "doctor", "health", "json", "metrics",
           "learning", "specialists")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--name", "--json-out", "--offset", "--members",
                "--text", "--query", "--container", "--limit",
                "--member-names", "--data-b64")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self-test": "proof", "stats": "store",
            "list": "bundles", "create": "bundle_create",
            "verify": "bundle_verify", "read": "bundle_read",
            "search": "index_search",
            "refresh": "index_refresh", "prune": "index_prune",
            "compare": "manifest_compare"}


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
        prog="python -m nomorals.archives")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(ARCHIVES_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="bundle name / plain words")
    for flag in ("text", "contains", "query", "name", "detail",
                 "mode", "kind", "container", "format",
                 "member", "data-b64"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--members", default="",
                        help="JSON list of {name, text}")
    parser.add_argument("--member-names", default="",
                        help="JSON list of member names")
    parser.add_argument("--before", default="",
                        help="JSON manifest object")
    parser.add_argument("--after", default="",
                        help="JSON manifest object")
    for flag in ("workers", "count", "size-kib"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--owner-lane", dest="owner",
                        action="store_true", default=None)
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
    json_keys = ("members", "member_names", "before", "after")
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
                print(f"--{key.replace('_', '-')} must be "
                      "valid JSON", file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch", "index_search"):
            fields.setdefault(
                "query" if action == "index_search" else "text",
                " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "bundles", "formats"):
            fields.setdefault("contains",
                              " ".join(args.words))
        elif action in ("bundle_create", "bundle_list",
                        "bundle_verify", "bundle_read",
                        "extract", "index_refresh",
                        "outcome_record"):
            fields.setdefault("name", args.words[0])
        elif action in ("identify", "digest"):
            fields.setdefault("text", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = archives_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_archives_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
