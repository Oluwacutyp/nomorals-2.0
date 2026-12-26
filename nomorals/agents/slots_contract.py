"""Slots-contract ratchet (Workshop 83, pure slice).

Statically judges provable ``__slots__`` declarations: duplicate slot
names (including the ``__dict__``/``__weakref__`` duplicates CPython
rejects), slot names conflicting with a class variable or method in the
same class body (``ValueError`` at class creation), non-string slot
items (``TypeError``), slot strings that are not identifiers
(``TypeError``), a non-iterable literal ``__slots__`` value, a subclass
redeclaring a same-source base class's slot (a second descriptor that
shadows the base one), and multiple ``__slots__`` assignments in one
class body (all but the last are dead).  Pulse-slot scheduling organs
judge a different surface; no existing organ judges the ``__slots__``
contract.

Pure stdlib over a path -> text mapping, parse only, never executes the
scanned source.  A class is only judged when its ``__slots__`` value is
provable: a str literal (CPython treats it as ONE slot name), or a
tuple/list/set literal of literal items.  A wholly dynamic value is
counted ``dynamic_skipped``, never guessed safe, and an all-dynamic
scan is ``unknown``, never clean; a partially literal value is
``unknown``.  Deliberate ``__dict__``/``__weakref__`` slots and
name-mangled private slots are counted beside the findings, not
flagged.  Classes without ``__slots__`` are not sites.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("duplicate_slot", "slot_conflicts_class_variable",
         "non_string_slot", "invalid_slot_identifier",
         "slots_not_iterable", "redeclared_base_slot",
         "multiple_slots_assignment")

_SPECIAL = ("__dict__", "__weakref__")


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _slots_assignments(class_node):
    """Direct __slots__ assignments in a class body, in order."""
    values = []
    for stmt in class_node.body:
        target = value = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        if isinstance(target, ast.Name) and target.id == "__slots__":
            values.append(value)
    return values


def _class_body_names(class_node):
    """Names bound directly in the class body (annotated-only excluded:
    ``x: int`` beside ``__slots__ = ("x",)`` is legal)."""
    names = set()
    for stmt in class_node.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            names.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                for node in ast.walk(target):
                    if isinstance(node, ast.Name) and \
                            isinstance(node.ctx, ast.Store):
                        names.add(node.id)
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None \
                and isinstance(stmt.target, ast.Name):
            names.add(stmt.target.id)
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                names.add((alias.asname or alias.name).split(".")[0])
    return names


def _literal_slots(value):
    """(state, items): state is 'literal' (items = raw literal values),
    'dynamic' (wholly unprovable), 'partial' (some literal items, some
    not), or 'not_iterable' (a literal CPython cannot iterate)."""
    if isinstance(value, ast.Constant):
        if isinstance(value.value, str):
            return "literal", [value.value]
        if isinstance(value.value, bytes):
            return "literal", [value.value]
        return "not_iterable", [value.value]
    if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
        items, partial = [], False
        for elt in value.elts:
            if isinstance(elt, ast.Constant):
                items.append(elt.value)
            elif isinstance(elt, ast.UnaryOp) and \
                    isinstance(elt.op, (ast.USub, ast.UAdd)) and \
                    isinstance(elt.operand, ast.Constant) and \
                    isinstance(elt.operand.value, (int, float)):
                items.append(-elt.operand.value
                             if isinstance(elt.op, ast.USub)
                             else elt.operand.value)
            else:
                partial = True
        if partial:
            return "partial", items
        return "literal", items
    if isinstance(value, ast.Dict):
        # A dict literal iterates its keys; judge literal keys.
        if all(isinstance(k, ast.Constant) for k in value.keys if k):
            if any(k is None for k in value.keys):
                return "partial", []
            # Keys collapse before CPython sees them: dedupe.
            return "literal", list(dict.fromkeys(k.value for k in value.keys))
        return "partial", []
    return "dynamic", []


def _collect_classes(tree):
    """(qualname, ClassDef) for every class, nested included."""
    out = []

    def visit(node, qual):
        if isinstance(node, ast.ClassDef):
            qual = qual + "." + node.name if qual else node.name
            out.append((qual, node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = qual + "." + node.name if qual else node.name
        for child in ast.iter_child_nodes(node):
            visit(child, qual)

    visit(tree, "")
    out.sort(key=lambda c: (c[1].lineno, c[1].col_offset))
    return out


def _base_slot_names(tree):
    """Module-level class name -> literal slot-name set, unique names
    only; ambiguous or dynamic bases are absent, never guessed."""
    by_name = {}
    ambiguous = set()
    for stmt in tree.body:
        if not isinstance(stmt, ast.ClassDef):
            continue
        if stmt.name in by_name:
            ambiguous.add(stmt.name)
        by_name[stmt.name] = stmt
    for name in ambiguous:
        by_name.pop(name, None)

    cache = {}

    def slots_of(name, seen):
        if name in cache:
            return cache[name]
        node = by_name.get(name)
        if node is None or name in seen:
            return None
        seen = seen | {name}
        names = set()
        values = _slots_assignments(node)
        if values:
            state, items = _literal_slots(values[-1])
            if state != "literal":
                return None
            names.update(i for i in items if isinstance(i, str))
        for base in node.bases:
            if isinstance(base, ast.Name):
                inherited = slots_of(base.id, seen)
                if inherited:
                    names.update(inherited)
        cache[name] = names
        return names

    return {name: slots_of(name, frozenset()) for name in by_name}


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
    counts = {"sites": 0, "judged": 0, "safe": 0, "dynamic_skipped": 0,
              "special_slots": 0, "private_slots": 0,
              "test_exempt": 0, "excluded": 0}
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
        base_slots = _base_slot_names(tree)
        seen = {}

        def emit(qual, kind, detail):
            occurrence = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occurrence + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occurrence}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity})

        for qual, node in _collect_classes(tree):
            values = _slots_assignments(node)
            if not values:
                continue
            counts["sites"] += 1
            if len(values) > 1:
                emit(qual, "multiple_slots_assignment",
                     "assignments=%d" % len(values))
            state, items = _literal_slots(values[-1])
            if state == "dynamic":
                counts["dynamic_skipped"] += 1
                continue
            if state == "partial":
                unknown.append({"path": path, "qualname": qual,
                                "reason": "partial_literal_slots"})
                continue
            counts["judged"] += 1
            before = len(findings)
            if state == "not_iterable":
                emit(qual, "slots_not_iterable",
                     "value_type=%s" % type(items[0]).__name__)
                continue
            names = []
            for item in items:
                if not isinstance(item, str):
                    emit(qual, "non_string_slot",
                         "item_type=%s" % type(item).__name__)
                elif not item.isidentifier():
                    emit(qual, "invalid_slot_identifier",
                         "slot=%r" % item)
                else:
                    names.append(item)
            for name in sorted({n for n in names if names.count(n) > 1}):
                detail = "slot=%s" % name
                if name in _SPECIAL:
                    detail += " special=1"
                emit(qual, "duplicate_slot", detail)
            body_names = _class_body_names(node)
            for name in sorted(set(names) & body_names):
                emit(qual, "slot_conflicts_class_variable",
                     "slot=%s" % name)
            inherited = set()
            for base in node.bases:
                if isinstance(base, ast.Name):
                    inherited.update(base_slots.get(base.id) or ())
            for name in sorted(set(names) & inherited):
                emit(qual, "redeclared_base_slot", "slot=%s" % name)
            counts["special_slots"] += sum(
                1 for n in set(names) if n in _SPECIAL)
            counts["private_slots"] += sum(
                1 for n in set(names)
                if n.startswith("__") and not n.endswith("__"))
            if len(findings) == before and len(values) == 1:
                counts["safe"] += 1

    unused = [e for e in exclusions if e not in used_exclusions]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"  # all-dynamic: never clean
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
