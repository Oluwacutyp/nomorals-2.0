"""Payload-contract validator (wave 62, schema_or_contract_drift).

One validator for cross-department message payloads, instead of
per-store shape checks reinvented at each seam.  A contract names
its fields (type, required, enum, numeric bounds, nested contract,
list item contract); validation returns every drift found, named
by path — missing field, wrong type, unknown field, enum escape —
so a drifted payload is refused loudly at the seam, never parsed
as empty or silently coerced.  Clean payloads pass untouched:
validation never mutates, never over-blocks a conforming message.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = ["Contract", "Field", "ContractError", "validate_payload",
           "require_payload"]

_TYPES: dict[str, type | tuple[type, ...]] = {
    "str": str, "int": int, "float": (int, float), "bool": bool,
    "dict": dict, "list": list, "any": object,
}


@dataclass(frozen=True)
class Field:
    type: str = "any"
    required: bool = True
    enum: tuple[Any, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    contract: "Contract | None" = None      # nested dict contract
    item: "Field | None" = None             # list item spec
    allow_empty: bool = True


@dataclass(frozen=True)
class Contract:
    name: str
    fields: dict[str, Field] = field(default_factory=dict)
    allow_unknown: bool = False


class ContractError(ValueError):
    """A payload drifted from its contract; ``errors`` names each."""

    def __init__(self, contract: str, errors: list[str]) -> None:
        self.contract = contract
        self.errors = errors
        super().__init__(
            f"payload drifted from contract {contract!r}: "
            + "; ".join(errors))


def _check_value(spec: Field, value: Any, path: str,
                 errors: list[str]) -> None:
    if value is None:
        if spec.required:
            errors.append(f"{path}: null for required field")
        return
    # bool is an int subclass; a bool never satisfies int/float.
    if spec.type in ("int", "float") and isinstance(value, bool):
        errors.append(f"{path}: bool is not {spec.type}")
        return
    expected = _TYPES.get(spec.type, object)
    if not isinstance(value, expected):
        errors.append(
            f"{path}: {type(value).__name__} is not {spec.type}")
        return
    if spec.type == "str" and not spec.allow_empty and not value.strip():
        errors.append(f"{path}: empty string")
    if spec.enum and value not in spec.enum:
        errors.append(f"{path}: {value!r} not in {list(spec.enum)}")
    if spec.min_value is not None and isinstance(value, (int, float)) \
            and value < spec.min_value:
        errors.append(f"{path}: {value} below {spec.min_value}")
    if spec.max_value is not None and isinstance(value, (int, float)) \
            and value > spec.max_value:
        errors.append(f"{path}: {value} above {spec.max_value}")
    if spec.contract is not None and isinstance(value, dict):
        errors.extend(_validate(spec.contract, value, path))
    if spec.item is not None and isinstance(value, list):
        for i, entry in enumerate(value):
            _check_value(spec.item, entry, f"{path}[{i}]", errors)


def _validate(contract: Contract, payload: Any,
              path: str) -> list[str]:
    if not isinstance(payload, dict):
        return [f"{path or contract.name}: "
                f"{type(payload).__name__} is not a dict payload"]
    errors: list[str] = []
    for name, spec in contract.fields.items():
        field_path = f"{path}.{name}" if path else name
        if name not in payload:
            if spec.required:
                errors.append(f"{field_path}: missing required field")
            continue
        _check_value(spec, payload[name], field_path, errors)
    if not contract.allow_unknown:
        for name in payload:
            if name not in contract.fields:
                field_path = f"{path}.{name}" if path else str(name)
                errors.append(f"{field_path}: unknown field")
    return errors


def validate_payload(contract: Contract, payload: Any) -> list[str]:
    """Every drift in ``payload`` vs ``contract`` ([] = conforming)."""
    return _validate(contract, payload, "")


def require_payload(contract: Contract, payload: Any) -> Any:
    """Return ``payload`` unchanged, or raise :class:`ContractError`
    naming every drift.  The seam guard callers actually wire."""
    errors = validate_payload(contract, payload)
    if errors:
        raise ContractError(contract.name, errors)
    return payload
