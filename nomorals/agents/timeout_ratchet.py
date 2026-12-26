"""Timeout ratchet: outbound/blocking calls must carry a deadline.

Workshop 15. ``core/retry.py`` already ships a runtime ``TimeoutPolicy``
(every remote call gets a deadline; fail fast) and hang diagnoses name
no-deadline turns as a primary silence mechanism — but nothing statically
finds call sites that bypass the policy: a bare ``requests.get(url)``,
``urlopen(url)`` or ``subprocess.run(cmd)`` can wait forever and eat a
chat worker permanently. Ruff's selected families (E/F/W/I/B/UP/SIM)
include no S113-style timeout rule, and no organ ratchets these sites.

This pure slice scans ``path -> source`` mappings with ``ast`` only:
import-alias resolution, ``timeout=None`` named as explicitly unbounded
(worse than missing, never counted clean), ``timeout=0``/negative named
invalid, ``**kwargs`` sites named unknown rather than guessed, shadowed
roots skipped and counted, unknown receivers never guessed. The ratchet
regresses on a new site even when the total falls; baseline transitions
are tighten-only. No wiring, no census move.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
from collections.abc import Mapping
from typing import Any

__all__ = ["scan_timeouts", "check_ratchet", "validate_baseline_transition", "make_baseline"]

# module -> {attr: timeout keyword name}
_CATALOGUE: dict[str, dict[str, str]] = {
    "requests": {m: "timeout" for m in ("get", "post", "put", "patch", "delete", "head", "options", "request")},
    "httpx": {m: "timeout" for m in ("get", "post", "put", "patch", "delete", "head", "options", "request", "stream")},
    "urllib.request": {"urlopen": "timeout"},
    "subprocess": {m: "timeout" for m in ("run", "call", "check_call", "check_output")},
    "socket": {"create_connection": "timeout"},
    "aiohttp": {"ClientSession": "timeout"},
    "http.client": {"HTTPConnection": "timeout", "HTTPSConnection": "timeout"},
}
# positional index of timeout where the stdlib signature allows it
_POSITIONAL: dict[tuple[str, str], int] = {
    ("urllib.request", "urlopen"): 2,  # url, data, timeout
    ("socket", "create_connection"): 1,  # address, timeout
    ("http.client", "HTTPConnection"): 2,  # host, port, timeout
    ("http.client", "HTTPSConnection"): 2,
}


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail, "sites": [], "counts": {}}


def _aliases(tree: ast.Module) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """root name -> module; bare name -> (module, attr)."""
    roots: dict[str, str] = {}
    bare: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in _CATALOGUE:
                    roots[a.asname or a.name.split(".")[0]] = a.name
                elif a.name.split(".")[0] in ("urllib", "http"):
                    roots[a.asname or a.name.split(".")[0]] = a.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                full = f"{node.module}.{a.name}"
                if full in _CATALOGUE:  # from urllib import request
                    roots[a.asname or a.name] = full
                elif node.module in _CATALOGUE and a.name in _CATALOGUE[node.module]:
                    bare[a.asname or a.name] = (node.module, a.name)
    return roots, bare


def _shadowed(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for a in (*args.posonlyargs, *args.args, *args.kwonlyargs):
                names.add(a.arg)
            if args.vararg:
                names.add(args.vararg.arg)
            if args.kwarg:
                names.add(args.kwarg.arg)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def _resolve(call: ast.Call, roots: dict[str, str], bare: dict[str, tuple[str, str]]) -> tuple[str, str] | None:
    f = call.func
    if isinstance(f, ast.Name) and f.id in bare:
        return bare[f.id]
    if isinstance(f, ast.Attribute):
        parts: list[str] = []
        cur: ast.expr = f
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name) and cur.id in roots:
            parts.reverse()
            module = roots[cur.id]
            # urllib.request.urlopen via `import urllib.request`
            if len(parts) >= 2 and f"{module}.{parts[0]}" in _CATALOGUE:
                module, parts = f"{module}.{parts[0]}", parts[1:]
            if len(parts) == 1 and module in _CATALOGUE and parts[0] in _CATALOGUE[module]:
                return module, parts[0]
    return None


def _timeout_state(call: ast.Call, module: str, attr: str) -> str:
    kw_name = _CATALOGUE[module][attr]
    for kw in call.keywords:
        if kw.arg == kw_name:
            v = kw.value
            if isinstance(v, ast.Constant):
                if v.value is None:
                    return "unbounded_none"
                if isinstance(v.value, (int, float)) and not isinstance(v.value, bool):
                    return "bounded" if v.value > 0 else "invalid_nonpositive"
            return "bounded_expression"
    pos = _POSITIONAL.get((module, attr))
    if pos is not None and len(call.args) > pos:
        v = call.args[pos]
        if isinstance(v, ast.Constant) and v.value is None:
            return "unbounded_none"
        return "bounded_expression"
    if any(kw.arg is None for kw in call.keywords):
        return "unknown_kwargs"
    return "missing"


def scan_timeouts(sources: Any, *, exclusions: Any = ()) -> dict[str, Any]:
    if not isinstance(sources, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in sources.items()
    ):
        return _bad("sources", "expected mapping of path -> source text")
    if not isinstance(exclusions, (list, tuple)) or not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions", "expected list/tuple of path patterns")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {"files": 0},
                "detail": "empty source mapping is not a clean scan"}

    sites: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    excluded_files: list[str] = []
    used_exclusions: set[str] = set()
    shadowed_skips = 0
    bounded = 0

    for path in sorted(sources):
        matched = [e for e in exclusions if fnmatch.fnmatch(path, e) or path.startswith(e.rstrip("/") + "/")]
        if matched:
            excluded_files.append(path)
            used_exclusions.update(matched)
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append(f"{path}: {exc.msg} line {exc.lineno}")
            continue
        roots, bare = _aliases(tree)
        shadowed = _shadowed(tree) & (set(roots) | set(bare))
        # enclosing qualname per node
        parents: dict[int, str] = {}

        def visit(node: ast.AST, qual: str) -> None:
            for child in ast.iter_child_nodes(node):
                q = qual
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    q = f"{qual}.{child.name}" if qual else child.name
                parents[id(child)] = q
                visit(child, q)

        visit(tree, "")
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            root = f.id if isinstance(f, ast.Name) else None
            cur: ast.expr = f
            while isinstance(cur, ast.Attribute):
                cur = cur.value
            if isinstance(cur, ast.Name):
                root = cur.id
            resolved = _resolve(node, roots, bare)
            if resolved is None:
                continue
            if root in shadowed:
                shadowed_skips += 1
                continue
            module, attr = resolved
            state = _timeout_state(node, module, attr)
            qual = parents.get(id(node), "") or "<module>"
            site_id = hashlib.sha256(
                f"{path}|{qual}|{module}.{attr}|{node.lineno}".encode()).hexdigest()[:16]
            entry = {"id": site_id, "path": path, "line": node.lineno,
                     "qualname": qual, "call": f"{module}.{attr}", "state": state}
            if state in ("bounded", "bounded_expression"):
                bounded += 1
            elif state == "unknown_kwargs":
                unknown.append(entry)
            else:
                sites.append(entry)

    counts = {
        "files": len(sources), "excluded_files": len(excluded_files),
        "bounded_calls": bounded, "unbounded_sites": len(sites),
        "unknown_kwargs_sites": len(unknown), "shadowed_skips": shadowed_skips,
        "parse_errors": len(parse_errors),
        "unused_exclusions": sorted(set(exclusions) - used_exclusions),
    }
    if parse_errors:
        verdict = "unknown"
    elif sites:
        verdict = "unbounded_found"
    elif unknown:
        verdict = "unknown"
    elif bounded == 0:
        verdict = "no_catalogue_calls"
    else:
        verdict = "clean"
    return {"verdict": verdict, "sites": sites, "unknown_sites": unknown,
            "parse_errors": parse_errors, "excluded_files": excluded_files,
            "counts": counts}


def make_baseline(scan: Any, *, recorded_at: Any, exclusions: Any = ()) -> dict[str, Any]:
    if not isinstance(scan, Mapping) or "sites" not in scan:
        return _bad("scan", "expected scan_timeouts result")
    if not isinstance(recorded_at, (int, float)) or isinstance(recorded_at, bool):
        return _bad("recorded_at", "expected epoch seconds number")
    return {"site_ids": sorted(s["id"] for s in scan["sites"]),
            "ceiling": len(scan["sites"]), "exclusions": list(exclusions),
            "recorded_at": recorded_at}


def _baseline_ok(b: Any) -> bool:
    return (isinstance(b, Mapping) and isinstance(b.get("site_ids"), list)
            and all(isinstance(x, str) for x in b["site_ids"])
            and isinstance(b.get("ceiling"), int)
            and isinstance(b.get("recorded_at"), (int, float)))


def check_ratchet(scan: Any, baseline: Any, *, now: Any,
                  max_age_s: Any = 90 * 86400) -> dict[str, Any]:
    if not isinstance(scan, Mapping) or "sites" not in scan:
        return _bad("scan", "expected scan_timeouts result")
    if not _baseline_ok(baseline):
        return _bad("baseline", "expected make_baseline result")
    if not isinstance(now, (int, float)) or isinstance(now, bool):
        return _bad("now", "expected epoch seconds number")
    age = now - baseline["recorded_at"]
    if age < 0 or age > max_age_s:
        return {"verdict": "stale_baseline", "age_s": age,
                "detail": "baseline future-dated or older than max_age_s; re-measure"}
    current = {s["id"]: s for s in scan["sites"]}
    new = [current[i] for i in sorted(set(current) - set(baseline["site_ids"]))]
    regressions: list[str] = []
    if new:
        regressions.append(f"{len(new)} new unbounded site(s)")
    if len(current) > baseline["ceiling"]:
        regressions.append(f"total {len(current)} above ceiling {baseline['ceiling']}")
    scan_excl = set(scan.get("counts", {}).get("unused_exclusions", []))
    return {"verdict": "regression" if regressions else "ok",
            "new_sites": new, "regressions": regressions,
            "total": len(current), "ceiling": baseline["ceiling"],
            "unused_exclusions": sorted(scan_excl)}


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    if not _baseline_ok(old) or not _baseline_ok(new):
        return _bad("baseline", "expected make_baseline results")
    problems: list[str] = []
    if new["ceiling"] > old["ceiling"]:
        problems.append("ceiling raised")
    blessed = sorted(set(new["site_ids"]) - set(old["site_ids"]))
    if blessed:
        problems.append(f"{len(blessed)} new site(s) blessed into baseline")
    added_excl = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if added_excl:
        problems.append(f"exclusions added: {added_excl}")
    return {"verdict": "widening_refused" if problems else "tighten_only_ok",
            "problems": problems}
