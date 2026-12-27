"""Clone ratchet: normalized-AST duplicate function-body detection.

Scope, stated narrowly (Vrede challenge, workshop 8):
- This measures duplicate *function bodies* (top-level, methods and
  nested functions, named by qualname). It does NOT measure duplicate
  class bodies: slice8 duplicate-class-names guards class *names* and
  would miss two differently-named classes carrying the same method
  body, and miss a seeded duplicate function outright. Class bodies
  are counted as not-scanned so the denominator never hides them.
- Existing neighbours checked at main 2a46fcb9: ruff ``select`` is
  E/F/W/I/B/UP/SIM -- no PLR (pylint-refactor) rules, and PLR has no
  duplicate-code rule in any case; pylint itself (R0801
  duplicate-code) is not a dependency and has no config in tree;
  registry measurement counts tools/census/duplicates of registration,
  not cloned code. So no existing organ counts cloned lines.

Pure: sources in, verdict out. Three normalization levels are kept
separate, never merged into one count:
- ``exact``   -- same name, locals and constants;
- ``renamed`` -- type-2: local/parameter names normalized by
  first-seen order, constants kept (``return 1`` never clones
  ``return 2`` at this level);
- ``literal`` -- type-3-lite: names normalized and constants reduced
  to their type, so constant-only variants group here and only here.
Docstrings are dropped at every level. Async/sync twins group (the
body is the debt) but are named, because extraction needs a wrapper.
Groups are classified within-file / within-dept / cross-dept, and
cloned lines are totalled per department.

Ratchet: a baseline pins group hashes, per-department cloned lines,
exclusions and the date it was recorded. A *new* clone pair is a
regression even if the total group count falls; a department whose
cloned lines rise regresses even if the global total falls; widening
exclusions to bless debt is refused; a stale baseline is named, never
silently green. Garbage refuses; empty scan is named, not success.
"""
from __future__ import annotations

import ast
import fnmatch
import hashlib
from collections import defaultdict
from datetime import date

__all__ = ["scan_clones", "check_ratchet", "make_baseline",
           "validate_baseline_transition"]

_BRANCH = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try,
           ast.With, ast.AsyncWith, ast.BoolOp, ast.comprehension,
           ast.IfExp, ast.Match)


def _dept(path):
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) >= 3 and parts[0] == "nomorals":
        return parts[1]
    return parts[0] if len(parts) > 1 else "(root)"


def _norm(node, names, mode):
    """mode: exact | renamed | literal."""
    if isinstance(node, ast.Name):
        if mode == "exact":
            return ("Name", node.id)
        return ("Name", names.setdefault(node.id, len(names)))
    if isinstance(node, ast.arg):
        if mode == "exact":
            return ("arg", node.arg)
        return ("arg", names.setdefault(node.arg, len(names)))
    if isinstance(node, ast.Constant):
        if mode == "literal":
            return ("Const", type(node.value).__name__)
        return ("Const", type(node.value).__name__, repr(node.value))
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        if mode == "exact":
            return (type(node).__name__, tuple(node.names))
        return (type(node).__name__,
                tuple(names.setdefault(n, len(names)) for n in node.names))
    parts = [type(node).__name__]
    for field, value in ast.iter_fields(node):
        if field == "attr" and isinstance(value, str):
            parts.append(value)  # attribute names are API surface
        elif field == "name" and isinstance(value, str):
            # def/class names: identity only at exact level
            parts.append(value if mode == "exact" else "_")
        elif isinstance(value, list):
            parts.append(tuple(
                _norm(x, names, mode) if isinstance(x, ast.AST) else repr(x)
                for x in value))
        elif isinstance(value, ast.AST):
            parts.append(_norm(value, names, mode))
        elif value is not None:
            parts.append(repr(value))
    return tuple(parts)


def _sig(node, body, mode):
    names = {}
    decorators = tuple(_norm(d, names, mode) for d in node.decorator_list)
    sig = repr((node.name if mode == "exact" else "_", decorators,
                _norm(node.args, names, mode),
                tuple(_norm(b, names, mode) for b in body)))
    return hashlib.sha256(sig.encode()).hexdigest()[:16]


def _functions(tree):
    """Yield (node, qualname); count class bodies not scanned."""
    out = []
    classes = 0

    def walk(node, prefix):
        nonlocal classes
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                classes += 1
                walk(child, prefix + child.name + ".")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((child, prefix + child.name))
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)

    walk(tree, "")
    return out, classes


def _excluded(path, exclusions):
    for pat in exclusions:
        if pat.endswith("/") and path.startswith(pat):
            return pat
        if fnmatch.fnmatch(path, pat):
            return pat
    return None


def scan_clones(sources, *, min_nodes=12, min_statements=2,
                min_complexity=1, exclusions=()):
    if not isinstance(sources, dict) or not sources:
        return {"verdict": "bad_input",
                "reason": "sources must be a non-empty dict path->text",
                "groups": []}
    for name, val, floor in (("min_nodes", min_nodes, 4),
                             ("min_statements", min_statements, 1),
                             ("min_complexity", min_complexity, 1)):
        if not isinstance(val, int) or isinstance(val, bool) or val < floor:
            return {"verdict": "bad_input",
                    "reason": f"{name} must be int >= {floor}", "groups": []}
    if (not isinstance(exclusions, (list, tuple))
            or not all(isinstance(e, str) and e for e in exclusions)):
        return {"verdict": "bad_input",
                "reason": "exclusions must be a list of non-empty patterns",
                "groups": []}
    exclusions = list(exclusions)

    families = defaultdict(list)   # literal hash -> members
    scanned = 0
    errors = []
    seen = eligible = 0
    trivial = {"below_min_nodes": 0, "below_min_statements": 0,
               "below_min_complexity": 0}
    excluded_functions = 0
    used_exclusions = set()
    class_bodies = 0

    for path, text in sorted(sources.items()):
        if not isinstance(path, str) or not isinstance(text, str):
            return {"verdict": "bad_input",
                    "reason": f"bad source entry {path!r}", "groups": []}
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            errors.append({"path": path, "error": str(e)})
            continue
        scanned += 1
        funcs, n_classes = _functions(tree)
        class_bodies += n_classes
        pat = _excluded(path, exclusions)
        if pat is not None:
            used_exclusions.add(pat)
            excluded_functions += len(funcs)
            seen += len(funcs)
            continue
        for node, qualname in funcs:
            seen += 1
            body = [b for b in node.body if not (
                isinstance(b, ast.Expr)
                and isinstance(b.value, ast.Constant)
                and isinstance(b.value.value, str))]
            size = sum(1 for b in body for _ in ast.walk(b))
            complexity = 1 + sum(1 for b in body for n in ast.walk(b)
                                 if isinstance(n, _BRANCH))
            if size < min_nodes:
                trivial["below_min_nodes"] += 1
                continue
            if len(body) < min_statements:
                trivial["below_min_statements"] += 1
                continue
            if complexity < min_complexity:
                trivial["below_min_complexity"] += 1
                continue
            eligible += 1
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            member = {
                "path": path, "function": node.name, "qualname": qualname,
                "line": node.lineno, "end_line": node.end_lineno,
                "lines": span, "nodes": size, "complexity": complexity,
                "dept": _dept(path),
                "kind": "async" if isinstance(node, ast.AsyncFunctionDef)
                        else "sync",
                "exact_hash": _sig(node, body, "exact"),
                "renamed_hash": _sig(node, body, "renamed"),
            }
            families[_sig(node, body, "literal")].append(member)

    clones = []
    for h, members in sorted(families.items()):
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda m: (m["path"], m["line"]))
        if len({m["exact_hash"] for m in members}) == 1:
            level = "exact"
        elif len({m["renamed_hash"] for m in members}) == 1:
            level = "renamed"
        else:
            level = "literal"
        paths = {m["path"] for m in members}
        depts = {m["dept"] for m in members}
        relation = ("within_file" if len(paths) == 1 else
                    "within_dept" if len(depts) == 1 else "cross_dept")
        lines = sum(m["lines"] for m in members)
        # Identity is level-specific: a new renamed pair inside an old
        # literal family must not inherit the family's hash and hide.
        identity = (members[0]["exact_hash"] if level == "exact" else
                    members[0]["renamed_hash"] if level == "renamed"
                    else h)
        clones.append({
            "hash": identity, "literal_hash": h,
            "level": level, "relation": relation,
            "members": members, "count": len(members),
            "cloned_lines": lines,
            "redundant_lines": lines - min(m["lines"] for m in members),
            "depts": sorted(depts),
            "async_sync_twin": len({m["kind"] for m in members}) > 1,
            "exact_subgroups": len({m["exact_hash"] for m in members}),
            "renamed_subgroups": len({m["renamed_hash"] for m in members}),
        })

    by_level = {}
    for level in ("exact", "renamed", "literal"):
        gs = [c for c in clones if c["level"] == level]
        by_level[level] = {
            "groups": len(gs),
            "cloned_functions": sum(c["count"] for c in gs),
            "cloned_lines": sum(c["cloned_lines"] for c in gs),
        }
    by_relation = {r: sum(1 for c in clones if c["relation"] == r)
                   for r in ("within_file", "within_dept", "cross_dept")}
    lines_by_dept = defaultdict(int)
    for c in clones:
        for m in c["members"]:
            lines_by_dept[m["dept"]] += m["lines"]

    return {
        "verdict": "clones_found" if clones else "no_clones",
        "scope": "function_bodies_only; class bodies not scanned",
        "scanned_files": scanned, "parse_errors": errors,
        "functions_seen": seen, "functions_eligible": eligible,
        "excluded_trivial": sum(trivial.values()),
        "excluded_trivial_reasons": trivial,
        "excluded_functions": excluded_functions,
        "exclusions": exclusions,
        "unused_exclusions": [e for e in exclusions
                              if e not in used_exclusions],
        "class_bodies_not_scanned": class_bodies,
        "clone_groups": len(clones),
        "cloned_functions": sum(c["count"] for c in clones),
        "cloned_lines": sum(c["cloned_lines"] for c in clones),
        "cloned_lines_by_dept": dict(sorted(lines_by_dept.items())),
        "by_level": by_level, "by_relation": by_relation,
        "groups": clones,
    }


def make_baseline(scan, *, recorded_at):
    """Pin a scan as a baseline. Date is explicit: no silent clock."""
    if not isinstance(scan, dict) or scan.get("verdict") not in (
            "clones_found", "no_clones"):
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_clones result"}
    if scan["parse_errors"]:
        return {"verdict": "unmeasurable",
                "reason": "parse errors: refusing to pin a floor as baseline",
                "parse_errors": scan["parse_errors"]}
    try:
        date.fromisoformat(recorded_at)
    except (TypeError, ValueError):
        return {"verdict": "bad_input",
                "reason": "recorded_at must be an ISO date (YYYY-MM-DD)"}
    return {
        "group_hashes": sorted(c["hash"] for c in scan["groups"]),
        "cloned_lines_by_dept": dict(scan["cloned_lines_by_dept"]),
        "exclusions": list(scan["exclusions"]),
        "recorded_at": recorded_at,
    }


def _baseline_problems(baseline):
    if not isinstance(baseline, dict):
        return "baseline must be an int (legacy) or a make_baseline dict"
    hashes = baseline.get("group_hashes")
    if (not isinstance(hashes, list)
            or not all(isinstance(h, str) and h for h in hashes)):
        return "baseline.group_hashes must be a list of hash strings"
    lines = baseline.get("cloned_lines_by_dept")
    if (not isinstance(lines, dict) or not all(
            isinstance(k, str) and isinstance(v, int)
            and not isinstance(v, bool) and v >= 0
            for k, v in lines.items())):
        return "baseline.cloned_lines_by_dept must map dept -> int >= 0"
    excl = baseline.get("exclusions", [])
    if (not isinstance(excl, list)
            or not all(isinstance(e, str) and e for e in excl)):
        return "baseline.exclusions must be a list of patterns"
    try:
        date.fromisoformat(baseline.get("recorded_at"))
    except (TypeError, ValueError):
        return "baseline.recorded_at must be an ISO date (YYYY-MM-DD)"
    return None


def validate_baseline_transition(old, new):
    """Tighten-only: a re-recorded baseline may never bless new debt."""
    for label, b in (("old", old), ("new", new)):
        problem = _baseline_problems(b)
        if problem:
            return {"verdict": "bad_input", "ok": False,
                    "reason": f"{label}: {problem}"}
    refusals = []
    added_hashes = sorted(set(new["group_hashes"]) - set(old["group_hashes"]))
    if added_hashes:
        refusals.append({"kind": "new_clone_groups_blessed",
                         "hashes": added_hashes})
    added_excl = sorted(set(new.get("exclusions", []))
                        - set(old.get("exclusions", [])))
    if added_excl:
        refusals.append({"kind": "exclusions_widened",
                         "exclusions": added_excl})
    for dept, lines in sorted(new["cloned_lines_by_dept"].items()):
        if lines > old["cloned_lines_by_dept"].get(dept, 0):
            refusals.append({"kind": "dept_cloned_lines_raised",
                             "dept": dept, "old": old[
                                 "cloned_lines_by_dept"].get(dept, 0),
                             "new": lines})
    if refusals:
        return {"verdict": "baseline_widening_refused", "ok": False,
                "refusals": refusals}
    return {"verdict": "tighten_only_ok", "ok": True,
            "removed_groups": sorted(set(old["group_hashes"])
                                     - set(new["group_hashes"]))}


def check_ratchet(scan, baseline, *, now=None, max_age_days=90):
    if not isinstance(scan, dict) or scan.get("verdict") not in (
            "clones_found", "no_clones"):
        return {"verdict": "bad_input", "ok": False,
                "reason": "scan must be a scan_clones result"}
    if scan["parse_errors"]:
        return {"verdict": "unmeasurable", "ok": False,
                "reason": "parse errors: clone count is a floor, not a verdict",
                "parse_errors": scan["parse_errors"]}

    if isinstance(baseline, int) and not isinstance(baseline, bool):
        if baseline < 0:
            return {"verdict": "bad_input", "ok": False,
                    "reason": "baseline_groups must be int >= 0"}
        cur = scan["clone_groups"]
        note = ("legacy count-only baseline: new-pair and per-dept "
                "identity unchecked; re-record with make_baseline")
        if cur > baseline:
            return {"verdict": "regressed", "ok": False, "current": cur,
                    "baseline": baseline, "new_groups": cur - baseline,
                    "reason": note}
        if cur < baseline:
            return {"verdict": "tighten_baseline", "ok": False,
                    "current": cur, "baseline": baseline,
                    "reason": "debt paid down; lower baseline to current, "
                              "ceilings only shrink. " + note}
        return {"verdict": "at_baseline", "ok": True, "current": cur,
                "baseline": baseline, "reason": note}

    problem = _baseline_problems(baseline)
    if problem:
        return {"verdict": "bad_input", "ok": False, "reason": problem}
    if (not isinstance(max_age_days, int) or isinstance(max_age_days, bool)
            or max_age_days < 0):
        return {"verdict": "bad_input", "ok": False,
                "reason": "max_age_days must be int >= 0"}
    try:
        today = date.fromisoformat(now) if now is not None else date.today()
    except (TypeError, ValueError):
        return {"verdict": "bad_input", "ok": False,
                "reason": "now must be an ISO date (YYYY-MM-DD)"}
    recorded = date.fromisoformat(baseline["recorded_at"])
    age_days = (today - recorded).days
    stale = age_days > max_age_days or age_days < 0

    widened = sorted(set(scan["exclusions"])
                     - set(baseline.get("exclusions", [])))
    if widened:
        return {"verdict": "exclusions_widened", "ok": False,
                "exclusions": widened, "baseline_age_days": age_days,
                "reason": "scan exclusions exceed baseline: hiding debt "
                          "behind new exclusions is refused"}
    current_hashes = {c["hash"] for c in scan["groups"]}
    new_hashes = sorted(current_hashes - set(baseline["group_hashes"]))
    dept_rises = [
        {"dept": d, "baseline": baseline["cloned_lines_by_dept"].get(d, 0),
         "current": lines}
        for d, lines in sorted(scan["cloned_lines_by_dept"].items())
        if lines > baseline["cloned_lines_by_dept"].get(d, 0)]
    if new_hashes or dept_rises:
        return {"verdict": "regressed", "ok": False,
                "new_clone_groups": new_hashes,
                "dept_cloned_line_rises": dept_rises,
                "current_groups": scan["clone_groups"],
                "baseline_groups": len(baseline["group_hashes"]),
                "baseline_age_days": age_days, "baseline_stale": stale,
                "reason": "new clone pair / dept cloned-line rise is a "
                          "regression even if the total falls"}
    paid_down = (len(current_hashes) < len(baseline["group_hashes"])
                 or any(lines < baseline["cloned_lines_by_dept"].get(d, 0)
                        for d, lines in
                        scan["cloned_lines_by_dept"].items())
                 or set(baseline["cloned_lines_by_dept"])
                 - set(scan["cloned_lines_by_dept"]))
    if stale:
        return {"verdict": "stale_baseline", "ok": False,
                "baseline_age_days": age_days, "max_age_days": max_age_days,
                "reason": "baseline is stale (or future-dated): re-scan "
                          "and re-record; stale is never silently green"}
    if paid_down:
        return {"verdict": "tighten_baseline", "ok": False,
                "current_groups": scan["clone_groups"],
                "baseline_groups": len(baseline["group_hashes"]),
                "reason": "debt paid down; re-record baseline at current, "
                          "ceilings only shrink"}
    return {"verdict": "at_baseline", "ok": True,
            "current_groups": scan["clone_groups"],
            "baseline_age_days": age_days}
