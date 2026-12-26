"""Type-contract annotation ratchet (pure slice, workshop 7, strengthened).

Corrected scoped novelty (Vrede challenge, full-tree re-audit main
2a46fcb9 Wave226, 9,940 entries): a typecheck face DOES exist --
``Makefile`` ``typecheck:`` runs ``mypy $(PKG)`` (absent tool fails in
CI, honest skip locally), and ``.pre-commit-config.yaml`` exists
(secret-scan / surface-laws / ruff-ratchet hooks). What does not exist,
scoped to the files read: mypy is not in the ``dev`` extra
(pytest+ruff only), has no ``[tool.mypy]`` config in pyproject, and no
CI workflow (ci/shared-ci/measurement/shared-measurement) or
pre-commit hook runs it; ruff ``select`` is E/F/W/I/B/UP/SIM with no
ANN family and ``ruff-ratchet.json`` records no ANN code; registry
measurement counts tools/census, not annotation slots. So this slice
is not "the first typecheck organ" -- it is the missing annotation
*ratchet*: per-slot strength that can only tighten, complementing
(not duplicating) the Makefile mypy face and the ruff ratchet.

Strength model: a slot (param or return) is strong (1) only with a
resolved, non-Any annotation. Missing, ``Any`` anywhere inside the
annotation (``list[Any]`` included), and unresolvable string
annotations are strength 0 -- ``Any`` is exactly as weak as
unannotated, never partial credit. String annotations are resolved
by parsing them (``"int"``, ``"typing.Any"``, import aliases such as
``from typing import Any as A`` / ``import typing as t``).
Per-department floors: coverage may not fall in any department even
if the global number rises. Exclusions are explicit, counted, named,
and adding/widening one against a baseline is a regression, never a
silent denominator shrink. Baselines tighten only: lowering a floor,
lowering coverage, or blessing new weak/missing slots into a baseline
is refused by ``validate_baseline_transition``.

No I/O, no execution, no wiring, no census move. Not a type checker.
"""
from __future__ import annotations

import ast
import fnmatch
from typing import Any

__all__ = ["scan_sources", "ratchet_verdict", "make_baseline",
           "validate_baseline_transition", "department_of"]


def _bad(field: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "kind": "bad_input", "field": field, "error": msg}


def department_of(path: str) -> str:
    """Department = nomorals/<dept>/..., else first dir, else '(root)'."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) >= 3 and parts[0] == "nomorals":
        return parts[1]
    if len(parts) >= 2:
        return parts[0]
    return "(root)"


def _aliases(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Names that mean Any, and module aliases that mean typing."""
    any_names, typing_mods = {"Any"}, {"typing"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("typing", "typing_extensions"):
            for a in node.names:
                if a.name == "Any":
                    any_names.add(a.asname or a.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name in ("typing", "typing_extensions"):
                    typing_mods.add(a.asname or a.name)
    return any_names, typing_mods


def _contains_any(node: ast.AST, any_names: set[str], typing_mods: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in any_names:
            return True
        if (isinstance(sub, ast.Attribute) and sub.attr == "Any"
                and isinstance(sub.value, ast.Name) and sub.value.id in typing_mods):
            return True
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            inner = _parse_annotation(sub.value)
            if inner is not None and _contains_any(inner, any_names, typing_mods):
                return True
    return False


def _parse_annotation(text: str) -> ast.AST | None:
    try:
        return ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None


def _slot_status(annotation: ast.AST | None, any_names: set[str],
                 typing_mods: set[str]) -> tuple[str, str]:
    """(status, rendered): strong | missing | weak_any | unresolved."""
    if annotation is None:
        return "missing", ""
    node: ast.AST = annotation
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        rendered = node.value
        inner = _parse_annotation(node.value)
        if inner is None:
            return "unresolved", rendered
        node = inner
    else:
        try:
            rendered = ast.unparse(node)
        except Exception:  # pragma: no cover - unparse is total on py311+
            rendered = "?"
    if _contains_any(node, any_names, typing_mods):
        return "weak_any", rendered
    return "strong", rendered


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
            try:
                names.append(ast.unparse(target))
            except Exception:
                pass
    return names


def _is_public(name: str) -> bool:
    if name.startswith("__") and name.endswith("__") and len(name) > 4:
        return True  # dunder contract (__init__ etc.)
    return not name.startswith("_")


def _excluded(path: str, qualname: str, exclusions: list[str]) -> str | None:
    for pat in exclusions:
        if pat == path or pat == f"{path}:{qualname}":
            return pat
        if pat.endswith("/") and path.startswith(pat):
            return pat
        if fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(f"{path}:{qualname}", pat):
            return pat
    return None


def scan_sources(sources: Any, exclusions: Any = None) -> dict[str, Any]:
    """Scan {path: source} -> per-slot annotation strength.

    exclusions: optional list of patterns (exact path, ``dir/`` prefix,
    fnmatch on path or ``path:Qual.name``). Excluded functions are
    counted and named; unused patterns are named. Never silent.
    """
    if not isinstance(sources, dict) or not sources:
        return _bad("sources", "sources must be a non-empty {path: source} dict")
    if exclusions is None:
        exclusions = []
    if (not isinstance(exclusions, list)
            or not all(isinstance(e, str) and e for e in exclusions)):
        return _bad("exclusions", "exclusions must be a list of non-empty strings")
    rows: list[dict[str, Any]] = []
    parse_errors: list[dict[str, str]] = []
    excluded_rows: list[dict[str, Any]] = []
    used_exclusions: set[str] = set()

    for path in sorted(sources):
        src = sources[path]
        if not isinstance(path, str) or not path or not isinstance(src, str):
            return _bad("sources", f"path/source must be strings: {path!r}")
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            parse_errors.append({"path": path, "error": f"{e.msg} line {e.lineno}"})
            continue
        any_names, typing_mods = _aliases(tree)

        def visit(body: list[ast.stmt], prefix: str, in_class: bool) -> None:
            for node in body:
                if isinstance(node, ast.ClassDef):
                    if _is_public(node.name):
                        visit(node.body, f"{prefix}{node.name}.", True)
                    continue
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if not _is_public(node.name):
                    continue
                qualname = f"{prefix}{node.name}"
                decs = _decorator_names(node)
                args = (list(node.args.posonlyargs) + list(node.args.args)
                        + list(node.args.kwonlyargs))
                if node.args.vararg:
                    args.append(node.args.vararg)
                if node.args.kwarg:
                    args.append(node.args.kwarg)
                # self/cls: only the implicit first arg of a method,
                # never for @staticmethod (its first arg is real), and
                # a plain function's arg named self/cls is real too.
                if in_class and args and "staticmethod" not in decs:
                    if args[0].arg in ("self", "cls"):
                        args = args[1:]
                slot_defs: list[tuple[str, str, ast.AST | None]] = [
                    (a.arg, "param", a.annotation) for a in args]
                slot_defs.append(("return", "return", node.returns))
                slots = []
                for name, kind, ann in slot_defs:
                    status, rendered = _slot_status(ann, any_names, typing_mods)
                    slots.append({
                        "id": f"{path}:{qualname}.{name}" if kind == "param"
                              else f"{path}:{qualname}->return",
                        "name": name, "kind": kind, "status": status,
                        "strength": 1 if status == "strong" else 0,
                        "annotation": rendered})
                row = {"path": path, "function": node.name, "qualname": qualname,
                       "line": node.lineno, "department": department_of(path),
                       "decorators": sorted(set(decs)),
                       "slots": len(slots),
                       "strong": sum(s["strength"] for s in slots),
                       "slot_detail": slots,
                       "fully_annotated": all(s["strength"] for s in slots)}
                pat = _excluded(path, qualname, exclusions)
                if pat is not None:
                    used_exclusions.add(pat)
                    excluded_rows.append({**row, "exclusion": pat})
                else:
                    rows.append(row)
                # Nested public functions are their own contract surface.
                visit(node.body, f"{qualname}.", False)

        visit(tree.body, "", False)

    if parse_errors:
        return {"ok": False, "kind": "unknown", "parse_errors": parse_errors,
                "error": "unparseable source(s); coverage not claimed"}
    if not rows:
        return {"ok": False, "kind": "empty",
                "excluded_functions": len(excluded_rows),
                "error": "no public functions in scope; not a pass"}

    def names(status: str) -> list[str]:
        return sorted(s["id"] for r in rows for s in r["slot_detail"]
                      if s["status"] == status)

    slots_total = sum(r["slots"] for r in rows)
    strong = sum(r["strong"] for r in rows)
    by_dept: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = by_dept.setdefault(r["department"], {
            "functions": 0, "slots": 0, "strong": 0,
            "unannotated": [], "weak_any": [], "unresolved": []})
        d["functions"] += 1
        d["slots"] += r["slots"]
        d["strong"] += r["strong"]
        for s in r["slot_detail"]:
            key = {"missing": "unannotated"}.get(s["status"], s["status"])
            if key in ("unannotated", "weak_any", "unresolved"):
                d[key].append(s["id"])
    for d in by_dept.values():
        d["coverage"] = d["strong"] / d["slots"] if d["slots"] else 0.0
        for k in ("unannotated", "weak_any", "unresolved"):
            d[k] = sorted(d[k])
    return {
        "ok": True, "functions": len(rows), "slots": slots_total,
        "strong": strong, "filled": strong,  # filled == strong: Any fills nothing
        "coverage": strong / slots_total,
        "fully_annotated": sum(r["fully_annotated"] for r in rows),
        "unannotated": names("missing"), "weak_any": names("weak_any"),
        "unresolved": names("unresolved"),
        "weak_any_slots": len(names("weak_any")),
        "slot_strength": {s["id"]: s["strength"]
                          for r in rows for s in r["slot_detail"]},
        "by_department": dict(sorted(by_dept.items())),
        "exclusions": list(exclusions),
        "excluded_functions": len(excluded_rows),
        "excluded_slots": sum(r["slots"] for r in excluded_rows),
        "excluded": sorted(f"{r['path']}:{r['qualname']}" for r in excluded_rows),
        "unused_exclusions": sorted(set(exclusions) - used_exclusions),
        "rows": rows,
    }


def make_baseline(scan: Any) -> dict[str, Any]:
    """Baseline record from a successful scan (tighten-only input)."""
    if not isinstance(scan, dict) or not scan.get("ok"):
        return _bad("scan", "scan must be a successful scan_sources result")
    return {"ok": True, "coverage": scan["coverage"],
            "unannotated": list(scan["unannotated"]),
            "weak_any": list(scan["weak_any"]),
            "unresolved": list(scan["unresolved"]),
            "slot_strength": dict(scan["slot_strength"]),
            "department_floors": {d: v["coverage"]
                                  for d, v in scan["by_department"].items()},
            "exclusions": list(scan["exclusions"])}


def _check_baseline(baseline: Any) -> dict[str, Any] | None:
    if not isinstance(baseline, dict):
        return _bad("baseline", "baseline must be a dict")
    cov = baseline.get("coverage")
    if isinstance(cov, bool) or not isinstance(cov, (int, float)) or not 0 <= cov <= 1:
        return _bad("baseline.coverage", "coverage must be a number in [0,1]")
    for key in ("unannotated", "weak_any", "unresolved", "exclusions"):
        v = baseline.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            return _bad(f"baseline.{key}", f"{key} must be a list of names")
    floors = baseline.get("department_floors", {})
    if not isinstance(floors, dict) or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1
            for v in floors.values()):
        return _bad("baseline.department_floors", "floors must map dept -> [0,1]")
    strength = baseline.get("slot_strength", {})
    if not isinstance(strength, dict) or any(
            v not in (0, 1) or isinstance(v, bool) for v in strength.values()):
        return _bad("baseline.slot_strength", "slot_strength must map id -> 0|1")
    return None


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    """Tighten-only: a new baseline may never loosen the old one."""
    for label, b in (("old", old), ("new", new)):
        err = _check_baseline(b)
        if err:
            return {**err, "field": f"{label}.{err['field'].split('.', 1)[-1]}"}
    loosened: list[str] = []
    if new["coverage"] < old["coverage"] - 1e-12:
        loosened.append(f"coverage {old['coverage']}->{new['coverage']}")
    for dept, floor in old.get("department_floors", {}).items():
        if new.get("department_floors", {}).get(dept, 0.0) < floor - 1e-12:
            loosened.append(f"floor[{dept}] {floor}->"
                            f"{new.get('department_floors', {}).get(dept, 0.0)}")
    for key in ("unannotated", "weak_any", "unresolved", "exclusions"):
        blessed = sorted(set(new.get(key, [])) - set(old.get(key, [])))
        loosened += [f"{key} += {x}" for x in blessed]
    for slot, s in old.get("slot_strength", {}).items():
        if new.get("slot_strength", {}).get(slot, s) < s:
            loosened.append(f"slot {slot} {s}->0")
    return {"ok": True, "verdict": "loosened" if loosened else "tightened_or_held",
            "loosened": sorted(loosened)}


def ratchet_verdict(scan: Any, baseline: Any) -> dict[str, Any]:
    """Per-slot + per-department ratchet against a baseline.

    Regression if: any slot drops strong->weak/missing/unresolved, any
    new slot arrives at strength 0, any department falls below its
    floor, global coverage falls, or exclusions grow vs baseline.
    Removed slots are named, not silently absorbed.
    """
    if not isinstance(scan, dict) or not scan.get("ok"):
        return _bad("scan", "scan must be a successful scan_sources result")
    err = _check_baseline(baseline)
    if err:
        return err
    base_strength: dict[str, int] = baseline.get("slot_strength", {})
    cur: dict[str, int] = scan["slot_strength"]
    dropped = sorted(s for s, v in base_strength.items()
                     if v == 1 and cur.get(s) == 0)
    new_weak = sorted(s for s, v in cur.items()
                      if s not in base_strength and v == 0
                      and s not in set(baseline.get("unannotated", []))
                      and s not in set(baseline.get("weak_any", []))
                      and s not in set(baseline.get("unresolved", [])))
    # Legacy baselines (no slot_strength): fall back to name sets.
    if not base_strength:
        known_bad = (set(baseline.get("unannotated", []))
                     | set(baseline.get("weak_any", []))
                     | set(baseline.get("unresolved", [])))
        cur_bad = set(scan["unannotated"]) | set(scan["weak_any"]) | set(scan["unresolved"])
        new_weak = sorted(cur_bad - known_bad)
    risen = sorted(s for s, v in base_strength.items()
                   if v == 0 and cur.get(s) == 1)
    removed = sorted(set(base_strength) - set(cur))
    floors = baseline.get("department_floors", {})
    dept_regressions = []
    for dept, floor in sorted(floors.items()):
        live = scan["by_department"].get(dept)
        live_cov = live["coverage"] if live else None
        if live_cov is None:
            dept_regressions.append({"department": dept, "floor": floor,
                                     "coverage": None,
                                     "detail": "department vanished; floor not met by absence"})
        elif live_cov < floor - 1e-12:
            dept_regressions.append({"department": dept, "floor": floor,
                                     "coverage": live_cov})
    new_departments = sorted(set(scan["by_department"]) - set(floors)) if floors else []
    added_exclusions = sorted(set(scan["exclusions"])
                              - set(baseline.get("exclusions", [])))
    coverage_regressed = scan["coverage"] < baseline["coverage"] - 1e-12
    regressed = bool(dropped or new_weak or dept_regressions
                     or added_exclusions or coverage_regressed)
    improved = bool(risen) or scan["coverage"] > baseline["coverage"] + 1e-12
    return {"ok": True,
            "verdict": "regressed" if regressed else ("improved" if improved else "held"),
            "coverage": scan["coverage"], "baseline_coverage": baseline["coverage"],
            "dropped_slots": dropped, "new_weak_slots": new_weak,
            "new_unannotated": sorted(set(new_weak) & set(scan["unannotated"])),
            "risen_slots": risen, "removed_slots": removed,
            "department_regressions": dept_regressions,
            "new_departments": new_departments,
            "added_exclusions": added_exclusions,
            "unused_exclusions": scan["unused_exclusions"],
            "weak_any_slots": scan["weak_any_slots"]}
