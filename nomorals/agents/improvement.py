"""Closed-loop self-improvement — the system improves itself, verified.

One cycle:

  1. **benchmark** the live system (bounded)
  2. **detect the weakest** measurable dimension
  3. if it is already at/above ``target``, skip (no churn)
  4. **map the weakness to a concrete lever** — the exact prompt/code that
     governs that dimension (reasoning→reasoning prompts, planning→
     orchestrator planner, tool_use→devon planner, self_correction→coding
     prompt)
  5. **propose** a surgical edit via the EvolutionAgent, seeded with the
     specific failing benchmark tasks as evidence
  6. **apply** it (autonomous mode) or hold it for owner approval
     (approval mode).  Applying runs the full gate: tests AND the benchmark
     regression check — a change that makes the system dumber is reverted.
  7. **re-benchmark** the same dimension to verify REAL improvement
  8. **record the full history** (before/after, delta, status) so the loop
     is continuous, auditable, and self-correcting: a dimension whose edit
     regressed is marked, and the loop won't blindly retry the same edit.

The loop is continuous (``tick`` / scheduler hook) and self-correcting
(reverts on regression, remembers what already failed).  It is gated by
``settings.improvement.mode`` — ``approval`` by default: proposes and
waits for the owner; ``autonomous`` applies (always through the gate);
``off`` disables the loop.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from ..storage.kv import KVStore
from .benchmark import measurable, run_benchmark

_log = get_logger(__name__)

#: Minimum budget a plan step needs: one model call's provider
#: timeout (60s) plus margin.  A cycle with less than this left
#: records "budget exceeded before planning" instead of starting
#: a call it cannot finish inside its wall.
_PLAN_BUDGET_S = 75.0

__all__ = ["ImprovementLoop", "CycleRecord", "LEVERS", "register"]


# ── the levers: which concrete code improves which dimension ────────────────
# Each lever names the file that governs the dimension and the focused
# instruction handed to the evolver. The evolver makes a *surgical* edit;
# the gate verifies it.
LEVERS: dict[str, dict[str, str]] = {
    "reasoning": {
        "file": "nomorals/agents/reasoning.py",
        "instruction": (
            "Improve the reasoning engine's step-parsing and strategy "
            "prompts so it extracts cleaner, higher-confidence step chains "
            "and better-decomposes multi-part problems. Strengthen the "
            "REASONING:/ANSWER:/CONFIDENCE: parsing to tolerate more "
            "formats. Do not change the public API or the trace schema."
        ),
    },
    "planning": {
        "file": "nomorals/agents/orchestrator.py",
        "instruction": (
            "Improve the orchestrator planner so it emits more specific, "
            "correctly-ordered steps with valid depends_on. Strengthen the "
            "planner prompt to require a verify step that depends on the "
            "execution step, and make _repair catch more invalid plans. Do "
            "not change the Plan/PlanStep dataclasses."
        ),
    },
    "tool_use": {
        "file": "nomorals/agents/devon.py",
        "instruction": (
            "Improve Devon's planner prompt and TOOL_CATALOG descriptions so "
            "he picks valid tools that exist, supplies every required "
            "argument, and orders calls so dependencies run first. Tighten "
            "the catalog descriptions to name required args explicitly. Do "
            "not remove any tools."
        ),
    },
    "self_correction": {
        "file": "nomorals/agents/coding.py",
        "instruction": (
            "Improve the coding agent's draft prompt so it writes code that "
            "runs on the first attempt: guard empty/None inputs, use "
            "defined names, and handle the edge cases the task implies. "
            "Strengthen the failure->fix prompt to address the exact error "
            "shown. Do not change the sandbox or the run loop."
        ),
    },
}


# (action, status) pairs whose score columns can only hold the 0.0
# no-score sentinel (the INSERT coerced None because the schema is
# NOT NULL). from_row maps the sentinel back to None for exactly these —
# every other pair keeps its stored value, so a genuine measured 0.0 is
# never rewritten as "no score".
_NO_SCORE_SENTINEL = frozenset({
    ("off", "skipped"), ("unmeasurable", "skipped"),
    ("cooldown", "skipped"), ("proposal_failed", "skipped"),
    ("proposed", "pending"),
    ("reverted", "regressed"),
    ("apply_failed", "regressed"), ("apply_failed", "failed"),
})


@dataclass
class CycleRecord:
    id: str
    dimension: str
    before_score: Optional[float]
    after_score: Optional[float]
    delta: Optional[float]
    proposal_id: str
    action: str
    rationale: str
    edit_summary: str
    status: str
    created_at: float
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "dimension": self.dimension,
            "before_score": self.before_score,
            "after_score": self.after_score, "delta": self.delta,
            "proposal_id": self.proposal_id, "action": self.action,
            "rationale": self.rationale, "edit_summary": self.edit_summary,
            "status": self.status, "created_at": self.created_at,
            "details": self.details,
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "CycleRecord":
        try:
            details = json.loads(row.get("details_json") or "{}")
        except Exception:  # noqa: BLE001
            details = {}
        # Score columns are NOT NULL in the schema, so _record coerces a
        # missing score to 0.0 on INSERT. Map the sentinel back to None —
        # but ONLY for the (action, status) pairs that can only have been
        # written with None. Anything else keeps its value, so a genuine
        # measured 0.0 is never rewritten as "no score".
        action = row.get("action", "")
        status = row.get("status", "pending")
        before = row.get("before_score")
        after = row.get("after_score")
        delta = row.get("delta")
        if (action, status) in _NO_SCORE_SENTINEL:
            if action in ("off", "unmeasurable") and before == 0.0:
                before = None
            if after == 0.0:
                after = None
            if delta == 0.0:
                delta = None
        return cls(
            id=row["id"], dimension=row.get("dimension", ""),
            before_score=before,
            after_score=after, delta=delta,
            proposal_id=row.get("proposal_id", ""), action=action,
            rationale=row.get("rationale", ""),
            edit_summary=row.get("edit_summary", ""),
            status=status,
            created_at=float(row.get("created_at", 0)), details=details)


class ImprovementLoop:
    def __init__(self, context: Any) -> None:
        self.context = context
        self.db = context.db

    # ── config ─────────────────────────────────────────────────────────────
    @property
    def settings(self):
        return self.context.settings.improvement

    # ── core cycle ──────────────────────────────────────────────────────────
    def run_cycle(self, mode: str = "", *, dimension: str = "",
                  deadline_s: float = 180.0) -> CycleRecord:
        """Run one closed-loop cycle. ``mode`` defaults to the configured
        mode; ``dimension`` optionally forces which dimension to target.

        ``deadline_s`` bounds the whole cycle well under the
        scheduler's 300s wall (2026-11-11 scheduler incident: the
        benchmark aggregate + plan had no bound, so the improvement
        tick hung to the wall).  The benchmark enforces it per
        dimension; the plan step checks the remaining budget before
        calling the model; the autonomous apply NEVER runs its
        1500s test gate inside the cycle — it launches detached
        (see :meth:`_launch_detached_apply`) and the cycle returns
        with the proposal staged.
        """
        import time as _time

        mode = (mode or self.settings.mode or "off").strip().lower()
        cycle_id = new_short_id("improve")
        deadline = _time.monotonic() + max(10.0, float(deadline_s))
        if mode == "off":
            return self._record(cycle_id, dimension, None, None, None, "",
                                "off", "improvement is off", "",
                                "skipped", {"reason": "mode off"})

        if not measurable(self.context):
            return self._record(cycle_id, dimension, None, None, None, "",
                                "unmeasurable",
                                "active provider cannot be measured "
                                "(mock/offline)", "", "skipped",
                                {"reason": "unmeasurable"})

        # 1. benchmark (bounded) — or measure just the forced dimension
        dims = [dimension] if dimension and dimension in LEVERS else None
        report = run_benchmark(self.context, dimensions=dims, limit=2,
                               deadline=deadline)
        # getattr: a duck-typed report (tests patch run_benchmark with
        # a SimpleNamespace) predates the deadline fields; only the
        # real BenchmarkReport carries them, defaulting to False/"".
        exceeded = bool(getattr(report, "deadline_exceeded", False))
        dead_dim = getattr(report, "deadline_dimension", "") or ""
        if exceeded:
            return self._record(
                cycle_id, dimension or dead_dim,
                None, None, None, "",
                "unmeasurable",
                f"cycle budget exceeded during benchmark "
                f"(dimension {dead_dim or '?'})",
                "", "skipped",
                {"reason": "cycle_deadline",
                 "dimension": dead_dim})
        # Numeric scores only: DimensionScore defines no ordering
        # (score=None means unmeasurable), so comparing the objects
        # themselves crashes (min -> DimensionScore < DimensionScore).
        # Downstream code also treats `before` as a float, so extract
        # .score here — same pattern as status() below and
        # skill_evolution.py's baseline capture.
        measured = {k: v.score for k, v in report.scores.items()
                    if v.score is not None}
        # Braineval feed: the last journaled eval run's suite scores
        # blend into the matching dimensions (capability→reasoning,
        # tools→tool_use), so a brain that grades badly on the
        # measuring stick drags its dimension down even when the
        # quick benchmark is rosy. Weight knob braineval_feed_weight
        # (default 0.5; 0 disables the feed).
        measured = blend_braineval_dimensions(
            measured, braineval_dimensions(self.context),
            settings=getattr(self.context, "settings", None))
        if not measured:
            return self._record(cycle_id, dimension, None, None, None, "",
                                "unmeasurable", "no measurable dimensions",
                                "", "skipped", {"reason": "no measurable dim"})

        # 2. weakest dimension (or the forced one — but only if it was
        # actually measurable; otherwise we'd score one dimension's
        # number against another dimension's lever)
        if dimension and dimension in LEVERS and dimension not in measured:
            return self._record(cycle_id, dimension, None, None, None, "",
                                "unmeasurable",
                                f"{dimension} is not measurable right now",
                                "", "skipped",
                                {"reason": "dimension_unmeasurable"})
        weakest = min(measured, key=lambda k: measured[k])
        before = measured[weakest]
        if dimension and dimension in LEVERS:
            weakest = dimension
            before = measured[weakest]

        # 3. at/above target -> no churn
        if before >= self.settings.target:
            return self._record(
                cycle_id, weakest, before, before, 0.0, "", "meets_target",
                f"{weakest} already at {before:.2f} >= target "
                f"{self.settings.target:.2f}", "", "skipped",
                {"reason": "meets_target"})

        lever = LEVERS[weakest]
        rationale = self._weakness_evidence(report, weakest)

        # self-correcting: don't retry an edit that just regressed
        if self._recently_regressed(weakest):
            return self._record(
                cycle_id, weakest, before, None, None, "", "cooldown",
                f"{weakest}: a recent edit regressed; cooling down", "",
                "skipped", {"reason": "recent_regression"})

        # 5. propose via the evolver — only with enough budget left
        # for one model call (the provider's own per-call timeout is
        # 60s; a plan started with less than that left would eat the
        # cycle's wall).
        if _time.monotonic() > deadline - _PLAN_BUDGET_S:
            return self._record(
                cycle_id, weakest, before, None, None, "",
                "unmeasurable",
                "cycle budget exceeded before planning",
                "", "skipped",
                {"reason": "cycle_deadline", "step": "plan"})
        instruction = (
            f"{lever['instruction']}\n\n"
            f"EVIDENCE (benchmark tasks currently failing for "
            f"{weakest}):\n{rationale}\n\n"
            "Make the smallest edit that addresses this evidence."
        )
        proposal_id = ""
        edit_summary = ""
        try:
            from .evolution import EvolutionAgent
            evolver = EvolutionAgent(self.context)
            proposal = evolver.plan(instruction, focus=lever["file"])
            proposal_id = proposal.id
            edit_summary = "; ".join(
                e.get("path", "") for e in proposal.edits)[:400]
        except Exception as exc:  # noqa: BLE001 — a bad proposal is a cycle
            return self._record(
                cycle_id, weakest, before, None, None, proposal_id,
                "proposal_failed", f"could not plan an edit: {exc}",
                "", "skipped", {"error": str(exc)[:200]})

        # 6. approval mode: hold for the owner — also file to the
        # UpgradeQueue so the owner sees it via the upgrade_queue tool.
        if mode == "approval":
            try:
                from .upgrade_queue import UpgradeQueue
                uq = UpgradeQueue(self.context)
                edit_paths = [e.get("path", "") for e in (proposal.edits or [])
                              if e.get("path")] or [lever["file"]]
                uq.propose(
                    title=f"improve {weakest} ({before:.2f} → target "
                          f"{self.settings.target:.2f})",
                    rationale=(
                        f"Weakest dimension {weakest} at {before:.2f}, "
                        f"target {self.settings.target:.2f}. "
                        f"Edit summary: {edit_summary}. "
                        f"Evidence: {rationale[:500]}"),
                    patch_plan={
                        "source": "improvement",
                        "improvement_cycle_id": cycle_id,
                        "evolution_proposal_id": proposal_id,
                        "dimension": weakest,
                        "before_score": before,
                        "target": self.settings.target,
                        "lever_file": lever["file"],
                        "edit_paths": edit_paths,
                    },
                    files=[lever["file"]],
                    tests=["full evolve gate: test suite + "
                           "benchmark regression"],
                    source="improvement",
                )
            except Exception as exc:  # noqa: BLE001 - queue filing is best-effort
                _log.warning("could not file improvement proposal %s to the "
                             "upgrade queue: %s", cycle_id, exc)
            return self._record(
                cycle_id, weakest, before, None, None, proposal_id,
                "proposed",
                f"improve {weakest} ({before:.2f}) — awaiting approval",
                edit_summary, "pending",
                {"proposal": proposal_id, "lever_file": lever["file"]})

        # 7. autonomous: apply — DETACHED, never inside the cycle.
        # The apply runs the full test gate (1500s) plus a
        # re-benchmark; no scheduled tick may wait on that (it is
        # five times the scheduler's wall — the 2026-11-11
        # improvement-tick hang, by construction).  The cycle
        # launches the verify thread and returns with the proposal
        # staged; the thread records the apply outcome (applied /
        # reverted / failed) as the cycle's follow-up, and the next
        # cycle re-measures the dimension.  A restart kills the
        # thread, never the proposal: it stays "planned" in the
        # store and the next cycle picks it up again.
        details: dict[str, Any] = {"proposal": proposal_id,
                                   "lever_file": lever["file"]}
        launched = self._launch_detached_apply(
            proposal_id, cycle_id, weakest, before, edit_summary)
        if not launched:
            return self._record(
                cycle_id, weakest, before, None, None, proposal_id,
                "apply_failed",
                "an apply for this proposal is already running",
                edit_summary, "failed",
                {**details, "error": "duplicate apply refused"})
        return self._record(
            cycle_id, weakest, before, None, None, proposal_id,
            "applying",
            f"improve {weakest} ({before:.2f}) — apply running "
            "detached (full test gate); outcome lands as the "
            "follow-up record",
            edit_summary, "pending",
            {**details, "detached": True})

    # ── detached apply (autonomous mode) ───────────────────────────────
    # The full test gate cannot run inside a scheduled tick (1500s
    # vs a 300s wall).  One daemon thread per proposal, tracked in
    # memory so a second cycle never launches a duplicate; the
    # proposal store is the durable guard (apply() refuses an
    # already-applied proposal, and a restart leaves the proposal
    # "planned" for the next cycle to pick up).

    def _launch_detached_apply(self, proposal_id: str, cycle_id: str,
                               dimension: str, before: float,
                               edit_summary: str) -> bool:
        """Start the detached apply thread. False when one is already
        running for this proposal — the caller records a refusal,
        never a second apply."""
        applying = getattr(self, "_applying", None)
        if applying is None:
            applying = set()
            self._applying = applying
        if proposal_id in applying:
            return False
        applying.add(proposal_id)
        thread = threading.Thread(
            target=self._detached_apply,
            args=(proposal_id, cycle_id, dimension, before,
                  edit_summary),
            name=f"improve-apply-{proposal_id[:8]}", daemon=True)
        thread.start()
        return True

    def _detached_apply(self, proposal_id: str, cycle_id: str,
                        dimension: str, before: float,
                        edit_summary: str) -> None:
        """The apply + re-benchmark, off the scheduler's clock.

        Records its outcome as the follow-up record
        (``<cycle_id>-apply`` — the tick's own record keeps its id)
        so the cycle history shows both the staging and the verdict.
        Never raises: a dead thread must still leave a record.
        """
        details: dict[str, Any] = {"proposal": proposal_id,
                                   "cycle_id": cycle_id}
        try:
            from .evolution import EvolutionAgent

            evolver = EvolutionAgent(self.context)
            out = evolver.apply(proposal_id)
            if not out.get("applied"):
                self._record(
                    f"{cycle_id}-apply", dimension, before, None, None,
                    proposal_id, "reverted",
                    out.get("reason", "gate reverted the edit"),
                    edit_summary, "regressed", details)
                return
            # Re-benchmark the same dimension to verify REAL
            # improvement (no scheduler wall here — the detached
            # worker may take the time the gate needs).
            after = before
            status = "neutral"
            try:
                rerun = run_benchmark(self.context,
                                      dimensions=[dimension], limit=2)
                after_dim = rerun.scores.get(dimension)
                if after_dim is not None \
                        and after_dim.score is not None:
                    after = after_dim.score
                delta = after - before
                if delta > self.settings.tolerance:
                    status = "improved"
                elif delta < -self.settings.tolerance:
                    status = "regressed"
                details["after_provider"] = rerun.provider
            except Exception as exc:  # noqa: BLE001 - the apply landed; the re-measure is a bonus
                details["remeasure_error"] = str(exc)[:200]
            self._record(
                f"{cycle_id}-apply", dimension, before, after,
                (after - before) if after is not None else None,
                proposal_id, out.get("status", "applied"),
                f"{dimension}: {before:.2f} -> "
                f"{after if after is not None else '?'}",
                edit_summary, status, details)
        except Exception as exc:  # noqa: BLE001 - the edit never landed: a failure, NOT a regression
            self._record(
                f"{cycle_id}-apply", dimension, before, None, None,
                proposal_id, "apply_failed", f"apply raised: {exc}",
                edit_summary, "failed",
                {**details, "error": str(exc)[:200]})
        finally:
            applying = getattr(self, "_applying", None)
            if applying is not None:
                applying.discard(proposal_id)

    # ── helpers ─────────────────────────────────────────────────────────────
    def _weakness_evidence(self, report: Any, dimension: str) -> str:
        dim = report.scores.get(dimension)
        if dim is None:
            return "(no details)"
        lines = []
        for d in dim.details[:6]:
            mark = "PASS" if d.get("pass") else "FAIL"
            lines.append(f"  [{mark}] {d.get('task', '')}: {d.get('detail', '')}")
        return "\n".join(lines) or "(no task details)"

    def _runs(self):
        """The seam-backed improvement_runs table (Mongo P3), or None on
        the SQLite default, where the native statements run unchanged."""
        from ..storage.rowstore import attached_rows
        return attached_rows(self.db, "improvement_runs")

    def _recently_regressed(self, dimension: str, *, window_h: float = 24.0
                            ) -> bool:
        cutoff = time.time() - window_h * 3600
        runs = self._runs()
        if runs is not None:
            return runs.find_one({
                "dimension": dimension, "status": "regressed",
                "created_at": {"$gt": cutoff}}) is not None
        row = self.db.query_one(
            "SELECT 1 FROM improvement_runs WHERE dimension=? AND status="
            "'regressed' AND created_at > ? LIMIT 1", (dimension, cutoff))
        return row is not None

    def _record(self, cycle_id: str, dimension: str,
                before: Optional[float], after: Optional[float],
                delta: Optional[float], proposal_id: str, action: str,
                rationale: str, edit_summary: str, status: str,
                details: dict[str, Any]) -> CycleRecord:
        dimension = dimension or ""  # NOT NULL column; empty = auto-selected
        rec = CycleRecord(
            id=cycle_id, dimension=dimension, before_score=before,
            after_score=after, delta=delta, proposal_id=proposal_id,
            action=action, rationale=rationale[:500],
            edit_summary=edit_summary[:400], status=status,
            created_at=time.time(), details=details)
        runs = self._runs()
        if runs is not None:
            runs.put({
                "id": cycle_id, "dimension": dimension,
                "before_score": before if before is not None else 0.0,
                "after_score": after if after is not None else 0.0,
                "delta": delta if delta is not None else 0.0,
                "proposal_id": proposal_id or "", "action": action,
                "rationale": rec.rationale,
                "edit_summary": rec.edit_summary, "status": status,
                "created_at": rec.created_at})
        else:
            self.db.execute(
                "INSERT INTO improvement_runs (id, dimension, before_score, "
                "after_score, delta, proposal_id, action, rationale, "
                "edit_summary, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                # improvement_runs score columns are NOT NULL (migrations):
                # 0.0 is the no-score sentinel, '' the no-text sentinel.
                # The returned CycleRecord keeps None (Optional[float]) —
                # only the persisted row is coerced to the schema contract.
                (cycle_id, dimension,
                 before if before is not None else 0.0,
                 after if after is not None else 0.0,
                 delta if delta is not None else 0.0,
                 proposal_id or "", action,
                 rec.rationale, rec.edit_summary, status, rec.created_at))
        # stash full details in kv so history can show them
        try:
            KVStore(self.db).set_raw(
                f"improvement.details.{cycle_id}",
                json.dumps(details, default=str), "json")
        except Exception:  # noqa: BLE001
            pass
        _log.info("improvement cycle [%s] dim=%s %s -> %s", action, dimension,
                  before, status)
        return rec

    # ── approval flow ───────────────────────────────────────────────────────
    def pending_approvals(self) -> list[CycleRecord]:
        runs = self._runs()
        if runs is not None:
            rows = runs.find({"status": "pending"})
            rows.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
            return [CycleRecord.from_row(r) for r in rows[:50]]
        rows = self.db.query(
            "SELECT * FROM improvement_runs WHERE status='pending' ORDER BY "
            "created_at DESC LIMIT 50")
        return [CycleRecord.from_row(r) for r in rows]

    def approve(self, cycle_id: str) -> dict[str, Any]:
        """Apply a held (approval-mode) cycle now, then re-benchmark."""
        runs = self._runs()
        if runs is not None:
            row = runs.get(cycle_id)
        else:
            row = self.db.query_one(
                "SELECT * FROM improvement_runs WHERE id=?", (cycle_id,))
        if not row or row["status"] != "pending":
            return {"ok": False, "error": "no pending cycle with that id"}
        proposal_id = row["proposal_id"]
        dimension = row["dimension"]
        before = row["before_score"]
        try:
            from .evolution import EvolutionAgent
            evolver = EvolutionAgent(self.context)
            out = evolver.apply(proposal_id)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:200]}
        if not out.get("applied"):
            if runs is not None:
                runs.update(cycle_id, {
                    "status": "regressed", "action": "reverted",
                    "rationale": out.get("reason", "reverted")[:500]})
            else:
                self.db.execute(
                    "UPDATE improvement_runs SET status='regressed', action="
                    "'reverted', rationale=? WHERE id=?",
                    (out.get("reason", "reverted")[:500], cycle_id))
            return {"ok": False, "error": out.get("reason", "reverted")}
        rerun = run_benchmark(self.context, dimensions=[dimension], limit=2)
        dim = rerun.scores.get(dimension)
        after = dim.score if (dim is not None and dim.score is not None) else before
        if after is not None and before is not None:
            delta = after - before
        else:
            delta = None
        if delta is not None and delta > self.settings.tolerance:
            status = "improved"
        elif delta is not None and delta < -self.settings.tolerance:
            status = "regressed"
        else:
            status = "neutral"
        if runs is not None:
            runs.update(cycle_id, {
                "after_score": after if after is not None else 0.0,
                "delta": delta if delta is not None else 0.0,
                "status": status})
        else:
            self.db.execute(
                "UPDATE improvement_runs SET after_score=?, delta=?, "
                "status=? WHERE id=?",
                (after if after is not None else 0.0,
                 delta if delta is not None else 0.0, status, cycle_id))
        return {"ok": True, "status": status, "before": before,
                "after": after, "delta": delta}

    def deny(self, cycle_id: str) -> bool:
        runs = self._runs()
        if runs is not None:
            row = runs.get(cycle_id)
            if not row or row.get("status") != "pending":
                return False
            runs.update(cycle_id, {"status": "skipped",
                                   "action": "denied"})
            return True
        row = self.db.query_one(
            "SELECT * FROM improvement_runs WHERE id=? AND status='pending'",
            (cycle_id,))
        if not row:
            return False
        self.db.execute("UPDATE improvement_runs SET status='skipped', "
                        "action='denied' WHERE id=?", (cycle_id,))
        return True

    # ── history / status ────────────────────────────────────────────────────
    def history(self, *, limit: int = 20) -> list[CycleRecord]:
        runs_t = self._runs()
        if runs_t is not None:
            rows = runs_t.all()
            rows.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
            rows = rows[:limit]
        else:
            rows = self.db.query(
                "SELECT * FROM improvement_runs ORDER BY created_at DESC "
                "LIMIT ?", (limit,))
        out = []
        for r in rows:
            rec = CycleRecord.from_row(r)
            try:
                rec.details = KVStore(self.db).get(
                    f"improvement.details.{rec.id}", default={})
            except Exception:  # noqa: BLE001
                pass
            out.append(rec)
        return out

    def status(self) -> dict[str, Any]:
        report = run_benchmark(self.context, limit=1)
        measured = {k: round(v.score, 3) for k, v in report.scores.items()
                    if v.score is not None}
        weakest = min(measured, key=lambda k: measured[k]) if measured else None
        recent = self.history(limit=10)
        return {
            "mode": self.settings.mode,
            "target": self.settings.target,
            "measurable": report.measurable,
            "scores": measured,
            "weakest": weakest,
            "weakest_score": measured.get(weakest) if weakest else None,
            "pending_approvals": len(self.pending_approvals()),
            "recent": [r.to_dict() for r in recent],
        }

    # ── continuous ──────────────────────────────────────────────────────────
    def tick(self) -> list[CycleRecord]:
        """Run up to ``max_cycles`` cycles (for the scheduler / autonomous
        mode).  Stops early once every measurable dimension meets target."""
        out: list[CycleRecord] = []
        if self.settings.mode == "off":
            return out
        for _ in range(max(1, self.settings.max_cycles)):
            cycle = self.run_cycle()
            out.append(cycle)
            if cycle.status == "skipped" and cycle.action in (
                    "meets_target", "unmeasurable", "off"):
                break
            if cycle.status == "improved":
                continue
            if cycle.status in ("regressed", "skipped"):
                # give the loop a chance to try a different dimension next
                continue
        return out


# ── registry ────────────────────────────────────────────────────────────────


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "improve",
        description=(
            "Closed-loop self-improvement: benchmark -> weakest dimension -> "
            "propose a surgical edit -> apply (gated) -> re-benchmark -> "
            "verify -> history. action=cycle | status | history | "
            "pending | approve <id> | deny <id>. mode: off|approval|autonomous."
        ),
        capability="model.call",
        parameters={
            "action": "str — cycle|status|history|pending|approve|deny",
            "mode": "str — off|approval|autonomous (for cycle)",
            "dimension": "str — force a dimension (for cycle)",
            "cycle_id": "str — for approve/deny",
            "limit": "int — for history",
        },
    )
    def improve(
        action: str = "status", *, mode: str = "", dimension: str = "",
        cycle_id: str = "", limit: str = "10",
    ) -> dict[str, Any]:
        loop = ImprovementLoop(context)
        action = (action or "status").strip().lower()
        if action == "cycle":
            rec = loop.run_cycle(mode=mode, dimension=dimension)
            return {"ok": True, "cycle": rec.to_dict()}
        if action == "history":
            try:
                n = int(limit or 10)
            except ValueError:
                n = 10
            return {"cycles": [r.to_dict() for r in loop.history(limit=n)]}
        if action == "pending":
            return {"pending": [r.to_dict() for r in loop.pending_approvals()]}
        if action == "approve":
            return loop.approve(cycle_id)
        if action == "deny":
            return {"ok": loop.deny(cycle_id)}
        return loop.status()


# ── braineval feed (agents+cognition round) ─────────────────────────
# Braineval scores were journaled + filed on the model registry but
# never fed the improvement loop. Now: suite scores map onto
# improvement dimensions and blend in run_cycle; a weekly job keeps
# the feed fresh (payload = cognition tool action braineval_feed,
# which runs one eval on the configured rung then reports the blend).
#
# Knobs: braineval_feed_weight (default 0.5, 0=off),
# braineval_interval_hours (default 168, 0=off),
# braineval_rung (default "chain" — the live router rung).

BRAINEVAL_JOB = "braineval weekly"
_BRAINEVAL_SUITE_DIMENSIONS = {"capability": "reasoning",
                               "tools": "tool_use"}


def braineval_dimensions(context: Any = None, *,
                         engine: Any = None) -> dict[str, float]:
    """Last braineval run → {improvement_dimension: score}. Empty
    when no run is journaled (never invented)."""
    try:
        if engine is None:
            from .braineval import BrainEvalEngine
            engine = BrainEvalEngine(context)
        run = engine.last()
    except Exception:  # noqa: BLE001 — feed is best-effort
        return {}
    if not run or run.get("status") != "complete":
        return {}
    suites = ((run.get("aggregate") or {}).get("suites") or {})
    out: dict[str, float] = {}
    for suite, dimension in _BRAINEVAL_SUITE_DIMENSIONS.items():
        score = (suites.get(suite) or {}).get("score")
        if score is not None:
            out[dimension] = float(score)
    return out


def blend_braineval_dimensions(measured: dict[str, float],
                               braineval: dict[str, float], *,
                               settings: Any = None) -> dict[str, float]:
    """Blend braineval scores into measured dimensions. A dimension
    only braineval measured enters at its braineval score."""
    from ..cognition.surfaces import knob
    try:
        weight = float(knob(settings, "braineval_feed_weight", 0.5))
    except (TypeError, ValueError):
        weight = 0.5
    if weight <= 0 or not braineval:
        return dict(measured)
    weight = min(1.0, weight)
    out = dict(measured)
    for dimension, score in braineval.items():
        if dimension in out:
            out[dimension] = round(
                (1.0 - weight) * out[dimension] + weight * score, 4)
        else:
            out[dimension] = round(score, 4)
    return out


def braineval_feed_tick(*, context: Any = None,
                        settings: Any = None,
                        engine: Any = None) -> dict[str, Any]:
    """Weekly tick: run one eval (configured rung), report the
    dimension feed it produced."""
    from ..cognition.surfaces import knob
    settings = settings if settings is not None else getattr(
        context, "settings", None)
    rung = str(knob(settings, "braineval_rung", "chain") or "chain")
    run: dict[str, Any] = {}
    try:
        if engine is None:
            from .braineval import BrainEvalEngine
            engine = BrainEvalEngine(context)
        run = engine.run(rung) or {}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200],
                "text": f"🧪 braineval tick failed: {exc}"}
    dimensions = braineval_dimensions(context, engine=engine)
    lines = [f"🧪 braineval ({rung}): "
             f"{run.get('status', 'unknown')}"]
    for dimension, score in sorted(dimensions.items()):
        lines.append(f"• {dimension}: {score:.2f} (improvement feed)")
    if run.get("error"):
        lines.append(str(run["error"])[:160])
    return {"ok": not run.get("error"), "rung": rung,
            "run_id": run.get("run_id", ""), "dimensions": dimensions,
            "text": "\n".join(lines)}


def ensure_braineval_job(scheduler: Any, *,
                         settings: Any = None) -> Any:
    """Weekly braineval job registrar. Knob
    ``braineval_interval_hours`` (default 168, 0=off)."""
    from ..cognition.surfaces import knob
    if scheduler is None:
        return None
    try:
        hours = float(knob(settings, "braineval_interval_hours", 168.0))
    except (TypeError, ValueError):
        hours = 168.0
    if hours <= 0:
        return None
    spec = f"every {hours:g}h"
    try:
        for job in (scheduler.list_jobs() or []):
            name = job.get("name") if isinstance(job, dict) \
                else getattr(job, "name", "")
            if name == BRAINEVAL_JOB:
                job_spec = job.get("spec") if isinstance(job, dict) \
                    else getattr(job, "spec", "")
                if str(job_spec) == spec:
                    return job
                job_id = job.get("id") if isinstance(job, dict) \
                    else getattr(job, "id", "")
                try:
                    scheduler.remove(job_id)
                except Exception:  # noqa: BLE001
                    pass
                break
        return scheduler.add(
            BRAINEVAL_JOB, spec, "tool",
            {"tool": "cognition", "args": {"action": "braineval_feed"}},
            routine=True)
    except Exception:  # noqa: BLE001
        _log.warning("braineval job not registered", exc_info=True)
        return None
