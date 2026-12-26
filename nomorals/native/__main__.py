"""``python -m nomorals.native`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: ``demo|doctor|health|json|verify``
  standalone proof / doctor (default ``demo`` with no
  arguments; demo/json run the full proof);
- wave-287 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
  --pairs/--vectors/--matrix/--queries/--words/--merges/
  --texts take JSON. Building/quarantine stay on the
  build/recovery surfaces; the query never builds anything.
Examples:
  python -m nomorals.native status
  python -m nomorals.native kernels
  python -m nomorals.native dot --pairs '[[[1,2],[3,4]]]'
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ("demo", "doctor", "health", "json", "verify")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--pairs", "--vectors", "--vector", "--matrix",
                "--queries", "--words", "--merges", "--texts",
                "--k", "--n", "--dim", "--json-out", "--offset",
                "--name", "--limit", "--workers")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "kernel_status": "kernels", "mem": "mem_extract",
            "extract": "mem_extract", "bpe": "bpe_encode",
            "encode": "bpe_encode", "list": "specialists"}
_JSON_FIELDS = ("pairs", "vectors", "vector", "matrix",
                "queries", "words", "merges", "texts")


def _query_main(argv: list[str]) -> int:
    from .query import (NATIVE_QUERY_ACTIONS, format_native_query,
                        native_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.native")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(NATIVE_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-") for a in NATIVE_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail", "slot"):
        parser.add_argument(f"--{flag}", default="")
    for flag in _JSON_FIELDS:
        parser.add_argument(f"--{flag}", default="",
                            help=f"{flag} JSON")
    parser.add_argument("--k", type=int, default=None)
    parser.add_argument("--n", type=int, default=None)
    parser.add_argument("--dim", type=int, default=None)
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
                or key in _JSON_FIELDS or value in ("", None):
            continue
        fields[key] = value
    for key in _JSON_FIELDS:
        raw = getattr(args, key)
        if raw:
            try:
                fields[key] = json.loads(raw)
            except ValueError:
                print(f"--{key} must be JSON", file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch"):
            fields.setdefault("text", " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "kernels"):
            fields.setdefault("contains", " ".join(args.words))
        elif action == "mem_extract":
            fields.setdefault("texts", [" ".join(args.words)])
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = native_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_native_query(out),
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
