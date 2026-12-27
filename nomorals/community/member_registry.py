"""Community member registry — every member, not only speakers.

The bug this department exists to kill (owner report, wave 17):
moderation could not tell who was in a group.  A member only
registered when they texted, so the roster was speakers-only and
``/rminactive 25`` truthfully scanned that partial roster, found
nobody, and reported "nothing" — while silent members who had
never texted were invisible to it.  Groups were decoration.

Root-cause fix, in one standalone department:

* **Registration is automatic and universal.**  Join / service
  events register a member the moment they arrive; activity
  events (message, reaction, button tap) register-or-touch;
  and a periodic **roster reconcile** enumerates the platform's
  own participant list where one exists (userbot / MTProto
  ``iter_participants`` via ``admin_members_full``, WhatsApp
  bridge ``group_participants``), so silent never-texted members
  are registered by enumeration, not by speech.  Existing groups
  backfill from a roster fetch and/or the legacy speaker ledger.
* **Coverage is labelled, never implied.**  The Bot API has no
  member list and no last-seen.  On that surface coverage is
  ``incomplete`` with the limitation named, the unknown-member
  count is ``None`` labelled unknown (never ``0``), and an
  inactivity scan with no candidates says *unknown*, not
  "no inactive members".  Absence of evidence is reported as
  absence of evidence.
* **Activity truth, per member:** first seen, joined-at (when
  the platform / join event actually gives one), last *group*
  activity (message / reaction / join / button, with kind), and
  account last-seen **only** where the platform exposes it
  (MTProto ``was_online`` / status class).  Where it does not,
  the field is ``None`` with an explicit unknown reason — never
  ``0``, never epoch, never a guess dressed as a timestamp.
  A last-seen *class* (recently / last week / last month) can
  only rescue a member from an inactivity verdict, never convict.
* **Canonical identity across surfaces.**  One person seen as a
  Telegram id, a WhatsApp JID and a WhatsApp LID is one canonical
  member when a strong key links them (platform id, or phone —
  stored only as an HMAC, **never rendered** in group-facing
  text or candidate labels).  Display-name variants accumulate
  as aliases on the canonical record.  A name alone never
  auto-merges two accounts (names collide and usernames transfer);
  name-only matches surface as merge *candidates* for an explicit
  :meth:`MemberRegistry.merge_identities` call.
* **Durable store:** sqlite (WAL) under ``$NM_HOME/data/`` by
  default, path parameterised for tests and embedders.  Removal
  audit is an exactly-once ledger: a plan's confirm token is
  single-use and hashed at rest, each removal is claimed in the
  ledger *before* the injected remover runs, and re-executing a
  consumed plan replays the recorded outcome without calling the
  remover again.
* **``/rminactive`` core API** (:meth:`MemberRegistry.rminactive`):
  dry-run by default; reports coverage (known X of roster Y,
  unknown count or unknown-labelled), candidates with their
  evidence basis, members who cannot be judged and why, and the
  exempt (owner / admins / bots / self) unless explicitly
  included.  Execution requires the confirm token (or the
  declared button action carrying it), re-validates every
  candidate at act time, and audits each removal exactly once
  through the injected remover.

Isolation contract (``nomorals.community``): stdlib only, no
owner data, no memory/accounts/connectors imports.  Participants
are identified only by what arrives with platform events.  Phone
numbers, when a surface exposes them (WhatsApp JIDs), are hashed
on entry and never stored or rendered in clear.

Integrator wiring (the runtime owns these call sites; this module
deliberately edits none of them):

1. Construct once: ``MemberRegistry()`` (or ``data_dir=...``).
2. Every group message / reaction / button: ``observe_activity``.
3. Join/leave/service updates: ``observe_service_event`` (or
   ``observe_join`` / ``observe_leave`` directly).
4. Periodic upkeep (idle lane): for each claimed group where
   ``needs_reconcile(group, interval_s)``, build a
   :class:`PlatformRosterAdapter` over the group's adapter +
   chat ref and call ``reconcile_with_adapter``; backfill a
   newly claimed group the same way plus ``import_ledger`` with
   the legacy ``surface.members(key)`` dict.
5. ``/rminactive [days]``: call ``rminactive(group, days)``
   (dry-run), render with :func:`render_rminactive`, attach
   :func:`declared_actions`.  The confirm button payload
   ``rminactive confirm <token>`` routes to
   ``rminactive(group, days, confirm_token=token, remover=...)``
   where ``remover(group_key, member)`` performs the kick
   (ban+unban) through the existing admin seam.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol

from ..core.cross_stack_bridge import (
    canon_platform as _bridge_canon_platform,
    canon_surface_id as _canon_surface_id,
    normalize_explicit_phone_provenance
    as _normalize_phone_provenance,
    phone_provenance_tier as _phone_tier,
    purge_legacy_salt_files as _purge_salt_files,
    resolve_separated_salt as _resolve_salt,
    salt_fingerprint as _salt_fp,
    whatsapp_id_kind as _whatsapp_id_kind)
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

# -- external purge witness ------------------------------------
# Full-directory rollback (DB + salt file + sidecar restored
# together) erases every local tombstone copy.  The witness
# is a small closed record the operator keeps OUTSIDE the
# registry directory (another host / secret manager / paper):
# purged salt fingerprints + primary fingerprint + hash.
# Presented at boot via NM_MEMBER_REGISTRY_PURGE_WITNESS_PATH
# it re-arms the tombstone alarm even when local copies are
# gone.  It carries fingerprints only — never salts/digits.
# The hash binds fields against accidental/tamper-evident
# edits; it is NOT authentication (unkeyed): anyone who can
# write the witness path can forge a hash-valid record, so
# the path itself is operator trust config, like the salt
# env.  Fingerprints are 64-bit truncations.
_WITNESS_SCHEMA = "nomorals-purge-witness/1"
_WITNESS_SCHEMA_V2 = "nomorals-purge-witness/2"
_WITNESS_SCHEMA_V3 = "nomorals-purge-witness/3"
_WITNESS_SCHEMA_V4 = "nomorals-purge-witness/4"
_WITNESS_ENV = "NM_MEMBER_REGISTRY_PURGE_WITNESS_PATH"


def _store_id_ok(v) -> bool:
    return isinstance(v, str) and len(v) == 36 and \
        v.startswith("mrs_") and all(
            c in "0123456789abcdef" for c in v[4:])


def _fp_ok(v) -> bool:
    return isinstance(v, str) and len(v) == 16 and all(
        c in "0123456789abcdef" for c in v)


def _hash64_ok(v) -> bool:
    return isinstance(v, str) and len(v) == 64 and all(
        c in "0123456789abcdef" for c in v)


def _witness_version(schema) -> int:
    return {_WITNESS_SCHEMA: 1,
            _WITNESS_SCHEMA_V2: 2,
            _WITNESS_SCHEMA_V3: 3,
            _WITNESS_SCHEMA_V4: 4}.get(schema, 0)


def _witness_hash(purged_fps, primary_fp, at,
                  store_id="", schema=_WITNESS_SCHEMA,
                  checkpoint_hash="",
                  tail_hash="") -> str:
    body_dict = {"schema": schema,
                 "purged_fps": sorted(purged_fps),
                 "primary_fp": primary_fp or "", "at": at}
    if schema in (_WITNESS_SCHEMA_V2,
                  _WITNESS_SCHEMA_V3,
                  _WITNESS_SCHEMA_V4):
        # /2 binds the witness to ONE store: a witness
        # minted for store A presented to store B must
        # alarm as foreign, never merge its fps into B's
        # tombstone (cross-store laundering / false alarm).
        body_dict["store_id"] = store_id or ""
    if schema in (_WITNESS_SCHEMA_V3,
                  _WITNESS_SCHEMA_V4):
        # /3+ also binds the lineage checkpoint hash: the
        # cumulative compaction record + checkpoint head
        # entry live only in local meta, so without this
        # a full-directory rollback to a pre-compaction
        # DB (or a forged compaction record) was invisible
        # to the external witness.  '' = never compacted
        # at mint; absence is bound too.
        body_dict["lineage_checkpoint_hash"] = \
            checkpoint_hash or ""
    if schema == _WITNESS_SCHEMA_V4:
        # /4 also binds the FULL lineage chain hash
        # (checkpoint head + every tail entry, or the
        # whole pre-compaction chain): tail appends,
        # edits, truncation and rollback to an earlier
        # chain were invisible until compaction folded
        # them.  Hash only; store ids stay in the DB.
        body_dict["lineage_tail_hash"] = tail_hash or ""
    body = json.dumps(
        body_dict, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def _parse_witness(raw):
    """Strict witness parse; None when malformed.  Closed
    keys per schema, fp shapes/cap, primary never purged,
    hash binds every field (a tampered fps list refuses).
    /1 is legacy UNBOUND (store_id ''); /2 requires a
    well-formed store_id bound into the hash; /3 also
    binds lineage_checkpoint_hash ('' or 64-hex); /4
    also binds lineage_tail_hash (64-hex, required)."""
    def _no_dupes(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("duplicate key")
            obj[k] = v
        return obj
    try:
        rec = json.loads(
            raw, object_pairs_hook=_no_dupes)
    except (TypeError, ValueError):
        return None
    if not isinstance(rec, dict):
        return None
    schema = rec.get("schema")
    if schema == _WITNESS_SCHEMA:
        if set(rec) != {"schema", "purged_fps",
                        "primary_fp", "at",
                        "witness_hash"}:
            return None
        store_id = ""
        checkpoint_hash = ""
        tail_hash = ""
    elif schema in (_WITNESS_SCHEMA_V2,
                    _WITNESS_SCHEMA_V3,
                    _WITNESS_SCHEMA_V4):
        _keys = {"schema", "purged_fps",
                 "primary_fp", "at", "store_id",
                 "witness_hash"}
        if schema in (_WITNESS_SCHEMA_V3,
                      _WITNESS_SCHEMA_V4):
            _keys = _keys | {"lineage_checkpoint_hash"}
        if schema == _WITNESS_SCHEMA_V4:
            _keys = _keys | {"lineage_tail_hash"}
        if set(rec) != _keys:
            return None
        store_id = rec.get("store_id")
        if not _store_id_ok(store_id):
            return None
        checkpoint_hash = rec.get(
            "lineage_checkpoint_hash", "")
        if not isinstance(checkpoint_hash, str) or (
                checkpoint_hash and not _hash64_ok(
                    checkpoint_hash)):
            return None
        tail_hash = rec.get("lineage_tail_hash", "")
        if schema == _WITNESS_SCHEMA_V4 and not \
                _hash64_ok(tail_hash):
            return None
        if schema != _WITNESS_SCHEMA_V4:
            tail_hash = ""
    else:
        return None
    fps = rec.get("purged_fps")
    if not isinstance(fps, list) or not fps \
            or len(fps) > 64 \
            or not all(_fp_ok(v) for v in fps) \
            or len(set(fps)) != len(fps):
        return None
    primary = rec.get("primary_fp")
    if not isinstance(primary, str) or (
            primary and (not _fp_ok(primary)
                         or primary in fps)):
        return None
    at = rec.get("at")
    if isinstance(at, bool) or not isinstance(
            at, (int, float)) or at != at \
            or not 0 <= at <= 253402300799:
        return None
    if rec.get("witness_hash") != _witness_hash(
            fps, primary, at, store_id, schema,
            checkpoint_hash, tail_hash):
        return None
    return {"schema": schema,
            "purged_fps": sorted(fps),
            "primary_fp": primary, "at": at,
            "store_id": store_id,
            "lineage_checkpoint_hash": checkpoint_hash,
            "lineage_tail_hash": tail_hash,
            "witness_hash": rec["witness_hash"]}


def _read_witness_file(path):
    """(record_or_None, present_bool).  Bounded, nofollow,
    read-to-EOF loop (a short read must never misclassify
    a valid witness as malformed).  Absent only on
    ENOENT/ENOTDIR; unreadable/non-regular/symlink is
    present-malformed, never absent."""
    try:
        fd = os.open(path, os.O_RDONLY
                     | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return None, False
    except NotADirectoryError:
        return None, False
    except OSError:
        return None, True
    try:
        import stat as _stat
        if not _stat.S_ISREG(os.fstat(fd).st_mode):
            return None, True
        chunks = []
        total = 0
        while total <= 65536:
            chunk = os.read(fd, 65537 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        data = b"".join(chunks)
    except OSError:
        return None, True
    finally:
        os.close(fd)
    if len(data) > 65536:
        return None, True
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, True
    return _parse_witness(text), True


_LINEAGE_KINDS = {"mint", "fork", "repair", "adopt",
                  "origin_unknown", "checkpoint"}
_LINEAGE_CAP = 32
_LINEAGE_COMPACTION_SCHEMA = \
    "nomorals-store-lineage-compaction/1"


def _parse_lineage(raw):
    """Strict store lineage; None when malformed.  Each
    entry names its parent, so a cloned store that forks
    carries where it came from; duplicate ids (a cycle /
    rotate-back) refuse.  Lineage is naming evidence,
    not authentication: a DB writer can forge it, which
    is why fork/repair are attested doors."""
    if not isinstance(raw, str) \
            or len(raw.encode("utf-8", "ignore")) > 65536:
        return None
    def _no_dupes(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("duplicate key")
            obj[k] = v
        return obj
    try:
        rec = json.loads(raw, object_pairs_hook=_no_dupes)
    except (TypeError, ValueError):
        return None
    if not isinstance(rec, list) or not rec \
            or len(rec) > _LINEAGE_CAP:
        return None
    seen = set()
    prev = None
    prev_at = None
    for e in rec:
        if not isinstance(e, dict) or set(e) != {
                "store_id", "parent_store_id", "kind",
                "at", "by"}:
            return None
        if not _store_id_ok(e.get("store_id")) \
                or e["store_id"] in seen:
            return None
        parent = e.get("parent_store_id")
        if parent != "" and not _store_id_ok(parent):
            return None
        if prev is None and parent != "":
            # First entry has no parent in-chain; a
            # parent naming a later entry is a cycle
            # (A parent B, B parent A) in disguise.
            return None
        if prev is not None and parent != prev:
            return None
        if e.get("kind") not in _LINEAGE_KINDS:
            return None
        if e["kind"] in ("mint", "origin_unknown",
                         "checkpoint") \
                and parent != "":
            return None
        if e["kind"] == "checkpoint" and prev is not None:
            # A checkpoint is only ever the head: it folds
            # a prefix, it is not a mid-chain event.
            return None
        if e["kind"] == "checkpoint" and e.get("by") \
                not in ("operator", "owner-confirmed"):
            return None
        if e["kind"] == "fork" and parent == "":
            return None
        if e.get("by") == "system" and \
                e["kind"] != "mint":
            return None
        at = e.get("at")
        if isinstance(at, bool) or not isinstance(
                at, (int, float)) or at != at \
                or not 0 <= at <= 253402300799:
            return None
        if e.get("by") not in ("operator",
                               "owner-confirmed",
                               "system", ""):
            return None
        if prev_at is not None and at < prev_at:
            return None
        prev_at = at
        seen.add(e["store_id"])
        prev = e["store_id"]
    return rec


def _value_hash(v) -> str:
    return hashlib.sha256(
        str(v).encode("utf-8", "surrogatepass")
    ).hexdigest()


def _store_id_fp(store_id) -> str:
    return _value_hash(str(store_id or ""))[:16]


def _parse_lineage_compaction(raw):
    """Strict cumulative compaction record; None malformed.

    Compaction folds a lineage prefix into one checkpoint
    entry.  The folded ids leave the chain, so this record
    keeps their fingerprints (duplicate/cycle refusal must
    survive compaction) plus a hash of the exact folded
    prefix (evidence binding, not authentication: unkeyed,
    a DB writer can forge it — compaction is attested)."""
    def _no_dupes(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("duplicate key")
            obj[k] = v
        return obj
    try:
        rec = json.loads(
            raw, object_pairs_hook=_no_dupes)
    except (TypeError, ValueError):
        return None
    if not isinstance(rec, dict) or set(rec) != {
            "schema", "compactions", "total_folded",
            "compacted_id_fps", "last_prefix_hash",
            "last_through_fp", "origin_kind",
            "prev_record_hash", "at", "by"}:
        return None
    if rec.get("schema") != _LINEAGE_COMPACTION_SCHEMA:
        return None
    for k in ("compactions", "total_folded"):
        if isinstance(rec.get(k), bool) or not isinstance(
                rec.get(k), int) or rec[k] < 1:
            return None
    fps = rec.get("compacted_id_fps")
    if not isinstance(fps, list) or not fps \
            or len(fps) > 8192 \
            or not all(_fp_ok(v) for v in fps) \
            or fps != sorted(set(fps)):
        return None
    for k in ("last_prefix_hash",):
        v = rec.get(k)
        if not isinstance(v, str) or len(v) != 64 \
                or not all(c in "0123456789abcdef"
                           for c in v):
            return None
    if not _fp_ok(rec.get("last_through_fp")):
        return None
    at = rec.get("at")
    if isinstance(at, bool) or not isinstance(
            at, (int, float)) or at != at \
            or not 0 <= at <= 253402300799:
        return None
    if rec.get("by") not in ("operator",
                             "owner-confirmed"):
        return None
    if rec.get("origin_kind") not in _LINEAGE_KINDS:
        return None
    prev = rec.get("prev_record_hash")
    if not isinstance(prev, str) or (
            prev and (len(prev) != 64 or not all(
                c in "0123456789abcdef" for c in prev))):
        return None
    return rec


def _lineage_checkpoint_state(compaction, lineage,
                              compaction_malformed=False,
                              lineage_malformed=False):
    """(checkpoint_hash, consistent).  The hash binds the
    cumulative compaction record (folded id fps, prefix
    hash, origin, prev-record chain) plus the checkpoint
    head entry it folded into; tail appends (fork/repair
    after the checkpoint) do not move it.  Never-compacted
    is ('', True) — bound absence.  A compaction record
    without a checkpoint head, a checkpoint head without
    its record, or either side malformed is inconsistent:
    minting refuses and a bound witness alarms mismatch
    rather than the pair being silently re-anchored."""
    if compaction_malformed or lineage_malformed:
        return "", False
    head = lineage[0] if lineage else None
    if compaction is None:
        if head and head.get("kind") == "checkpoint":
            return "", False
        return "", True
    if not head or head.get("kind") != "checkpoint":
        return "", False
    # Cross-field consistency: a record/head pair that
    # does not describe the same fold is forged or
    # orphaned, never bound as truth.
    _fps = set(compaction.get("compacted_id_fps", []))
    if compaction.get("last_through_fp") != \
            _store_id_fp(head.get("store_id", "")) \
            or _store_id_fp(
                head.get("store_id", "")) not in _fps \
            or head.get("by") != compaction.get("by") \
            or float(head.get("at", 0)) > float(
                compaction.get("at", 0)) \
            or compaction.get("origin_kind") == \
            "checkpoint" \
            or len(_fps) > int(compaction.get(
                "total_folded", 0)) \
            or any(_store_id_fp(e.get("store_id", ""))
                   in _fps for e in lineage[1:]):
        return "", False
    _comp = dict(compaction)
    _comp["at"] = float(_comp["at"])
    _head = dict(head)
    _head["at"] = float(_head["at"])
    body = json.dumps({
        "schema": "nomorals-lineage-checkpoint-"
                  "binding/1",
        "compaction": _comp,
        "checkpoint": _head}, sort_keys=True,
        separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest(), True


def _lineage_tail_hash(lineage) -> str:
    """Hash of the FULL canonical lineage chain (every
    entry, numeric-canonical at).  '' when no valid
    chain: minting refuses rather than binding absence,
    because a store always carries a lineage whose tail
    names the current store_id.  Unkeyed tamper-evidence
    anchored outside the directory, not authentication."""
    if not lineage or not isinstance(lineage, list):
        return ""
    entries = []
    for e in lineage:
        if not isinstance(e, dict):
            return ""
        ent = dict(e)
        try:
            ent["at"] = float(ent["at"]) + 0.0
        except (KeyError, TypeError, ValueError):
            return ""
        entries.append(ent)
    body = json.dumps({
        "schema": "nomorals-lineage-tail-binding/1",
        "lineage": entries}, sort_keys=True,
        separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


_WITNESS_TEMP_RE = re.compile(
    r"^\.witness-([0-9a-f]{16})"
    r"(?:-([0-9a-f]{16}))?\.tmp$")


def _witness_temp_residue(parent, now, target_fp=""):
    """Name witness publish-temp residue in a directory.

    A crash between temp create and link/replace leaves a
    .witness-*.tmp behind.  Residue is NAMED, never auto-
    deleted: a young temp may be a live writer on this or
    a shared host, and deleting it would break the atomic
    publish it belongs to.  Bounded scan, lstat only (a
    symlinked residue is counted, never followed)."""
    out = {"count": 0, "stale_count": 0,
           "oldest_age_s": None, "scan_truncated": False,
           "owed": ""}
    try:
        names = os.listdir(str(parent))
    except OSError:
        out["owed"] = "witness_temp_residue_unscannable"
        return out
    if len(names) > 4096:
        out["scan_truncated"] = True
        names = names[:4096]
    ages = []
    legacy = 0
    for name in names:
        m = _WITNESS_TEMP_RE.match(name)
        if not m:
            continue
        if target_fp and m.group(2) is None:
            # Legacy unattributable residue: counted
            # separately, never scoped to this target.
            legacy += 1
            continue
        if target_fp and m.group(1) != target_fp:
            continue
        try:
            st = os.lstat(os.path.join(str(parent), name))
        except OSError:
            continue
        ages.append(max(0.0, now - st.st_mtime))
    out["count"] = len(ages)
    out["legacy_unattributed_count"] = legacy
    if ages:
        out["oldest_age_s"] = round(max(ages), 3)
        out["stale_count"] = sum(
            1 for a in ages if a > 3600)
        out["owed"] = (
            "witness_temp_residue_stale"
            if out["stale_count"] else
            "witness_temp_residue_recent")
    return out


def _malformed_witness_info(path):
    """(info_or_None, present).  Hash/size of a witness
    file that does NOT parse, bounded and nofollow; a
    parseable file returns info=None with present=True so
    the malformed-supersede door can refuse it by name
    (valid evidence goes through the bound supersede)."""
    rec, present = _read_witness_file(path)
    if not present or rec is not None:
        return None, present
    try:
        fd = os.open(path, os.O_RDONLY
                     | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None, True
    try:
        import stat as _stat
        st = os.fstat(fd)
        if not _stat.S_ISREG(st.st_mode):
            return {"error": "witness_not_regular_file",
                    "size": int(st.st_size)}, True
        if st.st_size > 1048576:
            return {"error": "witness_malformed_too_large",
                    "size": int(st.st_size)}, True
        h = hashlib.sha256()
        size = 0
        retained = bytearray()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            size += len(chunk)
            if len(retained) <= 65536:
                retained += chunk[:65537
                                   - len(retained)]
            if size > 1048576:
                return {"error":
                        "witness_malformed_too_large",
                        "size": size}, True
            h.update(chunk)
    except OSError:
        return None, True
    finally:
        os.close(fd)
    info = {"malformed_hash": h.hexdigest(),
            "size": size, "classification": "invalid",
            "salvaged_fps": [], "salvaged_store_fp": "",
            "salvaged_at": None,
            "salvaged_checkpoint_hash": "",
            "salvaged_checkpoint_invalid_hash": "",
            "salvaged_tail_hash": "",
            "salvaged_tail_invalid_hash": ""}
    # Lenient salvage for preview only: fps/store/at a
    # torn record still names, so supersede can refuse
    # destroying fps the new record does not carry.
    raw = bytes(retained) if size <= 65536 else b""
    if size == 0:
        info["classification"] = "empty"
    elif size > 65536:
        info["classification"] = "oversize"
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
            info["classification"] = "non_utf8"
        if text:
            def _dupes(pairs):
                obj = {}
                for k, v in pairs:
                    if k in obj:
                        raise ValueError("dup")
                    obj[k] = v
                return obj
            try:
                rec = json.loads(
                    text, object_pairs_hook=_dupes)
            except ValueError as exc:
                info["classification"] = (
                    "duplicate_keys"
                    if str(exc) == "dup"
                    else "truncated_or_invalid_json")
                rec = None
            if isinstance(rec, dict):
                fps = rec.get("purged_fps")
                if isinstance(fps, list):
                    info["salvaged_fps"] = sorted({
                        v for v in fps if _fp_ok(v)})
                if _store_id_ok(rec.get("store_id")):
                    info["salvaged_store_fp"] = \
                        _store_id_fp(rec["store_id"])
                at = rec.get("at")
                if isinstance(at, (int, float)) \
                        and not isinstance(at, bool):
                    info["salvaged_at"] = at
                if _hash64_ok(rec.get(
                        "lineage_checkpoint_hash")):
                    info["salvaged_checkpoint_hash"] = \
                        rec["lineage_checkpoint_hash"]
                elif rec.get(
                        "lineage_checkpoint_hash"):
                    info["salvaged_checkpoint_"
                         "invalid_hash"] = _value_hash(
                             json.dumps(
                                 rec["lineage_"
                                     "checkpoint_hash"],
                                 sort_keys=True,
                                 default=str))
                if _hash64_ok(rec.get(
                        "lineage_tail_hash")):
                    info["salvaged_tail_hash"] = \
                        rec["lineage_tail_hash"]
                elif rec.get("lineage_tail_hash"):
                    info["salvaged_tail_invalid_hash"] = \
                        _value_hash(json.dumps(
                            rec["lineage_tail_hash"],
                            sort_keys=True, default=str))
                schema = rec.get("schema")
                if schema not in (_WITNESS_SCHEMA,
                                  _WITNESS_SCHEMA_V2,
                                  _WITNESS_SCHEMA_V3,
                                  _WITNESS_SCHEMA_V4):
                    info["classification"] = \
                        "unknown_schema"
                elif set(rec) <= {
                        "schema", "purged_fps",
                        "primary_fp", "at", "store_id",
                        "lineage_checkpoint_hash",
                        "lineage_tail_hash",
                        "witness_hash"}:
                    info["classification"] = \
                        "hash_mismatch_or_invalid_shape"
    return info, True


__all__ = [
    "ACTIVITY_KINDS",
    "BotApiLimitedRosterAdapter",
    "CallableRosterAdapter",
    "MemberRegistry",
    "MemberRegistryRuntime",
    "PlatformRosterAdapter",
    "RegistryRuntimeConfig",
    "RosterAdapter",
    "RosterFetch",
    "DAILY_RECONCILE_INTERVAL_S",
    "declared_actions",
    "default_registry_path",
    "shared_member_registry",
    "is_phone_shaped",
    "redact_phone_shaped",
    "scrub_phone_text",
    "normalize_name",
    "normalize_phone",
    "strong_phone_digits",
    "phone_provenance_label",
    "PHONE_SOURCES",
    "render_rminactive",
]

#: Group-activity kinds that count as "the member was here".
ACTIVITY_KINDS = ("message", "reaction", "join", "button")

_ROLES = ("owner", "admin", "member")
_PRESENT = "present"
_DAY_S = 86400.0
_PLAN_TTL_S = 900.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS identities (
    canonical_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    is_bot INTEGER NOT NULL DEFAULT 0,
    account_deleted INTEGER NOT NULL DEFAULT 0,
    phone_hmac TEXT NOT NULL DEFAULT '',
    phone_source TEXT NOT NULL DEFAULT '',
    phone_salt_fp TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    first_seen_at REAL,
    merged_into TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS identity_surfaces (
    platform TEXT NOT NULL,
    surface_user_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    phone_hmac TEXT NOT NULL DEFAULT '',
    phone_source TEXT NOT NULL DEFAULT '',
    phone_salt_fp TEXT NOT NULL DEFAULT '',
    first_seen_at REAL,
    last_seen_at REAL,
    PRIMARY KEY (platform, surface_user_id));
CREATE INDEX IF NOT EXISTS idx_surfaces_canonical
    ON identity_surfaces(canonical_id);
CREATE INDEX IF NOT EXISTS idx_identities_phone
    ON identities(phone_hmac);
CREATE INDEX IF NOT EXISTS idx_surfaces_phone
    ON identity_surfaces(phone_hmac);
CREATE INDEX IF NOT EXISTS idx_identities_merged_into
    ON identities(merged_into);
CREATE TABLE IF NOT EXISTS memberships (
    group_key TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'present',
    role TEXT NOT NULL DEFAULT 'member',
    is_bot INTEGER NOT NULL DEFAULT 0,
    account_deleted INTEGER NOT NULL DEFAULT 0,
    first_seen_at REAL,
    joined_at REAL,
    joined_basis TEXT NOT NULL DEFAULT '',
    last_group_activity_at REAL,
    last_group_activity_kind TEXT NOT NULL DEFAULT '',
    activity_count INTEGER NOT NULL DEFAULT 0,
    account_last_seen_at REAL,
    account_last_seen_class TEXT NOT NULL DEFAULT '',
    account_last_seen_source TEXT NOT NULL DEFAULT '',
    registered_via TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    left_at REAL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (group_key, canonical_id));
CREATE INDEX IF NOT EXISTS idx_memberships_group
    ON memberships(group_key, status);
CREATE INDEX IF NOT EXISTS idx_memberships_canonical
    ON memberships(canonical_id, status);
CREATE TABLE IF NOT EXISTS groups (
    group_key TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    roster_total INTEGER,
    roster_source TEXT NOT NULL DEFAULT '',
    coverage TEXT NOT NULL DEFAULT 'incomplete',
    coverage_note TEXT NOT NULL DEFAULT '',
    last_reconcile_at REAL,
    last_reconcile_attempt_at REAL,
    last_reconcile_error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS removal_plans (
    plan_id TEXT PRIMARY KEY,
    group_key TEXT NOT NULL,
    days INTEGER NOT NULL,
    token_hash TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    flags_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    executed_at REAL,
    actor TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS removal_audit (
    plan_id TEXT NOT NULL,
    group_key TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '',
    at REAL NOT NULL,
    PRIMARY KEY (plan_id, canonical_id));
CREATE TABLE IF NOT EXISTS identity_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_key TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    observed_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_identity_history_member
    ON identity_history(group_key, canonical_id, observed_at);
CREATE TABLE IF NOT EXISTS surface_migration_conflicts (
    platform TEXT NOT NULL,
    surface_user_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    conflict_canonical_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL,
    resolved TEXT NOT NULL DEFAULT '',
    at REAL NOT NULL,
    PRIMARY KEY (platform, surface_user_id, canonical_id,
                 conflict_canonical_id, reason));
CREATE TABLE IF NOT EXISTS identity_dispositions (
    canonical_id TEXT PRIMARY KEY,
    disposition TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    keep_canonical_id TEXT NOT NULL DEFAULT '',
    attestor TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_dispositions_at
    ON identity_dispositions(at, canonical_id);
CREATE INDEX IF NOT EXISTS idx_dispositions_filter_at
    ON identity_dispositions(disposition, at, canonical_id);
CREATE TABLE IF NOT EXISTS phone_retirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_id TEXT NOT NULL,
    attestor TEXT NOT NULL,
    rows_cleared INTEGER NOT NULL,
    sources_json TEXT NOT NULL DEFAULT '{}',
    at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS identity_optouts (
    group_key TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'all',
    at REAL NOT NULL,
    PRIMARY KEY (group_key, canonical_id, scope));
CREATE INDEX IF NOT EXISTS idx_optouts_canonical
    ON identity_optouts(canonical_id);
CREATE INDEX IF NOT EXISTS idx_history_canonical
    ON identity_history(canonical_id);
CREATE INDEX IF NOT EXISTS idx_removal_audit_canonical
    ON removal_audit(canonical_id);
CREATE INDEX IF NOT EXISTS idx_conflicts_canonical
    ON surface_migration_conflicts(canonical_id, resolved);
CREATE INDEX IF NOT EXISTS idx_conflicts_conflict
    ON surface_migration_conflicts(
        conflict_canonical_id, resolved);
CREATE TABLE IF NOT EXISTS dormant_candidate_cache (
    to_fp TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    PRIMARY KEY (to_fp, canonical_id));
CREATE TABLE IF NOT EXISTS dormant_counter (
    to_fp TEXT PRIMARY KEY,
    total INTEGER NOT NULL DEFAULT 0,
    dirty INTEGER NOT NULL DEFAULT 1,
    rebuilt_at REAL);
-- Insert triggers unconditional: REPLACE of a phone row
-- with an empty-phone row fires no DELETE trigger
-- (recursive_triggers off) and would miss a narrowed
-- insert trigger, leaving a clean stale counter.
CREATE TRIGGER IF NOT EXISTS trg_dormant_dirty_id_ins
    AFTER INSERT ON identities BEGIN
    UPDATE dormant_counter SET dirty=1 WHERE dirty=0; END;
CREATE TRIGGER IF NOT EXISTS trg_dormant_dirty_id_upd
    AFTER UPDATE OF canonical_id, phone_hmac, phone_salt_fp
    ON identities
    WHEN (OLD.phone_hmac <> '' OR NEW.phone_hmac <> '')
      AND (OLD.canonical_id IS NOT NEW.canonical_id
      OR OLD.phone_hmac IS NOT NEW.phone_hmac
      OR OLD.phone_salt_fp IS NOT NEW.phone_salt_fp) BEGIN
    UPDATE dormant_counter SET dirty=1 WHERE dirty=0; END;
CREATE TRIGGER IF NOT EXISTS trg_dormant_dirty_id_del
    AFTER DELETE ON identities
    WHEN OLD.phone_hmac <> '' BEGIN
    UPDATE dormant_counter SET dirty=1 WHERE dirty=0; END;
CREATE TRIGGER IF NOT EXISTS trg_dormant_dirty_sf_ins
    AFTER INSERT ON identity_surfaces BEGIN
    UPDATE dormant_counter SET dirty=1 WHERE dirty=0; END;
CREATE TRIGGER IF NOT EXISTS trg_dormant_dirty_sf_upd
    AFTER UPDATE OF canonical_id, phone_hmac, phone_salt_fp
    ON identity_surfaces
    WHEN (OLD.phone_hmac <> '' OR NEW.phone_hmac <> '')
      AND (OLD.canonical_id IS NOT NEW.canonical_id
      OR OLD.phone_hmac IS NOT NEW.phone_hmac
      OR OLD.phone_salt_fp IS NOT NEW.phone_salt_fp) BEGIN
    UPDATE dormant_counter SET dirty=1 WHERE dirty=0; END;
CREATE TRIGGER IF NOT EXISTS trg_dormant_dirty_sf_del
    AFTER DELETE ON identity_surfaces
    WHEN OLD.phone_hmac <> '' BEGIN
    UPDATE dormant_counter SET dirty=1 WHERE dirty=0; END;
"""


def default_registry_path(data_dir: str | Path | None = None) -> Path:
    """``<data_dir>/member-registry.sqlite3``; default data dir is
    ``$NM_HOME/data`` (``NM_HOME`` read at call time, else
    ``~/.nomorals/data``) — the same home family as
    ``nomorals.core.paths``, resolved locally so this department
    stays import-isolated and standalone."""
    if data_dir is not None:
        base = Path(data_dir).expanduser()
    else:
        home = (os.environ.get("NM_HOME") or "").strip() \
            or "~/.nomorals"
        base = Path(home).expanduser() / "data"
    return base / "member-registry.sqlite3"


def normalize_phone(value: Any) -> str:
    """Digits-only phone (``+1 (555) 010-2030`` -> ``15550102030``;
    a WhatsApp JID ``15550102030@s.whatsapp.net`` likewise).
    ``''`` when nothing phone-like is present.  The result is only
    ever HMAC'd by this module — never stored or rendered."""
    raw = str(value or "").strip()
    if "@" in raw:
        raw = raw.split("@", 1)[0]
    digits = re.sub(r"\D", "", raw)
    return digits if 7 <= len(digits) <= 15 else ""


def strong_phone_digits(value: Any, *,
                        platform_jid: bool = False,
                        lookup: bool = False) -> str:
    """Digits usable as a phone STRONG KEY, or ``""``.

    A short/local number is not an identity: ``555-0102``,
    a 10-digit national number, or a trunk-0 form
    (``0803…``) collides across countries and area codes, so
    hashing it as a strong key would join strangers.  Policy:

    * WhatsApp phone JIDs are platform-authenticated and
      already full international — 10-15 digits accepted
      (shorter JIDs register as surfaces, no phone key;
      small-country loss named, never guessed).
    * Caller-supplied numbers are stored only when
      unambiguously international: explicit ``+``/``00``
      prefix, 10-15 digits, phone charset only (letters,
      extensions, ``++`` refuse).  Bare country-coded digits
      are accepted for LOOKUP against labelled owners only,
      never stored — bare 11-digit national forms collide
      with country-coded ones.
    * Everything else — short, national-length, trunk-0 —
      returns ``""``: never stored, never looked up, never
      joins two surfaces.  The surface registers as itself.
    """
    raw = str(value or "").strip()
    if "@" in raw:
        raw = raw.split("@", 1)[0]
    # Fold Unicode decimal digits to ASCII: the same number
    # typed in Arabic-Indic/fullwidth digits is the same
    # strong key, never a second HMAC identity.
    raw = "".join(
        str(unicodedata.decimal(ch)) if ch.isdecimal() else ch
        for ch in raw)
    if not re.fullmatch(r"\+?[0-9\s().-]+", raw):
        return ""
    digits = re.sub(r"[^0-9]", "", raw)
    if platform_jid:
        return digits if 10 <= len(digits) <= 15 \
            and not digits.startswith("0") else ""
    if raw.startswith("+"):
        return digits if 10 <= len(digits) <= 15 \
            and not digits.startswith("0") else ""
    if raw.startswith("00"):
        rest = digits[2:]
        return rest if 10 <= len(rest) <= 15 \
            and not rest.startswith("0") else ""
    if lookup:
        return digits if 11 <= len(digits) <= 15 \
            and not digits.startswith("0") else ""
    return ""


def normalize_name(value: Any) -> str:
    """Name-variant key: casefolded, accents folded, emoji /
    punctuation / extra space dropped (``Stephanie 🌸`` and
    ``stephanie`` share a key).  Used for aliases and merge
    *candidates* only — never as a sole auto-merge key."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\s]", " ", text.casefold(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _ts(value: Any) -> float | None:
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if out > 0 else None


#: The one daily-reconciliation interval (wave 56, R56-3).
#: Registry runtime, sync runtime and both sync engines all
#: default from this single source of truth — daily happens
#: by default, hourly only when an integrator configures it.
DAILY_RECONCILE_INTERVAL_S = 86400.0

_PHONE_CHARS_RE = re.compile(r"^\+?[\d\s().-]+$")
_PHONE_IN_TEXT_RE = re.compile(
    r"\+\d[\d\s().-]{5,}\d|\b\d{9,15}\b"
    r"|\b\d[\d\s().-]{7,}\d\b")


def is_phone_shaped(value: Any) -> bool:
    """True when a whole value reads as a phone number (or a
    phone JID) rather than a name: only phone punctuation,
    7-15 digits.  A member whose display name IS their number
    must never render it (wave 56, R56-10)."""
    text = str(value or "").strip()
    if not text:
        return False
    if "@" in text:
        local, _, domain = text.partition("@")
        if domain.endswith(("whatsapp.net", "lid")):
            text = local
        else:
            return False
    if not _PHONE_CHARS_RE.match(text):
        return False
    digits = re.sub(r"\D", "", text)
    return 7 <= len(digits) <= 15


def redact_phone_shaped(value: Any, fallback: str = "") -> str:
    """The value, or ``fallback`` when it is phone-shaped."""
    text = str(value or "").strip()
    return fallback if is_phone_shaped(text) else text


def scrub_phone_text(text: Any) -> str:
    """Belt-and-braces for rendered text: phone-shaped runs
    become a labelled placeholder.  Dates (8 digits) and
    ordinary amounts survive; a 9+ digit run does not."""
    def _sub(match: "re.Match[str]") -> str:
        digits = re.sub(r"\D", "", match.group(0))
        return "[phone hidden]" if 7 <= len(digits) <= 15 \
            else match.group(0)
    return _PHONE_IN_TEXT_RE.sub(_sub, str(text or ""))


def _label(name: str, username: str) -> str:
    """Group-facing label: display name, else @username, else a
    plain placeholder.  Never a phone, never a numeric id."""
    name = redact_phone_shaped(name)
    username = redact_phone_shaped(username)
    if name.strip():
        return name.strip()
    if username.strip():
        return "@" + username.strip().lstrip("@")
    return "a member"


@dataclass
class RosterFetch:
    """One roster enumeration attempt's honest result.

    ``available=False`` means the platform surface cannot enumerate
    (Bot API) or the fetch failed — ``rows`` is then meaningless
    and reconcile must not infer leaves.  ``roster_total`` is the
    platform's own member count when it exposes one, else None
    (unknown — never 0).  ``complete`` is True only when ``rows``
    is believed to be the whole roster (not truncated, not a
    known-members-only probe)."""

    available: bool
    rows: list[dict[str, Any]] = field(default_factory=list)
    source: str = ""
    complete: bool = False
    truncated: bool = False
    roster_total: int | None = None
    admin_ids: set[str] = field(default_factory=set)
    owner_ids: set[str] = field(default_factory=set)
    limitation: str = ""
    error: str = ""


class RosterAdapter(Protocol):
    """Periodic-reconcile adapter protocol.  Implementations wrap
    whatever enumeration a surface really offers and label the
    rest unknown; they never fabricate rows."""

    def fetch_roster(self, group_key: str) -> RosterFetch:
        ...


class CallableRosterAdapter:
    """Adapter over a plain callable ``fn(group_key) -> RosterFetch
    | dict | list[rows]`` — the seam tests and simple embedders use."""

    def __init__(self, fn: Callable[[str], Any], *,
                 source: str = "callable roster") -> None:
        self._fn = fn
        self._source = source

    def fetch_roster(self, group_key: str) -> RosterFetch:
        try:
            out = self._fn(group_key)
        except Exception as exc:  # noqa: BLE001 - labelled, not raised
            return RosterFetch(available=False, source=self._source,
                               error=f"roster fetch failed: {exc}",
                               limitation="roster unavailable")
        if isinstance(out, RosterFetch):
            return out
        if isinstance(out, dict):
            return RosterFetch(
                available=bool(out.get("available", out.get("ok", True))),
                rows=list(out.get("rows") or out.get("members") or []),
                source=str(out.get("source") or self._source),
                complete=bool(out.get("complete")),
                truncated=bool(out.get("truncated")),
                roster_total=out.get("roster_total",
                                     out.get("member_count")),
                admin_ids={str(x) for x in out.get("admin_ids") or []},
                owner_ids={str(x) for x in out.get("owner_ids") or []},
                limitation=str(out.get("limitation") or ""),
                error=str(out.get("error") or ""))
        if isinstance(out, (list, tuple)):
            return RosterFetch(available=True, rows=list(out),
                               source=self._source, complete=True,
                               roster_total=len(out))
        return RosterFetch(available=False, source=self._source,
                           error="roster callable returned no roster",
                           limitation="roster unavailable")


class BotApiLimitedRosterAdapter:
    """The honest Bot-API surface: no member list, no last-seen.

    ``fetch_roster`` reports unavailable with the limitation named,
    so coverage stays incomplete and scans say *unknown*.  An
    optional ``probe(user_id) -> row | None`` (getChatMember) can
    refresh *already-known* members via
    :meth:`MemberRegistry.probe_known` — probing can never discover
    a silent member, and the coverage label says exactly that."""

    LIMITATION = ("the Bot API has no member list and no "
                  "last-seen — silent members cannot be "
                  "enumerated on this surface; coverage covers "
                  "registered members only")

    def __init__(self, probe: Callable[[str], Any] | None = None
                 ) -> None:
        self.probe = probe

    def fetch_roster(self, group_key: str) -> RosterFetch:
        return RosterFetch(
            available=False, source="bot API (no member list)",
            complete=False, roster_total=None,
            limitation=self.LIMITATION,
            error="no member-list route on the Bot API surface")


class PlatformRosterAdapter:
    """Adapter over the runtime's existing platform adapters.

    Wraps, in order of truth: ``admin_members_full`` (userbot /
    MTProto participants — deleted flags + last-seen included),
    ``admin_members`` (capped list), ``group_participants``
    (WhatsApp bridge roster with roles).  ``admin_administrators``
    and ``admin_member_count`` garnish roles and the roster total
    when present.  ``chat`` is whatever chat-ref object the adapter
    verbs expect (the runtime's ``ChatRef``); this module never
    imports it.  When no enumeration verb answers, the result is
    unavailable with the Bot-API limitation named — never an
    empty roster dressed as truth."""

    def __init__(self, adapter: Any, chat: Any, *,
                 platform: str = "") -> None:
        self._adapter = adapter
        self._chat = chat
        self._platform = platform

    def fetch_roster(self, group_key: str) -> RosterFetch:
        adapter, chat = self._adapter, self._chat
        admin_ids: set[str] = set()
        owner_ids: set[str] = set()
        fn = getattr(adapter, "admin_administrators", None)
        if callable(fn):
            try:
                out = fn(chat)
            except Exception:  # noqa: BLE001 - garnish path
                out = None
            if isinstance(out, dict) and out.get("ok"):
                for row in out.get("administrators") or []:
                    if not isinstance(row, dict):
                        continue
                    uid = str(row.get("id") or row.get("user_id") or "")
                    if not uid:
                        continue
                    admin_ids.add(uid)
                    if str(row.get("status") or "").lower() in (
                            "creator", "owner"):
                        owner_ids.add(uid)
        total: int | None = None
        fn = getattr(adapter, "admin_member_count", None)
        if callable(fn):
            try:
                out = fn(chat)
            except Exception:  # noqa: BLE001 - garnish path
                out = None
            if isinstance(out, dict) and out.get("ok") \
                    and out.get("count") is not None:
                try:
                    total = int(out["count"])
                except (TypeError, ValueError):
                    total = None
        for verb, source, capped in (
                ("admin_members_full",
                 "the userbot's full member list (MTProto "
                 "participants)", False),
                ("admin_members", "the member list (capped)", True)):
            fn = getattr(adapter, verb, None)
            if not callable(fn):
                continue
            try:
                out = fn(chat) if not capped else fn(chat, limit=500)
            except Exception:  # noqa: BLE001 - degrade a path
                out = None
            if isinstance(out, dict) and out.get("ok"):
                rows = [r for r in out.get("members") or []
                        if isinstance(r, dict)]
                truncated = bool(out.get("truncated")) or (
                    capped and len(rows) >= 500)
                return RosterFetch(
                    available=True, rows=rows, source=source,
                    complete=not truncated, truncated=truncated,
                    roster_total=total if total is not None else (
                        len(rows) if not truncated else None),
                    admin_ids=admin_ids, owner_ids=owner_ids,
                    limitation=("member list truncated — members "
                                "past the cap are unknown"
                                if truncated else ""))
        fn = getattr(adapter, "group_participants", None)
        if callable(fn):
            try:
                parts = fn(chat)
            except Exception:  # noqa: BLE001 - degrade a path
                parts = None
            if parts:
                rows = []
                for entry in parts:
                    if not isinstance(entry, dict):
                        continue
                    jid = str(entry.get("jid") or entry.get("id")
                              or "")
                    if not jid:
                        continue
                    role = str(entry.get("role") or "").lower()
                    if role in ("admin", "superadmin"):
                        admin_ids.add(jid)
                    if role == "superadmin":
                        owner_ids.add(jid)
                    rows.append({
                        "user_id": jid,
                        "name": entry.get("name") or "",
                        "role": role,
                        "phone": entry.get("phone") or (
                            jid if jid.endswith(
                                "@s.whatsapp.net") else ""),
                    })
                if rows:
                    return RosterFetch(
                        available=True, rows=rows,
                        source="the bridge's group roster",
                        complete=True,
                        roster_total=total if total is not None
                        else len(rows),
                        admin_ids=admin_ids, owner_ids=owner_ids,
                        limitation=("WhatsApp exposes no account "
                                    "last-seen to this surface"))
        return RosterFetch(
            available=False,
            source="no member-list route on this surface",
            complete=False, roster_total=total,
            admin_ids=admin_ids, owner_ids=owner_ids,
            limitation=BotApiLimitedRosterAdapter.LIMITATION,
            error="no adapter here can enumerate the roster")


def _row_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise one platform row (MTProto / Bot API probe /
    WhatsApp bridge / legacy ledger shapes) to registry fields."""
    user = row.get("user") if isinstance(row.get("user"), Mapping) \
        else {}
    uid = str(row.get("user_id") or row.get("id") or row.get("jid")
              or user.get("id") or "")
    name = str(row.get("name") or row.get("display_name") or "")
    if not name and user:
        name = " ".join(filter(None, [
            str(user.get("first_name") or ""),
            str(user.get("last_name") or "")])).strip()
    if not name:
        name = " ".join(filter(None, [
            str(row.get("first_name") or ""),
            str(row.get("last_name") or "")])).strip()
    username = str(row.get("username") or user.get("username") or "")
    deleted = bool(row.get("deleted") or row.get("account_deleted"))
    if not deleted and name.strip().lower() == "deleted account" \
            and not username.strip() \
            and not str(row.get("last_name")
                        or user.get("last_name") or "").strip():
        deleted = True  # Bot API rendering of a deleted account
    role = str(row.get("role") or row.get("status") or "").lower()
    if role in ("creator", "owner", "superadmin"):
        role = "owner"
    elif role in ("administrator", "admin"):
        role = "admin"
    elif role in ("left", "kicked", "banned", "restricted"):
        pass  # membership status, handled by caller via status
    else:
        role = "member"
    return {
        "user_id": uid,
        "name": name,
        "username": username.lstrip("@"),
        "is_bot": bool(row.get("bot") or row.get("is_bot")
                       or user.get("is_bot")),
        "deleted": deleted,
        "role": role,
        "status": str(row.get("status") or "").lower(),
        "phone": row.get("phone") or "",
        # Provenance is NEVER read from a row/event
        # payload (member-influenced dicts could assert
        # contact-share): only the integrator code path
        # sets it via the explicit parameter doors.
        "phone_provenance": "",
        "was_online": _ts(row.get("was_online")
                          or row.get("account_last_seen_at")),
        "status_kind": str(row.get("status_kind")
                           or row.get("account_last_seen_class")
                           or "").lower(),
        "joined_at": _ts(row.get("joined_at") or row.get("joined_ts")
                         or row.get("join_date")),
        "last_activity_at": _ts(row.get("last_activity_at")
                                or row.get("last_seen")),
        "first_seen_at": _ts(row.get("first_seen_at")
                             or row.get("first_seen")),
    }


def _canon_platform(platform: Any) -> str:
    # The one spelling union lives in core/cross_stack_bridge
    # so gang/guild/septorch/devon/registry can never drift.
    return _bridge_canon_platform(platform) or "unknown"


def _canon_group_key(group_key: Any) -> str:
    """Canonical ``platform:chat_id[:thread]`` group key.

    Legacy stores keyed the same group under platform
    spellings (``wa:``/``baileys:``/``tg:``/
    ``telegram-bot:``...) and WhatsApp device-suffixed
    group JIDs, splitting memberships/opt-outs/history
    across spellings.  Canon: platform via the one
    spelling union; WhatsApp group local part keeps its
    ``@g.us`` namespace with any ``:device`` suffix
    stripped; other chat ids are opaque and preserved
    byte-exact (case/sign/thread included).  A key with
    no platform segment is returned stripped, never
    invented into a platform."""
    text = str(group_key or "").strip()
    if ":" not in text:
        return text
    platform, rest = text.split(":", 1)
    plat = _canon_platform(platform)
    rest = rest.strip()
    if plat == "whatsapp":
        low = rest.lower()
        for domain in ("@g.us", "@s.whatsapp.net", "@c.us",
                       "@lid"):
            if domain in low:
                head, _, tail = low.partition(domain)
                local = head.split(":", 1)[0].strip()
                canon_domain = ("@s.whatsapp.net"
                                if domain == "@c.us"
                                else domain)
                rest = f"{local}{canon_domain}{tail}"
                break
    return f"{plat}:{rest}"


#: Closed phone-provenance vocabulary.  A stored phone HMAC is
#: only as trustworthy as where the number came from, so every
#: phone key carries its source; '' on a present HMAC means a
#: legacy row written before provenance existed (labelled, never
#: silently upgraded to a trusted source).
PHONE_SOURCES = (
    "whatsapp_jid", "explicit_contact_share",
    "explicit_operator_asserted", "explicit",
    "explicit_member_typed", "")
_PHONE_SOURCE_LABELS = {
    "whatsapp_jid": "derived from WhatsApp phone JID",
    "explicit_contact_share":
        "explicit contact-share, integrator-asserted "
        "(ownership unverified, HMAC only)",
    "explicit_operator_asserted":
        "explicit operator-asserted (HMAC only)",
    "explicit": "legacy explicit, channel unknown, "
                "untrusted until re-attested (HMAC only)",
    "explicit_member_typed":
        "explicit member-typed claim, unverified "
        "(HMAC only)",
    "": "legacy_unlabelled",
}


def mask_surface_id(platform: Any, user_id: Any) -> str:
    """Surface id safe to render: WhatsApp phone JIDs and bare
    phone-shaped WhatsApp ids carry the number itself, so they
    render masked.  Other ids pass through."""
    text = str(user_id or "")
    if text.endswith(("@s.whatsapp.net", "@c.us")):
        return "[phone hidden]@s.whatsapp.net"
    if text.lower().endswith("@lid"):
        return "[lid hidden]@lid"
    if _canon_platform(platform) == "whatsapp" \
            and is_phone_shaped(text):
        return "[phone hidden]"
    return text


def phone_provenance_label(source: Any, *, present: bool) -> str:
    """Human label for a phone key's provenance.  Never returns
    digits or the HMAC itself."""
    if not present:
        return "none"
    return _PHONE_SOURCE_LABELS.get(str(source or ""),
                                    "legacy_unlabelled")


_SHARED_REGISTRY: Any = None
_SHARED_LOCK = threading.Lock()


def shared_member_registry() -> Any:
    """Env-configured process-wide registry, or None.

    Runtime wiring door: when ``NM_MEMBER_REGISTRY_DB``
    names a store path (or ``NM_BIND_MEMBER_REGISTRY=1``
    selects the default path), every stack binds THIS one
    instance at register/construction, so septorch /
    devon_agent / gang / guild stamp and verify against
    the same live registry.  Unconfigured returns None —
    stacks stay honestly unbound, never a surprise DB.
    A configured-but-unopenable store raises: wiring that
    silently degrades to unbound would lie."""
    global _SHARED_REGISTRY
    with _SHARED_LOCK:
        if _SHARED_REGISTRY is not None:
            return _SHARED_REGISTRY
        db = (os.environ.get("NM_MEMBER_REGISTRY_DB")
              or "").strip()
        if db:
            _SHARED_REGISTRY = MemberRegistry(path=db)
        elif (os.environ.get("NM_BIND_MEMBER_REGISTRY")
              or "").strip() == "1":
            _SHARED_REGISTRY = MemberRegistry()
        return _SHARED_REGISTRY


class _RegistryLock:
    """In-process RLock + cross-process advisory file lock.

    WAL + busy_timeout make concurrent *writes* safe, but
    registry doors are read-modify-write (merge, resolve,
    execute, migration): two processes on one store could
    interleave reads and lose each other's fold.  Every
    ``with self._lock`` therefore also holds an flock on
    ``<db>.lock`` for the outermost acquisition.
    Reentrant per thread; a second process waits up to
    ``timeout_s`` then raises ``TimeoutError`` by name
    rather than corrupting silently.  Platforms without
    ``fcntl`` degrade to in-process only (``cross_process``
    False, named — never claimed)."""

    def __init__(self, db_path: Path,
                 timeout_s: float = 10.0) -> None:
        self._rlock = threading.RLock()
        self._local = threading.local()
        self._timeout_s = timeout_s
        self.cross_process = False
        self._fh = None
        try:
            import fcntl  # noqa: F401
            self._fh = open(
                str(db_path) + ".lock", "a+")
            self.cross_process = True
        except (ImportError, OSError):
            self._fh = None

    def acquire(self) -> bool:
        self._rlock.acquire()
        depth = getattr(self._local, "depth", 0)
        if depth == 0 and self._fh is not None:
            import fcntl
            deadline = time.monotonic() + self._timeout_s
            while True:
                try:
                    fcntl.flock(self._fh.fileno(),
                                fcntl.LOCK_EX
                                | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        self._rlock.release()
                        raise TimeoutError(
                            "registry_cross_process_lock_"
                            "timeout") from None
                    time.sleep(0.01)
        self._local.depth = depth + 1
        return True

    def release(self) -> None:
        depth = getattr(self._local, "depth", 0)
        if depth <= 0:
            # Wrong-thread/extra release must not steal flock.
            raise RuntimeError(
                "registry lock released by non-holder")
        if depth == 1 and self._fh is not None:
            import fcntl
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        self._local.depth = depth - 1
        self._rlock.release()

    def __enter__(self) -> "_RegistryLock":
        self.acquire()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.release()


class MemberRegistry:
    """The member-registry department: registration, reconcile,
    identity, coverage, and the rminactive core.  Thread-safe
    and cross-process locked; one instance per process per
    store path."""

    def __init__(self, data_dir: str | Path | None = None, *,
                 path: str | Path | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self._path = (Path(path).expanduser()
                      if path is not None
                      else default_registry_path(data_dir)
                      ).resolve()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock or time.time
        self._lock = _RegistryLock(self._path)
        #: Plans this process is executing right now.  A plan left
        #: 'executing' by a dead process is resumable; a plan in
        #: this set is live and a concurrent confirm reports
        #: in-progress instead of a false empty replay.
        self._executing_plans: set[str] = set()
        self._executor_token = secrets.token_hex(8)
        #: Optional injected opt-out law (wave 56, R56-4c):
        #: ``checker(group_key, surface_user_id) -> bool`` —
        #: the runtime wires the group policy store here so a
        #: user's identity opt-out stops registry history too,
        #: not only the identity ledger's.
        self.identity_optout_checker: Any = None
        self._db = sqlite3.connect(str(self._path),
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            # Migration is a cross-process read-modify-write:
            # flock (above) + BEGIN IMMEDIATE so a second
            # opener waits instead of folding twice.
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(_SCHEMA)
            # Trigger integrity: CREATE IF NOT EXISTS will
            # not repair an altered/dropped/renamed-table
            # trigger, and a clean counter behind missing
            # triggers lies.  Verify name+table+body; any
            # mismatch drops/recreates all six and
            # invalidates the counter.
            _expected_trg = {
                "trg_dormant_dirty_id_ins": "identities",
                "trg_dormant_dirty_id_upd": "identities",
                "trg_dormant_dirty_id_del": "identities",
                "trg_dormant_dirty_sf_ins":
                    "identity_surfaces",
                "trg_dormant_dirty_sf_upd":
                    "identity_surfaces",
                "trg_dormant_dirty_sf_del":
                    "identity_surfaces"}
            _live_trg = {
                str(r[0]): (str(r[1]), str(r[2] or ""))
                for r in self._db.execute(
                    "SELECT name, tbl_name, sql FROM"
                    " sqlite_master WHERE type='trigger'"
                    " AND name LIKE 'trg_dormant_dirty_%'")}
            if set(_live_trg) != set(_expected_trg) or \
                    any(_live_trg[k][0] != v or
                        "dormant_counter" not in
                        _live_trg[k][1]
                        for k, v in
                        _expected_trg.items()):
                for _name in _expected_trg:
                    self._db.execute(
                        f"DROP TRIGGER IF EXISTS {_name}")
                self._db.executescript(_SCHEMA)
                self._db.execute(
                    "DELETE FROM dormant_counter")
                self._db.execute(
                    "DELETE FROM dormant_candidate_cache")
            # Additive migration: phone provenance columns on
            # stores created before they existed.  Existing
            # HMACs keep source '' = legacy_unlabelled.
            for _table in ("identities", "identity_surfaces"):
                _cols = {r[1] for r in self._db.execute(
                    f"PRAGMA table_info({_table})")}
                if "phone_source" not in _cols:
                    self._db.execute(
                        f"ALTER TABLE {_table} ADD COLUMN"
                        " phone_source TEXT NOT NULL DEFAULT ''")
                if "phone_salt_fp" not in _cols:
                    # Per-row salt-era tag: completion is
                    # provable only when every phone row is
                    # tagged target-fp; legacy/old-writer rows
                    # stay '' and block honestly.
                    self._db.execute(
                        f"ALTER TABLE {_table} ADD COLUMN"
                        " phone_salt_fp TEXT NOT NULL"
                        " DEFAULT ''")
            # Phone-HMAC salt SEPARATED from the DB: env
            # NM_MEMBER_REGISTRY_PHONE_SALT or the 0600
            # ``<db>.phone-salt`` file; meta keeps only a
            # fingerprint.  Legacy meta salt migrates to
            # the file and the row is deleted.  Registry
            # lookups are hash-equality queries, so a
            # differing env/file salt CANNOT dual-verify:
            # legacy stays primary (rotation needs a
            # re-attestation migration, named) rather than
            # silently orphaning every stored phone_hmac.
            row = self._db.execute(
                "SELECT value FROM meta WHERE key='phone_salt'"
            ).fetchone()
            _legacy = str(row["value"]) if row else ""
            _fp_row = self._db.execute(
                "SELECT value FROM meta"
                " WHERE key='phone_salt_fp'").fetchone()
            _expected_fp = (str(_fp_row["value"])
                            if _fp_row else "")
            # Purge tombstone PRE-RESOLVE probe: read-only,
            # before _resolve_salt persists/mints/fchmods
            # anything.  A purged salt reappearing (old
            # replica, restored backup/file/meta, reuse)
            # must alarm without the resolver first
            # resurrecting it into .legacy or the salt
            # file.  Tombstone also lives in a sidecar
            # beside the salt file so restoring only the
            # DB does not erase it; full-directory
            # rollback remains undetectable without an
            # external witness (named, not claimed).
            self._purge_tombstone = {}
            self._purge_tombstone_alarm = ""
            _salt_path = str(self._path) + ".phone-salt"
            _sidecar_path = _salt_path + ".purge-tombstone"
            self._tombstone_sidecar_path = _sidecar_path

            def _valid_salt(v):
                return isinstance(v, str) and \
                    32 <= len(v) <= 128 and all(
                        c in "0123456789abcdef"
                        for c in v)

            def _read_salt_ro(path):
                try:
                    fd = os.open(path, os.O_RDONLY
                                 | getattr(os, "O_NOFOLLOW",
                                           0))
                except OSError:
                    return ""
                try:
                    data = os.read(fd, 4096).decode(
                        "ascii", "ignore").strip()
                except OSError:
                    return ""
                finally:
                    os.close(fd)
                return data if _valid_salt(data) else ""

            def _read_legacy_ro(path):
                try:
                    fd = os.open(path, os.O_RDONLY
                                 | getattr(os, "O_NOFOLLOW",
                                           0))
                except OSError:
                    return []
                try:
                    data = os.read(fd, 65536).decode(
                        "ascii", "ignore")
                except OSError:
                    return []
                finally:
                    os.close(fd)
                return [v.strip() for v in
                        data.splitlines()
                        if _valid_salt(v.strip())]

            def _parse_tomb(raw):
                tomb = json.loads(raw)
                if not isinstance(tomb, dict):
                    raise ValueError("bad tombstone")
                fps = tomb.get("purged_fps")
                if not isinstance(fps, list) \
                        or len(fps) > 64 or not all(
                            isinstance(v, str)
                            and len(v) == 16 and all(
                                c in "0123456789abcdef"
                                for c in v) for v in fps):
                    raise ValueError("bad tombstone")
                primary = tomb.get("primary_fp") or ""
                if primary and (not isinstance(
                        primary, str)
                        or len(primary) != 16
                        or primary in fps):
                    # primary in purged_fps would silence
                    # the alarm for that salt: malformed.
                    raise ValueError("bad tombstone")
                return tomb

            _tomb_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='legacy_salt_purge'").fetchone()
            _sidecar_raw = ""
            try:
                with open(_sidecar_path,
                          encoding="utf-8") as _fh:
                    _sidecar_raw = _fh.read(65536)
            except OSError:
                _sidecar_raw = ""
            _tombs = []
            for _raw in ((_tomb_row[0] if _tomb_row
                          else ""), _sidecar_raw):
                if not _raw:
                    continue
                try:
                    _tombs.append(_parse_tomb(_raw))
                except (TypeError, ValueError):
                    self._purge_tombstone_alarm = \
                        "purge_tombstone_malformed"
            if _tombs:
                _merged = dict(_tombs[0])
                _merged["purged_fps"] = sorted({
                    v for t in _tombs
                    for v in t["purged_fps"]})
                for t in _tombs:
                    if t.get("primary_fp"):
                        _merged["primary_fp"] = \
                            t["primary_fp"]
                    _tf = t.get("witness_min_schema")
                    if isinstance(_tf, str) and \
                            _tf.strip().isdigit():
                        _tf = int(_tf)
                    if isinstance(_tf, int) and not \
                            isinstance(_tf, bool) and \
                            _tf > int(_merged.get(
                                "witness_min_schema",
                                0) or 0):
                        _merged["witness_min_schema"] = \
                            _tf
                    if _hash64_ok(t.get(
                            "witness_bound_"
                            "checkpoint_hash")):
                        _merged["witness_bound_"
                                "checkpoint_hash"] = t[
                                    "witness_bound_"
                                    "checkpoint_hash"]
                    if _hash64_ok(t.get(
                            "witness_bound_lineage_"
                            "tail_hash")):
                        _merged["witness_bound_lineage_"
                                "tail_hash"] = t[
                                    "witness_bound_lineage_"
                                    "tail_hash"]
                if len(_tombs) == 2 and {
                        tuple(sorted(t["purged_fps"]))
                        for t in _tombs}.__len__() > 1:
                    self._purge_tombstone_alarm = \
                        self._purge_tombstone_alarm or \
                        "purge_tombstone_mismatch"
                self._purge_tombstone = _merged
            elif _sidecar_raw or _tomb_row:
                self._purge_tombstone = {
                    "purged_fps": [], "_malformed": True}
            # Store identity for witness binding: minted
            # once, persisted in meta, survives ordinary
            # rollback with the DB it names.  A malformed
            # stored id is evidence, never silently
            # overwritten: store_id stays '' and any /2
            # witness then alarms store_mismatch.
            _sid_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_id'").fetchone()
            self._store_id = ""
            self._store_id_malformed = False
            _sid_minted = _sid_row is None
            if _sid_row is None:
                self._store_id = "mrs_" + \
                    secrets.token_hex(16)
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('registry_store_id', ?)"
                    " ON CONFLICT(key) DO NOTHING",
                    (self._store_id,))
                _sid_row = self._db.execute(
                    "SELECT value FROM meta WHERE"
                    " key='registry_store_id'").fetchone()
                # Another opener may have minted first
                # (flock should prevent it; adopt winner).
                if _sid_row and _store_id_ok(
                        str(_sid_row[0])):
                    self._store_id = str(_sid_row[0])
            elif _store_id_ok(str(_sid_row[0])):
                self._store_id = str(_sid_row[0])
            else:
                self._store_id_malformed = True
            # Clone lineage: a copied DB carries the same
            # store_id, so identity alone cannot tell a
            # clone from its origin.  Lineage names the
            # chain; fork_store_identity is the attested
            # door a clone uses to become its own store.
            _lin_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_lineage'").fetchone()
            self._store_lineage = []
            self._store_lineage_malformed = False
            self._store_lineage_owed = ""
            if _lin_row is not None:
                _lin = _parse_lineage(str(_lin_row[0]))
                if _lin is None:
                    self._store_lineage_malformed = True
                    self._store_lineage_owed = \
                        "store_lineage_malformed"
                else:
                    self._store_lineage = _lin
                    if self._store_id and \
                            _lin[-1]["store_id"] != \
                            self._store_id:
                        # Partial rollback / meta surgery:
                        # lineage tail names another store.
                        self._store_lineage_owed = \
                            "store_lineage_mismatch"
            elif self._store_id and _sid_minted:
                # Fresh mint: lineage starts here.
                self._store_lineage = [{
                    "store_id": self._store_id,
                    "parent_store_id": "",
                    "kind": "mint",
                    "at": self._now(), "by": "system"}]
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('registry_store_lineage', ?)"
                    " ON CONFLICT(key) DO NOTHING",
                    (json.dumps(self._store_lineage),))
            elif self._store_id:
                # Pre-lineage store: origin unknown, named
                # owed (not an alarm; fork/repair seeds it).
                self._store_lineage_owed = \
                    "store_lineage_origin_unknown"
            _comp_row = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            self._lineage_compaction = None
            self._lineage_compaction_malformed = False
            if _comp_row is not None:
                _comp = _parse_lineage_compaction(
                    str(_comp_row[0]))
                if _comp is None:
                    self._lineage_compaction_malformed = \
                        True
                    if not self._store_lineage_owed:
                        self._store_lineage_owed = \
                            "store_lineage_compaction_" \
                            "malformed"
                else:
                    self._lineage_compaction = _comp
            # Commit the mint now: an uncommitted id churns
            # across a crashed/failed boot.
            self._db.commit()
            # Witness schema floor: once this store has
            # emitted/seen a bound /2 witness, a /1 record
            # is a downgrade (strip store_id, recompute the
            # unkeyed hash) and must merge nothing.
            _floor_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='witness_min_schema'").fetchone()
            _tomb_floor = (self._purge_tombstone
                           or {}).get(
                               "witness_min_schema")
            def _floor_v(v):
                if isinstance(v, str) and \
                        v.strip().isdigit():
                    v = int(v)
                if isinstance(v, int) and not \
                        isinstance(v, bool) and v >= 1:
                    return min(v, 4), v > 4
                return 0, v not in (None, "", 0)
            _meta_floor, _meta_floor_bad = _floor_v(
                _floor_row[0] if _floor_row else None)
            _tomb_floor_v, _tomb_floor_bad = _floor_v(
                _tomb_floor)
            self._witness_floor_malformed = bool(
                _meta_floor_bad or _tomb_floor_bad)
            self._witness_floor = max(
                1, _meta_floor, _tomb_floor_v)
            _bound_row = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'witness_bound_checkpoint_hash'"
            ).fetchone()
            self._witness_bound_checkpoint_hash = ""
            for _cand in (
                    str(_bound_row[0])
                    if _bound_row else "",
                    str((self._purge_tombstone or {})
                        .get("witness_bound_"
                             "checkpoint_hash", ""))):
                if _hash64_ok(_cand):
                    self._witness_bound_checkpoint_hash \
                        = _cand
            _bound_tail_row = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'witness_bound_lineage_tail_hash'"
            ).fetchone()
            self._witness_bound_tail_hash = ""
            for _cand in (
                    str(_bound_tail_row[0])
                    if _bound_tail_row else "",
                    str((self._purge_tombstone or {})
                        .get("witness_bound_lineage_"
                             "tail_hash", ""))):
                if _hash64_ok(_cand):
                    self._witness_bound_tail_hash = _cand
            _remint_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='witness_remint_owed'").fetchone()
            self._witness_remint_owed_persisted = bool(
                _remint_row and str(_remint_row[0]))
            _owed_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='witness_refresh_owed'").fetchone()
            self._witness_refresh_owed_persisted = bool(
                _owed_row and str(_owed_row[0]))
            # External witness probe (pre-resolve, like the
            # tombstone): a witness kept outside this
            # directory survives full-directory rollback.
            # Its purged_fps merge into the alarm set; a
            # witness with NO local tombstone is rollback
            # evidence and alarms by name until the
            # operator imports it (restoring the local
            # tombstone) or removes the witness env.
            self._purge_witness = None
            self._purge_witness_alarm = ""
            self._purge_witness_owed = (
                "purge_witness_remint_owed"
                if getattr(
                    self,
                    "_witness_remint_owed_persisted",
                    False) else "")
            _witness_path = (os.environ.get(_WITNESS_ENV)
                             or "").strip()
            self._purge_witness_path = _witness_path
            if _witness_path:
                try:
                    _wparent = Path(_witness_path) \
                        .expanduser().parent.resolve()
                    _dbdir = Path(self._path).expanduser() \
                        .parent.resolve()
                    _w_external = not (
                        _wparent == _dbdir
                        or str(_wparent).startswith(
                            str(_dbdir) + os.sep))
                except (OSError, RuntimeError):
                    _w_external = False
                _wrec, _wpresent = _read_witness_file(
                    _witness_path)
                if _wpresent and not _w_external:
                    # Not external = dies in the rollback
                    # it exists to detect: alarm, merge
                    # nothing.
                    self._purge_witness = _wrec
                    self._purge_witness_alarm = \
                        "purge_witness_not_external"
                elif not _wpresent:
                    self._purge_witness_alarm = \
                        self._purge_witness_alarm or \
                        "purge_witness_missing"
                elif _wrec is None:
                    self._purge_witness_alarm = \
                        self._purge_witness_alarm or \
                        "purge_witness_malformed"
                elif _wrec["store_id"] and \
                        _wrec["store_id"] != \
                        self._store_id:
                    # Foreign-store witness: alarm by name,
                    # merge NOTHING.  Its fps belong to
                    # another store's purge history; merging
                    # them here would false-alarm this store
                    # and could launder the foreign record
                    # into this tombstone via ack/import.
                    self._purge_witness = _wrec
                    self._purge_witness_alarm = \
                        "purge_witness_store_mismatch"
                elif _witness_version(
                        _wrec["schema"]) < \
                        self._witness_floor or (
                        _witness_version(
                            _wrec["schema"]) < 4
                        and getattr(
                            self,
                            "_witness_bound_tail_hash",
                            "")
                        and getattr(
                            self,
                            "_witness_bound_tail_hash",
                            "") == _lineage_tail_hash(
                                self._store_lineage)):
                    # Downgrade: /1 after this store went
                    # bound, or /2 after it went checkpoint-
                    # bound.  Alarm, merge nothing (the
                    # unkeyed hash lets anyone strip
                    # store_id / checkpoint hash and
                    # recompute).
                    self._purge_witness = _wrec
                    self._purge_witness_alarm = \
                        "purge_witness_downgrade"
                else:
                    if _wrec["store_id"]:
                        self._witness_floor = max(
                            self._witness_floor,
                            _witness_version(
                                _wrec["schema"]))
                        self._db.execute(
                            "INSERT INTO meta(key, value)"
                            " VALUES('witness_min_schema',"
                            " ?) ON CONFLICT(key) DO"
                            " UPDATE SET value=excluded."
                            "value",
                            (str(self._witness_floor),))
                        self._db.commit()
                    self._purge_witness = _wrec
                    _cur_ckpt, _ckpt_ok = \
                        _lineage_checkpoint_state(
                            self._lineage_compaction,
                            self._store_lineage,
                            self._lineage_compaction_malformed,
                            self._store_lineage_malformed)
                    _wit_ckpt = _wrec.get(
                        "lineage_checkpoint_hash", "")
                    _cur_tail = _lineage_tail_hash(
                        self._store_lineage) \
                        if not getattr(
                            self,
                            "_store_lineage_malformed",
                            False) else ""
                    _wit_tail = _wrec.get(
                        "lineage_tail_hash", "")
                    if _wrec["schema"] == \
                            _WITNESS_SCHEMA_V4 and \
                            _wit_tail and \
                            _wit_tail == _cur_tail:
                        # Bound tail seen same-store:
                        # persist bound-ever like the
                        # checkpoint, so status/previews
                        # name the anchored chain even if
                        # the witness later goes missing.
                        self._witness_bound_tail_hash = \
                            _wit_tail
                        self._db.execute(
                            "INSERT INTO meta(key, value)"
                            " VALUES('witness_bound_"
                            "lineage_tail_hash', ?)"
                            " ON CONFLICT(key) DO UPDATE"
                            " SET value=excluded.value",
                            (_wit_tail,))
                        self._db.commit()
                    if _wrec["schema"] in (
                            _WITNESS_SCHEMA_V3,
                            _WITNESS_SCHEMA_V4) and \
                            _wit_ckpt and _ckpt_ok and \
                            _wit_ckpt == _cur_ckpt:
                        # Bound checkpoint seen same-store:
                        # persist bound-ever so a replayed
                        # pre-compaction '' witness alarms
                        # instead of reading stale.
                        self._witness_bound_checkpoint_hash \
                            = _wit_ckpt
                        self._db.execute(
                            "INSERT INTO meta(key, value)"
                            " VALUES('witness_bound_"
                            "checkpoint_hash', ?)"
                            " ON CONFLICT(key) DO UPDATE"
                            " SET value=excluded.value",
                            (_wit_ckpt,))
                        self._db.commit()
                    if _wrec["schema"] == \
                            _WITNESS_SCHEMA_V4 and \
                            _wit_tail != _cur_tail:
                        # External witness bound a lineage
                        # chain this DB no longer carries:
                        # tail append/edit/truncation or
                        # rollback to an earlier chain
                        # (pre-compaction included).  fps
                        # still merge; alarm blocks until
                        # the attested write door rebinds.
                        self._purge_witness_alarm = \
                            "purge_witness_lineage_" \
                            "tail_mismatch"
                    elif _wrec["schema"] in (
                            _WITNESS_SCHEMA_V3,
                            _WITNESS_SCHEMA_V4) and (
                            (_wit_ckpt and (
                                not _ckpt_ok
                                or _wit_ckpt
                                != _cur_ckpt))
                            or (not _wit_ckpt and
                                getattr(
                                    self,
                                    "_witness_bound_"
                                    "checkpoint_hash",
                                    ""))):
                        # External witness bound a lineage
                        # checkpoint this DB no longer
                        # carries: pre-compaction rollback
                        # or forged/orphaned compaction
                        # record.  fps still merge (same
                        # store purge evidence); the alarm
                        # blocks until the attested write
                        # door rebinds the witness.
                        self._purge_witness_alarm = \
                            "purge_witness_checkpoint_" \
                            "mismatch"
                    elif _wrec["schema"] == \
                            _WITNESS_SCHEMA_V3:
                        # Checkpoint-bound but tail-unbound:
                        # chain edits/rollback are local-
                        # only evidence until a /4 refresh.
                        # (Checkpoint stale is named in
                        # status fields alongside.)
                        self._purge_witness_owed = \
                            "purge_witness_lineage_" \
                            "tail_unbound"
                    elif _wrec["schema"] == \
                            _WITNESS_SCHEMA_V4 and \
                            not _wit_ckpt and _cur_ckpt:
                        # Compaction landed after this
                        # witness was minted (refresh
                        # failed/crashed, or witness rolled
                        # back to its pre-compaction copy):
                        # named owed, refresh rebinds.
                        self._purge_witness_owed = \
                            "purge_witness_checkpoint_" \
                            "stale"
                    elif _wrec["schema"] == \
                            _WITNESS_SCHEMA_V2:
                        # Store-bound but checkpoint-unbound:
                        # compaction evidence is local-only
                        # until a /3 refresh.
                        self._purge_witness_owed = \
                            "purge_witness_checkpoint_" \
                            "unbound"
                    if not _ckpt_ok and not \
                            self._purge_witness_alarm:
                        self._purge_witness_owed = \
                            "lineage_checkpoint_" \
                            "inconsistent"
                    if not _wrec["store_id"]:
                        # Legacy /1: unbound, still honoured
                        # (refusing it would drop rollback
                        # evidence); re-mint /2 owed, named
                        # in status — not a blocking alarm
                        # when everything else is consistent.
                        self._purge_witness_owed = \
                            "purge_witness_unbound_legacy"
                    _local_fps = set(
                        self._purge_tombstone.get(
                            "purged_fps", []) or [])
                    if not _local_fps or not set(
                            _wrec["purged_fps"]) \
                            <= _local_fps:
                        if not self._purge_witness_alarm:
                            self._purge_witness_alarm = \
                                "purge_witness_" \
                                "tombstone_missing"
                    _merged_fps = sorted(
                        _local_fps
                        | set(_wrec["purged_fps"]))
                    if _merged_fps:
                        _tomb = dict(
                            self._purge_tombstone)
                        _tomb["purged_fps"] = _merged_fps
                        if not _tomb.get("primary_fp") \
                                and _wrec["primary_fp"]:
                            _tomb["primary_fp"] = \
                                _wrec["primary_fp"]
                        self._purge_tombstone = _tomb
                _wit_same = self._purge_witness and \
                    self._purge_witness.get(
                        "store_id") == self._store_id
                _boot_ckpt, _boot_ckpt_ok = \
                    _lineage_checkpoint_state(
                        getattr(self,
                                "_lineage_compaction",
                                None),
                        getattr(self, "_store_lineage",
                                []) or [],
                        getattr(self,
                                "_lineage_compaction_"
                                "malformed", False),
                        getattr(self,
                                "_store_lineage_"
                                "malformed", False))
                if _wit_same and not \
                        self._purge_witness_owed and (
                        _boot_ckpt_ok and (
                            self._purge_witness.get(
                                "schema") !=
                            _WITNESS_SCHEMA_V4
                            or self._purge_witness.get(
                                "lineage_checkpoint_"
                                "hash", "") != _boot_ckpt
                            or self._purge_witness.get(
                                "lineage_tail_hash",
                                "") != _lineage_tail_hash(
                                    getattr(
                                        self,
                                        "_store_lineage",
                                        []) or []))
                        or self._witness_refresh_owed_persisted
                        or set(self._purge_witness.get(
                            "purged_fps", [])) != set(
                                self._purge_tombstone.get(
                                    "purged_fps", [])
                                or [])
                        or self._purge_witness.get(
                            "primary_fp") !=
                        self._purge_tombstone.get(
                            "primary_fp")):
                    # Witness lags tombstone (rotation /
                    # purge since mint, or persisted owed
                    # from a crash window): refresh owed.
                    self._purge_witness_owed = \
                        "purge_witness_primary_stale"
                if self._purge_witness_alarm and \
                        self._purge_witness_alarm not in (
                            "purge_witness_store_"
                            "mismatch",
                            "purge_witness_downgrade") \
                        and not \
                        self._purge_tombstone_alarm:
                    # Foreign/downgrade witness is
                    # quarantined evidence: named alarm,
                    # but it must not block this store's
                    # resolver/phone writes (wrong-env DoS)
                    # or pick its salt era.
                    self._purge_tombstone_alarm = \
                        self._purge_witness_alarm
            _boot_ckpt2, _boot_ok2 = \
                _lineage_checkpoint_state(
                    self._lineage_compaction,
                    self._store_lineage,
                    self._lineage_compaction_malformed,
                    self._store_lineage_malformed)
            if not _boot_ok2 and not \
                    self._purge_witness_alarm and not \
                    self._purge_witness_owed:
                self._purge_witness_owed = \
                    "lineage_checkpoint_inconsistent"
            _purged_fps = set(self._purge_tombstone.get(
                "purged_fps", []))
            _env_salt = (os.environ.get(
                "NM_MEMBER_REGISTRY_PHONE_SALT")
                or "").strip()
            _prev_probe = (os.environ.get(
                "NM_MEMBER_REGISTRY_PHONE_SALT_PREV")
                or "").strip()
            _filed_salt = _read_salt_ro(_salt_path)
            _legacy_file_salts = _read_legacy_ro(
                _salt_path + ".legacy")
            _probed = [v for v in (
                [_env_salt, _prev_probe, _filed_salt,
                 _legacy] + _legacy_file_salts)
                if _valid_salt(v)]
            if _purged_fps:
                _reintroduced = sorted({
                    _salt_fp(v) for v in _probed}
                    & _purged_fps)
                _row_fps = {str(r[0]) for r in
                            self._db.execute(
                    "SELECT DISTINCT phone_salt_fp FROM"
                    " identities WHERE phone_hmac<>''"
                    " UNION SELECT DISTINCT phone_salt_fp"
                    " FROM identity_surfaces WHERE"
                    " phone_hmac<>''")}
                if _expected_fp:
                    _row_fps.add(_expected_fp)
                if _reintroduced:
                    self._purge_tombstone[
                        "_reintroduced_fps"] = \
                        _reintroduced
                    if self._purge_tombstone_alarm in (
                            "", "purge_witness_tombstone_"
                            "missing"):
                        self._purge_tombstone_alarm = \
                            "purged_salt_reintroduced"
                    self._purge_witness_alarm = \
                        self._purge_witness_alarm or \
                        "purged_salt_reintroduced"
                elif _row_fps & _purged_fps and not \
                        self._purge_tombstone_alarm:
                    # Old-code residue: purged-era rows
                    # written while tombstone ignored.
                    self._purge_tombstone_alarm = \
                        "purged_salt_rows_present"
                    self._purge_tombstone[
                        "_reintroduced_fps"] = sorted(
                            _row_fps & _purged_fps)
            if self._purge_tombstone_alarm:
                # Skip resolver side-effects entirely:
                # no mint, no .legacy persist, no salt
                # file write, no meta deletion later
                # (strip_legacy_ok False).
                _tomb_primary = str(
                    self._purge_tombstone.get(
                        "primary_fp") or "")
                _clean = [v for v in _probed
                          if _salt_fp(v)
                          not in _purged_fps]
                _primary = next(
                    (v for v in _clean
                     if _salt_fp(v) == _tomb_primary),
                    _clean[0] if _clean else
                    secrets.token_hex(32))
                _resolved = {
                    "salt": _primary,
                    "source": "purge_tombstone_blocked",
                    "legacy_salts": [
                        v for v in dict.fromkeys(_clean)
                        if v != _primary],
                    "fingerprint": _salt_fp(_primary),
                    "strip_legacy_ok": False,
                    "fingerprint_mismatch": False}
            else:
                try:
                    _resolved = _resolve_salt(
                        env_name=
                        "NM_MEMBER_REGISTRY_PHONE_SALT",
                        salt_path=_salt_path,
                        legacy_salt=_legacy,
                        expected_fingerprint=_expected_fp)
                except Exception:
                    self._db.close()
                    raise
            self._salt_file_path = \
                str(self._path) + ".phone-salt"
            self._resolved_salt_source = _resolved["source"]
            _priors = ([_legacy] if _legacy
                        and _salt_fp(_legacy)
                        not in _purged_fps else []) + [
                v for v in _resolved["legacy_salts"]
                if v != _legacy
                and _salt_fp(v) not in _purged_fps]
            # Env-only rotation chain: the outgoing env salt
            # is presented once as *_PREV while the new env
            # salt is the target — otherwise replacing the
            # env value destroys the only copy of the salt
            # the stored reps are keyed by.  Never persisted.
            _prev_env = (os.environ.get(
                "NM_MEMBER_REGISTRY_PHONE_SALT_PREV")
                or "").strip()
            if _prev_env:
                if not (32 <= len(_prev_env) <= 128
                        and all(c in "0123456789abcdef"
                                for c in _prev_env)):
                    self._db.close()
                    raise ValueError(
                        "NM_MEMBER_REGISTRY_PHONE_SALT_PREV"
                        " must be 32-128 lowercase hex")
                if _prev_env not in _priors and \
                        _salt_fp(_prev_env) \
                        not in _purged_fps:
                    _priors.append(_prev_env)
            # The stored reps' salt is the one meta's
            # fingerprint names — after a completed rotation
            # that is the NEW salt, and older secondaries in
            # the .legacy file must not reclaim primary on
            # the next rotation.
            _priors.sort(key=lambda v: (
                _salt_fp(v) != _expected_fp))
            _prior = next(
                (v for v in _priors
                 if v != _resolved["salt"]), "")
            _has_hmacs = bool(self._db.execute(
                "SELECT 1 FROM identities"
                " WHERE phone_hmac<>'' LIMIT 1").fetchone()
                or self._db.execute(
                    "SELECT 1 FROM identity_surfaces"
                    " WHERE phone_hmac<>'' LIMIT 1"
                ).fetchone())
            self._legacy_salts = [
                v for v in dict.fromkeys(
                    _priors + list(
                        _resolved["legacy_salts"]))
                if v]
            self._pending_salt = ""
            self._pending_source = ""
            self._rotation = self._load_rotation_state()
            _rot_done = bool(
                self._rotation
                and self._rotation.get("status")
                == "complete"
                and self._rotation.get("to_fp")
                == _salt_fp(_resolved["salt"]))
            self._rotation_blocked = ""
            if _prior and _has_hmacs and not _rot_done \
                    and _resolved["source"] == \
                    "ephemeral_unpersisted":
                # Rekeying onto a salt that dies with the
                # process orphans every migrated row.
                self._salt = _prior
                self._salt_source = (
                    "legacy_primary_rotation_owed")
                self._rotation_blocked = \
                    "pending_salt_ephemeral"
            elif _prior and _has_hmacs and not _rot_done:
                # Rotation pending, not owed-forever: prior
                # stays primary for stored reps, the env/file
                # salt is the re-attestation target.  Each
                # tier>=1 sighting presenting the digits
                # rekeys that phone's HMAC value across both
                # tables; lookups dual-check every candidate
                # salt meanwhile, so migrated and unmigrated
                # rows both resolve and never split.
                self._salt = _prior
                self._pending_salt = _resolved["salt"]
                self._pending_source = _resolved["source"]
                self._salt_source = (
                    "legacy_primary_rotation_pending")
                if not (self._rotation and self._rotation.get(
                        "status") == "pending" and self._rotation.get(
                        "to_fp") == _salt_fp(
                            self._pending_salt)):
                    self._rotation = {
                        "started_at": self._now(),
                        "status": "pending",
                        "from_fp": _salt_fp(_prior),
                        "to_fp": _salt_fp(
                            self._pending_salt),
                        "remaining": sorted({
                            str(r[0]) for r in self._db.execute(
                                "SELECT phone_hmac FROM"
                                " identities WHERE"
                                " phone_hmac<>'' UNION SELECT"
                                " phone_hmac FROM"
                                " identity_surfaces WHERE"
                                " phone_hmac<>''")}),
                    }
                    self._save_rotation_state()
                else:
                    _present = {str(r[0]) for r in
                                self._db.execute(
                        "SELECT phone_hmac FROM identities"
                        " WHERE phone_hmac<>'' UNION SELECT"
                        " phone_hmac FROM identity_surfaces"
                        " WHERE phone_hmac<>''")}
                    self._rotation["remaining"] = [
                        v for v in self._rotation.get(
                            "remaining", [])
                        if v in _present]
                    self._save_rotation_state()
                _log.warning(
                    "registry: env/file phone salt differs "
                    "from prior; rotation pending, %d "
                    "distinct phone HMACs awaiting "
                    "re-attestation",
                    len(self._rotation["remaining"]))
            else:
                # No stored HMACs: rotation adopts cleanly.
                self._salt = _resolved["salt"]
                self._salt_source = _resolved["source"]
                if _legacy and \
                        _resolved["strip_legacy_ok"]:
                    self._db.execute(
                        "DELETE FROM meta"
                        " WHERE key='phone_salt'")
            if self._rotation.get("status") == "pending" \
                    and not self._pending_salt:
                # Persisted rotation this process cannot
                # serve (replica missing *_PREV, salt file
                # lost): fail closed on phone writes, named,
                # instead of silently adopting the target.
                _from_fp = self._rotation.get("from_fp", "")
                if _from_fp and _from_fp not in {
                        _salt_fp(v) for v in
                        self._candidate_salts()}:
                    self._rotation_blocked = \
                        "rotation_from_salt_missing"
            self._salt_fp_mismatch = bool(
                _expected_fp
                and _expected_fp != _salt_fp(self._salt)
                and _has_hmacs)
            if self._salt_fp_mismatch:
                _log.error(
                    "registry: phone salt fingerprint "
                    "mismatch (salt file lost or env "
                    "unset?); stored phone_hmac joins may "
                    "not verify until salt restored")
            elif not self._pending_salt:
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('phone_salt_fp', ?)"
                    " ON CONFLICT(key) DO UPDATE"
                    " SET value=excluded.value",
                    (_salt_fp(self._salt),))
            if self._salt_source in (
                    "legacy_colocated",
                    "ephemeral_unpersisted"):
                _log.warning(
                    "registry: phone salt %s "
                    "(separation owed)", self._salt_source)
            # Tombstone alarm was decided pre-resolve;
            # here only block + recovery + sidecar
            # backfill for pre-sidecar tombstones.
            if self._purge_tombstone and not \
                    self._purge_tombstone_alarm:
                _rot_now = getattr(
                    self, "_rotation", {}) or {}
                _tomb_primary = str(
                    self._purge_tombstone.get(
                        "primary_fp") or "")
                if _rot_now.get("status") == "pending" \
                        and _rot_now.get("to_fp") \
                        in _purged_fps \
                        and not getattr(
                            self, "_pending_salt", "") \
                        and _tomb_primary \
                        and _salt_fp(self._salt) \
                        == _tomb_primary:
                    self._rotation = {
                        "status": "complete",
                        "from_fp": _rot_now.get(
                            "from_fp", ""),
                        "to_fp": _tomb_primary,
                        "remaining": [],
                        "recovered_from":
                            "purged_target_abandoned"}
                    self._save_rotation_state()
                    if self._rotation_blocked == \
                            "rotation_from_salt_missing":
                        self._rotation_blocked = ""
                    _log.warning(
                        "registry: abandoned pending"
                        " rotation toward purged salt;"
                        " tombstone primary restored")
                if not _sidecar_raw:
                    self._write_tombstone_sidecar()
            if self._purge_tombstone_alarm:
                _log.error(
                    "registry: %s reintroduced_fps=%s"
                    " — purged phone salt tombstone"
                    " violated; phone writes blocked"
                    " until the reintroduced salt is"
                    " removed and the store restarted,"
                    " purged again, acknowledged, or"
                    " superseded by attestation",
                    self._purge_tombstone_alarm,
                    ",".join(self._purge_tombstone.get(
                        "_reintroduced_fps", [])))
                if not self._rotation_blocked:
                    self._rotation_blocked = \
                        self._purge_tombstone_alarm
            self._db.commit()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._migrate_group_keys()
                self._migrate_surface_spellings()
                self._scrub_forged_identity_phone_labels()
            except Exception:
                self._db.rollback()
                raise
            self._db.commit()

    # -- plumbing ---------------------------------------------------

    @property
    def path(self) -> Path:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._db.close()
        fh = getattr(self._lock, "_fh", None)
        if fh is not None:
            fh.close()
            self._lock._fh = None
            self._lock.cross_process = False

    def _migrate_group_keys(self) -> None:
        """Fold legacy group_key spellings onto canonical.

        Same group under ``wa:``/``tg:``/... spellings
        split memberships, opt-outs and history; canon
        doors alone would orphan the legacy rows.  Plans,
        audit and history rekey in place.  Groups,
        memberships and opt-outs fold deterministically
        (present beats left, higher role wins, activity
        is max not sum — the same events were counted
        under both spellings).  Idempotent."""
        def _fold(table: str, key_cols: tuple,
                  merge) -> None:
            rows = [dict(r) for r in self._db.execute(
                f"SELECT * FROM {table}").fetchall()]
            groups: dict = {}
            for row in rows:
                canon = _canon_group_key(row["group_key"])
                key = (canon,) + tuple(
                    row[c] for c in key_cols)
                groups.setdefault(key, []).append(row)
            for (canon, *rest), members in groups.items():
                if len(members) == 1 and \
                        members[0]["group_key"] == canon:
                    continue
                merged = merge(members)
                merged["group_key"] = canon
                for c, v in zip(key_cols, rest):
                    merged[c] = v
                where = " AND ".join(
                    f"{c}=?" for c in
                    ("group_key",) + key_cols)
                for row in members:
                    self._db.execute(
                        f"DELETE FROM {table} WHERE {where}",
                        tuple(row[c] for c in
                              ("group_key",) + key_cols))
                cols = list(merged)
                self._db.execute(
                    f"INSERT INTO {table}({','.join(cols)})"
                    f" VALUES({','.join('?' * len(cols))})",
                    tuple(merged[c] for c in cols))

        def _min(rows, col):
            vals = [r[col] for r in rows
                    if r[col] is not None]
            return min(vals) if vals else None

        def _max(rows, col):
            vals = [r[col] for r in rows
                    if r[col] is not None]
            return max(vals) if vals else None

        def _first(rows, col):
            for r in rows:
                if r[col]:
                    return r[col]
            return rows[0][col]

        def _merge_group(rows):
            out = dict(rows[0])
            out["title"] = _first(rows, "title")
            out["roster_total"] = _max(rows, "roster_total")
            out["roster_source"] = _first(
                rows, "roster_source")
            out["coverage"] = max(
                rows, key=lambda r: (
                    r["updated_at"] or 0))["coverage"]
            out["coverage_note"] = _first(
                rows, "coverage_note")
            out["last_reconcile_at"] = _max(
                rows, "last_reconcile_at")
            out["last_reconcile_attempt_at"] = _max(
                rows, "last_reconcile_attempt_at")
            out["last_reconcile_error"] = _first(
                rows, "last_reconcile_error")
            out["created_at"] = _min(rows, "created_at")
            out["updated_at"] = _max(rows, "updated_at")
            return out

        def _merge_membership(rows):
            out = dict(rows[0])
            # Latest spelling wins status/role: present-
            # beats-left would resurrect a kicked admin
            # from a stale legacy row.
            newest = max(rows, key=lambda r: (
                r["updated_at"] or 0))
            present = [newest] if newest["status"] == \
                _PRESENT else []
            out["status"] = newest["status"]
            out["role"] = newest["role"]
            out["is_bot"] = int(any(
                r["is_bot"] for r in rows))
            out["account_deleted"] = int(any(
                r["account_deleted"] for r in rows))
            out["first_seen_at"] = _min(
                rows, "first_seen_at")
            out["joined_at"] = _min(rows, "joined_at")
            out["joined_basis"] = _first(
                present or rows, "joined_basis")
            latest = max(
                rows, key=lambda r: (
                    r["last_group_activity_at"] or 0))
            out["last_group_activity_at"] = \
                latest["last_group_activity_at"]
            out["last_group_activity_kind"] = \
                latest["last_group_activity_kind"]
            out["activity_count"] = max(
                r["activity_count"] or 0 for r in rows)
            seen = max(rows, key=lambda r: (
                r["account_last_seen_at"] or 0))
            out["account_last_seen_at"] = \
                seen["account_last_seen_at"]
            out["account_last_seen_class"] = \
                seen["account_last_seen_class"]
            out["account_last_seen_source"] = \
                seen["account_last_seen_source"]
            out["registered_via"] = _first(
                rows, "registered_via")
            out["display_name"] = _first(
                rows, "display_name")
            out["username"] = _first(rows, "username")
            out["left_at"] = None if present else \
                newest["left_at"]
            out["updated_at"] = _max(rows, "updated_at")
            return out

        def _merge_optout(rows):
            out = dict(rows[0])
            out["at"] = _min(rows, "at")
            return out

        _fold("groups", (), _merge_group)
        _fold("memberships", ("canonical_id",),
              _merge_membership)
        _fold("identity_optouts",
              ("canonical_id", "scope"), _merge_optout)
        if self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE"
                " type='table' AND"
                " name='runtime_group_state'").fetchone():
            def _merge_state(rows):
                out = dict(max(rows, key=lambda r: (
                    r["updated_at"] or 0)))
                out["next_reconcile_at"] = _min(
                    rows, "next_reconcile_at")
                out["consecutive_failures"] = max(
                    r["consecutive_failures"] or 0
                    for r in rows)
                # A live lease under any spelling stands.
                leased = [r for r in rows
                          if r["lease_until"]]
                if leased:
                    top = max(leased, key=lambda r: (
                        r["lease_until"] or 0))
                    out["lease_until"] = top["lease_until"]
                    out["lease_owner"] = top["lease_owner"]
                out["updated_at"] = _max(
                    rows, "updated_at")
                return out
            _fold("runtime_group_state", (), _merge_state)
        for table in ("removal_plans", "removal_audit",
                      "identity_history",
                      "runtime_event_claims"):
            if not self._db.execute(
                    "SELECT 1 FROM sqlite_master WHERE"
                    " type='table' AND name=?",
                    (table,)).fetchone():
                continue
            for row in self._db.execute(
                    f"SELECT DISTINCT group_key FROM {table}"
                    ).fetchall():
                canon = _canon_group_key(row[0])
                if canon != row[0]:
                    self._db.execute(
                        f"UPDATE {table} SET group_key=?"
                        " WHERE group_key=?",
                        (canon, row[0]))

    def _scrub_forged_identity_phone_labels(self) -> None:
        """identities-row whatsapp_jid provenance is true
        only when that canonical owns the matching phone
        JID surface with the same HMAC; forged labels
        downgrade to legacy-unlabelled (tier 0)."""
        for _r in self._db.execute(
                "SELECT canonical_id, phone_hmac FROM"
                " identities WHERE phone_source="
                "'whatsapp_jid' AND phone_hmac<>''"
                ).fetchall():
            _ok = self._db.execute(
                "SELECT 1 FROM identity_surfaces WHERE"
                " canonical_id=? AND phone_hmac=? AND"
                " platform='whatsapp' AND"
                " surface_user_id LIKE '%@s.whatsapp.net'"
                " LIMIT 1",
                (_r["canonical_id"],
                 _r["phone_hmac"])).fetchone()
            if not _ok:
                self._db.execute(
                    "UPDATE identities SET phone_source=''"
                    " WHERE canonical_id=?",
                    (_r["canonical_id"],))

    def _migrate_surface_spellings(self) -> None:
        """Fold pre-canon identity_surfaces rows onto the
        canonical platform/surface spelling (wa/baileys,
        @c.us, device suffix, tg spellings...).  Same live
        canonical: fields fold, legacy row deleted.
        Different live canonicals: NEVER merged — the
        legacy row stays, a named conflict is recorded for
        operator resolution.  Idempotent."""
        # Scrub id-as-phone HMAC poison before any carry:
        # HMAC(local id digits) on a non-phone-JID surface,
        # or whatsapp_jid-labelled HMAC != HMAC(JID digits).
        for _r in self._db.execute(
                "SELECT * FROM identity_surfaces"
                " WHERE phone_hmac<>''").fetchall():
            _plat = _canon_platform(_r["platform"])
            _sid = _canon_surface_id(
                _plat, str(_r["surface_user_id"]))
            _local = _sid.split("@", 1)[0].split(":", 1)[0]
            _jid = _local if _plat == "whatsapp" and \
                _sid.endswith("@s.whatsapp.net") else ""
            # Candidate-aware: during/after salt rotation a
            # legit row may carry the pending or a legacy
            # salt's HMAC — comparing only against primary
            # would scrub migrated whatsapp_jid rows as
            # forged on boot.
            _local_cands = {
                self._hmac_digits(
                    salt, strong_phone_digits(
                        _local, platform_jid=True,
                        lookup=True))
                for salt in self._candidate_salts()}
            _jid_cands = {
                self._hmac_digits(
                    salt, strong_phone_digits(
                        _jid, platform_jid=True))
                for salt in self._candidate_salts()} \
                if _jid else set()
            _bad = (_r["phone_hmac"] in _local_cands
                    and not _jid) or (
                    _r["phone_source"] == "whatsapp_jid"
                    and (not _jid or _r["phone_hmac"]
                         not in _jid_cands))
            if _bad:
                self._db.execute(
                    "UPDATE identity_surfaces SET"
                    " phone_hmac='', phone_source='',"
                    " phone_salt_fp=''"
                    " WHERE platform=? AND surface_user_id=?",
                    (_r["platform"], _r["surface_user_id"]))
        rows = self._db.execute(
            "SELECT * FROM identity_surfaces"
            " ORDER BY platform, surface_user_id").fetchall()
        # Collision components: canon key claimed by >1
        # live canonical with no canonical-spelling row —
        # nobody wins by scan order; all conflict.
        _comp: dict = {}
        for _r in rows:
            _k = (_canon_platform(_r["platform"]),
                  _canon_surface_id(
                      _r["platform"],
                      str(_r["surface_user_id"])))
            _comp.setdefault(_k, []).append(_r)
        _blocked = set()
        for _k, _rs in _comp.items():
            _lives = {self._follow_merged(
                str(r["canonical_id"])) for r in _rs}
            _has_canon = any(
                (r["platform"], r["surface_user_id"]) == _k
                for r in _rs)
            if len(_lives) > 1 and not _has_canon:
                for _r in _rs:
                    _blocked.add((_r["platform"],
                                  _r["surface_user_id"]))
                    self._record_surface_conflict(
                        _r, "", "surface_spelling_"
                        "canonical_conflict", self._now())
        for row in rows:
            plat = _canon_platform(row["platform"])
            sid = _canon_surface_id(
                plat, str(row["surface_user_id"]))
            if plat == row["platform"] and \
                    sid == row["surface_user_id"]:
                continue
            if (row["platform"],
                    row["surface_user_id"]) in _blocked:
                continue
            now = self._now()
            if not sid:
                self._record_surface_conflict(
                    row, "", "surface_spelling_unmigratable",
                    now)
                continue
            target = self._db.execute(
                "SELECT * FROM identity_surfaces WHERE"
                " platform=? AND surface_user_id=?",
                (plat, sid)).fetchone()
            if target is None:
                self._db.execute(
                    "UPDATE identity_surfaces SET platform=?,"
                    " surface_user_id=? WHERE platform=?"
                    " AND surface_user_id=?",
                    (plat, sid, row["platform"],
                     row["surface_user_id"]))
                continue
            live_row = self._follow_merged(
                str(row["canonical_id"]))
            live_tgt = self._follow_merged(
                str(target["canonical_id"]))
            if live_row != live_tgt:
                self._record_surface_conflict(
                    row, str(target["canonical_id"]),
                    "surface_spelling_canonical_conflict", now)
                continue
            # Same person: fold, never lose a phone key
            # silently — differing HMACs record a conflict
            # and the canonical-spelling row wins.
            if row["phone_hmac"] and target["phone_hmac"] \
                    and row["phone_hmac"] != \
                    target["phone_hmac"]:
                self._record_surface_conflict(
                    row, str(target["canonical_id"]),
                    "surface_spelling_phone_conflict", now)
            firsts = [v for v in (row["first_seen_at"],
                                  target["first_seen_at"])
                      if v is not None]
            lasts = [v for v in (row["last_seen_at"],
                                 target["last_seen_at"])
                     if v is not None]
            self._db.execute(
                "UPDATE identity_surfaces SET"
                " username=CASE WHEN username='' THEN ?"
                " ELSE username END,"
                " phone_hmac=CASE WHEN phone_hmac=''"
                " THEN ? ELSE phone_hmac END,"
                " phone_source=CASE WHEN phone_hmac=''"
                " THEN ? ELSE phone_source END,"
                " phone_salt_fp=CASE WHEN phone_hmac=''"
                " THEN ? ELSE phone_salt_fp END,"
                " first_seen_at=?, last_seen_at=?"
                " WHERE platform=? AND surface_user_id=?",
                (row["username"], row["phone_hmac"],
                 row["phone_source"],
                 row["phone_salt_fp"],
                 min(firsts) if firsts else None,
                 max(lasts) if lasts else None, plat, sid))
            self._db.execute(
                "DELETE FROM identity_surfaces WHERE"
                " platform=? AND surface_user_id=?",
                (row["platform"], row["surface_user_id"]))

    def _record_surface_conflict(self, row, conflict_id,
                                 reason, now) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO"
            " surface_migration_conflicts(platform,"
            " surface_user_id, canonical_id,"
            " conflict_canonical_id, reason, at)"
            " VALUES(?,?,?,?,?,?)",
            (row["platform"], row["surface_user_id"],
             str(row["canonical_id"]), conflict_id, reason,
             now))

    def surface_migration_conflicts(self) -> list[dict]:
        """Unresolved pre-canon spelling conflicts (masked
        ids) awaiting operator resolution."""
        with self._lock:
            return [{
                "platform": r["platform"],
                "surface_user_id": mask_surface_id(
                    r["platform"], r["surface_user_id"]),
                "canonical_id": r["canonical_id"],
                "conflict_canonical_id":
                    r["conflict_canonical_id"],
                "reason": r["reason"],
            } for r in self._db.execute(
                "SELECT * FROM surface_migration_conflicts"
                " WHERE resolved='' ORDER BY at")]

    def _dispose_loser_identity(
            self, loser: str, keep: str, attestor: str,
            now: float) -> dict:
        """Disposition for the canonical that lost a surface
        spelling conflict.  Identities are never merged by
        resolution, so the loser needs an explicit fate:
        retained with its other surfaces; surfaceless but
        carrying memberships/opt-outs/history/phone/audit
        truth -> orphaned_retained (deleting it would
        resurrect opt-outs and erase group truth); totally
        empty ghost -> purged, so external stamps degrade
        honestly instead of joining a phantom.  A phone
        HMAC identical to keep's is cleared on the loser —
        the same number under two live canonicals is
        top-tier ambiguity forever; a DIFFERENT number is
        retained, it is the loser's own return key.
        Caller holds the lock; no commit here."""
        row = self._db.execute(
            "SELECT * FROM identities WHERE canonical_id=?",
            (loser,)).fetchone()
        if row is None or row["merged_into"]:
            return {"canonical_id": loser,
                    "disposition": "already_merged_away"}
        counts = {}
        for name, sql in (
                ("surfaces",
                 "SELECT COUNT(*) FROM identity_surfaces"
                 " WHERE canonical_id=?"),
                ("memberships",
                 "SELECT COUNT(*) FROM memberships"
                 " WHERE canonical_id=?"),
                ("optouts",
                 "SELECT COUNT(*) FROM identity_optouts"
                 " WHERE canonical_id=?"),
                ("history",
                 "SELECT COUNT(*) FROM identity_history"
                 " WHERE canonical_id=?"),
                ("removal_audit",
                 "SELECT COUNT(*) FROM removal_audit"
                 " WHERE canonical_id=?")):
            counts[name] = int(self._db.execute(
                sql, (loser,)).fetchone()[0])
        counts["phone_present"] = bool(row["phone_hmac"])
        # References that make even an empty ghost load-
        # bearing: removal plans naming it as a candidate
        # and unresolved conflicts naming it either side.
        counts["removal_plans"] = sum(
            1 for r in self._db.execute(
                "SELECT candidates_json FROM removal_plans"
                " WHERE status IN ('pending','executing')")
            if loser in str(r[0] or ""))
        counts["merged_into_inbound"] = int(
            self._db.execute(
                "SELECT COUNT(*) FROM identities WHERE"
                " merged_into=?", (loser,)).fetchone()[0])
        counts["named"] = bool(
            row["display_name"] or row["username"]
            or json.loads(row["aliases_json"] or "[]"))
        counts["open_conflicts"] = int(self._db.execute(
            "SELECT COUNT(*) FROM"
            " surface_migration_conflicts WHERE resolved=''"
            " AND (canonical_id=? OR"
            " conflict_canonical_id=?)",
            (loser, loser)).fetchone()[0])
        # Duplicate-phone ambiguity across identity+surface
        # rows either side is named, never left silent.
        def _phones(cid):
            return {str(r[0]) for r in self._db.execute(
                "SELECT phone_hmac FROM identities WHERE"
                " canonical_id=? AND phone_hmac<>'' UNION"
                " SELECT phone_hmac FROM identity_surfaces"
                " WHERE canonical_id=? AND phone_hmac<>''",
                (cid, cid))}
        counts["duplicate_phone_ambiguity"] = bool(
            _phones(loser) & _phones(keep))
        # Opt-outs union onto keep (merge semantics,
        # earliest wins, opted history purged): the person
        # now surfaces under keep, and privacy fails closed
        # even though personhood is operator-asserted here,
        # not proven same-human.
        _opts = self._db.execute(
            "SELECT group_key, scope, at FROM"
            " identity_optouts WHERE canonical_id=?",
            (loser,)).fetchall()
        for _o in _opts:
            self._db.execute(
                "INSERT INTO identity_optouts(group_key,"
                " canonical_id, scope, at) VALUES(?,?,?,?)"
                " ON CONFLICT(group_key, canonical_id,"
                " scope) DO UPDATE SET"
                " at=MIN(at, excluded.at)",
                (_o["group_key"], keep, _o["scope"],
                 _o["at"]))
            if _o["group_key"] == "*":
                self._db.execute(
                    "DELETE FROM identity_history WHERE"
                    " canonical_id=?", (keep,))
            else:
                self._db.execute(
                    "DELETE FROM identity_history WHERE"
                    " group_key=? AND canonical_id=?",
                    (_o["group_key"], keep))
        counts["optouts_carried_to_keep"] = len(_opts)
        if counts["surfaces"]:
            disposition = "retained_live_surfaces"
        elif any(counts[k] for k in (
                "memberships", "optouts", "history",
                "removal_audit", "removal_plans",
                "open_conflicts",
                "merged_into_inbound")) \
                or counts["phone_present"]:
            disposition = "orphaned_retained"
            keep_row = self._db.execute(
                "SELECT phone_hmac FROM identities WHERE"
                " canonical_id=?", (keep,)).fetchone()
            if row["phone_hmac"] and keep_row is not None \
                    and keep_row["phone_hmac"] == \
                    row["phone_hmac"]:
                self._db.execute(
                    "UPDATE identities SET phone_hmac='',"
                    " phone_source='', phone_salt_fp='',"
                    " updated_at=?"
                    " WHERE canonical_id=?", (now, loser))
                counts["phone_cleared_duplicate_of_keep"] = \
                    True
                counts["phone_present"] = False
        else:
            disposition = "purged_empty"
            self._db.execute(
                "DELETE FROM identities"
                " WHERE canonical_id=?", (loser,))
        if disposition == "retained_live_surfaces":
            # Return-only: a live identity must not stay
            # labelled in the disposition listing.
            return {"canonical_id": loser,
                    "disposition": disposition, **counts}
        self._db.execute(
            "INSERT INTO identity_dispositions(canonical_id,"
            " disposition, reason, keep_canonical_id,"
            " attestor, detail_json, at) VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(canonical_id) DO UPDATE SET"
            " disposition=excluded.disposition,"
            " reason=excluded.reason,"
            " keep_canonical_id=excluded.keep_canonical_id,"
            " attestor=excluded.attestor,"
            " detail_json=excluded.detail_json,"
            " at=excluded.at",
            (loser, disposition,
             "surface_spelling_conflict_loser", keep,
             attestor, json.dumps(counts), now))
        return {"canonical_id": loser,
                "disposition": disposition, **counts}

    def _disposition_live_counts_many(
            self, canonical_ids) -> dict:
        """Batched live counts for a page of dispositions:
        grouped IN queries + removal plans parsed once,
        instead of ~9 queries (incl. a plan scan) per row.
        Caller holds the lock."""
        ids = list(dict.fromkeys(canonical_ids))
        out = {cid: {
            "surfaces": 0, "memberships": 0, "optouts": 0,
            "history": 0, "removal_audit": 0,
            "merged_into_inbound": 0, "open_conflicts": 0,
            "removal_plans": 0, "identity_present": False,
            "merged_into": False, "phone_present": False,
            "named": False} for cid in ids}
        if not ids:
            return out
        ph = ",".join("?" * len(ids))
        for name, table in (
                ("surfaces", "identity_surfaces"),
                ("memberships", "memberships"),
                ("optouts", "identity_optouts"),
                ("history", "identity_history"),
                ("removal_audit", "removal_audit")):
            for r in self._db.execute(
                    f"SELECT canonical_id, COUNT(*) FROM"
                    f" {table} WHERE canonical_id IN ({ph})"
                    " GROUP BY canonical_id", ids):
                out[str(r[0])][name] = int(r[1])
        for r in self._db.execute(
                "SELECT merged_into, COUNT(*) FROM"
                f" identities WHERE merged_into IN ({ph})"
                " GROUP BY merged_into", ids):
            out[str(r[0])]["merged_into_inbound"] = int(r[1])
        for r in self._db.execute(
                "SELECT canonical_id, conflict_canonical_id"
                " FROM surface_migration_conflicts"
                " WHERE resolved='' AND (canonical_id IN"
                f" ({ph}) OR conflict_canonical_id IN"
                f" ({ph}))", ids + ids):
            for cid in {str(r[0]), str(r[1])}:
                if cid in out:
                    out[cid]["open_conflicts"] += 1
        idset = set(ids)
        for r in self._db.execute(
                "SELECT candidates_json FROM removal_plans"
                " WHERE status IN ('pending','executing')"):
            try:
                cands = json.loads(r[0] or "[]")
            except (TypeError, ValueError):
                cands = None
            if isinstance(cands, list):
                hits = idset & {str(c) for c in cands}
            else:
                hits = {cid for cid in ids
                        if cid in str(r[0] or "")}
            for cid in hits:
                out[cid]["removal_plans"] += 1
        for r in self._db.execute(
                "SELECT canonical_id, phone_hmac,"
                " display_name, username, aliases_json,"
                " merged_into FROM identities WHERE"
                f" canonical_id IN ({ph})", ids):
            ent = out[str(r["canonical_id"])]
            ent["identity_present"] = True
            ent["merged_into"] = bool(r["merged_into"])
            ent["phone_present"] = bool(r["phone_hmac"])
            try:
                aliases = json.loads(
                    r["aliases_json"] or "[]")
            except (TypeError, ValueError):
                aliases = []
            ent["named"] = bool(
                r["display_name"] or r["username"]
                or aliases)
        for r in self._db.execute(
                "SELECT DISTINCT canonical_id FROM"
                " identity_surfaces WHERE"
                f" canonical_id IN ({ph})"
                " AND phone_hmac<>''", ids):
            out[str(r[0])]["phone_present"] = True
        return out

    def _disposition_live_counts(
            self, canonical_id: str) -> dict:
        """Live recompute of a disposition's counts (the
        stored detail_json is a snapshot at resolve time;
        revival/merge/opt-out since then makes it stale).
        Counts only — no digits/HMACs/surface ids.  Caller
        holds the lock."""
        return self._disposition_live_counts_many(
            [canonical_id])[canonical_id]

    @staticmethod
    def _page_args(limit, offset):
        if isinstance(limit, bool) or \
                isinstance(offset, bool):
            return None
        if limit is not None and not isinstance(limit, int):
            return None
        if not isinstance(offset, int):
            return None
        limit = 100 if limit is None else limit
        if not 1 <= limit <= 500 or offset < 0:
            return None
        return limit, offset

    @staticmethod
    def _encode_cursor(payload: dict) -> str:
        raw = json.dumps(payload, sort_keys=True,
                         separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode(
            ).rstrip("=")

    @staticmethod
    def _decode_cursor(cursor, kind: str):
        """Strict opaque keyset cursor.  Forged/malformed/
        wrong-kind/filter-swapped cursors decode to None
        and the door refuses by name — never a silent
        restart from page one (which would re-list rows
        an operator already acted on)."""
        if not isinstance(cursor, str) or not cursor \
                or len(cursor) > 1024:
            return None
        if any(c not in
               "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
               "abcdefghijklmnopqrstuvwxyz0123456789-_"
               for c in cursor):
            return None
        try:
            raw = base64.urlsafe_b64decode(
                cursor + "=" * (-len(cursor) % 4))
            data = json.loads(raw.decode())
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(data, dict) \
                or type(data.get("v")) is not int \
                or data.get("v") != 1 \
                or data.get("kind") != kind:
            return None
        cid = data.get("canonical_id")
        if not isinstance(cid, str) or not cid \
                or len(cid) > 512 or any(
                    ord(c) < 32 or ord(c) == 127
                    or 0xD800 <= ord(c) <= 0xDFFF
                    for c in cid):
            return None
        if kind == "dispositions":
            if set(data) != {"v", "kind", "at",
                             "canonical_id", "filter"}:
                return None
            at = data.get("at")
            if isinstance(at, bool) or not isinstance(
                    at, (int, float)) or at != at \
                    or not 0 <= at <= 253402300799:
                return None
            if data.get("filter") not in (
                    "", "orphaned_retained",
                    "purged_empty",
                    "retained_live_surfaces"):
                return None
        elif kind == "dormant":
            if set(data) != {"v", "kind",
                             "canonical_id", "to_fp"}:
                return None
            if not isinstance(data.get("to_fp"), str) \
                    or len(data["to_fp"]) != 16 or any(
                        c not in "0123456789abcdef"
                        for c in data["to_fp"]):
                return None
        else:
            return None
        return data

    def identity_dispositions(
            self, *, limit: int | None = None,
            offset: int = 0,
            disposition: str = "",
            cursor: str = "") -> list[dict]:
        """Operator listing of loser dispositions (counts
        only — no digits, no HMACs, no surface ids).

        ``detail`` is the resolve-time snapshot;
        ``detail_live`` recomputes counts now and ``stale``
        names any drift (revival, merge, new opt-out...).
        Stable order (at, canonical_id); limit 1..500
        (default 100), offset >= 0.  ``cursor`` (from a
        page's next_cursor) is keyset pagination stable
        under inserts/deletes before the cursor, unlike
        offset; cursor+offset together refuse.  Invalid
        paging raises ValueError rather than silently
        listing everything.
        """
        page = self._page_args(limit, offset)
        if page is None:
            raise ValueError("invalid limit/offset")
        if disposition and disposition not in (
                "orphaned_retained", "purged_empty",
                "retained_live_surfaces"):
            raise ValueError("unknown disposition filter")
        limit, offset = page
        cur = None
        if cursor != "":
            if offset:
                raise ValueError(
                    "cursor and offset are exclusive")
            cur = self._decode_cursor(
                cursor, "dispositions")
            if cur is None or cur["filter"] != str(
                    disposition or ""):
                raise ValueError("invalid cursor")
        with self._lock:
            return self._dispositions_query(
                limit, offset, disposition, cur)

    def _dispositions_query(self, limit, offset,
                            disposition, cur):
        # Caller holds the lock; limit may be cap+1 from
        # the page door's has-more probe.  Branched SQL:
        # parameter-OR predicates defeat index seeks, so
        # filter/cursor combinations each get a seekable
        # statement (tuple comparison on (at, canonical)).
        disp = str(disposition or "")
        if cur is not None and disp:
            rows = self._db.execute(
                "SELECT * FROM identity_dispositions"
                " WHERE disposition=?"
                " AND (at, canonical_id) > (?, ?)"
                " ORDER BY at, canonical_id LIMIT ?",
                (disp, cur["at"], cur["canonical_id"],
                 limit)).fetchall()
        elif cur is not None:
            rows = self._db.execute(
                "SELECT * FROM identity_dispositions"
                " WHERE (at, canonical_id) > (?, ?)"
                " ORDER BY at, canonical_id LIMIT ?",
                (cur["at"], cur["canonical_id"],
                 limit)).fetchall()
        elif disp:
            rows = self._db.execute(
                "SELECT * FROM identity_dispositions"
                " WHERE disposition=?"
                " ORDER BY at, canonical_id"
                " LIMIT ? OFFSET ?",
                (disp, limit, offset)).fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM identity_dispositions"
                " ORDER BY at, canonical_id"
                " LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
        # Batched live counts + keep-liveness for the
        # page: O(1) grouped queries, plans parsed once.
        _ids = [r["canonical_id"] for r in rows]
        _live = self._disposition_live_counts_many(_ids)
        _keeps = sorted({r["keep_canonical_id"]
                         for r in rows
                         if r["keep_canonical_id"]})
        _keep_live = {}
        if _keeps:
            _kph = ",".join("?" * len(_keeps))
            _keep_live = {
                str(r[0]): not r[1] for r in
                self._db.execute(
                    "SELECT canonical_id, merged_into"
                    " FROM identities WHERE"
                    f" canonical_id IN ({_kph})", _keeps)}
        out = []
        for r in rows:
            try:
                detail = json.loads(
                    r["detail_json"] or "{}")
                if not isinstance(detail, dict):
                    raise ValueError("not a dict")
                malformed = False
            except (TypeError, ValueError):
                detail, malformed = {}, True
            live = _live[r["canonical_id"]]
            keep_live = bool(_keep_live.get(
                r["keep_canonical_id"], False)) \
                if r["keep_canonical_id"] else False
            stale = malformed or any(
                detail.get(k) != live.get(k)
                for k in live
                if k in detail) or (
                r["disposition"] == "orphaned_retained"
                and (live["surfaces"] > 0
                     or live["merged_into"])) or (
                r["disposition"] == "purged_empty"
                and live["identity_present"]) or (
                bool(r["keep_canonical_id"])
                and not keep_live)
            out.append({
                "canonical_id": r["canonical_id"],
                "disposition": r["disposition"],
                "reason": r["reason"],
                "keep_canonical_id":
                    r["keep_canonical_id"],
                "attestor": r["attestor"],
                "detail": None if malformed else detail,
                "detail_malformed": malformed,
                "keep_live": keep_live,
                "detail_live": live,
                "stale": bool(stale),
                "at": r["at"],
            })
        return out

    def identity_dispositions_page(
            self, *, limit: int | None = None,
            offset: int = 0,
            disposition: str = "",
            cursor: str = "") -> dict:
        """Paginated disposition listing with total,
        next_offset and next_cursor (None when
        exhausted).  Cursor pages are stable under
        mutation before the cursor; offset pages are
        not, and say so via next_cursor being the
        recommended continuation."""
        page = self._page_args(limit, offset)
        if page is None:
            return {"ok": False,
                    "error": "invalid_limit_offset"}
        limit, offset = page
        if disposition and disposition not in (
                "orphaned_retained", "purged_empty",
                "retained_live_surfaces"):
            return {"ok": False,
                    "error": "unknown_disposition_filter"}
        cur = None
        if cursor != "":
            if offset:
                return {"ok": False, "error":
                        "cursor_offset_exclusive"}
            cur = self._decode_cursor(
                cursor, "dispositions")
            if cur is None or cur["filter"] != str(
                    disposition or ""):
                return {"ok": False,
                        "error": "invalid_cursor"}
        with self._lock:
            if disposition:
                total = int(self._db.execute(
                    "SELECT COUNT(*) FROM"
                    " identity_dispositions"
                    " WHERE disposition=?",
                    (str(disposition),)).fetchone()[0])
            else:
                total = int(self._db.execute(
                    "SELECT COUNT(*) FROM"
                    " identity_dispositions"
                ).fetchone()[0])
            fetched = self._dispositions_query(
                limit + 1, offset, disposition, cur)
        items = fetched[:limit]
        has_more = len(fetched) > limit
        nxt = offset + len(items)
        next_cursor = self._encode_cursor({
            "v": 1, "kind": "dispositions",
            "at": items[-1]["at"],
            "canonical_id": items[-1]["canonical_id"],
            "filter": str(disposition or "")}) \
            if has_more and items else None
        return {"ok": True, "items": items, "total": total,
                "limit": limit, "offset": offset,
                "next_offset": nxt if cur is None
                and nxt < total else None,
                "next_cursor": next_cursor}

    def resolve_surface_conflict(
            self, platform: str, surface_user_id: str, *,
            keep_canonical_id: str,
            attestor: str) -> dict:
        """Operator picks which canonical owns the
        canonical-spelling surface; the losing spelling
        row is deleted, identities are never merged."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            legacy = self._db.execute(
                "SELECT * FROM identity_surfaces WHERE"
                " platform=? AND surface_user_id=?",
                (str(platform), str(surface_user_id))
            ).fetchone()
            if legacy is None:
                return {"ok": False,
                        "error": "unknown_legacy_surface"}
            _conf = self._db.execute(
                "SELECT 1 FROM surface_migration_conflicts"
                " WHERE platform=? AND surface_user_id=?"
                " AND resolved=''", (str(platform),
                str(surface_user_id))).fetchone()
            if _conf is None:
                return {"ok": False,
                        "error": "no_unresolved_conflict"}
            if _canon_platform(legacy["platform"]) == \
                    legacy["platform"] and _canon_surface_id(
                        legacy["platform"],
                        str(legacy["surface_user_id"])) == \
                    legacy["surface_user_id"]:
                return {"ok": False,
                        "error": "not_a_legacy_spelling"}
            _keep_row = self._db.execute(
                "SELECT merged_into FROM identities WHERE"
                " canonical_id=?",
                (keep_canonical_id,)).fetchone()
            if _keep_row is None or _keep_row["merged_into"]:
                return {"ok": False,
                        "error": "keep_not_live"}
            plat = _canon_platform(legacy["platform"])
            sid = _canon_surface_id(
                plat, str(legacy["surface_user_id"]))
            target = self._db.execute(
                "SELECT * FROM identity_surfaces WHERE"
                " platform=? AND surface_user_id=?",
                (plat, sid)).fetchone()
            owners = {str(legacy["canonical_id"])}
            if target is not None:
                owners.add(str(target["canonical_id"]))
            if keep_canonical_id not in owners:
                return {"ok": False,
                        "error": "keep_not_an_owner"}
            # Executing removal plan naming any owner blocks
            # resolve exactly as it blocks merge.
            for _plan in self._db.execute(
                    "SELECT candidates_json FROM"
                    " removal_plans WHERE"
                    " status='executing'"):
                try:
                    _cands = json.loads(_plan[0] or "[]")
                except (TypeError, ValueError):
                    _cands = None
                if (isinstance(_cands, list)
                        and owners & set(_cands)) or (
                        not isinstance(_cands, list)
                        and any(o in str(_plan[0] or "")
                                for o in owners)):
                    return {"ok": False,
                            "error": "identity_in_executing_"
                                     "removal_plan"}
            if target is not None and str(
                    target["canonical_id"]) != \
                    keep_canonical_id:
                # Phone: fill-empty / same-HMAC upgrade only.
                # Legacy empty must never erase keep's tier-2
                # JID phone; legacy tier-0 never overwrites
                # tier-2; a different number never splits
                # keep identity vs surface reps.  A WhatsApp
                # JID canon surface recomputes its own phone.
                _ph, _ps = (target["phone_hmac"],
                            target["phone_source"])
                _pfp = target["phone_salt_fp"]
                if plat == "whatsapp" and sid.endswith(
                        "@s.whatsapp.net"):
                    _jd = strong_phone_digits(
                        sid, platform_jid=True)
                    if _jd:
                        _ph = self._stored_rep(_jd) or \
                            self._hmac_digits(
                                self._target_salt(), _jd)
                        _ps = "whatsapp_jid"
                        _pfp = _salt_fp(
                            self._target_salt()) if _ph == \
                            self._hmac_digits(
                                self._target_salt(), _jd) \
                            else ""
                    # stored_rep may be a legacy-era rep;
                    # its fp is whatever row carries it,
                    # never assumed target.
                    if _ph and not _pfp:
                        _r = self._db.execute(
                            "SELECT phone_salt_fp FROM"
                            " identity_surfaces WHERE"
                            " phone_hmac=? AND"
                            " phone_salt_fp<>'' LIMIT 1",
                            (_ph,)).fetchone()
                        _pfp = str(_r[0]) if _r else ""
                elif not _ph and legacy["phone_hmac"]:
                    _ph, _ps = (legacy["phone_hmac"],
                                legacy["phone_source"])
                    _pfp = legacy["phone_salt_fp"]
                elif _ph == legacy["phone_hmac"] and \
                        _phone_tier(
                            legacy["phone_source"]) > \
                        _phone_tier(_ps):
                    _ps = legacy["phone_source"]
                self._db.execute(
                    "UPDATE identity_surfaces SET"
                    " canonical_id=?, phone_hmac=?,"
                    " phone_source=?, phone_salt_fp=?"
                    " WHERE platform=?"
                    " AND surface_user_id=?",
                    (keep_canonical_id, _ph, _ps, _pfp,
                     plat, sid))
            elif target is None:
                self._db.execute(
                    "UPDATE identity_surfaces SET platform=?,"
                    " surface_user_id=? WHERE platform=?"
                    " AND surface_user_id=?",
                    (plat, sid, legacy["platform"],
                     legacy["surface_user_id"]))
                legacy = None
            if legacy is not None:
                self._db.execute(
                    "DELETE FROM identity_surfaces WHERE"
                    " platform=? AND surface_user_id=?",
                    (legacy["platform"],
                     legacy["surface_user_id"]))
            # Resolve only conflict rows adjudicated here
            # (participants subset of owners); third-party
            # claims stay open and named, never silently
            # resolved without disposition.
            _third = 0
            for _cr in self._db.execute(
                    "SELECT canonical_id,"
                    " conflict_canonical_id FROM"
                    " surface_migration_conflicts WHERE"
                    " platform=? AND surface_user_id=?"
                    " AND resolved=''",
                    (str(platform),
                     str(surface_user_id))).fetchall():
                _parts = {str(_cr[0]), str(_cr[1])} - {""}
                if _parts <= owners:
                    self._db.execute(
                        "UPDATE surface_migration_conflicts"
                        " SET resolved=? WHERE platform=?"
                        " AND surface_user_id=? AND"
                        " canonical_id=? AND"
                        " conflict_canonical_id=? AND"
                        " resolved=''",
                        (f"keep:{keep_canonical_id} by"
                         f" {attestor}", str(platform),
                         str(surface_user_id), _cr[0],
                         _cr[1]))
                else:
                    _third += 1
            # Losers are LIVE successors: a merged-away owner
            # row's person is its follow-merged identity.
            _live_losers = sorted({
                self._follow_merged(o) for o in owners
            } - {keep_canonical_id, ""})
            losers = [self._dispose_loser_identity(
                loser, keep_canonical_id, attestor,
                self._now()) for loser in _live_losers]
            self._db.execute(
                "DELETE FROM identity_dispositions WHERE"
                " canonical_id=?", (keep_canonical_id,))
            self._db.commit()
            return {"ok": True,
                    "canonical_id": keep_canonical_id,
                    "attestor": attestor,
                    "losers": losers,
                    "third_party_conflicts_open": _third}

    def _now(self, at: float | None = None) -> float:
        return float(at) if at is not None else float(self._clock())

    def _phone_hmac(self, phone: Any, *,
                    platform_jid: bool = False,
                    lookup: bool = False) -> str:
        digits = strong_phone_digits(
            phone, platform_jid=platform_jid, lookup=lookup)
        if not digits:
            return ""
        return hmac.new(self._salt.encode(), digits.encode(),
                        hashlib.sha256).hexdigest()

    # -- phone-salt rotation (re-attestation migration) -------

    def _candidate_salts(self) -> list:
        """Every salt a stored phone HMAC may be keyed by:
        primary, pending rotation target, legacy secondaries.
        Lookups check all; writes use pending-or-primary."""
        purged = {str(v) for v in (getattr(
            self, "_purge_tombstone", {}) or {}).get(
                "purged_fps", [])}
        out = []
        for v in ([getattr(self, "_salt", ""),
                   getattr(self, "_pending_salt", "")]
                  + list(getattr(
                      self, "_legacy_salts", []))):
            if v and v not in out \
                    and _salt_fp(v) not in purged:
                out.append(v)
        return out

    @staticmethod
    def _hmac_digits(salt: str, digits: str) -> str:
        if not salt or not digits:
            return ""
        return hmac.new(salt.encode(), digits.encode(),
                        hashlib.sha256).hexdigest()

    def _target_salt(self) -> str:
        return getattr(self, "_pending_salt", "") \
            or self._salt

    def _write_tombstone_sidecar(self) -> None:
        tomb = {k: v for k, v in (getattr(
            self, "_purge_tombstone", {}) or {}).items()
            if not k.startswith("_")}
        if not tomb:
            return
        path = getattr(self, "_tombstone_sidecar_path",
                       str(self._path)
                       + ".phone-salt.purge-tombstone")
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT
                         | os.O_TRUNC
                         | getattr(os, "O_NOFOLLOW", 0),
                         0o600)
            try:
                os.fchmod(fd, 0o600)
                data = (json.dumps(tomb, sort_keys=True)
                        + "\n").encode()
                while data:
                    data = data[os.write(fd, data):]
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            _log.warning(
                "registry: purge tombstone sidecar"
                " write failed")

    def _live_tombstone(self) -> dict:
        """Re-read tombstone from meta (never the boot
        snapshot) so a concurrent purge/ack/supersede
        is not clobbered.  Malformed -> {} + alarm
        preserved by caller checks."""
        row = self._db.execute(
            "SELECT value FROM meta WHERE"
            " key='legacy_salt_purge'").fetchone()
        if row is None:
            return {}
        try:
            tomb = json.loads(row[0])
        except (TypeError, ValueError):
            return {}
        return tomb if isinstance(tomb, dict) else {}

    def _purged_fps_live(self) -> set:
        fps = set((getattr(self, "_purge_tombstone", {})
                   or {}).get("purged_fps", []))
        fps |= set(self._live_tombstone().get(
            "purged_fps", []) or [])
        return {str(v) for v in fps}

    def _load_rotation_state(self) -> dict:
        try:
            row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='phone_salt_rotation'").fetchone()
            state = json.loads(row[0]) if row else {}
            return state if isinstance(state, dict) else {}
        except Exception:  # noqa: BLE001 - malformed = none
            return {}

    def _save_rotation_state(self) -> None:
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('phone_salt_rotation', ?)"
            " ON CONFLICT(key) DO UPDATE"
            " SET value=excluded.value",
            (json.dumps(self._rotation),))

    def _stored_rep(self, digits: str) -> str:
        """The representation of ``digits`` already stored
        under ANY candidate salt, or '' — one phone, one
        stored value, whichever salt era wrote it."""
        for salt in self._candidate_salts():
            cand = self._hmac_digits(salt, digits)
            if cand and self._db.execute(
                    "SELECT 1 FROM identities WHERE"
                    " phone_hmac=? UNION ALL SELECT 1 FROM"
                    " identity_surfaces WHERE phone_hmac=?"
                    " LIMIT 1", (cand, cand)).fetchone():
                return cand
        return ""

    def _rekey_phone(self, digits: str) -> str:
        """Re-attestation rekey: digits presented by a
        tier>=1 door (whatsapp JID / contact-share /
        operator) rewrite that phone's stored HMAC value
        across BOTH tables to the target salt.  Representation
        only — phone_source and ownership untouched, so no
        trust is minted by rekeying; equality semantics are
        preserved exactly (same digits, new key).  Returns
        the target-salt HMAC for the caller's write path.
        Caller holds the lock; no commit here."""
        self._sync_rotation_state()
        target = self._hmac_digits(
            self._target_salt(), digits)
        if not target:
            return ""
        rot = getattr(self, "_rotation", {}) or {}
        if rot.get("status") == "pending" and \
                rot.get("to_fp") != _salt_fp(
                    self._target_salt()):
            # Direction is pinned in meta: a process whose
            # target is not the persisted to_fp (old env)
            # must never reverse-rekey.  It dual-lookups
            # only; storage rep is whatever already exists.
            return self._stored_rep(digits) or target
        # Rewrite EVERY salt-era representation present, not
        # just the first found: a split-brain duplicate under
        # two salts must converge, not strand one rep.
        rewritten = []
        for salt in self._candidate_salts():
            cand = self._hmac_digits(salt, digits)
            if not cand or cand == target:
                continue
            hit = False
            for table in ("identities",
                          "identity_surfaces"):
                hit = bool(self._db.execute(
                    f"UPDATE {table} SET phone_hmac=?,"
                    " phone_salt_fp=?"
                    " WHERE phone_hmac=?",
                    (target, _salt_fp(self._target_salt()),
                     cand)).rowcount) or hit
            if hit:
                rewritten.append(cand)
        if rewritten:
            # Reload before save: another process may have
            # removed values since our boot snapshot; last
            # writer must not resurrect them.
            persisted = self._load_rotation_state()
            rot = persisted if persisted.get(
                "status") == "pending" else \
                getattr(self, "_rotation", {}) or {}
            self._rotation = rot
            if rot.get("status") == "pending":
                rot["remaining"] = [
                    v for v in rot.get("remaining", [])
                    if v not in rewritten]
                self._save_rotation_state()
                self._maybe_complete_rotation()
        return target

    def _sync_rotation_state(self) -> None:
        """Re-derive rotation state from meta under the
        caller's lock: adopt completion another process
        landed, never overwrite it back to pending."""
        live_tomb = self._live_tombstone()
        if live_tomb:
            merged = dict(live_tomb)
            merged["purged_fps"] = sorted(
                set(live_tomb.get("purged_fps", []) or [])
                | set((getattr(
                    self, "_purge_tombstone", {})
                    or {}).get("purged_fps", [])))
            self._purge_tombstone = merged
        persisted = self._load_rotation_state()
        if not persisted:
            return
        if persisted.get("status") == "complete" and \
                getattr(self, "_pending_salt", "") and \
                persisted.get("to_fp") == _salt_fp(
                    self._pending_salt):
            self._rotation = persisted
            self._salt = self._pending_salt
            self._salt_source = self._pending_source \
                or self._salt_source
            self._pending_salt = ""
            self._pending_source = ""
        elif persisted.get("status") == "pending":
            self._rotation = persisted

    def _refresh_witness_locked(self) -> None:
        """Caller holds lock.  After rotation completion
        the witness primary_fp lags the tombstone: rewrite
        the configured witness (bound supersede of the
        record this process loaded) so external evidence
        names the current primary and /2 store binding.
        Failure never rolls back the completed rotation;
        it is named owed in status instead of silent.
        A foreign-store witness is never overwritten."""
        path = (os.environ.get(_WITNESS_ENV)
                or "").strip() or getattr(
                    self, "_purge_witness_path", "")
        if not path:
            return
        wit = getattr(self, "_purge_witness", None)
        if wit and wit.get("store_id") and \
                wit["store_id"] != getattr(
                    self, "_store_id", ""):
            self._purge_witness_owed = \
                "purge_witness_store_mismatch"
            return
        if getattr(self, "_purge_witness_alarm",
                   "") in ("purge_witness_checkpoint_"
                           "mismatch",
                           "purge_witness_lineage_"
                           "tail_mismatch") or \
                (wit and _witness_version(
                    wit.get("schema")) < getattr(
                        self, "_witness_floor", 1)):
            # Auto-refresh must never launder checkpoint-
            # mismatch / downgrade evidence: rebinding is
            # the attested write door's call.
            self._purge_witness_owed = \
                "purge_witness_checkpoint_rebind_owed"
            return
        tomb = getattr(self, "_purge_tombstone", {}) or {}
        if not (tomb.get("purged_fps")):
            return
        _cur_ckpt, _ckpt_ok = \
            self._live_checkpoint_state()
        _cur_tail = self._live_tail_hash()
        if not wit or wit.get("schema") != \
                _WITNESS_SCHEMA_V4 or not _ckpt_ok or \
                wit.get("lineage_checkpoint_hash",
                        "") != _cur_ckpt or \
                wit.get("lineage_tail_hash", "") != \
                _cur_tail or \
                (getattr(self,
                         "_witness_bound_tail_hash", "")
                 and getattr(
                     self, "_witness_bound_tail_hash",
                     "") != _cur_tail) or \
                (_cur_ckpt and getattr(
                    self,
                    "_witness_bound_checkpoint_hash",
                    "") != _cur_ckpt):
            # Routine rotation never anchors a checkpoint
            # change unattested (stale/unbound/legacy/
            # forged compaction): attested write rebinds.
            self._purge_witness_owed = \
                "purge_witness_checkpoint_rebind_owed"
            return
        _live_rec, _live_present = \
            _read_witness_file(path)
        if not _live_present or _live_rec is None or \
                _live_rec["witness_hash"] != \
                wit.get("witness_hash"):
            # Deleted/swapped after boot: never silently
            # recreate external evidence.
            self._purge_witness_owed = \
                "purge_witness_missing"
            return
        if wit.get("store_id") == getattr(
                self, "_store_id", "") and \
                wit.get("primary_fp") == \
                tomb.get("primary_fp") and \
                set(wit.get("purged_fps", [])) == set(
                    tomb.get("purged_fps", [])):
            self._purge_witness_owed = ""
            return
        # Persist owed BEFORE the write: a crash between
        # rotation commit and witness write must not
        # lose the refresh obligation.
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('witness_refresh_owed', ?)"
            " ON CONFLICT(key) DO UPDATE SET"
            " value=excluded.value",
            (str(self._now()),))
        self._witness_refresh_owed_persisted = True
        out = self._write_witness_locked(path)
        if out.get("ok"):
            self._purge_witness_owed = ""
        else:
            self._purge_witness_owed = \
                "purge_witness_primary_refresh_owed"
            _log.error(
                "registry: witness refresh after rotation"
                " failed: %s", out.get("error"))

    def _maybe_complete_rotation(self) -> None:
        rot = getattr(self, "_rotation", {}) or {}
        if rot.get("status") != "pending" \
                or rot.get("remaining"):
            return
        if rot.get("to_fp") in self._purged_fps_live():
            self._purge_tombstone_alarm = \
                "purged_salt_reintroduced"
            self._rotation_blocked = \
                "purged_salt_reintroduced"
            _log.error(
                "registry: refusing rotation completion"
                " toward purged salt fp=%s",
                rot.get("to_fp"))
            return
        # Snapshot-empty is not proof: rows minted after the
        # snapshot by old-env/old-code writers arrive
        # untagged (or old-fp) and block completion.
        _target_fp = _salt_fp(self._pending_salt)
        _untagged = self._db.execute(
            "SELECT (SELECT COUNT(*) FROM identities WHERE"
            " phone_hmac<>'' AND phone_salt_fp<>?) +"
            " (SELECT COUNT(*) FROM identity_surfaces WHERE"
            " phone_hmac<>'' AND phone_salt_fp<>?)",
            (_target_fp, _target_fp)).fetchone()[0]
        if _untagged:
            rot["blocked_untagged_rows"] = int(_untagged)
            self._save_rotation_state()
            return
        # Every snapshot HMAC re-attested (or scrubbed):
        # flip primary to the env/file salt.  Legacy salts
        # stay lookup candidates, so a row an old-env
        # process wrote mid-rotation still resolves and
        # rekeys on its next attested sighting.
        self._salt = self._pending_salt or self._salt
        self._salt_source = self._pending_source \
            or self._salt_source
        self._pending_salt = ""
        self._pending_source = ""
        rot["status"] = "complete"
        rot["remaining"] = []
        self._save_rotation_state()
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('phone_salt_fp', ?)"
            " ON CONFLICT(key) DO UPDATE"
            " SET value=excluded.value",
            (_salt_fp(self._salt),))
        # Retire the co-located legacy salt copy now the
        # rotation it blocked is complete.
        self._db.execute(
            "DELETE FROM meta WHERE key='phone_salt'")
        _tomb = self._live_tombstone() or (
            getattr(self, "_purge_tombstone", {}) or {})
        if _tomb:
            _tomb = {k: v for k, v in _tomb.items()
                     if not k.startswith("_")}
            _tomb["purged_fps"] = sorted(
                set(_tomb.get("purged_fps", []) or [])
                | set((getattr(
                    self, "_purge_tombstone", {})
                    or {}).get("purged_fps", [])))
            if _salt_fp(self._salt) in \
                    _tomb["purged_fps"]:
                # Never write primary in purged_fps:
                # that state silences the boot alarm.
                _tomb.pop("primary_fp", None)
            else:
                _tomb["primary_fp"] = \
                    _salt_fp(self._salt)
            _tomb = self._stamp_tombstone(_tomb)
            self._purge_tombstone = _tomb
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(_tomb),))
            self._write_tombstone_sidecar()
        self._refresh_witness_locked()
        _log.warning(
            "registry: phone salt rotation complete; "
            "env/file salt is primary")

    def salt_rotation_status(self) -> dict[str, Any]:
        """Rotation truth without secrets: fingerprints and
        counts only, never salts/digits/HMAC values."""
        with self._lock:
            rot = getattr(self, "_rotation", {}) or {}
            return {
                "ok": True,
                "source": self._salt_source,
                "primary_fp": _salt_fp(self._salt),
                "pending": bool(
                    getattr(self, "_pending_salt", "")),
                "pending_fp": _salt_fp(
                    self._pending_salt)
                if getattr(self, "_pending_salt", "")
                else "",
                "status": rot.get("status", "none"),
                "remaining_distinct_hmacs": len(
                    rot.get("remaining", [])),
                "fingerprint_mismatch": bool(
                    getattr(self, "_salt_fp_mismatch",
                            False)),
                "blocked": getattr(
                    self, "_rotation_blocked", ""),
                "purge_tombstone": {
                    "present": bool(getattr(
                        self, "_purge_tombstone", {})),
                    "at": (getattr(
                        self, "_purge_tombstone", {})
                        or {}).get("at"),
                    "purged_salt_count": len((
                        getattr(self,
                                "_purge_tombstone", {})
                        or {}).get("purged_fps", [])),
                    "primary_fp": (getattr(
                        self, "_purge_tombstone", {})
                        or {}).get("primary_fp", ""),
                    "alarm": getattr(
                        self, "_purge_tombstone_alarm",
                        ""),
                    "reintroduced_fps": list((
                        getattr(self,
                                "_purge_tombstone", {})
                        or {}).get(
                            "_reintroduced_fps", [])),
                    "witness": {
                        "configured": bool(getattr(
                            self, "_purge_witness_path",
                            "")),
                        "present": bool(getattr(
                            self, "_purge_witness",
                            None)),
                        "alarm": getattr(
                            self, "_purge_witness_alarm",
                            ""),
                        "witness_hash": (
                            getattr(self,
                                    "_purge_witness",
                                    None) or {}).get(
                                        "witness_hash",
                                        ""),
                        "store_bound": bool((
                            getattr(self,
                                    "_purge_witness",
                                    None) or {}).get(
                                        "store_id"))
                        and (getattr(
                            self, "_purge_witness",
                            None) or {}).get(
                                "store_id") == getattr(
                                    self, "_store_id", ""),
                        "owed": getattr(
                            self, "_purge_witness_owed",
                            ""),
                        "schema": (getattr(
                            self, "_purge_witness",
                            None) or {}).get("schema", ""),
                        "store_id_malformed": bool(
                            getattr(
                                self,
                                "_store_id_malformed",
                                False)),
                        "store_id_fp": _value_hash(
                            getattr(self, "_store_id",
                                    ""))[:16]
                        if getattr(self, "_store_id",
                                   "") else "",
                        "lineage_depth": len(getattr(
                            self, "_store_lineage",
                            []) or []),
                        "parent_store_id_fp": (
                            _value_hash(_par)[:16]
                            if (_par := (
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [{}])[-1]
                                .get(
                                    "parent_store_id",
                                    "")) else ""),
                        "lineage_kind": (
                            (getattr(
                                self,
                                "_store_lineage",
                                []) or [{}])[-1].get(
                                    "kind", "")),
                        "lineage_malformed": bool(
                            getattr(
                                self,
                                "_store_lineage_"
                                "malformed", False)),
                        "lineage_owed": getattr(
                            self,
                            "_store_lineage_owed", ""),
                        "lineage_compacted_count": len((
                            getattr(
                                self,
                                "_lineage_compaction",
                                None) or {}).get(
                                    "compacted_id_fps",
                                    [])),
                        "lineage_compactions": int((
                            getattr(
                                self,
                                "_lineage_compaction",
                                None) or {}).get(
                                    "compactions", 0)),
                        "lineage_compaction_malformed":
                            bool(getattr(
                                self,
                                "_lineage_compaction_"
                                "malformed", False)),
                        "lineage_total_depth": (
                            len(getattr(
                                self, "_store_lineage",
                                []) or [])
                            + len((getattr(
                                self,
                                "_lineage_compaction",
                                None) or {}).get(
                                    "compacted_id_fps",
                                    []))
                            - (1 if (getattr(
                                self,
                                "_lineage_compaction",
                                None) or {}).get(
                                    "compacted_id_fps")
                               else 0)),
                        "lineage_origin_kind": (
                            (getattr(
                                self,
                                "_lineage_compaction",
                                None) or {}).get(
                                    "origin_kind", "")
                            or ((getattr(
                                self, "_store_lineage",
                                []) or [{}])[0].get(
                                    "kind", ""))),
                        "lineage_at_cap": len(getattr(
                            self, "_store_lineage", [])
                            or []) >= _LINEAGE_CAP,
                        "lineage_checkpoint_hash":
                            _lineage_checkpoint_state(
                                getattr(
                                    self,
                                    "_lineage_compaction",
                                    None),
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [],
                                getattr(
                                    self,
                                    "_lineage_compaction_"
                                    "malformed", False),
                                getattr(
                                    self,
                                    "_store_lineage_"
                                    "malformed",
                                    False))[0],
                        "lineage_checkpoint_consistent":
                            _lineage_checkpoint_state(
                                getattr(
                                    self,
                                    "_lineage_compaction",
                                    None),
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [],
                                getattr(
                                    self,
                                    "_lineage_compaction_"
                                    "malformed", False),
                                getattr(
                                    self,
                                    "_store_lineage_"
                                    "malformed",
                                    False))[1],
                        "witness_checkpoint_hash": (
                            getattr(
                                self,
                                "_purge_witness",
                                None) or {}).get(
                                    "lineage_checkpoint_"
                                    "hash", ""),
                        "witness_floor": getattr(
                            self, "_witness_floor", 1),
                        "witness_floor_malformed": bool(
                            getattr(
                                self,
                                "_witness_floor_"
                                "malformed", False)),
                        "witness_bound_checkpoint_hash":
                            getattr(
                                self,
                                "_witness_bound_"
                                "checkpoint_hash", ""),
                        "lineage_tail_hash":
                            _lineage_tail_hash(
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [])
                            if not getattr(
                                self,
                                "_store_lineage_"
                                "malformed", False)
                            else "",
                        "witness_lineage_tail_hash": (
                            getattr(
                                self,
                                "_purge_witness",
                                None) or {}).get(
                                    "lineage_tail_hash",
                                    ""),
                        "witness_bound_lineage_tail_hash":
                            getattr(
                                self,
                                "_witness_bound_tail_"
                                "hash", ""),
                        "witness_tail_bound": bool(
                            (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "schema") ==
                            _WITNESS_SCHEMA_V4
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "store_id") ==
                            getattr(self,
                                    "_store_id", "")
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "lineage_tail_hash",
                                    "")
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "lineage_tail_hash",
                                    "") ==
                            _lineage_tail_hash(
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [])),
                        "lineage_tail_unbound": not bool(
                            (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "schema") ==
                            _WITNESS_SCHEMA_V4
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "store_id") ==
                            getattr(self,
                                    "_store_id", "")
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "lineage_tail_hash",
                                    "")
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "lineage_tail_hash",
                                    "") ==
                            _lineage_tail_hash(
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [])),
                        "lineage_tail_witness_owed": not bool(
                            (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "schema") ==
                            _WITNESS_SCHEMA_V4
                            and (getattr(
                                self, "_purge_witness",
                                None) or {}).get(
                                    "lineage_tail_hash",
                                    "") ==
                            _lineage_tail_hash(
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [])),
                        "witness_checkpoint_bound": bool(
                            _lineage_checkpoint_state(
                                getattr(
                                    self,
                                    "_lineage_compaction",
                                    None),
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [],
                                getattr(
                                    self,
                                    "_lineage_compaction_"
                                    "malformed", False),
                                getattr(
                                    self,
                                    "_store_lineage_"
                                    "malformed",
                                    False))[1]
                            and (getattr(
                                self,
                                "_purge_witness",
                                None) or {}).get(
                                    "schema") in (
                            _WITNESS_SCHEMA_V3,
                            _WITNESS_SCHEMA_V4)
                            and (getattr(
                                self,
                                "_purge_witness",
                                None) or {}).get(
                                    "store_id") ==
                            getattr(self,
                                    "_store_id", "")
                            and (getattr(
                                self,
                                "_purge_witness",
                                None) or {}).get(
                                    "lineage_checkpoint_"
                                    "hash", "") ==
                            _lineage_checkpoint_state(
                                getattr(
                                    self,
                                    "_lineage_compaction",
                                    None),
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [],
                                getattr(
                                    self,
                                    "_lineage_compaction_"
                                    "malformed", False),
                                getattr(
                                    self,
                                    "_store_lineage_"
                                    "malformed",
                                    False))[0]),
                        "lineage_checkpoint_witness_owed":
                            bool(_lineage_checkpoint_state(
                                getattr(
                                    self,
                                    "_lineage_compaction",
                                    None),
                                getattr(
                                    self,
                                    "_store_lineage",
                                    []) or [],
                                getattr(
                                    self,
                                    "_lineage_compaction_"
                                    "malformed", False),
                                getattr(
                                    self,
                                    "_store_lineage_"
                                    "malformed",
                                    False))[0])
                            and not bool(
                                (getattr(
                                    self,
                                    "_purge_witness",
                                    None) or {}).get(
                                        "schema") in (
                                _WITNESS_SCHEMA_V3,
                                _WITNESS_SCHEMA_V4)
                                and (getattr(
                                    self,
                                    "_purge_witness",
                                    None) or {}).get(
                                        "lineage_"
                                        "checkpoint_hash",
                                        "") ==
                                _lineage_checkpoint_state(
                                    getattr(
                                        self,
                                        "_lineage_"
                                        "compaction",
                                        None),
                                    getattr(
                                        self,
                                        "_store_lineage",
                                        []) or [],
                                    getattr(
                                        self,
                                        "_lineage_"
                                        "compaction_"
                                        "malformed",
                                        False),
                                    getattr(
                                        self,
                                        "_store_lineage_"
                                        "malformed",
                                        False))[0]),
                        "temp_residue": (
                            _witness_temp_residue(
                                Path(getattr(
                                    self,
                                    "_purge_witness_path",
                                    "")).expanduser()
                                .parent,
                                self._now(),
                                _value_hash(str(Path(
                                    getattr(
                                        self,
                                        "_purge_witness_"
                                        "path", ""))
                                    .expanduser()
                                    .parent.resolve()
                                    / Path(getattr(
                                        self,
                                        "_purge_witness_"
                                        "path", ""))
                                    .expanduser().name)
                                    )[:16]
                                if getattr(
                                    self,
                                    "_purge_witness_path",
                                    "") else "")
                            if getattr(
                                self,
                                "_purge_witness_path", "")
                            else {"count": 0,
                                  "legacy_unattributed_"
                                  "count": 0,
                                  "stale_count": 0,
                                  "oldest_age_s": None,
                                  "scan_truncated": False,
                                  "owed": ""}),
                    },
                },
                "started_at": rot.get("started_at"),
                "blocked_untagged_rows": rot.get(
                    "blocked_untagged_rows", 0),
                "legacy_salts_retained": len([
                    v for v in getattr(
                        self, "_legacy_salts", [])
                    if v != self._salt]),
                "remaining_by_source": {
                    str(r[0] or "legacy_unlabelled"):
                    int(r[1]) for r in self._db.execute(
                        "SELECT phone_source, COUNT(*) FROM"
                        " (SELECT phone_source, phone_hmac"
                        " FROM identities WHERE"
                        " phone_hmac<>'' AND"
                        " phone_salt_fp<>? UNION ALL SELECT"
                        " phone_source, phone_hmac FROM"
                        " identity_surfaces WHERE"
                        " phone_hmac<>'' AND"
                        " phone_salt_fp<>?)"
                        " GROUP BY phone_source",
                        (_salt_fp(self._target_salt()),
                         _salt_fp(self._target_salt())))}
                if rot.get("status") == "pending" else {},
            }

    def _dormant_total_locked(
            self, target_fp: str) -> tuple[int, str]:
        """Maintained dormant total + candidate cache.

        Clean counter (dirty=0, this to_fp): total and
        page ids come from dormant_counter /
        dormant_candidate_cache — O(page), no candidate
        enumeration.  Any phone/canonical write to
        identities/identity_surfaces fires a trigger
        setting dirty=1 (DB-level, so old/raw writers
        invalidate too); the next read rebuilds the
        cache in one BEGIN IMMEDIATE transaction —
        O(candidates), named, and only after writes.
        Cache/counter are DB-internal derived state:
        a writer who can tamper them directly can
        already tamper identities; rebuild is the
        remedy and dirty triggers bound staleness to
        writes through the tables themselves."""
        row = self._db.execute(
            "SELECT total, dirty FROM dormant_counter"
            " WHERE to_fp=?", (target_fp,)).fetchone()
        if row is not None and row[1] == 0 and \
                isinstance(row[0], int) and row[0] >= 0:
            # Validate counter vs cache (index-only
            # count): partial restore/tamper must rebuild,
            # never page from a lying total.
            _cached = int(self._db.execute(
                "SELECT COUNT(*) FROM"
                " dormant_candidate_cache WHERE to_fp=?",
                (target_fp,)).fetchone()[0])
            if _cached == int(row[0]):
                return int(row[0]), "maintained_counter"
        # Rebuild atomically: BEGIN IMMEDIATE when no
        # transaction is open (raw writer cannot
        # interleave a phone write between enumeration
        # and dirty=0); SAVEPOINT inside a caller's
        # transaction — a read door must never commit
        # or roll back the caller's partial writes.
        _savepoint = self._db.in_transaction
        self._db.execute(
            "SAVEPOINT dormant_rebuild"
            if _savepoint else "BEGIN IMMEDIATE")
        try:
            # Re-check inside the write transaction: a
            # concurrent rebuild may have cleaned it.
            row = self._db.execute(
                "SELECT total, dirty FROM"
                " dormant_counter WHERE to_fp=?",
                (target_fp,)).fetchone()
            if row is not None and row[1] == 0 and \
                    isinstance(row[0], int) \
                    and row[0] >= 0:
                if _savepoint:
                    self._db.execute(
                        "RELEASE dormant_rebuild")
                else:
                    self._db.commit()
                return int(row[0]), \
                    "maintained_counter"
            self._db.execute(
                "DELETE FROM dormant_candidate_cache")
            self._db.execute(
                "DELETE FROM dormant_counter"
                " WHERE to_fp<>?", (target_fp,))
            self._db.execute(
                "INSERT INTO dormant_candidate_cache"
                "(to_fp, canonical_id)"
                " SELECT ?, canonical_id FROM"
                " (SELECT canonical_id FROM identities"
                "  WHERE phone_hmac<>'' AND"
                "  phone_salt_fp<>?"
                "  UNION SELECT canonical_id FROM"
                "  identity_surfaces WHERE"
                "  phone_hmac<>'' AND"
                "  phone_salt_fp<>?)",
                (target_fp, target_fp, target_fp))
            total = int(self._db.execute(
                "SELECT COUNT(*) FROM"
                " dormant_candidate_cache WHERE to_fp=?",
                (target_fp,)).fetchone()[0])
            self._db.execute(
                "INSERT INTO dormant_counter"
                "(to_fp, total, dirty, rebuilt_at)"
                " VALUES(?,?,0,?)"
                " ON CONFLICT(to_fp) DO UPDATE SET"
                " total=excluded.total, dirty=0,"
                " rebuilt_at=excluded.rebuilt_at",
                (target_fp, total, self._now()))
            if _savepoint:
                self._db.execute(
                    "RELEASE dormant_rebuild")
            else:
                self._db.commit()
        except BaseException:
            if _savepoint:
                self._db.execute(
                    "ROLLBACK TO dormant_rebuild")
                self._db.execute(
                    "RELEASE dormant_rebuild")
            else:
                self._db.rollback()
            raise
        return total, "rebuilt"

    def dormant_phone_candidates(
            self, *, limit: int | None = None,
            offset: int = 0, cursor: str = "") -> dict:
        """Canonicals whose stored phone reps still block
        salt rotation (fp != target), counts/sources/
        last-seen only — never digits/HMACs/surface ids.
        Operator reviews these, then retires per canonical.
        Empty unless a rotation is pending.  ``cursor`` keysets on canonical_id (stable as candidates retire between pages, unlike offset); cursor+offset refuse.  ``total`` counts all current candidates.  ``cursor``
        keysets on canonical_id (stable as candidates
        retire/re-attest between pages, unlike offset);
        cursor+offset refuse.  ``total`` counts all
        current candidates regardless of cursor.
        Enrichment is page-only (batched); total/page
        come from a trigger-invalidated maintained
        counter/cache (clean O(page); rebuild after
        phone writes scans phone rows (fp unindexed),
        named via
        ``total_source``).  ``shared_rep`` counts owners
        at ANY salt era (matching retire_dormant_phone):
        a rotated co-owner still shares the rep value.
        """
        page = self._page_args(limit, offset)
        if page is None:
            return {"ok": False,
                    "error": "invalid_limit_offset"}
        limit, offset = page
        cur = None
        if cursor != "":
            if offset:
                return {"ok": False, "error":
                        "cursor_offset_exclusive"}
            cur = self._decode_cursor(cursor, "dormant")
            if cur is None:
                return {"ok": False,
                        "error": "invalid_cursor"}
        with self._lock:
            self._sync_rotation_state()
            rot = getattr(self, "_rotation", {}) or {}
            if rot.get("status") != "pending" or not \
                    getattr(self, "_pending_salt", ""):
                return {"ok": True, "items": [], "total": 0,
                        "limit": limit, "offset": offset,
                        "next_offset": None,
                        "next_cursor": None,
                        "rotation_status":
                            rot.get("status", "none")}
            if rot.get("to_fp") != _salt_fp(
                    self._pending_salt):
                return {"ok": False,
                        "error":
                            "rotation_direction_elsewhere"}
            target_fp = _salt_fp(self._pending_salt)
            if cur is not None and \
                    cur["to_fp"] != target_fp:
                # Stale cursor from a prior rotation:
                # refuse instead of silently skipping.
                return {"ok": False,
                        "error": "invalid_cursor"}
            # Maintained counter/cache: clean reads page
            # from dormant_candidate_cache (O(page));
            # dirty reads rebuild once (O(candidates),
            # named via total_source).  Enrichment below
            # touches ONLY the page either way.
            total, total_source = \
                self._dormant_total_locked(target_fp)
            if cur is not None:
                page_ids = [str(r[0]) for r in
                    self._db.execute(
                        "SELECT canonical_id FROM"
                        " dormant_candidate_cache"
                        " WHERE to_fp=?"
                        " AND canonical_id > ?"
                        " ORDER BY canonical_id LIMIT ?",
                        (target_fp,
                         cur["canonical_id"],
                         limit + 1))]
                has_more = len(page_ids) > limit
                page_ids = page_ids[:limit]
                nxt = None
            else:
                page_ids = [str(r[0]) for r in
                    self._db.execute(
                        "SELECT canonical_id FROM"
                        " dormant_candidate_cache"
                        " WHERE to_fp=?"
                        " ORDER BY canonical_id"
                        " LIMIT ? OFFSET ?",
                        (target_fp, limit, offset))]
                has_more = offset + len(page_ids) < total
                nxt = offset + len(page_ids)
            page_items = []
            if page_ids:
                _ph = ",".join("?" * len(page_ids))
                rows = self._db.execute(
                    "SELECT canonical_id, phone_source,"
                    " phone_hmac FROM identities WHERE"
                    " phone_hmac<>'' AND phone_salt_fp<>?"
                    f" AND canonical_id IN ({_ph})"
                    " UNION ALL SELECT canonical_id,"
                    " phone_source, phone_hmac FROM"
                    " identity_surfaces WHERE"
                    " phone_hmac<>'' AND phone_salt_fp<>?"
                    f" AND canonical_id IN ({_ph})",
                    (target_fp, *page_ids, target_fp,
                     *page_ids)).fetchall()
                # shared_rep is global: a page rep owned by
                # a non-page canonical still counts.  Query
                # owners of page reps only (phone index).
                _reps = sorted({r["phone_hmac"]
                                for r in rows})
                rep_owners: dict = {}
                if _reps:
                    _rph = ",".join("?" * len(_reps))
                    for r in self._db.execute(
                            "SELECT canonical_id, phone_hmac"
                            " FROM identities WHERE"
                            f" phone_hmac IN ({_rph})"
                            " UNION ALL SELECT canonical_id,"
                            " phone_hmac FROM"
                            " identity_surfaces WHERE"
                            f" phone_hmac IN ({_rph})",
                            (*_reps, *_reps)):
                        rep_owners.setdefault(
                            r["phone_hmac"], set()).add(
                            r["canonical_id"])
                by_canon: dict = {}
                for r in rows:
                    ent = by_canon.setdefault(
                        r["canonical_id"],
                        {"canonical_id":
                             r["canonical_id"],
                         "rows": 0, "sources": {},
                         "shared_rep": False})
                    ent["rows"] += 1
                    src = r["phone_source"] or \
                        "legacy_unlabelled"
                    ent["sources"][src] = \
                        ent["sources"].get(src, 0) + 1
                    if len(rep_owners.get(
                            r["phone_hmac"], ())) > 1:
                        ent["shared_rep"] = True
                # Batch enrichment for the page only:
                # last-seen / merged / memberships /
                # opt-out in 4 grouped queries total.
                _seen = {str(r[0]): r[1] for r in
                    self._db.execute(
                        "SELECT canonical_id,"
                        " MAX(last_seen_at) FROM"
                        " identity_surfaces WHERE"
                        f" canonical_id IN ({_ph})"
                        " GROUP BY canonical_id",
                        page_ids)}
                _merged = {str(r[0]): str(r[1] or "")
                    for r in self._db.execute(
                        "SELECT canonical_id, merged_into"
                        " FROM identities WHERE"
                        f" canonical_id IN ({_ph})",
                        page_ids)}
                _present = {str(r[0]): int(r[1]) for r in
                    self._db.execute(
                        "SELECT canonical_id, COUNT(*)"
                        " FROM memberships WHERE"
                        f" canonical_id IN ({_ph})"
                        " AND status='present'"
                        " GROUP BY canonical_id",
                        page_ids)}
                _opted = {str(r[0]) for r in
                    self._db.execute(
                        "SELECT DISTINCT canonical_id FROM"
                        " identity_optouts WHERE"
                        f" canonical_id IN ({_ph})",
                        page_ids)}
                for cid in page_ids:
                    ent = by_canon.get(cid)
                    if ent is None:
                        continue
                    ent["last_surface_seen_at"] = \
                        _seen.get(cid)
                    ent["merged_into"] = \
                        _merged.get(cid, "")
                    ent["present_memberships"] = \
                        _present.get(cid, 0)
                    ent["opted_out"] = cid in _opted
                    page_items.append(ent)
            next_cursor = self._encode_cursor({
                "v": 1, "kind": "dormant",
                "to_fp": target_fp,
                "canonical_id": page_ids[-1]}) \
                if has_more and page_ids else None
            return {"ok": True, "items": page_items,
                    "total": total,
                    "total_source": total_source,
                    "limit": limit,
                    "offset": offset,
                    "next_offset":
                        nxt if nxt is not None
                        and nxt < total else None,
                    "next_cursor": next_cursor,
                    "rotation_status": "pending"}

    def retire_dormant_phone(
            self, canonical_id: str, *, attestor: str,
            confirm: bool = False,
            allow_active: bool = False,
            expected_rows: int | None = None) -> dict:
        """Operator retire of a dormant number blocking
        salt rotation, exact canonical only (never follows
        merged_into — a merged-away row is its own target).
        Dry-run preview unless ``confirm=True``;
        ``expected_rows`` binds confirm to the previewed
        row count (drift refuses preview_stale).  Present
        memberships require ``allow_active=True``.
        Non-JID reps clear (phone joins stop until a later
        sighting re-mints under target); reps backed by a
        WhatsApp phone-JID surface REKEY from the surface
        digits instead of clearing — clearing would split
        the person and re-mint on next reconcile anyway.
        Shared reps act only here; other owners still
        block, named.  Audited counts/sources only."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            self._sync_rotation_state()
            rot = getattr(self, "_rotation", {}) or {}
            if rot.get("status") != "pending" or not \
                    getattr(self, "_pending_salt", ""):
                return {"ok": False,
                        "error": "no_pending_rotation",
                        "rotation_status":
                            rot.get("status", "none")}
            if getattr(self, "_rotation_blocked", ""):
                return {"ok": False,
                        "error": "rotation_blocked",
                        "blocked": self._rotation_blocked}
            if rot.get("to_fp") != _salt_fp(
                    self._pending_salt):
                return {"ok": False,
                        "error":
                            "rotation_direction_elsewhere"}
            live = str(canonical_id or "")
            row = self._db.execute(
                "SELECT merged_into FROM identities WHERE"
                " canonical_id=?", (live,)).fetchone()
            if row is None:
                return {"ok": False,
                        "error": "unknown_canonical"}
            aliases = {live} | {str(r[0]) for r in
                self._db.execute(
                    "SELECT canonical_id FROM identities"
                    " WHERE merged_into=?", (live,))}
            if row["merged_into"]:
                aliases.add(str(row["merged_into"]))
            for _plan in self._db.execute(
                    "SELECT candidates_json FROM"
                    " removal_plans WHERE"
                    " status='executing'"):
                try:
                    _cands = json.loads(_plan[0] or "[]")
                except (TypeError, ValueError):
                    _cands = None
                if isinstance(_cands, list):
                    _hit = bool(aliases & {
                        str(c) for c in _cands})
                else:
                    _hit = any(a in str(_plan[0] or "")
                               for a in aliases)
                if _hit:
                    return {"ok": False,
                            "error": "identity_in_executing_"
                                     "removal_plan"}
            present = int(self._db.execute(
                "SELECT COUNT(*) FROM memberships WHERE"
                " canonical_id=? AND status='present'",
                (live,)).fetchone()[0])
            opted_out = bool(self._db.execute(
                "SELECT 1 FROM identity_optouts WHERE"
                " canonical_id=? LIMIT 1",
                (live,)).fetchone())
            target_fp = _salt_fp(self._pending_salt)
            reps = self._db.execute(
                "SELECT phone_hmac, phone_source FROM"
                " identities WHERE canonical_id=? AND"
                " phone_hmac<>'' AND phone_salt_fp<>?"
                " UNION ALL SELECT phone_hmac, phone_source"
                " FROM identity_surfaces WHERE"
                " canonical_id=? AND phone_hmac<>'' AND"
                " phone_salt_fp<>?",
                (live, target_fp, live, target_fp)).fetchall()
            sources: dict = {}
            for r in reps:
                src = r["phone_source"] or \
                    "legacy_unlabelled"
                sources[src] = sources.get(src, 0) + 1
            rep_values = {r["phone_hmac"] for r in reps}
            shared = any(self._db.execute(
                "SELECT 1 FROM identities WHERE"
                " phone_hmac=? AND canonical_id<>?"
                " UNION ALL SELECT 1 FROM identity_surfaces"
                " WHERE phone_hmac=? AND canonical_id<>?"
                " LIMIT 1", (v, live, v, live)).fetchone()
                for v in rep_values)
            # JID-backed reps: digits recoverable from a
            # phone-JID surface of THIS canonical.
            jid_reps = {}
            for r in self._db.execute(
                    "SELECT surface_user_id FROM"
                    " identity_surfaces WHERE canonical_id=?"
                    " AND platform='whatsapp'", (live,)):
                sid = str(r[0])
                if _whatsapp_id_kind(sid) != "phone_jid":
                    continue
                digits = strong_phone_digits(
                    sid, platform_jid=True)
                if not digits:
                    continue
                for salt in self._candidate_salts():
                    cand = self._hmac_digits(salt, digits)
                    if cand in rep_values:
                        jid_reps[cand] = digits
            if opted_out:
                jid_reps = {}
            preview = {"ok": True, "canonical_id": live,
                       "merged_into":
                           str(row["merged_into"] or ""),
                       "present_memberships": present,
                       "opted_out": opted_out,
                       "rows_to_clear": len(reps),
                       "distinct_reps": len(rep_values),
                       "jid_backed_reps": len(jid_reps),
                       "sources": sources,
                       "shared_rep": bool(shared),
                       "dry_run": not confirm}
            if not reps:
                preview["already_retired"] = True
                return preview
            if not confirm:
                return preview
            if expected_rows is not None and \
                    expected_rows != len(reps):
                return {"ok": False,
                        "error": "preview_stale",
                        "rows_to_clear": len(reps)}
            if present and not allow_active:
                return {"ok": False,
                        "error":
                            "active_canonical_override_owed",
                        "present_memberships": present}
            now = self._now()
            rekeyed = 0
            for cand, digits in jid_reps.items():
                target = self._hmac_digits(
                    self._pending_salt, digits)
                for table in ("identities",
                              "identity_surfaces"):
                    rekeyed += self._db.execute(
                        f"UPDATE {table} SET phone_hmac=?,"
                        " phone_salt_fp=? WHERE"
                        " canonical_id=? AND phone_hmac=?",
                        (target, target_fp, live,
                         cand)).rowcount
            cleared = 0
            for table in ("identities",
                          "identity_surfaces"):
                cleared += self._db.execute(
                    f"UPDATE {table} SET phone_hmac='',"
                    " phone_source='', phone_salt_fp=''"
                    " WHERE canonical_id=? AND"
                    " phone_hmac<>'' AND phone_salt_fp<>?",
                    (live, target_fp)).rowcount
            self._db.execute(
                "INSERT INTO phone_retirements(canonical_id,"
                " attestor, rows_cleared, sources_json, at)"
                " VALUES(?,?,?,?,?)",
                (live, attestor, cleared,
                 json.dumps({**sources,
                             "_rekeyed_rows": rekeyed}),
                 now))
            persisted = self._load_rotation_state()
            if persisted.get("status") == "pending":
                self._rotation = persisted
                present_reps = {str(r[0]) for r in
                    self._db.execute(
                        "SELECT phone_hmac FROM identities"
                        " WHERE phone_hmac<>'' UNION SELECT"
                        " phone_hmac FROM identity_surfaces"
                        " WHERE phone_hmac<>''")}
                self._rotation["remaining"] = [
                    v for v in self._rotation.get(
                        "remaining", [])
                    if v in present_reps]
                self._rotation["retired_rows"] = int(
                    self._rotation.get(
                        "retired_rows", 0)) + cleared
                self._save_rotation_state()
                self._maybe_complete_rotation()
            self._db.commit()
            preview.update({
                "dry_run": False, "rows_cleared": cleared,
                "rows_rekeyed": rekeyed,
                "rotation_status": (
                    getattr(self, "_rotation", {}) or {}
                ).get("status", "none")})
            return preview

    def purge_legacy_salts(
            self, *, attestor: str,
            confirm: bool = False) -> dict:
        """Post-completion purge of legacy phone salts:
        ``.legacy`` file, co-located meta copy, differing
        salt file (rewritten to primary), in-memory
        secondaries.  Dry-run unless ``confirm=True``;
        confirm attests every replica runs the current
        primary (env/file) — an old-env replica would lose
        its lookup salt, which is exactly the point, but
        only once the operator says none remain.
        Refuses while rotation pending/blocked, while any
        stored rep is not target-fp tagged, while *_PREV
        env is still set (next boot would re-add it), or
        on fingerprint mismatch.  Audited by fingerprint
        in meta; idempotent."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            self._sync_rotation_state()
            rot = getattr(self, "_rotation", {}) or {}
            if rot.get("status") == "pending":
                return {"ok": False,
                        "error": "rotation_pending"}
            if getattr(self, "_rotation_blocked", "") \
                    and self._rotation_blocked not in (
                        "purged_salt_reintroduced",
                        "purge_tombstone_mismatch",
                        "purged_salt_rows_present",
                        "purge_witness_tombstone_missing",
                        "purge_witness_missing",
                        "purge_witness_malformed",
                        "purge_witness_not_external"):
                # Tombstone-alarm blocks are purgeable:
                # re-purging is the remedy.  Malformed
                # tombstone still refuses (ack first).
                return {"ok": False,
                        "error": "rotation_blocked",
                        "blocked": self._rotation_blocked}
            if getattr(self, "_salt_fp_mismatch", False):
                return {"ok": False,
                        "error": "fingerprint_mismatch"}
            if rot.get("status") == "complete" and \
                    rot.get("to_fp") != _salt_fp(self._salt):
                # Replica still on the old primary: purging
                # would rewrite the salt file backwards.
                return {"ok": False,
                        "error":
                            "rotation_target_not_primary"}
            if getattr(self, "_resolved_salt_source", "") \
                    in ("legacy_colocated",
                        "ephemeral_unpersisted"):
                # Primary itself is not persisted outside
                # the store/process; meta may hold the only
                # copy.  Separation first, purge after.
                return {"ok": False,
                        "error": "primary_not_separated",
                        "source": getattr(
                            self, "_resolved_salt_source",
                            "")}
            if (os.environ.get(
                    "NM_MEMBER_REGISTRY_PHONE_SALT_PREV")
                    or "").strip():
                return {"ok": False,
                        "error": "prev_env_still_set"}
            primary_fp = _salt_fp(self._salt)
            untagged = int(self._db.execute(
                "SELECT (SELECT COUNT(*) FROM identities"
                " WHERE phone_hmac<>'' AND"
                " phone_salt_fp<>?) + (SELECT COUNT(*)"
                " FROM identity_surfaces WHERE"
                " phone_hmac<>'' AND phone_salt_fp<>?)",
                (primary_fp, primary_fp)).fetchone()[0])
            if untagged:
                return {"ok": False,
                        "error": "non_primary_rows_present",
                        "rows": untagged}
            legacy_fps = sorted({
                _salt_fp(v) for v in getattr(
                    self, "_legacy_salts", [])
                if v and v != self._salt})
            meta_legacy = bool(self._db.execute(
                "SELECT 1 FROM meta WHERE key='phone_salt'"
            ).fetchone())
            _pv_ckpt, _pv_ok = \
                self._live_checkpoint_state()
            _pv_wit = getattr(
                self, "_purge_witness", None) or {}
            preview = {"ok": True, "dry_run": not confirm,
                       "legacy_salt_fps": legacy_fps,
                       "meta_legacy_present": meta_legacy,
                       "primary_fp": primary_fp,
                       "witness_schema": _pv_wit.get(
                           "schema", ""),
                       "witness_checkpoint_hash":
                           _pv_wit.get(
                               "lineage_checkpoint_"
                               "hash", ""),
                       "current_checkpoint_hash": _pv_ckpt,
                       "checkpoint_consistent": _pv_ok,
                       "witness_lineage_tail_hash":
                           _pv_wit.get(
                               "lineage_tail_hash", ""),
                       "current_lineage_tail_hash":
                           self._live_tail_hash(),
                       "one_way_witness_schema":
                           _WITNESS_SCHEMA_V4}
            if not confirm:
                return preview
            # Witness preflight BEFORE destroying salts:
            # a configured witness path that cannot be
            # written/superseded refuses the purge named,
            # instead of purging then owing forever.
            _wpath_pre = (os.environ.get(_WITNESS_ENV)
                          or "").strip()
            if _wpath_pre:
                _pre = self._witness_preflight(_wpath_pre)
                if not _pre.get("ok"):
                    return {"ok": False,
                            "error":
                                "witness_preflight_failed",
                            "witness": _pre}
            _filed_before = ""
            try:
                with open(getattr(
                        self, "_salt_file_path",
                        str(self._path) + ".phone-salt"),
                        encoding="ascii") as _fh:
                    _cand = _fh.read(4096).strip()
                if 32 <= len(_cand) <= 128 and all(
                        c in "0123456789abcdef"
                        for c in _cand):
                    _filed_before = _cand
            except OSError:
                _filed_before = ""
            out = _purge_salt_files(
                getattr(self, "_salt_file_path",
                        str(self._path) + ".phone-salt"),
                self._salt)
            if not out.get("ok"):
                return {"ok": False,
                        "error": out.get(
                            "error", "purge_failed")}
            self._db.execute(
                "DELETE FROM meta WHERE key='phone_salt'")
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps({
                    "at": self._now(),
                    "attestor": attestor,
                    "primary_fp": primary_fp,
                    "purged_fps": sorted({
                        v for v in (
                            legacy_fps
                            + out.get("purged_fps", [])
                            + list((getattr(
                                self, "_purge_tombstone",
                                {}) or {}).get(
                                    "purged_fps", []))
                            + list(self._live_tombstone(
                                ).get("purged_fps", [])
                                or [])
                            + [rot.get("from_fp", "")]
                            + [_salt_fp(_filed_before)]
                            if _filed_before else
                            legacy_fps
                            + out.get("purged_fps", [])
                            + list((getattr(
                                self, "_purge_tombstone",
                                {}) or {}).get(
                                    "purged_fps", []))
                            + list(self._live_tombstone(
                                ).get("purged_fps", [])
                                or [])
                            + [rot.get("from_fp", "")])
                        if v and v != primary_fp}),
                    "salt_file_rewritten": bool(
                        out.get("salt_file_rewritten")),
                    "witness_min_schema":
                        self._live_witness_floor(),
                    **({"witness_bound_checkpoint_hash":
                        self._witness_bound_checkpoint_hash}
                       if _hash64_ok(getattr(
                           self,
                           "_witness_bound_"
                           "checkpoint_hash", ""))
                       else {}),
                    **({"witness_bound_lineage_tail_hash":
                        self._witness_bound_tail_hash}
                       if _hash64_ok(getattr(
                           self,
                           "_witness_bound_tail_hash",
                           ""))
                       else {}),
                }),))
            self._db.commit()
            self._legacy_salts = [
                v for v in getattr(
                    self, "_legacy_salts", [])
                if v == self._salt]
            _tomb_now = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='legacy_salt_purge'").fetchone()
            try:
                self._purge_tombstone = json.loads(
                    _tomb_now[0]) if _tomb_now else {}
            except (TypeError, ValueError):
                self._purge_tombstone = {}
            self._purge_tombstone_alarm = (
                getattr(self,
                        "_purge_witness_alarm", "")
                if getattr(self,
                           "_purge_witness_alarm", "")
                in ("purge_witness_checkpoint_mismatch",
                    "purge_witness_lineage_tail_mismatch")
                else "")
            if getattr(self, "_rotation_blocked", "") \
                    in ("purged_salt_reintroduced",
                        "purge_tombstone_malformed",
                        "purge_tombstone_mismatch",
                        "purged_salt_rows_present",
                        "purge_witness_tombstone_missing",
                        "purge_witness_missing",
                        "purge_witness_malformed",
                        "purge_witness_not_external"):
                self._rotation_blocked = ""
            self._write_tombstone_sidecar()
            # Auto-write the external witness when the
            # operator configured a path: purge is exactly
            # when the record must leave this directory.
            # Failure is named owed, never silent.
            _wpath = (os.environ.get(_WITNESS_ENV)
                      or "").strip()
            if _wpath:
                _wout = self._write_witness_locked(_wpath)
                preview["witness"] = _wout
                if _wout.get("ok"):
                    self._purge_witness_alarm = ""
                else:
                    preview["witness_owed"] = \
                        "external_witness_write_failed"
            preview.update({
                "dry_run": False,
                "legacy_salts_purged": out.get(
                    "legacy_salts_purged", 0),
                "salt_file_rewritten": bool(
                    out.get("salt_file_rewritten"))})
            return preview

    # -- external purge witness doors ----------------------

    def _live_witness_floor(self) -> int:
        """Floor never lowers: cached, meta and tombstone
        all vote, highest wins (another process may have
        raised it since boot)."""
        floor = max(1, getattr(
            self, "_witness_floor", 1))
        row = self._db.execute(
            "SELECT value FROM meta WHERE"
            " key='witness_min_schema'").fetchone()
        for v in (row[0] if row else None,
                  self._live_tombstone().get(
                      "witness_min_schema")):
            if isinstance(v, str) and v.strip().isdigit():
                v = int(v)
            if isinstance(v, int) and not isinstance(
                    v, bool) and v >= 1:
                floor = max(floor, min(v, 4))
        self._witness_floor = floor
        return floor

    def _stamp_tombstone(self, tomb: dict) -> dict:
        """Every tombstone writer stamps floor + bound
        checkpoint: a rewrite must never drop the
        downgrade/bound-ever evidence (sidecar included
        via _write_tombstone_sidecar)."""
        tomb = dict(tomb)
        existing = tomb.get("witness_min_schema")
        if isinstance(existing, str) and \
                existing.strip().isdigit():
            existing = int(existing)
        tomb["witness_min_schema"] = max(
            self._live_witness_floor(),
            existing if isinstance(existing, int)
            and not isinstance(existing, bool) else 1)
        bound = getattr(
            self, "_witness_bound_checkpoint_hash", "")
        if _hash64_ok(bound):
            tomb["witness_bound_checkpoint_hash"] = bound
        bound_tail = getattr(
            self, "_witness_bound_tail_hash", "")
        if _hash64_ok(bound_tail):
            tomb["witness_bound_lineage_tail_hash"] = \
                bound_tail
        else:
            # Identity change reset the bound tail:
            # a parent chain hash must not ride into
            # the fork as this store's bound evidence.
            tomb.pop(
                "witness_bound_lineage_tail_hash", None)
        return tomb

    def _persist_bound_checkpoint(self, ckpt: str) -> None:
        if not _hash64_ok(ckpt):
            return
        self._witness_bound_checkpoint_hash = ckpt
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('witness_bound_checkpoint_hash', ?)"
            " ON CONFLICT(key) DO UPDATE SET"
            " value=excluded.value", (ckpt,))
        tomb = self._live_tombstone()
        if tomb.get("purged_fps"):
            tomb = self._stamp_tombstone(tomb)
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(tomb),))
            self._purge_tombstone = tomb
        self._db.commit()
        if tomb.get("purged_fps"):
            self._write_tombstone_sidecar()

    def _persist_bound_tail(self, tail: str) -> None:
        if not _hash64_ok(tail):
            return
        self._witness_bound_tail_hash = tail
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('witness_bound_lineage_tail_hash', ?)"
            " ON CONFLICT(key) DO UPDATE SET"
            " value=excluded.value", (tail,))
        tomb = self._live_tombstone()
        if tomb.get("purged_fps"):
            tomb = self._stamp_tombstone(tomb)
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(tomb),))
            self._purge_tombstone = tomb
        self._db.commit()
        if tomb.get("purged_fps"):
            self._write_tombstone_sidecar()

    def _live_tail_hash(self) -> str:
        """Full-chain hash from live meta; '' when the
        lineage is absent/malformed or its tail does not
        name this store (minting then refuses)."""
        _lrow = self._db.execute(
            "SELECT value FROM meta WHERE"
            " key='registry_store_lineage'").fetchone()
        if _lrow is None:
            return ""
        lineage = _parse_lineage(str(_lrow[0]))
        if not lineage or lineage[-1]["store_id"] != \
                getattr(self, "_store_id", ""):
            return ""
        return _lineage_tail_hash(lineage)

    def _live_checkpoint_state(self):
        """(hash, consistent) from live meta, not cache:
        another process may have compacted since boot and
        a witness minted from cache would bind a stale
        checkpoint as current."""
        _lrow = self._db.execute(
            "SELECT value FROM meta WHERE"
            " key='registry_store_lineage'").fetchone()
        _crow = self._db.execute(
            "SELECT value FROM meta WHERE key="
            "'registry_store_lineage_compaction'"
        ).fetchone()
        lineage, lin_bad = [], False
        if _lrow is not None:
            lineage = _parse_lineage(str(_lrow[0]))
            if lineage is None:
                lineage, lin_bad = [], True
        comp, comp_bad = None, False
        if _crow is not None:
            comp = _parse_lineage_compaction(
                str(_crow[0]))
            if comp is None:
                comp_bad = True
        return _lineage_checkpoint_state(
            comp, lineage, comp_bad, lin_bad)

    def purge_witness_record(self) -> dict:
        """Closed witness record for the current tombstone,
        to keep OUTSIDE the registry directory.  Fingerprints
        only.  Refuses when no tombstone/purged fps exist —
        a witness of nothing would alarm every fresh store
        it is presented to."""
        with self._lock:
            tomb = self._live_tombstone() or dict(
                getattr(self, "_purge_tombstone", {})
                or {})
            _raw_fps = tomb.get("purged_fps", []) or []
            if not isinstance(_raw_fps, list) or not all(
                    _fp_ok(v) for v in _raw_fps):
                return {"ok": False,
                        "error": "tombstone_malformed"}
            # Union live + in-memory + same-store loaded
            # witness: a partial rollback shrinking the
            # live tombstone must never let a refresh/
            # supersede drop witness-only fps from the
            # external evidence.
            _fps_set = set(_raw_fps)
            _mem = getattr(self, "_purge_tombstone",
                           {}) or {}
            _fps_set |= {v for v in
                         _mem.get("purged_fps", []) or []
                         if _fp_ok(v)}
            _wit = getattr(self, "_purge_witness",
                           None) or {}
            if _wit.get("store_id") == getattr(
                    self, "_store_id", ""):
                _fps_set |= set(
                    _wit.get("purged_fps", []))
            fps = sorted(_fps_set)
            if not fps:
                return {"ok": False,
                        "error": "no_purge_tombstone"}
            if len(fps) > 64:
                return {"ok": False,
                        "error": "tombstone_fps_over_cap"}
            # Primary is the CURRENT salt, never a stale
            # tombstone primary from before a rotation.
            primary = _salt_fp(self._salt)
            if primary in fps or not _fp_ok(primary):
                return {"ok": False,
                        "error":
                            "tombstone_primary_invalid"}
            at = tomb.get("at")
            if isinstance(at, bool) or not isinstance(
                    at, (int, float)) or at != at \
                    or not 0 <= at <= 253402300799:
                at = self._now()
            store_id = getattr(self, "_store_id", "")
            if not _store_id_ok(store_id):
                return {"ok": False,
                        "error": "store_id_invalid"}
            _lrow = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_lineage'").fetchone()
            _lin = _parse_lineage(str(_lrow[0])) \
                if _lrow else None
            if not _lin or _lin[-1]["store_id"] != \
                    store_id:
                return {"ok": False,
                        "error": "store_lineage_mismatch",
                        "repair_door":
                            "repair_store_lineage"}
            _crow = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            _comp = _parse_lineage_compaction(
                str(_crow[0])) if _crow else None
            _ckpt, _ckpt_ok = \
                _lineage_checkpoint_state(
                    _comp, _lin,
                    compaction_malformed=bool(
                        _crow and _comp is None))
            if not _ckpt_ok:
                # Compaction record / checkpoint head pair
                # is broken: binding either side as truth
                # would anchor forgery.  Repair door first.
                return {"ok": False,
                        "error": "lineage_checkpoint_"
                                 "inconsistent",
                        "repair_door":
                            "repair_store_lineage"}
            _tail = _lineage_tail_hash(_lin)
            if not _hash64_ok(_tail):
                return {"ok": False,
                        "error": "store_lineage_mismatch",
                        "repair_door":
                            "repair_store_lineage"}
            rec = {"schema": _WITNESS_SCHEMA_V4,
                   "purged_fps": fps,
                   "primary_fp": primary, "at": at,
                   "store_id": store_id,
                   "lineage_checkpoint_hash": _ckpt,
                   "lineage_tail_hash": _tail}
            rec["witness_hash"] = _witness_hash(
                fps, primary, at, store_id,
                _WITNESS_SCHEMA_V4, _ckpt, _tail)
            return {"ok": True, "witness": rec,
                    "keep_outside_registry_dir": True}

    def _witness_preflight(self, path: str) -> dict:
        """Can a witness be written/superseded at path?
        External, regular-or-absent, and any existing
        record is either the one this process loaded
        (auto-supersede on next purge) or refuses."""
        try:
            target = Path(path).expanduser()
            parent = target.parent.resolve()
            db_dir = Path(self._path).expanduser() \
                .parent.resolve()
        except (OSError, RuntimeError):
            return {"ok": False,
                    "error": "witness_path_invalid"}
        if parent == db_dir or str(parent).startswith(
                str(db_dir) + os.sep):
            return {"ok": False,
                    "error": "witness_must_be_external"}
        if target.is_symlink():
            return {"ok": False,
                    "error": "witness_path_symlink"}
        if not self._live_tail_hash():
            # No mintable tail (lineage absent/malformed/
            # tail-id mismatch): purge must not destroy
            # salts when no witness could bind the result.
            return {"ok": False,
                    "error": "store_lineage_mismatch",
                    "repair_door": "repair_store_lineage"}
        _pf_ckpt, _pf_ok = self._live_checkpoint_state()
        if not _pf_ok:
            # Purge must not destroy salts while the
            # checkpoint pair is broken and no witness
            # binding the result could be minted.
            return {"ok": False,
                    "error": "lineage_checkpoint_"
                             "inconsistent",
                    "repair_door": "repair_store_lineage"}
        rec, present = _read_witness_file(str(target))
        if present and rec is not None and \
                _witness_version(rec["schema"]) < \
                self._live_witness_floor():
            return {"ok": False,
                    "error": "purge_witness_downgrade",
                    "existing_witness_hash":
                        rec["witness_hash"],
                    "rebind_door": "write_purge_witness"}
        if present and rec is not None and \
                rec.get("store_id") == getattr(
                    self, "_store_id", ""):
            _cur_ckpt, _ckpt_ok = \
                self._live_checkpoint_state()
            _rec_ckpt = rec.get(
                "lineage_checkpoint_hash", "")
            _cur_tail = self._live_tail_hash()
            _rec_tail = rec.get("lineage_tail_hash", "")
            if rec["schema"] == _WITNESS_SCHEMA_V4 \
                    and _rec_tail != _cur_tail:
                return {"ok": False,
                        "error": "purge_witness_lineage_"
                                 "tail_mismatch",
                        "existing_witness_hash":
                            rec["witness_hash"],
                        "current_lineage_tail_hash":
                            _cur_tail,
                        "rebind_door":
                            "write_purge_witness"}
            if _rec_ckpt != _cur_ckpt or not _ckpt_ok:
                return {"ok": False,
                        "error": "purge_witness_"
                                 "checkpoint_mismatch"
                        if _rec_ckpt else
                        "purge_witness_checkpoint_stale",
                        "existing_witness_hash":
                            rec["witness_hash"],
                        "current_checkpoint_hash":
                            _cur_ckpt,
                        "rebind_door":
                            "write_purge_witness"}
        if present and rec is None:
            _minfo, _ = _malformed_witness_info(
                str(target))
            return {"ok": False,
                    "error": "purge_witness_malformed",
                    "malformed_hash": (_minfo or {}).get(
                        "malformed_hash", ""),
                    "malformed_size": (_minfo or {}).get(
                        "size"),
                    "supersede_door":
                        "supersede_malformed_purge_"
                        "witness"}
        if present:
            if rec.get("store_id") and \
                    rec["store_id"] != getattr(
                        self, "_store_id", ""):
                return {"ok": False,
                        "error":
                            "purge_witness_store_mismatch",
                        "existing_witness_hash":
                            rec["witness_hash"]}
            loaded = (getattr(self, "_purge_witness",
                              None) or {}).get(
                                  "witness_hash", "")
            if rec["witness_hash"] != loaded:
                return {"ok": False,
                        "error":
                            "witness_exists_different",
                        "existing_witness_hash":
                            rec["witness_hash"]}
        return {"ok": True}

    def _witness_written_locked(
            self, rec, target, clear_alarms=True):
        """Bookkeeping after a verified store-bound
        witness write: floor, owed/alarm clear.  Only a
        write to the CONFIGURED path (clear_alarms) may
        clear configured owed/alarm or persisted owed;
        an arbitrary-path record must not mask a stale/
        mismatch configured witness."""
        _configured = getattr(
            self, "_purge_witness_path", "")
        if clear_alarms or not _configured:
            self._purge_witness = rec
            self._purge_witness_path = str(target)
        self._witness_floor = max(
            4, self._live_witness_floor())
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('witness_min_schema', ?)"
            " ON CONFLICT(key) DO UPDATE SET"
            " value=excluded.value",
            (str(self._witness_floor),))
        self._db.commit()
        if rec.get("lineage_checkpoint_hash"):
            self._persist_bound_checkpoint(
                rec["lineage_checkpoint_hash"])
        if rec.get("lineage_tail_hash"):
            self._persist_bound_tail(
                rec["lineage_tail_hash"])
        if not clear_alarms and _configured:
            return
        self._db.execute(
            "DELETE FROM meta WHERE"
            " key='witness_refresh_owed'")
        self._db.execute(
            "DELETE FROM meta WHERE"
            " key='witness_remint_owed'")
        self._witness_remint_owed_persisted = False
        self._witness_refresh_owed_persisted = False
        self._purge_witness_owed = ""
        # Floor/owed-clear must survive close/crash.
        self._db.commit()
        if clear_alarms and getattr(
                self, "_purge_witness_alarm", "") in (
                "purge_witness_missing",
                "purge_witness_malformed",
                "purge_witness_store_mismatch",
                "purge_witness_downgrade",
                "purge_witness_checkpoint_mismatch",
                "purge_witness_lineage_tail_mismatch",
                "purge_witness_tombstone_missing"):
            self._purge_witness_alarm = ""
            if getattr(self, "_purge_tombstone_alarm",
                       "") in (
                    "purge_witness_missing",
                    "purge_witness_malformed",
                    "purge_witness_checkpoint_mismatch",
                    "purge_witness_lineage_tail_mismatch",
                    "purge_witness_tombstone_missing"):
                self._purge_tombstone_alarm = ""
            if getattr(self, "_rotation_blocked", "") in (
                    "purge_witness_missing",
                    "purge_witness_malformed",
                    "purge_witness_checkpoint_mismatch",
                    "purge_witness_lineage_tail_mismatch",
                    "purge_witness_tombstone_missing"):
                self._rotation_blocked = ""

    def _write_witness_locked(
            self, path: str,
            expected_existing_witness_hash: str = "",
            expected_malformed_witness_hash: str = "",
            expected_current_checkpoint_hash: str = "",
            expected_current_lineage_tail_hash: str = "",
            checkpoint_change_attested: bool = False
            ) -> dict:
        """Caller holds lock.  Witness must live outside the
        registry directory (same-dir dies in the rollback
        it exists to detect); never overwrites a differing
        record (an older witness is evidence, not trash);
        identical rewrite is idempotent.  0600, fsync."""
        rec_out = self.purge_witness_record()
        if not rec_out.get("ok"):
            return rec_out
        rec = rec_out["witness"]
        try:
            _raw_target = Path(path).expanduser()
            parent = _raw_target.parent.resolve()
            # Land on resolved-parent/name everywhere:
            # an unresolved parent component swapped
            # after the external check must not redirect
            # temp/replace into the registry tree.
            target = parent / _raw_target.name
            db_dir = Path(self._path).expanduser() \
                .parent.resolve()
        except (OSError, RuntimeError):
            return {"ok": False,
                    "error": "witness_path_invalid"}
        if parent == db_dir or str(parent).startswith(
                str(db_dir) + os.sep):
            # Inside the registry dir tree: a directory
            # rollback would take the witness too.
            return {"ok": False,
                    "error": "witness_must_be_external"}
        if target.is_symlink():
            return {"ok": False,
                    "error": "witness_path_symlink"}
        # Evidence-drop guard: writing a fresh record
        # while a loaded witness (any store) carries fps
        # or a bound checkpoint this record drops must
        # name that record's exact hash (import-first is
        # the alternative), never silently orphan it.
        _loaded_wit = getattr(
            self, "_purge_witness", None) or {}
        if _loaded_wit and (
                not set(_loaded_wit.get(
                    "purged_fps", [])) <= set(
                        rec["purged_fps"])
                or (_loaded_wit.get(
                    "lineage_checkpoint_hash")
                    and _loaded_wit[
                        "lineage_checkpoint_hash"]
                    != rec["lineage_checkpoint_hash"])
                or (_loaded_wit.get("lineage_tail_hash")
                    and _loaded_wit[
                        "lineage_tail_hash"]
                    != rec["lineage_tail_hash"])) \
                and expected_existing_witness_hash != \
                _loaded_wit.get("witness_hash", "") \
                and not checkpoint_change_attested:
            return {"ok": False,
                    "error": "witness_evidence_would_drop",
                    "loaded_witness_hash":
                        _loaded_wit.get("witness_hash", ""),
                    "loaded_checkpoint_hash":
                        _loaded_wit.get(
                            "lineage_checkpoint_hash",
                            ""),
                    "current_checkpoint_hash":
                        rec["lineage_checkpoint_hash"],
                    "loaded_lineage_tail_hash":
                        _loaded_wit.get(
                            "lineage_tail_hash", ""),
                    "current_lineage_tail_hash":
                        rec["lineage_tail_hash"]}
        data = (json.dumps(rec, sort_keys=True)
                + "\n").encode()
        _supersede = False
        _malformed_hash = ""
        _existing_hash = ""
        _existing_ckpt = ""
        _existing_tail = ""
        if target.exists():
            existing_rec, _present = _read_witness_file(
                str(target))
            if existing_rec is not None and \
                    existing_rec["witness_hash"] == \
                    rec["witness_hash"]:
                try:
                    os.chmod(target, 0o600)
                except OSError:
                    pass
                self._witness_written_locked(
                    rec, target,
                    clear_alarms=self._is_configured_witness(
                        target))
                return {"ok": True, "written": False,
                        "already_present": True,
                        "witness_hash":
                            rec["witness_hash"]}
            if existing_rec is not None and \
                    existing_rec.get("store_id") and \
                    existing_rec["store_id"] != getattr(
                        self, "_store_id", "") and \
                    expected_existing_witness_hash != \
                    existing_rec["witness_hash"]:
                # Never overwrite another store's witness
                # on loaded-hash binding alone; operator
                # must name its exact hash (attested).
                return {"ok": False,
                        "error":
                            "purge_witness_store_mismatch",
                        "existing_witness_hash":
                            existing_rec["witness_hash"]}
            if existing_rec is not None and \
                    not set(existing_rec.get(
                        "purged_fps", [])) <= set(
                            rec["purged_fps"]):
                # Any store: expected-hash alone must not
                # destroy witness-only fps (fork+restart
                # made the parent witness foreign and its
                # fps unmerged).  Import-union first.
                return {"ok": False,
                        "error":
                            "witness_fps_would_drop",
                        "existing_witness_hash":
                            existing_rec["witness_hash"]}
            _loaded_hash = (getattr(
                self, "_purge_witness", None) or {}).get(
                    "witness_hash", "")
            _existing_hash = (existing_rec or {}).get(
                "witness_hash", "")
            _existing_ckpt = (existing_rec or {}).get(
                "lineage_checkpoint_hash", "")
            _existing_tail = (existing_rec or {}).get(
                "lineage_tail_hash", "")
            _upgrade_only = existing_rec is not None \
                and _witness_version(
                    existing_rec["schema"]) < 4 \
                and _existing_ckpt == rec[
                    "lineage_checkpoint_hash"] \
                and _witness_version(
                    existing_rec["schema"]) >= \
                self._live_witness_floor()
            if existing_rec is not None and not \
                    checkpoint_change_attested and not \
                    _upgrade_only and (
                    _existing_ckpt != rec[
                        "lineage_checkpoint_hash"]
                    or _existing_tail != rec[
                        "lineage_tail_hash"]
                    or _witness_version(
                        existing_rec["schema"]) <
                    self._live_witness_floor()) and not (
                    expected_existing_witness_hash ==
                    _existing_hash
                    and expected_current_checkpoint_hash ==
                    rec["lineage_checkpoint_hash"]
                    and expected_current_lineage_tail_hash
                    == rec["lineage_tail_hash"]):
                # Checkpoint-changing (or downgrade)
                # supersede is never blind: attestor names
                # the exact existing record AND the exact
                # checkpoint being bound.
                return {"ok": False,
                        "error": "checkpoint_rebind_"
                                 "binding_required",
                        "existing_witness_hash":
                            _existing_hash,
                        "existing_checkpoint_hash":
                            _existing_ckpt,
                        "current_checkpoint_hash":
                            rec["lineage_checkpoint_"
                                "hash"],
                        "existing_lineage_tail_hash":
                            _existing_tail,
                        "current_lineage_tail_hash":
                            rec["lineage_tail_hash"]}
            if existing_rec is None:
                # Malformed existing file: only the
                # attested malformed-supersede door may
                # replace it, bound to the exact bytes
                # hash previewed (quarantine copy first,
                # in that door).  A plain write names the
                # malformed hash and refuses.
                _minfo, _ = _malformed_witness_info(
                    str(target))
                _malformed_hash = (_minfo or {}).get(
                    "malformed_hash", "")
                if expected_malformed_witness_hash \
                        and _malformed_hash \
                        and expected_malformed_witness_hash \
                        == _malformed_hash:
                    _supersede = True
                else:
                    return {"ok": False,
                            "error":
                                "purge_witness_malformed",
                            "malformed_hash":
                                _malformed_hash,
                            "malformed_size":
                                (_minfo or {}).get(
                                    "size"),
                            "supersede_door":
                                "supersede_malformed_"
                                "purge_witness"}
            elif existing_rec is not None and (
                    expected_existing_witness_hash
                    == _existing_hash
                    and expected_existing_witness_hash
                    or _loaded_hash == _existing_hash
                    and _loaded_hash):
                # Bound supersede: operator named the exact
                # existing record, or it is the record this
                # process loaded at boot (next purge cycle).
                _supersede = True
            else:
                return {"ok": False,
                        "error":
                            "witness_exists_different",
                        "existing_witness_hash":
                            _existing_hash}
        # Atomic publish: write a 0600 temp in the SAME
        # directory, fsync, then link (new: no-clobber)
        # or replace (supersede).  In-place O_TRUNC left
        # a crash window where the only external evidence
        # was a torn/malformed file.  A reader now sees
        # the old record or the new one, never a partial.
        _tmp = None
        try:
            parent.mkdir(parents=True, exist_ok=True)
            for _try in range(8):
                _cand = parent / (
                    ".witness-"
                    + _value_hash(str(target))[:16]
                    + "-" + secrets.token_hex(8)
                    + ".tmp")
                try:
                    fd = os.open(
                        str(_cand),
                        os.O_WRONLY | os.O_CREAT
                        | os.O_EXCL
                        | getattr(os, "O_NOFOLLOW", 0),
                        0o600)
                    _tmp = _cand
                    break
                except FileExistsError:
                    continue
            if _tmp is None:
                return {"ok": False,
                        "error": "witness_write_failed"}
            try:
                import fcntl as _fcntl
                _fcntl.flock(
                    fd, _fcntl.LOCK_EX
                    | _fcntl.LOCK_NB)
            except (ImportError, OSError):
                pass
            os.fchmod(fd, 0o600)
            view = data
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
            # fd (and flock) held through link/replace:
            # residue cleanup try-locks and skips a live
            # writer instead of deleting its temp.
            if _supersede:
                # Re-verify the record being replaced is
                # still the bound one: a swap between the
                # check above and replace must not be
                # silently overwritten.
                _now_rec, _now_present = \
                    _read_witness_file(str(target))
                if _malformed_hash:
                    _ninfo, _ = _malformed_witness_info(
                        str(target))
                    if not _now_present \
                            or _now_rec is not None \
                            or (_ninfo or {}).get(
                                "malformed_hash", "") \
                            != _malformed_hash:
                        return {"ok": False,
                                "error":
                                    "witness_exists_"
                                    "different",
                                "malformed_hash":
                                    (_ninfo or {}).get(
                                        "malformed_hash",
                                        "")}
                elif not _now_present \
                        or _now_rec is None \
                        or _now_rec["witness_hash"] \
                        != _existing_hash:
                    return {"ok": False,
                            "error":
                                "witness_exists_different",
                            "existing_witness_hash":
                                (_now_rec or {}).get(
                                    "witness_hash", "")}
                if target.is_symlink():
                    return {"ok": False,
                            "error":
                                "witness_path_symlink"}
                os.replace(str(_tmp), str(target))
                _tmp = None
            else:
                # link+unlink: fails if target appeared,
                # never clobbers a racing writer.
                os.link(str(_tmp), str(target))
                os.unlink(str(_tmp))
                _tmp = None
            _dfd = os.open(str(parent), os.O_RDONLY)
            try:
                os.fsync(_dfd)
            finally:
                os.close(_dfd)
                os.close(fd)
        except FileExistsError:
            return {"ok": False,
                    "error": "witness_exists_different"}
        except OSError:
            return {"ok": False,
                    "error": "witness_write_failed"}
        finally:
            if _tmp is not None:
                try:
                    os.unlink(str(_tmp))
                except OSError:
                    # Residue is named, never silent:
                    # status scans the witness directory
                    # and reports count/age/owed.
                    self._witness_temp_residue_last = \
                        _tmp.name
                    _log.warning(
                        "registry: witness temp "
                        "residue %s", _tmp.name)
        # Verify what landed parses and is this record;
        # bookkeeping only on verified bytes.
        _landed, _lpresent = _read_witness_file(
            str(target))
        if not _lpresent or _landed is None or \
                _landed["witness_hash"] != \
                rec["witness_hash"]:
            return {"ok": False,
                    "error": "witness_write_unverified",
                    "witness_hash": rec["witness_hash"]}
        _prev_ckpt = _existing_ckpt
        self._witness_written_locked(
            rec, target,
            clear_alarms=self._is_configured_witness(
                target))
        return {"ok": True, "written": True,
                "lineage_checkpoint_hash":
                    rec["lineage_checkpoint_hash"],
                "checkpoint_rebound": bool(
                    _prev_ckpt and _prev_ckpt !=
                    rec["lineage_checkpoint_hash"]),
                "lineage_tail_hash":
                    rec["lineage_tail_hash"],
                "lineage_tail_rebound": bool(
                    _existing_tail and _existing_tail !=
                    rec["lineage_tail_hash"]),
                "superseded": _supersede,
                "superseded_malformed": bool(
                    _malformed_hash),
                "temp_residue": _witness_temp_residue(
                    parent, self._now(),
                    _value_hash(str(target))[:16]),
                "witness_hash": rec["witness_hash"]}

    def _is_configured_witness(self, target) -> bool:
        configured = getattr(
            self, "_purge_witness_path", "") or ""
        if not configured:
            return False
        try:
            _cp = Path(configured).expanduser()
            return str(Path(target)) == str(
                _cp.parent.resolve() / _cp.name)
        except (OSError, RuntimeError):
            return False

    def write_purge_witness(
            self, path: str, *, attestor: str,
            expected_existing_witness_hash: str = "",
            expected_current_checkpoint_hash: str = "",
            expected_current_lineage_tail_hash: str = ""
            ) -> dict:
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        if not str(path or "").strip():
            return {"ok": False,
                    "error": "witness_path_required"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            return self._write_witness_locked(
                str(path),
                expected_existing_witness_hash=
                expected_existing_witness_hash,
                expected_current_checkpoint_hash=
                expected_current_checkpoint_hash,
                expected_current_lineage_tail_hash=
                expected_current_lineage_tail_hash)

    def compact_store_lineage(
            self, *, attestor: str,
            confirm: bool = False, keep_tail: int = 8,
            expected_lineage_hash: str = "",
            expected_preview_hash: str = "") -> dict:
        """Attested lineage cap compaction: fold a prefix
        into one checkpoint entry (the folded tail id,
        parent ''), keeping the newest ``keep_tail``
        entries verbatim.  Previously depth 32 was a dead
        end — fork/repair refused lineage_over_cap with
        no exit.  The folded prefix is bound by hash and
        its id fingerprints are retained in a cumulative
        compaction record, so duplicate/cycle refusal
        survives compaction; the prefix entries themselves
        leave the chain (named evidence reduction, owned
        by the attestor — hash binding is tamper-evidence,
        not authentication).  Dry-run unless confirm binds
        the previewed lineage + preview hashes; persist is
        CAS on the exact lineage bytes previewed."""
        if attestor not in ("operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        if isinstance(keep_tail, bool) or not isinstance(
                keep_tail, int) \
                or not 1 <= keep_tail <= 16:
            return {"ok": False,
                    "error": "keep_tail_invalid"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            current = getattr(self, "_store_id", "")
            if not _store_id_ok(current):
                return {"ok": False,
                        "error":
                            "store_id_malformed_"
                            "repair_first"}
            row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_lineage'"
            ).fetchone()
            raw = str(row[0]) if row else ""
            lineage = _parse_lineage(raw) if raw \
                else None
            if lineage is None:
                return {"ok": False,
                        "error": "store_lineage_malformed",
                        "repair_door":
                            "repair_store_lineage"}
            if lineage[-1]["store_id"] != current:
                return {"ok": False,
                        "error": "store_lineage_mismatch"}
            comp_row = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            comp = None
            if comp_row is not None:
                comp = _parse_lineage_compaction(
                    str(comp_row[0]))
                if comp is None:
                    # Never overwrite compaction evidence
                    # we cannot parse.
                    return {"ok": False,
                            "error":
                                "store_lineage_"
                                "compaction_malformed"}
            _head_ckpt = lineage[0]["kind"] == \
                "checkpoint"
            if (comp is None) == _head_ckpt:
                # Record without checkpoint head, or head
                # without record: folding again would
                # anchor a broken pair.  Repair first.
                return {"ok": False,
                        "error": "lineage_checkpoint_"
                                 "inconsistent",
                        "repair_door":
                            "repair_store_lineage"}
            _pre_ckpt, _pre_ok = \
                _lineage_checkpoint_state(
                    comp, lineage)
            _wit = getattr(self, "_purge_witness",
                           None) or {}
            _wpath_live = (os.environ.get(_WITNESS_ENV)
                           or "").strip() or getattr(
                               self,
                               "_purge_witness_path", "")
            _live_wit, _live_present = (None, False)
            if _wpath_live:
                _live_wit, _live_present = \
                    _read_witness_file(_wpath_live)
                if _live_present and _live_wit is not None:
                    _wit = _live_wit
            _wit_same = _wit.get("store_id") == current
            _pre_tail = _lineage_tail_hash(lineage)
            _wit_tail_mismatch = bool(
                _wit_same and _wit.get(
                    "lineage_tail_hash")
                and _wit["lineage_tail_hash"]
                != _pre_tail)
            _wit_mismatch = bool(
                _wit_same and _wit.get(
                    "lineage_checkpoint_hash")
                and _wit["lineage_checkpoint_hash"]
                != _pre_ckpt) or _wit_tail_mismatch
            _wit_bad = ""
            if _wpath_live and _live_present and \
                    _live_wit is None:
                _wit_bad = "purge_witness_malformed"
            elif _wit and _witness_version(
                    _wit.get("schema")) < \
                    self._live_witness_floor():
                _wit_bad = "purge_witness_downgrade"
            elif _wit.get("store_id") and not _wit_same:
                _wit_bad = "purge_witness_store_mismatch"
            _mintable = bool(
                self._live_tombstone().get(
                    "purged_fps"))
            depth = len(lineage)
            if depth < 28 or depth <= keep_tail + 1:
                # Near-cap only: compaction is ancestry
                # reduction, not routine housekeeping.
                return {"ok": False,
                        "error":
                            "lineage_compaction_"
                            "not_needed",
                        "lineage_depth": depth,
                        "keep_tail": keep_tail,
                        "min_depth": 28}
            prefix = lineage[:depth - keep_tail]
            tail = lineage[depth - keep_tail:]
            checkpoint = {
                "store_id": prefix[-1]["store_id"],
                "parent_store_id": "",
                "kind": "checkpoint",
                "at": prefix[-1]["at"],
                "by": attestor}
            new_lineage = [checkpoint] + tail
            if _parse_lineage(
                    json.dumps(new_lineage)) is None:
                return {"ok": False,
                        "error":
                            "lineage_compaction_invalid"}
            prefix_hash = _value_hash(json.dumps(
                prefix, sort_keys=True))
            lineage_hash = _value_hash(raw)
            preview_hash = _value_hash(json.dumps({
                "lineage_hash": lineage_hash,
                "keep_tail": keep_tail,
                "prefix_hash": prefix_hash,
                "current_store_id": current,
                "compaction_hash": _value_hash(
                    str(comp_row[0])
                    if comp_row else ""),
                "witness_hash": _wit.get(
                    "witness_hash", ""),
                "pre_checkpoint_hash": _pre_ckpt,
            }, sort_keys=True))
            fps_after = sorted(
                set((comp or {}).get(
                    "compacted_id_fps", []))
                | {_store_id_fp(e["store_id"])
                   for e in prefix})
            preview = {
                "ok": True, "dry_run": not confirm,
                "lineage_depth": depth,
                "keep_tail": keep_tail,
                "folded_count": len(prefix),
                "new_depth": len(new_lineage),
                "lineage_hash": lineage_hash,
                "prefix_hash": prefix_hash,
                "preview_hash": preview_hash,
                "compacted_count_after": len(fps_after),
                "evidence_reduction":
                    "prefix_entries_folded_hash_bound",
                "origin_kind": (comp or {}).get(
                    "origin_kind")
                or lineage[0]["kind"],
                "one_way_schema":
                    "pre_checkpoint_binaries_must_not_"
                    "run_repair_doors",
                "one_way_tail_schema":
                    "pre_tail_binaries_read_/4_witness_"
                    "as_malformed",
                "pre_checkpoint_hash": _pre_ckpt,
                "witness_checkpoint_mismatch":
                    _wit_mismatch,
                "witness_lineage_tail_mismatch":
                    _wit_tail_mismatch,
                "witness_lineage_tail_hash": _wit.get(
                    "lineage_tail_hash", ""),
                "current_lineage_tail_hash": _pre_tail,
                "witness_schema": _wit.get(
                    "schema", ""),
                "witness_checkpoint_hash": _wit.get(
                    "lineage_checkpoint_hash", ""),
                "witness_live_state": _wit_bad or (
                    "bound" if _wit_same else
                    "unbound"),
                "checkpoint_mintable": _mintable,
                "checkpoint_unbound_no_tombstone":
                    not _mintable,
                "refresh_failure_blocks_next_boot":
                    bool(_wpath_live),
                "witness_binding_owed_after": True}
            if not confirm:
                return preview
            if expected_lineage_hash != lineage_hash:
                return {"ok": False,
                        "error": "lineage_hash_mismatch",
                        "lineage_hash": lineage_hash}
            if expected_preview_hash != preview_hash:
                return {"ok": False,
                        "error": "preview_hash_mismatch",
                        "preview_hash": preview_hash}
            if _wit_bad in (
                    "purge_witness_malformed",
                    "purge_witness_downgrade"):
                return {"ok": False,
                        "error": _wit_bad,
                        "rebind_door":
                            "write_purge_witness"}
            if _wit_mismatch:
                # Compacting over a checkpoint the
                # external witness already disputes would
                # launder rollback evidence into a fresh
                # checkpoint.  Rebind/explain first.
                return {"ok": False,
                        "error": "purge_witness_"
                                 "lineage_tail_mismatch"
                        if _wit_tail_mismatch else
                        "purge_witness_"
                        "checkpoint_mismatch",
                        "rebind_door":
                            "write_purge_witness"}
            record = {
                "schema": _LINEAGE_COMPACTION_SCHEMA,
                "compactions": int((comp or {}).get(
                    "compactions", 0)) + 1,
                "total_folded": int((comp or {}).get(
                    "total_folded", 0)) + len(prefix),
                "compacted_id_fps": fps_after,
                "last_prefix_hash": prefix_hash,
                "last_through_fp": _store_id_fp(
                    prefix[-1]["store_id"]),
                "origin_kind": (comp or {}).get(
                    "origin_kind")
                or lineage[0]["kind"],
                "prev_record_hash": _value_hash(
                    str(comp_row[0])) if comp_row else "",
                "at": self._now(), "by": attestor}
            cur = self._db.execute(
                "UPDATE meta SET value=? WHERE"
                " key='registry_store_lineage'"
                " AND value=?",
                (json.dumps(new_lineage), raw))
            if cur.rowcount != 1:
                self._db.rollback()
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('registry_store_lineage_compaction',"
                " ?) ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(record),))
            self._db.commit()
            self._store_lineage = new_lineage
            self._lineage_compaction = record
            self._lineage_compaction_malformed = False
            _new_ckpt, _ = _lineage_checkpoint_state(
                record, new_lineage)
            preview["checkpoint_hash"] = _new_ckpt
            # Bind the new checkpoint externally now:
            # refresh the configured same-store witness
            # (bound supersede of the loaded record), or
            # name/persist the owed binding — a checkpoint
            # only local meta knows is rollback-invisible.
            _wpath = (os.environ.get(_WITNESS_ENV)
                      or "").strip() or getattr(
                          self, "_purge_witness_path",
                          "")
            _wit_now = getattr(
                self, "_purge_witness", None) or {}
            if _wpath and _wit_now.get(
                    "store_id") in ("", current) and \
                    _witness_version(
                        _wit_now.get("schema")) >= \
                    self._live_witness_floor():
                _wout = self._write_witness_locked(
                    _wpath,
                    checkpoint_change_attested=True)
                preview["witness_refresh"] = _wout
                if _wout.get("ok"):
                    preview[
                        "witness_binding_owed_after"] = \
                        False
                else:
                    self._db.execute(
                        "INSERT INTO meta(key, value)"
                        " VALUES('witness_refresh_owed',"
                        " ?) ON CONFLICT(key) DO UPDATE"
                        " SET value=excluded.value",
                        (str(self._now()),))
                    self._db.commit()
                    self._witness_refresh_owed_persisted \
                        = True
                    self._purge_witness_owed = \
                        "purge_witness_checkpoint_stale"
            elif _wpath and _wit_now.get("store_id"):
                preview["witness_owed"] = \
                    "purge_witness_remint_owed"
            else:
                preview["witness_owed"] = \
                    "lineage_checkpoint_witness_owed"
            if preview.get(
                    "witness_binding_owed_after"):
                self._db.execute(
                    "INSERT INTO meta(key, value)"
                    " VALUES('witness_refresh_owed', ?)"
                    " ON CONFLICT(key) DO UPDATE SET"
                    " value=excluded.value",
                    (str(self._now()),))
                self._db.commit()
                self._witness_refresh_owed_persisted = \
                    True
            preview.update({"dry_run": False,
                            "compacted": True})
            return preview

    def supersede_malformed_purge_witness(
            self, path: str, *, attestor: str,
            confirm: bool = False,
            expected_malformed_hash: str = "",
            expected_preview_hash: str = "",
            acknowledge_fps_drop: bool = False,
            acknowledge_foreign_or_future: bool = False,
            quarantine_clear: bool = False) -> dict:
        """Attested exit for a malformed witness file
        (torn legacy write, corruption): previously every
        write/preflight refused purge_witness_malformed
        forever and purge itself blocked on preflight.
        Preview classifies the malformation and salvages
        fps/store/at it still names; confirm binds the
        exact malformed bytes hash + preview hash.
        Salvaged fps the new record does not carry refuse
        unless acknowledge_fps_drop; unknown-schema /
        hash-mismatch classes (possible foreign or future
        evidence) refuse unless
        acknowledge_foreign_or_future.  Confirm hardlinks
        the exact bytes to a hash-named quarantine sibling
        (0600, fsync, hash-verified) and vacates the
        target before publishing, so a swap after preview
        ends quarantined/recoverable, never destroyed;
        residual dir-write TOCTOU is the trust boundary.
        quarantine_clear mode leaves the path absent (no
        new record) — the first-purge unblock when no
        tombstone exists yet to mint from.  A parseable
        witness refuses here.  Alarm clears only when the
        superseded path is the configured witness path."""
        if attestor not in ("operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        if not str(path or "").strip():
            return {"ok": False,
                    "error": "witness_path_required"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            try:
                _raw = Path(path).expanduser()
                parent = _raw.parent.resolve()
                target = parent / _raw.name
                db_dir = Path(self._path).expanduser() \
                    .parent.resolve()
            except (OSError, RuntimeError):
                return {"ok": False,
                        "error": "witness_path_invalid"}
            if parent == db_dir or str(parent).startswith(
                    str(db_dir) + os.sep):
                return {"ok": False,
                        "error": "witness_must_be_external"}
            if target.is_symlink():
                return {"ok": False,
                        "error": "witness_path_symlink"}
            info, present = _malformed_witness_info(
                str(target))
            if not present:
                return {"ok": False,
                        "error": "purge_witness_missing"}
            if info is None:
                return {"ok": False,
                        "error": "witness_not_malformed",
                        "write_door": "write_purge_witness"}
            if info.get("error"):
                return {"ok": False,
                        "error": info["error"],
                        "malformed_size": info.get("size")}
            new_hash = ""
            new_fps = set()
            if not quarantine_clear:
                rec_out = self.purge_witness_record()
                if not rec_out.get("ok"):
                    rec_out["quarantine_clear_door"] = \
                        "quarantine_clear=True"
                    return rec_out
                new_hash = rec_out["witness"][
                    "witness_hash"]
                new_fps = set(rec_out["witness"][
                    "purged_fps"])
            salvaged = set(info.get("salvaged_fps", []))
            _salv_ckpt = info.get(
                "salvaged_checkpoint_hash", "")
            _salv_tail = info.get(
                "salvaged_tail_hash", "")
            _cur_ckpt, _ckpt_ok = \
                self._live_checkpoint_state()
            _cur_tail = self._live_tail_hash()
            _tail_drop = bool(
                _salv_tail and (
                    _salv_tail != _cur_tail
                    or quarantine_clear)
                or info.get(
                    "salvaged_tail_invalid_hash"))
            _ckpt_drop = bool(
                _salv_ckpt and (not _ckpt_ok
                                or _salv_ckpt
                                != _cur_ckpt
                                or quarantine_clear)
                or info.get(
                    "salvaged_checkpoint_invalid_hash"))
            fps_drop = sorted(salvaged - new_fps) \
                if not quarantine_clear else sorted(
                    salvaged)
            classification = info.get(
                "classification", "invalid")
            loaded_hash = (getattr(
                self, "_purge_witness", None) or {}).get(
                    "witness_hash", "")
            quarantine_name = (
                target.name + ".malformed-"
                + info["malformed_hash"][:16])
            preview_hash = _value_hash(json.dumps({
                "malformed_hash": info["malformed_hash"],
                "size": info["size"],
                "classification": classification,
                "salvaged_fps": sorted(salvaged),
                "salvaged_checkpoint_hash": _salv_ckpt,
                "salvaged_tail_hash": _salv_tail,
                "new_witness_hash": new_hash,
                "quarantine_clear": quarantine_clear,
                "store_id": getattr(
                    self, "_store_id", ""),
                "target_name": target.name,
            }, sort_keys=True))
            preview = {
                "ok": True, "dry_run": not confirm,
                "malformed_hash": info["malformed_hash"],
                "malformed_size": info["size"],
                "classification": classification,
                "salvaged_fps": sorted(salvaged),
                "salvaged_store_fp": info.get(
                    "salvaged_store_fp", ""),
                "salvaged_at": info.get("salvaged_at"),
                "salvaged_checkpoint_hash": _salv_ckpt,
                "salvaged_checkpoint_invalid_hash":
                    info.get(
                        "salvaged_checkpoint_"
                        "invalid_hash", ""),
                "checkpoint_would_drop": _ckpt_drop,
                "salvaged_tail_hash": _salv_tail,
                "salvaged_tail_invalid_hash":
                    info.get(
                        "salvaged_tail_invalid_hash",
                        ""),
                "tail_would_drop": _tail_drop,
                "fps_would_drop": fps_drop,
                "loaded_witness_hash": loaded_hash,
                "new_witness_hash": new_hash,
                "quarantine_name": quarantine_name,
                "quarantine_clear": quarantine_clear,
                "evidence_loss_possible": True,
                "preview_hash": preview_hash}
            if not confirm:
                return preview
            if expected_malformed_hash \
                    != info["malformed_hash"]:
                return {"ok": False,
                        "error":
                            "malformed_hash_mismatch",
                        "malformed_hash":
                            info["malformed_hash"]}
            if expected_preview_hash != preview_hash:
                return {"ok": False,
                        "error": "preview_hash_mismatch",
                        "preview_hash": preview_hash}
            if fps_drop and not acknowledge_fps_drop:
                return {"ok": False,
                        "error": "witness_fps_would_drop",
                        "fps_would_drop": fps_drop}
            if (classification in (
                    "unknown_schema",
                    "hash_mismatch_or_invalid_shape")
                    or _ckpt_drop or _tail_drop) \
                    and not acknowledge_foreign_or_future:
                return {"ok": False,
                        "error":
                            "malformed_foreign_or_"
                            "future_ack_required",
                        "classification": classification}
            quarantine = parent / quarantine_name
            if quarantine.is_symlink():
                return {"ok": False,
                        "error": "witness_path_symlink"}
            # Quarantine exact bytes by hardlink (same
            # inode), verify, then vacate target.  A
            # pre-existing quarantine must hash-match.
            try:
                if quarantine.exists():
                    qinfo, _ = _malformed_witness_info(
                        str(quarantine))
                    if not qinfo or qinfo.get(
                            "malformed_hash") \
                            != info["malformed_hash"]:
                        return {"ok": False,
                                "error":
                                    "quarantine_exists_"
                                    "different"}
                else:
                    os.link(str(target), str(quarantine))
                    os.chmod(str(quarantine), 0o600)
                    qinfo, _ = _malformed_witness_info(
                        str(quarantine))
                    if not qinfo or qinfo.get(
                            "malformed_hash") \
                            != info["malformed_hash"]:
                        return {"ok": False,
                                "error":
                                    "quarantine_unverified",
                                "quarantine_name":
                                    quarantine_name}
                # Vacate only the exact inode quarantined.
                if os.lstat(str(target)).st_ino \
                        != os.lstat(
                            str(quarantine)).st_ino:
                    # Target swapped after preview: the
                    # swapped bytes are NOT quarantined;
                    # refuse, destroy nothing.
                    return {"ok": False,
                            "error": "malformed_changed",
                            "malformed_hash":
                                info["malformed_hash"],
                            "quarantine_name":
                                quarantine_name}
                os.unlink(str(target))
                dfd = os.open(str(parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                return {"ok": False,
                        "error": "quarantine_write_failed",
                        "quarantine_name": quarantine_name}
            configured = str(Path(getattr(
                self, "_purge_witness_path", "") or "")
                .expanduser())
            is_configured = bool(configured) \
                and str(target) == configured
            if quarantine_clear:
                if is_configured and getattr(
                        self, "_purge_witness_alarm",
                        "") == "purge_witness_malformed":
                    self._purge_witness_alarm = \
                        "purge_witness_missing"
                out = {"ok": True, "cleared": True,
                       "witness_hash": ""}
            else:
                out = self._write_witness_locked(
                    str(target),
                    checkpoint_change_attested=True)
                if not out.get("ok"):
                    # Restore malformed bytes to the
                    # vacated name if still absent.
                    try:
                        os.link(str(quarantine),
                                str(target))
                    except OSError:
                        pass
                    out["quarantine_name"] = \
                        quarantine_name
                    return out
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('registry_witness_malformed_"
                "supersede', ?) ON CONFLICT(key) DO"
                " UPDATE SET value=excluded.value",
                (json.dumps({
                    "malformed_hash":
                        info["malformed_hash"],
                    "size": info["size"],
                    "classification": classification,
                    "salvaged_fps": sorted(salvaged),
                    "salvaged_checkpoint_hash":
                        _salv_ckpt,
                    "salvaged_tail_hash": _salv_tail,
                    "quarantine_name": quarantine_name,
                    "quarantine_clear": quarantine_clear,
                    "new_witness_hash": new_hash,
                    "at": self._now(),
                    "by": attestor}),))
            self._db.commit()
            preview.update({
                "dry_run": False, "superseded": True,
                "cleared": quarantine_clear,
                "witness_hash": out.get(
                    "witness_hash", ""),
                "temp_residue": out.get(
                    "temp_residue")})
            return preview

    def cleanup_witness_temp_residue(
            self, path: str, *, attestor: str,
            confirm: bool = False,
            expected_list_hash: str = "") -> dict:
        """Attested cleanup of stale witness publish
        temps for ONE target.  Residue is named in status
        by default and never auto-deleted: a young temp
        may be a live writer (flock held through publish;
        cleanup try-locks and skips locked), legacy
        unattributable temps are never candidates, and a
        residue parsing as a witness with fps/foreign
        store the current record does not carry refuses
        (sole evidence).  Dry-run lists candidates;
        confirm binds the list hash.  Per candidate:
        direct child of the resolved external dir, exact
        target-bound name, regular non-symlink, owner
        euid, size cap, age > 1h, flock free; rename to
        quarantine name, inode re-verify, then unlink."""
        if attestor not in ("operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        if not str(path or "").strip():
            return {"ok": False,
                    "error": "witness_path_required"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            try:
                _raw = Path(path).expanduser()
                parent = _raw.parent.resolve()
                target = parent / _raw.name
                db_dir = Path(self._path).expanduser() \
                    .parent.resolve()
            except (OSError, RuntimeError):
                return {"ok": False,
                        "error": "witness_path_invalid"}
            if parent == db_dir or str(parent).startswith(
                    str(db_dir) + os.sep):
                return {"ok": False,
                        "error": "witness_must_be_external"}
            target_fp = _value_hash(str(target))[:16]
            now = self._now()
            current_fps = set((getattr(
                self, "_purge_witness", None) or {}).get(
                    "purged_fps", []))
            candidates = []
            refused = []
            try:
                names = os.listdir(str(parent))
            except OSError:
                return {"ok": False,
                        "error":
                            "witness_temp_residue_"
                            "unscannable"}
            for name in sorted(names)[:4096]:
                m = _WITNESS_TEMP_RE.match(name)
                if not m or m.group(2) is None \
                        or m.group(1) != target_fp:
                    continue
                cand = parent / name
                try:
                    st = os.lstat(str(cand))
                except OSError:
                    continue
                import stat as _stat
                age = now - st.st_mtime
                entry = {"name": name,
                         "size": int(st.st_size),
                         "age_s": round(max(0.0, age), 3)}
                if not _stat.S_ISREG(st.st_mode) \
                        or cand.is_symlink():
                    refused.append({**entry, "error":
                                    "not_regular_file"})
                    continue
                if st.st_uid != os.geteuid():
                    refused.append({**entry, "error":
                                    "not_owned"})
                    continue
                if st.st_size > 65536:
                    refused.append({**entry, "error":
                                    "too_large"})
                    continue
                if age <= 3600:
                    refused.append({**entry, "error":
                                    "too_recent"})
                    continue
                rec, _present = _read_witness_file(
                    str(cand))
                _cur_ckpt, _ = \
                    self._live_checkpoint_state()
                _loaded_ckpt = (getattr(
                    self, "_purge_witness", None)
                    or {}).get(
                        "lineage_checkpoint_hash", "")
                _cur_tail = self._live_tail_hash()
                _loaded_tail = (getattr(
                    self, "_purge_witness", None)
                    or {}).get("lineage_tail_hash", "")
                _bound_tail = getattr(
                    self, "_witness_bound_tail_hash",
                    "")
                if rec is not None and (
                        not set(rec["purged_fps"])
                        <= current_fps
                        or (rec.get("store_id")
                            and rec["store_id"] !=
                            getattr(self, "_store_id",
                                    ""))
                        or (rec.get(
                            "lineage_checkpoint_hash")
                            and rec[
                                "lineage_checkpoint_"
                                "hash"] not in (
                                    _cur_ckpt,
                                    _loaded_ckpt))
                        or (rec.get("lineage_tail_hash")
                            and rec["lineage_tail_hash"]
                            not in (_cur_tail,
                                    _loaded_tail,
                                    _bound_tail))):
                    refused.append({**entry, "error":
                                    "witness_evidence_"
                                    "would_drop"})
                    continue
                if rec is None:
                    _minfo, _ = _malformed_witness_info(
                        str(cand))
                    _salv = (_minfo or {}).get(
                        "salvaged_checkpoint_hash", "")
                    _salv_tail = (_minfo or {}).get(
                        "salvaged_tail_hash", "")
                    if (_salv and _salv not in (
                            _cur_ckpt, _loaded_ckpt)) or \
                            (_salv_tail and _salv_tail
                             not in (_cur_tail,
                                     _loaded_tail,
                                     _bound_tail)):
                        refused.append({
                            **entry, "error":
                            "witness_evidence_"
                            "would_drop"})
                        continue
                    entry["content_hash"] = (
                        _minfo or {}).get(
                            "malformed_hash", "")
                else:
                    entry["content_hash"] = \
                        rec["witness_hash"]
                entry["inode"] = int(st.st_ino)
                candidates.append(entry)
            list_hash = _value_hash(json.dumps(
                [{k: e[k] for k in
                  ("name", "size", "inode",
                   "content_hash")}
                 for e in candidates],
                sort_keys=True))
            preview = {"ok": True,
                       "dry_run": not confirm,
                       "candidates": candidates,
                       "refused": refused,
                       "list_hash": list_hash}
            if not confirm:
                return preview
            if expected_list_hash != list_hash:
                return {"ok": False,
                        "error": "list_hash_mismatch",
                        "list_hash": list_hash}
            deleted = []
            skipped = []
            for entry in candidates:
                cand = parent / entry["name"]
                try:
                    fd = os.open(
                        str(cand), os.O_RDONLY
                        | getattr(os, "O_NOFOLLOW", 0))
                except OSError:
                    skipped.append(entry["name"])
                    continue
                try:
                    import fcntl as _fcntl
                    try:
                        _fcntl.flock(
                            fd, _fcntl.LOCK_EX
                            | _fcntl.LOCK_NB)
                    except OSError:
                        skipped.append(entry["name"])
                        continue
                    st = os.fstat(fd)
                    if int(st.st_ino) != entry["inode"]:
                        skipped.append(entry["name"])
                        continue
                    quarantine = parent / (
                        entry["name"] + ".cleanup-"
                        + secrets.token_hex(4))
                    os.rename(str(cand), str(quarantine))
                    if os.lstat(str(quarantine)).st_ino \
                            != entry["inode"]:
                        skipped.append(entry["name"])
                        continue
                    os.unlink(str(quarantine))
                    deleted.append(entry["name"])
                except OSError:
                    skipped.append(entry["name"])
                finally:
                    os.close(fd)
            try:
                dfd = os.open(str(parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass
            preview.update({"dry_run": False,
                            "deleted": deleted,
                            "skipped": skipped})
            return preview

    def _live_identity_stale_locked(self) -> bool:
        """Another process forked/repaired since boot:
        cached id/lineage no longer match meta.  Doors
        refuse rather than erase the other fork."""
        row = self._db.execute(
            "SELECT value FROM meta WHERE"
            " key='registry_store_id'").fetchone()
        live_id = str(row[0]) if row else ""
        if _store_id_ok(live_id):
            return live_id != getattr(
                self, "_store_id", "")
        return not getattr(
            self, "_store_id_malformed", False)

    def _persist_store_identity_locked(
            self, new_id, lineage, kind, attestor,
            repair_record=None,
            expected_lineage_raw=None,
            clear_lineage_compaction=False):
        """Caller holds lock.  Persist id+lineage (+repair
        record) atomically, then re-judge the loaded
        witness against the new identity: a witness bound
        to the parent/malformed era is foreign now and
        re-mint is owed (named, non-blocking); a witness
        bound to the new id (adopt) clears mismatch."""
        _old_row = self._db.execute(
            "SELECT value FROM meta WHERE"
            " key='registry_store_id'").fetchone()
        _cur = self._db.execute(
            "UPDATE meta SET value=? WHERE"
            " key='registry_store_id' AND value=?",
            (new_id, str(_old_row[0])
             if _old_row else ""))
        if _cur.rowcount != 1:
            self._db.rollback()
            raise RuntimeError(
                "store_identity_cas_failed")
        if expected_lineage_raw == "":
            _lcur = self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('registry_store_lineage', ?)"
                " ON CONFLICT(key) DO NOTHING",
                (json.dumps(lineage),))
            if _lcur.rowcount != 1:
                self._db.rollback()
                raise RuntimeError(
                    "store_lineage_cas_failed")
        elif expected_lineage_raw is not None:
            _lcur = self._db.execute(
                "UPDATE meta SET value=? WHERE"
                " key='registry_store_lineage'"
                " AND value=?",
                (json.dumps(lineage),
                 expected_lineage_raw))
            if _lcur.rowcount != 1:
                self._db.rollback()
                raise RuntimeError(
                    "store_lineage_cas_failed")
        else:
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('registry_store_lineage', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(lineage),))
        _identity_changed = not _old_row or \
            str(_old_row[0]) != new_id
        if _identity_changed:
            # Bound tail is the parent chain's hash;
            # it must not ride into the new identity.
            self._db.execute(
                "DELETE FROM meta WHERE key="
                "'witness_bound_lineage_tail_hash'")
        _floor_now = max(
            2, self._live_witness_floor())
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES"
            "('witness_min_schema', ?)"
            " ON CONFLICT(key) DO UPDATE SET"
            " value=excluded.value",
            (str(_floor_now),))
        if clear_lineage_compaction:
            # Reseeded lineage orphans the compaction
            # record; its hash is quarantined in the
            # repair record by the caller, and the
            # witness mismatch alarm (if bound) remains
            # until the attested write door rebinds.
            self._db.execute(
                "DELETE FROM meta WHERE key="
                "'registry_store_lineage_compaction'")
        _wit0 = getattr(self, "_purge_witness", None) \
            or {}
        if _wit0.get("store_id") == new_id:
            self._db.execute(
                "DELETE FROM meta WHERE"
                " key='witness_remint_owed'")
            self._witness_remint_owed_persisted = False
        elif _wit0.get("store_id"):
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('witness_remint_owed', '1')"
                " ON CONFLICT(key) DO UPDATE SET"
                " value='1'")
            self._witness_remint_owed_persisted = True
        if repair_record is not None:
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('registry_store_id_repair', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(repair_record),))
        self._db.commit()
        if _identity_changed:
            self._witness_bound_tail_hash = ""
        self._store_id = new_id
        self._store_id_malformed = False
        self._store_lineage = lineage
        self._store_lineage_malformed = False
        self._store_lineage_owed = ""
        if clear_lineage_compaction:
            self._lineage_compaction = None
            self._lineage_compaction_malformed = False
        self._witness_floor = _floor_now
        _wit = getattr(self, "_purge_witness", None) \
            or {}
        if _wit.get("store_id") == new_id:
            if getattr(self, "_purge_witness_alarm",
                       "") == \
                    "purge_witness_store_mismatch" or (
                    getattr(self,
                            "_purge_witness_alarm", "")
                    == "purge_witness_downgrade"
                    and _witness_version(
                        _wit.get("schema")) >=
                    self._live_witness_floor()):
                self._purge_witness_alarm = ""
            if getattr(self, "_purge_witness_owed",
                       "") == "purge_witness_remint_owed":
                self._purge_witness_owed = ""
            _cur_ckpt, _ckpt_ok = \
                self._live_checkpoint_state()
            _wit_ckpt = _wit.get(
                "lineage_checkpoint_hash", "")
            if _wit.get("schema") == \
                    _WITNESS_SCHEMA_V4 and \
                    _wit.get("lineage_tail_hash", "") != \
                    self._live_tail_hash():
                self._purge_witness_alarm = \
                    "purge_witness_lineage_" \
                    "tail_mismatch"
                self._purge_tombstone_alarm = \
                    "purge_witness_lineage_" \
                    "tail_mismatch"
                self._rotation_blocked = \
                    "purge_witness_lineage_" \
                    "tail_mismatch"
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_" \
                    "rebind_owed"
            elif _wit.get("schema") in (
                    _WITNESS_SCHEMA_V3,
                    _WITNESS_SCHEMA_V4) and _wit_ckpt \
                    and (not _ckpt_ok
                         or _wit_ckpt != _cur_ckpt):
                self._purge_witness_alarm = \
                    "purge_witness_checkpoint_mismatch"
                self._purge_tombstone_alarm = \
                    "purge_witness_checkpoint_mismatch"
                self._rotation_blocked = \
                    "purge_witness_checkpoint_mismatch"
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_" \
                    "rebind_owed"
            elif _wit.get("schema") == \
                    _WITNESS_SCHEMA_V2:
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_unbound"
            elif _wit.get("schema") == \
                    _WITNESS_SCHEMA_V3:
                self._purge_witness_owed = \
                    "purge_witness_lineage_tail_unbound"
            elif _wit.get("schema") == \
                    _WITNESS_SCHEMA_V4 and \
                    not _wit_ckpt and _cur_ckpt:
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_stale"
        elif _wit.get("store_id"):
            # Parent-bound witness: foreign to the forked/
            # repaired store until re-minted under it.
            self._purge_witness_alarm = \
                "purge_witness_store_mismatch"
            self._purge_witness_owed = \
                "purge_witness_remint_owed"

    def repair_store_id(
            self, *, attestor: str,
            confirm: bool = False,
            expected_malformed_hash: str = "",
            adopt_witness_path: str = "",
            expected_witness_hash: str = "",
            expected_preview_hash: str = "") -> dict:
        """Attested exit from a malformed registry_store_id
        (previously: witness record refused forever).
        Dry-run preview names the malformed value only by
        hash (it may be secret-shaped); confirm binds to
        that hash.  Modes: mint a fresh id, or adopt the
        id from a presented /2 witness ONLY when its
        purged fps exactly equal the local tombstone.
        That equality is attested assertion
        bound to tombstone state, not provenance: a clone
        shares it exactly, and the unkeyed hash can be
        forged by a file writer — the attestor owns the
        call, lineage tail must match (restore only).  Malformed lineage is
        quarantined by hash in the repair record."""
        if attestor not in ("operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_id'").fetchone()
            if row is None:
                return {"ok": False,
                        "error": "store_id_absent"}
            raw = str(row[0])
            if _store_id_ok(raw):
                return {"ok": False,
                        "error":
                            "store_id_not_malformed",
                        "fork_door":
                            "fork_store_identity"}
            malformed_hash = _value_hash(raw)
            adopt_rec = None
            if adopt_witness_path:
                _apath = Path(
                    adopt_witness_path).expanduser()
                try:
                    _aparent = _apath.parent.resolve()
                    _dbdir = Path(
                        self._path).expanduser(
                        ).parent.resolve()
                except (OSError, RuntimeError):
                    return {"ok": False,
                            "error":
                                "witness_path_invalid"}
                if _aparent == _dbdir or str(
                        _aparent).startswith(
                            str(_dbdir) + os.sep):
                    return {"ok": False,
                            "error":
                                "witness_must_be_"
                                "external"}
                if _apath.is_symlink():
                    return {"ok": False,
                            "error":
                                "witness_path_symlink"}
                adopt_rec, _present = \
                    _read_witness_file(
                        str(_aparent / _apath.name))
                if not _present:
                    return {"ok": False,
                            "error":
                                "purge_witness_missing"}
                if adopt_rec is None or not \
                        adopt_rec.get("store_id"):
                    return {"ok": False,
                            "error":
                                "purge_witness_malformed"}
                _local = {v for v in (
                    self._live_tombstone().get(
                        "purged_fps", []) or [])
                    if _fp_ok(v)}
                _local |= {v for v in (
                    getattr(self, "_purge_tombstone",
                            {}) or {}).get(
                                "purged_fps", []) or []
                    if _fp_ok(v)}
                _tomb_live = self._live_tombstone()
                if set(adopt_rec["purged_fps"]) \
                        != _local or not _local or \
                        adopt_rec["at"] != \
                        _tomb_live.get("at") or \
                        adopt_rec["primary_fp"] not in (
                            _tomb_live.get(
                                "primary_fp"),
                            _salt_fp(self._salt)):
                    # fps alone can collide across stores
                    # with identical salt history; the
                    # purge instant + primary bind it to
                    # THIS tombstone.
                    return {"ok": False,
                            "error":
                                "witness_fps_mismatch",
                            "witness_hash":
                                adopt_rec[
                                    "witness_hash"]}
            if adopt_rec is not None and \
                    _witness_version(
                        adopt_rec["schema"]) < \
                    self._live_witness_floor():
                return {"ok": False,
                        "error": "purge_witness_downgrade",
                        "witness_hash":
                            adopt_rec["witness_hash"]}
            if adopt_rec is not None:
                _lin = list(getattr(
                    self, "_store_lineage", []) or [])
                if _lin and _lin[-1]["store_id"] != \
                        adopt_rec["store_id"]:
                    # Adopt is restore of the lineage
                    # tail, never fabricating ancestry
                    # onto a different store's chain.
                    return {"ok": False,
                            "error":
                                "adopt_lineage_mismatch",
                            "witness_hash":
                                adopt_rec[
                                    "witness_hash"]}
            _lin_row2 = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_lineage'"
            ).fetchone()
            _comp_row_p = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            _cur_ckpt_p, _ckpt_ok_p = \
                self._live_checkpoint_state()
            _preview_hash = _value_hash(json.dumps({
                "mode": "adopt" if adopt_rec
                else "mint_fresh",
                "malformed_hash": malformed_hash,
                "witness_hash": (adopt_rec or {}).get(
                    "witness_hash", ""),
                "lineage_hash": _value_hash(
                    str(_lin_row2[0])
                    if _lin_row2 else ""),
                "compaction_hash": _value_hash(
                    str(_comp_row_p[0])
                    if _comp_row_p else ""),
                "current_checkpoint_hash": _cur_ckpt_p,
                "tombstone": self._live_tombstone(),
            }, sort_keys=True, default=str))
            preview = {
                "ok": True, "dry_run": not confirm,
                "preview_hash": _preview_hash,
                "malformed_hash": malformed_hash,
                "mode": "adopt" if adopt_rec
                else "mint_fresh",
                "witness_hash": (adopt_rec or {}).get(
                    "witness_hash", ""),
                "witness_schema": (adopt_rec or {}).get(
                    "schema", ""),
                "witness_checkpoint_hash":
                    (adopt_rec or {}).get(
                        "lineage_checkpoint_hash", ""),
                "current_checkpoint_hash": _cur_ckpt_p,
                "checkpoint_consistent": _ckpt_ok_p,
                "witness_floor":
                    self._live_witness_floor(),
                "lineage_malformed": bool(getattr(
                    self, "_store_lineage_malformed",
                    False))}
            if not confirm:
                return preview
            if expected_preview_hash \
                    != _preview_hash:
                return {"ok": False,
                        "error":
                            "preview_hash_mismatch",
                        "preview_hash": _preview_hash}
            if expected_malformed_hash \
                    != malformed_hash:
                return {"ok": False,
                        "error":
                            "malformed_hash_mismatch",
                        "malformed_hash": malformed_hash}
            if adopt_rec is not None and \
                    expected_witness_hash != \
                    adopt_rec["witness_hash"]:
                return {"ok": False,
                        "error": "witness_hash_mismatch",
                        "witness_hash":
                            adopt_rec["witness_hash"]}
            new_id = adopt_rec["store_id"] \
                if adopt_rec else \
                "mrs_" + secrets.token_hex(16)
            _lin_malformed_hash = ""
            lineage = list(getattr(
                self, "_store_lineage", []) or [])
            if getattr(self,
                       "_store_lineage_malformed",
                       False):
                _lrow = self._db.execute(
                    "SELECT value FROM meta WHERE"
                    " key='registry_store_lineage'"
                ).fetchone()
                _lin_malformed_hash = _value_hash(
                    str(_lrow[0]) if _lrow else "")
                lineage = []
            _restore_tail = bool(
                lineage and lineage[-1]["store_id"]
                == new_id)
            _compacted_fps = set((getattr(
                self, "_lineage_compaction", None)
                or {}).get("compacted_id_fps", []))
            if not adopt_rec:
                while _store_id_fp(new_id) \
                        in _compacted_fps or any(
                            e["store_id"] == new_id
                            for e in lineage):
                    new_id = "mrs_" + \
                        secrets.token_hex(16)
            if not _restore_tail and (
                    any(e["store_id"] == new_id
                        for e in lineage)
                    or _store_id_fp(new_id)
                    in _compacted_fps):
                # Duplicate id would make lineage parse
                # refuse on next boot (cycle); a folded
                # id re-entering is the same cycle with
                # the evidence compacted away.
                return {"ok": False,
                        "error":
                            "store_id_already_in_"
                            "lineage"}
            if not _restore_tail:
                if len(lineage) >= _LINEAGE_CAP:
                    return {"ok": False,
                            "error": "lineage_over_cap",
                            "lineage_depth": len(lineage),
                            "compaction_door":
                                "compact_store_lineage"}
                lineage.append({
                    "store_id": new_id,
                    "parent_store_id":
                        lineage[-1]["store_id"]
                        if lineage else "",
                    "kind": "adopt" if adopt_rec
                    else "repair",
                    "at": self._now(), "by": attestor})
            _comp_row = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            _clear_comp = bool(
                _comp_row and getattr(
                    self, "_store_lineage_malformed",
                    False))
            record = {
                "malformed_hash": malformed_hash,
                "repaired_at": self._now(),
                "by": attestor,
                "mode": preview["mode"],
                "new_store_id": new_id,
                "witness_hash": preview[
                    "witness_hash"],
                "lineage_malformed_hash":
                    _lin_malformed_hash,
                "compaction_orphan_hash":
                    _value_hash(str(_comp_row[0]))
                    if _clear_comp else ""}
            self._persist_store_identity_locked(
                new_id, lineage, preview["mode"],
                attestor, repair_record=record,
                expected_lineage_raw=str(_lin_row2[0])
                if _lin_row2 else "",
                clear_lineage_compaction=_clear_comp)
            if adopt_rec is not None:
                self._purge_witness = adopt_rec
                self._purge_witness_path = str(
                    adopt_witness_path)
                self._witness_floor = max(
                    getattr(self, "_witness_floor", 1),
                    _witness_version(
                        adopt_rec["schema"]))
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('witness_min_schema', ?)"
                    " ON CONFLICT(key) DO UPDATE SET"
                    " value=excluded.value",
                    (str(self._witness_floor),))
                self._db.commit()
                if adopt_rec.get("lineage_tail_hash") \
                        and adopt_rec[
                            "lineage_tail_hash"] == \
                        self._live_tail_hash():
                    self._persist_bound_tail(
                        adopt_rec["lineage_tail_hash"])
                if getattr(
                        self, "_purge_witness_alarm",
                        "") in (
                        "purge_witness_store_mismatch",
                        "purge_witness_downgrade"):
                    self._purge_witness_alarm = ""
                if getattr(
                        self, "_purge_witness_owed",
                        "") == \
                        "purge_witness_remint_owed":
                    self._purge_witness_owed = ""
                _cur_ckpt, _ckpt_ok = \
                    self._live_checkpoint_state()
                _ad_ckpt = adopt_rec.get(
                    "lineage_checkpoint_hash", "")
                if adopt_rec["schema"] == \
                        _WITNESS_SCHEMA_V4 and \
                        adopt_rec.get(
                            "lineage_tail_hash", "") != \
                        self._live_tail_hash():
                    self._purge_witness_alarm = \
                        "purge_witness_lineage_" \
                        "tail_mismatch"
                    self._purge_tombstone_alarm = \
                        "purge_witness_lineage_" \
                        "tail_mismatch"
                    self._purge_witness_owed = \
                        "purge_witness_checkpoint_" \
                        "rebind_owed"
                    preview["tail_mismatch"] = True
                elif adopt_rec["schema"] in (
                        _WITNESS_SCHEMA_V3,
                        _WITNESS_SCHEMA_V4) and \
                        _ad_ckpt and (not _ckpt_ok
                                      or _ad_ckpt
                                      != _cur_ckpt):
                    # Adopted witness bound a checkpoint
                    # this DB does not carry: alarm stays
                    # until attested rebind, never
                    # cleared by the adopt itself.
                    self._purge_witness_alarm = \
                        "purge_witness_checkpoint_" \
                        "mismatch"
                    self._purge_tombstone_alarm = \
                        "purge_witness_checkpoint_" \
                        "mismatch"
                    self._purge_witness_owed = \
                        "purge_witness_checkpoint_" \
                        "rebind_owed"
                    preview["checkpoint_mismatch"] = \
                        True
                elif adopt_rec["schema"] == \
                        _WITNESS_SCHEMA_V2:
                    self._purge_witness_owed = \
                        "purge_witness_checkpoint_" \
                        "unbound"
                elif adopt_rec["schema"] == \
                        _WITNESS_SCHEMA_V3:
                    self._purge_witness_owed = \
                        "purge_witness_lineage_" \
                        "tail_unbound"
                elif adopt_rec["schema"] == \
                        _WITNESS_SCHEMA_V4 and \
                        not _ad_ckpt and _cur_ckpt:
                    self._purge_witness_owed = \
                        "purge_witness_checkpoint_stale"
            preview.update({
                "dry_run": False, "repaired": True,
                "new_store_id": new_id})
            return preview

    def repair_store_lineage(
            self, *, attestor: str,
            confirm: bool = False,
            expected_lineage_hash: str = "",
            expected_compaction_hash: str = "") -> dict:
        """Exit for valid id + malformed/mismatched
        lineage (fork/repair both refused).  Attested,
        hash-bound preview; malformed lineage is
        quarantined by hash and lineage reseeds as
        origin_unknown for the current id.  Cap
        compaction is compact_store_lineage."""
        if attestor not in ("operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            current = getattr(self, "_store_id", "")
            if not _store_id_ok(current):
                return {"ok": False,
                        "error":
                            "store_id_malformed_"
                            "repair_first"}
            row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_lineage'"
            ).fetchone()
            raw = str(row[0]) if row else ""
            parsed = _parse_lineage(raw) if raw \
                else None
            _comp_row0 = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            _comp0 = _parse_lineage_compaction(
                str(_comp_row0[0])) if _comp_row0 \
                else None
            _ckpt_hash, _ckpt_ok = \
                _lineage_checkpoint_state(
                    _comp0, parsed or [],
                    compaction_malformed=bool(
                        _comp_row0 and _comp0 is None),
                    lineage_malformed=parsed is None
                    and bool(raw))
            if parsed and parsed[-1]["store_id"] \
                    == current and _ckpt_ok:
                return {"ok": False,
                        "error": "lineage_not_broken"}
            lineage_hash = _value_hash(raw)
            _comp_present = _comp_row0 is not None
            _comp_hash = _value_hash(
                str(_comp_row0[0])
                if _comp_row0 else "")
            _wit_rl = getattr(
                self, "_purge_witness", None) or {}
            preview = {"ok": True,
                       "dry_run": not confirm,
                       "lineage_hash": lineage_hash,
                       "compaction_hash": _comp_hash,
                       "compacted_count": len(
                           (_comp0 or {}).get(
                               "compacted_id_fps",
                               [])),
                       "witness_checkpoint_hash":
                           _wit_rl.get(
                               "lineage_checkpoint_"
                               "hash", ""),
                       "current_checkpoint_hash":
                           _ckpt_hash,
                       "malformed": parsed is None,
                       "checkpoint_inconsistent":
                           not _ckpt_ok,
                       "compaction_orphan_cleared":
                           _comp_present,
                       "witness_lineage_tail_hash":
                           _wit_rl.get(
                               "lineage_tail_hash", ""),
                       "current_lineage_tail_hash":
                           _lineage_tail_hash(parsed)
                           if parsed else "",
                       "witness_rebind_owed_after": bool(
                           _wit_rl.get(
                               "lineage_checkpoint_"
                               "hash")
                           or _wit_rl.get(
                               "lineage_tail_hash"))}
            if not confirm:
                return preview
            if expected_lineage_hash != lineage_hash:
                return {"ok": False,
                        "error":
                            "lineage_hash_mismatch",
                        "lineage_hash": lineage_hash}
            if _comp_present and \
                    expected_compaction_hash != \
                    _comp_hash:
                return {"ok": False,
                        "error": "compaction_hash_"
                                 "mismatch",
                        "compaction_hash": _comp_hash}
            lineage = [{
                "store_id": current,
                "parent_store_id": "",
                "kind": "origin_unknown",
                "at": self._now(), "by": attestor}]
            _comp_row = self._db.execute(
                "SELECT value FROM meta WHERE key="
                "'registry_store_lineage_compaction'"
            ).fetchone()
            record = {
                "lineage_malformed_hash": lineage_hash,
                "repaired_at": self._now(),
                "by": attestor, "mode": "lineage",
                "new_store_id": current,
                "compaction_orphan_hash":
                    _value_hash(str(_comp_row[0]))
                    if _comp_row else ""}
            self._persist_store_identity_locked(
                current, lineage, "lineage", attestor,
                repair_record=record,
                expected_lineage_raw=raw,
                clear_lineage_compaction=bool(
                    _comp_row))
            if _wit_rl.get("lineage_tail_hash") or \
                    _wit_rl.get(
                        "lineage_checkpoint_hash"):
                # Reseed changed the tail: persist the
                # rebind obligation (next boot alarms
                # tail mismatch until attested rebind).
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('witness_refresh_owed', ?)"
                    " ON CONFLICT(key) DO UPDATE SET"
                    " value=excluded.value",
                    (str(self._now()),))
                self._db.commit()
                self._witness_refresh_owed_persisted = \
                    True
            preview.update({"dry_run": False,
                            "repaired": True})
            return preview

    def fork_store_identity(
            self, *, attestor: str,
            confirm: bool = False,
            expected_store_id: str = "") -> dict:
        """Clone door: a copied DB shares the origin's
        store_id, so its witness validates against the
        origin's evidence and rotations diverge unnamed.
        Forking mints this copy its own id and records
        parent lineage; the parent-bound witness becomes
        foreign here (re-mint owed, named).  Attested,
        dry-run unless confirm binds the current id.
        Detection of an un-forked clone is impossible
        from inside the copy — this door is the naming,
        not a detector."""
        if attestor not in ("operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            current = getattr(self, "_store_id", "")
            if not _store_id_ok(current):
                return {"ok": False,
                        "error":
                            "store_id_malformed_"
                            "repair_first"}
            if getattr(self,
                       "_store_lineage_malformed",
                       False):
                return {"ok": False,
                        "error": "store_lineage_malformed"}
            lineage = list(getattr(
                self, "_store_lineage", []) or [])
            if lineage and lineage[-1]["store_id"] \
                    != current:
                return {"ok": False,
                        "error": "store_lineage_mismatch"}
            _lin_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='registry_store_lineage'"
            ).fetchone()
            _lin_raw = str(_lin_row[0]) \
                if _lin_row else ""
            if _lin_raw and _parse_lineage(_lin_raw) \
                    != lineage:
                # Another process compacted/forked since
                # boot; cached lineage would erase it.
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            _wit = getattr(self, "_purge_witness",
                           None) or {}
            _fk_ckpt, _fk_ok = \
                self._live_checkpoint_state()
            preview = {
                "ok": True, "dry_run": not confirm,
                "current_store_id": current,
                "lineage_depth": len(lineage),
                "witness_bound_to_current": bool(
                    _wit.get("store_id") == current),
                "witness_remint_owed_after": bool(
                    _wit.get("store_id")),
                "witness_checkpoint_hash": _wit.get(
                    "lineage_checkpoint_hash", ""),
                "current_checkpoint_hash": _fk_ckpt,
                "checkpoint_consistent": _fk_ok,
                "checkpoint_mismatch_carried": bool(
                    _wit.get(
                        "lineage_checkpoint_hash")
                    and _wit[
                        "lineage_checkpoint_hash"]
                    != _fk_ckpt),
                "witness_lineage_tail_hash": _wit.get(
                    "lineage_tail_hash", ""),
                "current_lineage_tail_hash":
                    _lineage_tail_hash(lineage),
                "tail_mismatch_carried": bool(
                    _wit.get("lineage_tail_hash")
                    and _wit["lineage_tail_hash"]
                    != _lineage_tail_hash(lineage)),
                "witness_floor_inherited":
                    self._live_witness_floor(),
                "lineage_at_cap": len(lineage)
                >= _LINEAGE_CAP,
                "compaction_door":
                    "compact_store_lineage"}
            if not confirm:
                return preview
            if expected_store_id != current:
                return {"ok": False,
                        "error": "store_id_mismatch",
                        "current_store_id": current}
            if not lineage:
                lineage = [{
                    "store_id": current,
                    "parent_store_id": "",
                    "kind": "origin_unknown",
                    "at": self._now(), "by": attestor}]
            if len(lineage) >= _LINEAGE_CAP:
                return {"ok": False,
                        "error": "lineage_over_cap",
                        "lineage_depth": len(lineage),
                        "compaction_door":
                            "compact_store_lineage"}
            _compacted_fps = set((getattr(
                self, "_lineage_compaction", None)
                or {}).get("compacted_id_fps", []))
            new_id = "mrs_" + secrets.token_hex(16)
            while _store_id_fp(new_id) in _compacted_fps \
                    or any(e["store_id"] == new_id
                           for e in lineage):
                new_id = "mrs_" + secrets.token_hex(16)
            lineage.append({
                "store_id": new_id,
                "parent_store_id": current,
                "kind": "fork",
                "at": self._now(), "by": attestor})
            self._persist_store_identity_locked(
                new_id, lineage, "fork", attestor,
                expected_lineage_raw=_lin_raw)
            preview.update({
                "dry_run": False, "forked": True,
                "new_store_id": new_id,
                "parent_store_id": current})
            return preview

    def import_purge_witness(
            self, record=None, *, path: str = "",
            attestor: str,
            confirm: bool = False,
            allow_store_mismatch: bool = False,
            expected_witness_hash: str = "") -> dict:
        """Restore the local tombstone from an external
        witness (the full-rollback recovery door): unions
        witness purged_fps into meta + sidecar tombstone.
        Dry-run unless confirm.  If a purged salt is
        currently presented the alarm stays/raises —
        importing evidence never launders the salt."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        rec = None
        if path:
            rec, present = _read_witness_file(str(path))
            if not present:
                return {"ok": False,
                        "error": "purge_witness_missing"}
        elif isinstance(record, dict):
            rec = _parse_witness(json.dumps(record))
        if rec is None:
            return {"ok": False,
                    "error": "purge_witness_malformed"}
        _foreign = bool(rec.get("store_id")) and \
            rec["store_id"] != getattr(
                self, "_store_id", "")
        _downgrade = _witness_version(
            rec["schema"]) < getattr(
                self, "_witness_floor", 1)
        if _downgrade and not allow_store_mismatch:
            return {"ok": False,
                    "error": "purge_witness_downgrade",
                    "store_bound": False}
        if _foreign and not allow_store_mismatch:
            # A /2 witness for another store is not this
            # store's rollback evidence.  The attested
            # override exists for the pre-store-id
            # rollback (DB restored to before minting,
            # fresh id minted) — operator names it.
            return {"ok": False,
                    "error":
                        "purge_witness_store_mismatch",
                    "store_bound": False}
        if confirm and expected_witness_hash != \
                rec["witness_hash"]:
            # Attestation binds to the exact record
            # previewed; a swapped file cannot ride it.
            return {"ok": False,
                    "error":
                        "witness_hash_mismatch",
                    "witness_hash": rec["witness_hash"]}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            tomb = self._live_tombstone() or {}
            local = {v for v in tomb.get("purged_fps", [])
                     or [] if _fp_ok(v)}
            merged = sorted(local
                            | set(rec["purged_fps"]))
            if len(merged) > 64:
                return {"ok": False,
                        "error": "tombstone_fps_over_cap"}
            primary = str(tomb.get("primary_fp")
                          or rec["primary_fp"]
                          or _salt_fp(self._salt))
            if primary in merged:
                return {"ok": False,
                        "error":
                            "tombstone_primary_invalid"}
            # Live room recheck (mirror boot probe): env,
            # PREV, meta legacy, salt file, .legacy — not
            # only in-memory salts.
            _room = [self._salt,
                     getattr(self, "_pending_salt", "")]
            _room += list(getattr(
                self, "_legacy_salts", []))
            _room.append((os.environ.get(
                "NM_MEMBER_REGISTRY_PHONE_SALT")
                or "").strip())
            _room.append((os.environ.get(
                "NM_MEMBER_REGISTRY_PHONE_SALT_PREV")
                or "").strip())
            _meta_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='phone_salt'").fetchone()
            if _meta_row:
                _room.append(str(_meta_row[0]))
            _salt_file = getattr(
                self, "_salt_file_path",
                str(self._path) + ".phone-salt")
            for _fp_path in (_salt_file,
                             _salt_file + ".legacy"):
                try:
                    with open(_fp_path,
                              encoding="ascii") as _fh:
                        _room += [
                            v.strip() for v in
                            _fh.read(65536).splitlines()]
                except OSError:
                    pass
            present_fps = {
                _salt_fp(v) for v in _room
                if isinstance(v, str)
                and 32 <= len(v) <= 128 and all(
                    c in "0123456789abcdef" for c in v)}
            reintroduced = sorted(
                present_fps & set(merged))
            _row_fps = {str(r[0]) for r in
                        self._db.execute(
                "SELECT DISTINCT phone_salt_fp FROM"
                " identities WHERE phone_hmac<>''"
                " UNION SELECT DISTINCT phone_salt_fp"
                " FROM identity_surfaces WHERE"
                " phone_hmac<>''")}
            rows_present = sorted(
                _row_fps & set(merged))
            _cur_ckpt, _ckpt_ok = \
                self._live_checkpoint_state()
            _rec_ckpt = rec.get(
                "lineage_checkpoint_hash", "")
            _cur_tail = self._live_tail_hash()
            _rec_tail = rec.get("lineage_tail_hash", "")
            if _foreign:
                _tail_state = "foreign"
            elif rec["schema"] != _WITNESS_SCHEMA_V4:
                _tail_state = "unbound"
            elif _rec_tail != _cur_tail:
                _tail_state = "mismatch"
            else:
                _tail_state = "bound"
            if _foreign:
                _ckpt_state = "foreign"
            elif rec["schema"] not in (
                    _WITNESS_SCHEMA_V3,
                    _WITNESS_SCHEMA_V4):
                _ckpt_state = "unbound"
            elif _rec_ckpt and (not _ckpt_ok
                                or _rec_ckpt
                                != _cur_ckpt):
                _ckpt_state = "mismatch"
            elif not _rec_ckpt and _cur_ckpt:
                _ckpt_state = "stale"
            else:
                _ckpt_state = "bound"
            preview = {
                "ok": True, "dry_run": not confirm,
                "witness_hash": rec["witness_hash"],
                "checkpoint_state": _ckpt_state,
                "lineage_checkpoint_hash": _rec_ckpt,
                "current_checkpoint_hash": _cur_ckpt,
                "tail_state": _tail_state,
                "lineage_tail_hash": _rec_tail,
                "current_lineage_tail_hash": _cur_tail,
                "store_bound": bool(
                    rec.get("store_id"))
                and not _foreign,
                "store_mismatch_attested": bool(
                    _foreign or _downgrade),
                "purged_salt_count": len(merged),
                "added_fps": sorted(
                    set(merged) - local),
                "reintroduced_fps": reintroduced,
                "rows_present_fps": rows_present}
            if not confirm:
                return preview
            if not _foreign and not _downgrade:
                # Floor rises on same-store evidence only;
                # a foreign /3 must not downgrade this
                # store's legit /2 (wrong-env DoS).
                self._witness_floor = max(
                    self._live_witness_floor(),
                    _witness_version(rec["schema"]))
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('witness_min_schema', ?)"
                    " ON CONFLICT(key) DO UPDATE SET"
                    " value=excluded.value",
                    (str(self._witness_floor),))
            new_tomb = {k: v for k, v in tomb.items()
                        if not k.startswith("_")}
            new_tomb.update({
                "purged_fps": merged,
                "primary_fp": primary,
                "witness_imported_at": self._now(),
                "witness_hash": rec["witness_hash"],
                "witness_imported_by": attestor,
                "witness_imported_from_store_id":
                    rec.get("store_id", ""),
                "witness_imported_checkpoint_hash":
                    _rec_ckpt,
                "witness_imported_lineage_tail_hash":
                    _rec_tail,
                "witness_min_schema":
                    self._live_witness_floor()})
            new_tomb = self._stamp_tombstone(new_tomb)
            if not new_tomb.get("at"):
                new_tomb["at"] = rec["at"]
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(new_tomb),))
            self._db.commit()
            self._purge_tombstone = new_tomb
            self._purge_witness = rec
            self._write_tombstone_sidecar()
            if reintroduced or rows_present:
                self._purge_tombstone[\
                    "_reintroduced_fps"] = \
                    reintroduced or rows_present
                _alarm = ("purged_salt_reintroduced"
                          if reintroduced else
                          "purged_salt_rows_present")
                self._purge_tombstone_alarm = _alarm
                self._purge_witness_alarm = _alarm
                self._rotation_blocked = _alarm
            else:
                if getattr(self,
                           "_purge_witness_alarm", "") \
                        in ("purge_witness_tombstone_"
                            "missing",
                            "purge_witness_missing",
                            "purge_witness_malformed",
                            "purge_witness_store_"
                            "mismatch"):
                    self._purge_witness_alarm = ""
                if getattr(self,
                           "_purge_tombstone_alarm", "") \
                        in ("purge_witness_tombstone_"
                            "missing",
                            "purge_witness_missing",
                            "purge_witness_malformed",
                            "purge_witness_store_"
                            "mismatch"):
                    self._purge_tombstone_alarm = ""
                if getattr(self, "_rotation_blocked", "") \
                        in ("purge_witness_tombstone_"
                            "missing",
                            "purge_witness_missing",
                            "purge_witness_malformed",
                            "purge_witness_store_"
                            "mismatch"):
                    self._rotation_blocked = ""
            if _tail_state == "mismatch" or \
                    _ckpt_state == "mismatch":
                # Importing fps never launders lineage
                # evidence: alarm (re)arms, rebind owed.
                _alarm = ("purge_witness_lineage_"
                          "tail_mismatch"
                          if _tail_state == "mismatch"
                          else "purge_witness_"
                          "checkpoint_mismatch")
                self._purge_witness_alarm = _alarm
                self._purge_tombstone_alarm = _alarm
                self._rotation_blocked = _alarm
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_" \
                    "rebind_owed"
                pass
            elif _foreign or _downgrade or \
                    not rec.get("store_id"):
                self._purge_witness_owed = \
                    "purge_witness_remint_owed"
            elif _tail_state == "unbound" and \
                    rec["schema"] == _WITNESS_SCHEMA_V3:
                self._purge_witness_owed = \
                    "purge_witness_lineage_tail_unbound"
            elif _ckpt_state == "unbound":
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_unbound"
            elif _ckpt_state == "stale":
                self._purge_witness_owed = \
                    "purge_witness_checkpoint_stale"
            if not _foreign and not _downgrade and \
                    _rec_tail and _tail_state == "bound":
                self._persist_bound_tail(_rec_tail)
            preview.update({"dry_run": False,
                            "imported": True,
                            "alarm": getattr(
                                self,
                                "_purge_tombstone_alarm",
                                "")})
            return preview

    def acknowledge_purge_tombstone(
            self, *, attestor: str,
            confirm: bool = False,
            expected_tombstone_hash: str = "") -> dict:
        """Operator exit from a tombstone alarm: only
        when NO purged salt is currently presented
        (meta/.legacy/PREV/env/file candidates rechecked
        live).  Dry-run unless confirm.  A malformed
        tombstone is replaced with an acknowledged empty
        one (named in the record); a valid tombstone
        keeps its purged_fps and gains acknowledged_at/
        attestor.  Never clears while a purged salt is
        still in the room."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='legacy_salt_purge'").fetchone()
            if row is None:
                return {"ok": False,
                        "error": "no_purge_tombstone"}
            tomb, malformed = {}, False
            try:
                tomb = json.loads(row[0])
                if not isinstance(tomb, dict) \
                        or not isinstance(
                            tomb.get("purged_fps"), list):
                    raise ValueError("bad tombstone")
            except (TypeError, ValueError):
                tomb, malformed = {}, True
            purged = {str(v) for v in
                      tomb.get("purged_fps", [])}
            # Witness-only fps stay purged through ack:
            # forgetting them in-process would re-admit a
            # witness-purged salt until reboot.
            _wit = getattr(self, "_purge_witness", None)
            if _wit and not (
                    _wit.get("store_id") and
                    _wit["store_id"] != getattr(
                        self, "_store_id", "")) and \
                    _witness_version(
                        _wit.get("schema")) >= \
                    self._live_witness_floor() and \
                    getattr(self, "_purge_witness_alarm",
                            "") != \
                    "purge_witness_not_external":
                # Only qualifying witness fps union via
                # ack: foreign, downgrade and not-external
                # records merge nothing (boot rule).
                purged |= set(_wit.get("purged_fps", []))
            tomb_primary = str(
                tomb.get("primary_fp") or "")
            prev_env = (os.environ.get(
                "NM_MEMBER_REGISTRY_PHONE_SALT_PREV")
                or "").strip()
            meta_legacy_row = self._db.execute(
                "SELECT value FROM meta WHERE"
                " key='phone_salt'").fetchone()
            _live_file_salts = []
            for _path in (getattr(
                    self, "_salt_file_path",
                    str(self._path) + ".phone-salt"),
                    getattr(self, "_salt_file_path",
                            str(self._path)
                            + ".phone-salt") + ".legacy"):
                try:
                    with open(_path,
                              encoding="ascii") as _fh:
                        for _line in _fh.read(
                                65536).splitlines():
                            _v = _line.strip()
                            if 32 <= len(_v) <= 128 \
                                    and all(
                                        c in
                                        "0123456789abcdef"
                                        for c in _v):
                                _live_file_salts.append(_v)
                except OSError:
                    pass
            present = {_salt_fp(v) for v in
                       ([prev_env,
                         (os.environ.get(
                             "NM_MEMBER_REGISTRY_"
                             "PHONE_SALT") or "").strip(),
                         str(meta_legacy_row[0])
                         if meta_legacy_row else "",
                         self._salt,
                         getattr(self, "_pending_salt",
                                 "")]
                        + list(getattr(
                            self, "_legacy_salts", []))
                        + _live_file_salts)
                       if v}
            reintroduced = sorted(
                (present & purged)
                - ({tomb_primary} if tomb_primary
                   else set()))
            _tomb_hash = hashlib.sha256(
                str(row[0]).encode()).hexdigest()
            preview = {
                "ok": True, "dry_run": not confirm,
                "malformed": malformed,
                "tombstone_hash": _tomb_hash,
                "alarm": getattr(
                    self, "_purge_tombstone_alarm", ""),
                "reintroduced_fps": reintroduced,
                "purged_salt_count": len(purged)}
            if reintroduced:
                return {"ok": False,
                        "error":
                            "purged_salt_still_present",
                        **preview, "ok": False}
            if malformed and (prev_env or meta_legacy_row
                              or any(
                                  v != self._salt
                                  for v in getattr(
                                      self, "_legacy_salts",
                                      []))):
                # Cannot attest a malformed tombstone away
                # while unidentified legacy salts are in
                # the room — purge/separate first.
                return {"ok": False,
                        "error": "legacy_salts_present_"
                                 "tombstone_malformed",
                        **preview, "ok": False}
            if not confirm:
                return preview
            if malformed and expected_tombstone_hash \
                    != _tomb_hash:
                # Confirm binds to the previewed hash of
                # exactly what is being discarded.
                return {"ok": False,
                        "error":
                            "tombstone_hash_mismatch",
                        **preview, "ok": False}
            if malformed:
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('legacy_salt_purge_quarantine', ?)"
                    " ON CONFLICT(key) DO UPDATE SET"
                    " value=excluded.value",
                    (json.dumps({
                        "at": self._now(),
                        "attestor": attestor,
                        "sha256": _tomb_hash,
                        "bytes": len(str(row[0])),
                    }),))
                tomb = {"purged_fps": [],
                        "replaced_malformed": True}
            tomb = {k: v for k, v in tomb.items()
                    if not k.startswith("_")}
            if purged:
                tomb["purged_fps"] = sorted(purged)
            tomb["acknowledged_at"] = self._now()
            tomb["acknowledged_by"] = attestor
            if not tomb.get("primary_fp"):
                tomb["primary_fp"] = _salt_fp(self._salt)
            tomb = self._stamp_tombstone(tomb)
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(tomb),))
            self._db.commit()
            self._purge_tombstone = tomb
            if getattr(self, "_rotation_blocked", "") \
                    == getattr(
                        self, "_purge_tombstone_alarm",
                        ""):
                self._rotation_blocked = ""
            self._purge_tombstone_alarm = (
                getattr(self,
                        "_purge_witness_alarm", "")
                if getattr(self,
                           "_purge_witness_alarm", "")
                in ("purge_witness_checkpoint_mismatch",
                    "purge_witness_lineage_tail_mismatch")
                else "")
            if self._purge_tombstone_alarm:
                self._rotation_blocked = \
                    self._purge_tombstone_alarm
            self._write_tombstone_sidecar()
            preview.update({"dry_run": False,
                            "acknowledged": True})
            return preview

    def supersede_purge_tombstone(
            self, *, attestor: str,
            confirm: bool = False,
            expected_reintroduced_fps=None) -> dict:
        """Attested intentional rotate-back: move the
        currently-reintroduced purged fps out of
        purged_fps into superseded history (retained,
        audited) so a deliberate recovery can proceed
        after restart.  Distinct from acknowledge,
        which refuses while a purged salt is present.
        Confirm binds to the exact reintroduced set."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        with self._lock:
            if self._live_identity_stale_locked():
                return {"ok": False,
                        "error":
                            "store_identity_stale_"
                            "restart_required"}
            tomb = self._live_tombstone()
            if not tomb:
                return {"ok": False,
                        "error": "no_purge_tombstone"}
            reintroduced = sorted(
                (getattr(self, "_purge_tombstone", {})
                 or {}).get("_reintroduced_fps", []))
            preview = {
                "ok": True, "dry_run": not confirm,
                "reintroduced_fps": reintroduced,
                "alarm": getattr(
                    self, "_purge_tombstone_alarm", "")}
            if not reintroduced:
                return {"ok": False,
                        "error": "nothing_reintroduced",
                        **preview, "ok": False}
            if not confirm:
                return preview
            if sorted(expected_reintroduced_fps or []) \
                    != reintroduced:
                return {"ok": False,
                        "error":
                            "reintroduced_set_mismatch",
                        **preview, "ok": False}
            _wit = getattr(self, "_purge_witness", None)
            if _wit and not (
                    _wit.get("store_id") and
                    _wit["store_id"] != getattr(
                        self, "_store_id", "")) and \
                    _witness_version(
                        _wit.get("schema")) >= \
                    self._live_witness_floor() and \
                    getattr(self, "_purge_witness_alarm",
                            "") != \
                    "purge_witness_not_external" and \
                    set(reintroduced) & set(
                        _wit.get("purged_fps", [])):
                # Rotate-back cannot converge while the
                # external witness still names these fps:
                # supersede/remove the witness first.
                return {"ok": False,
                        "error":
                            "witness_supersede_owed",
                        **preview, "ok": False}
            tomb = {k: v for k, v in tomb.items()
                    if not k.startswith("_")}
            tomb["purged_fps"] = sorted(
                set(tomb.get("purged_fps", []) or [])
                - set(reintroduced))
            history = list(tomb.get("superseded", [])
                           or [])
            history.append({
                "at": self._now(),
                "attestor": attestor,
                "fps": reintroduced})
            tomb["superseded"] = history[-16:]
            tomb = self._stamp_tombstone(tomb)
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES"
                "('legacy_salt_purge', ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (json.dumps(tomb),))
            self._db.commit()
            self._purge_tombstone = tomb
            self._purge_tombstone_alarm = (
                getattr(self,
                        "_purge_witness_alarm", "")
                if getattr(self,
                           "_purge_witness_alarm", "")
                in ("purge_witness_checkpoint_mismatch",
                    "purge_witness_lineage_tail_mismatch")
                else "")
            if getattr(self, "_rotation_blocked", "") \
                    in ("purged_salt_reintroduced",
                        "purged_salt_rows_present"):
                self._rotation_blocked = \
                    self._purge_tombstone_alarm
            self._write_tombstone_sidecar()
            preview.update({
                "dry_run": False, "superseded": True,
                "restart_required": True})
            return preview

    def _ensure_group(self, group_key: str, now: float,
                      title: str = "") -> None:
        group_key = _canon_group_key(group_key)
        self._db.execute(
            "INSERT INTO groups(group_key, title, created_at,"
            " updated_at) VALUES(?,?,?,?)"
            " ON CONFLICT(group_key) DO UPDATE SET"
            " title=CASE WHEN excluded.title<>'' THEN excluded.title"
            " ELSE groups.title END, updated_at=excluded.updated_at",
            (group_key, title, now, now))

    # -- canonical identity ------------------------------------------

    def _resolve_identity(self, *, platform: str, user_id: str,
                          name: str = "", username: str = "",
                          phone: Any = "",
                          phone_provenance: str = "",
                          phone_dedupe: bool = True,
                          is_bot: bool = False,
                          deleted: bool = False,
                          at: float | None = None) -> str:
        """Canonical id for a surface sighting, creating / linking
        as needed.  Strong keys only: (platform, user_id), then
        phone HMAC.  Caller holds the lock; no commit here."""
        now = self._now(at)
        platform = _canon_platform(platform)
        user_id = _canon_surface_id(
            platform, str(user_id or "").strip())
        name = redact_phone_shaped(name)
        username = redact_phone_shaped(username)
        # Provenance: a phone arriving AS a WhatsApp JID (the
        # runtime/roster paths pass phone=<jid>) is platform-
        # derived, not caller-supplied.  Bare digit ids are NOT
        # phones here — a bare LID is indistinguishable from a
        # number and must never hash into the phone keyspace.
        # Provenance comes from the authenticated channel,
        # never string shape: whatsapp_jid only when this
        # surface IS the WhatsApp phone JID.  A phone= param
        # is always caller-supplied (explicit), even when
        # JID-shaped — otherwise knowing a number would mint
        # platform trust on any platform.
        jid_h = self._phone_hmac(
            user_id, platform_jid=True) if (
            platform == "whatsapp" and user_id.endswith(
                "@s.whatsapp.net")) else ""
        if "@" in str(phone or ""):
            phone = ""  # JID-shaped phone= never launders
        phone_h = self._phone_hmac(phone)
        # New explicit claims name their channel or are
        # member-typed claims (tier 0: stored for the
        # claimant, never absorbs/resolves/pre-claims).
        # whatsapp_jid asserted via phone= / unknown
        # labels discard the phone fail-closed.
        phone_source = _normalize_phone_provenance(
            phone_provenance) if phone_h else ""
        if phone_h and not phone_source:
            phone_h = ""
        if jid_h:
            # The surface's own JID number wins; a conflicting
            # caller-supplied number is discarded, never stored
            # against a surface asserting a different phone.
            phone_h, phone_source = jid_h, "whatsapp_jid"
        _digits = ""
        if phone_h:
            _digits = strong_phone_digits(
                user_id, platform_jid=True) if jid_h else \
                strong_phone_digits(phone)
        if phone_h and getattr(
                self, "_rotation_blocked", ""):
            # Rotation this process cannot serve: surfaces
            # still register, phone-bearing writes refuse
            # by name instead of minting wrong-era reps.
            phone_h, phone_source, jid_h = "", "", ""
            _digits = ""
        elif phone_h and _digits:
            if _phone_tier(phone_source) >= 1:
                # Tier>=1 sighting = re-attestation: rekey
                # the stored representation to the target
                # salt (or write new claims under it).
                phone_h = self._rekey_phone(_digits) \
                    or phone_h
            else:
                # Tier-0 typed claims never migrate a row —
                # knowing a number is not attesting it — but
                # storage rep is still target-era: reuse the
                # already-stored rep if one exists (never
                # duplicate split-brain across salts), else
                # write under the target salt, tagged.
                phone_h = self._stored_rep(_digits) or \
                    self._hmac_digits(
                        self._target_salt(), _digits) \
                    or phone_h
            if jid_h:
                jid_h = phone_h
        canonical = ""
        if user_id:
            row = self._db.execute(
                "SELECT canonical_id FROM identity_surfaces"
                " WHERE platform=? AND surface_user_id=?",
                (platform, user_id)).fetchone()
            if row is not None:
                canonical = self._follow_merged(
                    str(row["canonical_id"]))
        _cands = [self._hmac_digits(salt, _digits)
                  for salt in self._candidate_salts()
                  if _digits] or ([phone_h] if phone_h
                                  else [])
        phone_owner, phone_owner_tier, phone_ambiguous = \
            self._phone_owner_candidates(_cands)
        # Label-only upgrade: this canonical already
        # stores THIS HMAC (e.g. member-typed claim now
        # contact-shared).  Keeping phone_h duplicates
        # nothing — it only lets the tier CASE upgrade
        # the label — so owner/ambiguity conflicts with
        # OTHER canonicals do not discard it.
        _label_upgrade = bool(
            canonical and phone_h and self._db.execute(
                "SELECT 1 FROM identities WHERE"
                " canonical_id=? AND phone_hmac=?"
                " UNION ALL SELECT 1 FROM"
                " identity_surfaces WHERE"
                " canonical_id=? AND phone_hmac=?"
                " LIMIT 1",
                (canonical, phone_h,
                 canonical, phone_h)).fetchone())
        if phone_ambiguous and not canonical:
            # Ambiguous owners never absorb; a WhatsApp
            # surface still registers with its own key.
            # Tier-0 ambiguity never vetoes a tier>=1
            # claim storing alongside (lookups prefer
            # the labelled tier).
            if phone_source != "whatsapp_jid" and not (
                    phone_owner_tier == 0
                    and _phone_tier(phone_source) >= 1):
                phone_h, phone_source = "", ""
        elif phone_ambiguous and canonical \
                and phone_source != "whatsapp_jid" \
                and not _label_upgrade \
                and not (phone_owner_tier == 0
                         and _phone_tier(phone_source)
                         >= 1):
            # Ambiguous tier-0 claims never veto a
            # tier>=1 claim (typed never blocks).
            phone_h, phone_source = "", ""
        if phone_owner and canonical \
                and phone_owner != canonical:
            if (phone_owner_tier >= 1
                    or _phone_tier(phone_source) == 0) \
                    and not _label_upgrade:
                # Phone already bound to another live person:
                # never duplicate the HMAC onto this
                # identity/surface.  A legacy-unlabelled owner
                # also blocks a caller-supplied claim (two
                # untrusted claims never shadow each other).
                phone_h, phone_source = "", ""
            # else: platform-authenticated JID number beats a
            # legacy-unlabelled claim on another identity —
            # a pre-provenance pre-claim cannot veto or
            # absorb the real WhatsApp account.  The trusted
            # HMAC is stored here; lookups prefer labelled
            # sources.
        elif phone_owner and not canonical:
            if phone_source == "whatsapp_jid" \
                    and phone_owner_tier >= 1 \
                    and phone_dedupe:
                # Platform-derived claim dedupes onto a
                # labelled owner.  A member-typed claim
                # (tier 0) can never be that owner: it
                # neither absorbs this surface nor blocks
                # it — the trusted HMAC stores here and
                # lookups prefer the labelled tier.
                canonical = phone_owner
            elif phone_source == "whatsapp_jid":
                # Legacy-unlabelled match only: never absorb
                # the new WhatsApp surface into that identity
                # (unknown who asserted that number).  It
                # registers as itself WITH its trusted phone
                # key; joining that record needs the
                # confirmed merge path.
                pass
            else:
                # Caller-supplied phone must not pre-claim /
                # absorb another person's identity.  The new
                # surface registers as itself, phone unstored;
                # joining needs the confirmed merge path.
                phone_h, phone_source = "", ""
        if canonical and phone_h and not _label_upgrade:
            _existing_h = self._db.execute(
                "SELECT phone_hmac FROM identities"
                " WHERE canonical_id=?",
                (canonical,)).fetchone()
            if _existing_h and _existing_h["phone_hmac"] \
                    and _existing_h["phone_hmac"] != phone_h:
                # One canonical, one phone key: a
                # different number never splits identity
                # vs surface rows.
                phone_h, phone_source = "", ""
        if not canonical:
            canonical = "m_" + secrets.token_hex(8)
            self._db.execute(
                "INSERT INTO identities(canonical_id, display_name,"
                " username, is_bot, account_deleted, phone_hmac,"
                " phone_source, aliases_json, first_seen_at,"
                " created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (canonical, name, username, int(is_bot),
                 int(deleted), phone_h, phone_source,
                 json.dumps([name] if name else []), now, now, now))
        else:
            row = self._db.execute(
                "SELECT * FROM identities WHERE canonical_id=?",
                (canonical,)).fetchone()
            aliases = json.loads(row["aliases_json"] or "[]")
            if name and name not in aliases:
                aliases.append(name)
                # Rotating display names must not bloat the
                # row unbounded (gateway feeding path).
                aliases = aliases[-50:]
            self._db.execute(
                "UPDATE identities SET"
                " display_name=CASE WHEN ?<>'' THEN ?"
                " ELSE display_name END,"
                " username=CASE WHEN ?<>'' THEN ? ELSE username END,"
                " is_bot=MAX(is_bot, ?),"
                " account_deleted=MAX(account_deleted, ?),"
                " phone_hmac=CASE WHEN phone_hmac='' THEN ?"
                " ELSE phone_hmac END,"
                " phone_source=CASE WHEN phone_hmac='' THEN ?"
                " WHEN phone_hmac=? AND (CASE ?"
                " WHEN 'whatsapp_jid' THEN 2"
                " WHEN 'explicit_contact_share' THEN 1"
                " WHEN 'explicit_operator_asserted' THEN 1"
                " WHEN 'explicit' THEN 1 ELSE 0 END)"
                " > (CASE phone_source"
                " WHEN 'whatsapp_jid' THEN 2"
                " WHEN 'explicit_contact_share' THEN 1"
                " WHEN 'explicit_operator_asserted' THEN 1"
                " WHEN 'explicit' THEN 1 ELSE 0 END)"
                " THEN ? ELSE phone_source END,"
                " aliases_json=?,"
                " first_seen_at=MIN(COALESCE(first_seen_at, ?), ?),"
                " updated_at=? WHERE canonical_id=?",
                (name, name, username, username, int(is_bot),
                 int(deleted), phone_h, phone_source, phone_h,
                 phone_source, phone_source,
                 json.dumps(aliases),
                 now, now, now, canonical))
        if user_id:
            self._db.execute(
                "INSERT INTO identity_surfaces(platform,"
                " surface_user_id, canonical_id, username,"
                " phone_hmac, phone_source, first_seen_at,"
                " last_seen_at) VALUES(?,?,?,?,?,?,?,?)"
                " ON CONFLICT(platform, surface_user_id) DO UPDATE"
                " SET canonical_id=excluded.canonical_id,"
                " username=CASE WHEN excluded.username<>''"
                " THEN excluded.username ELSE username END,"
                " phone_source=CASE WHEN phone_hmac=''"
                " THEN excluded.phone_source"
                " WHEN phone_hmac=excluded.phone_hmac"
                " AND (CASE excluded.phone_source"
                " WHEN 'whatsapp_jid' THEN 2"
                " WHEN 'explicit_contact_share' THEN 1"
                " WHEN 'explicit_operator_asserted' THEN 1"
                " WHEN 'explicit' THEN 1 ELSE 0 END)"
                " > (CASE phone_source"
                " WHEN 'whatsapp_jid' THEN 2"
                " WHEN 'explicit_contact_share' THEN 1"
                " WHEN 'explicit_operator_asserted' THEN 1"
                " WHEN 'explicit' THEN 1 ELSE 0 END)"
                " THEN excluded.phone_source"
                " ELSE phone_source END,"
                " phone_hmac=CASE WHEN phone_hmac=''"
                " THEN excluded.phone_hmac ELSE phone_hmac END,"
                " last_seen_at=MAX(last_seen_at, "
                 "excluded.last_seen_at)",
                (platform, user_id, canonical, username, phone_h,
                 phone_source, now, now))
            if phone_h:
                # Tag the salt era of every row this write
                # carries the phone on (completion proof).
                _fp = _salt_fp(self._target_salt()) \
                    if phone_h == self._hmac_digits(
                        self._target_salt(), _digits) \
                    else ""
                if _fp:
                    for _t in ("identities",
                               "identity_surfaces"):
                        self._db.execute(
                            f"UPDATE {_t} SET"
                            " phone_salt_fp=? WHERE"
                            " canonical_id=? AND"
                            " phone_hmac=?",
                            (_fp, canonical, phone_h))
            # A disposed orphan that regains a surface is a
            # live person again; the disposition record must
            # not keep labelling it a ghost.
            self._db.execute(
                "DELETE FROM identity_dispositions WHERE"
                " canonical_id=? AND disposition="
                "'orphaned_retained'", (canonical,))
        return canonical

    # -- canonical join (read door for alias consumers) ----------

    def _follow_merged(self, canonical: str) -> str:
        seen: set[str] = set()
        while canonical and canonical not in seen:
            seen.add(canonical)
            row = self._db.execute(
                "SELECT merged_into FROM identities"
                " WHERE canonical_id=?", (canonical,)).fetchone()
            if row is None:
                return ""
            if not row["merged_into"]:
                return canonical
            canonical = str(row["merged_into"])
        return ""  # cycle: no live person at the end

    def _phone_owner(self, phone_h: str) -> tuple[str, int, bool]:
        """(live canonical owning this phone HMAC, trust tier).

        Tier 2 = ``whatsapp_jid`` (platform-authenticated),
        tier 1 = contact-share / operator-asserted / legacy
        explicit, tier 0 = member-typed claim or legacy-
        unlabelled (weak evidence only).  Labelled tiers
        dedupe a new WhatsApp surface; tier 0 never absorbs
        or solely resolves a person.  Highest tier wins.
        Caller holds the lock.
        """
        if not phone_h:
            return "", 0, False
        rows = self._db.execute(
            "SELECT canonical_id, phone_source"
            " FROM identity_surfaces WHERE phone_hmac=?"
            " UNION ALL SELECT canonical_id, phone_source"
            " FROM identities WHERE phone_hmac=?"
            " AND merged_into=''", (phone_h, phone_h)).fetchall()
        owners: dict[int, set[str]] = {}
        for row in rows:
            live = self._follow_merged(str(row["canonical_id"]))
            if not live:
                continue
            tier = _phone_tier(row["phone_source"])
            owners.setdefault(tier, set()).add(live)
        if not owners:
            return "", 0, False
        tier = max(owners)
        if len(owners[tier]) > 1:
            # Duplicate top-tier owners: ambiguous, never
            # silently smallest-id.  Explicit merge resolves.
            return "", tier, True
        return next(iter(owners[tier])), tier, False

    def _phone_owner_candidates(
            self, cands: list) -> tuple[str, int, bool]:
        """_phone_owner across every salt-era representation
        of one number; same tier/ambiguity law."""
        owners: dict[int, set[str]] = {}
        for cand in dict.fromkeys(c for c in cands if c):
            owner, tier, ambiguous = self._phone_owner(cand)
            if ambiguous:
                owners.setdefault(tier, set()).update(
                    {"", "ambiguous"})
            elif owner:
                owners.setdefault(tier, set()).add(owner)
        if not owners:
            return "", 0, False
        tier = max(owners)
        live = {o for o in owners[tier] if o}
        if len(owners[tier]) > 1 or not live:
            return "", tier, True
        return next(iter(live)), tier, False

    def canonical_for(self, platform: str, user_id: str, *,
                      phone: Any = "") -> str:
        """Canonical id for a surface identity, READ-ONLY: never
        creates an identity, never links by name.  Strong keys
        only — (platform, user_id), then phone HMAC (WhatsApp
        phone JIDs carry it; LIDs never hash as phones).
        ``""`` when unknown.  This is the join door gang/guild/
        devon_agent alias resolution reads: one person, one
        canonical id, across platforms."""
        platform = _canon_platform(platform)
        user_id = _canon_surface_id(
            platform, str(user_id or "").strip())
        _digits = strong_phone_digits(phone, lookup=True)
        if not _digits and platform == "whatsapp" \
                and user_id.endswith("@s.whatsapp.net"):
            _digits = strong_phone_digits(
                user_id, platform_jid=True)
        # Dual-salt lookup: migrated and unmigrated reps of
        # the same number both resolve during rotation.
        _cands = [self._hmac_digits(salt, _digits)
                  for salt in self._candidate_salts()
                  if _digits]
        with self._lock:
            canonical = ""
            if user_id:
                row = self._db.execute(
                    "SELECT canonical_id FROM identity_surfaces"
                    " WHERE platform=? AND surface_user_id=?",
                    (platform, user_id)).fetchone()
                if row is not None:
                    canonical = str(row["canonical_id"])
            if not canonical and _cands:
                # Phone-only resolution requires a labelled
                # (trusted) claim.  A legacy-unlabelled HMAC
                # alone never resolves a person — it may be a
                # pre-provenance caller-supplied pre-claim.
                owner, tier, ambiguous = \
                    self._phone_owner_candidates(_cands)
                if tier >= 1 and not ambiguous:
                    canonical = owner
            return self._follow_merged(canonical)

    def identity_join(self, platform: str, user_id: str, *,
                      phone: Any = "") -> dict[str, Any]:
        """The canonical join for one surface identity: canonical
        id + every bound surface + every group membership, read
        in one place.  Integrator/operator surface — bound
        surface ids are identity data, never render them to
        other members.  Phone is never returned (HMAC only,
        and not even that).  Unknown -> ``found: False``,
        nothing created."""
        canonical = self.canonical_for(platform, user_id,
                                       phone=phone)
        if not canonical:
            return {"ok": True, "found": False,
                    "canonical_id": "", "surfaces": [],
                    "memberships": [],
                    "phone": {"present": False,
                              "provenance": "none"}}
        with self._lock:
            ident = self._db.execute(
                "SELECT display_name, username, aliases_json,"
                " is_bot, account_deleted, phone_hmac,"
                " phone_source FROM identities"
                " WHERE canonical_id=?", (canonical,)).fetchone()
            surfaces = [{
                "platform": str(r["platform"]),
                "user_id": mask_surface_id(r["platform"],
                                       r["surface_user_id"]),
                "username": str(r["username"] or ""),
                "phone_provenance": phone_provenance_label(
                    r["phone_source"],
                    present=bool(r["phone_hmac"])),
            } for r in self._db.execute(
                "SELECT platform, surface_user_id, username,"
                " phone_hmac, phone_source"
                " FROM identity_surfaces WHERE canonical_id=?"
                " ORDER BY platform, surface_user_id",
                (canonical,)).fetchall()]
            memberships = [{
                "group_key": str(r["group_key"]),
                "status": str(r["status"]),
                "role": str(r["role"]),
            } for r in self._db.execute(
                "SELECT group_key, status, role FROM memberships"
                " WHERE canonical_id=? ORDER BY group_key",
                (canonical,)).fetchall()]
        return {
            "ok": True, "found": True,
            "canonical_id": canonical,
            "display_name": str(ident["display_name"] or "")
            if ident else "",
            "aliases": json.loads(ident["aliases_json"] or "[]")
            if ident else [],
            # Provenance only: presence + where the number came
            # from.  Digits and the HMAC never leave the store.
            "phone": {
                "present": bool(ident and ident["phone_hmac"]),
                "provenance": phone_provenance_label(
                    ident["phone_source"] if ident else "",
                    present=bool(ident and ident["phone_hmac"])),
            },
            "surfaces": surfaces,
            "memberships": memberships,
        }

    def _surface_canonical(self, platform: str,
                           user_id: str) -> str:
        """Canonical for an actually-registered surface row
        only — phone derivation never satisfies proof/join
        doors (knowing a number is not owning a surface)."""
        with self._lock:
            row = self._db.execute(
                "SELECT canonical_id FROM identity_surfaces"
                " WHERE platform=? AND surface_user_id=?",
                (_canon_platform(platform),
                 _canon_surface_id(
                     platform,
                     str(user_id or "").strip()))).fetchone()
            if row is None:
                return ""
            if self._surface_conflicted(
                    _canon_platform(platform),
                    _canon_surface_id(platform, str(user_id))):
                return ""
            return self._follow_merged(str(row["canonical_id"]))

    def _surface_conflicted(self, plat: str,
                            sid: str) -> bool:
        """Unresolved spelling conflict touching this
        canonical surface (either spelling) quarantines
        proof/join doors fail-closed."""
        for r in self._db.execute(
                "SELECT platform, surface_user_id FROM"
                " surface_migration_conflicts"
                " WHERE resolved=''"):
            if (_canon_platform(r["platform"]),
                    _canon_surface_id(
                        r["platform"],
                        str(r["surface_user_id"]))) == (plat, sid):
                return True
        return False

    def proof_for(self, platform: str, user_id: str) -> str:
        """Registry proof string for a surface identity:
        ``registry:m_…`` naming its canonical id, or ``""``
        when unknown (never minted for a guess).  A proof
        string alone proves nothing — consumers verify it
        with :meth:`verify_canonical_proof`."""
        canonical = self._surface_canonical(platform, user_id)
        return f"registry:{canonical}" if canonical else ""

    def canonical_live(self, canonical: str) -> str:
        """Live canonical for a stamped ``m_`` id, or ``""``.

        Follows ``merged_into`` to the successor (same person,
        new canonical); unknown/malformed/cyclic -> ``""``.
        Read-only; creates nothing.  This is the re-check
        cross-stack stamps run while a registry is bound, so
        a stamp for a person merged away follows them instead
        of pointing at a dead id — and a forged stamp for a
        nonexistent id never counts."""
        text = str(canonical or "").strip()
        if not text.startswith("m_") or len(text) < 6:
            return ""
        with self._lock:
            row = self._db.execute(
                "SELECT canonical_id FROM identities"
                " WHERE canonical_id=?", (text,)).fetchone()
            if row is None:
                return ""
            return self._follow_merged(text)

    def verify_canonical_proof(self, proof: str,
                               surfaces) -> dict[str, Any]:
        """Verify a ``registry:m_…`` proof against surfaces.

        Every named surface must already resolve (read-only,
        strong keys) to exactly the canonical id the proof
        names, and that id must be live (not merged away).
        Forged/unknown/mismatched proofs refuse by name;
        nothing is created or linked here."""
        text = str(proof or "").strip()
        canonical = text[len("registry:"):] \
            if text.startswith("registry:") else text
        if not canonical.startswith("m_") or len(canonical) < 6:
            return {"ok": False, "reason": "proof_malformed"}
        with self._lock:
            row = self._db.execute(
                "SELECT merged_into FROM identities"
                " WHERE canonical_id=?", (canonical,)).fetchone()
        if row is None:
            return {"ok": False, "reason": "proof_unknown"}
        if row["merged_into"]:
            return {"ok": False, "reason": "proof_merged_away"}
        checked = []
        try:
            pairs = [(str(a), str(b)) for a, b in surfaces]
        except (TypeError, ValueError):
            return {"ok": False, "reason": "proof_malformed"}
        for platform, user_id in pairs:
            got = self._surface_canonical(platform, user_id)
            checked.append({"platform": _canon_platform(platform),
                            "found": bool(got),
                            "matches": got == canonical})
            if got != canonical:
                return {"ok": False,
                        "reason": "proof_surface_mismatch",
                        "surfaces": checked}
        if not checked:
            return {"ok": False, "reason": "proof_no_surfaces"}
        return {"ok": True, "canonical_id": canonical,
                "surfaces": checked,
                "basis": "registry strong-key surfaces"}

    def join_surfaces(self, keep_platform: str, keep_user_id: str,
                      drop_platform: str, drop_user_id: str, *,
                      reason: str = "") -> dict[str, Any]:
        """Explicitly join two surface identities into one
        canonical person (the confirmed path — claim code /
        operator attestation upstream, never fuzzy name match).
        Both sides must already be registered; unknown refuses
        by name and creates nothing.  Delegates the merge to
        :meth:`merge_identities` (surfaces + memberships move,
        dropped id keeps a merged_into pointer)."""
        keep = self._surface_canonical(
            keep_platform, keep_user_id)
        drop = self._surface_canonical(
            drop_platform, drop_user_id)
        if not keep or not drop:
            return {"ok": False,
                    "error": "unknown surface identity — "
                             "join refused, nothing created",
                    "keep_found": bool(keep),
                    "drop_found": bool(drop)}
        if keep == drop:
            return {"ok": True, "canonical_id": keep,
                    "merged": False, "already_joined": True}
        out = self.merge_identities(keep, drop, reason=reason)
        out["already_joined"] = False
        return out

    def bridge_whatsapp_surfaces(
            self, first_user_id: str, second_user_id: str, *,
            attestor: str, reason: str = "",
            dry_run: bool = False) -> dict[str, Any]:
        """Attested bare / phone-JID / LID bridge mapping.

        The registry twin of the IdentityStore door: one
        human as bare digits, phone JID, and opaque LID is
        three canonicals until an operator/adapter that
        observed the mapping (Baileys lid-mapping /
        senderPn) attests it by name.  Both surfaces must
        already be registered (nothing minted), group /
        broadcast / newsletter refuse, bare<->phone-JID
        requires equal digits, LID digits are never
        compared to a phone.  Kinds only in the result —
        digits never echoed."""
        attestor = str(attestor or "").strip()
        if attestor not in ("baileys-lid-mapping",
                            "adapter-pn", "operator",
                            "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        sides = []
        for raw in (first_user_id, second_user_id):
            sid = _canon_surface_id(
                "whatsapp", str(raw or ""))
            kind = _whatsapp_id_kind(sid)
            if kind not in ("phone_jid", "lid", "bare"):
                return {"ok": False,
                        "error": f"surface_kind_refused:{kind}"}
            local = sid.split("@", 1)[0]
            if kind == "bare" and not strong_phone_digits(
                    sid, platform_jid=True):
                return {"ok": False,
                        "error": "bare_id_not_strong_digits"}
            if kind == "phone_jid" and not (
                    local.isdigit() and strong_phone_digits(
                        sid, platform_jid=True)):
                return {"ok": False,
                        "error": "phone_jid_not_strong_digits"}
            if kind == "lid" and not local.isdigit():
                return {"ok": False,
                        "error": "lid_not_digit_id"}
            sides.append((sid, kind))
        (a_id, a_kind), (b_id, b_kind) = sides
        if a_id == b_id:
            return {"ok": False, "error": "same_surface"}
        if {a_kind, b_kind} not in (
                {"bare", "phone_jid"}, {"lid", "phone_jid"},
                {"lid", "bare"}):
            return {"ok": False,
                    "error": "kind_pair_refused"}
        if {a_kind, b_kind} == {"bare", "phone_jid"}:
            bare = a_id if a_kind == "bare" else b_id
            jid = b_id if a_kind == "bare" else a_id
            if bare != jid.split("@", 1)[0]:
                return {"ok": False,
                        "error": "bare_jid_digit_mismatch"}
        keep_id, drop_id = (a_id, b_id) \
            if a_kind == "phone_jid" else (b_id, a_id)
        _ca = self._surface_canonical("whatsapp", a_id)
        _cb = self._surface_canonical("whatsapp", b_id)
        if (_ca or _cb) and _ca != _cb:
            with self._lock:
                if (_ca and self._identity_opted_out(
                        "*", _ca)) or (
                        _cb and self._identity_opted_out(
                            "*", _cb)):
                    return {"ok": False,
                            "error": "bridge_opted_out"}
        if _ca and _cb and _ca != _cb:
            with self._lock:
                if self._identity_opted_out("*", _ca) or \
                        self._identity_opted_out("*", _cb):
                    return {"ok": False,
                            "error": "bridge_opted_out"}
                _phones = set()
                for _cid in (_ca, _cb):
                    for _r in self._db.execute(
                            "SELECT surface_user_id FROM "
                            "identity_surfaces WHERE "
                            "canonical_id=? AND "
                            "platform='whatsapp'",
                            (_cid,)):
                        _sid = str(_r["surface_user_id"])
                        if _whatsapp_id_kind(_sid) == \
                                "phone_jid":
                            _phones.add(
                                _sid.split("@", 1)[0])
                        elif _whatsapp_id_kind(_sid) == \
                                "bare":
                            # Bare digits are a CLAIMED
                            # phone for conflict purposes:
                            # lid<->bare(X) then lid<->JID(Y)
                            # must not merge X into Y.
                            _phones.add(_sid)
                if len(_phones) > 1:
                    return {"ok": False,
                            "error": "bridge_phone_conflict"}
        # Both surfaces must already be registered —
        # checked here (not only inside join) so dry_run
        # preflight for the lid-mapping coordinator sees
        # the same refusal apply would.
        if not _ca or not _cb:
            return {"ok": False,
                    "error": "unknown_surface",
                    "first_found": bool(_ca),
                    "second_found": bool(_cb)}
        if dry_run:
            if _ca != _cb:
                with self._lock:
                    for _plan in self._db.execute(
                            "SELECT candidates_json FROM"
                            " removal_plans WHERE"
                            " status='executing'"
                            ).fetchall():
                        _raw = _plan["candidates_json"] \
                            or "[]"
                        if _ca in _raw or _cb in _raw:
                            return {"ok": False,
                                    "error":
                                    "identity_in_executing_"
                                    "removal_plan"}
            return {"ok": True, "dry_run": True,
                    "merged": False,
                    "already_joined": _ca == _cb,
                    "would_merge": _ca != _cb,
                    "canonical_id": _ca if _ca == _cb
                    else "",
                    "kinds": [a_kind, b_kind],
                    "basis": "bridge_attested",
                    "attestor": attestor}
        audit = (f"whatsapp-bridge {a_kind}<->{b_kind} "
                 f"attested by {attestor}")
        if reason:
            audit += f": {str(reason)[:200]}"
        with self._lock:
            out = self.join_surfaces(
                "whatsapp", keep_id, "whatsapp", drop_id,
                reason=audit)
        if not out.get("ok"):
            return out
        return {"ok": True,
                "canonical_id": out.get("canonical_id", ""),
                "merged": bool(out.get("merged", True)),
                "already_joined": bool(
                    out.get("already_joined")),
                "kinds": [a_kind, b_kind],
                "basis": "bridge_attested",
                "attestor": attestor}

    def merge_identities(self, keep: str, drop: str, *,
                         reason: str = "") -> dict[str, Any]:
        """Explicitly merge two canonical identities (the human /
        integrator-confirmed path for name-only matches).  The
        dropped identity's surfaces and memberships move to the
        kept one; activity truth merges by max, first-seen by min.

        History and opt-outs carry too — they belong to the
        PERSON, not the dropped id.  Leaving them behind meant
        the kept identity lost its name history and, worse, an
        opt-out recorded against the dropped id stopped applying
        (history recording resumed for someone who opted out).
        Opt-outs union onto the kept id and history in an
        opted-out scope is purged, never resurrected by the carry.
        """
        with self._lock:
            now = self._now()
            self._db.execute("SAVEPOINT merge_identities")
            try:
                return self._merge_identities_locked(
                    keep, drop, reason=reason, now=now)
            except Exception:
                self._db.execute(
                    "ROLLBACK TO merge_identities")
                self._db.execute("RELEASE merge_identities")
                raise

    def _merge_identities_locked(self, keep: str, drop: str, *,
                                 reason: str,
                                 now: float) -> dict[str, Any]:
            for cid in (keep, drop):
                row = self._db.execute(
                    "SELECT merged_into FROM identities"
                    " WHERE canonical_id=?", (cid,)).fetchone()
                if row is None:
                    self._db.execute(
                        "RELEASE merge_identities")
                    return {"ok": False,
                            "error": f"unknown identity {cid}"}
                if row["merged_into"]:
                    self._db.execute(
                        "RELEASE merge_identities")
                    return {"ok": False,
                            "error": "identity_merged_away — merge"
                                     " the live canonical id"}
            if keep == drop:
                self._db.execute("RELEASE merge_identities")
                return {"ok": True, "canonical_id": keep,
                        "merged": False}
            # An executing removal plan holds an in-memory
            # candidate snapshot; merging under it breaks
            # exactly-once (skipped person / lost outcome).
            # Refuse by name; resume/finish the plan first.
            for plan in self._db.execute(
                    "SELECT candidates_json FROM removal_plans"
                    " WHERE status='executing'").fetchall():
                raw_cands = plan["candidates_json"] or "[]"
                try:
                    cands = json.loads(raw_cands)
                except (TypeError, ValueError):
                    cands = None
                # Fail closed on malformed executing candidates
                # naming either identity (dict/string/nested/
                # unparseable): the executor holds a snapshot,
                # so merging under it breaks exactly-once.
                # A malformed plan naming neither identity does
                # not block an unrelated merge.
                if (isinstance(cands, list) and (
                        keep in cands or drop in cands)) or (
                        not (isinstance(cands, list) and all(
                            isinstance(c, str) for c in cands))
                        and (keep in raw_cands
                             or drop in raw_cands)):
                    self._db.execute(
                        "RELEASE merge_identities")
                    return {"ok": False,
                            "error": "identity_in_executing_"
                                     "removal_plan — resume/"
                                     "finish the plan, then "
                                     "merge"}
            self._db.execute(
                "UPDATE identity_surfaces SET canonical_id=?"
                " WHERE canonical_id=?", (keep, drop))
            rows = self._db.execute(
                "SELECT * FROM memberships WHERE canonical_id=?",
                (drop,)).fetchall()
            for row in rows:
                self._db.execute(
                    "INSERT INTO memberships(group_key,"
                    " canonical_id, status, role, is_bot,"
                    " account_deleted, first_seen_at, joined_at,"
                    " joined_basis, last_group_activity_at,"
                    " last_group_activity_kind, activity_count,"
                    " account_last_seen_at,"
                    " account_last_seen_class,"
                    " account_last_seen_source, registered_via,"
                    " display_name, username, left_at, updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(group_key, canonical_id)"
                    " DO UPDATE SET"
                    " status=CASE WHEN excluded.status='present'"
                    " THEN 'present' ELSE memberships.status END,"
                    " role=CASE WHEN memberships.role='member'"
                    " THEN excluded.role ELSE memberships.role END,"
                    " display_name=CASE WHEN"
                    " memberships.display_name=''"
                    " THEN excluded.display_name"
                    " ELSE memberships.display_name END,"
                    " username=CASE WHEN memberships.username=''"
                    " THEN excluded.username"
                    " ELSE memberships.username END,"
                    " left_at=CASE WHEN excluded.status='present'"
                    " THEN NULL ELSE memberships.left_at END,"
                    " first_seen_at=MIN(COALESCE("
                    "memberships.first_seen_at, excluded.first_seen_at),"
                    " COALESCE(excluded.first_seen_at,"
                    " memberships.first_seen_at)),"
                    " joined_at=COALESCE(memberships.joined_at,"
                    " excluded.joined_at),"
                    " last_group_activity_at=CASE WHEN"
                    " memberships.last_group_activity_at IS NULL"
                    " THEN excluded.last_group_activity_at WHEN"
                    " excluded.last_group_activity_at IS NULL THEN"
                    " memberships.last_group_activity_at ELSE"
                    " MAX(memberships.last_group_activity_at,"
                    " excluded.last_group_activity_at) END,"
                    " activity_count=memberships.activity_count"
                    "+excluded.activity_count,"
                    " account_last_seen_at=CASE WHEN"
                    " memberships.account_last_seen_at IS NULL"
                    " THEN excluded.account_last_seen_at WHEN"
                    " excluded.account_last_seen_at IS NULL THEN"
                    " memberships.account_last_seen_at ELSE"
                    " MAX(memberships.account_last_seen_at,"
                    " excluded.account_last_seen_at) END,"
                    " updated_at=excluded.updated_at",
                    (row["group_key"], keep, row["status"],
                     row["role"], row["is_bot"],
                     row["account_deleted"], row["first_seen_at"],
                     row["joined_at"], row["joined_basis"],
                     row["last_group_activity_at"],
                     row["last_group_activity_kind"],
                     row["activity_count"],
                     row["account_last_seen_at"],
                     row["account_last_seen_class"],
                     row["account_last_seen_source"],
                     row["registered_via"], row["display_name"],
                     row["username"], row["left_at"], now))
            self._db.execute(
                "DELETE FROM memberships WHERE canonical_id=?",
                (drop,))
            # Opt-outs union onto keep (earliest wins), then
            # history carries and opted scopes purge.  A global
            # '*' opt-out on either side purges all carried
            # history; a group opt-out purges that group only.
            optouts = self._db.execute(
                "SELECT group_key, scope, at, canonical_id"
                " FROM identity_optouts"
                " WHERE canonical_id IN (?,?)",
                (keep, drop)).fetchall()
            optouts_from_drop = sum(
                1 for o in optouts
                if o["canonical_id"] == drop)
            for opt in optouts:
                self._db.execute(
                    "INSERT INTO identity_optouts(group_key,"
                    " canonical_id, scope, at) VALUES(?,?,?,?)"
                    " ON CONFLICT(group_key, canonical_id, scope)"
                    " DO UPDATE SET at=MIN(at, excluded.at)",
                    (opt["group_key"], keep, opt["scope"],
                     opt["at"]))
            self._db.execute(
                "DELETE FROM identity_optouts"
                " WHERE canonical_id=?", (drop,))
            history_moved = self._db.execute(
                "UPDATE identity_history SET canonical_id=?"
                " WHERE canonical_id=?", (keep, drop)).rowcount
            purged = 0
            for opt in optouts:
                if opt["group_key"] == "*":
                    purged += self._db.execute(
                        "DELETE FROM identity_history"
                        " WHERE canonical_id=?",
                        (keep,)).rowcount
                else:
                    purged += self._db.execute(
                        "DELETE FROM identity_history"
                        " WHERE group_key=? AND canonical_id=?",
                        (opt["group_key"], keep)).rowcount
            # Checker opt-outs (injected policy, no registry row)
            # bind the person too: evaluate both sides' surfaces
            # per group holding history and purge those groups,
            # so unwiring the checker cannot resurrect history.
            if self.identity_optout_checker is not None:
                hist_groups = [r["group_key"] for r in
                               self._db.execute(
                                   "SELECT DISTINCT group_key"
                                   " FROM identity_history"
                                   " WHERE canonical_id=?",
                                   (keep,)).fetchall()]
                for grp in hist_groups:
                    if self._identity_opted_out(grp, keep):
                        purged += self._db.execute(
                            "DELETE FROM identity_history"
                            " WHERE group_key=? AND canonical_id=?",
                            (grp, keep)).rowcount
            # Exact-duplicate history rows from both surfaces
            # collapse to one observation.
            self._db.execute(
                "DELETE FROM identity_history WHERE canonical_id=?"
                " AND id NOT IN (SELECT MIN(id)"
                " FROM identity_history WHERE canonical_id=?"
                " GROUP BY group_key, field, old_value,"
                " new_value, source, observed_at)",
                (keep, keep))
            # Removal audit is the person's record too; same-plan
            # rows for both ids collapse to the kept one.
            # Outcome precedence: a real removal must never
            # vanish behind a skipped row for the same plan.
            _prec = {"removed": 4, "failed": 3, "unknown": 2,
                     "removing": 1, "skipped": 0}
            for arow in self._db.execute(
                    "SELECT * FROM removal_audit"
                    " WHERE canonical_id=?", (drop,)).fetchall():
                existing = self._db.execute(
                    "SELECT * FROM removal_audit"
                    " WHERE plan_id=? AND canonical_id=?",
                    (arow["plan_id"], keep)).fetchone()
                if existing is None:
                    self._db.execute(
                        "UPDATE removal_audit"
                        " SET canonical_id=?"
                        " WHERE plan_id=? AND canonical_id=?",
                        (keep, arow["plan_id"], drop))
                elif _prec.get(str(arow["outcome"]), 0) > \
                        _prec.get(str(existing["outcome"]), 0):
                    self._db.execute(
                        "UPDATE removal_audit SET outcome=?,"
                        " reason=?, actor=?, at=?"
                        " WHERE plan_id=? AND canonical_id=?",
                        (arow["outcome"], arow["reason"],
                         arow["actor"], arow["at"],
                         arow["plan_id"], keep))
                    self._db.execute(
                        "DELETE FROM removal_audit"
                        " WHERE plan_id=? AND canonical_id=?",
                        (arow["plan_id"], drop))
                else:
                    self._db.execute(
                        "DELETE FROM removal_audit"
                        " WHERE plan_id=? AND canonical_id=?",
                        (arow["plan_id"], drop))
            # Removal plans name candidates by canonical id:
            # rewrite drop -> keep (dedupe, order preserved)
            # in PENDING plans only, so a confirmed plan
            # still targets the same person.  Executed/
            # cancelled/expired candidate lists are history
            # and stay byte-identical (replay accounting
            # follows merged ids).  Executing plans refused
            # the merge above.  Malformed candidates_json
            # (incl. non-string elements) is left untouched
            # and counted — it must not block a merge, and
            # the execute path refuses it by name.
            plans_rewritten = plans_malformed = 0
            for plan in self._db.execute(
                    "SELECT plan_id, candidates_json"
                    " FROM removal_plans"
                    " WHERE status='pending'").fetchall():
                try:
                    cands = json.loads(
                        plan["candidates_json"] or "[]")
                except (TypeError, ValueError):
                    plans_malformed += 1
                    continue
                if not isinstance(cands, list) or not all(
                        isinstance(c, str) for c in cands):
                    plans_malformed += 1
                    continue
                if drop not in cands:
                    continue
                rewritten: list[Any] = []
                for cand in cands:
                    cand = keep if cand == drop else cand
                    if cand not in rewritten:
                        rewritten.append(cand)
                self._db.execute(
                    "UPDATE removal_plans"
                    " SET candidates_json=? WHERE plan_id=?",
                    (json.dumps(rewritten), plan["plan_id"]))
                plans_rewritten += 1
            keep_row = self._db.execute(
                "SELECT * FROM identities WHERE canonical_id=?",
                (keep,)).fetchone()
            drop_row = self._db.execute(
                "SELECT * FROM identities WHERE canonical_id=?",
                (drop,)).fetchone()
            aliases = json.loads(keep_row["aliases_json"] or "[]")
            for alias in json.loads(drop_row["aliases_json"]
                                    or "[]") + \
                    [drop_row["display_name"]]:
                if alias and alias not in aliases:
                    aliases.append(alias)
            # Identity fields fill from drop only where keep has
            # nothing; phone provenance travels with its HMAC.
            # Phone trust order: whatsapp_jid > explicit >
            # legacy-unlabelled.  A labelled claim beats a
            # legacy one even across different HMACs (the
            # legacy number may be a pre-claim); same-HMAC
            # provenance upgrades to the stronger label.
            _rank = {s: _phone_tier(s)
                     for s in PHONE_SOURCES}
            keep_rank = _rank.get(
                str(keep_row["phone_source"] or ""), 0) \
                if keep_row["phone_hmac"] else -1
            drop_rank = _rank.get(
                str(drop_row["phone_source"] or ""), 0) \
                if drop_row["phone_hmac"] else -1
            phone_fp = ""
            if drop_rank > keep_rank:
                phone_h = drop_row["phone_hmac"]
                phone_source = drop_row["phone_source"]
                phone_fp = drop_row["phone_salt_fp"]
            elif keep_row["phone_hmac"]:
                phone_h = keep_row["phone_hmac"]
                phone_source = keep_row["phone_source"]
                phone_fp = keep_row["phone_salt_fp"]
                if phone_h == drop_row["phone_hmac"] \
                        and drop_rank > keep_rank:
                    phone_source = drop_row["phone_source"]
            else:
                phone_h = drop_row["phone_hmac"]
                phone_source = drop_row["phone_source"]
                phone_fp = drop_row["phone_salt_fp"]
            first_seen = min(
                [t for t in (keep_row["first_seen_at"],
                             drop_row["first_seen_at"])
                 if t is not None], default=None)
            self._db.execute(
                "UPDATE identities SET aliases_json=?,"
                " display_name=CASE WHEN display_name='' THEN ?"
                " ELSE display_name END,"
                " username=CASE WHEN username='' THEN ?"
                " ELSE username END,"
                " is_bot=MAX(is_bot, ?),"
                " account_deleted=MAX(account_deleted, ?),"
                " phone_hmac=?, phone_source=?,"
                " phone_salt_fp=?,"
                " first_seen_at=?, updated_at=?"
                " WHERE canonical_id=?",
                (json.dumps(aliases), drop_row["display_name"],
                 drop_row["username"], drop_row["is_bot"],
                 drop_row["account_deleted"], phone_h,
                 phone_source, phone_fp, first_seen, now,
                 keep))
            self._db.execute(
                "UPDATE identities SET merged_into=?, updated_at=?"
                " WHERE canonical_id=?", (keep, now, drop))
            self._db.execute(
                "DELETE FROM identity_dispositions WHERE"
                " canonical_id IN (?,?)", (drop, keep))
            self._db.execute("RELEASE merge_identities")
            self._db.commit()
            return {"ok": True, "canonical_id": keep,
                    "merged": True, "reason": reason,
                    "history_carried": int(history_moved or 0),
                    "history_purged_optout": int(purged or 0),
                    "optouts_carried": optouts_from_drop,
                    "removal_plans_rewritten": plans_rewritten,
                    "removal_plans_malformed": plans_malformed,
                    "phone_provenance": phone_provenance_label(
                        phone_source, present=bool(phone_h))}

    def merge_candidates(self, group_key: str) -> list[dict[str, Any]]:
        """Possible same-person pairs in a group by normalised
        name variant — reported, never auto-merged."""
        group_key = _canon_group_key(group_key)
        members = self.members(group_key, include_left=True)
        by_key: dict[str, list[dict[str, Any]]] = {}
        for member in members:
            for alias in [member["name"], *member["aliases"]]:
                key = normalize_name(alias)
                if key:
                    by_key.setdefault(key, []).append(member)
        out, seen = [], set()
        for key, group in by_key.items():
            ids = sorted({m["canonical_id"] for m in group})
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    if (a, b) not in seen:
                        seen.add((a, b))
                        out.append({"a": a, "b": b,
                                    "name_key": key,
                                    "basis": "normalised name "
                                             "variant only — "
                                             "confirm before "
                                             "merging"})
        return out

    # -- registration -------------------------------------------------

    def _upsert_membership(self, group_key: str, canonical: str,
                           fields: dict[str, Any], *, via: str,
                           now: float, present: bool = True,
                           activity_kind: str = "",
                           activity_at: float | None = None,
                           first_seen_at: float | None = None,
                           ) -> None:
        """Caller holds lock; no commit."""
        group_key = _canon_group_key(group_key)
        fields = dict(fields)
        fields["name"] = redact_phone_shaped(fields.get("name"))
        fields["username"] = redact_phone_shaped(
            fields.get("username"))
        self._ensure_group(group_key, now)
        row = self._db.execute(
            "SELECT * FROM memberships WHERE group_key=?"
            " AND canonical_id=?", (group_key, canonical)).fetchone()
        # Identity history (identity-ledger-class, tenant-scoped): every
        # observed display-name / username change in THIS group is
        # timestamped.  The old code overwrote username and kept
        # only undated name aliases, so "who was @alice_old?" was
        # unanswerable.  Phone is never recorded here.
        opted_out = self._identity_opted_out(group_key, canonical)
        clear_username = False
        for field_name, column in (("name", "display_name"),
                                   ("username", "username")):
            new_value = str(fields.get(field_name) or "").strip()
            if field_name == "username":
                new_value = new_value.lstrip("@")
            old_value = str(row[column] or "") if row else ""
            # Username REMOVAL is a change too (wave 56): an
            # enumeration/probe that now shows no username
            # clears the stale one instead of keeping it
            # forever.  Activity rows without a username prove
            # nothing, so only roster-shaped vias clear it.
            removal = (field_name == "username" and not new_value
                       and bool(old_value)
                       and via in ("reconcile", "probe"))
            if removal:
                clear_username = True
            if opted_out:
                continue
            if (new_value or removal) and new_value != old_value:
                self._db.execute(
                    "INSERT INTO identity_history(group_key,"
                    " canonical_id, field, old_value, new_value,"
                    " source, observed_at) VALUES(?,?,?,?,?,?,?)",
                    (group_key, canonical, field_name, old_value,
                     new_value, via, now))
        joined = fields.get("joined_at")
        joined_basis = "platform" if joined else ""
        if via == "join" and not joined:
            joined, joined_basis = now, "join event"
        first_seen = first_seen_at or fields.get("first_seen_at") \
            or now
        last_act = activity_at or fields.get("last_activity_at")
        act_kind = activity_kind or (
            "message" if fields.get("last_activity_at") else "")
        was_online = fields.get("was_online")
        status_kind = fields.get("status_kind") or ""
        if row is None:
            self._db.execute(
                "INSERT INTO memberships(group_key, canonical_id,"
                " status, role, is_bot, account_deleted,"
                " first_seen_at, joined_at, joined_basis,"
                " last_group_activity_at, last_group_activity_kind,"
                " activity_count, account_last_seen_at,"
                " account_last_seen_class,"
                " account_last_seen_source, registered_via,"
                " display_name, username, left_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (group_key, canonical,
                 _PRESENT if present else "left",
                 fields.get("role") or "member",
                 int(bool(fields.get("is_bot"))),
                 int(bool(fields.get("deleted"))),
                 first_seen, joined, joined_basis,
                 last_act, act_kind, 1 if last_act else 0,
                 was_online, status_kind,
                 "platform" if (was_online or status_kind) else "",
                 via, fields.get("name") or "",
                 fields.get("username") or "",
                 None if present else now, now))
            return
        new_status = _PRESENT if present else row["status"]
        left_at = None if present else row["left_at"]
        keep_act = row["last_group_activity_at"]
        keep_kind = row["last_group_activity_kind"]
        count = int(row["activity_count"] or 0)
        if last_act and (not keep_act or last_act >= keep_act):
            keep_act, keep_kind = last_act, act_kind or keep_kind
            count += 1
        keep_online = row["account_last_seen_at"]
        if was_online and (not keep_online
                           or was_online > keep_online):
            keep_online = was_online
        self._db.execute(
            "UPDATE memberships SET status=?,"
            " role=CASE WHEN ?<>'member' THEN ? ELSE role END,"
            " is_bot=MAX(is_bot, ?),"
            " account_deleted=MAX(account_deleted, ?),"
            " first_seen_at=MIN(COALESCE(first_seen_at, ?), ?),"
            " joined_at=COALESCE(joined_at, ?),"
            " joined_basis=CASE WHEN joined_basis=''"
            " THEN ? ELSE joined_basis END,"
            " last_group_activity_at=?,"
            " last_group_activity_kind=?, activity_count=?,"
            " account_last_seen_at=?,"
            " account_last_seen_class=CASE WHEN ?<>'' THEN ?"
            " ELSE account_last_seen_class END,"
            " account_last_seen_source=CASE WHEN ?<>''"
            " THEN 'platform' ELSE account_last_seen_source END,"
            " display_name=CASE WHEN ?<>'' THEN ?"
            " ELSE display_name END,"
            " username=CASE WHEN ? THEN '' WHEN ?<>'' THEN ?"
            " ELSE username END,"
            " left_at=?, updated_at=?"
            " WHERE group_key=? AND canonical_id=?",
            (new_status, fields.get("role") or "member",
             fields.get("role") or "member",
             int(bool(fields.get("is_bot"))),
             int(bool(fields.get("deleted"))),
             first_seen, first_seen, joined, joined_basis,
             keep_act, keep_kind, count, keep_online,
             status_kind, status_kind,
             "x" if (was_online or status_kind) else "",
             fields.get("name") or "", fields.get("name") or "",
             int(clear_username),
             fields.get("username") or "",
             fields.get("username") or "",
             left_at, now, group_key, canonical))

    def _identity_opted_out(self, group_key: str,
                            canonical: str) -> bool:
        """Caller holds lock.  Registry-local opt-out rows plus
        the injected policy checker (per surface id)."""
        group_key = _canon_group_key(group_key)
        row = self._db.execute(
            "SELECT 1 FROM identity_optouts WHERE canonical_id=?"
            " AND group_key IN (?, '*') LIMIT 1",
            (canonical, group_key)).fetchone()
        if row is not None:
            return True
        checker = self.identity_optout_checker
        if checker is None:
            return False
        surfaces = self._db.execute(
            "SELECT surface_user_id FROM identity_surfaces"
            " WHERE canonical_id=?", (canonical,)).fetchall()
        for surface in surfaces:
            try:
                if checker(group_key,
                           str(surface["surface_user_id"])):
                    return True
            except Exception:  # noqa: BLE001 - privacy fails closed
                return True
        return False

    def set_identity_optout(self, group_key: str, *,
                            platform: str = "",
                            user_id: str = "",
                            canonical_id: str = "",
                            opted_out: bool = True,
                            scope: str = "all",
                            at: float | None = None
                            ) -> dict[str, Any]:
        """Record (or lift) a user's identity-history opt-out
        for one group (``group_key="*"`` = global).  Opting
        out purges history already recorded for that scope —
        the opt-out is not only prospective (wave 56, R56-4c).
        Works before the member registers: the surface identity
        is resolved so the later registration lands opted out.
        """
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        if scope != "all":
            return {"ok": False,
                    "error": "optout_scope_unsupported — only"
                             " scope='all' is implemented"}
        with self._lock:
            canonical = str(canonical_id or "")
            if canonical:
                # An opt-out named against a merged-away id must
                # bind the live person, not the dead pointer.
                canonical = self._follow_merged(canonical) \
                    or canonical
            if not canonical and platform and user_id:
                canonical = self._resolve_identity(
                    platform=platform, user_id=user_id, at=now)
            if not canonical:
                return {"ok": False,
                        "error": "no member identity given"}
            if self._db.execute(
                    "SELECT 1 FROM identities"
                    " WHERE canonical_id=?",
                    (canonical,)).fetchone() is None:
                return {"ok": False,
                        "error": "unknown identity — opt-out"
                                 " refused, nothing written"}
            if opted_out:
                self._db.execute(
                    "INSERT INTO identity_optouts (group_key,"
                    " canonical_id, scope, at) VALUES (?,?,?,?)"
                    " ON CONFLICT(group_key, canonical_id, scope)"
                    " DO UPDATE SET at=excluded.at",
                    (group_key, canonical, scope, now))
                if group_key == "*":
                    self._db.execute(
                        "DELETE FROM identity_history"
                        " WHERE canonical_id=?", (canonical,))
                else:
                    self._db.execute(
                        "DELETE FROM identity_history"
                        " WHERE group_key=? AND canonical_id=?",
                        (group_key, canonical))
            else:
                self._db.execute(
                    "DELETE FROM identity_optouts WHERE"
                    " group_key=? AND canonical_id=? AND scope=?",
                    (group_key, canonical, scope))
            self._db.commit()
        return {"ok": True, "group_key": group_key,
                "canonical_id": canonical, "scope": scope,
                "opted_out": bool(opted_out)}

    def group_first_seen(self, group_key: str) -> float | None:
        """When this tenant first entered the registry (the
        fairness clock for never-reconciled groups)."""
        group_key = _canon_group_key(group_key)
        with self._lock:
            row = self._db.execute(
                "SELECT created_at FROM groups WHERE group_key=?",
                (group_key,)).fetchone()
        return float(row["created_at"]) if row else None

    def observe_surface(self, platform: str, user_id: str, *,
                        name: str = "", username: str = "",
                        is_bot: bool = False,
                        phone_dedupe: bool = True,
                        group_key: str = "",
                        at: float | None = None
                        ) -> dict[str, Any]:
        """Identity-only surface sighting (gateway feeding door).

        Registers/refreshes the identity + surface row a
        platform-authenticated sender arrived on, WITHOUT
        writing a group membership: a DM speaker is not a
        group member, and a group speaker's membership truth
        stays with observe_activity / roster reconcile.  This
        is what un-empties a bound registry — cross-stack
        stamps require a registered surface row, and until
        the gateway fed sightings here every stamp degraded
        to operator-attested.

        No ``phone=`` parameter by design: a caller-supplied
        number is an explicit claim and must never ride the
        gateway path.  A WhatsApp phone JID derives its
        HMAC inside _resolve_identity with whatsapp_jid
        provenance; bare digits / LIDs never hash as phones.

        Opt-out fails closed: a global (``*``) or group-scope
        identity opt-out — registry row or injected checker,
        checked BEFORE minting so an opted-out stranger is
        never created — skips the feed entirely (no profile
        refresh, no alias growth, no last-seen touch)."""
        group_key = _canon_group_key(group_key)
        plat = _canon_platform(platform)
        uid = _canon_surface_id(
            plat, str(user_id or "").strip())
        if not plat or plat == "unknown" or not uid:
            return {"ok": False, "fed": False,
                    "error": "surface_identity_required",
                    "canonical_id": ""}
        if len(plat) > 64 or len(uid) > 256 or any(
                ord(c) < 32 or ord(c) == 127
                for c in plat + uid):
            return {"ok": False, "fed": False,
                    "error": "surface_identity_malformed",
                    "canonical_id": ""}
        if plat == "whatsapp" and _whatsapp_id_kind(uid) \
                in ("group", "other"):
            return {"ok": False, "fed": False,
                    "error": "surface_kind_refused",
                    "canonical_id": ""}
        scope = str(group_key or "").strip() or "*"
        with self._lock:
            checker = self.identity_optout_checker
            if checker is not None:
                try:
                    if checker(scope, uid):
                        return {"ok": True, "fed": False,
                                "opted_out": True,
                                "canonical_id":
                                    self._surface_canonical(
                                        plat, uid)}
                except Exception:  # noqa: BLE001
                    # Privacy fails closed: a broken checker
                    # never mints an identity.
                    return {"ok": True, "fed": False,
                            "opted_out": True,
                            "optout_checker_failed": True,
                            "canonical_id": ""}
            existing = self._surface_canonical(plat, uid)
            if existing and self._identity_opted_out(
                    scope, existing):
                return {"ok": True, "fed": False,
                        "opted_out": True,
                        "canonical_id": existing}
            try:
                canonical = self._resolve_identity(
                    platform=plat, user_id=uid,
                    name=str(name or "")[:200],
                    username=str(username or "")[:200],
                    phone_dedupe=phone_dedupe,
                    is_bot=bool(is_bot), at=at)
                self._db.commit()
            except Exception:
                # One transaction: a failed feed never leaves
                # poisoned state for the next sighting.
                self._db.rollback()
                raise
        return {"ok": True, "fed": True,
                "canonical_id": canonical,
                "platform": plat,
                "user_id": mask_surface_id(plat, uid),
                "membership_written": False}

    def attest_contact_share(
            self, platform: str, user_id: str, phone: Any,
            *, at: float | None = None) -> dict[str, Any]:
        """Tier-1 contact-share attestation for ONE surface.

        Adapter-internal door: the gateway calls this only
        after proving the shared contact IS the sender
        (shared phone == sender phone-JID/alt digits, or
        shared user_id == sender_id) — a third-party contact
        card never reaches here.  Provenance is fixed to
        explicit_contact_share; the caller cannot name a
        label.  Opt-out fails closed before minting, a
        tier>=1 phone bound to another canonical refuses
        (nothing duplicated), and success is verified from
        the stored row, not assumed.  Digits never echo."""
        plat = _canon_platform(platform)
        uid = _canon_surface_id(
            plat, str(user_id or "").strip())
        digits = strong_phone_digits(
            "+" + "".join(
                c for c in str(phone or "") if c.isdigit()))
        if plat not in ("telegram", "whatsapp",
                        "discord") or not uid or len(uid) > 256 \
                or any(ord(c) < 32 or ord(c) == 127
                       for c in plat + uid) or uid in (
                        "1087968824", "136817688",
                        "777000"):
            return {"ok": False,
                    "error": "surface_identity_required"}
        if not digits:
            return {"ok": False,
                    "error": "contact_phone_not_strong"}
        if plat == "whatsapp" and _whatsapp_id_kind(uid) \
                in ("group", "other"):
            return {"ok": False,
                    "error": "surface_kind_refused"}
        with self._lock:
            checker = self.identity_optout_checker
            if checker is not None:
                try:
                    if checker("*", uid):
                        return {"ok": False,
                                "error": "opted_out",
                                "opted_out": True}
                except Exception:  # noqa: BLE001
                    return {"ok": False,
                            "error": "opted_out",
                            "opted_out": True,
                            "optout_checker_failed": True}
            existing = self._surface_canonical(plat, uid)
            if existing and self._identity_opted_out(
                    "*", existing):
                return {"ok": False, "error": "opted_out",
                        "opted_out": True}
            if getattr(self, "_rotation_blocked", ""):
                return {"ok": False,
                        "error": self._rotation_blocked}
            # Contact-share is a tier-1 re-attestation:
            # rekey first so owner/conflict checks judge the
            # target representation.  Commit the
            # representation-only rekey immediately so a
            # later refusal/exception cannot leave it dangling
            # in an open transaction for an unrelated door.
            phone_h = self._rekey_phone(digits)
            self._db.commit()
            owner, owner_tier, ambiguous = \
                self._phone_owner(phone_h)
            if ambiguous and not existing:
                return {"ok": False,
                        "error": "contact_phone_ambiguous"}
            if owner and existing and owner != existing \
                    and owner_tier >= 1:
                # Gateway feeding mints the sender surface
                # before this door, so an existing surface
                # with NO tier>=1 phone of its own is the
                # same-human-second-platform shape: join.
                # An existing DIFFERENT tier>=1 phone is a
                # real conflict: refuse, never duplicate.
                _own_phones = {
                    str(r["phone_hmac"]) for r in
                    self._db.execute(
                        "SELECT phone_hmac, phone_source"
                        " FROM identity_surfaces WHERE"
                        " canonical_id=? AND"
                        " phone_hmac<>''", (existing,))
                    if _phone_tier(
                        str(r["phone_source"])) >= 1}
                _own_phones |= {
                    str(r["phone_hmac"]) for r in
                    self._db.execute(
                        "SELECT phone_hmac, phone_source"
                        " FROM identities WHERE"
                        " canonical_id=? AND"
                        " phone_hmac<>''", (existing,))
                    if _phone_tier(
                        str(r["phone_source"])) >= 1}
                if _own_phones - {phone_h}:
                    return {"ok": False,
                            "error":
                            "contact_phone_conflict"}
            try:
                canonical = self._resolve_identity(
                    platform=plat, user_id=uid,
                    phone="+" + digits,
                    phone_provenance=
                    "explicit_contact_share",
                    phone_dedupe=False, at=at)
                if owner and owner_tier >= 1 and \
                        canonical != owner:
                    # Unregistered surface, phone already
                    # tier-1 bound: same human on a second
                    # platform (ownership proven at the
                    # gateway door).  Join onto the owner
                    # canonical instead of duplicating.
                    self._db.commit()
                    merged = self.merge_identities(
                        owner, canonical,
                        reason="contact-share "
                               "sender-owned join")
                    if not merged.get("ok"):
                        return {"ok": False,
                                "error":
                                "contact_phone_conflict"}
                    canonical = owner
                    with self._lock:
                        self._db.execute(
                            "UPDATE identity_surfaces SET"
                            " phone_hmac=?,"
                            " phone_source="
                            "'explicit_contact_share',"
                            " phone_salt_fp=?"
                            " WHERE platform=? AND"
                            " surface_user_id=?",
                            (phone_h,
                             _salt_fp(self._target_salt()),
                             plat, uid))
                        self._db.commit()
                else:
                    self._db.commit()
            except Exception:
                self._db.rollback()
                raise
            row = self._db.execute(
                "SELECT phone_source FROM identity_surfaces"
                " WHERE platform=? AND surface_user_id=?"
                " AND phone_hmac=?",
                (plat, uid, phone_h)).fetchone()
            stored = str(row["phone_source"]) if row else ""
            if stored not in ("explicit_contact_share",
                              "whatsapp_jid"):
                return {"ok": False,
                        "error": "contact_share_not_stored",
                        "canonical_id": canonical}
        return {"ok": True, "canonical_id": canonical,
                "phone_source": stored,
                "basis": "contact_share_sender_owned"}

    def register_member(self, group_key: str, *, platform: str,
                        user_id: str, name: str = "",
                        username: str = "", phone: Any = "",
                        phone_provenance: str = "",
                        role: str = "member", is_bot: bool = False,
                        deleted: bool = False, via: str = "manual",
                        joined_at: float | None = None,
                        first_seen_at: float | None = None,
                        account_last_seen_at: float | None = None,
                        account_last_seen_class: str = "",
                        at: float | None = None) -> dict[str, Any]:
        """Register (or refresh) one member — the backfill /
        manual path.  Returns the member record."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        fields = {"name": name, "username": username,
                  "role": role if role in _ROLES else "member",
                  "is_bot": is_bot, "deleted": deleted,
                  "joined_at": _ts(joined_at),
                  "first_seen_at": _ts(first_seen_at),
                  "was_online": _ts(account_last_seen_at),
                  "status_kind": account_last_seen_class.lower()}
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone,
                phone_provenance=phone_provenance,
                is_bot=is_bot, deleted=deleted, at=now)
            self._upsert_membership(group_key, canonical, fields,
                                    via=via, now=now,
                                    first_seen_at=_ts(first_seen_at))
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_join(self, group_key: str, *, platform: str,
                     user_id: str, name: str = "", username: str = "",
                     phone: Any = "",
                     phone_provenance: str = "",
                     is_bot: bool = False,
                     at: float | None = None) -> dict[str, Any]:
        """A join / service event: registers the member immediately
        (before they ever text) and counts the join itself as
        group activity."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone,
                phone_provenance=phone_provenance,
                is_bot=is_bot, at=now)
            self._upsert_membership(
                group_key, canonical,
                {"name": name, "username": username,
                 "role": "member", "is_bot": is_bot,
                 "deleted": False, "joined_at": now,
                 "first_seen_at": now},
                via="join", now=now, activity_kind="join",
                activity_at=now)
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_leave(self, group_key: str, *, platform: str,
                      user_id: str, name: str = "",
                      username: str = "", phone: Any = "",
                      phone_provenance: str = "",
                      kicked: bool = False, banned: bool = False,
                      at: float | None = None) -> dict[str, Any]:
        """Leave / kicked / banned service event.  The record is
        kept (history, rejoin dedupe) with its status labelled."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        status = "banned" if banned else "kicked" if kicked \
            else "left"
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone,
                phone_provenance=phone_provenance, at=now)
            self._ensure_group(group_key, now)
            row = self._db.execute(
                "SELECT 1 FROM memberships WHERE group_key=?"
                " AND canonical_id=?",
                (group_key, canonical)).fetchone()
            if row is None:
                self._upsert_membership(
                    group_key, canonical,
                    {"name": name, "username": username,
                     "role": "member", "is_bot": False,
                     "deleted": False},
                    via="leave", now=now, present=False)
            self._db.execute(
                "UPDATE memberships SET status=?, left_at=?,"
                " updated_at=? WHERE group_key=? AND canonical_id=?",
                (status, now, now, group_key, canonical))
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_activity(self, group_key: str, *, platform: str,
                         user_id: str, kind: str = "message",
                         name: str = "", username: str = "",
                         phone: Any = "",
                         phone_provenance: str = "",
                         is_bot: bool = False,
                         at: float | None = None) -> dict[str, Any]:
        """Message / reaction / button activity: register-or-touch.
        This is the speaker path — necessary, never sufficient."""
        group_key = _canon_group_key(group_key)
        if kind not in ACTIVITY_KINDS:
            kind = "message"
        now = self._now(at)
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone,
                phone_provenance=phone_provenance,
                is_bot=is_bot, at=now)
            self._upsert_membership(
                group_key, canonical,
                {"name": name, "username": username,
                 "role": "member", "is_bot": is_bot,
                 "deleted": False},
                via="activity", now=now, activity_kind=kind,
                activity_at=now)
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_service_event(self, group_key: str, event: Mapping[str, Any],
                              *, platform: str = "",
                              at: float | None = None) -> list[dict[str, Any]]:
        """Generic service-event intake.  Accepts the shapes the
        surfaces emit: ``{type: join|left|kicked|banned|...,
        members: [row...]}``, Bot-API-ish
        ``new_chat_members`` / ``left_chat_member``, and
        ``chat_member`` status transitions.  Unknown types are
        ignored (returned empty), never guessed."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        plat = platform or str(event.get("platform") or "")
        etype = str(event.get("type") or event.get("kind")
                    or "").lower()
        out: list[dict[str, Any]] = []

        def _rows(key: str) -> list[Mapping[str, Any]]:
            value = event.get(key)
            if isinstance(value, Mapping):
                return [value]
            if isinstance(value, (list, tuple)):
                return [r for r in value if isinstance(r, Mapping)]
            return []

        join_rows = _rows("new_chat_members") or (
            _rows("members") if etype in (
                "join", "joined", "new_chat_members",
                "chat_member_joined") else [])
        left_rows = _rows("left_chat_member") or (
            _rows("members") if etype in (
                "left", "leave", "kicked", "banned",
                "left_chat_member") else [])
        for row in join_rows:
            f = _row_fields(row)
            if f["user_id"]:
                out.append(self.observe_join(
                    group_key, platform=plat, user_id=f["user_id"],
                    name=f["name"], username=f["username"],
                    phone=f["phone"],
                    phone_provenance=f["phone_provenance"],
                    is_bot=f["is_bot"], at=now))
        for row in left_rows:
            f = _row_fields(row)
            if f["user_id"]:
                out.append(self.observe_leave(
                    group_key, platform=plat, user_id=f["user_id"],
                    name=f["name"], username=f["username"],
                    phone=f["phone"],
                    phone_provenance=f["phone_provenance"],
                    kicked=etype == "kicked",
                    banned=etype == "banned", at=now))
        transition = event.get("chat_member")
        if isinstance(transition, Mapping):
            new = transition.get("new_chat_member") or {}
            user = new.get("user") if isinstance(new, Mapping) \
                else {}
            status = str((new or {}).get("status") or "").lower()
            uid = str((user or {}).get("id") or "")
            if uid and status in ("member", "administrator",
                                  "creator", "restricted"):
                out.append(self.observe_join(
                    group_key, platform=plat, user_id=uid,
                    name=" ".join(filter(None, [
                        str((user or {}).get("first_name") or ""),
                        str((user or {}).get("last_name")
                            or "")])).strip(),
                    username=str((user or {}).get("username")
                                 or ""),
                    is_bot=bool((user or {}).get("is_bot")),
                    at=now))
            elif uid and status in ("left", "kicked", "banned"):
                out.append(self.observe_leave(
                    group_key, platform=plat, user_id=uid,
                    kicked=status in ("kicked", "banned"),
                    banned=status == "banned", at=now))
        return out

    # -- roster reconcile / backfill ----------------------------------

    def reconcile_roster(self, group_key: str, fetch: RosterFetch,
                         *, platform: str = "",
                         at: float | None = None) -> dict[str, Any]:
        """Fold one roster enumeration into the registry.

        Present rows register/refresh (silent members included —
        this is the whole point).  Leaves are inferred **only**
        from a complete enumeration: absence from a truncated or
        known-only list proves nothing.  An unavailable fetch
        records the attempt + limitation and changes no member."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        plat = platform or group_key.split(":", 1)[0] or "unknown"
        with self._lock:
            self._ensure_group(group_key, now)
            if not fetch.available:
                prior = self._db.execute(
                    "SELECT coverage, last_reconcile_at FROM groups"
                    " WHERE group_key=?", (group_key,)).fetchone()
                keep = prior is not None and \
                    prior["last_reconcile_at"] and \
                    prior["coverage"] in ("complete", "partial")
                if keep:
                    # A transient failure does not un-know a
                    # roster already enumerated; record the
                    # attempt, keep the labelled coverage.
                    self._db.execute(
                        "UPDATE groups SET"
                        " last_reconcile_attempt_at=?,"
                        " last_reconcile_error=?, updated_at=?"
                        " WHERE group_key=?",
                        (now, fetch.error or fetch.limitation,
                         now, group_key))
                else:
                    self._db.execute(
                        "UPDATE groups SET coverage='incomplete',"
                        " coverage_note=?, roster_source=?,"
                        " roster_total=COALESCE(?, roster_total),"
                        " last_reconcile_attempt_at=?,"
                        " last_reconcile_error=?, updated_at=?"
                        " WHERE group_key=?",
                        (fetch.limitation or fetch.error
                         or "roster unavailable",
                         fetch.source or "unavailable",
                         fetch.roster_total, now,
                         fetch.error or fetch.limitation, now,
                         group_key))
                self._db.commit()
                return {"ok": False, "group_key": group_key,
                        "available": False,
                        "error": fetch.error,
                        "limitation": fetch.limitation,
                        "coverage": self.coverage(group_key)}
            seen: set[str] = set()
            added = refreshed = 0
            for raw in fetch.rows:
                if not isinstance(raw, Mapping):
                    continue
                f = _row_fields(raw)
                if not f["user_id"]:
                    continue
                if f["user_id"] in fetch.owner_ids:
                    f["role"] = "owner"
                elif f["user_id"] in fetch.admin_ids \
                        and f["role"] == "member":
                    f["role"] = "admin"
                canonical = self._resolve_identity(
                    platform=plat, user_id=f["user_id"],
                    name=f["name"], username=f["username"],
                    phone=f["phone"],
                    phone_provenance=f["phone_provenance"],
                    is_bot=f["is_bot"],
                    deleted=f["deleted"], at=now)
                existed = self._db.execute(
                    "SELECT status FROM memberships"
                    " WHERE group_key=? AND canonical_id=?",
                    (group_key, canonical)).fetchone()
                if f["status"] in ("left", "kicked", "banned"):
                    self._upsert_membership(
                        group_key, canonical, f, via="reconcile",
                        now=now, present=False)
                    self._db.execute(
                        "UPDATE memberships SET status=?,"
                        " left_at=COALESCE(left_at, ?),"
                        " updated_at=? WHERE group_key=?"
                        " AND canonical_id=?",
                        (f["status"], now, now, group_key,
                         canonical))
                else:
                    self._upsert_membership(
                        group_key, canonical, f, via="reconcile",
                        now=now)
                    seen.add(canonical)
                if fetch.admin_ids or fetch.owner_ids or \
                        str(raw.get("role") or raw.get("status")
                            or "").lower() in (
                            "creator", "owner", "superadmin",
                            "administrator", "admin", "member"):
                    # The enumeration knows roles: demotion is
                    # truth too, not only promotion.
                    self._db.execute(
                        "UPDATE memberships SET role=?"
                        " WHERE group_key=? AND canonical_id=?",
                        (f["role"], group_key, canonical))
                if existed is None:
                    added += 1
                else:
                    refreshed += 1
            # Coverage honesty at the registry seam itself
            # (wave 56, R56-6): a fetch claiming complete while
            # its own roster_total exceeds the enumerated rows
            # is partial — the difference is unknown and leaves
            # are NOT inferred from it, whatever the adapter
            # claimed.
            total_gap = (fetch.roster_total is not None
                         and int(fetch.roster_total) > len(seen))
            effective_complete = bool(
                fetch.complete and not fetch.truncated
                and not total_gap)
            left_inferred = 0
            if effective_complete:
                present = self._db.execute(
                    "SELECT canonical_id FROM memberships"
                    " WHERE group_key=? AND status='present'",
                    (group_key,)).fetchall()
                for row in present:
                    if row["canonical_id"] not in seen:
                        self._db.execute(
                            "UPDATE memberships SET status='left',"
                            " left_at=?, updated_at=?"
                            " WHERE group_key=? AND canonical_id=?",
                            (now, now, group_key,
                             row["canonical_id"]))
                        left_inferred += 1
            coverage = "complete" if effective_complete \
                else "partial"
            note = fetch.limitation or (
                "" if coverage == "complete" else
                "roster enumeration was partial — members past "
                "it are unknown")
            if total_gap:
                gap_note = (
                    f"roster total {fetch.roster_total} exceeds "
                    f"the {len(seen)} enumerated member(s) — "
                    "the difference is unknown and no leave was "
                    "inferred")
                note = f"{gap_note}; {note}" if note else gap_note
            roster_total = fetch.roster_total
            if roster_total is not None:
                roster_total = max(int(roster_total), len(seen))
            self._db.execute(
                "UPDATE groups SET coverage=?, coverage_note=?,"
                " roster_source=?, roster_total=?,"
                " last_reconcile_at=?,"
                " last_reconcile_attempt_at=?,"
                " last_reconcile_error='', updated_at=?"
                " WHERE group_key=?",
                (coverage, note, fetch.source, roster_total,
                 now, now, now, group_key))
            self._db.commit()
            return {"ok": True, "group_key": group_key,
                    "available": True, "source": fetch.source,
                    "added": added, "refreshed": refreshed,
                    "left_inferred": left_inferred,
                    "coverage": self.coverage(group_key)}

    def reconcile_with_adapter(self, group_key: str,
                               adapter: RosterAdapter, *,
                               platform: str = "",
                               at: float | None = None
                               ) -> dict[str, Any]:
        """Fetch via the adapter protocol, then reconcile.  A
        raising adapter degrades to a labelled unavailable fetch,
        never an exception into the upkeep lane."""
        group_key = _canon_group_key(group_key)
        try:
            fetch = adapter.fetch_roster(group_key)
        except Exception as exc:  # noqa: BLE001 - labelled
            fetch = RosterFetch(
                available=False, source="roster adapter",
                error=f"roster fetch failed: {exc}",
                limitation="roster unavailable")
        return self.reconcile_roster(group_key, fetch,
                                     platform=platform, at=at)

    def backfill_group(self, group_key: str, *,
                       adapter: RosterAdapter | None = None,
                       rows: Iterable[Mapping[str, Any]] | None = None,
                       ledger: Mapping[str, Mapping[str, Any]]
                       | None = None,
                       platform: str = "",
                       at: float | None = None) -> dict[str, Any]:
        """Backfill an existing group from every source at hand:
        roster enumeration (silent members), explicit rows, and
        the legacy speaker ledger (activity history).  Each source
        is labelled in the result; a missing roster leaves coverage
        incomplete, it does not block the rest."""
        group_key = _canon_group_key(group_key)
        result: dict[str, Any] = {"group_key": group_key,
                                  "sources": []}
        if rows is not None:
            rec = self.reconcile_roster(
                group_key,
                RosterFetch(available=True, rows=list(rows),
                            source="backfill rows", complete=False,
                            limitation="backfill rows — roster "
                                       "completeness unknown"),
                platform=platform, at=at)
            result["rows"] = rec
            result["sources"].append("rows")
        if ledger is not None:
            result["ledger"] = self.import_ledger(
                group_key, ledger, platform=platform, at=at)
            result["sources"].append("ledger")
        if adapter is not None:
            rec = self.reconcile_with_adapter(
                group_key, adapter, platform=platform, at=at)
            result["roster"] = rec
            result["sources"].append(
                "roster" if rec.get("available")
                else "roster-unavailable")
        result["coverage"] = self.coverage(group_key)
        return result

    def import_ledger(self, group_key: str,
                      ledger: Mapping[str, Mapping[str, Any]],
                      *, platform: str = "",
                      at: float | None = None) -> dict[str, Any]:
        """Import the legacy speaker ledger (``surface.members``
        shape: ``{user_id: {name, username, is_bot, last_seen,
        joined_ts, first_seen, left_ts, message_count}}``).
        Activity history lands; nobody is invented — speakers only,
        which is exactly why roster reconcile must run beside it."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        plat = platform or group_key.split(":", 1)[0] or "unknown"
        imported = 0
        with self._lock:
            for uid, led in (ledger or {}).items():
                if not isinstance(led, Mapping) or not str(uid):
                    continue
                f = _row_fields({**led, "user_id": str(uid)})
                canonical = self._resolve_identity(
                    platform=plat, user_id=str(uid), name=f["name"],
                    username=f["username"], phone=f["phone"],
                    phone_provenance=f["phone_provenance"],
                    is_bot=f["is_bot"], deleted=f["deleted"],
                    at=now)
                left_ts = _ts(led.get("left_ts"))
                self._upsert_membership(
                    group_key, canonical, f, via="ledger-import",
                    now=now, present=left_ts is None,
                    first_seen_at=f["first_seen_at"])
                if left_ts is not None:
                    self._db.execute(
                        "UPDATE memberships SET status='left',"
                        " left_at=?, updated_at=? WHERE group_key=?"
                        " AND canonical_id=?",
                        (left_ts, now, group_key, canonical))
                count = led.get("message_count")
                if isinstance(count, (int, float)) and count > 0:
                    self._db.execute(
                        "UPDATE memberships SET activity_count="
                        "MAX(activity_count, ?) WHERE group_key=?"
                        " AND canonical_id=?",
                        (int(count), group_key, canonical))
                imported += 1
            self._db.commit()
        return {"ok": True, "imported": imported,
                "source": "legacy speaker ledger"}

    def probe_known(self, group_key: str,
                    probe: Callable[[str], Any], *,
                    platform: str = "",
                    at: float | None = None) -> dict[str, Any]:
        """Bot-API path: refresh already-known members one by one
        (getChatMember).  Discovers nobody new; coverage stays
        incomplete and says so."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        plat = platform or group_key.split(":", 1)[0] or "unknown"
        known = self.members(group_key)
        probed = left = 0
        for member in known:
            surface_ids = [s["surface_user_id"]
                           for s in member["surfaces"]
                           if s["platform"] == plat] or \
                [s["surface_user_id"] for s in member["surfaces"]]
            if not surface_ids:
                continue
            try:
                out = probe(surface_ids[0])
            except Exception:  # noqa: BLE001 - unprobed, labelled
                out = None
            if not isinstance(out, Mapping):
                continue
            probed += 1
            f = _row_fields({**out, "user_id": surface_ids[0]})
            if f["status"] in ("left", "kicked", "banned"):
                self.observe_leave(
                    group_key, platform=plat,
                    user_id=surface_ids[0],
                    kicked=f["status"] != "left",
                    banned=f["status"] == "banned", at=now)
                left += 1
            else:
                with self._lock:
                    self._upsert_membership(
                        group_key, member["canonical_id"], f,
                        via="probe", now=now)
                    self._db.commit()
        with self._lock:
            self._ensure_group(group_key, now)
            self._db.execute(
                "UPDATE groups SET"
                " coverage=CASE WHEN coverage='complete'"
                " THEN coverage ELSE 'incomplete' END,"
                " coverage_note=CASE WHEN coverage='complete'"
                " THEN coverage_note ELSE ? END,"
                " roster_source=CASE WHEN coverage='complete'"
                " THEN roster_source ELSE ? END,"
                " last_reconcile_attempt_at=?, updated_at=?"
                " WHERE group_key=?",
                (BotApiLimitedRosterAdapter.LIMITATION,
                 "known-member probes (Bot API)", now, now,
                 group_key))
            self._db.commit()
        return {"ok": True, "probed": probed, "left": left,
                "coverage": self.coverage(group_key)}

    # -- reads ----------------------------------------------------------

    def _member_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        surfaces = self._db.execute(
            "SELECT platform, surface_user_id, username"
            " FROM identity_surfaces WHERE canonical_id=?"
            " ORDER BY platform, surface_user_id",
            (row["canonical_id"],)).fetchall()
        # Tenant-scoped aliases (wave 56, R56-5): only names
        # observed in THIS group — its history rows plus the
        # current per-group snapshot.  The global identity's
        # alias list never renders into a tenant's record.
        aliases: list[str] = []
        opted_out = self._identity_opted_out(
            row["group_key"], row["canonical_id"])
        for hist in ([] if opted_out else self._db.execute(
                "SELECT old_value, new_value FROM identity_history"
                " WHERE group_key=? AND canonical_id=?"
                " AND field='name' ORDER BY observed_at, id",
                (row["group_key"], row["canonical_id"]))):
            for value in (hist["old_value"], hist["new_value"]):
                value = redact_phone_shaped(value)
                if value and value not in aliases:
                    aliases.append(value)
        current_name = redact_phone_shaped(
            row["m_display_name"] or "")
        if current_name and current_name not in aliases:
            aliases.append(current_name)
        group_platform = _norm_platform(
            str(row["group_key"]).split(":", 1)[0])
        member_username = redact_phone_shaped(
            row["m_username"] or "")
        last_act = row["last_group_activity_at"]
        account_seen = row["account_last_seen_at"]
        account_class = row["account_last_seen_class"] or ""
        return {
            "canonical_id": row["canonical_id"],
            "group_key": row["group_key"],
            # Per-group snapshot ONLY: a name/username seen in
            # another tenant's group never renders in this one
            # (no global-identity fallback — wave 56, R56-5).
            "label": _label(current_name, member_username),
            "name": current_name,
            "username": member_username,
            "aliases": aliases,
            "status": row["status"],
            "role": row["role"],
            "is_bot": bool(row["is_bot"] or row["ident_bot"]),
            "account_deleted": bool(row["account_deleted"]
                                    or row["ident_deleted"]),
            "first_seen_at": row["first_seen_at"],
            "joined_at": row["joined_at"],
            "joined_basis": row["joined_basis"] or "",
            "joined_unknown_reason": (
                "" if row["joined_at"] else
                "join time unknown — registered by "
                f"{row['registered_via'] or 'observation'}, the "
                "platform gave no join date"),
            "last_group_activity_at": last_act,
            "last_group_activity_kind":
                row["last_group_activity_kind"] or "",
            "last_group_activity_unknown_reason": (
                "" if last_act else
                "no group activity observed — silent since "
                "registration"),
            "activity_count": int(row["activity_count"] or 0),
            "silent_never_texted": last_act is None,
            "account_last_seen_at": account_seen,
            "account_last_seen_class": account_class,
            "account_last_seen_unknown_reason": (
                "" if (account_seen or account_class) else
                "account last-seen unknown — this platform "
                "surface does not expose it"),
            "registered_via": row["registered_via"] or "",
            "left_at": row["left_at"],
            # Surface usernames are tenant-scoped too: only
            # this group's username, on this group's platform;
            # other surfaces carry no username into this tenant.
            "surfaces": [{"platform": s["platform"],
                          "surface_user_id": mask_surface_id(
                              s["platform"],
                              s["surface_user_id"]),
                          "username": member_username
                          if _norm_platform(s["platform"])
                          == group_platform else ""}
                         for s in surfaces],
        }

    _MEMBER_SQL = (
        "SELECT m.*, m.display_name AS m_display_name,"
        " m.username AS m_username,"
        " i.display_name, i.username, i.aliases_json,"
        " i.is_bot AS ident_bot,"
        " i.account_deleted AS ident_deleted"
        " FROM memberships m JOIN identities i"
        " ON i.canonical_id = m.canonical_id")

    def member(self, group_key: str,
               canonical_id: str) -> dict[str, Any] | None:
        group_key = _canon_group_key(group_key)
        with self._lock:
            row = self._db.execute(
                self._MEMBER_SQL + " WHERE m.group_key=?"
                " AND m.canonical_id=?",
                (group_key, canonical_id)).fetchone()
            return self._member_dict(row) if row else None

    def find_member(self, group_key: str, *, platform: str,
                    user_id: str) -> dict[str, Any] | None:
        group_key = _canon_group_key(group_key)
        with self._lock:
            row = self._db.execute(
                "SELECT canonical_id FROM identity_surfaces"
                " WHERE platform=? AND surface_user_id=?",
                (platform, str(user_id))).fetchone()
            if row is None:
                return None
            return self.member(group_key, str(row["canonical_id"]))

    def identity_history(self, group_key: str,
                         canonical_id: str = "", *,
                         platform: str = "", user_id: str = "",
                         limit: int = 200) -> dict[str, Any]:
        """Timestamped name/username history for one member, as
        observed in THIS group only.

        Benchmark bots (identity-ledger class) answer name history from a
        global ledger — one group's admin learns what a person
        called themselves in groups that admin has never seen.
        Here history is tenant-scoped: rows exist only where the
        change was observed, and a query for a group where the
        member was never registered returns nothing, not the
        person's other-group past.  History begins at first
        observation; earlier changes are labelled unknown, never
        implied absent.  Phone numbers are never stored/rendered.
        """
        group_key = _canon_group_key(group_key)
        canonical = str(canonical_id or "")
        with self._lock:
            if canonical:
                canonical = self._follow_merged(canonical) \
                    or canonical
            if not canonical and platform and user_id:
                row = self._db.execute(
                    "SELECT canonical_id FROM identity_surfaces"
                    " WHERE platform=? AND surface_user_id=?",
                    (platform, str(user_id))).fetchone()
                canonical = str(row["canonical_id"]) if row else ""
            member = self.member(group_key, canonical) \
                if canonical else None
            if canonical and self._identity_opted_out(
                    group_key, canonical):
                return {"ok": False, "group_key": group_key,
                        "canonical_id": canonical, "history": [],
                        "error": "the user opted out of identity "
                                 "history in this group",
                        "coverage": "opted-out"}
            if member is None:
                return {"ok": False, "group_key": group_key,
                        "canonical_id": canonical, "history": [],
                        "error": "member not registered in this "
                                 "group — no history is served "
                                 "across tenants",
                        "coverage": "unknown"}
            rows = self._db.execute(
                "SELECT field, old_value, new_value, source,"
                " observed_at FROM identity_history"
                " WHERE group_key=? AND canonical_id=?"
                " ORDER BY observed_at, id LIMIT ?",
                (group_key, canonical,
                 max(1, min(1000, int(limit))))).fetchall()
            history = [{"field": r["field"],
                        "old": redact_phone_shaped(r["old_value"]),
                        "new": redact_phone_shaped(r["new_value"]),
                        "source": r["source"],
                        "observed_at": r["observed_at"]}
                       for r in rows]
            return {"ok": True, "group_key": group_key,
                    "canonical_id": canonical,
                    "label": member.get("label", "a member"),
                    "history": history,
                    "known_since": (history[0]["observed_at"]
                                    if history else None),
                    "coverage": "observed-in-this-group",
                    "note": "history begins at first observation "
                            "in this group; earlier name/username "
                            "changes are unknown, not absent"}

    def members(self, group_key: str, *,
                include_left: bool = False) -> list[dict[str, Any]]:
        group_key = _canon_group_key(group_key)
        with self._lock:
            sql = self._MEMBER_SQL + " WHERE m.group_key=?"
            if not include_left:
                sql += " AND m.status='present'"
            rows = self._db.execute(
                sql + " ORDER BY m.display_name, i.display_name, m.canonical_id",
                (group_key,)).fetchall()
            return [self._member_dict(r) for r in rows]

    def coverage(self, group_key: str) -> dict[str, Any]:
        """Known X of roster Y, with Y unknown-labelled when the
        platform never gave a total.  ``unknown_count`` is None
        (labelled) rather than 0 whenever completeness is unproven."""
        group_key = _canon_group_key(group_key)
        with self._lock:
            known = self._db.execute(
                "SELECT COUNT(*) AS n FROM memberships"
                " WHERE group_key=? AND status='present'",
                (group_key,)).fetchone()["n"]
            group = self._db.execute(
                "SELECT * FROM groups WHERE group_key=?",
                (group_key,)).fetchone()
            if group is None:
                return {"group_key": group_key, "known": 0,
                        "roster_total": None,
                        "roster_total_unknown": True,
                        "unknown_count": None,
                        "unknown_label": "unknown — group never "
                                         "reconciled",
                        "complete": False, "coverage": "incomplete",
                        "source": "",
                        "note": "group never reconciled — roster "
                                "unknown",
                        "last_reconcile_at": None}
            total = group["roster_total"]
            complete = group["coverage"] == "complete"
            if total is not None:
                unknown: int | None = max(0, int(total) - int(known))
                unknown_label = (f"{unknown} member(s) on the "
                                 "roster are not registered"
                                 if unknown else
                                 "every roster member is "
                                 "registered")
            elif complete:
                unknown = 0
                unknown_label = "every roster member is registered"
            else:
                unknown = None
                unknown_label = ("unknown — the platform gave no "
                                 "roster total on this surface")
            # The label never contradicts its own unknown
            # count (wave 56, R56-6), even for rows written
            # before the reconcile seam learned to downgrade.
            coverage_label = group["coverage"]
            note = group["coverage_note"] or ""
            if coverage_label == "complete" and unknown:
                coverage_label = "partial"
                note = note or (
                    "roster total exceeds registered members — "
                    "the difference is unknown")
            return {
                "group_key": group_key,
                "known": int(known),
                "roster_total": int(total) if total is not None
                else None,
                "roster_total_unknown": total is None,
                "unknown_count": unknown,
                "unknown_label": unknown_label,
                "complete": complete and not unknown,
                "coverage": coverage_label,
                "source": group["roster_source"] or "",
                "note": note,
                "last_reconcile_at": group["last_reconcile_at"],
                "last_reconcile_attempt_at":
                    group["last_reconcile_attempt_at"],
                "last_reconcile_error":
                    group["last_reconcile_error"] or "",
            }

    def needs_reconcile(self, group_key: str, interval_s: float, *,
                        at: float | None = None) -> bool:
        """Periodic-reconcile due check for the upkeep lane."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        with self._lock:
            row = self._db.execute(
                "SELECT last_reconcile_at,"
                " last_reconcile_attempt_at FROM groups"
                " WHERE group_key=?", (group_key,)).fetchone()
            if row is None:
                return True
            last = max(float(row["last_reconcile_at"] or 0),
                       float(row["last_reconcile_attempt_at"]
                             or 0))
            if not last:
                return True
            return now - last >= max(0.0, float(interval_s))

    def groups(self) -> list[str]:
        with self._lock:
            return [str(r["group_key"]) for r in self._db.execute(
                "SELECT group_key FROM groups ORDER BY group_key")]

    def doctor(self) -> dict[str, Any]:
        """Department health: per-group coverage + unknown counts,
        audit totals.  Unknowns are counted and named, not hidden."""
        with self._lock:
            audit = {str(r["outcome"]): int(r["n"]) for r in
                     self._db.execute(
                         "SELECT outcome, COUNT(*) AS n"
                         " FROM removal_audit GROUP BY outcome")}
            return {
                "ok": True,
                "store": str(self._path),
                "groups": {g: self.coverage(g)
                           for g in self.groups()},
                "identities": int(self._db.execute(
                    "SELECT COUNT(*) AS n FROM identities"
                    " WHERE merged_into=''").fetchone()["n"]),
                "removal_audit": audit,
                "salt_rotation": self.salt_rotation_status(),
                "identity_dispositions": int(
                    self._db.execute(
                        "SELECT COUNT(*) FROM"
                        " identity_dispositions"
                    ).fetchone()[0]),
            }

    # -- rminactive -----------------------------------------------------

    def _classify_inactive(self, member: dict[str, Any], *,
                           days: int, now: float,
                           include_admins: bool,
                           include_bots: bool,
                           include_owner: bool,
                           include_deleted: bool,
                           self_ids: set[str]) -> tuple[str, dict[str, Any]]:
        """(bucket, evidence) — candidate / deleted / unknown /
        exempt / active.  Evidence always carries its basis; a
        member is a candidate only on positive evidence of silence
        past the window, never on missing data."""
        window_s = days * _DAY_S
        surface_ids = {s["surface_user_id"]
                       for s in member["surfaces"]}
        evidence: dict[str, Any] = {
            "canonical_id": member["canonical_id"],
            "label": member["label"],
            "name": member["name"],
            "username": member["username"],
            "role": member["role"],
            "is_bot": member["is_bot"],
            "account_deleted": member["account_deleted"],
            "silent_never_texted": member["silent_never_texted"],
            "first_seen_at": member["first_seen_at"],
            "joined_at": member["joined_at"],
            "last_group_activity_at":
                member["last_group_activity_at"],
            "last_group_activity_kind":
                member["last_group_activity_kind"],
            "account_last_seen_at": member["account_last_seen_at"],
            "account_last_seen_class":
                member["account_last_seen_class"],
            "surfaces": member["surfaces"],
        }
        if member["canonical_id"] in self_ids or surface_ids & self_ids:
            evidence["reason"] = "Devon's own account — always exempt"
            return "exempt", evidence
        if member["account_deleted"] and not include_deleted:
            evidence["reason"] = ("account deleted — listed "
                                  "separately, not an inactivity "
                                  "removal unless explicitly "
                                  "included")
            return "deleted", evidence
        if member["account_deleted"] and include_deleted:
            evidence["basis"] = ("account deleted (explicitly "
                                 "included)")
            evidence["last_activity_at"] = None
            evidence["days_inactive"] = None
            return "candidate", evidence
        if member["role"] == "owner" and not include_owner:
            evidence["reason"] = "group owner — exempt"
            return "exempt", evidence
        if member["role"] == "admin" and not include_admins:
            evidence["reason"] = "group admin — exempt"
            return "exempt", evidence
        if member["is_bot"] and not include_bots \
                and not member["account_deleted"]:
            evidence["reason"] = ("bot — exempt from the "
                                  "inactivity sweep (quiet by "
                                  "design)")
            return "exempt", evidence
        # Activity evidence, latest signal wins.  Group activity is
        # group truth; account last-seen is account truth; joined /
        # first-seen bound how long silence has been observed.
        signals: list[tuple[float, str]] = []
        if member["last_group_activity_at"]:
            signals.append((member["last_group_activity_at"],
                            "last group activity ("
                            + (member["last_group_activity_kind"]
                               or "observed") + ")"))
        if member["account_last_seen_at"]:
            signals.append((member["account_last_seen_at"],
                            "account last-seen (platform)"))
        if signals:
            last, basis = max(signals)
            evidence["basis"] = basis
            evidence["last_activity_at"] = last
            evidence["days_inactive"] = int((now - last) // _DAY_S)
            if now - last > window_s:
                return "candidate", evidence
            evidence["reason"] = "active within the window"
            return "active", evidence
        # No activity signal at all.  A last-seen class can rescue,
        # never convict.
        kind = member["account_last_seen_class"]
        rescued = kind in ("online", "recently") or (
            kind == "last_week" and days >= 7) or (
            kind == "last_month" and days >= 30)
        if rescued:
            evidence["basis"] = f"account last-seen class: {kind}"
            evidence["reason"] = ("platform last-seen class proves "
                                  "recent activity")
            return "active", evidence
        # Silence observed since a known presence bound (join, or
        # registration by reconcile/backfill) for longer than the
        # window IS positive evidence — the silent member case.
        bound = member["joined_at"] or member["first_seen_at"]
        bound_basis = ("joined, no group activity since"
                       if member["joined_at"] else
                       "registered "
                       f"({member['registered_via'] or 'observed'}), "
                       "no group activity since")
        if bound and now - bound > window_s:
            evidence["basis"] = bound_basis
            evidence["last_activity_at"] = bound
            evidence["days_inactive"] = int((now - bound) // _DAY_S)
            return "candidate", evidence
        reasons = []
        if member["last_group_activity_unknown_reason"]:
            reasons.append(
                member["last_group_activity_unknown_reason"])
        if member["account_last_seen_unknown_reason"]:
            reasons.append(
                member["account_last_seen_unknown_reason"])
        if bound:
            reasons.append(
                f"known present only since registration — the "
                f"{days}d window has not elapsed under observation "
                "yet, so inactivity cannot be judged")
        else:
            reasons.append("no join, activity, or last-seen "
                           "evidence at all")
        evidence["basis"] = "unknown"
        evidence["last_activity_at"] = None
        evidence["days_inactive"] = None
        evidence["reason"] = "; ".join(reasons)
        return "unknown", evidence

    def rminactive(self, group_key: str, days: int = 90, *,
                   confirm_token: str | None = None,
                   remover: Callable[[str, dict[str, Any]], Any]
                   | None = None,
                   actor: str = "",
                   include_admins: bool = False,
                   include_bots: bool = False,
                   include_owner: bool = False,
                   include_deleted: bool = False,
                   self_ids: Iterable[str] = (),
                   at: float | None = None) -> dict[str, Any]:
        """The ``/rminactive`` core.

        Dry-run by default: classifies every registered present
        member, reports coverage + unknowns, and (when candidates
        exist) mints a single-use confirm plan whose token rides
        the declared button action.  With ``confirm_token`` +
        ``remover`` it executes exactly that plan: each candidate
        is re-validated at act time, claimed in the audit ledger
        before the remover runs, and audited exactly once.
        Re-confirming a consumed plan replays its recorded
        outcome; the remover is never called twice for one plan.

        Verdict honesty: with incomplete coverage and no
        candidates the verdict is ``unknown`` — never
        "no inactive members"."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        days = max(1, min(3650, int(days)))
        if confirm_token is not None:
            return self._execute_plan(
                group_key, confirm_token, remover=remover,
                actor=actor, days=days, now=now,
                include_admins=include_admins,
                include_bots=include_bots,
                include_owner=include_owner,
                include_deleted=include_deleted,
                self_ids={str(s) for s in self_ids})
        coverage = self.coverage(group_key)
        buckets: dict[str, list[dict[str, Any]]] = {
            "candidates": [], "deleted": [], "unknown": [],
            "exempt": [], "active": []}
        for member in self.members(group_key):
            bucket, evidence = self._classify_inactive(
                member, days=days, now=now,
                include_admins=include_admins,
                include_bots=include_bots,
                include_owner=include_owner,
                include_deleted=include_deleted,
                self_ids={str(s) for s in self_ids})
            key = "candidates" if bucket == "candidate" else bucket
            buckets[key].append(evidence)
        for rows in buckets.values():
            rows.sort(key=lambda e: (-(e.get("days_inactive") or 0),
                                     e["label"].lower()))
        plan_id = token = ""
        if buckets["candidates"]:
            plan_id = "plan_" + secrets.token_hex(8)
            token = secrets.token_urlsafe(18)
            with self._lock:
                self._ensure_group(group_key, now)
                self._db.execute(
                    "INSERT INTO removal_plans(plan_id, group_key,"
                    " days, token_hash, candidates_json,"
                    " flags_json, status,"
                    " created_at, expires_at, actor)"
                    " VALUES(?,?,?,?,?,?,'pending',?,?,?)",
                    (plan_id, group_key, days,
                     hashlib.sha256(token.encode()).hexdigest(),
                     json.dumps([c["canonical_id"]
                                 for c in buckets["candidates"]]),
                     json.dumps({
                         "include_admins": include_admins,
                         "include_bots": include_bots,
                         "include_owner": include_owner,
                         "include_deleted": include_deleted}),
                     now, now + _PLAN_TTL_S, actor))
                self._db.commit()
        if buckets["candidates"]:
            verdict = "candidates_found"
        elif not coverage["complete"] or buckets["unknown"]:
            verdict = "unknown"
        else:
            verdict = "none_inactive"
        return {
            "ok": True, "dry_run": True, "group_key": group_key,
            "days": days, "verdict": verdict,
            "coverage": coverage,
            "scanned_known": coverage["known"],
            "roster_total": coverage["roster_total"],
            "unknown_count": coverage["unknown_count"],
            "unknown_label": coverage["unknown_label"],
            "candidates": buckets["candidates"],
            "deleted": buckets["deleted"],
            "unknown": buckets["unknown"],
            "exempt": buckets["exempt"],
            "active_count": len(buckets["active"]),
            "plan_id": plan_id, "confirm_token": token,
            "confirm_expires_at": now + _PLAN_TTL_S if token
            else None,
        }

    def cancel_plan(self, group_key: str, confirm_token: str, *,
                    at: float | None = None) -> dict[str, Any]:
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        token_hash = hashlib.sha256(
            str(confirm_token or "").encode()).hexdigest()
        with self._lock:
            cur = self._db.execute(
                "UPDATE removal_plans SET status='cancelled'"
                " WHERE group_key=? AND token_hash=?"
                " AND status='pending'",
                (group_key, token_hash))
            self._db.commit()
            return {"ok": cur.rowcount > 0, "cancelled":
                    cur.rowcount > 0, "at": now}

    def _execute_plan(self, group_key: str, confirm_token: str, *,
                      remover: Any, actor: str, days: int,
                      now: float, include_admins: bool,
                      include_bots: bool, include_owner: bool,
                      include_deleted: bool,
                      self_ids: set[str]) -> dict[str, Any]:
        """Execute (or resume) a confirmed plan, exactly once.

        Wave-22 root fix: the old code flipped the plan straight
        to 'executed' before acting, so a process death mid-plan
        stranded every unattempted candidate forever and a
        re-confirm replayed an EMPTY result (the claimed member
        stuck at 'removing', the rest silently dropped) — while a
        concurrent confirm during a live execution also reported
        'already executed' with zero rows.  Now: pending ->
        executing (atomic claim) -> executed only when every
        candidate is terminal in the audit ledger.  Re-confirming
        an 'executing' plan that no live executor owns RESUMES it:
        unattempted candidates are re-validated and acted on;
        a candidate claimed ('removing') by the dead executor is
        never re-called (the remover may already have acted —
        exactly-once beats completeness) and resolves to
        'removed' only if the member is provably no longer
        present, else outcome 'unknown', labelled, for a fresh
        scan.  A concurrent confirm against a live executor
        reports in_progress with the partial audit, never a
        false empty replay.  No benchmark bot (Rose/Combot
        class) offers a resumable, audited, exactly-once
        inactive-removal plan; this is the surpass bar.
        """
        group_key = _canon_group_key(group_key)
        token_hash = hashlib.sha256(
            str(confirm_token or "").encode()).hexdigest()
        resumed = False
        with self._lock:
            plan = self._db.execute(
                "SELECT * FROM removal_plans WHERE group_key=?"
                " AND token_hash=?",
                (group_key, token_hash)).fetchone()
            if plan is None:
                return {"ok": False, "dry_run": False,
                        "group_key": group_key,
                        "error": "confirm token not recognised — "
                                 "run /rminactive again for a "
                                 "fresh scan",
                        "removed": [], "failed": [],
                        "skipped": [], "unknown": []}
            plan_id = str(plan["plan_id"])
            try:
                candidate_ids = json.loads(
                    plan["candidates_json"] or "[]")
            except (TypeError, ValueError):
                candidate_ids = None
            if not isinstance(candidate_ids, list) or not all(
                    isinstance(c, str) for c in candidate_ids):
                return {"ok": False, "dry_run": False,
                        "group_key": group_key,
                        "plan_id": plan_id,
                        "error": "plan candidates malformed — "
                                 "run /rminactive again for a "
                                 "fresh scan",
                        "removed": [], "failed": [],
                        "skipped": [], "unknown": []}
            # Candidates named before a merge follow to the
            # live canonical (merge rewrites plans, this is
            # the belt for races / pre-rewrite plans); dedupe
            # so one person is never acted on twice.
            _live: list[str] = []
            _aliases: dict[str, list[str]] = {}
            for _cand in candidate_ids:
                _followed = self._follow_merged(_cand) or _cand
                _aliases.setdefault(_followed, []).append(_cand)
                if _followed not in _live:
                    _live.append(_followed)
            candidate_ids = _live
            if plan["status"] == "executed":
                return self._plan_result(
                    group_key, plan_id, candidate_ids,
                    already_executed=True)
            if plan["status"] == "executing":
                _claim = self._db.execute(
                    "SELECT value FROM meta WHERE key=?",
                    (f"executing:{plan_id}",)).fetchone()
                _live_claim = False
                if _claim is not None:
                    _owner, _, _exp = str(
                        _claim[0]).partition(":")
                    try:
                        _live_claim = (
                            _owner != self._executor_token
                            and float(_exp) > now)
                    except ValueError:
                        _live_claim = False
                if plan_id in self._executing_plans \
                        or _live_claim:
                    return self._plan_result(
                        group_key, plan_id, candidate_ids,
                        in_progress=True)
            if plan["status"] not in ("pending", "executing"):
                return {"ok": False, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "error": f"plan is {plan['status']} — run "
                                 "/rminactive again for a fresh "
                                 "scan",
                        "removed": [], "failed": [], "skipped": [],
                        "unknown": []}
            if plan["status"] == "pending" \
                    and now > float(plan["expires_at"]):
                self._db.execute(
                    "UPDATE removal_plans SET status='expired'"
                    " WHERE plan_id=? AND status='pending'",
                    (plan_id,))
                self._db.commit()
                return {"ok": False, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "error": "confirm token expired — run "
                                 "/rminactive again for a fresh "
                                 "scan",
                        "removed": [], "failed": [], "skipped": [],
                        "unknown": []}
            try:
                flags = json.loads(plan["flags_json"] or "{}")
            except (TypeError, ValueError):
                flags = None
            if not isinstance(flags, dict):
                return {"ok": False, "dry_run": False,
                        "group_key": group_key,
                        "plan_id": plan_id,
                        "error": "plan flags malformed — "
                                 "run /rminactive again for a "
                                 "fresh scan",
                        "removed": [], "failed": [],
                        "skipped": [], "unknown": []}
            if remover is None:
                return {"ok": False, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "error": "no remover injected — nothing "
                                 "was removed",
                        "removed": [], "failed": [], "skipped": [],
                        "unknown": []}
            # Atomic claim: pending -> executing, or adopt an
            # orphaned 'executing' plan for resume.  The
            # per-candidate audit claim below is the cross-process
            # exactly-once gate even if two resumers race.
            resumed = plan["status"] == "executing"
            self._db.execute(
                "UPDATE removal_plans SET status='executing',"
                " actor=? WHERE plan_id=?",
                (actor, plan_id))
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES(?,?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " value=excluded.value",
                (f"executing:{plan_id}",
                 f"{self._executor_token}:{now + 300}"))
            self._db.commit()
            self._executing_plans.add(plan_id)
            plan_days = int(plan["days"])
        removed, failed, skipped, unknown = [], [], [], []
        buckets = {"removed": removed, "failed": failed,
                   "skipped": skipped, "unknown": unknown}
        try:
            for canonical in candidate_ids:
                prior = self._audit_row(plan_id, canonical)
                if prior is None:
                    # Claim recorded under a pre-merge id for
                    # this same person still gates exactly-once.
                    for _alias in _aliases.get(canonical, []):
                        if _alias != canonical:
                            prior = self._audit_row(
                                plan_id, _alias)
                            if prior is not None:
                                break
                if prior is not None \
                        and prior["outcome"] != "removing":
                    entry = self._audit_entry(group_key, prior)
                    entry["canonical_id"] = canonical
                    buckets.setdefault(
                        prior["outcome"], unknown).append(entry)
                    continue
                member = self.member(group_key, canonical)
                if prior is not None:
                    # Claimed by a dead executor, outcome never
                    # recorded: never re-call the remover.
                    if member is None or \
                            member["status"] != _PRESENT:
                        outcome, reason = (
                            "removed",
                            "claimed before interruption; member "
                            "provably no longer present")
                    else:
                        outcome, reason = (
                            "unknown",
                            "removal was claimed before an "
                            "interruption and its outcome is "
                            "unknown — not retried (exactly-once);"
                            " run a fresh /rminactive scan")
                    with self._lock:
                        self._db.execute(
                            "UPDATE removal_audit SET outcome=?,"
                            " reason=?, at=?, canonical_id=?"
                            " WHERE plan_id=?"
                            " AND canonical_id=?"
                            " AND outcome='removing'",
                            (outcome, reason, now, canonical,
                             plan_id,
                             str(prior["canonical_id"])))
                        self._db.commit()
                    buckets[outcome].append({
                        "canonical_id": canonical,
                        "label": (member or {}).get(
                            "label", "a member"),
                        "outcome": outcome, "reason": reason})
                    continue
                if member is None or member["status"] != _PRESENT:
                    outcome, reason = "skipped", "already out"
                    self._audit_once(plan_id, group_key, canonical,
                                     outcome, reason, actor, now)
                    skipped.append({"canonical_id": canonical,
                                    "label": (member or {}).get(
                                        "label", "a member"),
                                    "outcome": outcome,
                                    "reason": reason})
                    continue
                bucket, evidence = self._classify_inactive(
                    member, days=plan_days, now=now,
                    include_admins=bool(flags.get("include_admins")),
                    include_bots=bool(flags.get("include_bots")),
                    include_owner=bool(flags.get("include_owner")),
                    include_deleted=bool(
                        flags.get("include_deleted")),
                    self_ids=self_ids)
                if bucket != "candidate":
                    reason = evidence.get("reason") or (
                        "no longer inactive at act time")
                    self._audit_once(plan_id, group_key, canonical,
                                     "skipped", reason, actor, now)
                    skipped.append({**evidence,
                                    "outcome": "skipped",
                                    "reason": reason})
                    continue
                # Claim in the ledger before the platform act.
                if not self._audit_once(plan_id, group_key,
                                        canonical, "removing", "",
                                        actor, now):
                    # Another executor claimed this candidate;
                    # its outcome is theirs to record.
                    unknown.append({
                        **evidence, "outcome": "unknown",
                        "reason": "claimed by a concurrent "
                                  "executor — outcome pending "
                                  "in the audit ledger"})
                    continue
                try:
                    out = remover(group_key, member)
                    ok = bool(out.get("ok")) \
                        if isinstance(out, dict) else bool(out)
                    error = str(out.get("error") or "") \
                        if isinstance(out, dict) else ""
                except Exception as exc:  # noqa: BLE001 - audited
                    ok, error = False, str(exc)
                # BaseException (process death) deliberately
                # propagates: the plan stays 'executing' with
                # this candidate claimed, and a re-confirm
                # resumes exactly as documented above.
                if ok:
                    with self._lock:
                        self._db.execute(
                            "UPDATE memberships SET"
                            " status='kicked', left_at=?,"
                            " updated_at=? WHERE group_key=?"
                            " AND canonical_id=?",
                            (now, now, group_key, canonical))
                        self._db.execute(
                            "UPDATE removal_audit SET"
                            " outcome='removed', at=?"
                            " WHERE plan_id=? AND canonical_id=?",
                            (now, plan_id, canonical))
                        self._db.commit()
                    removed.append({**evidence,
                                    "outcome": "removed"})
                else:
                    with self._lock:
                        self._db.execute(
                            "UPDATE removal_audit SET"
                            " outcome='failed', reason=?, at=?"
                            " WHERE plan_id=? AND canonical_id=?",
                            (error or "platform refused", now,
                             plan_id, canonical))
                        self._db.commit()
                    failed.append({**evidence,
                                   "outcome": "failed",
                                   "reason": error
                                   or "platform refused"})
        finally:
            with self._lock:
                self._executing_plans.discard(plan_id)
                self._db.execute(
                    "DELETE FROM meta WHERE key=?"
                    " AND value LIKE ?",
                    (f"executing:{plan_id}",
                     f"{self._executor_token}:%"))
                self._db.commit()
        # Terminal only when every candidate is terminal in the
        # ledger; a candidate claimed by a concurrent executor
        # keeps the plan 'executing' for a later resume/replay.
        audit = self._plan_audit(plan_id)
        terminal = {a["canonical_id"] for a in audit
                    if a["outcome"] != "removing"}
        # Alias-keyed terminal rows account their live id.
        for _live_id, _alias_ids in _aliases.items():
            if terminal & set(_alias_ids):
                terminal.add(_live_id)
        complete = terminal >= set(candidate_ids)
        if complete:
            with self._lock:
                self._db.execute(
                    "UPDATE removal_plans SET status='executed',"
                    " executed_at=? WHERE plan_id=?"
                    " AND status='executing'", (now, plan_id))
                self._db.commit()
        return {"ok": True, "dry_run": False,
                "group_key": group_key, "plan_id": plan_id,
                "already_executed": False, "resumed": resumed,
                "in_progress": not complete,
                "removed": removed, "failed": failed,
                "skipped": skipped, "unknown": unknown,
                "coverage": self.coverage(group_key)}

    def _audit_row(self, plan_id: str,
                   canonical: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM removal_audit WHERE plan_id=?"
                " AND canonical_id=?",
                (plan_id, canonical)).fetchone()
            return dict(row) if row else None

    def _audit_entry(self, group_key: str,
                     row: Mapping[str, Any]) -> dict[str, Any]:
        group_key = _canon_group_key(group_key)
        member = self.member(group_key,
                             str(row["canonical_id"]))
        return {"canonical_id": row["canonical_id"],
                "label": (member or {}).get("label", "a member"),
                "outcome": row["outcome"],
                "reason": row["reason"] or "",
                "actor": row["actor"] or "", "at": row["at"]}

    def _plan_result(self, group_key: str, plan_id: str,
                     candidate_ids: list[str], *,
                     already_executed: bool = False,
                     in_progress: bool = False) -> dict[str, Any]:
        """Replay / live-progress view of a plan from its audit
        ledger — every candidate accounted for, claimed-but-
        unresolved rows surfaced as in_progress, never dropped."""
        group_key = _canon_group_key(group_key)
        audit = self._plan_audit(plan_id)
        by_outcome = {
            name: [a for a in audit if a["outcome"] == name]
            for name in ("removed", "failed", "skipped",
                         "unknown")}
        claimed = [a for a in audit
                   if a["outcome"] == "removing"]
        accounted = {a["canonical_id"] for a in audit}
        accounted |= {self._follow_merged(c) or c
                      for c in list(accounted)}
        pending = [c for c in candidate_ids
                   if c not in accounted
                   and (self._follow_merged(c) or c)
                   not in accounted]
        return {"ok": True, "dry_run": False,
                "group_key": group_key, "plan_id": plan_id,
                "already_executed": already_executed,
                "in_progress": in_progress,
                "removed": by_outcome["removed"],
                "failed": by_outcome["failed"],
                "skipped": by_outcome["skipped"],
                "unknown": by_outcome["unknown"],
                "claimed": claimed,
                "pending_count": len(pending),
                "coverage": self.coverage(group_key)}

    def _audit_once(self, plan_id: str, group_key: str,
                    canonical: str, outcome: str, reason: str,
                    actor: str, now: float) -> bool:
        """Insert the audit row; False when the (plan, member) pair
        was already claimed — the exactly-once gate."""
        group_key = _canon_group_key(group_key)
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO removal_audit(plan_id, group_key,"
                    " canonical_id, outcome, reason, actor, at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (plan_id, group_key, canonical, outcome, reason,
                     actor, now))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                self._db.rollback()
                return False

    def _plan_audit(self, plan_id: str) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM removal_audit WHERE plan_id=?"
            " ORDER BY at, canonical_id", (plan_id,)).fetchall()
        out = []
        for row in rows:
            member = self.member(str(row["group_key"]),
                                 str(row["canonical_id"]))
            out.append({
                "canonical_id": row["canonical_id"],
                "label": (member or {}).get("label", "a member"),
                "outcome": row["outcome"],
                "reason": row["reason"] or "",
                "actor": row["actor"] or "", "at": row["at"]})
        return out

    def removal_audit(self, group_key: str) -> list[dict[str, Any]]:
        """The durable removal ledger for a group (newest last)."""
        group_key = _canon_group_key(group_key)
        with self._lock:
            rows = self._db.execute(
                "SELECT plan_id FROM removal_audit"
                " WHERE group_key=? GROUP BY plan_id"
                " ORDER BY MIN(at)", (group_key,)).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                out.extend(self._plan_audit(str(row["plan_id"])))
            return out


def declared_actions(result: Mapping[str, Any]
                     ) -> list[list[tuple[str, str]]]:
    """Button rows for a dry-run result — declared actions only:
    confirm (carrying the single-use token) and cancel.  No
    candidates, no buttons."""
    if not result.get("dry_run") or not result.get("candidates") \
            or not result.get("confirm_token"):
        return []
    token = str(result["confirm_token"])
    n = len(result["candidates"])  # type: ignore[arg-type]
    return [[(f"🧹 Remove {n} inactive",
              f"rminactive confirm {token}"),
             ("Cancel", f"rminactive cancel {token}")]]


def render_rminactive(result: Mapping[str, Any]) -> str:
    """Group-facing text.  Coverage first, unknowns named, phone
    and internal ids never rendered.  Incomplete coverage with no
    candidates reads *unknown*, never "no inactive members"."""
    days = result.get("days")
    cov = result.get("coverage") or {}
    known = cov.get("known", result.get("scanned_known", 0))
    total = cov.get("roster_total")
    total_txt = str(total) if total is not None else "unknown"
    lines = [f"🧹 Inactive scan — window {days}d",
             f"coverage: scanned {known} known member(s) of "
             f"roster {total_txt}"
             + (f" via {cov['source']}" if cov.get("source")
                else "")]
    if not cov.get("complete"):
        lines.append("⚠ coverage incomplete — "
                     + (cov.get("note")
                        or "the full roster is not known")
                     + f"; unregistered members: "
                       f"{cov.get('unknown_label', 'unknown')}")
    if not result.get("dry_run"):
        removed = result.get("removed") or []
        failed = result.get("failed") or []
        skipped = result.get("skipped") or []
        unknown_out = result.get("unknown") or []
        if result.get("error"):
            lines.append(str(result["error"]))
        if result.get("in_progress"):
            lines.append("⏳ removal still in progress — counts "
                         "below are partial, not final")
        lines.append(f"{len(removed)} removed · {len(failed)} "
                     f"failed · {len(skipped)} skipped · "
                     f"{len(unknown_out)} unknown")
        for row in removed[:20]:
            lines.append(f"✓ {row['label']} — removed")
        for row in failed[:10]:
            lines.append(f"✗ {row['label']} — "
                         f"{row.get('reason') or 'refused'}")
        for row in skipped[:10]:
            lines.append(f"— {row['label']} skipped: "
                         f"{row.get('reason') or ''}")
        for row in unknown_out[:10]:
            lines.append(f"? {row['label']} — outcome unknown: "
                         f"{row.get('reason') or ''}")
        lines.append("kicked, not banned — every outcome is in "
                     "the removal audit.")
        return "\n".join(lines)
    candidates = result.get("candidates") or []
    unknown = result.get("unknown") or []
    deleted = result.get("deleted") or []
    exempt = result.get("exempt") or []
    if candidates:
        lines.append(f"inactive past {days}d: {len(candidates)}")
        for c in candidates[:20]:
            silent = " · never texted" \
                if c.get("silent_never_texted") else ""
            lines.append(
                f"• {c['label']} — {c.get('days_inactive')}d "
                f"({c.get('basis')}){silent}")
        if len(candidates) > 20:
            lines.append(f"… and {len(candidates) - 20} more")
    elif result.get("verdict") == "unknown":
        lines.append(
            "inactive past "
            f"{days}d: unknown — I cannot truthfully say there "
            "are none: "
            + ("coverage is incomplete"
               if not cov.get("complete") else
               f"{len(unknown)} member(s) cannot be judged yet"))
    else:
        lines.append(f"inactive past {days}d: none — full roster "
                     "scanned, everyone judged")
    if deleted:
        lines.append(f"deleted accounts: {len(deleted)} "
                     "(separate from inactivity)")
        for c in deleted[:10]:
            lines.append(f"• {c['label']} — account deleted")
    if unknown:
        lines.append(f"couldn't judge: {len(unknown)} — never "
                     "removed on a guess")
        for c in unknown[:10]:
            lines.append(f"• {c['label']} — {c.get('reason')}")
    if exempt:
        lines.append(f"exempt: {len(exempt)} (owner / admins / "
                     "bots / self)")
    lines.append(f"active within window: "
                 f"{result.get('active_count', 0)}")
    if candidates:
        lines.append("dry run — nothing removed. Confirm with "
                     "the button to remove exactly these.")
    return "\n".join(lines)


# -- runtime wiring seam (wave 19) -----------------------------------
#
# The registry above is the department; this is the production
# entrypoint surface the partner runtime calls.  Before wave 19
# the only live call site was on-demand ``/rminactive`` — nobody
# called ``observe_*`` on the message path and nobody ran periodic
# reconcile, so silent-member truth depended on a command.  The
# runtime seam fixes that at the root without editing the runtime:
# one object, three calls (``observe_event`` on every group event,
# ``reconcile_tick`` on the idle/upkeep lane, ``status`` for
# health), with the production properties the raw verbs lack:
#
# * **Exactly-once event intake.**  The same message arrives over
#   the Bot API and the MTProto stream (and WhatsApp multi-route);
#   without a claim ledger activity counts double and join/leave
#   flap.  Events carrying a stable id (update/message/event id,
#   or one the caller supplies) are claimed durably before they
#   are applied; a redelivery is a labelled duplicate, never a
#   second application.  A claim whose applier died mid-flight
#   goes stale and is reclaimable, so exactly-once never becomes
#   never-applied.
# * **Tenant isolation at the seam.**  An event whose embedded
#   group/platform disagrees with the caller's group/platform is
#   refused and writes nothing — a misrouted update can never
#   register a member into another tenant's group.
# * **Periodic reconcile with leases, fairness and backoff.**
#   ``reconcile_tick`` walks claimed groups most-overdue first,
#   caps work per tick (the interactive lane never waits behind a
#   roster sweep), leases each group so overlapping ticks /
#   processes reconcile it once, and persists per-group
#   next-due + exponential failure backoff across restarts.
# * **Hot path never raises.**  Malformed events, adapter
#   failures and store errors come back as labelled results; the
#   message path that called ``observe_event`` keeps flowing.

_RUNTIME_SCHEMA = """
CREATE TABLE IF NOT EXISTS runtime_event_claims (
    claim_key TEXT PRIMARY KEY,
    group_key TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'pending',
    claimed_at REAL NOT NULL,
    applied_at REAL);
CREATE INDEX IF NOT EXISTS idx_runtime_claims_at
    ON runtime_event_claims(claimed_at);
CREATE TABLE IF NOT EXISTS runtime_group_state (
    group_key TEXT PRIMARY KEY,
    next_reconcile_at REAL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_outcome TEXT NOT NULL DEFAULT '',
    last_attempt_at REAL,
    lease_until REAL,
    lease_owner TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL);
"""

_KNOWN_PLATFORMS = frozenset(
    {"telegram", "whatsapp", "discord"})


def _norm_platform(value: Any) -> str:
    return _bridge_canon_platform(value)


def _event_get(event: Any, *names: str) -> Any:
    for name in names:
        if isinstance(event, Mapping):
            value = event.get(name)
        else:
            value = getattr(event, name, None)
        if value not in (None, ""):
            return value
    return None


@dataclass
class RegistryRuntimeConfig:
    """Pacing for the runtime seam.  Defaults keep the hot path
    exact (no coalescing) and the upkeep lane gentle."""

    reconcile_interval_s: float = DAILY_RECONCILE_INTERVAL_S
    max_groups_per_tick: int = 20
    failure_backoff_base_s: float = 60.0
    failure_backoff_cap_s: float = 3600.0
    #: Deterministic per-group jitter (fraction of interval) so
    #: every group does not come due in the same tick after boot.
    jitter_fraction: float = 0.1
    #: A pending event claim older than this is reclaimable (its
    #: applier died); applied claims are kept this long for
    #: redelivery dedupe, then pruned on tick.
    claim_lease_s: float = 120.0
    claim_retention_s: float = 7 * _DAY_S
    reconcile_lease_s: float = 600.0
    #: Opt-in hot-path coalescing: repeat activity from the same
    #: member inside this window skips the store write (the
    #: member is already registered; last-activity is at most
    #: this stale).  0 = exact, the default.
    activity_coalesce_s: float = 0.0

    def validated(self) -> "RegistryRuntimeConfig":
        self.reconcile_interval_s = max(
            0.0, float(self.reconcile_interval_s))
        self.max_groups_per_tick = max(
            1, int(self.max_groups_per_tick))
        self.failure_backoff_base_s = max(
            0.0, float(self.failure_backoff_base_s))
        self.failure_backoff_cap_s = max(
            self.failure_backoff_base_s,
            float(self.failure_backoff_cap_s))
        self.jitter_fraction = max(
            0.0, min(0.9, float(self.jitter_fraction)))
        self.claim_lease_s = max(1.0, float(self.claim_lease_s))
        self.claim_retention_s = max(
            self.claim_lease_s, float(self.claim_retention_s))
        self.reconcile_lease_s = max(
            1.0, float(self.reconcile_lease_s))
        self.activity_coalesce_s = max(
            0.0, float(self.activity_coalesce_s))
        return self


class MemberRegistryRuntime:
    """Production observe/reconcile entrypoints over a registry.

    ``adapter_factory(group_key) -> RosterAdapter | None`` is how
    the integrator hands the upkeep lane a per-group enumeration
    route (``PlatformRosterAdapter`` over the group's adapter +
    chat, a companion/bot-MTProto adapter, or ``None`` when the
    surface cannot enumerate — coverage then stays honestly
    incomplete instead of erroring).  It is called only for due
    groups, never on the message path.
    """

    def __init__(self, registry: MemberRegistry, *,
                 adapter_factory: Callable[[str], Any] | None = None,
                 config: RegistryRuntimeConfig | None = None,
                 clock: Callable[[], float] | None = None,
                 owner_id: str = "") -> None:
        self.registry = registry
        self._adapter_factory = adapter_factory
        self.config = (config or RegistryRuntimeConfig()).validated()
        self._clock = clock or registry._clock
        self._owner = owner_id or secrets.token_hex(8)
        self._lock = threading.RLock()
        self._coalesce: dict[tuple[str, str, str], float] = {}
        with registry._lock:
            registry._db.executescript(_RUNTIME_SCHEMA)
            registry._db.commit()

    # -- helpers -----------------------------------------------------

    def _now(self, at: float | None = None) -> float:
        return float(at) if at is not None else float(self._clock())

    def _jitter(self, group_key: str, failures: int) -> float:
        group_key = _canon_group_key(group_key)
        frac = self.config.jitter_fraction
        if not frac:
            return 0.0
        digest = hashlib.sha256(
            f"{group_key}:{failures}".encode()).digest()
        unit = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
        return unit * frac * self.config.reconcile_interval_s

    def _tenant_check(self, group_key: str, platform: str,
                      event: Any) -> str:
        """'' when the event belongs to this tenant, else the
        refusal reason.  Only *known* platform prefixes are
        enforced — a bare group id carries no platform claim."""
        group_key = _canon_group_key(group_key)
        embedded_group = _event_get(
            event, "group_key", "chat_key")
        group_key = _canon_group_key(group_key)
        if embedded_group not in (None, "") \
                and _canon_group_key(
                    str(embedded_group)) != group_key:
            return (f"event belongs to group "
                    f"{embedded_group!r}, not {group_key!r} — "
                    "refused, nothing written")
        prefix = _norm_platform(group_key.split(":", 1)[0]) \
            if ":" in group_key else ""
        if prefix in _KNOWN_PLATFORMS and platform \
                and _norm_platform(platform) in _KNOWN_PLATFORMS \
                and _norm_platform(platform) != prefix:
            return (f"platform {platform!r} does not match "
                    f"group {group_key!r} — refused, "
                    "nothing written")
        embedded_platform = _event_get(event, "platform")
        if embedded_platform not in (None, "") and platform \
                and _norm_platform(embedded_platform) \
                in _KNOWN_PLATFORMS \
                and _norm_platform(platform) in _KNOWN_PLATFORMS \
                and _norm_platform(embedded_platform) \
                != _norm_platform(platform):
            return (f"event platform {embedded_platform!r} "
                    f"disagrees with {platform!r} — refused, "
                    "nothing written")
        return ""

    # -- exactly-once claims ------------------------------------------

    def _claim(self, claim_key: str, group_key: str, kind: str,
               now: float) -> str:
        """'claimed' | 'duplicate' | 'inflight'.  Atomic across
        processes sharing the store: the INSERT is the claim."""
        group_key = _canon_group_key(group_key)
        reg = self.registry
        with reg._lock:
            try:
                reg._db.execute(
                    "INSERT INTO runtime_event_claims"
                    " (claim_key, group_key, kind, state,"
                    "  claimed_at) VALUES (?,?,?,'pending',?)",
                    (claim_key, group_key, kind, now))
                reg._db.commit()
                return "claimed"
            except sqlite3.IntegrityError:
                reg._db.rollback()
            row = reg._db.execute(
                "SELECT state, claimed_at FROM"
                " runtime_event_claims WHERE claim_key=?",
                (claim_key,)).fetchone()
            if row is None:  # pruned between insert and read
                return self._claim(claim_key, group_key, kind, now)
            if row["state"] == "applied":
                return "duplicate"
            if now - float(row["claimed_at"]) \
                    < self.config.claim_lease_s:
                return "inflight"
            # Stale pending: the applier died.  Reclaim exactly
            # once — only the process whose UPDATE lands applies.
            cur = reg._db.execute(
                "UPDATE runtime_event_claims SET claimed_at=?,"
                " group_key=?, kind=? WHERE claim_key=?"
                " AND state='pending' AND claimed_at=?",
                (now, group_key, kind, claim_key,
                 row["claimed_at"]))
            reg._db.commit()
            return "claimed" if cur.rowcount else "inflight"

    def _claim_done(self, claim_key: str, now: float, *,
                    applied: bool) -> None:
        reg = self.registry
        with reg._lock:
            if applied:
                reg._db.execute(
                    "UPDATE runtime_event_claims SET"
                    " state='applied', applied_at=?"
                    " WHERE claim_key=?", (now, claim_key))
            else:
                # Application failed: release so a redelivery (or
                # the caller's retry) can actually apply it.
                reg._db.execute(
                    "DELETE FROM runtime_event_claims"
                    " WHERE claim_key=? AND state='pending'",
                    (claim_key,))
            reg._db.commit()

    def prune_claims(self, *, at: float | None = None) -> int:
        now = self._now(at)
        reg = self.registry
        with reg._lock:
            cur = reg._db.execute(
                "DELETE FROM runtime_event_claims"
                " WHERE state='applied' AND applied_at < ?",
                (now - self.config.claim_retention_s,))
            reg._db.commit()
            return int(cur.rowcount or 0)

    # -- observe: the message-path entrypoint --------------------------

    def observe_event(self, event: Any, *,
                      group_key: str | None = None,
                      platform: str = "",
                      event_id: str | None = None,
                      at: float | None = None) -> dict[str, Any]:
        """Apply one group event exactly once.  Never raises.

        Accepts the shapes the surfaces emit: a mapping or object
        with ``chat``/``chat_key``/``group_key``, ``platform``,
        ``sender_id``/``user_id``/``sender`` (id/name/username),
        ``kind``/``type`` (message|reaction|button|join|left|
        kicked|banned|service shapes for
        :meth:`MemberRegistry.observe_service_event`), and a
        stable ``event_id``/``update_id``/``message_id`` for
        dedupe.  Without a stable id the event is applied
        unclaimed and labelled ``dedupe: "unavailable"`` — the
        caller is told exactly-once could not be promised,
        instead of the seam pretending.
        """
        if group_key is not None: group_key = _canon_group_key(group_key)
        now = self._now(at)
        try:
            return self._observe_event(
                event, group_key=group_key, platform=platform,
                event_id=event_id, now=now)
        except Exception as exc:  # noqa: BLE001 - hot path
            return {"ok": False, "applied": False,
                    "outcome": "error",
                    "error": f"observe failed: {exc}",
                    "group_key": group_key or ""}

    def _observe_event(self, event: Any, *,
                       group_key: str | None, platform: str,
                       event_id: str | None,
                       now: float) -> dict[str, Any]:
        group_key = _canon_group_key(group_key)
        chat = _event_get(event, "chat")
        group = _canon_group_key(str(group_key or _event_get(
            event, "group_key", "chat_key")
            or _event_get(chat, "key", "group_key", "chat_key")
            or ""))
        plat = _norm_platform(
            platform or _event_get(event, "platform")
            or _event_get(chat, "platform")
            or (group.split(":", 1)[0] if ":" in group else ""))
        if not group:
            return {"ok": False, "applied": False,
                    "outcome": "no_group",
                    "error": "event carries no group_key and "
                             "none was supplied — nothing "
                             "written"}
        refusal = self._tenant_check(group, plat, event)
        if refusal:
            return {"ok": False, "applied": False,
                    "outcome": "tenant_mismatch",
                    "error": refusal, "group_key": group}
        kind = str(_event_get(event, "kind", "type", "event_type")
                   or "message").strip().lower()
        stable = event_id or _event_get(
            event, "event_id", "update_id", "message_id", "id") \
            if kind in ACTIVITY_KINDS else event_id or _event_get(
            event, "event_id", "update_id")
        # A bare ``id`` on a service event is a *user* id in some
        # shapes, not an event id — only activity events may use
        # message_id/id as the dedupe key.
        claim_key = ""
        if stable not in (None, ""):
            claim_key = hashlib.sha256(
                f"{group}\x00{plat}\x00{kind}\x00{stable}"
                .encode()).hexdigest()
            verdict = self._claim(claim_key, group, kind, now)
            if verdict != "claimed":
                return {"ok": True, "applied": False,
                        "outcome": verdict, "duplicate": True,
                        "group_key": group, "kind": kind,
                        "dedupe": "exactly_once"}
        try:
            result = self._apply_event(
                event, group=group, plat=plat, kind=kind, now=now)
        except Exception:
            if claim_key:
                self._claim_done(claim_key, now, applied=False)
            raise
        if claim_key:
            self._claim_done(claim_key, now,
                             applied=bool(result.get("applied")))
        result.setdefault("dedupe",
                          "exactly_once" if claim_key
                          else "unavailable")
        return result

    def _apply_event(self, event: Any, *, group: str, plat: str,
                     kind: str, now: float) -> dict[str, Any]:
        group = _canon_group_key(group)
        reg = self.registry
        service = kind in (
            "join", "joined", "left", "leave", "kicked", "banned",
            "new_chat_members", "left_chat_member", "chat_member",
            "service") or (
            isinstance(event, Mapping) and any(
                k in event for k in (
                    "new_chat_members", "left_chat_member",
                    "chat_member")))
        if service:
            payload = dict(event) if isinstance(event, Mapping) \
                else {"type": kind,
                      "members": _event_get(event, "members")
                      or []}
            payload.setdefault("type", kind)
            members = reg.observe_service_event(
                group, payload, platform=plat, at=now)
            return {"ok": True, "applied": bool(members),
                    "outcome": "service_applied" if members
                    else "service_ignored",
                    "group_key": group, "kind": kind,
                    "members": members}
        sender = _event_get(event, "sender", "from_user", "user")
        user_id = str(_event_get(
            event, "sender_id", "user_id", "from_id")
            or _event_get(sender, "id", "user_id") or "")
        if not user_id:
            return {"ok": False, "applied": False,
                    "outcome": "no_sender",
                    "error": "activity event carries no sender "
                             "id — nothing written",
                    "group_key": group, "kind": kind}
        name = str(_event_get(event, "sender_name", "name")
                   or _event_get(sender, "name", "display_name")
                   or " ".join(filter(None, [
                       str(_event_get(sender, "first_name")
                           or ""),
                       str(_event_get(sender, "last_name")
                           or "")])).strip())
        username = str(_event_get(event, "sender_username",
                                  "username")
                       or _event_get(sender, "username") or "")
        phone = _event_get(event, "phone", "sender_phone") \
            or _event_get(sender, "phone") or ""
        # Provenance never rides an event payload: a
        # member-influenced dict asserting contact-share
        # is exactly the laundering this enum exists to
        # stop.  Runtime events are member-typed unless
        # a future adapter code path (not payload)
        # asserts otherwise.
        phone_provenance = ""
        if not phone and plat == "whatsapp" \
                and user_id.endswith("@s.whatsapp.net"):
            phone = user_id
        activity_kind = kind if kind in ACTIVITY_KINDS \
            else "message"
        window = self.config.activity_coalesce_s
        if window > 0 and activity_kind == "message":
            key = (group, plat, user_id)
            with self._lock:
                last = self._coalesce.get(key)
                if last is not None and now - last < window:
                    return {"ok": True, "applied": False,
                            "outcome": "coalesced",
                            "group_key": group, "kind": kind}
                self._coalesce[key] = now
                if len(self._coalesce) > 100_000:
                    cutoff = now - window
                    self._coalesce = {
                        k: v for k, v in self._coalesce.items()
                        if v >= cutoff}
        member = reg.observe_activity(
            group, platform=plat, user_id=user_id,
            kind=activity_kind, name=name, username=username,
            phone=phone,
            phone_provenance=phone_provenance,
            is_bot=bool(_event_get(event, "is_bot")
                        or _event_get(sender, "is_bot", "bot")),
            at=now)
        return {"ok": True, "applied": True,
                "outcome": "activity_applied",
                "group_key": group, "kind": activity_kind,
                "member": member}

    def observe_events(self, events: Iterable[Any], *,
                       group_key: str | None = None,
                       platform: str = "",
                       at: float | None = None
                       ) -> dict[str, Any]:
        """Batch intake (backlog drain / multi-route merge):
        each event exactly-once, one bad event never blocks the
        rest, counts labelled."""
        group_key = _canon_group_key(group_key)
        results = [self.observe_event(
            e, group_key=group_key, platform=platform, at=at)
            for e in events]
        return {
            "ok": all(r.get("ok") for r in results),
            "applied": sum(1 for r in results
                           if r.get("applied")),
            "duplicates": sum(1 for r in results
                              if r.get("duplicate")),
            "errors": sum(1 for r in results
                          if not r.get("ok")),
            "results": results}

    # -- periodic reconcile: the upkeep-lane entrypoint ----------------

    def _group_state(self, group_key: str) -> dict[str, Any]:
        group_key = _canon_group_key(group_key)
        reg = self.registry
        with reg._lock:
            row = reg._db.execute(
                "SELECT * FROM runtime_group_state"
                " WHERE group_key=?", (group_key,)).fetchone()
        return dict(row) if row else {
            "group_key": group_key, "next_reconcile_at": None,
            "consecutive_failures": 0, "last_outcome": "",
            "last_attempt_at": None, "lease_until": None}

    def _save_state(self, group_key: str, now: float, *,
                    next_at: float | None, failures: int,
                    outcome: str) -> None:
        group_key = _canon_group_key(group_key)
        reg = self.registry
        with reg._lock:
            reg._db.execute(
                "INSERT INTO runtime_group_state (group_key,"
                " next_reconcile_at, consecutive_failures,"
                " last_outcome, last_attempt_at, lease_until,"
                " lease_owner, updated_at)"
                " VALUES (?,?,?,?,?,NULL,'',?)"
                " ON CONFLICT(group_key) DO UPDATE SET"
                " next_reconcile_at=excluded.next_reconcile_at,"
                " consecutive_failures="
                "  excluded.consecutive_failures,"
                " last_outcome=excluded.last_outcome,"
                " last_attempt_at=excluded.last_attempt_at,"
                # Owner-checked lease clear (wave 56, R56-9): a
                # stale tick finishing after its lease expired
                # must not clear the NEXT owner's lease.
                " lease_until=CASE WHEN"
                "  runtime_group_state.lease_owner=?"
                "  THEN NULL ELSE runtime_group_state.lease_until"
                "  END,"
                " lease_owner=CASE WHEN"
                "  runtime_group_state.lease_owner=?"
                "  THEN '' ELSE runtime_group_state.lease_owner"
                "  END,"
                " updated_at=excluded.updated_at",
                (group_key, next_at, failures, outcome, now, now,
                 self._owner, self._owner))
            reg._db.commit()

    def _lease(self, group_key: str, now: float) -> bool:
        """Exactly-once reconcile lease across ticks/processes."""
        group_key = _canon_group_key(group_key)
        reg = self.registry
        until = now + self.config.reconcile_lease_s
        with reg._lock:
            reg._db.execute(
                "INSERT OR IGNORE INTO runtime_group_state"
                " (group_key, updated_at) VALUES (?,?)",
                (group_key, now))
            cur = reg._db.execute(
                "UPDATE runtime_group_state SET lease_until=?,"
                " lease_owner=?, updated_at=? WHERE group_key=?"
                " AND (lease_until IS NULL OR lease_until <= ?)",
                (until, self._owner, now, group_key, now))
            reg._db.commit()
            return bool(cur.rowcount)

    def _renew_lease(self, group_key: str, now: float) -> bool:
        """Extend OUR lease (owner-checked); False when the
        lease is no longer ours to extend."""
        group_key = _canon_group_key(group_key)
        reg = self.registry
        with reg._lock:
            cur = reg._db.execute(
                "UPDATE runtime_group_state SET lease_until=?,"
                " updated_at=? WHERE group_key=?"
                " AND lease_owner=? AND lease_until IS NOT NULL",
                (now + self.config.reconcile_lease_s, now,
                 group_key, self._owner))
            reg._db.commit()
            return bool(cur.rowcount)

    def _start_lease_renewer(self, group_key: str) -> None:
        """Background lease renewal during a long reconcile
        (wave 56, R56-9): a slow enumeration keeps its lease
        instead of losing it mid-flight.  Self-terminates when
        the lease is cleared or another owner holds it."""
        group_key = _canon_group_key(group_key)
        lease_s = self.config.reconcile_lease_s
        interval = max(0.05, min(60.0, lease_s / 3.0))
        deadline = time.monotonic() + max(lease_s * 40, 3600.0)

        def _run() -> None:
            while time.monotonic() < deadline:
                time.sleep(interval)
                try:
                    if not self._renew_lease(
                            group_key, self._now()):
                        return
                except Exception:  # noqa: BLE001 - best-effort
                    return

        threading.Thread(target=_run, daemon=True,
                         name="registry-lease-renew").start()

    def due_groups(self, groups: Iterable[str] | None = None, *,
                   at: float | None = None) -> list[str]:
        """Due groups, most-overdue first (fairness: a huge or
        failing group can never starve the rest of the tick).

        Duplicate keys are deduped order-preserving (R56-7).
        Never-reconciled groups score by when the tenant first
        entered the registry — never 0.0, which let a stream
        of new groups starve overdue tenants forever (R56-8).
        """
        now = self._now(at)
        raw = list(groups) if groups is not None \
            else self.registry.groups()
        candidates = list(dict.fromkeys(
            _canon_group_key(str(g)) for g in raw))
        scored: list[tuple[float, int, str]] = []
        for index, group in enumerate(candidates):
            state = self._group_state(group)
            next_at = state.get("next_reconcile_at")
            if next_at is not None:
                if float(next_at) <= now:
                    scored.append((float(next_at), index, group))
            elif self.registry.needs_reconcile(
                    group, self.config.reconcile_interval_s,
                    at=now):
                first_seen = self.registry.group_first_seen(group)
                score = min(first_seen, now) \
                    if first_seen is not None else now
                scored.append((score, index, group))
        scored.sort()
        return [g for _, _, g in scored]

    def reconcile_group(self, group_key: str, *,
                        adapter: Any = None,
                        platform: str = "",
                        force: bool = False,
                        at: float | None = None
                        ) -> dict[str, Any]:
        """One group's periodic reconcile.  ``force`` (an admin
        pressing sync-now) skips only the due check — never the
        lease, never tenant checks.  A surface with no
        enumeration route is a labelled ``no_route`` with
        backoff, not an error and not a coverage downgrade."""
        group_key = _canon_group_key(group_key)
        now = self._now(at)
        group = str(group_key)
        plat = _norm_platform(
            platform or (group.split(":", 1)[0]
                         if ":" in group else ""))
        refusal = self._tenant_check(group, plat, {})
        if refusal:
            return {"ok": False, "group_key": group,
                    "outcome": "tenant_mismatch",
                    "error": refusal}
        state = self._group_state(group)
        if not force:
            next_at = state.get("next_reconcile_at")
            due = float(next_at) <= now if next_at is not None \
                else self.registry.needs_reconcile(
                    group, self.config.reconcile_interval_s,
                    at=now)
            if not due:
                return {"ok": True, "group_key": group,
                        "outcome": "not_due",
                        "next_reconcile_at": next_at,
                        "coverage":
                            self.registry.coverage(group)}
        if not self._lease(group, now):
            return {"ok": True, "group_key": group,
                    "outcome": "lease_held",
                    "note": "another tick/process is reconciling "
                            "this group — exactly once"}
        self._start_lease_renewer(group)
        failures = int(state.get("consecutive_failures") or 0)
        try:
            route = adapter
            if route is None and self._adapter_factory \
                    is not None:
                route = self._adapter_factory(group)
            if route is None:
                failures += 1
                next_at = now + self._backoff(failures) \
                    + self._jitter(group, failures)
                self._save_state(group, now, next_at=next_at,
                                 failures=failures,
                                 outcome="no_route")
                return {"ok": False, "group_key": group,
                        "outcome": "no_route",
                        "error": "no roster enumeration route "
                                 "for this group on this "
                                 "surface — coverage stays "
                                 "labelled incomplete",
                        "next_reconcile_at": next_at,
                        "coverage":
                            self.registry.coverage(group)}
            if isinstance(route, RosterFetch):
                result = self.registry.reconcile_roster(
                    group, route, platform=plat, at=now)
            else:
                result = self.registry.reconcile_with_adapter(
                    group, route, platform=plat, at=now)
        except Exception as exc:  # noqa: BLE001 - labelled
            failures += 1
            next_at = now + self._backoff(failures) \
                + self._jitter(group, failures)
            self._save_state(group, now, next_at=next_at,
                             failures=failures, outcome="error")
            return {"ok": False, "group_key": group,
                    "outcome": "error",
                    "error": f"reconcile failed: {exc}",
                    "next_reconcile_at": next_at,
                    "coverage": self.registry.coverage(group)}
        if result.get("ok"):
            next_at = now + self.config.reconcile_interval_s \
                + self._jitter(group, 0)
            self._save_state(group, now, next_at=next_at,
                             failures=0, outcome="reconciled")
            return {"ok": True, "group_key": group,
                    "outcome": "reconciled",
                    "next_reconcile_at": next_at,
                    "reconcile": result,
                    "coverage": result.get("coverage")
                    or self.registry.coverage(group)}
        failures += 1
        retry_at = result.get("retry_at")
        next_at = float(retry_at) if retry_at else \
            now + self._backoff(failures) \
            + self._jitter(group, failures)
        self._save_state(group, now, next_at=next_at,
                         failures=failures,
                         outcome=str(result.get("outcome")
                                     or "unavailable"))
        return {"ok": False, "group_key": group,
                "outcome": str(result.get("outcome")
                               or "unavailable"),
                "error": result.get("error") or "",
                "limitation": result.get("limitation") or "",
                "next_reconcile_at": next_at,
                "reconcile": result,
                "coverage": result.get("coverage")
                or self.registry.coverage(group)}

    def _backoff(self, failures: int) -> float:
        cfg = self.config
        return min(cfg.failure_backoff_cap_s,
                   cfg.failure_backoff_base_s
                   * (2 ** max(0, failures - 1)))

    def reconcile_tick(self, groups: Iterable[str] | None = None,
                       *, max_groups: int | None = None,
                       at: float | None = None
                       ) -> dict[str, Any]:
        """The upkeep-lane call: reconcile due groups,
        most-overdue first, capped per tick.  Per-group
        isolation — one tenant's failure, flood or missing route
        never blocks another tenant.  Returns counts + the
        per-group results; groups past the cap stay due for the
        next tick (labelled ``deferred``)."""
        now = self._now(at)
        cap = max(1, int(max_groups)) if max_groups \
            else self.config.max_groups_per_tick
        due = self.due_groups(groups, at=now)
        results: dict[str, Any] = {}
        for group in due[:cap]:
            results[group] = self.reconcile_group(group, at=now)
        self.prune_claims(at=now)
        return {
            "ok": all(r.get("ok") for r in results.values()),
            "at": now,
            "due": len(due),
            "attempted": len(results),
            "deferred": max(0, len(due) - len(results)),
            "reconciled": sum(1 for r in results.values()
                              if r.get("outcome")
                              == "reconciled"),
            "failed": sum(1 for r in results.values()
                          if not r.get("ok")),
            "groups": results}

    def status(self, *, at: float | None = None) -> dict[str, Any]:
        """Runtime health: per-group due/backoff/lease + coverage.
        No member ids, no phone — counts and labels only."""
        now = self._now(at)
        out: dict[str, Any] = {}
        known = set(self.registry.groups())
        with self.registry._lock:
            known |= {str(r["group_key"]) for r in
                      self.registry._db.execute(
                          "SELECT group_key FROM"
                          " runtime_group_state")}
        for group in sorted(known):
            state = self._group_state(group)
            out[group] = {
                "next_reconcile_at":
                    state.get("next_reconcile_at"),
                "due": group in self.due_groups([group], at=now),
                "consecutive_failures":
                    int(state.get("consecutive_failures") or 0),
                "last_outcome": state.get("last_outcome") or "",
                "lease_until": state.get("lease_until"),
                "coverage": self.registry.coverage(group)}
        return {"ok": True, "at": now, "groups": out,
                "group_count": len(out)}
