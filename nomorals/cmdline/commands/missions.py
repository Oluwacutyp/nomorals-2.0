"""``nm missions`` — mission list and control."""

from __future__ import annotations

__all__ = [
    "_cmd_missions",
]

import argparse
import json
import sys
from typing import Any

from ...core.errors import NoMoralsError
from ..emit import _emit


def _cmd_missions(args: argparse.Namespace, context: Any) -> int:
    from ...missions import IdempotencyStore, MissionStore
    from ...missions.wiring import wired_runner

    store = MissionStore(context.db)
    # Idempotency on the retry path: a step that already completed is never
    # re-executed on resume/retry — its stored outcome is replayed instead —
    # so a crash between a step's side effects and its checkpoint cannot
    # duplicate them. Failed steps stay retryable.
    runner = wired_runner(context, store=store,
                          idempotency=IdempotencyStore(context.db))
    reflect = not args.no_reflect

    if args.start:
        acceptance = _acceptance_from_args(args)
        result = runner.start(
            args.start,
            max_iterations=args.max_iterations,
            budget_wall=args.budget_wall,
            budget_tokens=args.budget_tokens,
            reflect=reflect,
            acceptance=acceptance,
        )
        _emit(args, result.to_dict(), _render_result(result))
        return 0 if result.ok else 1

    if args.resume:
        result = runner.resume(
            args.resume, max_iterations=args.max_iterations, reflect=reflect
        )
        _emit(args, result.to_dict(), _render_result(result))
        return 0 if result.ok else 1

    if args.resume_all:
        results = runner.resume_all(max_iterations=args.max_iterations)
        payload = [r.to_dict() for r in results]
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
        elif not results:
            print("no interrupted missions")
        for result in results:
            print(_render_result(result))
        return 0

    if args.pause:
        # Wave 243: delegate to the parity query (same store).
        from ...missions.query import missions_query
        out = missions_query("pause", context=context,
                             mission_id=args.pause,
                             note="paused from the CLI")
        if not out.get("ok"):
            print(f"missions: {out.get('error', 'failed')}", file=sys.stderr)
            return 2
        mission = store.get(args.pause)
        _emit(args, mission.to_dict(), f"paused {mission.id} — {mission.name}")
        return 0

    if args.cancel:
        # Wave 243: delegate to the parity query (same store).
        from ...missions.query import missions_query
        out = missions_query("cancel", context=context,
                             mission_id=args.cancel,
                             note="cancelled from the CLI")
        if not out.get("ok"):
            print(f"missions: {out.get('error', 'failed')}", file=sys.stderr)
            return 2
        mission = store.get(args.cancel)
        _emit(args, mission.to_dict(), f"cancelled {mission.id} — {mission.name}")
        return 0

    if args.resume_status:
        try:
            mission = store.set_status(args.resume_status, "running", "")
        except (KeyError, ValueError, NoMoralsError) as exc:
            print(f"missions: {exc}", file=sys.stderr)
            return 2
        p = store.progress(mission.id)
        _emit(args, {"mission": mission.to_dict(), "progress": p},
              f"running {mission.id} — {mission.name}: "
              f"{p.get('steps_done', 0)}/{p.get('total_steps', 0)} steps "
              f"({p.get('percent', 0):.0f}%)")
        return 0

    if args.replan:
        # Force the replan policy on, reset the replan budget, and resume:
        # completed steps are skipped, the failed step is re-driven, and
        # the next failure replans instead of dying.
        from ...missions.mission import MissionStatus as _MS

        try:
            mission = store.get(args.replan)
        except (KeyError, ValueError, NoMoralsError) as exc:
            print(f"missions: {exc}", file=sys.stderr)
            return 2
        if mission.status not in (_MS.PAUSED, _MS.FAILED):
            print(f"missions: {mission.name} is {mission.status} — replan "
                  "is for paused/failed missions", file=sys.stderr)
            return 2
        meta = dict(mission.metadata or {})
        meta["replan_policy"] = "always"
        mission.metadata = meta
        state = dict(mission.state or {})
        state["replans"] = 0
        mission.state = state
        if mission.terminal:
            mission.status = _MS.PENDING
            mission.finished_at = None
        store.save(mission)
        result = runner.resume(
            mission.id, max_iterations=args.max_iterations, reflect=reflect
        )
        _emit(args, result.to_dict(),
              f"replanned {mission.id} — {mission.name}: {result.status}\n"
              + _render_result(result))
        return 0 if result.ok else 1

    # getattr: bare Namespaces (tests, embedders) may not carry the flag
    # at all — the same convention cmdline/emit.py uses for --json.
    if getattr(args, "results", ""):
        # the deliverable: stored step outputs — the same renderer the
        # chat /mission results verb uses, so CLI and chat never drift.
        from ...missions import (
            output_step_order,
            payload_text,
            render_results_text,
        )

        try:
            # reconcile on read: a dead runner must not report "running"
            store.reconcile(args.results)
            mission = store.get(args.results)
        except (KeyError, ValueError, NoMoralsError) as exc:
            print(f"missions: {exc}", file=sys.stderr)
            return 2
        outputs = mission.state.get("outputs") or {}
        payload = {
            "mission": mission.to_dict(),
            "results": {
                step: payload_text(outputs.get(step))
                for step in output_step_order(mission)
            },
        }
        _emit(args, payload, render_results_text(mission))
        return 0

    if args.show:
        # reconcile on read: a dead runner must not report "running"
        store.reconcile(args.show)
        mission = store.get(args.show)
        history = store.checkpoint_history(mission.id, limit=10)
        payload = {
            "mission": mission.to_dict(),
            "checkpoints": [c.to_row() for c in history],
            "reflections": store.reflections(mission.id),
        }
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
            return 0
        prog = store.progress(mission.id)
        print(f"{mission.id}  [{mission.status}]")
        print(f"  goal:       {mission.goal}")
        print(f"  steps:      {prog['steps_done']}/{prog['total_steps']} "
              f"({prog['percent']:.0f}%) "
              + (f"— current: {prog['current_step']}" if prog["current_step"] else ""))
        print(f"  iterations: {mission.iterations}   success: {mission.success}")
        print(f"  spent:      {mission.spent_wall:.1f}s / {mission.spent_tokens} tokens")
        print(f"  completed:  {mission.state.get('completed_steps') or []}")
        print(f"  checkpoints: {[c.label for c in history]}")
        acc = mission.acceptance
        if acc:
            n_crit = len(acc.get("criteria") or [])
            req = acc.get("required_artifact_types") or []
            print(f"  acceptance: {n_crit} criteria"
                  + (f", requires artifact types: {', '.join(req)}" if req else ""))
            ver = mission.state.get("verification")
            if isinstance(ver, dict):
                verdict = "PASSED" if ver.get("passed") else "FAILED"
                failed = ver.get("required_criteria_failed") or []
                extra = f" (failed: {', '.join(failed)})" if failed else ""
                print(f"  verification: {verdict}{extra}")
        if mission.status in ("running", "paused"):
            print(f"  resumable: yes — `nm missions --resume {mission.id}`")
        return 0

    rows = store.list(status=args.status, limit=50)
    resumable = store.resumable()
    resumable_ids = {m.id for m in resumable}
    payload = {"stats": store.stats(), "missions": [m.to_dict() for m in rows],
               "resumable": sorted(resumable_ids)}
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
        return 0
    stats = store.stats()
    print(f"missions: {stats['total']} total, {stats['active']} active, "
          f"{stats['checkpoints']} checkpoints, "
          f"{len(resumable_ids)} interrupted (resumable)")
    for mission in rows:
        resume_mark = " ↺" if mission.id in resumable_ids else "  "
        print(f"{resume_mark}{mission.id}  [{mission.status:<9}] "
              f"it={mission.iterations} "
              f"success={mission.success}  {mission.goal[:50]}")
    if resumable_ids and not args.status:
        print("interrupted — resume with `nm missions --resume <id>` "
              "or all at once with `nm missions --resume-all`:")
        for mission in resumable:
            point = store.latest_checkpoint(mission.id)
            ckpt = f" (checkpoint: {point.label or point.id})" if point else ""
            print(f"  ↺ {mission.id}{ckpt}")
    return 0


def _acceptance_from_args(args: argparse.Namespace) -> dict[str, Any] | None:
    """Build acceptance criteria from ``--accept`` / ``--require-artifact``.

    Returns None when neither flag was given. Bad JSON or a malformed spec
    is a usage error (exit 2) — criteria are validated before the mission
    is created, never after it ran.
    """
    from ...core.errors import ValidationError
    from ...missions import normalize_acceptance

    raw = (getattr(args, "accept", "") or "").strip()
    required_types = [t for t in (getattr(args, "require_artifact", "") or []) if t]
    if not raw and not required_types:
        return None
    data: dict[str, Any] = {}
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"missions: --accept is not valid JSON: {exc}", file=sys.stderr)
            raise SystemExit(2)
        if not isinstance(data, dict):
            print("missions: --accept must be a JSON object", file=sys.stderr)
            raise SystemExit(2)
    merged = dict(data)
    merged["required_artifact_types"] = list(
        merged.get("required_artifact_types") or []) + required_types
    try:
        return normalize_acceptance(merged)
    except ValidationError as exc:
        print(f"missions: bad acceptance spec: {exc}", file=sys.stderr)
        raise SystemExit(2)


def _render_result(result: Any) -> str:
    lines = [
        f"mission {result.mission_id} -> {result.status} "
        f"(success={result.success}, {result.iterations} iterations, {result.seconds:.1f}s)"
    ]
    if result.resumed_from:
        lines.append(f"  resumed from checkpoint: {result.resumed_from}")
    for step in result.steps:
        mark = "ok " if step.ok else "ERR"
        lines.append(f"  [{mark}] {step.step} ({step.seconds:.2f}s) {step.detail[:80]}")
    if result.error:
        lines.append(f"  error: {result.error}")
    for lesson in result.lessons:
        lines.append(f"  lesson: {lesson}")
    return "\n".join(lines)
