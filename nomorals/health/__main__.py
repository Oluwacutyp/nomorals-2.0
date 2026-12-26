"""``python -m nomorals.health`` entry point.

Two forms, both preserved/added without breaking either:
- department surface: ``demo|doctor|health|json``
  standalone proof / doctor (default ``demo`` with no
  arguments);
- wave-290 parity query: every other verb, or a department
  verb with query flags. The local CLI is the owner-sovereign
  surface, so scoped actions default to the local owner scope;
  --tenant/--owner override. --home names the NM_HOME root.
  --values/--points take JSON. Logging health events stays
  on the service/timeline surfaces; the query stores no
  health content.
Examples:
  python -m nomorals.health actions
  python -m nomorals.health sleep --hours 6
  python -m nomorals.health measurement --text 120/80
"""

from __future__ import annotations

import argparse
import json
import sys

__all__ = ["_main", "main"]

_LEGACY = ("demo", "doctor", "health", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--unit", "--level", "--goal", "--equipment",
                "--weeks", "--score", "--width", "--hours",
                "--need", "--recent-avg-hours",
                "--workouts-48h", "--debt-nights",
                "--sleep-hours", "--hrv-ratio",
                "--rhr-delta-bpm", "--hard-sessions-7d",
                "--values", "--points", "--json-out",
                "--offset", "--name", "--limit", "--workers",
                "--text", "--detail", "--latency-ms",
                "--success", "--failure")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "list": "specialists",
            "caps": "limits", "note": "parse_note",
            "angle": "joint_angle", "groups": "exercise_groups"}
_JSON_FIELDS = ("values", "points")


def _query_main(argv: list[str]) -> int:
    from .query import (HEALTH_QUERY_ACTIONS, format_health_query,
                        health_query)

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.health")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(HEALTH_QUERY_ACTIONS)
        + list(_ALIASES)
        + [a.replace("_", "-") for a in HEALTH_QUERY_ACTIONS])
    parser.add_argument("words", nargs="*",
                        help="command/plain words")
    for flag in ("text", "contains", "name", "detail", "unit",
                 "level", "goal", "equipment"):
        parser.add_argument(f"--{flag}", default="")
    for flag in _JSON_FIELDS:
        parser.add_argument(f"--{flag}", default="",
                            help=f"{flag} JSON")
    for flag in ("weeks", "width", "workouts-48h",
                 "debt-nights", "hard-sessions-7d"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    for flag in ("score", "hours", "need", "recent-avg-hours",
                 "sleep-hours", "hrv-ratio", "rhr-delta-bpm"):
        parser.add_argument(f"--{flag}", type=float, default=None)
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
        joined = " ".join(args.words)
        if action in ("command", "dispatch", "measurement",
                      "parse_note"):
            fields.setdefault("text", joined)
        elif action in ("specialists", "capabilities",
                        "event_types", "muscle_groups"):
            fields.setdefault("contains", joined)
        elif action == "exercise_groups":
            fields.setdefault("name", joined)
        elif action == "plan":
            fields.setdefault("goal", joined)
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = health_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_health_query(out),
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
