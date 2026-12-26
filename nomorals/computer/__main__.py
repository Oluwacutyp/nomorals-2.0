"""``python -m nomorals.computer`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: ``demo|doctor|health|json`` standalone
  proof / doctor (default ``demo`` with no arguments);
- wave-288 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
  --args takes a JSON object for ``act``. Acting delegates to
  the real service — owner stop/takeover binds, unavailable
  is named, nothing is faked.
Examples:
  python -m nomorals.computer status
  python -m nomorals.computer sessions
  python -m nomorals.computer perceive
  python -m nomorals.computer act --kind click --args '{"x":0,"y":0}'
"""
from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--text", "--name", "--detail", "--session",
                "--kind", "--goal", "--mission", "--state",
                "--mode", "--event", "--site", "--profile-kind",
                "--args", "--success", "--failure",
                "--latency-ms", "--workers", "--max-steps",
                "--items", "--json-out", "--offset", "--limit")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "speed-proof": "speed_proof", "fairness": "speed_proof",
            "view": "perceive", "screenshot": "perceive",
            "dept": "department", "caps": "capabilities",
            "list": "sessions", "kinds": "action_kinds",
            "methods": "protocol"}


def _query_main(argv: list[str]) -> int:
    from .query import (COMPUTER_QUERY_ACTIONS, computer_query,
                        format_computer_query)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.computer")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(COMPUTER_QUERY_ACTIONS) + list(_ALIASES)
        + [a.replace("_", "-") for a in COMPUTER_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words or run goal")
    for flag in ("text", "contains", "name", "detail", "session",
                 "kind", "goal", "mission", "state", "mode",
                 "event", "site"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--profile-kind", dest="profile_kind",
                        default="")
    parser.add_argument("--args", default="",
                        help="act args JSON object")
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel lanes (0 = sized to work)")
    parser.add_argument("--max-steps", type=int, default=None,
                        help="run step budget (0 = no steps)")
    parser.add_argument("--items", type=int, default=None)
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--home", default=None, help="NM_HOME root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    action = _ALIASES.get(args.action.replace("-", "_"),
                          args.action.replace("-", "_"))
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words", "args") \
                or value in ("", None):
            continue
        fields[key] = value
    if args.args:
        try:
            fields["args"] = json.loads(args.args)
        except ValueError:
            print("--args must be a JSON object", file=sys.stderr)
            return 2
    if args.words:
        if action in ("command", "dispatch"):
            fields.setdefault("text", " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "protocol", "action_kinds"):
            fields.setdefault("contains", " ".join(args.words))
        elif action == "run":
            fields.setdefault("goal", " ".join(args.words))
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = computer_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_computer_query(out),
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
