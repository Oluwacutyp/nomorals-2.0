"""Tool-birth registry: candidate gate, census/graph, deploy/rollback.

Pure functions over the ledger dict's lists -- no I/O, no store, no
clock unless the caller lets ``now`` default. The registry owns three
lists inside the ledger dict: ``candidates`` (registered tool
versions, source held internally), ``deployments`` (one active pin
per tenant+name, with a rollback stack) and the shared ``receipts``
chain every mutation appends to. Reads create nothing; writes
validate everything before mutating, so a refused call leaves the
ledger untouched.

The gate is honesty, not permission: a candidate registers only when
sandbox proof AND held-out eval both passed (``verified``), or when
an owner override is recorded -- in which case it registers labelled
``unverified``, never dressed up as verification. The owner may
always override and deploy their own tool; no category whitelist, no
content judgement, no moral filtering. Controls here are owner
sovereignty, anti-hijack (a name+version can never be re-registered
with different bytes) and reliability only.

Every registered candidate projects a census entry and a graph entry
carrying all six graph dimensions (inputs, outputs, cost, latency,
idempotency, surfaces) from its spec, so a born tool composes with
zero unknowns. Deploy pins an exact active version per tenant+name;
rollback restores the previously pinned version. Public views are
allowlisted projections: no source, no source_ref, no tenant or owner
echo, ever. Cross-tenant lookups answer not-found, never leak.

Every refusal raises ``ValueError`` with a named prefix, e.g.
``candidate_not_verified: ...``, ``candidate_version_conflict: ...``,
``candidate_not_found: ...``, ``not_deployed: ...``,
``no_previous_version: ...``, ``spec_gate_refused: ...``.
"""
from __future__ import annotations

import copy
import hashlib
import math
import time
from typing import Any

from .effects import effect_signature
from .receipt import append_receipt, verify_chain
from .spec import GRAPH_DIMENSIONS, spec_hash, validate_spec

VERIFICATIONS = ("verified", "unverified")
_SPEC_FIELDS = {"name", "version", "description", "tenant_scope",
                "tap_walk", "state_store", "need_id"} | set(GRAPH_DIMENSIONS)
_CANDIDATE_FIELDS = _SPEC_FIELDS | {
    "tenant_id", "owner_id", "spec", "source", "source_ref",
    "sandbox", "sandbox_passed", "eval", "eval_passed",
    "held_out_eval", "owner_override", "metadata"}
_SECRET_KEYS = {"token", "password", "secret", "api_key",
                "authorization", "credential", "private_key",
                "source", "source_ref", "tenant_id", "owner_id"}
_LISTS = ("candidates", "deployments", "receipts")


def _fail(name: str, message: str) -> None:
    raise ValueError(f"{name}: {message}")


def _lists(ledger: Any) -> dict[str, list]:
    if not isinstance(ledger, dict):
        _fail("ledger_must_be_object", "ledger must be a dict of lists")
    out: dict[str, list] = {}
    for key in _LISTS:
        value = ledger.get(key)
        if value is None:
            value = []
        if not isinstance(value, list) \
                or any(not isinstance(item, dict) for item in value):
            _fail("ledger_damaged", f"ledger {key} must be a list of objects")
        out[key] = value
    return out


def _ensure(ledger: dict[str, Any]) -> dict[str, list]:
    """Materialize registry lists; call only once mutation is certain,
    so a refused call leaves the ledger exactly as it was."""
    for key in _LISTS:
        ledger.setdefault(key, [])
    return _lists(ledger)


def _check_chain(receipts: list) -> None:
    ok, note = verify_chain(receipts)
    if not ok:
        _fail("receipt_chain_broken", note)


def _now(value: float | None) -> float:
    if value is None:
        return time.time()
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0:
        _fail("now_not_valid", "now must be a finite number >= 0")
    return float(value)


def _principal(label: str, value: Any, *, required: bool = True) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        _fail(f"{label}_required", f"{label} must be a non-empty string")
    value = value.strip()
    if len(value) > 256 or any(c in value for c in "\x00/\\ \t\r\n"):
        _fail(f"{label}_not_valid", f"{label} is not valid")
    return value


def _scrub(value: Any) -> Any:
    """Deep-copy, dropping secret/source/tenant keys at any depth."""
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()
                if str(k).strip().lower() not in _SECRET_KEYS}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return copy.deepcopy(value)


def _proof(candidate: dict[str, Any], bool_key: str,
           dict_keys: tuple[str, ...]) -> tuple[bool, dict[str, Any]]:
    passed = candidate.get(bool_key) is True
    detail: dict[str, Any] = {}
    for key in dict_keys:
        proof = candidate.get(key)
        if isinstance(proof, dict):
            detail = _scrub(proof)
            if proof.get("passed") is True or proof.get("ok") is True \
                    or str(proof.get("status", "")).strip().lower() \
                    in ("passed", "pass"):
                passed = True
            break
        if proof is True:
            passed = True
            break
    detail["passed"] = passed
    return passed, detail


def _override(candidate: dict[str, Any]) -> dict[str, Any] | None:
    raw = candidate.get("owner_override")
    if raw is None or raw is False:
        return None
    if raw is True:
        return {"recorded": True, "reason": None, "by": None}
    if isinstance(raw, str) and raw.strip():
        return {"recorded": True, "reason": raw.strip()[:512], "by": None}
    if isinstance(raw, dict) and raw:
        reason = raw.get("reason")
        by = raw.get("by") or raw.get("owner_id")
        if raw.get("recorded") is False:
            return None
        return {"recorded": True,
                "reason": reason.strip()[:512]
                if isinstance(reason, str) and reason.strip() else None,
                "by": by.strip()[:256]
                if isinstance(by, str) and by.strip() else None}
    _fail("owner_override_not_recorded",
          "owner_override must be true, a reason, or an object "
          "recording who overrode and why")
    return None  # unreachable; _fail raises


def _extract_spec(candidate: dict[str, Any]) -> dict[str, Any]:
    spec = candidate.get("spec")
    if spec is None:
        spec = {k: candidate[k] for k in _SPEC_FIELDS if k in candidate}
        if not spec:
            _fail("candidate_spec_required",
                  "candidate needs a spec (or flat spec fields)")
        return copy.deepcopy(spec)
    if not isinstance(spec, dict):
        _fail("candidate_spec_required", "spec must be an object")
    for field in ("name", "version"):
        flat = candidate.get(field)
        if flat is not None and flat != spec.get(field):
            _fail("candidate_spec_ambiguous",
                  f"flat {field} disagrees with spec {field}")
    return copy.deepcopy(spec)


def _dimensions(spec: dict[str, Any]) -> dict[str, Any]:
    return {d: copy.deepcopy(spec.get(d)) for d in GRAPH_DIMENSIONS}


def _version_key(version: Any) -> tuple:
    parts = []
    for chunk in str(version).replace("-", ".").replace("+", ".").split("."):
        parts.append((0, int(chunk), "") if chunk.isdigit()
                     else (1, 0, chunk))
    return tuple(parts)


def _find(candidates: list, tenant_id: str, name: str,
          version: str) -> dict[str, Any] | None:
    for record in candidates:
        if record.get("tenant_id") == tenant_id \
                and record.get("name") == name \
                and record.get("version") == version:
            return record
    return None


def _pin(deployments: list, tenant_id: str,
         name: str) -> dict[str, Any] | None:
    for pin in deployments:
        if pin.get("tenant_id") == tenant_id and pin.get("name") == name:
            return pin
    return None


def _active_map(deployments: list) -> dict[tuple[str, str], str]:
    return {(str(p.get("tenant_id")), str(p.get("name"))):
            str(p.get("version")) for p in deployments}


def _is_active(record: dict[str, Any], pins: dict) -> bool:
    return pins.get((str(record.get("tenant_id")),
                     str(record.get("name")))) == record.get("version")


def public_view(record: dict[str, Any], *, active: bool = False) \
        -> dict[str, Any]:
    """Allowlisted projection: no source, no tenant/owner echo."""
    spec = record.get("spec") or {}
    return {
        "name": record.get("name"),
        "version": record.get("version"),
        "description": spec.get("description"),
        "verification": record.get("verification"),
        "owner_override": bool(record.get("owner_override")),
        "spec_hash": record.get("spec_hash"),
        "source_hash": record.get("source_hash"),
        "dimensions": _dimensions(spec),
        "effects": effect_signature(spec),
        "tap_walk": copy.deepcopy(spec.get("tap_walk")),
        "active": bool(active),
        "registered_at": record.get("registered_at"),
        "updated_at": record.get("updated_at"),
    }


def census_entry(record: dict[str, Any], *, active: bool = False) \
        -> dict[str, Any]:
    """Census projection: six dimensions declared, zero unknowns."""
    return {
        "name": record.get("name"),
        "version": record.get("version"),
        "spec_hash": record.get("spec_hash"),
        "source_hash": record.get("source_hash"),
        "verification": record.get("verification"),
        "owner_override": bool(record.get("owner_override")),
        "dimensions": _dimensions(record.get("spec") or {}),
        "effects": effect_signature(record.get("spec") or {}),
        "unknowns": 0,
        "active": bool(active),
        "registered_at": record.get("registered_at"),
    }


def graph_entry(record: dict[str, Any], *, active: bool = False) \
        -> dict[str, Any]:
    """Capability-graph node: name@version plus its six dimensions."""
    return {
        "node": f"{record.get('name')}@{record.get('version')}",
        "name": record.get("name"),
        "version": record.get("version"),
        "spec_hash": record.get("spec_hash"),
        "verification": record.get("verification"),
        "owner_override": bool(record.get("owner_override")),
        "dimensions": _dimensions(record.get("spec") or {}),
        "effects": effect_signature(record.get("spec") or {}),
        "unknowns": 0,
        "active": bool(active),
    }


def register_candidate(ledger: dict[str, Any], candidate: Any, *,
                       now: float | None = None) -> dict[str, Any]:
    """Register a candidate version into the ledger.

    ``candidate`` carries ``tenant_id``, a ``spec`` (or flat spec
    fields), ``source`` or ``source_ref``, sandbox/eval proof
    (``sandbox``/``eval`` objects with ``passed``, or the
    ``sandbox_passed``/``eval_passed`` booleans) and optionally
    ``owner_override``. Registers only when both proofs passed
    (``verified``) or an owner override is recorded (labelled
    ``unverified``). Identical re-registration dedupes; the same
    tenant+name+version with different bytes is refused; an
    unverified record later re-registered with both proofs passing
    upgrades to ``verified`` (never the reverse). Appends receipts.
    Returns public/census/graph projections, never the source.
    """
    if not isinstance(candidate, dict):
        _fail("candidate_must_be_object", "candidate must be an object")
    unknown = sorted(set(candidate) - _CANDIDATE_FIELDS)
    if unknown:
        _fail("unknown_candidate_field",
              f"unknown candidate field(s): {', '.join(unknown)}")
    tenant_id = _principal("tenant_id", candidate.get("tenant_id"))
    owner_id = _principal("owner_id", candidate.get("owner_id"),
                          required=False)
    spec = _extract_spec(candidate)
    errors = validate_spec(spec)
    if errors:
        _fail("spec_gate_refused", "; ".join(errors))
    source = candidate.get("source")
    source_ref = candidate.get("source_ref")
    if source is not None and (not isinstance(source, str)
                               or not source.strip()):
        _fail("candidate_source_not_valid",
              "source must be a non-empty string")
    if source_ref is not None and (not isinstance(source_ref, str)
                                   or not source_ref.strip()):
        _fail("candidate_source_not_valid",
              "source_ref must be a non-empty string")
    if source is None and source_ref is None:
        _fail("candidate_source_required",
              "candidate needs source or source_ref to register")
    metadata = candidate.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        _fail("candidate_metadata_not_valid", "metadata must be an object")
    sandbox_ok, sandbox = _proof(candidate, "sandbox_passed", ("sandbox",))
    eval_ok, evaluation = _proof(candidate, "eval_passed",
                                 ("held_out_eval", "eval"))
    override = _override(candidate)
    if sandbox_ok and eval_ok:
        verification = "verified"
    elif override is not None:
        verification = "unverified"
    else:
        missing = [label for label, ok in
                   (("sandbox proof", sandbox_ok),
                    ("held-out eval", eval_ok)) if not ok]
        _fail("candidate_not_verified",
              " and ".join(missing) + " must pass, or an "
              "owner_override must be recorded (recorded as "
              "unverified, never as verification)")
    digest = spec_hash(spec)
    material = ("source\x00" + source) if source is not None \
        else ("source_ref\x00" + str(source_ref).strip())
    source_digest = hashlib.sha256(material.encode()).hexdigest()
    stamp = _now(now)
    lists = _lists(ledger)
    _check_chain(lists["receipts"])
    name, version = spec["name"].strip(), spec["version"].strip()
    existing = _find(lists["candidates"], tenant_id, name, version)
    if existing is not None:
        if existing.get("spec_hash") != digest \
                or existing.get("source_hash") != source_digest:
            _fail("candidate_version_conflict",
                  f"{name}@{version} already registered with "
                  "different bytes; bump the version (rug-pull defense)")
        upgraded = existing.get("verification") != "verified" \
            and verification == "verified"
        if upgraded:
            lists = _ensure(ledger)
            existing["verification"] = "verified"
            existing["sandbox"] = sandbox
            existing["eval"] = evaluation
            existing["updated_at"] = stamp
            append_receipt(lists["receipts"], stage="census_registered",
                           subject=f"{name}@{version}",
                           tenant_id=tenant_id,
                           details={"spec_hash": digest,
                                    "verification": "verified",
                                    "upgraded": True, "unknowns": 0})
        pins = _active_map(lists["deployments"])
        return {"created": False, "upgraded": upgraded,
                "verification": existing.get("verification"),
                "candidate": public_view(
                    existing, active=_is_active(existing, pins)),
                "census": census_entry(
                    existing, active=_is_active(existing, pins)),
                "graph": graph_entry(
                    existing, active=_is_active(existing, pins))}
    record = {
        "tenant_id": tenant_id,
        "owner_id": owner_id or None,
        "name": name,
        "version": version,
        "spec": spec,
        "spec_hash": digest,
        "source": source,
        "source_ref": source_ref.strip()
        if isinstance(source_ref, str) else None,
        "source_hash": source_digest,
        "sandbox": sandbox,
        "eval": evaluation,
        "owner_override": override,
        "verification": verification,
        "status": "registered",
        "need_id": spec.get("need_id") or candidate.get("need_id"),
        "metadata": _scrub(metadata) if metadata else {},
        "registered_at": stamp,
        "updated_at": stamp,
    }
    lists = _ensure(ledger)
    lists["candidates"].append(record)
    if override is not None and verification == "unverified":
        append_receipt(lists["receipts"], stage="owner_override",
                       subject=f"{name}@{version}", tenant_id=tenant_id,
                       details={"verification": "unverified",
                                "sandbox_passed": sandbox_ok,
                                "eval_passed": eval_ok,
                                "reason": override.get("reason")})
    append_receipt(lists["receipts"], stage="census_registered",
                   subject=f"{name}@{version}", tenant_id=tenant_id,
                   details={"spec_hash": digest,
                            "verification": verification, "unknowns": 0})
    append_receipt(lists["receipts"], stage="graph_composed",
                   subject=f"{name}@{version}", tenant_id=tenant_id,
                   details={"dimensions": list(GRAPH_DIMENSIONS),
                            "verification": verification})
    pins = _active_map(lists["deployments"])
    active = _is_active(record, pins)
    return {"created": True, "upgraded": False,
            "verification": verification,
            "candidate": public_view(record, active=active),
            "census": census_entry(record, active=active),
            "graph": graph_entry(record, active=active)}


def find_candidate(ledger: dict[str, Any], *, tenant_id: str, name: str,
                   version: str) -> dict[str, Any] | None:
    """Internal record copy (source included); never surface as-is."""
    tenant_id = _principal("tenant_id", tenant_id)
    lists = _lists(ledger)
    record = _find(lists["candidates"], tenant_id,
                   str(name).strip(), str(version).strip())
    return copy.deepcopy(record) if record is not None else None


def _deployment_view(pin: dict[str, Any],
                     verification: Any = None) -> dict[str, Any]:
    history = list(pin.get("history") or [])
    return {"name": pin.get("name"), "version": pin.get("version"),
            "active_version": pin.get("version"),
            "previous_version": history[-1] if history else None,
            "history": history, "verification": verification,
            "deployed_at": pin.get("deployed_at"),
            "updated_at": pin.get("updated_at"),
            "last_rollback": copy.deepcopy(pin.get("last_rollback"))}


def deploy(ledger: dict[str, Any], *, tenant_id: str, name: str,
           version: str, now: float | None = None) -> dict[str, Any]:
    """Pin ``version`` as the active version for tenant+name.

    The version must be registered in this tenant (verified, or
    owner-overridden unverified -- the owner deploys their own tool).
    Re-deploying the active version is an idempotent no-op; deploying
    another pushes the replaced version onto the rollback stack.
    Appends a ``deployed`` receipt on change.
    """
    tenant_id = _principal("tenant_id", tenant_id)
    name = _principal("name", name)
    version = _principal("version", version)
    stamp = _now(now)
    lists = _lists(ledger)
    _check_chain(lists["receipts"])
    record = _find(lists["candidates"], tenant_id, name, version)
    if record is None:
        _fail("candidate_not_found",
              f"no registered {name}@{version} in this tenant")
    pin = _pin(lists["deployments"], tenant_id, name)
    replaced = pin.get("version") if pin else None
    if pin is not None and replaced == version:
        return {"changed": False, "replaced_version": replaced,
                "deployment": _deployment_view(
                    pin, record.get("verification"))}
    lists = _ensure(ledger)
    if pin is None:
        pin = {"tenant_id": tenant_id, "name": name, "version": version,
               "history": [], "deployed_at": stamp, "updated_at": stamp,
               "last_rollback": None}
        lists["deployments"].append(pin)
    else:
        pin.setdefault("history", []).append(replaced)
        pin["version"] = version
        pin["deployed_at"] = stamp
        pin["updated_at"] = stamp
    append_receipt(lists["receipts"], stage="deployed",
                   subject=f"{name}@{version}", tenant_id=tenant_id,
                   details={"replaced_version": replaced,
                            "verification": record.get("verification")})
    return {"changed": True, "replaced_version": replaced,
            "deployment": _deployment_view(pin,
                                           record.get("verification"))}


def rollback(ledger: dict[str, Any], *, tenant_id: str, name: str,
             now: float | None = None) -> dict[str, Any]:
    """Restore the previously pinned version for tenant+name.

    Pops the rollback stack, so repeated rollbacks walk further back.
    Refuses by name when nothing is deployed or no previous version
    exists; the pin is untouched on refusal. Appends a
    ``rolled_back`` receipt.
    """
    tenant_id = _principal("tenant_id", tenant_id)
    name = _principal("name", name)
    stamp = _now(now)
    lists = _lists(ledger)
    _check_chain(lists["receipts"])
    pin = _pin(lists["deployments"], tenant_id, name)
    if pin is None:
        _fail("not_deployed", f"{name} has no active deployment "
              "in this tenant")
    current = pin.get("version")
    history = [v for v in (pin.get("history") or []) if v != current]
    if not history:
        _fail("no_previous_version",
              f"{name}@{current} has no previous version to roll "
              "back to")
    target = history[-1]
    record = _find(lists["candidates"], tenant_id, name, target)
    if record is None:
        _fail("rollback_target_missing",
              f"previous {name}@{target} is no longer registered "
              "in this tenant")
    lists = _ensure(ledger)
    pin["history"] = history[:-1]
    pin["version"] = target
    pin["deployed_at"] = stamp
    pin["updated_at"] = stamp
    pin["last_rollback"] = {"from_version": current,
                            "to_version": target, "at": stamp}
    append_receipt(lists["receipts"], stage="rolled_back",
                   subject=f"{name}@{target}", tenant_id=tenant_id,
                   details={"from_version": current,
                            "verification": record.get("verification")})
    return {"changed": True, "rolled_back_from": current,
            "version": target,
            "deployment": _deployment_view(pin,
                                           record.get("verification"))}


def get_deployment(ledger: dict[str, Any], *, tenant_id: str,
                   name: str) -> dict[str, Any] | None:
    """Public pin view for tenant+name (no tenant echo), or None."""
    tenant_id = _principal("tenant_id", tenant_id)
    lists = _lists(ledger)
    pin = _pin(lists["deployments"], tenant_id, str(name).strip())
    if pin is None:
        return None
    record = _find(lists["candidates"], tenant_id, pin.get("name"),
                   pin.get("version"))
    return _deployment_view(pin, record.get("verification")
                            if record else None)


def active_version(ledger: dict[str, Any], *, tenant_id: str,
                   name: str) -> str | None:
    """The pinned active version for tenant+name, or None."""
    pin = get_deployment(ledger, tenant_id=tenant_id, name=name)
    return pin["active_version"] if pin else None


def _scoped(ledger: dict[str, Any], tenant_id: str | None) \
        -> tuple[list, dict]:
    lists = _lists(ledger)
    records = [r for r in lists["candidates"]
               if tenant_id is None or r.get("tenant_id") == tenant_id]
    records.sort(key=lambda r: (str(r.get("name")),
                                _version_key(r.get("version")),
                                float(r.get("registered_at") or 0)))
    return records, _active_map(lists["deployments"])


def list_public_views(ledger: dict[str, Any], *,
                      tenant_id: str | None = None,
                      name: str | None = None,
                      verification: str | None = None,
                      limit: int = 20, offset: int = 0) -> dict[str, Any]:
    """Paged public views; no source or tenant/owner echo, ever.

    ``tenant_id`` scopes the listing but is never echoed back.
    """
    if tenant_id is not None:
        tenant_id = _principal("tenant_id", tenant_id)
    if verification is not None and verification not in VERIFICATIONS:
        _fail("verification_not_valid",
              "verification must be verified or unverified")
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            _fail(f"{label}_not_valid", f"{label} must be an integer")
    if limit < 1:
        _fail("limit_not_valid", "limit must be at least 1")
    if offset < 0:
        _fail("offset_not_valid", "offset must be at least 0")
    records, pins = _scoped(ledger, tenant_id)
    if name is not None:
        records = [r for r in records if r.get("name") == name.strip()]
    if verification is not None:
        records = [r for r in records
                   if r.get("verification") == verification]
    items = [public_view(r, active=_is_active(r, pins)) for r in records]
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def census_entries(ledger: dict[str, Any], *,
                   tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Census entries (six dimensions each), tenant never echoed."""
    if tenant_id is not None:
        tenant_id = _principal("tenant_id", tenant_id)
    records, pins = _scoped(ledger, tenant_id)
    return [census_entry(r, active=_is_active(r, pins)) for r in records]


def graph_entries(ledger: dict[str, Any], *,
                  tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Graph nodes (six dimensions each), tenant never echoed."""
    if tenant_id is not None:
        tenant_id = _principal("tenant_id", tenant_id)
    records, pins = _scoped(ledger, tenant_id)
    return [graph_entry(r, active=_is_active(r, pins)) for r in records]


__all__ = ["VERIFICATIONS", "active_version", "census_entries",
           "census_entry", "deploy", "find_candidate", "get_deployment",
           "graph_entries", "graph_entry", "list_public_views",
           "public_view", "register_candidate", "rollback"]
