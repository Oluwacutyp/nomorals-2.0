"""Isinstance-redundant ratchet: type checks that cannot discriminate.

Pure stdlib over path->text, parse only. Nothing in the tree
names the ``isinstance``/``issubclass`` calls whose second
argument is provably dead weight or provably broken:

- ``always_true_isinstance``  ``isinstance(x, object)``, or a
  tuple/union containing ``object`` before any invalid member.
  Every value is an ``object``; the check can never say no, so
  the branch it guards is unconditional and the other branch
  is dead. (``issubclass(c, object)`` likewise, for any class
  ``c``.)
- ``always_false_isinstance``  ``isinstance(x, ())`` (nested
  empty tuples included). No value matches an empty tuple of
  types; the guarded branch is dead.
- ``redundant_isinstance_member``  a tuple/union member already
  covered by another member: a duplicate (``(int, int)``), a
  subclass of a sibling (``(int, bool)`` -- ``bool`` is an
  ``int``, ``(Exception, ValueError)``), or a same-source
  class under a sibling it provably extends. The member can
  never be the one that matches, which usually means the
  author believed it discriminated something it does not.
- ``invalid_isinstance_member``  a member that is provably not
  a type: a literal (``isinstance(x, "int")``, ``(int, 5)``),
  a list/set/dict literal, a builtin non-type (``len``), or a
  parameterized builtin generic (``list[int]``). Alone it can
  only raise ``TypeError``; inside a tuple it raises whenever
  no earlier member matches first -- a latent crash on exactly
  the values the check was meant to reject.
- ``invalid_isinstance_call``  a call shape that can only
  raise ``TypeError``: not exactly two positional arguments,
  or keyword arguments (both builtins are positional-only).

Recognised call shapes (the denominator, named as such): bare
``isinstance``/``issubclass`` and ``builtins.`` spellings
(import aliases tracked). A site is any recognised call.
Member types are proven, never guessed: builtin types resolve
through the real ``builtins`` hierarchy, same-source classes
through their provable base chains, ``builtins.X`` attributes
likewise. Counted safe: analysable shapes with no finding --
sibling types (``(int, str)``), a single type, a local class.
A wholly dynamic second argument (a bare unknown name,
attribute, or call) is counted ``dynamic_skipped``, never
guessed and never safe. Unknown counted, never guessed: a
partially analysable tuple/union carrying an unresolvable
member (it might be a subclass of a sibling), a rebound
``isinstance``/``issubclass`` or member name
(def/class/assignment/import/parameter anywhere in the
source), splats, and parse errors. Unknowns block a clean
verdict; no sites is ``no_sites``, never clean. Identity is
stable across line moves and carries no raw source text.
Ratchet is tighten-only; a falling total with a new site is a
regression; an unknown scan cannot pass.

Residuals named: deliberate ``object`` checks used as
documentation are still findings -- the ratchet baselines
them by identity, it does not bless them; cross-module class
hierarchies and ABC virtual subclassing are not tracked, so a
member imported from another module is unknown, not safe;
``isinstance(x, int)`` accepting ``bool`` is a discrimination
question this organ does not judge; ``type(x) is T`` checks
are out of scope, not counted either way.
"""
from __future__ import annotations

import ast
import builtins
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "always_true_isinstance",
    "always_false_isinstance",
    "redundant_isinstance_member",
    "invalid_isinstance_member",
    "invalid_isinstance_call",
)

_FUNCS = ("isinstance", "issubclass")
_BUILTIN_TYPES = {
    name: obj for name, obj in vars(builtins).items()
    if isinstance(obj, type)
}
_BUILTIN_NON_TYPES = {
    name for name in vars(builtins) if name not in _BUILTIN_TYPES
}
_GENERIC_BASES = frozenset({
    "list", "dict", "set", "frozenset", "tuple", "type"})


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
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        self.builtins_alias = {"builtins"}
        self.shadowed = set()
        self.local_classes = {}   # name -> [base nodes]
        self._class_dupes = set()

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._collect(tree)
        self.builtins_alias -= self.shadowed
        self._walk(tree, "")
        return self

    # -- name collection -------------------------------------------
    def _collect(self, tree):
        bound = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "builtins":
                        # The import itself binds the alias to the
                        # real module; only a later rebinding
                        # shadows it.
                        self.builtins_alias.add(
                            alias.asname or "builtins")
                        continue
                    bound[alias.asname or alias.name.split(".")[0]] = \
                        bound.get(alias.asname
                                  or alias.name.split(".")[0], 0) + 1
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    name = alias.asname or alias.name
                    bound[name] = bound.get(name, 0) + 1
                    if node.module == "builtins" \
                            and alias.asname is None:
                        # from builtins import isinstance: still
                        # the builtin, not a shadow.
                        bound[name] -= 1
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                bound[node.name] = bound.get(node.name, 0) + 1
                for param in self._params(node.args):
                    bound[param] = bound.get(param, 0) + 1
            elif isinstance(node, ast.Lambda):
                for param in self._params(node.args):
                    bound[param] = bound.get(param, 0) + 1
            elif isinstance(node, ast.ClassDef):
                if node.name in self.local_classes:
                    self._class_dupes.add(node.name)
                self.local_classes[node.name] = list(node.bases)
            elif isinstance(node, ast.Name) and isinstance(
                    node.ctx, ast.Store):
                bound[node.id] = bound.get(node.id, 0) + 1
            elif isinstance(node, ast.ExceptHandler) and node.name:
                bound[node.name] = bound.get(node.name, 0) + 1
        for name in self._class_dupes:
            self.local_classes.pop(name, None)
            bound[name] = bound.get(name, 0) + 1
        # A name bound anywhere (other than a single class
        # definition, tracked above) shadows the builtin/local
        # reading of that name everywhere in the source.
        self.shadowed = {n for n, c in bound.items() if c > 0}

    @staticmethod
    def _params(args):
        names = [a.arg for a in args.posonlyargs + args.args
                 + args.kwonlyargs]
        if args.vararg:
            names.append(args.vararg.arg)
        if args.kwarg:
            names.append(args.kwarg.arg)
        return names

    # -- walking ----------------------------------------------------
    def _walk(self, node, qual):
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            inner = qual + node.name + "."
            for deco in node.decorator_list:
                self._walk(deco, qual)
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    self._walk(base, qual)
                for kw in node.keywords:
                    self._walk(kw.value, qual)
            else:
                for default in node.args.defaults + [
                        d for d in node.args.kw_defaults if d]:
                    self._walk(default, qual)
            for stmt in node.body:
                self._walk(stmt, inner)
            return
        if isinstance(node, ast.Call):
            self._check(node, qual)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual)

    def _shape(self, node):
        func = node.func
        if isinstance(func, ast.Name) and func.id in _FUNCS:
            return func.id, func.id in self.shadowed
        if isinstance(func, ast.Attribute) \
                and func.attr in _FUNCS \
                and isinstance(func.value, ast.Name) \
                and func.value.id in self.builtins_alias:
            return func.attr, False
        return None, False

    # -- member resolution ------------------------------------------
    # Each member: (status, key, display)
    # status: "type" | "invalid" | "unknown" | "empty"
    # key for types: ("builtin", name) | ("local", name)
    def _members(self, node):
        """Flatten tuple/union second argument into members."""
        if isinstance(node, ast.Tuple):
            out = []
            for elt in node.elts:
                out.extend(self._members(elt))
            return out or [("empty", None, "()")]
        if isinstance(node, ast.BinOp) \
                and isinstance(node.op, ast.BitOr):
            return self._members(node.left) \
                + self._members(node.right)
        return [self._member(node)]

    def _member(self, node):
        if isinstance(node, ast.Name):
            name = node.id
            if name in self.local_classes \
                    and name not in self.shadowed:
                return ("type", ("local", name), name)
            if name in self.shadowed:
                return ("unknown", None, name)
            if name in _BUILTIN_TYPES:
                return ("type", ("builtin", name), name)
            if name in _BUILTIN_NON_TYPES:
                return ("invalid", None, name)
            return ("unknown", None, name)
        if isinstance(node, ast.Attribute) \
                and isinstance(node.value, ast.Name) \
                and node.value.id in self.builtins_alias:
            if node.attr in _BUILTIN_TYPES:
                return ("type", ("builtin", node.attr), node.attr)
            if node.attr in _BUILTIN_NON_TYPES:
                return ("invalid", None, node.attr)
            return ("unknown", None, node.attr)
        if isinstance(node, ast.Subscript) \
                and isinstance(node.value, ast.Name) \
                and node.value.id in _GENERIC_BASES \
                and node.value.id not in self.shadowed:
            return ("invalid", None, node.value.id + "[...]")
        if isinstance(node, (ast.Constant, ast.List, ast.Set,
                             ast.Dict, ast.JoinedStr)):
            return ("invalid", None, type(node).__name__.lower())
        return ("unknown", None, type(node).__name__.lower())

    def _ancestors(self, key, seen=None):
        """Provable ancestor keys of a type key, or None if the
        chain leaves provable ground (unknown base)."""
        seen = seen or set()
        if key in seen:
            return set()
        seen = seen | {key}
        kind, name = key
        if kind == "builtin":
            return {("builtin", cls.__name__)
                    for cls in _BUILTIN_TYPES[name].__mro__[1:]
                    if cls.__name__ in _BUILTIN_TYPES}
        out = set()
        complete = True
        for base in self.local_classes.get(name, []):
            status, bkey, _ = self._member(base) \
                if not isinstance(base, (ast.Tuple, ast.BinOp)) \
                else ("unknown", None, "")
            if status != "type":
                complete = False
                continue
            out.add(bkey)
            sub = self._ancestors(bkey, seen)
            if sub is None:
                complete = False
            else:
                out |= sub
        if not self.local_classes.get(name):
            out.add(("builtin", "object"))
        return out if complete else None

    def _covers(self, cover_key, member_key):
        """True if cover provably covers member, False if
        provably not, None if unprovable."""
        if cover_key == member_key:
            return True
        if cover_key == ("builtin", "object"):
            return True
        anc = self._ancestors(member_key)
        if anc is None:
            return None
        return cover_key in anc

    # -- the check ----------------------------------------------------
    def _check(self, node, qual):
        func, shadowed = self._shape(node)
        if func is None:
            return
        self.counts["sites"] += 1
        if shadowed:
            self.counts["unknown"] += 1
            return
        if any(isinstance(a, ast.Starred) for a in node.args) \
                or any(kw.arg is None for kw in node.keywords):
            self.counts["unknown"] += 1
            return
        if node.keywords or len(node.args) != 2:
            self._add("invalid_isinstance_call", qual, node,
                      f"{func} called with {len(node.args)} "
                      f"positional and {len(node.keywords)} "
                      "keyword arguments")
            return
        arg = node.args[1]
        members = self._members(arg)
        analysable = isinstance(arg, (ast.Tuple, ast.BinOp)) \
            or members[0][0] in ("type", "invalid", "empty")
        if not analysable:
            self.counts["dynamic_skipped"] += 1
            return
        types = [(i, k, d) for i, (s, k, d) in enumerate(members)
                 if s == "type"]
        invalid = [(i, d) for i, (s, k, d) in enumerate(members)
                   if s == "invalid"]
        unknown = [d for s, k, d in members if s == "unknown"]
        found = False
        # always false: nothing but empty tuples
        if members and all(s == "empty" for s, k, d in members):
            self._add("always_false_isinstance", qual, node,
                      f"{func} against empty tuple")
            return
        # always true: object before any invalid member
        obj_at = [i for i, k, d in types
                  if k == ("builtin", "object")]
        if obj_at and not any(i < obj_at[0] for i, d in invalid):
            self._add("always_true_isinstance", qual, node,
                      f"{func} against object")
            found = True
        # redundant members
        redundant = []
        unprovable_pair = False
        for i, k, d in types:
            for j, ck, cd in types:
                if i == j or ck == ("builtin", "object"):
                    continue
                if ck == k and j > i:
                    continue  # later duplicate covers earlier
                verdict = self._covers(ck, k)
                if verdict:
                    redundant.append(f"{d}<={cd}")
                    break
                if verdict is None:
                    unprovable_pair = True
        if redundant:
            self._add("redundant_isinstance_member", qual, node,
                      f"{func} redundant member(s): "
                      + ",".join(sorted(set(redundant))))
            found = True
        if invalid:
            names = ",".join(sorted({d for i, d in invalid}))
            self._add("invalid_isinstance_member", qual, node,
                      f"{func} invalid member(s): {names}")
            found = True
        if found:
            if unknown:
                self.counts["unknown"] += 1
            return
        if unknown or unprovable_pair:
            self.counts["unknown"] += 1
            return
        self.counts["safe"] += 1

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
              "dynamic_skipped": 0, "exempt_tests": 0,
              "excluded": 0, "files": 0}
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
