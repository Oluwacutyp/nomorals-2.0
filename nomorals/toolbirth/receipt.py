"""Tool-birth provenance receipts: a tamper-evident hash chain.

Every lifecycle stage emits a receipt -- need, spec, sandbox proof,
held-out eval, census, composition, deploy/rollback -- and no stage
is skipped silently. Each receipt hashes its predecessor, so editing
or deleting history breaks verification by name. "Where did this
tool come from, what proved it" always has an answer with receipts.
A failed stage records its true label; unverified is recorded as
unverified, never as verification.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

GENESIS = "0" * 64
STAGES = ("need_recorded", "need_deduped", "need_resolved",
          "need_detected", "spec_accepted", "generated",
          "sandbox_proof", "held_out_eval", "eval_gate",
          "census_registered", "graph_composed", "effects_checked",
          "deployed",
          "rolled_back", "birth_failed", "owner_override")


def _canonical(receipt: dict[str, Any]) -> str:
    body = {k: receipt[k] for k in
            ("seq", "stage", "subject", "tenant_id", "details",
             "prev_hash", "created_at")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"),
                      default=str)


def receipt_hash(receipt: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(receipt).encode()).hexdigest()


def append_receipt(chain: list[dict[str, Any]], *, stage: str,
                   subject: str, tenant_id: str,
                   details: dict[str, Any] | None = None) -> dict[str, Any]:
    receipt = {
        "seq": len(chain) + 1,
        "stage": stage,
        "subject": subject,
        "tenant_id": tenant_id,
        "details": dict(details or {}),
        "prev_hash": chain[-1]["hash"] if chain else GENESIS,
        "created_at": time.time(),
    }
    receipt["hash"] = receipt_hash(receipt)
    chain.append(receipt)
    return receipt


def verify_chain(chain: list[dict[str, Any]]) -> tuple[bool, str]:
    """Verify sequence, linkage and hashes; name the first break."""
    prev = GENESIS
    for index, receipt in enumerate(chain, 1):
        if not isinstance(receipt, dict):
            return False, f"receipt {index} is damaged"
        if receipt.get("seq") != index:
            return False, f"receipt {index} sequence is broken"
        if receipt.get("prev_hash") != prev:
            return False, f"receipt {index} chain link is broken"
        try:
            expected = receipt_hash(receipt)
        except (KeyError, TypeError, ValueError):
            return False, f"receipt {index} is damaged"
        if receipt.get("hash") != expected:
            return False, f"receipt {index} hash mismatch: tampered"
        prev = receipt["hash"]
    return True, "receipt chain verifies"


__all__ = ["GENESIS", "STAGES", "append_receipt", "receipt_hash",
           "verify_chain"]
