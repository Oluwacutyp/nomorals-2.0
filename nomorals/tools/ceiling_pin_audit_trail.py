"""Persistent ceiling-pin audit trail: an append-only ledger envelope.

PR #128 issues hash-chained audit receipts, but a chain held only in
a caller's variable is not a trail: nothing binds its length, its
head, its plan, and its entries into one persistable object, and
nothing refuses a truncated, reordered, substituted, or replayed
copy when it comes back. This successor organ is that object — a
closed-shape ledger envelope around the PR #128 chain:

* **append-only by construction**: ``append_audit_receipt`` never
  mutates its input, a refused append returns the original ledger
  byte-for-byte (same digest), and a successful append preserves
  the existing entries as an exact prefix and grows the length by
  exactly one. There is no edit, delete, reorder, or truncate
  operation in this module at all;
* **the envelope binds everything**: version, kind, plan digest,
  length, head digest, the entries themselves, and the honesty
  bound are covered by one ``ledger_sha256`` over the canonical
  body, so editing any of them without rehashing refuses as
  ``ledger_hash_mismatch``, and rehashing still refuses wherever
  the edit breaks the chain, the length/head binding, the plan
  binding, or an entry's own self-hash — tamper is named, never
  silently absorbed;
* **chain verification is delegated, not duplicated**: every
  ledger verification re-runs PR #128's ``verify_audit_chain``
  (closed entry shape, sequence from 1, predecessor linkage,
  entry self-hashes, one plan, no replayed rehearsal receipt)
  and adds the envelope checks on top;
* **replay and duplicates refuse by name**: appending an audit
  receipt already in the ledger (``ledger_duplicate_audit_refused``),
  a second audit of the same rehearsal receipt
  (``ledger_replay_of_receipt_refused``), a receipt whose sequence
  is not exactly next, whose predecessor is not the current head,
  or which binds a different plan all refuse, leaving the ledger
  unchanged;
* **export/import is the persistence seam**: ``export_ledger``
  renders the canonical JSON a caller stores wherever it likes;
  ``import_ledger`` parses it back refusing duplicate JSON keys
  (a smuggled second value for one field), non-object payloads,
  and every tamper above. Round-tripping a genuine ledger is
  digest-identical.

Honesty bounds, named in every ledger and verdict: the digests are
*unkeyed* sha256 — consistency, not authenticity; anyone who can
recompute a hash can mint a self-consistent ledger, and only
comparing its digest/head against a copy held through a trusted
channel (which this organ deliberately does not invent) detects a
wholesale replacement. Persistence is caller-owned: this organ is
read-only by construction, writes no file, has no ``--apply``,
``--write``, or ``--out`` flag, never writes the census, and never
raises a ceiling. ``append`` prints the new ledger to stdout; if
the caller does not store it, nothing was persisted, and the
verdict says so (``persisted_by_organ: false``).

CLI::

    python3 -m nomorals.tools.ceiling_pin_audit_trail \
        --verify-ledger-json ledger.json
    python3 -m nomorals.tools.ceiling_pin_audit_trail \
        --ledger-json ledger.json --append-json audit-receipt.json
    python3 -m nomorals.tools.ceiling_pin_audit_trail \
        --export-chain-json audit-chain.json
    python3 -m nomorals.tools.ceiling_pin_audit_trail --genesis

Exit 0 when the ledger verifies / the append lands, exit 2 with
named blockers otherwise. The appended or exported ledger is
printed (``--json`` for the machine form); storing it is the
caller's act, never this organ's.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any, Iterable

from nomorals.tools import ceiling_pin_audit as _audit
from nomorals.tools.ceiling_pin_audit import verify_audit_chain

__all__ = [
    "LEDGER_BLOCKERS",
    "LEDGER_FIELDS",
    "AppendResult",
    "LedgerVerdict",
    "append_audit_receipt",
    "export_ledger",
    "export_ledger_json",
    "import_ledger",
    "genesis_ledger",
    "is_known_ledger_blocker",
    "ledger_digest",
    "main",
    "render_ledger_verdict",
    "verify_ledger",
]

_HEX64 = re.compile(r"^[0-9a-f]{64}$")

LEDGER_VERSION = 1
LEDGER_KIND = "ceiling_pin_audit_trail"

#: The exact field set of a ledger envelope. Closed: an extra
#: field is a smuggled second truth, a missing field is a ledger
#: that cannot be verified — both refuse by name.
LEDGER_FIELDS = frozenset({
    "version", "kind", "plan_sha256", "length",
    "head_audit_sha256", "entries", "honesty", "ledger_sha256",
})

#: Closed vocabulary of blockers this organ may emit. Chain-level
#: blockers from PR #128 pass through under their own names (they
#: are that organ's vocabulary, re-derived there); the names here
#: are the envelope/append/import layer's own.
LEDGER_BLOCKERS = frozenset({
    "ledger_missing", "ledger_not_a_dict",
    "ledger_not_canonical_json", "ledger_version_unknown",
    "ledger_kind_unknown", "ledger_hash_mismatch",
    "ledger_length_mismatch", "ledger_head_mismatch",
    "ledger_plan_mismatch", "ledger_plan_malformed",
    "ledger_entries_not_a_list", "ledger_honesty_mismatch",
    "ledger_duplicate_audit_refused",
    "ledger_replay_of_receipt_refused",
    "append_receipt_missing", "append_receipt_not_a_dict",
    "append_receipt_unknown_fields",
    "append_receipt_missing_fields",
    "append_receipt_hash_mismatch",
    "append_receipt_sequence_not_next",
    "append_receipt_prev_not_head",
    "append_receipt_plan_mismatch",
    "append_receipt_outcome_inconsistent",
    "append_receipt_safety_claim_refused",
    "append_receipt_honesty_mismatch",
    "import_not_json", "import_duplicate_json_keys",
    "import_not_an_object", "export_chain_invalid",
    "genesis_plan_malformed",
})
_LEDGER_BLOCKER_PREFIXES = (
    "ledger_unknown_field:", "ledger_missing_field:",
    "ledger_field_type_invalid:",
)

HONESTY = {
    "hash": "unkeyed_sha256_consistency_not_authenticity",
    "authenticity": "not_proven_without_key_or_trusted_channel",
    "persistence": "caller_owned_export_import",
    "persisted_by_organ": False,
    "append_only": True,
    "census_written": False,
    "ceiling_raised": False,
    "blind_pin_possible": False,
}


def is_known_ledger_blocker(blocker: Any) -> bool:
    if not isinstance(blocker, str) or not blocker:
        return False
    if blocker in LEDGER_BLOCKERS:
        return True
    if any(blocker.startswith(p) for p in _LEDGER_BLOCKER_PREFIXES):
        return True
    # PR #128 chain blockers pass through under their own names.
    return _audit.is_known_audit_blocker(blocker)


def _canonical_sha(body: dict[str, Any]) -> str | None:
    try:
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":")).encode()
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(canonical).hexdigest()


def _as_body(value: Any) -> dict[str, Any] | None:
    if hasattr(value, "as_dict"):
        value = value.as_dict()
    return copy.deepcopy(value) if isinstance(value, dict) else None


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in body.items() if k != "ledger_sha256"}
    body["ledger_sha256"] = _canonical_sha(body)
    return body


def _envelope(entries: list[dict[str, Any]],
              plan_sha256: str | None) -> dict[str, Any]:
    return _seal({
        "version": LEDGER_VERSION,
        "kind": LEDGER_KIND,
        "plan_sha256": plan_sha256,
        "length": len(entries),
        "head_audit_sha256": entries[-1].get("audit_sha256")
        if entries else None,
        "entries": copy.deepcopy(entries),
        "honesty": dict(HONESTY),
    })


def ledger_digest(ledger: Any) -> str | None:
    """The ledger's claimed digest, or None if it carries none.

    This reads the claim; ``verify_ledger`` is what proves the
    claim recomputes over the body actually presented.
    """
    body = _as_body(ledger)
    if body is None:
        return None
    claimed = body.get("ledger_sha256")
    return claimed if isinstance(claimed, str) else None


@dataclass(frozen=True)
class LedgerVerdict:
    ok: bool
    blockers: tuple[str, ...]
    length: int
    head_audit_sha256: str | None
    plan_sha256: str | None
    ledger_sha256: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "length": self.length,
                "head_audit_sha256": self.head_audit_sha256,
                "plan_sha256": self.plan_sha256,
                "ledger_sha256": self.ledger_sha256,
                "honesty": dict(HONESTY)}


@dataclass(frozen=True)
class AppendResult:
    ok: bool
    blockers: tuple[str, ...]
    ledger: dict[str, Any] | None
    appended_sequence: int | None

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "blockers": list(self.blockers),
                "ledger": copy.deepcopy(self.ledger),
                "appended_sequence": self.appended_sequence,
                "persisted_by_organ": False,
                "honesty": dict(HONESTY)}


def genesis_ledger(plan_sha256: str | None = None) -> AppendResult:
    """An empty ledger, optionally pre-bound to one plan digest.

    A pre-bound genesis refuses audits of any other plan from the
    first append; an unbound genesis adopts the first appended
    audit's plan and binds it thereafter. Either way the plan
    binding is inside the sealed envelope, so swapping it later
    is tamper, named as such.
    """
    if plan_sha256 is not None and not (
            isinstance(plan_sha256, str)
            and _HEX64.match(plan_sha256)):
        return AppendResult(False, ("genesis_plan_malformed",),
                            None, None)
    return AppendResult(True, (), _envelope([], plan_sha256), None)


def verify_ledger(ledger: Any) -> LedgerVerdict:
    """Verify a presented ledger envelope end to end.

    Closed shape, known version/kind, honesty bound intact,
    envelope digest recomputed, length and head bound to the
    entries actually present (truncation and extension both
    refuse), plan bound to the chain's plan, and the PR #128
    chain verification re-run over the entries. Any break refuses
    by closed-vocabulary name.
    """
    if ledger is None:
        return LedgerVerdict(False, ("ledger_missing",), 0,
                             None, None, None)
    body = _as_body(ledger)
    if body is None:
        return LedgerVerdict(False, ("ledger_not_a_dict",), 0,
                             None, None, None)
    blockers: list[str] = []
    for field in sorted(set(body) - LEDGER_FIELDS):
        blockers.append(f"ledger_unknown_field:{field}")
    for field in sorted(LEDGER_FIELDS - set(body)):
        blockers.append(f"ledger_missing_field:{field}")
    if "version" in body and body["version"] != LEDGER_VERSION:
        blockers.append("ledger_version_unknown")
    if "kind" in body and body["kind"] != LEDGER_KIND:
        blockers.append("ledger_kind_unknown")
    plan_sha = body.get("plan_sha256")
    if plan_sha is not None and not (
            isinstance(plan_sha, str) and _HEX64.match(plan_sha)):
        blockers.append("ledger_plan_malformed")
        plan_sha = None
    if "honesty" in body and body["honesty"] != HONESTY:
        blockers.append("ledger_honesty_mismatch")
    length = body.get("length")
    if "length" in body and not (
            isinstance(length, int)
            and not isinstance(length, bool) and length >= 0):
        blockers.append("ledger_field_type_invalid:length")
        length = None
    head = body.get("head_audit_sha256")
    if head is not None and not (
            isinstance(head, str) and _HEX64.match(head)):
        blockers.append(
            "ledger_field_type_invalid:head_audit_sha256")
        head = None
    entries = body.get("entries")
    if "entries" in body and not isinstance(entries, list):
        blockers.append("ledger_entries_not_a_list")
        entries = None
    claimed = body.get("ledger_sha256")
    unsigned = {k: v for k, v in body.items()
                if k != "ledger_sha256"}
    recomputed = _canonical_sha(unsigned)
    if recomputed is None:
        blockers.append("ledger_not_canonical_json")
    elif claimed != recomputed:
        blockers.append("ledger_hash_mismatch")
    chain_length = 0
    chain_head: str | None = None
    if isinstance(entries, list):
        chain = verify_audit_chain(entries)
        blockers.extend(chain.blockers)
        chain_length = chain.length
        chain_head = chain.head_audit_sha256
        if length is not None and length != chain_length:
            blockers.append("ledger_length_mismatch")
        if head != chain_head:
            blockers.append("ledger_head_mismatch")
        if chain_length and plan_sha != chain.plan_sha256:
            blockers.append("ledger_plan_mismatch")
    blockers = list(dict.fromkeys(blockers))
    return LedgerVerdict(
        ok=not blockers, blockers=tuple(blockers),
        length=chain_length, head_audit_sha256=chain_head,
        plan_sha256=plan_sha,
        ledger_sha256=claimed if isinstance(claimed, str) else None)


def _receipt_blockers(receipt: dict[str, Any]) -> list[str]:
    """Shape/consistency of one candidate audit receipt."""
    blockers: list[str] = []
    if set(receipt) - _audit.AUDIT_FIELDS:
        blockers.append("append_receipt_unknown_fields")
    if _audit.AUDIT_FIELDS - set(receipt):
        blockers.append("append_receipt_missing_fields")
    claimed = receipt.get("audit_sha256")
    unsigned = {k: v for k, v in receipt.items()
                if k != "audit_sha256"}
    if not isinstance(claimed, str) \
            or _canonical_sha(unsigned) != claimed:
        blockers.append("append_receipt_hash_mismatch")
    ok = receipt.get("ok")
    raw = receipt.get("blockers")
    if not isinstance(ok, bool) or not isinstance(raw, list) \
            or ok != (not raw) \
            or receipt.get("verdict") != (
                "audit_passed" if ok else "audit_blocked"):
        blockers.append("append_receipt_outcome_inconsistent")
    if receipt.get("real_census_written") is not False \
            or receipt.get("ceiling_raised") is not False:
        blockers.append("append_receipt_safety_claim_refused")
    if receipt.get("honesty") != _audit.HONESTY:
        blockers.append("append_receipt_honesty_mismatch")
    return blockers


def append_audit_receipt(ledger: Any,
                         receipt: Any) -> AppendResult:
    """Append one PR #128 audit receipt, or refuse by name.

    The ledger must verify first (a broken trail refuses
    extension), the receipt must be exactly the next link —
    sequence ``length + 1``, predecessor the current head, same
    plan — and neither the audit nor the rehearsal receipt it
    audited may already be in the trail. On any refusal the
    original ledger is returned unchanged; on success a new
    sealed ledger with the old entries as exact prefix. The
    input is never mutated and nothing is written anywhere:
    persisting the returned ledger is the caller's act.
    """
    original = _as_body(ledger)
    verdict = verify_ledger(ledger)
    blockers: list[str] = list(verdict.blockers)
    if receipt is None:
        blockers.append("append_receipt_missing")
        receipt_body = None
    else:
        receipt_body = _as_body(receipt)
        if receipt_body is None:
            blockers.append("append_receipt_not_a_dict")
    if receipt_body is not None:
        blockers.extend(_receipt_blockers(receipt_body))
        if receipt_body.get("sequence") != verdict.length + 1:
            blockers.append("append_receipt_sequence_not_next")
        if receipt_body.get("prev_audit_sha256") \
                != verdict.head_audit_sha256:
            blockers.append("append_receipt_prev_not_head")
        if verdict.plan_sha256 is not None and \
                receipt_body.get("plan_sha256") \
                != verdict.plan_sha256:
            blockers.append("append_receipt_plan_mismatch")
        entries = original.get("entries") \
            if isinstance(original, dict) else None
        if isinstance(entries, list):
            if any(isinstance(e, dict) and e.get("audit_sha256")
                   == receipt_body.get("audit_sha256")
                   for e in entries):
                blockers.append("ledger_duplicate_audit_refused")
            rehearsal_sha = receipt_body.get(
                "rehearsal_receipt_sha256")
            if isinstance(rehearsal_sha, str) and any(
                    isinstance(e, dict)
                    and e.get("rehearsal_receipt_sha256")
                    == rehearsal_sha for e in entries):
                blockers.append("ledger_replay_of_receipt_refused")
    blockers = list(dict.fromkeys(blockers))
    if blockers or original is None or receipt_body is None:
        return AppendResult(False, tuple(blockers), original, None)
    entries = copy.deepcopy(original["entries"])
    entries.append(copy.deepcopy(receipt_body))
    plan_sha = verdict.plan_sha256 \
        or receipt_body.get("plan_sha256")
    return AppendResult(True, (), _envelope(entries, plan_sha),
                        receipt_body.get("sequence"))


def export_ledger(ledger: Any) -> AppendResult:
    """Seal a raw PR #128 chain (or re-export a ledger) for storage.

    Accepts either a ledger envelope (verified, then returned
    unchanged) or a bare audit chain list (verified by PR #128,
    then wrapped in a sealed envelope binding its plan, length,
    and head). A broken chain refuses as ``export_chain_invalid``
    with the chain's own blockers named alongside.
    """
    if isinstance(ledger, (list, tuple)):
        chain = verify_audit_chain(list(ledger))
        if not chain.ok:
            return AppendResult(
                False,
                tuple(dict.fromkeys(
                    ("export_chain_invalid",) + chain.blockers)),
                None, None)
        entries = [_as_body(e) for e in ledger]
        return AppendResult(
            True, (),
            _envelope(entries, chain.plan_sha256), None)
    verdict = verify_ledger(ledger)
    if not verdict.ok:
        return AppendResult(False, verdict.blockers, None, None)
    return AppendResult(True, (), _as_body(ledger), None)


def export_ledger_json(ledger: Any) -> str | None:
    """Canonical JSON for caller-owned storage, or None if invalid."""
    result = export_ledger(ledger)
    if not result.ok or result.ledger is None:
        return None
    return json.dumps(result.ledger, sort_keys=True,
                      separators=(",", ":"))


def import_ledger(payload: Any) -> AppendResult:
    """Import a stored ledger: parse strictly, then verify fully.

    Duplicate JSON keys refuse (``import_duplicate_json_keys``) —
    a stored file carrying two values for one field is a smuggled
    second truth, not a ledger. Non-JSON and non-object payloads
    refuse by name; an object payload must then pass the full
    ``verify_ledger`` before it may be extended or trusted.
    """
    if isinstance(payload, (dict,)) or hasattr(payload, "as_dict"):
        body = _as_body(payload)
    elif isinstance(payload, str):
        duplicates: list[str] = []

        def _no_duplicates(pairs: list) -> dict:
            obj: dict[str, Any] = {}
            for key, value in pairs:
                if key in obj:
                    duplicates.append(key)
                obj[key] = value
            return obj

        try:
            parsed = json.loads(
                payload, object_pairs_hook=_no_duplicates)
        except ValueError:
            return AppendResult(False, ("import_not_json",),
                                None, None)
        if duplicates:
            return AppendResult(
                False, ("import_duplicate_json_keys",), None, None)
        if not isinstance(parsed, dict):
            return AppendResult(False, ("import_not_an_object",),
                                None, None)
        body = parsed
    else:
        return AppendResult(False, ("import_not_an_object",),
                            None, None)
    verdict = verify_ledger(body)
    if not verdict.ok:
        return AppendResult(False, verdict.blockers, None, None)
    return AppendResult(True, (), body, None)


def render_ledger_verdict(verdict: LedgerVerdict) -> str:
    lines = [
        f"ceiling_pin_audit_trail_ok={str(verdict.ok).lower()}",
        f"ledger_length={verdict.length}",
        f"ledger_head_audit_sha256={verdict.head_audit_sha256}",
        f"ledger_plan_sha256={verdict.plan_sha256}",
        f"ledger_sha256={verdict.ledger_sha256}",
        "hash_honesty=unkeyed_sha256_consistency_not_authenticity",
        "persistence=caller_owned_export_import",
        "persisted_by_organ=false",
        "real_census_written=false",
        "ceiling_raised=false",
    ]
    lines += [f"blocker={b}" for b in verdict.blockers]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify, extend, or export the persistent "
                    "ceiling-pin audit trail ledger. Read-only; "
                    "there is no --apply, --write, or --out flag "
                    "— the ledger is printed and storing it is "
                    "the caller's act.")
    parser.add_argument("--ledger-json", default=None,
                        help="stored ledger JSON to extend")
    parser.add_argument("--append-json", default=None,
                        help="PR #128 audit receipt JSON to append")
    parser.add_argument("--verify-ledger-json", default=None,
                        help="verify a stored ledger and exit")
    parser.add_argument("--export-chain-json", default=None,
                        help="seal a bare audit chain JSON list "
                             "into a ledger envelope")
    parser.add_argument("--genesis", action="store_true",
                        help="print an empty genesis ledger")
    parser.add_argument("--plan-sha256", default=None,
                        help="pre-bind a genesis ledger to a plan")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def _read(path: str | None) -> str | None:
        if path is None:
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return None

    def _emit(result: AppendResult) -> int:
        if args.json:
            print(json.dumps(result.as_dict(), indent=2,
                             sort_keys=True))
        elif result.ok and result.ledger is not None:
            print(render_ledger_verdict(
                verify_ledger(result.ledger)))
            print(json.dumps(result.ledger, sort_keys=True))
        else:
            print("ceiling_pin_audit_trail_ok=false")
            for blocker in result.blockers:
                print(f"blocker={blocker}")
            print("persisted_by_organ=false")
        return 0 if result.ok else 2

    if args.verify_ledger_json:
        imported = import_ledger(_read(args.verify_ledger_json))
        if imported.ok and imported.ledger is not None:
            verdict = verify_ledger(imported.ledger)
            if args.json:
                print(json.dumps(verdict.as_dict(), indent=2,
                                 sort_keys=True))
            else:
                print(render_ledger_verdict(verdict))
            return 0 if verdict.ok else 2
        return _emit(imported)
    if args.genesis:
        return _emit(genesis_ledger(args.plan_sha256))
    if args.export_chain_json:
        raw = _read(args.export_chain_json)
        try:
            chain = json.loads(raw) if raw is not None else None
        except ValueError:
            chain = None
        if not isinstance(chain, list):
            return _emit(AppendResult(
                False, ("export_chain_invalid",), None, None))
        return _emit(export_ledger(chain))
    if args.append_json:
        if args.ledger_json:
            imported = import_ledger(_read(args.ledger_json))
            if not imported.ok:
                return _emit(imported)
            ledger = imported.ledger
        else:
            ledger = genesis_ledger(args.plan_sha256).ledger
        raw = _read(args.append_json)
        try:
            receipt = json.loads(raw) if raw is not None else None
        except ValueError:
            receipt = None
        return _emit(append_audit_receipt(ledger, receipt))
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
