"""Mock patch-target ratchet: patches that cannot bite.

Pure stdlib over path->text, parse only. A ``unittest.mock.patch``
call is only as good as its target string and its fate: patch a name
the target module does not define and the test either raises at setup
or, with ``create=True``, silently invents the attribute while the
real code keeps calling the original. Build the patcher and never
enter/start/decorate with it and the mock is never applied at all --
the test passes against the unmocked code and proves nothing.

Finds, for proven ``patch`` provenance only (``unittest.mock`` /
``mock`` imports, aliases honoured):

- ``missing_patch_attribute``  target module is in the supplied tree
  but defines/imports no such attribute (and has no star import or
  module ``__getattr__`` that could supply it)
- ``patch_create_true``        ``create=True`` masks a missing or
  mistyped target instead of raising
- ``patch_never_applied``      patcher built as a bare statement or
  bound to a name that is never entered/started in the same scope
- ``duplicate_patch_target``   same target patched twice in one
  decorator stack or one ``with`` statement

Counted, never flagged: external targets (no module prefix in the
tree -- the tree may be partial), attributes supplied by definition,
import, assignment or submodule, decorator/with/start/enter fates,
handed-off patchers (returned, stored, passed on), ``patch.dict``.
Unknown counted, never guessed: unproven or shadowed ``patch``
names, dynamic target strings, ``patch.object`` on an unproven
receiver, star-import / ``__getattr__`` target modules, ambiguous
duplicate modules, parse errors. Unknowns block a clean verdict;
no patch sites at all is ``no_patch_sites``, never clean. Identity
is stable across line moves. Ratchet is tighten-only; a falling
total with a new site is a regression.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "missing_patch_attribute",
    "patch_create_true",
    "patch_never_applied",
    "duplicate_patch_target",
)


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    base = parts[-1]
    return ("tests" in parts or base.startswith("test_")
            or base.endswith("_test.py") or base == "conftest.py")


def _module_names(path):
    """Module names a path may be imported as (src/ layout included)."""
    p = path.replace("\\", "/")
    if not p.endswith(".py"):
        return []
    stem = p[:-3]
    if stem.endswith("/__init__"):
        stem = stem[:-len("/__init__")]
    elif stem == "__init__":
        return []
    parts = [x for x in stem.split("/") if x and x != "."]
    if not parts or not all(x.isidentifier() for x in parts):
        return []
    names = [".".join(parts)]
    if parts[0] == "src" and len(parts) > 1:
        names.append(".".join(parts[1:]))
    return names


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


class _ModuleInfo:
    __slots__ = ("defined", "star", "getattr")

    def __init__(self):
        self.defined = set()
        self.star = False
        self.getattr = False


def _collect_defined(tree):
    """Module-level names: defs, classes, assignments, imports.

    Descends through module-level if/try/with/for bodies (conditional
    definitions still define), never into function/class bodies.
    """
    info = _ModuleInfo()

    def visit_body(stmts):
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                info.defined.add(stmt.name)
                if stmt.name == "__getattr__":
                    info.getattr = True
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    info.defined.add(alias.asname
                                     or alias.name.split(".")[0])
            elif isinstance(stmt, ast.ImportFrom):
                for alias in stmt.names:
                    if alias.name == "*":
                        info.star = True
                    else:
                        info.defined.add(alias.asname or alias.name)
            elif isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    info.defined.update(_target_names(tgt))
                if any(isinstance(t, ast.Name) and t.id == "__all__"
                       for t in stmt.targets) \
                        and isinstance(stmt.value, (ast.List, ast.Tuple)):
                    for elt in stmt.value.elts:
                        if isinstance(elt, ast.Constant) \
                                and isinstance(elt.value, str):
                            info.defined.add(elt.value)
            elif isinstance(stmt, ast.AnnAssign):
                info.defined.update(_target_names(stmt.target))
            elif isinstance(stmt, ast.AugAssign):
                info.defined.update(_target_names(stmt.target))
            elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor,
                                   ast.While)):
                if isinstance(stmt, (ast.For, ast.AsyncFor)):
                    info.defined.update(_target_names(stmt.target))
                visit_body(stmt.body)
                visit_body(stmt.orelse)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    if item.optional_vars is not None:
                        info.defined.update(
                            _target_names(item.optional_vars))
                visit_body(stmt.body)
            elif isinstance(stmt, ast.Try) or \
                    (hasattr(ast, "TryStar")
                     and isinstance(stmt, ast.TryStar)):
                visit_body(stmt.body)
                for handler in stmt.handlers:
                    if handler.name:
                        info.defined.add(handler.name)
                    visit_body(handler.body)
                visit_body(stmt.orelse)
                visit_body(stmt.finalbody)

    visit_body(tree.body)
    return info


class _Scanner(ast.NodeVisitor):
    def __init__(self, path, tree, modules, ambiguous):
        self.path = path
        self.tree = tree
        self.modules = modules          # name -> _ModuleInfo
        self.ambiguous = ambiguous      # module names defined twice
        self.qual = []
        self.scope_params = []          # list[set[str]]
        self.findings = []
        self.counts = {"patch_calls": 0, "applied": 0, "safe": 0,
                       "external": 0, "handed_off": 0, "unknown": 0,
                       "deep_target": 0, "patch_dict": 0}
        self.parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self.patch_names = set()        # proven patch callable names
        self.mock_modules = set()       # proven mock module aliases
        self.module_aliases = {}        # local name -> dotted module
        self.shadowed = set()
        self._provenance(tree)

    # -- provenance -------------------------------------------------
    def _provenance(self, tree):
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom):
                mod = stmt.module or ""
                for alias in stmt.names:
                    local = alias.asname or alias.name
                    if mod in ("unittest.mock", "mock") \
                            and alias.name == "patch":
                        self.patch_names.add(local)
                    elif mod == "unittest" and alias.name == "mock":
                        self.mock_modules.add(local)
                    elif stmt.level == 0 and mod:
                        self.module_aliases[local] = \
                            f"{mod}.{alias.name}" if not alias.asname \
                            else f"{mod}.{alias.name}"
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name in ("unittest.mock", "mock"):
                        self.mock_modules.add(
                            alias.asname or alias.name.split(".")[0])
                        if not alias.asname and alias.name == "unittest.mock":
                            self.mock_modules.add("unittest")
                    else:
                        local = alias.asname or alias.name.split(".")[0]
                        self.module_aliases[local] = \
                            alias.name if alias.asname else local
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                if stmt.name in self.patch_names | self.mock_modules:
                    self.shadowed.add(stmt.name)
            elif isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    for name in _target_names(tgt):
                        if name in self.patch_names | self.mock_modules:
                            self.shadowed.add(name)

    def _is_shadowed(self, name):
        if name in self.shadowed:
            return True
        return any(name in params for params in self.scope_params)

    def _patch_kind(self, func):
        """Return 'patch'/'object'/'multiple'/'dict'/None/'unknown'."""
        # patch(...) / patch.object(...) via proven name
        node, attrs = func, []
        while isinstance(node, ast.Attribute):
            attrs.append(node.attr)
            node = node.value
        attrs.reverse()
        if isinstance(node, ast.Name):
            if node.id in self.patch_names and not self._is_shadowed(node.id):
                if not attrs:
                    return "patch"
                if len(attrs) == 1 and attrs[0] in ("object", "multiple",
                                                    "dict"):
                    return attrs[0]
                return None
            if node.id in self.mock_modules \
                    and not self._is_shadowed(node.id):
                # mock.patch / unittest.mock.patch (+ .object etc.)
                rest = attrs[1:] if attrs[:1] == ["mock"] else attrs
                if rest[:1] == ["patch"]:
                    if len(rest) == 1:
                        return "patch"
                    if len(rest) == 2 and rest[1] in ("object", "multiple",
                                                      "dict"):
                        return rest[1]
                return None
            if node.id == "patch" or attrs[:1] == ["patch"]:
                return "unknown"    # looks like patch, unproven/shadowed
        return None

    # -- findings ---------------------------------------------------
    def _add(self, kind, node, detail):
        qual = ".".join(self.qual) or "<module>"
        identity = (f"{self.path}:{qual}:{kind}:{_digest(detail)}")
        self.findings.append({
            "kind": kind, "path": self.path, "qualname": qual,
            "line": getattr(node, "lineno", 0), "detail": detail,
            "identity": identity})

    def _create_true(self, node):
        for kw in node.keywords:
            if kw.arg == "create":
                if isinstance(kw.value, ast.Constant):
                    return bool(kw.value.value)
                return None     # dynamic create: unknown
        return False

    def _check_target(self, node, target):
        """Resolve a dotted target string against the module map."""
        parts = target.split(".")
        if not all(p.isidentifier() for p in parts):
            self.counts["unknown"] += 1
            return
        create = self._create_true(node)
        if create is None:
            self.counts["unknown"] += 1
            return
        if create:
            self._add("patch_create_true", node,
                      f"create=True on patch({target!r}) masks a "
                      "missing/mistyped target")
            return
        for cut in range(len(parts) - 1, 0, -1):
            mod = ".".join(parts[:cut])
            if mod in self.ambiguous:
                self.counts["unknown"] += 1
                return
            info = self.modules.get(mod)
            if info is None:
                continue
            attr = parts[cut]
            if len(parts) > cut + 1:
                self.counts["deep_target"] += 1
            if attr in info.defined:
                self.counts["safe"] += 1
            elif info.star or info.getattr:
                self.counts["unknown"] += 1
            else:
                self._add("missing_patch_attribute", node,
                          f"patch({target!r}): {mod} defines no {attr!r}")
            return
        # No module prefix in tree: external or partial tree.
        if ".".join(parts) in self.modules:
            self.counts["unknown"] += 1   # patching a whole module
        else:
            self.counts["external"] += 1

    def _check_object(self, node):
        if len(node.args) < 2 or not isinstance(node.args[1], ast.Constant) \
                or not isinstance(node.args[1].value, str):
            self.counts["unknown"] += 1
            return
        attr = node.args[1].value
        create = self._create_true(node)
        if create is None:
            self.counts["unknown"] += 1
            return
        if create:
            self._add("patch_create_true", node,
                      f"create=True on patch.object(..., {attr!r})")
            return
        # Resolve receiver to a dotted module via import aliases.
        recv, attrs = node.args[0], []
        while isinstance(recv, ast.Attribute):
            attrs.append(recv.attr)
            recv = recv.value
        attrs.reverse()
        if not isinstance(recv, ast.Name) \
                or recv.id not in self.module_aliases \
                or self._is_shadowed(recv.id):
            self.counts["unknown"] += 1
            return
        mod = ".".join([self.module_aliases[recv.id]] + attrs)
        if mod in self.ambiguous:
            self.counts["unknown"] += 1
            return
        info = self.modules.get(mod)
        if info is None:
            self.counts["external"] += 1
        elif attr in info.defined:
            self.counts["safe"] += 1
        elif info.star or info.getattr:
            self.counts["unknown"] += 1
        else:
            self._add("missing_patch_attribute", node,
                      f"patch.object({mod}, {attr!r}): "
                      f"{mod} defines no {attr!r}")

    # -- fate -------------------------------------------------------
    def _fate(self, node):
        """applied / handed_off / never / unknown for a patcher call."""
        parent = self.parents.get(node)
        if parent is None:
            return "unknown"
        if isinstance(parent, ast.Attribute) and parent.value is node \
                and parent.attr in ("start", "__enter__"):
            return "applied"
        if isinstance(parent, ast.withitem) \
                and parent.context_expr is node:
            return "applied"
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)) \
                and node in parent.decorator_list:
            return "applied"
        if isinstance(parent, ast.Expr):
            return "never"
        if isinstance(parent, ast.Assign) and parent.value is node \
                and len(parent.targets) == 1 \
                and isinstance(parent.targets[0], ast.Name):
            return self._bound_fate(parent.targets[0].id, parent)
        if isinstance(parent, ast.AnnAssign) and parent.value is node \
                and isinstance(parent.target, ast.Name):
            return self._bound_fate(parent.target.id, parent)
        if isinstance(parent, (ast.Return, ast.Yield, ast.YieldFrom,
                               ast.Call, ast.keyword, ast.List, ast.Tuple,
                               ast.Set, ast.Dict, ast.Starred)):
            return "handed_off"
        if isinstance(parent, ast.Assign) and parent.value is node:
            return "handed_off"     # attribute/subscript store
        return "unknown"

    def _bound_fate(self, name, assign_node):
        # Search the enclosing scope (or module) for uses of the name.
        scope = assign_node
        while scope is not None and not isinstance(
                scope, (ast.FunctionDef, ast.AsyncFunctionDef,
                        ast.ClassDef, ast.Module)):
            scope = self.parents.get(scope)
        root = scope if scope is not None else self.tree
        applied = handed = False
        for node in ast.walk(root):
            if node is assign_node:
                continue
            # Do not descend into nested scopes that rebind the name:
            # walk cannot prune, so check parameter shadowing cheaply.
            if isinstance(node, ast.Attribute) and node.attr in (
                    "start", "__enter__") \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id == name:
                applied = True
            elif isinstance(node, ast.withitem) \
                    and isinstance(node.context_expr, ast.Name) \
                    and node.context_expr.id == name:
                applied = True
            elif isinstance(node, ast.Name) and node.id == name \
                    and isinstance(node.ctx, ast.Load):
                par = self.parents.get(node)
                if isinstance(par, (ast.Return, ast.Call, ast.keyword,
                                    ast.List, ast.Tuple, ast.Dict,
                                    ast.Assign, ast.AnnAssign)):
                    # addCleanup(p.stop) reaches here via Attribute;
                    # a bare load passed on is a hand-off.
                    handed = True
                elif isinstance(par, ast.Attribute) and par.attr == "stop":
                    handed = True   # cleanup registered elsewhere
        if applied:
            return "applied"
        if handed:
            return "handed_off"
        return "never"

    # -- visit ------------------------------------------------------
    def _handle_call(self, node):
        kind = self._patch_kind(node.func)
        if kind is None:
            return
        self.counts["patch_calls"] += 1
        if kind == "unknown":
            self.counts["unknown"] += 1
            return
        if kind == "dict":
            self.counts["patch_dict"] += 1
            self.counts["safe"] += 1
        elif kind == "object":
            self._check_object(node)
        elif kind == "multiple":
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                base = node.args[0].value
                attrs = [kw.arg for kw in node.keywords if kw.arg]
                if attrs:
                    for attr in attrs:
                        self._check_target(node, f"{base}.{attr}")
                else:
                    self.counts["unknown"] += 1
            else:
                self.counts["unknown"] += 1
        else:   # patch
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                self._check_target(node, node.args[0].value)
            else:
                self.counts["unknown"] += 1
        fate = self._fate(node)
        if fate == "applied":
            self.counts["applied"] += 1
        elif fate == "handed_off":
            self.counts["handed_off"] += 1
        elif fate == "never":
            target = ""
            if node.args and isinstance(node.args[0], ast.Constant):
                target = str(node.args[0].value)
            self._add("patch_never_applied", node,
                      f"patcher for {target!r} built but never "
                      "entered/started/decorated")
        else:
            self.counts["unknown"] += 1

    def _duplicate_targets(self, calls):
        seen = {}
        for node in calls:
            if self._patch_kind(node.func) != "patch":
                continue
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                target = node.args[0].value
                if target in seen:
                    self._add("duplicate_patch_target", node,
                              f"{target!r} patched twice in one stack")
                seen[target] = node

    def visit_Call(self, node):
        self._handle_call(node)
        self.generic_visit(node)

    def _visit_scoped(self, node):
        self._duplicate_targets(
            [d for d in node.decorator_list if isinstance(d, ast.Call)])
        params = set()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for arg in (list(args.posonlyargs) + list(args.args)
                        + list(args.kwonlyargs)):
                params.add(arg.arg)
            if args.vararg:
                params.add(args.vararg.arg)
            if args.kwarg:
                params.add(args.kwarg.arg)
        self.qual.append(node.name)
        self.scope_params.append(params)
        self.generic_visit(node)
        self.scope_params.pop()
        self.qual.pop()

    visit_FunctionDef = _visit_scoped
    visit_AsyncFunctionDef = _visit_scoped
    visit_ClassDef = _visit_scoped

    def _visit_with(self, node):
        self._duplicate_targets(
            [item.context_expr for item in node.items
             if isinstance(item.context_expr, ast.Call)])
        self.generic_visit(node)

    visit_With = _visit_with
    visit_AsyncWith = _visit_with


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
    counts = {"patch_calls": 0, "applied": 0, "safe": 0, "external": 0,
              "handed_off": 0, "unknown": 0, "deep_target": 0,
              "patch_dict": 0, "exempt_tests": 0, "excluded": 0,
              "files": 0, "modules": 0}
    trees = {}
    for path in sorted(sources):
        try:
            trees[path] = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            counts["unknown"] += 1
    # Module map from every parsed file, exempt or not: definitions
    # are evidence even when a file's own patch calls are exempt.
    modules, ambiguous = {}, set()
    for path in sorted(trees):
        info = _collect_defined(trees[path])
        for name in _module_names(path):
            if name in modules:
                ambiguous.add(name)
            else:
                modules[name] = info
    # Submodules are attributes of their package.
    for name in list(modules):
        if "." in name:
            parent, _, child = name.rpartition(".")
            if parent in modules:
                modules[parent].defined.add(child)
    counts["modules"] = len(modules)
    findings, used_exclusions = [], set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        tree = trees.get(path)
        if tree is None:
            continue
        scanner = _Scanner(path, tree, modules, ambiguous)
        scanner.visit(tree)
        for key, value in scanner.counts.items():
            counts[key] += value
        # Disambiguate identical identities (same kind/target/qualname)
        # by occurrence order so the ratchet counts each site.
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
    elif counts["patch_calls"] == 0 and counts["unknown"] == 0 \
            and counts["exempt_tests"] == 0:
        status = "no_patch_sites"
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
                                "no_patch_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
