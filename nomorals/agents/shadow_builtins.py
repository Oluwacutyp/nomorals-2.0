"""Builtin-shadow ratchet: names that quietly replace the language.

Pure stdlib over path->text, parse only. Binding a builtin name
(``list``, ``type``, ``id``, ``input``, ``Exception`` ...) in module,
function, lambda, or comprehension scope makes every later bare use
in that scope mean the local object instead of the builtin -- and
the failure surfaces far from the binding, usually as a confusing
``TypeError`` when someone calls the shadowed name as the builtin.
Ruff's selected families here (E/F/W/I/B/UP/SIM) include no A
(builtin-shadowing) family, and no neighbouring organ inventories
these bindings.

Finds:
- ``shadow_definition``  ``def``/``class``/type-parameter named as a
  builtin in module or function scope
- ``shadow_parameter``   parameter (incl. lambda, *args, **kwargs)
  named as a builtin
- ``shadow_binding``     assignment / walrus / for / with / except /
  comprehension / match-capture target named as a builtin
- ``shadow_import``      import binding a builtin name to something
  other than that builtin itself

Counted safe, never flagged: class-body attributes and methods
(``class C: list = []`` does not shadow bare ``list`` in methods),
keyword-argument names, attribute names, dict keys, ``del`` of a
shadow, and re-exporting the builtin itself
(``from builtins import list``). Unknown counted, never guessed:
star imports (may bind any builtin), ``exec``/``eval`` calls,
subscript assignment through ``globals()``/``locals()``/``vars()``,
``global``/``nonlocal`` declarations of builtin names (the binding
site elsewhere decides), parse errors. Unknowns block a clean
verdict; no bindings at all is ``no_bindings``, never clean.
Identity is stable across line moves. Ratchet is tighten-only; a
falling total with a new site is a regression.
"""
from __future__ import annotations

import ast
import builtins

__all__ = ["scan", "ratchet", "KINDS", "BUILTINS"]

KINDS = (
    "shadow_definition",
    "shadow_parameter",
    "shadow_binding",
    "shadow_import",
)

BUILTINS = frozenset(
    name for name in dir(builtins) if not name.startswith("_"))


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    base = parts[-1]
    return ("tests" in parts or base.startswith("test_")
            or base.endswith("_test.py") or base == "conftest.py")


def _target_names(node):
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        out = []
        for elt in node.elts:
            out.extend(_target_names(elt))
        return out
    if isinstance(node, ast.Starred):
        return _target_names(node.value)
    return []


class _Scanner(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.findings = []
        self.counts = {"bindings": 0, "safe": 0, "unknown": 0}
        # (kind, qualname-part) stack; kind in module/function/class/
        # lambda/comprehension
        self.scopes = [("module", "<module>")]

    @property
    def qualname(self):
        return ".".join(part for _, part in self.scopes[1:]) or "<module>"

    @property
    def in_class_body(self):
        return self.scopes[-1][0] == "class"

    def _bind(self, name, kind, node, safe=False):
        self.counts["bindings"] += 1
        if safe or name not in BUILTINS:
            self.counts["safe"] += 1
            return
        self.findings.append({
            "kind": kind,
            "name": name,
            "path": self.path,
            "line": getattr(node, "lineno", 0),
            "identity": f"{self.path}:{self.qualname}:{kind}:{name}",
        })

    def _bind_targets(self, targets, kind="shadow_binding"):
        for tgt in targets:
            for name in _target_names(tgt):
                self._bind(name, kind, tgt, safe=self.in_class_body)
            # Attribute/subscript targets bind no bare name, but their
            # sub-expressions may contain walrus bindings.
            self._visit_target_exprs(tgt)

    def _visit_target_exprs(self, tgt):
        if isinstance(tgt, ast.Subscript):
            self.visit(tgt.value)
            self.visit(tgt.slice)
            if isinstance(tgt.value, ast.Call) and isinstance(
                    tgt.value.func, ast.Name) and tgt.value.func.id in (
                    "globals", "locals", "vars"):
                self.counts["unknown"] += 1
        elif isinstance(tgt, ast.Attribute):
            self.visit(tgt.value)
        elif isinstance(tgt, (ast.Tuple, ast.List)):
            for elt in tgt.elts:
                self._visit_target_exprs(elt)
        elif isinstance(tgt, ast.Starred):
            self._visit_target_exprs(tgt.value)

    # -- definitions -------------------------------------------------
    def _function(self, node):
        self._bind(node.name, "shadow_definition", node,
                   safe=self.in_class_body)
        for dec in node.decorator_list:
            self.visit(dec)
        for tp in getattr(node, "type_params", []):
            self._bind(tp.name, "shadow_definition", tp)
        # Defaults/annotations evaluate in the enclosing scope.
        for default in node.args.defaults + [
                d for d in node.args.kw_defaults if d is not None]:
            self.visit(default)
        self.scopes.append(("function", node.name))
        self._params(node.args)
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_Lambda(self, node):
        for default in node.args.defaults + [
                d for d in node.args.kw_defaults if d is not None]:
            self.visit(default)
        self.scopes.append(("lambda", "<lambda>"))
        self._params(node.args)
        self.visit(node.body)
        self.scopes.pop()

    def _params(self, args):
        params = list(args.posonlyargs) + list(args.args) + \
            list(args.kwonlyargs)
        if args.vararg:
            params.append(args.vararg)
        if args.kwarg:
            params.append(args.kwarg)
        for param in params:
            self._bind(param.arg, "shadow_parameter", param)

    def visit_ClassDef(self, node):
        self._bind(node.name, "shadow_definition", node,
                   safe=self.in_class_body)
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)
        for tp in getattr(node, "type_params", []):
            self._bind(tp.name, "shadow_definition", tp)
        self.scopes.append(("class", node.name))
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    # -- bindings ----------------------------------------------------
    def visit_Assign(self, node):
        self.visit(node.value)
        self._bind_targets(node.targets)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.visit(node.value)
        self._bind_targets([node.target])

    def visit_AugAssign(self, node):
        self.visit(node.value)
        self._bind_targets([node.target])

    def visit_NamedExpr(self, node):
        self.visit(node.value)
        # A walrus in a comprehension inside a class body binds in the
        # class scope (PEP 572); that fate is not guessed here.
        if self.scopes[-1][0] == "comprehension" and any(
                kind == "class" for kind, _ in self.scopes):
            self.counts["bindings"] += 1
            if node.target.id in BUILTINS:
                self.counts["unknown"] += 1
            else:
                self.counts["safe"] += 1
            return
        self._bind(node.target.id, "shadow_binding", node.target,
                   safe=self.in_class_body)

    def _for(self, node):
        self.visit(node.iter)
        self._bind_targets([node.target])
        for stmt in node.body + node.orelse:
            self.visit(stmt)

    visit_For = _for
    visit_AsyncFor = _for

    def _with(self, node):
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self._bind_targets([item.optional_vars])
        for stmt in node.body:
            self.visit(stmt)

    visit_With = _with
    visit_AsyncWith = _with

    def visit_ExceptHandler(self, node):
        if node.type is not None:
            self.visit(node.type)
        if node.name:
            self._bind(node.name, "shadow_binding", node,
                       safe=self.in_class_body)
        for stmt in node.body:
            self.visit(stmt)

    def _comprehension(self, node, elts):
        self.scopes.append(("comprehension", "<comp>"))
        for gen in node.generators:
            self.visit(gen.iter)
            self._bind_targets([gen.target])
            for cond in gen.ifs:
                self.visit(cond)
        for elt in elts:
            self.visit(elt)
        self.scopes.pop()

    def visit_ListComp(self, node):
        self._comprehension(node, [node.elt])

    def visit_SetComp(self, node):
        self._comprehension(node, [node.elt])

    def visit_GeneratorExp(self, node):
        self._comprehension(node, [node.elt])

    def visit_DictComp(self, node):
        self._comprehension(node, [node.key, node.value])

    def visit_MatchAs(self, node):
        if node.pattern is not None:
            self.visit(node.pattern)
        if node.name:
            self._bind(node.name, "shadow_binding", node,
                       safe=self.in_class_body)

    def visit_MatchStar(self, node):
        if node.name:
            self._bind(node.name, "shadow_binding", node,
                       safe=self.in_class_body)

    def visit_MatchMapping(self, node):
        for pat in node.patterns:
            self.visit(pat)
        if node.rest:
            self._bind(node.rest, "shadow_binding", node,
                       safe=self.in_class_body)

    # -- imports -----------------------------------------------------
    def visit_Import(self, node):
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            self._bind(bound, "shadow_import", node,
                       safe=self.in_class_body)

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name == "*":
                self.counts["unknown"] += 1
                continue
            bound = alias.asname or alias.name
            # Re-exporting the builtin itself binds the same object.
            reexport = node.module in ("builtins", "__builtin__") \
                and bound == alias.name
            self._bind(bound, "shadow_import", node,
                       safe=self.in_class_body or reexport)

    # -- declarations / dynamic --------------------------------------
    def _declare(self, node):
        for name in node.names:
            if name in BUILTINS:
                self.counts["unknown"] += 1

    visit_Global = _declare
    visit_Nonlocal = _declare

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id in (
                "exec", "eval"):
            self.counts["unknown"] += 1
        self.generic_visit(node)

    def visit_Delete(self, node):
        for tgt in node.targets:
            for name in _target_names(tgt):
                self.counts["bindings"] += 1
                self.counts["safe"] += 1
            self._visit_target_exprs(tgt)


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
    counts = {"bindings": 0, "safe": 0, "unknown": 0,
              "exempt_tests": 0, "excluded": 0, "files": 0}
    findings, used_exclusions = [], set()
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
        scanner = _Scanner(path)
        scanner.visit(tree)
        for key, value in scanner.counts.items():
            counts[key] += value
        seen = {}
        for finding in sorted(scanner.findings,
                              key=lambda f: (f["line"], f["identity"])):
            base = finding["identity"]
            seen[base] = seen.get(base, 0) + 1
            if seen[base] > 1:
                finding = dict(finding,
                               identity=f"{base}#{seen[base]}")
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)
    findings.sort(key=lambda f: f["identity"])
    by_kind = {}
    for finding in findings:
        by_kind[finding["kind"]] = by_kind.get(finding["kind"], 0) + 1
    if counts["files"] == 0:
        status = "unknown"
    elif counts["bindings"] == 0 and counts["unknown"] == 0 \
            and counts["exempt_tests"] == 0:
        status = "no_bindings"
    elif findings:
        status = "findings"
    elif counts["unknown"] or counts["exempt_tests"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings, "by_kind": by_kind,
            "counts": counts,
            "unused_exclusions": sorted(excluded - used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_bindings"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
