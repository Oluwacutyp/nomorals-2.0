"""Recursion-guard ratchet: self-recursion with no way to stop.

Pure stdlib over path->text, parse only. Finds direct self-recursive
call sites whose shape alone cannot terminate, or cannot be shown to:

- ``identical_args_self_recursion``  ``def f(x): return f(x)`` (also
  ``self.m(x)`` / ``cls.m(x)`` / ``ClassName.m(x)``, keyword and
  ``*args``/``**kwargs`` spellings): every parameter is passed back
  unchanged, so the next frame faces the identical state. Guarding
  the call does not save it -- ``if x: return f(x)`` still loops
  forever whenever the guard holds.
- ``unguarded_self_recursion``  a self-call in unconditional position
  with no preceding base-case guard (``if x == 0: return 0`` /
  ``raise`` / ``assert``) in its block: every frame that reaches it
  makes another frame, whatever the arguments do.
- ``no_base_case_self_recursion``  a guarded self-call in a function
  with no non-recursive ``return``/``raise`` and no fallthrough:
  every path out goes through another frame.

Counted safe, never flagged: guarded recursion with changed
arguments and a base case (including implicit-``None`` fallthrough
and ``return f(x - 1) if x else 0``), recursion inside a ``try``
whose handler catches ``RecursionError`` (counted separately -- a
deliberate stack-depth bound), and memoized recursion with a base
case (counted separately; memoization does not bound depth, so it
never rescues an otherwise-flagged shape). A parameter rebound
anywhere in the body defeats the identical-args proof and the site
falls through to the guard/base classification.

Unknown counted, never guessed: a self-name shadowed by a parameter,
local binding, import, duplicate definition, or module/class-level
rebinding; same-name calls on an unproven receiver (``child.walk()``
may be legitimate tree recursion); dynamic ``getattr(self, "m")()``;
assigned-lambda self-calls; parse errors. Unknowns block a clean
verdict. No recursive sites at all is ``no_sites``, never clean.
Identity is stable across line moves. Ratchet is tighten-only; a
falling total with a new site is a regression; an unknown scan
cannot pass. Mutual recursion and alias recursion (``g = f; g()``)
are named residuals, not guessed at.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "identical_args_self_recursion",
    "unguarded_self_recursion",
    "no_base_case_self_recursion",
)

_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
           ast.Lambda)
_EXIT = (ast.Return, ast.Raise)
_RECURSION_HANDLERS = {"RecursionError", "RuntimeError", "Exception",
                       "BaseException"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _own_nodes(body):
    """Nodes in a function body, excluding nested scopes."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _NESTED):
                stack.append(child)


def _bound_names(body):
    bound = set()
    for node in _own_nodes(body):
        if isinstance(node, ast.Name) \
                and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                bound.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
    return bound


def _params(node):
    args = node.args
    positional = [a.arg for a in
                  list(args.posonlyargs) + list(args.args)]
    kwonly = [a.arg for a in args.kwonlyargs]
    vararg = args.vararg.arg if args.vararg else None
    kwarg = args.kwarg.arg if args.kwarg else None
    return positional, kwonly, vararg, kwarg


def _is_self_call(call, func_name, receiver, class_name):
    """'self' proven, 'unknown' same-name unproven, None unrelated."""
    func = call.func
    if isinstance(func, ast.Name):
        if func.id != func_name:
            return None
        # Plain-name call is proven only for a plain function; inside
        # a method it names a global, not the method.
        return "self" if receiver is None else "unknown"
    if isinstance(func, ast.Attribute) and func.attr == func_name:
        recv = func.value
        if isinstance(recv, ast.Name) and receiver is not None \
                and recv.id == receiver:
            return "self"
        if isinstance(recv, ast.Name) and class_name is not None \
                and recv.id == class_name:
            return "self"
        return "unknown"
    if isinstance(func, ast.Call) and isinstance(func.func, ast.Name) \
            and func.func.id == "getattr" and len(func.args) >= 2 \
            and isinstance(func.args[1], ast.Constant) \
            and func.args[1].value == func_name:
        return "unknown"
    return None


def _identical_args(call, node, receiver, rebound):
    positional, kwonly, vararg, kwarg = _params(node)
    params = positional[1:] if receiver is not None else positional
    if any(p in rebound for p in params + kwonly):
        return False
    mapping = {}
    star_ok = vararg is None
    for i, arg in enumerate(call.args):
        if isinstance(arg, ast.Starred):
            if vararg and isinstance(arg.value, ast.Name) \
                    and arg.value.id == vararg and vararg not in rebound:
                star_ok = True
                continue
            return False
        if i >= len(params):
            return False
        mapping[params[i]] = arg
    kw_ok = kwarg is None
    for kw in call.keywords:
        if kw.arg is None:
            if kwarg and isinstance(kw.value, ast.Name) \
                    and kw.value.id == kwarg and kwarg not in rebound:
                kw_ok = True
                continue
            return False
        if kw.arg in mapping or kw.arg not in params + kwonly:
            return False
        mapping[kw.arg] = kw.value
    if not star_ok or not kw_ok:
        return False
    if set(mapping) != set(params + kwonly):
        return False
    return all(isinstance(expr, ast.Name) and expr.id == name
               for name, expr in mapping.items())


def _contains_self_call(node, func_name, receiver, class_name):
    if node is None:
        return False
    for child in _own_nodes([node]):
        if isinstance(child, ast.Call) and _is_self_call(
                child, func_name, receiver, class_name) == "self":
            return True
    return False


def _ends_with_exit(stmt):
    if isinstance(stmt, _EXIT):
        return True
    if isinstance(stmt, ast.If) and stmt.orelse:
        return _ends_with_exit(stmt.body[-1]) \
            and _ends_with_exit(stmt.orelse[-1])
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return _ends_with_exit(stmt.body[-1])
    return False


def _has_base_case(node, func_name, receiver, class_name):
    for child in _own_nodes(node.body):
        if isinstance(child, ast.Return):
            value = child.value
            if not _contains_self_call(value, func_name, receiver,
                                       class_name):
                return True
            if isinstance(value, ast.IfExp) and (
                    not _contains_self_call(value.body, func_name,
                                            receiver, class_name)
                    or not _contains_self_call(value.orelse, func_name,
                                               receiver, class_name)):
                return True
            if isinstance(value, ast.BoolOp) and any(
                    not _contains_self_call(v, func_name, receiver,
                                            class_name)
                    for v in value.values):
                return True
        elif isinstance(child, ast.Raise):
            if not _contains_self_call(child.exc, func_name, receiver,
                                       class_name):
                return True
    # Implicit-None fallthrough is a base case.
    return not node.body or not _ends_with_exit(node.body[-1])


def _handler_catches_recursion(handler):
    if handler.type is None:
        return True
    names = []
    if isinstance(handler.type, ast.Tuple):
        names = [e.id for e in handler.type.elts
                 if isinstance(e, ast.Name)]
    elif isinstance(handler.type, ast.Name):
        names = [handler.type.id]
    return any(n in _RECURSION_HANDLERS for n in names)


def _is_memoized(node):
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name) \
                and target.id in ("lru_cache", "cache"):
            return True
        if isinstance(target, ast.Attribute) \
                and target.attr in ("lru_cache", "cache"):
            return True
    return False


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "recursion_error_guard": 0, "memoized": 0,
                       "functions": 0, "recursive_functions": 0}
        self._seen = {}
        # Module-level rebinding / duplicate definitions make a
        # plain-name self-call resolve elsewhere: unknown.
        self.module_rebound = set()
        defs = {}
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                defs[stmt.name] = defs.get(stmt.name, 0) + 1
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(
                    stmt, ast.Assign) else [stmt.target]
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            self.module_rebound.add(n.id)
            elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
                for a in stmt.names:
                    self.module_rebound.add(
                        a.asname or a.name.split(".")[0])
        self.module_rebound |= {n for n, c in defs.items() if c > 1}
        self._walk_scope(tree.body, [], None)

    def _add(self, kind, call, qual):
        expr = ast.dump(call, annotate_fields=True,
                        include_attributes=False)
        identity = f"{self.path}:{qual}:{kind}:{_digest(expr)}"
        n = self._seen.get(identity, 0)
        self._seen[identity] = n + 1
        if n:
            identity = f"{identity}#{n + 1}"
        self.findings.append({"identity": identity, "kind": kind,
                              "path": self.path, "qualname": qual,
                              "line": getattr(call, "lineno", 0)})

    def _walk_scope(self, body, qual, class_name):
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                self._function(stmt, qual + [stmt.name], class_name)
            elif isinstance(stmt, ast.ClassDef):
                self._walk_scope(stmt.body, qual + [stmt.name],
                                 stmt.name)
            else:
                self._lambda_sites(stmt)
                for child in ast.iter_child_nodes(stmt):
                    if isinstance(child, ast.ClassDef):
                        self._walk_scope(child.body,
                                         qual + [child.name],
                                         child.name)
                    elif isinstance(child, (ast.FunctionDef,
                                            ast.AsyncFunctionDef)):
                        self._function(child, qual + [child.name],
                                       class_name)

    def _lambda_sites(self, stmt):
        """Assigned lambda calling its own name: unknown, not guessed."""
        assigns = []
        if isinstance(stmt, ast.Assign) \
                and isinstance(stmt.value, ast.Lambda):
            assigns = [(t.id, stmt.value) for t in stmt.targets
                       if isinstance(t, ast.Name)]
        elif isinstance(stmt, ast.AnnAssign) \
                and isinstance(stmt.value, ast.Lambda) \
                and isinstance(stmt.target, ast.Name):
            assigns = [(stmt.target.id, stmt.value)]
        for name, lam in assigns:
            for node in ast.walk(lam.body):
                if isinstance(node, ast.Call) \
                        and isinstance(node.func, ast.Name) \
                        and node.func.id == name:
                    self.counts["sites"] += 1
                    self.counts["unknown"] += 1

    def _function(self, node, qual_parts, class_name):
        self.counts["functions"] += 1
        qual = ".".join(qual_parts)
        positional, kwonly, vararg, kwarg = _params(node)
        static = any(
            (isinstance(d, ast.Name) and d.id == "staticmethod")
            or (isinstance(d, ast.Attribute)
                and d.attr == "staticmethod")
            for d in node.decorator_list)
        receiver = positional[0] if class_name is not None \
            and positional and not static else None
        bound = _bound_names(node.body)
        all_params = set(positional + kwonly
                         + [p for p in (vararg, kwarg) if p])
        shadowed = node.name in bound or node.name in all_params \
            or (receiver is None and class_name is None
                and node.name in self.module_rebound)
        has_base = _has_base_case(node, node.name, receiver,
                                  class_name)
        memoized = _is_memoized(node)
        sites_before = self.counts["sites"]
        self._walk_block(node.body, node, qual, receiver, class_name,
                         shadowed, has_base, memoized, guarded=False,
                         base_guarded=False, depth_guarded=False)
        if self.counts["sites"] > sites_before:
            self.counts["recursive_functions"] += 1
        for stmt in _own_nodes(node.body):
            self._lambda_sites(stmt)
        # Nested functions/classes are their own units.
        self._nested(node.body, qual_parts)

    def _nested(self, body, qual_parts):
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                self._function(stmt, qual_parts + [stmt.name], None)
                continue
            if isinstance(stmt, ast.ClassDef):
                self._walk_scope(stmt.body, qual_parts + [stmt.name],
                                 stmt.name)
                continue
            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, (ast.FunctionDef,
                                      ast.AsyncFunctionDef)):
                    self._function(child, qual_parts + [child.name],
                                   None)
                elif isinstance(child, ast.ClassDef):
                    self._walk_scope(child.body,
                                     qual_parts + [child.name],
                                     child.name)
                elif isinstance(child, ast.stmt):
                    self._nested([child], qual_parts)

    def _walk_block(self, stmts, node, qual, receiver, class_name,
                    shadowed, has_base, memoized, guarded,
                    base_guarded, depth_guarded):
        for stmt in stmts:
            self._walk_node(stmt, node, qual, receiver, class_name,
                            shadowed, has_base, memoized, guarded,
                            base_guarded, depth_guarded)
            if isinstance(stmt, ast.Assert):
                base_guarded = True
            elif isinstance(stmt, ast.If) and any(
                    isinstance(s, _EXIT) for s in _own_nodes(stmt.body)):
                base_guarded = True

    def _walk_node(self, node_, node, qual, receiver, class_name,
                   shadowed, has_base, memoized, guarded,
                   base_guarded, depth_guarded):
        if isinstance(node_, _NESTED):
            return
        if isinstance(node_, ast.Call):
            verdict = _is_self_call(node_, node.name, receiver,
                                    class_name)
            if verdict is not None:
                self._classify(node_, verdict, node, qual, receiver,
                               class_name, shadowed, has_base,
                               memoized, guarded, base_guarded,
                               depth_guarded)
        if isinstance(node_, ast.If):
            self._walk_node(node_.test, node, qual, receiver,
                            class_name, shadowed, has_base, memoized,
                            guarded, base_guarded, depth_guarded)
            for branch in (node_.body, node_.orelse):
                self._walk_block(branch, node, qual, receiver,
                                 class_name, shadowed, has_base,
                                 memoized, True, base_guarded,
                                 depth_guarded)
            return
        if isinstance(node_, (ast.For, ast.AsyncFor, ast.While)):
            self._walk_node(node_.iter if isinstance(
                node_, (ast.For, ast.AsyncFor)) else node_.test,
                node, qual, receiver, class_name, shadowed, has_base,
                memoized, guarded, base_guarded, depth_guarded)
            self._walk_block(node_.body, node, qual, receiver,
                             class_name, shadowed, has_base, memoized,
                             True, base_guarded, depth_guarded)
            self._walk_block(node_.orelse, node, qual, receiver,
                             class_name, shadowed, has_base, memoized,
                             guarded, base_guarded, depth_guarded)
            return
        if isinstance(node_, ast.Try) or (
                hasattr(ast, "TryStar")
                and isinstance(node_, ast.TryStar)):
            catches = any(_handler_catches_recursion(h)
                          for h in node_.handlers)
            self._walk_block(node_.body, node, qual, receiver,
                             class_name, shadowed, has_base, memoized,
                             guarded, base_guarded,
                             depth_guarded or catches)
            for handler in node_.handlers:
                self._walk_block(handler.body, node, qual, receiver,
                                 class_name, shadowed, has_base,
                                 memoized, True, base_guarded,
                                 depth_guarded)
            self._walk_block(node_.orelse, node, qual, receiver,
                             class_name, shadowed, has_base, memoized,
                             guarded, base_guarded, depth_guarded)
            self._walk_block(node_.finalbody, node, qual, receiver,
                             class_name, shadowed, has_base, memoized,
                             guarded, base_guarded, depth_guarded)
            return
        if isinstance(node_, ast.IfExp):
            self._walk_node(node_.test, node, qual, receiver,
                            class_name, shadowed, has_base, memoized,
                            guarded, base_guarded, depth_guarded)
            for branch in (node_.body, node_.orelse):
                self._walk_node(branch, node, qual, receiver,
                                class_name, shadowed, has_base,
                                memoized, True, base_guarded,
                                depth_guarded)
            return
        if isinstance(node_, ast.BoolOp):
            for i, value in enumerate(node_.values):
                self._walk_node(value, node, qual, receiver,
                                class_name, shadowed, has_base,
                                memoized, guarded or i > 0,
                                base_guarded, depth_guarded)
            return
        if isinstance(node_, ast.Match):
            self._walk_node(node_.subject, node, qual, receiver,
                            class_name, shadowed, has_base, memoized,
                            guarded, base_guarded, depth_guarded)
            for case in node_.cases:
                self._walk_block(case.body, node, qual, receiver,
                                 class_name, shadowed, has_base,
                                 memoized, True, base_guarded,
                                 depth_guarded)
            return
        for child in ast.iter_child_nodes(node_):
            child_guarded = guarded or isinstance(
                node_, (ast.ListComp, ast.SetComp, ast.DictComp,
                        ast.GeneratorExp))
            self._walk_node(child, node, qual, receiver, class_name,
                            shadowed, has_base, memoized,
                            child_guarded, base_guarded,
                            depth_guarded)

    def _classify(self, call, verdict, node, qual, receiver,
                  class_name, shadowed, has_base, memoized, guarded,
                  base_guarded, depth_guarded):
        self.counts["sites"] += 1
        if verdict == "unknown" or shadowed:
            self.counts["unknown"] += 1
            return
        if depth_guarded:
            self.counts["safe"] += 1
            self.counts["recursion_error_guard"] += 1
            return
        rebound = _bound_names(node.body)
        if _identical_args(call, node, receiver, rebound):
            self._add("identical_args_self_recursion", call, qual)
            return
        if not guarded and not base_guarded:
            self._add("unguarded_self_recursion", call, qual)
            return
        if not has_base:
            self._add("no_base_case_self_recursion", call, qual)
            return
        self.counts["safe"] += 1
        if memoized:
            self.counts["memoized"] += 1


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
              "recursion_error_guard": 0, "memoized": 0,
              "functions": 0, "recursive_functions": 0,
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
