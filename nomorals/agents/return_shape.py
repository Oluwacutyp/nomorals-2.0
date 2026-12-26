"""Return-shape consistency ratchet (Workshop 47).

A function that returns a value on one path and bare ``return`` /
implicit ``None`` (falling off the end) on another forces every caller
to guess whether ``None`` is a real answer or a forgotten branch.
Declared ``Optional`` returns are fine; undeclared mixtures are the
bug shape.  Neighbouring organs do not cover this: ruff's selected
families (E/F/W/I/B/UP/SIM) contain no RET return-consistency rules,
``error_scan`` owns broad-except shapes, ``audit_repo`` owns insecure
patterns, and the type-contract work owns annotation coverage, not
whether the returns inside a body agree with each other.

Pure stdlib over ``path -> text``; target code is parsed, never
imported or executed.  One site per inconsistent function (plus a
separate tuple-arity site when literal tuple returns disagree).
Counted in the denominator, never flagged: all-value functions with
no fallthrough, procedures (bare/``None`` only), declared
``Optional``/``| None`` mixtures, explicit ``return None`` beside
values with no annotation (the Optional idiom spelled out), raise-only
bodies, and ``__new__`` value returns.  Unknown counted, never
guessed: unparseable files, ``@overload`` signatures, ellipsis/pass
stubs, and ``Any`` annotations.  Identities are
``path:qualname:kind`` (stable across line moves; redefinitions get an
occurrence suffix) so a baseline ratchets tighten-only.
"""

from __future__ import annotations

import ast
from collections import Counter

__all__ = ["scan_return_shape", "check_ratchet", "KINDS"]

KINDS = (
    "mixed_bare_value",
    "implicit_none_fallthrough",
    "annotated_bare_return",
    "annotated_none_return",
    "annotated_fallthrough",
    "value_in_none_annotated",
    "generator_value_return",
    "init_value_return",
    "mixed_tuple_arity",
)


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts[:-1] or name.startswith("test_") or name.endswith("_test.py")


def _annotation_kind(node):
    """'none' | 'optional' | 'value' | 'any' | None (no annotation)."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value.strip(), mode="eval").body
        except (SyntaxError, ValueError):
            return "any"
    if isinstance(node, ast.Constant) and node.value is None:
        return "none"
    if isinstance(node, ast.Name):
        if node.id in ("None", "NoneType"):
            return "none"
        if node.id == "Any":
            return "any"
        return "value"
    if isinstance(node, ast.Attribute):
        if node.attr in ("NoneType",):
            return "none"
        if node.attr == "Any":
            return "any"
        return "value"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = {_annotation_kind(node.left), _annotation_kind(node.right)}
        if "none" in sides:
            return "optional"
        if "any" in sides:
            return "any"
        return "value"
    if isinstance(node, ast.Subscript):
        base = node.value
        base_name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
        if base_name == "Optional":
            return "optional"
        if base_name == "Union":
            elts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            kinds = {_annotation_kind(e) for e in elts}
            if "none" in kinds:
                return "optional"
            if "any" in kinds:
                return "any"
        return "value"
    return "value"


def _has_break(stmts) -> bool:
    stack = list(stmts)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Break):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                             ast.Lambda, ast.For, ast.AsyncFor, ast.While)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _is_exit_call(stmt) -> bool:
    if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
        return False
    func = stmt.value.func
    return (isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and ((func.value.id == "sys" and func.attr == "exit")
                 or (func.value.id == "os" and func.attr == "_exit")))


def _block_exits(stmts) -> bool:
    return any(_stmt_exits(s) for s in stmts)


def _stmt_exits(stmt) -> bool:
    if isinstance(stmt, (ast.Return, ast.Raise)):
        return True
    if _is_exit_call(stmt):
        return True
    if isinstance(stmt, ast.If):
        return bool(stmt.orelse) and _block_exits(stmt.body) and _block_exits(stmt.orelse)
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return _block_exits(stmt.body)
    if isinstance(stmt, ast.Try) or (hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)):
        if stmt.finalbody and _block_exits(stmt.finalbody):
            return True
        return (_block_exits(stmt.body)
                and all(_block_exits(h.body) for h in stmt.handlers)
                and (not stmt.orelse or _block_exits(stmt.orelse)))
    if isinstance(stmt, ast.While):
        return (isinstance(stmt.test, ast.Constant) and stmt.test.value is True
                and not _has_break(stmt.body))
    if isinstance(stmt, ast.Match):
        has_wild = any(
            isinstance(c.pattern, ast.MatchAs) and c.pattern.pattern is None
            for c in stmt.cases)
        return has_wild and all(_block_exits(c.body) for c in stmt.cases)
    return False


def _own_nodes(func):
    """Return/Yield nodes belonging to func, not nested scopes."""
    returns, yields = [], []
    stack = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Return):
            returns.append(node)
        elif isinstance(node, (ast.Yield, ast.YieldFrom)):
            yields.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return returns, yields


def _decorator_names(func):
    names = set()
    for dec in func.decorator_list:
        node = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def _is_stub(func) -> bool:
    body = [s for s in func.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                    and isinstance(s.value.value, str))]
    if len(body) != 1:
        return False
    stmt = body[0]
    return (isinstance(stmt, ast.Pass)
            or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
                and stmt.value.value is Ellipsis))


def _classify(func, qualname):
    """(kind|None, detail dict, unknown_reason|None, extra_kinds)."""
    returns, yields = _own_nodes(func)
    value = [r for r in returns if r.value is not None
             and not (isinstance(r.value, ast.Constant) and r.value.value is None)]
    explicit_none = [r for r in returns if r.value is not None
                     and isinstance(r.value, ast.Constant) and r.value.value is None]
    bare = [r for r in returns if r.value is None]
    fallthrough = not _block_exits(func.body)
    ann = _annotation_kind(func.returns)
    detail = {"value_returns": len(value), "bare_returns": len(bare),
              "explicit_none_returns": len(explicit_none),
              "fallthrough": fallthrough, "annotation": ann or "none_declared",
              "generator": bool(yields)}
    extra = []
    arities = {len(r.value.elts) for r in value
               if isinstance(r.value, ast.Tuple)
               and not any(isinstance(e, ast.Starred) for e in r.value.elts)}
    tuple_returns = sum(1 for r in value if isinstance(r.value, ast.Tuple))
    if len(arities) > 1 and tuple_returns == len(value):
        extra.append("mixed_tuple_arity")
    if "overload" in _decorator_names(func):
        return None, detail, "overload_signature", []
    if _is_stub(func):
        return None, detail, "stub_body", []
    if ann == "any":
        detail["annotation"] = "any"
    name = func.name
    if name == "__init__" and value:
        return "init_value_return", detail, None, extra
    if yields and value:
        return "generator_value_return", detail, None, extra
    if ann == "none" and value:
        return "value_in_none_annotated", detail, None, extra
    if ann == "optional":
        return None, detail, None, extra
    if ann == "value":
        if bare:
            return "annotated_bare_return", detail, None, extra
        if explicit_none:
            return "annotated_none_return", detail, None, extra
        if fallthrough:
            return "annotated_fallthrough", detail, None, extra
        return None, detail, None, extra
    # No annotation (or Any): generic consistency only.  Explicit
    # ``return None`` beside values is the Optional idiom: counted safe.
    if value and bare:
        return "mixed_bare_value", detail, None, extra
    if value and fallthrough and not explicit_none:
        return "implicit_none_fallthrough", detail, None, extra
    return None, detail, None, extra


def scan_return_shape(sources, *, exempt_tests=False, exclusions=()):
    """Scan ``{path: text}`` for inconsistent return shapes.

    Verdicts: ``bad_input`` / ``no_sources`` / ``unknown`` (parse
    failures or everything exempt) / ``no_functions`` (never clean) /
    ``inconsistent`` / ``consistent``.
    """
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"ok": False, "verdict": "bad_input", "sites": [],
                "detail": "sources must be a dict of path -> text"}
    if isinstance(exclusions, str) or not hasattr(exclusions, "__iter__"):
        return {"ok": False, "verdict": "bad_input", "sites": [],
                "detail": "exclusions must be an iterable of paths"}
    exclusions = list(exclusions)
    if any(not isinstance(e, str) for e in exclusions):
        return {"ok": False, "verdict": "bad_input", "sites": [],
                "detail": "exclusions must be paths (strings)"}
    if not sources:
        return {"ok": False, "verdict": "no_sources", "sites": [],
                "detail": "no sources supplied; absence of input is not clean"}
    excluded = set(exclusions)
    sites, unknown, exempt = [], [], []
    functions = 0
    seen_qual = Counter()
    for path in sorted(sources):
        if path in excluded:
            exempt.append(path)
            continue
        if exempt_tests and _is_test_path(path):
            exempt.append(path)
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError) as exc:
            unknown.append({"path": path, "reason": "parse_error",
                            "detail": str(exc)[:120]})
            continue

        def walk(node, prefix):
            nonlocal functions
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    walk(child, prefix + child.name + ".")
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = prefix + child.name
                    functions += 1
                    kind, detail, unknown_reason, extra = _classify(child, qual)
                    if unknown_reason:
                        unknown.append({"path": path, "qualname": qual,
                                        "reason": unknown_reason})
                    for k in ([kind] if kind else []) + extra:
                        seen_qual[(path, qual, k)] += 1
                        occ = seen_qual[(path, qual, k)]
                        identity = f"{path}:{qual}:{k}"
                        if occ > 1:
                            identity += f"#{occ}"
                        sites.append({"identity": identity, "kind": k,
                                      "path": path, "qualname": qual,
                                      "line": child.lineno, **detail})
                    walk(child, qual + ".")
                else:
                    walk(child, prefix)

        walk(tree, "")
    unused = sorted(excluded - set(exempt))
    by_kind = dict(Counter(s["kind"] for s in sites))
    base = {"sites": sites, "by_kind": by_kind, "functions": functions,
            "unknown": unknown, "exempt": sorted(exempt),
            "unused_exclusions": unused,
            "denominator": {"functions": functions, "unknown": len(unknown),
                            "exempt_files": len(exempt)}}
    if unknown and functions == 0:
        return {"ok": False, "verdict": "unknown", **base,
                "detail": "nothing classifiable; unknown is not clean"}
    if functions == 0:
        verdict = "unknown" if exempt else "no_functions"
        return {"ok": False, "verdict": verdict, **base,
                "detail": "no functions scanned; empty is never clean"}
    if sites:
        return {"ok": False, "verdict": "inconsistent", **base,
                "detail": f"{len(sites)} inconsistent return site(s) "
                          f"across {functions} function(s)"}
    if unknown:
        return {"ok": False, "verdict": "unknown", **base,
                "detail": "no sites, but unknowns remain; not clean"}
    return {"ok": True, "verdict": "consistent", **base,
            "detail": f"all {functions} function(s) return consistently"}


def check_ratchet(baseline, scan):
    """Tighten-only ratchet: new identities regress even if total falls."""
    if isinstance(baseline, dict):
        baseline = baseline.get("identities")
    if (not isinstance(baseline, (list, tuple, set))
            or any(not isinstance(b, str) for b in baseline)):
        return {"ok": False, "verdict": "bad_input",
                "detail": "baseline must be a list of identities or "
                          "{'identities': [...]}"}
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"ok": False, "verdict": "bad_input",
                "detail": "scan must be a scan_return_shape result"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources", "no_functions"):
        return {"ok": False, "verdict": "unknown",
                "detail": "an unknown/empty scan cannot pass a ratchet"}
    base_set = set(baseline)
    current = {s["identity"] for s in scan["sites"]}
    new = sorted(current - base_set)
    stale = sorted(base_set - current)
    if new:
        return {"ok": False, "verdict": "regression", "new": new,
                "stale": stale, "baseline_total": len(base_set),
                "current_total": len(current),
                "detail": f"{len(new)} new return-shape site(s); "
                          "falling totals do not hide new identities"}
    return {"ok": True, "verdict": "ratchet_ok", "new": [], "stale": stale,
            "baseline_total": len(base_set), "current_total": len(current),
            "detail": "no new sites; stale entries may be tightened away"}
