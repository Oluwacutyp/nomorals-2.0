"""Eq/hash contract ratchet: equality nobody pairs with hashing.

Python's equality contract is enforced nowhere at definition time.
A class that defines ``__eq__`` without ``__hash__`` silently gets
``__hash__ = None`` -- instances become unhashable and the first
``set`` / dict-key / cache use raises ``TypeError`` far from the
definition.  A class that defines ``__hash__`` without ``__eq__``
keeps identity equality, so value-equal instances never match in a
dict however good the hash is.  Worse, when both exist but the hash
reads a field equality ignores, two *equal* objects can hash
differently and dict lookup silently misses -- no exception, just a
wrong answer.  An ``__eq__`` that reaches into ``other.<attr>``
without an isinstance / ``NotImplemented`` guard raises
``AttributeError`` on foreign types instead of letting Python try
the reflected comparison.  Ordering dunders without equality make
``sorted`` and ``==`` disagree about the same pair.

Nothing in the tree checks any of this: the error scan is about
exception handlers, the audit patterns are secret shapes, and the
selected ruff families (E/F/W/I/B/UP/SIM) contain no eq/hash rule.
This organ statically finds contract breaks for classes it can
*prove* things about -- dunders defined in the class body, bases
resolved in the same file -- and ratchets them by identity.

Counted in the denominator, never flagged: a matched eq/hash pair
whose hash fields are a subset of the eq fields, explicit
``__hash__ = None`` (deliberate unhashable), dataclass / NamedTuple
/ Enum generated pairs, equality inherited from a same-file base,
guarded ``__eq__`` (isinstance / type check / ``NotImplemented``),
and ``@total_ordering`` with equality present.  A hash-only class
with an unknown base is counted unknown, never guessed -- the base
may supply equality.  (Eq-only is flagged regardless of base:
Python nulls ``__hash__`` in the defining class itself.)

Pure stdlib over path -> text mappings.  No wiring, no census.
"""

from __future__ import annotations

import ast
import fnmatch
from typing import Any

__all__ = [
    "scan_eq_hash_contract",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

_ORDERING = ("__lt__", "__le__", "__gt__", "__ge__")
_GENERATED_BASES = {
    "NamedTuple": "namedtuple_generated",
    "TypedDict": "namedtuple_generated",
    "Enum": "enum_generated",
    "IntEnum": "enum_generated",
    "StrEnum": "enum_generated",
    "Flag": "enum_generated",
    "IntFlag": "enum_generated",
}
_MUTABLE_CALLS = {"list", "dict", "set", "bytearray"}


def _is_test(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _last(dotted: str | None) -> str | None:
    return dotted.rsplit(".", 1)[-1] if dotted else None


class _Class:
    """One class body, reduced to its contract-relevant facts."""

    def __init__(self, qual: str, node: ast.ClassDef) -> None:
        self.qual = qual
        self.node = node
        self.name = node.name
        self.bases = [_dotted(b) for b in node.bases]
        self.methods: dict[str, ast.FunctionDef] = {}
        self.assigns: dict[str, ast.AST] = {}
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.methods[stmt.name] = stmt  # type: ignore[assignment]
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        self.assigns[target.id] = stmt.value
            elif isinstance(stmt, ast.AnnAssign) and isinstance(
                stmt.target, ast.Name
            ):
                if stmt.value is not None:
                    self.assigns[stmt.target.id] = stmt.value
        self.decorators = [self._decorator(d) for d in node.decorator_list]

    @staticmethod
    def _decorator(node: ast.AST) -> tuple[str | None, dict[str, Any]]:
        kwargs: dict[str, Any] = {}
        func = node
        if isinstance(node, ast.Call):
            func = node.func
            for kw in node.keywords:
                if kw.arg and isinstance(kw.value, ast.Constant):
                    kwargs[kw.arg] = kw.value.value
        return _last(_dotted(func)), kwargs

    @property
    def has_eq(self) -> bool:
        return "__eq__" in self.methods or "__eq__" in self.assigns

    @property
    def has_hash(self) -> bool:
        return "__hash__" in self.methods or "__hash__" in self.assigns

    @property
    def hash_is_none(self) -> bool:
        value = self.assigns.get("__hash__")
        return isinstance(value, ast.Constant) and value.value is None

    @property
    def ordering(self) -> list[str]:
        return [d for d in _ORDERING if d in self.methods]

    @property
    def dataclass(self) -> dict[str, Any] | None:
        for name, kwargs in self.decorators:
            if name in ("dataclass", "define", "frozen", "attrs"):
                return kwargs
        return None

    @property
    def total_ordering(self) -> bool:
        return any(name == "total_ordering" for name, _ in self.decorators)

    @property
    def relevant(self) -> bool:
        return bool(
            self.has_eq
            or self.has_hash
            or self.ordering
            or self.dataclass is not None
            or any(_last(b) in _GENERATED_BASES for b in self.bases)
        )


def _classes(tree: ast.Module) -> list[_Class]:
    found: list[_Class] = []

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for stmt in body:
            if isinstance(stmt, ast.ClassDef):
                qual = f"{prefix}{stmt.name}"
                found.append(_Class(qual, stmt))
                visit(stmt.body, f"{qual}.")
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(stmt.body, f"{prefix}{stmt.name}.")

    visit(tree.body, "")
    return found


def _self_attrs(func: ast.FunctionDef, param_index: int = 0) -> set[str]:
    args = func.args.posonlyargs + func.args.args
    if len(args) <= param_index:
        return set()
    name = args[param_index].arg
    attrs: set[str] = set()
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == name
        ):
            attrs.add(node.attr)
    return attrs


def _eq_guarded(func: ast.FunctionDef) -> bool:
    """isinstance / type() check / NotImplemented / hasattr guard."""
    args = func.args.posonlyargs + func.args.args
    other = args[1].arg if len(args) > 1 else None
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and node.id == "NotImplemented":
            return True
        if isinstance(node, ast.Call):
            called = _last(_dotted(node.func))
            if called in ("isinstance", "hasattr", "type") and node.args:
                first = node.args[0]
                if isinstance(first, ast.Name) and first.id == other:
                    return True
    return False


def _mutable_init_fields(cls: _Class) -> set[str]:
    init = cls.methods.get("__init__")
    if init is None:
        return set()
    args = init.args.posonlyargs + init.args.args
    if not args:
        return set()
    self_name = args[0].arg
    fields: set[str] = set()
    for node in ast.walk(init):
        if not isinstance(node, ast.Assign):
            continue
        value = node.value
        mutable = isinstance(
            value, (ast.List, ast.Dict, ast.Set, ast.ListComp,
                    ast.DictComp, ast.SetComp)
        ) or (
            isinstance(value, ast.Call)
            and _last(_dotted(value.func)) in _MUTABLE_CALLS
        )
        if not mutable:
            continue
        for target in node.targets:
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == self_name
            ):
                fields.add(target.attr)
    return fields


def scan_eq_hash_contract(
    sources: Any,
    *,
    exclusions: Any = (),
    include_tests: bool = False,
) -> dict[str, Any]:
    if not isinstance(sources, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in sources.items()
    ):
        return {"verdict": "bad_input", "field": "sources", "sites": []}
    if not isinstance(exclusions, (list, tuple)) or not all(
        isinstance(e, str) for e in exclusions
    ):
        return {"verdict": "bad_input", "field": "exclusions", "sites": []}
    if not sources:
        return {"verdict": "no_sources", "sites": [], "denominator": 0}

    sites: list[dict[str, Any]] = []
    counts = {
        "eq_hash_pair": 0,
        "deliberate_unhashable": 0,
        "dataclass_generated": 0,
        "namedtuple_generated": 0,
        "enum_generated": 0,
        "inherited_eq": 0,
        "eq_guarded": 0,
        "total_ordering": 0,
        "unknown_base": 0,
        "alias_dunder": 0,
        "excluded_files": 0,
        "test_files_exempt": 0,
        "classes_examined": 0,
    }
    used_exclusions: set[str] = set()
    parse_errors: list[str] = []
    scanned = 0

    for path in sorted(sources):
        if any(fnmatch.fnmatch(path, pat) for pat in exclusions):
            counts["excluded_files"] += 1
            used_exclusions.update(
                pat for pat in exclusions if fnmatch.fnmatch(path, pat)
            )
            continue
        if _is_test(path) and not include_tests:
            counts["test_files_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_errors.append(path)
            continue
        scanned += 1
        classes = _classes(tree)
        by_name: dict[str, _Class] = {}
        for cls in classes:
            by_name.setdefault(cls.name, cls)

        def inherited(cls: _Class, seen: frozenset[str]) -> tuple[bool, bool]:
            """(eq inherited from same-file base, has unknown base)."""
            eq = False
            unknown = False
            for base in cls.bases:
                last = _last(base)
                if last in (None, "object"):
                    continue
                parent = by_name.get(last or "")
                if parent is None or parent.qual in seen:
                    if parent is None:
                        unknown = True
                    continue
                if parent.has_eq or parent.dataclass is not None:
                    eq = True
                parent_eq, parent_unknown = inherited(
                    parent, seen | {cls.qual}
                )
                eq = eq or parent_eq
                unknown = unknown or parent_unknown
            return eq, unknown

        ordinals: dict[tuple[str, str, str], int] = {}

        def add(cls: _Class, kind: str, detail: str) -> None:
            key = (cls.qual, kind, cls.name)
            ordinals[key] = ordinals.get(key, 0) + 1
            sites.append(
                {
                    "id": f"{path}:{cls.qual}:{kind}:{cls.name}"
                    f"#{ordinals[key]}",
                    "path": path,
                    "qualname": cls.qual,
                    "kind": kind,
                    "class": cls.name,
                    "detail": detail,
                    "line": cls.node.lineno,
                }
            )

        for cls in classes:
            if not cls.relevant:
                continue
            counts["classes_examined"] += 1
            generated = next(
                (
                    _GENERATED_BASES[_last(b) or ""]
                    for b in cls.bases
                    if _last(b) in _GENERATED_BASES
                ),
                None,
            )
            if generated and not (cls.has_eq or cls.has_hash):
                counts[generated] += 1
                continue
            if cls.dataclass is not None and not (cls.has_eq or cls.has_hash):
                counts["dataclass_generated"] += 1
                continue
            if "__eq__" in cls.assigns or (
                "__hash__" in cls.assigns and not cls.hash_is_none
            ):
                counts["alias_dunder"] += 1

            eq_inherited, unknown_base = inherited(cls, frozenset())
            eq_func = cls.methods.get("__eq__")
            hash_func = cls.methods.get("__hash__")

            if cls.has_eq and cls.hash_is_none:
                counts["deliberate_unhashable"] += 1
            elif cls.has_eq and not cls.has_hash:
                if cls.dataclass is not None:
                    # dataclass generates __hash__ (frozen) or nulls it
                    # deliberately; the pairing is the framework's.
                    counts["dataclass_generated"] += 1
                else:
                    add(
                        cls,
                        "eq_without_hash",
                        "__eq__ defined without __hash__; Python sets "
                        "__hash__ = None, instances are unhashable",
                    )
            elif cls.has_hash and not cls.has_eq and not cls.hash_is_none:
                if eq_inherited:
                    counts["inherited_eq"] += 1
                elif unknown_base:
                    counts["unknown_base"] += 1
                else:
                    add(
                        cls,
                        "hash_without_eq",
                        "__hash__ defined without __eq__; identity "
                        "equality means value-equal instances never match",
                    )
            elif cls.has_eq and cls.has_hash and not cls.hash_is_none:
                counts["eq_hash_pair"] += 1
                if eq_func is not None and hash_func is not None:
                    eq_fields = _self_attrs(eq_func)
                    hash_fields = _self_attrs(hash_func)
                    extra = sorted(hash_fields - eq_fields)
                    if eq_fields and extra:
                        add(
                            cls,
                            "hash_fields_not_in_eq",
                            "hash reads field(s) "
                            + ", ".join(extra)
                            + " that __eq__ ignores; equal objects can "
                            "hash differently and dict lookup misses",
                        )

            if hash_func is not None:
                mutable = sorted(
                    _self_attrs(hash_func) & _mutable_init_fields(cls)
                )
                if mutable:
                    add(
                        cls,
                        "mutable_hash_field",
                        "hash reads mutable field(s) "
                        + ", ".join(mutable)
                        + " assigned a container in __init__; mutating "
                        "it strands the instance in its hash bucket",
                    )

            if eq_func is not None:
                if _eq_guarded(eq_func):
                    counts["eq_guarded"] += 1
                elif _self_attrs(eq_func, param_index=1):
                    add(
                        cls,
                        "eq_foreign_access",
                        "__eq__ reads other.<attr> with no isinstance / "
                        "type check and no NotImplemented; foreign types "
                        "raise AttributeError instead of comparing unequal",
                    )

            if cls.ordering and not cls.has_eq and not eq_inherited:
                if cls.total_ordering:
                    add(
                        cls,
                        "ordering_without_eq",
                        "@total_ordering over "
                        + "/".join(cls.ordering)
                        + " with no __eq__; ordering and identity "
                        "equality disagree",
                    )
                elif unknown_base:
                    counts["unknown_base"] += 1
                else:
                    add(
                        cls,
                        "ordering_without_eq",
                        "/".join(cls.ordering)
                        + " defined with no __eq__ and no @total_ordering; "
                        "sorted order and == disagree",
                    )
            elif cls.ordering and cls.total_ordering:
                counts["total_ordering"] += 1

    denominator = counts["classes_examined"]
    result: dict[str, Any] = {
        "sites": sites,
        "counts": counts,
        "denominator": denominator,
        "unused_exclusions": [e for e in exclusions if e not in used_exclusions],
        "parse_errors": parse_errors,
    }
    if parse_errors:
        result["verdict"] = "unknown"
    elif scanned == 0:
        result["verdict"] = "unknown"
        result["reason"] = "all sources excluded or exempt"
    elif denominator == 0:
        result["verdict"] = "no_eq_hash_sites"
    elif sites:
        result["verdict"] = "eq_hash_contract_found"
    else:
        result["verdict"] = "clean"
    return result


def make_baseline(
    scan: dict[str, Any], *, exclusions: Any = (), recorded_at: float
) -> dict[str, Any]:
    return {
        "sites": sorted(s["id"] for s in scan.get("sites", [])),
        "exclusions": list(exclusions),
        "recorded_at": recorded_at,
    }


def check_ratchet(
    scan: dict[str, Any],
    baseline: Any,
    *,
    now_s: float,
    max_age_s: float = 30 * 24 * 3600,
) -> dict[str, Any]:
    if not isinstance(baseline, dict) or not isinstance(baseline.get("sites"), list):
        return {"verdict": "bad_input", "field": "baseline"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown", "reason": "scan cannot ratchet"}
    recorded = baseline.get("recorded_at")
    if not isinstance(recorded, (int, float)) or isinstance(recorded, bool):
        return {"verdict": "bad_input", "field": "baseline.recorded_at"}
    if recorded > now_s or now_s - recorded > max_age_s:
        return {"verdict": "stale_baseline", "recorded_at": recorded}
    base_excl = set(baseline.get("exclusions", []))
    if scan.get("counts", {}).get("excluded_files", 0) and not base_excl:
        return {"verdict": "unknown", "reason": "exclusions not in baseline"}
    known = set(baseline["sites"])
    new = [s for s in scan.get("sites", []) if s["id"] not in known]
    if new:
        return {"verdict": "regression", "new_sites": new}
    return {"verdict": "pass", "sites": len(scan.get("sites", []))}


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"verdict": "bad_input", "field": "baseline"}
    old_sites, new_sites = set(old.get("sites", [])), set(new.get("sites", []))
    blessed = sorted(new_sites - old_sites)
    if blessed:
        return {
            "verdict": "regression",
            "reason": "blessing new sites",
            "sites": blessed,
        }
    widened = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if widened:
        return {
            "verdict": "regression",
            "reason": "exclusion widening",
            "exclusions": widened,
        }
    return {"verdict": "pass"}
