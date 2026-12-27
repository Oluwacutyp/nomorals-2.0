"""Tool-birth runtime: Devon births the tool she does not have.

Slice 1 (Wave 251): need ledger with dedupe/ranking, the spec gate
(manifest + six graph dimensions, zero unknowns, tap-walk required)
and the tamper-evident provenance receipt chain, behind one parity
query for chat, brain, CLI and the HTTP endpoint. Later slices ride
existing organs for generation, sandbox proof, held-out eval,
registry/graph composition and deploy/rollback. Nothing here claims
a tool was born or live-proven; receipts say exactly what happened.
"""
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
from .spec import GRAPH_DIMENSIONS, spec_hash, validate_spec

__all__ = [
    "GET_READS", "GRAPH_DIMENSIONS", "LANES", "NEED_STATUSES",
    "STAGES", "TOOLBIRTH_QUERY_ACTIONS", "LedgerError",
    "append_receipt", "dedupe_key", "format_toolbirth_query",
    "load_ledger", "need_id_for", "rank_score", "ranked", "spec_hash",
    "toolbirth_is_write", "toolbirth_query", "validate_spec",
    "verify_chain",
]
