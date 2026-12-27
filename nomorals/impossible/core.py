"""ImpossibleMadePossible — the class the user named. Full pipeline, every
problem, no degraded simple mode: intake -> formulate -> classify ->
prior art -> transfer -> constrain (gate) -> reframe -> hypothesize ->
attempt -> report. Profile-gating affects resources per tick only, never
capability.
"""

from __future__ import annotations

__all__ = [
    "ImpossibleMadePossible",
]

from . import classify as _classify
from . import feasible as _feasible
from . import first_principles as _fp
from . import formulate as _formulate
from . import human as _human
from . import hypothesis as _hypothesis
from . import lattice as _lattice
from . import prior_art as _prior_art
from . import transfer as _transfer
from .attempt import AttemptQueue
from .charter import charter as _charter
from .ledger import HonestyLedger, earned_status_of


class ImpossibleMadePossible:
    """Always-on, cross-domain conceive-and-solve class."""

    def __init__(self, ledger_path=None, queue_path=None, spec_dir=None):
        self.ledger = HonestyLedger(ledger_path)
        self.queue = AttemptQueue(queue_path, spec_dir)

    # -- the interface from the ArenaAI §13, plus first_principles -----------
    def submit(self, problem: str, *, domain: str = "hardware",
               fetch_prior_art: bool = False, **gate_kwargs) -> dict:
        """Full dossier for a problem. Underspecified problems return
        clarification questions instead of a guessed answer."""
        formulation = _formulate.formulate(problem)
        if formulation.underspecified:
            from ._learning import record

            record("submit", False,
                   detail="needs_clarification", status="pending")
            return {"status": "needs_clarification",
                    "formulation": formulation.to_dict(),
                    "clarifications": formulation.clarifications,
                    "note": "Not guessing — answer the clarifications and resubmit."}
        # Independent stages run IN PARALLEL on lanes: classify /
        # transfer / first-principles / gate / common-sense depend
        # only on the formulation, and the prior-art sweep (the
        # network stage) depends only on the problem — none of
        # them queues behind another. Hypothesis/reframe then
        # consume gate+transfer exactly as before.
        def _art():
            if fetch_prior_art:
                return _prior_art.prior_art(problem)
            return {
                "query": problem, "results": {}, "failed_attempts": [],
                "key_gated": _prior_art.key_gated_sources(),
                "summary": "Prior-art fetch skipped (fetch_prior_art=False) — pass True for live sources.",
                "novelty_note": "No prior-art fetch run."}

        stage_fns = {
            "classification": lambda: _classify.classify(formulation),
            "prior_art": _art,
            "transfer": lambda: _transfer.transfer_all(formulation),
            "first_principles": lambda: _fp.decompose(
                problem,
                requirements=list(formulation.constraints),
                domain=domain),
            "gate": lambda: _feasible.gate(formulation, **gate_kwargs),
            "common_sense": lambda: _human.common_sense(problem),
        }
        from ..core.lanes import PriorityLaneExecutor

        with PriorityLaneExecutor(
                workers=min(len(stage_fns), 8),
                thread_name_prefix="nm-impossible-submit",
                # Mixed stages: prior-art waits on network (declared
                # per job below), the rest are local closures whose
                # cpu-leaning physics cannot cross a process boundary.
                work_kind="unknown") as lanes:
            futures = {name: lanes.submit(
                fn, key=f"submit:{name}",
                work_kind="io" if name == "prior_art" else "unknown")
                for name, fn in stage_fns.items()}
            stages = {name: future.result()
                      for name, future in futures.items()}
        classification = stages["classification"]
        art = stages["prior_art"]
        transfers = stages["transfer"]
        fp = stages["first_principles"]
        gate_result = stages["gate"]
        hyp = _hypothesis.hypothesize(formulation, gate_result, transfers)
        reframed = _hypothesis.reframe(formulation, gate_result)
        common = stages["common_sense"]
        simulation = _human.mental_simulation(f"Build the reframed version: {reframed['reframed_goal'][:200]}")
        dossier = {
            "formulation": formulation.to_dict(),
            "classification": classification,
            "prior_art": art,
            "transfer": transfers,
            "first_principles": fp.to_dict(),
            "common_sense": common,
            "mental_simulation": simulation,
            "gate": gate_result,
            "hypothesis": hyp,
            "reframed": reframed,
            "domain": domain,
            "status": "hypothesis",
        }
        entry = self.ledger.record(claim=reframed["reframed_goal"], formulation=dossier["formulation"],
                                   classification=classification, prior_art=art, transfer=transfers,
                                   gate=gate_result, hypothesis=hyp, reframed=reframed,
                                   status="hypothesis", domain=domain,
                                   first_principles=dossier["first_principles"])
        dossier["claim_id"] = entry["id"]
        self.queue.enqueue(entry["id"], problem, dossier)
        dossier["report"] = self._report(dossier)
        from ._learning import record

        record("submit", True,
               detail=f"domain={domain} gate={gate_result.get('verdict')}")
        return dossier

    def submit_many(self, problems, *, domain: str = "hardware",
                    fetch_prior_art: bool = False,
                    workers: int | None = None,
                    owner: bool = False, **gate_kwargs) -> list[dict]:
        """Submit many problems IN PARALLEL on priority lanes.

        Different problems/groups never wait on each other; the
        same problem text is per-key FIFO. Ledger/queue writes
        are lock-guarded, so parallel submits lose nothing.
        Input order preserved; one bad problem lands in its own
        error slot instead of sinking the batch.
        """
        rows = list(problems)
        if len(rows) <= 1:
            return [self.submit(p, domain=domain,
                                fetch_prior_art=fetch_prior_art,
                                **gate_kwargs) for p in rows]
        from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor

        def _one(problem):
            try:
                return self.submit(problem, domain=domain,
                                   fetch_prior_art=fetch_prior_art,
                                   **gate_kwargs)
            except Exception as exc:  # noqa: BLE001 - isolated slot
                from ._learning import record

                record("submit", False,
                       detail=f"{type(exc).__name__}: {exc}",
                       status="errored")
                return {"status": "error",
                        "error": f"{type(exc).__name__}: {exc}",
                        "problem": problem}

        with PriorityLaneExecutor(
                workers=workers,
                thread_name_prefix="nm-impossible-many",
                work_kind="unknown") as lanes:
            futures = [lanes.submit(
                _one, problem,
                priority=INTERACTIVE if owner else STANDARD,
                key=f"problem:{problem}") for problem in rows]
            return [future.result() for future in futures]

    def dossier(self, claim_id: str) -> dict | None:
        entry = self.ledger.get(claim_id)
        if entry is None:
            return None
        return {"claim_id": entry["id"], "entry": entry,
                "next_hint": self.ledger.next_attempt_hint(claim_id)}

    def queue_list(self, status: str | None = None) -> list[dict]:
        return self.queue.queue(status)

    def attempt(self, claim_id: str) -> dict:
        entry = self.ledger.get(claim_id)
        if entry is None:
            return {"ok": False, "error": f"No claim with id '{claim_id}'."}
        # Rebuild the REAL dossier from the ledger record: domain,
        # transfer and first-principles are stored now (legacy
        # records fall back honestly). Hardcoding hardware here
        # attempted every software claim as hardware.
        dossier = {"formulation": entry.get("formulation", {}),
                   "gate": entry.get("gate", {}), "hypothesis": entry.get("hypothesis", {}),
                   "reframed": entry.get("reframed", {}),
                   "transfer": entry.get("transfer")
                   or {"triz": [], "inversion": []},
                   "first_principles": entry.get("first_principles") or {},
                   "domain": entry.get("domain") or "hardware"}
        return self.queue.attempt(claim_id, dossier, ledger=self.ledger)

    def status(self, claim_id: str) -> dict:
        entry = self.ledger.get(claim_id)
        if entry is None:
            return {"ok": False, "error": f"No claim with id '{claim_id}'."}
        # PG2: readers surface the EARNED status, never a label a
        # legacy write asserted by fiat. The recorded label rides
        # along as a claim when it outruns the evidence.
        earned = earned_status_of(entry)
        out = {"claim_id": entry["id"], "status": earned,
               "attempts": len(entry.get("attempts", [])),
               "conflicts": entry.get("conflicts", []),
               "falsifier": entry.get("falsifier", "")}
        recorded = str(entry.get("status") or "")
        if recorded != earned:
            out["recorded_status"] = recorded
            out["status_unverified"] = True
        return out

    def charter(self) -> dict:
        return _charter()

    def lattice(self) -> dict:
        return _lattice.lattice()

    def digest(self, **kwargs) -> dict:
        from .digest import digest_tick
        from .sources import digest_sources
        return digest_tick(queue=self.queue, ledger=self.ledger,
                           prior_art_fn=_prior_art.prior_art,
                           digestion_fn=digest_sources, **kwargs)

    def cross_query(self, problem: str, **kwargs) -> dict:
        """One problem, three knowledge systems hand in hand
        (Impossible + WisdomKeeper + BookForge). See bridges.py."""
        from .bridges import cross_query as _cross
        return _cross(problem, **kwargs)

    @staticmethod
    def _report(dossier: dict) -> str:
        f = dossier["formulation"]
        g = dossier["gate"]
        lines = [
            f"Problem: {f['raw']}",
            f"Goal (function): {f['goal_function']}",
            f"Classification: {dossier['classification']['primary']}",
            f"Gate verdict: {g['verdict']} — {g['why']}",
            f"Reframed: {dossier['reframed']['reframed_goal']}",
            f"First principles: {dossier['first_principles']['rebuilt_solution']}",
            f"Falsifier: {dossier['hypothesis']['falsifier']}",
            f"Cheapest killing experiment: {dossier['hypothesis']['cheapest_killing_experiment']}",
            f"Competing hypotheses: {len(dossier['hypothesis'].get('hypotheses', []) or [])} "
            f"(best first: {dossier['hypothesis'].get('primary_angle', '')}; "
            f"alternatives stay in the ledger — a failed attempt moves to the next)",
            f"Prior art: {dossier['prior_art']['summary']}",
            f"Claim id: {dossier.get('claim_id', '')}",
        ]
        return "\n".join(lines)
