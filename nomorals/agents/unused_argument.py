"""Unused-argument ratchet: parameters that are silently dropped.

Pure stdlib over path->text, parse only. Finds parameters of
provably-internal callables whose value is never loaded in the body,
so a caller passing it changes nothing -- the classic dropped-config
/ forgotten-wiring bug:

- ``unused_private_argument``  ``def _render(template, ctx):`` where
  ``ctx`` is never loaded (module-level or method, ``_``-prefixed,
  not dunder).
- ``unused_nested_argument``   a nested function's parameter never
  loaded (nested callables are internal by construction).
- ``dropped_init_argument``    ``def __init__(self, timeout):`` where
  ``timeout`` is never loaded nor stored -- configuration accepted
  and silently discarded.
- ``unused_varargs`` / ``unused_kwargs``  ``*args`` / ``**kwargs``
  of an eligible callable never loaded: extra arguments swallowed
  without a trace (``**kwargs`` especially hides caller typos).

Scope is deliberately narrow. Public module-level functions and
public methods are interface, not sites: their signature may be a
contract other code (or a framework) calls by position/keyword, so
an unused parameter there can be deliberate. They are counted as
``interface_skipped``, never findings. The denominator is eligible
parameters, named as such.

Counted safe: a parameter loaded anywhere in the body, including
inside a nested closure that does not shadow it, in a nested
default/decorator (evaluated in the enclosing scope), via
``x += ...``, or in an f-string; ``_``-prefixed parameters
(intentionally unused, the house spelling); the receiver
(``self``/``cls`` position) of a method.

Unknown counted, never guessed: decorated eligible callables (a
wrapper may inspect or forward by signature), a private callable
whose name escapes as a value (passed as a callback, aliased,
listed in ``__all__``) rather than only being called directly, a
body using ``eval``/``exec``/``locals``/``globals``/``vars`` (the
parameter may be read dynamically), and parse errors. Unknowns
block a clean verdict. No eligible parameters at all is
``no_sites``, never clean. Identity is stable across line moves.
Ratchet is tighten-only; a falling total with a new site is a
regression; an unknown scan cannot pass.

Residuals named: public-interface parameters (above), parameters
read only via ``getattr`` on a frame / ``inspect`` introspection,
class-body shadowing approximated conservatively (a load in a class
body counts as use), lambda parameters (usually callback
signatures), and deliberate signature-parity private
helpers (exclusions exist for those, counted and named).
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "unused_private_argument",
    "unused_nested_argument",
    "dropped_init_argument",
    "unused_varargs",
    "unused_kwargs",
)

_DYNAMIC = {"eval", "exec", "locals", "globals", "vars"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _is_dunder(name):
    return len(name) > 4 and name.startswith("__") \
        and name.endswith("__")


def _target_names(node):
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, (ast.Tuple, ast.List)):
        for elt in node.elts:
            yield from _target_names(elt)
    elif isinstance(node, ast.Starred):
        yield from _target_names(node.value)


def _param_names(args):
    names = [a.arg for a in list(args.posonlyargs) + list(args.args)]
    names += [a.arg for a in args.kwonlyargs]
    if args.vararg:
        names.append(args.vararg.arg)
    if args.kwarg:
        names.append(args.kwarg.arg)
    return names


def _bound_in_scope(body):
    """Names bound directly in a function body (not in nested scopes),
    plus names declared nonlocal/global there."""
    bound = set()
    declared_outer = set()   # nonlocal: loads reach the enclosing scope
    declared_global = set()

    def visit(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            bound.add(node.name)
            return  # nested scope: its internals bind there, not here
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp,
                             ast.GeneratorExp)):
            return  # comprehension targets bind in the comprehension
        if isinstance(node, ast.Name) and isinstance(node.ctx,
                                                     ast.Store):
            bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.Nonlocal):
            declared_outer.update(node.names)
        elif isinstance(node, ast.Global):
            declared_global.update(node.names)
        elif isinstance(node, ast.MatchAs) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchStar) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound.add(node.rest)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in body:
        visit(stmt)
    return bound, declared_outer, declared_global


def _loads(body):
    """Names loaded in a body, scope-aware: a load inside a nested
    scope that binds the name does not count for the outer parameter;
    a ``nonlocal`` load does. Nested defaults/decorators evaluate in
    the enclosing scope and count. Annotations never count."""
    used = set()

    def visit(node, blocked):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) \
                    and node.id not in blocked:
                used.add(node.id)
            return
        if isinstance(node, ast.AugAssign) \
                and isinstance(node.target, ast.Name):
            if node.target.id not in blocked:
                used.add(node.target.id)  # x += 1 reads x
            visit(node.value, blocked)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                visit(dec, blocked)
            for default in list(node.args.defaults) + \
                    [d for d in node.args.kw_defaults if d]:
                visit(default, blocked)
            bound, outer, glob = _bound_in_scope(node.body)
            inner = (blocked | set(_param_names(node.args)) | bound
                     | glob) - outer
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, ast.Lambda):
            for default in list(node.args.defaults) + \
                    [d for d in node.args.kw_defaults if d]:
                visit(default, blocked)
            inner = blocked | set(_param_names(node.args))
            visit(node.body, inner)
            return
        if isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                visit(dec, blocked)
            for base in node.bases:
                visit(base, blocked)
            for kw in node.keywords:
                visit(kw.value, blocked)
            # Conservative: class-body loads count as use (methods
            # close over the enclosing function, skipping class scope).
            for stmt in node.body:
                visit(stmt, blocked)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp,
                             ast.GeneratorExp)):
            inner = set(blocked)
            for gen in node.generators:
                visit(gen.iter, inner)
                inner |= set(_target_names(gen.target))
                for cond in gen.ifs:
                    visit(cond, inner)
            if isinstance(node, ast.DictComp):
                visit(node.key, inner)
                visit(node.value, inner)
            else:
                visit(node.elt, inner)
            return
        if isinstance(node, ast.AnnAssign):
            # Annotation loads are type names, not parameter use.
            if node.value is not None:
                visit(node.value, blocked)
            if not isinstance(node.target, ast.Name):
                visit(node.target, blocked)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, blocked)

    for stmt in body:
        visit(stmt, frozenset())
    return used


def _uses_dynamic(body):
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call) \
                    and isinstance(node.func, ast.Name) \
                    and node.func.id in _DYNAMIC:
                return True
    return False


def _escaped_names(tree):
    """Private names loaded as values (not only called directly),
    plus names listed in ``__all__``: their signature may be an
    external contract, so unused parameters are unknown there."""
    escaped = set()
    callee_ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee_ids.add(id(node.func))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) \
                and isinstance(node.ctx, ast.Load) \
                and id(node) not in callee_ids:
            escaped.add(node.id)
        elif isinstance(node, ast.Attribute) \
                and isinstance(node.ctx, ast.Load) \
                and id(node) not in callee_ids:
            escaped.add(node.attr)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) \
                        and target.id == "__all__" \
                        and isinstance(node.value,
                                       (ast.List, ast.Tuple, ast.Set)):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) \
                                and isinstance(elt.value, str):
                            escaped.add(elt.value)
    return escaped


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "interface_skipped": 0}
        self.escaped = _escaped_names(tree)
        self.seen = {}

    def run(self):
        self._walk(self.tree.body, qual="", in_class=False,
                   in_function=False)
        return self

    def _walk(self, body, qual, in_class, in_function):
        for node in body:
            if isinstance(node, ast.ClassDef):
                self._walk(node.body, qual + node.name + ".",
                           in_class=True, in_function=in_function)
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                self._check(node, qual + node.name, in_class,
                            in_function)
                self._walk(node.body, qual + node.name + ".",
                           in_class=False, in_function=True)
            else:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef,
                                          ast.AsyncFunctionDef,
                                          ast.ClassDef)):
                        self._walk([child], qual, in_class,
                                   in_function)
                    elif isinstance(child, ast.ExceptHandler):
                        self._walk(child.body, qual, in_class,
                                   in_function)
                    elif isinstance(child, ast.stmt):
                        self._walk([child], qual, in_class,
                                   in_function)

    def _category(self, node, in_class, in_function):
        """(kind for regular params, eligible?)"""
        if in_class and node.name == "__init__":
            return "dropped_init_argument", True
        if in_function:
            return "unused_nested_argument", True
        if node.name.startswith("_") and not _is_dunder(node.name):
            return "unused_private_argument", True
        return None, False

    def _check(self, node, qual, in_class, in_function):
        kind, eligible = self._category(node, in_class, in_function)
        args = node.args
        positional = list(args.posonlyargs) + list(args.args)
        if in_class and positional:
            positional = positional[1:]  # receiver, whatever its name
        regular = [a.arg for a in positional] \
            + [a.arg for a in args.kwonlyargs]
        variadic = []
        if args.vararg:
            variadic.append((args.vararg.arg, "unused_varargs"))
        if args.kwarg:
            variadic.append((args.kwarg.arg, "unused_kwargs"))
        if not eligible:
            self.counts["interface_skipped"] += len(regular) \
                + len(variadic)
            return
        unknown_reason = None
        if node.decorator_list:
            unknown_reason = "decorated"
        elif node.name in self.escaped and not in_function:
            unknown_reason = "name_escapes_as_value"
        elif _uses_dynamic(node.body):
            unknown_reason = "dynamic_body"
        used = _loads(node.body)
        bound, _outer, _glob = _bound_in_scope(node.body)
        params = [(name, kind) for name in regular] + variadic
        for name, param_kind in params:
            self.counts["sites"] += 1
            if name.startswith("_"):
                self.counts["safe"] += 1  # intentionally unused
            elif name in used:
                self.counts["safe"] += 1
            elif unknown_reason:
                self.counts["unknown"] += 1
            else:
                detail = "rebound_before_use" if name in bound \
                    else "never_loaded"
                self._add(param_kind, qual, name, node.lineno,
                          detail)

    def _add(self, kind, qual, param, line, detail):
        base = f"{self.path}|{qual}|{kind}|{param}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual, "param": param, "line": line,
            "detail": detail})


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
              "interface_skipped": 0, "exempt_tests": 0,
              "excluded": 0, "files": 0}
    used_exclusions = set()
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
        scanner = _Scanner(path, tree).run()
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
            "stale": stale, "live": len(live), "baseline": len(base)}
