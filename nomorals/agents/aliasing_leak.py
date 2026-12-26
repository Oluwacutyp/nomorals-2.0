"""Aliasing-leak ratchet (Workshop 44).

Pure stdlib static scan over ``path -> text`` sources.  Finds places where a
mutable object is shared across an ownership boundary without a copy, so one
side can silently mutate the other's state:

* ``mutable_class_attribute`` -- a list/dict/set (literal, constructor or
  comprehension) bound in a class body: every instance shares one object,
  and ``self.x.append(...)`` mutates it for all of them.  ``ClassVar`` and
  ``Final`` annotations are counted as deliberate, never flagged.
* ``dataclass_shared_default`` -- ``field(default=[...])`` (or a plain
  mutable default) in a ``@dataclass``: one object shared by every instance
  that does not pass the field.  ``default_factory`` is counted safe.
* ``stored_caller_mutable`` -- ``self.x = items`` where ``items`` is a
  parameter annotated with a concrete mutable type: the caller keeps a
  reference and can mutate the object's internals after construction
  (``items or []`` aliases just the same when truthy).  Copying on store
  (``list(items)``, ``dict(items)``, ``items.copy()``, ``[*items]`` ...)
  is counted safe; unannotated / abstractly-annotated parameters are
  counted unknown, never guessed.
* ``returned_internal_mutable`` / ``yielded_internal_mutable`` -- returning
  (or yielding) ``self.x`` where ``x`` is proven mutable in the same class
  (mutable literal/constructor/comprehension assignment, a stored caller
  mutable, a mutable class attribute, or a mutable type annotation).
  Returning a copy / immutable view is counted safe; returning an
  attribute of unknown provenance is counted unknown, never guessed.
* ``shared_mutable_targets`` -- one mutable object bound to two targets
  (``self.a = self.b = []``) or ``self.a = self.b`` where ``b`` is proven
  mutable: mutating through one name mutates through the other.

Mutable *default arguments* are counted in the denominator as covered by
ruff B006 (the ``B`` family is selected in pyproject) and never flagged
here -- this organ does not duplicate that rule.  Module-level mutable
globals are Workshop 25's organ, not this one.

Honesty rules, shared with the other workshop ratchets: garbage input is
``bad_input`` naming the field, empty input is ``no_sources``, a scan with
no aliasing sites at all is ``no_alias_sites`` (never "clean"), parse
failures and all-exempt scans are ``unknown``, test files are exempt and
counted unless opted in, exclusions are counted and unused exclusions are
named, site identity is stable across line moves, and the ratchet is
tighten-only: a new site regresses even when the total falls, and an
unknown scan cannot pass.

Slice 1 is pure: no wiring, no census move.  Slice 2 (repo door, baseline
file, CI gate) is named in the PR.  Residuals: deliberate shared-registry
class attributes need the ``ClassVar`` marker or an exclusion; a getter
that intentionally hands out the live object (documented live view) needs
an exclusion; cross-module provenance is unknown, never guessed.
"""

from __future__ import annotations

import ast
import hashlib
from collections import Counter

__all__ = ["scan_sources", "check_ratchet", "validate_baseline_transition"]

_BASELINE_VERSION = 1

_MUTABLE_CTORS = {
    "list", "dict", "set", "bytearray", "defaultdict", "Counter", "deque",
    "OrderedDict",
}
_MUTABLE_ANNOTATIONS = {
    "list", "dict", "set", "bytearray", "defaultdict", "Counter", "deque",
    "OrderedDict", "List", "Dict", "Set", "Bytearray", "DefaultDict",
    "Deque",
}
_ABSTRACT_ANNOTATIONS = {
    "Sequence", "MutableSequence", "Mapping", "MutableMapping", "Iterable",
    "Collection", "MutableSet", "AbstractSet", "Container", "Any",
}
_IMMUTABLE_ANNOTATIONS = {
    "tuple", "frozenset", "str", "bytes", "int", "float", "bool", "complex",
    "Tuple", "FrozenSet", "FrozenSet", "None",
}
_COPY_CALLS = {
    "list", "dict", "set", "tuple", "frozenset", "sorted", "copy",
    "deepcopy", "MappingProxyType", "bytearray",
}


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _annotation_names(node) -> set:
    names = set()
    if node is None:
        return names
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.add(child.id)
        elif isinstance(child, ast.Attribute):
            names.add(child.attr)
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            names.update(
                tok for tok in
                "".join(c if c.isalnum() or c == "_" else " " for c in child.value).split()
            )
    return names


def _mutable_expr(node) -> bool:
    """True when the expression provably builds a fresh mutable object."""
    if isinstance(node, (ast.List, ast.Dict, ast.Set,
                         ast.ListComp, ast.DictComp, ast.SetComp)):
        return True
    if isinstance(node, ast.Call):
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else None)
        return name in _MUTABLE_CTORS
    return False


def _copy_expr(node) -> bool:
    """True when the expression provably copies / freezes its operand."""
    if isinstance(node, (ast.List, ast.Dict, ast.Set,
                         ast.ListComp, ast.DictComp, ast.SetComp)):
        return True  # fresh container, whatever it was built from
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        return True  # x[:] shallow copy
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in ("copy", "deepcopy"):
            return True
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else None)
        return name in _COPY_CALLS
    return False


def _self_attr(node, self_name):
    """Attribute name when node is ``<self_name>.<attr>``, else None."""
    if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == self_name):
        return node.attr
    return None


class _FileScan:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.safe = 0
        self.unknown = 0
        self.covered = 0
        self._seen = Counter()

    def flag(self, kind, qualname, name, node, detail):
        base = f"{self.path}|{kind}|{qualname}|{name}"
        self._seen[base] += 1
        identity = base if self._seen[base] == 1 else f"{base}#{self._seen[base]}"
        self.findings.append({
            "identity": identity,
            "kind": kind,
            "path": self.path,
            "qualname": qualname,
            "name": name,
            "line": getattr(node, "lineno", None),
            "detail": detail,
            "fingerprint": hashlib.sha256(identity.encode()).hexdigest()[:12],
        })


def _is_dataclass(cls: ast.ClassDef) -> bool:
    for dec in cls.decorator_list:
        node = dec.func if isinstance(dec, ast.Call) else dec
        name = node.id if isinstance(node, ast.Name) else (
            node.attr if isinstance(node, ast.Attribute) else None)
        if name == "dataclass":
            return True
    return False


def _field_call(node):
    """(has_default_mutable, has_factory) for a dataclasses.field(...) call."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    name = func.id if isinstance(func, ast.Name) else (
        func.attr if isinstance(func, ast.Attribute) else None)
    if name != "field":
        return None
    default_mutable = False
    has_factory = False
    for kw in node.keywords:
        if kw.arg == "default" and _mutable_expr(kw.value):
            default_mutable = True
        if kw.arg == "default_factory":
            has_factory = True
    return default_mutable, has_factory


def _scan_class(scan: _FileScan, cls: ast.ClassDef, qualname: str):
    dataclass = _is_dataclass(cls)
    # Provenance pass: which attributes are proven mutable / immutable.
    mutable_attrs = set()
    immutable_attrs = set()
    methods = []
    for stmt in cls.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods.append(stmt)
            self_name = stmt.args.args[0].arg if stmt.args.args else "self"
            for node in ast.walk(stmt):
                targets, value, annotation = [], None, None
                if isinstance(node, ast.Assign):
                    targets, value = node.targets, node.value
                elif isinstance(node, ast.AnnAssign):
                    targets, value, annotation = [node.target], node.value, node.annotation
                for target in targets:
                    attr = _self_attr(target, self_name)
                    if attr is None:
                        continue
                    if _mutable_expr(value) or (
                            _annotation_names(annotation) & _MUTABLE_ANNOTATIONS):
                        mutable_attrs.add(attr)
                    elif _annotation_names(annotation) & _IMMUTABLE_ANNOTATIONS:
                        immutable_attrs.add(attr)
        elif isinstance(stmt, ast.ClassDef):
            _scan_class(scan, stmt, f"{qualname}.{stmt.name}")
        else:
            # Class-level bindings.
            targets, value, annotation = [], None, None
            if isinstance(stmt, ast.Assign):
                targets, value = stmt.targets, stmt.value
            elif isinstance(stmt, ast.AnnAssign):
                targets, value, annotation = [stmt.target], stmt.value, stmt.annotation
            ann = _annotation_names(annotation)
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                name = target.id
                if ann & _MUTABLE_ANNOTATIONS:
                    mutable_attrs.add(name)
                if value is None:
                    continue
                field = _field_call(value) if dataclass else None
                if field is not None:
                    default_mutable, has_factory = field
                    if default_mutable:
                        scan.flag("dataclass_shared_default", qualname, name, stmt,
                                  "field(default=<mutable>) shares one object "
                                  "across instances; use default_factory")
                        mutable_attrs.add(name)
                    elif has_factory:
                        scan.safe += 1
                    continue
                if _mutable_expr(value):
                    mutable_attrs.add(name)
                    if dataclass:
                        scan.flag("dataclass_shared_default", qualname, name, stmt,
                                  "plain mutable default in @dataclass is "
                                  "shared (and rejected at class creation); "
                                  "use field(default_factory=...)")
                    elif ann & {"ClassVar", "Final"}:
                        scan.safe += 1  # deliberate shared state, marked
                    else:
                        scan.flag("mutable_class_attribute", qualname, name, stmt,
                                  "mutable class attribute is one object "
                                  "shared by every instance; move it into "
                                  "__init__ or mark ClassVar if deliberate")
                elif ann & _IMMUTABLE_ANNOTATIONS:
                    immutable_attrs.add(name)

    for method in methods:
        _scan_method(scan, method, f"{qualname}.{method.name}",
                     mutable_attrs, immutable_attrs)


def _param_kinds(method):
    """name -> 'mutable' | 'abstract' | 'immutable' | 'unannotated'."""
    kinds = {}
    args = method.args
    params = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
    if args.vararg:
        params.append(args.vararg)
    if args.kwarg:
        params.append(args.kwarg)
    for param in params:
        ann = _annotation_names(param.annotation)
        if ann & _MUTABLE_ANNOTATIONS:
            kinds[param.arg] = "mutable"
        elif ann & _ABSTRACT_ANNOTATIONS:
            kinds[param.arg] = "abstract"
        elif ann & _IMMUTABLE_ANNOTATIONS:
            kinds[param.arg] = "immutable"
        elif param.annotation is not None:
            kinds[param.arg] = "abstract"
        else:
            kinds[param.arg] = "unannotated"
    return kinds


def _aliases_param(value, param_kinds):
    """Parameter name when value is the parameter itself, possibly through
    ``param or <fallback>`` / ``param if cond else <fallback>``."""
    if isinstance(value, ast.Name) and value.id in param_kinds:
        return value.id
    if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
        for part in value.values:
            if isinstance(part, ast.Name) and part.id in param_kinds:
                return part.id
    if isinstance(value, ast.IfExp):
        for part in (value.body, value.orelse):
            if isinstance(part, ast.Name) and part.id in param_kinds:
                return part.id
    return None


def _scan_method(scan, method, qualname, mutable_attrs, immutable_attrs):
    self_name = method.args.args[0].arg if method.args.args else "self"
    param_kinds = _param_kinds(method)
    param_kinds.pop(self_name, None)

    # Mutable default arguments: ruff B006 owns this shape; count, don't flag.
    defaults = list(method.args.defaults) + [
        d for d in method.args.kw_defaults if d is not None]
    for default in defaults:
        if _mutable_expr(default):
            scan.covered += 1

    for node in _walk_own_scope(method):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            raw_targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            self_targets = [a for a in (_self_attr(t, self_name)
                                        for t in raw_targets) if a]
            if len(raw_targets) > 1 and _mutable_expr(node.value):
                scan.flag("shared_mutable_targets", qualname,
                          "+".join(sorted(self_targets)) or "targets", node,
                          "one mutable object bound to multiple targets; "
                          "mutation through one name shows through the other")
                continue
            for attr in self_targets:
                param = _aliases_param(node.value, param_kinds)
                if param is not None:
                    kind = param_kinds[param]
                    if kind == "mutable":
                        scan.flag("stored_caller_mutable", qualname, attr, node,
                                  f"parameter {param!r} stored without a "
                                  "copy; the caller can mutate internals "
                                  "after construction")
                        mutable_attrs.add(attr)
                    elif kind == "immutable":
                        scan.safe += 1
                    else:
                        scan.unknown += 1
                elif _copy_expr(node.value) and _references_param_or_self(
                        node.value, param_kinds, self_name):
                    scan.safe += 1
                else:
                    other = _self_attr(node.value, self_name)
                    if other is not None and other != attr:
                        if other in mutable_attrs:
                            scan.flag("shared_mutable_targets", qualname,
                                      f"{attr}={other}", node,
                                      "attribute aliased to another mutable "
                                      "attribute; mutation shows through both")
                        elif other in immutable_attrs:
                            scan.safe += 1
                        else:
                            scan.unknown += 1
        elif isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom)):
            value = node.value
            if value is None:
                continue
            kind = ("returned_internal_mutable" if isinstance(node, ast.Return)
                    else "yielded_internal_mutable")
            attr = _self_attr(value, self_name)
            if attr is not None:
                if attr in mutable_attrs:
                    scan.flag(kind, qualname, attr, node,
                              "internal mutable handed out by reference; "
                              "the receiver can mutate object internals "
                              "(return a copy or an immutable view)")
                elif attr in immutable_attrs:
                    scan.safe += 1
                else:
                    scan.unknown += 1
            elif _copy_expr(value) and _references_self(value, self_name):
                scan.safe += 1


def _walk_own_scope(root):
    """Walk a function body without descending into nested scopes, whose
    provenance (closures over self/params) is not guessed."""
    stack = list(root.body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            stack.append(child)


def _references_param_or_self(node, param_kinds, self_name) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and (
                child.id in param_kinds or child.id == self_name):
            return True
    return False


def _references_self(node, self_name) -> bool:
    return any(isinstance(c, ast.Name) and c.id == self_name
               for c in ast.walk(node))


def _scan_module_level_defaults(scan, tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Methods are handled in _scan_method; module functions here.
            pass
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = list(stmt.args.defaults) + [
                d for d in stmt.args.kw_defaults if d is not None]
            for default in defaults:
                if _mutable_expr(default):
                    scan.covered += 1


def scan_sources(sources, *, include_tests=False, exclusions=()):
    """Scan ``{path: text}`` and return a verdict dict (see module docstring)."""
    if not isinstance(sources, dict):
        return {"status": "bad_input", "field": "sources",
                "detail": "sources must be a dict of path -> text"}
    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return {"status": "bad_input", "field": "sources",
                    "detail": f"path must be a non-empty string, got {path!r}"}
        if not isinstance(text, str):
            return {"status": "bad_input", "field": path,
                    "detail": "source text must be a string"}
    if isinstance(exclusions, str) or not hasattr(exclusions, "__iter__"):
        return {"status": "bad_input", "field": "exclusions",
                "detail": "exclusions must be an iterable of identity strings"}
    exclusion_set = set()
    for item in exclusions:
        if not isinstance(item, str):
            return {"status": "bad_input", "field": "exclusions",
                    "detail": f"exclusion must be a string, got {item!r}"}
        exclusion_set.add(item)
    if not sources:
        return {"status": "no_sources", "findings": [], "counts": {},
                "denominator": {}, "unused_exclusions": sorted(exclusion_set)}

    findings, parse_errors = [], []
    safe = unknown = covered = exempt = excluded = 0
    used_exclusions = set()
    scanned_files = 0
    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempt += 1
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except (SyntaxError, ValueError) as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        scanned_files += 1
        scan = _FileScan(path, tree)
        _scan_module_level_defaults(scan, tree)
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                _scan_class(scan, stmt, stmt.name)
        safe += scan.safe
        unknown += scan.unknown
        covered += scan.covered
        for finding in scan.findings:
            if finding["identity"] in exclusion_set:
                excluded += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)

    denominator = {
        "files_scanned": scanned_files,
        "files_exempt": exempt,
        "sites_flagged": len(findings),
        "safe_counted": safe,
        "unknown_counted": unknown,
        "covered_by_ruff_b006": covered,
        "excluded_counted": excluded,
    }
    result = {
        "findings": findings,
        "counts": dict(Counter(f["kind"] for f in findings)),
        "denominator": denominator,
        "unused_exclusions": sorted(exclusion_set - used_exclusions),
        "parse_errors": parse_errors,
    }
    if parse_errors:
        result["status"] = "unknown"
    elif scanned_files == 0:
        result["status"] = "unknown"  # everything exempt: nothing proven
    elif not findings and safe == 0 and unknown == 0 and covered == 0 \
            and excluded == 0:
        result["status"] = "no_alias_sites"  # never "clean"
    else:
        result["status"] = "ok"
    return result


def _baseline_sites(baseline):
    """(sites set, error dict or None)."""
    if isinstance(baseline, dict):
        version = baseline.get("version", _BASELINE_VERSION)
        if not isinstance(version, int) or isinstance(version, bool):
            return None, {"status": "bad_input", "field": "baseline.version"}
        if version > _BASELINE_VERSION:
            return None, {"status": "future_baseline", "version": version,
                          "detail": "baseline was written by a newer organ"}
        sites = baseline.get("sites")
    else:
        sites = baseline
    if isinstance(sites, str) or not hasattr(sites, "__iter__"):
        return None, {"status": "bad_input", "field": "baseline.sites"}
    out = set()
    for item in sites:
        if not isinstance(item, str):
            return None, {"status": "bad_input", "field": "baseline.sites",
                          "detail": f"site must be a string, got {item!r}"}
        out.add(item)
    return out, None


def check_ratchet(scan, baseline):
    """Tighten-only ratchet: any finding outside the baseline regresses,
    even when the total falls.  An unknown scan cannot pass."""
    if not isinstance(scan, dict) or "status" not in scan:
        return {"status": "bad_input", "field": "scan"}
    sites, error = _baseline_sites(baseline)
    if error:
        return error
    if scan["status"] in ("unknown", "bad_input"):
        return {"status": "unknown", "detail": "unknown scan cannot pass",
                "scan_status": scan["status"]}
    current = {f["identity"] for f in scan.get("findings", [])}
    new_sites = sorted(current - sites)
    stale = sorted(sites - current)
    if new_sites:
        return {"status": "regressed", "new_sites": new_sites,
                "stale_baseline": stale,
                "detail": "new aliasing site(s) outside the baseline; "
                          "a falling total does not excuse a new site"}
    return {"status": "ok", "new_sites": [], "stale_baseline": stale,
            "detail": "no new sites; stale baseline entries named for "
                      "tightening" if stale else "no new sites"}


def validate_baseline_transition(old, new):
    """Baselines only tighten: the new site set must be a subset of the old."""
    old_sites, error = _baseline_sites(old)
    if error:
        return error
    new_sites, error = _baseline_sites(new)
    if error:
        return error
    widened = sorted(new_sites - old_sites)
    if widened:
        return {"status": "widening_refused", "widened": widened,
                "detail": "baseline transition adds sites; ratchets only "
                          "tighten"}
    return {"status": "ok", "removed": sorted(old_sites - new_sites)}
