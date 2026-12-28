"""Tool-birth spec gate: manifest + six graph dimensions, zero unknowns.

Before any code, a born tool declares its manifest and all six graph
dimensions up front -- inputs, outputs, cost, latency, idempotency,
surfaces -- so it arrives with zero unknowns and never pushes the
census unknown ratchet up. A dimension left ``"unknown"``, blank or
missing is refused by name. The spec also states tenant scoping and
its own tap-walk: how the owner proves it on a phone in under a
minute. No category whitelist and no content judgement: any tool may
be specified; the gate checks completeness and honesty of types
only (owner sovereignty / anti-hijack / reliability).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

from .effects import EFFECT_FIELDS, validate_effects

GRAPH_DIMENSIONS = ("inputs", "outputs", "cost", "latency",
                    "idempotency", "surfaces")
_MANIFEST_FIELDS = ("name", "version", "description", "tenant_scope",
                    "tap_walk")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+([-.+][0-9A-Za-z.-]+)?$")
_UNKNOWN_WORDS = {"unknown", "tbd", "todo", "none", "null", "?"}


def _is_unknown(value: Any) -> bool:
    return (value is None
            or (isinstance(value, str)
                and value.strip().lower() in _UNKNOWN_WORDS | {""}))


def _str_list(label: str, value: Any, errors: list[str]) -> None:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        errors.append(f"{label} must be a list of non-empty strings")
        return
    if not value or any(not isinstance(v, str) or not v.strip()
                        or _is_unknown(v) for v in value):
        errors.append(f"{label} must be a list of non-empty strings")


def _nonneg_number(label: str, value: Any, errors: list[str]) -> None:
    # Falsy zero is a real declared value (free / instant), kept.
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0:
        errors.append(f"{label} must be a finite number >= 0")


def validate_spec(spec: Any) -> list[str]:
    """Return named refusal reasons; empty means the gate passes."""
    if not isinstance(spec, dict):
        return ["spec must be an object"]
    errors: list[str] = []
    allowed = set(_MANIFEST_FIELDS) | set(GRAPH_DIMENSIONS) | {
        "state_store", "need_id"} | set(EFFECT_FIELDS)
    for key in sorted(set(spec) - allowed):
        errors.append(f"unknown spec field: {key}")
    name = spec.get("name")
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name.strip()):
        errors.append("name must be a lowercase domain name")
    version = spec.get("version")
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version.strip()):
        errors.append("version must be a semantic version")
    for field in ("description", "tenant_scope"):
        if _is_unknown(spec.get(field)) \
                or not isinstance(spec.get(field), str):
            errors.append(f"{field} is required")
    tap_walk = spec.get("tap_walk")
    if isinstance(tap_walk, (list, tuple)):
        _str_list("tap_walk", tap_walk, errors)
    elif _is_unknown(tap_walk) or not isinstance(tap_walk, str):
        errors.append("tap_walk is required: how the owner proves it "
                      "on a phone in under a minute")
    if "state_store" in spec and spec["state_store"] is not None \
            and not isinstance(spec["state_store"], str):
        errors.append("state_store must be a string")
    if "need_id" in spec and spec["need_id"] is not None \
            and not isinstance(spec["need_id"], str):
        errors.append("need_id must be a string")
    for dimension in GRAPH_DIMENSIONS:
        if dimension not in spec or _is_unknown(spec.get(dimension)):
            errors.append(f"graph dimension {dimension} is unknown; "
                          "a born tool arrives with zero unknowns")
    if "inputs" in spec and not _is_unknown(spec["inputs"]):
        _str_list("inputs", spec["inputs"], errors)
    if "outputs" in spec and not _is_unknown(spec["outputs"]):
        _str_list("outputs", spec["outputs"], errors)
    if "surfaces" in spec and not _is_unknown(spec["surfaces"]):
        _str_list("surfaces", spec["surfaces"], errors)
    if "cost" in spec and not _is_unknown(spec["cost"]):
        cost = spec["cost"]
        if isinstance(cost, dict):
            if "estimate" not in cost:
                errors.append("cost.estimate is required")
            else:
                _nonneg_number("cost.estimate", cost["estimate"], errors)
            if "unit" in cost and not isinstance(cost["unit"], str):
                errors.append("cost.unit must be a string")
        else:
            _nonneg_number("cost", cost, errors)
    if "latency" in spec and not _is_unknown(spec["latency"]):
        latency = spec["latency"]
        if isinstance(latency, dict):
            if "budget_ms" not in latency:
                errors.append("latency.budget_ms is required")
            else:
                _nonneg_number("latency.budget_ms",
                               latency["budget_ms"], errors)
        else:
            _nonneg_number("latency", latency, errors)
    errors.extend(validate_effects(spec))
    if ("idempotency" in spec and not _is_unknown(spec["idempotency"])
            and not isinstance(spec["idempotency"], bool)):
        errors.append("idempotency must be a boolean")
    return errors


def spec_hash(spec: dict[str, Any]) -> str:
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"),
                           default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


__all__ = ["GRAPH_DIMENSIONS", "spec_hash", "validate_spec"]
