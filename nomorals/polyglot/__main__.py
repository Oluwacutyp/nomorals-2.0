"""``python -m nomorals.polyglot [action]``.

Standalone department surface: the parity query actions
(status, actions, specialists, toolchains, matrix, recommend,
scan_text, build, provision, ...) plus the original proof verbs
doctor|matrix|bench|json with no query flags (their shapes are
preserved; doctor probes toolchains and the C kernel, bench
benchmarks). The local CLI is the owner-sovereign surface, so
scoped actions default to the local owner scope; --tenant/
--owner override.
Examples:
  python -m nomorals.polyglot status --root ~/.nomorals
  python -m nomorals.polyglot recommend --work-kind cpu
  python -m nomorals.polyglot toolchains
  python -m nomorals.polyglot scan_text --text "hello world"
"""
from __future__ import annotations

import argparse
import json
import sys

from .hotpath import benchmark, native
from .contract import WORK_KINDS
from .matrix import matrix_as_dicts, recommend_for_work_kind
from .query import (POLYGLOT_QUERY_ACTIONS, format_polyglot_query,
                    polyglot_query)
from .toolchain import detect_all, provision_plan

__all__ = ["main"]

_PROOF = ("doctor", "matrix", "bench", "json")
_QUERY_FLAGS = ("--tenant", "--owner", "--root", "--limit",
                "--offset", "--language", "--work-kind",
                "--text", "--json-out")


def _legacy_main(cmd: str) -> int:
    if cmd == "doctor":
        for lang, st in detect_all().items():
            print(f"{lang:12} {'OK ' if st.installed else 'MISSING'} "
                  f"{st.binary or '-'} {st.version}")
            if not st.installed:
                plan = provision_plan(lang, status=st)
                print(f"{'':12} provision[{plan.status}]: {plan.command}")
        handle, status = native()
        print(f"hotpath C kernel: {status} {handle.lib_path if handle else ''}")
        for kind in WORK_KINDS:
            top = recommend_for_work_kind(kind)[0]
            print(f"work_kind {kind:16} best-fit {top[0]} "
                  f"(score {top[1]:g})")
    elif cmd == "matrix":
        for r in matrix_as_dicts():
            print(f"{r['module']}\n  {r['current']} -> {r['best_fit']} "
                  f"via {r['route']} [{r['status']}] "
                  f"work_kind={r['work_kind']} {r['rationale']}")
    elif cmd == "bench":
        print(json.dumps(benchmark(), indent=1))
    elif cmd == "json":
        print(json.dumps({"toolchains": {k: v.as_dict() for k, v in
                                         detect_all().items()},
                          "matrix": matrix_as_dicts(),
                          "benchmark": benchmark()}, indent=1))
    else:
        print(__doc__)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not argv:
        return _legacy_main("doctor")
    if not has_query_flags and argv[0] in _PROOF:
        return _legacy_main(argv[0])
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.polyglot")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(POLYGLOT_QUERY_ACTIONS))
    for flag in ("text", "language", "work-kind", "status",
                 "system", "tool"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--argv", default="",
                        help="helper argv as a JSON list")
    parser.add_argument("--payload", default="",
                        help="contract payload as a JSON object")
    parser.add_argument("--weights", default="",
                        help="trait weights as a JSON object")
    for flag in ("deadline-ms", "nbytes", "repeats"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    parser.add_argument("--timeout-s", type=float, default=None)
    parser.add_argument("--prefer-native", action="store_true",
                        default=None)
    parser.add_argument("--no-native", dest="prefer_native",
                        action="store_false")
    parser.add_argument("--execute", action="store_true",
                        default=None)
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id", default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    fields = {}
    for key, value in vars(args).items():
        if key in ("action", "json_out") or value in ("", None):
            continue
        if key in ("argv", "payload", "weights"):
            try:
                value = json.loads(value)
            except ValueError:
                print(f"--{key} must be valid JSON", file=sys.stderr)
                return 2
        fields[key] = value
    out = polyglot_query(args.action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_polyglot_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
