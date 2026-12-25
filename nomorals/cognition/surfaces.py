"""Cognition inspection + proposal surfaces (agents+cognition round).

One thin shell, three faces — brain tool ``cognition``, chat
``/cognition …``, CLI ``nm cognition …`` — over organs that already
existed but had no production reader:

* :class:`~nomorals.cognition.failure_kb.FailureKB` triage/report/lessons
* calibration summary + persisted abstention thresholds
  (:mod:`nomorals.cognition.calibration_loop`)
* :class:`~nomorals.cognition.trajectories.TrajectoryStore`
  clusters / trend / rank / recommend
* :class:`~nomorals.cognition.thinking.ThinkingStore` summaries
* failure-loop proposals: list + approve (the write-only loop's
  missing read/act half). Approve runs ``apply_proposal(approve=True)``
  (sandbox-gated, always) and hands the fix to the upgrade queue /
  evolution planner when a context is available.
* weakness approve seam, congestion pre-fanout, commerce logistics
  plan step, representation distill — the dead seams, surfaced.

Config knobs (settings attr, searched on ``settings.cognition`` then
``settings``; env ``NM_<KNOB>`` overrides):

* ``failure_loop_apply_mode`` — ``approval`` (default) | ``autonomous``
  | ``off``. Autonomous still requires a sandbox pass.
* ``cognition_surface_limit`` — default row limit (default 10, 0 = all
  the caller asks for; never a hard cap on an explicit limit).

L5 tick wiring (slice 139): the five L5 organs this surface
dispatches to (upgrade queue, weakness approve, golden suite,
mission health, braineval feed) are PUSHED in through the tick
registry (:func:`register_cognition_tick`) at boot, or injected per
call (``cognition_action(..., ticks={...})``) — this L3 module
imports none of them. A tick that is not wired reports honestly
instead of running.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

from .calibration_loop import (
    build_calibration_store,
    calibrated_thresholds,
    threshold_for,
)
from .failure_kb import FailureKB
from .failure_loop import (
    apply_proposal,
    build_proposal,
    propose_fix,
    sandbox_check,
)
from .thinking import ThinkingStore
from .trajectories import TrajectoryStore

__all__ = [
    "COGNITION_ACTIONS",
    "COGNITION_TICK_NAMES",
    "knob",
    "failure_loop_apply_mode",
    "cognition_action",
    "render_cognition_reply",
    "list_proposals",
    "approve_proposal",
    "register",
    "register_cognition_tick",
    "unregister_cognition_tick",
    "cognition_tick",
    "registered_cognition_ticks",
]

COGNITION_ACTIONS = (
    "overview", "failures", "calibration", "thresholds",
    "trajectories", "thinking", "abstention", "lessons",
    "proposals", "proposal_approve", "weakness_approve",
    "congestion", "logistics", "distill",
    "golden_run", "mission_health", "braineval_feed",
)

_COMMANDS = [
    "/cognition failures",
    "/cognition calibration",
    "/cognition thresholds",
    "/cognition trajectories",
    "/cognition thinking",
    "/cognition abstention",
    "/cognition lessons",
    "/cognition proposals",
    "/menu",
]


# ── L5 tick registry (slice 139) ──────────────────────────────────────
# The five L5 organs this L3 surface dispatches to are PUSHED in here
# instead of being imported: L3 must not import L5 (the layering
# test). Boot (scripts/run_chat_bot.py) registers the real organs;
# the L5 chat runtime and the L7 CLI inject them per call instead
# (cognition_action(..., ticks={...})). The two call paths with no
# higher-layer caller — the brain-tool ``cognition`` closure and the
# failure loop's autonomous handoff — read the registry. A tick that
# is not registered is NEVER faked: the action reports ``ok False``
# with a "not wired" error, and a handoff reports ``handed_off
# False`` with the reason — a dropped tick is always visible, never
# silent (the rate-limit silence rule).
COGNITION_TICK_NAMES = (
    "upgrade_queue",
    "weakness_approve",
    "golden_run",
    "mission_health",
    "braineval_feed",
)

_COGNITION_TICKS: dict[str, Any] = {}


def register_cognition_tick(name: str, fn: Any) -> Any:
    """Register one L5 tick provider (``fn``) under ``name``.

    ``upgrade_queue`` takes the :class:`UpgradeQueue` class (called
    as ``fn(context)``); the other four take the organ's tick
    function. Returns the previously registered provider (or
    ``None``), so a caller can restore it. Raises ``ValueError``
    for an unknown tick name and ``TypeError`` for a non-callable.
    """
    if name not in COGNITION_TICK_NAMES:
        raise ValueError(
            f"unknown cognition tick {name!r}; use one of "
            f"{', '.join(COGNITION_TICK_NAMES)}")
    if not callable(fn):
        raise TypeError(
            f"cognition tick {name!r} is not callable: {fn!r}")
    previous = _COGNITION_TICKS.get(name)
    _COGNITION_TICKS[name] = fn
    return previous


def unregister_cognition_tick(name: str) -> Any:
    """Remove the provider registered under ``name`` (if any) and
    return it, so boot/tests can re-wire or restore the registry."""
    return _COGNITION_TICKS.pop(name, None)


def cognition_tick(name: str) -> Any:
    """The provider registered under ``name``, or ``None`` when the
    tick is not wired in this process."""
    return _COGNITION_TICKS.get(name)


def registered_cognition_ticks() -> dict[str, Any]:
    """A copy of the currently registered tick providers."""
    return dict(_COGNITION_TICKS)


def _resolve_tick(name: str, ticks: dict[str, Any] | None) -> Any:
    """Per-call ``ticks`` override wins; the boot registry is the
    fallback. ``None`` means the tick is not wired in this process."""
    if ticks is not None:
        fn = ticks.get(name)
        if fn is not None:
            return fn
    return _COGNITION_TICKS.get(name)


def _not_wired(base: dict[str, Any], tick: str, organ: str,
               what: str) -> dict[str, Any]:
    """Honest unwired-tick result: ``ok False``, no fabricated data
    — the tick never ran, and the reply says so."""
    base["ok"] = False
    base["error"] = (f"cognition tick {tick!r} is not wired — the "
                     f"{organ} organ registers it at boot; {what}")
    base["text"] = base["error"]
    return base


def knob(settings: Any, name: str, default: Any = None) -> Any:
    """Config knob: env ``NM_<NAME>`` > settings.cognition > settings."""
    env = os.environ.get(f"NM_{name.upper()}")
    if env is not None and env != "":
        return env
    for holder in (getattr(settings, "cognition", None), settings):
        if holder is not None:
            value = getattr(holder, name, None)
            if value is not None:
                return value
    return default


def failure_loop_apply_mode(settings: Any = None) -> str:
    mode = str(knob(settings, "failure_loop_apply_mode",
                    "approval") or "approval").strip().lower()
    return mode if mode in ("approval", "autonomous", "off") else "approval"


def _db_of(context: Any, db: Any) -> Any:
    if db is not None:
        return db
    if context is not None:
        found = getattr(context, "db", None)
        if found is not None:
            return found
    return ":memory:"


def _settings_of(context: Any, settings: Any) -> Any:
    if settings is not None:
        return settings
    return getattr(context, "settings", None)


def _limit(value: Any, settings: Any) -> int:
    try:
        n = int(value) if value not in (None, "") else 0
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        try:
            n = int(knob(settings, "cognition_surface_limit", 10) or 10)
        except (TypeError, ValueError):
            n = 10
    return max(1, n)


def _stores(db: Any) -> tuple[TrajectoryStore, FailureKB]:
    store = TrajectoryStore(db)
    return store, FailureKB(store=store)


def _clean(value: Any) -> Any:
    """JSON-safe-ish: drop inf/nan floats (ucb1 unexplored score)."""
    if isinstance(value, float) and (value != value or value in
                                     (float("inf"), float("-inf"))):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


# ── proposals ─────────────────────────────────────────────────────────

def list_proposals(db: Any, *, limit: int = 10) -> list[dict[str, Any]]:
    """Open failure-loop proposals, rebuilt live from triage clusters
    (sandbox-checked) and annotated with any filed KB note / prior
    approval note, so the surface never depends on the hourly tick
    having run."""
    store, kb = _stores(db)
    out: list[dict[str, Any]] = []
    for cluster in kb.triage(limit=limit):
        proposal = build_proposal(
            cluster, sandbox_result=sandbox_check(propose_fix(cluster)))
        notes = [n.get("note_text", "") for n in cluster.get("notes", [])]
        proposal["filed_notes"] = [
            n for n in notes if n.startswith("failure-loop proposal")]
        proposal["approved"] = any(
            n.startswith("failure-loop approved") for n in notes)
        proposal["count"] = cluster.get("count", proposal.get("count", 0))
        out.append(_clean(proposal))
    return out


def _hand_off_fix(context: Any, proposal: dict[str, Any], *,
                  upgrade_queue: Any = None) -> dict[str, Any]:
    """Delegate an approved fix: upgrade-queue ticket seeded with the
    evidence (the evolution planner picks it up from there). Best
    effort — the approval itself is recorded on the KB regardless.

    The upgrade-queue provider is injected (``upgrade_queue`` — the
    UpgradeQueue class) or read from the boot tick registry (slice
    139: this L3 module must not import the L5 organ). When nothing
    is wired the handoff reports ``handed_off False`` with the
    reason — never a fabricated ticket, never a silent drop.
    """
    if context is None or getattr(context, "db", None) is None:
        return {"handed_off": False,
                "reason": "no context — approval recorded on the KB only"}
    proposer = (upgrade_queue if upgrade_queue is not None
                else _COGNITION_TICKS.get("upgrade_queue"))
    if proposer is None:
        return {"handed_off": False,
                "reason": ("upgrade-queue tick not wired — the "
                           "agents.upgrade_queue organ registers it at "
                           "boot; approval recorded on the KB only")}
    try:
        ticket = proposer(context).propose(
            title=(f"failure-loop fix [{proposal.get('fix_kind', 'fix')}] "
                   f"{proposal.get('task_kind', '')}::"
                   f"{proposal.get('error_signature', '')}")[:120],
            rationale=(
                f"Approved failure-loop proposal. Cluster "
                f"{proposal.get('cluster_key', '')} seen "
                f"{proposal.get('count', 0)}x "
                f"({proposal.get('failure_class', '')}). "
                f"Suggested fix: {proposal.get('suggested_fix', '')} "
                f"Guidance: {proposal.get('guidance', '')}"),
            patch_plan={
                "source": "failure_loop",
                "cluster_key": proposal.get("cluster_key", ""),
                "fix_kind": proposal.get("fix_kind", ""),
                "suggested_fix": proposal.get("suggested_fix", ""),
                "sandbox_passed": bool(proposal.get("sandbox_passed")),
            },
            files=[],
            tests=["failure-loop sandbox check + targeted regression test"],
            source="failure_loop",
        )
        return {"handed_off": True, "upgrade_ticket": str(ticket)}
    except Exception as exc:  # noqa: BLE001 — approval must not be lost
        return {"handed_off": False, "reason": str(exc)[:200]}


def approve_proposal(context: Any = None, db: Any = None, *,
                     cluster_key: str = "", index: int = 0,
                     settings: Any = None,
                     upgrade_queue: Any = None) -> dict[str, Any]:
    """Approve one proposal by cluster_key (or 1-based index into the
    proposals list). Sandbox gate always applies; mode ``off``
    refuses; the fix is handed to the upgrade queue on success.
    ``upgrade_queue`` is the injected provider (slice 139) — without
    it the registry is consulted, and an unwired handoff is reported
    honestly instead of faked."""
    settings = _settings_of(context, settings)
    mode = failure_loop_apply_mode(settings)
    if mode == "off":
        return {"ok": False, "error": "failure_loop_apply_mode=off — "
                "proposals are inspect-only", "mode": mode}
    db = _db_of(context, db)
    proposals = list_proposals(db, limit=50)
    proposal = None
    if cluster_key:
        proposal = next((p for p in proposals
                         if p.get("cluster_key") == cluster_key), None)
        if proposal is None:
            # Accept a unique prefix / substring so chat taps stay short.
            hits = [p for p in proposals
                    if cluster_key in str(p.get("cluster_key", ""))]
            proposal = hits[0] if len(hits) == 1 else None
    elif 1 <= int(index or 0) <= len(proposals):
        proposal = proposals[int(index) - 1]
    if proposal is None:
        return {"ok": False, "error": "no such open proposal — "
                "list them with /cognition proposals", "mode": mode}
    if proposal.get("approved"):
        return {"ok": True, "already_approved": True,
                "cluster_key": proposal["cluster_key"], "mode": mode}
    applied = apply_proposal(proposal, approve=True)
    if not applied.get("applied"):
        return {"ok": False, "mode": mode, "proposal": _clean(applied),
                "error": applied.get("apply_blocked_reason",
                                     "sandbox gate blocked apply")}
    store, kb = _stores(db)
    kb.note(applied["cluster_key"],
            f"failure-loop approved [{applied.get('fix_kind', '')}] "
            f"mode={mode}: {applied.get('suggested_fix', '')}")
    handoff = _hand_off_fix(context, applied, upgrade_queue=upgrade_queue)
    return {"ok": True, "mode": mode, "proposal": _clean(applied),
            **handoff}


# ── the action dispatch ───────────────────────────────────────────────

def cognition_action(action: str = "overview", *, context: Any = None,
                     db: Any = None, settings: Any = None,
                     ticks: dict[str, Any] | None = None,
                     **kw: Any) -> dict[str, Any]:
    """One cognition surface read/act. Always returns a dict with
    ``ok``, ``action``, ``data``/``text`` and copyable ``commands``.

    ``ticks`` injects the L5 tick providers for this call (slice 139,
    the slice-112 ``frame=`` shape): the L5 chat runtime and the L7
    CLI pass them; without them the boot tick registry is consulted,
    and a tick that is wired nowhere reports ``ok False`` honestly.
    """
    action = (action or "overview").strip().lower().replace("-", "_")
    settings = _settings_of(context, settings)
    db = _db_of(context, db)
    limit = _limit(kw.get("limit"), settings)
    base: dict[str, Any] = {"ok": True, "action": action,
                            "commands": list(_COMMANDS)}
    try:
        if action in ("overview", "status", ""):
            store, kb = _stores(db)
            base["data"] = {
                "open_clusters": len(kb.triage(limit=50)),
                "regressed": len(kb.regressed(limit=50)),
                "thresholds": len(calibrated_thresholds(db)),
                "proposals": len(list_proposals(db, limit=50)),
                "failure_loop_apply_mode": failure_loop_apply_mode(settings),
            }
            base["text"] = kb.report(limit=limit)
            return base
        if action == "failures":
            store, kb = _stores(db)
            base["data"] = {"triage": _clean(kb.triage(limit=limit)),
                            "regressed": _clean(kb.regressed(limit=limit))}
            base["text"] = kb.report(limit=limit)
            return base
        if action == "calibration":
            store, stats = build_calibration_store(db)
            base["data"] = {"slices": store.as_dict(), **stats}
            base["text"] = store.summary(
                kw.get("task_kind") or None, kw.get("model") or None)
            return base
        if action in ("thresholds", "abstention"):
            thresholds = calibrated_thresholds(db)
            data: dict[str, Any] = {"thresholds": thresholds}
            if kw.get("task_kind") or kw.get("model"):
                data["threshold_for"] = threshold_for(
                    db, str(kw.get("task_kind") or ""),
                    str(kw.get("model") or ""))
            base["data"] = data
            lines = ["🎚️ Abstention thresholds (calibrated)"]
            if not thresholds:
                lines.append("None persisted yet — slices below the "
                             "sample floor keep the base threshold.")
            for key, row in sorted(thresholds.items()):
                lines.append(
                    f"• {key}: {row['threshold']:.2f} "
                    f"(base {row['base_threshold']:.2f}, n={row['n']}, "
                    f"gap {row.get('calibration_gap')})")
            base["text"] = "\n".join(lines)
            return base
        if action == "trajectories":
            store, kb = _stores(db)
            task = str(kw.get("task_kind") or "")
            capability = str(kw.get("capability") or "")
            candidates = [c.strip() for c in
                          str(kw.get("candidates") or "").split(",")
                          if c.strip()]
            data = {"clusters": _clean(
                store.failure_clusters(task or None, limit=limit))}
            if task:
                data["trend"] = store.trend(task, capability,
                                            str(kw.get("model") or ""))
            if task and candidates:
                kind = str(kw.get("kind") or "model")
                data["rank"] = store.rank(task, capability, candidates,
                                          kind=kind)
                best, details = store.recommend(
                    task, capability, candidates, kind=kind,
                    strategy=str(kw.get("strategy") or "wilson"))
                data["recommend"] = {"best": best, **_clean(details)}
            base["data"] = data
            lines = ["🧭 Trajectories"]
            for c in data["clusters"]:
                lines.append(
                    f"• {c.get('task_kind')}::{c.get('error_signature')}"
                    f" — {c.get('count')}× [{c.get('failure_class')}]")
            if not data["clusters"]:
                lines.append("No failure clusters on record.")
            if "trend" in data:
                t = data["trend"]
                lines.append(f"trend {task}: {t['direction']} "
                             f"({t['prior_rate']:.0%} → "
                             f"{t['recent_rate']:.0%})")
            if "recommend" in data:
                lines.append(f"recommend: {data['recommend']['best']} "
                             f"(rank: {', '.join(data['rank'])})")
            base["text"] = "\n".join(lines)
            return base
        if action == "thinking":
            store, kb = _stores(db)
            thinking = ThinkingStore(trajectory_store=store)
            plan_id = str(kw.get("plan_id") or kw.get("id") or "")
            if plan_id:
                base["text"] = thinking.summary(plan_id)
                base["data"] = {"plan_id": plan_id}
                return base
            rows = []
            try:
                rows = db.query(
                    "SELECT id, goal, status, created_at FROM cog_plans"
                    " ORDER BY created_at DESC LIMIT ?", (limit,))
            except Exception:  # noqa: BLE001 — table may not exist yet
                rows = []
            base["data"] = {"plans": [dict(r) for r in rows]}
            lines = ["🧠 Thinking plans"]
            for r in rows:
                lines.append(f"• [{r['status']}] {str(r['goal'])[:80]}"
                             f" (id {str(r['id'])[:8]})")
                base["commands"].insert(
                    0, f"/cognition thinking {r['id']}")
            if not rows:
                lines.append("No thought cycles recorded yet.")
            base["text"] = "\n".join(lines)
            return base
        if action == "lessons":
            store, kb = _stores(db)
            lessons = kb.lessons(limit=limit)
            distill: list[dict[str, Any]] = []
            try:
                from .representation import _ledger_for
                distill = _ledger_for(settings).distill(limit=limit)
            except Exception:  # noqa: BLE001 — lessons still surface
                distill = []
            base["data"] = {"lessons": _clean(lessons),
                            "representation_distill": _clean(distill)}
            lines = ["📚 Lessons"]
            for card in lessons:
                lines.append(card.get("lesson_text", ""))
            for card in distill:
                lines.append(card.get("lesson_text", ""))
            if len(lines) == 1:
                lines.append("No lessons distilled yet.")
            base["text"] = "\n\n".join(lines)
            return base
        if action == "proposals":
            proposals = list_proposals(db, limit=limit)
            base["data"] = {"proposals": proposals,
                            "mode": failure_loop_apply_mode(settings)}
            lines = [f"🛠️ Failure-loop proposals "
                     f"(mode: {base['data']['mode']})"]
            for i, p in enumerate(proposals, 1):
                state = ("approved" if p.get("approved")
                         else "sandbox ✓" if p.get("sandbox_passed")
                         else "sandbox ✗")
                lines.append(
                    f"{i}. {p.get('task_kind')}::"
                    f"{p.get('error_signature')} — {p.get('count')}× "
                    f"[{p.get('fix_kind')}, {state}]\n"
                    f"   {str(p.get('suggested_fix', ''))[:110]}")
                if not p.get("approved"):
                    base["commands"].insert(
                        0, f"/cognition proposals approve {i}")
            if not proposals:
                lines.append("No open proposals — nothing to approve.")
            base["text"] = "\n".join(lines)
            return base
        if action in ("proposal_approve", "approve_proposal"):
            result = approve_proposal(
                context, db,
                cluster_key=str(kw.get("cluster_key") or ""),
                index=int(kw.get("index") or 0), settings=settings,
                upgrade_queue=_resolve_tick("upgrade_queue", ticks))
            base.update(result)
            base["ok"] = bool(result.get("ok"))
            base["text"] = (
                "✅ Proposal approved and handed off"
                + (f" (upgrade ticket {result['upgrade_ticket']})"
                   if result.get("upgrade_ticket") else "")
                if result.get("ok") else
                f"⛔ {result.get('error', 'approve failed')}")
            return base
        if action == "weakness_approve":
            fn = _resolve_tick("weakness_approve", ticks)
            if fn is None:
                return _not_wired(base, "weakness_approve",
                                  "autonomy.weakness",
                                  "no weakness was approved")
            result = fn(
                db, str(kw.get("weakness_id") or kw.get("id") or ""),
                context=context)
            base.update(result)
            base["ok"] = bool(result.get("ok"))
            base["text"] = result.get("text") or str(result)
            return base
        if action == "congestion":
            from ..planning.congestion import (
                ContentionMonitor, fanout_plan, format_status)
            monitor = ContentionMonitor(
                db_path=str(kw.get("db_path") or ""))
            resources = [c.strip() for c in
                         str(kw.get("resources") or "").split(",")
                         if c.strip()]
            data = {"status": monitor.status()}
            if resources:
                data["fanout"] = fanout_plan(
                    monitor, resources,
                    agents_waiting=int(kw.get("agents") or 0))
            base["data"] = _clean(data)
            base["text"] = format_status(monitor)
            return base
        if action == "logistics":
            from ..planning.commerce_logistics import (
                LogisticsDescriptor, plan_logistics_step)
            descriptor = LogisticsDescriptor(
                carrier=str(kw.get("carrier") or "gig"),
                origin=str(kw.get("origin") or ""),
                destination=str(kw.get("destination") or ""),
                weight_kg=float(kw.get("weight_kg") or 1.0),
                distance_km=(float(kw["distance_km"])
                             if kw.get("distance_km") else None))
            step = plan_logistics_step(
                str(kw.get("name") or "ship / deliver"), descriptor)
            base["data"] = {"step": step.to_dict()}
            base["text"] = step.format()
            return base
        if action == "distill":
            from .representation import _ledger_for
            cards = _ledger_for(settings).distill(
                str(kw.get("action_type") or "") or None, limit=limit)
            base["data"] = {"cards": _clean(cards)}
            base["text"] = "\n\n".join(
                c.get("lesson_text", "") for c in cards) or \
                "No representation lessons to distill yet."
            return base
        if action == "golden_run":
            fn = _resolve_tick("golden_run", ticks)
            if fn is None:
                return _not_wired(base, "golden_run",
                                  "missions.golden",
                                  "no golden suite was run")
            result = fn(context=context, db=db,
                        settings=settings)
            base.update(result)
            base["text"] = result.get("text", "")
            return base
        if action == "mission_health":
            fn = _resolve_tick("mission_health", ticks)
            if fn is None:
                return _not_wired(base, "mission_health",
                                  "missions.golden",
                                  "no mission-health tick ran")
            result = fn(context=context, db=db,
                        settings=settings)
            base.update(result)
            base["text"] = result.get("text", "")
            return base
        if action == "braineval_feed":
            fn = _resolve_tick("braineval_feed", ticks)
            if fn is None:
                return _not_wired(base, "braineval_feed",
                                  "agents.improvement",
                                  "no braineval feed tick ran")
            result = fn(context=context, settings=settings)
            base.update(result)
            base["text"] = result.get("text", "")
            return base
        return {"ok": False, "action": action,
                "error": f"unknown cognition action {action!r}; "
                         f"use one of {', '.join(COGNITION_ACTIONS)}",
                "commands": list(_COMMANDS)}
    except Exception as exc:  # noqa: BLE001 — surface, never crash chat
        return {"ok": False, "action": action, "error": str(exc)[:300],
                "commands": list(_COMMANDS)}


def render_cognition_reply(result: dict[str, Any], *,
                           platform: str | None = None,
                           frame: Callable[..., str] | None = None) -> str:
    """Designed system-message rendering: framed body (output_style)
    + each command on its own copyable line + Home. Buttons derive
    from those command lines on button surfaces.

    The framer is injected by the caller: ``frame`` takes
    ``(title, text, *, kind, platform)`` — the L5 chat runtime passes
    ``social.chat.output_style.frame_panel``. This module is the L3
    cognition engine and must not import the L4 chat style layer
    (slice 112). With no framer the plain ASCII panel below is the
    honest fallback — art never breaks the reply.
    """
    title = f"cognition {result.get('action', 'overview')}"
    body = str(result.get("text") or result.get("error") or "")
    commands = [c for c in (result.get("commands") or _COMMANDS)
                if c]
    # Dedupe, keep order, Home (/menu) last.
    seen: list[str] = []
    for cmd in commands:
        if cmd not in seen and cmd != "/menu":
            seen.append(cmd)
    seen.append("/menu")
    lines = [body, "", "├─ actions ─────────────"]
    lines += [f"`{cmd}`" for cmd in seen]
    text = "\n".join(lines)
    if frame is not None:
        try:
            return frame(title, text, kind="system",
                         platform=platform)
        except Exception:  # noqa: BLE001 — art never breaks the reply
            pass
    return f"╭─ 🧠 {title} ─────\n{text}\n╰──────────────────"


def register(registry: Any) -> None:
    """Brain tool ``cognition`` (wired via tools/representation)."""
    context = registry.context

    @registry.register(
        "cognition",
        description=(
            "Devon's cognition inspection surface: failure triage, "
            "calibration, abstention thresholds, trajectory "
            "clusters/trend/rank/recommend, thinking plans, lessons, "
            "and failure-loop proposals (list + approve, sandbox-"
            "gated). action=overview|failures|calibration|thresholds|"
            "trajectories|thinking|abstention|lessons|proposals|"
            "proposal_approve|weakness_approve|congestion|logistics|"
            "distill. Read-mostly; proposal_approve hands the fix to "
            "the upgrade queue."),
        # Max rung: proposal_approve / weakness_approve apply a
        # sandbox-gated fix and hand it to the upgrade queue, and
        # the tick actions run L5 organs — sys.config, not the
        # mem.read every action used to ride. Inspection actions
        # keep mem.read; unknown actions need the maximum.
        capability="sys.config",
        action_capabilities={
            "overview": "mem.read",
            "failures": "mem.read",
            "calibration": "mem.read",
            "thresholds": "mem.read",
            "trajectories": "mem.read",
            "thinking": "mem.read",
            "abstention": "mem.read",
            "lessons": "mem.read",
            "proposals": "mem.read",
            "congestion": "mem.read",
            "logistics": "mem.read",
            "distill": "mem.read",
            "proposal_approve": "sys.config",
            "approve_proposal": "sys.config",
            "weakness_approve": "sys.config",
            "golden_run": "sys.config",
            "mission_health": "sys.config",
            "braineval_feed": "sys.config",
        },
        parameters={
            "action": "str — see description",
            "limit": "str — max rows",
            "task_kind": "str — slice for trajectories/calibration",
            "capability": "str — slice capability",
            "candidates": "str — comma list for rank/recommend",
            "model": "str — model slice",
            "cluster_key": "str — proposal to approve",
            "index": "str — proposal number to approve",
            "weakness_id": "str — weakness to approve",
            "plan_id": "str — thinking plan to summarise",
        },
    )
    def cognition(action: str = "overview", *, limit: str = "",
                  task_kind: str = "", capability: str = "",
                  candidates: str = "", model: str = "",
                  cluster_key: str = "", index: str = "",
                  weakness_id: str = "", plan_id: str = "",
                  **kw: Any) -> dict[str, Any]:
        return cognition_action(
            action, context=context, limit=limit, task_kind=task_kind,
            capability=capability, candidates=candidates, model=model,
            cluster_key=cluster_key,
            index=int(index) if str(index).isdigit() else 0,
            weakness_id=weakness_id, plan_id=plan_id, **kw)
