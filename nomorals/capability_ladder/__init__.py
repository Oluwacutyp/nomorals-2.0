"""Capability ladder: vertical mission proof, not score theatre.

Four unsupervised missions Devon must complete end-to-end --
research-build-test, multi-group ops, self-improve own module,
long-horizon recovery -- each with seeded held-out variants, an
independent verifier, before/after scoring, a failure record that
must cause a changed strategy before any learning delta is claimed,
and time/cost/intervention accounting.  Mock/local execution is
labelled unverified; department scores are substrate context with
weight 0 in every capability number.

Standalone: ``python -m nomorals.capability_ladder run --seed 17``
"""

from .core import (SCHEMA, ClaimError, Ledger, deployment_smoke_gate,
                   provider_gate, validate_claims)
from .runner import run_ladder, run_mission, write_report
from .variants import MISSIONS

__all__ = [
    "SCHEMA", "MISSIONS", "ClaimError", "Ledger",
    "deployment_smoke_gate", "provider_gate", "validate_claims",
    "run_ladder", "run_mission", "write_report",
]
