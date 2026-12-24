"""The universal learner — one pipeline every module uses.

Pipeline (a learned skill that cannot run is NOT learned):

1. **RESEARCH** — a capability area -> extensive research via the
   existing search stacks + web fetch; never limited to prior
   knowledge, no fixed topic list, no cap on what it can learn
   (unlimited by default; any limits user-configurable).
2. **EXTRACT** — concrete techniques/skills with named sources.
3. **IMPLEMENT** — each technique becomes a usable implementation
   or recipe the owning module can call: a *skill record*, not a
   doc.  A module's optional ``implement`` hook translates the
   technique into a concrete recipe; without one the learner
   records a generic recipe the module's verify function
   interprets.
4. **VERIFY** — run it.  The owning module's verify function must
   actually execute the skill and return ``{"ok", "evidence"}``.
   A skill that cannot run, has no verify function, or whose
   verify raises is recorded ``rejected`` — the learner refuses
   to claim it, and says so in the report.
5. **RECORD** — the unified registry (:mod:`nomorals.learning.registry`)
   with source, verification evidence, and the re-verification
   path.  Learned skills then feed the living-learning spine
   (:func:`feed_to_spine`): journaled as outcomes so the hourly
   pass grades them, and promoted as transferable strategies, so
   the brain consumes them live through ``digest_for_brain``.
"""

from __future__ import annotations

import os
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from typing import Any

from ..cognition.living_learning import record_action
from ..cognition.trajectories import wilson_lower
from ..core.logging_setup import get_logger
from .config import learn_config
from .extract import extract_techniques
from .registry import (
    LearnedRegistry,
    ModuleRegistration,
    list_modules,
    resolve_callable,
    sync_modules,
)
from .research import Source, default_research

__all__ = ["UniversalLearner", "feed_to_spine", "get_learner"]

_log = get_logger(__name__)


def feed_to_spine(db: Any, skill: dict[str, Any]) -> dict[str, Any]:
    """Feed one learned skill into the living-learning spine.

    Two routes, both through existing machinery (extend, never
    duplicate):

    * journal — :func:`record_action` logs the verified outcome
      into ``cog_trajectories`` under ``action:learn``, so the
      hourly living-learning pass grades the skill like any other
      action and ``policy_weight`` can move on it;
    * strategy — :func:`promote_lesson` stores the skill as a
      transferable tactic in ``cog_strategies`` with the owning
      module as its domain, so the brain can propose it in new
      tasks (including other domains) via ``digest_for_brain``.

    Returns ``{"journaled": bool, "strategy": name-or-None}``.
    Fail-open: a dead spine never fails the learn pass.
    """
    out: dict[str, Any] = {"journaled": False, "strategy": None}
    if db is None:
        return out
    module = str(skill.get("module") or "")
    name = str(skill.get("name") or "")
    if not module or not name:
        return out
    try:
        out["journaled"] = bool(record_action(
            db, kind="learn", name=f"{module}:{name}", success=True,
            detail=f"learned via {skill.get('capability_area') or module}"))
    except Exception as exc:  # noqa: BLE001 - journaling never breaks learning
        _log.debug("learn feed journal failed: %s", exc)
    try:
        from ..cognition.strategies import promote_lesson

        tactic = str(skill.get("technique") or name).strip()
        lesson = {"kind": "learn", "name": f"{module}:{name}",
                  "n": 1, "rate": 1.0,
                  "bound": round(float(wilson_lower(1.0, 1.0)), 4)}
        rec = promote_lesson(
            db, lesson=lesson, tactic=tactic,
            domains=[module] if module else (),
            tags=[t for t in str(
                skill.get("capability_area") or "").split()
                if len(t) >= 4],
            kinds=["learn"], origin_domain=module)
        if rec:
            out["strategy"] = rec["name"]
    except Exception as exc:  # noqa: BLE001 - promotion never breaks learning
        _log.debug("learn feed promote failed: %s", exc)
    return out


class UniversalLearner:
    """The shared learner every module uses.

    ``db`` is a Database, a path, or a context carrying ``.db``
    (same shape as living-learning); None opens the standalone
    registry file.  ``researcher`` is any ``(area, max_sources) ->
    list[Source]``; the default researches the live web.
    """

    def __init__(self, db: Any = None, *,
                 researcher: Any = None) -> None:
        self.registry = LearnedRegistry(db)
        self.db = self.registry.db
        self.researcher = researcher or default_research
        self.config = learn_config()

    # ── the pipeline ─────────────────────────────────────────────────

    def learn(self, area: str, *, module: str = "",
              max_sources: int | None = None,
              max_techniques: int | None = None) -> dict[str, Any]:
        """Run one full pass over ``area`` for ``module``.

        ``module`` empty means "no owning module": techniques are
        still extracted and recorded as generic recipes, but with
        no verify function they can only ever be ``rejected`` — the
        learner never claims an unverifiable skill.  Returns a
        report dict (never raises for a bad area or a dead web).
        """
        started_at = time.time()
        area = str(area or "").strip()
        report: dict[str, Any] = {
            "id": "", "area": area, "module": module or "",
            "started_at": started_at, "finished_at": started_at,
            "researched": 0, "extracted": 0, "learned": 0,
            "rejected": 0, "skills": [], "refused": [], "error": "",
        }
        if not area:
            report["error"] = "no capability area given"
            return self._finish(report)
        max_sources = (self.config["max_sources"] if max_sources is None
                       else int(max_sources))
        max_techniques = (self.config["max_techniques"]
                          if max_techniques is None
                          else int(max_techniques))
        # 1. RESEARCH
        try:
            sources = self.researcher(area, max_sources=max_sources)
        except Exception as exc:  # noqa: BLE001 - research failure is a report
            report["error"] = f"research failed: {exc}"
            return self._finish(report)
        sources = [s if isinstance(s, Source) else Source(
            url=str(s.get("url") or ""), title=str(s.get("title") or ""),
            text=str(s.get("text") or ""),
            snippet=str(s.get("snippet") or "")) for s in (sources or [])]
        # Dedupe by URL (first wins): a researcher returning the
        # same page twice must not double-count research or cite
        # it twice.
        deduped: dict[str, Source] = {}
        for src in sources:
            if src.url and src.url not in deduped:
                deduped[src.url] = src
        sources = list(deduped.values())
        report["researched"] = len(sources)
        self._note_frontier(area, sources)
        # 2. EXTRACT
        techniques = extract_techniques(
            sources, max_techniques=max_techniques)
        report["extracted"] = len(techniques)
        # 3-5. IMPLEMENT -> VERIFY -> RECORD, per technique.
        # Techniques are independent (verify is the slow, I/O-ish
        # stage), so they fan out in parallel — width from
        # NM_LEARN_WORKERS (owner override, uncapped), report order
        # preserved. The module registration is resolved ONCE here,
        # not re-queried from the DB per technique.
        registration = self._module_registration(module)
        outcomes = self._learn_many(area, module, techniques,
                                    registration)
        for outcome in outcomes:
            if outcome["status"] == "learned":
                report["learned"] += 1
                report["skills"].append(outcome["name"])
            else:
                report["rejected"] += 1
                report["refused"].append(
                    {"name": outcome["name"],
                     "reason": outcome["reason"]})
        return self._finish(report)

    def _learn_many(self, area: str, module: str,
                    techniques: list[dict[str, Any]],
                    registration: ModuleRegistration | None
                    ) -> list[dict[str, Any]]:
        """Parallel IMPLEMENT->VERIFY->RECORD, input order kept.

        One technique's failure (even an unexpected raise from the
        record stage) is isolated to its own refused slot — it
        never sinks the pass or its neighbours.
        """
        if not techniques:
            return []
        raw = (os.environ.get("NM_LEARN_WORKERS") or "").strip()
        try:
            width = max(1, int(raw)) if raw else 8
        except ValueError:
            width = 8
        width = min(width, len(techniques))

        def _one(technique: dict[str, Any]) -> dict[str, Any]:
            try:
                return self._learn_one(area, module, technique,
                                       registration)
            except Exception as exc:  # noqa: BLE001 - isolated slot
                return {"status": "rejected",
                        "name": str(technique.get("name") or ""),
                        "reason": f"learn stage failed: {exc}"}

        if width == 1:
            return [_one(t) for t in techniques]
        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="nm-learn-verify"
                                , work_kind="unknown") as pool:
            return list(pool.map(_one, techniques))

    def _learn_one(self, area: str, module: str,
                   technique: dict[str, Any],
                   registration: ModuleRegistration | None = None
                   ) -> dict[str, Any]:
        """One technique through IMPLEMENT -> VERIFY -> RECORD."""
        name = str(technique.get("name") or "").strip()
        if not name:
            return {"status": "rejected", "name": "",
                    "reason": "technique has no name"}
        module = str(module or "").strip()
        # IMPLEMENT — the module's hook translates, else a generic
        # recipe the verify function interprets.
        implementation: dict[str, Any] = {
            "kind": "recipe",
            "technique": name,
            "description": str(technique.get("description") or ""),
            "sources": technique.get("sources") or [],
        }
        implement_path = ""
        verify_path = ""
        if registration is None and module:
            registration = self._module_registration(module)
        if registration is not None:
            implement_path = registration.implement_path
            verify_path = registration.verify_path
            hook = resolve_callable(implement_path)
            if hook is not None:
                try:
                    made = hook(dict(technique)) or {}
                    if isinstance(made, dict) and made:
                        implementation = made
                except Exception as exc:  # noqa: BLE001 - a bad hook refuses
                    # Recorded like every other refusal: the registry
                    # is the audit trail for refused claims too (this
                    # path used to vanish without a trace).
                    reason = f"implement hook failed: {exc}"
                    self.registry.record_skill({
                        "name": name,
                        "module": module or "unassigned",
                        "capability_area": area,
                        "technique": str(
                            technique.get("description") or name),
                        "implementation": implementation,
                        "sources": technique.get("sources") or [],
                        "status": "rejected",
                        "verification": {
                            "ok": False, "verified_at": time.time(),
                            "evidence": reason,
                            "verifier": verify_path or ""},
                        "verify_path": verify_path})
                    return {"status": "rejected", "name": name,
                            "reason": reason}
        skill: dict[str, Any] = {
            "name": name, "module": module or "unassigned",
            "capability_area": area,
            "technique": str(technique.get("description") or name),
            "implementation": implementation,
            "sources": technique.get("sources") or [],
            "verify_path": verify_path,
        }
        # VERIFY — no verify function means no claim.  Ever.
        verify = resolve_callable(verify_path) if verify_path else None
        if verify is None:
            skill["status"] = "rejected"
            skill["verification"] = {
                "ok": False, "verified_at": time.time(),
                "evidence": ("no verify function registered for module "
                             f"{module or 'unassigned'} — refusing to "
                             "claim an unrunnable skill"),
                "verifier": verify_path or "",
            }
            self.registry.record_skill(skill)
            return {"status": "rejected", "name": name,
                    "reason": skill["verification"]["evidence"]}
        try:
            result = verify(dict(skill)) or {}
        except Exception as exc:  # noqa: BLE001 - a raising verify fails
            result = {"ok": False, "evidence": f"verify raised: {exc}"}
        ok = bool(result.get("ok")) if isinstance(result, dict) else False
        evidence = str((result or {}).get("evidence") or "")
        skill["verification"] = {
            "ok": ok, "verified_at": time.time(),
            "evidence": evidence, "verifier": verify_path,
        }
        if not ok:
            skill["status"] = "rejected"
            self.registry.record_skill(skill)
            return {"status": "rejected", "name": name,
                    "reason": evidence or "verify returned not-ok"}
        # RECORD — learned, then fed to the live spine.
        skill["status"] = "learned"
        stored = self.registry.record_skill(skill)
        feed_to_spine(self.db, stored)
        return {"status": "learned", "name": name, "reason": ""}

    # ── helpers ──────────────────────────────────────────────────────

    def _module_registration(self, module: str) -> ModuleRegistration | None:
        if not module:
            return None
        for reg in list_modules(self.db):
            if reg.name == module:
                return reg
        return None

    def _note_frontier(self, area: str, sources: list[Source]) -> None:
        """Serendipity is the frontier: a result whose title shares
        almost nothing with the area is a neighbouring capability
        the tick may pick up on its own — the web's drift, not a
        fixed topic list."""
        area_words = {w for w in area.lower().split() if len(w) >= 4}
        for src in sources:
            title_words = {w for w in (src.title or "").lower().split()
                           if len(w) >= 4}
            if title_words and not (title_words & area_words):
                candidate = (src.title or "").strip()
                if len(candidate) >= 8:
                    self.registry.add_frontier(candidate, src.url)

    def _finish(self, report: dict[str, Any]) -> dict[str, Any]:
        report["finished_at"] = time.time()
        report["id"] = self.registry.record_run(report)
        return report


def get_learner(db: Any = None, *, researcher: Any = None
                ) -> UniversalLearner:
    """Build a learner (syncs in-memory module registrations first)."""
    if db is not None:
        sync_modules(db)
    return UniversalLearner(db, researcher=researcher)
