"""Self-assignment ratchet (Workshop 84, pure slice).

Statically judges assignment sites whose value is provably the target
itself: ``x = x`` (a no-op that also silently makes ``x`` local in a
function, shadowing any global), ``obj.attr = obj.attr`` and
``d[key] = d[key]`` (getter+setter round-trips that are usually a
mistyped source name), tuple-unpack components (``a, b = a, c`` keeps
``a`` while changing ``b``), chained targets (``x = y = x``), annotated
assignments and walrus assignments (``(x := x)``).  Ruff is configured
without the PLR family, and no existing organ judges the self-assignment
contract; a genuine swap (``a, b = b, a``) is counted safe beside the
findings, never flagged.

Pure stdlib over a path -> text mapping, parse only, never executes the
scanned source.  Attribute/subscript sites are only judged when the
base and slice are provably pure (names, attribute chains, constants,
tuples thereof): ``get_obj().x = get_obj().x`` may touch two objects,
so identical-but-impure shapes are ``unknown``, never guessed.
Augmented identity assignments (``x += 0``) are a named residual,
counted not judged: their meaning depends on the runtime type.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("self_assign_name", "self_assign_attribute",
         "self_assign_subscript", "self_assign_component",
         "self_assign_walrus")


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _pure(node):
    """Provably side-effect-free shape: names, attribute chains over a
    pure base, subscripts with a pure slice, constants, tuples/lists/
    sets of pure items, signed numeric constants, pure slices."""
    if isinstance(node, (ast.Name, ast.Constant)):
        return True
    if isinstance(node, ast.Attribute):
        return _pure(node.value)
    if isinstance(node, ast.Subscript):
        return _pure(node.value) and _pure(node.slice)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_pure(e) for e in node.elts)
    if isinstance(node, ast.UnaryOp) and \
            isinstance(node.op, (ast.USub, ast.UAdd)):
        return isinstance(node.operand, ast.Constant) and \
            isinstance(node.operand.value, (int, float))
    if isinstance(node, ast.Slice):
        return all(p is None or _pure(p)
                   for p in (node.lower, node.upper, node.step))
    return False


def _shape(node):
    """Structural key ignoring Load/Store context (a target and its
    value spelling differ only in ctx)."""
    if isinstance(node, ast.AST):
        fields = tuple((name, _shape(value))
                       for name, value in ast.iter_fields(node)
                       if name != "ctx")
        return (type(node).__name__, fields)
    if isinstance(node, list):
        return tuple(_shape(item) for item in node)
    return node


def _same(a, b):
    return _shape(a) == _shape(b)


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _target_detail(target):
    dotted = _dotted(target)
    if dotted is not None:
        return "target=%s" % dotted
    if isinstance(target, ast.Subscript):
        base = _dotted(target.value) or "subscript"
        return "target=%s[...] slice_type=%s" % (
            base, type(target.slice).__name__)
    return "target=%s" % type(target).__name__


def _judge_pair(target, value, component):
    """(state, kind): state is 'finding', 'safe' or 'unknown' for one
    target/value pair.  ``component`` marks unpack/chained positions."""
    if isinstance(target, ast.Name):
        if isinstance(value, ast.Name) and value.id == target.id:
            kind = "self_assign_component" if component \
                else "self_assign_name"
            return "finding", kind
        return "safe", None
    if isinstance(target, ast.Attribute):
        if isinstance(value, ast.Attribute) and _same(target, value):
            if _pure(target):
                kind = "self_assign_component" if component \
                    else "self_assign_attribute"
                return "finding", kind
            return "unknown", "impure_attribute_base"
        return "safe", None
    if isinstance(target, ast.Subscript):
        if isinstance(value, ast.Subscript) and _same(target, value):
            if _pure(target):
                kind = "self_assign_component" if component \
                    else "self_assign_subscript"
                return "finding", kind
            return "unknown", "impure_subscript"
        return "safe", None
    if isinstance(target, (ast.Tuple, ast.List)):
        findings, unknown = _judge_unpack(target, value)
        if findings:
            return "finding", findings
        if unknown:
            return "unknown", unknown
        return "safe", None
    return "safe", None


def _judge_unpack(target, value):
    """Returns ([(kind, target), ...], unknown_reason_or_None);
    findings and an unknown component can coexist, neither is dropped."""
    if not isinstance(value, (ast.Tuple, ast.List)):
        return [], None
    if any(isinstance(e, ast.Starred) for e in target.elts):
        names = {n.id for n in ast.walk(target)
                 if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        value_names = {n.id for n in ast.walk(value)
                       if isinstance(n, ast.Name)}
        if names & value_names:
            return [], "starred_unpack"
        return [], None
    if len(target.elts) != len(value.elts):
        return [], "unpack_arity_mismatch"
    findings, unknown = [], None
    for t_elt, v_elt in zip(target.elts, value.elts):
        if isinstance(t_elt, (ast.Tuple, ast.List)):
            sub_findings, sub_unknown = _judge_unpack(t_elt, v_elt)
            findings.extend(sub_findings)
            unknown = unknown or sub_unknown
            continue
        state, kind = _judge_pair(t_elt, v_elt, component=True)
        if state == "finding":
            findings.append((kind, t_elt))
        elif state == "unknown":
            unknown = kind
    return findings, unknown


def _is_swap(target, value):
    if not (isinstance(target, (ast.Tuple, ast.List))
            and isinstance(value, (ast.Tuple, ast.List))):
        return False
    t = [e.id for e in target.elts if isinstance(e, ast.Name)]
    v = [e.id for e in value.elts if isinstance(e, ast.Name)]
    return len(t) == len(target.elts) == len(v) == len(value.elts) \
        and sorted(t) == sorted(v) and t != v


def _collect_sites(tree):
    """(qualname, node) for Assign/AnnAssign/NamedExpr/AugAssign sites,
    in source order, qualname tracking class/function nesting."""
    out = []

    def visit(node, qual):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            qual = qual + "." + node.name if qual else node.name
        elif isinstance(node, ast.Lambda):
            qual = qual + ".<lambda>" if qual else "<lambda>"
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.NamedExpr)) \
                or (isinstance(node, ast.AnnAssign)
                    and node.value is not None):
            out.append((qual, node))
        for child in ast.iter_child_nodes(node):
            visit(child, qual)

    visit(tree, "")
    out.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return out


def scan_sources(sources, *, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "detail": "sources must be path->text"}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "counts": {}, "denominator": 0}
    exclusions = tuple(exclusions or ())
    findings, unknown = [], []
    counts = {"sites": 0, "judged": 0, "safe": 0, "swaps": 0,
              "augassign_not_judged": 0, "test_exempt": 0, "excluded": 0}
    used_exclusions = set()

    for path in sorted(sources):
        if path in exclusions:
            counts["excluded"] += 1
            used_exclusions.add(path)
            continue
        if exempt_tests and _is_test_path(path):
            counts["test_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown.append({"path": path, "qualname": None,
                            "reason": "parse_error"})
            continue
        seen = {}

        def emit(qual, kind, detail):
            occurrence = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occurrence + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occurrence}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity})

        for qual, node in _collect_sites(tree):
            if isinstance(node, ast.AugAssign):
                counts["augassign_not_judged"] += 1
                continue
            counts["sites"] += 1
            if isinstance(node, ast.NamedExpr):
                targets, value, walrus = [node.target], node.value, True
            elif isinstance(node, ast.AnnAssign):
                targets, value, walrus = [node.target], node.value, False
            else:
                targets, value, walrus = node.targets, node.value, False
            chained = len(targets) > 1
            site_findings, site_unknown = [], None
            for target in targets:
                if isinstance(target, (ast.Tuple, ast.List)):
                    if _is_swap(target, value):
                        counts["swaps"] += 1
                    sub_findings, sub_unknown = _judge_unpack(target, value)
                    site_findings.extend(sub_findings)
                    site_unknown = site_unknown or sub_unknown
                    continue
                state, kind = _judge_pair(target, value,
                                          component=chained)
                if state == "finding":
                    if walrus:
                        kind = "self_assign_walrus"
                    site_findings.append((kind, target))
                elif state == "unknown":
                    site_unknown = kind
            if site_findings:
                counts["judged"] += 1
                for kind, target in site_findings:
                    detail = _target_detail(target)
                    if chained:
                        detail += " chained=1"
                    emit(qual, kind, detail)
                if site_unknown:
                    unknown.append({"path": path, "qualname": qual or None,
                                    "reason": site_unknown})
            elif site_unknown:
                unknown.append({"path": path, "qualname": qual or None,
                                "reason": site_unknown})
            else:
                counts["judged"] += 1
                counts["safe"] += 1

    unused = [e for e in exclusions if e not in used_exclusions]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"  # nothing judged: never clean
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "counts": counts, "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a regression,
    even when the total falls.  An unknown scan can never pass."""
    if not isinstance(scan, dict) or "findings" not in scan \
            or not isinstance(baseline_identities, (list, tuple, set, frozenset)):
        return {"verdict": "bad_input"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources", "no_sites"):
        return {"verdict": "unknown", "detail": scan.get("verdict")}
    baseline = set(baseline_identities)
    current = {f["identity"] for f in scan["findings"]}
    new = sorted(current - baseline)
    if new:
        return {"verdict": "regression", "new_identities": new,
                "current": len(current), "baseline": len(baseline)}
    return {"verdict": "ok", "current": len(current),
            "baseline": len(baseline),
            "removed": len(baseline - current)}
