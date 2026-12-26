"""Next-default ratchet: unguarded iterator exhaustion sites.

Pure stdlib over path->text, parse only. Nothing in the tree
names the ``next()`` calls that raise instead of answering:

- ``next_without_default``  ``next(it)`` with no default and no
  enclosing ``except StopIteration`` guard. Exhaustion is a
  normal state for an iterator, yet it surfaces as an exception
  that callers rarely expect from a lookup-shaped call.
- ``next_in_generator``  the same call inside a generator (or
  generator expression). Under PEP 479 the leaked
  ``StopIteration`` is rewritten to ``RuntimeError: generator
  raised StopIteration``, hiding the real exhaustion point.
- ``anext_without_default``  ``await anext(ait)`` with no
  default and no ``except StopAsyncIteration`` guard.
- ``invalid_next_call``  a call shape that can only raise
  ``TypeError``: zero arguments, more than two, or keyword
  arguments (``next``/``anext`` are positional-only).

Recognised call shapes (the denominator, named as such):
bare ``next``/``anext``, ``builtins.next``/``builtins.anext``
(import aliases tracked), and ``obj.__next__()`` /
``obj.__anext__()`` dunder calls, which have no default form
at all. A site is any recognised call.

Counted safe: a second positional argument (the default, even
``None``), and a call lexically inside a ``try`` body whose
handlers catch the exhaustion exception (``StopIteration`` /
``StopAsyncIteration`` respectively, ``Exception``,
``BaseException``, or bare ``except:``). A guard does not
cross a function or lambda boundary, because the call then
runs at call time, not inside the ``try``; a generator
expression likewise resets the guard and counts as generator
context. Unknown counted, never guessed: ``*args`` splats
that could carry a default, a rebound ``next``/``anext`` name
(def/class/assignment/import/parameter anywhere in the
source), a dunder call carrying arguments (a custom
``__next__`` might accept them), and parse errors. Unknowns
block a clean verdict; no sites is ``no_sites``, never clean.
Identity is stable across line moves and carries no raw
source text. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.

Residuals named: deliberate exhaustion-as-control-flow is
still a finding -- the ratchet baselines it by identity, it
does not bless it; a ``next`` guarded by a caller-side
``try`` in another function is not provable here and is not
counted safe; ``itertools`` helpers that consume iterators
are out of scope, not counted either way.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "next_without_default",
    "next_in_generator",
    "anext_without_default",
    "invalid_next_call",
)

_GUARDS = {
    "next": frozenset({"StopIteration", "Exception",
                       "BaseException"}),
    "anext": frozenset({"StopAsyncIteration", "Exception",
                        "BaseException"}),
}
_DUNDER = {"__next__": "next", "__anext__": "anext"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _handler_covers(handler, func):
    if handler.type is None:
        return True
    names = []
    node = handler.type
    elts = node.elts if isinstance(node, ast.Tuple) else [node]
    for elt in elts:
        if isinstance(elt, ast.Name):
            names.append(elt.id)
        elif isinstance(elt, ast.Attribute):
            names.append(elt.attr)
    return bool(_GUARDS[func] & set(names))


def _own_scope_yields(func):
    """Yield in this function's own scope, not a nested one."""
    stack = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self.seen = {}
        self.builtins_alias = {"builtins"}
        self.shadowed = set()

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._collect(tree)
        self._walk(tree, "", frozenset(), False)
        return self

    def _collect(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "builtins":
                        self.builtins_alias.add(
                            alias.asname or "builtins")
                    if alias.asname in ("next", "anext"):
                        self.shadowed.add(alias.asname)
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if (alias.asname or alias.name) in (
                            "next", "anext") and not (
                            node.module == "builtins"
                            and alias.name in ("next", "anext")
                            and alias.asname is None):
                        self.shadowed.add(alias.asname or alias.name)
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                if node.name in ("next", "anext"):
                    self.shadowed.add(node.name)
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    args = node.args
                    params = (args.posonlyargs + args.args
                              + args.kwonlyargs)
                    if args.vararg:
                        params.append(args.vararg)
                    if args.kwarg:
                        params.append(args.kwarg)
                    for param in params:
                        if param.arg in ("next", "anext"):
                            self.shadowed.add(param.arg)
            elif isinstance(node, ast.Lambda):
                args = node.args
                for param in args.posonlyargs + args.args \
                        + args.kwonlyargs:
                    if param.arg in ("next", "anext"):
                        self.shadowed.add(param.arg)
            elif isinstance(node, (ast.Name,)) and isinstance(
                    node.ctx, ast.Store) and node.id in (
                    "next", "anext"):
                self.shadowed.add(node.id)

    def _walk(self, node, qual, guards, in_generator):
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            inner_qual = qual + node.name + "."
            gen = _own_scope_yields(node)
            for deco in node.decorator_list:
                self._walk(deco, qual, guards, in_generator)
            for default in node.args.defaults + [
                    d for d in node.args.kw_defaults if d]:
                self._walk(default, qual, guards, in_generator)
            for stmt in node.body:
                # Guard does not cross a function boundary.
                self._walk(stmt, inner_qual, frozenset(), gen)
            return
        if isinstance(node, ast.Lambda):
            for default in node.args.defaults + [
                    d for d in node.args.kw_defaults if d]:
                self._walk(default, qual, guards, in_generator)
            self._walk(node.body, qual, frozenset(), False)
            return
        if isinstance(node, ast.ClassDef):
            for deco in node.decorator_list:
                self._walk(deco, qual, guards, in_generator)
            for base in node.bases:
                self._walk(base, qual, guards, in_generator)
            for stmt in node.body:
                # Class body executes inline; guard still applies.
                self._walk(stmt, qual + node.name + ".",
                           guards, in_generator)
            return
        if isinstance(node, ast.Try) or (
                hasattr(ast, "TryStar")
                and isinstance(node, ast.TryStar)):
            covered = set(guards)
            for func in ("next", "anext"):
                if any(_handler_covers(h, func)
                       for h in node.handlers):
                    covered.add(func)
            for stmt in node.body:
                self._walk(stmt, qual, frozenset(covered),
                           in_generator)
            for handler in node.handlers:
                for stmt in handler.body:
                    self._walk(stmt, qual, guards, in_generator)
            for stmt in node.orelse + node.finalbody:
                self._walk(stmt, qual, guards, in_generator)
            return
        if isinstance(node, ast.GeneratorExp):
            for child in ast.iter_child_nodes(node):
                self._walk(child, qual, frozenset(), True)
            return
        if isinstance(node, ast.Call):
            self._check(node, qual, guards, in_generator)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual, guards, in_generator)

    def _shape(self, node):
        func = node.func
        if isinstance(func, ast.Name) and func.id in (
                "next", "anext"):
            return func.id, func.id in self.shadowed
        if isinstance(func, ast.Attribute):
            if func.attr in ("next", "anext") and isinstance(
                    func.value, ast.Name) and func.value.id in \
                    self.builtins_alias:
                return func.attr, False
            if func.attr in _DUNDER:
                return _DUNDER[func.attr], False
        return None, False

    def _check(self, node, qual, guards, in_generator):
        func, shadowed = self._shape(node)
        if func is None:
            return
        self.counts["sites"] += 1
        is_dunder = isinstance(node.func, ast.Attribute) and \
            node.func.attr in _DUNDER
        if shadowed:
            self.counts["unknown"] += 1
            return
        if any(isinstance(a, ast.Starred) for a in node.args) or \
                any(kw.arg is None for kw in node.keywords):
            self.counts["unknown"] += 1
            return
        if is_dunder and (node.args or node.keywords):
            self.counts["unknown"] += 1
            return
        if node.keywords or (not is_dunder and (
                len(node.args) == 0 or len(node.args) > 2)):
            self._add("invalid_next_call", qual, node,
                      f"{func} called with {len(node.args)} "
                      f"positional and {len(node.keywords)} "
                      "keyword arguments")
            return
        if not is_dunder and len(node.args) == 2:
            self.counts["safe"] += 1
            return
        if func in guards:
            self.counts["safe"] += 1
            return
        if func == "anext":
            kind = "anext_without_default"
        elif in_generator:
            kind = "next_in_generator"
        else:
            kind = "next_without_default"
        detail = f"{func} with no default" + (
            " via dunder call" if is_dunder else "") + (
            " inside generator" if kind == "next_in_generator"
            else "")
        self._add(kind, qual, node, detail)

    def _add(self, kind, qual, node, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})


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
    findings = []
    counts = {"sites": 0, "safe": 0, "unknown": 0,
              "exempt_tests": 0, "excluded": 0, "files": 0}
    used_exclusions = set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        scanner = _Scanner(path, sources[path]).run()
        for key, value in scanner.counts.items():
            counts[key] += value
        for finding in scanner.findings:
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)
    findings.sort(key=lambda f: f["identity"])
    by_kind = {}
    for f in findings:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    if counts["files"] == 0:
        status = "unknown"
    elif counts["sites"] == 0 and counts["unknown"] == 0:
        status = "no_sites"
    elif findings:
        status = "findings"
    elif counts["unknown"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings,
            "by_kind": by_kind, "counts": counts,
            "unused_exclusions": sorted(excluded - used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} "
                          "cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live),
            "baseline": len(base)}
