"""Semantic three-way merge for Python modules (workshop 12).

Textual patch application exists (``agents/patch.py`` over
``core/diff``) and merge-train ordering exists in open PR #52
(``tools/team_os.py``), but neither answers the question two agents
editing the same hot file actually hit: *did we touch the same
definition, or only the same file?*  A line merge conflicts on
adjacent edits; a definition merge does not.

``merge_python(base, ours, theirs)`` keys every top-level statement —
functions/classes by name, assignments by target, imports by module,
anything else by its normalized shape — and merges per key:

* one side changed, other untouched  -> take the change, named;
* both changed identically           -> take it once, named;
* both changed differently           -> conflict, named, no output;
* delete vs modify                   -> conflict, named;
* add/add same name, different body  -> conflict, named;
* disjoint additions                 -> both kept, order named.

Equality is AST-normalized, so reformatting alone is not a change and
never conflicts.  The winning side's source segment is emitted, so
comments inside a definition survive; comments *between* definitions
are not preserved and that loss is named in ``notes``, never silent.
A duplicate top-level symbol on any side is ``bad_input`` — ambiguous
identity is refused, not guessed.  Parse failures name the side.
Nothing here writes files or runs git; the writing door is
``agents/patch.apply_semantic_merge``, which writes only on a clean
merge and leaves the target untouched on conflict/bad input. A clean
semantic merge still owes tests and review.
"""

from __future__ import annotations

import ast
import hashlib
from typing import Any

__all__ = ["merge_python", "MAX_SOURCE_CHARS"]

MAX_SOURCE_CHARS = 512_000


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "merged": None, "actions": [], "conflicts": [], "notes": []}


def _key(node: ast.stmt) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return f"def:{node.name}"
    if isinstance(node, ast.ClassDef):
        return f"class:{node.name}"
    if isinstance(node, ast.Import):
        return "import:" + ",".join(sorted(a.name for a in node.names))
    if isinstance(node, ast.ImportFrom):
        return f"from:{'.' * node.level}{node.module or ''}"
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = []
        for t in targets:
            for sub in ast.walk(t):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    names.append(sub.id)
        if names:
            return "assign:" + ",".join(sorted(names))
    digest = hashlib.sha256(
        ast.dump(node, annotate_fields=True).encode()).hexdigest()[:12]
    return f"stmt:{type(node).__name__}:{digest}"


def _parse(source: Any, side: str):
    if not isinstance(source, str):
        return None, _bad(side, f"{side} must be str, got {type(source).__name__}")
    if len(source) > MAX_SOURCE_CHARS:
        return None, _bad(side, f"{side} exceeds {MAX_SOURCE_CHARS} chars; "
                                "refused before parse, not echoed")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return None, _bad(side, f"{side} does not parse: {exc.msg} line {exc.lineno}")
    entries: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for node in tree.body:
        key = _key(node)
        if key in entries:
            return None, _bad(side, f"{side} defines {key} twice; identity ambiguous")
        segment = ast.get_source_segment(source, node)
        if segment is None:  # pragma: no cover - parse guarantees positions
            return None, _bad(side, f"{side} segment for {key} unavailable")
        # Decorators sit above the def line; include them.
        if getattr(node, "decorator_list", None):
            lines = source.splitlines()
            start = min(d.lineno for d in node.decorator_list) - 1
            segment = "\n".join(lines[start:node.end_lineno])
        entries[key] = {"node": node, "segment": segment,
                        "shape": ast.dump(node, annotate_fields=True)}
        order.append(key)
    return (entries, order), None


def merge_python(base: Any, ours: Any, theirs: Any) -> dict[str, Any]:
    """Three-way merge Python sources at top-level-definition grain."""
    parsed = {}
    for side, source in (("base", base), ("ours", ours), ("theirs", theirs)):
        result, error = _parse(source, side)
        if error is not None:
            return error
        parsed[side] = result
    b, b_order = parsed["base"]
    o, o_order = parsed["ours"]
    t, t_order = parsed["theirs"]

    actions: list[dict[str, str]] = []
    conflicts: list[dict[str, str]] = []
    chosen: dict[str, str] = {}  # key -> winning segment

    def shape(entries, key):
        return entries[key]["shape"] if key in entries else None

    for key in sorted(set(b) | set(o) | set(t)):
        bs, os_, ts = shape(b, key), shape(o, key), shape(t, key)
        if os_ == ts:  # identical on both sides (incl. both deleted/added)
            if os_ is not None:
                chosen[key] = o[key]["segment"]
                kind = "unchanged" if os_ == bs else (
                    "added_both" if bs is None else "changed_both_identical")
                actions.append({"key": key, "action": kind})
            elif bs is not None:
                actions.append({"key": key, "action": "deleted_both"})
            continue
        if bs == os_:  # only theirs moved
            if ts is None:
                actions.append({"key": key, "action": "deleted_theirs"})
            else:
                chosen[key] = t[key]["segment"]
                actions.append({"key": key, "action":
                                "added_theirs" if bs is None else "changed_theirs"})
            continue
        if bs == ts:  # only ours moved
            if os_ is None:
                actions.append({"key": key, "action": "deleted_ours"})
            else:
                chosen[key] = o[key]["segment"]
                actions.append({"key": key, "action":
                                "added_ours" if bs is None else "changed_ours"})
            continue
        # Both moved, differently.
        if bs is None:
            kind = "add_add"
        elif os_ is None or ts is None:
            kind = "delete_modify"
        else:
            kind = "both_modified"
        conflicts.append({"key": key, "kind": kind,
                          "detail": f"{key}: {kind.replace('_', ' ')}; "
                                    "no side chosen automatically"})

    notes = ["comments between top-level definitions are not preserved; "
             "comments inside a winning definition are",
             "clean semantic merge still owes tests and review"]
    if conflicts:
        return {"verdict": "conflict", "merged": None, "actions": actions,
                "conflicts": conflicts, "notes": notes}
    order = [k for k in b_order if k in chosen]
    order += [k for k in o_order if k in chosen and k not in b]
    order += [k for k in t_order if k in chosen and k not in b and k not in o]
    merged = "\n\n\n".join(chosen[k].rstrip("\n") for k in order)
    if merged:
        merged += "\n"
    try:
        ast.parse(merged)
    except SyntaxError as exc:  # pragma: no cover - defensive
        return _bad("merged", f"merged output does not parse: {exc.msg}")
    return {"verdict": "merged", "merged": merged, "actions": actions,
            "conflicts": [], "notes": notes,
            "order": order}
