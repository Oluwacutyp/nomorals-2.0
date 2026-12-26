"""Iterator-contract ratchet (Workshop 90).

Pure stdlib, parse-only judge over path->text sources.  Finds classes whose
own body breaks the iterator / async-iterator protocol in ways CPython
rejects or silently misbehaves on:

- ``__next__`` without ``__iter__`` (object is not iterable), and the async
  twin ``__anext__`` without ``__aiter__``;
- ``__iter__``/``__aiter__`` provably returning ``self`` while the class has
  no ``__next__``/``__anext__`` (iter() returned non-iterator);
- ``__iter__`` provably returning a literal non-iterator on every return;
- dunder arity the protocol call cannot satisfy, by binding form (plain and
  ``@classmethod`` receive one receiver argument, ``@staticmethod``
  receives none);
- ``async def`` ``__iter__``/``__next__``/``__aiter__`` (coroutine where an
  iterator/value is required; ``__anext__`` is the one that must be async
  or return an awaitable, so a plain ``__anext__`` is never judged here);
- duplicate dunder definitions discarding the first;
- non-callable literal overwrites (``__next__ = None``).

Safe counterparts are counted beside findings: complete sync/async pairs,
iterable-only classes (``__iter__`` returning something else), correct
staticmethod/classmethod shapes, defaults and ``*args`` receivers.
Anything unprovable -- unknown bases for pair checks, conditional
definitions, unknown/shadowed decorators, assignment shapes, parse
errors -- is counted unknown, never guessed, and blocks a clean verdict.
"""
from __future__ import annotations

import ast
import hashlib

DUNDERS = ("__iter__", "__next__", "__aiter__", "__anext__")
PAIRS = (("__iter__", "__next__"), ("__aiter__", "__anext__"))
ASYNC_FORBIDDEN = ("__iter__", "__next__", "__aiter__")
KNOWN_NON_ENFORCING_BASES = {"object", "Generic"}
TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _decorator_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _arity_ok(fn, binding):
    """Protocol calls pass exactly `want` positional args after binding."""
    want = 0 if binding == "staticmethod" else 1
    args = fn.args
    if args.kwonlyargs and any(d is None for d in args.kw_defaults):
        return False
    positional = list(args.posonlyargs) + list(args.args)
    required = len(positional) - len(args.defaults)
    if required > want:
        return False
    if len(positional) < want and args.vararg is None:
        return False
    return True


def _returns(fn):
    out = []
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Return):
            out.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return out


def _is_self_return(ret, fn):
    if ret.value is None or not isinstance(ret.value, ast.Name):
        return False
    positional = list(fn.args.posonlyargs) + list(fn.args.args)
    return bool(positional) and ret.value.id == positional[0].arg


def _is_literal_non_iterator(ret):
    if ret.value is None:
        return True
    return isinstance(ret.value, (ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Set))


class _ClassInfo:
    def __init__(self, node, qualname):
        self.node = node
        self.qualname = qualname
        self.defs = {}          # dunder -> list[(fn, binding, unknown_decorator)]
        self.overwrites = []    # (dunder, literal_noncallable)
        self.unknown = 0
        self.bases = []         # base names or None for unprovable
        for base in node.bases:
            if isinstance(base, ast.Name):
                self.bases.append(base.id)
            elif isinstance(base, ast.Attribute):
                self.bases.append(base.attr)
            elif isinstance(base, ast.Subscript) and isinstance(base.value, ast.Name):
                self.bases.append(base.value.id)
            else:
                self.bases.append(None)


def _collect(tree):
    classes = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                qual = f"{prefix}{child.name}"
                info = _ClassInfo(child, qual)
                classes[qual] = info
                _fill(info)
                visit(child, qual + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return classes


def _fill(info):
    for stmt in info.node.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name in DUNDERS:
            binding = "plain"
            unknown_dec = False
            for dec in stmt.decorator_list:
                name = _decorator_name(dec)
                if name in ("staticmethod", "classmethod"):
                    if binding != "plain":
                        unknown_dec = True
                    binding = name
                else:
                    unknown_dec = True
            info.defs.setdefault(stmt.name, []).append((stmt, binding, unknown_dec))
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id in DUNDERS:
                    literal = isinstance(stmt.value, ast.Constant) or isinstance(
                        stmt.value, (ast.List, ast.Tuple, ast.Dict, ast.Set))
                    info.overwrites.append((target.id, literal))
        elif isinstance(stmt, (ast.If, ast.Try, ast.TryStar if hasattr(ast, "TryStar") else ast.Try)):
            for sub in ast.walk(stmt):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name in DUNDERS:
                    info.unknown += 1
                    info.defs.setdefault(sub.name, [])


def scan(sources, exempt_tests=False, exclusions=()):
    """Judge iterator contracts in {path: text}. Returns a verdict dict."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "unknown": 0, "sites": 0, "safe": {}}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": 0, "sites": 0, "safe": {}}
    exclusions = tuple(exclusions or ())
    findings, unknown, sites = [], 0, 0
    safe = {"complete_pair": 0, "iterable_only": 0, "async_pair": 0, "correct_shape": 0}
    exempted, excluded_hits = 0, set()
    seen = {}

    def add(path, qual, kind, detail):
        key = (path, qual, kind, detail)
        occ = seen.get(key, 0)
        seen[key] = occ + 1
        ident = _identity(path, qual, kind, detail, occ)
        if ident in exclusions or f"{path}:{qual}:{kind}" in exclusions:
            excluded_hits.add(ident if ident in exclusions else f"{path}:{qual}:{kind}")
            return
        findings.append({"id": ident, "path": path, "class": qual, "kind": kind, "detail": detail})

    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            exempted += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            unknown += 1
            continue
        classes = _collect(tree)
        by_name = {}
        for qual, info in classes.items():
            by_name.setdefault(info.node.name, []).append(info)

        def inherited(info, dunder, depth=0):
            """True/False/None: does a base provably supply dunder?"""
            if depth > 8:
                return None
            result = False
            for base in info.bases:
                if base is None:
                    return None
                if base in KNOWN_NON_ENFORCING_BASES:
                    continue
                candidates = by_name.get(base, [])
                if not candidates:
                    return None
                for cand in candidates:
                    if cand.defs.get(dunder):
                        result = True
                    else:
                        sub = inherited(cand, dunder, depth + 1)
                        if sub is None:
                            return None
                        result = result or sub
            return result

        for qual, info in classes.items():
            present = {d for d, v in info.defs.items() if v}
            overwritten = {d for d, lit in info.overwrites}
            unknown += info.unknown
            if not present and not overwritten:
                continue
            sites += 1
            for dunder in DUNDERS:
                defs = info.defs.get(dunder, [])
                if len(defs) > 1:
                    add(path, qual, "duplicate_iterator", dunder)
                for fn, binding, unknown_dec in defs:
                    if unknown_dec:
                        unknown += 1
                        continue
                    if isinstance(fn, ast.AsyncFunctionDef) and dunder in ASYNC_FORBIDDEN:
                        add(path, qual, "async_iterator", dunder)
                    if not _arity_ok(fn, binding):
                        add(path, qual, "iterator_arity", dunder)
                    else:
                        safe["correct_shape"] += 1
            for dunder, literal in info.overwrites:
                if literal:
                    add(path, qual, "iterator_overwritten", dunder)
                else:
                    unknown += 1
            for iter_d, next_d in PAIRS:
                has_iter, has_next = iter_d in present, next_d in present
                if has_next and not has_iter:
                    inh = inherited(info, iter_d)
                    if inh is False:
                        add(path, qual, "next_without_iter", next_d)
                    elif inh is None:
                        unknown += 1
                if has_iter and has_next:
                    safe["complete_pair" if iter_d == "__iter__" else "async_pair"] += 1
                if has_iter and not has_next:
                    fn = info.defs[iter_d][-1][0]
                    rets = _returns(fn)
                    if rets and all(_is_self_return(r, fn) for r in rets):
                        inh = inherited(info, next_d)
                        if inh is False:
                            add(path, qual, "iter_returns_self_without_next", iter_d)
                        elif inh is None:
                            unknown += 1
                    elif iter_d == "__iter__" and rets and all(
                            _is_literal_non_iterator(r) for r in rets):
                        add(path, qual, "iter_returns_non_iterator", iter_d)
                    else:
                        safe["iterable_only"] += 1
    unused = [e for e in exclusions if e not in excluded_hits]
    if sites == 0 and not findings:
        verdict = "unknown" if unknown else "no_sites"
    elif findings:
        verdict = "findings"
    elif unknown:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "sites": sites, "safe": safe, "exempted": exempted,
            "exclusions_used": sorted(excluded_hits), "exclusions_unused": unused}


def check_ratchet(baseline_ids, result):
    """Tighten-only: current finding ids must be a subset of the baseline."""
    if not isinstance(baseline_ids, (list, tuple, set)) or not isinstance(result, dict):
        return {"verdict": "bad_input"}
    if result.get("verdict") in ("bad_input", "no_sources", "unknown", "no_sites"):
        return {"verdict": "unknown_scan", "passed": False}
    current = {f["id"] for f in result.get("findings", [])}
    baseline = set(baseline_ids)
    new = sorted(current - baseline)
    return {"verdict": "regression" if new else "ok", "passed": not new,
            "new": new, "fixed": sorted(baseline - current),
            "current_total": len(current), "baseline_total": len(baseline)}
