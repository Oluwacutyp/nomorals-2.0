"""``python -m nomorals.training`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: ``demo|doctor|health|self-test|
  speed-proof|fairness`` standalone proof / doctor (default
  ``self-test`` with no arguments);
- wave-292 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
Examples:
  python -m nomorals.training actions
  python -m nomorals.training status
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ("demo", "doctor", "health", "self-test",
           "speed-proof", "fairness")
_QUERY_FLAGS = ('--text', '--contains', '--name', '--detail', '--backend', '--judge-total', '--passed', '--total', '--steps', '--train-loss', '--eval-loss', '--perplexity', '--judge-score', '--success', '--latency-ms', '--workers', '--home', '--tenant-id', '--owner-id', '--limit', '--offset', '--tenant', '--owner', '--json-out', '--success', '--failure')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'interval': 'wilson', 'gate_scores': 'gate', 'limits': 'caps'}


def _query_main(argv: list[str]) -> int:
    from .query import (TRAINING_QUERY_ACTIONS,
                        format_training_query, training_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.training")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(TRAINING_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-") for a in TRAINING_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    parser.add_argument("--text", default="")
    parser.add_argument("--contains", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--detail", default="")
    parser.add_argument("--backend", default="")
    parser.add_argument("--judge-total", type=int, default=None)
    parser.add_argument("--passed", type=int, default=None)
    parser.add_argument("--total", type=int, default=None)
    parser.add_argument("--steps", type=int, default=None)
    parser.add_argument("--train-loss", type=float, default=None)
    parser.add_argument("--eval-loss", type=float, default=None)
    parser.add_argument("--perplexity", type=float, default=None)
    parser.add_argument("--judge-score", type=float, default=None)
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
        if action in ("command", "dispatch", "diagnose"):
            fields.setdefault("text", joined)
        elif action in (("specialists", "capabilities", "modules")
                + ('golden',)):
            fields.setdefault("contains", joined)
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = training_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_training_query(out),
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
