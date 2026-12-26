"""``python -m nomorals.builders_proxy`` entry point.

Three forms, all preserved/added without breaking any:
- proxy launch: ``--listen host:port --backend host:port [...]``
  (the detached-subprocess contract ``AppBuilder.deploy`` uses);
- department surface: ``demo|doctor|health|json`` standalone
  proof / doctor (default ``demo`` with no arguments);
- wave-286 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
  --routes/--deployment take JSON. Launching/probing stay on
  the deploy surfaces; the query never launches anything.
Examples:
  python -m nomorals.builders_proxy status
  python -m nomorals.builders_proxy route-resolve --path /app/x --routes '[{"prefix":"/app","backend_host":"127.0.0.1","backend_port":8000}]'
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--path", "--routes", "--deployment",
                "--backend", "--listen", "--prefix", "--domain",
                "--failures", "--threshold", "--cooldown-s",
                "--json-out", "--offset", "--name", "--limit")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "route": "route_resolve", "resolve": "route_resolve",
            "breaker": "breaker_check",
            "validate": "deployment_validate",
            "preview": "deploy_preview", "list": "specialists"}


def _query_main(argv: list[str]) -> int:
    from .query import (BUILDERS_PROXY_QUERY_ACTIONS,
                        builders_proxy_query,
                        format_builders_proxy_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.builders_proxy")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(BUILDERS_PROXY_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-")
           for a in BUILDERS_PROXY_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail", "path",
                 "prefix", "domain", "backend", "listen"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--routes", default="",
                        help="routes JSON list")
    parser.add_argument("--deployment", default="",
                        help="deployment JSON object")
    parser.add_argument("--failures", type=int, default=None)
    parser.add_argument("--threshold", type=int, default=None)
    parser.add_argument("--cooldown-s", type=float, default=None)
    parser.add_argument("--tls", action="store_true",
                        default=None)
    parser.add_argument("--no-tls", dest="tls",
                        action="store_false", default=None)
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
        if key in ("action", "json_out", "words", "routes",
                   "deployment") or value in ("", None):
            continue
        fields[key] = value
    for key in ("routes", "deployment"):
        raw = getattr(args, key)
        if raw:
            try:
                fields[key] = json.loads(raw)
            except ValueError:
                print(f"--{key} must be JSON", file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch", "route_resolve"):
            fields.setdefault(
                "text" if action != "route_resolve" else "path",
                " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "strategies"):
            fields.setdefault("contains", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = builders_proxy_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_builders_proxy_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(not isinstance(arg, str) for arg in args):
        raise TypeError("argv must be a sequence of strings")
    # Proxy launch form has no leading verb: flags first keep
    # the detached-subprocess contract unchanged.
    if args and args[0].startswith("--"):
        from . import main as proxy_main

        return proxy_main(args)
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
