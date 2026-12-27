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
import os
import re
import secrets
import threading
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
    "PHONE_PROVENANCES",
    "EXPLICIT_PHONE_PROVENANCES",
    "BRIDGE_ATTESTORS",
    "phone_provenance_tier",
    "normalize_explicit_phone_provenance",
    "LidMappingCoordinator",
]

BRIDGE_STACKS = frozenset(
    {"septorch", "devon_agent", "gang", "guild"})
#: Closed phone-provenance vocabulary, shared by every
#: identity store.  A phone key is only as trustworthy as
#: the channel it arrived on:
#:   whatsapp_jid               tier 2 platform-derived
#:   explicit_contact_share     tier 1 platform contact-share
#:   explicit_operator_asserted tier 1 operator/integrator
#:   explicit                   tier 0 LEGACY stored rows
#:                              only (pre-enum, channel
#:                              unknown — may have been
#:                              member-typed, so it never
#:                              absorbs/resolves until
#:                              re-attested contact-share/
#:                              operator); new writes never
#:                              mint it
#:   explicit_member_typed      tier 0 claim only: stored
#:                              for the claimant, never
#:                              absorbs / resolves / pre-claims
#:   ""                         tier 0 legacy unlabelled
PHONE_PROVENANCES = frozenset({
    "whatsapp_jid", "explicit_contact_share",
    "explicit_operator_asserted", "explicit",
    "explicit_member_typed", ""})
EXPLICIT_PHONE_PROVENANCES = frozenset({
    "explicit_contact_share",
    "explicit_operator_asserted",
    "explicit_member_typed"})
_PHONE_TIERS = {"whatsapp_jid": 2,
                "explicit_contact_share": 1,
                "explicit_operator_asserted": 1,
                "explicit": 0,
                "explicit_member_typed": 0, "": 0}
#: Who may attest a bare/JID/LID bridge mapping.  Closed
#: enum, never caller free text.
BRIDGE_ATTESTORS = frozenset({
    "baileys-lid-mapping", "adapter-pn", "operator",
    "owner-confirmed"})


def phone_provenance_tier(source: Any) -> int:
    """Trust tier of a stored provenance; unknown/forged
    labels tier 0 (never trusted)."""
    return _PHONE_TIERS.get(str(source or ""), 0)


def normalize_explicit_phone_provenance(
        value: Any) -> str:
    """Provenance for a NEW caller-supplied ``phone=``.

    ``""``/omitted and the legacy bare ``explicit`` both
    downgrade to ``explicit_member_typed``: a new claim
    that does not name its verified channel is a typed
    claim, whatever the caller hoped.  ``whatsapp_jid``
    can never be asserted through ``phone=`` (platform
    trust is derived from the surface itself, never
    string shape) and unknown labels refuse (``""`` =
    discard the phone, fail closed).  Provenance is an
    integrator assertion about the CHANNEL — it must
    never be parsed from member-supplied content."""
    text = str(value or "").strip()
    if text in ("", "explicit"):
        return "explicit_member_typed"
    if text in EXPLICIT_PHONE_PROVENANCES:
        return text
    return ""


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


# ── separated phone-HMAC salt ────────────────────────────────
# A salt persisted beside the HMACs it keys is a dictionary
# oracle if that one file/DB leaks (phone space is small).
# Resolution: env var > 0600 salt file beside (not inside)
# the store > legacy co-located value migrated into the
# salt file.  The store itself keeps only a fingerprint,
# checked on boot: salt-file loss / env disappearance with
# existing HMACs alarms by name instead of minting fresh
# silently.  Legacy salts differing from the primary are
# persisted verify-only in ``<salt_path>.legacy`` so
# dual-verify survives boots; callers strip the co-located
# copy ONLY when ``strip_legacy_ok``.

def salt_fingerprint(salt: str) -> str:
    return hashlib.sha256(
        f"phone-salt-fp:{salt}".encode()).hexdigest()[:16]


def _valid_salt(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{32,128}", value or ""))


def _read_salt_file(path: str) -> str:
    try:
        fd = os.open(path, os.O_RDONLY
                     | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return ""
    try:
        os.fchmod(fd, 0o600)
        raw = os.read(fd, 256)
    except OSError:
        return ""
    finally:
        os.close(fd)
    try:
        value = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return ""
    return value if _valid_salt(value) else ""


def _read_legacy_salts(path: str) -> list:
    try:
        fd = os.open(path, os.O_RDONLY
                     | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return []
    try:
        os.fchmod(fd, 0o600)
        raw = os.read(fd, 4096)
    except OSError:
        return []
    finally:
        os.close(fd)
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return []
    return [v.strip() for v in lines
            if _valid_salt(v.strip())]


def _write_salt_file(path: str, salt: str) -> tuple:
    """(ok, winner): race loser adopts the winner's salt."""
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                     0o600)
    except FileExistsError:
        winner = _read_salt_file(path)
        return (bool(winner), winner)
    except OSError:
        return (False, "")
    try:
        data = (salt + "\n").encode()
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    except OSError:
        return (False, "")
    finally:
        os.close(fd)
    try:
        dfd = os.open(parent or ".", os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return (True, salt)


def _persist_legacy_salts(path: str, salts: list) -> bool:
    """Verify-only secondaries in <salt>.legacy, 0600."""
    want = sorted(set(salts))
    if not want:
        return True
    have = _read_legacy_salts(path)
    if set(want) <= set(have):
        return True
    merged = sorted(set(have) | set(want))
    tmp = path + ".tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.fchmod(fd, 0o600)
            data = ("\n".join(merged) + "\n").encode()
            while data:
                data = data[os.write(fd, data):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        return set(want) <= set(_read_legacy_salts(path))
    except OSError:
        return False


def resolve_separated_salt(*, env_name: str, salt_path: str,
                           legacy_salt: str = "",
                           expected_fingerprint: str = ""
                           ) -> dict:
    """Resolve a phone-HMAC salt OUTSIDE its store.

    Returns {salt, source, legacy_salts, fingerprint,
    strip_legacy_ok, fingerprint_mismatch}.  ``legacy_salts``
    are verify-only secondaries (identity dual-verifies;
    registry lookups cannot, so that caller keeps a prior
    salt primary itself).  ``strip_legacy_ok`` is the ONLY
    licence to delete the co-located legacy copy: the value
    is migrated, equal to the primary, or persisted in the
    .legacy file.  An invalid env salt raises — silently
    falling back would lie about the separation.
    """
    legacy_raw = str(legacy_salt or "")
    legacy = legacy_raw if _valid_salt(legacy_raw) else ""
    legacy_path = salt_path + ".legacy"
    secondaries = _read_legacy_salts(legacy_path)
    env = (os.environ.get(env_name) or "").strip()
    filed = _read_salt_file(salt_path)
    if env:
        if not _valid_salt(env):
            raise ValueError(
                f"{env_name} must be 32-128 lowercase hex "
                "characters (generate: secrets.token_hex(32))")
        primary, source = env, "env"
    elif filed:
        primary, source = filed, "salt_file"
    elif legacy:
        ok, winner = _write_salt_file(salt_path, legacy)
        if ok and winner == legacy:
            primary, source = legacy, "salt_file_migrated"
        elif ok and winner:
            primary, source = winner, "salt_file"
        else:
            primary, source = legacy, "legacy_colocated"
    else:
        fresh = secrets.token_hex(32)
        ok, winner = _write_salt_file(salt_path, fresh)
        if ok:
            primary, source = winner, "salt_file"
        else:
            primary, source = fresh, "ephemeral_unpersisted"
    for cand in (legacy, filed):
        if cand and cand != primary \
                and cand not in secondaries:
            secondaries.append(cand)
    secondaries = [v for v in secondaries if v != primary]
    persisted = _persist_legacy_salts(
        legacy_path, secondaries)
    if not legacy_raw:
        strip_ok = True
    elif not legacy:
        strip_ok = False  # unknown format: preserve, named
    elif legacy == primary:
        strip_ok = source != "legacy_colocated"
    else:
        strip_ok = persisted and legacy in secondaries
    mismatch = bool(
        expected_fingerprint
        and expected_fingerprint
        != salt_fingerprint(primary)
        and expected_fingerprint not in {
            salt_fingerprint(v) for v in secondaries})
    return {"salt": primary, "source": source,
            "legacy_salts": secondaries,
            "fingerprint": salt_fingerprint(primary),
            "strip_legacy_ok": strip_ok,
            "fingerprint_mismatch": mismatch}


def purge_legacy_salt_files(salt_path: str,
                            primary: str) -> dict:
    """Operator purge of verify-only legacy salts.

    Deletes ``<salt_path>.legacy`` and, when the salt file
    itself holds a differing (legacy) salt while the caller
    primary comes from env, rewrites the salt file to the
    primary (0600, fsync) so a file-only replica adopts the
    current primary instead of re-adding the legacy salt as
    a secondary on next boot or minting fresh.  Caller must
    have proven no stored rep still needs a legacy salt;
    this helper only touches files, never a store.
    Returns counts/fingerprints only, never salt values.
    """
    if not _valid_salt(primary or ""):
        return {"ok": False, "error": "primary_salt_invalid"}
    legacy_path = salt_path + ".legacy"
    if os.path.islink(salt_path) or \
            os.path.islink(legacy_path):
        return {"ok": False, "error": "salt_path_symlink"}
    legacy = _read_legacy_salts(legacy_path)
    filed = _read_salt_file(salt_path)
    rewrote = False
    if os.path.lexists(salt_path) and filed != primary:
        tmp = salt_path + ".purge-tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT
                         | os.O_TRUNC
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                os.fchmod(fd, 0o600)
                data = (primary + "\n").encode()
                while data:
                    data = data[os.write(fd, data):]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, salt_path)
            rewrote = True
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return {"ok": False,
                    "error": "salt_file_rewrite_failed"}
        if _read_salt_file(salt_path) != primary:
            return {"ok": False,
                    "error": "salt_file_rewrite_unverified"}
    removed_legacy = 0
    if os.path.lexists(legacy_path):
        # A symlinked .legacy is never followed/deleted
        # through: unlink removes the link itself only.
        try:
            os.unlink(legacy_path)
            removed_legacy = len(legacy)
        except OSError:
            return {"ok": False,
                    "error": "legacy_salt_file_remove_failed",
                    "salt_file_rewritten": rewrote,
                    "partial": True}
    try:
        dfd = os.open(os.path.dirname(salt_path) or ".",
                      os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return {"ok": True,
            "legacy_salts_purged": removed_legacy,
            "purged_fps": sorted(
                salt_fingerprint(v) for v in legacy
                if v != primary),
            "salt_file_rewritten": rewrote}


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


class LidMappingCoordinator:
    """One adapter lid-mapping door over BOTH identity
    stores (PersonIdentityStore + MemberRegistry).

    The two bridge doors must never diverge silently: a
    mapping applied to one store and refused by the other
    leaves person_id and m_ telling different truths.
    So: preflight BOTH stores with ``dry_run`` first —
    either refusal applies NEITHER — then apply both.
    A race between preflight and apply can still split
    them; that returns ``diverged: True`` naming which
    side applied, and replaying the same attested
    mapping converges (already-joined side is a no-op,
    the other side merges).  Kinds only in results —
    LID/phone digits never echoed.

    ``register_missing`` is for the adapter that itself
    observed both surfaces (Baileys lid-mapping /
    senderPn): identity-only surfaces are fed first
    (registry first, so an opt-out stops before the
    IdentityStore mints), then the bridge runs.  It is
    refused for operator/owner attestors — they attest
    mappings between known surfaces, they do not mint.
    """

    _apply_lock = threading.Lock()

    def __init__(self, identity_store: Any = None,
                 registry: Any = None, *,
                 allow_single_store: bool = False) -> None:
        self.identity_store = identity_store
        self.registry = registry
        self.allow_single_store = allow_single_store

    def apply(self, first_id: Any, second_id: Any, *,
              attestor: str, signal: str = "",
              register_missing: bool = False,
              ) -> dict[str, Any]:
        with self._apply_lock:
            return self._apply_locked(
                first_id, second_id, attestor=attestor,
                signal=signal,
                register_missing=register_missing)

    def _apply_locked(self, first_id: Any,
                      second_id: Any, *,
                      attestor: str, signal: str = "",
                      register_missing: bool = False,
                      ) -> dict[str, Any]:
        attestor = str(attestor or "").strip()
        # Signal is persisted in audit trails: strip
        # phone/LID-shaped digit runs, never persist them.
        signal = re.sub(r"\+?\d[\d\s().-]{6,}\d",
                        "[digits redacted]",
                        str(signal or ""))[:200]
        if attestor not in BRIDGE_ATTESTORS:
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        if self.identity_store is None \
                and self.registry is None:
            return {"ok": False, "error": "no_store_bound"}
        if (self.identity_store is None
                or self.registry is None) \
                and not self.allow_single_store:
            # One-sided truth is divergence, not success.
            return {"ok": False,
                    "error": "unbound_store",
                    "bound": "registry"
                    if self.registry is not None
                    else "identity_store",
                    "diverged": True, "applied": []}
        sides = [canon_surface_id("whatsapp", str(x or ""))
                 for x in (first_id, second_id)]
        # Pin survivor order regardless of argument
        # order: phone_jid, then bare, then lid.
        _rank = {"phone_jid": 0, "bare": 1, "lid": 2}
        sides.sort(key=lambda s: _rank.get(
            whatsapp_id_kind(s), 3))
        if register_missing and attestor not in (
                "baileys-lid-mapping", "adapter-pn"):
            return {"ok": False, "error":
                    "register_missing_adapter_only"}

        def _preflight() -> dict[str, Any] | None:
            # Preflight both: a refusal anywhere applies
            # nowhere (no divergence by design).
            refusals = []
            for name, store in (
                    ("registry", self.registry),
                    ("identity_store",
                     self.identity_store)):
                if store is None:
                    continue
                try:
                    out = store.bridge_whatsapp_surfaces(
                        sides[0], sides[1],
                        attestor=attestor,
                        **({"reason": signal}
                           if name == "registry"
                           else {"signal": signal}),
                        dry_run=True)
                except Exception:  # noqa: BLE001
                    out = {"ok": False,
                           "error": "store_raised"}
                if not out.get("ok"):
                    refusals.append((name, out))
            if not refusals:
                return None
            # A non-unknown refusal anywhere blocks the
            # mint even when another store only lacks the
            # surface: minting first would leave rows
            # behind a quarantine/conflict/opt-out.
            for name, out in refusals:
                if out.get("error") != "unknown_surface":
                    return {"ok": False,
                            "error": "preflight_refused",
                            "refused_by": name,
                            "store_error":
                            out.get("error", ""),
                            "applied": [],
                            "diverged": False}
            name, out = refusals[0]
            return {"ok": False,
                    "error": "preflight_refused",
                    "refused_by": name,
                    "store_error": out.get("error", ""),
                    "applied": [],
                    "diverged": False}

        # Preflight BEFORE minting: register_missing used
        # to mint both sides first, so a quarantine /
        # conflict / opt-out refusal still left duplicate
        # phone-key rows behind.  Only an unknown-surface
        # refusal earns the mint, then preflight reruns.
        refused = _preflight()
        if refused is not None:
            if not register_missing or refused[
                    "store_error"] != "unknown_surface":
                return refused
            fed = self._register_missing(sides)
            if not fed.get("ok"):
                return fed
            refused = _preflight()
            if refused is not None:
                return refused
        applied: list[str] = []
        results: dict[str, Any] = {}
        for name, store in (
                ("registry", self.registry),
                ("identity_store", self.identity_store)):
            if store is None:
                continue
            try:
                out = store.bridge_whatsapp_surfaces(
                    sides[0], sides[1], attestor=attestor,
                    **({"reason": signal}
                       if name == "registry"
                       else {"signal": signal}))
            except Exception:  # noqa: BLE001
                out = {"ok": False,
                       "error": "store_raised"}
            results[name] = out
            if not out.get("ok"):
                # Preflight passed but apply refused (race
                # / store changed under us).  Name the
                # divergence; replay converges.
                return {"ok": False,
                        "error": "apply_refused",
                        "refused_by": name,
                        "store_error": out.get("error", ""),
                        "applied": applied,
                        "diverged": bool(applied),
                        "diverged_blocked": out.get(
                            "error") in (
                            "quarantined_split_review",
                            "bridge_opted_out",
                            "bridge_phone_conflict",
                            "bridge_owner_conflict"),
                        "replay_converges": out.get(
                            "error") not in (
                            "quarantined_split_review",
                            "bridge_opted_out",
                            "bridge_phone_conflict",
                            "bridge_owner_conflict")}
            applied.append(name)
        kinds = (results.get("registry")
                 or results.get("identity_store")
                 or {}).get("kinds", [])
        return {"ok": True, "applied": applied,
                "diverged": False,
                "merged": {k: bool(v.get("merged"))
                           for k, v in results.items()},
                "already_joined": {
                    k: bool(v.get("already_joined"))
                    for k, v in results.items()},
                "canonical_id": (results.get("registry")
                                 or {}).get(
                                     "canonical_id", ""),
                "person_id": (results.get("identity_store")
                              or {}).get("person_id", ""),
                "kinds": kinds,
                "basis": "bridge_attested",
                "attestor": attestor}

    def _register_missing(
            self, sides: list) -> dict[str, Any]:
        # Registry first: opt-out / refusal there stops
        # before IdentityStore mints a person.
        if self.registry is not None:
            for sid in sides:
                if whatsapp_id_kind(sid) not in (
                        "phone_jid", "lid", "bare"):
                    return {"ok": False, "error":
                            "surface_kind_refused:"
                            + whatsapp_id_kind(sid)}
                out = self.registry.observe_surface(
                    "whatsapp", sid,
                    phone_dedupe=False)
                if not (isinstance(out, dict)
                        and out.get("fed")):
                    return {"ok": False, "error":
                            "register_refused_registry",
                            "opted_out": bool(
                                isinstance(out, dict)
                                and out.get("opted_out"))}
        if self.identity_store is not None:
            for sid in sides:
                self.identity_store.register(
                    "whatsapp", sid,
                    phone_absorb=False)
        return {"ok": True}

    def apply_event(self, event: Any, *,
                    register_missing: bool = True,
                    ) -> dict[str, Any]:
        """Baileys-shaped lid-mapping event door.

        Closed key extraction (lid / lid_jid /
        remoteJidAlt for the LID side; pn / phone_jid /
        senderPn / sender_pn for the phone side); the
        attestor is fixed to the adapter that produced
        the event, never read from the payload.  This is
        an adapter-internal door — event dicts must come
        from the adapter, never from member content."""
        if not isinstance(event, dict):
            return {"ok": False, "error": "event_not_mapping"}
        lid = ""
        for key in ("lid", "lid_jid", "remoteJidAlt",
                    "lidJid"):
            if event.get(key):
                lid = str(event[key])
                break
        pn = ""
        for key in ("pn", "phone_jid", "senderPn",
                    "sender_pn", "pn_jid", "remoteJid"):
            if event.get(key):
                pn = str(event[key])
                break
        if not lid or not pn:
            return {"ok": False,
                    "error": "lid_mapping_fields_missing",
                    "has_lid": bool(lid),
                    "has_pn": bool(pn)}
        if whatsapp_id_kind(
                canon_surface_id("whatsapp", lid)) != "lid":
            return {"ok": False,
                    "error": "lid_side_not_lid"}
        if whatsapp_id_kind(
                canon_surface_id("whatsapp", pn)) \
                not in ("phone_jid", "bare"):
            return {"ok": False,
                    "error": "pn_side_not_phone"}
        return self.apply(
            lid, pn, attestor="baileys-lid-mapping",
            signal="adapter lid-mapping event",
            register_missing=register_missing)
