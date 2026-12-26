"""Mutation oracle: prove tests can actually catch broken code.

Workshop invention (coding-system workshop 1). The system has a large
coding loop, patch/review machinery, lint and test runners -- but nothing
that asks whether a green test suite would notice if the code were wrong.
A test that passes against both correct and deliberately-broken code is
evidence of nothing; this module manufactures the broken variants.

Slice 1 is the pure, deterministic generator: given Python source text it
emits a bounded, de-duplicated list of single-point mutants (comparison
flips, boolean-operator swaps, arithmetic swaps, boolean-constant flips,
integer-constant nudges, return-value drops). Every mutant carries its
operator, source position, a stable content-hash id, and the full mutated
source, which is guaranteed to re-parse. No execution happens here: the
runner slice (sandboxed test execution per mutant, killed/survived
verdicts) composes on top, so this generator stays import-light and
side-effect free.

Honesty rules, matching the house style:
* unparseable source is a named refusal, never an empty success;
* garbage limits refuse by name instead of silently clamping;
* truncation at the cap is reported (``truncated`` + ``total_found``),
  never hidden;
* identical mutated sources are de-duplicated and counted.
"""

from __future__ import annotations

import ast
import copy
import hashlib
from typing import Any

__all__ = ["generate_mutants", "OPERATORS"]

OPERATORS = (
    "comparison_flip",
    "bool_op_swap",
    "arith_swap",
    "bool_const_flip",
    "int_const_nudge",
    "return_drop",
)

_DEFAULT_LIMIT = 64
_MAX_LIMIT = 512
_MAX_SOURCE_CHARS = 2_000_000

_CMP_FLIP: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.GtE,
    ast.LtE: ast.Gt,
    ast.Gt: ast.LtE,
    ast.GtE: ast.Lt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}

_ARITH_SWAP: dict[type[ast.operator], type[ast.operator]] = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
}


def _err(kind: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "error": kind, "detail": detail, "mutants": []}


def _sites(tree: ast.Module) -> list[tuple[str, ast.AST, Any]]:
    """Collect (operator, node, payload) mutation sites in source order."""
    sites: list[tuple[str, ast.AST, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for i, op in enumerate(node.ops):
                if type(op) in _CMP_FLIP:
                    sites.append(("comparison_flip", node, i))
        elif isinstance(node, ast.BoolOp):
            sites.append(("bool_op_swap", node, None))
        elif isinstance(node, ast.BinOp) and type(node.op) in _ARITH_SWAP:
            sites.append(("arith_swap", node, None))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            sites.append(("bool_const_flip", node, None))
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
        ):
            sites.append(("int_const_nudge", node, None))
        elif isinstance(node, ast.Return) and node.value is not None:
            # Dropping `return None` would be a no-op mutant.
            if not (
                isinstance(node.value, ast.Constant) and node.value.value is None
            ):
                sites.append(("return_drop", node, None))
    sites.sort(
        key=lambda s: (
            getattr(s[1], "lineno", 0),
            getattr(s[1], "col_offset", 0),
            s[0],
            -1 if s[2] is None else s[2],
        )
    )
    return sites


def _apply(tree: ast.Module, operator: str, target: ast.AST, payload: Any) -> None:
    """Mutate ``target`` (a node inside the copied ``tree``) in place."""
    if operator == "comparison_flip":
        assert isinstance(target, ast.Compare)
        target.ops[payload] = _CMP_FLIP[type(target.ops[payload])]()
    elif operator == "bool_op_swap":
        assert isinstance(target, ast.BoolOp)
        target.op = ast.Or() if isinstance(target.op, ast.And) else ast.And()
    elif operator == "arith_swap":
        assert isinstance(target, ast.BinOp)
        target.op = _ARITH_SWAP[type(target.op)]()
    elif operator == "bool_const_flip":
        assert isinstance(target, ast.Constant)
        target.value = not target.value
    elif operator == "int_const_nudge":
        assert isinstance(target, ast.Constant)
        target.value = target.value + 1
    elif operator == "return_drop":
        assert isinstance(target, ast.Return)
        target.value = ast.Constant(value=None)
    else:  # pragma: no cover - guarded by OPERATORS
        raise ValueError(operator)


def _node_at(tree: ast.Module, operator: str, lineno: int, col: int,
             payload: Any) -> ast.AST | None:
    """Find the matching site node inside a fresh copy of the tree."""
    for op, node, pay in _sites(tree):
        if (
            op == operator
            and getattr(node, "lineno", 0) == lineno
            and getattr(node, "col_offset", 0) == col
            and pay == payload
        ):
            return node
    return None


def generate_mutants(
    source: str,
    *,
    limit: int = _DEFAULT_LIMIT,
    operators: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Generate deterministic single-point mutants of ``source``.

    Returns ``{"ok": True, "mutants": [...], "total_found": N,
    "truncated": bool, "duplicates_dropped": D, "source_sha256": ...}``
    or a named refusal ``{"ok": False, "error": ..., "mutants": []}``.
    Each mutant: ``id`` (stable hash), ``operator``, ``lineno``, ``col``,
    ``description``, ``source`` (full mutated text, re-parses).
    """
    if not isinstance(source, str) or not source.strip():
        return _err("bad_input", "source must be a non-empty string")
    if len(source) > _MAX_SOURCE_CHARS:
        return _err("bad_input", f"source exceeds {_MAX_SOURCE_CHARS} chars")
    if isinstance(limit, bool) or not isinstance(limit, int):
        return _err("bad_input", "limit must be an int")
    if limit < 1 or limit > _MAX_LIMIT:
        return _err("bad_input", f"limit must be within 1..{_MAX_LIMIT}")
    if operators is not None:
        if not isinstance(operators, (tuple, list)) or not operators:
            return _err("bad_input", "operators must be a non-empty sequence")
        unknown = [o for o in operators if o not in OPERATORS]
        if unknown:
            return _err("bad_input", f"unknown operators: {unknown!r}")
        wanted = set(operators)
    else:
        wanted = set(OPERATORS)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return _err("unparseable_source", f"{exc.msg} at line {exc.lineno}")

    sites = [s for s in _sites(tree) if s[0] in wanted]
    mutants: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates = 0
    for operator, node, payload in sites:
        if len(mutants) >= limit:
            break
        lineno = getattr(node, "lineno", 0)
        col = getattr(node, "col_offset", 0)
        fresh = copy.deepcopy(tree)
        target = _node_at(fresh, operator, lineno, col, payload)
        if target is None:  # pragma: no cover - same-tree invariant
            continue
        _apply(fresh, operator, target, payload)
        ast.fix_missing_locations(fresh)
        try:
            mutated = ast.unparse(fresh)
            ast.parse(mutated)
        except (SyntaxError, ValueError):  # pragma: no cover - defensive
            continue
        digest = hashlib.sha256(mutated.encode("utf-8")).hexdigest()
        if digest in seen:
            duplicates += 1
            continue
        seen.add(digest)
        mutants.append(
            {
                "id": digest[:16],
                "operator": operator,
                "lineno": lineno,
                "col": col,
                "description": f"{operator} at line {lineno}",
                "source": mutated,
            }
        )
    return {
        "ok": True,
        "mutants": mutants,
        "total_found": len(sites),
        "truncated": len(sites) > len(mutants) + duplicates,
        "duplicates_dropped": duplicates,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
    }
