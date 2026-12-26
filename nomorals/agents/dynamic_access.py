"""Dynamic-access ratchet: getattr/dict-get shapes that pay or raise.

Pure stdlib over path->text, parse only. Finds dynamic-access sites
whose form alone wastes work or invites a surprise:

- ``eager_getattr_default``  ``getattr(obj, name, compute())``: the
  default is evaluated on every call, even when the attribute exists.
- ``eager_dict_get_default``  ``d.get(key, compute())`` on a proven
  dict: same eager-default waste (and any side effect always runs).
- ``eager_setdefault_default``  ``d.setdefault(key, compute())`` on a
  proven dict: the value is built even when the key already exists.
- ``getattr_no_default_dynamic``  ``getattr(obj, name)`` with a
  non-literal attribute name and no default: a missing name raises
  AttributeError where the dynamic spelling suggests a lookup.
- ``hasattr_getattr_pair``  ``if hasattr(obj, name): getattr(obj,
  name)``: double lookup with a race between check and use; a
  sentinel default does it in one lookup.

Counted safe, never flagged: literal/name/attribute defaults, cheap
pure constructors (``list()``/``dict()``/...), lambda defaults (not
evaluated), ``getattr`` with a literal name and no default (direct
attribute territory), ``getattr`` with any non-call default, proven
dict ``.get(key)`` with no default, ``hasattr`` alone.

Unknown counted, never guessed: shadowed ``getattr``/``hasattr``,
star/keyword argument shapes, bad arity, ``.get``/``.setdefault``
with a call default on an unproven receiver, parse errors. Unknowns
block a clean verdict. No sites at all is ``no_sites``, never clean.
Identity is stable across line moves. Ratchet is tighten-only; a
falling total with a new site is a regression; an unknown scan
cannot pass.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "eager_getattr_default",
    "eager_dict_get_default",
    "eager_setdefault_default",
    "getattr_no_default_dynamic",
    "hasattr_getattr_pair",
)

_BUILTINS = {"getattr", "hasattr"}
_CHEAP = {"list", "dict", "set", "tuple", "str", "int", "float",
          "bool", "frozenset", "bytes", "bytearray"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _bound_names(tree):
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        names.add(n.id)
        elif isinstance(node, ast.AnnAssign) \
                and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Import):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                names.add(a.asname or a.name)
    return names


def _is_dict_annotation(node):
    if node is None:
        return False
    if isinstance(node, ast.Name):
        return node.id in ("dict", "Dict")
    if isinstance(node, ast.Subscript):
        return _is_dict_annotation(node.value)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split("[")[0].strip() in ("dict", "Dict")
    return False


def _is_dict_value(node):
    if isinstance(node, ast.Dict):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == "dict":
        return True
    return False


def _dict_names(stmts):
    """Names provably bound to a dict in these statements (not nested
    functions); a name also bound to a non-dict is dropped."""
    good, bad = set(), set()

    def visit(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    (good if _is_dict_value(node.value) else bad).add(t.id)
        elif isinstance(node, ast.AnnAssign) \
                and isinstance(node.target, ast.Name):
            if _is_dict_annotation(node.annotation) or (
                    node.value is not None and _is_dict_value(node.value)):
                good.add(node.target.id)
            elif node.value is not None:
                bad.add(node.target.id)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in stmts:
        visit(stmt)
    return good - bad


def _eager_call(node, shadow):
    """True if evaluating this default runs a non-cheap call now.
    Lambda bodies are not evaluated; cheap constructors are safe."""
    if isinstance(node, ast.Lambda):
        return False
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id in _CHEAP \
                and func.id not in shadow:
            return any(_eager_call(a, shadow)
                       for a in list(node.args)
                       + [k.value for k in node.keywords])
        return True
    return any(_eager_call(c, shadow) for c in ast.iter_child_nodes(node)
               if isinstance(c, ast.expr))


class _Scanner(ast.NodeVisitor):
    def __init__(self, path, tree):
        self.path = path
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "hasattr_only": 0, "literal_default": 0}
        self.qualname = []
        self.module_shadow = _bound_names(tree) & _BUILTINS
        self.scope_shadow = [set(self.module_shadow)]
        self.dict_scopes = [_dict_names(tree.body)]
        self._seen = {}
        self._pair_getattrs = set()
        self._collect_pairs(tree)

    # -- hasattr/getattr pairs --------------------------------------
    def _call_key(self, node, fname):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == fname and len(node.args) >= 2 \
                and not node.keywords:
            return (ast.dump(node.args[0]), ast.dump(node.args[1]))
        return None

    def _collect_pairs(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.If):
                tests = [n for n in ast.walk(node.test)]
                bodies = node.body
            elif isinstance(node, ast.IfExp):
                tests = [n for n in ast.walk(node.test)]
                bodies = [node.body]
            else:
                continue
            guards = {k for t in tests
                      if (k := self._call_key(t, "hasattr"))}
            if not guards:
                continue
            for stmt in bodies:
                for n in ast.walk(stmt):
                    if self._call_key(n, "getattr") in guards:
                        self._pair_getattrs.add(id(n))

    def _add(self, kind, node):
        expr = ast.dump(node, annotate_fields=True,
                        include_attributes=False)
        qual = ".".join(self.qualname) or "<module>"
        identity = f"{self.path}:{qual}:{kind}:{_digest(expr)}"
        n = self._seen.get(identity, 0)
        self._seen[identity] = n + 1
        if n:
            identity = f"{identity}#{n + 1}"
        self.findings.append({"identity": identity, "kind": kind,
                              "path": self.path, "qualname": qual,
                              "line": getattr(node, "lineno", 0)})

    # -- scope tracking ---------------------------------------------
    def _function(self, node):
        args = node.args
        all_args = list(args.posonlyargs) + list(args.args) \
            + list(args.kwonlyargs)
        params = {a.arg for a in all_args}
        if args.vararg:
            params.add(args.vararg.arg)
        if args.kwarg:
            params.add(args.kwarg.arg)
        shadow = set(self.scope_shadow[-1]) | (params & _BUILTINS)
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) \
                    and n.id in _BUILTINS:
                shadow.add(n.id)
        dicts = set(self.dict_scopes[-1]) | _dict_names(node.body)
        dicts |= {a.arg for a in all_args
                  if _is_dict_annotation(a.annotation)}
        self.scope_shadow.append(shadow)
        self.dict_scopes.append(dicts)
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()
        self.dict_scopes.pop()
        self.scope_shadow.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node):
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()

    # -- the access itself ------------------------------------------
    def _proven_dict(self, node):
        if _is_dict_value(node):
            return True
        return isinstance(node, ast.Name) \
            and node.id in self.dict_scopes[-1]

    def visit_Call(self, node):
        func = node.func
        shadow = self.scope_shadow[-1]
        if isinstance(func, ast.Name) and func.id in _BUILTINS:
            self.counts["sites"] += 1
            if func.id in shadow or node.keywords or any(
                    isinstance(a, ast.Starred) for a in node.args):
                self.counts["unknown"] += 1
            elif func.id == "hasattr":
                if len(node.args) == 2:
                    self.counts["hasattr_only"] += 1
                    self.counts["safe"] += 1
                else:
                    self.counts["unknown"] += 1
            elif len(node.args) == 2:  # getattr, no default
                if id(node) in self._pair_getattrs:
                    self._add("hasattr_getattr_pair", node)
                elif isinstance(node.args[1], ast.Constant) \
                        and isinstance(node.args[1].value, str):
                    self.counts["safe"] += 1
                else:
                    self._add("getattr_no_default_dynamic", node)
            elif len(node.args) == 3:
                if id(node) in self._pair_getattrs:
                    self._add("hasattr_getattr_pair", node)
                elif _eager_call(node.args[2], shadow):
                    self._add("eager_getattr_default", node)
                else:
                    self.counts["literal_default"] += 1
                    self.counts["safe"] += 1
            else:
                self.counts["unknown"] += 1
        elif isinstance(func, ast.Attribute) \
                and func.attr in ("get", "setdefault"):
            default = node.args[1] if len(node.args) >= 2 else None
            if default is not None and _eager_call(default, shadow):
                self.counts["sites"] += 1
                if node.keywords or any(isinstance(a, ast.Starred)
                                        for a in node.args) \
                        or len(node.args) > 2:
                    self.counts["unknown"] += 1
                elif self._proven_dict(func.value):
                    kind = "eager_dict_get_default" \
                        if func.attr == "get" \
                        else "eager_setdefault_default"
                    self._add(kind, node)
                else:
                    self.counts["unknown"] += 1
            elif self._proven_dict(func.value) and len(node.args) in (1, 2) \
                    and not node.keywords:
                self.counts["sites"] += 1
                self.counts["safe"] += 1
                if default is not None:
                    self.counts["literal_default"] += 1
        self.generic_visit(node)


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
    counts = {"sites": 0, "safe": 0, "unknown": 0, "hasattr_only": 0,
              "literal_default": 0, "exempt_tests": 0, "excluded": 0,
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
        scanner.visit(tree)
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
