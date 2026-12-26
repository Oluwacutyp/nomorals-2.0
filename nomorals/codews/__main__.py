"""``python -m nomorals.codews`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: ``doctor|capabilities|compute TEXT|
  batch|snapshot ROOT|stats|self-test|demo|speed-proof|
  status|qa`` standalone proof / doctor (default ``doctor``
  with no arguments);
- wave-289 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
  Patch apply/commit/test/build stay on the workspace/runner
  surfaces; the query never applies or executes anything.
Examples:
  python -m nomorals.codews actions
  python -m nomorals.codews status --home ~/.nomorals
  python -m nomorals.codews compute "0.1 + 0.2" --json-out
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ("doctor", "capabilities", "compute", "batch",
           "snapshot", "stats", "self-test", "demo",
           "speed-proof", "status", "qa")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--operation", "--format-in", "--format-out",
                "--diff", "--command-text", "--profile-kind",
                "--json-out", "--offset", "--name", "--limit",
                "--workers", "--text", "--detail",
                "--latency-ms", "--success", "--failure")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "list": "specialists",
            "review": "patch_review", "split": "patch_split",
            "explain": "explain_parse", "fmt": "transform",
            "detect_format": "detect"}


def _query_main(argv: list[str]) -> int:
    from .query import (CODEWS_QUERY_ACTIONS, format_codews_query,
                        codews_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.codews")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(CODEWS_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-") for a in CODEWS_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail",
                 "operation", "format-in", "format-out",
                 "diff", "command-text", "profile-kind"):
        parser.add_argument(f"--{flag}", default="")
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
    if args.words:
        joined = " ".join(args.words)
        if action in ("command", "dispatch", "compute",
                      "transform", "detect"):
            fields.setdefault("text", joined)
        elif action in ("specialists", "capabilities",
                        "man_docs", "formats"):
            fields.setdefault("contains", joined)
        elif action == "explain_parse":
            fields.setdefault("command_text", joined)
        elif action in ("patch_review", "patch_split"):
            fields.setdefault("diff", joined)
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = codews_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_codews_query(out),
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
