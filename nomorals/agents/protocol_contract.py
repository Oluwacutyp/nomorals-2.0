"""Protocol-contract ratchet (Workshop 91).

Pure stdlib, parse-only judge over path->text sources.  Finds same-source
``typing.Protocol`` classes and references that break the protocol contract
in ways CPython rejects at class-creation or check time:

- a protocol class also inheriting a provably non-protocol base
  (``class P(Base, Protocol)`` -- "Protocols can only inherit from other
  protocols"; ``object`` beside ``Protocol`` is an MRO error, ``Generic``
  is exempt);
- ``@runtime_checkable`` on a class provably not a protocol (including a
  concrete subclass of a protocol), the ``@runtime_checkable()`` call
  form, and ``@runtime_checkable`` on a function;
- module-level instantiation of a same-source protocol class with no
  ``__init__`` of its own or inherited from a same-source protocol parent
  ("Protocols cannot be instantiated"; a protocol defining ``__init__``
  is instantiable in CPython and is counted safe, never judged);
- ``isinstance``/``issubclass`` against a same-source protocol that is not
  runtime-checkable (own decorator or inherited from a same-source
  protocol parent), and ``issubclass`` against a runtime protocol with a
  provable non-method member (annotated/assigned data, ``@property``;
  ``isinstance`` against a data protocol is legal and counted safe);
- duplicate member definitions in a protocol body, where the last
  definition silently discards the first.

Safe counterparts are counted beside findings: plain protocols, runtime
protocols, concrete subclasses, data-protocol ``isinstance``, method-only
``issubclass``, and ``__init__``-bearing protocol instantiation.  Anything
unprovable -- unknown bases, shadowed ``Protocol``/``runtime_checkable``/
``isinstance``/``issubclass`` names, conditional definitions, unknown
decorators or member shapes, ambiguous duplicate class names, parse
errors -- is counted unknown, never guessed, and blocks a clean verdict.
References to names not defined in the same source are outside the
denominator, never counted safe.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
METHOD_DECORATORS = {"staticmethod", "classmethod", "abstractmethod", "overload"}
DATA_DECORATORS = {"property", "cached_property"}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _base_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    return None


def _decorator_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


class _ClassInfo:
    def __init__(self, node, qualname):
        self.node = node
        self.qualname = qualname
        self.bases = [_base_name(b) for b in node.bases]
        self.members = []        # (name, "method"|"data"|"unknown")
        self.has_init = False
        self.unknown = 0
        self.runtime = False
        self.runtime_call = False
        self.unknown_decorator = False


def _member_kind(stmt):
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        decs = [_decorator_name(d) for d in stmt.decorator_list]
        if any(d in DATA_DECORATORS for d in decs):
            return "data"
        if all(d in METHOD_DECORATORS for d in decs):
            return "method"
        return "unknown"
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return "data"
    if isinstance(stmt, ast.Assign):
        if isinstance(stmt.value, ast.Lambda):
            return "method"
        if isinstance(stmt.value, (ast.Constant, ast.List, ast.Tuple,
                                   ast.Dict, ast.Set)):
            return "data"
        return "unknown"
    if isinstance(stmt, ast.ClassDef):
        return "data"
    return None


def _member_names(stmt):
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [stmt.name]
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return [stmt.target.id]
    if isinstance(stmt, ast.Assign):
        return [t.id for t in stmt.targets if isinstance(t, ast.Name)]
    return []


def _fill(info, aliases):
    for dec in info.node.decorator_list:
        if isinstance(dec, ast.Call):
            name = _decorator_name(dec.func)
            canon = aliases.get(name, name)
            if canon == "runtime_checkable":
                info.runtime_call = True
            else:
                info.unknown_decorator = True
            continue
        name = _decorator_name(dec)
        canon = aliases.get(name, name)
        if canon == "runtime_checkable":
            info.runtime = True
        elif name is None:
            info.unknown_decorator = True
    for stmt in info.node.body:
        kind = _member_kind(stmt)
        for name in _member_names(stmt):
            if name == "__init__" and isinstance(
                    stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                info.has_init = True
            if kind is not None and not name.startswith("__"):
                info.members.append((name, kind))
        if isinstance(stmt, (ast.If, ast.Try)) or (
                hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)):
            for sub in ast.walk(stmt):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    info.unknown += 1


def _module_bindings(tree):
    """Canonical typing aliases and shadowed protocol/check names."""
    aliases, shadowed = {}, set()
    watched = {"Protocol", "runtime_checkable", "isinstance", "issubclass"}
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                bound = alias.asname or alias.name
                if stmt.module in ("typing", "typing_extensions") and \
                        alias.name in ("Protocol", "runtime_checkable"):
                    aliases[bound] = alias.name
                elif bound in watched:
                    shadowed.add(bound)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound in watched:
                    shadowed.add(bound)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            if stmt.name in watched:
                shadowed.add(stmt.name)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in targets:
                for node in ast.walk(target):
                    if isinstance(node, ast.Name) and node.id in watched:
                        shadowed.add(node.id)
    return aliases, shadowed


def scan(sources, exempt_tests=False, exclusions=()):
    """Judge protocol contracts in {path: text}. Returns a verdict dict."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "unknown": 0,
                "sites": 0, "safe": {}}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": 0,
                "sites": 0, "safe": {}}
    exclusions = tuple(exclusions or ())
    findings, unknown, sites = [], 0, 0
    safe = {"plain_protocol": 0, "runtime_protocol": 0,
            "concrete_subclass": 0, "data_protocol_isinstance": 0,
            "method_protocol_issubclass": 0, "init_protocol_instantiation": 0}
    exempted, excluded_hits, seen = 0, set(), {}

    def add(path, qual, kind, detail):
        key = (path, qual, kind, detail)
        occ = seen.get(key, 0)
        seen[key] = occ + 1
        ident = _identity(path, qual, kind, detail, occ)
        label = f"{path}:{qual}:{kind}"
        if ident in exclusions or label in exclusions:
            excluded_hits.add(ident if ident in exclusions else label)
            return
        findings.append({"id": ident, "path": path, "class": qual,
                         "kind": kind, "detail": detail})

    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            exempted += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            unknown += 1
            continue
        aliases, shadowed = _module_bindings(tree)
        protocol_names = {n for n, c in aliases.items() if c == "Protocol"}
        protocol_names.add("Protocol")
        protocol_names -= shadowed

        classes = {}

        def collect(node, prefix, conditional):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    qual = f"{prefix}{child.name}"
                    info = _ClassInfo(child, qual)
                    _fill(info, aliases)
                    if conditional:
                        info.unknown += 1
                    classes.setdefault(qual, []).append(info)
                    collect(child, qual + ".", conditional)
                elif isinstance(child, (ast.If, ast.Try)) or (
                        hasattr(ast, "TryStar")
                        and isinstance(child, ast.TryStar)):
                    collect(child, prefix, True)
                else:
                    collect(child, prefix, conditional)

        collect(tree, "", False)
        by_name = {}
        for infos in classes.values():
            for info in infos:
                by_name.setdefault(info.node.name, []).append(info)

        def is_protocol(info):
            return any(b in protocol_names for b in info.bases)

        def ancestors(info, depth=0):
            """Same-source protocol ancestors; None if any base unprovable."""
            if depth > 8:
                return None
            out, unprovable = [], False
            for base in info.bases:
                if base in protocol_names or base == "Generic":
                    continue
                candidates = by_name.get(base, []) if base else []
                if not candidates:
                    unprovable = True
                    continue
                for cand in candidates:
                    if is_protocol(cand):
                        out.append(cand)
                        sub = ancestors(cand, depth + 1)
                        if sub is None:
                            unprovable = True
                        else:
                            out.extend(sub)
            return None if unprovable else out

        def runtime_state(info):
            """True/False/None: runtime-checkable, own or inherited."""
            if info.runtime:
                return True
            anc = ancestors(info)
            if anc is None:
                return None
            return any(a.runtime for a in anc)

        def member_kinds(info):
            """name -> kind over own + same-source ancestors; None unknown."""
            anc = ancestors(info)
            if anc is None:
                return None
            kinds = {}
            for owner in list(reversed(anc)) + [info]:
                for name, kind in owner.members:
                    kinds[name] = kind
            return kinds

        def has_init(info):
            if info.has_init:
                return True
            anc = ancestors(info)
            if anc is None:
                return None
            return any(a.has_init for a in anc)

        for qual, infos in classes.items():
            for info in infos:
                proto = is_protocol(info)
                unknown += info.unknown
                if info.node.keywords:
                    unknown += 1
                    continue
                if not proto and not info.runtime and not info.runtime_call:
                    # Concrete subclass of a same-source protocol: safe.
                    if any(b in by_name and any(is_protocol(c)
                                                for c in by_name[b])
                           for b in info.bases if b):
                        sites += 1
                        safe["concrete_subclass"] += 1
                    continue
                sites += 1
                if info.runtime_call:
                    add(path, qual, "invalid_runtime_checkable_call",
                        info.node.name)
                if info.unknown_decorator:
                    unknown += 1
                if proto:
                    if info.runtime:
                        safe["runtime_protocol"] += 1
                    else:
                        safe["plain_protocol"] += 1
                    for base in info.bases:
                        if base in protocol_names or base == "Generic":
                            continue
                        if base == "object":
                            add(path, qual, "protocol_non_protocol_base", base)
                            continue
                        candidates = by_name.get(base, []) if base else []
                        if not candidates:
                            unknown += 1
                        elif all(not is_protocol(c) for c in candidates):
                            add(path, qual, "protocol_non_protocol_base", base)
                    counts = {}
                    for name, _kind in info.members:
                        counts[name] = counts.get(name, 0) + 1
                    for name, count in counts.items():
                        if count > 1:
                            add(path, qual, "duplicate_protocol_member", name)
                elif info.runtime:
                    # Provably not a protocol only if every base is known
                    # and none is Protocol (checked above).
                    known = all(
                        b == "object" or b == "Generic" or b in by_name
                        for b in info.bases if b) and all(info.bases)
                    if known:
                        add(path, qual, "runtime_checkable_non_protocol",
                            info.node.name)
                    else:
                        unknown += 1

        # @runtime_checkable on a function.
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in stmt.decorator_list:
                    name = _decorator_name(
                        dec.func if isinstance(dec, ast.Call) else dec)
                    if aliases.get(name, name) == "runtime_checkable" and \
                            "runtime_checkable" not in shadowed:
                        sites += 1
                        kind = ("invalid_runtime_checkable_call"
                                if isinstance(dec, ast.Call)
                                else "runtime_checkable_non_protocol")
                        add(path, stmt.name, kind, stmt.name)

        def resolve(name):
            candidates = by_name.get(name, [])
            if len(candidates) != 1:
                return None, bool(candidates)
            return candidates[0], False

        # Module-level instantiation and isinstance/issubclass references.
        for stmt in tree.body:
            calls = [n for n in ast.walk(stmt) if isinstance(n, ast.Call)]
            if isinstance(stmt, (ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                continue
            for call in calls:
                func = call.func
                if isinstance(func, ast.Name) and func.id not in shadowed \
                        and func.id in by_name:
                    info, ambiguous = resolve(func.id)
                    if ambiguous:
                        unknown += 1
                        continue
                    if info is not None and is_protocol(info):
                        sites += 1
                        init = has_init(info)
                        if init is True:
                            safe["init_protocol_instantiation"] += 1
                        elif init is None:
                            unknown += 1
                        else:
                            add(path, info.qualname,
                                "protocol_instantiation", func.id)
                    continue
                if not (isinstance(func, ast.Name)
                        and func.id in ("isinstance", "issubclass")
                        and func.id not in shadowed and len(call.args) >= 2):
                    continue
                targets = call.args[1].elts if isinstance(
                    call.args[1], ast.Tuple) else [call.args[1]]
                for target in targets:
                    if not (isinstance(target, ast.Name)
                            and target.id in by_name):
                        continue
                    info, ambiguous = resolve(target.id)
                    if ambiguous:
                        unknown += 1
                        continue
                    if info is None or not is_protocol(info):
                        continue
                    sites += 1
                    runtime = runtime_state(info)
                    if runtime is None:
                        unknown += 1
                        continue
                    if not runtime:
                        add(path, info.qualname,
                            "runtime_check_non_runtime_protocol", func.id)
                        continue
                    kinds = member_kinds(info)
                    if kinds is None or "unknown" in kinds.values():
                        unknown += 1
                        continue
                    has_data = "data" in kinds.values()
                    if func.id == "issubclass" and has_data:
                        add(path, info.qualname,
                            "protocol_issubclass_data_member", target.id)
                    elif func.id == "isinstance" and has_data:
                        safe["data_protocol_isinstance"] += 1
                    elif func.id == "issubclass":
                        safe["method_protocol_issubclass"] += 1

    unused = [e for e in exclusions if e not in excluded_hits]
    if sites == 0 and not findings:
        verdict = "unknown" if unknown else "no_sites"
    elif findings:
        verdict = "findings"
    elif unknown:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "sites": sites, "safe": safe, "exempted": exempted,
            "exclusions_used": sorted(excluded_hits),
            "exclusions_unused": unused}


def check_ratchet(baseline_ids, result):
    """Tighten-only: current finding ids must be a subset of the baseline."""
    if not isinstance(baseline_ids, (list, tuple, set)) \
            or not isinstance(result, dict):
        return {"verdict": "bad_input"}
    if result.get("verdict") in ("bad_input", "no_sources", "unknown",
                                 "no_sites"):
        return {"verdict": "unknown_scan", "passed": False}
    current = {f["id"] for f in result.get("findings", [])}
    baseline = set(baseline_ids)
    new = sorted(current - baseline)
    return {"verdict": "regression" if new else "ok", "passed": not new,
            "new": new, "fixed": sorted(baseline - current),
            "current_total": len(current), "baseline_total": len(baseline)}
