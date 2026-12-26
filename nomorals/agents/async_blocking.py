"""Async blocking-call ratchet (coding workshop 13).

Devon is async at the seams that matter — gateway, channels, media —
so one synchronous call inside an ``async def`` does not just slow its
own task, it freezes the event loop for every other agent sharing it.
``time.sleep``, a ``requests.get``, ``subprocess.run`` or a bare
``input()`` on the loop is a society-wide stall wearing a local costume.

What already exists, checked before building this (full recursive tree
at main Wave227, 9,942 entries; 522 open PR titles/branches):

* ``tools/lint.py`` runs ruff; ``pyproject.toml`` ruff ``select`` is
  E/F/W/I/B/UP/SIM — no ASYNC family, so ruff never flags a blocking
  call on the loop. Makefile ``lint``/``gates`` and the pre-commit
  config run that same ruff ratchet and nothing async-shaped.
* ``tests/test_no_direct_clock.py`` ratchets wall-clock reads in
  *tests*; it says nothing about blocking calls in production async
  code. ``agents/complexity.py`` classifies prompts for routing.
* Workshops 1-12 organs (mutation, directory, contract-net,
  attenuation, API-break, flaky tribunal, type contract, clone
  ratchet, verdict synthesis, seat solver, stigmergy, semantic
  merge), PR52 team_os and PR53 verification fabric: none scans
  async bodies for synchronous calls.

Scoped claim: no organ finds blocking synchronous calls inside
``async def`` bodies, resolves them through import aliases, and
ratchets them so a new site regresses even when the total falls.
Challenged to Merlin (seam) and Vrede (surface) in the PR body;
scoped and unverified by a second seat until they land.

Pure slice: plain mappings in, plain dicts out, no I/O, no wiring, no
census move. Sources are parsed with ``ast`` and never executed.

Honesty rules, same as the sibling ratchets:

* A call counts only when it executes inline on the loop: direct calls
  in an async body, including class bodies defined there (they run at
  definition time) and comprehensions. Nested sync ``def``/``lambda``
  bodies are deferred — counted and named, never silently scanned as
  inline and never silently ignored. ``asyncio.to_thread(time.sleep,
  1)`` passes a reference, not a call, and is not flagged.
* ``await time.sleep(1)`` still blocks before it errors; it counts,
  with ``awaited=True`` named.
* Resolution is through the file's own imports (``import subprocess
  as sp``, ``from time import sleep``). A catalogue root used without
  an import counts with ``resolution="unimported_name"``; a root the
  file itself defines or assigns is shadowed — skipped and counted,
  never guessed at. Distinctive attribute names (``read_text``) count
  with ``resolution="attribute_name"`` so a reviewer can discount
  them. Unknown receivers (``session.get``) are not guessed.
* Empty is never a pass: no sources, no async functions, and parse
  errors each get their own named verdict. Garbage is ``bad_input``
  naming the field. Exclusions are counted, unused patterns named,
  and widening exclusions against a baseline is a regression.
"""

from __future__ import annotations

import ast
import fnmatch
from collections import Counter
from collections.abc import Mapping

__all__ = [
    "BLOCKING_CALLS",
    "scan_async_blocking",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

#: qualified name -> (category, severity). Exact catalogue only; an
#: unlisted call is unknown, not assumed safe or assumed blocking.
BLOCKING_CALLS: dict[str, tuple[str, str]] = {
    "time.sleep": ("sleep", "high"),
    "input": ("stdin", "high"),
    "open": ("file_io", "medium"),
    "os.system": ("process", "high"),
    "os.popen": ("process", "high"),
    "subprocess.run": ("process", "high"),
    "subprocess.call": ("process", "high"),
    "subprocess.check_call": ("process", "high"),
    "subprocess.check_output": ("process", "high"),
    "subprocess.getoutput": ("process", "high"),
    "subprocess.getstatusoutput": ("process", "high"),
    "subprocess.Popen": ("process_spawn", "medium"),
    "requests.get": ("network", "high"),
    "requests.post": ("network", "high"),
    "requests.put": ("network", "high"),
    "requests.patch": ("network", "high"),
    "requests.delete": ("network", "high"),
    "requests.head": ("network", "high"),
    "requests.options": ("network", "high"),
    "requests.request": ("network", "high"),
    "httpx.get": ("network", "high"),
    "httpx.post": ("network", "high"),
    "httpx.put": ("network", "high"),
    "httpx.patch": ("network", "high"),
    "httpx.delete": ("network", "high"),
    "httpx.head": ("network", "high"),
    "httpx.options": ("network", "high"),
    "httpx.request": ("network", "high"),
    "urllib.request.urlopen": ("network", "high"),
    "socket.create_connection": ("network", "high"),
    "socket.getaddrinfo": ("dns", "medium"),
    "shutil.copy": ("file_io", "medium"),
    "shutil.copy2": ("file_io", "medium"),
    "shutil.copytree": ("file_io", "medium"),
    "shutil.move": ("file_io", "medium"),
    "sqlite3.connect": ("database", "medium"),
}

#: Attribute names distinctive enough to flag on any receiver, named
#: as attribute-name resolution so reviewers can discount them.
_ATTRIBUTE_CALLS: dict[str, tuple[str, str]] = {
    "read_text": ("file_io", "medium"),
    "write_text": ("file_io", "medium"),
    "read_bytes": ("file_io", "medium"),
    "write_bytes": ("file_io", "medium"),
}

_CATALOGUE_ROOTS = frozenset(name.split(".")[0] for name in BLOCKING_CALLS)


def _bad(field: str, detail: str) -> dict:
    return {"verdict": "bad_input", "field": field, "detail": detail}


def _dotted(node: ast.expr) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


class _FileScan:
    def __init__(self, path: str, tree: ast.Module) -> None:
        self.path = path
        self.aliases: dict[str, str] = {}
        self.shadowed: set[str] = set()
        self.sites: list[dict] = []
        self.async_functions = 0
        self.deferred_bodies = 0
        self.shadowed_skipped = 0
        self._collect_imports(tree)

    def _collect_imports(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self.aliases[alias.asname] = alias.name
                    else:
                        root = alias.name.split(".")[0]
                        self.aliases[root] = root
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    for alias in node.names:
                        self.aliases[alias.asname or alias.name] = (
                            f"{node.module}.{alias.name}"
                        )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                self.shadowed.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                self.shadowed.add(node.id)
        # An imported name is not shadowed by its own import binding;
        # only a local definition/assignment of a catalogue root that
        # was never imported counts as shadowing.
        self.shadowed -= set(self.aliases)

    def _resolve(self, dotted: str) -> tuple[str, str] | None:
        root, _, rest = dotted.partition(".")
        if root in self.aliases:
            qualified = self.aliases[root] + (f".{rest}" if rest else "")
            if qualified in BLOCKING_CALLS:
                return qualified, "import"
            return None
        if root in self.shadowed and root in _CATALOGUE_ROOTS:
            self.shadowed_skipped += 1
            return None
        if dotted in BLOCKING_CALLS:
            return dotted, "unimported_name"
        return None

    def run(self, tree: ast.Module) -> None:
        self._walk_body(tree.body, qualname="", on_loop=False)

    def _walk_body(self, body: list[ast.stmt], qualname: str,
                   on_loop: bool) -> None:
        for stmt in body:
            self._walk(stmt, qualname, on_loop, awaited=False)

    def _walk(self, node: ast.AST, qualname: str, on_loop: bool,
              awaited: bool) -> None:
        if isinstance(node, ast.AsyncFunctionDef):
            self.async_functions += 1
            inner = f"{qualname}.{node.name}" if qualname else node.name
            for deco in node.decorator_list:
                self._walk(deco, qualname, on_loop, awaited=False)
            self._walk_body(node.body, inner, on_loop=True)
            return
        if isinstance(node, ast.FunctionDef):
            inner = f"{qualname}.{node.name}" if qualname else node.name
            for deco in node.decorator_list:
                self._walk(deco, qualname, on_loop, awaited=False)
            if on_loop:
                # Defined on the loop, executed later (maybe in a
                # thread, maybe not) — deferred, named, not inline.
                self.deferred_bodies += 1
                return
            self._walk_body(node.body, inner, on_loop=False)
            return
        if isinstance(node, ast.Lambda):
            if on_loop:
                self.deferred_bodies += 1
            return
        if isinstance(node, ast.ClassDef):
            inner = f"{qualname}.{node.name}" if qualname else node.name
            for deco in node.decorator_list:
                self._walk(deco, qualname, on_loop, awaited=False)
            for base in node.bases:
                self._walk(base, qualname, on_loop, awaited=False)
            # A class body executes at definition time: inline when
            # the class is defined on the loop.
            self._walk_body(node.body, inner, on_loop=on_loop)
            return
        if isinstance(node, ast.Await):
            self._walk(node.value, qualname, on_loop, awaited=True)
            return
        if isinstance(node, ast.Call) and on_loop:
            self._check_call(node, qualname, awaited)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qualname, on_loop, awaited=False)

    def _check_call(self, node: ast.Call, qualname: str,
                    awaited: bool) -> None:
        dotted = _dotted(node.func)
        resolved = self._resolve(dotted) if dotted else None
        if resolved is None and isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr in _ATTRIBUTE_CALLS:
                resolved = (f".{attr}", "attribute_name")
        if resolved is None:
            return
        call, resolution = resolved
        category, severity = (
            BLOCKING_CALLS.get(call) or _ATTRIBUTE_CALLS[call[1:]]
        )
        self.sites.append({
            "path": self.path,
            "qualname": qualname or "<module>",
            "line": node.lineno,
            "call": call,
            "category": category,
            "severity": severity,
            "awaited": awaited,
            "resolution": resolution,
            "identity": f"{self.path}::{qualname or '<module>'}::{call}",
        })


def _excluded(path: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        if pattern.endswith("/"):
            if path.startswith(pattern):
                return pattern
        elif path == pattern or fnmatch.fnmatch(path, pattern):
            return pattern
    return None


def scan_async_blocking(sources: object,
                        exclusions: object = ()) -> dict:
    """Scan ``{path: source_text}`` for blocking calls on the loop."""
    if not isinstance(sources, Mapping):
        return _bad("sources", "expected a mapping of path to source text")
    if isinstance(exclusions, (str, bytes)) or not isinstance(
            exclusions, (list, tuple)):
        return _bad("exclusions", "expected a list of path patterns")
    patterns: list[str] = []
    for pattern in exclusions:
        if not isinstance(pattern, str) or not pattern:
            return _bad("exclusions", "every pattern must be a non-empty string")
        patterns.append(pattern)
    if not sources:
        return {"verdict": "no_sources", "sites": [], "files_scanned": 0,
                "async_functions": 0,
                "detail": "empty source mapping is not a clean scan"}

    sites: list[dict] = []
    parse_errors: list[dict] = []
    excluded_files: list[str] = []
    used_patterns: set[str] = set()
    async_functions = 0
    deferred_bodies = 0
    shadowed_skipped = 0
    excluded_sites = 0

    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return _bad("sources", "every path must be a non-empty string")
        if not isinstance(text, str):
            return _bad("sources", f"source for {path!r} is not text")
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        scan = _FileScan(path, tree)
        scan.run(tree)
        async_functions += scan.async_functions
        deferred_bodies += scan.deferred_bodies
        shadowed_skipped += scan.shadowed_skipped
        pattern = _excluded(path, patterns)
        if pattern is not None:
            used_patterns.add(pattern)
            excluded_files.append(path)
            excluded_sites += len(scan.sites)
            continue
        sites.extend(scan.sites)

    sites.sort(key=lambda s: (s["path"], s["line"], s["call"]))
    by_category = dict(Counter(s["category"] for s in sites))
    by_department = dict(Counter(
        s["path"].split("/")[1] if s["path"].startswith("nomorals/")
        and "/" in s["path"][len("nomorals/"):] else "<root>"
        for s in sites))
    if sites:
        verdict = "blocking_found"
    elif parse_errors:
        verdict = "unknown"
    elif async_functions == 0:
        verdict = "no_async_functions"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "complete": not parse_errors,
        "sites": sites,
        "site_count": len(sites),
        "by_category": by_category,
        "by_department": by_department,
        "files_scanned": len(sources),
        "async_functions": async_functions,
        "deferred_bodies": deferred_bodies,
        "shadowed_skipped": shadowed_skipped,
        "parse_errors": parse_errors,
        "excluded_files": sorted(excluded_files),
        "excluded_sites": excluded_sites,
        "exclusions": patterns,
        "unused_exclusions": [p for p in patterns if p not in used_patterns],
    }


def make_baseline(scan: object, recorded_at: object = None) -> dict:
    if not isinstance(scan, Mapping) or "sites" not in scan:
        return _bad("scan", "expected a scan result with sites")
    if recorded_at is not None and not isinstance(recorded_at, (int, float)):
        return _bad("recorded_at", "expected epoch seconds or None")
    identities = Counter(s["identity"] for s in scan["sites"])
    return {
        "sites": dict(sorted(identities.items())),
        "total": sum(identities.values()),
        "exclusions": list(scan.get("exclusions", [])),
        "recorded_at": recorded_at,
    }


def _baseline_counts(baseline: object) -> Counter | dict:
    if not isinstance(baseline, Mapping) or not isinstance(
            baseline.get("sites"), Mapping):
        return _bad("baseline", "expected a baseline with a sites mapping")
    counts: Counter = Counter()
    for identity, count in baseline["sites"].items():
        if not isinstance(identity, str) or not isinstance(count, int) \
                or isinstance(count, bool) or count < 0:
            return _bad("baseline", "site counts must be non-negative ints")
        if count:
            counts[identity] = count
    return counts


def check_ratchet(scan: object, baseline: object,
                  now_s: object = None,
                  max_age_s: object = None) -> dict:
    """A new site regresses even when the total falls."""
    if not isinstance(scan, Mapping) or "sites" not in scan:
        return _bad("scan", "expected a scan result with sites")
    if scan.get("verdict") in ("bad_input", "no_sources",
                               "no_async_functions", "unknown"):
        return {"verdict": "unknown",
                "detail": f"scan verdict {scan.get('verdict')!r} cannot "
                          "prove the ratchet",
                "scan_verdict": scan.get("verdict")}
    base = _baseline_counts(baseline)
    if not isinstance(base, Counter):
        return base
    current = Counter(s["identity"] for s in scan["sites"])
    new_sites = sorted((current - base).elements())
    removed_sites = sorted((base - current).elements())
    base_exclusions = set(baseline.get("exclusions", []))
    scan_exclusions = set(scan.get("exclusions", []))
    added_exclusions = sorted(scan_exclusions - base_exclusions)

    stale = False
    recorded_at = baseline.get("recorded_at")
    if now_s is not None and max_age_s is not None:
        if not isinstance(now_s, (int, float)) or not isinstance(
                max_age_s, (int, float)):
            return _bad("now_s/max_age_s", "expected epoch seconds")
        stale = recorded_at is None or (now_s - recorded_at) > max_age_s \
            or recorded_at > now_s

    if new_sites or added_exclusions:
        verdict = "regression"
    elif stale:
        verdict = "stale_baseline"
    else:
        verdict = "pass"
    return {
        "verdict": verdict,
        "new_sites": new_sites,
        "removed_sites": removed_sites,
        "added_exclusions": added_exclusions,
        "stale_baseline": stale,
        "current_total": sum(current.values()),
        "baseline_total": sum(base.values()),
    }


def validate_baseline_transition(old: object, new: object) -> dict:
    """Baselines only tighten: no added sites, counts, or exclusions."""
    old_counts = _baseline_counts(old)
    if not isinstance(old_counts, Counter):
        return old_counts
    new_counts = _baseline_counts(new)
    if not isinstance(new_counts, Counter):
        return new_counts
    added = sorted((new_counts - old_counts).elements())
    added_exclusions = sorted(
        set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if added or added_exclusions:
        return {"verdict": "regression", "added_sites": added,
                "added_exclusions": added_exclusions,
                "detail": "a baseline transition may only tighten"}
    return {"verdict": "pass", "added_sites": [],
            "added_exclusions": [],
            "removed_sites": sorted((old_counts - new_counts).elements())}
