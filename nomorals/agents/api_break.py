"""Semantic API-break diff: name what a patch breaks before callers do.

Workshop invention (coding-system workshop 5; ranked #2 in workshop 1).
The coding loop can write, run, lint and review a patch, but nothing
compared the *public surface* before vs after: a removed function, a
renamed parameter (breaks keyword callers), a default silently dropped
or changed, ``*args``/``**kwargs`` withdrawn, a method deleted from a
class, a base class swapped -- all discovered downstream, by whoever
breaks first. This module is the pure oracle: given two Python source
texts it extracts each public API and diffs them semantically.

Slice 1 is pure and deterministic: AST only, no imports of the code
under test, no execution, no I/O, no wiring, no census move. The
coding-loop gate / CLI door compose on top later.

What counts as public: top-level names not starting with ``_``, plus
whatever a literal ``__all__`` exports (even underscore names); when
``__all__`` is present it also *restricts* the surface, and dropping a
name from it is a break even if the definition survives. A dynamic
(non-literal) ``__all__`` is named as unknown, never guessed.

Honesty rules, matching the house style:
* unparseable or garbage input is a named refusal saying which side,
  never an empty "compatible";
* every break is named with symbol, kind and detail -- a removed symbol
  whose signature reappears under a new name is flagged as a possible
  rename, not silently paired;
* annotation changes are reported as notes, not breaks: AST text
  cannot prove type narrowing/widening, and this module does not
  pretend otherwise;
* default/value changes are behavioural breaks: callers who relied on
  the old value get different behaviour with no error.
"""

from __future__ import annotations

import ast
from typing import Any

__all__ = ["diff_api", "extract_public_api"]

_MAX_SOURCE_CHARS = 2_000_000


def _err(kind: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "error": kind, "detail": detail,
            "verdict": "unknown", "breaks": [], "additions": [],
            "notes": []}


def _unparse(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:  # pragma: no cover - unparse is total on parsed ASTs
        return "<unrenderable>"


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict[str, Any]]:
    """Ordered parameter records: name/kind/default/annotation."""
    a = fn.args
    out: list[dict[str, Any]] = []
    positional = list(a.posonlyargs) + list(a.args)
    defaults: list[ast.expr | None] = (
        [None] * (len(positional) - len(a.defaults)) + list(a.defaults))
    for i, arg in enumerate(positional):
        kind = "posonly" if i < len(a.posonlyargs) else "positional"
        out.append({"name": arg.arg, "kind": kind,
                    "default": _unparse(defaults[i]),
                    "annotation": _unparse(arg.annotation)})
    if a.vararg is not None:
        out.append({"name": a.vararg.arg, "kind": "vararg",
                    "default": None,
                    "annotation": _unparse(a.vararg.annotation)})
    for arg, default in zip(a.kwonlyargs, a.kw_defaults):
        out.append({"name": arg.arg, "kind": "kwonly",
                    "default": _unparse(default),
                    "annotation": _unparse(arg.annotation)})
    if a.kwarg is not None:
        out.append({"name": a.kwarg.arg, "kind": "kwarg",
                    "default": None,
                    "annotation": _unparse(a.kwarg.annotation)})
    return out


def _function_record(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
    return {
        "kind": "async_function" if isinstance(node, ast.AsyncFunctionDef)
                else "function",
        "params": _params(node),
        "returns": _unparse(node.returns),
        "decorators": [_unparse(d) for d in node.decorator_list],
    }


def _class_record(node: ast.ClassDef, exported: set[str] | None) -> dict[str, Any]:
    methods: dict[str, Any] = {}
    attrs: dict[str, Any] = {}
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not item.name.startswith("_") or item.name in (
                    "__init__", "__call__", "__enter__", "__exit__"):
                methods[item.name] = _function_record(item)
        elif isinstance(item, ast.Assign):
            for target in item.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    attrs[target.id] = _unparse(item.value)
        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            if not item.target.id.startswith("_"):
                attrs[item.target.id] = _unparse(item.value)
    return {"kind": "class",
            "bases": [_unparse(b) for b in node.bases],
            "methods": methods, "attrs": attrs,
            "decorators": [_unparse(d) for d in node.decorator_list]}


def _literal_all(tree: ast.Module) -> tuple[set[str] | None, bool]:
    """(exported names or None, dynamic?) from a top-level __all__."""
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is None or not any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            continue
        if isinstance(value, (ast.List, ast.Tuple)) and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str)
                for e in value.elts):
            return {e.value for e in value.elts  # type: ignore[attr-defined]
                    if isinstance(e, ast.Constant)}, False
        return None, True
    return None, False


def extract_public_api(source: Any) -> dict[str, Any]:
    """Extract the public API surface of one module's source text."""
    if not isinstance(source, str) or not source.strip():
        return {"ok": False, "error": "bad_input",
                "detail": "source must be a non-empty string", "symbols": {}}
    if len(source) > _MAX_SOURCE_CHARS:
        return {"ok": False, "error": "bad_input",
                "detail": f"source exceeds {_MAX_SOURCE_CHARS} chars",
                "symbols": {}}
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {"ok": False, "error": "unparseable_source",
                "detail": f"{exc.msg} (line {exc.lineno})", "symbols": {}}
    exported, dynamic_all = _literal_all(tree)
    symbols: dict[str, Any] = {}
    for node in tree.body:
        name: str | None = None
        record: dict[str, Any] | None = None
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name, record = node.name, _function_record(node)
        elif isinstance(node, ast.ClassDef):
            name, record = node.name, _class_record(node, exported)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id != "__all__":
                    symbols[target.id] = {"kind": "value",
                                          "value": _unparse(node.value)}
            continue
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id != "__all__":
                symbols[node.target.id] = {
                    "kind": "value", "value": _unparse(node.value),
                    "annotation": _unparse(node.annotation)}
            continue
        if name is not None and record is not None:
            symbols[name] = record
    notes: list[str] = []
    if dynamic_all:
        notes.append("__all__ is dynamic; export set unknown, "
                     "falling back to underscore convention")
        public = {n: r for n, r in symbols.items() if not n.startswith("_")}
    elif exported is not None:
        missing = sorted(exported - set(symbols))
        if missing:
            notes.append("__all__ exports undefined names: "
                         + ", ".join(missing))
        public = {n: symbols[n] for n in exported if n in symbols}
    else:
        public = {n: r for n, r in symbols.items() if not n.startswith("_")}
    return {"ok": True, "symbols": public,
            "exports": sorted(exported) if exported is not None else None,
            "notes": notes}


def _break(symbol: str, kind: str, detail: str,
           severity: str = "breaking") -> dict[str, Any]:
    return {"symbol": symbol, "kind": kind, "detail": detail,
            "severity": severity}


def _diff_params(symbol: str, before: list[dict[str, Any]],
                 after: list[dict[str, Any]],
                 breaks: list[dict[str, Any]],
                 additions: list[dict[str, Any]],
                 notes: list[dict[str, Any]]) -> None:
    b_by = {p["name"]: p for p in before}
    a_by = {p["name"]: p for p in after}
    b_pos = [p for p in before if p["kind"] in ("posonly", "positional")]
    a_pos = [p for p in after if p["kind"] in ("posonly", "positional")]
    # Positional shift: reordering, or inserting before an existing
    # parameter, silently rebinds positional callers.
    b_index = {p["name"]: i for i, p in enumerate(b_pos)}
    a_index = {p["name"]: i for i, p in enumerate(a_pos)}
    shifted = [n for n in b_index if n in a_index
               and b_index[n] != a_index[n]]
    if shifted:
        breaks.append(_break(
            symbol, "param_shifted",
            "positional parameter(s) moved: " + ", ".join(sorted(shifted))
            + "; positional callers silently rebind"))
    renamed_from: set[str] = set()
    renamed_to: set[str] = set()
    for old, new in zip(b_pos, a_pos):
        if (old["name"] != new["name"] and old["name"] not in a_by
                and new["name"] not in b_by):
            breaks.append(_break(
                symbol, "param_renamed",
                f"parameter {old['name']!r} renamed to {new['name']!r}; "
                "keyword callers break"))
            renamed_from.add(old["name"])
            renamed_to.add(new["name"])
    # *args/**kwargs are matched by kind, not name: renaming them is
    # invisible to callers, withdrawing them is not.
    for kind in ("vararg", "kwarg"):
        if (any(p["kind"] == kind for p in before)
                and not any(p["kind"] == kind for p in after)):
            breaks.append(_break(symbol, f"{kind}_removed",
                                 f"{kind} parameter removed"))
    for p in before:
        name = p["name"]
        if name in renamed_from or p["kind"] in ("vararg", "kwarg"):
            continue
        if name not in a_by:
            breaks.append(_break(symbol, "param_removed",
                                 f"parameter {name!r} ({p['kind']}) removed"))
            continue
        q = a_by[name]
        if p["kind"] != q["kind"]:
            if q["kind"] == "posonly" and p["kind"] == "positional":
                breaks.append(_break(
                    symbol, "param_became_positional_only",
                    f"parameter {name!r} can no longer be passed by keyword"))
            elif p["kind"] in ("vararg", "kwarg") or q["kind"] in (
                    "vararg", "kwarg"):
                breaks.append(_break(
                    symbol, "param_kind_changed",
                    f"parameter {name!r} changed {p['kind']} -> {q['kind']}"))
            else:
                notes.append({"symbol": symbol, "kind": "param_kind_changed",
                              "detail": f"{name!r}: {p['kind']} -> {q['kind']}"})
        if p["default"] is not None and q["default"] is None:
            breaks.append(_break(
                symbol, "param_became_required",
                f"parameter {name!r} lost its default {p['default']}"))
        elif (p["default"] is not None and q["default"] is not None
                and p["default"] != q["default"]):
            breaks.append(_break(
                symbol, "default_changed",
                f"parameter {name!r} default {p['default']} -> "
                f"{q['default']}; existing callers silently change behaviour",
                severity="behavioral"))
        if p["annotation"] != q["annotation"]:
            notes.append({"symbol": symbol, "kind": "annotation_changed",
                          "detail": f"{name!r}: {p['annotation']} -> "
                                    f"{q['annotation']} (narrowing unknown)"})
    for p in after:
        name = p["name"]
        if name in b_by or name in renamed_to:
            continue
        if p["kind"] in ("vararg", "kwarg") and any(
                q["kind"] == p["kind"] for q in before):
            continue  # rename of *args/**kwargs, invisible to callers
        if p["kind"] in ("vararg", "kwarg") or p["default"] is not None:
            additions.append({"symbol": symbol, "kind": "param_added",
                              "detail": f"optional parameter {name!r} added"})
        else:
            breaks.append(_break(
                symbol, "required_param_added",
                f"required parameter {name!r} ({p['kind']}) added; "
                "existing calls break"))


def _diff_function(symbol: str, before: dict[str, Any], after: dict[str, Any],
                   breaks: list, additions: list, notes: list) -> None:
    if before["kind"] != after["kind"]:
        breaks.append(_break(symbol, "async_changed",
                             f"{before['kind']} -> {after['kind']}"))
    _diff_params(symbol, before["params"], after["params"],
                 breaks, additions, notes)
    if before.get("returns") != after.get("returns"):
        notes.append({"symbol": symbol, "kind": "return_annotation_changed",
                      "detail": f"{before.get('returns')} -> "
                                f"{after.get('returns')} (narrowing unknown)"})
    dropped = [d for d in before.get("decorators", [])
               if d not in after.get("decorators", [])]
    for d in dropped:
        notes.append({"symbol": symbol, "kind": "decorator_removed",
                      "detail": f"decorator {d} removed; semantics may change"})


def _signature_key(record: dict[str, Any]) -> str:
    if record["kind"] in ("function", "async_function"):
        return record["kind"] + "(" + ",".join(
            f"{p['kind']}:{p['default']}" for p in record["params"]) + ")"
    return record["kind"]


def diff_api(before_source: Any, after_source: Any) -> dict[str, Any]:
    """Diff two module sources; verdict compatible/breaking/unknown."""
    before = extract_public_api(before_source)
    if not before["ok"]:
        return _err(before["error"], f"before: {before['detail']}")
    after = extract_public_api(after_source)
    if not after["ok"]:
        return _err(after["error"], f"after: {after['detail']}")
    b, a = before["symbols"], after["symbols"]
    breaks: list[dict[str, Any]] = []
    additions: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = [
        {"symbol": "<module>", "kind": "extraction_note", "detail": n}
        for n in before["notes"] + after["notes"]]
    added_names = sorted(set(a) - set(b))
    for name in sorted(set(b) - set(a)):
        detail = f"public {b[name]['kind']} {name!r} removed"
        twins = [n for n in added_names
                 if _signature_key(a[n]) == _signature_key(b[name])]
        if twins:
            detail += f"; possible rename to {twins[0]!r} (same signature)"
        if (before["exports"] is not None and after["exports"] is not None
                and name in before["exports"] and name not in after["exports"]):
            detail += "; also dropped from __all__"
        breaks.append(_break(name, "symbol_removed", detail))
    # Export dropped while definition survives: still a break.
    if before["exports"] is not None and after["exports"] is not None:
        for name in sorted(set(before["exports"]) - set(after["exports"])):
            if name in b and name not in a and not any(
                    x["symbol"] == name for x in breaks):
                breaks.append(_break(
                    name, "export_removed",
                    f"{name!r} dropped from __all__"))
    for name in added_names:
        additions.append({"symbol": name, "kind": "symbol_added",
                          "detail": f"public {a[name]['kind']} {name!r} added"})
    for name in sorted(set(b) & set(a)):
        old, new = b[name], a[name]
        if old["kind"] != new["kind"] and not (
                {old["kind"], new["kind"]} == {"function", "async_function"}):
            breaks.append(_break(name, "symbol_kind_changed",
                                 f"{old['kind']} -> {new['kind']}"))
            continue
        if old["kind"] in ("function", "async_function"):
            _diff_function(name, old, new, breaks, additions, notes)
        elif old["kind"] == "class":
            for base in old["bases"]:
                if base not in new["bases"]:
                    breaks.append(_break(
                        name, "base_removed",
                        f"base class {base} removed; isinstance/MRO changes"))
            for meth in sorted(set(old["methods"]) - set(new["methods"])):
                breaks.append(_break(f"{name}.{meth}", "method_removed",
                                     f"method {meth!r} removed from {name!r}"))
            for meth in sorted(set(new["methods"]) - set(old["methods"])):
                additions.append({"symbol": f"{name}.{meth}",
                                  "kind": "method_added",
                                  "detail": f"method {meth!r} added"})
            for meth in sorted(set(old["methods"]) & set(new["methods"])):
                _diff_function(f"{name}.{meth}", old["methods"][meth],
                               new["methods"][meth], breaks, additions, notes)
            for attr in sorted(set(old["attrs"]) - set(new["attrs"])):
                breaks.append(_break(f"{name}.{attr}", "attr_removed",
                                     f"class attribute {attr!r} removed"))
            for attr in sorted(set(old["attrs"]) & set(new["attrs"])):
                if old["attrs"][attr] != new["attrs"][attr]:
                    breaks.append(_break(
                        f"{name}.{attr}", "value_changed",
                        f"{old['attrs'][attr]} -> {new['attrs'][attr]}",
                        severity="behavioral"))
        elif old["kind"] == "value":
            if old.get("value") != new.get("value"):
                breaks.append(_break(
                    name, "value_changed",
                    f"{old.get('value')} -> {new.get('value')}; callers "
                    "reading it silently change behaviour",
                    severity="behavioral"))
    verdict = "breaking" if breaks else "compatible"
    return {"ok": True, "verdict": verdict, "breaks": breaks,
            "additions": additions, "notes": notes,
            "counts": {"before_symbols": len(b), "after_symbols": len(a),
                       "breaks": len(breaks), "additions": len(additions),
                       "notes": len(notes)}}
