"""Import-cycle ratchet (Workshop 48).

Same-layer peers may import each other, so the layering gate (which
only forbids importing *upward*) cannot see a cycle inside one layer,
and ``tools/import_graph`` builds the graph only to select tests — it
never asks whether the graph cycles.  A top-level cycle is the shape
that breaks at import time with a partially-initialised module, and it
usually arrives one innocent edge at a time.

Pure stdlib over ``path -> text``; target code is parsed, never
imported or executed.  Edges are classified by *when* they run:

- ``top`` — module/class level, unconditional (including a literal
  ``importlib.import_module`` / ``__import__`` at that level).  A
  strongly-connected component (SCC) of these is ``top_level_cycle``;
  a module importing itself at top level is ``self_import``.
- ``conditional`` — top level inside ``try`` whose handlers catch
  ``ImportError``/``ModuleNotFoundError``/``Exception``.  It still runs
  at load, so an SCC that needs a conditional edge is
  ``conditional_cycle``, named separately from the unconditional kind.
- Counted in the denominator, never flagged: ``deferred`` edges
  (inside a function — the deliberate cycle-breaker), ``type_only``
  edges (under ``if TYPE_CHECKING``), external imports, and cycles
  that only close through deferred/type-only edges (reported as
  ``broken_cycles`` so the breaker pattern stays visible, not red).

Unknown counted, never guessed: unparseable files, duplicate module
names from two paths, non-literal dynamic imports, relative imports
that climb past the top package, and non-Python paths.  Identities are
``kind:member+member`` over the sorted SCC members (stable across line
moves and edge additions inside the component) so a baseline ratchets
tighten-only.
"""

from __future__ import annotations

import ast
from collections import Counter

__all__ = ["scan_import_cycles", "check_ratchet", "KINDS"]

KINDS = ("top_level_cycle", "conditional_cycle", "self_import")

_IMPORT_ERRORS = {"ImportError", "ModuleNotFoundError", "Exception",
                  "BaseException"}


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts[:-1] or name.startswith("test_") \
        or name.endswith("_test.py")


def _module_name(path: str):
    """Dotted module for a path, or None if not a Python module path."""
    p = path.replace("\\", "/").lstrip("./")
    if not p.endswith(".py"):
        return None
    parts = [seg for seg in p[:-3].split("/") if seg]
    if not parts:
        return None
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(seg.isidentifier() for seg in parts):
        return None
    return ".".join(parts)


def _resolve_known(name: str, known: set):
    """Longest known-module prefix of ``name`` (or None)."""
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        cand = ".".join(parts[:i])
        if cand in known:
            return cand
    return None


def _is_type_checking(test) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or \
        (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def _handler_catches_import(handlers) -> bool:
    for h in handlers:
        if h.type is None:
            return True
        names = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
        for n in names:
            name = n.id if isinstance(n, ast.Name) else getattr(n, "attr", "")
            if name in _IMPORT_ERRORS:
                return True
    return False


def _dynamic_target(node):
    """Literal module string of import_module/__import__, else sentinel."""
    if not isinstance(node, ast.Call) or not node.args:
        return None
    func = node.func
    is_dyn = (isinstance(func, ast.Name) and func.id == "__import__") or \
        (isinstance(func, ast.Attribute) and func.attr == "import_module")
    if not is_dyn:
        return None
    arg = node.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    return ""  # dynamic but unprovable


class _EdgeCollector(ast.NodeVisitor):
    """Collect (target_name, edge_class, line) plus unknown reasons."""

    def __init__(self, package: str):
        self.package = package
        self.raw = []       # (dotted name as written/resolved, class, line)
        self.unknown = []   # reasons
        self._deferred = 0
        self._type_only = 0
        self._conditional = 0

    def _edge_class(self) -> str:
        if self._type_only:
            return "type_only"
        if self._deferred:
            return "deferred"
        if self._conditional:
            return "conditional"
        return "top"

    def _relative_base(self, level: int):
        parts = self.package.split(".") if self.package else []
        if level - 1 > len(parts):
            return None
        base = parts[:len(parts) - (level - 1)] if level > 1 else parts
        return ".".join(base)

    def visit_Import(self, node):
        for alias in node.names:
            self.raw.append((alias.name, self._edge_class(), node.lineno))

    def visit_ImportFrom(self, node):
        if node.level:
            base = self._relative_base(node.level)
            if base is None:
                self.unknown.append("relative_import_past_top")
                return
            prefix = ".".join(x for x in (base, node.module or "") if x)
        else:
            prefix = node.module or ""
        if not prefix:
            self.unknown.append("relative_import_past_top")
            return
        # `from pkg import sub` may name a submodule; record both the
        # submodule candidate and let resolution fall back to prefix.
        for alias in node.names:
            if alias.name == "*":
                self.raw.append((prefix, self._edge_class(), node.lineno))
            else:
                self.raw.append((f"{prefix}.{alias.name}",
                                 self._edge_class(), node.lineno))

    def visit_Call(self, node):
        target = _dynamic_target(node)
        if target == "":
            self.unknown.append("dynamic_import_unproven")
        elif target:
            self.raw.append((target, self._edge_class(), node.lineno))
        self.generic_visit(node)

    def _visit_function(self, node):
        self._deferred += 1
        self.generic_visit(node)
        self._deferred -= 1

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function
    visit_Lambda = _visit_function

    def visit_If(self, node):
        if _is_type_checking(node.test):
            self._type_only += 1
            for stmt in node.body:
                self.visit(stmt)
            self._type_only -= 1
            for stmt in node.orelse:
                self.visit(stmt)
        else:
            self.generic_visit(node)

    def visit_Try(self, node):
        if _handler_catches_import(node.handlers) and not self._deferred:
            self._conditional += 1
            for stmt in node.body:
                self.visit(stmt)
            self._conditional -= 1
            for stmt in node.handlers + node.orelse + node.finalbody:
                self.visit(stmt)
        else:
            self.generic_visit(node)

    visit_TryStar = visit_Try


def _sccs(nodes, edges):
    """Tarjan SCCs, iterative (a repo-scale chain must not blow the
    Python stack).  edges: dict node -> set(node).  Deterministic."""
    index, low, on_stack, stack, result = {}, {}, set(), [], []
    counter = 0
    for root in sorted(nodes):
        if root in index:
            continue
        work = [(root, iter(sorted(edges.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            v, it = work[-1]
            advanced = False
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    work.append((w, iter(sorted(edges.get(w, ())))))
                    advanced = True
                    break
                if w in on_stack:
                    low[v] = min(low[v], index[w])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                result.append(sorted(comp))
    return result


def scan_import_cycles(sources, *, exempt_tests=False, exclusions=()):
    """Scan ``{path: text}`` for import cycles among the given modules.

    Verdicts: ``bad_input`` / ``no_sources`` / ``unknown`` (parse or
    resolution unknowns block clean) / ``no_modules`` (never clean) /
    ``cyclic`` / ``acyclic``.
    """
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"ok": False, "verdict": "bad_input", "sites": [],
                "detail": "sources must be a dict of path -> text"}
    if isinstance(exclusions, str) or not hasattr(exclusions, "__iter__"):
        return {"ok": False, "verdict": "bad_input", "sites": [],
                "detail": "exclusions must be an iterable of paths"}
    exclusions = list(exclusions)
    if any(not isinstance(e, str) for e in exclusions):
        return {"ok": False, "verdict": "bad_input", "sites": [],
                "detail": "exclusions must be paths (strings)"}
    if not sources:
        return {"ok": False, "verdict": "no_sources", "sites": [],
                "detail": "no sources supplied; absence of input is not clean"}

    excluded = set(exclusions)
    exempt, unknown = [], []
    module_path = {}
    for path in sorted(sources):
        if path in excluded or (exempt_tests and _is_test_path(path)):
            exempt.append(path)
            continue
        mod = _module_name(path)
        if mod is None:
            unknown.append({"path": path, "reason": "not_a_module_path"})
            continue
        if mod in module_path:
            unknown.append({"path": path, "reason": "duplicate_module",
                            "module": mod,
                            "other": module_path[mod]})
            continue
        module_path[mod] = path
    known = set(module_path)

    edge_counts = Counter()
    external = 0
    graphs = {cls: {m: set() for m in known}
              for cls in ("top", "conditional", "deferred", "type_only")}
    edge_lines = {}
    for mod in sorted(known):
        path = module_path[mod]
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError) as exc:
            unknown.append({"path": path, "reason": "parse_error",
                            "detail": str(exc)[:120]})
            continue
        is_init = path.replace("\\", "/").endswith("__init__.py")
        package = mod if is_init else mod.rpartition(".")[0]
        collector = _EdgeCollector(package)
        collector.visit(tree)
        for reason in collector.unknown:
            unknown.append({"path": path, "reason": reason})
        for name, cls, line in collector.raw:
            target = _resolve_known(name, known)
            if target is None:
                external += 1
                continue
            edge_counts[cls] += 1
            graphs[cls][mod].add(target)
            edge_lines.setdefault((mod, target, cls), line)

    def merged(*classes):
        g = {m: set() for m in known}
        for cls in classes:
            for src, dsts in graphs[cls].items():
                g[src] |= dsts
        return g

    sites = []
    top_sccs = [c for c in _sccs(known, graphs["top"]) if len(c) > 1]
    top_members = {frozenset(c) for c in top_sccs}
    for comp in top_sccs:
        sites.append({"identity": "top_level_cycle:" + "+".join(comp),
                      "kind": "top_level_cycle", "members": comp,
                      "edges": sorted(
                          f"{s}->{d}" for s in comp
                          for d in graphs["top"][s] if d in comp)})
    for mod in sorted(known):
        if mod in graphs["top"][mod]:
            sites.append({"identity": f"self_import:{mod}",
                          "kind": "self_import", "members": [mod],
                          "edges": [f"{mod}->{mod}"]})
    cond_graph = merged("top", "conditional")
    for comp in _sccs(known, cond_graph):
        if len(comp) > 1 and frozenset(comp) not in top_members:
            sites.append({"identity": "conditional_cycle:" + "+".join(comp),
                          "kind": "conditional_cycle", "members": comp,
                          "edges": sorted(
                              f"{s}->{d}" for s in comp
                              for d in cond_graph[s] if d in comp)})
    flagged = {frozenset(s["members"]) for s in sites}
    all_graph = merged("top", "conditional", "deferred", "type_only")
    broken = [comp for comp in _sccs(known, all_graph)
              if len(comp) > 1 and frozenset(comp) not in flagged]

    sites.sort(key=lambda s: s["identity"])
    by_kind = dict(Counter(s["kind"] for s in sites))
    unused = sorted(excluded - set(exempt))
    base = {"sites": sites, "by_kind": by_kind, "modules": len(known),
            "broken_cycles": broken, "unknown": unknown,
            "exempt": sorted(exempt), "unused_exclusions": unused,
            "denominator": {"modules": len(known),
                            "edges": dict(edge_counts),
                            "external_imports": external,
                            "unknown": len(unknown),
                            "exempt_files": len(exempt)}}
    if not known:
        verdict = "unknown" if (exempt or unknown) else "no_modules"
        return {"ok": False, "verdict": verdict, **base,
                "detail": "no modules scanned; empty is never clean"}
    if sites:
        return {"ok": False, "verdict": "cyclic", **base,
                "detail": f"{len(sites)} import-cycle site(s) across "
                          f"{len(known)} module(s)"}
    if unknown:
        return {"ok": False, "verdict": "unknown", **base,
                "detail": "no cycles found, but unknowns remain; not clean"}
    return {"ok": True, "verdict": "acyclic", **base,
            "detail": f"no top-level import cycle across {len(known)} "
                      f"module(s); {len(broken)} deferred/type-only "
                      f"cycle(s) counted, not flagged"}


def check_ratchet(baseline, scan):
    """Tighten-only ratchet: new identities regress even if total falls."""
    if isinstance(baseline, dict):
        baseline = baseline.get("identities")
    if (not isinstance(baseline, (list, tuple, set))
            or any(not isinstance(b, str) for b in baseline)):
        return {"ok": False, "verdict": "bad_input",
                "detail": "baseline must be a list of identities or "
                          "{'identities': [...]}"}
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"ok": False, "verdict": "bad_input",
                "detail": "scan must be a scan_import_cycles result"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources",
                               "no_modules"):
        return {"ok": False, "verdict": "unknown",
                "detail": "an unknown/empty scan cannot pass a ratchet"}
    base_set = set(baseline)
    current = {s["identity"] for s in scan["sites"]}
    new = sorted(current - base_set)
    stale = sorted(base_set - current)
    if new:
        return {"ok": False, "verdict": "regression", "new": new,
                "stale": stale, "baseline_total": len(base_set),
                "current_total": len(current),
                "detail": f"{len(new)} new import-cycle site(s); "
                          "falling totals do not hide new identities"}
    return {"ok": True, "verdict": "ratchet_ok", "new": [], "stale": stale,
            "baseline_total": len(base_set), "current_total": len(current),
            "detail": "no new sites; stale entries may be tightened away"}
