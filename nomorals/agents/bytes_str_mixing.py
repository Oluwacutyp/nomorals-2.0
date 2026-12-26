"""Bytes/str mixing ratchet: provable text/binary confusion.

Pure stdlib over path->text, parse only. Finds interaction sites
where both sides are provably ``str`` or provably ``bytes`` (literal,
f-string, ``encode``/``decode``/``str``/``bytes``/``chr``/``repr``
result, type-preserving method, slice, or a name bound in-file to
one provable type and never rebound) and the pairing cannot work,
or silently never matches:

- ``bytes_str_concat``          ``b"x" + "y"`` (also ``+=`` on a
  provably-typed name).
- ``bytes_str_equality``        ``"x" == b"x"`` -- always False.
- ``bytes_str_ordering``        ``"x" < b"y"`` -- always TypeError.
- ``bytes_str_membership``      ``"x" in b"xy"`` / ``b"x" in "xy"``.
- ``bytes_str_join``            ``"".join([b"x"])``,
  ``b"".join(["x"])``, ``"".join(b"xy")``, ``b"".join(b"xy")``
  (iterates ints).
- ``bytes_str_method``          ``b"x".encode()`` / ``"x".decode()``
  and other str-only / bytes-only methods on the wrong receiver.
- ``bytes_str_method_argument`` ``"x".replace(b"a", b"b")`` and the
  other argument-typed methods (split/startswith/find/strip/...).
- ``bytes_str_percent_format``  ``b"%s" % "x"``.

Counted safe: matching concat/equality/ordering/membership/join,
``1 in b"xy"``, ``encode`` on str, ``decode``/``hex`` on bytes,
matching method arguments (incl. ``startswith`` tuples, ``None``
for split/strip), ``"%s" % b"x"`` (renders the repr), ``"".join``
over a str.

The denominator is provable interactions, named as such: a plain
unprovable side (``name == "x"``, ``"x".replace(y, z)``,
``"".join(xs)``) is not a site, so clean never claims more than
that. Unknown counted, never guessed: a name bound to both str and
bytes in-file, a conditional/boolean expression whose branches are
str vs bytes, a shadowed ``str``/``bytes``/``chr``/``repr``/
``format`` conversion in an interaction, a partially provable
join/startswith display, and parse errors. Unknowns block a clean
verdict. No provable sites at all is ``no_sites``, never clean.
Identity is stable across line moves. Ratchet is tighten-only; a
falling total with a new site is a regression; an unknown scan
cannot pass. Residuals named: non-text operands (``"x" + 1``),
``bytearray``/memoryview receivers, dict percent-format keys, and
annotation-only typing (``def f(x: str)`` proves nothing).
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "bytes_str_concat",
    "bytes_str_equality",
    "bytes_str_ordering",
    "bytes_str_membership",
    "bytes_str_join",
    "bytes_str_method",
    "bytes_str_method_argument",
    "bytes_str_percent_format",
)

_BUILTIN_STR = {"str", "chr", "repr", "format"}
_BUILTIN_BYTES = {"bytes"}
_STR_ONLY = {"encode", "format", "format_map", "casefold",
             "isdecimal", "isnumeric", "isidentifier", "isprintable"}
_BYTES_ONLY = {"decode", "hex"}
# Methods whose result keeps the receiver's text/binary type.
_PRESERVE = {"upper", "lower", "title", "capitalize", "swapcase",
             "strip", "lstrip", "rstrip", "removeprefix",
             "removesuffix", "replace", "center", "ljust", "rjust",
             "zfill", "expandtabs", "join"}
# method -> indexes of arguments that must match the receiver type.
_ARG_TYPED = {
    "replace": (0, 1), "split": (0,), "rsplit": (0,),
    "partition": (0,), "rpartition": (0,),
    "find": (0,), "rfind": (0,), "index": (0,), "rindex": (0,),
    "count": (0,), "removeprefix": (0,), "removesuffix": (0,),
    "strip": (0,), "lstrip": (0,), "rstrip": (0,),
    "center": (1,), "ljust": (1,), "rjust": (1,),
}
_NONE_OK = {"split", "rsplit", "strip", "lstrip", "rstrip"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _bound_names(tree):
    """(provable name->type, conflicted names, all bound names).

    A name is provable only when every binding in the file is a
    simple assignment of a provable str/bytes expression (chained
    through other provable names). Any other binding -- parameter,
    import, loop/with/except/comprehension target, augmented or
    annotated assignment, unprovable value -- poisons it. Binding
    both types makes it conflicted (unknown, never guessed).
    """
    assigns = []          # (name, value node)
    poisoned = set()
    bound = set()

    def targets(node):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, (ast.Tuple, ast.List)):
            for elt in node.elts:
                yield from targets(elt)
        elif isinstance(node, ast.Starred):
            yield from targets(node.value)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            assigns.append((node.targets[0].id, node.value))
            bound.add(node.targets[0].id)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name in targets(target):
                    poisoned.add(name)
                    bound.add(name)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
            for name in targets(node.target):
                poisoned.add(name)
                bound.add(name)
        elif isinstance(node, (ast.For, ast.AsyncFor,
                               ast.comprehension)):
            for name in targets(node.target):
                poisoned.add(name)
                bound.add(name)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    for name in targets(item.optional_vars):
                        poisoned.add(name)
                        bound.add(name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            poisoned.add(node.name)
            bound.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = (alias.asname or alias.name).split(".")[0]
                poisoned.add(name)
                bound.add(name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            poisoned.add(node.name)
            bound.add(node.name)
            if not isinstance(node, ast.ClassDef):
                args = node.args
                params = list(args.posonlyargs) + list(args.args) \
                    + list(args.kwonlyargs)
                if args.vararg:
                    params.append(args.vararg)
                if args.kwarg:
                    params.append(args.kwarg)
                for param in params:
                    poisoned.add(param.arg)
                    bound.add(param.arg)
        elif isinstance(node, ast.Lambda):
            args = node.args
            params = list(args.posonlyargs) + list(args.args) \
                + list(args.kwonlyargs)
            if args.vararg:
                params.append(args.vararg)
            if args.kwarg:
                params.append(args.kwarg)
            for param in params:
                poisoned.add(param.arg)
                bound.add(param.arg)

    provable = {}
    conflicted = set()
    # Iterate so ``a = "x"; b = a`` resolves; bounded by assigns.
    for _ in range(len(assigns) + 1):
        changed = False
        for name, value in assigns:
            if name in poisoned or name in conflicted:
                continue
            kind, _suspicious = _type_of(value, provable, conflicted,
                                         bound)
            if kind is None:
                continue
            if name in provable and provable[name] != kind:
                del provable[name]
                conflicted.add(name)
                changed = True
            elif name not in provable:
                provable[name] = kind
                changed = True
        if not changed:
            break
    # Any simple assignment whose value never proved poisons the
    # name (it may hold anything at that point).
    for name, value in assigns:
        if name in provable:
            kind, _s = _type_of(value, provable, conflicted, bound)
            if kind != provable[name]:
                del provable[name]
                if kind is not None:
                    conflicted.add(name)
    return provable, conflicted, bound


def _type_of(node, provable, conflicted, bound):
    """(``str``/``bytes``/None, suspicious-unknown flag)."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return "str", False
        if isinstance(node.value, bytes):
            return "bytes", False
        return None, False
    if isinstance(node, ast.JoinedStr):
        return "str", False
    if isinstance(node, ast.Name):
        if node.id in provable:
            return provable[node.id], False
        if node.id in conflicted:
            return None, True
        return None, False
    if isinstance(node, (ast.IfExp, ast.BoolOp)):
        branches = [node.body, node.orelse] \
            if isinstance(node, ast.IfExp) else node.values
        kinds = {_type_of(b, provable, conflicted, bound)[0]
                 for b in branches}
        kinds.discard(None)
        if len(kinds) == 1 and len(branches) == len(
                [b for b in branches
                 if _type_of(b, provable, conflicted, bound)[0]]):
            return kinds.pop(), False
        if kinds == {"str", "bytes"}:
            return None, True
        return None, False
    if isinstance(node, ast.BinOp):
        left, _ls = _type_of(node.left, provable, conflicted, bound)
        right, _rs = _type_of(node.right, provable, conflicted, bound)
        if isinstance(node.op, ast.Add):
            if left is not None and left == right:
                return left, False
            return None, False
        if isinstance(node.op, ast.Mod):
            return left, False
        if isinstance(node.op, ast.Mult):
            if left is not None and right is None:
                return left, False
            if right is not None and left is None:
                return right, False
            return None, False
        return None, False
    if isinstance(node, ast.Subscript):
        base, _bs = _type_of(node.value, provable, conflicted, bound)
        if base is not None and isinstance(node.slice, ast.Slice):
            return base, False
        if base == "str":
            return "str", False
        return None, False
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in _BUILTIN_STR or func.id in _BUILTIN_BYTES:
                if func.id in bound:
                    return None, True
                return ("str" if func.id in _BUILTIN_STR
                        else "bytes"), False
            return None, False
        if isinstance(func, ast.Attribute):
            recv, _rs = _type_of(func.value, provable, conflicted,
                                 bound)
            if recv is None:
                return None, False
            if func.attr == "encode" and recv == "str":
                return "bytes", False
            if func.attr == "decode" and recv == "bytes":
                return "str", False
            if func.attr == "hex" and recv == "bytes":
                return "str", False
            if func.attr in _PRESERVE:
                return recv, False
            if func.attr in ("format", "format_map", "casefold") \
                    and recv == "str":
                return "str", False
            return None, False
    return None, False


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.provable, self.conflicted, self.bound = \
            _bound_names(tree)
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self._seen = {}

    def _t(self, node):
        return _type_of(node, self.provable, self.conflicted,
                        self.bound)

    def _add(self, kind, node, qual):
        expr = ast.dump(node)
        identity = f"{self.path}:{qual}:{kind}:{_digest(expr)}"
        n = self._seen.get(identity, 0)
        self._seen[identity] = n + 1
        if n:
            identity = f"{identity}#{n + 1}"
        self.findings.append({"identity": identity, "kind": kind,
                              "path": self.path, "qual": qual,
                              "line": getattr(node, "lineno", None)})

    def _pair(self, kind, node, qual, left, right):
        """Two-sided interaction. Returns True when it was a site."""
        lt, ls = self._t(left)
        rt, rs = self._t(right)
        if lt is not None and rt is not None:
            self.counts["sites"] += 1
            if lt != rt:
                self._add(kind, node, qual)
            else:
                self.counts["safe"] += 1
            return True
        if (lt is not None and rs) or (rt is not None and ls) \
                or (ls and rs):
            self.counts["sites"] += 1
            self.counts["unknown"] += 1
            return True
        return False

    def run(self):
        self._visit(self.tree, "<module>")
        return self

    def _visit(self, node, qual):
        for child in ast.iter_child_nodes(node):
            child_qual = qual
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                child_qual = child.name if qual == "<module>" \
                    else f"{qual}.{child.name}"
            self._check(child, child_qual)
            self._visit(child, child_qual)

    def _check(self, node, qual):
        if isinstance(node, ast.BinOp) \
                and isinstance(node.op, ast.Add):
            self._pair("bytes_str_concat", node, qual,
                       node.left, node.right)
        elif isinstance(node, ast.BinOp) \
                and isinstance(node.op, ast.Mod):
            self._percent(node, qual)
        elif isinstance(node, ast.AugAssign) \
                and isinstance(node.op, ast.Add) \
                and isinstance(node.target, ast.Name):
            self._pair("bytes_str_concat", node, qual,
                       node.target, node.value)
        elif isinstance(node, ast.Compare):
            operands = [node.left] + list(node.comparators)
            for op, left, right in zip(node.ops, operands,
                                       operands[1:]):
                if isinstance(op, (ast.Eq, ast.NotEq)):
                    self._pair("bytes_str_equality", node, qual,
                               left, right)
                elif isinstance(op, (ast.Lt, ast.LtE, ast.Gt,
                                     ast.GtE)):
                    self._pair("bytes_str_ordering", node, qual,
                               left, right)
                elif isinstance(op, (ast.In, ast.NotIn)):
                    self._membership(node, qual, left, right)
        elif isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Attribute):
            self._method(node, qual)

    def _membership(self, node, qual, left, right):
        # ``1 in b"xy"`` is legal; an int literal / bytes index is
        # the one non-text left side that is provably safe.
        rt, _rs = self._t(right)
        if rt == "bytes" and self._is_int_like(left):
            self.counts["sites"] += 1
            self.counts["safe"] += 1
            return
        self._pair("bytes_str_membership", node, qual, left, right)

    def _is_int_like(self, node):
        if isinstance(node, ast.Constant) \
                and isinstance(node.value, int) \
                and not isinstance(node.value, bool):
            return True
        if isinstance(node, ast.Subscript) \
                and not isinstance(node.slice, ast.Slice):
            base, _bs = self._t(node.value)
            return base == "bytes"
        return False

    def _percent(self, node, qual):
        lt, ls = self._t(node.left)
        if lt is None:
            if ls:
                rt, _rs = self._t(node.right)
                if rt is not None:
                    self.counts["sites"] += 1
                    self.counts["unknown"] += 1
            return
        if lt == "str":
            # "%s" % b"x" renders the repr; never a mixing error.
            rt, _rs = self._t(node.right)
            if rt is not None:
                self.counts["sites"] += 1
                self.counts["safe"] += 1
            return
        # bytes format: a str argument (or tuple element) raises.
        args = node.right.elts if isinstance(node.right, ast.Tuple) \
            else [node.right]
        kinds = [self._t(arg) for arg in args]
        if any(kind == "str" for kind, _s in kinds):
            self.counts["sites"] += 1
            self._add("bytes_str_percent_format", node, qual)
        elif any(kind == "bytes" for kind, _s in kinds):
            self.counts["sites"] += 1
            if any(s for _k, s in kinds):
                self.counts["unknown"] += 1
            else:
                self.counts["safe"] += 1
        elif any(s for _k, s in kinds):
            self.counts["sites"] += 1
            self.counts["unknown"] += 1

    def _method(self, node, qual):
        func = node.func
        recv, recv_suspicious = self._t(func.value)
        attr = func.attr
        if recv is None:
            if recv_suspicious and attr in _STR_ONLY | _BYTES_ONLY \
                    | _PRESERVE | set(_ARG_TYPED) \
                    | {"startswith", "endswith", "join"}:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            return
        if attr == "join":
            self._join(node, qual, recv)
            return
        if attr in _STR_ONLY or attr in _BYTES_ONLY:
            self.counts["sites"] += 1
            wrong = (recv == "bytes" and attr in _STR_ONLY) or \
                (recv == "str" and attr in _BYTES_ONLY)
            if wrong:
                self._add("bytes_str_method", node, qual)
            else:
                self.counts["safe"] += 1
            return
        if attr in ("startswith", "endswith"):
            self._startswith(node, qual, recv)
            return
        if attr in _ARG_TYPED:
            self._arg_typed(node, qual, recv, attr)

    def _join(self, node, qual, recv):
        if len(node.args) != 1 or node.keywords:
            return
        arg = node.args[0]
        at, a_suspicious = self._t(arg)
        if at is not None:
            self.counts["sites"] += 1
            # "".join("xy") is safe; every other provable pairing
            # iterates ints or the wrong text type.
            if recv == "str" and at == "str":
                self.counts["safe"] += 1
            else:
                self._add("bytes_str_join", node, qual)
            return
        if isinstance(arg, (ast.List, ast.Tuple, ast.Set)):
            kinds = [self._t(elt) for elt in arg.elts
                     if not isinstance(elt, ast.Starred)]
            starred = any(isinstance(elt, ast.Starred)
                          for elt in arg.elts)
            if any(kind is not None and kind != recv
                   for kind, _s in kinds):
                self.counts["sites"] += 1
                self._add("bytes_str_join", node, qual)
            elif kinds and all(kind == recv for kind, _s in kinds) \
                    and not starred:
                self.counts["sites"] += 1
                self.counts["safe"] += 1
            elif any(kind is not None or s for kind, s in kinds) \
                    or starred and kinds:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            return
        if a_suspicious:
            self.counts["sites"] += 1
            self.counts["unknown"] += 1

    def _startswith(self, node, qual, recv):
        if not node.args:
            return
        arg = node.args[0]
        if isinstance(arg, ast.Tuple):
            kinds = [self._t(elt) for elt in arg.elts]
            if any(kind is not None and kind != recv
                   for kind, _s in kinds):
                self.counts["sites"] += 1
                self._add("bytes_str_method_argument", node, qual)
            elif kinds and all(kind == recv for kind, _s in kinds):
                self.counts["sites"] += 1
                self.counts["safe"] += 1
            elif any(kind is not None or s for kind, s in kinds):
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            return
        at, a_suspicious = self._t(arg)
        if at is not None:
            self.counts["sites"] += 1
            if at != recv:
                self._add("bytes_str_method_argument", node, qual)
            else:
                self.counts["safe"] += 1
        elif a_suspicious:
            self.counts["sites"] += 1
            self.counts["unknown"] += 1

    def _arg_typed(self, node, qual, recv, attr):
        checked = []
        for index in _ARG_TYPED[attr]:
            if index < len(node.args):
                checked.append(node.args[index])
        if not checked:
            # split()/strip() with no argument is always safe.
            if attr in _NONE_OK:
                self.counts["sites"] += 1
                self.counts["safe"] += 1
            return
        kinds = []
        for arg in checked:
            if attr in _NONE_OK and isinstance(arg, ast.Constant) \
                    and arg.value is None:
                kinds.append((recv, False))
            else:
                kinds.append(self._t(arg))
        if any(kind is not None and kind != recv
               for kind, _s in kinds):
            self.counts["sites"] += 1
            self._add("bytes_str_method_argument", node, qual)
        elif all(kind == recv for kind, _s in kinds):
            self.counts["sites"] += 1
            self.counts["safe"] += 1
        elif any(kind is not None or s for kind, s in kinds):
            self.counts["sites"] += 1
            self.counts["unknown"] += 1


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
        scanner = _Scanner(path, tree).run()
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
            "counts": counts,
            "unused_exclusions": sorted(excluded - used)}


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
