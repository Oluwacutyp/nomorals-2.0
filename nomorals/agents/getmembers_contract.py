"""Static contract ratchet for ``inspect.getmembers`` placement and shape.

Pure stdlib, parse-only.  The scanner judges only same-source identities:
``from inspect import getmembers`` (including aliases) and
``inspect.getmembers`` through ``import inspect`` (including aliases).
Foreign objects with the same spelling are outside the denominator and are
never counted safe.  Shadowed, unimported, star-imported, conditional, and
unparseable sources are unknown and block a clean verdict.

Only ``getmembers(object)`` / ``getmembers(object, predicate)`` (or the
``object=`` / ``predicate=`` keyword forms) is well placed.  The object may
be any value, literal included; a literal predicate other than ``None`` is
not callable and raises ``TypeError`` at runtime, so it is a shape finding.
"""

from __future__ import annotations

import ast
import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

__all__ = ["scan_sources", "check_ratchet"]

_KINDS = (
    "getmembers_call",
    "getmembers_as_decorator",
    "getmembers_shape",
    "getmembers_subscript",
    "getmembers_annotation",
    "getmembers_as_base",
    "getmembers_isinstance",
    "bare_getmembers",
)


def _is_test_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1] if parts else path
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


def _literal(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_literal(elt) for elt in node.elts)
    if isinstance(node, ast.Dict):
        return all(
            (key is None or _literal(key)) and _literal(value)
            for key, value in zip(node.keys, node.values)
        )
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Invert, ast.Not)):
        return _literal(node.operand)
    if isinstance(node, ast.JoinedStr):
        return all(isinstance(v, ast.Constant) for v in node.values)
    return False


def _identity(path: str, kind: str, node: ast.AST, occurrence: int) -> str:
    payload = json.dumps(
        [path, kind, ast.dump(node, annotate_fields=True, include_attributes=False), occurrence],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:24]


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.direct: set[str] = set()       # names bound to inspect.getmembers
        self.modules: set[str] = set()      # names bound to inspect module
        self.foreign: set[str] = set()      # same spelling, other source
        self.shadowed: set[str] = set()
        self.star = False
        self.conditional = False
        self.findings: list[dict[str, Any]] = []
        self.safe = 0
        self.dynamic = 0
        self.foreign_sites = 0
        self.unknown_reasons: list[str] = []
        self._seen: Counter[str] = Counter()
        self._parents: list[ast.AST] = []

    # -- binding collection (module level, first pass via walk in scan) --
    def collect(self, tree: ast.Module) -> None:
        for node in tree.body:
            self._collect_stmt(node, conditional=False)
        # Any later rebinding of a tracked name shadows it.
        for node in ast.walk(tree):
            targets: list[ast.AST] = []
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
                targets = list(getattr(node, "targets", [getattr(node, "target", None)]))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in self.direct | self.modules:
                    self.shadowed.add(node.name)
            for target in targets:
                for sub in ast.walk(target) if target is not None else []:
                    if isinstance(sub, ast.Name) and sub.id in self.direct | self.modules:
                        self.shadowed.add(sub.id)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                args = node.args
                params = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
                if args.vararg:
                    params.append(args.vararg.arg)
                if args.kwarg:
                    params.append(args.kwarg.arg)
                for param in params:
                    if param in self.direct | self.modules:
                        self.shadowed.add(param)

    def _collect_stmt(self, node: ast.stmt, conditional: bool) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if alias.name == "inspect":
                    (self.modules.add(bound))
                    if conditional:
                        self.conditional = True
                elif bound == "getmembers":
                    self.foreign.add(bound)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    self.star = True
                    continue
                bound = alias.asname or alias.name
                if node.module == "inspect" and alias.name == "getmembers" and node.level == 0:
                    self.direct.add(bound)
                    if conditional:
                        self.conditional = True
                elif bound == "getmembers":
                    self.foreign.add(bound)
        elif isinstance(node, (ast.If, ast.Try, ast.TryStar)):
            bodies = [node.body, getattr(node, "orelse", [])]
            if isinstance(node, (ast.Try, ast.TryStar)):
                bodies += [h.body for h in node.handlers] + [node.finalbody]
            for body in bodies:
                for stmt in body:
                    self._collect_stmt(stmt, conditional=True)

    def _identity_of(self, node: ast.AST) -> str | None:
        """'target', 'foreign', 'unknown', or None for a name/attribute."""
        if isinstance(node, ast.Name):
            if node.id in self.shadowed and node.id in self.direct:
                return "unknown"
            if node.id in self.direct:
                return "target"
            if node.id in self.foreign:
                return "foreign"
            if node.id == "getmembers":
                return "unknown"
            return None
        if isinstance(node, ast.Attribute) and node.attr == "getmembers":
            if isinstance(node.value, ast.Name):
                if node.value.id in self.shadowed and node.value.id in self.modules:
                    return "unknown"
                if node.value.id in self.modules:
                    return "target"
                if node.value.id == "inspect":
                    return "unknown"
            return "foreign"
        return None

    def _add(self, kind: str, node: ast.AST) -> None:
        key = f"{kind}:{ast.dump(node, include_attributes=False)}"
        occurrence = self._seen[key]
        self._seen[key] += 1
        self.findings.append(
            {
                "kind": kind,
                "path": self.path,
                "line": getattr(node, "lineno", 0),
                "identity": _identity(self.path, kind, node, occurrence),
            }
        )

    def _judge_call(self, node: ast.Call) -> None:
        if any(isinstance(a, ast.Starred) for a in node.args) or any(
            kw.arg is None for kw in node.keywords
        ):
            self.dynamic += 1
            return
        keywords = [kw.arg for kw in node.keywords]
        if len(node.args) > 2 or len(keywords) != len(set(keywords)):
            self._add("getmembers_call", node)
            return
        if any(k not in {"object", "predicate"} for k in keywords):
            self._add("getmembers_call", node)
            return
        if len(node.args) >= 1 and "object" in keywords:
            self._add("getmembers_call", node)
            return
        if len(node.args) >= 2 and "predicate" in keywords:
            self._add("getmembers_call", node)
            return
        if not node.args and "object" not in keywords:
            self._add("getmembers_call", node)
            return
        predicate = None
        if len(node.args) == 2:
            predicate = node.args[1]
        else:
            for kw in node.keywords:
                if kw.arg == "predicate":
                    predicate = kw.value
        if predicate is not None and _literal(predicate) and not (
            isinstance(predicate, ast.Constant) and predicate.value is None
        ):
            self._add("getmembers_shape", node)
        else:
            self.safe += 1

    def visit(self, node: ast.AST) -> Any:  # noqa: C901 - context dispatch
        parent = self._parents[-1] if self._parents else None
        if isinstance(node, ast.Call):
            func_ident = self._identity_of(node.func)
            if func_ident in {"target", "foreign", "unknown"}:
                if func_ident == "target":
                    if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node in parent.decorator_list:
                        self._add("getmembers_as_decorator", node.func)
                    else:
                        self._judge_call(node)
                elif func_ident == "foreign":
                    self.foreign_sites += 1
                else:
                    self.unknown_reasons.append("unresolved_getmembers_identity")
                self._parents.append(node)
                for child in [*node.args, *node.keywords]:
                    self.visit(child)
                self._parents.pop()
                return None
        ident = self._identity_of(node)
        handled_children = False
        if ident == "foreign":
            self.foreign_sites += 1
            # Do not descend: arguments are not this organ's denominator,
            # but nested target sites inside still count.
            self._parents.append(node)
            for child in ast.iter_child_nodes(node):
                if child is not getattr(node, "func", None):
                    self.visit(child)
            self._parents.pop()
            return None
        if ident == "unknown":
            self.unknown_reasons.append("unresolved_getmembers_identity")
            self._parents.append(node)
            for child in ast.iter_child_nodes(node):
                self.visit(child)
            self._parents.pop()
            return None
        if ident == "target":
            grand = self._parents[-2] if len(self._parents) > 1 else None
            if isinstance(parent, ast.Call) and parent.func is node:
                self._judge_call(parent)
                self._parents.append(node)
                for child in ast.iter_child_nodes(parent):
                    if child is not node:
                        self.visit(child)
                self._parents.pop()
                return None
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node in parent.decorator_list:
                self._add("getmembers_as_decorator", node)
            elif isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) and parent.func.id in {"isinstance", "issubclass"}:
                self._add("getmembers_isinstance", node)
            elif isinstance(parent, ast.Subscript) and parent.value is node:
                self._add("getmembers_subscript", node)
            elif isinstance(parent, ast.ClassDef) and node in parent.bases:
                self._add("getmembers_as_base", node)
            elif isinstance(parent, (ast.arg, ast.AnnAssign)) and getattr(parent, "annotation", None) is node:
                self._add("getmembers_annotation", node)
            elif isinstance(parent, ast.FunctionDef) and parent.returns is node:
                self._add("getmembers_annotation", node)
            elif isinstance(parent, ast.AsyncFunctionDef) and parent.returns is node:
                self._add("getmembers_annotation", node)
            else:
                self._add("bare_getmembers", node)
            return None
        self._parents.append(node)
        for child in ast.iter_child_nodes(node):
            self.visit(child)
        self._parents.pop()
        return None


def scan_sources(
    sources: Any,
    *,
    exclusions: Any = None,
    include_tests: bool = False,
) -> dict[str, Any]:
    """Scan a path→text mapping.  Never raises on garbage input."""
    result: dict[str, Any] = {
        "status": "unknown",
        "clean": False,
        "denominator": 0,
        "safe": 0,
        "findings": [],
        "counts": {kind: 0 for kind in _KINDS},
        "dynamic_skipped": 0,
        "foreign_sites": 0,
        "exempt_sites": 0,
        "excluded": 0,
        "unused_exclusions": [],
        "unknown_reasons": [],
    }
    if not isinstance(sources, Mapping) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in sources.items()
    ):
        result["status"] = "bad_input"
        result["unknown_reasons"] = ["bad_input"]
        return result
    if not sources:
        result["status"] = "no_sources"
        result["unknown_reasons"] = ["no_sources"]
        return result
    excluded_ids: set[str] = set()
    if exclusions is not None:
        if isinstance(exclusions, (str, bytes)) or not hasattr(exclusions, "__iter__"):
            result["status"] = "bad_input"
            result["unknown_reasons"] = ["bad_input"]
            return result
        excluded_ids = {str(item) for item in exclusions}

    used: set[str] = set()
    for path in sorted(sources):
        text = sources[path]
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            result["unknown_reasons"].append(f"parse_error:{path}")
            continue
        scanner = _Scanner(path)
        scanner.collect(tree)
        if scanner.star:
            result["unknown_reasons"].append(f"star_import:{path}")
        if scanner.conditional and (scanner.direct or scanner.modules):
            result["unknown_reasons"].append(f"conditional_import:{path}")
        if scanner.shadowed:
            result["unknown_reasons"].append(f"shadowed:{path}")
        scanner.visit(tree)
        if _is_test_path(path) and not include_tests:
            result["exempt_sites"] += scanner.safe + len(scanner.findings)
            result["dynamic_skipped"] += scanner.dynamic
            result["foreign_sites"] += scanner.foreign_sites
            continue
        result["safe"] += scanner.safe
        result["dynamic_skipped"] += scanner.dynamic
        result["foreign_sites"] += scanner.foreign_sites
        result["unknown_reasons"].extend(scanner.unknown_reasons)
        for finding in scanner.findings:
            if finding["identity"] in excluded_ids:
                used.add(finding["identity"])
                result["excluded"] += 1
                continue
            result["findings"].append(finding)
            result["counts"][finding["kind"]] += 1
    result["unused_exclusions"] = sorted(excluded_ids - used)
    result["denominator"] = result["safe"] + len(result["findings"]) + result["excluded"]
    result["unknown_reasons"] = sorted(set(result["unknown_reasons"]))
    if result["unknown_reasons"] or result["dynamic_skipped"]:
        result["status"] = "unknown"
    elif result["denominator"] == 0:
        result["status"] = "no_sites"
        result["unknown_reasons"] = ["no_sites"]
    elif result["findings"]:
        result["status"] = "findings"
    else:
        result["status"] = "clean"
        result["clean"] = True
    return result


def check_ratchet(baseline: Any, current: Any) -> dict[str, Any]:
    """Tighten-only: new finding identities fail; unknown cannot pass."""
    if not isinstance(baseline, Mapping) or not isinstance(current, Mapping):
        return {"status": "bad_input", "passed": False, "new": [], "removed": []}
    def ids(scan: Mapping[str, Any]) -> set[str] | None:
        findings = scan.get("findings")
        if not isinstance(findings, list):
            return None
        out = set()
        for item in findings:
            if not isinstance(item, Mapping) or not isinstance(item.get("identity"), str):
                return None
            out.add(item["identity"])
        return out
    base_ids, cur_ids = ids(baseline), ids(current)
    if base_ids is None or cur_ids is None:
        return {"status": "bad_input", "passed": False, "new": [], "removed": []}
    new = sorted(cur_ids - base_ids)
    removed = sorted(base_ids - cur_ids)
    if current.get("status") in {"unknown", "bad_input", "no_sources", "no_sites"} or not current.get("clean", False) and current.get("status") not in {"findings", "clean"}:
        return {"status": "unknown", "passed": False, "new": new, "removed": removed}
    return {
        "status": "passed" if not new else "tightened_violation",
        "passed": not new,
        "new": new,
        "removed": removed,
    }
