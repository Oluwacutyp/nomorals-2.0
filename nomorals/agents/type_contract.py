"""Type-contract annotation ratchet (pure slice, workshop 7).

Scoped novelty: no mypy/pyright/typecheck organ found in full tree
main 2a46fcb9 (9,940 entries), pyproject, CI workflows, or 507 open
PR titles/branches at audit time. This is NOT a type checker: it
ratchets annotation coverage of public functions so contracts cannot
silently erode. `Any` is counted weak, never as a real contract.
No I/O, no execution, no wiring, no census move.
"""
from __future__ import annotations
import ast
from typing import Any

def _bad(field, msg): return {"ok": False, "kind": "bad_input", "field": field, "error": msg}

def _is_any(node):
    return isinstance(node, ast.Name) and node.id == "Any" or \
        isinstance(node, ast.Attribute) and node.attr == "Any"

def scan_sources(sources):
    if not isinstance(sources, dict) or not sources:
        return _bad("sources", "sources must be a non-empty {path: source} dict")
    rows, parse_errors = [], []
    for path in sorted(sources):
        src = sources[path]
        if not isinstance(path, str) or not path or not isinstance(src, str):
            return _bad("sources", f"path/source must be strings: {path!r}")
        try: tree = ast.parse(src)
        except SyntaxError as e:
            parse_errors.append({"path": path, "error": f"{e.msg} line {e.lineno}"}); continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
            if node.name.startswith("_"): continue
            args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
            if node.args.vararg: args.append(node.args.vararg)
            if node.args.kwarg: args.append(node.args.kwarg)
            args = [a for a in args if a.arg not in ("self", "cls")]
            unann = [a.arg for a in args if a.annotation is None]
            weak = [a.arg for a in args if a.annotation is not None and _is_any(a.annotation)]
            ret_missing = node.returns is None
            ret_weak = node.returns is not None and _is_any(node.returns)
            slots = len(args) + 1
            filled = slots - len(unann) - (1 if ret_missing else 0)
            rows.append({"path": path, "function": node.name, "line": node.lineno,
                         "slots": slots, "filled": filled,
                         "unannotated": unann, "weak_any": weak,
                         "return_missing": ret_missing, "return_weak_any": ret_weak,
                         "fully_annotated": filled == slots and not weak and not ret_weak})
    if parse_errors:
        return {"ok": False, "kind": "unknown", "parse_errors": parse_errors,
                "error": "unparseable source(s); coverage not claimed"}
    if not rows:
        return {"ok": False, "kind": "empty", "error": "no public functions found; not a pass"}
    slots = sum(r["slots"] for r in rows); filled = sum(r["filled"] for r in rows)
    return {"ok": True, "functions": len(rows), "slots": slots, "filled": filled,
            "coverage": filled / slots,
            "fully_annotated": sum(r["fully_annotated"] for r in rows),
            "weak_any_slots": sum(len(r["weak_any"]) + r["return_weak_any"] for r in rows),
            "unannotated": sorted([f"{r['path']}:{r['function']}.{p}" for r in rows for p in r["unannotated"]]
                           + [f"{r['path']}:{r['function']}->return" for r in rows if r["return_missing"]]),
            "rows": rows}

def ratchet_verdict(scan, baseline):
    """baseline: {coverage: float, unannotated: [names]} from a prior scan.
    Coverage may only rise; new unannotated slots are named regressions
    even if coverage rises elsewhere (denominator honesty)."""
    if not isinstance(scan, dict) or not scan.get("ok"):
        return _bad("scan", "scan must be a successful scan_sources result")
    if not isinstance(baseline, dict): return _bad("baseline", "baseline must be a dict")
    cov, unann = baseline.get("coverage"), baseline.get("unannotated")
    if isinstance(cov, bool) or not isinstance(cov, (int, float)) or not 0 <= cov <= 1:
        return _bad("baseline.coverage", "coverage must be a number in [0,1]")
    if not isinstance(unann, list) or not all(isinstance(x, str) for x in unann):
        return _bad("baseline.unannotated", "unannotated must be a list of names")
    new = sorted(set(scan["unannotated"]) - set(unann))
    fixed = sorted(set(unann) - set(scan["unannotated"]))
    regressed = bool(new) or scan["coverage"] < cov - 1e-12
    return {"ok": True, "verdict": "regressed" if regressed else
            ("improved" if fixed or scan["coverage"] > cov + 1e-12 else "held"),
            "coverage": scan["coverage"], "baseline_coverage": cov,
            "new_unannotated": new, "fixed": fixed,
            "weak_any_slots": scan["weak_any_slots"]}
