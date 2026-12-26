"""Complexity-hotspot ratchet (coding workshop 17).

Scoped gap, audited 2026-12-26 at main ``bfa941cf`` (full recursive
tree, 9,944 entries, not truncated; 528 open PR titles/branches):
``nomorals/agents/complexity.py`` classifies *prompts* for model
routing and measures no code; ruff select is E/F/W/I/B/UP/SIM, so no
C901 (cyclomatic) or PLR0912/0913/0915 (branches/arguments/
statements) family runs anywhere; the ruff ratchet, error scan,
secret scan, surface laws and registry measurement count lint
codes, error shapes, secrets, laws and census — none measures how
branchy, deep, long or wide a function is.  A god function can grow
one branch at a time under every existing gate.

This organ measures, per function (methods, async and nested
included, each in its own scope), five named metrics — cyclomatic
complexity, nesting depth, statement count, argument count and
return count — flags a *hotspot* when any metric exceeds its
threshold with the reason named, and ratchets: a new hotspot, or a
known hotspot getting worse on any metric, regresses even when the
total hotspot count falls.  Thresholds may only tighten and
exclusions may only shrink across a baseline transition; loosening
either is refused by name, never silently accepted.

Pure stdlib over path -> text mappings.  No wiring, no census move.
Empty input is never clean, garbage is ``bad_input`` naming the
field, and a parse error makes the verdict ``unknown`` naming the
file — unknown is not zero and not success.
"""

from __future__ import annotations

import ast
import fnmatch
from collections.abc import Mapping
from typing import Any

__all__ = [
    "DEFAULT_THRESHOLDS",
    "METRICS",
    "scan_complexity",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

METRICS = ("cyclomatic", "nesting", "statements", "arguments", "returns")

DEFAULT_THRESHOLDS = {
    "cyclomatic": 15,
    "nesting": 5,
    "statements": 80,
    "arguments": 8,
    "returns": 12,
}

_NESTING_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try,
                  ast.With, ast.AsyncWith, ast.Match)
_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                ast.Lambda)


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "hotspots": [], "functions_scanned": 0}


def _validate_thresholds(raw: Any) -> dict[str, int] | dict[str, Any]:
    if raw is None:
        return dict(DEFAULT_THRESHOLDS)
    if not isinstance(raw, Mapping):
        return _bad("thresholds", "thresholds must be a mapping")
    out = dict(DEFAULT_THRESHOLDS)
    for key, value in raw.items():
        if key not in METRICS:
            return _bad("thresholds", f"unknown metric {key!r}")
        if isinstance(value, bool) or not isinstance(value, int) \
                or value <= 0:
            return _bad("thresholds",
                        f"{key} threshold must be a positive int")
        out[key] = value
    return out


def _validate_exclusions(raw: Any) -> list[str] | dict[str, Any]:
    if raw is None:
        return []
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        return _bad("exclusions", "exclusions must be a list of patterns")
    out = []
    for item in raw:
        if not isinstance(item, str) or not item:
            return _bad("exclusions", "exclusion patterns must be "
                                      "non-empty strings")
        out.append(item)
    return out


def _own_nodes(fn: ast.AST):
    """Yield nodes in fn's own scope, never descending into a nested
    function/class/lambda scope (those are measured separately)."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, _SCOPE_NODES):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _cyclomatic(fn: ast.AST) -> int:
    score = 1
    for node in _own_nodes(fn):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While,
                             ast.ExceptHandler, ast.IfExp)):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            score += 1 + len(node.ifs)
        elif isinstance(node, ast.match_case):
            score += 1
    return score


def _nesting(fn: ast.AST) -> int:
    best = 0

    def walk(node: ast.AST, depth: int) -> None:
        nonlocal best
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _SCOPE_NODES):
                continue
            if isinstance(child, _NESTING_NODES):
                # elif is an If alone in orelse: same level, not deeper.
                is_elif = (isinstance(child, ast.If)
                           and isinstance(node, ast.If)
                           and node.orelse == [child])
                d = depth if is_elif else depth + 1
                best = max(best, d)
                walk(child, d)
            else:
                walk(child, depth)

    walk(fn, 0)
    return best


def _arguments(fn: ast.FunctionDef | ast.AsyncFunctionDef,
               in_class: bool) -> int:
    a = fn.args
    count = len(a.posonlyargs) + len(a.args) + len(a.kwonlyargs)
    count += 1 if a.vararg else 0
    count += 1 if a.kwarg else 0
    positional = list(a.posonlyargs) + list(a.args)
    if in_class and positional and positional[0].arg in ("self", "cls"):
        count -= 1
    return count


def _functions(tree: ast.AST):
    """Yield (qualname, node, in_class) for every function."""
    def walk(node: ast.AST, prefix: str, in_class: bool):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{child.name}"
                yield qual, child, in_class
                yield from walk(child, f"{qual}.", False)
            elif isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.", True)
            else:
                yield from walk(child, prefix, in_class)
    yield from walk(tree, "", False)


def scan_complexity(sources: Any, *, thresholds: Any = None,
                    exclusions: Any = None) -> dict[str, Any]:
    """Measure every function in ``sources`` (path -> text)."""
    if not isinstance(sources, Mapping):
        return _bad("sources", "sources must be a path->text mapping")
    limits = _validate_thresholds(thresholds)
    if "verdict" in limits:
        return limits
    patterns = _validate_exclusions(exclusions)
    if isinstance(patterns, dict):
        return patterns
    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return _bad("sources", "source paths must be non-empty strings")
        if not isinstance(text, str):
            return _bad("sources", f"{path}: text must be a string")
    if not sources:
        return {"verdict": "no_sources", "hotspots": [],
                "functions_scanned": 0, "files_scanned": 0,
                "thresholds": limits,
                "detail": "no sources given; empty is never clean"}

    used_patterns: set[str] = set()
    excluded_files: list[str] = []
    parse_errors: list[str] = []
    hotspots: list[dict[str, Any]] = []
    functions_scanned = 0
    files_scanned = 0
    worst: dict[str, int] = {m: 0 for m in METRICS}

    for path in sorted(sources):
        matched = [p for p in patterns if fnmatch.fnmatch(path, p)]
        if matched:
            used_patterns.update(matched)
            excluded_files.append(path)
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append(f"{path}: {exc.msg} (line {exc.lineno})")
            continue
        files_scanned += 1
        seen: dict[str, int] = {}
        for qual, fn, in_class in _functions(tree):
            functions_scanned += 1
            metrics = {
                "cyclomatic": _cyclomatic(fn),
                "nesting": _nesting(fn),
                "statements": sum(
                    1 for n in _own_nodes(fn)
                    if isinstance(n, ast.stmt)
                    and not isinstance(n, _SCOPE_NODES)),
                "arguments": _arguments(fn, in_class),
                "returns": sum(1 for n in _own_nodes(fn)
                               if isinstance(n, ast.Return)),
            }
            for m in METRICS:
                worst[m] = max(worst[m], metrics[m])
            reasons = [f"{m}={metrics[m]}>{limits[m]}" for m in METRICS
                       if metrics[m] > limits[m]]
            if reasons:
                seen[qual] = seen.get(qual, 0) + 1
                suffix = "" if seen[qual] == 1 else f"#{seen[qual]}"
                hotspots.append({
                    "id": f"{path}:{qual}{suffix}",
                    "path": path, "qualname": qual,
                    "line": fn.lineno, "metrics": metrics,
                    "reasons": reasons,
                })

    unused = [p for p in patterns if p not in used_patterns]
    base = {
        "hotspots": hotspots,
        "functions_scanned": functions_scanned,
        "files_scanned": files_scanned,
        "excluded_files": excluded_files,
        "unused_exclusions": unused,
        "parse_errors": parse_errors,
        "thresholds": limits,
        "exclusions": list(patterns),
        "worst": worst,
        "denominator": (f"{functions_scanned} functions in "
                        f"{files_scanned} files "
                        f"({len(excluded_files)} excluded)"),
    }
    if parse_errors:
        base["verdict"] = "unknown"
        base["detail"] = ("unparseable files named in parse_errors; "
                          "unknown is not clean")
    elif functions_scanned == 0:
        base["verdict"] = "no_functions"
        base["detail"] = "no functions scanned; empty is never clean"
    elif hotspots:
        base["verdict"] = "hotspots_found"
    else:
        base["verdict"] = "clean"
    return base


def make_baseline(scan: Any, *, recorded_at: Any) -> dict[str, Any]:
    if not isinstance(scan, Mapping) or "hotspots" not in scan:
        return _bad("scan", "scan must be a scan_complexity result")
    if isinstance(recorded_at, bool) \
            or not isinstance(recorded_at, (int, float)):
        return _bad("recorded_at", "recorded_at must be epoch seconds")
    return {
        "recorded_at": recorded_at,
        "thresholds": dict(scan.get("thresholds") or DEFAULT_THRESHOLDS),
        "exclusions": list(scan.get("exclusions") or []),
        "hotspots": {h["id"]: dict(h["metrics"])
                     for h in scan["hotspots"]},
    }


def _validate_baseline(baseline: Any) -> dict[str, Any] | None:
    if not isinstance(baseline, Mapping):
        return _bad("baseline", "baseline must be a mapping")
    for field in ("recorded_at", "thresholds", "exclusions", "hotspots"):
        if field not in baseline:
            return _bad("baseline", f"baseline missing {field}")
    if isinstance(baseline["recorded_at"], bool) or not isinstance(
            baseline["recorded_at"], (int, float)):
        return _bad("baseline", "recorded_at must be epoch seconds")
    if not isinstance(baseline["hotspots"], Mapping):
        return _bad("baseline", "hotspots must be a mapping")
    return None


def check_ratchet(scan: Any, baseline: Any, *, now: Any,
                  max_age_days: Any = 90) -> dict[str, Any]:
    """New or worsened hotspot regresses, even if the total falls."""
    if not isinstance(scan, Mapping) or "hotspots" not in scan:
        return _bad("scan", "scan must be a scan_complexity result")
    err = _validate_baseline(baseline)
    if err:
        return err
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        return _bad("now", "now must be epoch seconds")
    if isinstance(max_age_days, bool) or not isinstance(
            max_age_days, (int, float)) or max_age_days <= 0:
        return _bad("max_age_days", "max_age_days must be positive")
    if scan.get("verdict") in ("unknown", "no_sources", "no_functions",
                               "bad_input"):
        return {"verdict": "unknown",
                "detail": f"scan verdict {scan.get('verdict')} cannot "
                          "ratchet; unknown is not green",
                "regressions": []}

    regressions: list[str] = []
    age_days = (now - baseline["recorded_at"]) / 86400.0
    if age_days < 0:
        regressions.append("stale_baseline: recorded_at is in the future")
    elif age_days > max_age_days:
        regressions.append(
            f"stale_baseline: {age_days:.0f}d old > {max_age_days}d cap")

    scan_limits = scan.get("thresholds") or {}
    for m in METRICS:
        base_limit = (baseline["thresholds"] or {}).get(m)
        if base_limit is not None and scan_limits.get(m, 0) > base_limit:
            regressions.append(
                f"threshold loosened: {m} {base_limit}->{scan_limits[m]}")
    added_exclusions = [p for p in (scan.get("exclusions") or [])
                        if p not in (baseline["exclusions"] or [])]
    if added_exclusions:
        regressions.append(
            f"exclusion widening refused: {added_exclusions}")

    known = baseline["hotspots"]
    for hotspot in scan["hotspots"]:
        hid = hotspot["id"]
        if hid not in known:
            regressions.append(f"new hotspot {hid} "
                               f"({', '.join(hotspot['reasons'])})")
        else:
            for m in METRICS:
                before = known[hid].get(m)
                after = hotspot["metrics"].get(m)
                if before is not None and after is not None \
                        and after > before:
                    regressions.append(
                        f"worsened hotspot {hid}: {m} {before}->{after}")
    return {
        "verdict": "regression" if regressions else "ratchet_ok",
        "regressions": regressions,
        "hotspots_now": len(scan["hotspots"]),
        "hotspots_baseline": len(known),
        "denominator": scan.get("denominator"),
    }


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    """Tighten-only: thresholds down, exclusions/hotspots shrink,
    per-hotspot metrics never rise.  Blessing is refused by name."""
    for label, baseline in (("old", old), ("new", new)):
        err = _validate_baseline(baseline)
        if err:
            err["field"] = label
            return err
    problems: list[str] = []
    for m in METRICS:
        o = (old["thresholds"] or {}).get(m)
        n = (new["thresholds"] or {}).get(m)
        if o is not None and n is not None and n > o:
            problems.append(f"threshold loosened: {m} {o}->{n}")
    added = [p for p in (new["exclusions"] or [])
             if p not in (old["exclusions"] or [])]
    if added:
        problems.append(f"exclusions widened: {added}")
    for hid, metrics in new["hotspots"].items():
        if hid not in old["hotspots"]:
            problems.append(f"new hotspot blessed: {hid}")
        else:
            for m in METRICS:
                o = old["hotspots"][hid].get(m)
                n = metrics.get(m)
                if o is not None and n is not None and n > o:
                    problems.append(
                        f"hotspot metric raised: {hid} {m} {o}->{n}")
    if new["recorded_at"] < old["recorded_at"]:
        problems.append("recorded_at moved backwards")
    return {"verdict": "transition_refused" if problems
            else "transition_ok",
            "problems": problems}
