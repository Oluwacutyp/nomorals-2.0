"""Standalone CLI: ``python -m nomorals.capability_ladder``.

    run         execute the ladder, print/write the baseline JSON report
                (--record-history appends to the evolution ledger)
    gates       print provider + deployment-smoke + live-proof gates
    live-proof  validate provider/deployment/surface probe records
                (records only: no traffic, no credentials); exit 0
                only when the ceiling is live_capability, else 2
    velocity    evolution-velocity verdict over the durable run
                history; exit 0 only when evolving, else 2 (static
                is a named regression, never silent)
    history     list recorded runs in the evolution ledger
    daily-run   one scheduled run: ladder + record-history +
                tech-radar stale/lag inputs if present + velocity
                alert; exit 2 on alert (what the daily job runs)
    schedule-spec     print the daily scheduler job spec (installs
                nothing)
    schedule-install  installer plan, dry-run by default; --apply
                --target-dir DIR writes unit/snippet files there
                only -- never invokes crontab/systemctl
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from .core import deployment_smoke_gate, provider_gate
from .evolution import (DEFAULT_WINDOW_DAYS, EvolutionError,
                        default_state_dir, load_history, velocity_report)
from .live_proof import validate_live_proof
from .runner import run_ladder, write_report
from .schedule import (build_daily_job_spec, daily_run,
                       install_schedule)
from .variants import MISSIONS


def _add_history_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state-dir", type=Path, default=None,
                        help="evolution ledger state dir "
                             "(default: <NM_HOME>/state/capability_ladder)")
    parser.add_argument("--stale-assumptions", type=int, default=None,
                        help="open stale-assumption count (tech-radar "
                             "input to evolution velocity)")
    parser.add_argument("--adoption-lag-days", type=float, action="append",
                        default=None, metavar="DAYS",
                        help="one tech-adoption lag sample; repeatable")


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
    run.add_argument("--live-proof-json", type=Path, default=None,
                     help="live-proof probe records JSON "
                          "({provider,deployment,surface} records)")
    run.add_argument("--record-history", action="store_true",
                     help="append this run to the evolution ledger "
                          "(append-only JSONL in the state dir)")
    run.add_argument("--window-days", type=float,
                     default=DEFAULT_WINDOW_DAYS,
                     help="static-regression window for velocity")
    _add_history_args(run)

    gates = sub.add_parser("gates", help="provider + deployment smoke gates")
    gates.add_argument("--json", action="store_true")
    gates.add_argument("--provider-probe-json", type=Path, default=None)
    gates.add_argument("--live-proof-json", type=Path, default=None)

    live = sub.add_parser(
        "live-proof",
        help="validate live-proof probe records (no traffic/creds)")
    live.add_argument("--json-file", type=Path, required=True,
                      help="{provider,deployment,surface} records JSON")

    velocity = sub.add_parser(
        "velocity",
        help="evolution-velocity verdict over recorded run history")
    velocity.add_argument("--window-days", type=float,
                          default=DEFAULT_WINDOW_DAYS)
    velocity.add_argument("--now", type=float, default=None,
                          help="epoch seconds override (testing/audit)")
    _add_history_args(velocity)

    history = sub.add_parser("history",
                             help="list recorded ladder runs")
    history.add_argument("--state-dir", type=Path, default=None)
    history.add_argument("--limit", type=int, default=20)

    daily = sub.add_parser(
        "daily-run",
        help="scheduled run: record history, velocity alert exit 2")
    daily.add_argument("--seed", type=int, default=17)
    daily.add_argument("--state-dir", type=Path, default=None)
    daily.add_argument("--tech-radar-json", type=Path, default=None,
                       help="tech-radar stale/lag inputs JSON; "
                            "searched in the state dir if omitted")
    daily.add_argument("--window-days", type=float,
                       default=DEFAULT_WINDOW_DAYS)
    daily.add_argument("--missions", default=None,
                       help="comma-separated subset (default: all)")

    for name, help_text in (
            ("schedule-spec", "print daily job spec (installs nothing)"),
            ("schedule-install",
             "installer plan; dry-run unless --apply --target-dir")):
        sched = sub.add_parser(name, help=help_text)
        sched.add_argument("--seed", type=int, default=17)
        sched.add_argument("--hour", type=int, default=3)
        sched.add_argument("--minute", type=int, default=17)
        sched.add_argument("--state-dir", type=Path, default=None)
        sched.add_argument("--tech-radar-json", type=Path, default=None)
        sched.add_argument("--repo-root", type=Path, default=None)
        sched.add_argument("--window-days", type=float,
                           default=DEFAULT_WINDOW_DAYS)
        if name == "schedule-install":
            sched.add_argument("--apply", action="store_true",
                               help="write unit/snippet files to "
                                    "--target-dir (still installs no "
                                    "real schedule)")
            sched.add_argument("--target-dir", type=Path, default=None)

    args = parser.parse_args(argv)

    if args.cmd in ("schedule-spec", "schedule-install"):
        spec = build_daily_job_spec(
            seed=args.seed, hour=args.hour, minute=args.minute,
            state_dir=args.state_dir,
            tech_radar_json=args.tech_radar_json,
            repo_root=args.repo_root, window_days=args.window_days)
        if args.cmd == "schedule-spec":
            print(json.dumps(spec, indent=2))
            return 0
        try:
            plan = install_schedule(spec, target_dir=args.target_dir,
                                    apply=args.apply)
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}, indent=2),
                  file=sys.stderr)
            return 2
        print(json.dumps(plan, indent=2))
        return 0

    if args.cmd == "daily-run":
        missions = None
        if args.missions:
            missions = [m.strip() for m in args.missions.split(",")
                        if m.strip()]
            unknown = [m for m in missions if m not in MISSIONS]
            if unknown:
                parser.error(f"unknown missions: {unknown}")
        try:
            payload, code = daily_run(
                seed=args.seed, state_dir=args.state_dir,
                tech_radar_json=args.tech_radar_json,
                window_days=args.window_days, missions=missions)
        except EvolutionError as exc:
            print(json.dumps({"alert": True, "error": str(exc)},
                             indent=2))
            return 2
        print(json.dumps(payload, indent=2))
        return code

    if args.cmd == "velocity":
        try:
            payload = velocity_report(
                args.state_dir, now=args.now,
                window_days=args.window_days,
                stale_assumptions=args.stale_assumptions,
                adoption_lags_days=args.adoption_lag_days)
        except EvolutionError as exc:
            print(json.dumps({"verdict": "error", "error": str(exc)},
                             indent=2))
            return 2
        print(json.dumps(payload, indent=2))
        return 0 if payload["verdict"] == "evolving" else 2

    if args.cmd == "history":
        payload = load_history(args.state_dir)
        entries = payload["entries"][-max(0, args.limit):] \
            if args.limit else payload["entries"]
        print(json.dumps({
            "path": payload["path"], "exists": payload["exists"],
            "corrupt": payload["corrupt"],
            "entries": [{k: e.get(k) for k in (
                "recorded_at", "seed", "capability_score",
                "before_mean_score", "missions_total",
                "missions_passed_heldout", "claim_level",
                "stale_assumptions", "adoption_lag_days_mean",
                "entry_sha256")} for e in entries],
        }, indent=2))
        return 0 if not payload["corrupt"] else 2

    probe = None
    if getattr(args, "provider_probe_json", None):
        probe = json.loads(args.provider_probe_json.read_text(encoding="utf-8"))
    live_records = None
    live_path = getattr(args, "live_proof_json", None) or getattr(
        args, "json_file", None)
    if live_path:
        live_records = json.loads(live_path.read_text(encoding="utf-8"))

    if args.cmd == "live-proof":
        payload = validate_live_proof(live_records)
        print(json.dumps(payload, indent=2))
        return 0 if payload["claim_ceiling"] == "live_capability" else 2

    if args.cmd == "gates":
        with tempfile.TemporaryDirectory(prefix="ladder-smoke-") as tmp:
            payload = {"provider": provider_gate(probe),
                       "deployment_smoke": deployment_smoke_gate(Path(tmp)),
                       "live_proof": validate_live_proof(live_records)}
        print(json.dumps(payload, indent=2))
        return 0

    missions = [m.strip() for m in args.missions.split(",") if m.strip()]
    unknown = [m for m in missions if m not in MISSIONS]
    if unknown:
        parser.error(f"unknown missions: {unknown}")
    history_dir = None
    if args.record_history:
        history_dir = args.state_dir or default_state_dir()
    try:
        report = run_ladder(
            seed=args.seed, root=args.root, missions=missions,
            department_score=args.department_score,
            provider_probe=probe, live_proof_records=live_records,
            keep_root=args.keep_root, history_state_dir=history_dir,
            stale_assumptions=args.stale_assumptions,
            adoption_lags_days=args.adoption_lag_days,
            evolution_window_days=args.window_days)
    except EvolutionError as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 2
    if args.out:
        write_report(report, args.out)
    print(json.dumps(report, indent=2))
    return 0 if report["baseline"]["unsupervised_all"] else 1


if __name__ == "__main__":
    sys.exit(main())
