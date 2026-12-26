"""``python -m nomorals.agency`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: legacy department verbs (see _LEGACY)
  standalone proof / doctor (default department verb with no
  arguments);
- wave-293 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
Examples:
  python -m nomorals.agency actions
  python -m nomorals.agency status
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ('health', 'doctor', 'demo', 'self-test', 'speed-proof', 'fairness', 'qa', 'status', 'capabilities', 'stats')
_QUERY_FLAGS = ('--text', '--contains', '--name', '--detail', '--unanswered', '--promised-replies', '--milestones', '--competing-commitments', '--advertised-payout', '--win-probability', '--costs', '--hours', '--discount-pct', '--price', '--landed-price', '--historical-low', '--needed', '--fresh', '--variant-matches', '--stop-signal', '--cadence-ok', '--success', '--latency-ms', '--workers', '--home', '--tenant-id', '--owner-id', '--limit', '--offset', '--tenant', '--owner', '--json-out', '--success', '--failure')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'gig_score': 'gig', 'deal_eval': 'deal', 'social_next': 'social', 'leads': 'lead_states'}


def _query_main(argv: list[str]) -> int:
    from .query import (AGENCY_QUERY_ACTIONS,
                        format_agency_query, agency_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.agency")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(AGENCY_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-") for a in AGENCY_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    parser.add_argument("--text", default="")
    parser.add_argument("--contains", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--detail", default="")
    parser.add_argument("--unanswered", type=int, default=None)
    parser.add_argument("--promised-replies", type=int, default=None)
    parser.add_argument("--milestones", type=int, default=None)
    parser.add_argument("--competing-commitments", type=int, default=None)
    parser.add_argument("--advertised-payout", type=float, default=None)
    parser.add_argument("--win-probability", type=float, default=None)
    parser.add_argument("--costs", type=float, default=None)
    parser.add_argument("--hours", type=float, default=None)
    parser.add_argument("--discount-pct", type=float, default=None)
    parser.add_argument("--price", type=float, default=None)
    parser.add_argument("--landed-price", type=float, default=None)
    parser.add_argument("--historical-low", type=float, default=None)
    parser.add_argument("--needed", dest="needed", action="store_true", default=None)
    parser.add_argument("--no-needed", dest="needed", action="store_false", default=None)
    parser.add_argument("--fresh", dest="fresh", action="store_true", default=None)
    parser.add_argument("--no-fresh", dest="fresh", action="store_false", default=None)
    parser.add_argument("--variant-matches", dest="variant_matches", action="store_true", default=None)
    parser.add_argument("--no-variant-matches", dest="variant_matches", action="store_false", default=None)
    parser.add_argument("--stop-signal", dest="stop_signal", action="store_true", default=None)
    parser.add_argument("--no-stop-signal", dest="stop_signal", action="store_false", default=None)
    parser.add_argument("--cadence-ok", dest="cadence_ok", action="store_true", default=None)
    parser.add_argument("--no-cadence-ok", dest="cadence_ok", action="store_false", default=None)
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
        if action in ("command", "dispatch", "banner"):
            fields.setdefault("text", joined)
        elif action in (("specialists", "capabilities", "modules")
                + ('lead_states',)):
            fields.setdefault("contains", joined)
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = agency_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_agency_query(out),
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
