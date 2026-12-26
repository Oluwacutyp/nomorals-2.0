"""Export-drift ratchet: ``__all__`` that no longer matches the module.

Pure stdlib over path->text, parse only. ``__all__`` is a promise:
star-imports and documentation generators trust it, but nothing in
the language checks it. Rename a function and the old name stays in
``__all__`` until a consumer's ``from mod import *`` raises
``AttributeError``; add a public helper and it silently stays
unexported; duplicate an entry and nobody notices. Ruff's selected
families here (E/F/W/I/B/UP/SIM) include no export-consistency
family, and no neighbouring organ compares ``__all__`` against the
names a module actually binds.

Finds, per module with a literal ``__all__``:
- ``missing_export``     name in ``__all__`` bound nowhere at module
  level (and no star import / module ``__getattr__`` to supply it)
- ``duplicate_export``   same name listed more than once
- ``non_string_export``  literal non-string entry (star-import raises)
- ``private_export``     ``_name`` (non-dunder) exported
- ``unexported_public``  public ``def``/``class`` defined at module
  level but absent from ``__all__``

Counted safe, never flagged: modules without ``__all__`` (counted in
the denominator, not judged), re-exported imports, names bound by
assignment/``for``/``with``/``except``/walrus at module level,
dunder exports, ``__all__ += [...]`` literal extension. Unknown
counted, never guessed: non-literal ``__all__`` (computed, imported,
concatenated with a name), star imports or module ``__getattr__``
that could supply a missing name, names defined only under
``if``/``try`` (conditional definition), parse errors. Unknowns
block a clean verdict; no ``__all__`` anywhere is ``no_exports``,
never clean. Identity is stable across line moves. Ratchet is
tighten-only; a falling total with a new site is a regression.
"""
from __future__ import annotations

import ast

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "missing_export",
    "duplicate_export",
    "non_string_export",
    "private_export",
    "unexported_public",
)


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    base = parts[-1]
    return ("tests" in parts or base.startswith("test_")
            or base.endswith("_test.py") or base == "conftest.py")


def _target_names(node):
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        out = []
        for elt in node.elts:
            out.extend(_target_names(elt))
        return out
    if isinstance(node, ast.Starred):
        return _target_names(node.value)
    return []


def _literal_entries(node):
    """List of literal entries, or None when not a literal sequence
    of constants. Non-string constants are returned as-is so the
    caller can flag them; any non-constant makes it dynamic."""
    if not isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return None
    out = []
    for elt in node.elts:
        if not isinstance(elt, ast.Constant):
            return None
        out.append(elt.value)
    return out


class _Module:
    """Module-level inventory: __all__ entries and bound names."""

    def __init__(self):
        self.all_entries = None      # None = no __all__ seen
        self.all_dynamic = False
        self.defined = set()         # unconditional module bindings
        self.conditional = set()     # bound only under if/try/loop
        self.public_defs = set()     # unconditional public def/class
        self.star_import = False
        self.module_getattr = False
        self.unknown = 0

    def _bind(self, names, conditional):
        target = self.conditional if conditional else self.defined
        target.update(names)

    def walk_body(self, stmts, conditional=False):
        for stmt in stmts:
            self.walk_stmt(stmt, conditional)

    def walk_stmt(self, stmt, conditional):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            self._bind([stmt.name], conditional)
            if stmt.name == "__getattr__" and not conditional:
                self.module_getattr = True
            if (not conditional and not stmt.name.startswith("_")):
                self.public_defs.add(stmt.name)
            return  # bodies bind no module names
        if isinstance(stmt, ast.Assign):
            names = []
            for tgt in stmt.targets:
                names.extend(_target_names(tgt))
            if "__all__" in names and not conditional:
                entries = _literal_entries(stmt.value)
                if entries is None:
                    self.all_dynamic = True
                else:
                    self.all_entries = entries
                names.remove("__all__")
            elif "__all__" in names:
                self.all_dynamic = True
                names.remove("__all__")
            self._bind(names, conditional)
            self._walrus(stmt.value, conditional)
            return
        if isinstance(stmt, ast.AnnAssign):
            names = _target_names(stmt.target)
            if "__all__" in names:
                if stmt.value is not None and not conditional:
                    entries = _literal_entries(stmt.value)
                    if entries is None:
                        self.all_dynamic = True
                    else:
                        self.all_entries = entries
                elif stmt.value is not None:
                    self.all_dynamic = True
                names.remove("__all__")
            self._bind(names, conditional)
            if stmt.value is not None:
                self._walrus(stmt.value, conditional)
            return
        if isinstance(stmt, ast.AugAssign):
            names = _target_names(stmt.target)
            if names == ["__all__"] and isinstance(stmt.op, ast.Add):
                entries = _literal_entries(stmt.value)
                if entries is None or conditional:
                    self.all_dynamic = True
                elif self.all_entries is None:
                    # += on an unseen __all__ depends on runtime state.
                    self.all_dynamic = True
                else:
                    self.all_entries = self.all_entries + entries
                return
            self._bind(names, conditional)
            return
        if isinstance(stmt, ast.Import):
            self._bind([a.asname or a.name.split(".")[0]
                        for a in stmt.names], conditional)
            return
        if isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                if alias.name == "*":
                    self.star_import = True
                else:
                    self._bind([alias.asname or alias.name], conditional)
            return
        if isinstance(stmt, ast.If):
            self._walrus(stmt.test, conditional)
            # TYPE_CHECKING / version guards: conditional definitions.
            self.walk_body(stmt.body, True)
            self.walk_body(stmt.orelse, True)
            return
        if isinstance(stmt, ast.Try) or (
                hasattr(ast, "TryStar")
                and isinstance(stmt, ast.TryStar)):
            self.walk_body(stmt.body, True)
            for handler in stmt.handlers:
                if handler.name:
                    self._bind([handler.name], True)
                self.walk_body(handler.body, True)
            self.walk_body(stmt.orelse, True)
            self.walk_body(stmt.finalbody, conditional)
            return
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            self._walrus(stmt.iter, conditional)
            self._bind(_target_names(stmt.target), True)
            self.walk_body(stmt.body, True)
            self.walk_body(stmt.orelse, True)
            return
        if isinstance(stmt, ast.While):
            self._walrus(stmt.test, conditional)
            self.walk_body(stmt.body, True)
            self.walk_body(stmt.orelse, True)
            return
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                self._walrus(item.context_expr, conditional)
                if item.optional_vars is not None:
                    self._bind(_target_names(item.optional_vars),
                               conditional)
            self.walk_body(stmt.body, conditional)
            return
        if isinstance(stmt, ast.Match):
            self._walrus(stmt.subject, conditional)
            for case in stmt.cases:
                for node in ast.walk(case.pattern):
                    name = getattr(node, "name", None) or getattr(
                        node, "rest", None)
                    if isinstance(name, str):
                        self._bind([name], True)
                self.walk_body(case.body, True)
            return
        # Any other module statement: walrus targets still bind.
        self._walrus(stmt, conditional)

    def _walrus(self, node, conditional):
        # Prune nested scopes: a walrus inside a function/lambda/class
        # body binds there, not at module level.
        stack = [node]
        while stack:
            child = stack.pop()
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(child, ast.NamedExpr):
                self._bind(_target_names(child.target), conditional)
            stack.extend(ast.iter_child_nodes(child))


def _scan_module(path, tree):
    mod = _Module()
    mod.walk_body(tree.body)
    findings = []
    counts = {"modules": 1, "with_all": 0, "exports": 0,
              "defined_public": len(mod.public_defs), "safe": 0,
              "unknown": mod.unknown}

    def add(kind, name):
        findings.append({
            "kind": kind, "name": str(name), "path": path, "line": 0,
            "identity": f"{path}:{kind}:{name}",
        })

    if mod.all_entries is None and not mod.all_dynamic:
        counts["safe"] += 1  # no __all__: counted, not judged
        return findings, counts
    counts["with_all"] += 1
    if mod.all_dynamic or mod.all_entries is None:
        counts["unknown"] += 1
        return findings, counts
    entries = mod.all_entries
    counts["exports"] += len(entries)
    seen = set()
    exported = set()
    for entry in entries:
        if not isinstance(entry, str):
            add("non_string_export", repr(entry))
            continue
        if entry in seen:
            add("duplicate_export", entry)
            continue
        seen.add(entry)
        exported.add(entry)
        if entry.startswith("_") and not (
                entry.startswith("__") and entry.endswith("__")):
            add("private_export", entry)
            continue
        if entry in mod.defined:
            counts["safe"] += 1
        elif entry in mod.conditional:
            counts["unknown"] += 1  # may or may not exist at runtime
        elif mod.star_import or mod.module_getattr:
            counts["unknown"] += 1  # could be supplied dynamically
        else:
            add("missing_export", entry)
    for name in sorted(mod.public_defs):
        if name not in exported:
            add("unexported_public", name)
        else:
            counts["safe"] += 1
    return findings, counts


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never bare-empty."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"status": "bad_input", "findings": [], "counts": {},
                "detail": "sources must be a dict of path->text"}
    if not sources:
        return {"status": "no_sources", "findings": [], "counts": {},
                "detail": "no sources supplied"}
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return {"status": "bad_input", "findings": [], "counts": {},
                "detail": "exclusions must be an iterable of identities"}
    excluded = set(exclusions)
    counts = {"modules": 0, "with_all": 0, "exports": 0,
              "defined_public": 0, "safe": 0, "unknown": 0,
              "exempt_tests": 0, "excluded": 0, "files": 0}
    findings, used_exclusions = [], set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            counts["unknown"] += 1
            continue
        mod_findings, mod_counts = _scan_module(path, tree)
        for key, value in mod_counts.items():
            counts[key] += value
        seen = {}
        for finding in mod_findings:
            base = finding["identity"]
            seen[base] = seen.get(base, 0) + 1
            if seen[base] > 1:
                finding = dict(finding,
                               identity=f"{base}#{seen[base]}")
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)
    findings.sort(key=lambda f: f["identity"])
    by_kind = {}
    for finding in findings:
        by_kind[finding["kind"]] = by_kind.get(finding["kind"], 0) + 1
    if counts["files"] == 0:
        status = "unknown"
    elif counts["with_all"] == 0 and counts["unknown"] == 0 \
            and counts["exempt_tests"] == 0:
        status = "no_exports"
    elif findings:
        status = "findings"
    elif counts["unknown"] or counts["exempt_tests"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings, "by_kind": by_kind,
            "counts": counts,
            "unused_exclusions": sorted(excluded - used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_exports"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
