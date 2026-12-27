"""Cross-stack economy bridge: one canonical identity +
receipt envelope across septorch / devon_agent / gang / guild.

Audit finding (2026-12-27): every stack minted its own identity
truth — septorch and devon_agent operator-attested link codes,
gang roster claim bindings, guild tenant links (the only stack
verifying ``registry:m_…`` proofs) — and every stack scoped
receipts differently (septorch ``player|action|op_id``, devon
hash-chained detail, guild ``op:member:fp``, gang journal with
no op scope at all).  The same person was four people, and a
receipt from one stack meant nothing — or worse, could be
replayed as another stack's — in the next.

This module is the shared floor, pure stdlib, layer 0:

* :func:`bridge_identity` — namespaced canonical key for a
  stack-local record.  A verified registry canonical (``m_…``)
  is the cross-stack join: the same ``m_`` in any stack yields
  the same ``bridge_key``.  Without it the key is stack-scoped
  and the basis is named honestly (``operator_attested`` /
  ``roster_claim`` / ``tenant_link`` / ``local_only``) — never
  silently upgraded, never name-matched, local ids hashed so
  envelopes carry no raw platform ids or names.
* :func:`bridge_receipt` — receipt envelope v1 binding stack,
  bridge identity, action, op scope (stack+identity+action+
  payload fingerprint), detail hash (never raw detail) and the
  stack's own chain head.  Unkeyed SHA-256: tamper-evidence,
  not authenticity — named in every envelope.
* :func:`verify_bridge_receipt` — refuses by name: tamper,
  cross-stack replay, identity mismatch, op-scope conflict
  (same op_id, different payload), legacy/unscoped envelopes.

Nothing here moves money or merges records.  Play NGN only in
septorch stays ``real_money=False`` at that organ; the bridge
never converts a play receipt into a real-money claim.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

__all__ = [
    "BRIDGE_STACKS",
    "BRIDGE_BASES",
    "canon_platform",
    "whatsapp_id_kind",
    "canon_surface_id",
    "registry_stamp_for_surface",
    "live_registry_canonical",
    "bridge_identity",
    "bridge_op_scope",
    "bridge_receipt",
    "verify_bridge_receipt",
]

BRIDGE_STACKS = frozenset(
    {"septorch", "devon_agent", "gang", "guild"})
BRIDGE_BASES = frozenset({
    "registry_m", "operator_attested", "roster_claim",
    "tenant_link", "local_only"})
_SCHEMA = "nomorals-cross-stack-bridge/1"
_M_RE = re.compile(r"^m_[A-Za-z0-9_-]{4,120}$")
_ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


#: One platform-spelling union for every stack.  The telegram
#: bot / userbot / MTProto adapters and the WhatsApp / Baileys
#: adapters see the SAME platform user ids, so every spelling
#: canons to one identity namespace — a person linked as
#: ``tg:42`` and ``telegram-bot:42`` is one surface, never two.
#: Unknown platforms pass through lowercased (never guessed).
_PLATFORM_ALIASES = {
    "tg": "telegram", "telegram": "telegram",
    "telegram_bot": "telegram", "telegram-bot": "telegram",
    "telegram_user": "telegram",
    "telegram-personal": "telegram",
    "telegram-userbot": "telegram", "mtproto": "telegram",
    "wa": "whatsapp", "whatsapp": "whatsapp",
    "baileys": "whatsapp",
}


def canon_platform(platform: Any) -> str:
    """Canonical platform spelling (the union above)."""
    plat = str(platform or "").strip().lower()
    return _PLATFORM_ALIASES.get(plat, plat)


#: WhatsApp id namespaces.  Only ``phone_jid`` carries a
#: phone number; a LID is an opaque id whose digits must
#: never enter the phone keyspace, and bare digits assert
#: nothing until an attested bridge mapping joins them.
_WA_PHONE_DOMAINS = ("s.whatsapp.net", "c.us")
_WA_NONPERSON_DOMAINS = ("g.us", "broadcast", "newsletter")


def whatsapp_id_kind(platform_id: Any) -> str:
    """Classify a WhatsApp surface id: ``phone_jid`` | ``lid``
    | ``group`` | ``bare`` | ``other``."""
    text = str(platform_id or "").strip()
    if "@" not in text:
        return "bare" if text.isdigit() else "other"
    _local, _, domain = text.partition("@")
    domain = domain.strip().lower()
    if domain in _WA_PHONE_DOMAINS:
        return "phone_jid"
    if domain == "lid":
        return "lid"
    if domain in _WA_NONPERSON_DOMAINS:
        return "group"
    return "other"


def canon_surface_id(platform: Any, platform_id: Any) -> str:
    """Canonical stored surface form.  WhatsApp: device
    suffix stripped, ``@c.us`` folded to
    ``@s.whatsapp.net``, domain lowered.  Bare digits stay
    bare and LIDs stay LIDs — rewriting either into a phone
    JID would assert a phone nobody authenticated."""
    plat = canon_platform(platform)
    text = str(platform_id or "").strip()
    if plat != "whatsapp" or "@" not in text:
        return text
    local, _, domain = text.partition("@")
    local = local.split(":", 1)[0]
    domain = domain.strip().lower()
    if domain == "c.us":
        domain = "s.whatsapp.net"
    return f"{local}@{domain}"


def _surface_candidates(platform: str, user_id: str) -> list:
    """Registered-surface spellings a host sender may be
    stored under.  Each candidate is still verified as an
    actually-registered surface row, so trying spellings
    mints nothing — but spellings never cross namespaces:
    a LID tries ONLY its LID form (its digits as a bare id
    or phone JID could stamp a stranger whose number
    equals the LID), a phone JID tries its JID + bare
    digits, bare digits try bare + phone JID, never a LID.
    Bare<->JID / bare<->LID / JID<->LID joins need the
    attested bridge door, not candidate guessing."""
    user = str(user_id or "").strip()
    if platform != "whatsapp" or not user:
        return [user] if user else []
    canon = canon_surface_id(platform, user)
    kind = whatsapp_id_kind(canon)
    # LID and phone-JID stay in-namespace.  A bare host
    # sender is the adapter asserting a phone number
    # (senderPn), so bare may try its phone-JID row —
    # named trust in the adapter, never LID digits: an
    # adapter must present LIDs as @lid, never stripped.
    if kind == "bare":
        return [canon, f"{canon}@s.whatsapp.net"]
    return [canon]


def registry_stamp_for_surface(registry: Any, platform: Any,
                               user_id: Any) -> dict[str, Any]:
    """Verified ``m_`` stamp for one host surface, or ``{}``.

    The stamp is minted ONLY from a registered surface row:
    ``proof_for`` + ``verify_canonical_proof`` on that exact
    surface (phone derivation never satisfies it — knowing a
    number is not owning a surface).  No registry, unknown
    surface, or a registry that errors -> no stamp, and the
    caller keeps its honest stack-scoped basis.  Two candidate
    spellings resolving to different canonicals is ambiguous:
    ``{"ambiguous": True}``, never a silent pick."""
    if registry is None:
        return {}
    plat = canon_platform(platform)
    found: dict[str, str] = {}
    for cand in _surface_candidates(plat, str(user_id or "")):
        try:
            proof = registry.proof_for(plat, cand)
            if not proof:
                continue
            verdict = registry.verify_canonical_proof(
                proof, [(plat, cand)])
        except Exception:
            return {}
        if verdict.get("ok") and verdict.get("canonical_id"):
            found[str(verdict["canonical_id"])] = cand
    if len(found) > 1:
        return {"ambiguous": True, "platform": plat}
    if not found:
        return {}
    canonical = next(iter(found))
    return {"registry_canonical": canonical,
            "registry_basis":
            "registry_surface_proof+legacy_operator_attested",
            "registry_surface_platform": plat}


def live_registry_canonical(registry: Any,
                            stamped: Any) -> str:
    """Current live ``m_`` for a stamped canonical, or ``""``.

    A stamp counts cross-stack only while a registry is bound
    AND the canonical is still live there (following a merge
    to its successor — same person).  Unbound, unknown, or a
    malformed stamp degrades to ``""``: the caller falls back
    to its stack-scoped basis, never string-trusts the stamp."""
    reg = str(stamped or "").strip()
    if registry is None or not _M_RE.match(reg):
        return ""
    try:
        live = registry.canonical_live(reg)
    except Exception:
        return ""
    live = str(live or "").strip()
    return live if _M_RE.match(live) else ""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True,
                      separators=(",", ":"), default=str)


def bridge_identity(stack: str, local_key: str, *,
                    registry_canonical: str = "",
                    basis: str = "local_only") -> dict[str, Any]:
    """Canonical bridge identity for one stack-local record.

    ``registry_canonical`` must already be verified by the
    caller (member_registry ``verify_canonical_proof``); a
    malformed ``m_`` claim refuses instead of laundering.
    Without it, identity is stack-scoped: the same local key in
    two stacks is two bridge identities until a verified
    registry join says otherwise."""
    stack = str(stack or "").strip().lower()
    if stack not in BRIDGE_STACKS:
        return {"ok": False, "reason": "bridge_stack_unknown"}
    local = str(local_key or "").strip()
    if not local or len(local) > 300 or any(
            ord(c) < 33 or ord(c) == 127 for c in local):
        return {"ok": False, "reason": "bridge_local_key_bad"}
    reg = str(registry_canonical or "").strip()
    if reg:
        if not _M_RE.match(reg):
            return {"ok": False,
                    "reason": "bridge_registry_canonical_bad"}
        return {"ok": True, "stack": stack,
                "bridge_key": "bridge:" + _sha(
                    f"registry|{reg}")[:32],
                "basis": "registry_m",
                "registry_canonical": reg,
                "cross_stack": True}
    basis = str(basis or "local_only").strip().lower()
    if basis not in BRIDGE_BASES or basis == "registry_m":
        return {"ok": False, "reason": "bridge_basis_bad"}
    return {"ok": True, "stack": stack,
            "bridge_key": "bridge:" + _sha(
                f"{stack}|{local}")[:32],
            "basis": basis, "registry_canonical": "",
            "cross_stack": False}


def bridge_op_scope(stack: str, bridge_key: str, action: str,
                    op_id: str, payload: Any = None) -> str:
    """Op scope binding stack+identity+action+op_id+payload.
    Same op_id with a different payload is a different scope —
    a conflict at verify time, never a replay."""
    return _sha(_canon({
        "stack": stack, "bridge_key": bridge_key,
        "action": action, "op_id": op_id,
        "payload_fp": _sha(_canon(payload))}))


def bridge_receipt(stack: str, local_key: str, action: str, *,
                   op_id: str = "", detail: Any = None,
                   prev_hash: str = "",
                   registry_canonical: str = "",
                   basis: str = "local_only",
                   at: Any = "") -> dict[str, Any]:
    """Mint a bridge receipt envelope for a stack-local effect.
    Detail is hashed, never carried raw."""
    ident = bridge_identity(
        stack, local_key,
        registry_canonical=registry_canonical, basis=basis)
    if not ident.get("ok"):
        return ident
    action = str(action or "").strip().lower()
    if not _ACTION_RE.match(action):
        return {"ok": False, "reason": "bridge_action_bad"}
    op_id = str(op_id or "")
    if op_id != op_id.strip() or any(
            ord(c) < 33 or ord(c) == 127 for c in op_id):
        return {"ok": False, "reason": "bridge_op_id_bad"}
    prev = str(prev_hash or "")
    if prev and prev not in ("genesis", "GENESIS") \
            and not _HEX64_RE.match(prev):
        return {"ok": False, "reason": "bridge_prev_bad"}
    body = {
        "schema": _SCHEMA, "stack": ident["stack"],
        "bridge_key": ident["bridge_key"],
        "basis": ident["basis"],
        "registry_canonical": ident["registry_canonical"],
        "cross_stack": ident["cross_stack"],
        "action": action, "op_id": op_id,
        "op_scope": bridge_op_scope(
            ident["stack"], ident["bridge_key"], action,
            op_id, detail) if op_id else "",
        "detail_hash": _sha(_canon(detail)),
        "prev_hash": prev, "at": str(at or ""),
        "authenticity": "unkeyed_sha256_tamper_evidence_only",
    }
    body["bridge_hash"] = _sha(_canon(body))
    return {"ok": True, **body}


def verify_bridge_receipt(envelope: Any, *,
                          expect_stack: str = "",
                          expect_bridge_key: str = "",
                          seen_scopes: Any = None
                          ) -> dict[str, Any]:
    """Verify an envelope.  ``seen_scopes`` maps op_id ->
    op_scope already recorded; a known op_id under a different
    scope is a conflict, the same scope is a duplicate."""
    if not isinstance(envelope, dict) \
            or envelope.get("schema") != _SCHEMA:
        return {"ok": False,
                "reason": "bridge_envelope_legacy_or_bad"}
    # Internal consistency before hash: the hash is unkeyed,
    # so a rehashed envelope must still cohere -- exact key
    # set, basis/cross_stack/registry agreement, bridge_key
    # derived from the claimed registry canonical, and
    # mint-shaped action/op/detail/prev fields.  Anything
    # else is inconsistent, never verified.
    _keys = {"schema", "stack", "bridge_key", "basis",
             "registry_canonical", "cross_stack", "action",
             "op_id", "op_scope", "detail_hash", "prev_hash",
             "at", "authenticity", "bridge_hash"}
    if set(envelope) - {"ok"} != _keys \
            or envelope.get("authenticity") != \
            "unkeyed_sha256_tamper_evidence_only" \
            or not _ACTION_RE.match(str(
                envelope.get("action") or "")) \
            or not _HEX64_RE.match(str(
                envelope.get("detail_hash") or "")) \
            or not re.fullmatch(r"bridge:[0-9a-f]{32}", str(
                envelope.get("bridge_key") or "")) \
            or not isinstance(envelope.get("at"), str) \
            or not isinstance(envelope.get("op_id"), str) \
            or any(ord(c) < 33 or ord(c) == 127 for c in
                   envelope.get("op_id", "")) \
            or (envelope.get("prev_hash") not in
                ("", "genesis", "GENESIS") and not
                _HEX64_RE.match(str(
                    envelope.get("prev_hash") or ""))):
        return {"ok": False, "reason": "bridge_inconsistent"}
    if envelope.get("basis") == "registry_m":
        _reg = str(envelope.get("registry_canonical") or "")
        if envelope.get("cross_stack") is not True \
                or not _M_RE.match(_reg) \
                or envelope.get("bridge_key") != "bridge:" + \
                _sha(f"registry|{_reg}")[:32]:
            return {"ok": False,
                    "reason": "bridge_inconsistent"}
    elif envelope.get("registry_canonical") != "" \
            or envelope.get("cross_stack") is not False:
        return {"ok": False, "reason": "bridge_inconsistent"}
    if envelope.get("op_id"):
        # Empty scope keeps its own named refusal below
        # (bridge_op_unscoped); garbage scope is inconsistent.
        if envelope.get("op_scope") != "" and \
                not _HEX64_RE.match(str(
                    envelope.get("op_scope") or "")):
            return {"ok": False,
                    "reason": "bridge_inconsistent"}
    elif envelope.get("op_scope") != "":
        return {"ok": False, "reason": "bridge_inconsistent"}
    body = {k: v for k, v in envelope.items()
            if k not in ("bridge_hash", "ok")}
    if envelope.get("bridge_hash") != _sha(_canon(body)):
        return {"ok": False, "reason": "bridge_tampered"}
    if envelope.get("stack") not in BRIDGE_STACKS:
        return {"ok": False, "reason": "bridge_stack_unknown"}
    if expect_stack and envelope["stack"] != expect_stack:
        return {"ok": False,
                "reason": "bridge_cross_stack_replay"}
    if expect_bridge_key and envelope.get(
            "bridge_key") != expect_bridge_key:
        return {"ok": False,
                "reason": "bridge_identity_mismatch"}
    if envelope.get("basis") == "registry_m" \
            and not _M_RE.match(str(
                envelope.get("registry_canonical") or "")):
        return {"ok": False,
                "reason": "bridge_registry_canonical_bad"}
    if envelope.get("basis") not in BRIDGE_BASES:
        return {"ok": False, "reason": "bridge_basis_bad"}
    op_id = str(envelope.get("op_id") or "")
    if op_id and not envelope.get("op_scope"):
        return {"ok": False, "reason": "bridge_op_unscoped"}
    if op_id and seen_scopes is not None:
        if not isinstance(seen_scopes, dict) or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in seen_scopes.items()):
            return {"ok": False,
                    "reason": "bridge_seen_scopes_bad"}
        seen = dict(seen_scopes)
        if op_id in seen:
            if seen[op_id] != envelope["op_scope"]:
                return {"ok": False,
                        "reason": "bridge_op_scope_conflict"}
            return {"ok": True, "duplicate": True,
                    "bridge_key": envelope["bridge_key"],
                    "stack": envelope["stack"]}
    return {"ok": True, "duplicate": False,
            "bridge_key": envelope["bridge_key"],
            "stack": envelope["stack"],
            "basis": envelope["basis"],
            "cross_stack": bool(envelope.get("cross_stack"))}
