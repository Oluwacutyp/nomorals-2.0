"""Unpack-arity ratchet: literal unpacks that cannot succeed.

Pure stdlib over path->text, parse only. Finds unpack sites whose
right-hand side has a provable length (or provable bounds) that the
target cannot accept, so the statement raises ``ValueError`` (or
``TypeError``) every time it runs:

- ``unpack_too_many_values``   ``a, b = (1, 2, 3)`` -- also nested
  targets, ``for a, b in [(1, 2, 3)]``, comprehension targets,
  string/bytes/dict-key/set literals, ``range``/``enumerate``/``zip``
  of literals, tuple/list/str concatenation and repetition, and
  ``"x,y,z".split(",")``.
- ``unpack_too_few_values``    ``a, b = (1,)``, and starred targets
  whose minimum is not met: ``a, *b, c = (1,)``.
- ``unpack_non_iterable_literal``  ``a, b = 1`` / ``for a, b in [1]``.

A site is only counted when the length is provable from the spelling:
literal displays, literal strings, ``range`` with literal bounds,
builtin conversions of those, dict ``keys``/``values``/``items`` on a
literal dict, and bounds reasoning for starred displays
(``a, b = (*x, 1, 2, 3)`` is provably too many; ``a, b = (*x, 1)``
is unknown, never guessed). Plain ``a, b = f()`` / ``a, b = pair``
is not a site at all -- the denominator is provable-length unpacks,
named as such, so a clean verdict never claims more than that.

Counted safe: exact-length matches (including swaps ``a, b = b, a``),
starred targets whose minimum is provably met, nested targets that
match their element, ``for`` over an empty literal (the unpack never
runs), and homogeneous element shapes (``for i, v in enumerate(xs)``).

Unknown counted, never guessed: ambiguous bounds, dict/set literals
with non-literal or ``**``-unpacked keys (duplicates may shrink the
length), a builtin name (``range``/``list``/``zip``/...) bound
anywhere in the file, conditional expressions whose branches have
different provable lengths, and parse errors. Unknowns block a clean
verdict. No provable sites at all is ``no_sites``, never clean.
Identity is stable across line moves. Ratchet is tighten-only; a
falling total with a new site is a regression; an unknown scan
cannot pass. ``match`` sequence patterns and type-mismatched
concatenation (``(1,) + [2]``) are named residuals, not guessed at.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "unpack_too_many_values",
    "unpack_too_few_values",
    "unpack_non_iterable_literal",
)

_BUILTINS = {"range", "enumerate", "zip", "reversed", "sorted",
             "list", "tuple", "set", "frozenset", "dict"}
_CAP = 100000


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


class _Desc:
    """Provable length bounds for an expression.

    exact: int or None. lo/hi: inclusive bounds (hi None = unbounded).
    elements: per-element descriptors (entries may be None) when the
    alignment is known, else None. elem: homogeneous element
    descriptor for iteration, else None. non_iterable / unknown flags.
    """

    __slots__ = ("exact", "lo", "hi", "elements", "elem",
                 "non_iterable", "unknown", "tag")

    def __init__(self, exact=None, lo=0, hi=None, elements=None,
                 elem=None, non_iterable=False, unknown=False,
                 tag=None):
        self.exact = exact
        self.lo = exact if exact is not None else lo
        self.hi = exact if exact is not None else hi
        self.elements = elements
        self.elem = elem
        self.non_iterable = non_iterable
        self.unknown = unknown
        self.tag = tag


def _scalar():
    return _Desc(non_iterable=True, tag="scalar")


def _unknown():
    return _Desc(unknown=True)


def _int_literal(node):
    if isinstance(node, ast.Constant) \
            and isinstance(node.value, int) \
            and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) \
            and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _int_literal(node.operand)
        if value is not None:
            return -value if isinstance(node.op, ast.USub) else value
    return None


def _literal_key(node):
    """Hashable literal value, or None sentinel via (False, None)."""
    if isinstance(node, ast.Constant) and isinstance(
            node.value, (str, bytes, int, float, bool, type(None))):
        return True, node.value
    if isinstance(node, ast.Tuple):
        parts = []
        for elt in node.elts:
            ok, value = _literal_key(elt)
            if not ok:
                return False, None
            parts.append(value)
        return True, tuple(parts)
    value = _int_literal(node)
    if value is not None:
        return True, value
    return False, None


def _range_len(args):
    if len(args) == 1:
        start, stop, step = 0, args[0], 1
    elif len(args) == 2:
        start, stop, step = args[0], args[1], 1
    else:
        start, stop, step = args
    if step == 0:
        return None
    if step > 0:
        span = stop - start
    else:
        span = start - stop
        step = -step
    if span <= 0:
        return 0
    return (span + step - 1) // step


class _Describer:
    def __init__(self, bound):
        self.bound = bound

    def describe(self, node):
        """_Desc, or None when the length is not provable at all."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return _Desc(exact=len(node.value),
                             elem=_Desc(exact=1, tag="str"),
                             tag="str")
            if isinstance(node.value, bytes):
                return _Desc(exact=len(node.value), elem=_scalar(),
                             tag="bytes")
            return _scalar()
        if isinstance(node, (ast.Tuple, ast.List)):
            return self._display(node)
        if isinstance(node, ast.Set):
            return self._set(node)
        if isinstance(node, ast.Dict):
            return self._dict(node)
        if isinstance(node, ast.BinOp):
            return self._binop(node)
        if isinstance(node, ast.Call):
            return self._call(node)
        if isinstance(node, ast.IfExp):
            body = self.describe(node.body)
            orelse = self.describe(node.orelse)
            if body is None or orelse is None:
                return None
            if body.unknown or orelse.unknown:
                return _unknown()
            if body.exact is not None and body.exact == orelse.exact:
                return _Desc(exact=body.exact)
            return _unknown()
        return None

    def _display(self, node):
        tag = "tuple" if isinstance(node, ast.Tuple) else "list"
        elements = []
        lo = 0
        hi = 0
        exact = True
        for elt in node.elts:
            if isinstance(elt, ast.Starred):
                sub = self.describe(elt.value)
                if sub is None or sub.unknown \
                        or sub.non_iterable:
                    exact = False
                    hi = None
                    elements = None
                    continue
                lo += sub.lo
                if sub.hi is None:
                    hi = None
                elif hi is not None:
                    hi += sub.hi
                if sub.exact is None:
                    exact = False
                    elements = None
                elif elements is not None:
                    if sub.elements is not None:
                        elements.extend(sub.elements)
                    else:
                        elements.extend([None] * sub.exact)
                continue
            lo += 1
            if hi is not None:
                hi += 1
            if elements is not None:
                elements.append(self.describe(elt))
        if exact:
            return _Desc(exact=lo, elements=elements, tag=tag)
        return _Desc(lo=lo, hi=hi, tag=tag)

    def _set(self, node):
        values = []
        for elt in node.elts:
            if isinstance(elt, ast.Starred):
                return _unknown()
            ok, value = _literal_key(elt)
            if not ok:
                return _unknown()
            values.append(value)
        unique = set(values)
        elem = _scalar() if all(
            not isinstance(v, tuple) for v in unique) else None
        return _Desc(exact=len(unique), elem=elem, tag="set")

    def _dict(self, node):
        keys = []
        seen = set()
        for key in node.keys:
            if key is None:
                return _unknown()
            ok, value = _literal_key(key)
            if not ok:
                return _unknown()
            if value not in seen:
                seen.add(value)
                keys.append(key)
        return _Desc(exact=len(keys),
                     elements=[self.describe(k) for k in keys],
                     tag="dict")

    def _binop(self, node):
        if isinstance(node.op, ast.Add):
            left = self.describe(node.left)
            right = self.describe(node.right)
            if left is None or right is None:
                return None
            if left.unknown or right.unknown:
                return _unknown()
            if left.non_iterable or right.non_iterable \
                    or left.tag != right.tag \
                    or left.tag not in ("tuple", "list", "str",
                                        "bytes"):
                return _unknown()
            elements = None
            if left.elements is not None \
                    and right.elements is not None:
                elements = left.elements + right.elements
            exact = None
            if left.exact is not None and right.exact is not None:
                exact = left.exact + right.exact
            hi = None
            if left.hi is not None and right.hi is not None:
                hi = left.hi + right.hi
            return _Desc(exact=exact, lo=left.lo + right.lo, hi=hi,
                         elements=elements, elem=left.elem,
                         tag=left.tag)
        if isinstance(node.op, ast.Mult):
            for seq_node, num_node in ((node.left, node.right),
                                       (node.right, node.left)):
                count = _int_literal(num_node)
                if count is None:
                    continue
                seq = self.describe(seq_node)
                if seq is None:
                    return None
                if seq.unknown or seq.non_iterable \
                        or seq.tag not in ("tuple", "list", "str",
                                           "bytes"):
                    return _unknown()
                count = max(count, 0)
                exact = None
                if seq.exact is not None:
                    exact = seq.exact * count
                elements = None
                if seq.elements is not None \
                        and len(seq.elements) * count <= _CAP:
                    elements = seq.elements * count
                hi = seq.hi * count if seq.hi is not None else None
                return _Desc(exact=exact, lo=seq.lo * count, hi=hi,
                             elements=elements, elem=seq.elem,
                             tag=seq.tag)
            return None
        return None

    def _call(self, node):
        func = node.func
        if isinstance(func, ast.Attribute):
            return self._method_call(node, func)
        if not isinstance(func, ast.Name) or func.id not in _BUILTINS:
            return None
        name = func.id
        if name in self.bound:
            return _unknown()
        if node.keywords and name != "dict":
            return _unknown()
        if name == "range":
            args = [_int_literal(a) for a in node.args]
            if not 1 <= len(args) <= 3 or any(
                    a is None for a in args):
                return _unknown() if node.args else None
            length = _range_len(args)
            if length is None:
                return _unknown()
            return _Desc(exact=length, elem=_scalar(), tag="range")
        if name == "dict":
            if node.args:
                return None
            if any(k.arg is None for k in node.keywords):
                return _unknown()
            return _Desc(exact=len(node.keywords),
                         elements=[_Desc(exact=len(k.arg), tag="str")
                                   for k in node.keywords],
                         tag="dict")
        if name == "zip":
            return self._zip(node)
        if name == "enumerate":
            if not 1 <= len(node.args) <= 2:
                return _unknown()
            inner = self.describe(node.args[0])
            pair = _Desc(exact=2,
                         elements=[_scalar(),
                                   inner.elem if inner else None],
                         tag="tuple")
            if inner is None:
                return _Desc(lo=0, hi=None, elem=pair, tag="seq")
            if inner.unknown or inner.non_iterable:
                return _unknown()
            return _Desc(exact=inner.exact, lo=inner.lo, hi=inner.hi,
                         elem=pair, tag="seq")
        # reversed / sorted / list / tuple / set / frozenset
        if len(node.args) != 1:
            return _unknown()
        inner = self.describe(node.args[0])
        if inner is None:
            return None
        if inner.unknown or inner.non_iterable:
            return _unknown()
        if name in ("set", "frozenset"):
            arg = node.args[0]
            if isinstance(arg, (ast.Tuple, ast.List, ast.Set)):
                values = []
                for elt in arg.elts:
                    if isinstance(elt, ast.Starred):
                        values = None
                        break
                    ok, value = _literal_key(elt)
                    if not ok:
                        values = None
                        break
                    values.append(value)
                if values is not None:
                    return _Desc(exact=len(set(values)),
                                 elem=_scalar(), tag="set")
            lo = 1 if inner.lo > 0 else 0
            return _Desc(lo=lo, hi=inner.hi, elem=inner.elem,
                         tag="set")
        elements = inner.elements
        if name == "reversed" and elements is not None:
            elements = list(reversed(elements))
        tag = {"list": "list", "tuple": "tuple"}.get(name, "seq")
        return _Desc(exact=inner.exact, lo=inner.lo, hi=inner.hi,
                     elements=elements, elem=inner.elem, tag=tag)

    def _zip(self, node):
        if not node.args:
            return _Desc(exact=0, tag="seq")
        inners = [self.describe(a) for a in node.args]
        pair = _Desc(exact=len(node.args),
                     elements=[i.elem if i else None for i in inners],
                     tag="tuple")
        if any(i is not None and (i.unknown or i.non_iterable)
               for i in inners):
            return _unknown()
        exacts = [i.exact for i in inners if i is not None]
        his = [i.hi for i in inners if i is not None
               and i.hi is not None]
        if len(exacts) == len(inners) \
                and all(e is not None for e in exacts):
            return _Desc(exact=min(exacts), elem=pair, tag="seq")
        if exacts and min(e for e in exacts if e is not None) == 0:
            return _Desc(exact=0, elem=pair, tag="seq")
        hi = min(his) if his else None
        lo = 0
        if all(i is not None for i in inners):
            lo = min(i.lo for i in inners)
        return _Desc(lo=lo, hi=hi, elem=pair, tag="seq")

    def _method_call(self, node, func):
        if func.attr in ("keys", "values", "items") \
                and isinstance(func.value, ast.Dict) \
                and not node.args and not node.keywords:
            base = self._dict(func.value)
            if base.unknown:
                return _unknown()
            if func.attr == "keys":
                return _Desc(exact=base.exact,
                             elements=base.elements, tag="seq")
            if func.attr == "values":
                values = [self.describe(v) for v in func.value.values]
                # Duplicate keys keep the last value; alignment of
                # values to unique keys is only exact without dupes.
                if len(values) != base.exact:
                    values = [None] * base.exact
                return _Desc(exact=base.exact, elements=values,
                             tag="seq")
            return _Desc(exact=base.exact,
                         elem=_Desc(exact=2, tag="tuple"), tag="seq")
        if func.attr == "split" \
                and isinstance(func.value, ast.Constant) \
                and isinstance(func.value.value, str):
            text = func.value.value
            if not node.args and not node.keywords:
                parts = text.split()
            elif len(node.args) == 1 and isinstance(
                    node.args[0], ast.Constant) and isinstance(
                    node.args[0].value, str) and node.args[0].value:
                parts = text.split(node.args[0].value)
            else:
                return _unknown()
            return _Desc(exact=len(parts),
                         elements=[_Desc(exact=len(p), tag="str")
                                   for p in parts],
                         tag="list")
        return None


def _bound_names(tree):
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.Name) \
                and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
    return bound


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "starred": 0, "nested": 0}
        self._seen = {}
        self.describer = _Describer(_bound_names(tree))
        self._walk(tree, "<module>")

    def _add(self, kind, target, value, qual, nested_path):
        expr = ast.dump(target, include_attributes=False) + "|" \
            + ast.dump(value, include_attributes=False) + "|" \
            + nested_path
        identity = f"{self.path}:{qual}:{kind}:{_digest(expr)}"
        n = self._seen.get(identity, 0)
        self._seen[identity] = n + 1
        if n:
            identity = f"{identity}#{n + 1}"
        self.findings.append({"identity": identity, "kind": kind,
                              "path": self.path, "qualname": qual,
                              "line": getattr(target, "lineno", 0)})

    def _walk(self, node, qual):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            qual = node.name if qual == "<module>" \
                else f"{qual}.{node.name}"
        elif isinstance(node, ast.Lambda):
            qual = f"{qual}.<lambda>"
        if isinstance(node, ast.Assign):
            for target in node.targets:
                self._assign_site(target, node.value, qual)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            self._assign_site(node.target, node.value, qual)
        elif isinstance(node, (ast.For, ast.AsyncFor,
                               ast.comprehension)):
            self._for_site(node.target, node.iter, qual)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual)

    def _assign_site(self, target, value, qual):
        if not isinstance(target, (ast.Tuple, ast.List)):
            return
        desc = self.describer.describe(value)
        if desc is None:
            return
        self.counts["sites"] += 1
        self._check(target, desc, target, value, qual, "")

    def _for_site(self, target, iterable, qual):
        if not isinstance(target, (ast.Tuple, ast.List)):
            return
        desc = self.describer.describe(iterable)
        if desc is None:
            return
        if desc.unknown or desc.non_iterable:
            self.counts["sites"] += 1
            self._check(target, desc, target, iterable, qual, "")
            return
        if desc.exact == 0:
            self.counts["sites"] += 1
            self.counts["safe"] += 1
            return
        if desc.elements is not None:
            for index, element in enumerate(desc.elements):
                if element is None:
                    continue
                self.counts["sites"] += 1
                self._check(target, element, target, iterable, qual,
                            f"[{index}]")
            return
        if desc.elem is not None:
            self.counts["sites"] += 1
            self._check(target, desc.elem, target, iterable, qual,
                        "[*]")
            return
        self.counts["sites"] += 1
        self.counts["unknown"] += 1

    def _check(self, target, desc, root_target, value, qual, path,
               root=True):
        """Returns True when safe; records findings/unknown."""
        if desc.unknown:
            self.counts["unknown"] += 1
            return False
        if desc.non_iterable:
            self._add("unpack_non_iterable_literal", root_target,
                      value, qual, path)
            return False
        elts = target.elts
        starred = [i for i, e in enumerate(elts)
                   if isinstance(e, ast.Starred)]
        if starred:
            self.counts["starred"] += 1
            need = len(elts) - 1
            if desc.hi is not None and desc.hi < need:
                self._add("unpack_too_few_values", root_target,
                          value, qual, path)
                return False
            if desc.lo < need:
                self.counts["unknown"] += 1
                return False
        else:
            need = len(elts)
            if desc.exact is not None:
                if desc.exact > need:
                    self._add("unpack_too_many_values", root_target,
                              value, qual, path)
                    return False
                if desc.exact < need:
                    self._add("unpack_too_few_values", root_target,
                              value, qual, path)
                    return False
            elif desc.lo > need:
                self._add("unpack_too_many_values", root_target,
                          value, qual, path)
                return False
            elif desc.hi is not None and desc.hi < need:
                self._add("unpack_too_few_values", root_target,
                          value, qual, path)
                return False
            else:
                self.counts["unknown"] += 1
                return False
        # Arity holds; recurse into nested targets when aligned.
        safe = True
        pairs = self._aligned(elts, desc, starred)
        for index, (elt, element) in enumerate(pairs):
            if elt is None or element is None:
                continue
            if isinstance(elt, (ast.Tuple, ast.List)):
                self.counts["nested"] += 1
                if not self._check(elt, element, root_target, value,
                                   qual, f"{path}.{index}",
                                   root=False):
                    safe = False
        if safe and root:
            self.counts["safe"] += 1
        return safe

    @staticmethod
    def _aligned(elts, desc, starred):
        if desc.elements is None or desc.exact is None:
            return []
        if not starred:
            return list(zip(elts, desc.elements, strict=False))
        at = starred[0]
        pre = list(zip(elts[:at], desc.elements[:at], strict=False))
        post_elts = elts[at + 1:]
        post = list(zip(post_elts,
                        desc.elements[len(desc.elements)
                                      - len(post_elts):],
                        strict=False)) \
            if post_elts else []
        return pre + [(None, None)] + post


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
    counts = {"sites": 0, "safe": 0, "unknown": 0, "starred": 0,
              "nested": 0, "exempt_tests": 0, "excluded": 0,
              "files": 0}
    used = set()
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
        scanner = _Scanner(path, tree)
        for key, value in scanner.counts.items():
            counts[key] += value
        for finding in scanner.findings:
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used.add(finding["identity"])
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
    return {"status": status, "findings": findings, "by_kind": by_kind,
            "counts": counts, "unused_exclusions": sorted(excluded - used)}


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
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
