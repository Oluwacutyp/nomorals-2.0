"""Descriptor-contract ratchet (Workshop 89, pure slice).

Statically judges the descriptor protocol in a class's own body:
``__get__``, ``__set__``, ``__delete__`` and ``__set_name__``.
CPython calls these with a fixed positional shape, and the shape
depends on how the dunder is bound.  A plain definition receives
the descriptor instance first (``__get__``/``__set__``/
``__set_name__``: 3 positional arguments, ``__delete__``: 2).
``@staticmethod`` is the trap: ``__get__`` is looked up on the
descriptor's type and still receives 3 arguments (instance, owner
instance, owner type), while ``__set__``/``__delete__``/
``__set_name__`` are looked up on the instance and receive one
fewer (2/1/2).  ``@classmethod`` over ``__get__``/``__set__``/
``__delete__`` leaves a ``classmethod`` object where CPython
expects a callable (``TypeError`` on access), while over
``__set_name__`` it works and receives class, owner and name.
An ``async def`` descriptor dunder returns a coroutine nobody
awaits: reads yield the coroutine object, writes and deletes
silently do nothing, ``__set_name__`` is ignored.  Defining the
same dunder twice discards the first definition; overwriting a
definition with a non-callable literal (``__get__ = None``) makes
access raise ``TypeError``.  Complete (get+set), read-only
(get only), write-only (set/delete only) and ``__set_name__``-only
descriptors with a callable shape are counted safe beside
findings.  Semantics verified against CPython.

Pure stdlib over a path -> text mapping, parse only, never executes
the scanned source.  Only provable own-body sites are judged:
conditional descriptor definitions, unknown decorators over a
descriptor dunder, ``property``/``cached_property`` combinations,
shadowed ``staticmethod``/``classmethod`` spellings and assignment
of a name/attribute/call result to a descriptor dunder are
``unknown``, never guessed.  Inherited descriptor dunders are
judged at the defining class; cross-module inheritance is a named
residual, not a guessed site.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("descriptor_arity", "async_descriptor",
         "duplicate_descriptor", "descriptor_overwritten",
         "descriptor_decorator")

_DUNDERS = ("__get__", "__set__", "__delete__", "__set_name__")
# Positional arguments CPython delivers to the underlying function.
_PLAIN_ARGC = {"__get__": 3, "__set__": 3, "__delete__": 2,
               "__set_name__": 3}
_STATIC_ARGC = {"__get__": 3, "__set__": 2, "__delete__": 1,
                "__set_name__": 2}
_CLASS_ARGC = {"__set_name__": 3}  # others: not callable at all
_CANON = ("staticmethod", "classmethod", "property",
          "cached_property")


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


class _Names:
    """Canonical decorator spellings, plus shadowed ones."""

    def __init__(self, tree):
        self.aliases = {}
        self.shadowed = set()
        self.modules = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                for alias in node.names:
                    if alias.name == "cached_property":
                        local = alias.asname or alias.name
                        if node.module == "functools":
                            self.aliases[local] = "cached_property"
                        else:
                            self.shadowed.add(local)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "functools":
                        self.modules[alias.asname or alias.name] = \
                            "functools"
                    elif alias.asname in _CANON:
                        self.shadowed.add(alias.asname)
        for node in tree.body:
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) \
                    else [node.target]
                for target in targets:
                    bound += [sub.id for sub in ast.walk(target)
                              if isinstance(sub, ast.Name)]
            for name in bound:
                if name in _CANON or name in self.aliases:
                    self.shadowed.add(name)
        for name in _CANON:
            self.aliases.setdefault(name, name)

    def classify(self, node):
        """(canonical, shadowed) or (None, False)."""
        if isinstance(node, ast.Name) and node.id in self.aliases:
            return self.aliases[node.id], node.id in self.shadowed
        if isinstance(node, ast.Attribute) and \
                node.attr == "cached_property" and \
                isinstance(node.value, ast.Name):
            if self.modules.get(node.value.id) == "functools":
                return "cached_property", False
            return "cached_property", True
        return None, False


def _collect_classes(tree):
    out = []

    def visit(node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                q = qual + "." + child.name if qual else child.name
                out.append((q, child))
                visit(child, q)
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                q = qual + "." + child.name if qual else child.name
                visit(child, q)
            else:
                visit(child, qual)

    visit(tree, "")
    out.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return out


def _accepts(args, argc):
    """True when a signature can be called with ``argc`` positional
    arguments and no keywords."""
    positional = list(getattr(args, "posonlyargs", [])) + \
        list(args.args)
    required = len(positional) - len(args.defaults)
    if argc < required:
        return False
    if args.vararg is None and argc > len(positional):
        return False
    if any(default is None for default in args.kw_defaults):
        return False  # required keyword-only argument
    return True


class _Judge:
    def __init__(self, emit, unknown, counts, names):
        self.emit, self.unknown, self.counts = emit, unknown, counts
        self.names = names
        self._findings = 0
        self._unknowns = 0

    def _site(self, findings_before, unknowns_before):
        self.counts["sites"] += 1
        if self._unknowns == unknowns_before:
            self.counts["judged"] += 1
            if self._findings == findings_before:
                self.counts["safe"] += 1
        else:
            self.counts["dynamic_skipped"] += 1

    def _emit(self, qual, kind, detail):
        self._findings += 1
        self.emit(qual, kind, detail)

    def _mark(self, qual, reason):
        self._unknowns += 1
        self.unknown(qual, reason)

    def judge_class(self, qual, node):
        # Final own-body binding per descriptor dunder, in order.
        bindings = {name: [] for name in _DUNDERS}
        conditional = False
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                if stmt.name in bindings:
                    bindings[stmt.name].append(("def", stmt))
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if isinstance(stmt, ast.AnnAssign) and \
                        stmt.value is None:
                    continue
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for target in targets:
                    if isinstance(target, ast.Name) and \
                            target.id in bindings:
                        bindings[target.id].append(
                            ("assign", stmt.value))
            else:
                for sub in ast.walk(stmt):
                    if isinstance(sub, (ast.FunctionDef,
                                        ast.AsyncFunctionDef)) and \
                            sub.name in bindings:
                        conditional = True
                    elif isinstance(sub, ast.Name) and \
                            isinstance(sub.ctx, ast.Store) and \
                            sub.id in bindings:
                        conditional = True
        present = [name for name in _DUNDERS if bindings[name]]
        if not present and not conditional:
            return
        before_f, before_u = self._findings, self._unknowns
        self.counts["classes"] += 1
        if conditional:
            self._mark(qual, "conditional_descriptor")
        final = {}
        for name in present:
            entries = bindings[name]
            defs = [e for e in entries if e[0] == "def"]
            if len(defs) > 1:
                self._emit(qual, "duplicate_descriptor",
                           "method=%s definitions=%d"
                           % (name, len(defs)))
            kind, payload = entries[-1]
            final[name] = (kind, payload)
            if kind == "assign":
                self._judge_assignment(qual, name, payload,
                                       had_def=bool(defs))
            else:
                self._judge_def(qual, name, payload)
        self._count_shape(final)
        self._site(before_f, before_u)

    def _count_shape(self, final):
        names = set(final)
        if "__get__" in names and "__set__" in names:
            self.counts["complete_descriptors"] += 1
        elif names == {"__get__"} or \
                names == {"__get__", "__set_name__"}:
            self.counts["read_only_descriptors"] += 1
        elif "__get__" not in names and \
                names & {"__set__", "__delete__"}:
            self.counts["write_only_descriptors"] += 1
        elif names == {"__set_name__"}:
            self.counts["set_name_only_descriptors"] += 1

    def _judge_assignment(self, qual, name, value, had_def):
        if isinstance(value, ast.Lambda):
            if not _accepts(value.args, _PLAIN_ARGC[name]):
                self._emit(qual, "descriptor_arity",
                           "method=%s form=lambda argc=%d"
                           % (name, _PLAIN_ARGC[name]))
            return
        if isinstance(value, ast.Constant):
            if had_def:
                self._emit(qual, "descriptor_overwritten",
                           "method=%s" % name)
            else:
                self._emit(qual, "descriptor_overwritten",
                           "method=%s" % name)
            return
        self._mark(qual, "descriptor_assignment_unknown")

    def _judge_def(self, qual, name, func):
        decs = [self.names.classify(dec)
                for dec in func.decorator_list]
        form = "plain"
        for canon, shadowed in decs:
            if canon is None:
                self._mark(qual, "unknown_decorator_over_descriptor")
                return
            if shadowed:
                self._mark(qual, "shadowed_descriptor_decorator")
                return
            if canon in ("property", "cached_property"):
                self._mark(qual, "property_descriptor_combination")
                return
            if form != "plain":
                self._mark(qual, "stacked_descriptor_decorators")
                return
            form = canon
        if isinstance(func, ast.AsyncFunctionDef):
            self._emit(qual, "async_descriptor", "method=%s" % name)
        if form == "classmethod" and name not in _CLASS_ARGC:
            self._emit(qual, "descriptor_decorator",
                       "method=%s decorator=classmethod" % name)
            return
        argc = {"plain": _PLAIN_ARGC, "staticmethod": _STATIC_ARGC,
                "classmethod": _CLASS_ARGC}[form][name]
        if form == "staticmethod":
            self.counts["staticmethod_descriptors"] += 1
        if not _accepts(func.args, argc):
            self._emit(qual, "descriptor_arity",
                       "method=%s form=%s argc=%d"
                       % (name, form, argc))


def scan_sources(sources, *, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input",
                "detail": "sources must be path->text"}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "counts": {}, "denominator": 0}
    exclusions = tuple(exclusions or ())
    findings, unknown = [], []
    counts = {"sites": 0, "judged": 0, "safe": 0, "classes": 0,
              "complete_descriptors": 0, "read_only_descriptors": 0,
              "write_only_descriptors": 0,
              "set_name_only_descriptors": 0,
              "staticmethod_descriptors": 0, "dynamic_skipped": 0,
              "test_exempt": 0, "excluded": 0}
    used = set()
    for path in sorted(sources):
        if path in exclusions:
            counts["excluded"] += 1
            used.add(path)
            continue
        if exempt_tests and _is_test_path(path):
            counts["test_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown.append({"path": path, "qualname": None,
                            "reason": "parse_error"})
            continue
        names = _Names(tree)
        seen = {}

        def emit(qual, kind, detail, path=path, seen=seen):
            occ = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occ + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occ}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path,
                             "qualname": qual, "detail": detail,
                             "identity": identity})

        def mark(qual, reason, path=path):
            unknown.append({"path": path, "qualname": qual,
                            "reason": reason})

        judge = _Judge(emit, mark, counts, names)
        for qual, node in _collect_classes(tree):
            judge.judge_class(qual, node)
    unused = [e for e in exclusions if e not in used]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings,
            "unknown": unknown, "counts": counts,
            "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a
    regression, even when the total falls.  An unknown scan can
    never pass."""
    if not isinstance(scan, dict) or "findings" not in scan or \
            not isinstance(baseline_identities,
                           (list, tuple, set, frozenset)):
        return {"verdict": "bad_input"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources",
                               "no_sites"):
        return {"verdict": "unknown", "detail": scan.get("verdict")}
    baseline = set(baseline_identities)
    current = {f["identity"] for f in scan["findings"]}
    new = sorted(current - baseline)
    if new:
        return {"verdict": "regression", "new_identities": new,
                "current": len(current), "baseline": len(baseline)}
    return {"verdict": "ok", "current": len(current),
            "baseline": len(baseline),
            "removed": len(baseline - current)}
