"""Dormant-engine inventory — mechanical, no hardcoded list.

An engine is *dormant* when nothing in production code references it:
no static import and no dotted-path string literal (the ``importlib`` /
string-loading route) from any other module under ``nomorals/``. A
module imported only by tests is dormant in production too — tests
prove it runs, not that anything ships it — so test references are
reported separately (``test_importers`` / ``test_string_refs``) and do
NOT rescue a module from dormant status.

What this scan is and is not
----------------------------
* It is a *reference* scan over source text (AST imports + string
  literals). It never imports the modules it scans, so it cannot be
  fooled by import side effects and cannot execute untrusted code.
* Dynamic loads through a *literal name list in the same function*
  count as references: ``import_module(f".{name}", __package__)``
  iterating over ``("archive", "attacker", ...)`` (the tool-registry
  pattern) resolves each literal to ``<package>.<name>``. A computed
  name with no literal list stays a caveat (see ``dynamic_loaders``).
* Directory-walk loads count too: ``pkgutil.iter_modules(pkg.__path__)``
  where ``pkg`` is import-bound in the same file references every
  direct child module of that package (the custom-tools loader
  pattern). Anything else computed stays a caveat.
* It is not a dead-code verdict. A dormant module may be a library
  waiting for its caller, a template, or reachable through a
  *computed* dynamic import (``importlib.import_module(name)`` where
  ``name`` is built at runtime, not a literal). Modules that perform
  such non-literal dynamic loads are listed in
  :attr:`ScanResult.dynamic_loaders` as a caveat: their targets are
  invisible to this scan, so a module flagged dormant could in
  principle be loaded that way. Check the caveat list before deleting
  anything — this scan is an inventory, not a deletion list.
* ``__init__.py`` files are wiring, not engines: they are importers
  and string sources, but never reported as dormant themselves.
* The scan is locale-agnostic: it walks every module uniformly with no
  nation / language / currency / timezone axis. A pack for any nation
  or language is scanned exactly like any other module — universality
  is a property of the scan, not a special case in it.
* ``nomorals/builders/templates/`` is excluded: scaffold code that
  ships as text, not as live modules. Its imports would otherwise
  fake "referenced" evidence for template-local names.
* Docstrings are NOT counted as string references — a module merely
  mentioned in prose is not wired.
* The ``nomorals.meta`` package itself is NOT string-reference
  evidence. The catalogue in ``meta/expose_dormant.py`` necessarily
  contains every catalogued module's dotted name as a string literal;
  counting those literals made the catalogue cross-check vacuous
  (every catalogued organ looked "referenced" by its own catalogue
  entry). Real *imports* from meta modules still count — only the
  string-literal route (including dynamic short-name lists and
  directory walks originating in meta) is excluded.

Performance
-----------
Each file is parsed once and walked in a single iterative pass with
scope tracking (the previous implementation re-walked the whole tree
once per function scope, which did not finish on this repo). Parsed
facts are cached in-process keyed by ``(path, mtime_ns, size)`` — the
facts are deliberately independent of the known-module set (raw import
targets and dotted literals, filtered against the known set at scan
time), so adding a file elsewhere never invalidates the whole cache
and a repeat scan in the same process only re-stats files. An optional ``cache_file`` persists the
same facts as JSON across processes. ``progress`` reports
``(done, total, module)`` as files are analysed and ``limit`` caps how
many files are analysed (the result is then flagged ``truncated`` and
must not be read as a complete inventory).

Paths in :meth:`ScanResult.to_dict` / :meth:`DormantModule.to_dict`
are repo-relative — no absolute filesystem paths leak into JSON.

Usage::

    from nomorals.meta.dormant_inventory import scan
    result = scan()  # scans the repo this file lives in
    for mod in result.dormant:
        print(mod.module, mod.reason)
"""

from __future__ import annotations

import ast
import json
import os
import tempfile
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DormantModule",
    "ScanResult",
    "scan",
    "dormant_modules",
    "module_name_for",
    "clear_cache",
    "resolve_workers",
]

#: Directories under ``nomorals/`` treated as entry surfaces.
ENTRY_DIRS = ("cmdline", "console", "social.chat")
#: Entry-surface modules by dotted name (in addition to ENTRY_DIRS).
ENTRY_MODULES = ("nomorals.__main__", "nomorals.cli", "nomorals.tools.registry")
#: Subtree whose files are scaffolds, not live code (see module docstring).
EXCLUDED_SUBTREES = ("nomorals/builders/templates",)
#: Package whose string literals are catalogue text, not wiring evidence.
META_PACKAGE = "nomorals.meta"


# ── data ────────────────────────────────────────────────────────────────────


def _relative_display(path: str) -> str:
    """Repo-relative display form; never emit an absolute path."""
    p = Path(path)
    if p.is_absolute():
        return p.name
    return p.as_posix()


@dataclass
class DormantModule:
    """One dormant module with the evidence for its status."""

    module: str
    path: str  # repo-relative posix path
    public_api: list[str] = field(default_factory=list)
    test_importers: list[str] = field(default_factory=list)
    test_string_refs: list[str] = field(default_factory=list)
    reachable_from_entry: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "path": _relative_display(self.path),
            "public_api": list(self.public_api),
            "test_importers": list(self.test_importers),
            "test_string_refs": list(self.test_string_refs),
            "reachable_from_entry": self.reachable_from_entry,
            "reason": self.reason,
        }


@dataclass
class ScanResult:
    """Full result of :func:`scan`."""

    root: str
    scanned: int
    dormant: list[DormantModule] = field(default_factory=list)
    referenced_count: int = 0
    unparsable: list[str] = field(default_factory=list)
    dynamic_loaders: list[str] = field(default_factory=list)
    entry_roots: list[str] = field(default_factory=list)
    #: True when ``limit`` stopped the scan early — partial inventory.
    truncated: bool = False
    #: Module names claimed by two files (``foo.py`` + ``foo/__init__.py``)
    #: — reported, never silently overwritten in the facts map.
    duplicate_modules: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    workers_used: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            # Repo-relative: the scan root itself is "." by definition.
            "root": "." if Path(self.root).is_absolute() else self.root,
            "scanned": self.scanned,
            "dormant": [d.to_dict() for d in self.dormant],
            "referenced_count": self.referenced_count,
            "unparsable": list(self.unparsable),
            "dynamic_loaders": list(self.dynamic_loaders),
            "entry_roots": list(self.entry_roots),
            "truncated": self.truncated,
            "duplicate_modules": list(self.duplicate_modules),
            "elapsed_s": round(self.elapsed_s, 3),
            "workers_used": self.workers_used,
        }


# ── helpers ─────────────────────────────────────────────────────────────────


def module_name_for(path: Path, package_root: Path) -> str:
    """Dotted module name for ``path`` relative to ``package_root``.

    ``package_root`` is the directory containing the top-level
    ``nomorals/`` package (usually the repo root).
    """
    rel = path.relative_to(package_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_excluded(path: Path, package_root: Path) -> bool:
    try:
        rel = path.relative_to(package_root).as_posix()
    except ValueError:
        return True
    return any(rel.startswith(prefix + "/") or rel == prefix
               for prefix in EXCLUDED_SUBTREES)


def _is_meta_module(module: str) -> bool:
    return module == META_PACKAGE or module.startswith(META_PACKAGE + ".")


def _resolve_relative(level: int, module: str | None,
                      importer: str, is_package: bool) -> str:
    """Resolve a relative import (``level`` dots) to a dotted name."""
    base_parts = importer.split(".")
    if not is_package:
        base_parts = base_parts[:-1]  # containing package
    # level 1 == current package, so drop (level - 1) more parts.
    if level > 1:
        base_parts = base_parts[: -(level - 1)] if len(base_parts) >= level - 1 else []
    if module:
        base_parts = base_parts + module.split(".")
    return ".".join(p for p in base_parts if p)


@dataclass
class _FileFacts:
    """Raw per-file facts, independent of the known-module set.

    ``imports`` holds every import target (including ``from X import
    y`` candidates ``X.y`` whether or not ``y`` is a submodule);
    ``string_refs`` holds raw dotted literals (``nomorals.*`` /
    ``tests.*``) plus dynamic-import short-name candidates;
    ``iter_pkgs`` holds packages directory-walked via
    ``iter_modules(pkg.__path__)``.  The scan filters all of these
    against the known-module set, which is what makes the facts
    cacheable across tree changes elsewhere.
    """

    module: str
    path: Path
    imports: set[str] = field(default_factory=set)
    string_refs: set[str] = field(default_factory=set)
    iter_pkgs: list[str] = field(default_factory=list)
    public_api: list[str] = field(default_factory=list)
    has_main_guard: bool = False
    has_dynamic_load: bool = False
    unparsable: bool = False


# Node types that can contain nothing this scan looks for.
_LEAF_TYPES = frozenset({
    ast.Name, ast.Load, ast.Store, ast.Del, ast.Constant,
    ast.Global, ast.Nonlocal, ast.Pass, ast.Break, ast.Continue,
})
_FUNCTION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
# Cache of concrete AST node types seen as children (isinstance is the
# traversal hot spot; a set lookup on type() is much cheaper).
_AST_CHILD_TYPES: set[type] = set()


def _mark_docstring(node: ast.AST, docstrings: set[int]) -> None:
    body = getattr(node, "body", None)
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        docstrings.add(id(body[0].value))


def _analyse(path: Path, module: str) -> _FileFacts:
    """Parse one file in a single pass: imports, string refs, public API."""
    facts = _FileFacts(module=module, path=path)
    try:
        source = path.read_bytes()
    except OSError:
        facts.unparsable = True
        return facts
    try:
        tree = ast.parse(source, filename=path.name)
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        facts.unparsable = True
        return facts

    is_package = path.name == "__init__.py"
    # Catalogue text is not wiring: meta modules contribute imports
    # only, never string-reference evidence (see module docstring).
    string_evidence = not _is_meta_module(module)
    # Cheap byte prefilters: scope-literal tracking and import-binding
    # tables are only needed in files that can contain those patterns.
    track_scopes = string_evidence and (
        b"import_module" in source or b"__import__" in source)
    track_bindings = string_evidence and b"iter_modules" in source

    # Public API: __all__ if present, else top-level public defs/classes.
    all_names: list[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(
                node.target, ast.Name) and node.target.id == "__all__" \
                and node.value is not None:
            try:
                all_names = [str(v) for v in ast.literal_eval(node.value)]
            except (ValueError, TypeError, SyntaxError, MemoryError,
                    RecursionError):
                all_names = None
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    try:
                        all_names = [str(v) for v in ast.literal_eval(node.value)]
                    except (ValueError, TypeError, SyntaxError, MemoryError,
                            RecursionError):
                        all_names = None
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not node.name.startswith("_"):
                facts.public_api.append(node.name)
    if all_names is not None:
        facts.public_api = all_names

    docstrings: set[int] = set()
    _mark_docstring(tree, docstrings)

    bindings: dict[str, str] = {}
    iter_names: list[str] = []  # local names passed to iter_modules(x.__path__)
    scope_literals: dict[int, list[str]] = {}
    scope_hints: dict[int, str] = {}
    all_literals: list[str] = []
    last_hint: str | None = None

    # Single iterative pass. Stack items carry the innermost function
    # scope id (0 = module scope) for dynamic-import short-name lists.
    stack: list[tuple[ast.AST, int]] = [(tree, 0)]
    while stack:
        node, scope = stack.pop()
        node_type = type(node)

        if node_type is ast.Import:
            for alias in node.names:  # type: ignore[attr-defined]
                facts.imports.add(alias.name)
                if track_bindings:
                    bindings[alias.asname or alias.name.split(".")[0]] = alias.name
        elif node_type is ast.ImportFrom:
            if node.level and node.level > 0:  # type: ignore[attr-defined]
                base = _resolve_relative(node.level, node.module, module, is_package)  # type: ignore[attr-defined]
            else:
                base = node.module or ""  # type: ignore[attr-defined]
            if base:
                facts.imports.add(base)
            for alias in node.names:  # type: ignore[attr-defined]
                if alias.name == "*":
                    continue
                candidate = f"{base}.{alias.name}" if base else alias.name
                facts.imports.add(candidate)
                if track_bindings:
                    bindings[alias.asname or alias.name] = candidate
        elif node_type is ast.Constant:
            value = node.value  # type: ignore[attr-defined]
            if type(value) is str and id(node) not in docstrings:
                if string_evidence and value[:1] in ("n", "t", " ", "\t", "\n"):
                    stripped = value.strip()
                    if stripped.startswith(("nomorals.", "tests.")) \
                            and not any(c.isspace() for c in stripped):
                        facts.string_refs.add(stripped)
                if track_scopes:
                    all_literals.append(value)
                    scope_literals.setdefault(scope, []).append(value)
        elif node_type is ast.Call:
            func = node.func  # type: ignore[attr-defined]
            func_name = ""
            if type(func) is ast.Name:
                func_name = func.id
            elif type(func) is ast.Attribute:
                func_name = func.attr
            if func_name in ("import_module", "__import__"):
                # Non-literal target => computed dynamic load (caveat).
                has_literal = any(
                    isinstance(a, ast.Constant) and isinstance(a.value, str)
                    and a.value.startswith("nomorals")
                    for a in node.args)  # type: ignore[attr-defined]
                if not has_literal:
                    facts.has_dynamic_load = True
                if track_scopes and len(node.args) >= 2:  # type: ignore[attr-defined]
                    second = node.args[1]  # type: ignore[attr-defined]
                    hint: str | None = None
                    if isinstance(second, ast.Name) and second.id == "__package__":
                        hint = module if is_package else module.rsplit(".", 1)[0]
                    elif isinstance(second, ast.Constant) \
                            and isinstance(second.value, str):
                        hint = second.value
                    if hint:
                        scope_hints[scope] = hint
                        last_hint = hint
            elif (track_bindings and func_name == "iter_modules"
                    and node.args  # type: ignore[attr-defined]
                    and isinstance(node.args[0], ast.Attribute)  # type: ignore[attr-defined]
                    and node.args[0].attr == "__path__"  # type: ignore[attr-defined]
                    and isinstance(node.args[0].value, ast.Name)):  # type: ignore[attr-defined]
                iter_names.append(node.args[0].value.id)  # type: ignore[attr-defined]
        elif node_type is ast.Compare:
            # `if __name__ == "__main__":` entry guard.
            left = node.left  # type: ignore[attr-defined]
            sides = [left, *node.comparators]  # type: ignore[attr-defined]
            if (any(isinstance(op, ast.Eq) for op in node.ops)  # type: ignore[attr-defined]
                    and any(type(x) is ast.Name and x.id == "__name__"
                            for x in sides)
                    and any(isinstance(x, ast.Constant)
                            and x.value == "__main__" for x in sides)):
                facts.has_main_guard = True

        if node_type in _LEAF_TYPES or node_type in (ast.Import, ast.ImportFrom):
            continue
        child_scope = scope
        if node_type in _FUNCTION_TYPES or node_type is ast.ClassDef:
            _mark_docstring(node, docstrings)
            if node_type in _FUNCTION_TYPES:
                child_scope = id(node)
        if node_type is ast.arg:
            annotation = node.annotation  # type: ignore[attr-defined]
            if annotation is not None and type(annotation) not in (
                    ast.Name, ast.Attribute):
                stack.append((annotation, child_scope))
            continue
        if node_type is ast.arguments:
            for default in node.defaults + [d for d in node.kw_defaults if d]:  # type: ignore[attr-defined]
                stack.append((default, child_scope))
            for arg_node in (node.posonlyargs + node.args + node.kwonlyargs  # type: ignore[attr-defined]
                             + [a for a in (node.vararg, node.kwarg) if a]):  # type: ignore[attr-defined]
                if arg_node.annotation is not None and type(
                        arg_node.annotation) not in (ast.Name, ast.Attribute):
                    stack.append((arg_node.annotation, child_scope))
            continue
        if node_type is ast.keyword:
            stack.append((node.value, child_scope))  # type: ignore[attr-defined]
            continue
        if node_type is ast.comprehension:
            stack.append((node.iter, child_scope))  # type: ignore[attr-defined]
            for cond in node.ifs:  # type: ignore[attr-defined]
                stack.append((cond, child_scope))
            continue
        if node_type is ast.Attribute:
            # Attribute chains over plain names hold no imports, string
            # literals or calls worth visiting; only descend into a
            # computed base (call / subscript / literal ...).
            value = node.value  # type: ignore[attr-defined]
            if type(value) not in (ast.Name, ast.Attribute):
                stack.append((value, child_scope))
            continue
        for child in vars(node).values():
            if type(child) is list:
                for item in child:
                    item_type = type(item)
                    if item_type is ast.Constant or item_type in _AST_CHILD_TYPES:
                        stack.append((item, child_scope))
                    elif item_type not in _LEAF_TYPES and isinstance(item, ast.AST):
                        _AST_CHILD_TYPES.add(item_type)
                        stack.append((item, child_scope))
            else:
                child_type = type(child)
                if child_type is ast.Constant or child_type in _AST_CHILD_TYPES:
                    stack.append((child, child_scope))
                elif child_type not in _LEAF_TYPES and isinstance(child, ast.AST):
                    _AST_CHILD_TYPES.add(child_type)
                    stack.append((child, child_scope))

    # Scope-aware short-name resolution for dynamic imports: a function
    # that calls import_module(f".{name}", __package__) over a literal
    # tuple/list of names references <package>.<name> for each literal.
    # The module-scope rule (any dynamic call in the file + every
    # literal in the file) preserves the original scan's behaviour for
    # the tool-registry pattern; per-function hints add their own
    # scope's literals when functions use different packages.
    if track_scopes and scope_hints:
        def _add_short_names(hint: str, literals: list[str]) -> None:
            prefix = hint + "."
            for literal in literals:
                if literal.isidentifier():
                    facts.string_refs.add(prefix + literal)

        for scope_id, hint in scope_hints.items():
            _add_short_names(
                hint,
                all_literals if scope_id == 0
                else scope_literals.get(scope_id, []))
        if last_hint:
            _add_short_names(last_hint, all_literals)

    # Directory-walk loads: pkgutil.iter_modules(pkg.__path__) where pkg
    # is import-bound in this file references every direct child of pkg.
    if iter_names:
        for name in iter_names:
            pkg = bindings.get(name)
            if pkg and pkg not in facts.iter_pkgs:
                facts.iter_pkgs.append(pkg)
    return facts


def _analyse_star(item: tuple[Path, str]) -> _FileFacts:
    """Process-lane entry (top-level so it pickles)."""
    return _analyse(item[0], item[1])


def _effective_string_refs(facts: _FileFacts, known: set[str],
                           children: dict[str, list[str]]) -> set[str]:
    """Filter raw string evidence against the known-module set."""
    refs = {r for r in facts.string_refs
            if r in known and r != facts.module}
    for pkg in facts.iter_pkgs:
        refs.update(c for c in children.get(pkg, []) if c != facts.module)
    return refs


# ── facts cache ─────────────────────────────────────────────────────────────

# (path, mtime_ns, size) -> facts. Facts are known-set independent
# (see _FileFacts), so no tree-wide fingerprint invalidates them.
_FACTS_CACHE: dict[tuple[str, int, int], _FileFacts] = {}
_CACHE_VERSION = 2


def clear_cache() -> None:
    """Drop the in-process facts cache (next scan re-parses)."""
    _FACTS_CACHE.clear()


def _facts_to_json(facts: _FileFacts, mtime_ns: int, size: int) -> dict[str, Any]:
    return {
        "mtime_ns": mtime_ns,
        "size": size,
        "module": facts.module,
        "imports": sorted(facts.imports),
        "string_refs": sorted(facts.string_refs),
        "iter_pkgs": list(facts.iter_pkgs),
        "public_api": list(facts.public_api),
        "has_main_guard": facts.has_main_guard,
        "has_dynamic_load": facts.has_dynamic_load,
        "unparsable": facts.unparsable,
    }


def _facts_from_json(path: Path, data: dict[str, Any]) -> _FileFacts:
    # Strict types (wave 267): a bare string is never char-split
    # into a set, "false" is never truthy, garbage is named.
    if not isinstance(data, dict) \
            or not isinstance(data.get("module"), str):
        raise ValueError("cached facts row is damaged")
    for key in ("mtime_ns", "size"):
        value = data.get(key)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int) or value < 0):
            raise ValueError(f"cached facts {key} is damaged")
    lists: dict[str, list[str]] = {}
    for key in ("imports", "string_refs", "iter_pkgs", "public_api"):
        value = data.get(key)
        if value is None:
            lists[key] = []
        elif isinstance(value, list) and all(
                isinstance(item, str) for item in value):
            lists[key] = list(value)
        else:
            raise ValueError(f"cached facts {key} is damaged")
    flags: dict[str, bool] = {}
    for key in ("has_main_guard", "has_dynamic_load", "unparsable"):
        value = data.get(key)
        if value is None:
            flags[key] = False
        elif isinstance(value, bool):
            flags[key] = value
        else:
            raise ValueError(f"cached facts {key} is damaged")
    return _FileFacts(
        module=data["module"],
        path=path,
        imports=set(lists["imports"]),
        string_refs=set(lists["string_refs"]),
        iter_pkgs=lists["iter_pkgs"],
        public_api=lists["public_api"],
        has_main_guard=flags["has_main_guard"],
        has_dynamic_load=flags["has_dynamic_load"],
        unparsable=flags["unparsable"],
    )


def _load_cache_file(cache_file: Path) -> dict[str, Any]:
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (not isinstance(data, dict)
            or data.get("version") != _CACHE_VERSION
            or not isinstance(data.get("files"), dict)):
        return {}
    return data["files"]


def _save_cache_file(cache_file: Path, files: dict[str, Any]) -> None:
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(cache_file.parent), prefix=".meta-cache-",
            suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "version": _CACHE_VERSION,
                    "files": files,
                }))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, cache_file)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError:
        pass  # cache is an optimisation, never a failure mode


# ── scan ────────────────────────────────────────────────────────────────────


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Parallel lane width for file analysis.

    Precedence: explicit ``workers`` > ``NM_META_WORKERS`` owner
    override > CPU-derived width. ``0``/negative from the owner means
    unlimited — sized to the work. Capability is invariant: every
    width produces the identical inventory; only speed adapts.
    """
    # Strict types (wave 267): "false"/True are never lane widths.
    if workers is not None and (
            isinstance(workers, bool)
            or not isinstance(workers, int)):
        raise TypeError("workers must be an integer or None")
    if items is not None and (
            isinstance(items, bool)
            or not isinstance(items, int) or items < 0):
        raise TypeError("items must be an integer at least 0 or None")
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_META_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = max(4, (os.cpu_count() or 4) * 2)
    if chosen <= 0:
        chosen = max(8, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def scan(root: str | Path | None = None, *,
         progress: Callable[[int, int, str], None] | None = None,
         limit: int | None = None,
         cache_file: str | Path | None = None,
         use_cache: bool = True,
         workers: int | None = None) -> ScanResult:
    """Mechanically scan ``root`` (default: repo containing this file).

    ``root`` is the directory containing the top-level ``nomorals/``
    package. Returns a :class:`ScanResult`; never raises on a single
    bad file (unparsable files are listed, not fatal).

    ``progress(done, total, module)`` is called after each file
    (completion order under parallel lanes; counts are exact).
    ``workers`` sizes the parallel analysis lanes (see
    :func:`resolve_workers`); results are identical at any width.
    ``limit`` caps the number of files analysed; the result is then
    flagged ``truncated``. ``cache_file`` optionally persists parsed
    facts (keyed by repo-relative path + mtime + size) as JSON so a
    later process can skip re-parsing unchanged files.
    """
    # Strict types before any tree touch (wave 267): garbage is
    # named, "false" is never truthy, limit 0 is honoured.
    if root is not None and not isinstance(root, (str, os.PathLike)):
        raise TypeError("root must be a path string or None")
    if isinstance(root, str) and not root.strip():
        raise ValueError("root must not be blank")
    if limit is not None and (
            isinstance(limit, bool)
            or not isinstance(limit, int) or limit < 0):
        raise TypeError("limit must be an integer at least 0 or None")
    if cache_file is not None and not isinstance(
            cache_file, (str, os.PathLike)):
        raise TypeError("cache_file must be a path string or None")
    if not isinstance(use_cache, bool):
        raise TypeError("use_cache must be a boolean")
    if progress is not None and not callable(progress):
        raise TypeError("progress must be callable or None")
    resolve_workers(workers)  # named before the tree is walked
    if root is None:
        root = Path(__file__).resolve().parent.parent.parent
    root = Path(root)
    pkg = root / "nomorals"
    if not pkg.is_dir():
        # Caller may have passed the package dir itself.
        pkg = root if root.name == "nomorals" else pkg
        root = pkg.parent

    prod_files = sorted(
        p for p in pkg.rglob("*.py")
        if "__pycache__" not in p.parts and not _is_excluded(p, root)
    )
    test_dir = root / "tests"
    test_files = sorted(
        p for p in test_dir.rglob("*.py")
        if test_dir.is_dir() and "__pycache__" not in p.parts
    ) if test_dir.is_dir() else []

    known = {module_name_for(p, root) for p in prod_files}
    known |= {module_name_for(p, root) for p in test_files}

    # Direct-children map for iter_modules resolution (built once,
    # instead of scanning the whole known set per call site).
    children: dict[str, list[str]] = {}
    for name in known:
        parent, _, _leaf = name.rpartition(".")
        if parent:
            children.setdefault(parent, []).append(name)

    cache_path = Path(cache_file) if cache_file is not None else None
    file_cache = (_load_cache_file(cache_path)
                  if cache_path is not None and use_cache else {})
    new_file_cache: dict[str, Any] = {}

    all_files = [(p, True) for p in prod_files] + [(p, False) for p in test_files]
    total = len(all_files)
    truncated = limit is not None and limit < total
    if truncated:
        all_files = all_files[: max(limit or 0, 0)]

    prod_facts: dict[str, _FileFacts] = {}
    test_facts: dict[str, _FileFacts] = {}
    unparsable: list[str] = []
    duplicate_modules: set[str] = set()
    _scan_started = time.perf_counter()
    width = resolve_workers(workers, items=max(1, len(all_files)))
    _cache_lock = threading.Lock()
    _progress_lock = threading.Lock()
    _done = [0]

    def _facts_for(item: tuple[Path, bool]) -> tuple[str, bool, _FileFacts]:
        path, is_prod = item
        module = module_name_for(path, root)
        facts: _FileFacts | None = None
        rel = path.relative_to(root).as_posix()
        stat_key: tuple[str, int, int] | None = None
        mtime_ns = size = -1
        if use_cache:
            try:
                st = path.stat()
                mtime_ns, size = st.st_mtime_ns, st.st_size
                stat_key = (str(path), mtime_ns, size)
                with _cache_lock:
                    facts = _FACTS_CACHE.get(stat_key)
                if facts is None:
                    cached = file_cache.get(rel)
                    if (isinstance(cached, dict)
                            and cached.get("mtime_ns") == mtime_ns
                            and cached.get("size") == size
                            and cached.get("module") == module):
                        facts = _facts_from_json(path, cached)
                        with _cache_lock:
                            _FACTS_CACHE[stat_key] = facts
            except (OSError, ValueError):
                facts = None  # damaged cache row = miss, re-analyse
        if facts is None:
            facts = _analyse(path, module)
            if use_cache and stat_key is not None:
                with _cache_lock:
                    _FACTS_CACHE[stat_key] = facts
        if cache_path is not None and mtime_ns >= 0:
            with _cache_lock:
                new_file_cache[rel] = _facts_to_json(facts, mtime_ns, size)
        if progress is not None:
            with _progress_lock:
                _done[0] += 1
                progress(_done[0], total, module)
        return module, is_prod, facts

    # Parallel lanes, deterministic assembly: analysis runs wide, but
    # facts land in input order so duplicates/unparsable/inventory are
    # byte-identical at any width (no starving, no serial queue).
    # AST analysis is CPU-bound Python: thread lanes are GIL-bound
    # (measured slower), so large scans use process lanes; the parent
    # resolves the facts cache first and only cache misses travel.
    def _analyse_wide() -> list[tuple[str, bool, _FileFacts]] | None:
        if width == 1 or len(all_files) < 64:
            return None
        prepared: list[tuple[str, bool, _FileFacts | None,
                             tuple[str, int, int] | None, str, int, int,
                             Path]] = []
        misses: list[tuple[Path, str]] = []
        miss_slots: list[int] = []
        for path, is_prod in all_files:
            module = module_name_for(path, root)
            rel = path.relative_to(root).as_posix()
            facts: _FileFacts | None = None
            stat_key: tuple[str, int, int] | None = None
            mtime_ns = size = -1
            if use_cache:
                try:
                    st = path.stat()
                    mtime_ns, size = st.st_mtime_ns, st.st_size
                    stat_key = (str(path), mtime_ns, size)
                    facts = _FACTS_CACHE.get(stat_key)
                    if facts is None:
                        cached = file_cache.get(rel)
                        if (isinstance(cached, dict)
                                and cached.get("mtime_ns") == mtime_ns
                                and cached.get("size") == size
                                and cached.get("module") == module):
                            facts = _facts_from_json(path, cached)
                            _FACTS_CACHE[stat_key] = facts
                except (OSError, ValueError):
                    facts = None  # damaged cache row = miss
            if facts is None:
                miss_slots.append(len(prepared))
                misses.append((path, module))
            prepared.append((module, is_prod, facts, stat_key, rel,
                             mtime_ns, size, path))
        if misses:
            try:
                chunksize = max(1, len(misses) // (width * 8))
                with ProcessPoolExecutor(max_workers=width) as pool:
                    fresh = list(pool.map(_analyse_star, misses,
                                          chunksize=chunksize))
            except Exception:  # noqa: BLE001 — lanes degrade, never fail
                return None
            for slot, facts in zip(miss_slots, fresh):
                row = prepared[slot]
                prepared[slot] = (row[0], row[1], facts, row[3], row[4],
                                  row[5], row[6], row[7])
        out: list[tuple[str, bool, _FileFacts]] = []
        for index, (module, is_prod, facts, stat_key, rel,
                    mtime_ns, size, _path) in enumerate(prepared, 1):
            assert facts is not None
            if use_cache and stat_key is not None:
                _FACTS_CACHE[stat_key] = facts
            if cache_path is not None and mtime_ns >= 0:
                new_file_cache[rel] = _facts_to_json(facts, mtime_ns, size)
            if progress is not None:
                progress(index, total, module)
            out.append((module, is_prod, facts))
        return out

    analysed = _analyse_wide()
    if analysed is None:
        if width == 1 or len(all_files) <= 1:
            analysed = [_facts_for(item) for item in all_files]
        else:
            with ThreadPoolExecutor(max_workers=width,
                                    thread_name_prefix="meta-scan", work_kind="unknown") as pool:
                analysed = list(pool.map(_facts_for, all_files))
    for module, is_prod, facts in analysed:
        target = prod_facts if is_prod else test_facts
        if module in target:
            duplicate_modules.add(module)
            continue  # first file wins; the clash is reported
        target[module] = facts
        if is_prod and facts.unparsable:
            unparsable.append(module)

    if cache_path is not None and not truncated:
        _save_cache_file(cache_path, new_file_cache)

    # Reverse index: module -> prod importers / string refs.
    prod_importers: dict[str, set[str]] = {m: set() for m in known}
    prod_string_refs: dict[str, set[str]] = {m: set() for m in known}
    prod_refs = {m: _effective_string_refs(f, known, children)
                 for m, f in prod_facts.items()}
    for facts in prod_facts.values():
        for imported in facts.imports:
            if imported in prod_importers and imported != facts.module:
                prod_importers[imported].add(facts.module)
        for ref in prod_refs[facts.module]:
            prod_string_refs[ref].add(facts.module)

    test_importers: dict[str, set[str]] = {m: set() for m in known}
    test_string_refs: dict[str, set[str]] = {m: set() for m in known}
    for facts in test_facts.values():
        for imported in facts.imports:
            if imported in test_importers and imported != facts.module:
                test_importers[imported].add(facts.module)
        for ref in _effective_string_refs(facts, known, children):
            test_string_refs[ref].add(facts.module)

    # Entry roots: entry dirs + named entry modules + __main__ guards.
    entry_roots: set[str] = set()
    for module, facts in prod_facts.items():
        rel = module[len("nomorals."):] if module.startswith("nomorals.") else module
        if (any(rel == d or rel.startswith(d + ".") for d in ENTRY_DIRS)
                or module in ENTRY_MODULES
                or facts.has_main_guard):
            entry_roots.add(module)

    # Reachability from entry roots over import + string edges.
    edges: dict[str, set[str]] = {}
    for module, facts in prod_facts.items():
        edges[module] = {t for t in facts.imports | prod_refs[module]
                         if t in prod_facts}
    reachable: set[str] = set()
    stack = [r for r in entry_roots if r in edges]
    while stack:
        current = stack.pop()
        if current in reachable:
            continue
        reachable.add(current)
        stack.extend(edges.get(current, ()))

    dynamic_loaders = sorted(
        m for m, facts in prod_facts.items() if facts.has_dynamic_load
    )

    dormant: list[DormantModule] = []
    referenced = 0
    for module, facts in sorted(prod_facts.items()):
        if facts.path.name == "__init__.py":
            continue  # wiring, never an engine candidate
        importers = prod_importers.get(module, set())
        srefs = prod_string_refs.get(module, set())
        t_importers = test_importers.get(module, set())
        t_srefs = test_string_refs.get(module, set())
        if importers or srefs:
            referenced += 1
            continue
        if t_importers or t_srefs:
            reason = ("no production importer or string reference; "
                      "referenced only by tests")
        else:
            reason = "no production or test importer or string reference"
        try:
            rel_path = facts.path.relative_to(root).as_posix()
        except ValueError:
            rel_path = facts.path.name
        dormant.append(DormantModule(
            module=module,
            path=rel_path,
            public_api=list(facts.public_api),
            test_importers=sorted(t_importers),
            test_string_refs=sorted(t_srefs),
            reachable_from_entry=module in reachable,
            reason=reason,
        ))
    dormant.sort(key=lambda d: d.module)
    return ScanResult(
        root=str(root),
        scanned=len([m for m in prod_facts
                     if prod_facts[m].path.name != "__init__.py"]),
        dormant=dormant,
        referenced_count=referenced,
        unparsable=sorted(unparsable),
        dynamic_loaders=dynamic_loaders,
        entry_roots=sorted(entry_roots),
        truncated=truncated,
        duplicate_modules=sorted(duplicate_modules),
        elapsed_s=time.perf_counter() - _scan_started,
        workers_used=width,
    )


def dormant_modules(root: str | Path | None = None, **kwargs: Any) -> list[DormantModule]:
    """Shortcut for ``scan(root, **kwargs).dormant``."""
    return scan(root, **kwargs).dormant
