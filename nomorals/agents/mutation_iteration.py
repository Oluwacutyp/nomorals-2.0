"""Mutation-during-iteration ratchet (Workshop 42, pure slice).

Statically finds a collection being mutated while it is being iterated:
``for x in items: items.remove(x)`` skips elements silently on a list and
raises ``RuntimeError: dictionary changed size during iteration`` on a
dict/set.  Iterating a copy (``list(items)``, ``items[:]``, ``sorted(items)``,
``items.copy()``), mutating a *different* collection, rebinding the name, or
mutating and immediately leaving the loop (break/return/raise as the next
statement) are counted in the denominator and never flagged.  A helper call
that merely receives the collection, a nested closure that might mutate it,
and index-driven ``while`` drains are counted as unknown/uncertain, never
guessed.  Pure stdlib over ``path -> text``; no wiring, no census.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

__all__ = ["scan", "check_ratchet", "validate_baseline_transition", "Finding", "ScanResult"]

_MUTATING = {
    "append", "extend", "insert", "remove", "pop", "clear", "discard",
    "add", "update", "setdefault", "popitem",
    "intersection_update", "difference_update", "symmetric_difference_update",
}
_REORDER = {"sort", "reverse"}
# Wrappers that still iterate the live collection.
_LIVE_WRAPPERS = {"enumerate", "zip", "iter", "reversed", "map", "filter"}
# Wrappers that materialise a copy first.
_COPY_WRAPPERS = {"list", "tuple", "set", "frozenset", "dict", "sorted"}
_VIEWS = {"keys", "values", "items"}


@dataclass(frozen=True)
class Finding:
    identity: str
    path: str
    qualname: str
    kind: str
    collection: str
    operation: str
    line: int

    def to_dict(self):
        return {
            "identity": self.identity, "path": self.path,
            "qualname": self.qualname, "kind": self.kind,
            "collection": self.collection, "operation": self.operation,
            "line": self.line,
        }


@dataclass
class ScanResult:
    status: str  # findings | clean | unknown | bad_input | no_sources | no_iteration_sites
    findings: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    parse_errors: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    unused_exclusions: list = field(default_factory=list)
    detail: str = ""

    def to_dict(self):
        return {
            "status": self.status,
            "findings": [f.to_dict() for f in self.findings],
            "counts": dict(self.counts),
            "parse_errors": list(self.parse_errors),
            "excluded": list(self.excluded),
            "unused_exclusions": list(self.unused_exclusions),
            "detail": self.detail,
        }


def _expr_key(node):
    """Normalised identity of a collection expression, or None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _expr_key(node.value)
        return f"{base}.{node.attr}" if base else None
    if isinstance(node, ast.Subscript):
        base = _expr_key(node.value)
        if base is None:
            return None
        try:
            return f"{base}[{ast.unparse(node.slice)}]"
        except Exception:
            return None
    return None


def _is_test_path(path):
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith("tests/") or "/tests/" in path
        or name.startswith("test_") or name.endswith("_test.py")
        or name == "conftest.py"
    )


class _FileScanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.counts = {
            "loops_checked": 0, "live_loops": 0, "safe_copy_loops": 0,
            "mutate_then_exit": 0, "different_collection_mutations": 0,
            "rebind_safe": 0, "unknown_helper_calls": 0,
            "closure_unknown": 0, "while_uncertain": 0,
            "unknown_iter_source": 0, "shadowed_wrapper": 0,
        }
        self._seen_mutation_nodes = set()
        self._shuffle_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "random":
                for a in node.names:
                    if a.name == "shuffle":
                        self._shuffle_names.add(a.asname or a.name)

    # -- alias handling -------------------------------------------------
    def _aliases(self, func_node, before_line):
        """name -> collection key for ``alias = coll`` before a line."""
        aliases = {}
        if func_node is None:
            return aliases
        for node in ast.walk(func_node):
            if (
                isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and getattr(node, "lineno", 0) < before_line
            ):
                key = _expr_key(node.value)
                if key:
                    aliases[node.targets[0].id] = key
        # resolve chains
        for name in list(aliases):
            seen = set()
            cur = aliases[name]
            while cur in aliases and cur not in seen:
                seen.add(cur)
                cur = aliases[cur]
            aliases[name] = cur
        return aliases

    def _resolve(self, key, aliases):
        return aliases.get(key, key) if key else None

    # -- iteration source classification --------------------------------
    def _classify_iter(self, node, shadowed):
        """Return (kind, collection_key): live | copy | unknown | other."""
        # dict views: coll.keys() etc are live views
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in _VIEWS:
                key = _expr_key(node.func.value)
                return ("live", key) if key else ("unknown", None)
            if node.func.attr == "copy":
                key = _expr_key(node.func.value)
                return ("copy", key) if key else ("other", None)
            return ("unknown", None)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            key = _expr_key(node.value)
            return ("copy", key) if key else ("other", None)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            if name in shadowed:
                self.counts["shadowed_wrapper"] += 1
                return ("unknown", None)
            if name in _COPY_WRAPPERS:
                # list(coll) / sorted(coll) / list(coll.keys())
                if node.args:
                    inner_kind, key = self._classify_iter(node.args[0], shadowed)
                    if key:
                        return ("copy", key)
                return ("other", None)
            if name in _LIVE_WRAPPERS:
                keys = []
                for arg in node.args:
                    k, key = self._classify_iter(arg, shadowed)
                    if k == "live" and key:
                        keys.append(key)
                if keys:
                    return ("live", keys[0]) if len(keys) == 1 else ("live_multi", tuple(keys))
                return ("other", None)
            return ("unknown", None)
        key = _expr_key(node)
        if key:
            return ("live", key)
        return ("other", None)

    # -- mutation detection ---------------------------------------------
    def _mutation_of(self, node, aliases):
        """(collection_key, operation, kind) if node mutates a collection."""
        if isinstance(node, ast.Expr):
            return self._mutation_of(node.value, aliases)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                method = node.func.attr
                key = self._resolve(_expr_key(node.func.value), aliases)
                if key and method in _MUTATING:
                    return key, method, "mutate_while_iterating"
                if key and method in _REORDER:
                    return key, method, "reorder_while_iterating"
            if isinstance(node.func, ast.Name) and node.func.id in self._shuffle_names and node.args:
                key = self._resolve(_expr_key(node.args[0]), aliases)
                if key:
                    return key, "shuffle", "reorder_while_iterating"
            return None
        if isinstance(node, ast.Delete):
            for t in node.targets:
                if isinstance(t, ast.Subscript):
                    key = self._resolve(_expr_key(t.value), aliases)
                    if key:
                        return key, "del", "delete_while_iterating"
            return None
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Subscript):
                    key = self._resolve(_expr_key(t.value), aliases)
                    if key:
                        return key, "assign", "assign_while_iterating"
            return None
        if isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Subscript):
                key = self._resolve(_expr_key(node.target.value), aliases)
                if key:
                    return key, "augassign", "assign_while_iterating"
            key = self._resolve(_expr_key(node.target), aliases)
            if key:
                return key, "augassign", "mutate_while_iterating"
            return None
        return None

    def _add_finding(self, node, qualname, kind, collection, operation):
        if id(node) in self._seen_mutation_nodes:
            return
        self._seen_mutation_nodes.add(id(node))
        identity = f"{self.path}:{qualname}:{kind}:{collection}:{operation}"
        self.findings.append(Finding(
            identity=identity, path=self.path, qualname=qualname, kind=kind,
            collection=collection, operation=operation,
            line=getattr(node, "lineno", 0),
        ))

    def _scan_body(self, stmts, live_keys, qualname, aliases, exit_after_ids):
        for idx, stmt in enumerate(stmts):
            nxt = stmts[idx + 1] if idx + 1 < len(stmts) else None
            exits = isinstance(nxt, (ast.Break, ast.Return, ast.Raise))
            self._scan_node(stmt, live_keys, qualname, aliases,
                            exit_after=exits, exit_after_ids=exit_after_ids)

    def _scan_node(self, node, live_keys, qualname, aliases, exit_after=False, exit_after_ids=None):
        # nested function/class: closure may or may not run during iteration
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for sub in ast.walk(node):
                m = self._mutation_of(sub, aliases) if not isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else None
                if m and m[0] in live_keys:
                    self.counts["closure_unknown"] += 1
                    break
            return
        # compound statements: scan suites so mutate-then-exit is seen
        if isinstance(node, (ast.If, ast.Try, ast.With, ast.AsyncWith)) or (
            hasattr(ast, "TryStar") and isinstance(node, ast.TryStar)
        ):
            self._scan_stmt_suite(node, live_keys, qualname, aliases)
            return
        mut = self._mutation_of(node, aliases)
        if mut:
            key, operation, kind = mut
            if key in live_keys:
                if exit_after:
                    self.counts["mutate_then_exit"] += 1
                else:
                    self._add_finding(node, qualname, kind, key, operation)
                return
            if operation != "augassign":
                self.counts["different_collection_mutations"] += 1
            return
        if isinstance(node, ast.Assign):
            for t in node.targets:
                key = self._resolve(_expr_key(t), aliases)
                if key and key in live_keys and not isinstance(t, ast.Subscript):
                    self.counts["rebind_safe"] += 1
        if isinstance(node, ast.Call) and live_keys:
            # helper receiving the live collection: unknown, never guessed
            for arg in node.args:
                key = self._resolve(_expr_key(arg), aliases)
                if key and key in live_keys and not (
                    isinstance(node.func, ast.Attribute)
                    and self._resolve(_expr_key(node.func.value), aliases) == key
                ):
                    self.counts["unknown_helper_calls"] += 1
                    break
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.For, ast.AsyncFor)):
                continue  # handled as its own loop site by main walk
            if isinstance(child, ast.stmt):
                # statement suites: mutation followed by exit in same suite
                self._scan_stmt_suite(child, live_keys, qualname, aliases)
            else:
                self._scan_node(child, live_keys, qualname, aliases)

    def _scan_stmt_suite(self, stmt, live_keys, qualname, aliases):
        # If stmt is a compound statement, scan its suites with exit logic.
        suites = []
        for attr in ("body", "orelse", "finalbody"):
            v = getattr(stmt, attr, None)
            if isinstance(v, list) and v and isinstance(v[0], ast.stmt):
                suites.append(v)
        if suites and not isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            # header expressions (test etc.) first
            for child in ast.iter_child_nodes(stmt):
                if not isinstance(child, ast.stmt) and not isinstance(child, ast.excepthandler):
                    self._scan_node(child, live_keys, qualname, aliases)
            for suite in suites:
                self._scan_body(suite, live_keys, qualname, aliases, set())
            for handler in getattr(stmt, "handlers", []):
                self._scan_body(handler.body, live_keys, qualname, aliases, set())
            return
        self._scan_node(stmt, live_keys, qualname, aliases)

    # -- main walk --------------------------------------------------------
    def run(self):
        self._walk(self.tree, "<module>", None, set())
        # dedupe identities with occurrence suffixes, stable in source order
        seen = {}
        out = []
        for f in sorted(self.findings, key=lambda x: (x.line, x.identity)):
            n = seen.get(f.identity, 0) + 1
            seen[f.identity] = n
            if n > 1:
                f = Finding(f"{f.identity}#{n}", f.path, f.qualname, f.kind,
                            f.collection, f.operation, f.line)
            out.append(f)
        self.findings = out
        return self

    def _walk(self, node, qualname, func_node, shadowed, inherited=frozenset()):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner_shadow = set(shadowed)
                args = child.args
                for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
                    if a.arg in _LIVE_WRAPPERS | _COPY_WRAPPERS:
                        inner_shadow.add(a.arg)
                self._walk(child, f"{qualname}.{child.name}" if qualname != "<module>" else child.name,
                           child, inner_shadow, frozenset())
            elif isinstance(child, ast.ClassDef):
                self._walk(child, f"{qualname}.{child.name}" if qualname != "<module>" else child.name,
                           func_node, shadowed, inherited)
            elif isinstance(child, (ast.For, ast.AsyncFor)):
                self._loop(child, qualname, func_node, shadowed, inherited)
                # nested loops inside are found via _loop's own walk of body
            elif isinstance(child, ast.While):
                self._while(child, qualname, func_node, shadowed)
                self._walk(child, qualname, func_node, shadowed, inherited)
            elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                self._comprehension(child, qualname, func_node, shadowed, inherited)
                self._walk(child, qualname, func_node, shadowed, inherited)
            else:
                self._walk(child, qualname, func_node, shadowed, inherited)

    def _loop(self, node, qualname, func_node, shadowed, inherited=frozenset()):
        self.counts["loops_checked"] += 1
        kind, key = self._classify_iter(node.iter, shadowed)
        aliases = self._aliases(func_node, getattr(node, "lineno", 0))
        if kind == "copy":
            self.counts["safe_copy_loops"] += 1
            live = set()
        elif kind == "live":
            self.counts["live_loops"] += 1
            live = {self._resolve(key, aliases)}
        elif kind == "live_multi":
            self.counts["live_loops"] += 1
            live = {self._resolve(k, aliases) for k in key}
        elif kind == "unknown":
            self.counts["unknown_iter_source"] += 1
            live = set()
        else:
            live = set()
        live = live | set(inherited)
        if live:
            self._scan_body(node.body, live, qualname, aliases, set())
            self._scan_body(node.orelse, live, qualname, aliases, set())
        # nested loops/comprehensions in body are their own sites
        for stmt in node.body + node.orelse:
            self._walk(stmt, qualname, func_node, shadowed, frozenset(live))

    def _while(self, node, qualname, func_node, shadowed):
        aliases = self._aliases(func_node, getattr(node, "lineno", 0))
        test_keys = set()
        for sub in ast.walk(node.test):
            k = _expr_key(sub)
            if k:
                test_keys.add(self._resolve(k, aliases))
        for sub in ast.walk(node):
            if sub is node:
                continue
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            m = self._mutation_of(sub, aliases)
            if m and m[0] in test_keys:
                self.counts["while_uncertain"] += 1
                return

    def _comprehension(self, node, qualname, func_node, shadowed, inherited=frozenset()):
        aliases = self._aliases(func_node, getattr(node, "lineno", 0))
        for gen in node.generators:
            self.counts["loops_checked"] += 1
            kind, key = self._classify_iter(gen.iter, shadowed)
            if kind == "copy":
                self.counts["safe_copy_loops"] += 1
                continue
            if kind not in ("live", "live_multi"):
                if kind == "unknown":
                    self.counts["unknown_iter_source"] += 1
                continue
            self.counts["live_loops"] += 1
            live = ({self._resolve(key, aliases)} if kind == "live" else {
                self._resolve(k, aliases) for k in key}) | set(inherited)
            parts = [node.elt] if not isinstance(node, ast.DictComp) else [node.key, node.value]
            parts += list(gen.ifs)
            for part in parts:
                for sub in ast.walk(part):
                    m = self._mutation_of(sub, aliases)
                    if m and m[0] in live:
                        self._add_finding(sub, qualname, "comprehension_mutation", m[0], m[1])


def scan(sources, exclusions=None, include_tests=False):
    """Scan ``{path: text}`` for mutation-during-iteration breaks."""
    if not isinstance(sources, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in sources.items()
    ):
        return ScanResult("bad_input", detail="sources must be a dict of path -> text")
    if exclusions is not None and (
        not isinstance(exclusions, (list, tuple, set))
        or any(not isinstance(e, str) for e in exclusions)
    ):
        return ScanResult("bad_input", detail="exclusions must be a list of identity strings")
    if not sources:
        return ScanResult("no_sources", detail="no sources supplied; never clean")
    excl = set(exclusions or [])
    findings, parse_errors = [], []
    counts = {"files_scanned": 0, "test_files_exempt": 0}
    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            counts["test_files_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except SyntaxError as exc:
            parse_errors.append(f"{path}:{exc.lineno}: {exc.msg}")
            continue
        counts["files_scanned"] += 1
        scanner = _FileScanner(path, tree).run()
        findings.extend(scanner.findings)
        for k, v in scanner.counts.items():
            counts[k] = counts.get(k, 0) + v
    kept, excluded = [], []
    for f in findings:
        (excluded if f.identity in excl else kept).append(f)
    counts["excluded"] = len(excluded)
    unused = sorted(excl - {f.identity for f in excluded})
    if counts["files_scanned"] == 0 and not parse_errors:
        status, detail = "unknown", "all sources exempt/excluded; cannot call clean"
    elif parse_errors:
        status, detail = "unknown", "parse errors present; scan incomplete"
    elif counts.get("loops_checked", 0) == 0:
        status, detail = "no_iteration_sites", "no iteration sites found; never clean"
    elif kept:
        status, detail = "findings", f"{len(kept)} mutation-during-iteration site(s)"
    else:
        status, detail = "clean", "iteration sites checked, no mutation breaks"
    return ScanResult(status, kept, counts, parse_errors,
                      [f.identity for f in excluded], unused, detail)


def _baseline_ids(baseline):
    if isinstance(baseline, dict):
        ids = baseline.get("identities")
    else:
        ids = baseline
    if not isinstance(ids, (list, tuple, set)) or any(not isinstance(i, str) for i in ids):
        return None
    return set(ids)


def check_ratchet(result, baseline):
    """New site regresses even if the total falls; unknown cannot pass."""
    ids = _baseline_ids(baseline)
    if ids is None:
        return {"status": "bad_input", "detail": "baseline must be identities list or {identities: [...]}"}
    if not isinstance(result, ScanResult):
        return {"status": "bad_input", "detail": "result must be a ScanResult"}
    if result.status in ("unknown", "bad_input", "no_sources", "no_iteration_sites"):
        return {"status": "unknown", "detail": f"scan status {result.status} cannot pass the ratchet",
                "new": [], "stale": sorted(ids)}
    current = {f.identity for f in result.findings}
    new = sorted(current - ids)
    stale = sorted(ids - current)
    if new:
        return {"status": "regression", "new": new, "stale": stale,
                "detail": "new mutation-during-iteration site(s) not in baseline"}
    return {"status": "pass", "new": [], "stale": stale,
            "detail": "no new sites" + ("; stale baseline entries named" if stale else "")}


def validate_baseline_transition(old, new):
    """Tighten-only: adding identities (widening) is refused, named."""
    old_ids, new_ids = _baseline_ids(old), _baseline_ids(new)
    if old_ids is None or new_ids is None:
        return {"status": "bad_input", "detail": "baselines must be identities lists"}
    added = sorted(new_ids - old_ids)
    if added:
        return {"status": "widening_refused", "added": added,
                "detail": "baseline may only tighten; blessing new sites is refused"}
    return {"status": "pass", "added": [], "removed": sorted(old_ids - new_ids),
            "detail": "tighten-only transition"}
