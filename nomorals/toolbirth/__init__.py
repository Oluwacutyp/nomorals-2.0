"""Tool-birth runtime: Devon births the tool she does not have.

Slice 1 (Wave 251) + slice 2 sandbox/scenario/registry/deploy +
slice 3 detection/polyglot generation/graph composition/eval gate:
need ledger with dedupe/ranking, the spec gate
(manifest + six graph dimensions, zero unknowns, tap-walk required)
and the tamper-evident provenance receipt chain, behind one parity
query for chat, brain, CLI and the HTTP endpoint. Later slices ride
existing organs for generation, sandbox proof, held-out eval,
registry/graph composition and deploy/rollback. Nothing here claims
a tool was born or live-proven; receipts say exactly what happened.
"""
from .detect import (LANGUAGES, SIGNAL_KINDS, compose_graph,
                     detect_needs, eval_gate, generate_stub)
from .effects import (EFFECT_FIELDS, FAKE_SERVICES, FakeHarness,
                      effect_signature, fake_provide,
                      normalize_effects, provision_check,
                      validate_effects)
from .need import (
                   LANES,
                   NEED_STATUSES,
                   LedgerError,
                   dedupe_key,
                   load_ledger,
                   need_id_for,
                   rank_score,
                   ranked,
)
from .query import (
                   GET_READS,
                   TOOLBIRTH_QUERY_ACTIONS,
                   format_toolbirth_query,
                   toolbirth_is_write,
                   toolbirth_query,
)
from .receipt import STAGES, append_receipt, verify_chain
from .registry import (VERIFICATIONS, active_version, census_entries,
                       deploy, list_public_views, register_candidate,
                       rollback)
from .runner import RUNNER_FAILURES, run_candidate, source_hash
from .scenario import (commitment_hash, evaluate_candidate, seal_cases,
                       verify_commitment)
from .spec import GRAPH_DIMENSIONS, spec_hash, validate_spec

__all__ = [
    "GET_READS", "GRAPH_DIMENSIONS", "LANES", "NEED_STATUSES",
    "STAGES", "TOOLBIRTH_QUERY_ACTIONS", "LedgerError",
    "append_receipt", "dedupe_key", "format_toolbirth_query",
    "load_ledger", "need_id_for", "rank_score", "ranked", "spec_hash",
    "toolbirth_is_write", "toolbirth_query", "validate_spec",
    "verify_chain", "VERIFICATIONS", "RUNNER_FAILURES",
    "active_version", "census_entries", "commitment_hash", "deploy",
    "evaluate_candidate", "list_public_views", "register_candidate",
    "rollback", "run_candidate", "seal_cases", "source_hash",
    "verify_commitment", "LANGUAGES", "SIGNAL_KINDS",
    "compose_graph", "detect_needs", "eval_gate", "generate_stub",
    "EFFECT_FIELDS", "FAKE_SERVICES", "FakeHarness",
    "effect_signature", "fake_provide", "normalize_effects",
    "provision_check", "validate_effects",
]
