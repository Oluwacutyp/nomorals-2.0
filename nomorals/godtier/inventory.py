"""Inventory department: discover, AST-parse, gather test evidence.

Discovers every module under the scan base, parses it with
:mod:`ast` (target code is *never imported*, so scoring cannot
execute or be hijacked by the graded code), and maps test-file
evidence by filename stem and import reference.  Parsing is pure
per file, so the studio can fan it across parallel worker lanes
(per-file independence, deterministic reassembly in file order)
and cache facts incrementally by (path, size, mtime) fingerprint:
an unchanged file is never re-parsed, a changed file always is.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Optional

from .records import (
    SKIP_DIRS as _SKIP_DIRS,
)
from .records import (
    ClassInfo,
    ModuleFacts,
    layer_for,
)
from .records import (
    MARKER_RE as _MARKER_RE,
)

__all__ = ["InventoryDepartment", "inspect_chunk", "iter_py_files"]

def _docstring(node: ast.AST) -> bool:
    """Whether a module/class/function node opens with a docstring."""
    body = getattr(node, "body", None)
    if not body:
        return False
    first = body[0]
    return (isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str))


def _raises_not_implemented(stmt: ast.stmt) -> bool:
    """Whether a statement raises NotImplementedError."""
    if not isinstance(stmt, ast.Raise) or stmt.exc is None:
        return False
    exc = stmt.exc
    name = exc.func.id if isinstance(exc, ast.Call) \
        and isinstance(exc.func, ast.Name) else \
        exc.id if isinstance(exc, ast.Name) else ""
    return name in ("NotImplementedError", "NotImplemented")


def _is_stub_body(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function body is only pass/ellipsis/NotImplemented."""
    body = list(node.body)
    if body and _docstring(node):
        body = body[1:]
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
            and stmt.value.value is Ellipsis:
        return True
    return _raises_not_implemented(stmt)


def _base_name(node: ast.expr) -> str:
    """Cheap dotted name for a base-class expression (no unparse)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _base_name(node.value) + "." + node.attr
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    return type(node).__name__


def _literal_str_list(node: Optional[ast.AST]) -> list[str]:
    """String list from an ``__all__`` literal, else empty."""
    if isinstance(node, (ast.List, ast.Tuple)):
        return [elt.value for elt in node.elts
                if isinstance(elt, ast.Constant)
                and isinstance(elt.value, str)]
    return []


def _iter_py_files(base: Path) -> list[Path]:
    """List .py files under base deterministically, skipping junk dirs."""
    return [path for path in sorted(base.rglob("*.py"))
            if not any(part in _SKIP_DIRS for part in path.parts)]


class InventoryDepartment:
    """Discovers modules, AST-inventories them, maps test evidence."""

    name = "inventory"
    mandate = ("discover every module/class by AST parsing only "
               "(never import target code) and map test-file evidence")

    def resolve_layout(self, root: Path) -> tuple[Path, str, Path]:
        """Return (scan base, dotted prefix, tests root) for a root.

        Accepts a repo root containing ``nomorals/``, the package dir
        itself, or any generic tree (scanned whole, no prefix).
        """
        root = root.resolve()
        if (root / "nomorals").is_dir():
            return root / "nomorals", "nomorals", root
        if (root / "__init__.py").is_file():
            return root, root.name, root.parent
        return root, "", root

    def discover(self, base: Path, prefix: str) -> list[Path]:
        """All subject .py files under base, deterministic order."""
        files = _iter_py_files(base)
        if prefix == "":
            files = [p for p in files
                     if "tests" not in p.relative_to(base).parts]
        return files

    def test_index(self, root: Path,
                   prefix: str) -> tuple[dict[str, list[str]], int]:
        """Map module name -> test files, by filename and import reference.

        Test files are read as bytes and regex-scanned only.
        ``from nomorals.pkg import mod`` maps both ``nomorals.pkg``
        and the candidate ``nomorals.pkg.mod``.
        """
        tests_dir = root / "tests"
        index: dict[str, list[str]] = {}
        if not tests_dir.is_dir():
            return index, 0
        files = _iter_py_files(tests_dir)
        dotted = re.compile(
            rb"\b" + re.escape(prefix.encode()) + rb"(?:\.[A-Za-z_]\w*)+"
        ) if prefix else None
        from_import = re.compile(
            rb"^\s*from\s+(" + re.escape(prefix.encode())
            + rb"(?:\.[A-Za-z_]\w*)*)\s+import\s+\(?([^)\n]+)",
            re.MULTILINE,
        ) if prefix else None
        for path in files:
            rel = path.relative_to(root).as_posix()
            if path.stem.startswith("test_"):
                index.setdefault("__stem__:" + path.stem[5:], []).append(rel)
            try:
                data = path.read_bytes()
            except OSError:
                continue
            found: set[str] = set()
            if dotted is not None:
                for match in dotted.finditer(data):
                    found.add(match.group(0).decode("utf-8", "replace"))
            if from_import is not None:
                for match in from_import.finditer(data):
                    base_name = match.group(1).decode("utf-8", "replace")
                    found.add(base_name)
                    for name in re.findall(rb"[A-Za-z_]\w*", match.group(2)):
                        found.add(base_name + "." + name.decode())
            for name in sorted(found):
                index.setdefault(name, []).append(rel)
        return index, len(files)

    def tests_for(self, module: str,
                  index: dict[str, list[str]]) -> list[str]:
        """Test files mapping to a module by import or filename stem."""
        hits: set[str] = set(index.get(module, []))
        parts = module.split(".")
        stem = parts[-1]
        candidates = {stem}
        if len(parts) >= 2:
            candidates.add(parts[-2] + "_" + stem)
        if len(parts) >= 3:
            candidates.add(parts[1] + "_" + stem)
        for cand in candidates:
            hits.update(index.get("__stem__:" + cand, []))
        return sorted(hits)[:10]

    def inspect_module(self, path: Path, base: Path, root: Path,
                       prefix: str,
                       test_index: dict[str, list[str]],
                       *,
                       test_files_override: Optional[list[str]] = None,
                       ) -> tuple[ModuleFacts, list[ClassInfo]]:
        """Parse one module into facts + class inventory. Never imports.

        ``test_files_override`` lets parallel worker lanes receive the
        precomputed test mapping for their files instead of shipping
        the whole test index to every worker.
        """
        rel_parts = [p for p in path.relative_to(base).with_suffix("").parts
                     if p != "__init__"]
        module = ".".join([prefix, *rel_parts]) if prefix \
            else ".".join(rel_parts)
        facts = ModuleFacts(
            module=module,
            path=path.relative_to(root).as_posix()
            if path.is_relative_to(root) else path.as_posix(),
            package=module.rpartition(".")[0] or module,
            layer=layer_for(module),
            kind="package_init" if path.name == "__init__.py" else "module",
            lines=0,
            test_files=(list(test_files_override)
                        if test_files_override is not None
                        else self.tests_for(module, test_index)),
        )
        try:
            data = path.read_bytes()
        except OSError as exc:
            facts.parse_error = f"unreadable: {exc}"
            return facts, []
        facts.lines = data.count(b"\n") + (
            1 if data and not data.endswith(b"\n") else 0)
        facts.stub_markers = len(_MARKER_RE.findall(data))
        try:
            tree = ast.parse(data, filename=facts.path)
        except (SyntaxError, ValueError) as exc:
            facts.parse_error = str(exc)
            return facts, []

        facts.has_docstring = _docstring(tree)
        public_names: list[str] = []
        defined: set[str] = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                defined.add(node.name)
                if not node.name.startswith("_"):
                    public_names.append(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        defined.add(target.id)
                        if target.id == "__all__":
                            facts.all_names = _literal_str_list(node.value)
                        elif not target.id.startswith("_"):
                            public_names.append(target.id)
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                defined.add(node.target.id)
                if node.target.id == "__all__":
                    facts.all_names = _literal_str_list(node.value) \
                        if node.value else []
                elif not node.target.id.startswith("_"):
                    public_names.append(node.target.id)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    defined.add((alias.asname or alias.name).split(".")[0])
                    if prefix and (alias.name == prefix
                                   or alias.name.startswith(prefix + ".")):
                        facts.internal_imports += 1
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    defined.add(alias.asname or alias.name)
                if node.level or (prefix and node.module
                                  and (node.module == prefix
                                       or node.module.startswith(
                                           prefix + "."))):
                    facts.internal_imports += 1
        facts.public_names = sorted(set(public_names))
        facts.defined = frozenset(defined)

        # Single iterative walk: classes, functions, typing slots,
        # stub bodies, and error handling attributed to the enclosing
        # function. Iterative, so deep ASTs cannot blow the stack.
        classes: list[ClassInfo] = []
        fn_has_error: dict[int, bool] = {}
        stack: list[tuple[ast.AST, str, Optional[int]]] = [(tree, "", None)]
        while stack:
            node, qual, owner = stack.pop()
            if isinstance(node, ast.ClassDef):
                qualname = f"{qual}.{node.name}" if qual else node.name
                methods = [n for n in node.body if isinstance(
                    n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                classes.append(ClassInfo(
                    module=module, name=node.name, qualname=qualname,
                    line=node.lineno, methods=len(methods),
                    public_methods=sum(1 for m in methods
                                       if not m.name.startswith("_")),
                    has_docstring=_docstring(node),
                    bases=tuple(_base_name(b) for b in node.bases),
                ))
                if not node.name.startswith("_") and not qual:
                    facts.public_defs += 1
                    facts.public_documented += 1 if _docstring(node) else 0
                for child in ast.iter_child_nodes(node):
                    stack.append((child, qualname, owner))
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                facts.functions += 1
                owner = id(node)
                fn_has_error[owner] = False
                facts.longest_function = max(
                    facts.longest_function,
                    (node.end_lineno or node.lineno) - node.lineno + 1)
                if _is_stub_body(node):
                    facts.stub_bodies += 1
                args = [*node.args.posonlyargs, *node.args.args,
                        *node.args.kwonlyargs]
                if node.args.vararg:
                    args.append(node.args.vararg)
                if node.args.kwarg:
                    args.append(node.args.kwarg)
                for arg in args:
                    if arg.arg in ("self", "cls"):
                        continue
                    facts.total_slots += 1
                    facts.typed_slots += 1 if arg.annotation else 0
                facts.total_slots += 1
                facts.typed_slots += 1 if node.returns else 0
                if not node.name.startswith("_") and not qual:
                    facts.public_defs += 1
                    facts.public_documented += 1 if _docstring(node) else 0
                for child in ast.iter_child_nodes(node):
                    stack.append((child, qual, owner))
                continue
            if isinstance(node, (ast.Try, ast.Raise)):
                if owner is not None:
                    fn_has_error[owner] = True
                if isinstance(node, ast.Raise) \
                        and _raises_not_implemented(node):
                    facts.not_implemented += 1
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                facts.bare_excepts += 1
            for child in ast.iter_child_nodes(node):
                stack.append((child, qual, owner))

        facts.classes = len(classes)
        facts.error_handling_functions = sum(
            1 for v in fn_has_error.values() if v)
        if facts.functions == 0 and not classes and facts.lines <= 30:
            facts.kind = "trivial"
        classes.sort(key=lambda c: (c.line, c.qualname))
        return facts, classes


# ---------------------------------------------------------------------------
# Grading department — one specialist per signal, independently judged.
# ---------------------------------------------------------------------------


# Public spelling for sibling departments (cache fingerprinting).
iter_py_files = _iter_py_files


def inspect_chunk(job: dict[str, Any]) -> list[tuple[ModuleFacts,
                                                     list[ClassInfo]]]:
    """Inspect a chunk of files in one worker (parallel lane unit).

    Top-level and picklable by design: the studio ships chunks to a
    process pool and reassembles results in deterministic file
    order, so parallel and serial runs produce identical cards.
    A file that vanishes or turns unreadable mid-scan degrades to a
    flagged parse-error fact, never a crashed audit (recovery).
    """
    department = InventoryDepartment()
    base, root, prefix = job["base"], job["root"], job["prefix"]
    out: list[tuple[ModuleFacts, list[ClassInfo]]] = []
    for path, test_files in job["files"]:
        try:
            out.append(department.inspect_module(
                path, base, root, prefix, {},
                test_files_override=test_files))
        except Exception as exc:  # noqa: BLE001 - recovery, flagged
            module = ".".join(
                [prefix, *[p for p in
                           path.relative_to(base).with_suffix("").parts
                           if p != "__init__"]]) if prefix else path.stem
            facts = ModuleFacts(
                module=module, path=path.as_posix(),
                package=module.rpartition(".")[0] or module,
                layer=layer_for(module), kind="module", lines=0,
                test_files=list(test_files),
                parse_error=f"unreadable: {exc}")
            out.append((facts, []))
    return out
