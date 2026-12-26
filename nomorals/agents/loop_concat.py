"""Loop-concat ratchet: immutable accumulators rebuilt per iteration.

Pure stdlib over path->text, parse only. Nothing in the tree
names the loop bodies that grow an immutable accumulator by
concatenation, copying everything accumulated so far on every
iteration (the copy is the language semantics; any CPython
in-place optimisation for a singly-referenced ``str`` is an
implementation detail that vanishes the moment another
reference exists, so it is not proof of safety):

- ``string_concat_in_loop``  a provably-``str`` accumulator
  grown with ``s += x``, ``s = s + x`` or ``s = x + s``
  inside a ``for``/``async for``/``while`` body. The honest
  shape is parts-plus-``"".join``.
- ``bytes_concat_in_loop``  the same for ``bytes``; the
  honest shape is ``bytearray`` or join.
- ``tuple_concat_in_loop``  the same for ``tuple``; the
  honest shape is a list, converted once after the loop.

Recognised sites (the denominator, named as such): loop-body
accumulation statements whose accumulator type is provable
from a literal / unshadowed constructor / ``join`` call /
annotation / comprehension initialisation in the same scope,
plus the safe counterparts counted beside them -- ``list``
and ``bytearray`` ``+=`` (in-place extend, amortised),
``append``/``extend`` on a provable ``list``/``bytearray``
inside a loop, and an immutable accumulator provably reset
earlier in the same loop body before the concat (nothing
carries across iterations). A numeric ``+=`` is not a site.
Unknown counted, never guessed: a concat-shaped statement in
a loop whose accumulator type is unprovable while the other
operand is a provable ``str``/``bytes``/``tuple`` (custom
``__iadd__`` could make it in-place), a ``global``/``nonlocal``
accumulator, a reset that is only conditional, and parse
errors. Unknowns block a clean verdict; no sites is
``no_sites``, never clean. Identity is stable across line
moves and carries accumulator name, kind and form only, never
raw source. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.

Residuals named: deliberate small/bounded loops are still
findings -- the ratchet baselines them by identity, it does
not bless them; comprehension accumulation and recursion are
not loop statements and are not judged; cross-function
accumulators (attribute/subscript targets, ``self.buf +=``)
are not tracked; a type proven in an outer scope and mutated
in a nested function is unknown territory, not safe.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "string_concat_in_loop",
    "bytes_concat_in_loop",
    "tuple_concat_in_loop",
)

_KIND_FOR = {"str": "string_concat_in_loop",
             "bytes": "bytes_concat_in_loop",
             "tuple": "tuple_concat_in_loop"}
_SAFE_TYPES = ("list", "bytearray")
_CONSTRUCTORS = ("str", "bytes", "tuple", "list", "bytearray")
_ANNOTATIONS = ("str", "bytes", "tuple", "list", "bytearray")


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
        shadowed = self._shadowed_constructors(tree)
        self._block(tree.body, "", {}, 0, set(), set(), shadowed)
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

    # -- type proof -------------------------------------------------
    def _type_of(self, node, env, shadowed):
        """Provable accumulator type name, 'other', or None."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return "str"
            if isinstance(node.value, bytes):
                return "bytes"
            return "other"
        if isinstance(node, ast.JoinedStr):
            return "str"
        if isinstance(node, (ast.Tuple,)):
            return "tuple"
        if isinstance(node, ast.List):
            return "list"
        if isinstance(node, (ast.ListComp,)):
            return "list"
        if isinstance(node, ast.Name):
            return env.get(node.id)
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and \
                    func.id in _CONSTRUCTORS and \
                    func.id not in shadowed:
                return func.id
            if isinstance(func, ast.Attribute) and \
                    func.attr == "join":
                base = self._type_of(func.value, env, shadowed)
                if base in ("str", "bytes"):
                    return base
            return None
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.Add):
            left = self._type_of(node.left, env, shadowed)
            right = self._type_of(node.right, env, shadowed)
            if left in _KIND_FOR and left == right:
                return left
            return None
        return None

    def _annotation_type(self, node):
        if isinstance(node, ast.Name) and \
                node.id in _ANNOTATIONS:
            return node.id
        if isinstance(node, ast.Constant) and \
                isinstance(node.value, str) and \
                node.value in _ANNOTATIONS:
            return node.value
        return None

    # -- walking ----------------------------------------------------
    def _block(self, body, qual, env, loop_depth, reset,
               nonlocal_names, shadowed):
        for stmt in body:
            self._stmt(stmt, qual, env, loop_depth, reset,
                       nonlocal_names, shadowed)

    def _stmt(self, stmt, qual, env, loop_depth, reset,
              nonlocal_names, shadowed):
        if isinstance(stmt, (ast.FunctionDef,
                             ast.AsyncFunctionDef)):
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
            # Seed declared names with the outer proof so a
            # concat on them is counted unknown, not invisible.
            for name in declared:
                if name in env:
                    inner[name] = env[name]
            self._block(stmt.body, qual + stmt.name + ".",
                        inner, 0, set(), declared, shadowed)
            env[stmt.name] = "other"
            return
        if isinstance(stmt, ast.ClassDef):
            self._block(stmt.body, qual + stmt.name + ".",
                        {}, 0, set(), set(), shadowed)
            env[stmt.name] = "other"
            return
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            # Loop target binding kills any prior proof.
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                for node in ast.walk(stmt.target):
                    if isinstance(node, ast.Name):
                        env.pop(node.id, None)
            self._block(stmt.body, qual, env, loop_depth + 1,
                        set(), nonlocal_names, shadowed)
            self._block(stmt.orelse, qual, env, loop_depth,
                        reset, nonlocal_names, shadowed)
            return
        if isinstance(stmt, (ast.If, ast.Try, ast.TryStar,
                             ast.With, ast.AsyncWith)):
            # Conditional resets do not prove a reset; names
            # assigned only inside a branch lose their proof
            # for what follows unless both arms agree.
            before = dict(env)
            branches = []
            if isinstance(stmt, ast.If):
                branches = [stmt.body, stmt.orelse]
            elif isinstance(stmt, (ast.Try, ast.TryStar)):
                branches = [stmt.body] + \
                    [h.body for h in stmt.handlers] + \
                    [stmt.orelse, stmt.finalbody]
            else:
                branches = [stmt.body]
            results = []
            branch_resets = []
            for branch in branches:
                branch_env = dict(before)
                branch_reset = set(reset)
                self._block(branch, qual, branch_env, loop_depth,
                            branch_reset, nonlocal_names,
                            shadowed)
                results.append(branch_env)
                branch_resets.append(branch_reset)
            # A reset proven in only one arm is conditional:
            # only resets common to every arm survive.
            if branch_resets:
                common = set.intersection(*branch_resets)
                reset.clear()
                reset.update(common)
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
        if isinstance(stmt, ast.AugAssign) and \
                isinstance(stmt.op, ast.Add) and \
                isinstance(stmt.target, ast.Name):
            self._concat_site(stmt, stmt.target.id, stmt.value,
                              "augassign", qual, env, loop_depth,
                              reset, nonlocal_names, shadowed)
            return
        if isinstance(stmt, ast.Assign) and \
                len(stmt.targets) == 1 and \
                isinstance(stmt.targets[0], ast.Name):
            name = stmt.targets[0].id
            value = stmt.value
            if isinstance(value, ast.BinOp) and \
                    isinstance(value.op, ast.Add) and \
                    loop_depth > 0:
                other = None
                form = None
                if isinstance(value.left, ast.Name) and \
                        value.left.id == name:
                    other, form = value.right, "self_assign"
                elif isinstance(value.right, ast.Name) and \
                        value.right.id == name:
                    other, form = value.left, "prepend_assign"
                if form:
                    self._concat_site(
                        stmt, name, other, form, qual, env,
                        loop_depth, reset, nonlocal_names,
                        shadowed)
                    return
            kind = self._type_of(value, env, shadowed)
            if kind is None:
                env.pop(name, None)
            else:
                env[name] = kind
            if loop_depth > 0:
                reset.add(name)
            return
        if isinstance(stmt, ast.AnnAssign) and \
                isinstance(stmt.target, ast.Name):
            name = stmt.target.id
            kind = None
            if stmt.value is not None:
                kind = self._type_of(stmt.value, env, shadowed)
            if kind is None:
                kind = self._annotation_type(stmt.annotation)
            if kind is None:
                env.pop(name, None)
            else:
                env[name] = kind
            if loop_depth > 0 and stmt.value is not None:
                reset.add(name)
            return
        if isinstance(stmt, ast.Expr) and \
                isinstance(stmt.value, ast.Call) and \
                loop_depth > 0:
            func = stmt.value.func
            if isinstance(func, ast.Attribute) and \
                    func.attr in ("append", "extend") and \
                    isinstance(func.value, ast.Name):
                kind = env.get(func.value.id)
                if kind in _SAFE_TYPES:
                    self.counts["sites"] += 1
                    self.counts["safe"] += 1
                    return
        # Anything else: recurse into nested statement lists,
        # and any name it binds loses its type proof.
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.stmt):
                self._stmt(child, qual, env, loop_depth, reset,
                           nonlocal_names, shadowed)
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store) and \
                    not isinstance(stmt, (ast.Assign,
                                          ast.AnnAssign,
                                          ast.AugAssign)):
                env.pop(node.id, None)

    def _concat_site(self, stmt, name, other, form, qual, env,
                     loop_depth, reset, nonlocal_names,
                     shadowed):
        if loop_depth == 0:
            return
        kind = env.get(name)
        other_kind = self._type_of(other, env, shadowed)
        if name in nonlocal_names:
            if kind in _KIND_FOR or other_kind in _KIND_FOR:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            return
        if kind in _SAFE_TYPES:
            self.counts["sites"] += 1
            self.counts["safe"] += 1
            return
        if kind == "other":
            return
        if kind in _KIND_FOR:
            self.counts["sites"] += 1
            if name in reset:
                self.counts["safe"] += 1
                return
            self._add(_KIND_FOR[kind], qual, stmt,
                      f"{name}:{form}:depth{loop_depth}")
            return
        # Accumulator type unprovable: only a site when the
        # other operand proves a concat-shaped statement.
        if other_kind in _KIND_FOR:
            self.counts["sites"] += 1
            self.counts["unknown"] += 1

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
