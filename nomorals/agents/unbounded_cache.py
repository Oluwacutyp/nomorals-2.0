"""Unbounded-cache ratchet (workshop 22).

Devon is a long-running process. ``@functools.cache`` and
``@lru_cache(maxsize=None)`` never evict: every distinct argument
tuple is retained for the life of the process, so a cache keyed by
user input, paths, or ids grows without bound until the box swaps
or dies. Two sharper forms ride along:

- ``lru_cache``/``cache`` on a *method* keys on ``self``, so every
  instance ever created is pinned forever — the classic self-leak.
- caching an ``async def`` stores coroutine objects; the second
  caller with the same arguments awaits an already-awaited
  coroutine and gets ``RuntimeError`` (or a stale result).

Bounded caches (``maxsize=<positive int>``) are counted, not
flagged. A zero-argument cached function holds exactly one entry
and is exempt, counted. ``cached_property`` is per-instance and
exempt, counted. A non-literal ``maxsize`` is ``unknown`` — named,
never guessed clean. Unknown decorator receivers are never
guessed; shadowed ``functools`` roots are skipped and counted.

Pure stdlib over path->text mappings. No I/O, no wiring.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone

__all__ = [
    "scan_unbounded_caches",
    "check_ratchet",
    "make_baseline",
    "validate_baseline_transition",
]

_CACHE_NAMES = {"cache", "lru_cache"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _excluded(path, patterns):
    for pat in patterns:
        if pat.endswith("/") and path.startswith(pat):
            return pat
        if path == pat or fnmatch.fnmatch(path, pat):
            return pat
    return None


def _imports(tree):
    """Map local names to functools cache callables; track shadowed roots."""
    direct = {}  # local name -> 'cache'|'lru_cache'|'cached_property'
    modules = {}  # local name -> 'functools'
    shadowed = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "functools":
                    modules[a.asname or "functools"] = "functools"
        elif isinstance(node, ast.ImportFrom):
            if node.module == "functools":
                for a in node.names:
                    if a.name in _CACHE_NAMES or a.name == "cached_property":
                        direct[a.asname or a.name] = a.name
    # A later assignment/def rebinding a module alias shadows it.
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
    for alias in list(modules):
        if alias in bound and alias != "functools":
            shadowed.add(alias)
            del modules[alias]
    if "functools" in bound and "functools" in modules:
        # `functools = something` rebinds the root; cannot trust it.
        shadowed.add("functools")
        del modules["functools"]
    return direct, modules, shadowed


def _decorator_kind(dec, direct, modules):
    """Return (cache_name, call_node_or_None) or None if not a cache decorator."""
    call = dec if isinstance(dec, ast.Call) else None
    func = call.func if call else dec
    if isinstance(func, ast.Name) and func.id in direct:
        return direct[func.id], call
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id in modules
        and func.attr in _CACHE_NAMES | {"cached_property"}
    ):
        return func.attr, call
    return None


def _maxsize_state(call):
    """bounded | unbounded | unknown | invalid for an lru_cache call."""
    if call is None:
        return "unbounded"  # bare @lru_cache without parentheses is invalid
    # positional maxsize
    value = None
    seen = False
    if call.args:
        value, seen = call.args[0], True
    for kw in call.keywords:
        if kw.arg == "maxsize":
            value, seen = kw.value, True
        elif kw.arg is None:
            return "unknown"  # **kwargs may carry maxsize
    if not seen:
        return "bounded"  # lru_cache() default maxsize=128
    if isinstance(value, ast.Constant):
        if value.value is None:
            return "unbounded"
        if isinstance(value.value, bool):
            return "invalid"
        if isinstance(value.value, int):
            return "bounded" if value.value > 0 else "invalid"
        return "invalid"
    if isinstance(value, ast.UnaryOp) and isinstance(value.operand, ast.Constant):
        return "invalid"  # negative literal
    return "unknown"


def _arg_count(fn):
    a = fn.args
    return len(a.posonlyargs) + len(a.args) + len(a.kwonlyargs) + (
        1 if a.vararg else 0
    ) + (1 if a.kwarg else 0)


def scan_unbounded_caches(sources, exclusions=(), include_test_files=False):
    """Scan path->text sources for unbounded cache decorator sites."""
    if not isinstance(sources, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in sources.items()
    ):
        return {"verdict": "bad_input", "reason": "sources must be path->text mapping"}
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {}}
    patterns = list(exclusions or ())
    sites, unknown, bounded, exempt = [], [], [], []
    parse_errors, excluded_files, used_patterns = [], [], set()
    shadowed_count = 0
    scanned = 0
    for path in sorted(sources):
        pat = _excluded(path, patterns)
        if pat:
            excluded_files.append(path)
            used_patterns.add(pat)
            continue
        if _is_test_path(path) and not include_test_files:
            exempt.append({"path": path, "kind": "test_file"})
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        scanned += 1
        direct, modules, shadowed = _imports(tree)
        shadowed_count += len(shadowed)

        def visit(node, qual, in_class):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    visit(child, qual + [child.name], True)
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    q = ".".join(qual + [child.name])
                    for dec in child.decorator_list:
                        found = _decorator_kind(dec, direct, modules)
                        if not found:
                            continue
                        name, call = found
                        site = {
                            "path": path,
                            "qualname": q,
                            "decorator": name,
                            "line": child.lineno,
                            "is_method": in_class,
                            "is_async": isinstance(child, ast.AsyncFunctionDef),
                            "arg_count": _arg_count(child),
                        }
                        if name == "cached_property":
                            exempt.append({**site, "kind": "cached_property"})
                            continue
                        state = "unbounded" if name == "cache" else _maxsize_state(call)
                        if state == "bounded":
                            bounded.append({**site, "kind": "bounded"})
                            continue
                        if state == "unknown":
                            unknown.append({**site, "kind": "maxsize_unknown"})
                            continue
                        if state == "invalid":
                            sites.append({**site, "kind": "invalid_maxsize"})
                            continue
                        # unbounded
                        if site["arg_count"] == 0 and not in_class:
                            exempt.append({**site, "kind": "zero_arg_single_entry"})
                            continue
                        if in_class:
                            kind = "method_self_leak"
                        elif site["is_async"]:
                            kind = "async_coroutine_cache"
                        else:
                            kind = "unbounded_cache"
                        sites.append({**site, "kind": kind})
                    visit(child, qual + [child.name], False)
                else:
                    visit(child, qual, in_class)

        visit(tree, [], False)

    # Stable site identity: path:qualname:kind#ordinal, line-independent.
    seen = Counter()
    for s in sites:
        base = f"{s['path']}:{s['qualname']}:{s['kind']}"
        s["id"] = f"{base}#{seen[base]}"
        seen[base] += 1
    counts = dict(Counter(s["kind"] for s in sites))
    unused = [p for p in patterns if p not in used_patterns]
    if parse_errors or unknown:
        verdict = "unknown"
    elif sites:
        verdict = "unbounded_found"
    elif scanned == 0:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "sites": sites,
        "unknown": unknown,
        "bounded": bounded,
        "exempt": exempt,
        "parse_errors": parse_errors,
        "excluded_files": excluded_files,
        "unused_exclusions": unused,
        "shadowed_roots": shadowed_count,
        "files_scanned": scanned,
        "counts": counts,
        "total": len(sites),
        "denominator": (
            f"{scanned} files scanned, {len(bounded)} bounded, "
            f"{len(exempt)} exempt, {len(unknown)} unknown"
        ),
    }


def make_baseline(scan, recorded_at=None):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input", "reason": "scan result required"}
    return {
        "site_ids": sorted(s["id"] for s in scan["sites"]),
        "total": scan.get("total", len(scan["sites"])),
        "counts": dict(scan.get("counts", {})),
        "recorded_at": recorded_at
        or datetime.now(timezone.utc).isoformat(),
    }


def _baseline_age(baseline, now):
    try:
        rec = datetime.fromisoformat(str(baseline.get("recorded_at")))
    except (TypeError, ValueError):
        return "stale_baseline"
    if rec.tzinfo is None:
        rec = rec.replace(tzinfo=timezone.utc)
    if rec > now:
        return "stale_baseline"
    if (now - rec).days > 90:
        return "stale_baseline"
    return None


def check_ratchet(scan, baseline, now=None, exclusions=(), baseline_exclusions=()):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input", "reason": "scan result required"}
    if not isinstance(baseline, dict) or "site_ids" not in baseline:
        return {"verdict": "bad_input", "reason": "baseline with site_ids required"}
    now = now or datetime.now(timezone.utc)
    if set(exclusions) - set(baseline_exclusions):
        return {
            "verdict": "regression",
            "reason": "exclusion_widening",
            "added_exclusions": sorted(set(exclusions) - set(baseline_exclusions)),
        }
    stale = _baseline_age(baseline, now)
    current = {s["id"] for s in scan["sites"]}
    new = sorted(current - set(baseline["site_ids"]))
    fixed = sorted(set(baseline["site_ids"]) - current)
    if new:
        verdict = "regression"
    elif stale:
        verdict = stale
    elif scan.get("verdict") == "unknown":
        verdict = "unknown"
    else:
        verdict = "ok"
    return {
        "verdict": verdict,
        "new_sites": new,
        "fixed_sites": fixed,
        "total": len(current),
        "baseline_total": baseline.get("total", len(baseline["site_ids"])),
        "stale": bool(stale),
    }


def validate_baseline_transition(old, new):
    """Tighten-only: a new baseline may not bless sites the old one lacked."""
    for b in (old, new):
        if not isinstance(b, dict) or "site_ids" not in b:
            return {"verdict": "bad_input", "reason": "baseline with site_ids required"}
    blessed = sorted(set(new["site_ids"]) - set(old["site_ids"]))
    if blessed:
        return {"verdict": "regression", "reason": "blessed_new_sites", "sites": blessed}
    if new.get("total", 0) > old.get("total", 0):
        return {"verdict": "regression", "reason": "total_raised"}
    return {"verdict": "ok", "removed": sorted(set(old["site_ids"]) - set(new["site_ids"]))}


def _fingerprint(scan):
    return hashlib.sha256(
        json.dumps(sorted(s["id"] for s in scan.get("sites", []))).encode()
    ).hexdigest()
