"""Production-assert ratchet (coding workshop 21, pure slice).

An ``assert`` in shipped code is validation that vanishes under
``python -O`` / ``PYTHONOPTIMIZE``: the guard, its message, and any
call inside it are stripped at compile time.  A tuple assert
(``assert (cond, "msg")``) is worse — a non-empty tuple is always
truthy, so it never fails in any mode.  Tests may assert freely;
production code should raise a named error instead.

This organ statically finds assert sites in non-test sources,
classifies them, and ratchets them so a new site regresses even
when the total falls.  Pure stdlib over path->text mappings: no
I/O, no wiring, no census move.  Slice 2 is the repo door, a
baseline file, and a CI gate.

House rules honoured: garbage is ``bad_input`` naming the field,
empty is never clean, exclusions are counted with unused patterns
named, the denominator is always named, and a baseline transition
may only tighten.
"""

from __future__ import annotations

import ast
import fnmatch
from datetime import datetime, timezone
from typing import Any

__all__ = [
    "scan_asserts",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

_KINDS = (
    "tuple_assert",
    "constant_assert",
    "assert_false",
    "side_effect_assert",
    "guard_assert",
)


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail}


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    base = parts[-1]
    if base == "conftest.py":
        return True
    if base.startswith("test_") and base.endswith(".py"):
        return True
    if base.endswith("_test.py"):
        return True
    return any(part in ("tests", "test") for part in parts[:-1])


def _excluded(path: str, patterns: tuple[str, ...]) -> str | None:
    for pattern in patterns:
        if fnmatch.fnmatch(path, pattern):
            return pattern
        if pattern.endswith("/") and path.startswith(pattern):
            return pattern
        if path == pattern:
            return pattern
    return None


def _validate_exclusions(value: Any) -> tuple[str, ...] | dict[str, Any]:
    if isinstance(value, str) or not isinstance(value, (tuple, list)):
        return _bad("exclusions", "exclusions must be a tuple/list of patterns")
    for item in value:
        if not isinstance(item, str) or not item:
            return _bad("exclusions", "every exclusion pattern must be a non-empty string")
    return tuple(value)


def _parse_time(value: Any, field: str) -> float | dict[str, Any]:
    if isinstance(value, bool):
        return _bad(field, f"{field} must be epoch seconds or an ISO timestamp")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return _bad(field, f"{field} is not a parseable ISO timestamp")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    return _bad(field, f"{field} must be epoch seconds or an ISO timestamp")


def _classify(node: ast.Assert) -> tuple[str, dict[str, Any]]:
    test = node.test
    detail: dict[str, Any] = {"has_message": node.msg is not None}
    if isinstance(test, ast.Tuple):
        # assert (cond, "msg") — a non-empty tuple is always truthy.
        detail["tuple_length"] = len(test.elts)
        return "tuple_assert", detail
    if isinstance(test, ast.Constant):
        if test.value:
            return "constant_assert", detail
        return "assert_false", detail
    call_in_test = any(isinstance(n, ast.Call) for n in ast.walk(test))
    call_in_msg = node.msg is not None and any(
        isinstance(n, ast.Call) for n in ast.walk(node.msg)
    )
    if call_in_test or call_in_msg:
        detail["call_in"] = "test" if call_in_test else "message"
        return "side_effect_assert", detail
    return "guard_assert", detail


def _isinstance_narrowing(node: ast.Assert) -> bool:
    return (
        isinstance(node.test, ast.Call)
        and isinstance(node.test.func, ast.Name)
        and node.test.func.id == "isinstance"
    )


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.qualname: list[str] = []
        self.guard_stack: list[str] = []  # "debug" | "type_checking"
        self.sites: list[dict[str, Any]] = []
        self.exempt_debug = 0
        self.exempt_type_checking = 0
        self._ordinals: dict[tuple[str, str], int] = {}

    def _visit_scoped(self, node: ast.AST, name: str) -> None:
        self.qualname.append(name)
        self.generic_visit(node)
        self.qualname.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_scoped(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_scoped(node, node.name)

    def visit_If(self, node: ast.If) -> None:
        guard = None
        if isinstance(node.test, ast.Name) and node.test.id == "__debug__":
            guard = "debug"
        elif isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
            guard = "type_checking"
        elif (
            isinstance(node.test, ast.Attribute)
            and node.test.attr == "TYPE_CHECKING"
        ):
            guard = "type_checking"
        if guard is None:
            self.generic_visit(node)
            return
        # Positive branch only: the else branch runs precisely when
        # asserts are stripped, so asserts there are still flagged.
        self.guard_stack.append(guard)
        for child in node.body:
            self.visit(child)
        self.guard_stack.pop()
        for child in node.orelse:
            self.visit(child)

    def visit_Assert(self, node: ast.Assert) -> None:
        if "debug" in self.guard_stack:
            self.exempt_debug += 1
            return
        if "type_checking" in self.guard_stack:
            self.exempt_type_checking += 1
            return
        kind, detail = _classify(node)
        if _isinstance_narrowing(node):
            detail["isinstance_narrowing"] = True
        qualname = ".".join(self.qualname) if self.qualname else "<module>"
        key = (qualname, kind)
        ordinal = self._ordinals.get(key, 0)
        self._ordinals[key] = ordinal + 1
        self.sites.append(
            {
                "id": f"{self.path}:{qualname}:{kind}#{ordinal}",
                "path": self.path,
                "qualname": qualname,
                "kind": kind,
                "line": node.lineno,
                **detail,
            }
        )


def scan_asserts(
    sources: Any,
    *,
    exclusions: Any = (),
    include_test_files: Any = False,
) -> dict[str, Any]:
    """Scan path->text sources for production assert sites.

    Verdicts: ``asserts_found``, ``clean`` (scanned, denominator
    named, zero flagged), ``no_assert_sites`` (never read as clean
    without a denominator), ``unknown`` (a file did not parse, or
    everything was excluded), ``no_sources``, ``bad_input``.
    """
    if not isinstance(sources, dict):
        return _bad("sources", "sources must be a path->text mapping")
    if not isinstance(include_test_files, bool):
        return _bad("include_test_files", "include_test_files must be a bool")
    patterns = _validate_exclusions(exclusions)
    if isinstance(patterns, dict):
        return patterns
    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return _bad("sources", "every source path must be a non-empty string")
        if not isinstance(text, str):
            return _bad("sources", f"source {path!r} text must be a string")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "denominator": _denominator()}

    sites: list[dict[str, Any]] = []
    unknown_files: list[str] = []
    used_patterns: set[str] = set()
    files_scanned = 0
    excluded_files = 0
    exempt_test_sites = 0
    exempt_debug = 0
    exempt_type_checking = 0

    for path in sorted(sources):
        pattern = _excluded(path, patterns)
        if pattern is not None:
            used_patterns.add(pattern)
            excluded_files += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            unknown_files.append(path)
            continue
        files_scanned += 1
        scanner = _Scanner(path)
        scanner.visit(tree)
        exempt_debug += scanner.exempt_debug
        exempt_type_checking += scanner.exempt_type_checking
        if _is_test_path(path) and not include_test_files:
            exempt_test_sites += len(scanner.sites)
            continue
        sites.extend(scanner.sites)

    counts = {kind: 0 for kind in _KINDS}
    for site in sites:
        counts[site["kind"]] += 1
    denominator = _denominator(
        files_scanned=files_scanned,
        files_supplied=len(sources),
        excluded_files=excluded_files,
        assert_sites=len(sites)
        + exempt_test_sites
        + exempt_debug
        + exempt_type_checking,
        flagged=len(sites),
        exempt_test_sites=exempt_test_sites,
        exempt_debug_guarded=exempt_debug,
        exempt_type_checking=exempt_type_checking,
        unknown_files=len(unknown_files),
    )
    result: dict[str, Any] = {
        "sites": sites,
        "counts": counts,
        "denominator": denominator,
        "exclusions": list(patterns),
        "unused_exclusions": [p for p in patterns if p not in used_patterns],
        "unknown_files": unknown_files,
    }
    if unknown_files:
        result["verdict"] = "unknown"
        result["detail"] = "unparseable files named in unknown_files"
    elif files_scanned == 0:
        result["verdict"] = "unknown"
        result["detail"] = "every supplied file was excluded"
    elif sites:
        result["verdict"] = "asserts_found"
    elif denominator["assert_sites"] == 0:
        result["verdict"] = "no_assert_sites"
    else:
        result["verdict"] = "clean"
    return result


def _denominator(**values: int) -> dict[str, int]:
    base = {
        "files_scanned": 0,
        "files_supplied": 0,
        "excluded_files": 0,
        "assert_sites": 0,
        "flagged": 0,
        "exempt_test_sites": 0,
        "exempt_debug_guarded": 0,
        "exempt_type_checking": 0,
        "unknown_files": 0,
    }
    base.update(values)
    return base


def make_baseline(scan: Any, *, recorded_at: Any) -> dict[str, Any]:
    if not isinstance(scan, dict) or "verdict" not in scan:
        return _bad("scan", "scan must be a scan_asserts result")
    if scan["verdict"] in ("bad_input", "unknown", "no_sources"):
        return _bad("scan", f"cannot baseline a {scan['verdict']} scan")
    stamp = _parse_time(recorded_at, "recorded_at")
    if isinstance(stamp, dict):
        return stamp
    return {
        "sites": sorted(site["id"] for site in scan["sites"]),
        "total": len(scan["sites"]),
        "exclusions": list(scan["exclusions"]),
        "recorded_at": stamp,
    }


def _validate_baseline(baseline: Any, field: str) -> dict[str, Any] | None:
    if not isinstance(baseline, dict):
        return _bad(field, f"{field} must be a baseline mapping")
    sites = baseline.get("sites")
    if not isinstance(sites, list) or not all(isinstance(s, str) for s in sites):
        return _bad(field, f"{field}.sites must be a list of site ids")
    if len(set(sites)) != len(sites):
        return _bad(field, f"{field}.sites contains duplicates")
    patterns = _validate_exclusions(baseline.get("exclusions", ()))
    if isinstance(patterns, dict):
        return _bad(field, f"{field}.exclusions is invalid")
    if isinstance(_parse_time(baseline.get("recorded_at"), "recorded_at"), dict):
        return _bad(field, f"{field}.recorded_at is invalid")
    return None


def check_ratchet(
    scan: Any,
    baseline: Any,
    *,
    now: Any,
    max_age_days: Any = 90,
) -> dict[str, Any]:
    """A new assert site regresses even when the total falls."""
    if not isinstance(scan, dict) or "verdict" not in scan:
        return _bad("scan", "scan must be a scan_asserts result")
    if scan["verdict"] == "bad_input":
        return scan
    error = _validate_baseline(baseline, "baseline")
    if error is not None:
        return error
    stamp = _parse_time(now, "now")
    if isinstance(stamp, dict):
        return stamp
    if isinstance(max_age_days, bool) or not isinstance(max_age_days, (int, float)):
        return _bad("max_age_days", "max_age_days must be a number")
    if max_age_days <= 0:
        return _bad("max_age_days", "max_age_days must be positive")
    if scan["verdict"] in ("unknown", "no_sources"):
        return {
            "verdict": "unknown",
            "detail": f"a {scan['verdict']} scan cannot ratchet",
        }
    recorded = _parse_time(baseline["recorded_at"], "recorded_at")
    assert isinstance(recorded, float)
    age_days = (stamp - recorded) / 86400.0
    stale = age_days > max_age_days or age_days < 0
    current = {site["id"] for site in scan["sites"]}
    known = set(baseline["sites"])
    new_sites = sorted(current - known)
    removed_sites = sorted(known - current)
    widened = sorted(set(scan["exclusions"]) - set(baseline.get("exclusions", ())))
    result: dict[str, Any] = {
        "new_sites": new_sites,
        "removed_sites": removed_sites,
        "widened_exclusions": widened,
        "total": len(current),
        "baseline_total": len(known),
        "stale_baseline": stale,
        "baseline_age_days": round(age_days, 3),
    }
    if new_sites or widened:
        result["verdict"] = "regression"
    elif stale:
        result["verdict"] = "stale_baseline"
    else:
        result["verdict"] = "ratchet_ok"
    return result


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    """Tighten-only: no blessed new sites, no added exclusions."""
    for field, baseline in (("old", old), ("new", new)):
        error = _validate_baseline(baseline, field)
        if error is not None:
            return error
    blessed = sorted(set(new["sites"]) - set(old["sites"]))
    added_exclusions = sorted(
        set(new.get("exclusions", ())) - set(old.get("exclusions", ()))
    )
    problems: list[str] = []
    if blessed:
        problems.append(f"blesses {len(blessed)} site(s) absent from the old baseline")
    if added_exclusions:
        problems.append("adds exclusions")
    if len(new["sites"]) > len(old["sites"]):
        problems.append("raises the total")
    old_stamp = _parse_time(old["recorded_at"], "recorded_at")
    new_stamp = _parse_time(new["recorded_at"], "recorded_at")
    if isinstance(old_stamp, float) and isinstance(new_stamp, float):
        if new_stamp < old_stamp:
            problems.append("recorded_at moves backwards")
    if problems:
        return {
            "verdict": "transition_refused",
            "problems": problems,
            "blessed_sites": blessed,
            "added_exclusions": added_exclusions,
        }
    return {
        "verdict": "transition_ok",
        "removed_sites": sorted(set(old["sites"]) - set(new["sites"])),
        "total": len(new["sites"]),
    }
