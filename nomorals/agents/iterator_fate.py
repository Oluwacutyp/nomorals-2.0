"""Iterator-fate ratchet: one-shot iterators nobody tracks to exhaustion.

An iterator is a one-shot object.  ``map`` / ``filter`` / ``zip`` /
``enumerate`` / a generator expression / a same-file generator
function all produce something that can be walked exactly once: the
second ``list(it)`` is silently ``[]``, ``next(it)`` after a full
walk raises ``StopIteration`` far from the walk that drained it,
``if it:`` is always true (iterators define no ``__bool__``), and
``len(it)`` / ``it[0]`` raise ``TypeError`` because there is no
length or index to ask.  A lazy producer built and discarded --
``map(save, rows)`` as a bare statement -- never runs at all: the
side effect everyone assumes happened simply did not.  After
``itertools.tee`` the original must not be touched again, or the
split copies lose items.  None of these announce themselves at the
site that caused them; the symptom is missing rows downstream.

Nothing in the tree tracks this fate: the discarded-work organ
follows threads and futures, missing-await follows coroutines, the
error scan is exception handlers, and the selected ruff families
(E/F/W/I/B/UP/SIM) contain no iterator-fate rule -- B905 checks
``zip`` strictness, not whether the zip is walked twice.  This
organ statically follows iterators it can *prove* are one-shot --
builtin lazy producers, ``itertools`` producers, generator
expressions, same-file generator functions, ``tee`` outputs -- and
ratchets fate breaks by identity.

Counted in the denominator, never flagged: a single full walk,
partial ``next()`` then walking the remainder, short-circuit
``any`` / ``all`` then the remainder, materialising with ``list()``
and reusing the list, reusing a proven reusable (``range``, a
comprehension, a literal), ``tee`` splits walked once each, and
reassignment resetting the fate.  Consumption inside a branch or
loop body is counted branch-uncertain, never flagged -- only one
branch may run.  An iterator handed to an unknown callable, stored,
returned fresh, or captured by a closure is counted escaped: the
callee owns its fate.  Unknown producers and shadowed builtin names
are counted, never guessed.

Pure stdlib over path -> text mappings.  No wiring, no census.
"""

from __future__ import annotations

import ast
import fnmatch
from typing import Any

__all__ = [
    "scan_iterator_fate",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

_LAZY_BUILTINS = {"map", "filter", "zip", "enumerate", "reversed"}
_ONE_SHOT_BUILTINS = _LAZY_BUILTINS | {"iter"}
_SAFE_BUILTINS = {
    "range", "list", "tuple", "set", "frozenset", "dict",
    "str", "bytes", "bytearray", "sorted",
}
_ITERTOOLS = {
    "accumulate", "chain", "combinations", "combinations_with_replacement",
    "compress", "count", "cycle", "dropwhile", "filterfalse", "groupby",
    "islice", "pairwise", "permutations", "product", "repeat",
    "starmap", "takewhile", "tee", "zip_longest",
}
_FULL_CONSUMERS = {
    "list", "tuple", "set", "frozenset", "sorted", "sum", "min", "max",
    "dict", "bytes", "bytearray",
}
_SHORT_CIRCUIT = {"any", "all"}


def _is_test(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


class _State:
    """Fate of one proven one-shot iterator object (aliases share it)."""

    def __init__(self, label: str) -> None:
        self.label = label
        # fresh | partial | exhausted | maybe | escaped | tee_original
        self.status = "fresh"
        self.counted_escape = False
        self.counted_uncertain = False


class _Scope:
    def __init__(self, qual: str, body: list[ast.stmt],
                 params: set[str]) -> None:
        self.qual = qual
        self.body = body
        self.params = params


def _own_yield(func: ast.FunctionDef) -> bool:
    """Yield in the function's own body, not a nested scope's."""
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                   ast.ClassDef)
        ):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _scopes(tree: ast.Module) -> list[_Scope]:
    found = [_Scope("<module>", tree.body, set())]

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{stmt.name}"
                args = stmt.args
                params = {
                    a.arg
                    for a in args.posonlyargs + args.args + args.kwonlyargs
                }
                if args.vararg:
                    params.add(args.vararg.arg)
                if args.kwarg:
                    params.add(args.kwarg.arg)
                found.append(_Scope(qual, stmt.body, params))
                visit(stmt.body, f"{qual}.")
            elif isinstance(stmt, ast.ClassDef):
                visit(stmt.body, f"{prefix}{stmt.name}.")
            else:
                for child in ast.iter_child_nodes(stmt):
                    if isinstance(child, ast.stmt):
                        visit([child], prefix)

    visit(tree.body, "")
    return found


def _bound_names(scope: _Scope) -> set[str]:
    """Names bound in this scope (locals shadow builtins throughout)."""
    bound = set(scope.params)
    stack: list[ast.AST] = list(scope.body)
    while stack:
        node = stack.pop()
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            bound.add(node.name)
            continue  # nested scope binds its own locals
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                bound.add(alias.asname or alias.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        stack.extend(ast.iter_child_nodes(node))
    return bound


class _File:
    """One file: proven producers, fate tracking per scope."""

    def __init__(self, path: str, tree: ast.Module,
                 counts: dict[str, int], sites: list[dict[str, Any]],
                 ordinals: dict[tuple[str, str, str], int]) -> None:
        self.path = path
        self.tree = tree
        self.counts = counts
        self.sites = sites
        self.ordinals = ordinals
        # same-file generator functions, by simple name when unique
        gens: dict[str, int] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and _own_yield(node):
                gens[node.name] = gens.get(node.name, 0) + 1
        self.generator_funcs = {n for n, c in gens.items() if c == 1}
        # itertools imports: module aliases and from-imported producers
        self.itertools_modules: set[str] = set()
        self.itertools_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "itertools":
                        self.itertools_modules.add(alias.asname or "itertools")
            elif isinstance(node, ast.ImportFrom) and node.module == "itertools":
                for alias in node.names:
                    if alias.name in _ITERTOOLS:
                        self.itertools_names.add(alias.asname or alias.name)
        self.qual = "<module>"
        self.bound: set[str] = set()
        self.tracked: dict[str, _State] = {}
        self.safe: set[str] = set()
        self.unknown: set[str] = set()
        self.unknown_counted: set[str] = set()

    # -- reporting ---------------------------------------------------
    def add(self, kind: str, name: str, detail: str, line: int) -> None:
        key = (self.qual, kind, name)
        self.ordinals[key] = self.ordinals.get(key, 0) + 1
        self.sites.append({
            "id": f"{self.path}:{self.qual}:{kind}:{name}"
                  f"#{self.ordinals[key]}",
            "path": self.path,
            "qualname": self.qual,
            "kind": kind,
            "name": name,
            "detail": detail,
            "line": line,
        })

    # -- producer classification --------------------------------------
    def classify(self, node: ast.AST) -> tuple[str, str] | None:
        """(one_shot|safe|unknown|shadowed|alias|tee, label)."""
        if isinstance(node, ast.GeneratorExp):
            return "one_shot", "generator expression"
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp,
                             ast.List, ast.Tuple, ast.Set, ast.Dict)):
            return "safe", "materialised collection"
        if isinstance(node, ast.Name):
            if node.id in self.tracked:
                return "alias", node.id
            if node.id in self.safe:
                return "safe", "reusable alias"
            if node.id in self.unknown:
                return "unknown", node.id
            return None
        if not isinstance(node, ast.Call):
            return None
        dotted = _dotted(node.func)
        last = dotted.rsplit(".", 1)[-1] if dotted else None
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name in self.itertools_names and name not in self.bound:
                return ("tee", name) if name == "tee" else ("one_shot", name)
            if name in _ONE_SHOT_BUILTINS or name in _SAFE_BUILTINS:
                if name in self.bound:
                    return "shadowed", name
                kind = "one_shot" if name in _ONE_SHOT_BUILTINS else "safe"
                return kind, name
            if name in self.generator_funcs:
                if name in self.bound:
                    return "shadowed", name
                return "one_shot", f"generator {name}()"
            return "unknown", name
        if isinstance(node.func, ast.Attribute) and dotted:
            root = dotted.split(".")[0]
            if root in self.itertools_modules and last in _ITERTOOLS:
                return ("tee", last) if last == "tee" else ("one_shot", last)
            return "unknown", dotted
        return "unknown", "callable"

    def is_inline_producer(self, node: ast.AST) -> str | None:
        """Label when node itself builds a proven one-shot iterator."""
        got = self.classify(node)
        if got and got[0] == "one_shot":
            return got[1]
        return None

    # -- fate events ---------------------------------------------------
    def _uncertain(self, state: _State) -> None:
        if not state.counted_uncertain:
            state.counted_uncertain = True
            self.counts["branch_uncertain"] += 1

    def consume(self, name: str, *, full: bool, certain: bool,
                line: int, how: str) -> None:
        if name in self.safe:
            self.counts["safe_reuse"] += 1
            return
        state = self.tracked.get(name)
        if state is None:
            if name in self.unknown and name not in self.unknown_counted:
                self.unknown_counted.add(name)
                self.counts["unknown_producer"] += 1
            return
        if state.status == "tee_original":
            if certain:
                self.add(
                    "use_after_tee", name,
                    f"{name} ({state.label}) used via {how} after "
                    "itertools.tee split it; the original must not be "
                    "touched again or the copies lose items", line)
            else:
                self._uncertain(state)
            return
        if state.status == "exhausted":
            if certain:
                kind = ("reused_after_exhaustion" if full
                        else "next_after_exhaustion")
                self.add(
                    kind, name,
                    f"{name} ({state.label}) consumed via {how} after a "
                    "proven full walk; an iterator walks once, so this "
                    "sees nothing", line)
            else:
                self._uncertain(state)
            return
        if state.status in ("maybe", "escaped"):
            self._uncertain(state)
            return
        if full:
            if state.status == "partial" and certain:
                self.counts["partial_then_remainder"] += 1
            elif certain:
                self.counts["single_full_use"] += 1
            state.status = "exhausted" if certain else "maybe"
            if not certain:
                self._uncertain(state)
        else:
            if certain:
                state.status = "partial"
            else:
                state.status = "maybe"
                self._uncertain(state)

    def escape(self, name: str) -> None:
        state = self.tracked.get(name)
        if state is not None and state.status in ("fresh", "partial"):
            state.status = "escaped"
            if not state.counted_escape:
                state.counted_escape = True
                self.counts["escaped"] += 1

    def truthiness(self, node: ast.AST, line: int) -> None:
        """Flag proven one-shot iterators used as a boolean."""
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                self.truthiness(value, line)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            self.truthiness(node.operand, line)
            return
        if isinstance(node, ast.Name) and node.id in self.tracked:
            state = self.tracked[node.id]
            self.add(
                "iterator_truthiness", node.id,
                f"truthiness of {node.id} ({state.label}) is always "
                "True; iterators define no __bool__, so the empty case "
                "is never taken -- materialise or peek instead", line)
            return
        label = self.is_inline_producer(node)
        if label:
            self.counts["proven_one_shot"] += 1
            self.add(
                "iterator_truthiness", label,
                f"truthiness of inline {label} is always True; "
                "iterators define no __bool__", line)

    def sized(self, node: ast.AST, line: int, how: str) -> None:
        if isinstance(node, ast.Name) and node.id in self.tracked:
            state = self.tracked[node.id]
            self.add(
                "sized_iterator", node.id,
                f"{how} on {node.id} ({state.label}) raises TypeError; "
                "an iterator has no length or index -- materialise "
                "with list() first", line)
            return
        label = self.is_inline_producer(node)
        if label:
            self.counts["proven_one_shot"] += 1
            self.add(
                "sized_iterator", label,
                f"{how} on inline {label} raises TypeError; an "
                "iterator has no length or index", line)


    # -- expression walking ---------------------------------------------
    def _unwrap_iter(self, node: ast.AST) -> ast.AST:
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "iter" and node.args
                and "iter" not in self.bound):
            return node.args[0]
        return node

    def expr(self, node: ast.AST, certain: bool) -> None:
        if isinstance(node, ast.Call):
            self._call(node, certain)
            return
        if isinstance(node, ast.BoolOp):
            self.truthiness(node, node.lineno)
            for value in node.values:
                if not isinstance(value, (ast.Name, ast.GeneratorExp)):
                    self.expr(value, certain)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            self.truthiness(node.operand, node.lineno)
            if not isinstance(node.operand, (ast.Name, ast.GeneratorExp)):
                self.expr(node.operand, certain)
            return
        if isinstance(node, ast.IfExp):
            self.truthiness(node.test, node.lineno)
            self.expr(node.test, certain)
            self.expr(node.body, False)
            self.expr(node.orelse, False)
            return
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for op, left, right in zip(node.ops, operands, operands[1:]):
                if isinstance(op, (ast.Eq, ast.NotEq)):
                    for side, other in ((left, right), (right, left)):
                        if (isinstance(side, ast.Name)
                                and side.id in self.tracked
                                and isinstance(other, (ast.List, ast.Tuple,
                                                       ast.Set))):
                            self.add(
                                "iterator_equality", side.id,
                                f"{side.id} compared to a collection is "
                                "always unequal; an iterator is not its "
                                "items -- materialise first", node.lineno)
            for operand in operands:
                self.expr(operand, certain)
            return
        if isinstance(node, ast.Subscript):
            if isinstance(node.value, ast.Name):
                self.sized(node.value, node.lineno, "indexing")
            else:
                self.sized(node.value, node.lineno, "indexing")
            self.expr(node.slice, certain)
            return
        if isinstance(node, ast.Starred):
            inner = self._unwrap_iter(node.value)
            if isinstance(inner, ast.Name):
                self.consume(inner.id, full=True, certain=certain,
                             line=node.lineno, how="unpacking")
            else:
                self.expr(node.value, certain)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp,
                             ast.GeneratorExp)):
            for gen in node.generators:
                inner = self._unwrap_iter(gen.iter)
                if isinstance(inner, ast.Name):
                    self.consume(inner.id, full=True, certain=certain,
                                 line=node.lineno, how="comprehension")
                else:
                    self.expr(gen.iter, certain)
                for cond in gen.ifs:
                    self.expr(cond, False)
            self.expr(node.elt if not isinstance(node, ast.DictComp)
                      else node.value, False)
            if isinstance(node, ast.DictComp):
                self.expr(node.key, False)
            return
        if isinstance(node, ast.NamedExpr):
            self.expr(node.value, certain)
            if isinstance(node.target, ast.Name):
                self.bind(node.target.id, node.value, certain)
            return
        if isinstance(node, ast.Lambda):
            for name in list(self.tracked):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name) and sub.id == name:
                        self.counts["closure_use"] += 1
                        self.escape(name)
                        break
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.expr(child, certain)
            elif isinstance(child, ast.keyword):
                self.expr(child.value, certain)

    def _call(self, node: ast.Call, certain: bool) -> None:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else None
        shadowed = name is not None and name in self.bound
        arg0 = self._unwrap_iter(node.args[0]) if node.args else None

        def visit_rest(skip_first: bool = True) -> None:
            for arg in node.args[1:] if skip_first else node.args:
                self.expr(arg, certain)
            for kw in node.keywords:
                self.expr(kw.value, certain)

        if name and not shadowed and arg0 is not None:
            if name in _FULL_CONSUMERS:
                if isinstance(arg0, ast.Name):
                    self.consume(arg0.id, full=True, certain=certain,
                                 line=node.lineno, how=f"{name}()")
                    visit_rest()
                    return
                label = self.is_inline_producer(arg0)
                if label:
                    self.counts["proven_one_shot"] += 1
                    self.counts["single_full_use"] += 1
                    for arg in node.args:
                        if arg is not node.args[0]:
                            self.expr(arg, certain)
                    visit_rest()
                    return
            if name in _SHORT_CIRCUIT:
                if isinstance(arg0, ast.Name):
                    self.consume(arg0.id, full=False, certain=certain,
                                 line=node.lineno, how=f"{name}()")
                    visit_rest()
                    return
            if name == "next":
                if isinstance(arg0, ast.Name):
                    self.consume(arg0.id, full=False, certain=certain,
                                 line=node.lineno, how="next()")
                    visit_rest()
                    return
            if name == "bool":
                self.truthiness(arg0, node.lineno)
                visit_rest()
                return
            if name in ("len", "reversed"):
                self.sized(arg0, node.lineno, f"{name}()")
                visit_rest()
                return
            if name == "iter":
                # iter(it) is it; fate handled by the enclosing use.
                return
        # itertools.islice consumes an unknown prefix: partial.
        dotted = _dotted(func)
        last = dotted.rsplit(".", 1)[-1] if dotted else None
        if last == "islice" and arg0 is not None and isinstance(arg0, ast.Name):
            self.consume(arg0.id, full=False, certain=certain,
                         line=node.lineno, how="islice()")
            visit_rest()
            return
        if last == "tee" and arg0 is not None and isinstance(arg0, ast.Name):
            # Handled at bind time when unpacked; a bare tee() call
            # still splits, so the original is spent either way.
            state = self.tracked.get(arg0.id)
            if state is not None:
                state.status = "tee_original"
            visit_rest()
            return
        # join consumes fully; __next__ advances one step.
        if isinstance(func, ast.Attribute):
            if func.attr == "join" and arg0 is not None:
                if isinstance(arg0, ast.Name):
                    self.consume(arg0.id, full=True, certain=certain,
                                 line=node.lineno, how="join()")
                    self.expr(func.value, certain)
                    visit_rest()
                    return
            if func.attr == "__next__" and isinstance(func.value, ast.Name):
                self.consume(func.value.id, full=False, certain=certain,
                             line=node.lineno, how="__next__()")
                visit_rest(skip_first=False)
                return
            self.expr(func.value, certain)
        # Unknown callable: tracked arguments escape to the callee.
        for arg in node.args:
            inner = self._unwrap_iter(arg)
            if isinstance(inner, ast.Name) and inner.id in self.tracked:
                self.escape(inner.id)
            else:
                self.expr(arg, certain)
        for kw in node.keywords:
            inner = self._unwrap_iter(kw.value)
            if isinstance(inner, ast.Name) and inner.id in self.tracked:
                self.escape(inner.id)
            else:
                self.expr(kw.value, certain)


    # -- binding ---------------------------------------------------------
    def bind(self, name: str, value: ast.AST, certain: bool) -> None:
        got = self.classify(value)
        self.tracked.pop(name, None)
        self.safe.discard(name)
        self.unknown.discard(name)
        if got is None:
            return
        kind, label = got
        if kind == "one_shot":
            # map(f, it) / zip(it, ...) wrap: wrapping consumes the
            # source when the wrapper is walked, so the source fate
            # escapes into the wrapper rather than being spent here.
            if isinstance(value, ast.Call):
                for arg in value.args:
                    inner = self._unwrap_iter(arg)
                    if isinstance(inner, ast.Name) and inner.id != name:
                        self.escape(inner.id)
            self.tracked[name] = _State(label)
            self.counts["proven_one_shot"] += 1
        elif kind == "safe":
            if (isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id in _FULL_CONSUMERS):
                self.counts["materialised"] += 1
            self.safe.add(name)
            self.counts["safe_reusable"] += 1
        elif kind == "alias":
            self.tracked[name] = self.tracked[label]
            self.counts["alias"] += 1
        elif kind == "shadowed":
            self.unknown.add(name)
            self.counts["shadowed_producer"] += 1
        elif kind == "tee":
            self.unknown.add(name)
        else:
            self.unknown.add(name)

    def bind_target(self, target: ast.AST, value: ast.AST,
                    certain: bool) -> None:
        if isinstance(target, ast.Name):
            self.bind(target.id, value, certain)
            return
        if isinstance(target, (ast.Tuple, ast.List)):
            got = self.classify(value)
            if got and got[0] == "tee":
                # a, b = tee(it): outputs are proven one-shot; the
                # original is spent (marked in _call / here).
                if isinstance(value, ast.Call) and value.args:
                    inner = self._unwrap_iter(value.args[0])
                    if isinstance(inner, ast.Name):
                        state = self.tracked.get(inner.id)
                        if state is not None:
                            state.status = "tee_original"
                for elt in target.elts:
                    if isinstance(elt, ast.Name):
                        self.tracked[elt.id] = _State("tee() split")
                        self.safe.discard(elt.id)
                        self.unknown.discard(elt.id)
                        self.counts["proven_one_shot"] += 1
                        self.counts["tee_split"] += 1
                return
            inner = self._unwrap_iter(value)
            if isinstance(inner, ast.Name) and inner.id in self.tracked:
                self.consume(inner.id, full=True, certain=certain,
                             line=value.lineno, how="unpacking")
            for elt in target.elts:
                if isinstance(elt, ast.Name):
                    self.tracked.pop(elt.id, None)
                    self.safe.discard(elt.id)
                    self.unknown.add(elt.id)
            return
        # Attribute / subscript store: a tracked value escapes.
        inner = self._unwrap_iter(value)
        if isinstance(inner, ast.Name):
            self.escape(inner.id)

    # -- statements --------------------------------------------------------
    def body(self, stmts: list[ast.stmt], certain: bool) -> None:
        for stmt in stmts:
            self.stmt(stmt, certain)

    def _snapshot(self) -> dict[int, str]:
        return {id(s): s.status for s in self.tracked.values()}

    def _merge_uncertain(self, before: dict[int, str]) -> None:
        for state in self.tracked.values():
            if before.get(id(state)) not in (None, state.status):
                if state.status not in ("escaped", "tee_original"):
                    state.status = "maybe"
                self._uncertain(state)

    def _test(self, test: ast.expr, certain: bool) -> None:
        # BoolOp / IfExp / bool() flag truthiness inside expr();
        # a bare name, `not name`, or inline producer needs it here.
        if isinstance(test, (ast.BoolOp, ast.IfExp)):
            self.expr(test, certain)
            return
        self.truthiness(test, test.lineno)
        if not isinstance(test, (ast.Name, ast.GeneratorExp)):
            self.expr(test, certain)

    def stmt(self, node: ast.stmt, certain: bool) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            for name in list(self.tracked):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name) and sub.id == name:
                        self.counts["closure_use"] += 1
                        self.escape(name)
                        break
            return
        if isinstance(node, ast.Assign):
            self.expr(node.value, certain)
            for target in node.targets:
                self.bind_target(target, node.value, certain)
            return
        if isinstance(node, ast.AnnAssign):
            if node.value is not None:
                self.expr(node.value, certain)
                self.bind_target(node.target, node.value, certain)
            return
        if isinstance(node, ast.AugAssign):
            self.expr(node.value, certain)
            if isinstance(node.target, ast.Name):
                self.tracked.pop(node.target.id, None)
                self.safe.discard(node.target.id)
                self.unknown.add(node.target.id)
            return
        if isinstance(node, ast.Expr):
            label = self.is_inline_producer(node.value)
            if label and label != "iter":
                self.counts["proven_one_shot"] += 1
                self.add(
                    "discarded_lazy_iterator", label,
                    f"bare {label} statement: a lazy iterator built "
                    "and discarded never runs, so its side effects "
                    "never happen", node.lineno)
                # Still walk arguments: sources may be consumed/escape.
                if isinstance(node.value, ast.Call):
                    for arg in node.value.args:
                        inner = self._unwrap_iter(arg)
                        if isinstance(inner, ast.Name):
                            self.escape(inner.id)
                        else:
                            self.expr(arg, certain)
                return
            self.expr(node.value, certain)
            return
        if isinstance(node, ast.Return):
            if node.value is not None:
                inner = self._unwrap_iter(node.value)
                if isinstance(inner, ast.Name) and inner.id in self.tracked:
                    state = self.tracked[inner.id]
                    if state.status == "exhausted" and certain:
                        self.add(
                            "returned_exhausted_iterator", inner.id,
                            f"{inner.id} ({state.label}) returned after "
                            "a proven full walk; the caller receives an "
                            "iterator that yields nothing", node.lineno)
                    else:
                        self.escape(inner.id)
                else:
                    self.expr(node.value, certain)
            return
        if isinstance(node, ast.If):
            self._test(node.test, certain)
            before = self._snapshot()
            self.body(node.body, False)
            self.body(node.orelse, False)
            self._merge_uncertain(before)
            return
        if isinstance(node, ast.Assert):
            self._test(node.test, certain)
            if node.msg is not None:
                self.expr(node.msg, certain)
            return
        if isinstance(node, ast.While):
            self._test(node.test, certain)
            before = self._snapshot()
            self.body(node.body, False)
            self.body(node.orelse, False)
            self._merge_uncertain(before)
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            inner = self._unwrap_iter(node.iter)
            breaks = any(
                isinstance(sub, (ast.Break, ast.Return))
                for stmt_ in node.body for sub in ast.walk(stmt_)
                if not isinstance(stmt_, (ast.FunctionDef,
                                          ast.AsyncFunctionDef))
            )
            if isinstance(inner, ast.Name):
                self.consume(inner.id, full=not breaks, certain=certain,
                             line=node.lineno, how="for loop")
            else:
                label = self.is_inline_producer(node.iter)
                if label:
                    self.counts["proven_one_shot"] += 1
                    self.counts["single_full_use"] += 1
                else:
                    self.expr(node.iter, certain)
            for sub in ast.walk(node.target):
                if isinstance(sub, ast.Name):
                    self.tracked.pop(sub.id, None)
                    self.safe.discard(sub.id)
                    self.unknown.add(sub.id)
            before = self._snapshot()
            self.body(node.body, False)
            self.body(node.orelse, False)
            self._merge_uncertain(before)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self.expr(item.context_expr, certain)
                if item.optional_vars is not None:
                    for sub in ast.walk(item.optional_vars):
                        if isinstance(sub, ast.Name):
                            self.tracked.pop(sub.id, None)
                            self.unknown.add(sub.id)
            self.body(node.body, certain)
            return
        if isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            before = self._snapshot()
            self.body(node.body, False)
            for handler in node.handlers:  # type: ignore[attr-defined]
                self.body(handler.body, False)
            self.body(node.orelse, False)
            self.body(node.finalbody, certain)
            self._merge_uncertain(before)
            return
        if isinstance(node, ast.Delete):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.tracked.pop(target.id, None)
                    self.safe.discard(target.id)
                    self.unknown.discard(target.id)
            return
        # Generic statement: walk expressions, then nested bodies.
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.expr(child, certain)
            elif isinstance(child, ast.stmt):
                self.stmt(child, False)

    def run(self) -> None:
        for scope in _scopes(self.tree):
            self.qual = scope.qual
            self.bound = _bound_names(scope)
            self.tracked = {}
            self.safe = set()
            self.unknown = set(scope.params)
            self.unknown_counted = set()
            self.body(scope.body, True)


def scan_iterator_fate(
    sources: Any,
    *,
    exclusions: Any = (),
    include_tests: bool = False,
) -> dict[str, Any]:
    if not isinstance(sources, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in sources.items()
    ):
        return {"verdict": "bad_input", "field": "sources", "sites": []}
    if not isinstance(exclusions, (list, tuple)) or not all(
        isinstance(e, str) for e in exclusions
    ):
        return {"verdict": "bad_input", "field": "exclusions", "sites": []}
    if not sources:
        return {"verdict": "no_sources", "sites": [], "denominator": 0}

    sites: list[dict[str, Any]] = []
    counts = {
        "proven_one_shot": 0,
        "safe_reusable": 0,
        "single_full_use": 0,
        "partial_then_remainder": 0,
        "materialised": 0,
        "safe_reuse": 0,
        "tee_split": 0,
        "alias": 0,
        "escaped": 0,
        "closure_use": 0,
        "branch_uncertain": 0,
        "unknown_producer": 0,
        "shadowed_producer": 0,
        "excluded_files": 0,
        "test_files_exempt": 0,
    }
    used_exclusions: set[str] = set()
    parse_errors: list[str] = []
    scanned = 0
    ordinals: dict[tuple[str, str, str], int] = {}

    for path in sorted(sources):
        if any(fnmatch.fnmatch(path, pat) for pat in exclusions):
            counts["excluded_files"] += 1
            used_exclusions.update(
                pat for pat in exclusions if fnmatch.fnmatch(path, pat)
            )
            continue
        if _is_test(path) and not include_tests:
            counts["test_files_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_errors.append(path)
            continue
        scanned += 1
        _File(path, tree, counts, sites, ordinals).run()

    denominator = counts["proven_one_shot"] + counts["safe_reusable"]
    result: dict[str, Any] = {
        "sites": sites,
        "counts": counts,
        "denominator": denominator,
        "unused_exclusions": [e for e in exclusions if e not in used_exclusions],
        "parse_errors": parse_errors,
    }
    if parse_errors:
        result["verdict"] = "unknown"
    elif scanned == 0:
        result["verdict"] = "unknown"
        result["reason"] = "all sources excluded or exempt"
    elif denominator == 0:
        result["verdict"] = "no_iterator_sites"
    elif sites:
        result["verdict"] = "iterator_fate_found"
    else:
        result["verdict"] = "clean"
    return result


def make_baseline(
    scan: dict[str, Any], *, exclusions: Any = (), recorded_at: float
) -> dict[str, Any]:
    return {
        "sites": sorted(s["id"] for s in scan.get("sites", [])),
        "exclusions": list(exclusions),
        "recorded_at": recorded_at,
    }


def check_ratchet(
    scan: dict[str, Any],
    baseline: Any,
    *,
    now_s: float,
    max_age_s: float = 30 * 24 * 3600,
) -> dict[str, Any]:
    if not isinstance(baseline, dict) or not isinstance(
        baseline.get("sites"), list
    ) or not all(isinstance(s, str) for s in baseline["sites"]):
        return {"verdict": "bad_input", "field": "baseline"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown", "reason": "scan cannot ratchet"}
    recorded = baseline.get("recorded_at")
    if not isinstance(recorded, (int, float)) or isinstance(recorded, bool):
        return {"verdict": "bad_input", "field": "baseline.recorded_at"}
    if recorded > now_s:
        return {"verdict": "future_baseline", "recorded_at": recorded}
    if now_s - recorded > max_age_s:
        return {"verdict": "stale_baseline", "recorded_at": recorded}
    base_excl = set(baseline.get("exclusions", []))
    if scan.get("counts", {}).get("excluded_files", 0) and not base_excl:
        return {"verdict": "unknown", "reason": "exclusions not in baseline"}
    known = set(baseline["sites"])
    new = [s for s in scan.get("sites", []) if s["id"] not in known]
    if new:
        return {"verdict": "regression", "new_sites": new}
    return {"verdict": "pass", "sites": len(scan.get("sites", []))}


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"verdict": "bad_input", "field": "baseline"}
    old_sites, new_sites = set(old.get("sites", [])), set(new.get("sites", []))
    blessed = sorted(new_sites - old_sites)
    if blessed:
        return {
            "verdict": "regression",
            "reason": "blessing new sites",
            "sites": blessed,
        }
    widened = sorted(
        set(new.get("exclusions", [])) - set(old.get("exclusions", []))
    )
    if widened:
        return {
            "verdict": "regression",
            "reason": "exclusion widening",
            "exclusions": widened,
        }
    return {"verdict": "pass"}
