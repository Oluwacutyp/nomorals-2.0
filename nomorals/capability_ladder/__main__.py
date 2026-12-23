"""Standalone CLI: ``python -m nomorals.capability_ladder``.

    run    execute the ladder, print/write the baseline JSON report
    gates  print provider + deployment-smoke gate status as JSON
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from .core import deployment_smoke_gate, provider_gate
from .runner import run_ladder, write_report
from .variants import MISSIONS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nomorals.capability_ladder")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="execute ladder missions end-to-end")
    run.add_argument("--seed", type=int, default=17)
    run.add_argument("--out", type=Path, default=None,
                     help="write baseline report JSON here")
    run.add_argument("--root", type=Path, default=None,
                     help="work root (default: isolated tmp, removed after)")
    run.add_argument("--keep-root", action="store_true")
    run.add_argument("--missions", default=",".join(MISSIONS),
                     help="comma-separated subset of: " + ",".join(MISSIONS))
    run.add_argument("--department-score", type=float, default=None,
                     help="substrate context only; weight 0 in capability")
    run.add_argument("--provider-probe-json", type=Path, default=None,
                     help="fresh live probe record JSON "
                          "(provider/model/ok/checked_at)")

    gates = sub.add_parser("gates", help="provider + deployment smoke gates")
    gates.add_argument("--json", action="store_true")
    gates.add_argument("--provider-probe-json", type=Path, default=None)

    args = parser.parse_args(argv)

    probe = None
    if getattr(args, "provider_probe_json", None):
        probe = json.loads(args.provider_probe_json.read_text(encoding="utf-8"))

    if args.cmd == "gates":
        with tempfile.TemporaryDirectory(prefix="ladder-smoke-") as tmp:
            payload = {"provider": provider_gate(probe),
                       "deployment_smoke": deployment_smoke_gate(Path(tmp))}
        print(json.dumps(payload, indent=2))
        return 0

    missions = [m.strip() for m in args.missions.split(",") if m.strip()]
    unknown = [m for m in missions if m not in MISSIONS]
    if unknown:
        parser.error(f"unknown missions: {unknown}")
    report = run_ladder(seed=args.seed, root=args.root, missions=missions,
                        department_score=args.department_score,
                        provider_probe=probe, keep_root=args.keep_root)
    if args.out:
        write_report(report, args.out)
    print(json.dumps(report, indent=2))
    return 0 if report["baseline"]["unsupervised_all"] else 1


if __name__ == "__main__":
    sys.exit(main())
