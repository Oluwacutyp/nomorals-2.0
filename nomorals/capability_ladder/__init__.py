"""Capability ladder: vertical mission proof, not score theatre.

Ten unsupervised missions Devon must complete end-to-end --
research-build-test, multi-group ops, self-improve own module,
long-horizon recovery, wave-19's harder combinations (novel-fault
anticipation/heal, multi-tenant stranger onboarding,
research-build-ship with rollback), and wave-20's (multi-route
parity exactly-once under route failure + live-edit limits,
polyglot/work-kind routing under GIL/blocking wedge + owner latency,
tech-radar stale-assumption adoption with canary/rollback) -- each
with seeded held-out variants, an independent verifier, before/after
scoring, a failure record that must cause a changed strategy before
any learning delta is claimed, and time/cost/intervention accounting.
Mock/local execution is labelled unverified; department scores are
substrate context with weight 0 in every capability number.  Live
claims are capped by the live-proof harness (provider+deployment+
surface probe records, validated only -- no traffic, no credentials).

Wave 20 also tracks evolution velocity over a durable append-only
run-history ledger: a static system is a named ``static_regression``,
never silent, and velocity never raises the claim ceiling.

Standalone: ``python -m nomorals.capability_ladder run --seed 17``
"""

from .core import (SCHEMA, ClaimError, Ledger, deployment_smoke_gate,
                   provider_gate, validate_claims)
from .evolution import (EvolutionError, default_state_dir, ledger_path,
                        load_history, record_run, velocity_report)
from .live_proof import (make_probe_record, validate_live_proof,
                         validate_probe_record)
from .runner import run_ladder, run_mission, write_report
from .variants import HARDER_MISSIONS, MISSIONS, WAVE20_MISSIONS

__all__ = [
    "SCHEMA", "MISSIONS", "HARDER_MISSIONS", "WAVE20_MISSIONS",
    "ClaimError", "Ledger",
    "deployment_smoke_gate", "provider_gate", "validate_claims",
    "make_probe_record", "validate_live_proof", "validate_probe_record",
    "run_ladder", "run_mission", "write_report",
    "EvolutionError", "default_state_dir", "ledger_path",
    "load_history", "record_run", "velocity_report",
]
