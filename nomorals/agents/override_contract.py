"""Override-contract ratchet (Workshop 43, pure slice).

Statically finds same-file subclass overrides that break the base-class
calling contract: a parameter dropped or renamed (keyword callers break),
a required parameter added or a default dropped (base-interface callers
break), keyword/positional narrowing, ``*args``/``**kwargs`` dropped,
async/sync or descriptor (property/classmethod/staticmethod) mismatch,
overriding a ``@final`` method or subclassing a ``@final`` class,
``__init__`` that never calls ``super().__init__()`` while a same-file
ancestor ``__init__`` does real work, and instantiating a class that
still carries unimplemented ``@abstractmethod``\\ s.

Compatible and widening overrides (added optional parameter, added
``*args``/``**kwargs``, a default added to a required base parameter,
positional-only rename), ``__init__`` with a super call or a trivial
ancestor ``__init__``, implemented abstract methods, and intermediate
abstract classes that are never instantiated are counted in the
denominator and never flagged.  Unknown (imported/builtin) bases,
dataclass-generated ``__init__``, assigned methods, and ``__init__``
delegating to a ``self`` helper are counted as unknown, never guessed.
Constructors are excluded from signature comparison (they are not
polymorphic); private name-mangled methods are not overrides.
Pure stdlib over ``path -> text``; no wiring, no census.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

__all__ = ["scan", "check_ratchet", "validate_baseline_transition",
           "Finding", "ScanResult"]

_PROPERTY_FAMILY = {"property"}
_DESCRIPTOR = {"classmethod", "staticmethod", "property"}
_SPECIAL_BASES = {"Protocol", "TypedDict", "NamedTuple", "Enum",
                  "IntEnum", "StrEnum", "Flag", "IntFlag"}


@dataclass(frozen=True)
class Finding:
    identity: str
    path: str
    qualname: str
    kind: str
    method: str
    parameter: str
    base: str
    line: int

    def to_dict(self):
        return {
            "identity": self.identity, "path": self.path,
            "qualname": self.qualname, "kind": self.kind,
            "method": self.method, "parameter": self.parameter,
            "base": self.base, "line": self.line,
        }


@dataclass
class ScanResult:
    status: str  # findings | clean | unknown | bad_input | no_sources | no_override_sites
    findings: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    parse_errors: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    unused_exclusions: list = field(default_factory=list)
    detail: str = ""

    def to_dict(self):
        return {
            "status": self.status,
            "findings": [f.to_dict() for f in self.findings],
            "counts": dict(self.counts),
            "parse_errors": list(self.parse_errors),
            "excluded": list(self.excluded),
            "unused_exclusions": list(self.unused_exclusions),
            "detail": self.detail,
        }


def _is_test_path(path):
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith("tests/") or "/tests/" in path
        or name.startswith("test_") or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _decorator_names(node):
    names = set()
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
            # @x.setter / @x.deleter: property family
            if target.attr in ("setter", "deleter", "getter"):
                names.add("property")
    return names


def _base_name(node):
    """Simple name of a base expression, or None if not resolvable."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript):  # Generic[T], Protocol[T]
        return _base_name(node.value)
    return None  # Attribute (mod.Base) and anything else: unknown


@dataclass
class _Method:
    name: str
    node: object
    descriptor: str  # instance | classmethod | staticmethod | property
    is_async: bool
    is_abstract: bool
    is_final: bool
    posonly: list  # [(name, has_default)]
    posorkw: list
    kwonly: list
    vararg: bool
    kwarg: bool


def _method_info(node):
    decs = _decorator_names(node)
    if "property" in decs:
        descriptor = "property"
    elif "classmethod" in decs:
        descriptor = "classmethod"
    elif "staticmethod" in decs:
        descriptor = "staticmethod"
    else:
        descriptor = "instance"
    args = node.args
    posonly = [(a.arg, False) for a in args.posonlyargs]
    posorkw = [(a.arg, False) for a in args.args]
    # defaults align to the tail of posonly+posorkw
    positional = posonly + posorkw
    n_defaults = len(args.defaults)
    if n_defaults:
        positional = [
            (name, i >= len(positional) - n_defaults)
            for i, (name, _) in enumerate(positional)
        ]
        posonly = positional[:len(posonly)]
        posorkw = positional[len(posonly):]
    kwonly = [
        (a.arg, default is not None)
        for a, default in zip(args.kwonlyargs, args.kw_defaults)
    ]
    # drop self/cls for bound descriptors
    if descriptor != "staticmethod":
        if posonly:
            posonly = posonly[1:]
        elif posorkw:
            posorkw = posorkw[1:]
    return _Method(
        name=node.name, node=node, descriptor=descriptor,
        is_async=isinstance(node, ast.AsyncFunctionDef),
        is_abstract="abstractmethod" in decs,
        is_final="final" in decs,
        posonly=posonly, posorkw=posorkw, kwonly=kwonly,
        vararg=args.vararg is not None, kwarg=args.kwarg is not None,
    )


@dataclass
class _Class:
    name: str
    qualname: str
    node: object
    bases: list  # simple names or None
    methods: dict  # name -> _Method (last def wins, as at runtime)
    assigned: set  # names assigned in class body
    is_final: bool
    is_dataclass: bool
    special: str  # Protocol/TypedDict/... base name or ""


class _FileScanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self._seen = set()
        self.counts = {
            "classes_checked": 0, "sites_checked": 0,
            "overrides_checked": 0, "compatible_overrides": 0,
            "widening_safe": 0, "kwargs_swallowed": 0,
            "posonly_rename_safe": 0, "unknown_base_classes": 0,
            "unknown_bases": 0, "init_checked": 0, "init_super_safe": 0,
            "init_trivial_ancestor": 0, "init_helper_unknown": 0,
            "dataclass_init_unknown": 0, "abstract_implemented": 0,
            "intermediate_abstract": 0, "private_not_override": 0,
            "assigned_method_unknown": 0, "redefined_classes": 0,
            "protocol_bases_checked": 0, "special_base_unknown": 0,
            "multi_base_overrides": 0,
        }
        self.classes = []  # _Class in definition order
        self._collect_classes(tree, "")
        self.instantiated = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.instantiated.add(node.func.id)

    def _collect_classes(self, node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                qualname = f"{prefix}{child.name}"
                methods, assigned = {}, set()
                for stmt in child.body:
                    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        methods[stmt.name] = _method_info(stmt)
                    elif isinstance(stmt, ast.Assign):
                        for target in stmt.targets:
                            if isinstance(target, ast.Name):
                                assigned.add(target.id)
                    elif isinstance(stmt, ast.AnnAssign) and isinstance(
                            stmt.target, ast.Name):
                        assigned.add(stmt.target.id)
                bases = [_base_name(b) for b in child.bases]
                decs = _decorator_names(child)
                special = next(
                    (b for b in bases if b in _SPECIAL_BASES), "")
                self.classes.append(_Class(
                    name=child.name, qualname=qualname, node=child,
                    bases=bases, methods=methods, assigned=assigned,
                    is_final="final" in decs,
                    is_dataclass="dataclass" in decs, special=special))
                self._collect_classes(child, qualname + ".")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._collect_classes(child, prefix)

    def _resolve_base(self, name, before_line):
        """Nearest preceding same-file class with this simple name."""
        if name is None:
            return None
        candidates = [c for c in self.classes
                      if c.name == name and c.node.lineno < before_line]
        if not candidates:
            return None
        if len(candidates) > 1:
            self.counts["redefined_classes"] += 1
        return candidates[-1]

    def _ancestors(self, cls, seen=None):
        """Resolved ancestors, nearest-first (BFS by base order)."""
        result, queue = [], [cls]
        seen_ids = {id(cls)}
        while queue:
            current = queue.pop(0)
            for base_name in current.bases:
                base = self._resolve_base(base_name, current.node.lineno)
                if base is not None and id(base) not in seen_ids:
                    seen_ids.add(id(base))
                    result.append(base)
                    queue.append(base)
        return result

    def _emit(self, cls, kind, method, parameter, base, line):
        identity = (f"{self.path}:{cls.qualname}:{method}:{kind}:"
                    f"{parameter or '-'}")
        if identity in self._seen:
            return
        self._seen.add(identity)
        self.findings.append(Finding(
            identity=identity, path=self.path, qualname=cls.qualname,
            kind=kind, method=method, parameter=parameter,
            base=base, line=line))

    # -- signature comparison -------------------------------------------
    def _compare(self, cls, over, base_cls, base):
        """Return True if any break was emitted for this pair."""
        broke = False
        line = over.node.lineno

        def emit(kind, parameter=""):
            nonlocal broke
            broke = True
            self._emit(cls, kind, over.name, parameter,
                       base_cls.qualname, line)

        if base.is_final:
            emit("final_overridden")
            return True
        if over.descriptor != base.descriptor:
            emit("descriptor_mismatch")
            return True
        if over.descriptor == "property":
            # getter/setter/deleter shapes differ legitimately
            return False
        if over.is_async != base.is_async:
            emit("async_mismatch")
        base_pos = ([(n, d, "posonly") for n, d in base.posonly]
                    + [(n, d, "posorkw") for n, d in base.posorkw])
        over_pos = ([(n, d, "posonly") for n, d in over.posonly]
                    + [(n, d, "posorkw") for n, d in over.posorkw])
        base_names = {n for n, _, _ in base_pos} | {n for n, _ in base.kwonly}
        over_posorkw = dict(over.posorkw)
        over_kwonly = dict(over.kwonly)
        over_posonly_names = {n for n, _ in over.posonly}
        consumed_over = set()  # renamed slots, not added-required

        for index, (name, has_default, kind) in enumerate(base_pos):
            if name in over_posorkw or name in over_kwonly:
                over_default = over_posorkw.get(
                    name, over_kwonly.get(name, False))
                if has_default and not over_default:
                    emit("default_dropped", name)
                elif over_default and not has_default:
                    self.counts["widening_safe"] += 1
                if kind == "posorkw" and name in over_kwonly:
                    emit("positional_narrowed", name)
                continue
            if name in over_posonly_names:
                if kind == "posorkw":
                    if over.kwarg:
                        self.counts["kwargs_swallowed"] += 1
                    else:
                        emit("keyword_narrowed", name)
                continue
            # name absent from the override entirely
            renamed = (
                index < len(over_pos)
                and over_pos[index][0] not in base_names
                and over_pos[index][0] not in consumed_over)
            if kind == "posonly":
                if index < len(over_pos) or over.vararg:
                    if renamed:
                        self.counts["posonly_rename_safe"] += 1
                        consumed_over.add(over_pos[index][0])
                    continue
                emit("dropped_parameter", name)
            elif over.kwarg:
                # keyword callers are swallowed, positional still land
                self.counts["kwargs_swallowed"] += 1
                if renamed:
                    consumed_over.add(over_pos[index][0])
            elif renamed:
                emit("parameter_renamed", name)
                consumed_over.add(over_pos[index][0])
            else:
                emit("dropped_parameter", name)
        for name, has_default in base.kwonly:
            if name in over_kwonly or name in over_posorkw:
                over_default = over_kwonly.get(
                    name, over_posorkw.get(name, False))
                if has_default and not over_default:
                    emit("default_dropped", name)
                continue
            if over.kwarg:
                self.counts["kwargs_swallowed"] += 1
            else:
                emit("dropped_parameter", name)
        for name, has_default in over.posorkw + over.kwonly:
            if name in base_names or name in consumed_over:
                continue
            if not has_default:
                emit("added_required_parameter", name)
            else:
                self.counts["widening_safe"] += 1
        if base.vararg and not over.vararg:
            emit("varargs_dropped")
        if base.kwarg and not over.kwarg:
            emit("kwargs_dropped")
        if (over.vararg and not base.vararg) or (
                over.kwarg and not base.kwarg):
            self.counts["widening_safe"] += 1
        return broke

    # -- __init__ / super ------------------------------------------------
    @staticmethod
    def _init_is_trivial(method):
        body = [s for s in method.node.body
                if not (isinstance(s, ast.Expr)
                        and isinstance(s.value, ast.Constant)
                        and isinstance(s.value.value, str))]
        if not body:
            return True
        return all(
            isinstance(s, ast.Pass)
            or (isinstance(s, ast.Return)
                and (s.value is None
                     or (isinstance(s.value, ast.Constant)
                         and s.value.value is None)))
            or (isinstance(s, ast.Expr)
                and isinstance(s.value, ast.Constant)
                and s.value.value is Ellipsis)
            for s in body)

    @staticmethod
    def _init_calls(method, ancestor_names):
        """(calls_super_init, calls_self_helper) in the init body."""
        super_init = helper = False
        stack = list(method.node.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(node, ast.Call) and isinstance(
                    node.func, ast.Attribute) and node.func.attr == "__init__":
                receiver = node.func.value
                if isinstance(receiver, ast.Call) and isinstance(
                        receiver.func, ast.Name) and receiver.func.id == "super":
                    super_init = True
                elif isinstance(receiver, ast.Name) and (
                        receiver.id in ancestor_names):
                    super_init = True
            if isinstance(node, ast.Call) and isinstance(
                    node.func, ast.Attribute) and isinstance(
                    node.func.value, ast.Name) and (
                    node.func.value.id == "self"
                    and node.func.attr != "__init__"):
                helper = True
            stack.extend(ast.iter_child_nodes(node))
        return super_init, helper

    def _check_init(self, cls, ancestors):
        init = cls.methods.get("__init__")
        if init is None:
            return
        self.counts["sites_checked"] += 1
        self.counts["init_checked"] += 1
        if cls.is_dataclass:
            self.counts["dataclass_init_unknown"] += 1
            return
        ancestor_init = None
        ancestor_cls = None
        for anc in ancestors:
            if anc.is_dataclass:
                self.counts["dataclass_init_unknown"] += 1
                return
            if "__init__" in anc.methods:
                ancestor_init = anc.methods["__init__"]
                ancestor_cls = anc
                break
        if ancestor_init is None:
            self.counts["init_super_safe"] += 1
            return
        if self._init_is_trivial(ancestor_init):
            self.counts["init_trivial_ancestor"] += 1
            return
        super_init, helper = self._init_calls(
            init, {a.name for a in ancestors})
        if super_init:
            self.counts["init_super_safe"] += 1
        elif helper:
            self.counts["init_helper_unknown"] += 1
        else:
            self._emit(cls, "init_without_super_call", "__init__", "",
                       ancestor_cls.qualname, init.node.lineno)

    # -- abstract ---------------------------------------------------------
    def _check_abstract(self, cls, ancestors):
        chain = [cls] + ancestors
        first_def = {}
        for klass in chain:
            for name, method in klass.methods.items():
                first_def.setdefault(name, method)
            for name in klass.assigned:
                first_def.setdefault(name, None)
        remaining = [name for name, m in first_def.items()
                     if m is not None and m.is_abstract]
        inherited_remaining = [
            name for name in remaining
            if cls.methods.get(name) is None
            or not cls.methods[name].is_abstract]
        implemented = [
            name for name, m in first_def.items()
            if m is not None and not m.is_abstract
            and any(name in a.methods and a.methods[name].is_abstract
                    for a in ancestors)]
        self.counts["abstract_implemented"] += len(implemented)
        if not remaining:
            return
        self.counts["sites_checked"] += 1
        if cls.name in self.instantiated:
            for name in sorted(remaining):
                self._emit(cls, "abstract_unimplemented_instantiated",
                           name, "", "", cls.node.lineno)
        elif inherited_remaining:
            self.counts["intermediate_abstract"] += 1

    def run(self):
        for cls in self.classes:
            if not cls.bases:
                continue
            self.counts["classes_checked"] += 1
            ancestors = self._ancestors(cls)
            unknown = [b for b in cls.bases
                       if self._resolve_base(b, cls.node.lineno) is None]
            if unknown:
                self.counts["unknown_bases"] += len(unknown)
                if not ancestors:
                    self.counts["unknown_base_classes"] += 1
            for anc in ancestors:
                if anc.is_final:
                    self.counts["sites_checked"] += 1
                    self._emit(cls, "final_subclassed", "", "",
                               anc.qualname, cls.node.lineno)
                if anc.special == "Protocol":
                    self.counts["protocol_bases_checked"] += 1
                elif anc.special:
                    self.counts["special_base_unknown"] += 1
            # inherited method definitions, nearest ancestor first;
            # distinct defining classes kept for multiple inheritance
            inherited = {}
            for anc in ancestors:
                if anc.special and anc.special != "Protocol":
                    continue
                for name, method in anc.methods.items():
                    inherited.setdefault(name, []).append((anc, method))
            for name, over in cls.methods.items():
                if name in ("__init__", "__new__"):
                    continue
                if name.startswith("__") and not name.endswith("__"):
                    if name in inherited:
                        self.counts["private_not_override"] += 1
                    continue
                if name not in inherited:
                    continue
                self.counts["sites_checked"] += 1
                self.counts["overrides_checked"] += 1
                definitions = inherited[name]
                if len({id(a) for a, _ in definitions}) > 1:
                    self.counts["multi_base_overrides"] += 1
                broke = False
                for anc, base_method in definitions:
                    if self._compare(cls, over, anc, base_method):
                        broke = True
                if not broke:
                    self.counts["compatible_overrides"] += 1
            for name in cls.assigned:
                if name in inherited:
                    self.counts["assigned_method_unknown"] += 1
            self._check_init(cls, ancestors)
            self._check_abstract(cls, ancestors)
        return self


def scan(sources, exclusions=None, include_tests=False):
    """Scan ``{path: text}`` for override-contract breaks."""
    if not isinstance(sources, dict) or any(
        not isinstance(k, str) or not isinstance(v, str)
        for k, v in sources.items()
    ):
        return ScanResult("bad_input",
                          detail="sources must be a dict of path -> text")
    if exclusions is not None and (
        not isinstance(exclusions, (list, tuple, set))
        or any(not isinstance(e, str) for e in exclusions)
    ):
        return ScanResult(
            "bad_input",
            detail="exclusions must be a list of identity strings")
    if not sources:
        return ScanResult("no_sources",
                          detail="no sources supplied; never clean")
    excl = set(exclusions or [])
    findings, parse_errors = [], []
    counts = {"files_scanned": 0, "test_files_exempt": 0}
    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            counts["test_files_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except SyntaxError as exc:
            parse_errors.append(f"{path}:{exc.lineno}: {exc.msg}")
            continue
        counts["files_scanned"] += 1
        scanner = _FileScanner(path, tree).run()
        findings.extend(scanner.findings)
        for k, v in scanner.counts.items():
            counts[k] = counts.get(k, 0) + v
    kept, excluded = [], []
    for f in findings:
        (excluded if f.identity in excl else kept).append(f)
    counts["excluded"] = len(excluded)
    unused = sorted(excl - {f.identity for f in excluded})
    if counts["files_scanned"] == 0 and not parse_errors:
        status, detail = "unknown", "all sources exempt/excluded; cannot call clean"
    elif parse_errors:
        status, detail = "unknown", "parse errors present; scan incomplete"
    elif counts.get("sites_checked", 0) == 0:
        status, detail = "no_override_sites", "no override sites found; never clean"
    elif kept:
        status, detail = "findings", f"{len(kept)} override-contract site(s)"
    else:
        status, detail = "clean", "override sites checked, no contract breaks"
    return ScanResult(status, kept, counts, parse_errors,
                      [f.identity for f in excluded], unused, detail)


def _baseline_ids(baseline):
    if isinstance(baseline, dict):
        ids = baseline.get("identities")
    else:
        ids = baseline
    if not isinstance(ids, (list, tuple, set)) or any(
            not isinstance(i, str) for i in ids):
        return None
    return set(ids)


def check_ratchet(result, baseline):
    """New site regresses even if the total falls; unknown cannot pass."""
    ids = _baseline_ids(baseline)
    if ids is None:
        return {"status": "bad_input",
                "detail": "baseline must be identities list or {identities: [...]}"}
    if not isinstance(result, ScanResult):
        return {"status": "bad_input", "detail": "result must be a ScanResult"}
    if result.status in ("unknown", "bad_input", "no_sources",
                         "no_override_sites"):
        return {"status": "unknown",
                "detail": f"scan status {result.status} cannot pass the ratchet",
                "new": [], "stale": sorted(ids)}
    current = {f.identity for f in result.findings}
    new = sorted(current - ids)
    stale = sorted(ids - current)
    if new:
        return {"status": "regression", "new": new, "stale": stale,
                "detail": "new override-contract site(s) not in baseline"}
    return {"status": "pass", "new": [], "stale": stale,
            "detail": "no new sites" + ("; stale baseline entries named"
                                        if stale else "")}


def validate_baseline_transition(old, new):
    """Tighten-only: adding identities (widening) is refused, named."""
    old_ids, new_ids = _baseline_ids(old), _baseline_ids(new)
    if old_ids is None or new_ids is None:
        return {"status": "bad_input",
                "detail": "baselines must be identities lists"}
    added = sorted(new_ids - old_ids)
    if added:
        return {"status": "widening_refused", "added": added,
                "detail": "baseline may only tighten; blessing new sites is refused"}
    return {"status": "pass", "added": [],
            "removed": sorted(old_ids - new_ids),
            "detail": "tighten-only transition"}
