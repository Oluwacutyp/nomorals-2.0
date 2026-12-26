"""Naive-datetime ratchet (workshop 16, pure slice).

The clock inventory in ``core/clock.py`` counts ``datetime.now()``
sites by shape, but never asks whether the value carries a
timezone: its regex matches ``datetime.(now|today|utcnow)(``
whether or not a ``tz=`` argument follows, and the module has no
naive/aware distinction at all.  ``pulses/timezone.py`` computes
aware instants for the owner (Lagos) against a legacy Denver
anchor, but scans nothing.  Ruff's selected families
(E/F/W/I/B/UP/SIM) include no DTZ rules.

A naive datetime is a wall-clock reading with no zone attached.
Compared or subtracted against an aware one it raises; stored and
re-read in another zone it silently shifts — exactly the
Denver/Lagos DST drift the pulse anchor exists to fix, one layer
down in every organ that stamps ``datetime.now()`` bare.

This organ statically finds naive-datetime call sites, resolves
them through import aliases, and ratchets them so a new site
regresses even when the total falls.  Catalogue:

- ``datetime.now()`` / ``now(tz=None)``      -> ``naive_now``
- ``datetime.today()``                       -> ``naive_today``
- ``datetime.utcnow()``                      -> ``utcnow``
- ``datetime.fromtimestamp(ts)`` / tz=None   -> ``naive_fromtimestamp``
- ``datetime.utcfromtimestamp(ts)``          -> ``utcfromtimestamp``
- ``datetime(...)`` without ``tzinfo=``       -> ``naive_constructor``
- ``datetime.strptime(s, fmt)`` with a literal format carrying
  no ``%z``/``%Z``                            -> ``naive_strptime``

Aware forms (``tz=``/``tzinfo=`` given a non-None value, ``%z`` in
a literal format) are counted, not flagged.  ``**kwargs`` that
might carry the zone, and non-literal strptime formats, are
``unknown`` — named, never counted clean.  Shadowed roots are
skipped and counted; unknown receivers are never guessed.

Pure stdlib over ``path -> text`` mappings.  No wiring, no census.
"""

from __future__ import annotations

import ast
import fnmatch
import time
from collections import Counter
from typing import Any

__all__ = [
    "scan_naive_datetime",
    "check_ratchet",
    "validate_baseline_transition",
    "make_baseline",
    "KINDS",
]

KINDS = (
    "naive_now",
    "naive_today",
    "utcnow",
    "naive_fromtimestamp",
    "utcfromtimestamp",
    "naive_constructor",
    "naive_strptime",
)

_METHOD_KIND = {
    "today": "naive_today",
    "utcnow": "utcnow",
    "utcfromtimestamp": "utcfromtimestamp",
}

_MAX_BASELINE_AGE_DAYS = 90


def _bad(detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "detail": detail, "sites": [],
            "counts": {}}


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _kw(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _has_kwargs(call: ast.Call) -> bool:
    return any(kw.arg is None for kw in call.keywords)


class _FileScan:
    """One file: alias resolution, shadow detection, site walk."""

    def __init__(self, path: str, tree: ast.Module) -> None:
        self.path = path
        self.tree = tree
        # names bound to the datetime *class* directly
        self.class_names: set[str] = set()
        # names bound to the datetime *module* (``mod.datetime``)
        self.module_names: set[str] = set()
        self.shadowed: set[str] = set()
        self.sites: list[dict[str, Any]] = []
        self.aware = 0
        self.unknown: list[dict[str, Any]] = []
        self.shadowed_skips = 0
        self._ordinals: Counter = Counter()
        self._collect_bindings()

    def _collect_bindings(self) -> None:
        imported: set[str] = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "datetime":
                        name = a.asname or "datetime"
                        self.module_names.add(name)
                        imported.add(name)
            elif isinstance(node, ast.ImportFrom) and node.module == "datetime":
                for a in node.names:
                    if a.name == "datetime":
                        name = a.asname or "datetime"
                        self.class_names.add(name)
                        imported.add(name)
        # Any other binding of an imported root shadows it: the name
        # no longer provably means datetime at call time.
        for node in ast.walk(self.tree):
            bound: list[str] = []
            if isinstance(node, ast.arg):
                bound = [node.arg]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                bound = [node.id]
            for name in bound:
                if name in imported:
                    self.shadowed.add(name)

    def _resolve_class(self, node: ast.expr) -> bool:
        """True when ``node`` provably denotes the datetime class."""
        if isinstance(node, ast.Name):
            if node.id in self.shadowed:
                return False
            return node.id in self.class_names
        if isinstance(node, ast.Attribute) and node.attr == "datetime":
            root = node.value
            return (isinstance(root, ast.Name)
                    and root.id in self.module_names
                    and root.id not in self.shadowed)
        return False

    def _root_shadowed(self, node: ast.expr) -> bool:
        while isinstance(node, ast.Attribute):
            node = node.value
        return isinstance(node, ast.Name) and node.id in self.shadowed

    def _add_site(self, kind: str, qualname: str, line: int) -> None:
        key = (qualname, kind)
        self._ordinals[key] += 1
        site_id = f"{self.path}:{qualname}:{kind}#{self._ordinals[key]}"
        self.sites.append({"site": site_id, "path": self.path,
                           "qualname": qualname, "kind": kind,
                           "line": line})

    def _add_unknown(self, reason: str, qualname: str, line: int) -> None:
        self.unknown.append({"path": self.path, "qualname": qualname,
                             "reason": reason, "line": line})

    def _classify_tz_call(self, call: ast.Call, kind: str,
                          qualname: str, tz_kw: str,
                          tz_positional: int | None) -> None:
        """now()/fromtimestamp(): aware iff a non-None zone is given."""
        zone = _kw(call, tz_kw)
        if zone is None and tz_positional is not None \
                and len(call.args) > tz_positional:
            zone = call.args[tz_positional]
        if zone is not None and not _is_none(zone):
            self.aware += 1
        elif zone is not None or not _has_kwargs(call):
            self._add_site(kind, qualname, call.lineno)
        else:
            self._add_unknown(f"{kind}_kwargs_may_carry_tz",
                              qualname, call.lineno)

    def _classify_constructor(self, call: ast.Call, qualname: str) -> None:
        zone = _kw(call, "tzinfo")
        if zone is not None and not _is_none(zone):
            self.aware += 1
        elif zone is not None or not _has_kwargs(call):
            self._add_site("naive_constructor", qualname, call.lineno)
        else:
            self._add_unknown("naive_constructor_kwargs_may_carry_tzinfo",
                              qualname, call.lineno)

    def _classify_strptime(self, call: ast.Call, qualname: str) -> None:
        fmt = call.args[1] if len(call.args) > 1 else _kw(call, "format")
        if isinstance(fmt, ast.Constant) and isinstance(fmt.value, str):
            if "%z" in fmt.value or "%Z" in fmt.value:
                self.aware += 1
            else:
                self._add_site("naive_strptime", qualname, call.lineno)
        else:
            self._add_unknown("strptime_format_not_literal",
                              qualname, call.lineno)

    def _visit_call(self, call: ast.Call, qualname: str) -> None:
        func = call.func
        # datetime(...) constructor
        if self._resolve_class(func):
            self._classify_constructor(call, qualname)
            return
        if not isinstance(func, ast.Attribute):
            return
        if self._root_shadowed(func):
            if func.attr in ("now", "today", "utcnow", "fromtimestamp",
                             "utcfromtimestamp", "strptime"):
                self.shadowed_skips += 1
            return
        if not self._resolve_class(func.value):
            return  # unknown receiver: never guessed
        method = func.attr
        if method == "now":
            self._classify_tz_call(call, "naive_now", qualname, "tz", 0)
        elif method == "fromtimestamp":
            self._classify_tz_call(call, "naive_fromtimestamp",
                                   qualname, "tz", 1)
        elif method in _METHOD_KIND:
            self._add_site(_METHOD_KIND[method], qualname, call.lineno)
        elif method == "strptime":
            self._classify_strptime(call, qualname)

    def run(self) -> None:
        def walk(node: ast.AST, qualname: str) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                      ast.ClassDef)):
                    walk(child, f"{qualname}.{child.name}"
                         if qualname else child.name)
                else:
                    if isinstance(child, ast.Call):
                        self._visit_call(child, qualname or "<module>")
                    walk(child, qualname)
        walk(self.tree, "")


def scan_naive_datetime(sources: Any,
                        exclusions: Any = ()) -> dict[str, Any]:
    """Scan ``{path: text}`` for naive-datetime sites.

    Verdicts: ``naive_found`` / ``clean`` / ``unknown`` (parse
    errors or unprovable zone, named) / ``no_sources`` /
    ``bad_input``.  Empty never passes.
    """
    if not isinstance(sources, dict):
        return _bad("sources must be a path->text mapping")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "detail": "no sources supplied; empty is not clean"}
    if isinstance(exclusions, (str, bytes)) or \
            not all(isinstance(e, str) for e in exclusions or ()):
        return _bad("exclusions must be an iterable of path patterns")
    patterns = list(exclusions or ())
    for path, text in sources.items():
        if not isinstance(path, str) or not isinstance(text, str):
            return _bad("every path and source text must be a string")

    sites: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    parse_errors: list[dict[str, Any]] = []
    excluded_files: list[str] = []
    used_patterns: set[str] = set()
    aware = 0
    shadowed_skips = 0
    scanned = 0
    for path in sorted(sources):
        matched = [p for p in patterns if fnmatch.fnmatch(path, p)]
        if matched:
            excluded_files.append(path)
            used_patterns.update(matched)
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        scanned += 1
        scan = _FileScan(path, tree)
        scan.run()
        sites.extend(scan.sites)
        unknown.extend(scan.unknown)
        aware += scan.aware
        shadowed_skips += scan.shadowed_skips

    counts = dict(Counter(s["kind"] for s in sites))
    result: dict[str, Any] = {
        "sites": sites,
        "counts": counts,
        "total": len(sites),
        "aware_counted": aware,
        "unknown": unknown,
        "parse_errors": parse_errors,
        "files_scanned": scanned,
        "files_excluded": excluded_files,
        "excluded_count": len(excluded_files),
        "unused_exclusions": [p for p in patterns
                              if p not in used_patterns],
        "shadowed_skips": shadowed_skips,
        "denominator": (f"{scanned} files scanned, "
                        f"{len(excluded_files)} excluded, "
                        f"{aware} aware sites counted, "
                        f"{len(unknown)} unknown named"),
    }
    if parse_errors or unknown:
        result["verdict"] = "unknown"
        result["detail"] = ("unprovable sites named; unknown is "
                            "never counted clean")
    elif sites:
        result["verdict"] = "naive_found"
    elif scanned == 0:
        result["verdict"] = "unknown"
        result["detail"] = "every source excluded; nothing proven"
    else:
        result["verdict"] = "clean"
    return result


def make_baseline(scan: dict[str, Any], exclusions: Any = (),
                  recorded_at: float | None = None) -> dict[str, Any]:
    """Pin a scan as a baseline: site ids, ceiling, exclusions."""
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("make_baseline needs a scan result")
    return {
        "sites": sorted(s["site"] for s in scan["sites"]),
        "ceiling": len(scan["sites"]),
        "exclusions": sorted(exclusions or ()),
        "recorded_at": time.time() if recorded_at is None else recorded_at,
    }


def _baseline_problems(baseline: Any, now: float) -> list[str]:
    problems = []
    if not isinstance(baseline, dict):
        return ["baseline_not_a_mapping"]
    if not isinstance(baseline.get("sites"), list) or \
            not all(isinstance(s, str) for s in baseline["sites"]):
        problems.append("baseline_sites_not_a_string_list")
    if not isinstance(baseline.get("ceiling"), int) or \
            isinstance(baseline.get("ceiling"), bool):
        problems.append("baseline_ceiling_not_an_int")
    recorded = baseline.get("recorded_at")
    if not isinstance(recorded, (int, float)) or \
            isinstance(recorded, bool):
        problems.append("baseline_recorded_at_missing")
    elif recorded > now:
        problems.append("baseline_from_the_future")
    elif now - recorded > _MAX_BASELINE_AGE_DAYS * 86400:
        problems.append("stale_baseline")
    return problems


def check_ratchet(scan: dict[str, Any], baseline: Any,
                  exclusions: Any = (),
                  now: float | None = None) -> dict[str, Any]:
    """A new naive site regresses even when the total falls."""
    now = time.time() if now is None else now
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("check_ratchet needs a scan result")
    problems = _baseline_problems(baseline, now)
    if problems:
        return {"verdict": "unknown", "problems": problems,
                "detail": "baseline unusable; never implied green"}
    current = sorted(s["site"] for s in scan["sites"])
    known = set(baseline["sites"])
    new_sites = [s for s in current if s not in known]
    removed = [s for s in baseline["sites"] if s not in set(current)]
    added_exclusions = sorted(set(exclusions or ())
                              - set(baseline.get("exclusions") or ()))
    regressions = []
    if new_sites:
        regressions.append("new_naive_sites")
    if len(current) > baseline["ceiling"]:
        regressions.append("ceiling_exceeded")
    if added_exclusions:
        regressions.append("exclusions_widened")
    return {
        "verdict": "regression" if regressions else "ratchet_ok",
        "regressions": regressions,
        "new_sites": new_sites,
        "removed_sites": removed,
        "added_exclusions": added_exclusions,
        "total": len(current),
        "ceiling": baseline["ceiling"],
        "detail": ("new site regresses even when the total falls"
                   if new_sites else "no new naive sites"),
    }


def validate_baseline_transition(old: Any, new: Any,
                                 now: float | None = None) -> dict[str, Any]:
    """Tighten-only: a new baseline may not bless new sites, raise
    the ceiling, or widen exclusions."""
    now = time.time() if now is None else now
    problems = _baseline_problems(old, now) + \
        [f"new_{p}" for p in _baseline_problems(new, now)
         if p != "stale_baseline"]
    if problems:
        return {"verdict": "unknown", "problems": problems}
    refusals = []
    blessed = sorted(set(new["sites"]) - set(old["sites"]))
    if blessed:
        refusals.append("blesses_new_sites")
    if new["ceiling"] > old["ceiling"]:
        refusals.append("raises_ceiling")
    if set(new.get("exclusions") or ()) - set(old.get("exclusions") or ()):
        refusals.append("widens_exclusions")
    return {"verdict": "refused" if refusals else "transition_ok",
            "refusals": refusals, "blessed_new_sites": blessed}
