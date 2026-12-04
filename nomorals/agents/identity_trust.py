"""Signed agent identity + peer reputation (AgentStamp shape).

The trust layer on top of the A2A client: an identity can sign the
card it presents, and anyone holding the card can verify the
signature with the public key printed on it — no shared secret, no
central registry. Reputation is only ever observed counts from real
interactions (discovery, sends); a peer with no interactions has no
score, never a guessed one.

Identity is the public key, not the name: a name is a label anyone
can print, the key is what a signature binds to. Reputation is
therefore keyed by public key for signed peers, and by endpoint URL
for unsigned ones (an unsigned peer has no cryptographic identity to
key on — that is the honest fallback, not a claim about who they
are).

Private seeds never leave the box: only the public key and the
signature travel. The seed lives in the identities store, the same
local trust domain as the identities themselves.
"""

from __future__ import annotations

import json
import time
from typing import Any

from . import ed25519

__all__ = [
    "peer_key_for_card",
    "reputation_summary",
    "sign_card",
    "verify_signed_card",
]

_ALGORITHM = "ed25519"


def _canonical_json(obj: Any) -> bytes:
    """The one byte form a signature covers: sorted keys, no spaces."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _hex_to_bytes(value: Any, length: int) -> bytes | None:
    if not isinstance(value, str):
        return None
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        return None
    return raw if len(raw) == length else None


# ── signed cards ──────────────────────────────────────────────────────

def sign_card(store: Any, identity_id: str) -> dict[str, Any] | None:
    """Devon's signed identity card for one identity.

    The signature covers the claims (identity id, name, handle,
    purpose, issued time) in canonical JSON. Returns None when the
    identity does not exist or has no key — never raises.
    """
    try:
        ident = store.get(identity_id)
        if ident is None:
            return None
        public_key = store.ensure_key(identity_id)
        if not public_key:
            return None
        claims = {
            "identity_id": ident.id,
            "name": ident.name,
            "handle": ident.handle,
            "purpose": ident.purpose,
            "issued_at": int(time.time()),
        }
        signature = store.sign(identity_id, _canonical_json(claims))
        if not signature:
            return None
        return {
            "name": ident.name,
            "description": ident.purpose,
            "version": "1.0",
            "identity": {
                "algorithm": _ALGORITHM,
                "publicKey": public_key,
                "claims": claims,
                "signature": signature,
            },
        }
    except Exception:
        return None


def verify_signed_card(card: Any,
                       expected_public_key: str | None = None
                       ) -> tuple[bool, str]:
    """Verify a signed identity card.

    Returns (True, "") when the embedded signature is valid for the
    embedded public key over the embedded claims. An unsigned card
    is (False, "unsigned") — unverified, not an error. A card whose
    embedded key differs from the expected one is a key mismatch,
    which is the binding that stops one peer presenting another
    peer's name under its own key.
    """
    block = card.get("identity") if isinstance(card, dict) else None
    if not isinstance(block, dict):
        return False, "unsigned"
    if block.get("algorithm") != _ALGORITHM:
        return False, f"unsupported algorithm {block.get('algorithm')!r}"
    public_key = _hex_to_bytes(block.get("publicKey"), 32)
    if public_key is None:
        return False, "malformed identity: publicKey is not 32 bytes of hex"
    if (expected_public_key is not None
            and expected_public_key.lower() != block.get("publicKey", "").lower()):
        return False, "key mismatch: card is signed by a different key"
    signature = _hex_to_bytes(block.get("signature"), 64)
    if signature is None:
        return False, "malformed identity: signature is not 64 bytes of hex"
    claims = block.get("claims")
    if not isinstance(claims, dict):
        return False, "malformed identity: claims are not an object"
    try:
        message = _canonical_json(claims)
    except (TypeError, ValueError):
        return False, "malformed identity: claims are not JSON"
    if ed25519.verify(public_key, message, signature):
        return True, ""
    return False, "signature mismatch: claims do not match the signature"


def peer_key_for_card(card: Any) -> str:
    """The reputation key for a card: public key when signed, else
    the endpoint URL. An unsigned peer has no cryptographic identity,
    so the URL is the stable handle — never the name, which is a
    label anyone can print."""
    block = card.get("identity") if isinstance(card, dict) else None
    if isinstance(block, dict):
        public_key = block.get("publicKey")
        if isinstance(public_key, str) and len(public_key) == 64:
            try:
                bytes.fromhex(public_key)
                return public_key.lower()
            except ValueError:
                pass
    endpoint = ""
    if isinstance(card, dict):
        endpoint = str(card.get("endpoint_url") or card.get("endpoint") or "")
    if endpoint:
        return endpoint
    name = card.get("name") if isinstance(card, dict) else ""
    return str(name or "unknown")


# ── reputation ────────────────────────────────────────────────────────

def reputation_summary(record: dict[str, Any]) -> dict[str, Any]:
    """The read view over one peer's observed record.

    The score is successes / interactions, or None before the first
    interaction — never a prior, never a guess. Labels follow the
    counts only: unseen (0), new (<3), reliable (>=0.8), unreliable
    (<0.5), mixed (the rest).
    """
    interactions = int(record.get("interactions") or 0)
    successes = int(record.get("successes") or 0)
    if interactions <= 0:
        score = None
        label = "unseen"
    else:
        score = successes / interactions
        if interactions < 3:
            label = "new"
        elif score >= 0.8:
            label = "reliable"
        elif score < 0.5:
            label = "unreliable"
        else:
            label = "mixed"
    out = dict(record)
    out["score"] = score
    out["label"] = label
    return out
