"""Predictable-temp-path ratchet (Workshop 46 pure slice).

Statically finds temporary-file sites whose path an attacker (or a
racing sibling process) can predict or pre-create, plus the fd/name
leaks that come with the safe constructors when their fate is dropped:

* ``mktemp_call`` — ``tempfile.mktemp()`` returns a name without
  creating the file; between the call and the open, anyone can plant
  a symlink at that path.  Provenance must be proven from imports.
* ``hardcoded_tmp_path`` — a literal ``/tmp/...`` (or ``/var/tmp/...``)
  path used as a file location instead of a tempfile constructor.
* ``predictable_temp_name`` — a temp path built from a fixed prefix
  plus interpolation/concatenation/join, or ``gettempdir()`` joined
  with a fixed name: guessable, pre-creatable, symlink-plantable.
* ``mkstemp_fd_unclosed`` — ``tempfile.mkstemp()`` hands back a raw
  fd; if the bound fd is never ``os.close``d / ``os.fdopen``ed /
  returned / handed off in the same scope, the descriptor leaks.
* ``named_temp_leak`` — ``NamedTemporaryFile(delete=False)`` bound to
  a name whose ``.name`` is never unlinked/removed/returned/handed
  off in the same scope: the file outlives its purpose forever.

Counted in the denominator, never flagged: ``mkdtemp``,
``TemporaryDirectory``, ``NamedTemporaryFile``/``SpooledTemporaryFile``
with default delete semantics or in a ``with``, ``mkstemp`` whose fd
is closed/fdopen'ed/returned, ``dir="/tmp"`` passed to a tempfile
constructor, and ``/tmp/`` literals used only for validation
(``startswith``/comparison).  Unknown counted, never guessed:
unproven receivers (``thing.mktemp()``), shadowed ``tempfile`` or
imported names, dynamic ``gettempdir()`` joins, and fd/name values
stored into containers/attributes or passed to unknown callables.

Pure stdlib over ``path -> text`` sources.  No wiring, no census.
Verdicts are named, never bare-empty: ``bad_input``, ``no_sources``,
``unknown`` (parse failure / all-exempt), ``no_temp_sites`` (never
"clean" — nothing was examined), ``clean``, ``findings``.
"""

from __future__ import annotations

import ast
import hashlib
from typing import Any

__all__ = ["scan_temp_paths", "ratchet_verdict", "KINDS"]

KINDS = (
    "mktemp_call",
    "hardcoded_tmp_path",
    "predictable_temp_name",
    "mkstemp_fd_unclosed",
    "named_temp_leak",
)

_TMP_PREFIXES = ("/tmp/", "/var/tmp/")
_SAFE_CONSTRUCTORS = {"mkdtemp", "TemporaryDirectory", "SpooledTemporaryFile"}
_TRACKED = _SAFE_CONSTRUCTORS | {"mktemp", "mkstemp", "NamedTemporaryFile",
                                 "gettempdir"}


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return ("tests" in parts or "test" in parts
            or parts[-1].startswith("test_") or parts[-1].endswith("_test.py"))


def _identity(path: str, qualname: str, kind: str, node: ast.AST,
              occurrence: int) -> str:
    dump = ast.dump(node, annotate_fields=True, include_attributes=False)
    digest = hashlib.sha256(dump.encode()).hexdigest()[:12]
    return f"{path}:{qualname}:{kind}:{digest}:{occurrence}"


class _Scope:
    def __init__(self, qualname: str, node: ast.AST) -> None:
        self.qualname = qualname
        self.node = node
        self.own: list[ast.AST] = []          # nodes owned by this scope
        self.shadowed: set[str] = set()


def _collect_scopes(tree: ast.Module) -> list[_Scope]:
    scopes: list[_Scope] = []

    def visit(node: ast.AST, qualname: str, scope: _Scope) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                sub = _Scope(f"{qualname}.{child.name}" if qualname
                             else child.name, child)
                scopes.append(sub)
                for arg in (list(child.args.posonlyargs) + list(child.args.args)
                            + list(child.args.kwonlyargs)):
                    sub.shadowed.add(arg.arg)
                if child.args.vararg:
                    sub.shadowed.add(child.args.vararg.arg)
                if child.args.kwarg:
                    sub.shadowed.add(child.args.kwarg.arg)
                visit(child, sub.qualname, sub)
            elif isinstance(child, ast.ClassDef):
                sub = _Scope(f"{qualname}.{child.name}" if qualname
                             else child.name, child)
                scopes.append(sub)
                visit(child, sub.qualname, sub)
            else:
                scope.own.append(child)
                visit(child, qualname, scope)

    module = _Scope("<module>", tree)
    scopes.append(module)
    visit(tree, "", module)
    # Shadowing: any binding of a name inside a scope shadows imports.
    for scope in scopes:
        for node in scope.own:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                scope.shadowed.add(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                scope.shadowed.add(node.name)
    return scopes


def _imports(tree: ast.Module) -> tuple[set[str], dict[str, str]]:
    """Return (tempfile module aliases, local name -> tempfile attr)."""
    module_aliases: set[str] = set()
    attr_aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "tempfile":
                    module_aliases.add(alias.asname or "tempfile")
        elif isinstance(node, ast.ImportFrom) and node.module == "tempfile":
            for alias in node.names:
                if alias.name in _TRACKED:
                    attr_aliases[alias.asname or alias.name] = alias.name
    return module_aliases, attr_aliases


def _parent_map(tree: ast.AST) -> dict[int, ast.AST]:
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _docstring_ids(tree: ast.Module) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                ids.add(id(node.body[0].value))
    return ids


def scan_temp_paths(sources: Any, *, exempt_tests: bool = False,
                    exclusions: Any = ()) -> dict[str, Any]:
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input",
                "detail": "sources must be a dict of path -> text",
                "findings": [], "counts": {}, "denominator": 0}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "counts": {},
                "denominator": 0}
    if exclusions is None or isinstance(exclusions, (str, bytes)):
        return {"verdict": "bad_input",
                "detail": "exclusions must be an iterable of identities",
                "findings": [], "counts": {}, "denominator": 0}
    try:
        exclusion_set = {str(e) for e in exclusions}
    except TypeError:
        return {"verdict": "bad_input",
                "detail": "exclusions must be an iterable of identities",
                "findings": [], "counts": {}, "denominator": 0}

    findings: list[dict[str, Any]] = []
    counts = {"safe": 0, "unknown": 0, "exempt": 0, "excluded": 0}
    for kind in KINDS:
        counts[kind] = 0
    parse_failures: list[str] = []
    examined = 0

    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt"] += 1
            continue
        examined += 1
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            parse_failures.append(path)
            counts["unknown"] += 1
            continue
        module_aliases, attr_aliases = _imports(tree)
        parents = _parent_map(tree)
        docstrings = _docstring_ids(tree)
        consumed_literals: set[int] = set()
        occurrences: dict[tuple[str, str, str], int] = {}

        def add_finding(kind: str, qualname: str, node: ast.AST,
                        detail: str) -> None:
            dump = ast.dump(node, include_attributes=False)
            key = (qualname, kind, dump)
            occ = occurrences.get(key, 0)
            occurrences[key] = occ + 1
            ident = _identity(path, qualname, kind, node, occ)
            if ident in exclusion_set:
                counts["excluded"] += 1
                exclusion_set.discard(ident)
                return
            counts[kind] += 1
            findings.append({
                "kind": kind, "path": path, "qualname": qualname,
                "identity": ident,
                "line": getattr(node, "lineno", 0), "detail": detail,
            })

        for scope in _collect_scopes(tree):
            own_ids = {id(n) for n in scope.own}
            # Bound-name fates within this scope.
            def fate_of(name: str) -> str:
                """closed / returned / handed_off / stored / dropped."""
                handed = stored = False
                for node in scope.own:
                    if isinstance(node, ast.Call):
                        func = node.func
                        fname = (func.attr if isinstance(func, ast.Attribute)
                                 else func.id if isinstance(func, ast.Name)
                                 else "")
                        args = list(node.args) + [k.value for k in node.keywords]
                        for arg in args:
                            hit = (isinstance(arg, ast.Name) and arg.id == name)
                            hit_name = (isinstance(arg, ast.Attribute)
                                        and arg.attr == "name"
                                        and isinstance(arg.value, ast.Name)
                                        and arg.value.id == name)
                            if hit or hit_name:
                                if fname in {"close", "fdopen", "unlink",
                                             "remove", "rmdir"}:
                                    return "closed"
                                if hit:
                                    handed = True
                                # Passing .name to a reader is mere use,
                                # not an ownership hand-off.
                        # Path(name.name).unlink() / name.unlink()
                        if (isinstance(func, ast.Attribute)
                                and func.attr in {"unlink", "remove"}
                                and isinstance(func.value, ast.Name)
                                and func.value.id == name):
                            return "closed"
                    elif isinstance(node, ast.Return) and node.value is not None:
                        for sub in ast.walk(node.value):
                            if isinstance(sub, ast.Name) and sub.id == name:
                                return "returned"
                    elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                        value = node.value
                        if value is not None:
                            for sub in ast.walk(value):
                                if (isinstance(sub, ast.Name)
                                        and sub.id == name
                                        and sub is not value):
                                    stored = True
                            if isinstance(value, ast.Name) and value.id == name:
                                targets = (node.targets if isinstance(
                                    node, ast.Assign) else [node.target])
                                if any(isinstance(t, (ast.Attribute,
                                                      ast.Subscript))
                                       for t in targets):
                                    stored = True
                if stored:
                    return "stored"
                if handed:
                    return "handed_off"
                return "dropped"

            # Assignment map: target name(s) -> value node, for fate checks.
            assignments: dict[int, list[str]] = {}
            for node in scope.own:
                if isinstance(node, ast.Assign):
                    names: list[str] = []
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            names.append(target.id)
                        elif isinstance(target, (ast.Tuple, ast.List)):
                            names.extend(e.id if isinstance(e, ast.Name)
                                         else "" for e in target.elts)
                    assignments[id(node.value)] = names

            for node in scope.own:
                # --- tempfile constructor / mktemp / mkstemp calls ---
                if isinstance(node, ast.Call):
                    func = node.func
                    attr: str | None = None
                    proven = False
                    if (isinstance(func, ast.Attribute)
                            and func.attr in _TRACKED
                            and isinstance(func.value, ast.Name)):
                        attr = func.attr
                        proven = (func.value.id in module_aliases
                                  and func.value.id not in scope.shadowed)
                        if not proven:
                            # Shadowed tempfile or unproven receiver.
                            counts["unknown"] += 1
                            continue
                    elif isinstance(func, ast.Name) and func.id in attr_aliases:
                        attr = attr_aliases[func.id]
                        proven = func.id not in scope.shadowed
                        if not proven:
                            counts["unknown"] += 1
                            continue
                    elif (isinstance(func, ast.Attribute)
                            and func.attr in {"mktemp", "mkstemp",
                                              "NamedTemporaryFile"}):
                        counts["unknown"] += 1  # unproven receiver
                        continue
                    if attr is not None and proven:
                        if attr == "mktemp":
                            add_finding("mktemp_call", scope.qualname, node,
                                        "tempfile.mktemp() name is "
                                        "predictable/pre-creatable")
                        elif attr in _SAFE_CONSTRUCTORS:
                            counts["safe"] += 1
                        elif attr == "gettempdir":
                            pass  # judged at the join site, if any
                        elif attr == "mkstemp":
                            names = assignments.get(id(node), [])
                            parent = parents.get(id(node))
                            if isinstance(parent, ast.Expr):
                                add_finding(
                                    "mkstemp_fd_unclosed", scope.qualname,
                                    node, "mkstemp() result discarded; "
                                          "fd leaks")
                            elif names and names[0]:
                                fate = fate_of(names[0])
                                if fate == "closed" or fate == "returned":
                                    counts["safe"] += 1
                                elif fate in {"stored", "handed_off"}:
                                    counts["unknown"] += 1
                                else:
                                    add_finding(
                                        "mkstemp_fd_unclosed",
                                        scope.qualname, node,
                                        f"mkstemp fd {names[0]!r} never "
                                        "closed/fdopen'ed/returned")
                            else:
                                counts["unknown"] += 1
                        elif attr == "NamedTemporaryFile":
                            delete_false = any(
                                kw.arg == "delete"
                                and isinstance(kw.value, ast.Constant)
                                and kw.value.value is False
                                for kw in node.keywords)
                            parent = parents.get(id(node))
                            in_with = isinstance(parent, ast.withitem)
                            if not delete_false or in_with:
                                counts["safe"] += 1
                            else:
                                names = assignments.get(id(node), [])
                                if names and names[0]:
                                    fate = fate_of(names[0])
                                    if fate in {"closed", "returned"}:
                                        counts["safe"] += 1
                                    elif fate in {"stored", "handed_off"}:
                                        counts["unknown"] += 1
                                    else:
                                        add_finding(
                                            "named_temp_leak",
                                            scope.qualname, node,
                                            "NamedTemporaryFile(delete=False) "
                                            f"{names[0]!r} never unlinked/"
                                            "returned")
                                elif isinstance(parent, ast.Expr):
                                    add_finding(
                                        "named_temp_leak", scope.qualname,
                                        node, "NamedTemporaryFile("
                                              "delete=False) discarded; "
                                              "file leaks")
                                else:
                                    counts["unknown"] += 1
                        continue
                    # --- os.path.join temp constructions ---
                    is_join = (
                        (isinstance(func, ast.Attribute) and func.attr == "join")
                        or (isinstance(func, ast.Name) and func.id == "join"))
                    if is_join and node.args:
                        first = node.args[0]
                        first_tmp = (isinstance(first, ast.Constant)
                                     and isinstance(first.value, str)
                                     and first.value.startswith(_TMP_PREFIXES
                                                                + ("/tmp",)))
                        gettemp = False
                        if isinstance(first, ast.Call):
                            f0 = first.func
                            gettemp = (
                                (isinstance(f0, ast.Attribute)
                                 and f0.attr == "gettempdir"
                                 and isinstance(f0.value, ast.Name)
                                 and f0.value.id in module_aliases
                                 and f0.value.id not in scope.shadowed)
                                or (isinstance(f0, ast.Name)
                                    and attr_aliases.get(f0.id) == "gettempdir"
                                    and f0.id not in scope.shadowed))
                        if first_tmp or gettemp:
                            consumed_literals.add(id(first))
                            rest_fixed = all(
                                isinstance(a, ast.Constant)
                                and isinstance(a.value, str)
                                for a in node.args[1:])
                            if first_tmp:
                                add_finding(
                                    "predictable_temp_name", scope.qualname,
                                    node, "temp path joined from a fixed "
                                          "/tmp prefix")
                            elif rest_fixed and len(node.args) > 1:
                                add_finding(
                                    "predictable_temp_name", scope.qualname,
                                    node, "gettempdir() joined with a "
                                          "fixed name")
                            else:
                                counts["unknown"] += 1
                            continue
                # --- f-string / concat temp constructions ---
                if isinstance(node, ast.JoinedStr) and node.values:
                    first = node.values[0]
                    if (isinstance(first, ast.Constant)
                            and isinstance(first.value, str)
                            and first.value.startswith(_TMP_PREFIXES)):
                        consumed_literals.add(id(first))
                        add_finding("predictable_temp_name", scope.qualname,
                                    node, "f-string temp path from a fixed "
                                          "/tmp prefix")
                        continue
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                    left = node.left
                    if (isinstance(left, ast.Constant)
                            and isinstance(left.value, str)
                            and left.value.startswith(_TMP_PREFIXES)):
                        consumed_literals.add(id(left))
                        add_finding("predictable_temp_name", scope.qualname,
                                    node, "concatenated temp path from a "
                                          "fixed /tmp prefix")
                        continue
                # --- bare hardcoded literals ---
                if (isinstance(node, ast.Constant)
                        and isinstance(node.value, str)
                        and node.value.startswith(_TMP_PREFIXES)
                        and id(node) not in docstrings
                        and id(node) not in consumed_literals):
                    parent = parents.get(id(node))
                    # dir="/tmp/..." to a tempfile constructor: safe.
                    if isinstance(parent, ast.keyword) and parent.arg == "dir":
                        counts["safe"] += 1
                        continue
                    # Validation contexts: startswith/endswith/compare.
                    if isinstance(parent, ast.Call) and isinstance(
                            parent.func, ast.Attribute) and parent.func.attr in {
                            "startswith", "endswith"}:
                        counts["safe"] += 1
                        continue
                    if isinstance(parent, (ast.Compare, ast.Tuple, ast.List)):
                        counts["safe"] += 1
                        continue
                    if isinstance(parent, ast.JoinedStr):
                        continue  # handled at the JoinedStr
                    add_finding("hardcoded_tmp_path", scope.qualname, node,
                                f"hardcoded temp path {node.value!r}")

    denominator = (counts["safe"] + counts["unknown"]
                   + sum(counts[k] for k in KINDS))
    result: dict[str, Any] = {
        "findings": findings,
        "counts": counts,
        "denominator": denominator,
        "parse_failures": parse_failures,
        "unused_exclusions": sorted(exclusion_set),
    }
    if parse_failures:
        result["verdict"] = "unknown"
    elif examined == 0:
        result["verdict"] = "unknown"
        result["detail"] = "all sources exempt; nothing examined"
    elif denominator == 0:
        result["verdict"] = "no_temp_sites"
    elif findings:
        result["verdict"] = "findings"
    elif counts["unknown"]:
        result["verdict"] = "unknown"
    else:
        result["verdict"] = "clean"
    return result


def ratchet_verdict(scan: Any, baseline: Any) -> dict[str, Any]:
    """Tighten-only ratchet against a baseline of finding identities.

    ``baseline`` is a list of identities or ``{"identities": [...],
    "total": n}``.  A new identity is a regression even when the
    total falls; stale baseline identities are named, never silently
    dropped; an unknown scan can never pass.
    """
    if not isinstance(scan, dict) or "verdict" not in scan:
        return {"verdict": "bad_input",
                "detail": "scan must be a scan_temp_paths result"}
    if isinstance(baseline, dict):
        identities = baseline.get("identities")
        total = baseline.get("total")
    else:
        identities, total = baseline, None
    if (not isinstance(identities, (list, tuple, set))
            or not all(isinstance(i, str) for i in identities)):
        return {"verdict": "bad_input",
                "detail": "baseline identities must be a list of strings"}
    if scan["verdict"] in {"bad_input", "no_sources", "unknown",
                           "no_temp_sites"}:
        return {"verdict": "unknown",
                "detail": f"scan verdict {scan['verdict']!r} cannot pass "
                          "a ratchet"}
    current = {f["identity"] for f in scan.get("findings", [])}
    base = set(identities)
    new = sorted(current - base)
    stale = sorted(base - current)
    if new:
        return {"verdict": "regression", "new": new, "stale": stale,
                "current_total": len(current),
                "baseline_total": total if total is not None else len(base)}
    if stale:
        return {"verdict": "tighten", "new": [], "stale": stale,
                "current_total": len(current),
                "baseline_total": total if total is not None else len(base)}
    return {"verdict": "pass", "new": [], "stale": [],
            "current_total": len(current),
            "baseline_total": total if total is not None else len(base)}
