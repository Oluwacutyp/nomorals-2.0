"""Comprehension side-effect ratchet: effects hidden in a value.

Pure stdlib over path->text, parse only. Nothing in the tree
names the comprehensions whose point is not the value they
build (ruff select E/F/W/I/B/UP/SIM carries no C4/B018-family
discarded-comprehension rule):

- ``discarded_comprehension``  a list/set/dict comprehension
  evaluated as a bare statement. It runs its element
  expression for every item, builds a container, and throws
  the container away; the honest shape is a ``for`` loop
  that says the effect is the point.
- ``discarded_generator``  a generator expression as a bare
  statement. Worse: it is lazy, so the element expression
  never runs at all -- only the outermost iterable is
  evaluated. Code that looks like it does work does none.
- ``mutating_comprehension``  a used comprehension whose
  element/key/value/condition calls a mutator
  (``append``/``add``/``update``/...) on a receiver provably
  a ``list``/``set``/``dict`` in the same scope. The mutation
  is real but buried inside an expression that advertises a
  pure transformation; the honest shape is a loop, or the
  mutation named outside the comprehension.

Recognised sites (the denominator, named as such): every
list/set/dict comprehension and generator expression.
Counted safe beside the findings: used comprehensions with
no provable mutator call, and a comprehension deliberately
assigned to ``_`` (the discard is named, not hidden).
Unknown counted, never guessed: a mutator-shaped method
call inside a comprehension whose receiver type is
unprovable (a custom class could make ``add`` pure, or a
subclass could make it mutate -- neither is guessed), a
mutator that does not belong to the proven receiver type, a
``global``/``nonlocal`` receiver, a comprehension buried in
a discarded conditional expression (ternary/boolean
statement, where which arm runs is conditional), and parse
errors. Unknowns block a clean verdict; no sites is
``no_sites``, never clean. Identity is stable across line
moves and carries kind, comprehension form and mutator
name only, never raw source. Ratchet is tighten-only; a
falling total with a new site is a regression; an unknown
scan cannot pass.

Residuals named: walrus bindings escaping a comprehension
into the containing scope (PEP 572) are not judged; plain
calls in a used comprehension are normal transformation and
are not findings; ``print``/IO inside a used comprehension
is not judged; attribute/subscript receivers
(``self.seen.add(x)``) are unknown territory, not safe;
deliberate discarded comprehensions are still findings --
the ratchet baselines them by identity, it does not bless
them.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "discarded_comprehension",
    "discarded_generator",
    "mutating_comprehension",
)

_MUTATORS = {
    "list": frozenset(("append", "extend", "insert", "remove",
                       "pop", "clear", "sort", "reverse",
                       "__setitem__", "__delitem__")),
    "set": frozenset(("add", "update", "remove", "discard",
                      "pop", "clear", "intersection_update",
                      "difference_update",
                      "symmetric_difference_update")),
    "dict": frozenset(("update", "pop", "clear", "setdefault",
                       "popitem", "__setitem__",
                       "__delitem__")),
}
_ALL_MUTATORS = frozenset().union(*_MUTATORS.values())
_CONSTRUCTORS = ("list", "set", "dict")
_COMP_TYPES = {ast.ListComp: "listcomp", ast.SetComp: "setcomp",
               ast.DictComp: "dictcomp",
               ast.GeneratorExp: "genexp"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self.seen = {}

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self.shadowed = self._shadowed_constructors(tree)
        self._block(tree.body, "", {}, set())
        return self

    def _shadowed_constructors(self, tree):
        bound = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef,
                                 ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound.add(node.name)
            elif isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                bound.add(node.id)
            elif isinstance(node, ast.arg):
                bound.add(node.arg)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    bound.add(alias.asname or
                              alias.name.split(".")[0])
        return bound & set(_CONSTRUCTORS)

    # -- container proof --------------------------------------------
    def _type_of(self, node):
        if isinstance(node, (ast.List, ast.ListComp)):
            return "list"
        if isinstance(node, (ast.Set, ast.SetComp)):
            return "set"
        if isinstance(node, (ast.Dict, ast.DictComp)):
            return "dict"
        if isinstance(node, ast.Call) and \
                isinstance(node.func, ast.Name) and \
                node.func.id in _CONSTRUCTORS and \
                node.func.id not in self.shadowed:
            return node.func.id
        return None

    def _annotation_type(self, node):
        if isinstance(node, ast.Name) and \
                node.id in _CONSTRUCTORS:
            return node.id
        if isinstance(node, ast.Subscript) and \
                isinstance(node.value, ast.Name) and \
                node.value.id in _CONSTRUCTORS:
            return node.value.id
        if isinstance(node, ast.Constant) and \
                isinstance(node.value, str):
            head = node.value.split("[")[0].strip()
            if head in _CONSTRUCTORS:
                return head
        return None

    # -- walking ------------------------------------------------------
    def _block(self, body, qual, env, nonlocal_names):
        for stmt in body:
            self._stmt(stmt, qual, env, nonlocal_names)

    def _stmt(self, stmt, qual, env, nonlocal_names):
        if isinstance(stmt, (ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                self._expr(dec, qual, env, nonlocal_names,
                           discarded=False)
            inner = {}
            args = list(stmt.args.posonlyargs) + \
                list(stmt.args.args) + list(stmt.args.kwonlyargs)
            if stmt.args.vararg:
                args.append(stmt.args.vararg)
            if stmt.args.kwarg:
                args.append(stmt.args.kwarg)
            for arg in args:
                kind = self._annotation_type(arg.annotation) \
                    if arg.annotation else None
                if kind:
                    inner[arg.arg] = kind
            declared = set()
            for node in ast.walk(stmt):
                if isinstance(node, (ast.Global, ast.Nonlocal)):
                    declared.update(node.names)
            for name in declared:
                if name in env:
                    inner[name] = env[name]
            self._block(stmt.body, qual + stmt.name + ".",
                        inner, declared)
            env.pop(stmt.name, None)
            return
        if isinstance(stmt, ast.ClassDef):
            self._block(stmt.body, qual + stmt.name + ".",
                        {}, set())
            env.pop(stmt.name, None)
            return
        if isinstance(stmt, ast.Expr):
            self._expr(stmt.value, qual, env, nonlocal_names,
                       discarded=True, stmt=stmt)
            return
        if isinstance(stmt, ast.Assign):
            deliberate = len(stmt.targets) == 1 and \
                isinstance(stmt.targets[0], ast.Name) and \
                stmt.targets[0].id == "_"
            self._expr(stmt.value, qual, env, nonlocal_names,
                       discarded=False, deliberate=deliberate)
            for target in stmt.targets:
                self._bind(target, stmt.value, env)
            return
        if isinstance(stmt, ast.AnnAssign) and \
                isinstance(stmt.target, ast.Name):
            if stmt.value is not None:
                self._expr(stmt.value, qual, env,
                           nonlocal_names, discarded=False)
                kind = self._type_of(stmt.value) or \
                    self._annotation_type(stmt.annotation)
            else:
                kind = self._annotation_type(stmt.annotation)
            if kind:
                env[stmt.target.id] = kind
            else:
                env.pop(stmt.target.id, None)
            return
        if isinstance(stmt, (ast.If, ast.Try, ast.TryStar)):
            if isinstance(stmt, ast.If):
                self._expr(stmt.test, qual, env, nonlocal_names,
                           discarded=False)
                branches = [stmt.body, stmt.orelse]
            else:
                branches = [stmt.body] + \
                    [h.body for h in stmt.handlers] + \
                    [stmt.orelse, stmt.finalbody]
            results = []
            for branch in branches:
                branch_env = dict(env)
                self._block(branch, qual, branch_env,
                            nonlocal_names)
                results.append(branch_env)
            merged = {}
            keys = set()
            for result in results:
                keys.update(result)
            for key in keys:
                values = {r.get(key) for r in results}
                if len(values) == 1:
                    value = values.pop()
                    if value is not None:
                        merged[key] = value
            env.clear()
            env.update(merged)
            return
        # Generic statement: expressions are used, nested
        # statement lists recurse, bound names lose proof
        # unless the binding itself proves a container.
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.stmt):
                self._stmt(child, qual, env, nonlocal_names)
            elif isinstance(child, ast.expr):
                self._expr(child, qual, env, nonlocal_names,
                           discarded=False)
            elif isinstance(child, ast.ExceptHandler):
                self._block(child.body, qual, env,
                            nonlocal_names)
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store) and \
                    not isinstance(stmt, (ast.Assign,
                                          ast.AnnAssign)):
                env.pop(node.id, None)

    def _bind(self, target, value, env):
        if isinstance(target, ast.Name):
            kind = self._type_of(value)
            if kind:
                env[target.id] = kind
            else:
                env.pop(target.id, None)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._bind(elt, value, env)

    def _expr(self, node, qual, env, nonlocal_names, discarded,
              deliberate=False, stmt=None, buried=False):
        if type(node) in _COMP_TYPES:
            self._comprehension(node, qual, env, nonlocal_names,
                                discarded, deliberate, stmt,
                                buried)
            return
        if discarded and isinstance(node, (ast.IfExp,
                                           ast.BoolOp)):
            # A comprehension in a discarded conditional
            # expression runs only on one arm: unknown, named.
            # Any other discarded wrapper (a call argument, an
            # await) uses the comprehension normally.
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self._expr(child, qual, env, nonlocal_names,
                               discarded=False, buried=True)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._expr(child, qual, env, nonlocal_names,
                           discarded=False, buried=buried)
            elif isinstance(child, ast.keyword):
                self._expr(child.value, qual, env,
                           nonlocal_names, discarded=False,
                           buried=buried)

    def _comprehension(self, node, qual, env, nonlocal_names,
                       discarded, deliberate, stmt, buried):
        form = _COMP_TYPES[type(node)]
        self.counts["sites"] += 1
        # Targets shadow outer proof inside the comprehension.
        inner = dict(env)
        for gen in node.generators:
            for sub in ast.walk(gen.target):
                if isinstance(sub, ast.Name):
                    inner.pop(sub.id, None)
        # Nested comprehensions in iterables/conditions/elt
        # are their own sites; mutator calls are judged here.
        mutators = []   # (name, receiver_name, verdict)
        parts = []
        for gen in node.generators:
            parts.append(gen.iter)
            parts.extend(gen.ifs)
        if isinstance(node, ast.DictComp):
            parts.extend([node.key, node.value])
        else:
            parts.append(node.elt)
        for part in parts:
            self._scan_part(part, qual, inner, nonlocal_names,
                            mutators)
        proven = [m for m in mutators if m[2] == "proven"]
        unknown = [m for m in mutators if m[2] == "unknown"]
        anchor = stmt if stmt is not None else node
        if buried:
            self.counts["unknown"] += 1
            return
        if discarded:
            kind = "discarded_generator" \
                if form == "genexp" else "discarded_comprehension"
            self._add(kind, qual, anchor, form)
            return
        if deliberate:
            self.counts["safe"] += 1
            return
        if proven:
            name, receiver, _ = proven[0]
            self._add("mutating_comprehension", qual, anchor,
                      f"{form}:{receiver}.{name}")
            return
        if unknown:
            self.counts["unknown"] += 1
            return
        self.counts["safe"] += 1

    def _scan_part(self, node, qual, env, nonlocal_names,
                   mutators):
        if isinstance(node, ast.Lambda):
            # A lambda body does not run during the
            # comprehension; its effects are not judged here.
            return
        if type(node) in _COMP_TYPES:
            self._comprehension(node, qual, env, nonlocal_names,
                                discarded=False, deliberate=False,
                                stmt=None, buried=False)
            return
        if isinstance(node, ast.Call) and \
                isinstance(node.func, ast.Attribute) and \
                node.func.attr in _ALL_MUTATORS:
            receiver = node.func.value
            if isinstance(receiver, ast.Name):
                kind = env.get(receiver.id)
                if receiver.id in nonlocal_names:
                    mutators.append((node.func.attr,
                                     receiver.id, "unknown"))
                elif kind and node.func.attr in _MUTATORS[kind]:
                    mutators.append((node.func.attr,
                                     receiver.id, "proven"))
                elif kind:
                    mutators.append((node.func.attr,
                                     receiver.id, "unknown"))
                else:
                    mutators.append((node.func.attr,
                                     receiver.id, "unknown"))
            else:
                mutators.append((node.func.attr, "<expr>",
                                 "unknown"))
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._scan_part(child, qual, env, nonlocal_names,
                                mutators)
            elif isinstance(child, ast.keyword):
                self._scan_part(child.value, qual, env,
                                nonlocal_names, mutators)

    def _add(self, kind, qual, node, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind,
            "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never bare-empty."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"status": "bad_input", "findings": [],
                "counts": {},
                "detail": "sources must be a dict of path->text"}
    if not sources:
        return {"status": "no_sources", "findings": [],
                "counts": {}, "detail": "no sources supplied"}
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return {"status": "bad_input", "findings": [],
                "counts": {},
                "detail": "exclusions must be an iterable of "
                          "identities"}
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
            "unused_exclusions": sorted(excluded -
                                        used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a
    regression, even when the total falls. Unknown scans
    cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input",
                                "no_sources", "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} "
                          "cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok",
            "new": new, "stale": stale, "live": len(live),
            "baseline": len(base)}
