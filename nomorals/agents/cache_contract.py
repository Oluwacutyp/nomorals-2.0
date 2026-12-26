"""Static ratchet for the ``functools`` cache contract.

Pure stdlib, parse only: the scanner takes a ``path -> text`` mapping and
judges same-source ``cache`` / ``lru_cache`` / ``cached_property`` uses
without importing or executing any of the scanned code.

Judged (denominator = judged decorated definitions + manual marker
calls + cached_property alias/setter sites):

- decorator shape: ``@cache()`` / ``@cache(x)`` (``cache`` takes exactly
  the function), ``@cached_property()`` call form, ``@lru_cache`` with an
  unknown keyword, more than two positionals, or a duplicated
  ``maxsize``/``typed`` argument;
- ``maxsize`` literals that are not a non-negative int or ``None``
  (float/str/collection literals raise ``TypeError``; ``True`` silently
  means 1 and a negative silently means 0, i.e. no caching);
- ``typed`` literals that are not bool (silently truthiness-coerced);
- ``cache``/``lru_cache`` on an ``async def`` (the coroutine object is
  cached; the second call raises ``RuntimeError: cannot reuse already
  awaited coroutine``) or on a generator function (the exhausted
  generator is cached; the second call yields nothing);
- a cached function parameter annotated with a provably unhashable type
  (``list``/``dict``/``set``/``bytearray``, subscripted or not) -- every
  call with such an argument raises ``TypeError: unhashable type``;
- stacked cache decorators on one definition;
- ``cached_property`` in a class with ``__slots__`` and provably no
  ``__dict__`` (own slots, same-source bases resolved; ``TypeError`` on
  first access), on an ``async def`` (caches the coroutine), with an
  arity other than exactly ``(self)``, outside a class body, or on a
  class;
- the same ``cached_property`` assigned to two names in one class
  (``TypeError`` at class creation), and ``@name.setter``/``deleter``
  on a ``cached_property`` (``AttributeError`` at class creation);
- manual ``cache(...)`` / ``lru_cache(...)(...)`` /
  ``cached_property(...)`` calls with a wrong shape or a provably
  non-callable literal target.

Well-shaped uses are counted safe, including ``@cache`` on a class
(constructor caching), ``@lru_cache`` bare, and ``cached_property`` in
a class with a ``__dict__``.  ``lru_cache`` on an instance method is
not judged here: ruff's bugbear ``B019`` (selected via ``B`` in
pyproject) already owns that leak.  Foreign markers are outside the
denominator and never counted safe.  Shadowed, unimported,
star-imported, conditional, starred-argument, unknown-base and
parse-error shapes are ``unknown`` and block a clean verdict; dynamic
``maxsize``/``typed`` values are ``dynamic_skipped``, never guessed.
``no_sites`` is never clean, garbage input is ``bad_input`` and an
empty mapping is ``no_sources``.  Identities are line-move stable and
carry no raw source.  The ratchet is tighten-only and an unknown scan
cannot pass it.

Residuals (named, not judged): cross-module classes/bases, deliberate
markers, generated code, unhashable arguments without annotations,
cache invalidation/staleness, and ``maxsize`` sizing policy.
"""

from __future__ import annotations

import ast
from collections import Counter

__all__ = ["scan_sources", "check_ratchet", "identities", "KINDS"]

KINDS = (
    "decorator_shape",
    "maxsize_shape",
    "typed_shape",
    "async_cached",
    "generator_cached",
    "unhashable_annotation",
    "stacked_cache",
    "cached_property_slots",
    "cached_property_arity",
    "cached_property_position",
    "cached_property_alias",
    "cached_property_setter",
    "non_callable_target",
)

_MARKERS = ("cache", "lru_cache", "cached_property")
_UNHASHABLE = {"list", "dict", "set", "bytearray", "List", "Dict", "Set",
               "ByteArray"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _literal(node):
    """(is_literal, value) for provable literal shapes."""
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return True, []
    if isinstance(node, ast.Dict):
        return True, {}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner_ok, inner = _literal(node.operand)
        if inner_ok and isinstance(inner, (int, float)) \
                and not isinstance(inner, bool):
            return True, -inner if isinstance(node.op, ast.USub) else inner
    return False, None


def _own_yield(fn):
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _annotation_unhashable(node):
    if node is None:
        return False
    if isinstance(node, ast.Name):
        return node.id in _UNHASHABLE
    if isinstance(node, ast.Subscript):
        return _annotation_unhashable(node.value)
    if isinstance(node, ast.Attribute):
        return node.attr in _UNHASHABLE
    if isinstance(node, ast.BinOp):  # X | Y union
        return _annotation_unhashable(node.left) \
            or _annotation_unhashable(node.right)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split("[")[0].strip() in _UNHASHABLE
    return False


class _FileScan:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.unknown = []
        self.dynamic_skipped = 0
        self.denominator = 0
        self.safe = 0
        self.markers = {}        # bare name -> canonical marker
        self.module_aliases = set()
        self.star_import = False
        self.shadowed = set()
        self.classes = {}        # module-level class name -> ClassDef
        self.ambiguous_classes = set()
        self.decorator_ids = set()
        self._collect()

    # -- collection -------------------------------------------------
    def _collect(self):
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.module == "functools":
                for alias in node.names:
                    if alias.name in _MARKERS:
                        self.markers[alias.asname or alias.name] = alias.name
                    elif alias.name == "*":
                        self.star_import = True
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "functools":
                        self.module_aliases.add(alias.asname or alias.name)
        for node in self.tree.body:
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound = [node.name]
                if isinstance(node, ast.ClassDef):
                    if node.name in self.classes:
                        self.ambiguous_classes.add(node.name)
                    self.classes[node.name] = node
            elif isinstance(node, ast.Assign):
                bound = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                bound = [node.target.id]
            for name in bound:
                if name in self.markers:
                    self.shadowed.add(name)
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                for dec in node.decorator_list:
                    self.decorator_ids.add(id(dec))

    # -- marker resolution ------------------------------------------
    def _marker_of(self, node):
        """Canonical marker for a bare/attribute marker expression.

        Returns (marker, state): state is 'ok', 'foreign', or an
        unknown reason string.
        """
        if isinstance(node, ast.Name):
            if node.id in self.shadowed:
                return None, "shadowed_marker"
            if node.id in self.markers:
                return self.markers[node.id], "ok"
            if node.id in _MARKERS:
                if self.star_import:
                    return None, "star_import_marker"
                return None, "unimported_marker"
            return None, "foreign"
        if isinstance(node, ast.Attribute) and node.attr in _MARKERS:
            if isinstance(node.value, ast.Name) \
                    and node.value.id in self.module_aliases:
                return node.attr, "ok"
            return None, "foreign"
        return None, "foreign"

    def _finding(self, qualname, kind):
        self.findings.append({
            "path": self.path,
            "kind": kind,
            "identity": f"{self.path}:{qualname}:{kind}",
        })

    def _unknown(self, qualname, reason):
        self.unknown.append({
            "path": self.path,
            "identity": f"unknown:{self.path}:{qualname}",
            "reason": reason,
        })

    # -- argument validation ----------------------------------------
    def _check_maxsize(self, qualname, node):
        ok, value = _literal(node)
        if not ok:
            self.dynamic_skipped += 1
            return False
        if value is None:
            return True
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            self._finding(qualname, "maxsize_shape")
            return False
        return True

    def _check_typed(self, qualname, node):
        ok, value = _literal(node)
        if not ok:
            self.dynamic_skipped += 1
            return False
        if not isinstance(value, bool):
            self._finding(qualname, "typed_shape")
            return False
        return True

    def _check_lru_call(self, qualname, call):
        """Validate an lru_cache(...) factory call. Returns clean bool."""
        clean = True
        if any(isinstance(a, ast.Starred) for a in call.args) \
                or any(k.arg is None for k in call.keywords):
            self._unknown(qualname, "starred_arguments")
            return False
        if len(call.args) > 2:
            self._finding(qualname, "decorator_shape")
            clean = False
        seen = {}
        for index, name in enumerate(("maxsize", "typed")):
            if index < len(call.args):
                seen[name] = call.args[index]
        for kw in call.keywords:
            if kw.arg not in ("maxsize", "typed"):
                self._finding(qualname, "decorator_shape")
                clean = False
            elif kw.arg in seen:
                self._finding(qualname, "decorator_shape")
                clean = False
            else:
                seen[kw.arg] = kw.value
        if "maxsize" in seen:
            clean = self._check_maxsize(qualname, seen["maxsize"]) and clean
        if "typed" in seen:
            clean = self._check_typed(qualname, seen["typed"]) and clean
        return clean

    # -- slots --------------------------------------------------------
    def _slots_state(self, cls, seen=None):
        """'dict', 'nodict', or 'unknown' for a same-source class."""
        seen = seen or set()
        if id(cls) in seen:
            return "unknown"
        seen.add(id(cls))
        slots_node = None
        for stmt in cls.body:
            targets = []
            value = None
            if isinstance(stmt, ast.Assign):
                targets, value = stmt.targets, stmt.value
            elif isinstance(stmt, ast.AnnAssign):
                targets, value = [stmt.target], stmt.value
            if any(isinstance(t, ast.Name) and t.id == "__slots__"
                   for t in targets):
                slots_node = value
        if slots_node is None:
            return "dict"
        if isinstance(slots_node, ast.Constant) \
                and isinstance(slots_node.value, str):
            names = [slots_node.value]
        elif isinstance(slots_node, (ast.Tuple, ast.List, ast.Set)) and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str)
                for e in slots_node.elts):
            names = [e.value for e in slots_node.elts]
        else:
            return "unknown"
        if "__dict__" in names:
            return "dict"
        if not cls.bases:
            return "nodict"
        states = []
        for base in cls.bases:
            if isinstance(base, ast.Name) and base.id == "object":
                states.append("nodict")
            elif isinstance(base, ast.Name) and base.id in self.classes \
                    and base.id not in self.ambiguous_classes:
                states.append(self._slots_state(self.classes[base.id], seen))
            elif isinstance(base, ast.Name) and base.id in (
                    "dict", "list", "set", "str", "bytes", "tuple",
                    "Exception", "ValueError", "TypeError"):
                states.append("dict")
            else:
                states.append("unknown")
        if "dict" in states:
            return "dict"
        if "unknown" in states:
            return "unknown"
        return "nodict"

    # -- definitions --------------------------------------------------
    def _judge_function(self, fn, qualname, in_class, cls_node):
        cache_decs = []
        for dec in fn.decorator_list:
            expr = dec.func if isinstance(dec, ast.Call) else dec
            marker, state = self._marker_of(expr)
            if state == "foreign":
                continue
            if state != "ok":
                self._unknown(qualname, state)
                continue
            cache_decs.append((marker, dec))
        if not cache_decs:
            return
        self.denominator += 1
        clean = True
        if len(cache_decs) > 1:
            self._finding(qualname, "stacked_cache")
            clean = False
        for marker, dec in cache_decs:
            if marker == "cache":
                if isinstance(dec, ast.Call):
                    self._finding(qualname, "decorator_shape")
                    clean = False
            elif marker == "lru_cache":
                if isinstance(dec, ast.Call):
                    clean = self._check_lru_call(qualname, dec) and clean
            elif marker == "cached_property":
                if isinstance(dec, ast.Call):
                    self._finding(qualname, "decorator_shape")
                    clean = False
                if not in_class:
                    self._finding(qualname, "cached_property_position")
                    clean = False
                else:
                    state = self._slots_state(cls_node)
                    if state == "nodict":
                        self._finding(qualname, "cached_property_slots")
                        clean = False
                    elif state == "unknown":
                        self._unknown(qualname, "unknown_slots_base")
                        clean = False
                args = fn.args
                positional = list(args.posonlyargs) + list(args.args)
                required = len(positional) - len(args.defaults)
                if not (required <= 1 <= len(positional)
                        or args.vararg is not None and required <= 1) \
                        or args.kwonlyargs:
                    self._finding(qualname, "cached_property_arity")
                    clean = False
            if marker in ("cache", "lru_cache", "cached_property") \
                    and isinstance(fn, ast.AsyncFunctionDef):
                self._finding(qualname, "async_cached")
                clean = False
            if marker in ("cache", "lru_cache") and _own_yield(fn):
                self._finding(qualname, "generator_cached")
                clean = False
            if marker in ("cache", "lru_cache"):
                params = list(fn.args.posonlyargs) + list(fn.args.args) \
                    + list(fn.args.kwonlyargs)
                if fn.args.vararg is not None:
                    params.append(fn.args.vararg)
                if fn.args.kwarg is not None:
                    params.append(fn.args.kwarg)
                if any(_annotation_unhashable(p.annotation) for p in params):
                    self._finding(qualname, "unhashable_annotation")
                    clean = False
        if clean:
            self.safe += 1

    def _judge_class(self, cls, qualname):
        for dec in cls.decorator_list:
            expr = dec.func if isinstance(dec, ast.Call) else dec
            marker, state = self._marker_of(expr)
            if state == "foreign":
                continue
            if state != "ok":
                self._unknown(qualname, state)
                continue
            self.denominator += 1
            clean = True
            if marker == "cached_property":
                self._finding(qualname, "cached_property_position")
                clean = False
            elif marker == "cache" and isinstance(dec, ast.Call):
                self._finding(qualname, "decorator_shape")
                clean = False
            elif marker == "lru_cache" and isinstance(dec, ast.Call):
                clean = self._check_lru_call(qualname, dec) and clean
            if clean:
                self.safe += 1
        # cached_property members: alias + setter sites
        cp_names = set()
        for stmt in cls.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in stmt.decorator_list:
                    expr = dec.func if isinstance(dec, ast.Call) else dec
                    marker, state = self._marker_of(expr)
                    if marker == "cached_property" and state == "ok":
                        cp_names.add(stmt.name)
            elif isinstance(stmt, ast.Assign) \
                    and isinstance(stmt.value, ast.Call):
                marker, state = self._marker_of(stmt.value.func)
                if marker == "cached_property" and state == "ok":
                    for target in stmt.targets:
                        if isinstance(target, ast.Name):
                            cp_names.add(target.id)
        for stmt in cls.body:
            if isinstance(stmt, ast.Assign) \
                    and isinstance(stmt.value, ast.Name) \
                    and stmt.value.id in cp_names:
                for target in stmt.targets:
                    if isinstance(target, ast.Name) \
                            and target.id != stmt.value.id:
                        self.denominator += 1
                        self._finding(f"{qualname}.{target.id}",
                                      "cached_property_alias")
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in stmt.decorator_list:
                    if isinstance(dec, ast.Attribute) \
                            and dec.attr in ("setter", "deleter") \
                            and isinstance(dec.value, ast.Name) \
                            and dec.value.id in cp_names:
                        self.denominator += 1
                        self._finding(f"{qualname}.{stmt.name}",
                                      "cached_property_setter")

    # -- manual calls ---------------------------------------------------
    def _judge_manual(self, node, qualname):
        if id(node) in self.decorator_ids:
            return
        # lru_cache(...)(target)
        if isinstance(node.func, ast.Call):
            inner = node.func
            if id(inner) in self.decorator_ids:
                return
            marker, state = self._marker_of(inner.func)
            if marker == "lru_cache" and state == "ok":
                self.denominator += 1
                clean = self._check_lru_call(qualname, inner)
                if len(node.args) != 1 or node.keywords:
                    self._finding(qualname, "decorator_shape")
                    clean = False
                elif _literal(node.args[0])[0]:
                    self._finding(qualname, "non_callable_target")
                    clean = False
                if clean:
                    self.safe += 1
                return
            if state not in ("ok", "foreign"):
                self._unknown(qualname, state)
            return
        marker, state = self._marker_of(node.func)
        if state == "foreign":
            return
        if state != "ok":
            self._unknown(qualname, state)
            return
        self.denominator += 1
        clean = True
        if marker == "lru_cache":
            # factory call; a bare lru_cache(fn) is also legal
            if len(node.args) == 1 and not node.keywords \
                    and not _literal(node.args[0])[0] \
                    and not isinstance(node.args[0], ast.Constant):
                pass  # lru_cache(fn) wraps fn directly
            else:
                clean = self._check_lru_call(qualname, node) and clean
        else:
            if len(node.args) != 1 or node.keywords:
                self._finding(qualname, "decorator_shape")
                clean = False
            elif _literal(node.args[0])[0]:
                self._finding(qualname, "non_callable_target")
                clean = False
        if clean:
            self.safe += 1

    # -- walk -----------------------------------------------------------
    def run(self):
        self._walk_body(self.tree.body, "", in_class=False, cls_node=None,
                        conditional=False)
        return self

    def _walk_body(self, body, prefix, in_class, cls_node, conditional):
        for stmt in body:
            self._walk_stmt(stmt, prefix, in_class, cls_node, conditional)

    def _walk_stmt(self, stmt, prefix, in_class, cls_node, conditional):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = f"{prefix}{stmt.name}"
            has_marker = any(
                self._marker_of(
                    d.func if isinstance(d, ast.Call) else d)[1] != "foreign"
                for d in stmt.decorator_list)
            if conditional and has_marker:
                self._unknown(qualname, "conditional_definition")
            else:
                self._judge_function(stmt, qualname, in_class, cls_node)
            self._walk_body(stmt.body, f"{qualname}.", False, None,
                            conditional)
            for dec in stmt.decorator_list:
                self._walk_exprs(dec, qualname)
            return
        if isinstance(stmt, ast.ClassDef):
            qualname = f"{prefix}{stmt.name}"
            has_marker = any(
                self._marker_of(
                    d.func if isinstance(d, ast.Call) else d)[1] != "foreign"
                for d in stmt.decorator_list)
            if conditional and has_marker:
                self._unknown(qualname, "conditional_definition")
            else:
                self._judge_class(stmt, qualname)
            self._walk_body(stmt.body, f"{qualname}.", True, stmt,
                            conditional)
            return
        if isinstance(stmt, (ast.If, ast.Try, ast.TryStar)):
            bodies = [stmt.body, stmt.orelse]
            if isinstance(stmt, (ast.Try, ast.TryStar)):
                bodies += [h.body for h in stmt.handlers] + [stmt.finalbody]
            for body in bodies:
                self._walk_body(body, prefix, in_class, cls_node, True)
            return
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.stmt):
                self._walk_stmt(child, prefix, in_class, cls_node,
                                conditional)
            elif isinstance(child, ast.expr):
                self._walk_exprs(child, prefix.rstrip(".") or "<module>")

    def _walk_exprs(self, node, qualname):
        factory_ids = {id(c.func) for c in ast.walk(node)
                       if isinstance(c, ast.Call)
                       and isinstance(c.func, ast.Call)}
        for child in ast.walk(node):
            if isinstance(child, ast.Call) and id(child) not in factory_ids:
                self._judge_manual(child, qualname or "<module>")


def scan_sources(sources, include_tests=False, exclusions=()):
    """Scan a path->text mapping for cache-contract violations."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input",
                "detail": "sources must be a path->text dict",
                "findings": [], "unknown": [], "denominator": 0, "safe": 0,
                "dynamic_skipped": 0, "counts": {}, "excluded": 0,
                "unused_exclusions": [], "exempt_sources": 0,
                "sources_scanned": 0}
    try:
        exclusion_list = list(exclusions)
    except TypeError:
        exclusion_list = None
    if exclusion_list is None or any(
            not isinstance(e, str) for e in exclusion_list):
        return {"verdict": "bad_input",
                "detail": "exclusions must be identity strings",
                "findings": [], "unknown": [], "denominator": 0, "safe": 0,
                "dynamic_skipped": 0, "counts": {}, "excluded": 0,
                "unused_exclusions": [], "exempt_sources": 0,
                "sources_scanned": 0}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "denominator": 0, "safe": 0, "dynamic_skipped": 0,
                "counts": {}, "excluded": 0,
                "unused_exclusions": sorted(exclusion_list),
                "exempt_sources": 0, "sources_scanned": 0}

    findings, unknown = [], []
    denominator = safe = dynamic = exempt = scanned = 0
    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempt += 1
            continue
        scanned += 1
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            unknown.append({"path": path,
                            "identity": f"unknown:{path}:<parse>",
                            "reason": "parse_error"})
            continue
        result = _FileScan(path, tree).run()
        findings.extend(result.findings)
        unknown.extend(result.unknown)
        denominator += result.denominator
        safe += result.safe
        dynamic += result.dynamic_skipped

    seen_counts = Counter()
    for finding in findings:
        seen_counts[finding["identity"]] += 1
        if seen_counts[finding["identity"]] > 1:
            finding["identity"] = \
                f"{finding['identity']}#{seen_counts[finding['identity']]}"

    exclusion_set = set(exclusion_list)
    kept = [f for f in findings if f["identity"] not in exclusion_set]
    excluded = len(findings) - len(kept)
    used = {f["identity"] for f in findings} & exclusion_set
    unused = sorted(exclusion_set - used)

    if kept:
        verdict = "findings"
    elif unknown:
        verdict = "unknown"
    elif denominator == 0:
        verdict = "no_sites"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "findings": kept,
        "unknown": unknown,
        "denominator": denominator,
        "safe": safe,
        "dynamic_skipped": dynamic,
        "counts": dict(Counter(f["kind"] for f in kept)),
        "excluded": excluded,
        "unused_exclusions": unused,
        "exempt_sources": exempt,
        "sources_scanned": scanned,
    }


def identities(scan):
    """Sorted finding identities from a scan result."""
    if not isinstance(scan, dict) or not isinstance(scan.get("findings"), list):
        return []
    return sorted(f["identity"] for f in scan["findings"]
                  if isinstance(f, dict)
                  and isinstance(f.get("identity"), str))


def check_ratchet(baseline, scan):
    """Tighten-only ratchet: new identities regress; unknown cannot pass."""
    if not isinstance(baseline, (list, tuple, set)) or any(
            not isinstance(b, str) for b in baseline) \
            or not isinstance(scan, dict) or "verdict" not in scan:
        return {"verdict": "bad_input", "new": [], "resolved": []}
    if scan["verdict"] in ("bad_input", "no_sources", "unknown") \
            or scan.get("unknown"):
        return {"verdict": "unknown", "new": [], "resolved": []}
    current = set(identities(scan))
    base = set(baseline)
    new = sorted(current - base)
    return {
        "verdict": "regression" if new else "ok",
        "new": new,
        "resolved": sorted(base - current),
    }
