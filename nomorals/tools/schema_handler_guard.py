"""Schema-vs-handler guard: the advertised schema must be callable.

``ToolSpec.schema()`` promises ``additionalProperties: False`` and a
required list, and dispatch is ``spec.fn(**kwargs)``. Nothing checked
that the two agree, so three lies were possible (probed 2026-12-25):

* a declared parameter the handler rejects (not a keyword-capable
  parameter, no ``**kwargs``) — the model passes exactly what the
  schema advertised and dispatch raises ``TypeError``;
* a handler parameter the schema never declares — undiscoverable,
  and ``additionalProperties: False`` says it does not exist;
* ``_infer_parameters`` advertising ``*args`` / ``**kwargs`` as
  required parameters named ``args`` / ``kwargs``, and positional-only
  parameters dispatch can never pass as keywords.

The action-verb pattern — ``def tool(action="", **kwargs)`` reading
sub-action parameters out of ``kwargs`` — is legitimate and is NOT
flagged as rejected: literal ``kwargs.get("x")`` / ``kwargs["x"]`` /
``"x" in kwargs`` consumption is extracted from the handler source
(AST, aliases tracked) and those keys are the handler's real
parameter surface. What the guard flags there is consumption the
schema does not declare, and schema parameters nothing consumes
(swallowed by ``**kwargs`` — accepted, silently ignored). A handler
that forwards ``**kwargs`` opaquely, reads it dynamically, or whose
source/signature cannot be read is ``unknown`` — a measured gap with
a ratchet ceiling, never a guessed pass. An author may exempt a
parameter (or the opaque verdict) only with a recorded reason in
``metadata["schema_handler"]``; exemptions are censused, not silent.
"""

from __future__ import annotations

import ast
import functools
import inspect
import sys
import textwrap
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

__all__ = [
    "SCHEMA_HANDLER_CATEGORIES",
    "SchemaHandlerFinding",
    "SchemaHandlerReport",
    "schema_handler_census",
    "schema_handler_report",
]

#: Finding categories, in report order.
SCHEMA_HANDLER_CATEGORIES = (
    # Schema parameter dispatch will reject: not keyword-capable on
    # the handler and no **kwargs to absorb it.
    "rejected",
    # Schema parameter is the handler's *args/**kwargs name itself.
    "variadic_schema",
    # Keyword-capable handler parameter absent from the schema.
    "undeclared_accepted",
    # Literal kwargs consumption absent from the schema.
    "undeclared_consumed",
    # Schema parameter absorbed by **kwargs, consumed nowhere.
    "swallowed_unconsumed",
    # Schema/handler disagree on required for a shared parameter.
    "required_mismatch",
    # Handler requires a parameter dispatch can never supply
    # (positional-only, or an unbound self/cls).
    "unreachable_required",
)

CLEAN = "clean"
FLAGGED = "flagged"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class SchemaHandlerFinding:
    category: str
    param: str
    detail: str = ""


@dataclass(frozen=True)
class SchemaHandlerReport:
    tool: str
    status: str  # CLEAN | FLAGGED | UNKNOWN
    findings: tuple[SchemaHandlerFinding, ...] = ()
    exempted: tuple[SchemaHandlerFinding, ...] = ()
    unknown_reason: str = ""
    consumed_kwargs: tuple[str, ...] = ()
    accepts_kwargs: bool = False
    opaque_exempted: bool = False


def _exemptions(spec: Any) -> tuple[dict[str, str], str]:
    """Validated ``metadata["schema_handler"]`` exemptions.

    Shape: ``{"exempt_params": {param: reason}, "opaque_reason": str}``.
    A malformed exemption is refused loudly — a typo'd exemption that
    silently censused as flagged (or worse, clean) would lie either way.
    """
    metadata = getattr(spec, "metadata", None) or {}
    name = getattr(spec, "name", "<unnamed>")
    if not isinstance(metadata, dict):
        raise ValueError(
            f"tool {name!r}: metadata must be a dict, got "
            f"{type(metadata).__name__}")
    raw = metadata.get("schema_handler")
    if raw is None:
        return {}, ""
    if not isinstance(raw, dict) or not set(raw) <= {
            "exempt_params", "opaque_reason"}:
        raise ValueError(
            f"tool {name!r}: metadata['schema_handler'] must be a dict "
            f"with keys 'exempt_params' and/or 'opaque_reason', got "
            f"{raw!r}")
    exempt: dict[str, str] = {}
    params = raw.get("exempt_params") or {}
    if not isinstance(params, dict):
        raise ValueError(
            f"tool {name!r}: metadata['schema_handler']"
            f"['exempt_params'] must be a dict of param -> reason")
    for param, reason in params.items():
        if not isinstance(param, str) or not param.strip() or \
                not isinstance(reason, str) or not reason.strip():
            raise ValueError(
                f"tool {name!r}: schema_handler exemptions need a "
                f"non-empty param and reason, got {param!r}: {reason!r}")
        exempt[param.strip()] = reason.strip()
    opaque = raw.get("opaque_reason") or ""
    if not isinstance(opaque, str):
        raise ValueError(
            f"tool {name!r}: metadata['schema_handler']"
            f"['opaque_reason'] must be a string")
    return exempt, opaque.strip()


def _handler_source(fn: Any) -> str | None:
    target = fn
    if isinstance(fn, functools.partial):
        target = fn.func
    for candidate in (target, getattr(target, "__call__", None),
                      type(target).__call__ if not inspect.isfunction(
                          target) and not inspect.ismethod(target)
                      else None):
        if candidate is None:
            continue
        try:
            return textwrap.dedent(inspect.getsource(candidate))
        except (OSError, TypeError):
            continue
    return None


def _handler_globals(
        fn: Any) -> tuple[set[str] | None, set[str] | None]:
    """(resolvable names, module names) for handler loads:
    ``fn.__globals__`` keys plus builtin names, and the module
    keys alone. (None, None) when unprovable — no globals
    dict, a module ``__getattr__`` (PEP 562 can invent
    names), or a custom ``__builtins__`` whose contents
    cannot be enumerated."""
    target = fn
    if isinstance(fn, functools.partial):
        target = fn.func
    for candidate in (target, getattr(target, "__call__", None),
                      type(target).__call__ if not inspect.isfunction(
                          target) and not inspect.ismethod(target)
                      else None):
        if candidate is None:
            continue
        globals_dict = getattr(candidate, "__globals__", None)
        if not isinstance(globals_dict, dict):
            continue
        if "__getattr__" in globals_dict:
            return None, None
        builtins_entry = globals_dict.get("__builtins__")
        if isinstance(builtins_entry, dict):
            builtin_names = set(builtins_entry)
        elif inspect.ismodule(builtins_entry) or \
                builtins_entry is None:
            import builtins as _builtins_module
            builtin_names = set(dir(_builtins_module))
        else:
            return None, None
        return set(globals_dict) | builtin_names, set(globals_dict)
    return None, None


def _match_captures(pattern: ast.AST) -> set[str]:
    """Names a match pattern binds (``case kwargs``, ``[*rest]``...)."""
    captures: set[str] = set()
    if isinstance(pattern, ast.MatchAs):
        if pattern.name:
            captures.add(pattern.name)
        if pattern.pattern is not None:
            captures.update(_match_captures(pattern.pattern))
    elif isinstance(pattern, ast.MatchStar):
        if pattern.name:
            captures.add(pattern.name)
    elif isinstance(pattern, ast.MatchMapping):
        if pattern.rest:
            captures.add(pattern.rest)
        for sub in pattern.patterns:
            captures.update(_match_captures(sub))
    elif isinstance(pattern, (ast.MatchSequence, ast.MatchOr)):
        for sub in pattern.patterns:
            captures.update(_match_captures(sub))
    elif isinstance(pattern, ast.MatchClass):
        for sub in (*pattern.patterns, *pattern.kwd_patterns):
            captures.update(_match_captures(sub))
    return captures


def _bound_names(node: ast.AST) -> set[str]:
    """Names bound directly in a function/class body (not nested)."""
    bound: set[str] = set()

    def targets(target: ast.AST) -> None:
        if isinstance(target, ast.Name):
            bound.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                targets(elt)
        elif isinstance(target, ast.Starred):
            targets(target.value)

    def visit(child: ast.AST) -> None:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                              ast.ClassDef)):
            bound.add(child.name)
            return  # nested scope: its bindings are its own
        if isinstance(child, ast.Lambda):
            return
        if isinstance(child, ast.Match):
            for case in child.cases:
                bound.update(_match_captures(case.pattern))
        if isinstance(child, getattr(ast, "TypeAlias", ())):
            bound.add(child.name.id)
            return  # the alias value is a lazy scope of its own
        if isinstance(child, ast.Delete):
            for target in child.targets:
                targets(target)
        if isinstance(child, ast.comprehension):
            # Comprehension targets bind in the comprehension scope,
            # but a walrus there binds in the containing function.
            for sub in ast.iter_child_nodes(child):
                if sub is not child.target:
                    visit(sub)
            return
        if isinstance(child, (ast.Assign, ast.AnnAssign,
                              ast.AugAssign)):
            for target in (child.targets if isinstance(
                    child, ast.Assign) else [child.target]):
                targets(target)
        elif isinstance(child, (ast.For, ast.AsyncFor)):
            targets(child.target)
        elif isinstance(child, (ast.With, ast.AsyncWith)):
            for item in child.items:
                if item.optional_vars is not None:
                    targets(item.optional_vars)
        elif isinstance(child, ast.ExceptHandler):
            if child.name:
                bound.add(child.name)
        elif isinstance(child, ast.NamedExpr):
            targets(child.target)
        elif isinstance(child, (ast.Import, ast.ImportFrom)):
            for alias in child.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        for sub in ast.iter_child_nodes(child):
            visit(sub)

    for stmt in getattr(node, "body", []):
        if isinstance(stmt, ast.stmt):
            visit(stmt)
    return bound


def _declared_names(node: ast.AST, kind: type) -> set[str]:
    names: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, kind):
            names.update(child.names)
    return names


class _ConstIter:
    """A provably-known lazy iterator: ``iter([])``,
    ``reversed([1])``, ``zip([], [1])``... ``items`` is what it
    would yield; consuming it (``next`` / iteration / ``list``)
    invalidates the binding, so a second consumption is unknown,
    never a guessed replay."""

    __slots__ = ("items", "kind", "real_type", "full",
                 "source_node", "source_env", "pulled")

    def __init__(self, items: tuple | None,
                 kind: str = "iter",
                 real_type: Any = None,
                 full: tuple | None = None,
                 source_node: Any = None,
                 source_env: dict | None = None,
                 pulled: int = 0) -> None:
        self.items = items
        self.pulled = pulled
        # Creating call node + snapshot env, so consuming a
        # bound lazy iterator (r = map(f, [1, 2]); list(r))
        # rescans the source for a definite later-element
        # raise even when items are unproven.
        self.source_node = source_node
        self.source_env = source_env
        self.kind = kind
        # Full item sequence at creation, so __setstate__(n)
        # can rewind/fast-forward provably; None when the
        # creation sequence is unproven.
        self.full = items if full is None else full
        # Exact iterator type (list_iterator, enumerate, ...)
        # when the creating builtin/source proves it, so
        # type(it) folds to the real type object and calling
        # it probes that type's constructor.
        self.real_type = real_type

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstIter) and \
            self.kind == other.kind and self.items == other.items

    def __hash__(self) -> int:
        return id(self)


class _ConstSentinelIter:
    """``iter(callable, sentinel)``: each pull calls the
    callable and tests ``yielded == sentinel``. Carries the
    callable node, a snapshot env, and the sentinel const so
    a later ``next`` / consumption can prove the first pull."""

    __slots__ = ("func_node", "env", "sentinel", "token")

    def __init__(self, func_node: Any, env: dict,
                 sentinel: Any, token: int = 0) -> None:
        self.func_node = func_node
        self.env = env
        self.sentinel = sentinel
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstSentinelIter) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstContext:
    """A provably-known context manager: ``suppress(ValueError)``
    (``exceptions`` = matched names, None = unknown) or
    ``nullcontext(value)`` (never suppresses)."""

    __slots__ = ("kind", "exceptions", "value")

    def __init__(self, kind: str,
                 exceptions: frozenset | None = None,
                 value: Any = None) -> None:
        self.kind = kind
        self.exceptions = exceptions
        self.value = value

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstContext) and \
            self.kind == other.kind and \
            self.exceptions == other.exceptions and \
            self.value == other.value

    def __hash__(self) -> int:
        return id(self)


class _ConstExc:
    """A provably-typed exception instance: the ``e`` in
    ``except ValueError as e`` when the body provably raises
    exactly that kind. ``type(e) is TypeError`` folds False."""

    __slots__ = ("name", "args", "raised")

    def __init__(self, name: str,
                 args: tuple | None = None,
                 raised: bool = False) -> None:
        self.name = name
        self.args = args
        # A caught exception carries a real __traceback__;
        # a merely constructed one has __traceback__ None.
        self.raised = raised

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstExc) and \
            self.name == other.name and self.args == other.args

    def __hash__(self) -> int:
        return hash(("_ConstExc", self.name))


class _ConstTraceback:
    """``e.__traceback__`` of a caught exception: tb_frame /
    tb_lasti / tb_lineno are readonly, tb_next accepts only
    a traceback or None and may not be deleted."""

    __slots__ = ("token",)

    def __init__(self, token: int = 0) -> None:
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstTraceback) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstFrame:
    """``tb.tb_frame``: f_back / f_builtins / f_code /
    f_globals / f_lasti / f_locals are readonly, f_lineno
    assignment outside a trace function raises ValueError,
    f_trace is writable, f_trace_lines / f_trace_opcodes
    accept only bool. No attribute may be added."""

    __slots__ = ("token",)

    def __init__(self, token: int = 0) -> None:
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstFrame) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstDictView:
    """``d.keys()`` / ``d.values()`` / ``d.items()`` on a
    const dict: set-like ops on keys/items, iteration and
    membership fold through a real view of the copied
    mapping, so ``{}.keys() | 1`` proves TypeError."""

    __slots__ = ("kind", "mapping")

    def __init__(self, kind: str, mapping: dict) -> None:
        self.kind = kind
        self.mapping = mapping

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstDictView) and \
            self.kind == other.kind and \
            self.mapping == other.mapping

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return bool(self.mapping)


class _ConstMappingProxy:
    """``vars(Class)`` / ``Class.__dict__``: a read-only
    mappingproxy over a namespace snapshot. Mutation
    (item store/delete, ``update``/``pop``/``setdefault``/
    ``clear``/``popitem``, ``|=``) raises TypeError /
    AttributeError; reads fold through a real mappingproxy
    copy. The snapshot is cleared by any possible mutation
    (``_is_mutable_const``), since the live proxy reflects
    later class-namespace writes."""

    __slots__ = ("mapping",)

    def __init__(self, mapping: dict) -> None:
        self.mapping = mapping

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstMappingProxy) and \
            self.mapping == other.mapping

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return bool(self.mapping)


class _ConstGenericAlias:
    """``list[int]``: a parameterized generic. Truthy, equal to
    itself, but ``isinstance(1, list[int])`` raises TypeError."""

    __slots__ = ("origin", "args")

    def __init__(self, origin: type, args: Any) -> None:
        self.origin = origin
        self.args = args

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstGenericAlias) and \
            self.origin is other.origin and \
            self.args == other.args

    def __hash__(self) -> int:
        return hash(("_ConstGenericAlias", self.origin))


class _ConstUnion:
    """``int | str`` (parts may include a generic alias, which
    makes isinstance/issubclass raise TypeError)."""

    __slots__ = ("parts",)

    def __init__(self, parts: tuple) -> None:
        self.parts = parts

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstUnion) and \
            self.parts == other.parts

    def __hash__(self) -> int:
        return hash(("_ConstUnion", len(self.parts)))


class _ConstBound:
    """A bound callable captured as a const: ``f = [].append``,
    ``m = int.from_bytes``, ``f = len``, ``f = g.close``.
    ``obj`` is the receiver snapshot (None = unproven after a
    possible mutation); ``source`` is the receiver name when it
    was a plain name, so tracked mutations of that name update
    the snapshot. ``builtin`` names a captured builtin instead.
    Calling it probes exactly like the direct call."""

    __slots__ = ("obj", "attr", "source", "builtin", "proven")

    def __init__(self, obj: Any = None, attr: str = "",
                 source: str | None = None,
                 builtin: str | None = None,
                 proven: bool = True) -> None:
        self.obj = obj
        self.attr = attr
        self.source = source
        self.builtin = builtin
        self.proven = proven

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstBound) and \
            self.attr == other.attr and \
            self.source == other.source and \
            self.builtin == other.builtin and \
            self.proven == other.proven and \
            _const_values_equal(self.obj, other.obj)

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstMemoryView:
    """``memoryview(const)``: item store/delete/augassign probe
    on a real view of a copied receiver, so a read-only view
    (over bytes) raises and a writable one (over bytearray)
    stays live for valid stores."""

    __slots__ = ("obj", "source", "released", "token")

    def __init__(self, obj: Any, source: str | None = None,
                 released: bool = False, token: int = 0) -> None:
        self.obj = obj
        self.source = source
        self.released = released
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstMemoryView) and \
            self.source == other.source and \
            self.released == other.released and \
            self.token == other.token and \
            _const_values_equal(self.obj, other.obj)

    def __hash__(self) -> int:
        return id(self)

    def __len__(self) -> int:
        try:
            return len(self.obj)
        except Exception:
            return 1

    def __bool__(self) -> bool:
        return len(self) > 0


class _ConstGen:
    """A bound generator expression with tracked protocol
    state: ``items`` remaining (None = unproven), ``started``
    (send(non-None) before the first yield raises TypeError),
    ``closed`` (close()/exhaustion: next/send raise
    StopIteration, list() stays live and empty). ``token``
    identifies one generator object across alias bindings so a
    state transition updates every alias."""

    __slots__ = ("items", "started", "closed", "token",
                 "source_node", "source_env", "pulled")

    def __init__(self, items: tuple | None, started: bool = False,
                 closed: bool = False, token: int = 0,
                 source_node: Any = None,
                 source_env: dict | None = None,
                 pulled: int = 0) -> None:
        self.items = items
        self.pulled = pulled
        self.source_node = source_node
        self.source_env = source_env
        self.started = started
        self.closed = closed
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstGen) and \
            self.token == other.token and \
            self.items == other.items and \
            self.started == other.started and \
            self.closed == other.closed

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstClass:
    """A class defined in the handler with provable bases,
    metaclass and body namespace: ``class C(int): pass`` then
    ``C('a')`` probes by constructing a real twin class.
    ``namespace`` holds const class vars; ``methods`` names
    functions defined in the body (an ``__init__`` /
    ``__new__`` / ``__init_subclass__`` there makes
    instantiation/creation unproven). ``token`` identifies one
    class object; ``real`` caches the twin."""

    __slots__ = ("name", "bases", "metaclass", "namespace",
                 "methods", "token", "real", "method_info",
                 "complete", "init_attrs", "slots", "init_complete",
                 "type_params")

    def __init__(self, name: str, bases: tuple = (),
                 metaclass: Any = None,
                 namespace: dict | None = None,
                 methods: frozenset = frozenset(),
                 token: int = 0,
                 method_info: dict | None = None,
                 complete: bool = True,
                 init_attrs: dict | None = None,
                 slots: tuple | None = None,
                 init_complete: bool = True,
                 type_params: tuple = ()) -> None:
        self.name = name
        self.bases = bases
        self.metaclass = metaclass
        self.namespace = dict(namespace or {})
        self.methods = methods
        self.token = token
        self.real: Any = None
        self.method_info = dict(method_info or {})
        self.complete = complete
        self.init_attrs = dict(init_attrs or {})
        self.slots = slots
        self.init_complete = init_complete
        self.type_params = type_params

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstClass) and \
            self.token == other.token

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstFunction:
    """A function/lambda defined in the handler, with the
    facts a call/decorator application can prove: arity,
    a deterministic body raise, and a known return (a const,
    ``None`` for pass, or the identity argument). ``kind`` is
    plain / classmethod / staticmethod / property wrapping.
    Anything else about the body is unproven, never guessed."""

    __slots__ = ("name", "min_args", "max_args", "kwonly",
                 "kwonly_required", "has_kwargs", "raise_kind",
                 "return_known", "return_value", "identity_arg",
                 "kind", "token", "param_names", "attrs",
                 "is_async", "closure_count", "type_params",
                 "yields", "return_node", "posonly_count",
                 "plain_copy", "stateful", "body",
                 "body_super_ok", "refs", "pure_body",
                 "defaults", "kwdefaults")

    def __init__(self, name: str = "<lambda>",
                 min_args: int = 0, max_args: Any = 0,
                 kwonly: frozenset = frozenset(),
                 kwonly_required: frozenset = frozenset(),
                 has_kwargs: bool = False,
                 raise_kind: str | None = None,
                 return_known: bool = False,
                 return_value: Any = None,
                 identity_arg: int | None = None,
                 kind: str = "plain", token: int = 0,
                 param_names: tuple = (),
                 attrs: dict | None = None,
                 is_async: bool = False,
                 closure_count: int = 0,
                 type_params: tuple = (),
                 yields: tuple | None = None,
                 return_node: Any = None,
                 posonly_count: int = 0,
                 plain_copy: Any = None,
                 stateful: bool = False,
                 body: Any = None,
                 body_super_ok: bool = False,
                 refs: frozenset = frozenset(),
                 pure_body: bool = False,
                 defaults: tuple = (),
                 kwdefaults: dict | None = None) -> None:
        self.name = name
        self.min_args = min_args
        self.max_args = max_args
        self.kwonly = kwonly
        self.kwonly_required = kwonly_required
        self.has_kwargs = has_kwargs
        self.raise_kind = raise_kind
        self.return_known = return_known
        self.return_value = return_value
        self.identity_arg = identity_arg
        self.kind = kind
        self.token = token
        self.param_names = param_names
        self.attrs = dict(attrs or {})
        self.is_async = is_async
        self.closure_count = closure_count
        self.type_params = type_params
        self.yields = yields
        self.return_node = return_node
        self.posonly_count = posonly_count
        self.plain_copy = plain_copy
        # Body mutates self / a closure cell and a raise or
        # return depends on that state: one probe cannot
        # prove repeatability, so a protocol use is dynamic.
        self.stateful = stateful
        # Body AST (lambda expression or statement tuple)
        # when a per-call probe with actual argument values
        # is sound: every loaded name is a parameter, bound
        # in the body, a builtin, or a known global, and no
        # closure/class-scope capture can supply it. Else
        # None and the body stays unproven.
        self.body = body
        self.body_super_ok = body_super_ok
        # Free names the body loads from the defining scope:
        # snapshot facts (return B()) go stale if one
        # rebinds before the call.
        self.refs = refs
        # Body-eligible and mutation-free (no attribute/
        # subscript stores, no non-safe calls): calling it
        # cannot mutate tracked consts or read **kwargs.
        self.pure_body = pure_body
        # Default values aligned to the last positional
        # parameters / kwonly names, as (known?, value):
        # a call omitting the argument runs the body with
        # the default, so the body probe must bind it.
        self.defaults = defaults
        self.kwdefaults = dict(kwdefaults or {})

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstFunction) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstProperty:
    """``property(fget, fset, fdel)`` / ``@property`` with
    provable accessor functions (None = absent accessor)."""

    __slots__ = ("fget", "fset", "fdel", "token")

    def __init__(self, fget: Any = None, fset: Any = None,
                 fdel: Any = None, token: int = 0) -> None:
        self.fget = fget
        self.fset = fset
        self.fdel = fdel
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstProperty) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstInstance:
    """An instance of a handler-defined class: its class
    marker, provable instance attributes, and (for a builtin
    subclass) the underlying builtin value. ``complete``
    means the attribute surface is fully known, so a missing
    attribute provably raises AttributeError."""

    __slots__ = ("cls", "attrs", "token", "complete",
                 "base_value")

    def __init__(self, cls: Any, attrs: dict | None = None,
                 token: int = 0, complete: bool = True,
                 base_value: Any = None) -> None:
        self.cls = cls
        self.attrs = dict(attrs or {})
        self.token = token
        self.complete = complete
        self.base_value = base_value

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstInstance) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstDescriptor:
    """``staticmethod(wrapped)`` / ``classmethod(wrapped)`` as a
    namespace value or standalone object, wrapping any const
    (a defined function, a captured builtin, a non-callable).
    Access through a class/instance unwraps staticmethod and
    binds classmethod; the descriptor object itself is
    callable only for staticmethod (it delegates)."""

    __slots__ = ("kind", "wrapped", "token")

    def __init__(self, kind: str, wrapped: Any,
                 token: int = 0) -> None:
        self.kind = kind
        self.wrapped = wrapped
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstDescriptor) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstBoundDescriptor:
    """A classmethod accessed through a class/instance:
    calling it prepends the class to the wrapped callable
    (``classmethod(len)`` accessed as ``C.x`` then ``C.x()``
    calls ``len(C)``; ``classmethod(1)`` binds then raises
    TypeError on call)."""

    __slots__ = ("wrapped", "receiver", "token")

    def __init__(self, wrapped: Any, receiver: Any,
                 token: int = 0) -> None:
        self.wrapped = wrapped
        self.receiver = receiver
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstBoundDescriptor) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstMemberDescriptor:
    """``C.x`` for a ``__slots__`` entry: the member
    descriptor itself. ``__get__`` on an unset slot raises
    AttributeError, on a wrong-type receiver TypeError;
    ``__set__`` / ``__delete__`` likewise; owner-only get
    (``__get__(None, C)``) returns the descriptor."""

    __slots__ = ("cls", "attr", "token")

    def __init__(self, cls: Any, attr: str,
                 token: int = 0) -> None:
        self.cls = cls
        self.attr = attr
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstMemberDescriptor) and \
            self.attr == other.attr and \
            isinstance(self.cls, _ConstClass) and \
            isinstance(other.cls, _ConstClass) and \
            self.cls.token == other.cls.token and \
            self.cls.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstGetSetDescriptor:
    """A builtin getset descriptor reached through its owner
    type: ``int.real``, ``BaseException.args``,
    ``type.__name__``. Calling its ``__get__`` / ``__set__``
    / ``__delete__`` directly probes the real descriptor on
    a copied receiver: a wrong-type receiver raises
    TypeError, a readonly slot AttributeError."""

    __slots__ = ("owner", "attr")

    def __init__(self, owner: type, attr: str) -> None:
        self.owner = owner
        self.attr = attr

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstGetSetDescriptor) and \
            self.owner is other.owner and \
            self.attr == other.attr

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstSuper:
    """``super(cls, obj)``: attribute lookup starts after
    ``cls`` in ``obj``'s MRO; the object itself is not
    callable and a missing attribute raises AttributeError."""

    __slots__ = ("cls", "obj", "token")

    def __init__(self, cls: Any, obj: Any,
                 token: int = 0) -> None:
        self.cls = cls
        self.obj = obj
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstSuper) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstTypeParam:
    """One PEP 695 type parameter (``class C[T: bound]``):
    ``__bound__`` / ``__default__`` evaluate lazily on access,
    so an undefined bound name raises only then."""

    __slots__ = ("name", "bound_node", "default_node",
                 "constraints_node", "token")

    def __init__(self, name: str, bound_node: Any = None,
                 default_node: Any = None,
                 constraints_node: Any = None,
                 token: int = 0) -> None:
        self.name = name
        self.bound_node = bound_node
        self.default_node = default_node
        self.constraints_node = constraints_node
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstTypeParam) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstTypeAlias:
    """``type Alias = value`` (PEP 695): not callable, not a
    type argument, ``__value__`` evaluates lazily on access
    and is read-only."""

    __slots__ = ("name", "value_node", "type_params", "token")

    def __init__(self, name: str, value_node: Any = None,
                 type_params: tuple = (),
                 token: int = 0) -> None:
        self.name = name
        self.value_node = value_node
        self.type_params = type_params
        self.token = token

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstTypeAlias) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstCode:
    """``fn.__code__`` facts: ``replace(**kw)`` validates its
    arguments, and assigning a code object whose closure
    size differs from the function's raises ValueError."""

    __slots__ = ("name", "argcount", "kwonly_count",
                 "closure_count", "param_names", "token",
                 "posonly_count", "kwonly_names",
                 "has_vararg", "has_kwarg", "raise_kind",
                 "return_known", "return_value",
                 "identity_arg", "unknown")

    def __init__(self, name: str = "<lambda>",
                 argcount: int = 0, kwonly_count: int = 0,
                 closure_count: int = 0,
                 param_names: tuple = (),
                 token: int = 0,
                 posonly_count: int = 0,
                 kwonly_names: tuple = (),
                 has_vararg: bool = False,
                 has_kwarg: bool = False,
                 raise_kind: Any = None,
                 return_known: bool = False,
                 return_value: Any = None,
                 identity_arg: Any = None,
                 unknown: bool = False) -> None:
        self.name = name
        self.argcount = argcount
        self.kwonly_count = kwonly_count
        self.closure_count = closure_count
        self.param_names = param_names
        self.token = token
        # Signature/body facts so a function whose __code__
        # was swapped calls with the new code's arity and
        # body, not the original function's.
        self.posonly_count = posonly_count
        self.kwonly_names = kwonly_names
        self.has_vararg = has_vararg
        self.has_kwarg = has_kwarg
        self.raise_kind = raise_kind
        self.return_known = return_known
        self.return_value = return_value
        self.identity_arg = identity_arg
        self.unknown = unknown

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstCode) and \
            self.token == other.token and self.token != 0

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


class _ConstUnknown:
    """A value known to exist (an instance attribute assigned
    from a parameter) whose value itself is unproven."""

    __slots__ = ("value_type",)

    def __init__(self, value_type: Any = None) -> None:
        self.value_type = value_type

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _ConstUnknown) and \
            self.value_type == other.value_type

    def __hash__(self) -> int:
        return id(self)

    def __bool__(self) -> bool:
        return True


def _const_values_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    try:
        if left != left and right != right:  # NaN
            return True
        return bool(left == right)
    except Exception:
        return left is right


class _KwargsWalk:
    """Scope-, rebind- and dead-code-aware ``**kwargs`` analysis.

    ``env`` maps names in the current scope chain to whether they
    still alias the handler's ``**kwargs`` dict. A reference through
    a name that a nested scope binds, or that was rebound, is not
    the handler's dict and proves nothing. Any other load of an
    aliasing name that is not a literal consumption pattern is an
    escape (returned, iterated, unpacked, compared, passed whole)
    and makes the verdict opaque. Reads inside a nested function
    or lambda are opaque too: whether it is ever called cannot be
    proven from the handler source, so they never census clean.
    Provably dead code (``if False:``, ``if 1 == 2:``, reads
    after a block that always returns/raises/breaks — through
    if/while/for/try/match/with — and non-matching match cases,
    ``for _ in []:``, after ``return`` / ``assert False``, after
    an infinite loop with no break, in a dead eager-comprehension
    element, in a function-scope annotation, or after an
    unshadowed termination call such as ``sys.exit()``,
    after a deterministic raise such as ``1 / 0`` or
    ``int("x")``, or under a test on a local bound to a
    constant (``x = False; if x:`` — const-env propagation
    with invalidation on rebind, branch merge, mutation and
    escape) neither consumes nor escapes. The same proof covers
    isinstance/issubclass/type/identity/callable/getattr/complex
    folds on consts, empty lazy iterables (``reversed([])``,
    ``zip([], x)``, ``next(iter([]))``), a ``with`` over a const
    non-context-manager or a ``suppress`` that cannot match the
    body's provable raise, a handler type that is not a class,
    and pure method folds on mutable consts (``d.get("a")``),
    binding lifecycle (``except ... as e`` deletes ``e`` at
    block exit, ``del x`` unbinds, comprehension targets do
    not leak, a completed ``for`` leaves its last item bound,
    unbound ``x += 1`` raises before its RHS), match class
    patterns (``case str():`` on an int subject is dead),
    generic-alias / ``type(const)()`` / ``__class__`` /
    ``dict.fromkeys`` folds, comprehension unpack and
    unhashable-element raises (including a consumed
    generator), and duplicate / non-mapping ``**kwargs`` or
    a non-class ``suppress`` argument raising TypeError,
    attribute write/delete on a const object with no
    ``__dict__`` (``x = 1; x.foo = 2``), an invalid class
    definition (non-class base/metaclass, duplicate or
    layout-conflicting bases, unknown class keyword),
    unfolded builtin calls (``memoryview(1)``, ``object(1)``,
    ``super(1)``, ``vars(1)``, ``compile`` syntax/mode,
    ``print(file=1)``, ``setattr``/``delattr`` on a const),
    a subscript/attribute augmented-assignment load that
    provably raises, a fully consumed generator whose
    elements provably raise in a consumer (``sum``/``join``/
    ``set``/``dict``/...), and a load of a name absent from
    the handler's ``__globals__`` and builtins, a bound
    method/builtin call (``f = [].append; f(1, 2)``,
    ``f = len; f(1)``), a bytearray/memoryview item
    write/delete/augassign that provably raises, class
    instantiation against provable bases (``class C: pass;
    C(1)``) and creation residuals (metaclass conflict,
    ``__slots__``/class-var conflict), mutation of a dict/set
    during iteration over it (size change, then the next
    iteration raises RuntimeError), a bound generator's
    exhaustion/protocol (``list(g); next(g)``, ``g.send(1)``
    just-started, ``g.throw(...)``, close-then-next), an
    undefined-global augmented assignment, operator folds
    whose type error an oversize guard must not mask
    (``1 << 1.5``, ``2.0 ** 10000``), and zero-argument
    ``super()`` outside a method body.
    A write-only subscript
    (``kwargs["x"] = 1``) is not consumption; an augmented one
    (``kwargs["x"] += 1``) reads, so it is. Match captures and
    ``type`` aliases rebind like assignments, a walrus inside a
    comprehension binds the containing scope, and reaching for
    ``locals()`` / ``vars()`` / ``eval`` (unshadowed) escapes
    analysis entirely. Bindings made on only some paths (a branch,
    a loop body, a match case) do not prove an alias — or a
    shadowed builtin — after the join; a rebind on any path
    invalidates the alias there.
    """

    #: Builtins that can reach the handler's locals (and so the
    #: ``**kwargs`` dict) without naming it. ``vars`` only escapes
    #: with no argument (``vars()`` is ``locals()``); a bare
    #: reference still escapes, since it can be called later.
    _ESCAPE_BUILTINS = frozenset(
        {"locals", "vars", "eval", "exec", "globals", "__builtins__"})
    _BUILTIN_MODULES = frozenset({"builtins", "__builtins__"})
    #: Unshadowed calls that never return to the handler.
    #: ``exit``/``quit`` and ``sys.exit`` raise ``SystemExit``
    #: (catchable, finally runs); ``os._exit``/``os.abort`` end
    #: the process (no handler, no finally, no ``__exit__``).
    _TERMINATION_BUILTINS = frozenset({"exit", "quit"})
    _SYS_TERMINATION = frozenset({"exit"})
    _OS_TERMINATION = frozenset({"_exit", "abort"})
    _HARD_TERMINATION = frozenset({"_exit", "abort"})
    #: Exception types known to derive from ``Exception`` (not
    #: directly from ``BaseException``), for handler matching.
    _EXCEPTION_SUBCLASSES = frozenset({
        "Exception", "ArithmeticError", "AssertionError",
        "AttributeError", "BufferError", "EOFError", "ImportError",
        "LookupError", "MemoryError", "NameError", "OSError",
        "ReferenceError", "RuntimeError", "SyntaxError",
        "SystemError", "TypeError", "ValueError", "ZeroDivisionError",
        "FloatingPointError", "OverflowError", "IndexError",
        "KeyError", "ModuleNotFoundError", "UnboundLocalError",
        "RecursionError", "NotImplementedError", "FileNotFoundError",
        "PermissionError", "TimeoutError", "ConnectionError",
        "StopIteration", "StopAsyncIteration",
        "UnicodeError", "UnicodeDecodeError",
        "UnicodeEncodeError", "IndentationError", "TabError",
        "IsADirectoryError", "NotADirectoryError",
        "FileExistsError", "BlockingIOError", "InterruptedError",
        "ChildProcessError", "ProcessLookupError",
        "BrokenPipeError", "ConnectionAbortedError",
        "ConnectionRefusedError", "ConnectionResetError",
        "ExceptionGroup",
    })
    _BASE_ONLY_EXCEPTIONS = frozenset({
        "BaseException", "SystemExit", "KeyboardInterrupt",
        "GeneratorExit", "BaseExceptionGroup",
    })
    _BUILTIN_NAMES = frozenset({
        "abs", "all", "any", "ascii", "bin", "bool", "breakpoint",
        "bytearray", "bytes", "callable", "chr", "classmethod",
        "compile", "complex", "delattr", "dict", "dir", "divmod",
        "enumerate", "filter", "float", "format", "frozenset",
        "getattr", "hasattr", "hash", "help", "hex", "id", "input",
        "int", "isinstance", "issubclass", "iter", "len", "list",
        "map", "max", "memoryview", "min", "next", "object", "oct",
        "open", "ord", "pow", "print", "property", "range", "repr",
        "reversed", "round", "set", "setattr", "slice", "sorted",
        "staticmethod", "str", "sum", "super", "tuple", "type",
        "zip", "__import__", "aiter", "anext", "__build_class__",
    })

    #: Unshadowed builtins safe to fold / probe on const args:
    #: pure, no I/O, no code execution, no identity tricks.
    _SAFE_BUILTINS = frozenset({
        "abs", "all", "any", "ascii", "bin", "bool", "bytearray",
        "bytes", "callable", "chr", "complex", "dict", "divmod",
        "float",
        "format", "frozenset", "getattr", "hasattr", "hash",
        "hex", "int", "isinstance", "issubclass", "len", "list",
        "max", "min", "oct", "ord", "pow", "range", "repr",
        "round", "set", "slice", "sorted", "str", "sum", "tuple",
        "type",
    })
    #: Builtins returning a lazy iterator over their argument(s).
    _LAZY_BUILTINS = frozenset({
        "iter", "reversed", "enumerate", "zip", "map", "filter"})
    #: Pure methods on a mutable const: folding them on a copy
    #: proves the result and mutates nothing at runtime.
    _PURE_METHODS = frozenset({
        "get", "keys", "values", "items", "copy", "count",
        "index", "isdisjoint", "issubset", "issuperset", "union",
        "intersection", "difference", "symmetric_difference",
        "__contains__", "__getitem__", "__len__", "__bool__",
        "hex", "decode", "encode", "join", "split", "rsplit",
        "strip", "lstrip", "rstrip", "upper", "lower", "title",
        "capitalize", "casefold", "swapcase", "startswith",
        "endswith", "find", "rfind", "format", "format_map",
        "replace", "partition", "rpartition", "removeprefix",
        "removesuffix", "zfill", "center", "ljust", "rjust",
        "expandtabs", "isdigit", "isalpha", "isalnum", "isspace",
        "isupper", "islower", "istitle", "isidentifier",
        "isprintable", "isascii", "isdecimal", "isnumeric",
        "bit_length", "bit_count", "to_bytes", "as_integer_ratio",
        "is_integer", "conjugate", "fromhex",
    })
    _EXCEPTION_TYPES = frozenset({
        "BaseException", "Exception", "ArithmeticError",
        "AssertionError", "AttributeError", "BufferError",
        "EOFError", "ImportError", "LookupError", "MemoryError",
        "NameError", "OSError", "ReferenceError", "RuntimeError",
        "SyntaxError", "SystemError", "TypeError", "ValueError",
        "ZeroDivisionError", "FloatingPointError", "OverflowError",
        "IndexError", "KeyError", "ModuleNotFoundError",
        "UnboundLocalError", "RecursionError",
        "NotImplementedError", "StopIteration", "SystemExit",
        "KeyboardInterrupt", "GeneratorExit", "UnicodeError",
        "UnicodeDecodeError", "UnicodeEncodeError",
        "ExceptionGroup", "BaseExceptionGroup",
        "StopAsyncIteration",
    })

    def __init__(self, escape_names: set[str] | None = None,
                 builtin_modules: set[str] | None = None,
                 termination_names: set[str] | None = None,
                 sys_modules: set[str] | None = None,
                 os_modules: set[str] | None = None,
                 hard_names: set[str] | None = None,
                 declared_keys: set[str] | None = None,
                 suppress_names: set[str] | None = None,
                 nullcontext_names: set[str] | None = None,
                 contextlib_modules: set[str] | None = None,
                 ) -> None:
        self.consumed: set[str] = set()
        self.opaque = False
        # Names that currently denote an escape builtin / the
        # builtins module (imports can add aliases). A name bound
        # in ``env`` shadows the builtin; imported escape names
        # are deliberately not bound in ``env`` (see _walk_Import).
        self.escape_names = set(
            self._ESCAPE_BUILTINS if escape_names is None
            else escape_names)
        self.builtin_modules = set(
            self._BUILTIN_MODULES if builtin_modules is None
            else builtin_modules)
        # Same convention for termination calls / sys / os.
        self.termination_names = set(
            self._TERMINATION_BUILTINS if termination_names is None
            else termination_names)
        self.hard_names = set() if hard_names is None \
            else set(hard_names)
        self.sys_modules = {"sys"} if sys_modules is None \
            else set(sys_modules)
        self.os_modules = {"os"} if os_modules is None \
            else set(os_modules)
        # "function" or "class": annotations evaluate only in
        # class (and module) scope, never in function scope.
        self.scope = "function"
        # Stack of possible-raise collectors, one per enclosing
        # try body being walked. Kinds: "generic" (any exception
        # may escape), a specific exception name, or "hard"
        # (os._exit/abort: no handler or finally runs).
        self._raise_stack: list[set[str]] = []
        # Schema-declared kwargs keys (additionalProperties is
        # false): reading/deleting an undeclared key from the
        # dict deterministically raises KeyError. None = unknown
        # surface, no such proof.
        self.declared_keys = declared_keys
        # Names bound anywhere in the current function scope
        # (compiler locals) and names declared global there: a
        # load of a local before any binding on the walked path
        # deterministically raises UnboundLocalError.
        self.local_names: set[str] = set()
        self.global_names: set[str] = set()
        self.seen_bound: set[str] = set()
        # contextlib suppress / nullcontext tracking, same
        # convention as sys/os: tracked names stay out of env.
        self.suppress_names = set() if suppress_names is None \
            else set(suppress_names)
        self.nullcontext_names = set() \
            if nullcontext_names is None \
            else set(nullcontext_names)
        self.contextlib_modules = set() \
            if contextlib_modules is None \
            else set(contextlib_modules)
        # Const results of call nodes already walked, keyed by
        # node id: a stateful/mutating call (next(it), d.pop(k))
        # invalidates its object, but its own result was proven
        # before that, so a later truth fold of the same node
        # (``if next(it, None):``) still sees the real value.
        self._call_results: dict[int, Any] = {}
        # Robustness budget: a pathological handler source must
        # not hang the census. Exhaustion is opaque (unknown),
        # never a clean verdict.
        self._steps = 0
        # Names resolvable as globals for the handler root:
        # fn.__globals__ keys plus builtin names, or None when
        # unprovable (module __getattr__, custom __builtins__).
        # A load of any other unbound name provably raises
        # NameError before following code can read **kwargs.
        self.known_globals: set[str] | None = None
        # Module globals only (no builtins), for ``global x;
        # del x``: deleting a name the module does not define
        # raises NameError even if a builtin shares the name.
        self.module_globals: set[str] | None = None
        # Attribute-target object consts captured before an
        # assignment clears mutable consts, keyed by node id:
        # x = []; x.foo = 2 must still prove the store raises.
        self._attr_target_consts: dict[int, tuple[bool, Any]] = {}
        # Assigned-value consts for attribute targets, captured
        # with the object const: special-attribute stores are
        # value-typed (inner.__defaults__ = 1 raises, = ()
        # lives), so the store probe needs the real value.
        self._attr_target_values: dict[int, tuple[bool, Any]] = {}
        # Assigned-value consts for subscript targets, captured
        # before the target walk so a store probe uses the real
        # value (bytearray/memoryview stores are value-typed).
        self._subscript_target_values: dict[
            int, tuple[bool, Any]] = {}
        # Zero-arg super() is valid only directly in a method
        # body (comprehensions there included), or when the
        # handler itself closes over a __class__ cell.
        self.super_ok = False
        # Whether annotations in the handler's module
        # evaluate (False under future-annotations, from the
        # handler code object's flags; None = unproven).
        self.annotations_evaluate: bool | None = None
        self._token_counter = 0
        # Class-scope frames: (bound names, outer snapshot).
        # Comprehension/nested-class scopes cannot see class
        # bindings (except a comprehension's outermost
        # iterable), so those scopes restore the snapshot.
        self._class_frames: list[tuple[set[str], dict]] = []
        self._class_invisible: set[str] = set()
        self._probe_depth = 0
        self._rebound_names: dict[str, str] = {}
        self._mutation_chain: dict[int, tuple[Any, Any]] = {}

    def _next_token(self) -> int:
        self._token_counter += 1
        return self._token_counter

    def _probe(self) -> "_KwargsWalk":
        """A nested-scope walk inheriting the escape-name state."""
        probe = _KwargsWalk(
            self.escape_names, self.builtin_modules,
            self.termination_names, self.sys_modules,
            self.os_modules, self.hard_names, self.declared_keys,
            self.suppress_names, self.nullcontext_names,
            self.contextlib_modules)
        probe.known_globals = self.known_globals
        probe.module_globals = self.module_globals
        probe.super_ok = self.super_ok
        probe.annotations_evaluate = self.annotations_evaluate
        probe._token_counter = self._token_counter
        probe._rebound_names = self._rebound_names
        probe._mutation_chain = self._mutation_chain
        return probe

    def _undefined_name_kind(self, name: str,
                             env: dict[str, Any]) -> str | None:
        """NameError/UnboundLocalError if loading ``name`` here
        provably raises: unbound marker, compiler local before
        binding, or a name absent from the handler's globals
        and builtins that no tracked import or earlier binding
        on some path can supply."""
        if self._is_unbound(env, name):
            return "UnboundLocalError" if (
                self.scope == "function"
                and name in self.local_names
                and name not in self.global_names) \
                else "NameError"
        if name in env:
            return None
        if name in self._class_invisible and \
                self.known_globals is not None and \
                name not in self.known_globals:
            # Bound only in an enclosing class scope, which
            # this comprehension/nested-class scope cannot
            # see, and no global supplies it.
            return "NameError"
        if self.scope == "function" \
                and name in self.local_names \
                and name not in self.global_names \
                and name not in self.seen_bound:
            return "UnboundLocalError"
        if self.known_globals is None or name in self.known_globals \
                or name in self.seen_bound \
                or name in self.escape_names \
                or name in self.builtin_modules \
                or name in self.termination_names \
                or name in self.hard_names \
                or name in self.sys_modules \
                or name in self.os_modules \
                or name in self.suppress_names \
                or name in self.nullcontext_names \
                or name in self.contextlib_modules:
            return None
        return "NameError"

    def _record_raise(self, kind: str) -> None:
        if self._raise_stack:
            self._raise_stack[-1].add(kind)

    # -- const-env ------------------------------------------------
    # ``env`` also carries const bindings under a NUL-prefixed key
    # per name, so branch copies/merges thread them with the
    # alias state. A const is only ever a value the analysis
    # itself folded from literals / other consts; any rebind,
    # branch disagreement, mutation or escape invalidates it.
    _CONST_PREFIX = "\0const:"
    _POISON_PREFIX = "\0poison:"
    _UNBOUND_PREFIX = "\0unbound:"
    _MUTATING_METHODS = frozenset({
        "pop", "setdefault", "update", "clear", "append",
        "extend", "insert", "remove", "sort", "reverse", "add",
        "discard", "intersection_update", "difference_update",
        "symmetric_difference_update"})

    @classmethod
    def _const_key(cls, name: str) -> str:
        return cls._CONST_PREFIX + name

    @classmethod
    def _get_const(cls, env: dict[str, Any],
                   name: str) -> tuple[bool, Any]:
        key = cls._const_key(name)
        if key in env:
            return True, env[key]
        return False, None

    @classmethod
    def _clear_const(cls, env: dict[str, Any], name: str) -> None:
        env.pop(cls._const_key(name), None)
        env.pop(cls._POISON_PREFIX + name, None)

    @classmethod
    def _poison(cls, env: dict[str, Any], name: str) -> None:
        """Mark a consumed iterator binding whose remaining
        state is unproven: consuming it again is opaque
        (unknown), never a counted consumption."""
        env[cls._POISON_PREFIX + name] = True

    @classmethod
    def _is_poisoned(cls, env: dict[str, Any], name: str) -> bool:
        return bool(env.get(cls._POISON_PREFIX + name))

    @classmethod
    def _clear_all_consts(cls, env: dict[str, Any]) -> None:
        for key in [k for k in env
                    if k.startswith(cls._CONST_PREFIX)
                    or k.startswith(cls._POISON_PREFIX)]:
            del env[key]

    @staticmethod
    def _is_mutable_const(value: Any) -> bool:
        return isinstance(
            value, (list, dict, set, bytearray, _ConstIter,
                    _ConstGen, _ConstMemoryView,
                    _ConstMappingProxy,
                    _ConstInstance)) or (
            isinstance(value, _ConstBound)
            and value.builtin is None
            and _KwargsWalk._is_mutable_const(value.obj))

    @classmethod
    def _clear_mutable_consts(cls, env: dict[str, Any]) -> None:
        """A possible mutation invalidates every mutable const:
        aliases may share the mutated object on some path. A
        bound method / memoryview over a mutable receiver keeps
        its identity but loses its receiver proof, so a later
        call/store is unproven, never a guessed raise."""
        for key in [k for k in env
                    if k.startswith(cls._CONST_PREFIX)
                    and cls._is_mutable_const(env[k])]:
            value = env[key]
            if isinstance(value, _ConstBound):
                env[key] = _ConstBound(
                    None, value.attr, value.source,
                    value.builtin, proven=False)
            elif isinstance(value, (_ConstIter, _ConstGen)) \
                    and value.items is None and \
                    value.source_node is not None:
                # Bound lazy source marker: consumption scans
                # revalidate the source snapshot against the
                # current env (mutation chain / rebind), so
                # keeping it cannot prove a stale raise.
                continue
            elif isinstance(value, _ConstMemoryView):
                # Identity/release state survives a possible
                # mutation; the receiver snapshot does not.
                if value.released:
                    continue
                del env[key]
            else:
                del env[key]

    def _clear_mutable_except_target(
            self, env: dict[str, Any], target: ast.AST) -> None:
        """Clear mutable consts for a complex binding target,
        but keep the receiver consts the target store itself
        must probe: ``for x[0] in [1]`` still proves a defined
        ``__setitem__`` raise on ``x``."""
        roots: set[str] = set()
        for child in ast.walk(target):
            if isinstance(child, (ast.Attribute, ast.Subscript)):
                root = child.value
                while isinstance(root, (ast.Attribute,
                                        ast.Subscript)):
                    root = root.value
                if isinstance(root, ast.Name):
                    roots.add(root.id)
        saved = {}
        for name in roots:
            key = self._const_key(name)
            if key in env:
                saved[key] = env[key]
        self._clear_mutable_consts(env)
        env.update(saved)

    @classmethod
    def _advance_marker(cls, env: dict[str, Any], name: str,
                        remaining: tuple | None,
                        pulled_delta: int = 0) -> None:
        """Consume a provable iterator binding: ``next(it)``
        advances it to the remaining items (a second ``next``
        then proves StopIteration), ``list(it)`` empties it.
        Every other iterator marker is cleared: a derived
        snapshot (``e = enumerate(it)``) shares the underlying
        state, so consuming one invalidates the rest. A
        remaining of None clears the binding itself (iteration
        in a for/comprehension, where the body may consume
        further items at unknown points)."""
        for key in [k for k in env
                    if k.startswith(cls._CONST_PREFIX)
                    and isinstance(env[k], _ConstIter)
                    and k != cls._const_key(name)]:
            del env[key]
            cls._poison(env, key[len(cls._CONST_PREFIX):])
        if remaining is None and not pulled_delta:
            cls._clear_const(env, name)
            cls._poison(env, name)
        elif remaining is None:
            # next() on an iterator with unproven items:
            # keep the source marker, one pull further in.
            old = env.get(cls._const_key(name))
            if isinstance(old, _ConstIter):
                env[cls._const_key(name)] = _ConstIter(
                    None, old.kind, old.real_type, old.full,
                    old.source_node, old.source_env,
                    old.pulled + pulled_delta)
                env.pop(cls._POISON_PREFIX + name, None)
            else:
                cls._clear_const(env, name)
                cls._poison(env, name)
        else:
            old = env.get(cls._const_key(name))
            env[cls._const_key(name)] = _ConstIter(
                remaining,
                old.kind if isinstance(old, _ConstIter)
                else "iter",
                old.real_type if isinstance(old, _ConstIter)
                else None,
                old.full if isinstance(old, _ConstIter)
                else None,
                old.source_node if isinstance(old, _ConstIter)
                and remaining != () else None,
                old.source_env if isinstance(old, _ConstIter)
                and remaining != () else None,
                (old.pulled + pulled_delta)
                if isinstance(old, _ConstIter) else 0)
            env.pop(cls._POISON_PREFIX + name, None)

    @classmethod
    def _set_gen_state(cls, env: dict[str, Any], token: int,
                       items: tuple | None, started: bool,
                       closed: bool,
                       pulled_delta: int = 0) -> None:
        """Transition every alias of one generator object."""
        for key in list(env):
            if key.startswith(cls._CONST_PREFIX) and isinstance(
                    env[key], _ConstGen) \
                    and env[key].token == token:
                old_gen = env[key]
                env[key] = _ConstGen(
                    items, started, closed, token,
                    old_gen.source_node if not closed
                    and items != () else None,
                    old_gen.source_env if not closed
                    and items != () else None,
                    old_gen.pulled + pulled_delta)
                env.pop(cls._POISON_PREFIX
                        + key[len(cls._CONST_PREFIX):], None)

    def _note_tracked_mutation(self, env: dict[str, Any],
                               source: str | None,
                               old_obj: Any, new_obj: Any) -> None:
        """A tracked mutation of ``source`` updates bound-method
        snapshots and memoryviews over it, so ``a = [1];
        f = a.pop; a.clear(); f()`` still proves the raise."""
        cls = type(self)
        self._mutation_chain[id(old_obj)] = (old_obj, new_obj)
        for key in list(env):
            if not key.startswith(cls._CONST_PREFIX):
                continue
            value = env[key]
            if isinstance(value, _ConstBound) and (
                    (source is not None
                     and value.source == source)
                    or value.obj is old_obj):
                env[key] = _ConstBound(
                    new_obj, value.attr, value.source,
                    value.builtin, proven=True)
            elif isinstance(value, _ConstMemoryView) and (
                    (source is not None
                     and value.source == source)
                    or value.obj is old_obj):
                env[key] = _ConstMemoryView(
                    new_obj, value.source, value.released,
                    value.token)

    @classmethod
    def _const_storable(cls, value: Any) -> bool:
        if value is None or value is Ellipsis or \
                value is NotImplemented or isinstance(
                value, (bool, int, float, complex, str, bytes)):
            if isinstance(value, int) and not isinstance(
                    value, bool) and value.bit_length() > 100000:
                return False
            if isinstance(value, (str, bytes)) \
                    and len(value) > 10000:
                return False
            return True
        if isinstance(value, (tuple, frozenset)):
            return len(value) <= 1000 and all(
                cls._const_storable(item) for item in value)
        if isinstance(value, (list, set)):
            return len(value) <= 1000 and all(
                cls._const_storable(item) for item in value)
        if isinstance(value, dict):
            return len(value) <= 1000 and all(
                cls._const_storable(key)
                and cls._const_storable(item)
                for key, item in value.items())
        if isinstance(value, (range, slice)):
            return True
        if isinstance(value, bytearray):
            return len(value) <= 10000
        if isinstance(value, _ConstBound):
            return value.builtin is not None or \
                cls._const_storable(value.obj) or \
                isinstance(value.obj, (_ConstGen, _ConstClass,
                                       _ConstInstance,
                                       _ConstMappingProxy,
                                       _ConstFunction))
        if isinstance(value, _ConstMemoryView):
            return cls._const_storable(value.obj)
        if isinstance(value, _ConstGen):
            return value.items is None or (
                len(value.items) <= 1000 and all(
                    cls._const_storable(item)
                    for item in value.items))
        if isinstance(value, _ConstClass):
            return True
        if isinstance(value, _ConstFunction):
            return not value.return_known or \
                cls._const_storable(value.return_value)
        if isinstance(value, _ConstProperty):
            return all(item is None or cls._const_storable(item)
                       for item in (value.fget, value.fset,
                                    value.fdel))
        if isinstance(value, _ConstUnknown):
            return True
        if isinstance(value, _ConstInstance):
            return all(cls._const_storable(item)
                       for item in value.attrs.values()) and \
                (value.base_value is None or
                 cls._const_storable(value.base_value))
        if isinstance(value, _ConstIter):
            return value.items is None or (
                len(value.items) <= 1000 and all(
                    cls._const_storable(item)
                    for item in value.items))
        if isinstance(value, _ConstSentinelIter):
            return cls._const_storable(value.sentinel)
        if isinstance(value, _ConstContext):
            return cls._const_storable(value.value)
        if isinstance(value, _ConstExc):
            return value.args is None or \
                cls._const_storable(value.args)
        if isinstance(value, _ConstDictView):
            return cls._const_storable(value.mapping)
        if isinstance(value, _ConstMappingProxy):
            return len(value.mapping) <= 1000 and all(
                cls._const_storable(key)
                and cls._const_storable(item)
                for key, item in value.mapping.items())
        if isinstance(value, _ConstGenericAlias):
            return cls._const_storable(value.args) or \
                isinstance(value.args, type)
        if isinstance(value, _ConstUnion):
            return all(isinstance(part, type) or isinstance(
                part, (_ConstGenericAlias, _ConstTypeAlias,
                       _ConstClass))
                for part in value.parts)
        if isinstance(value, (_ConstDescriptor,
                              _ConstBoundDescriptor)):
            return cls._const_storable(value.wrapped)
        if isinstance(value, _ConstSuper):
            return cls._const_storable(value.obj)
        if isinstance(value, (_ConstTypeAlias, _ConstTypeParam,
                              _ConstCode, _ConstTraceback,
                              _ConstFrame,
                              _ConstMemberDescriptor,
                              _ConstGetSetDescriptor)):
            return True
        if isinstance(value, type):
            return value in _KwargsWalk._builtin_type_values()
        return False

    @classmethod
    def _set_const(cls, env: dict[str, Any], name: str,
                   value: Any) -> None:
        if cls._const_storable(value):
            env[cls._const_key(name)] = value
        else:
            cls._clear_const(env, name)

    @classmethod
    def _set_env(cls, env: dict[str, Any], name: str,
                 alias: bool) -> None:
        env[name] = alias
        cls._clear_const(env, name)
        env.pop(cls._UNBOUND_PREFIX + name, None)

    @classmethod
    def _pop_env(cls, env: dict[str, Any], name: str) -> None:
        env.pop(name, None)
        cls._clear_const(env, name)
        env.pop(cls._UNBOUND_PREFIX + name, None)

    @classmethod
    def _mark_unbound(cls, env: dict[str, Any],
                      name: str) -> None:
        """``name`` is provably unbound here: deleted by
        ``del`` / except-as exit, or a comprehension target
        that never leaks. The env entry shadows any builtin;
        a load raises UnboundLocalError / NameError."""
        env[name] = False
        cls._clear_const(env, name)
        env[cls._UNBOUND_PREFIX + name] = True

    @classmethod
    def _is_unbound(cls, env: dict[str, Any], name: str) -> bool:
        return bool(env.get(cls._UNBOUND_PREFIX + name))

    @staticmethod
    def _const_equal(left: Any, right: Any) -> bool:
        # 1 == True and 1 == 1.0, but identity/type tests and
        # pattern matching can tell them apart.
        return _const_values_equal(left, right)

    @classmethod
    def _builtin_types(cls) -> dict[str, type]:
        """Unshadowed builtin type names -> the type object."""
        import builtins as _builtins_module
        names = {
            "int", "float", "complex", "str", "bytes", "bytearray",
            "bool", "list", "dict", "set", "tuple", "frozenset",
            "range", "slice", "type", "object", "memoryview",
            *cls._EXCEPTION_TYPES,
            "ArithmeticError", "BufferError", "EOFError",
            "ImportError", "LookupError", "MemoryError",
            "NameError", "OSError", "ReferenceError",
            "RuntimeError", "SyntaxError", "SystemError",
            "UnicodeError", "UnicodeDecodeError",
            "UnicodeEncodeError", "IndentationError", "TabError",
            "NotImplementedError", "RecursionError",
            "ModuleNotFoundError", "UnboundLocalError",
            "FileNotFoundError", "PermissionError", "TimeoutError",
            "ConnectionError", "BlockingIOError",
            "BrokenPipeError", "ChildProcessError",
            "ConnectionAbortedError", "ConnectionRefusedError",
            "ConnectionResetError", "FileExistsError",
            "InterruptedError", "IsADirectoryError",
            "NotADirectoryError", "ProcessLookupError",
            "StopAsyncIteration", "FloatingPointError",
            "ExceptionGroup", "BaseExceptionGroup",
            "OverflowError", "IndexError", "KeyError",
        }
        result: dict[str, type] = {}
        for name in names:
            value = getattr(_builtins_module, name, None)
            if isinstance(value, type):
                result[name] = value
        return result

    @classmethod
    def _builtin_type_values(cls) -> set[type]:
        return set(cls._builtin_types().values())

    def _type_ref(self, node: ast.AST,
                  env: dict[str, Any] | None,
                  ) -> tuple[bool, Any]:
        """(known?, type-or-tuple-of-types) for a type expression:
        an unshadowed builtin type name, a const bound to a type,
        or a (nested) tuple of those. A known const that is not a
        type returns (True, the value) so callers can prove the
        TypeError; anything else is unknown."""
        if isinstance(node, ast.Tuple):
            parts = []
            for elt in node.elts:
                known, value = self._type_ref(elt, env)
                if not known:
                    return False, None
                parts.append(value)
            return True, tuple(parts)
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, ast.BitOr):
            # int | str union type argument. A generic alias
            # part (list[int] | str) is known-invalid: isinstance
            # raises TypeError on it.
            known_left, left = self._type_ref(node.left, env)
            known_right, right = self._type_ref(node.right, env)
            if known_left and isinstance(
                    left, (_ConstGenericAlias, _ConstUnion)):
                return True, left
            if known_right and isinstance(
                    right, (_ConstGenericAlias, _ConstUnion)):
                return True, right
            if known_left and known_right:
                parts = []
                for value in (left, right):
                    if isinstance(value, tuple):
                        parts.extend(value)
                    else:
                        parts.append(value)
                return True, tuple(parts)
            return False, None
        if isinstance(node, ast.Name) and env is not None \
                and node.id not in env:
            types = self._builtin_types()
            if node.id in types:
                return True, types[node.id]
            return False, None
        known, value = self._const_value(node, env)
        if known:
            return True, value
        return False, None

    @staticmethod
    def _is_type_arg(value: Any) -> bool:
        if isinstance(value, (type, _ConstClass)):
            return True
        if isinstance(value, _ConstUnion):
            return all(isinstance(part, type)
                       for part in value.parts)
        return isinstance(value, tuple) and all(
            _KwargsWalk._is_type_arg(item) for item in value)

    @staticmethod
    def _is_callable_const(value: Any) -> bool:
        if isinstance(value, _ConstUnknown):
            return value.value_type is type
        if isinstance(value, _ConstInstance):
            return True  # __call__ presence checked separately
        if isinstance(value, _ConstDescriptor):
            # staticmethod objects delegate to the wrapped
            # callable; classmethod objects are not callable.
            return value.kind == "staticmethod" and \
                _KwargsWalk._is_callable_const(value.wrapped)
        if isinstance(value, _ConstBoundDescriptor):
            return True  # wrapped checked at call proof
        if isinstance(value, (_ConstSuper, _ConstTypeAlias,
                              _ConstTypeParam, _ConstCode,
                              _ConstProperty, _ConstTraceback,
                              _ConstFrame, _ConstUnion,
                              _ConstMemberDescriptor,
                              _ConstGetSetDescriptor)):
            return False
        if isinstance(value, _ConstGenericAlias):
            # list[int](...) instantiates the origin.
            return _KwargsWalk._is_callable_const(
                value.origin)
        if isinstance(value, _ConstFunction) and \
                value.kind in ("classmethod", "property"):
            # A classmethod object itself is not callable
            # (access through a class binds it first).
            return False
        return isinstance(value, (type, _ConstBound, _ConstClass,
                                  _ConstFunction)) \
            or callable(value)

    def _type_spec_match(self, spec: Any, obj: Any,
                         issub: bool) -> bool | None:
        """isinstance/issubclass against a type spec that may
        contain an invalid part: True/False if provable
        (an earlier matching tuple element short-circuits
        before an invalid later element is checked), None if
        evaluation may raise TypeError on the invalid part."""
        if isinstance(spec, tuple):
            for part in spec:
                result = self._type_spec_match(part, obj, issub)
                if result is True:
                    return True
                if result is None:
                    return None
            return False
        if isinstance(spec, _ConstUnion):
            if not all(isinstance(part, type)
                       for part in spec.parts):
                return None
            return any(self._type_spec_match(part, obj, issub)
                       for part in spec.parts)
        if isinstance(spec, _ConstClass):
            real = self._real_class(spec)
            if real is None:
                return None
            spec = real
        if not isinstance(spec, type):
            return None
        if isinstance(obj, _ConstClass):
            real_obj = self._real_class(obj)
            if real_obj is None:
                return None
            obj = real_obj
        try:
            if issub:
                return bool(issubclass(obj, spec))
            return bool(isinstance(self._copy_const(obj), spec))
        except Exception:
            return None

    # -- helpers -------------------------------------------------
    @staticmethod
    def _aliasing(env: dict[str, bool], node: ast.AST) -> bool:
        return isinstance(node, ast.Name) and env.get(node.id, False)

    @classmethod
    def _alias_expr(cls, env: dict[str, bool],
                    node: ast.AST) -> bool:
        """Expression provably evaluating to the ``**kwargs`` dict
        itself: an aliasing name, or a walrus chain ending in one
        (``(p := kwargs)``)."""
        while isinstance(node, ast.NamedExpr):
            node = node.value
        return cls._aliasing(env, node)

    @staticmethod
    def _bind_alias_expr(env: dict[str, bool],
                         node: ast.AST) -> None:
        """Bind walrus targets along an alias expression."""
        while isinstance(node, ast.NamedExpr):
            env[node.target.id] = True
            _KwargsWalk._clear_const(env, node.target.id)
            env.pop(_KwargsWalk._UNBOUND_PREFIX
                    + node.target.id, None)
            node = node.value

    def _termination_ref(self, node: ast.AST,
                         env: dict[str, bool]) -> str | None:
        """Exit kind if ``node`` denotes a termination callable:
        ``"raise:SystemExit"`` or ``"hard_exit"``, else None.
        A name bound in ``env`` shadows the builtin/module."""
        if isinstance(node, ast.Name):
            if node.id in env:
                return None
            if node.id in self.hard_names:
                return "hard_exit"
            if node.id in self.termination_names:
                return "raise:SystemExit"
            return None
        if isinstance(node, ast.Attribute) and isinstance(
                node.value, ast.Name) \
                and node.value.id not in env:
            module = node.value.id
            if module in self.sys_modules \
                    and node.attr in self._SYS_TERMINATION:
                return "raise:SystemExit"
            if module in self.os_modules \
                    and node.attr in self._OS_TERMINATION:
                return "hard_exit"
            if module in self.builtin_modules \
                    and node.attr in self._TERMINATION_BUILTINS:
                return "raise:SystemExit"
        if isinstance(node, ast.NamedExpr):
            return self._termination_ref(node.value, env)
        return None

    @staticmethod
    def _is_raise_exit(exit_kind: str) -> bool:
        return exit_kind == "raise" \
            or exit_kind.startswith("raise:")

    @classmethod
    def _raise_kinds(cls, exits: set[str]) -> set[str]:
        return {e for e in exits if cls._is_raise_exit(e)}
    @staticmethod
    def _target_names(target: ast.AST) -> list[str]:
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, (ast.Tuple, ast.List)):
            names: list[str] = []
            for elt in target.elts:
                names.extend(_KwargsWalk._target_names(elt))
            return names
        if isinstance(target, ast.Starred):
            return _KwargsWalk._target_names(target.value)
        return []

    def _copy_container_item(self, value: Any) -> Any:
        """A container element copy that preserves marker
        identity: ``lst = [[].append]; lst[0](1, 2)`` must
        still see the bound callable, not a real bound method
        the fold then drops as unstorable. Markers nested in
        sub-containers preserve likewise."""
        if isinstance(value, (_ConstBound, _ConstClass,
                              _ConstFunction, _ConstProperty,
                              _ConstInstance, _ConstGen,
                              _ConstMemoryView, _ConstIter,
                              _ConstContext, _ConstExc,
                              _ConstDictView,
                              _ConstGenericAlias, _ConstUnion,
                              _ConstDescriptor, _ConstSuper,
                              _ConstBoundDescriptor,
                              _ConstTypeAlias, _ConstTypeParam,
                              _ConstCode,
                              _ConstMemberDescriptor,
                              _ConstGetSetDescriptor)):
            return value
        return self._copy_const(value)

    def _copy_const(self, value: Any) -> Any:
        """A copy safe to hand to a folded/probed operation, so
        probing a mutable const cannot mutate the env value."""
        if isinstance(value, list):
            return [self._copy_container_item(item)
                    for item in value]
        if isinstance(value, dict):
            return {self._copy_const(key):
                    self._copy_container_item(item)
                    for key, item in value.items()}
        if isinstance(value, (set, frozenset)):
            return type(value)(
                self._copy_container_item(item)
                for item in value)
        if isinstance(value, tuple):
            return tuple(self._copy_container_item(item)
                         for item in value)
        if isinstance(value, bytearray):
            return bytearray(value)
        if isinstance(value, _ConstIter):
            return iter([self._copy_const(item)
                         for item in value.items or ()])
        if isinstance(value, _ConstSentinelIter):
            return iter(())  # twin must terminate; pull proof owns it
        if isinstance(value, _ConstExc):
            types = self._builtin_types()
            exc_type = types.get(value.name)
            if exc_type is None:
                return value
            if value.args is not None:
                try:
                    return exc_type(*(
                        self._copy_const(arg)
                        for arg in value.args))
                except Exception:
                    return exc_type()
            return exc_type()
        if isinstance(value, _ConstDictView):
            copied = self._copy_const(value.mapping)
            return getattr(copied, value.kind)()
        if isinstance(value, _ConstMappingProxy):
            from types import MappingProxyType
            return MappingProxyType(
                self._copy_const(value.mapping))
        if isinstance(value, _ConstGenericAlias):
            return value.origin[self._copy_const(value.args)]
        if isinstance(value, _ConstUnion):
            result: Any = None
            for part in value.parts:
                copied = self._copy_const(part)
                result = copied if result is None \
                    else result | copied
            return result
        if isinstance(value, _ConstContext):
            import contextlib as _contextlib
            if value.kind == "suppress":
                types = self._builtin_types()
                names = value.exceptions
                if isinstance(names, tuple):
                    names = names[1]
                if not isinstance(names, frozenset):
                    return _contextlib.suppress()
                return _contextlib.suppress(*(
                    types[name] for name in names
                    if name in types))
            return _contextlib.nullcontext(
                self._copy_const(value.value))
        if isinstance(value, _ConstBound):
            if value.builtin is not None:
                import builtins as _builtins_module
                return getattr(_builtins_module, value.builtin)
            receiver = self._copy_const(value.obj)
            return getattr(receiver, value.attr)
        if isinstance(value, _ConstMemoryView):
            view = memoryview(self._copy_const(value.obj))
            if value.released:
                view.release()
            return view
        if isinstance(value, _ConstUnknown):
            if isinstance(value.value_type, type):
                try:
                    return value.value_type()
                except Exception:
                    return object()
            return object()
        if isinstance(value, _ConstFunction):
            def _dummy(*_a: Any, **_k: Any) -> None:
                return None
            if value.kind == "classmethod":
                return classmethod(_dummy)
            if value.kind == "staticmethod":
                return staticmethod(_dummy)
            return _dummy
        if isinstance(value, _ConstTraceback):
            try:
                raise ValueError
            except ValueError as exc:
                return exc.__traceback__
        if isinstance(value, _ConstFrame):
            return sys._getframe(0)
        if isinstance(value, _ConstProperty):
            return property(lambda _self: None)
        if isinstance(value, _ConstUnknown):
            return True
        if isinstance(value, _ConstInstance):
            real = self._real_class(value.cls) \
                if isinstance(value.cls, _ConstClass) else None
            if real is None:
                return object()
            try:
                if value.base_value is not None and \
                        issubclass(real, (int, float, complex,
                                          str, bytes, bytearray,
                                          list, dict, set,
                                          frozenset, tuple)):
                    instance = real(
                        self._copy_const(value.base_value))
                else:
                    instance = object.__new__(real)
            except Exception:
                return object()
            for key, item in value.attrs.items():
                try:
                    object.__setattr__(
                        instance, key,
                        self._copy_container_item(item))
                except Exception:
                    pass
            return instance
        if isinstance(value, _ConstGen):
            def _gen(items=value.items):
                yield from (items or ())
            gen = _gen()
            if value.closed:
                gen.close()
            elif value.started:
                try:
                    next(gen)
                except StopIteration:
                    pass
            return gen
        if isinstance(value, _ConstClass):
            real = self._real_class(value)
            return real if real is not None else value
        if isinstance(value, _ConstDescriptor):
            wrapped = self._copy_const(value.wrapped)
            if not callable(wrapped):
                wrapped = (lambda *_a, **_k: None) \
                    if isinstance(value.wrapped, _ConstFunction) \
                    else wrapped
            try:
                return (staticmethod if value.kind == "staticmethod"
                        else classmethod)(wrapped)
            except Exception:
                return object()
        if isinstance(value, _ConstBoundDescriptor):
            wrapped = self._copy_const(value.wrapped)
            receiver = self._copy_const(value.receiver)
            def _bound(*_a: Any, **_k: Any) -> Any:
                return wrapped(receiver, *_a, **_k)
            return _bound
        if isinstance(value, _ConstSuper):
            real = self._real_class(value.cls) \
                if isinstance(value.cls, _ConstClass) \
                else value.cls
            if value.obj is None:
                try:
                    return super(real)
                except Exception:
                    return object()
            obj = self._copy_const(value.obj)
            try:
                return super(real, obj)
            except Exception:
                return object()
        if isinstance(value, _ConstCode):
            def _code_dummy(*_a: Any, **_k: Any) -> None:
                return None
            return _code_dummy.__code__
        if isinstance(value, (_ConstTypeAlias, _ConstTypeParam)):
            return object()
        if isinstance(value, _ConstMemberDescriptor):
            real = self._real_class(value.cls) \
                if isinstance(value.cls, _ConstClass) else None
            if real is not None:
                try:
                    return getattr(real, value.attr)
                except Exception:
                    pass
            class _SlotTwin:
                __slots__ = ("x",)
            return _SlotTwin.x
        if isinstance(value, _ConstGetSetDescriptor):
            return getattr(value.owner, value.attr)
        return value

    def _real_class(self, marker: _ConstClass) -> type | None:
        """A real twin of a provable defined class, or None
        when a base/metaclass is unproven or creation itself
        raises (that raise is the class statement's, owned
        by ``_class_creation_raise``). Hook methods become
        accepting dummies in the twin: their real facts are
        checked against method_info before any twin probe,
        so the twin only proves structural behaviour."""
        if marker.real is not None:
            return marker.real
        bases: list[Any] = []
        for base in marker.bases:
            if isinstance(base, _ConstClass):
                real_base = self._real_class(base)
                if real_base is None:
                    return None
                bases.append(real_base)
            elif isinstance(base, type):
                bases.append(base)
            elif isinstance(base, _ConstGenericAlias):
                bases.append(self._copy_const(base))
            else:
                return None
        metaclass = marker.metaclass
        keywords: dict[str, Any] = {}
        if metaclass is not None:
            if isinstance(metaclass, _ConstClass):
                real_meta = self._real_class(metaclass)
                if real_meta is None:
                    return None
                keywords["metaclass"] = real_meta
            elif isinstance(metaclass, type):
                keywords["metaclass"] = metaclass
            else:
                return None
        namespace: dict[str, Any] = {}
        for key, item in marker.namespace.items():
            if isinstance(item, _ConstFunction):
                if item.kind == "classmethod" or \
                        key == "__init_subclass__":
                    namespace[key] = classmethod(
                        lambda cls, *a, **k: None)
                elif item.kind == "staticmethod":
                    namespace[key] = staticmethod(
                        lambda *a, **k: None)
                else:
                    namespace[key] = \
                        lambda self, *a, **k: None
            elif isinstance(item, _ConstProperty):
                namespace[key] = property(lambda self: None)
            elif isinstance(item, _ConstClass):
                namespace[key] = self._real_class(item) or object()
            elif isinstance(item, _ConstUnknown):
                namespace[key] = object()
            elif isinstance(item, (_ConstInstance,
                                   _ConstBound)):
                namespace[key] = self._copy_const(item)
            else:
                namespace[key] = self._copy_const(item)
        for method in marker.methods:
            namespace.setdefault(
                method, lambda self, *a, **k: None)
        try:
            import types as _types
            real = _types.new_class(
                marker.name, tuple(bases), keywords,
                lambda ns: ns.update(namespace))
        except Exception:
            return None
        marker.real = real
        return real

    def _safe_builtin_call(self, name: str, args: list[Any],
                           kwargs: dict[str, Any]) -> Any:
        """Call a whitelisted builtin on copied const args with
        size guards. Raises whatever the builtin raises."""
        import builtins as _builtins_module
        fn = getattr(_builtins_module, name)
        if name in {"list", "tuple", "set", "frozenset", "dict",
                    "sorted", "sum", "min", "max", "all", "any",
                    "bytes", "bytearray"} and args and \
                self._defined_iter_unknown(args[0]):
            # Consuming a defined __iter__/__getitem__ twin
            # may never terminate (dummy returns None
            # forever); the raise proof owns the kind.
            raise ValueError(
                "const fold refused: defined iteration")
        copied_args = [self._copy_const(arg) for arg in args]
        copied_kwargs = {key: self._copy_const(value)
                         for key, value in kwargs.items()}
        # Refuse folds that could allocate hugely: int("9"*n)
        # conversion, bytes(n), "x".join is a method, etc.
        for arg in copied_args:
            if isinstance(arg, (str, bytes, bytearray)) \
                    and len(arg) > 10000:
                raise ValueError("const fold refused: oversize")
            if name in {"bytes", "bytearray"} and isinstance(
                    arg, int) and arg > sys.maxsize:
                # bytes(2**63) is a provable OverflowError,
                # not an unproven oversize fold.
                raise OverflowError(
                    "result is too long")
            if name in {"bytes", "bytearray"} and isinstance(
                    arg, int) and arg > 10000:
                raise ValueError("const fold refused: oversize")
        return fn(*copied_args, **copied_kwargs)

    def _const_call_args(self, node: ast.Call,
                         env: dict[str, Any] | None,
                         ) -> tuple[bool, list[Any], dict[str, Any]]:
        args: list[Any] = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                known, value = self._const_value(arg.value, env)
                if not known or not isinstance(
                        value, (list, tuple, str, bytes, dict, set,
                                frozenset, range)):
                    return False, [], {}
                args.extend(value)
            else:
                known, value = self._const_value(arg, env)
                if not known:
                    return False, [], {}
                args.append(value)
        kwargs: dict[str, Any] = {}
        for keyword in node.keywords:
            known, value = self._const_value(keyword.value, env)
            if not known:
                return False, [], {}
            if keyword.arg is None:
                if not isinstance(value, dict) or not all(
                        isinstance(key, str) for key in value):
                    return False, [], {}
                if set(value) & set(kwargs):
                    # Duplicate keyword: deterministic TypeError,
                    # owned by _deterministic_call_raise.
                    return False, [], {}
                kwargs.update(value)
            else:
                if keyword.arg in kwargs:
                    return False, [], {}
                kwargs[keyword.arg] = value
        return True, args, kwargs

    def _identity_truth(self, left_node: ast.AST,
                        right_node: ast.AST,
                        env: dict[str, Any] | None,
                        ) -> bool | None:
        """``left is right`` provable from the operand nodes:
        same name, distinct fresh containers, type() of a const
        vs a type name, singleton/type/distinct-value folds."""
        while isinstance(left_node, ast.NamedExpr):
            left_node = left_node.value
        while isinstance(right_node, ast.NamedExpr):
            right_node = right_node.value
        if isinstance(left_node, ast.Name) and isinstance(
                right_node, ast.Name) \
                and left_node.id == right_node.id:
            return True
        fresh = (ast.List, ast.Dict, ast.Set, ast.ListComp,
                 ast.SetComp, ast.DictComp)
        if isinstance(left_node, fresh) and isinstance(
                right_node, fresh):
            return False  # each display builds a new object
        # type(const) is <builtin type> / type(const) is type(x)
        def type_call(node: ast.AST) -> tuple[bool, Any]:
            if isinstance(node, ast.Call) and isinstance(
                    node.func, ast.Name) \
                    and node.func.id == "type" \
                    and env is not None \
                    and "type" not in env \
                    and len(node.args) == 1 and not node.keywords:
                known, value = self._const_value(node.args[0], env)
                if known and isinstance(value, _ConstExc):
                    return True, self._builtin_types().get(
                        value.name)
                if known and isinstance(
                        value, _ConstGenericAlias):
                    import types as _types
                    return True, _types.GenericAlias
                if known and isinstance(value, _ConstUnion):
                    import types as _types
                    return True, _types.UnionType
                if known and not isinstance(
                        value, (_ConstIter, _ConstContext)):
                    return True, type(value)
                if known:
                    return True, None  # iterator/context type
            return False, None
        left_type = type_call(left_node)
        right_type = type_call(right_node)
        for (known_t, type_value), other in (
                (left_type, right_node), (right_type, left_node)):
            if known_t:
                known_ref, ref = self._type_ref(other, env)
                if known_ref and isinstance(ref, type):
                    return type_value is ref
                other_type = type_call(other)
                if other_type[0]:
                    if type_value is None or other_type[1] is None:
                        return None
                    return type_value is other_type[1]
        known_left, left = self._const_value(left_node, env)
        known_right, right = self._const_value(right_node, env)
        if known_left and known_right:
            return self._apply_compare(ast.Is(), left, right)
        if known_left and isinstance(right_node, fresh) \
                and isinstance(left, (list, dict, set, bytearray)):
            return False
        if known_right and isinstance(left_node, fresh) \
                and isinstance(right, (list, dict, set, bytearray)):
            return False
        return None

    def _suppress_ref(self, node: ast.AST,
                      env: dict[str, Any]) -> str | None:
        """``"suppress"`` / ``"nullcontext"`` if ``node`` denotes
        the contextlib callable (imported, aliased, or via the
        module), else None. A name bound in env shadows it."""
        if isinstance(node, ast.Name) and node.id not in env:
            if node.id in self.suppress_names:
                return "suppress"
            if node.id in self.nullcontext_names:
                return "nullcontext"
            return None
        if isinstance(node, ast.Attribute) and isinstance(
                node.value, ast.Name) \
                and node.value.id not in env \
                and node.value.id in self.contextlib_modules \
                and node.attr in {"suppress", "nullcontext"}:
            return node.attr
        if isinstance(node, ast.NamedExpr):
            return self._suppress_ref(node.value, env)
        return None

    def _exception_names(self, node: ast.AST,
                         env: dict[str, Any] | None,
                         ) -> frozenset | None:
        """Exception names in a suppress()/handler type argument,
        or None if any part is not a provable exception class."""
        if isinstance(node, ast.Tuple):
            names: set[str] = set()
            for elt in node.elts:
                sub = self._exception_names(elt, env)
                if sub is None:
                    return None
                names |= sub
            return frozenset(names)
        known, value = self._type_ref(node, env)
        if known and isinstance(value, type) and issubclass(
                value, BaseException):
            return frozenset({value.__name__})
        return None

    def _suppress_spec(self, node: ast.AST,
                       env: dict[str, Any] | None,
                       ) -> tuple[str, frozenset]:
        """One suppress() argument as an isinstance spec:
        ("valid", exception names it can match),
        ("invalid", names checked before the invalid part), or
        ("unknown", names checked before the unknown part).
        A known non-exception class (suppress(int)) is valid
        and simply never matches; a known non-class
        (suppress(1), suppress(list[int])) makes the __exit__
        isinstance check raise TypeError unless an earlier
        spec already matched."""
        if isinstance(node, ast.Tuple):
            names: set[str] = set()
            for elt in node.elts:
                status, sub = self._suppress_spec(elt, env)
                names |= sub
                if status != "valid":
                    return status, frozenset(names)
            return "valid", frozenset(names)
        known, value = self._type_ref(node, env)
        if not known:
            return "unknown", frozenset()
        if isinstance(value, type):
            if issubclass(value, BaseException):
                return "valid", frozenset({value.__name__})
            return "valid", frozenset()
        if isinstance(value, _ConstUnion):
            if all(isinstance(part, type)
                   for part in value.parts):
                return "valid", frozenset(
                    part.__name__ for part in value.parts
                    if issubclass(part, BaseException))
            return "invalid", frozenset()
        if isinstance(value, tuple):
            names = set()
            for part in value:
                if isinstance(part, type):
                    if issubclass(part, BaseException):
                        names.add(part.__name__)
                elif isinstance(part, tuple):
                    # Nested tuple spec: recurse on values.
                    stack = list(part)
                    while stack:
                        item = stack.pop(0)
                        if isinstance(item, tuple):
                            stack[:0] = list(item)
                        elif isinstance(item, type):
                            if issubclass(item, BaseException):
                                names.add(item.__name__)
                        else:
                            return "invalid", frozenset(names)
                else:
                    return "invalid", frozenset(names)
            return "valid", frozenset(names)
        return "invalid", frozenset()

    def _suppress_exceptions(self, args: list[ast.expr],
                             env: dict[str, Any] | None) -> Any:
        """suppress() arguments -> frozenset of matchable
        exception names, None (unknown), "invalid" (the
        __exit__ check provably raises TypeError on any
        exception), or ("partial", names) (matches those
        names, raises TypeError on anything else)."""
        names: set[str] = set()
        for arg in args:
            status, sub = self._suppress_spec(arg, env)
            names |= sub
            if status == "invalid":
                if names:
                    return ("partial", frozenset(names))
                return "invalid"
            if status == "unknown":
                return None
        return frozenset(names)

    def _iter_items(self, node: ast.AST,
                    env: dict[str, Any] | None,
                    ) -> tuple | None:
        """Items ``node`` would yield, if provable: a const
        iterable, a lazy-builtin call over provable iterables
        (``reversed``/``enumerate``/``zip``/``map``/``filter``/
        ``iter``), or a dict view. None = unproven (which never
        proves emptiness by itself)."""
        if env is not None and isinstance(node, (
                ast.GeneratorExp, ast.ListComp, ast.SetComp,
                ast.DictComp)):
            return self._comp_items(node, env)
        is_lazy_call = isinstance(node, ast.Call) and isinstance(
            node.func, ast.Name) and env is not None \
            and node.func.id not in env \
            and node.func.id in self._LAZY_BUILTINS
        known, value = (False, None) if is_lazy_call else \
            self._const_value(node, env)
        if known:
            if isinstance(value, _ConstIter):
                return value.items
            if isinstance(value, _ConstGen):
                return () if value.closed else value.items
            if isinstance(value, _ConstMemoryView):
                return tuple(memoryview(
                    self._copy_const(value.obj)))
            if isinstance(value, (list, tuple, set, frozenset,
                                  dict, str, bytes, bytearray,
                                  range)):
                return tuple(self._copy_const(value))
            if isinstance(value, _ConstDictView):
                return self._value_items(value)
            if isinstance(value, _ConstInstance):
                return self._defined_iter_items(value)
            return None
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Attribute) \
                and node.func.attr in {"keys", "values", "items"} \
                and not node.args and not node.keywords:
            known_obj, obj = self._const_value(
                node.func.value, env)
            if known_obj and isinstance(obj, dict):
                view = getattr(self._copy_const(obj),
                               node.func.attr)()
                return tuple(view)
            return None
        if not (isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and env is not None
                and node.func.id not in env
                and node.func.id in self._LAZY_BUILTINS
                and not node.keywords):
            return None
        name = node.func.id
        if name == "iter":
            if len(node.args) == 1:
                return self._iter_items(node.args[0], env)
            return None
        if name == "reversed" and len(node.args) == 1:
            known_arg, arg = self._const_value(node.args[0], env)
            if known_arg and isinstance(
                    arg, (_ConstInstance, _ConstClass)):
                kind, known_ret, result, state = \
                    self._operand_protocol(arg, "__reversed__", 0)
                if kind is not None:
                    return None
                if known_ret and state in ("method",
                                           "namespace"):
                    return self._value_items(result)
                if state in ("method", "namespace",
                             "unknown"):
                    return None
                status, seq_kind, length = \
                    self._reversed_sequence(arg)
                if status == "sequence" and seq_kind is None \
                        and length is not None \
                        and length <= 1000:
                    seq_items = []
                    for index in range(length - 1, -1, -1):
                        gkind, gknown, gresult, _gs = \
                            self._operand_protocol(
                                arg, "__getitem__", 1, [index])
                        if gkind == "IndexError":
                            break
                        if gkind is not None or not gknown:
                            return None
                        seq_items.append(gresult)
                    return tuple(seq_items)
                if status == "sequence":
                    return None
            items = self._iter_items(node.args[0], env)
            if items is not None and known_arg and isinstance(
                    arg, (list, tuple, str, bytes, bytearray,
                          range, dict)):
                return tuple(reversed(items))
            arg_node = node.args[0]
            if items is not None and isinstance(
                    arg_node, ast.Call) and isinstance(
                    arg_node.func, ast.Attribute) \
                    and arg_node.func.attr in {
                        "keys", "values", "items"}:
                return tuple(reversed(items))
            return None
        if name == "enumerate" and 1 <= len(node.args) <= 2:
            items = self._iter_items(node.args[0], env)
            start = 0
            if len(node.args) == 2:
                known_start, start = self._const_value(
                    node.args[1], env)
                if not known_start or not isinstance(start, int):
                    return None
            if items is None:
                return None
            return tuple((start + index, item)
                         for index, item in enumerate(items))
        if name == "zip":
            if not node.args:
                return ()
            columns = [self._iter_items(arg, env)
                       for arg in node.args]
            if any(column is None for column in columns):
                return None
            return tuple(zip(*columns))  # type: ignore[arg-type]
        if name in {"map", "filter"} and len(node.args) >= 2:
            columns = [self._iter_items(arg, env)
                       for arg in node.args[1:]]
            if any(column is None for column in columns):
                return None
            rows = list(zip(*columns))  # type: ignore[arg-type]
            func_node = node.args[0]
            if name == "filter" and isinstance(
                    func_node, ast.Constant) \
                    and func_node.value is None:
                if len(columns) != 1:
                    return None
                return tuple(item for item in columns[0] if item)
            func_name = None
            if isinstance(func_node, ast.Name) \
                    and func_node.id not in env \
                    and func_node.id in self._SAFE_BUILTINS:
                func_name = func_node.id
            else:
                known_func, func_value = self._const_value(
                    func_node, env)
                if known_func and isinstance(func_value, type) \
                        and func_value.__name__ \
                        in self._SAFE_BUILTINS:
                    func_name = func_value.__name__
            if func_name is None:
                return None
            try:
                if name == "map":
                    return tuple(
                        self._safe_builtin_call(
                            func_name, list(row), {})
                        for row in rows)
                if len(columns) != 1:
                    return None
                return tuple(
                    item for item in columns[0]
                    if self._safe_builtin_call(
                        func_name, [item], {}))
            except Exception:
                return None
        return None

    def _comp_items(self, node: ast.AST,
                    env: dict[str, Any],
                    pairs: bool = False) -> tuple | None:
        """Items a comprehension/generator would yield, if every
        stage is provable: const iterables, const conditions,
        const element. A walrus anywhere makes it unproven
        (its containing-scope binding is not modelled here)."""
        generators = node.generators  # type: ignore[attr-defined]
        for gen in generators:
            if self._walrus_names(gen.target) or any(
                    self._walrus_names(cond) for cond in gen.ifs):
                return None
        element = node.key if isinstance(  # type: ignore[attr-defined]
            node, ast.DictComp) else node.elt  # type: ignore[attr-defined]
        if self._walrus_names(element):
            return None
        if pairs and isinstance(node, ast.DictComp) and \
                self._walrus_names(node.value):
            return None
        results: list[Any] = []
        # An element call creates a fresh instance on every
        # iteration: ``{C() for _ in [1, 2]}`` inserts two
        # distinct objects, so the identity shortcut must
        # not suppress their hash-collision eq. Freshen
        # tokens minted by element call nodes; a name-bound
        # element (``{c for _ in [1, 2]}``) keeps its token
        # and its identity shortcut.
        call_ids = {id(child) for child in ast.walk(element)
                    if isinstance(child, ast.Call)}

        def freshen(value: Any) -> Any:
            if isinstance(value, _ConstInstance) and \
                    value.token in call_ids:
                return _ConstInstance(
                    value.cls, dict(value.attrs),
                    token=self._next_token(),
                    complete=value.complete,
                    base_value=value.base_value)
            if isinstance(value, tuple):
                return tuple(freshen(item) for item in value)
            if isinstance(value, list):
                return [freshen(item) for item in value]
            if isinstance(value, (set, frozenset)):
                return type(value)(
                    freshen(item) for item in value)
            if isinstance(value, dict):
                return {freshen(key): freshen(item)
                        for key, item in value.items()}
            return value

        def stage(index: int, inner: dict[str, Any]) -> bool:
            if len(results) > 1000:
                return False
            if index == len(generators):
                known, value = self._const_value(element, inner)
                if not known:
                    return False
                if pairs and isinstance(node, ast.DictComp):
                    known_v, value_v = self._const_value(
                        node.value, inner)
                    if not known_v:
                        return False
                    results.append((freshen(value),
                                    freshen(value_v)))
                    return True
                results.append(freshen(value))
                return True
            gen = generators[index]
            items = self._iter_items(gen.iter, inner)
            if items is None:
                return False
            for item in items:
                if self._unpack_raise(gen.target, item):
                    return False
                branch = dict(inner)
                if index == 0 and self._class_frames:
                    self._hide_class_scopes(
                        branch,
                        set(self._target_names(gen.target)))
                self._bind_const(branch, gen.target, item)
                skip = False
                for cond in gen.ifs:
                    truth = self._const_truth(cond, branch)
                    if truth is None:
                        return False
                    if truth is False:
                        skip = True
                        break
                if skip:
                    continue
                if not stage(index + 1, branch):
                    return False
            return True

        if not stage(0, dict(env)):
            return None
        return tuple(results)

    def _lazy_structural_empty(self, node: ast.AST,
                               env: dict[str, Any]) -> bool:
        """Empty by construction even when items are unproven:
        ``map(f, [])``, ``filter(f, [])``, ``zip([], x)``,
        ``enumerate([])``, ``iter([])`` — the function/elements
        never evaluate, so emptiness needs no item proof."""
        if not (isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id not in env
                and node.func.id in self._LAZY_BUILTINS
                and not node.keywords):
            return False
        name = node.func.id
        if name == "zip":
            return not node.args or any(
                self._is_empty_iter(arg, env) for arg in node.args)
        if name in {"map", "filter"}:
            return len(node.args) >= 2 and any(
                self._is_empty_iter(arg, env)
                for arg in node.args[1:])
        if name in {"iter", "enumerate", "reversed"}:
            return bool(node.args) and self._is_empty_iter(
                node.args[0], env)
        return False

    @staticmethod
    def _definite_raise_kind(exits: set[str]) -> str | None:
        """Kind when every exit raises (or none exits:
        nonterminating), else None. Mixed kinds are
        ``generic``: a raise is proven, its kind is not."""
        if not exits:
            return "nonterminating"
        kinds = {exit_.split(":", 1)[1] for exit_ in exits
                 if exit_.startswith("raise:")}
        if len(kinds) == len(exits):
            return next(iter(kinds)) if len(kinds) == 1 \
                else "generic"
        return None

    def _probe_walk(self, node: Any, env: dict[str, Any],
                    block: bool = False) -> set[str] | None:
        """Walk ``node`` (or a statement block) on an isolated
        probe with a copied env; exits, or None past the
        probe-depth budget. Consumption/opacity inside the
        probe never leaks into the real walk."""
        if self._probe_depth >= 6:
            return None
        probe = self._probe()
        probe._probe_depth = self._probe_depth + 1
        probe._steps = self._steps
        probe.scope = self.scope
        probe.local_names = set(self.local_names)
        probe.global_names = set(self.global_names)
        probe.seen_bound = {
            name for name in env
            if not name.startswith(self._CONST_PREFIX)}
        probe._class_frames = list(self._class_frames)
        probe._class_invisible = set(self._class_invisible)
        probe_env = dict(env)
        if block:
            exits = probe.walk_block(list(node), probe_env)
        else:
            exits = probe.walk(node, probe_env)
        self._steps = probe._steps
        return exits

    def _probe_block_env(
            self, stmts: list[ast.stmt], env: dict[str, Any],
            ) -> tuple[set[str], dict[str, Any]] | None:
        """Isolated probe walk of a block; (exits, env after)
        for sequential loop simulation, or None past the
        probe-depth budget."""
        if self._probe_depth >= 4:
            return None
        probe = self._probe()
        probe._probe_depth = self._probe_depth + 1
        probe._steps = self._steps
        probe.scope = self.scope
        probe.local_names = set(self.local_names)
        probe.global_names = set(self.global_names)
        probe.seen_bound = {
            name for name in env
            if not name.startswith(self._CONST_PREFIX)}
        probe._class_frames = list(self._class_frames)
        probe._class_invisible = set(self._class_invisible)
        probe_env = dict(env)
        exits = probe.walk_block(list(stmts), probe_env)
        self._steps = probe._steps
        return exits, probe_env

    def _expr_definite_raise(
            self, node: ast.AST, env: dict[str, Any],
            ) -> str | None:
        """Kind if evaluating ``node`` in ``env`` provably
        raises on every path (nested IfExp/BoolOp/call
        included, via an isolated probe walk), else None.
        This is the per-element proof: with the loop target
        bound to a later item, ``1/0 if v == 2 else v``
        raises definite, where the own-operation check
        alone sees only a conditional."""
        exits = self._probe_walk(node, env)
        if exits is None:
            return None
        return self._definite_raise_kind(exits)

    def _function_body_probe(
            self, marker: _ConstFunction,
            args: list[Any] | None,
            kwargs: dict[str, Any] | None = None,
            ) -> tuple[str | None, bool, Any]:
        """(raise kind, result known?, result) probing a
        defined function/lambda body with actual argument
        values bound to its parameters. Only bodies whose
        loaded names cannot be supplied by a closure or
        class scope carry a body (see _function_marker);
        a swapped __code__ or a stateful body is unproven
        here (stateful is dynamic, never clean)."""
        if marker.stateful:
            self.opaque = True
            return None, False, None
        if marker.body is None or args is None or \
                "__code__" in marker.attrs or marker.is_async:
            return None, False, None
        effective = self._effective_function(marker)
        if effective is not None:
            positional = effective["positional"]
            kwonly_names = effective["kwonly_names"]
            default_values = effective["defaults"]
            kwdefault_values = effective["kwdefaults"]
        else:
            positional = marker.param_names[
                :len(marker.param_names) - len(marker.kwonly)]
            kwonly_names = marker.param_names[len(positional):]
            default_values = list(marker.defaults)
            kwdefault_values = dict(marker.kwdefaults)
        env: dict[str, Any] = {}
        for name in (*positional, *kwonly_names):
            env[name] = False
        for name, value in zip(positional, args):
            env[name] = False
            self._set_const(env, name, value)
        # Omitted positional/kwonly arguments bind their
        # default value (f(v=2) called as f() runs with
        # v == 2); an unproven default stays unbound.
        if default_values:
            first_default = len(positional) - len(default_values)
            for index in range(max(first_default, len(args)),
                               len(positional)):
                known_d, value_d = default_values[
                    index - first_default]
                if known_d and positional[index] not in (
                        kwargs or {}):
                    self._set_const(
                        env, positional[index], value_d)
        for name in kwonly_names:
            if name not in (kwargs or {}) and \
                    name in kwdefault_values:
                known_d, value_d = kwdefault_values[name]
                if known_d:
                    self._set_const(env, name, value_d)
        for name, value in (kwargs or {}).items():
            env[name] = False
            self._set_const(env, name, value)
        if self._probe_depth >= 6:
            return None, False, None
        probe = self._probe()
        probe._probe_depth = self._probe_depth + 1
        probe._steps = self._steps
        probe.scope = "function"
        probe.super_ok = marker.body_super_ok
        if isinstance(marker.body, tuple):
            probe.local_names = {
                child.id for stmt in marker.body
                for child in ast.walk(stmt)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Store)}
            probe.local_names.update(marker.param_names)
            probe.global_names = {
                name for stmt in marker.body
                for name in _declared_names(stmt, ast.Global)}
            probe.seen_bound = set(env)
            exits = probe.walk_block(list(marker.body), env)
        else:
            probe.seen_bound = set(env)
            exits = probe.walk(marker.body, env)
        self._steps = probe._steps
        kind = self._definite_raise_kind(exits)
        if kind is not None:
            return kind, False, None
        if not isinstance(marker.body, tuple):
            known, value = self._const_value(marker.body, env)
            return None, known, value
        returns = [child for stmt in marker.body
                   for child in ast.walk(stmt)
                   if isinstance(child, ast.Return)]
        if len(returns) == 1 and returns[0].value is not None \
                and exits == {"return"}:
            known, value = self._const_value(
                returns[0].value, env)
            return None, known, value
        if not returns and exits == {"fall"}:
            return None, True, None
        return None, False, None

    def _defined_body_raise(
            self, marker: Any, args: list[Any],
            kwargs: dict[str, Any] | None = None,
            ) -> str | None:
        """Raise kind from probing a defined function's body
        with the actual receiver/argument values (defaults
        bound for omitted arguments), else None. The
        value-dependent protocol proof: ``__init__(s, v)``
        raising only for v == 2, a property getter raising
        only when ``s.v == 2``."""
        if not isinstance(marker, _ConstFunction):
            return None
        kind, _known, _value = self._function_body_probe(
            marker, list(args), kwargs)
        return kind

    def _callable_raise(
            self, func_node: ast.AST, env: dict[str, Any],
            args: list[Any] | None,
            ) -> tuple[str | None, bool, Any]:
        """(raise kind, result known?, result) for invoking a
        provable callable with ``args`` (None = values
        unproven, count still known from the list length
        the caller passes as placeholders): a lambda/defined
        function, a defined instance ``__call__``, a bound
        callable, a defined/builtin class, or a safe builtin.
        This is the key=/map/filter/iter-sentinel invocation
        proof: the callable actually runs on each row."""
        arg_count = len(args) if args is not None else 0
        known_func, func_value = self._const_value(
            func_node, env)
        if isinstance(func_node, ast.Name) \
                and func_node.id not in env \
                and func_node.id in self._SAFE_BUILTINS:
            if args is None:
                return None, False, None
            try:
                result = self._safe_builtin_call(
                    func_node.id, list(args), {})
            except ValueError as exc:
                if "const fold refused" in str(exc):
                    return None, False, None
                return "ValueError", False, None
            except Exception as exc:
                return type(exc).__name__, False, None
            return None, True, result
        if not known_func:
            return None, False, None
        if isinstance(func_value, _ConstFunction):
            kind = self._function_call_raise(
                func_value, arg_count, set())
            if kind is not None:
                return kind, False, None
            kind, known, result = self._function_body_probe(
                func_value, args)
            if kind is not None:
                return kind, False, None
            if known:
                return None, True, result
            known, result = self._function_call_result(
                func_value, list(args or []))
            if not known and func_value.return_node is not None:
                # The return expression may name enclosing-scope
                # consts the marker could not capture (a lambda
                # returning a defined-class instance); resolve
                # it in the caller's env when it references no
                # parameter of the callable itself.
                names = {
                    child.id for child in ast.walk(
                        func_value.return_node)
                    if isinstance(child, ast.Name)}
                if not names & set(func_value.param_names):
                    known, result = self._const_value(
                        func_value.return_node, env)
            return None, known, result
        if isinstance(func_value, _ConstInstance):
            kind, result, unknown = self._instance_call(
                func_value, args, {},
                arg_count=arg_count, kwarg_names=set())
            return kind, not unknown, result
        if isinstance(func_value, _ConstClass):
            kind, result, unknown = self._class_instantiation(
                func_value, args, {},
                arg_count=arg_count, kwarg_names=set())
            return kind, not unknown, result
        if isinstance(func_value, _ConstBoundDescriptor):
            wrapped = func_value.wrapped
            if isinstance(wrapped, _ConstFunction):
                full = [func_value.receiver, *(args or [])]
                kind = self._function_call_raise(
                    wrapped, len(full), set())
                if kind is not None:
                    return kind, False, None
                return self._function_body_probe(wrapped, full)
            return None, False, None
        if isinstance(func_value, _ConstDescriptor):
            wrapped = func_value.wrapped
            if isinstance(wrapped, _ConstFunction):
                if func_value.kind == "classmethod":
                    return None, False, None
                kind = self._function_call_raise(
                    wrapped, arg_count, set())
                if kind is not None:
                    return kind, False, None
                return self._function_body_probe(wrapped, args)
            if isinstance(wrapped, _ConstInstance):
                kind, result, unknown = self._instance_call(
                    wrapped, args, {},
                    arg_count=arg_count, kwarg_names=set())
                return kind, not unknown, result
            if not self._is_callable_const(wrapped):
                return "TypeError", False, None
            return None, False, None
        if isinstance(func_value, _ConstBound) and isinstance(
                func_value.obj, (_ConstInstance, _ConstClass)):
            obj = func_value.obj
            where, method = self._method_lookup(
                obj.cls if isinstance(obj, _ConstInstance)
                else obj, func_value.attr)
            if where == "method" and args is not None:
                bound = 1 if isinstance(
                    obj, _ConstInstance) or \
                    method.kind == "classmethod" else 0
                kind = self._function_call_raise(
                    method, arg_count, set(), bound_args=bound)
                if kind is not None:
                    return kind, False, None
                return self._function_body_probe(
                    method,
                    ([obj] if bound else []) + list(args))
            if where == "namespace" and args is not None:
                accessed = self._descriptor_access(method, obj) \
                    if isinstance(method, (_ConstFunction,
                                           _ConstDescriptor)) \
                    else method
                if isinstance(accessed, _ConstFunction) and \
                        accessed.kind == "plain":
                    accessed = _ConstBoundDescriptor(
                        accessed, obj, token=id(accessed))
                if isinstance(accessed, _ConstBoundDescriptor):
                    return self._function_body_probe(
                        accessed.wrapped,
                        [accessed.receiver, *args])
                if isinstance(accessed, _ConstFunction):
                    return self._function_body_probe(
                        accessed, list(args))
        if isinstance(func_value, _ConstBound):
            fake = ast.Call(
                func=ast.Name(id="_callable", ctx=ast.Load()),
                args=[ast.Constant(value=None)] * arg_count,
                keywords=[])
            kind = self._bound_call_raise(
                func_value, fake, env)
            return kind, False, None
        if isinstance(func_value, type) and \
                func_value.__name__ in self._SAFE_BUILTINS:
            if args is None:
                return None, False, None
            try:
                result = self._safe_builtin_call(
                    func_value.__name__, list(args), {})
            except ValueError as exc:
                if "const fold refused" in str(exc):
                    return None, False, None
                return "ValueError", False, None
            except Exception as exc:
                return type(exc).__name__, False, None
            return None, True, result
        if not self._is_callable_const(func_value):
            return "TypeError", False, None
        return None, False, None

    def _key_call_raise(
            self, node: ast.Call, env: dict[str, Any],
            items: list[Any] | None) -> str | None:
        """Kind if a ``key=`` callable provably raises on a
        provable item (sorted/min/max/list.sort). An empty
        item list never calls the key."""
        key_node = None
        for keyword in node.keywords:
            if keyword.arg == "key":
                key_node = keyword.value
        if key_node is None or not items:
            return None
        if isinstance(key_node, ast.Constant) \
                and key_node.value is None:
            return None
        for item in items:
            kind, known, _result = self._callable_raise(
                key_node, env, [item])
            if kind is not None:
                return kind
        return None

    def _sorted_key_raise(
            self, name: str, node: ast.Call,
            env: dict[str, Any]) -> str | None:
        """Kind if sorted/min/max ``key=`` invocation or
        ``reverse=`` truth test provably raises."""
        if name not in {"sorted", "min", "max"} or not node.args:
            return None
        for keyword in node.keywords:
            if keyword.arg == "reverse" and name == "sorted":
                known_rev, rev = self._const_value(
                    keyword.value, env)
                if known_rev:
                    kind = self._truth_raise_value(rev)
                    if kind is not None:
                        return kind
        items = self._iter_items(node.args[0], env)
        if items is None:
            known_arg, arg = self._const_value(
                node.args[0], env)
            if known_arg and isinstance(
                    arg, (list, tuple, set, frozenset)):
                items = tuple(arg)
        return self._key_call_raise(
            node, env, list(items) if items is not None
            else None)

    def _sentinel_iter_raise(self, node: ast.AST,
                             env: dict[str, Any],
                             ) -> str | None:
        """Kind if the first pull on ``iter(callable, sentinel)``
        provably raises: the callable raises, or its yielded
        value's equality against the sentinel raises (the
        sentinel test runs ``yielded == sentinel`` on every
        pull, identity shortcut first)."""
        func_node = None
        sentinel = None
        known_sentinel = False
        if isinstance(node, _ConstSentinelIter):
            func_node = node.func_node
            env = node.env
            sentinel = node.sentinel
            known_sentinel = True
        elif isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id == "iter" \
                and node.func.id not in env \
                and len(node.args) == 2 and not node.keywords:
            func_node = node.args[0]
            known_sentinel, sentinel = self._const_value(
                node.args[1], env)
        else:
            known_value, value = self._const_value(node, env)
            if known_value and isinstance(
                    value, _ConstSentinelIter):
                func_node = value.func_node
                env = value.env
                sentinel = value.sentinel
                known_sentinel = True
        if func_node is None:
            return None
        kind, known, result = self._callable_raise(
            func_node, env, [])
        if kind is not None:
            return None if kind == "StopIteration" else kind
        if not known:
            return None
        if not known_sentinel:
            return None
        if isinstance(result, _ConstInstance) and \
                isinstance(sentinel, _ConstInstance) and \
                result.token == sentinel.token and \
                result.token != 0:
            return None  # identity: exhausted, no eq runs
        kind = self._compare_raise(result, sentinel, ast.Eq())
        if kind is not None:
            return kind
        known_eq, eq_result = self._compare_result(
            result, sentinel, ast.Eq())
        if known_eq:
            return self._truth_raise_value(eq_result)
        return None

    def _bound_lazy_source(
            self, node: ast.AST, env: dict[str, Any] | None,
            ) -> tuple[ast.AST, dict[str, Any], int] | None:
        """(source node, snapshot env) for a bound lazy
        iterator/generator name, unless a name the source
        loaded has since rebound or mutated (its const
        identity changed), which invalidates the snapshot:
        ``r = map(f, lst); lst.pop(); list(r)`` is live."""
        if env is None or not isinstance(node, ast.Name):
            return None
        known, value = self._get_const(env, node.id)
        if not known or not isinstance(
                value, (_ConstIter, _ConstGen)) or \
                value.source_node is None or \
                value.source_env is None:
            return None
        if isinstance(value, _ConstGen) and value.closed:
            return None
        source_env = value.source_env
        for child in ast.walk(value.source_node):
            if not isinstance(child, ast.Name) or not isinstance(
                    child.ctx, ast.Load):
                continue
            snap_known, snap = self._get_const(
                source_env, child.id)
            if not snap_known:
                continue
            now_known, now = self._get_const(env, child.id)
            if not now_known:
                return None
            if isinstance(snap, (list, dict, set, bytearray)):
                if now is snap:
                    continue
                # Tracked mutation (lst.append after
                # r = map(f, lst)): the iterator sees the
                # mutated container, so rescan with the
                # current const. A rebind is not in the
                # chain and invalidates the snapshot.
                current = snap
                seen_ids = set()
                while id(current) in self._mutation_chain \
                        and id(current) not in seen_ids:
                    seen_ids.add(id(current))
                    current = self._mutation_chain[
                        id(current)][1]
                if current is not now:
                    return None
                if source_env is value.source_env:
                    source_env = dict(source_env)
                self._set_const(source_env, child.id, now)
            elif now != snap and now is not snap:
                return None
        return value.source_node, source_env, value.pulled

    def _len_result_raise(
            self, result: Any) -> tuple[str | None, int | None]:
        """(kind, length) validating a __len__ return the way
        reversed() creation does: bool/int in range, an
        __index__ object, else TypeError; negative ValueError,
        huge OverflowError."""
        if isinstance(result, bool):
            return None, int(result)
        if isinstance(result, int):
            if result < 0:
                return "ValueError", None
            if result > sys.maxsize:
                return "OverflowError", None
            return None, result
        if isinstance(result, _ConstInstance):
            kind, known, index, state = self._protocol_call(
                result, "__index__")
            if kind is not None:
                return kind, None
            if state in ("method", "namespace"):
                if known:
                    return self._len_result_raise(index)
                return None, None
            if state in ("unknown", "builtin"):
                return None, None
            if result.base_value is not None:
                return None, None
            return ("TypeError", None) if result.complete \
                else (None, None)
        if isinstance(result, (_ConstClass, _ConstUnknown)):
            return None, None
        return "TypeError", None

    def _reversed_sequence(
            self, value: Any,
            ) -> tuple[str, str | None, int | None]:
        """(status, kind, length) for reversed(value) on a
        defined instance/class object. Status "protocol":
        __reversed__ governs (existing paths). "sequence":
        no __reversed__, __len__+__getitem__ govern and
        creation already called/validated __len__ (kind =
        creation raise, length known when provable).
        "missing": no sequence protocol, TypeError at
        creation. "unknown": unproven."""
        if not isinstance(value, (_ConstInstance, _ConstClass)):
            return "unknown", None, None
        kind, _known, _result, state = self._operand_protocol(
            value, "__reversed__", 0)
        if kind is not None:
            return "protocol", kind, None
        if state in ("method", "namespace", "builtin",
                     "unknown"):
            return "protocol", None, None
        if isinstance(value, _ConstInstance) and \
                value.base_value is not None:
            return "unknown", None, None
        len_kind, len_known, len_result, len_state = \
            self._operand_protocol(value, "__len__", 0)
        _gk, _gknown, _gresult, get_state = \
            self._operand_protocol(value, "__getitem__", 1)
        if len_state in ("method", "namespace") and \
                get_state in ("method", "namespace"):
            if len_kind is not None:
                return "sequence", len_kind, None
            if len_known:
                kind, length = self._len_result_raise(len_result)
                return "sequence", kind, length
            return "sequence", None, None
        if "unknown" in (len_state, get_state):
            return "unknown", None, None
        complete = value.complete if isinstance(
            value, _ConstInstance) else value.complete
        return ("missing", "TypeError", None) if complete \
            else ("unknown", None, None)

    def _reversed_getitem_raise(
            self, value: Any, length: int | None,
            first_only: bool = False,
            skip: int = 0) -> str | None:
        """Kind if consuming a sequence-protocol reversed()
        provably raises in __getitem__ at some index
        length-1..0. IndexError stops iteration live, so it
        never counts; length 0 never calls __getitem__."""
        if length is None or length == 0 or length > 1000:
            return None
        all_indices = list(range(length - 1, -1, -1))[skip:]
        indices = all_indices[:1] if first_only \
            else all_indices
        for index in indices:
            kind, _known, _result, state = \
                self._operand_protocol(
                    value, "__getitem__", 1, [index])
            if kind is not None:
                return None if kind == "IndexError" else kind
            if state == "unknown":
                return None
        return None

    def _bound_source_scan(
            self, source: ast.AST, env: dict[str, Any],
            pulled: int, first_only: bool,
            short_circuit: str | None = None,
            consumer: str | None = None) -> str | None:
        """Definite raise consuming a bound lazy source after
        ``pulled`` items were already taken (next(r) then
        list(r) / next(r) again): scan only the remaining
        rows/indices/yields."""
        if pulled == 0:
            if first_only:
                return self._lazy_first_raise(source, env)
            return self._consumed_iter_raise(
                source, env, short_circuit, consumer)
        if isinstance(source, ast.GeneratorExp):
            if first_only:
                return self._comp_scan_raise(
                    source, env, skip_yields=pulled,
                    first_only=True)
            return self._comp_scan_raise(
                source, env, short_circuit,
                skip_yields=pulled)
        if isinstance(source, ast.Call) and isinstance(
                source.func, ast.Name) \
                and source.func.id not in env \
                and not source.keywords:
            name = source.func.id
            if name in {"map", "filter"} and \
                    len(source.args) >= 2:
                columns = [self._iter_items(arg, env)
                           for arg in source.args[1:]]
                if any(column is None for column in columns):
                    return None
                rows = list(zip(*columns))  # type: ignore[arg-type]
                func_node = source.args[0]
                yielded = 0
                for row in rows:
                    kind, known, result = \
                        self._callable_raise(
                            func_node, env, list(row))
                    if name == "filter" and isinstance(
                            func_node, ast.Constant) and \
                            func_node.value is None:
                        kind, known, result = None, True, row[0]
                    if yielded < pulled:
                        # Already-taken yield: its callable
                        # and truth test succeeded.
                        if name == "map":
                            yielded += 1
                            continue
                        if not known:
                            return None
                        truth = self._truth_of_value(result)
                        if truth is None:
                            return None
                        if truth:
                            yielded += 1
                        continue
                    if kind is not None:
                        return kind
                    if name == "filter":
                        if known:
                            truth_kind = \
                                self._truth_raise_value(result)
                            if truth_kind is not None:
                                return truth_kind
                            truth = self._truth_of_value(result)
                            if truth is False:
                                continue
                            if truth is None:
                                return None
                        yielded_value = row[0]
                    else:
                        yielded_value = result if known \
                            else None
                    if first_only:
                        return None
                    if consumer in {"set", "frozenset",
                                    "dict", "fromkeys"} \
                            and known:
                        hash_kind = self._items_hash_raise(
                            (result,), consumer)
                        if hash_kind is not None:
                            return hash_kind
                    if short_circuit is not None:
                        if not known and name == "map":
                            return None
                        truth = self._truth_of_value(
                            yielded_value)
                        if truth is None:
                            return None
                        if (short_circuit == "all"
                                and truth is False) or (
                                short_circuit == "any"
                                and truth is True):
                            return None
                return None
            if name == "reversed" and len(source.args) == 1:
                known_arg, arg_value = self._const_value(
                    source.args[0], env)
                if known_arg and isinstance(
                        arg_value, (_ConstInstance,
                                    _ConstClass)):
                    status, seq_kind, length = \
                        self._reversed_sequence(arg_value)
                    if seq_kind is not None:
                        return seq_kind
                    if status == "sequence" and \
                            length is not None:
                        return self._reversed_getitem_raise(
                            arg_value, length,
                            first_only=first_only,
                            skip=pulled)
                items = self._iter_items(source, env)
                if items is not None:
                    return None
                return None
            if name in {"iter", "enumerate", "zip"} \
                    and source.args:
                # Outer pulls pull the first wrapped source
                # once each (zip/enumerate); a definite raise
                # there after the taken yields is the proof.
                inner = self._bound_lazy_source(
                    source.args[0], env)
                if inner is not None:
                    return self._bound_source_scan(
                        inner[0], inner[1],
                        inner[2] + pulled, first_only,
                        short_circuit, consumer)
                if isinstance(source.args[0],
                              (ast.Call, ast.GeneratorExp)):
                    return self._bound_source_scan(
                        source.args[0], env, pulled,
                        first_only, short_circuit, consumer)
                return None
        return None

    def _lazy_first_raise(self, node: ast.AST,
                          env: dict[str, Any] | None,
                          ) -> str | None:
        """Exception kind if first iteration of a map/filter
        provably raises: ``map(int, ["x"])``, ``map(1, [1])``.
        Empty iterables never call the function, so no raise.
        A generator expression whose first yielded element
        provably raises (unpack mismatch, deterministic element)
        counts the same: list(a for a, b in [(1,)]) raises."""
        if isinstance(node, ast.GeneratorExp) and env is not None:
            return self._genexp_first_raise(node, env)
        bound = self._bound_lazy_source(node, env)
        if bound is not None:
            return self._bound_source_scan(
                bound[0], bound[1], bound[2], True)
        if env is not None:
            kind = self._sentinel_iter_raise(node, env)
            if kind is not None:
                return kind
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and env is not None \
                and node.func.id not in env \
                and node.func.id in {"iter", "enumerate", "zip",
                                     "reversed"} \
                and node.args and not node.keywords:
            if node.func.id == "iter" and len(node.args) == 2:
                return self._sentinel_iter_raise(node, env)
            if node.func.id == "reversed":
                known_arg, arg_value = self._const_value(
                    node.args[0], env)
                if known_arg and isinstance(
                        arg_value, (_ConstInstance,
                                    _ConstClass)):
                    kind, known_ret, result, state = \
                        self._operand_protocol(
                            arg_value, "__reversed__", 0)
                    if kind is not None:
                        return kind
                    if known_ret and state in (
                            "method", "namespace"):
                        # The return is unchecked at creation;
                        # consuming it iterates that exact
                        # value, so a non-iterable return (or
                        # an iterator whose first pull raises)
                        # raises at consumption.
                        return self._iter_raise_value(result)
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None
                    status, seq_kind, length = \
                        self._reversed_sequence(arg_value)
                    if seq_kind is not None:
                        return seq_kind
                    if status == "sequence":
                        return self._reversed_getitem_raise(
                            arg_value, length, first_only=True)
                return None
            # enumerate/zip/iter(x): first pull pulls the
            # first wrapped iterable (zip: leftmost first).
            return self._lazy_first_raise(node.args[0], env) \
                or self._consumed_iter_raise(
                    node.args[0], env, "any")
        if not (isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and env is not None
                and node.func.id not in env
                and node.func.id in {"map", "filter"}
                and len(node.args) >= 2 and not node.keywords):
            return None
        columns = [self._iter_items(arg, env)
                   for arg in node.args[1:]]
        if any(column is None for column in columns):
            return None
        rows = list(zip(*columns))  # type: ignore[arg-type]
        if not rows:
            return None
        func_node = node.args[0]
        if node.func.id == "filter" and isinstance(
                func_node, ast.Constant) \
                and func_node.value is None:
            return None
        kind, known, result = self._callable_raise(
            func_node, env, list(rows[0]))
        if kind is not None:
            return kind
        if node.func.id == "filter" and known:
            return self._truth_raise_value(result)
        return None

    def _genexp_first_raise(self, node: ast.GeneratorExp,
                            env: dict[str, Any]) -> str | None:
        generators = node.generators

        def stage(index: int, inner: dict[str, Any],
                  ) -> tuple[str, str | None]:
            # ("yield"|"empty"|"unknown", kind-or-None)
            if index == len(generators):
                kind = self._expr_definite_raise(
                    node.elt, inner)
                return ("raise", kind) if kind else ("yield", None)
            gen = generators[index]
            items = self._iter_items(gen.iter, inner)
            if items is None:
                kind = self._lazy_first_raise(gen.iter, inner)
                if kind is not None:
                    return "raise", kind
                return "unknown", None
            for item in items:
                kind = self._unpack_raise(gen.target, item)
                if kind is not None:
                    return "raise", kind
                branch = dict(inner)
                if index == 0 and self._class_frames:
                    invisible = self._hide_class_scopes(
                        branch,
                        set(self._target_names(gen.target)))
                    self._class_invisible = \
                        self._class_invisible | invisible
                self._bind_const(branch, gen.target, item)
                skip = False
                for cond in gen.ifs:
                    cond_kind = self._deterministic_raise(
                        cond, branch) or self._truth_raise(
                            cond, branch)
                    if cond_kind is not None:
                        return "raise", cond_kind
                    truth = self._const_truth(cond, branch)
                    if truth is None:
                        return "unknown", None
                    if truth is False:
                        skip = True
                        break
                if skip:
                    continue
                status, sub_kind = stage(index + 1, branch)
                if status == "empty":
                    continue
                return status, sub_kind
            return "empty", None

        status, kind = stage(0, dict(env))
        return kind if status == "raise" else None

    def _comp_scan_raise(
            self, node: ast.AST, env: dict[str, Any],
            short_circuit: str | None = None,
            skip_yields: int = 0,
            first_only: bool = False) -> str | None:
        """Exception kind if fully consuming/evaluating this
        comprehension or generator expression provably
        raises at some element, scanning every generator
        combination in order with the target bound to each
        item: unpack mismatch, condition or element/key/
        value definite raise (nested IfExp/BoolOp/call
        included), set/dict key hash. A combination whose
        reachability is uncertain (an earlier condition of
        unknown truth) proves nothing; a later certain
        combination still proves the raise, because every
        earlier path either raised or completed. Walrus
        rebinding defeats the snapshot, so it stops the
        scan. ``short_circuit`` is "all"/"any" for genexp
        consumers that may stop early."""
        generators = node.generators  # type: ignore[attr-defined]
        budget = [1000]
        skip_left = [skip_yields]

        def stage(index: int, inner: dict[str, Any],
                  certain: bool) -> tuple[str, str | None]:
            # ("continue"|"done"|"unknown"|"raise", kind)
            if budget[0] <= 0:
                return "unknown", None
            budget[0] -= 1
            if index == len(generators):
                if skip_left[0] > 0:
                    if not certain:
                        return "unknown", None
                    skip_left[0] -= 1
                    return "continue", None
                if isinstance(node, ast.DictComp):
                    exprs = (node.key, node.value)
                else:
                    exprs = (node.elt,)  # type: ignore[attr-defined]
                for expr in exprs:
                    step = self._probe_block_env(
                        [ast.Expr(value=expr)], inner)
                    if step is None:
                        return "unknown", None
                    expr_exits, inner_after = step
                    kind = self._definite_raise_kind(expr_exits)
                    # Walrus bindings persist to later
                    # elements (containing scope).
                    for walrus_name in self._walrus_names(expr):
                        for key in (walrus_name,
                                    self._const_key(walrus_name)):
                            if key in inner_after:
                                inner[key] = inner_after[key]
                            else:
                                inner.pop(key, None)
                    if kind is not None:
                        return ("raise", kind) if certain \
                            else ("unknown", None)
                if isinstance(node, (ast.SetComp, ast.DictComp)):
                    key_expr = node.key if isinstance(
                        node, ast.DictComp) else node.elt
                    known, key = self._const_value(
                        key_expr, inner)
                    if known:
                        kind = self._hash_raise(key)
                        if kind is not None:
                            return ("raise", kind) if certain \
                                else ("unknown", None)
                if first_only:
                    return "done", None
                if short_circuit is not None:
                    kind, truth = self._truth_after_walk(
                        node.elt, inner)  # type: ignore[attr-defined]
                    if kind is not None:
                        return ("raise", kind) if certain \
                            else ("unknown", None)
                    if truth is None:
                        return "unknown", None
                    if (short_circuit == "all"
                            and truth is False) or (
                            short_circuit == "any"
                            and truth is True):
                        return "done", None
                return "continue", None
            gen = generators[index]
            items = self._iter_items(gen.iter, inner)
            if items is None:
                kind = self._lazy_first_raise(gen.iter, inner)
                if kind is not None and certain:
                    return "raise", kind
                return "unknown", None
            unknown_seen = False
            for item in items:
                kind = self._unpack_raise(gen.target, item)
                if kind is not None:
                    if certain:
                        return "raise", kind
                    unknown_seen = True
                    continue
                branch = dict(inner)
                if index == 0 and self._class_frames:
                    invisible = self._hide_class_scopes(
                        branch,
                        set(self._target_names(gen.target)))
                    self._class_invisible = \
                        self._class_invisible | invisible
                self._bind_const(branch, gen.target, item)
                branch_certain = certain
                skip = False
                for cond in gen.ifs:
                    step = self._probe_block_env(
                        [ast.Expr(value=cond)], branch)
                    if step is None:
                        branch_certain = False
                        continue
                    cond_exits, branch_after = step
                    cond_kind = self._definite_raise_kind(
                        cond_exits)
                    for walrus_name in self._walrus_names(cond):
                        for key in (walrus_name,
                                    self._const_key(walrus_name)):
                            if key in branch_after:
                                branch[key] = branch_after[key]
                                inner[key] = branch_after[key]
                            else:
                                branch.pop(key, None)
                                inner.pop(key, None)
                    if cond_kind is None:
                        cond_kind = self._truth_after_walk(
                            cond, branch)[0]
                    if cond_kind is not None:
                        if branch_certain:
                            return "raise", cond_kind
                        unknown_seen = True
                        skip = True
                        break
                    truth = self._truth_after_walk(
                        cond, branch)[1]
                    if truth is None:
                        branch_certain = False
                    elif truth is False:
                        skip = True
                        break
                if skip:
                    continue
                status, sub_kind = stage(
                    index + 1, branch, branch_certain)
                if status == "raise":
                    return status, sub_kind
                if status == "done":
                    return status, None
                if status == "unknown":
                    unknown_seen = True
                    if short_circuit is not None:
                        # Consumer may stop at an element of
                        # unknown truth; later raises are
                        # unproven.
                        return "unknown", None
            return ("unknown", None) if unknown_seen \
                else ("continue", None)

        status, kind = stage(0, dict(env), True)
        return kind if status == "raise" else None

    def _genexp_consumed_raise(
            self, node: ast.GeneratorExp, env: dict[str, Any],
            short_circuit: str | None) -> str | None:
        return self._comp_scan_raise(node, env, short_circuit)

    def _items_hash_raise(self, items: tuple,
                          consumer: str) -> str | None:
        """Kind if hashing consumed items (set/frozenset
        elements, dict/fromkeys keys) provably raises,
        including a hash-collision ``__eq__`` between
        sequentially inserted items."""
        prior: list[Any] = []
        for item in items:
            key = item
            if consumer == "dict":
                if isinstance(item, (list, tuple)) \
                        and len(item) == 2:
                    key = item[0]
                elif isinstance(item, (str, bytes)) \
                        and len(item) == 2:
                    key = item[0]
                else:
                    continue  # shape raise owns elsewhere
            kind = self._hash_raise(key)
            if kind is not None:
                return kind
            kind = self._collision_eq_raise(prior, key)
            if kind is not None:
                return kind
            prior.append(key)
        return None

    def _dict_keys_raise(self, instance: _ConstInstance,
                         ) -> str | None:
        return self._dict_keys_raise_keys(instance)[0]

    def _dict_keys_raise_keys(
            self, instance: _ConstInstance,
            ) -> tuple[str | None, list | None]:
        """Kind if ``dict(instance)`` provably raises through
        the keys() protocol: keys() raising / non-callable /
        returning a non-iterable, an unhashable key, a
        generator key sequence raising, or ``__getitem__``
        raising / missing for a returned key. None when no
        keys protocol is defined (iterable-pairs fallback)."""
        where, found = self._method_lookup(instance.cls, "keys")
        if where in ("missing", "builtin"):
            return None, None
        if where == "unknown":
            return None, None
        if where == "method":
            kind = self._function_call_raise(
                found, 0, set(), bound_args=1)
            if kind is not None:
                return kind, None
            known, result = self._function_call_result(
                found, [instance])
            if not known:
                return None, None
        else:  # namespace
            accessed = self._descriptor_access(
                found, instance) if isinstance(
                    found, (_ConstFunction, _ConstDescriptor)) \
                else found
            if isinstance(accessed, _ConstFunction):
                if accessed.kind == "plain":
                    kind = self._function_call_raise(
                        accessed, 0, set(), bound_args=1)
                    known, result = \
                        self._function_call_result(
                            accessed, [instance])
                else:
                    kind = self._function_call_raise(
                        accessed, 0, set())
                    known, result = \
                        self._function_call_result(accessed, [])
                if kind is not None:
                    return kind, None
                if not known:
                    return None, None
            elif isinstance(accessed, _ConstBoundDescriptor):
                fake = ast.Call(
                    func=ast.Name(id="__keys__",
                                  ctx=ast.Load()),
                    args=[], keywords=[])
                kind = self._call_value_raise(
                    accessed, fake, {})
                if kind is not None:
                    return kind, None
                return None, None
            elif isinstance(accessed, _ConstInstance):
                kind, result, unknown = self._instance_call(
                    accessed, [], {}, arg_count=0,
                    kwarg_names=set())
                if kind is not None:
                    return kind, None
                if unknown:
                    return None, None
            elif not self._is_callable_const(accessed):
                return "TypeError", None
            else:
                return None, None
        # result is the key sequence.
        if isinstance(result, _ConstGen):
            if result.items is None:
                return None, None
            keys = list(result.items)
        elif isinstance(result, _ConstInstance):
            kind, iterator = self._iterator_instance(result)
            if kind is not None:
                return kind, None
            return self._next_raise_value(iterator), None
        elif isinstance(result, (list, tuple, set, frozenset,
                                 dict, str, bytes, range)):
            keys = list(result)
        else:
            return "TypeError", None  # keys() non-iterable
        prior_keys: list[Any] = []
        for key in keys:
            kind = self._hash_raise(key)
            if kind is not None:
                return kind, None
            kind = self._collision_eq_raise(prior_keys, key)
            if kind is not None:
                return kind, None
            prior_keys.append(key)
            gkind, _gk, _gr, gstate = self._protocol_call(
                instance, "__getitem__", 1)
            if gkind is not None:
                return gkind, None
            if gstate == "missing" and instance.complete:
                return "TypeError", None  # not subscriptable
            if gstate == "unknown":
                return None, None
        return None, prior_keys

    def _byte_element_raise(self, item: Any) -> str | None:
        """Kind if a bytes/bytearray element provably rejects:
        non-int-like (TypeError), out of range (ValueError),
        or a defined ``__index__`` raising / returning a
        non-int. None also when unproven (scan stops)."""
        if isinstance(item, bool):
            return None
        if isinstance(item, int):
            return None if 0 <= item <= 255 else "ValueError"
        if isinstance(item, _ConstInstance):
            kind, known, result, state = self._protocol_call(
                item, "__index__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and not isinstance(result, int):
                    return "TypeError"
                if known and not 0 <= result <= 255:
                    return "ValueError"
                return None
            if state == "unknown":
                return None
            if isinstance(item.base_value, int):
                return None if 0 <= item.base_value <= 255 \
                    else "ValueError"
            return "TypeError" if item.complete else None
        if isinstance(item, _ConstUnknown):
            return None
        return "TypeError"

    def _constructor_element_raise(
            self, consumer: str, items: tuple,
            prior_keys: list | None = None) -> str | None:
        """Kind if consuming ``items`` into bytes/bytearray/
        dict provably raises on an element: byte range/type,
        or a dict pair that is not a 2-sequence (non-iterable
        TypeError, wrong length ValueError) or whose key
        hashes / collides raising."""
        if consumer in {"bytes", "bytearray"}:
            for item in items:
                if isinstance(item, _ConstUnknown):
                    return None  # later items unproven
                kind = self._byte_element_raise(item)
                if kind is not None:
                    return kind
            return None
        if consumer == "dict":
            prior_keys = list(prior_keys or [])
            for item in items:
                if isinstance(item, _ConstUnknown):
                    return None
                pair = self._value_items(item)
                if pair is None:
                    if isinstance(item, _ConstInstance):
                        kind, iterator = \
                            self._iterator_instance(item)
                        if kind is not None:
                            return kind
                        if iterator is not None:
                            return self._next_raise_value(
                                iterator)
                        if item.complete and \
                                item.base_value is None:
                            return "TypeError"
                        return None
                    if isinstance(item, (_ConstClass,
                                         _ConstBound)):
                        return None  # metaclass/bound may iterate
                    return "TypeError"
                if len(pair) != 2:
                    return "ValueError"
                key = pair[0]
                kind = self._hash_raise(key)
                if kind is not None:
                    return kind
                kind = self._collision_eq_raise(prior_keys, key)
                if kind is not None:
                    return kind
                prior_keys.append(key)
            return None
        return None

    def _nonterminating_element(
            self, node: ast.AST,
            env: dict[str, Any]) -> tuple[bool, Any]:
        """(True, element) when fully consuming ``node``
        provably never terminates: ``iter(lambda: 1, 2)``
        (stateless callable, yielded != sentinel every
        pull), a defined iterator whose stateless
        ``__next__`` returns a known value forever
        (NotImplemented included), or a sequence-protocol
        ``__getitem__`` returning a known value for every
        index. A stateful callable/protocol may terminate,
        so it is unproven here (opaque via the stateful
        protocol path)."""
        # Lazy wrappers over a nonterminating source.
        if isinstance(node, ast.GeneratorExp):
            if node.generators and \
                    self._nonterminating_element(
                        node.generators[0].iter, env)[0]:
                known_elt, elt = self._const_value(
                    node.elt, env)
                return True, elt if known_elt else None
            return False, None
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id not in env \
                and not node.keywords:
            if node.func.id == "iter" and len(node.args) == 1:
                return self._nonterminating_element(
                    node.args[0], env)
            if node.func.id == "enumerate" and node.args:
                nonterm, element = \
                    self._nonterminating_element(
                        node.args[0], env)
                return nonterm, (0, element)
            if node.func.id == "zip" and node.args:
                parts = [self._nonterminating_element(
                    arg, env) for arg in node.args]
                if all(part[0] for part in parts):
                    return True, tuple(
                        part[1] for part in parts)
                return False, None
            if node.func.id in ("map", "filter") and \
                    len(node.args) >= 2:
                nonterm, element = \
                    self._nonterminating_element(
                        node.args[1], env)
                if not nonterm:
                    return False, None
                if node.func.id == "filter":
                    return True, element
                kind, known, result = self._callable_raise(
                    node.args[0], env, [element])
                if kind is not None:
                    return False, None
                return True, result if known else None
        # Sentinel iterator, direct or bound.
        func_node = None
        sentinel = None
        known_sentinel = False
        sentinel_env = env
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id == "iter" \
                and node.func.id not in env \
                and len(node.args) == 2 and not node.keywords:
            func_node = node.args[0]
            known_sentinel, sentinel = self._const_value(
                node.args[1], env)
        else:
            known_value, value = self._const_value(node, env)
            if known_value and isinstance(
                    value, _ConstSentinelIter):
                func_node = value.func_node
                sentinel_env = value.env
                sentinel = value.sentinel
                known_sentinel = True
            elif known_value and isinstance(
                    value, _ConstInstance):
                kind, iterator = self._iterator_instance(value)
                if kind is not None:
                    return False, None
                target = iterator if isinstance(
                    iterator, _ConstInstance) else None
                if target is not None:
                    where, found = self._method_lookup(
                        target.cls, "__next__")
                    if where == "method" and \
                            getattr(found, "stateful", False):
                        return False, None
                    _k, known, result, state = \
                        self._protocol_call(target, "__next__")
                    if state in ("method", "namespace") \
                            and known:
                        return True, result
                    return False, None
                # Sequence protocol: __getitem__ known return
                # for every index never raises IndexError.
                where, found = self._method_lookup(
                    value.cls, "__getitem__")
                if where == "method" and not getattr(
                        found, "stateful", False):
                    _k, known, result, state = \
                        self._protocol_call(
                            value, "__getitem__", 1)
                    if state in ("method", "namespace") \
                            and known:
                        return True, result
                return False, None
            else:
                return False, None
        if func_node is None or not known_sentinel:
            return False, None
        known_func, func_value = self._const_value(
            func_node, sentinel_env)
        if known_func and isinstance(
                func_value, _ConstFunction) and \
                func_value.stateful:
            return False, None
        if known_func and isinstance(
                func_value, _ConstInstance):
            where, found = self._method_lookup(
                func_value.cls, "__call__")
            if where == "method" and getattr(
                    found, "stateful", False):
                return False, None
        kind, known, result = self._callable_raise(
            func_node, sentinel_env, [])
        if kind is not None or not known:
            return False, None
        if isinstance(result, _ConstInstance) and \
                isinstance(sentinel, _ConstInstance) and \
                result.token == sentinel.token and \
                result.token != 0:
            return False, None  # identity: exhausted
        if self._compare_raise(
                result, sentinel, ast.Eq()) is not None:
            return False, None
        known_eq, eq_result = self._compare_result(
            result, sentinel, ast.Eq())
        if known_eq:
            return (self._truth_of_value(eq_result) is False,
                    result)
        try:
            outcome = self._apply_compare(
                ast.Eq(), self._copy_const(result),
                self._copy_const(sentinel))
        except Exception:
            return False, None
        return outcome is False, result

    def _consumed_iter_raise(
            self, node: ast.AST, env: dict[str, Any],
            short_circuit: str | None,
            consumer: str | None = None) -> str | None:
        """Exception kind if a consumer that pulls every item
        (or short-circuits for all/any) provably raises while
        pulling: a generator expression whose later element
        raises, or map/filter applying a safe builtin that
        raises on a later row. First-item-only proofs live in
        ``_lazy_first_raise``; this is the full-consumption
        counterpart (sum/join/set/dict/list/...)."""
        bound = self._bound_lazy_source(node, env)
        if bound is not None:
            return self._bound_source_scan(
                bound[0], bound[1], bound[2], False,
                short_circuit, consumer)
        nonterm, element = self._nonterminating_element(
            node, env)
        if nonterm and consumer == "dict":
            # dict(C()) with a keys() protocol reads the
            # finite keys, not the sequence protocol.
            known_node, node_value = self._const_value(
                node, env)
            if known_node and isinstance(
                    node_value, _ConstInstance):
                where, _found = self._method_lookup(
                    node_value.cls, "keys")
                if where in ("method", "namespace"):
                    nonterm = False
        if nonterm:
            if short_circuit in ("all", "any"):
                truth = self._truth_of_value(element)
                if (short_circuit == "all"
                        and truth is False) or (
                        short_circuit == "any"
                        and truth is True):
                    return None  # first element decides
            return "nonterminating"
        if isinstance(node, ast.GeneratorExp):
            kind = self._genexp_consumed_raise(
                node, env, short_circuit)
            if kind is not None:
                return kind
            if consumer in {"set", "frozenset", "dict",
                            "fromkeys"}:
                items = self._iter_items(node, env)
                if items is not None:
                    return self._items_hash_raise(
                        items, consumer)
            return None
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id not in env \
                and node.func.id in {"iter", "enumerate", "zip",
                                     "reversed"} \
                and node.args and not node.keywords:
            if node.func.id == "iter" and len(node.args) == 2:
                return self._sentinel_iter_raise(node, env)
            if node.func.id == "reversed":
                known_arg, arg_value = self._const_value(
                    node.args[0], env)
                if known_arg and isinstance(
                        arg_value, (_ConstInstance,
                                    _ConstClass)):
                    status, seq_kind, length = \
                        self._reversed_sequence(arg_value)
                    if seq_kind is not None:
                        return seq_kind
                    if status == "sequence":
                        return self._reversed_getitem_raise(
                            arg_value, length)
                return self._lazy_first_raise(node, env)
            kind = self._consumed_iter_raise(
                node.args[0], env, short_circuit,
                consumer if node.func.id == "iter" else None)
            if kind == "nonterminating" and \
                    node.func.id == "zip" and any(
                        self._iter_items(arg, env) is not None
                        for arg in node.args[1:]):
                return None  # finite column exhausts zip
            return kind
        known_node, node_value = self._const_value(node, env)
        if known_node and isinstance(
                node_value, _ConstSentinelIter):
            return self._sentinel_iter_raise(node, env)
        if short_circuit is not None:
            # all([C()]) / any((True, C())): element truth
            # tests in order, short-circuiting.
            items = self._iter_items(node, env)
            if items is None and known_node and isinstance(
                    node_value, (list, tuple, set, frozenset,
                                 dict, str, bytes, range)):
                items = tuple(node_value)
            if items is not None:
                for item in items:
                    kind = self._truth_raise_value(item)
                    if kind is not None:
                        return kind
                    truth = self._truth_of_value(item)
                    if truth is None:
                        return None
                    if (short_circuit == "all"
                            and truth is False) or (
                                short_circuit == "any"
                                and truth is True):
                        return None
                return None
        if known_node and isinstance(
                node_value, _ConstInstance):
            if consumer == "dict":
                kind = self._dict_keys_raise(node_value)
                if kind is not None:
                    return kind
            kind, iterator = self._iterator_instance(node_value)
            if kind is not None:
                return kind
            if consumer in {"list", "tuple", "sorted", "bytes",
                            "join", "starred"}:
                # list/tuple/sorted/bytes/starred consult the
                # hint on the iterable object itself; join
                # consults it on the iterator.
                hint_kind = self._length_hint_raise(
                    iterator if consumer == "join"
                    else node_value)
                if hint_kind is not None:
                    return hint_kind
            next_kind = self._next_raise_value(iterator)
            if next_kind is not None:
                return next_kind
            if consumer in {"bytes", "bytearray", "dict"}:
                items = self._defined_iter_items(node_value)
                if items is not None:
                    return self._constructor_element_raise(
                        consumer, items)
                if isinstance(iterator, _ConstGen) and \
                        iterator.items is not None:
                    return self._constructor_element_raise(
                        consumer, iterator.items)
                if isinstance(iterator, _ConstInstance):
                    # A defined __next__ returning a provably
                    # bad first element raises on first pull.
                    _k, known_next, next_value, nstate = \
                        self._protocol_call(
                            iterator, "__next__")
                    if nstate in ("method", "namespace") and \
                            known_next:
                        return self._constructor_element_raise(
                            consumer, (next_value,))
            return None
        if consumer in {"bytes", "bytearray", "dict"}:
            items = self._iter_items(node, env)
            if items is not None:
                kind = self._constructor_element_raise(
                    consumer, items)
                if kind is not None:
                    return kind
        if consumer in {"set", "frozenset", "dict",
                        "fromkeys"}:
            items = self._iter_items(node, env)
            if items is not None:
                return self._items_hash_raise(items, consumer)
            if known_node and isinstance(
                    node_value, (list, tuple, set, frozenset)):
                return self._items_hash_raise(
                    tuple(node_value), consumer)
            if known_node and isinstance(node_value, dict) \
                    and consumer == "dict":
                return None  # keys already hashed
        if not (isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id not in env
                and node.func.id in {"map", "filter"}
                and len(node.args) >= 2 and not node.keywords):
            return None
        columns = [self._iter_items(arg, env)
                   for arg in node.args[1:]]
        if any(column is None for column in columns):
            return None
        rows = list(zip(*columns))  # type: ignore[arg-type]
        func_node = node.args[0]
        if node.func.id == "filter" and isinstance(
                func_node, ast.Constant) \
                and func_node.value is None:
            if len(columns) != 1:
                return None
            for item in columns[0]:
                truth_kind = self._truth_raise_value(item)
                if truth_kind is not None:
                    return truth_kind
                if short_circuit is not None:
                    truth = self._truth_of_value(item)
                    if truth is None:
                        return None
                    if (short_circuit == "all"
                            and truth is False) or (
                                short_circuit == "any"
                                and truth is True):
                        return None
            return None
        for row in rows:
            kind, known, result = self._callable_raise(
                func_node, env, list(row))
            if kind is not None:
                return kind
            if node.func.id == "filter":
                if known:
                    truth_kind = self._truth_raise_value(result)
                    if truth_kind is not None:
                        return truth_kind
                    truth = self._truth_of_value(result)
                    if truth is False:
                        continue
                    if truth is None:
                        return None
                yielded = row[0]
            else:
                yielded = result if known else None
            if consumer in {"set", "frozenset", "dict",
                            "fromkeys"} and known:
                hash_kind = self._items_hash_raise(
                    (result,), consumer)
                if hash_kind is not None:
                    return hash_kind
            if short_circuit is not None:
                if not known and node.func.id == "map":
                    return None
                truth = self._truth_of_value(yielded)
                if truth is None:
                    return None
                if (short_circuit == "all" and truth is False) \
                        or (short_circuit == "any"
                            and truth is True):
                    return None
        return None

    def _const_call_args_probe(
            self, node: ast.Call, env: dict[str, Any],
            ) -> tuple[bool, list[Any], dict[str, Any]]:
        """``_const_call_args`` for raise probing, additionally
        substituting a provable item sequence for a generator /
        comprehension / lazy-iterator argument as an iterator
        marker: ``sum(x for x in [1, "a"])`` probes as
        ``sum(iter([1, "a"]))`` and raises, ``len(genexp)``
        probes as ``len(iter(...))`` and raises, while a
        consumer that accepts iterators stays live. Only for
        probing — the marker is not a const value."""
        known, args, kwargs = self._const_call_args(node, env)
        if known:
            return known, args, kwargs
        args = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                return False, [], {}
            known_arg, value = self._const_value(arg, env)
            if known_arg:
                args.append(value)
                continue
            items = self._iter_items(arg, env)
            if items is None:
                return False, [], {}
            args.append(_ConstIter(items))
        kwargs = {}
        for keyword in node.keywords:
            known_kw, value = self._const_value(
                keyword.value, env)
            if not known_kw:
                return False, [], {}
            if keyword.arg is None:
                if not isinstance(value, dict) or not all(
                        isinstance(key, str) for key in value):
                    return False, [], {}
                if set(value) & set(kwargs):
                    return False, [], {}
                kwargs.update(value)
            else:
                if keyword.arg in kwargs:
                    return False, [], {}
                kwargs[keyword.arg] = value
        return True, args, kwargs

    def _const_call_special(self, node: ast.Call,
                            env: dict[str, Any] | None,
                            ) -> tuple[bool, Any] | None:
        """Folds the generic safe-builtin path cannot express:
        isinstance/issubclass/type/callable/getattr/hasattr,
        next() over a provable iterator, lazy-builtin markers,
        and suppress/nullcontext context markers. Returns None
        to fall through, else (known?, value)."""
        func = node.func
        if env is not None:
            context_kind = self._suppress_ref(func, env)
            if context_kind == "suppress" and not node.keywords:
                return True, _ConstContext(
                    "suppress",
                    self._suppress_exceptions(node.args, env))
            if context_kind == "nullcontext" \
                    and len(node.args) <= 1 and not node.keywords:
                if not node.args:
                    return True, _ConstContext("nullcontext")
                known, value = self._const_value(node.args[0], env)
                if known:
                    return True, _ConstContext(
                        "nullcontext", value=value)
                return False, None
        if not (isinstance(func, ast.Name) and env is not None
                and func.id not in env):
            return None
        name = func.id
        if name == "iter" and len(node.args) == 1 \
                and not node.keywords:
            known_arg, arg_value = self._const_value(
                node.args[0], env)
            if known_arg and isinstance(arg_value, _ConstGen):
                return True, arg_value  # iter(g) is g itself
            if known_arg and isinstance(
                    arg_value, _ConstInstance):
                kind, known_ret, result, state = \
                    self._protocol_call(arg_value, "__iter__")
                if kind is None and known_ret and isinstance(
                        result, _ConstInstance):
                    return True, result
                return False, None
        if name == "aiter" and len(node.args) == 1 \
                and not node.keywords:
            known_arg, arg_value = self._const_value(
                node.args[0], env)
            if known_arg and isinstance(
                    arg_value, _ConstInstance):
                kind, known_ret, result, state = \
                    self._protocol_call(arg_value, "__aiter__")
                if kind is None and known_ret and isinstance(
                        result, _ConstInstance):
                    return True, result
            return False, None
        if name in self._builtin_types() and isinstance(
                self._builtin_types()[name], type) and \
                issubclass(self._builtin_types()[name],
                           BaseException) and not node.keywords:
            # ValueError(len): an exception instance const
            # carrying its provable args tuple, so e.args[0]
            # folds to the bound callable itself.
            known_args, args, _kwargs = self._const_call_args(
                node, env)
            return True, _ConstExc(
                name, tuple(args) if known_args else None)
        if name == "object" and not node.args \
                and not node.keywords:
            return True, _ConstUnknown(object)
        if name == "memoryview" and len(node.args) == 1 \
                and not node.keywords:
            known_arg, arg_value = self._const_value(
                node.args[0], env)
            if not known_arg:
                return False, None
            try:
                memoryview(self._copy_const(arg_value))
            except Exception:
                return False, None
            source = node.args[0].id if isinstance(
                node.args[0], ast.Name) else None
            return True, _ConstMemoryView(
                arg_value, source, token=id(node))
        if name in {"str", "repr", "ascii", "format"} \
                and 1 <= len(node.args) <= 2 \
                and not node.keywords:
            # str(C()) / repr(C()) with a provable defined
            # __str__/__repr__ return folds to that text, so a
            # consuming parse (int(str(C()))) probes exactly.
            known_arg, arg_value = self._const_value(
                node.args[0], env)
            if known_arg and isinstance(
                    arg_value, _ConstInstance):
                conversion = {"str": 115, "repr": 114,
                              "ascii": 97}.get(name, -1)
                formatted = self._format_result(
                    arg_value, conversion)
                if formatted is not None:
                    text, from_format = formatted
                    if name == "format" and len(node.args) == 2:
                        known_spec, spec = self._const_value(
                            node.args[1], env)
                        if not known_spec or not isinstance(
                                spec, str):
                            return False, None
                        if from_format:
                            return True, text
                        try:
                            return True, format(text, spec)
                        except Exception:
                            return False, None
                    return True, text
                if isinstance(arg_value.base_value, str) and \
                        name in {"str", "format"}:
                    # str subclass with no defined __str__:
                    # the base text itself.
                    where, _f = self._method_lookup(
                        arg_value.cls, "__str__")
                    if where in ("missing", "builtin"):
                        if name == "format" and \
                                len(node.args) == 2:
                            known_spec, spec = \
                                self._const_value(
                                    node.args[1], env)
                            if known_spec and isinstance(
                                    spec, str):
                                try:
                                    return True, format(
                                        arg_value.base_value,
                                        spec)
                                except Exception:
                                    return False, None
                            return False, None
                        return True, arg_value.base_value
            if name != "format":
                return None
        if name in ("property", "classmethod",
                    "staticmethod") and not node.keywords:
            if name == "property":
                if len(node.args) > 4:
                    return False, None
                accessors = []
                for arg in node.args[:3]:
                    known_arg, arg_value = \
                        self._const_value(arg, env)
                    accessors.append(
                        arg_value if known_arg else
                        _ConstUnknown())
                while len(accessors) < 3:
                    accessors.append(None)
                return True, _ConstProperty(
                    accessors[0], accessors[1], accessors[2],
                    token=id(node))
            if len(node.args) != 1:
                return False, None
            known_arg, arg_value = self._const_value(
                node.args[0], env)
            if known_arg and not isinstance(
                    arg_value, _ConstFunction):
                # staticmethod(1) / classmethod(len): the
                # descriptor object itself, wrapping any const.
                return True, _ConstDescriptor(
                    name, arg_value, token=id(node))
            if known_arg and isinstance(
                    arg_value, _ConstFunction):
                return True, _ConstFunction(
                    arg_value.name, arg_value.min_args,
                    arg_value.max_args, arg_value.kwonly,
                    arg_value.kwonly_required,
                    arg_value.has_kwargs,
                    arg_value.raise_kind,
                    arg_value.return_known,
                    arg_value.return_value,
                    arg_value.identity_arg, name, id(node),
                    arg_value.param_names,
                    is_async=arg_value.is_async,
                    yields=arg_value.yields,
                    return_node=arg_value.return_node,
                    posonly_count=arg_value.posonly_count,
                    stateful=arg_value.stateful,
                    body=arg_value.body,
                    body_super_ok=arg_value.body_super_ok,
                    refs=arg_value.refs,
                    pure_body=arg_value.pure_body,
                    defaults=arg_value.defaults,
                    kwdefaults=arg_value.kwdefaults)
            return False, None
        if name == "iter" and len(node.args) == 2 \
                and not node.keywords:
            known_sentinel, sentinel = self._const_value(
                node.args[1], env)
            if known_sentinel:
                return True, _ConstSentinelIter(
                    node.args[0], dict(env), sentinel,
                    token=id(node))
            return False, None
        if name in ("reversed", "iter") and len(node.args) == 1 \
                and not node.keywords:
            known_arg, arg_value = self._const_value(
                node.args[0], env)
            if known_arg and isinstance(
                    arg_value, (_ConstInstance, _ConstClass)):
                dunder = "__reversed__" if name == "reversed" \
                    else "__iter__"
                kind, known_ret, result, state = \
                    self._operand_protocol(arg_value, dunder, 0)
                if kind is None and known_ret and state in (
                        "method", "namespace"):
                    # reversed() returns whatever __reversed__
                    # returns, unchecked: r = reversed(C())
                    # binds that exact value, so a later
                    # list(r) / next(r) judges it directly.
                    # iter() validates its return is an
                    # iterator at creation instead.
                    if name == "reversed" or \
                            self._is_iterator_value(
                                result) is not False:
                        return True, result
                    return False, None
        if name in self._LAZY_BUILTINS and not node.keywords:
            items = self._iter_items(node, env)
            if items is None and \
                    self._lazy_structural_empty(node, env):
                items = ()
            return True, _ConstIter(
                items, name,
                self._lazy_real_type(name, node, env),
                source_node=node,
                source_env=dict(env) if env is not None
                else None)
        if name in {"list", "tuple", "set", "frozenset", "dict",
                    "sorted", "sum", "min", "max", "all", "any",
                    "bytes", "bytearray"} \
                and len(node.args) == 1 and not node.keywords:
            items = self._iter_items(node.args[0], env)
            if items is not None:
                try:
                    result = self._safe_builtin_call(
                        name, [list(items)], {})
                except Exception:
                    return False, None
                return (True, result) if self._const_storable(
                    result) else (False, None)
            return None
        if name == "next" and not node.keywords \
                and 1 <= len(node.args) <= 2:
            items = self._iter_items(node.args[0], env)
            if items is None:
                return False, None
            if items:
                return True, items[0]
            if len(node.args) == 2:
                return self._const_value(node.args[1], env)
            return False, None  # StopIteration: raise proof owns it
        if name in {"isinstance", "issubclass"} \
                and len(node.args) == 2 and not node.keywords:
            known_types, types = self._type_ref(node.args[1], env)
            if not known_types:
                return False, None
            known_obj, obj = self._const_value(node.args[0], env)
            if name == "issubclass":
                known_cls, cls = self._type_ref(node.args[0], env)
                if known_cls and isinstance(
                        cls, (type, _ConstClass)):
                    kind, known, result = \
                        self._type_check_result(
                            types, cls, True, True)
                    return (True, result) if known \
                        else (False, None)
                return False, None
            if not known_obj:
                return False, None
            if isinstance(obj, _ConstClass):
                kind, known, result = self._type_check_result(
                    types, obj, True, False)
                return (True, result) if known \
                    else (False, None)
            if isinstance(obj, (_ConstIter, _ConstContext,
                                _ConstGen, _ConstMemoryView,
                                _ConstBound)):
                # An iterator/context object is an instance of
                # object and of no builtin value type.
                # A plain object() stands in for the marker:
                # instance of object, of no builtin value type.
                # A metaclass hook still owns its own result.
                kind, known, result = self._type_check_result(
                    types, object(), True, False)
                return (True, result) if known \
                    else (False, None)
            kind, known, result = self._type_check_result(
                types, obj, True, False)
            return (True, result) if known else (False, None)
        if name == "type" and len(node.args) == 1 \
                and not node.keywords:
            known, value = self._const_value(node.args[0], env)
            if not known:
                return False, None
            result = self._type_object_of(value)
            return (True, result) if result is not None \
                else (False, None)
        if name == "callable" and len(node.args) == 1 \
                and not node.keywords:
            arg = node.args[0]
            if isinstance(arg, ast.Lambda):
                return True, True
            if isinstance(arg, ast.Name) and arg.id not in env \
                    and (arg.id in self._BUILTIN_NAMES
                         or arg.id in self._builtin_types()
                         or arg.id in self.escape_names
                         or arg.id in self.termination_names
                         or arg.id in self.suppress_names
                         or arg.id in self.nullcontext_names):
                return True, True
            known, value = self._const_value(arg, env)
            if known:
                if isinstance(value, (_ConstIter, _ConstContext,
                                      _ConstExc, _ConstGenericAlias,
                                      _ConstUnion, _ConstGen,
                                      _ConstMemoryView)):
                    return True, False
                return True, self._is_callable_const(value)
            return False, None
        if name in {"getattr", "hasattr"} and not node.keywords \
                and len(node.args) in (2, 3) \
                and (name == "getattr" or len(node.args) == 2):
            known_obj, obj = self._const_value(node.args[0], env)
            known_attr, attr = self._const_value(node.args[1], env)
            if not (known_obj and known_attr
                    and isinstance(attr, str)):
                return False, None
            try:
                result = getattr(self._copy_const(obj), attr)
            except AttributeError:
                if name == "hasattr":
                    return True, False
                if len(node.args) == 3:
                    return self._const_value(node.args[2], env)
                return False, None
            except Exception:
                return False, None
            if name == "hasattr":
                return True, True
            if callable(result) and not isinstance(result, type):
                source = node.args[0].id if isinstance(
                    node.args[0], ast.Name) else None
                return True, _ConstBound(obj, attr, source)
            return (True, result) if self._const_storable(
                result) else (False, None)
        if name == "id" and len(node.args) == 1 \
                and not node.keywords:
            return False, None  # truth-only; see _const_truth
        if name == "super" and not node.keywords:
            if len(node.args) == 2:
                known_cls, cls_value = self._const_value(
                    node.args[0], env)
                known_obj, obj_value = self._const_value(
                    node.args[1], env)
                if known_cls and known_obj and isinstance(
                        cls_value, (_ConstClass, type)):
                    return True, _ConstSuper(
                        cls_value, obj_value, token=id(node))
            if len(node.args) == 1:
                # Unbound super(C): __thisclass__ is C,
                # __self__ is None, every other attribute
                # raises AttributeError.
                known_cls, cls_value = self._const_value(
                    node.args[0], env)
                if known_cls and isinstance(
                        cls_value, (_ConstClass, type)):
                    return True, _ConstSuper(
                        cls_value, None, token=id(node))
            return False, None
        if name in {"anext", "__build_class__"}:
            return False, None  # result unproven; raise proof owns
        return None

    def _const_value(self, node: ast.AST,
                     env: dict[str, Any] | None = None,
                     ) -> tuple[bool, Any]:
        """(known?, value) for a side-effect-free constant expr.

        Literal arithmetic/comparison, const-env names, safe
        builtin calls on const args, and const subscript /
        attribute reads are folded, with size guards so a
        hostile ``10 ** 10 ** 10`` test cannot make the guard
        itself hang. Anything else is unknown, never a guessed
        truth value. A deterministic raise (``1 / 0``) is also
        unknown here; ``_deterministic_raise`` owns that proof.
        """
        if isinstance(node, ast.Constant):
            if node.value is Ellipsis or isinstance(
                    node.value, (str, bytes, int, float, complex,
                                 bool, type(None))):
                return True, node.value
            return False, None
        if isinstance(node, ast.Name):
            if env is not None:
                known, value = self._get_const(env, node.id)
                if known:
                    return True, value
                if node.id not in env:
                    # An unshadowed builtin type name is a const
                    # type object: x = int, isinstance(1, x),
                    # type(1) is int all fold through it.
                    types = self._builtin_types()
                    if node.id in types:
                        return True, types[node.id]
                    if node.id == "Ellipsis":
                        return True, Ellipsis
                    if node.id == "NotImplemented":
                        return True, NotImplemented
                    if node.id in self._BUILTIN_NAMES and \
                            node.id not in self.escape_names and \
                            node.id not in \
                            self.termination_names:
                        # f = len / f = next: a captured
                        # builtin, probed like the direct call.
                        return True, _ConstBound(
                            builtin=node.id)
            return False, None
        if isinstance(node, ast.Lambda):
            return True, self._function_marker(node, env)
        if isinstance(node, ast.NamedExpr):
            return self._const_value(node.value, env)
        if isinstance(node, ast.Starred):
            return self._const_value(node.value, env)
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            values = []
            for elt in node.elts:
                if isinstance(elt, ast.Starred):
                    known, value = self._const_value(elt.value, env)
                    if not known or not isinstance(
                            value, (list, tuple, str, bytes, dict,
                                    set, frozenset, range,
                                    _ConstMappingProxy)):
                        return False, None
                    values.extend(value.mapping if isinstance(
                        value, _ConstMappingProxy) else value)
                    continue
                known, value = self._const_value(elt, env)
                if not known:
                    return False, None
                values.append(value)
            if isinstance(node, ast.Set) and \
                    self._insertion_collision_raise(
                        values) is not None:
                return False, None  # hash/collision raises
            try:
                if isinstance(node, ast.Tuple):
                    result: Any = tuple(values)
                elif isinstance(node, ast.Set):
                    result = set(values)
                else:
                    result = values
            except TypeError:
                return False, None
            return (True, result) if self._const_storable(
                result) else (False, None)
        if isinstance(node, ast.Dict):
            result_dict: dict[Any, Any] = {}
            for key_node, value_node in zip(node.keys, node.values):
                if key_node is None:  # {**unpacking}
                    known, value = self._const_value(
                        value_node, env)
                    if known and isinstance(
                            value, _ConstMappingProxy):
                        value = value.mapping
                    if not known or not isinstance(value, dict):
                        return False, None
                    prior = list(result_dict)
                    for unpack_key in value:
                        if self._collision_eq_raise(
                                prior, unpack_key) is not None:
                            return False, None
                        prior.append(unpack_key)
                    result_dict.update(self._copy_const(value))
                    continue
                known_key, key = self._const_value(key_node, env)
                known_val, value = self._const_value(
                    value_node, env)
                if not (known_key and known_val):
                    return False, None
                if self._hash_raise(key) is not None or \
                        self._collision_eq_raise(
                            list(result_dict),
                            key) is not None:
                    return False, None  # hash/collision raises
                try:
                    result_dict[key] = value
                except TypeError:
                    return False, None
            return (True, result_dict) if self._const_storable(
                result_dict) else (False, None)
        if isinstance(node, ast.Slice):
            bounds = []
            for bound in (node.lower, node.upper, node.step):
                if bound is None:
                    bounds.append(None)
                    continue
                known, value = self._const_value(bound, env)
                if not known:
                    return False, None
                bounds.append(value)
            return True, slice(*bounds)
        if isinstance(node, ast.UnaryOp):
            known, value = self._const_value(node.operand, env)
            if not known:
                return False, None
            if isinstance(node.op, ast.Not):
                truth = self._truth_of_value(value)
                return (True, not truth) if truth is not None \
                    else (False, None)
            try:
                if isinstance(node.op, ast.USub):
                    result = -value
                elif isinstance(node.op, ast.UAdd):
                    result = +value
                elif isinstance(node.op, ast.Invert):
                    result = ~value
                else:
                    return False, None
            except TypeError:
                return False, None
            return (True, result) if self._const_storable(
                result) else (False, None)
        if isinstance(node, ast.BoolOp):
            result = None
            for index, value_node in enumerate(node.values):
                known, result = self._const_value(value_node, env)
                if not known:
                    return False, None
                if index == len(node.values) - 1:
                    return True, result
                truth = self._truth_of_value(result)
                if truth is None:
                    return False, None
                if isinstance(node.op, ast.And) and not truth:
                    return True, result
                if isinstance(node.op, ast.Or) and truth:
                    return True, result
            return True, result
        if isinstance(node, ast.BinOp):
            known_left, left = self._const_value(node.left, env)
            known_right, right = self._const_value(node.right, env)
            if not (known_left and known_right):
                return False, None
            if isinstance(node.op, ast.BitOr) and all(
                    isinstance(part, (type, _ConstGenericAlias,
                                      _ConstUnion, _ConstTypeAlias,
                                      _ConstClass))
                    for part in (left, right)):
                _kind, handled = self._union_binop_raise(
                    left, right)
                if handled:
                    return False, None
                parts: list[Any] = []
                for part in (left, right):
                    if isinstance(part, _ConstUnion):
                        parts.extend(part.parts)
                    else:
                        parts.append(part)
                return True, _ConstUnion(tuple(parts))
            if self._binop_refused(node.op, left, right):
                return False, None
            if self._binop_collision_raise(
                    node.op, left, right) is not None:
                return False, None
            try:
                result = self._apply_binop(
                    node.op, self._copy_const(left),
                    self._copy_const(right))
            except Exception:
                return False, None
            return (True, result) if self._const_storable(
                result) else (False, None)
        if isinstance(node, ast.Compare):
            # ``"x" in kwargs`` for an undeclared x is False
            # (additionalProperties: false); declared is unknown.
            if env is not None and self.declared_keys is not None \
                    and len(node.ops) == 1 and isinstance(
                        node.ops[0], (ast.In, ast.NotIn)) \
                    and isinstance(node.left, ast.Constant) \
                    and isinstance(node.left.value, str) \
                    and self._alias_expr(env, node.comparators[0]) \
                    and node.left.value not in self.declared_keys:
                return True, isinstance(node.ops[0], ast.NotIn)
            operands = [node.left, *node.comparators]
            if len(node.ops) == 1 and isinstance(
                    node.ops[0], (ast.Is, ast.IsNot)):
                identity = self._identity_truth(
                    operands[0], operands[1], env)
                if identity is not None:
                    return True, identity if isinstance(
                        node.ops[0], ast.Is) else not identity
                return False, None
            values = []
            for operand in operands:
                known, value = self._const_value(operand, env)
                if not known:
                    return False, None
                values.append(value)
            try:
                for index, op in enumerate(node.ops):
                    left, right = values[index], values[index + 1]
                    if self._compare_raise(
                            left, right, op) is not None:
                        return False, None
                    # A defined protocol's known return is the
                    # comparison result itself (not coerced).
                    proto = self._compare_result(left, right, op)
                    if proto[0]:
                        outcome_value = proto[1]
                    else:
                        outcome = self._apply_compare(
                            op, self._copy_const(left),
                            self._copy_const(right))
                        if outcome is None:
                            return False, None
                        outcome_value = outcome
                    if len(node.ops) == 1:
                        return (True, outcome_value) if \
                            self._const_storable(outcome_value) \
                            else (False, None)
                    truth = self._truth_of_value(outcome_value)
                    if truth is None:
                        return False, None
                    if not truth:
                        return True, False
            except Exception:
                return False, None
            return True, True
        if isinstance(node, ast.IfExp):
            truth = self._const_truth(node.test, env)
            if truth is None:
                return False, None
            return self._const_value(
                node.body if truth else node.orelse, env)
        if isinstance(node, ast.JoinedStr):
            parts = []
            for value_node in node.values:
                if isinstance(value_node, ast.Constant) \
                        and isinstance(value_node.value, str):
                    parts.append(value_node.value)
                    continue
                if isinstance(value_node, ast.FormattedValue):
                    known, value = self._const_value(
                        value_node.value, env)
                    if not known:
                        return False, None
                    spec = ""
                    if value_node.format_spec is not None:
                        known_spec, spec = self._const_value(
                            value_node.format_spec, env)
                        if not known_spec or not isinstance(
                                spec, str):
                            return False, None
                    if self._format_raise_value(
                            value,
                            value_node.conversion) is not None:
                        return False, None
                    if isinstance(value, _ConstInstance):
                        formatted = self._format_result(
                            value, value_node.conversion)
                        if formatted is None:
                            return False, None
                        text, from_format = formatted
                        try:
                            # A __format__ return already had
                            # the spec; a str/repr fallback
                            # still goes through format().
                            parts.append(
                                text if from_format and not spec
                                or from_format
                                else format(text, spec))
                        except Exception:
                            return False, None
                        continue
                    try:
                        if value_node.conversion == 114:  # !r
                            value = repr(value)
                        elif value_node.conversion == 97:  # !a
                            value = ascii(value)
                        elif value_node.conversion == 115:  # !s
                            value = str(value)
                        parts.append(format(value, spec))
                    except Exception:
                        return False, None
                    continue
                return False, None
            joined = "".join(parts)
            return (True, joined) if len(joined) <= 10000 \
                else (False, None)
        if isinstance(node, ast.Subscript):
            known_value, value = self._const_value(node.value, env)
            known_slice, index = self._const_value(node.slice, env)
            if not (known_value and known_slice):
                return False, None
            if isinstance(value, type) and not isinstance(
                    index, slice):
                # list[int], dict[str, int]: parameterized
                # generic alias (truthy; isinstance raises).
                return True, _ConstGenericAlias(value, index)
            try:
                result = self._copy_const(value)[index]
            except Exception:
                return False, None
            return (True, result) if self._const_storable(
                result) else (False, None)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and env is not None \
                    and node.value.id not in env and \
                    node.value.id in self.builtin_modules:
                if node.attr in self._builtin_types():
                    return True, self._builtin_types()[node.attr]
                if node.attr in self._BUILTIN_NAMES and \
                        node.attr not in self.escape_names:
                    return True, _ConstBound(builtin=node.attr)
                return False, None
            known, value = self._const_value(node.value, env)
            if not known:
                return False, None
            if node.attr == "__class__":
                result = self._type_object_of(value)
                return (True, result) if result is not None \
                    else (False, None)
            if isinstance(value, type):
                getset = self._getset_descriptor(
                    value, node.attr)
                if getset is not None:
                    return True, getset
            if isinstance(value, _ConstBound) and \
                    value.builtin in (
                        "property", "classmethod",
                        "staticmethod"):
                import builtins as _builtins_module
                getset = self._getset_descriptor(
                    getattr(_builtins_module, value.builtin),
                    node.attr)
                if getset is not None:
                    return True, getset
            if isinstance(value, _ConstDictView) and \
                    node.attr == "mapping":
                return True, _ConstMappingProxy(
                    dict(value.mapping))
            if isinstance(value, type) and node.attr in (
                    "__name__", "__qualname__"):
                return True, getattr(value, node.attr)
            if node.attr == "__dict__" and isinstance(
                    value, (_ConstClass, type)):
                proxy = self._mapping_proxy_value(value)
                if proxy is not None:
                    return True, proxy
            if node.attr in {"real", "imag", "numerator",
                             "denominator"} and isinstance(
                    value, (int, float, complex)):
                try:
                    return True, getattr(value, node.attr)
                except Exception:
                    return False, None
            if isinstance(value, _ConstInstance):
                state, result = self._instance_attr(
                    value, node.attr)
                if state == "value":
                    return (True, result) if \
                        self._const_storable(result) else \
                        (False, None)
                return False, None
            if isinstance(value, _ConstClass):
                state, result = self._class_attr(
                    value, node.attr)
                if state == "value":
                    return (True, result) if \
                        self._const_storable(result) else \
                        (False, None)
                return False, None
            if isinstance(value, _ConstFunction):
                if value.kind in ("classmethod",
                                  "staticmethod"):
                    if node.attr == "__func__":
                        return True, self._plain_function(value)
                    if node.attr == "__wrapped__":
                        return True, self._plain_function(value)
                    if node.attr == "__isabstractmethod__":
                        return True, False
                    if node.attr == "__get__":
                        return True, _ConstBound(
                            value, "__get__")
                    if node.attr in value.attrs:
                        return True, value.attrs[node.attr]
                    if node.attr in ("__name__",
                                     "__qualname__"):
                        return True, value.name
                    return False, None
                if node.attr == "__get__":
                    return True, _ConstBound(value, "__get__")
                if node.attr in value.attrs:
                    return True, value.attrs[node.attr]
                if node.attr in ("__name__", "__qualname__"):
                    return True, value.name
                if node.attr == "__call__":
                    return True, _ConstBound(value, "__call__")
                if node.attr == "__code__":
                    positional_count = len(
                        value.param_names) - len(value.kwonly)
                    return True, _ConstCode(
                        value.name,
                        positional_count,
                        len(value.kwonly),
                        value.closure_count,
                        value.param_names,
                        token=value.token,
                        posonly_count=value.posonly_count,
                        kwonly_names=value.param_names[
                            positional_count:],
                        has_vararg=value.max_args is None,
                        has_kwarg=value.has_kwargs,
                        raise_kind=value.raise_kind,
                        return_known=value.return_known,
                        return_value=value.return_value,
                        identity_arg=value.identity_arg)
                if node.attr == "__type_params__":
                    return True, tuple(value.type_params)
                if node.attr == "__closure__":
                    return True, tuple(
                        _ConstUnknown()
                        for _ in range(value.closure_count)) \
                        if value.closure_count else None
                return False, None
            if isinstance(value, _ConstDescriptor):
                if node.attr == "__func__":
                    return True, value.wrapped
                if node.attr == "__get__":
                    return True, _ConstBound(value, "__get__")
                if node.attr == "__isabstractmethod__":
                    return True, False
                return False, None
            if isinstance(value, _ConstMemberDescriptor):
                if node.attr in ("__get__", "__set__",
                                 "__delete__"):
                    return True, _ConstBound(value, node.attr)
                if node.attr == "__name__":
                    return True, value.attr
                if node.attr == "__objclass__":
                    return True, value.cls
                return False, None
            if isinstance(value, _ConstGetSetDescriptor):
                if node.attr in ("__get__", "__set__",
                                 "__delete__"):
                    return True, _ConstBound(value, node.attr)
                if node.attr == "__name__":
                    return True, value.attr
                if node.attr == "__objclass__":
                    return True, value.owner
                return False, None
            if isinstance(value, _ConstBoundDescriptor):
                if node.attr == "__func__":
                    return True, value.wrapped
                if node.attr == "__self__":
                    return True, value.receiver
                if node.attr == "__get__":
                    return True, _ConstBound(value, "__get__")
                if node.attr in ("__name__", "__qualname__"):
                    wrapped = value.wrapped
                    return True, getattr(
                        wrapped, "name", node.attr)
                return False, None
            if isinstance(value, _ConstBound):
                if value.builtin is None and \
                        node.attr == "__get__":
                    # str.join.__get__ is the descriptor's own
                    # __get__: calling it binds the receiver
                    # (str.join.__get__('a')() then probes join
                    # arity). A bound builtin method's __get__
                    # returns itself instead.
                    try:
                        descriptor = getattr(
                            self._copy_const(value.obj),
                            value.attr)
                    except Exception:
                        descriptor = None
                    if descriptor is not None:
                        kind_name = type(descriptor).__name__
                        if kind_name in (
                                "method_descriptor",
                                "wrapper_descriptor",
                                "getset_descriptor",
                                "member_descriptor"):
                            return True, _ConstBound(
                                value, "__get__")
                        if kind_name in (
                                "builtin_function_or_method",
                                "method-wrapper"):
                            return True, value
                # A bound defined method unwraps: __func__ is
                # the plain function (call arity then counts
                # the receiver), __self__ the receiver.
                if value.builtin is None and node.attr in (
                        "__func__", "__self__", "__name__",
                        "__qualname__", "__get__"):
                    obj = value.obj
                    method = None
                    if isinstance(obj, _ConstInstance):
                        where, found = self._method_lookup(
                            obj.cls, value.attr)
                        if where == "method":
                            method = found
                    elif isinstance(obj, _ConstClass):
                        where, found = self._method_lookup(
                            obj, value.attr)
                        if where == "method":
                            method = found
                    if method is not None:
                        if node.attr == "__func__":
                            return True, method
                        if node.attr == "__self__":
                            return True, obj
                        if node.attr == "__get__":
                            return True, _ConstBound(
                                value, "__get__")
                        return True, value.attr
                return False, None
            if isinstance(value, _ConstSuper):
                state, result = self._super_attr(
                    value, node.attr)
                if state == "value":
                    return (True, result) if \
                        self._const_storable(result) else \
                        (False, None)
                return False, None
            if isinstance(value, _ConstTypeAlias):
                if node.attr == "__name__":
                    return True, value.name
                if node.attr == "__type_params__":
                    return True, tuple(value.type_params)
                if node.attr == "__value__":
                    if value.value_node is None:
                        return False, None
                    return self._const_value(
                        value.value_node, {})
                return False, None
            if isinstance(value, _ConstTypeParam):
                if node.attr == "__name__":
                    return True, value.name
                if node.attr == "__bound__":
                    if value.bound_node is None:
                        return True, None
                    return self._const_value(
                        value.bound_node, {})
                if node.attr == "__default__":
                    if value.default_node is None:
                        return True, None
                    return self._const_value(
                        value.default_node, {})
                if node.attr == "__constraints__":
                    if value.constraints_node is None:
                        return True, ()
                    return self._const_value(
                        value.constraints_node, {})
                return False, None
            if isinstance(value, _ConstCode):
                if node.attr == "co_name":
                    return (True, value.name) \
                        if value.name is not None \
                        else (False, None)
                if node.attr == "co_argcount":
                    return True, value.argcount
                if node.attr == "co_kwonlyargcount":
                    return True, value.kwonly_count
                if node.attr == "replace":
                    source = node.value.id if isinstance(
                        node.value, ast.Name) else None
                    return True, _ConstBound(
                        value, "replace", source)
                return False, None
            if isinstance(value, _ConstProperty):
                if node.attr in ("setter", "getter",
                                 "deleter", "__get__"):
                    return True, _ConstBound(value, node.attr)
                accessor = {"fget": value.fget,
                            "fset": value.fset,
                            "fdel": value.fdel}.get(node.attr)
                if accessor is not None:
                    return True, accessor
                return False, None
            if isinstance(value, _ConstExc):
                if node.attr == "__traceback__":
                    return True, _ConstTraceback() \
                        if value.raised else None
                if node.attr == "args" and \
                        value.args is not None:
                    return True, value.args
                if node.attr == "__notes__":
                    return True, []
                if node.attr in ("with_traceback", "add_note"):
                    source = node.value.id if isinstance(
                        node.value, ast.Name) else None
                    return True, _ConstBound(
                        value, node.attr, source)
                return False, None
            if isinstance(value, _ConstTraceback):
                if node.attr == "tb_frame":
                    return True, _ConstFrame()
                return False, None
            if isinstance(value, _ConstFrame):
                if node.attr == "f_code":
                    return True, _ConstCode(
                        name=None, unknown=True)
                if node.attr == "clear":
                    return True, _ConstBound(value, "clear")
                return False, None
            if isinstance(value, _ConstUnknown):
                return False, None
            if isinstance(value, _ConstGen) and node.attr in (
                    "__next__", "send", "throw", "close"):
                source = node.value.id if isinstance(
                    node.value, ast.Name) else None
                return True, _ConstBound(value, node.attr, source)
            # A method attribute is a bound callable const:
            # f = [].append / m = int.from_bytes / f = a.pop.
            # Data attributes already folded above; anything
            # else callable captures, the rest is unknown.
            try:
                result = getattr(self._copy_const(value),
                                 node.attr)
            except Exception:
                return False, None
            if callable(result):
                source = node.value.id if isinstance(
                    node.value, ast.Name) else None
                return True, _ConstBound(value, node.attr, source)
            return (True, result) if self._const_storable(
                result) else (False, None)
        if isinstance(node, ast.GeneratorExp):
            if env is None:
                return False, None
            items = self._comp_items(node, env)
            return True, _ConstGen(
                items, token=id(node), source_node=node,
                source_env=dict(env))
        if isinstance(node, (ast.ListComp, ast.SetComp,
                             ast.DictComp)):
            # Eager comprehension result folds when every
            # stage is provable, so a later subscript/len/
            # unpack sees the filtered size:
            # x = [v for v in [1, 2] if v < 2]; x[1] raises.
            if env is None:
                return False, None
            items = self._comp_items(
                node, env, pairs=isinstance(node, ast.DictComp))
            if items is None:
                return False, None
            try:
                if isinstance(node, ast.ListComp):
                    return True, list(items)
                if isinstance(node, ast.SetComp):
                    return True, set(
                        self._copy_const(item) for item in items)
                return True, {
                    self._copy_const(key): value
                    for key, value in items}
            except Exception:
                return False, None
        if isinstance(node, ast.Call):
            if id(node) in self._call_results:
                return True, self._call_results[id(node)]
            special = self._const_call_special(node, env)
            if special is not None:
                return special
            # kwargs.get("undeclared"[, default]) folds.
            if env is not None \
                    and self.declared_keys is not None \
                    and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "get" \
                    and self._alias_expr(env, node.func.value) \
                    and node.args and isinstance(
                        node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str) \
                    and node.args[0].value \
                    not in self.declared_keys:
                if len(node.args) >= 2:
                    return self._const_value(node.args[1], env)
                for keyword in node.keywords:
                    if keyword.arg == "default":
                        return self._const_value(
                            keyword.value, env)
                return True, None
            if isinstance(node.func, ast.Name) \
                    and node.func.id == "vars" and env is not None \
                    and node.func.id not in env \
                    and len(node.args) == 1 and not node.keywords:
                known_arg, arg_value = self._const_value(
                    node.args[0], env)
                if known_arg:
                    proxy = self._mapping_proxy_value(arg_value)
                    if proxy is not None:
                        return True, proxy
            if isinstance(node.func, ast.Name) \
                    and node.func.id == "type" and env is not None \
                    and node.func.id not in env:
                marker = self._type_call_marker(node, env)
                if marker is not None:
                    return True, marker
            if isinstance(node.func, ast.Name) \
                    and node.func.id in self._SAFE_BUILTINS \
                    and (env is None or node.func.id not in env):
                known_args, args, kwargs = self._const_call_args(
                    node, env)
                if not known_args:
                    return False, None
                if node.func.id in {"hash", "repr", "ascii",
                                    "format", "str"} and any(
                        isinstance(arg, (_ConstIter, _ConstContext))
                        for arg in args):
                    # Identity/repr of an iterator or context
                    # manager is not a const proof.
                    return False, None
                try:
                    result = self._safe_builtin_call(
                        node.func.id, args, kwargs)
                except Exception:
                    return False, None
                return (True, result) if self._const_storable(
                    result) else (False, None)
            # type(const)() / bound type name: callee folds to
            # a safe builtin type.
            known_func, func_value = self._const_value(
                node.func, env)
            if known_func and isinstance(func_value, type) \
                    and func_value.__name__ in self._SAFE_BUILTINS \
                    and func_value.__module__ == "builtins":
                known_args, args, kwargs = self._const_call_args(
                    node, env)
                if not known_args:
                    return False, None
                try:
                    result = self._safe_builtin_call(
                        func_value.__name__, args, kwargs)
                except Exception:
                    return False, None
                return (True, result) if self._const_storable(
                    result) else (False, None)
            # dict.fromkeys(...) and friends: classmethod fold
            # on a const type receiver.
            if isinstance(node.func, ast.Attribute):
                known_recv, recv = self._const_value(
                    node.func.value, env)
                if known_recv and isinstance(recv, type) and \
                        (recv.__name__, node.func.attr) in (
                            ("dict", "fromkeys"),
                            ("float", "fromhex"),
                            ("int", "from_bytes"),
                            ("bytes", "fromhex"),
                            ("bytearray", "fromhex"),
                            ("str", "maketrans")):
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if not known_args:
                        return False, None
                    try:
                        result = getattr(recv, node.func.attr)(
                            *[self._copy_const(arg)
                              for arg in args],
                            **{key: self._copy_const(item)
                               for key, item in kwargs.items()})
                    except Exception:
                        return False, None
                    return (True, result) if self._const_storable(
                        result) else (False, None)
            # d.keys()/values()/items(): a dict-view const.
            if isinstance(node.func, ast.Attribute) and \
                    node.func.attr in {"keys", "values",
                                       "items"} and \
                    not node.args and not node.keywords:
                known_recv, recv = self._const_value(
                    node.func.value, env)
                if known_recv and isinstance(
                        recv, (dict, _ConstMappingProxy)):
                    mapping = recv if isinstance(recv, dict) \
                        else recv.mapping
                    return True, _ConstDictView(
                        node.func.attr, dict(mapping))
            # Bound exception type: f = ValueError; f(len).
            known_exc, exc_value = self._const_value(
                node.func, env)
            if known_exc and isinstance(exc_value, type) and \
                    issubclass(exc_value, BaseException) and \
                    not node.keywords:
                known_args, args, _kwargs = \
                    self._const_call_args(node, env)
                return True, _ConstExc(
                    exc_value.__name__,
                    tuple(args) if known_args else None)
            # Defined function / class / instance call folds.
            known_func3, func_value3 = self._const_value(
                node.func, env)
            if known_func3 and env is not None and isinstance(
                    func_value3, (_ConstFunction, _ConstClass,
                                  _ConstInstance)):
                known_args, args, kwargs = \
                    self._const_call_args(node, env)
                count, kwarg_names = self._call_arg_shape(
                    node, env)
                if isinstance(func_value3, _ConstFunction):
                    if count is not None and \
                            self._function_call_raise(
                                func_value3, count,
                                kwarg_names) is not None:
                        return False, None
                    if known_args:
                        known_result, result = \
                            self._function_call_result(
                                func_value3, args)
                        if known_result:
                            return (True, result) if \
                                self._const_storable(result) \
                                else (False, None)
                    return False, None
                if isinstance(func_value3, _ConstClass):
                    kind, result, unknown = \
                        self._class_instantiation(
                            func_value3,
                            args if known_args else None,
                            kwargs if known_args else None,
                            arg_count=count,
                            kwarg_names=kwarg_names,
                            token=id(node))
                    if kind is not None or unknown or \
                            result is None:
                        return False, None
                    return (True, result) if \
                        self._const_storable(result) else \
                        (False, None)
                kind, result, unknown = self._instance_call(
                    func_value3,
                    args if known_args else None,
                    kwargs if known_args else None,
                    arg_count=count,
                    kwarg_names=kwarg_names)
                if kind is not None or unknown:
                    return False, None
                return (True, result) if \
                    self._const_storable(result) else \
                    (False, None)
            # fn.__code__.replace(co_argcount=0): a code const
            # with the replaced signature facts, so assigning
            # it back and calling judges the new arity. A
            # replace touching the body (co_code/co_consts/
            # flags/freevars) makes the code unproven.
            known_replace_func, replace_func = \
                self._const_value(node.func, env)
            if known_replace_func and isinstance(
                    replace_func, _ConstBound) and \
                    replace_func.attr == "replace" and \
                    isinstance(replace_func.obj, _ConstCode) \
                    and not node.args and env is not None:
                code = replace_func.obj
                if code.unknown:
                    return False, None
                if self._code_replace_raise(
                        code, node, env) is not None:
                    return False, None
                known_kw, _a, kwargs = \
                    self._const_call_args(node, env)
                if not known_kw:
                    return False, None
                if set(kwargs) & {"co_code", "co_consts",
                                  "co_names", "co_flags",
                                  "co_freevars",
                                  "co_cellvars"}:
                    return True, _ConstCode(
                        name=None, unknown=True)
                argcount = kwargs.get(
                    "co_argcount", code.argcount)
                posonly = kwargs.get(
                    "co_posonlyargcount", code.posonly_count)
                kwonly_count = kwargs.get(
                    "co_kwonlyargcount", code.kwonly_count)
                param_names = code.param_names
                kwonly_names = code.kwonly_names
                varnames = kwargs.get("co_varnames")
                if isinstance(varnames, tuple) and all(
                        isinstance(item, str)
                        for item in varnames):
                    param_names = varnames[
                        :argcount + kwonly_count]
                    kwonly_names = varnames[
                        argcount:argcount + kwonly_count]
                elif "co_varnames" in kwargs:
                    return True, _ConstCode(
                        name=None, unknown=True)
                elif kwonly_count != code.kwonly_count:
                    kwonly_names = code.kwonly_names[
                        :kwonly_count]
                return True, _ConstCode(
                    kwargs.get("co_name", code.name),
                    argcount, kwonly_count,
                    code.closure_count, param_names,
                    posonly_count=posonly,
                    kwonly_names=kwonly_names,
                    has_vararg=code.has_vararg,
                    has_kwarg=code.has_kwarg,
                    raise_kind=code.raise_kind,
                    return_known=code.return_known,
                    return_value=code.return_value,
                    identity_arg=code.identity_arg)
            # Bound callable / defined class / generator
            # protocol result folds by probing the twin.
            known_func2, func_value2 = self._const_value(
                node.func, env)
            if known_func2 and isinstance(
                    func_value2, _ConstBound) and env is not None:
                if func_value2.builtin is not None:
                    if isinstance(node.func, ast.Name) and \
                            node.func.id == func_value2.builtin \
                            and node.func.id not in env:
                        return False, None
                    fake = ast.Call(
                        func=ast.Name(id=func_value2.builtin,
                                      ctx=ast.Load()),
                        args=node.args, keywords=node.keywords)
                    replay_env = dict(env)
                    replay_env.pop(func_value2.builtin, None)
                    replay_env.pop(self._const_key(
                        func_value2.builtin), None)
                    return self._const_value(fake, replay_env)
                known_obj, obj = self._resolve_bound_obj(
                    func_value2, env)
                if not known_obj:
                    return False, None
                if isinstance(obj, dict) and func_value2.attr in {
                        "get", "pop", "setdefault"}:
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if known_args and not kwargs:
                        result = self._dict_default_result(
                            obj, func_value2.attr, args)
                        if result is not None:
                            return result
                    return False, None
                if obj is dict and func_value2.attr in {
                        "get", "pop", "setdefault"}:
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if known_args and not kwargs and args \
                            and isinstance(args[0], dict):
                        result = self._dict_default_result(
                            args[0], func_value2.attr, args[1:])
                        if result is not None:
                            return result
                    return False, None
                if obj is object and \
                        func_value2.attr == "__new__":
                    # object.__new__(C): an instance that never
                    # ran __init__ (init-set / slot attributes
                    # are unset); a builtin-base class is unsafe
                    # and raises TypeError instead.
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if known_args and args and isinstance(
                            args[0], _ConstClass):
                        target = args[0]
                        stack = [target]
                        seen_ids: set[int] = set()
                        unsafe = False
                        while stack:
                            current = stack.pop()
                            if id(current) in seen_ids:
                                continue
                            seen_ids.add(id(current))
                            for base in current.bases:
                                if isinstance(base, _ConstClass):
                                    stack.append(base)
                                elif isinstance(base, type) and \
                                        base is not object:
                                    unsafe = True
                        if unsafe:
                            return False, None
                        return True, _ConstInstance(
                            target, {},
                            token=id(node),
                            complete=target.complete)
                    return False, None
                if isinstance(obj, _ConstClass) \
                        and func_value2.attr == "__new__":
                    # C.__new__(C): an instance that never ran
                    # __init__; type(...)() then probes __init__.
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if known_args and not kwargs and args \
                            and isinstance(args[0], _ConstClass):
                        target = args[0]
                        return True, _ConstInstance(
                            target, {}, token=id(node),
                            complete=target.complete)
                    return False, None
                if func_value2.attr == "__get__":
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if not known_args or kwargs or \
                            not 1 <= len(args) <= 2:
                        return False, None
                    receiver = args[0]
                    if isinstance(obj, _ConstFunction):
                        if receiver is None:
                            return True, obj
                        return True, _ConstBoundDescriptor(
                            obj, receiver, token=id(node))
                    if isinstance(obj, _ConstDescriptor):
                        return True, self._descriptor_access(
                            obj, receiver)
                    if isinstance(obj, _ConstBound) and \
                            obj.builtin is None:
                        # str.join.__get__('a') binds join to
                        # 'a'; __get__(None) is the descriptor;
                        # a wrong-type receiver raises (the
                        # raise proof owns the kind).
                        if receiver is None:
                            # __get__(None) without an owner
                            # raises TypeError; with one it is
                            # the descriptor itself.
                            return (True, obj) if len(args) == 2 \
                                else (False, None)
                        try:
                            descriptor = getattr(
                                self._copy_const(obj.obj),
                                obj.attr)
                            descriptor.__get__(
                                self._copy_const(receiver))
                        except Exception:
                            return False, None
                        return True, _ConstBound(
                            receiver, obj.attr)
                    if isinstance(obj, _ConstBoundDescriptor):
                        return True, obj
                    if isinstance(obj, _ConstMemberDescriptor):
                        if receiver is None:
                            return True, obj
                        if isinstance(receiver, _ConstInstance)                                 and obj.attr in receiver.attrs:
                            return True, receiver.attrs[obj.attr]
                        return False, None
                    if isinstance(obj, _ConstProperty):
                        if receiver is None:
                            return True, obj
                        if isinstance(obj.fget,
                                      _ConstFunction):
                            kind = \
                                self._function_call_raise(
                                    obj.fget, 0, set(),
                                    bound_args=1)
                            if kind is not None:
                                return False, None
                            known_result, result = \
                                self._function_call_result(
                                    obj.fget, [receiver])
                            return (True, result) \
                                if known_result else \
                                (False, None)
                        return False, None
                    return False, None
                if isinstance(obj, _ConstMemberDescriptor)                         and func_value2.attr in (
                            "__set__", "__delete__"):
                    return True, None
                if isinstance(obj, _ConstGen):
                    if func_value2.attr == "close":
                        return True, None
                    if func_value2.attr in ("__next__", "send") \
                            and obj.items:
                        return True, obj.items[0]
                    return False, None
                known_args, args, kwargs = \
                    self._const_call_args(node, env)
                if not known_args:
                    return False, None
                if func_value2.attr in {
                        "join", "extend", "update",
                        "intersection_update",
                        "difference_update",
                        "symmetric_difference_update"} and any(
                        self._defined_iter_unknown(arg)
                        for arg in args):
                    return False, None  # twin may not end
                try:
                    method = getattr(
                        self._copy_const(obj), func_value2.attr)
                    result = method(
                        *[self._copy_const(arg) for arg in args],
                        **{key: self._copy_const(item)
                           for key, item in kwargs.items()})
                except Exception:
                    return False, None
                return (True, result) if self._const_storable(
                    result) else (False, None)
            # Method call on an immutable const: "".join([]),
            # "a".upper(), (1).bit_length() and friends.
            if isinstance(node.func, ast.Attribute):
                known, value = self._const_value(
                    node.func.value, env)
                if known and isinstance(value, dict) \
                        and node.func.attr in {
                            "get", "pop", "setdefault"}:
                    # The default is returned as-is when the
                    # key is absent: a bound callable default
                    # ({}.get("k", len)) must keep its marker,
                    # not fold to the real builtin.
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if known_args and not kwargs:
                        result = self._dict_default_result(
                            value, node.func.attr, args)
                        if result is not None:
                            return result
                    return False, None
                if known and isinstance(
                        value, (str, bytes, tuple, frozenset,
                                int, float, bool, complex, list,
                                dict, set, bytearray)):
                    # Mutating methods fold on a copy too: the
                    # result is proven (d.pop("a")), and the
                    # walk clears the mutable const afterwards
                    # and caches this result for the truth fold.
                    known_args, args, kwargs = \
                        self._const_call_args(node, env)
                    if not known_args:
                        return False, None
                    if node.func.attr in {
                            "join", "extend", "update",
                            "intersection_update",
                            "difference_update",
                            "symmetric_difference_update"} and any(
                            self._defined_iter_unknown(arg)
                            for arg in args):
                        return False, None  # twin may not end
                    try:
                        method = getattr(
                            self._copy_const(value), node.func.attr)
                        result = method(
                            *[self._copy_const(arg)
                              for arg in args],
                            **{key: self._copy_const(item)
                               for key, item in kwargs.items()})
                    except Exception:
                        return False, None
                    return (True, result) if self._const_storable(
                        result) else (False, None)
            return False, None
        return False, None

    def _huge_binop_raise(self, op: ast.operator,
                          left: Any, right: Any) -> str | None:
        """Provable resource-bound raises the oversize fold
        refusal must not mask: sequence repeat past
        ``sys.maxsize`` (OverflowError), ``1 << 2**63`` and
        ``2 ** 2**63`` (MemoryError: the result cannot fit
        in memory whatever the machine). A defined protocol
        on either side owns the operation instead."""
        dunders = {ast.Mult: ("__mul__", "__rmul__"),
                   ast.LShift: ("__lshift__", "__rlshift__"),
                   ast.Pow: ("__pow__", "__rpow__")}.get(
                       type(op))
        if dunders is None:
            return None
        for side, dunder in ((left, dunders[0]),
                             (right, dunders[1])):
            if isinstance(side, (_ConstInstance,
                                 _ConstClass)):
                _k, _known, _r, state = \
                    self._operand_protocol(side, dunder)
                if state in ("method", "namespace",
                             "unknown"):
                    return None
        def plain_int(value: Any) -> int | None:
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, int):
                return value
            if isinstance(value, _ConstInstance) and \
                    isinstance(value.base_value, int) and \
                    not isinstance(value.base_value, bool):
                return value.base_value
            return None
        if isinstance(op, ast.Mult):
            for seq, count in ((left, right), (right, left)):
                base = seq.base_value if isinstance(
                    seq, _ConstInstance) else seq
                n = plain_int(count)
                if isinstance(base, (str, bytes, bytearray,
                                     list, tuple)) and \
                        n is not None and n > 0:
                    if n > sys.maxsize:
                        return "OverflowError"
                    limit = sys.maxsize // 8 if isinstance(
                        base, (list, tuple)) else sys.maxsize
                    if len(base) and len(base) > limit // n:
                        return "OverflowError"
            return None
        left_int = plain_int(left)
        right_int = plain_int(right)
        if left_int is None or right_int is None:
            return None
        if isinstance(op, ast.LShift):
            if left_int != 0 and right_int > sys.maxsize:
                return "MemoryError"
            return None
        # Pow
        if abs(left_int) >= 2 and \
                right_int > sys.maxsize // 8:
            return "MemoryError"
        return None

    @staticmethod
    def _binop_refused(op: ast.operator, left: Any,
                       right: Any) -> bool:
        """Folds that could allocate or compute hugely are
        refused (unknown), never attempted. A fold that would
        raise cheaply is never refused: ``1 << 1.5``,
        ``2 ** 'a'`` and ``2.0 ** 10000`` (OverflowError) must
        probe, or the oversize guard masks the type error."""
        if isinstance(op, ast.Pow):
            if isinstance(left, bool) or isinstance(right, bool):
                return False
            if isinstance(left, int) and isinstance(right, int):
                if right < 0:
                    return False  # float result / ZeroDivision
                if abs(left) <= 1:
                    return False
                # Result bits ~ right * log2(|left|).
                return right * max(1, abs(left).bit_length()) \
                    > 100000
            return False  # float/complex/type-error: cheap
        if isinstance(op, (ast.LShift, ast.RShift)):
            if not isinstance(left, int) or not isinstance(
                    right, int):
                return False  # TypeError probes cheaply
            if right < 0 or left == 0:
                return False
            if isinstance(op, ast.RShift):
                return False
            return right > 100000
        if isinstance(op, ast.Mult):
            for seq, count in ((left, right), (right, left)):
                if isinstance(seq, (str, bytes, bytearray,
                                    list, tuple)) \
                        and isinstance(count, int) \
                        and len(seq) * max(count, 0) > 10000:
                    return True
        if isinstance(op, ast.Add) and isinstance(
                left, (str, bytes, bytearray, list, tuple)) \
                and isinstance(
                    right, (str, bytes, bytearray, list, tuple)) \
                and len(left) + len(right) > 10000:
            return True
        return False

    @staticmethod
    def _apply_binop(op: ast.operator, left: Any,
                     right: Any) -> Any:
        ops = {
            ast.Add: lambda: left + right,
            ast.Sub: lambda: left - right,
            ast.Mult: lambda: left * right,
            ast.Div: lambda: left / right,
            ast.FloorDiv: lambda: left // right,
            ast.Mod: lambda: left % right,
            ast.Pow: lambda: left ** right,
            ast.BitOr: lambda: left | right,
            ast.BitAnd: lambda: left & right,
            ast.BitXor: lambda: left ^ right,
            ast.LShift: lambda: left << right,
            ast.RShift: lambda: left >> right,
            ast.MatMult: lambda: left @ right,
        }
        fold = ops.get(type(op))
        if fold is None:
            raise TypeError("unknown operator")
        return fold()

    @staticmethod
    def _apply_compare(op: ast.cmpop, left: Any,
                       right: Any) -> bool | None:
        if isinstance(op, (ast.Is, ast.IsNot)):
            # Singleton/type identity and distinct-value
            # non-identity are provable from values alone;
            # equal non-singleton values may or may not be the
            # same object (1 is 1, "a" is "a"), so unknown.
            if left is None or right is None or isinstance(
                    left, bool) or isinstance(right, bool) \
                    or left is Ellipsis or right is Ellipsis \
                    or isinstance(left, type) \
                    or isinstance(right, type):
                outcome = left is right
            elif type(left) is not type(right):
                outcome = False
            elif isinstance(left, (_ConstIter, _ConstContext)):
                return None
            else:
                try:
                    if left == left and right == right \
                            and left != right:
                        outcome = False
                    else:
                        return None
                except Exception:
                    return None
            return not outcome if isinstance(
                op, ast.IsNot) else outcome
        if isinstance(left, (_ConstIter, _ConstContext)) or \
                isinstance(right, (_ConstIter, _ConstContext)):
            # Iterator/context equality is identity at runtime,
            # which const values do not prove either way.
            return None
        if isinstance(op, ast.Eq):
            return bool(left == right)
        if isinstance(op, ast.NotEq):
            return bool(left != right)
        if isinstance(op, ast.Lt):
            return bool(left < right)
        if isinstance(op, ast.LtE):
            return bool(left <= right)
        if isinstance(op, ast.Gt):
            return bool(left > right)
        if isinstance(op, ast.GtE):
            return bool(left >= right)
        if isinstance(op, ast.In):
            return bool(left in right)
        if isinstance(op, ast.NotIn):
            return bool(left not in right)
        return None

    @classmethod
    def _walrus_resolved(cls, node: ast.AST) -> ast.AST:
        """Copy of ``node`` with each walrus replaced by a
        load of its target: after the node has been walked,
        the target already holds the walrus value, so truth
        folding must not re-evaluate the walrus expression
        (``while (i := i + 1) < 3`` would double-increment)."""
        import copy as _copy

        class _Resolve(ast.NodeTransformer):
            def visit_NamedExpr(self, item: ast.NamedExpr):
                return ast.Name(id=item.target.id,
                                ctx=ast.Load())
        return _Resolve().visit(_copy.deepcopy(node))

    def _truth_after_walk(
            self, node: ast.AST, env: dict[str, Any],
            ) -> tuple[str | None, bool | None]:
        """(truth-raise kind, truth) for a test/condition
        already walked in ``env`` (walrus bindings applied)."""
        resolved = self._walrus_resolved(node)
        return (self._truth_raise(resolved, env),
                self._const_truth(resolved, env))

    def _const_truth(self, node: ast.AST,
                     env: dict[str, Any] | None = None,
                     ) -> bool | None:
        known, value = self._const_value(node, env)
        if known:
            return self._truth_of_value(value)
        # A non-empty literal container is truthy whatever its
        # elements evaluate to; {**x} alone may be empty.
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return bool(node.elts)
        if isinstance(node, ast.Dict):
            if any(key is not None for key in node.keys):
                return True
            return False if not node.keys else None
        if isinstance(node, ast.JoinedStr):
            if any(isinstance(part, ast.Constant)
                   and part.value for part in node.values):
                return True
            return None
        if isinstance(node, (ast.GeneratorExp, ast.Lambda)):
            return True  # the object itself is always truthy
        if env is not None and isinstance(node, ast.Call):
            # id(x) is a nonzero address; a lazy iterator /
            # context manager object is always truthy; a dict
            # view's truth is its length; getattr with a proven
            # attribute returning a method/type is truthy.
            if isinstance(node.func, ast.Name) \
                    and node.func.id not in env \
                    and node.func.id in (
                        self._LAZY_BUILTINS | {"id"}) \
                    and node.args:
                return True
            if self._suppress_ref(node.func, env) is not None:
                return True
            if isinstance(node.func, ast.Attribute) \
                    and node.func.attr in {
                        "keys", "values", "items"} \
                    and not node.args and not node.keywords:
                known_obj, obj = self._const_value(
                    node.func.value, env)
                if known_obj and isinstance(obj, dict):
                    return bool(obj)
            if isinstance(node.func, ast.Name) \
                    and node.func.id == "getattr" \
                    and node.func.id not in env \
                    and len(node.args) >= 2:
                known_obj, obj = self._const_value(
                    node.args[0], env)
                known_attr, attr = self._const_value(
                    node.args[1], env)
                if known_obj and known_attr and isinstance(
                        attr, str):
                    try:
                        result = getattr(
                            self._copy_const(obj), attr)
                    except Exception:
                        pass
                    else:
                        return bool(result)
        if env is not None and isinstance(node, ast.Attribute):
            # A proven method/type attribute is truthy; a data
            # attribute folds through _const_value above.
            known_obj, obj = self._const_value(node.value, env)
            if known_obj:
                try:
                    result = getattr(
                        self._copy_const(obj), node.attr)
                except Exception:
                    pass
                else:
                    return bool(result)
        return None

    def _is_empty_iter(self, node: ast.AST,
                       env: dict[str, bool]) -> bool:
        """Provably-empty iterable: ``[]``, ``''``, ``range(0)``,
        ``reversed([])``, ``zip([], x)``, ``map(f, [])``..."""
        items = self._iter_items(node, env)
        if items is not None:
            return len(items) == 0
        if self._lazy_structural_empty(node, env):
            return True
        known, value = self._const_value(node, env)
        if known:
            return isinstance(
                value, (list, tuple, set, dict, str, bytes,
                        range, frozenset)) and len(value) == 0
        if isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Name) \
                and node.func.id not in env \
                and not node.args and not node.keywords \
                and node.func.id in {
                    "set", "frozenset", "list", "tuple", "dict",
                    "str", "bytes", "bytearray"}:
            return True  # set(), list(), ... are empty
        if isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Name) \
                and node.func.id == "range" \
                and "range" not in env and not node.keywords:
            args = []
            for arg in node.args:
                known_arg, value_arg = self._const_value(arg, env)
                if not known_arg or not isinstance(value_arg, int) \
                        or isinstance(value_arg, bool):
                    return False
                args.append(value_arg)
            if len(args) == 1:
                start, stop, step = 0, args[0], 1
            elif len(args) == 2:
                start, stop, step = args[0], args[1], 1
            elif len(args) == 3 and args[2] != 0:
                start, stop, step = args
            else:
                return False
            return step > 0 and start >= stop \
                or step < 0 and start <= stop
        return False

    def _is_nonempty_iter(self, node: ast.AST,
                          env: dict[str, bool]) -> bool:
        """Provably-non-empty iterable: ``[1]``, ``'x'``,
        ``range(1)``, ``reversed([1])``, ``zip([1], [2])``...
        A literal container with elements is non-empty whatever
        they evaluate to. ``map``/``filter`` only count when
        their items are provable: an unproven function may
        raise/drop before the first yield."""
        items = self._iter_items(node, env)
        if items is not None:
            return len(items) > 0
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id not in env \
                and not node.keywords:
            if node.func.id in {"iter", "reversed", "enumerate"} \
                    and node.args and self._is_nonempty_iter(
                        node.args[0], env):
                return True
            if node.func.id == "zip" and node.args and all(
                    self._is_nonempty_iter(arg, env)
                    for arg in node.args):
                return True
        known, value = self._const_value(node, env)
        if known:
            return isinstance(
                value, (list, tuple, set, dict, str, bytes,
                        range, frozenset)) and len(value) > 0
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return bool(node.elts)
        if isinstance(node, ast.Dict):
            return any(key is not None for key in node.keys)
        if isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Name) \
                and node.func.id == "range" \
                and "range" not in env and not node.keywords:
            args = []
            for arg in node.args:
                known_arg, value_arg = self._const_value(arg, env)
                if not known_arg or not isinstance(value_arg, int) \
                        or isinstance(value_arg, bool):
                    return False
                args.append(value_arg)
            if len(args) == 1:
                start, stop, step = 0, args[0], 1
            elif len(args) == 2:
                start, stop, step = args[0], args[1], 1
            elif len(args) == 3 and args[2] != 0:
                start, stop, step = args
            else:
                return False
            return step > 0 and start < stop \
                or step < 0 and start > stop
        return False

    # -- defined function / class protocol ----------------------
    def _type_param_markers(self, node: ast.AST) -> tuple:
        markers = []
        for param in getattr(node, "type_params", []) or []:
            bound = getattr(param, "bound", None)
            default = getattr(param, "default_value", None)
            if default is None:
                default = getattr(param, "default", None)
            constraints = None
            if bound is not None and isinstance(
                    bound, ast.Tuple):
                # class C[T: (int, str)]: constraints, and
                # __bound__ is None.
                constraints, bound = bound, None
            markers.append(_ConstTypeParam(
                param.name, bound, default, constraints,
                token=id(param)))
        return tuple(markers)

    def _function_marker(self, node: ast.AST,
                         env: dict[str, Any] | None = None,
                         ) -> _ConstFunction:
        """Provable facts about a nested def/lambda: arity, a
        deterministic body raise, a known/identity return."""
        args = node.args  # type: ignore[attr-defined]
        positional = [*args.posonlyargs, *args.args]
        param_names = tuple(
            a.arg for a in (*positional, *args.kwonlyargs))
        min_args = len(positional) - len(args.defaults)
        max_args = None if args.vararg is not None \
            else len(positional)
        kwonly = frozenset(a.arg for a in args.kwonlyargs)
        kwonly_required = frozenset(
            a.arg for a, default in zip(
                args.kwonlyargs, args.kw_defaults)
            if default is None)
        name = getattr(node, "name", "<lambda>")
        raise_kind: str | None = None
        return_node: Any = None
        return_known = False
        return_value: Any = None
        identity_arg: int | None = None
        inner: dict[str, Any] = {}
        # Defining-scope names are bound (closure/global/
        # class-scope lookup) with unproven values: a body
        # loading one must not prove NameError from the
        # probe's missing enclosing scope. Class vars are
        # included conservatively (a method cannot see
        # them, but masking that NameError is safe).
        if env is not None:
            for key in env:
                if key.startswith(
                        (self._CONST_PREFIX,
                         self._UNBOUND_PREFIX,
                         self._POISON_PREFIX)) or \
                        key in self._BUILTIN_NAMES or \
                        key in self._EXCEPTION_TYPES or \
                        key in ("NotImplemented", "Ellipsis"):
                    continue
                inner[key] = False
                known_env, env_value = self._get_const(env, key)
                if known_env and isinstance(env_value, (
                        _ConstClass, _ConstFunction,
                        _ConstDescriptor, _ConstProperty,
                        tuple, frozenset, str, bytes, range,
                        int, float, complex, bool, type(None))):
                    # Snapshot const so return-value facts
                    # (return B() / return y) resolve; mutable
                    # snapshots stay unproven.
                    self._set_const(inner, key, env_value)
        for global_name in self.known_globals or set():
            if global_name not in self._BUILTIN_NAMES and \
                    global_name not in self._EXCEPTION_TYPES \
                    and global_name not in (
                        "NotImplemented", "Ellipsis"):
                inner.setdefault(global_name, False)
        for param in self._params(args):
            inner[param] = False
        if isinstance(node, ast.Lambda):
            body = node.body
            return_node = body
            if isinstance(body, ast.Name) and positional and \
                    body.id == positional[0].arg:
                identity_arg = 0
            else:
                kind = self._deterministic_raise(body, inner)
                if kind is not None:
                    raise_kind = kind
                else:
                    known, value = self._const_value(body, inner)
                    if known:
                        return_known, return_value = True, value
        else:
            probe = self._probe()
            probe.scope = "function"
            probe.local_names = _bound_names(node) | \
                self._params(args)
            probe.global_names = _declared_names(
                node, ast.Global)
            probe.seen_bound = set(inner)
            body_env = dict(inner)
            exits = probe.walk_block(node.body, body_env)
            raise_exits = {
                e.split(":", 1)[1] for e in exits
                if e.startswith("raise:")}
            if "fall" not in exits and "return" not in exits \
                    and len(raise_exits) == 1 and \
                    not (exits - {f"raise:{next(iter(raise_exits))}"}):
                raise_kind = next(iter(raise_exits))
            stmts = [stmt for stmt in node.body
                     if not (isinstance(stmt, ast.Expr)
                             and isinstance(stmt.value,
                                            ast.Constant))]
            if raise_kind is None:
                if all(isinstance(stmt, ast.Pass)
                       for stmt in stmts):
                    return_known, return_value = True, None
                elif stmts and isinstance(stmts[-1], ast.Return):
                    ret = stmts[-1].value
                    return_node = ret
                    earlier_simple = all(
                        isinstance(stmt, (ast.Pass, ast.Assign,
                                          ast.AnnAssign,
                                          ast.ClassDef,
                                          ast.FunctionDef,
                                          ast.AsyncFunctionDef))
                        or (isinstance(stmt, ast.Delete) and all(
                            isinstance(target, ast.Name)
                            for target in stmt.targets))
                        for stmt in stmts[:-1])
                    if ret is None:
                        if earlier_simple:
                            return_known = True
                            return_value = None
                    elif isinstance(ret, ast.Name) and \
                            positional and \
                            ret.id == positional[0].arg and \
                            earlier_simple:
                        identity_arg = 0
                    elif earlier_simple:
                        known, value = self._const_value(
                            ret, body_env)
                        if known:
                            return_known = True
                            return_value = value
                elif stmts and all(
                        isinstance(stmt, (ast.Pass, ast.Assign,
                                          ast.AnnAssign))
                        for stmt in stmts) and not any(
                            isinstance(stmt, ast.Assign) and
                            any(isinstance(t, ast.Attribute)
                                for t in stmt.targets)
                            for stmt in stmts):
                    # Plain local assignments then implicit
                    # None; attribute stores may raise through
                    # a descriptor, so they stay unproven.
                    return_known, return_value = True, None
        # Provable yielded items for a simple generator body:
        # sequential yield / yield-from of consts (assignments
        # before the yields may bind the yielded names, each
        # assigned exactly once). Anything conditional or
        # looping leaves yields unproven.
        yields: tuple | None = None
        if not isinstance(node, ast.Lambda) and not isinstance(
                node, ast.AsyncFunctionDef):
            assign_counts: dict[str, int] = {}
            for stmt in node.body:
                for child in ast.walk(stmt):
                    if isinstance(child, ast.Name) and \
                            isinstance(child.ctx, ast.Store):
                        assign_counts[child.id] = \
                            assign_counts.get(child.id, 0) + 1
            items: list[Any] = []
            simple = True
            saw_yield = False
            for stmt in node.body:
                if isinstance(stmt, ast.Pass) or (
                        isinstance(stmt, ast.Expr) and isinstance(
                            stmt.value, ast.Constant)):
                    continue
                if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                    assign_value = stmt.value
                    if assign_value is not None:
                        known_a, _av = self._const_value(
                            assign_value, body_env)
                        if not known_a and env is not None:
                            known_a, _av = self._const_value(
                                assign_value, env)
                        if not known_a:
                            simple = False
                            break
                    continue
                if isinstance(stmt, (ast.ClassDef,
                                     ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    continue
                if isinstance(stmt, ast.Return):
                    break
                if isinstance(stmt, ast.Expr) and isinstance(
                        stmt.value, ast.Yield):
                    saw_yield = True
                    value_node = stmt.value.value
                    if value_node is None:
                        items.append(None)
                        continue
                    names = {
                        child.id for child in ast.walk(value_node)
                        if isinstance(child, ast.Name)}
                    if any(assign_counts.get(name, 0) > 1
                           for name in names):
                        simple = False
                        break
                    known_y, yielded = self._const_value(
                        value_node, body_env)
                    if not known_y and env is not None and \
                            not names & set(param_names):
                        known_y, yielded = self._const_value(
                            value_node, env)
                    if not known_y:
                        simple = False
                        break
                    items.append(yielded)
                    continue
                if isinstance(stmt, ast.Expr) and isinstance(
                        stmt.value, ast.YieldFrom):
                    saw_yield = True
                    sub = self._iter_items(
                        stmt.value.value, body_env)
                    if sub is None:
                        simple = False
                        break
                    items.extend(sub)
                    continue
                simple = False
                break
            if simple and saw_yield and raise_kind in (
                    None, "NameError"):
                # NameError here is the probe's missing
                # enclosing scope; every yield/assign value
                # above resolved in body or enclosing env.
                yields = tuple(items)
        # Closure cells: free names loaded in the body that
        # resolve to enclosing-function locals (present in the
        # defining env, not params/bound/globals/builtins),
        # plus the implicit __class__ cell. In class scope a
        # free name is a global lookup, not a closure, so no
        # count is proven there.
        closure_count = 0
        if self.scope != "class":
            if isinstance(node, ast.Lambda):
                bound = self._params(args)
                body_nodes: list[ast.AST] = [node.body]
            else:
                bound = _bound_names(node) \
                    | self._params(args) \
                    | _declared_names(node, ast.Global)
                body_nodes = list(node.body)
            loaded = {
                child.id for body_node in body_nodes
                for child in ast.walk(body_node)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)}
            free = loaded - bound
            if env is not None:
                closure_count = len([
                    item for item in free
                    if item in env
                    and not item.startswith(self._CONST_PREFIX)])
            if "__class__" in free:
                closure_count = max(closure_count, 1)
        # Stateful body: mutates self (first parameter) or a
        # nonlocal/global cell, and a raise/return in the body
        # may depend on that state (a counter protocol that
        # succeeds once and raises on the second use). One
        # stateless probe cannot prove repeatability.
        stateful = False
        if not isinstance(node, ast.Lambda) and positional:
            self_name = positional[0].arg
            cell_names = _declared_names(node, ast.Nonlocal) | \
                _declared_names(node, ast.Global)
            mutates = False
            dependent = False
            for child in ast.walk(node):
                targets: list[ast.AST] = []
                if isinstance(child, ast.Assign):
                    targets = list(child.targets)
                elif isinstance(child, (ast.AugAssign,
                                        ast.AnnAssign,
                                        ast.Delete)):
                    targets = [child.target]
                for target in targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Attribute) and \
                                isinstance(sub.value, ast.Name) \
                                and sub.value.id == self_name:
                            mutates = True
                        if isinstance(sub, ast.Subscript) and \
                                isinstance(sub.value,
                                           ast.Attribute) and \
                                isinstance(sub.value.value,
                                           ast.Name) and \
                                sub.value.value.id == self_name:
                            mutates = True
                        if isinstance(sub, ast.Name) and \
                                sub.id in cell_names and \
                                isinstance(sub.ctx, ast.Store):
                            mutates = True
                if isinstance(child, ast.Raise):
                    dependent = True
                if isinstance(child, ast.Return) and \
                        child.value is not None and any(
                            isinstance(sub, ast.Attribute) and
                            isinstance(sub.value, ast.Name) and
                            sub.value.id == self_name
                            for sub in ast.walk(child.value)):
                    dependent = True
                if isinstance(child, ast.If) and any(
                        isinstance(sub, ast.Attribute) and
                        isinstance(sub.value, ast.Name) and
                        sub.value.id == self_name
                        for sub in ast.walk(child.test)):
                    dependent = True
            stateful = mutates and dependent
        # Per-call body probe eligibility (see _ConstFunction
        # .body): no yield/async (call does not run the
        # body), no loaded name a closure or class scope
        # could supply, no free name beyond builtins and
        # known globals.
        body: Any = None
        if not isinstance(node, ast.AsyncFunctionDef):
            body_nodes = [node.body] if isinstance(
                node, ast.Lambda) else list(node.body)
            loaded = {
                child.id for body_node in body_nodes
                for child in ast.walk(body_node)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)}
            bound_in_body = _bound_names(node) \
                if not isinstance(node, ast.Lambda) else set()
            for body_node in body_nodes:
                for child in ast.walk(body_node):
                    if isinstance(child, ast.comprehension):
                        bound_in_body.update(
                            self._target_names(child.target))
                    elif isinstance(child, ast.NamedExpr) and \
                            isinstance(child.target, ast.Name):
                        bound_in_body.add(child.target.id)
            params_all = self._params(args)
            allowed = params_all | bound_in_body | \
                self._BUILTIN_NAMES | self._EXCEPTION_TYPES | \
                (self.known_globals or set()) | {
                    "True", "False", "None"}
            captured = {
                item for item in loaded
                if env is not None and item in env
                and item not in params_all
                and item not in bound_in_body}
            has_yield = any(
                isinstance(child, (ast.Yield, ast.YieldFrom,
                                   ast.Global, ast.Nonlocal))
                for body_node in body_nodes
                for child in ast.walk(body_node))
            if loaded <= allowed and not captured \
                    and not has_yield:
                body = node.body if isinstance(
                    node, ast.Lambda) else tuple(node.body)
        pure_body = body is not None and not any(
            isinstance(child, ast.Delete)
            or isinstance(child, ast.Call) and not (
                isinstance(child.func, ast.Name)
                and child.func.id in self._SAFE_BUILTINS)
            or isinstance(child, (ast.Assign, ast.AnnAssign,
                                  ast.AugAssign, ast.Delete))
            and any(not isinstance(target, ast.Name)
                    for target in (
                        child.targets if isinstance(
                            child, (ast.Assign, ast.Delete))
                        else [child.target]))
            for body_node in (
                [node.body] if isinstance(node, ast.Lambda)
                else list(node.body))
            for child in ast.walk(body_node))
        default_values: list[tuple[bool, Any]] = []
        for default_node in args.defaults:
            if env is not None:
                default_values.append(
                    self._const_value(default_node, env))
            else:
                default_values.append(
                    self._const_value(default_node, {}))
        kwdefault_values: dict[str, tuple[bool, Any]] = {}
        for kwarg, default_node in zip(
                args.kwonlyargs, args.kw_defaults):
            if default_node is None:
                continue
            if env is not None:
                kwdefault_values[kwarg.arg] = \
                    self._const_value(default_node, env)
            else:
                kwdefault_values[kwarg.arg] = \
                    self._const_value(default_node, {})
        refs = frozenset(
            (loaded if 'loaded' in dir() else set())
            - self._params(args)
            - (bound_in_body if 'bound_in_body' in dir()
               else set())
            - self._BUILTIN_NAMES - self._EXCEPTION_TYPES
            - {"True", "False", "None", "NotImplemented",
               "Ellipsis"})
        return _ConstFunction(
            name, min_args, max_args, kwonly, kwonly_required,
            args.kwarg is not None, raise_kind, return_known,
            return_value, identity_arg, "plain", id(node),
            param_names,
            is_async=isinstance(node, ast.AsyncFunctionDef),
            closure_count=closure_count,
            type_params=self._type_param_markers(node),
            yields=yields, return_node=return_node,
            posonly_count=len(args.posonlyargs),
            stateful=stateful, body=body,
            body_super_ok=self.scope == "class", refs=refs,
            pure_body=pure_body,
            defaults=tuple(default_values),
            kwdefaults=kwdefault_values)

    def _effective_function(
            self, marker: _ConstFunction) -> dict | None:
        """Call facts after any tracked ``__code__`` /
        ``__defaults__`` / ``__kwdefaults__`` store: a swapped
        code object brings its own arity, parameter names and
        body, while the function's defaults stay and apply
        to the new code's last positional parameters (and
        its kwdefaults to the new kwonly names). None when a
        tracked store makes the signature unproven."""
        positional = marker.param_names[
            :len(marker.param_names) - len(marker.kwonly)]
        kwonly_names = marker.param_names[len(positional):]
        posonly = marker.posonly_count
        has_vararg = marker.max_args is None
        has_kwargs = marker.has_kwargs
        raise_kind = marker.raise_kind
        return_known = marker.return_known
        return_value = marker.return_value
        stale_refs = marker.refs & set(self._rebound_names)
        if stale_refs:
            # A defining-scope name the body loads rebound
            # after definition: snapshot return/raise facts
            # may describe the old binding. A deleted ref
            # with a snapshot return raises NameError when
            # the body loads it (closure cell emptied).
            if return_known and any(
                    self._rebound_names[name] == "deleted"
                    for name in stale_refs):
                raise_kind = "NameError"
            else:
                raise_kind = None
            return_known = False
            return_value = None
        identity_arg = marker.identity_arg
        defaults_count = len(positional) - marker.min_args
        kwdefaults_keys = set(marker.kwonly) - set(
            marker.kwonly_required)
        default_values = list(marker.defaults)
        kwdefault_values = dict(marker.kwdefaults)
        code = marker.attrs.get("__code__")
        if code is not None:
            if not isinstance(code, _ConstCode) or \
                    code.unknown:
                return None
            positional = code.param_names[:code.argcount]
            if len(positional) < code.argcount:
                return None
            kwonly_names = code.kwonly_names
            posonly = code.posonly_count
            has_vararg = code.has_vararg
            has_kwargs = code.has_kwarg
            raise_kind = code.raise_kind
            return_known = code.return_known
            return_value = code.return_value
            identity_arg = code.identity_arg
        if "__defaults__" in marker.attrs:
            defaults = marker.attrs["__defaults__"]
            if defaults is None:
                defaults_count = 0
                default_values = []
            elif isinstance(defaults, tuple):
                defaults_count = len(defaults)
                default_values = [(True, item)
                                  for item in defaults]
            else:
                return None
        if "__kwdefaults__" in marker.attrs:
            kwdefaults = marker.attrs["__kwdefaults__"]
            if kwdefaults is None:
                kwdefaults_keys = set()
                kwdefault_values = {}
            elif isinstance(kwdefaults, dict):
                kwdefaults_keys = {
                    key for key in kwdefaults
                    if isinstance(key, str)}
                kwdefault_values = {
                    key: (True, item)
                    for key, item in kwdefaults.items()
                    if isinstance(key, str)}
            else:
                return None
        return {
            "positional": positional,
            "posonly": posonly,
            "kwonly": set(kwonly_names),
            "kwonly_required": set(kwonly_names)
                - kwdefaults_keys,
            "has_vararg": has_vararg,
            "has_kwargs": has_kwargs,
            "min_args": max(
                0, len(positional) - defaults_count),
            "max_args": None if has_vararg
                else len(positional),
            "raise_kind": raise_kind,
            "return_known": return_known,
            "return_value": return_value,
            "identity_arg": identity_arg,
            "defaults": default_values,
            "kwdefaults": kwdefault_values,
            "kwonly_names": kwonly_names,
        }

    def _function_call_raise(self, marker: _ConstFunction,
                             arg_count: int,
                             kwarg_names: set[str],
                             bound_args: int = 0,
                             ) -> str | None:
        """TypeError for an arity/keyword mismatch, the body's
        deterministic raise kind, else None. ``bound_args``
        counts already-bound leading params (self/cls)."""
        effective = self._effective_function(marker)
        if effective is None:
            return None
        total = arg_count + bound_args
        positional = effective["positional"]
        filled = total + sum(
            1 for kwarg in kwarg_names
            if kwarg in positional
            and positional.index(kwarg) >= total
            and positional.index(kwarg)
            >= effective["posonly"])
        if filled < effective["min_args"] or (
                effective["max_args"] is not None
                and total > effective["max_args"]):
            return "TypeError"
        for kwarg in kwarg_names:
            if kwarg in positional:
                index = positional.index(kwarg)
                if index < effective["posonly"]:
                    # Positional-only: the keyword goes to
                    # **kwargs if there is one, else TypeError.
                    if effective["has_kwargs"]:
                        continue
                    return "TypeError"
                if index < total:
                    return "TypeError"
                continue
            if kwarg not in effective["kwonly"] and \
                    not effective["has_kwargs"]:
                return "TypeError"
        if effective["kwonly_required"] - kwarg_names:
            return "TypeError"
        return effective["raise_kind"]

    def _function_call_result(self, marker: _ConstFunction,
                              args: list[Any],
                              ) -> tuple[bool, Any]:
        effective = self._effective_function(marker)
        if effective is None:
            return False, None
        identity_arg = effective["identity_arg"]
        if identity_arg is not None and \
                len(args) > identity_arg:
            return True, args[identity_arg]
        if effective["return_known"]:
            return True, effective["return_value"]
        return False, None

    def _call_arg_shape(self, node: ast.Call,
                        env: dict[str, Any],
                        ) -> tuple[int | None, set[str]]:
        """(positional count or None if starred-unknown,
        keyword names) for arity proofs."""
        count: int | None = 0
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                known, value = self._const_value(arg.value, env)
                if known and isinstance(
                        value, (list, tuple, str, bytes, dict,
                                set, frozenset, range)):
                    count = (count or 0) + len(value)
                else:
                    count = None
            elif count is not None:
                count += 1
        names: set[str] = set()
        for keyword in node.keywords:
            if keyword.arg is not None:
                names.add(keyword.arg)
            else:
                known, value = self._const_value(
                    keyword.value, env)
                if known and isinstance(value, dict):
                    names.update(
                        key for key in value
                        if isinstance(key, str))
        return count, names

    @staticmethod
    def _plain_function(marker: _ConstFunction,
                        ) -> _ConstFunction:
        """The wrapped plain function of a classmethod /
        staticmethod marker (its ``__func__``). Cached on
        the marker and sharing its attrs dict, so a tracked
        ``C.m.__code__ = ...`` store is seen by the next
        ``C.m(...)`` access instead of a fresh copy."""
        if marker.plain_copy is not None:
            return marker.plain_copy
        plain = _ConstFunction(
            marker.name, marker.min_args, marker.max_args,
            marker.kwonly, marker.kwonly_required,
            marker.has_kwargs, marker.raise_kind,
            marker.return_known, marker.return_value,
            marker.identity_arg, "plain", marker.token,
            marker.param_names, marker.attrs,
            is_async=marker.is_async,
            closure_count=marker.closure_count,
            type_params=marker.type_params,
            yields=marker.yields,
            return_node=marker.return_node,
            posonly_count=marker.posonly_count,
            stateful=marker.stateful, body=marker.body,
            body_super_ok=marker.body_super_ok,
            refs=marker.refs,
            pure_body=marker.pure_body,
            defaults=marker.defaults,
            kwdefaults=marker.kwdefaults)
        plain.attrs = marker.attrs
        marker.plain_copy = plain
        return plain

    def _descriptor_access(self, descriptor: Any,
                           receiver: Any) -> Any:
        """Value of a staticmethod/classmethod namespace entry
        accessed through a class or instance."""
        if isinstance(descriptor, _ConstFunction):
            if descriptor.kind == "staticmethod":
                return self._plain_function(descriptor)
            if descriptor.kind == "classmethod":
                cls = receiver.cls if isinstance(
                    receiver, _ConstInstance) else receiver
                return _ConstBoundDescriptor(
                    descriptor, cls, token=descriptor.token)
            return descriptor
        if isinstance(descriptor, _ConstDescriptor):
            if descriptor.kind == "staticmethod":
                return descriptor.wrapped
            cls = receiver.cls if isinstance(
                receiver, _ConstInstance) else receiver
            return _ConstBoundDescriptor(
                descriptor.wrapped, cls,
                token=descriptor.token)
        return descriptor

    def _mro_list(self, cls: Any) -> list[Any]:
        """Defined/builtin MRO as a flat list (best effort)."""
        result: list[Any] = []
        def visit(item: Any) -> None:
            if any(item is seen or (
                    isinstance(item, _ConstClass)
                    and isinstance(seen, _ConstClass)
                    and item.token == seen.token
                    and item.token != 0) for seen in result):
                return
            result.append(item)
            if isinstance(item, _ConstClass):
                bases = item.bases or (object,)
                for base in bases:
                    visit(base)
            elif isinstance(item, type):
                for base in item.__mro__[1:]:
                    visit(base)
        visit(cls)
        return result

    def _value_class(self, value: Any) -> Any:
        """The class whose MRO governs attribute lookup on
        const ``value`` (a defined class marker or a real
        type), or None when unproven. A class object itself
        governs by its own MRO (``super(C, D)`` searches
        after C in D's MRO); a plain const by its type
        (``super(int, 1)`` searches after int)."""
        if isinstance(value, _ConstInstance):
            return value.cls
        if isinstance(value, (_ConstClass, type)):
            return value
        if isinstance(value, _ConstExc):
            return self._builtin_types().get(value.name)
        if isinstance(value, _ConstFunction):
            if value.kind == "classmethod":
                return classmethod
            if value.kind == "staticmethod":
                return staticmethod
            if value.kind == "property":
                return property
            import types as _types
            return _types.FunctionType
        if isinstance(value, _ConstDescriptor):
            return classmethod if value.kind == \
                "classmethod" else staticmethod
        if isinstance(value, _ConstBoundDescriptor):
            import types as _types
            return _types.MethodType
        if isinstance(value, _ConstProperty):
            return property
        if isinstance(value, _ConstMemberDescriptor):
            class _SlotTwin2:
                __slots__ = ("x",)
            return type(_SlotTwin2.x)
        if isinstance(value, _ConstGetSetDescriptor):
            return type(getattr(value.owner, value.attr))
        if isinstance(value, _ConstSuper):
            return super
        if isinstance(value, _ConstCode):
            import types as _types
            return _types.CodeType
        if isinstance(value, _ConstTraceback):
            import types as _types
            return _types.TracebackType
        if isinstance(value, _ConstFrame):
            import types as _types
            return _types.FrameType
        if isinstance(value, _ConstGen):
            import types as _types
            return _types.GeneratorType
        if isinstance(value, _ConstMemoryView):
            return memoryview
        if isinstance(value, _ConstDictView):
            return type(getattr({}, value.kind)())
        if isinstance(value, _ConstMappingProxy):
            from types import MappingProxyType
            return MappingProxyType
        if isinstance(value, _ConstGenericAlias):
            import types as _types
            return _types.GenericAlias
        if isinstance(value, _ConstUnion):
            import types as _types
            return _types.UnionType
        if isinstance(value, _ConstUnknown):
            return value.value_type if isinstance(
                value.value_type, type) else None
        if isinstance(value, (_ConstIter, _ConstContext,
                              _ConstSentinelIter, _ConstBound,
                              _ConstTypeAlias, _ConstTypeParam)):
            return self._type_object_of(value)
        return type(value)

    def _type_object_of(self, value: Any) -> Any:
        """The exact type object of const ``value``:
        ``type(value)`` / ``value.__class__`` as a real type
        (or the defined class/metaclass marker), or None
        when unproven. Folding to the marker's own Python
        class would make ``type(fn)()`` probe the marker
        constructor instead of FunctionType's, so every
        marker kind maps to the runtime type it stands for;
        calling that type then probes its real constructor.
        """
        if isinstance(value, _ConstInstance):
            return value.cls
        if isinstance(value, _ConstClass):
            meta = value.metaclass
            if isinstance(meta, type):
                return meta
            if isinstance(meta, _ConstClass):
                return self._real_class(meta)
            return type
        if isinstance(value, type):
            return type(value)
        if isinstance(value, _ConstExc):
            return self._builtin_types().get(value.name)
        if isinstance(value, _ConstFunction):
            if value.kind == "classmethod":
                return classmethod
            if value.kind == "staticmethod":
                return staticmethod
            if value.kind == "property":
                return property
            import types as _types
            return _types.FunctionType
        if isinstance(value, _ConstDescriptor):
            return classmethod if value.kind == \
                "classmethod" else staticmethod
        if isinstance(value, _ConstBoundDescriptor):
            import types as _types
            return _types.MethodType
        if isinstance(value, _ConstProperty):
            return property
        if isinstance(value, _ConstMemberDescriptor):
            class _SlotTwin2:
                __slots__ = ("x",)
            return type(_SlotTwin2.x)
        if isinstance(value, _ConstGetSetDescriptor):
            return type(getattr(value.owner, value.attr))
        if isinstance(value, _ConstSuper):
            return super
        if isinstance(value, _ConstCode):
            import types as _types
            return _types.CodeType
        if isinstance(value, _ConstTraceback):
            import types as _types
            return _types.TracebackType
        if isinstance(value, _ConstFrame):
            import types as _types
            return _types.FrameType
        if isinstance(value, _ConstGen):
            import types as _types
            return _types.GeneratorType
        if isinstance(value, _ConstMemoryView):
            return memoryview
        if isinstance(value, _ConstDictView):
            return type(getattr({}, value.kind)())
        if isinstance(value, _ConstMappingProxy):
            from types import MappingProxyType
            return MappingProxyType
        if isinstance(value, _ConstGenericAlias):
            import types as _types
            return _types.GenericAlias
        if isinstance(value, _ConstUnion):
            import types as _types
            return _types.UnionType
        if isinstance(value, _ConstIter):
            return value.real_type
        if isinstance(value, _ConstContext):
            import contextlib as _contextlib
            return _contextlib.suppress \
                if value.kind == "suppress" \
                else _contextlib.nullcontext
        if isinstance(value, _ConstSentinelIter):
            return type(iter(lambda: 1, 1))
        if isinstance(value, _ConstTypeAlias):
            import typing as _typing
            return _typing.TypeAliasType
        if isinstance(value, _ConstTypeParam):
            import typing as _typing
            return _typing.TypeVar
        if isinstance(value, _ConstBound):
            if value.builtin is not None:
                return type(len)
            try:
                receiver = self._copy_const(value.obj)
                return type(getattr(receiver, value.attr))
            except Exception:
                return None
        if isinstance(value, _ConstUnknown):
            # value_type is the unknown value's class, except
            # the unknown-class-object marker (value_type is
            # type) whose metaclass is unproven.
            return value.value_type if isinstance(
                value.value_type, type) and \
                value.value_type is not type else None
        return type(value)

    def _lazy_real_type(self, name: str, node: ast.Call,
                        env: dict[str, Any]) -> Any:
        """Exact iterator type a lazy builtin call creates,
        probed on copied const arguments (``iter([])`` is a
        list_iterator, ``iter({}.keys())`` a
        dict_keyiterator, ``reversed('ab')`` a reversed);
        enumerate/zip/map/filter have one type each. A
        defined __iter__/__reversed__ known return decides
        iter()/reversed() over it. None when unproven --
        never a guessed iterator type, since identity
        between two iterator types must stay exact."""
        if name in ("enumerate", "zip", "map", "filter"):
            import builtins as _builtins_module
            return getattr(_builtins_module, name)
        if name in ("iter", "reversed") and len(node.args) == 1:
            known, arg = self._const_value(node.args[0], env)
            if known and isinstance(
                    arg, (_ConstInstance, _ConstClass)):
                dunder = "__iter__" if name == "iter" \
                    else "__reversed__"
                if isinstance(arg, _ConstInstance):
                    _k, known_ret, result, _state = \
                        self._protocol_call(arg, dunder)
                else:
                    _k, known_ret, result, _state = \
                        self._class_protocol_call(arg, dunder)
                if known_ret:
                    return self._type_object_of(result)
                return None
            known_args, args, kwargs = \
                self._const_call_args(node, env)
            if known_args and not kwargs:
                try:
                    import builtins as _builtins_module
                    created = getattr(
                        _builtins_module, name)(
                        *[self._copy_const(arg)
                          for arg in args])
                except Exception:
                    return None
                return type(created)
        return None

    def _super_attr(self, marker: _ConstSuper,
                    attr: str) -> tuple[str, Any]:
        """(state, value) for ``super(cls, obj).attr``: lookup
        starts after ``cls`` in obj's MRO."""
        if attr == "__thisclass__":
            return "value", marker.cls
        if attr == "__self__":
            return "value", marker.obj
        if attr == "__class__":
            return "value", super
        if marker.obj is None:
            # Unbound super(C): only the super object's own
            # dunders exist; anything else raises.
            if hasattr(super, attr):
                return "exists", None
            return "raise", "AttributeError"
        obj_cls = self._value_class(marker.obj)
        if isinstance(marker.obj, (_ConstClass, type)):
            # super(cls, D): D's own MRO governs only when
            # D is a subclass of cls; otherwise the
            # metaclass MRO governs (super(type, int)
            # searches after type in type's MRO).
            def _same(left: Any, right: Any) -> bool:
                return left is right or (
                    isinstance(left, _ConstClass)
                    and isinstance(right, _ConstClass)
                    and left.token == right.token
                    and left.token != 0)
            if not any(_same(item, marker.cls)
                       for item in self._mro_list(marker.obj)):
                if isinstance(marker.obj, _ConstClass):
                    obj_cls = marker.obj.metaclass or type
                else:
                    obj_cls = type(marker.obj)
        if obj_cls is None:
            return "unknown", None
        mro = self._mro_list(obj_cls)
        start = None
        for index, item in enumerate(mro):
            if item is marker.cls or (
                    isinstance(item, _ConstClass)
                    and isinstance(marker.cls, _ConstClass)
                    and item.token == marker.cls.token
                    and item.token != 0):
                start = index + 1
                break
        if start is None:
            return "unknown", None
        for item in mro[start:]:
            if isinstance(item, _ConstClass):
                if attr in item.method_info:
                    method = item.method_info[attr]
                    if method.kind == "staticmethod":
                        return "value", method
                    receiver = marker.obj
                    if method.kind == "classmethod":
                        receiver = obj_cls
                    return "value", _ConstBoundDescriptor(
                        method, receiver, token=method.token)
                if attr in item.namespace:
                    found = item.namespace[attr]
                    if isinstance(found, _ConstProperty):
                        if found.fget is None:
                            return "raise", "AttributeError"
                        if isinstance(found.fget, _ConstFunction):
                            kind = self._function_call_raise(
                                found.fget, 0, set(),
                                bound_args=1)
                            if kind is not None:
                                return "raise", kind
                            known, value = \
                                self._function_call_result(
                                    found.fget, [marker.obj])
                            return ("value", value) if known \
                                else ("exists", None)
                        return "unknown", None
                    return "value", self._descriptor_access(
                        found, marker.obj)
                continue
            if isinstance(item, type) and attr in vars(item):
                found = vars(item)[attr]
                if isinstance(found, (classmethod, staticmethod)):
                    return "value", _ConstBound(
                        marker.obj, attr)
                if callable(found):
                    return "value", _ConstBound(
                        marker.obj, attr)
                return "value", found
        # __getattr__ on the object's class may synthesize it.
        if isinstance(obj_cls, _ConstClass):
            where, _found = self._method_lookup(
                obj_cls, "__getattr__")
            if where in ("method", "namespace", "unknown"):
                return "unknown", None
            if not obj_cls.complete:
                return "unknown", None
        return "raise", "AttributeError"

    def _lazy_expr_raise(self, node: Any) -> str | None:
        """Raise kind when a PEP 695 lazy expression (alias
        value / type-param bound) provably raises on access:
        only proofs independent of captured bindings count
        (undefined name absent from globals, literal
        arithmetic), since the captured scope may rebind."""
        if node is None:
            return None
        return self._deterministic_raise(node, {})

    def _method_lookup(self, cls: Any, attr: str,
                       ) -> tuple[str, Any]:
        """(where, value) for a class attribute: ``method``
        (_ConstFunction), ``namespace`` (const/descriptor),
        ``builtin`` (real type attribute), ``missing``
        (provably absent), or ``unknown``."""
        if isinstance(cls, _ConstClass):
            if attr in cls.method_info:
                return "method", cls.method_info[attr]
            if attr in cls.namespace:
                return "namespace", cls.namespace[attr]
            for base in cls.bases:
                where, value = self._method_lookup(base, attr)
                if where != "missing":
                    return where, value
            if not cls.bases:
                where, value = self._method_lookup(object, attr)
                if where != "missing":
                    return where, value
            if cls.complete:
                return "missing", None
            return "unknown", None
        if isinstance(cls, type):
            if attr in vars(cls):
                return "builtin", vars(cls)[attr]
            for base in cls.__mro__[1:]:
                if attr in vars(base):
                    return "builtin", vars(base)[attr]
            return "missing", None
        if isinstance(cls, _ConstGenericAlias):
            return self._method_lookup(cls.origin, attr)
        return "unknown", None

    def _instance_attr(self, instance: _ConstInstance,
                       attr: str,
                       ) -> tuple[str, Any]:
        """(state, value): ``value`` known, ``raise`` kind,
        ``missing`` AttributeError, ``unknown`` unproven.
        Data descriptors and properties beat instance attrs;
        plain methods/class vars lose to them."""
        # A defined __getattribute__ intercepts every load.
        kind, known, value, state = self._protocol_call(
            instance, "__getattribute__", 1, [attr])
        if kind is not None:
            return "raise", kind
        if state in ("method", "namespace"):
            return ("value", value) if known \
                else ("unknown", None)
        if state == "unknown":
            return "unknown", None
        where, found = self._method_lookup(instance.cls, attr)
        if where == "namespace" and isinstance(
                found, _ConstProperty):
            if found.fget is None:
                return "raise", "AttributeError"
            if found.fget is not None and not isinstance(
                    found.fget, (_ConstFunction,
                                 _ConstUnknown)):
                return "raise", "TypeError"
            if isinstance(found.fget, _ConstFunction):
                if found.fget.stateful:
                    self.opaque = True
                kind = self._function_call_raise(
                    found.fget, 0, set(), bound_args=1)
                if kind is not None:
                    return "raise", kind
                kind = self._defined_body_raise(
                    found.fget, [instance])
                if kind is not None:
                    return "raise", kind
                known, value = self._function_call_result(
                    found.fget, [instance])
                return ("value", value) if known \
                    else ("exists", None)
            return "unknown", None
        if where == "namespace" and isinstance(
                found, _ConstInstance):
            dwhere, dget = self._method_lookup(
                found.cls, "__get__")
            if dwhere == "method":
                if getattr(dget, "stateful", False):
                    self.opaque = True
                kind = self._function_call_raise(
                    dget, 2, set(), bound_args=1)
                if kind is not None:
                    return "raise", kind
                kind = self._defined_body_raise(
                    dget, [found, instance, instance.cls])
                if kind is not None:
                    return "raise", kind
                known, value = self._function_call_result(
                    dget, [found, instance, instance.cls])
                return ("value", value) if known \
                    else ("exists", None)
            if dwhere == "missing":
                pass  # plain class var, handled below
            else:
                return "unknown", None
        if attr in instance.attrs:
            value = instance.attrs[attr]
            if isinstance(value, _ConstUnknown):
                return "exists", None
            return "value", value
        if where == "method":
            if found.kind in ("staticmethod", "classmethod"):
                return "value", self._descriptor_access(
                    found, instance)
            return "value", _ConstBound(instance, attr)
        if where == "namespace":
            if isinstance(found, (_ConstFunction,
                                  _ConstDescriptor)):
                if isinstance(found, _ConstFunction) and \
                        found.kind == "plain":
                    return "value", _ConstBound(instance, attr)
                return "value", self._descriptor_access(
                    found, instance)
            return "value", found
        if where == "builtin":
            if isinstance(found, (classmethod, staticmethod)):
                return "value", _ConstBound(instance, attr)
            if callable(found):
                return "value", _ConstBound(instance, attr)
            return "value", found
        if where == "missing":
            # __getattr__ may synthesize the attribute.
            gwhere, gget = self._method_lookup(
                instance.cls, "__getattr__")
            if gwhere == "method":
                kind = self._function_call_raise(
                    gget, 1, set(), bound_args=1)
                if kind is not None:
                    return "raise", kind
                kind = self._defined_body_raise(
                    gget, [instance, attr])
                if kind is not None:
                    return "raise", kind
                known, value = self._function_call_result(
                    gget, [instance, attr])
                return ("value", value) if known \
                    else ("exists", None)
            if gwhere == "unknown":
                return "unknown", None
            if instance.complete:
                return "raise", "AttributeError"
            return "unknown", None
        return "unknown", None

    def _class_protocol_call(
            self, cls: _ConstClass, dunder: str,
            arg_count: int = 0,
            args: list[Any] | None = None,
            ) -> tuple[str | None, bool, Any, str]:
        """Protocol invoked on the class object itself, i.e.
        through its metaclass: ``__instancecheck__``,
        ``__setattr__``, ``__dir__``, ``__getattr__`` and
        friends defined in a handler-defined metaclass.
        Same return shape as ``_protocol_call``."""
        meta = cls.metaclass
        if isinstance(meta, _ConstClass):
            probe = _ConstInstance(meta, {}, token=0,
                                   complete=meta.complete)
            return self._protocol_call(
                probe, dunder, arg_count, args)
        if isinstance(meta, type) and meta is not type:
            where, _found = self._method_lookup(meta, dunder)
            return None, False, None, where
        return None, False, None, "missing"

    def _slot_owner(self, cls: Any, attr: str) -> Any:
        """Defined class in ``cls``'s MRO declaring ``attr``
        in ``__slots__``, or None. A namespace entry of the
        same name cannot coexist (class creation rejects
        it), so a slot hit is the member descriptor."""
        for item in self._mro_list(cls):
            if isinstance(item, _ConstClass) and \
                    item.slots and attr in item.slots:
                return item
        return None

    @staticmethod
    def _getset_descriptor(owner: Any,
                           attr: str) -> Any:
        """Marker when ``owner.attr`` access itself yields a
        builtin getset descriptor (``int.real``), else None.
        Access that invokes the descriptor and returns a
        value (``type.__name__`` -> str) is not a marker."""
        if not isinstance(owner, type):
            return None
        try:
            descriptor = getattr(owner, attr)
        except Exception:
            return None
        if type(descriptor).__name__ not in (
                "getset_descriptor", "member_descriptor"):
            return None
        for item in owner.__mro__:
            if attr in vars(item) and type(
                    vars(item)[attr]).__name__ in (
                    "getset_descriptor", "member_descriptor"):
                return _ConstGetSetDescriptor(item, attr)
        return None

    def _getset_descriptor_raise(
            self, marker: _ConstGetSetDescriptor, attr: str,
            args: list | None, kwargs: dict | None,
            arg_count: int | None = None,
            kwarg_names: set | None = None) -> str | None:
        """Raise kind for ``int.real.__get__/__set__/
        __delete__`` called directly: arity/kwargs, then the
        real descriptor probed on a copied receiver (wrong
        type TypeError, readonly AttributeError). Owner-only
        ``__get__(None, int)`` is live."""
        if kwarg_names:
            return "TypeError"
        count = len(args) if args is not None else arg_count
        if count is not None:
            if attr == "__get__":
                if count < 1 or count > 2:
                    return "TypeError"
            elif attr == "__set__":
                if count != 2:
                    return "TypeError"
            elif count != 1:
                return "TypeError"
        if args is None or not args:
            return None
        if any(isinstance(arg, _ConstUnknown)
               for arg in args):
            return None
        descriptor = getattr(marker.owner, marker.attr)
        try:
            getattr(descriptor, attr)(
                *[self._copy_const(arg) for arg in args])
        except Exception as exc:
            return type(exc).__name__
        return None

    def _iterator_setstate_raise(
            self, marker: _ConstIter, node: ast.Call,
            env: dict[str, Any]) -> str | None:
        """Kind if ``it.__setstate__(...)`` provably raises:
        the iterator type has no ``__setstate__``
        (dict/set/enumerate/map/filter iterators), arity/
        kwargs, or a non-integer argument."""
        if marker.real_type is not None and not hasattr(
                marker.real_type, "__setstate__"):
            return "AttributeError"
        count, kwarg_names = self._call_arg_shape(node, env)
        if kwarg_names or (count is not None and count != 1):
            return "TypeError"
        known_args, args, _kwargs = \
            self._const_call_args_probe(node, env)
        if known_args and args:
            kind = self._index_raise_value(args[0])
            if kind is not None:
                return kind
            if not isinstance(args[0], int) and not isinstance(
                    args[0], _ConstInstance):
                return "TypeError"
        return None

    def _iterator_setstate_remaining(
            self, marker: _ConstIter,
            state: Any) -> tuple | None:
        """Remaining items after ``__setstate__(state)``, or
        None when unproven (non-sequence iterator, unknown
        state/full sequence). Sequence iterators index from
        the start (negative is a no-op rewind to 0);
        list_reverseiterator indexes from the end."""
        if not isinstance(state, int) or \
                isinstance(state, bool) or marker.full is None:
            return None
        real_name = getattr(marker.real_type, "__name__", "")
        if real_name in (
                "list_iterator", "tuple_iterator",
                "str_ascii_iterator", "str_iterator",
                "range_iterator", "bytes_iterator",
                "bytearray_iterator"):
            return marker.full[max(state, 0):]
        if real_name == "list_reverseiterator":
            if state < 0:
                return ()
            return tuple(reversed(
                marker.full[max(
                    len(marker.full) - state - 1, 0):]))
        return None

    def _member_descriptor_raise(
            self, marker: _ConstMemberDescriptor, attr: str,
            args: list | None, kwargs: dict | None,
            arg_count: int | None = None,
            kwarg_names: set | None = None) -> str | None:
        """Raise kind for ``C.x.__get__/__set__/__delete__``
        called directly: arity/kwargs, receiver type (an
        instance of the slot owner or a subclass), and the
        unset-slot AttributeError on get/delete. Owner-only
        get (``__get__(None, C)``) is live; ``__get__(None)``
        and set/delete on None raise TypeError."""
        if kwarg_names:
            return "TypeError"
        count = len(args) if args is not None else arg_count
        want = 2 if attr == "__set__" else 1
        if count is not None:
            if attr == "__get__":
                if count < 1 or count > 2:
                    return "TypeError"
            elif count != want:
                return "TypeError"
        if args is None or not args:
            return None
        receiver = args[0]
        if receiver is None:
            if attr == "__get__" and len(args) == 2 and \
                    args[1] is not None:
                return None
            return "TypeError"
        if isinstance(receiver, _ConstInstance):
            owner = marker.cls
            in_mro = any(
                item is owner or (
                    isinstance(item, _ConstClass) and
                    isinstance(owner, _ConstClass) and
                    item.token == owner.token and
                    item.token != 0)
                for item in self._mro_list(receiver.cls))
            if not in_mro:
                return "TypeError"
            if attr in ("__get__", "__delete__") and \
                    marker.attr not in receiver.attrs and \
                    receiver.complete:
                return "AttributeError"
            return None
        if isinstance(receiver, (_ConstUnknown,
                                 _ConstBound)):
            return None
        # A class object, plain const, or other marker is not
        # an instance of the slot owner (a metaclass-subclass
        # instance would be a _ConstInstance above).
        return "TypeError"

    def _metaclass_data_descriptor(
            self, cls: _ConstClass, attr: str,
            ) -> tuple[str, Any] | None:
        """(state, value) when ``attr`` on the metaclass is a
        data descriptor (``__get__`` plus ``__set__`` or
        ``__delete__``, property included): it beats the
        class MRO on ``C.attr``. None when the metaclass has
        no such entry or it is provably non-data (the class
        MRO then wins). An unproven metaclass entry that
        could be a data descriptor is ``unknown``, never a
        clean fold of the class attribute."""
        meta = cls.metaclass
        if not isinstance(meta, _ConstClass):
            return None
        mwhere, mfound = self._method_lookup(meta, attr)
        if mwhere == "method":
            return None  # plain function: non-data
        if mwhere == "missing":
            return None
        if mwhere == "unknown":
            return "unknown", None
        if mwhere != "namespace":
            return None
        if isinstance(mfound, _ConstProperty):
            if mfound.fget is None:
                return "raise", "AttributeError"
            if isinstance(mfound.fget, _ConstFunction):
                if mfound.fget.stateful:
                    self.opaque = True
                kind = self._function_call_raise(
                    mfound.fget, 0, set(), bound_args=1)
                if kind is not None:
                    return "raise", kind
                known, value = self._function_call_result(
                    mfound.fget, [cls])
                return ("value", value) if known \
                    else ("exists", None)
            return "unknown", None
        if isinstance(mfound, (_ConstMemberDescriptor,
                               _ConstGetSetDescriptor)):
            # Stored directly on the metaclass: a data
            # descriptor whose get probes on the class object.
            if isinstance(mfound, _ConstMemberDescriptor):
                kind = self._member_descriptor_raise(
                    mfound, "__get__", [cls, meta], {}, 2, set())
            else:
                kind = self._getset_descriptor_raise(
                    mfound, "__get__", [cls, meta], {}, 2, set())
            return ("raise", kind) if kind else ("exists", None)
        if isinstance(mfound, _ConstInstance):
            dwhere, dget = self._method_lookup(
                mfound.cls, "__get__")
            if dwhere == "missing":
                return None  # no __get__: not a descriptor
            if dwhere == "unknown":
                return "unknown", None
            swhere, _s = self._method_lookup(
                mfound.cls, "__set__")
            delwhere, _d = self._method_lookup(
                mfound.cls, "__delete__")
            if swhere == "missing" and delwhere == "missing":
                return None  # non-data: class MRO wins
            if dwhere == "method":
                if getattr(dget, "stateful", False):
                    self.opaque = True
                kind = self._function_call_raise(
                    dget, 2, set(), bound_args=1)
                if kind is not None:
                    return "raise", kind
                known, value = self._function_call_result(
                    dget, [mfound, cls, meta])
                return ("value", value) if known \
                    else ("exists", None)
            return "unknown", None
        if isinstance(mfound, _ConstUnknown):
            return "unknown", None
        return None

    def _class_attr(self, cls: _ConstClass, attr: str,
                    ) -> tuple[str, Any]:
        """Attribute access on the class object itself."""
        # A metaclass __getattribute__ intercepts every load.
        kind, known, value, state = self._class_protocol_call(
            cls, "__getattribute__", 1, [attr])
        if kind is not None:
            return "raise", kind
        if state in ("method", "namespace"):
            return ("value", value) if known \
                else ("unknown", None)
        if state == "unknown":
            return "unknown", None
        # A data descriptor on the metaclass wins over every
        # entry in the class MRO on class access (type's
        # __getattribute__ consults it first); a non-data
        # descriptor / plain metaclass attribute loses to the
        # class MRO and is handled in the missing branch.
        meta_data = self._metaclass_data_descriptor(cls, attr)
        if meta_data is not None:
            return meta_data
        if attr in ("__name__", "__qualname__", "__bases__",
                    "__base__") and cls.metaclass in (None, type):
            # Structural type attributes: the twin/builtin
            # lookup would return a bound getset instead of
            # the actual name/bases hook bodies read.
            if attr in ("__name__", "__qualname__"):
                return "value", cls.name
            if attr == "__bases__":
                return "value", tuple(cls.bases) \
                    if cls.bases else (object,)
            return "value", cls.bases[0] \
                if cls.bases else object
        where, found = self._method_lookup(cls, attr)
        if where == "method":
            if found.kind in ("staticmethod", "classmethod"):
                return "value", self._descriptor_access(
                    found, cls)
            if found.kind == "property":
                return "unknown", None
            return "value", found  # plain function
        if where == "namespace":
            if isinstance(found, _ConstProperty):
                return "value", found
            if isinstance(found, _ConstInstance):
                dwhere, dget = self._method_lookup(
                    found.cls, "__get__")
                if dwhere == "method":
                    kind = self._function_call_raise(
                        dget, 2, set(), bound_args=1)
                    if kind is not None:
                        return "raise", kind
                    kind = self._defined_body_raise(
                        dget, [found, None, cls])
                    if kind is not None:
                        return "raise", kind
                    known, value = self._function_call_result(
                        dget, [found, None, cls])
                    return ("value", value) if known \
                        else ("unknown", None)
                if dwhere == "unknown":
                    return "unknown", None
            if isinstance(found, (_ConstFunction,
                                  _ConstDescriptor)):
                return "value", self._descriptor_access(
                    found, cls)
            return "value", found
        if where == "builtin":
            if callable(found):
                return "value", _ConstBound(cls, attr)
            for base in cls.bases:
                if isinstance(base, type):
                    getset = self._getset_descriptor(
                        base, attr)
                    if getset is not None:
                        return "value", getset
            return "value", found
        if where == "missing":
            # A __slots__ entry is the member descriptor
            # itself (``C.x.__get__(C())`` on an unset slot
            # raises), not an unproven exists.
            slot_owner = self._slot_owner(cls, attr)
            if slot_owner is not None:
                meta0 = cls.metaclass
                meta_property = False
                if isinstance(meta0, _ConstClass):
                    _w, _m = self._method_lookup(meta0, attr)
                    meta_property = _w == "namespace" and \
                        isinstance(_m, _ConstProperty)
                if not meta_property:
                    return "value", _ConstMemberDescriptor(
                        slot_owner, attr)
            # An attribute defined on the metaclass itself
            # (a property, a plain method, a descriptor)
            # is found before type's structural attributes:
            # C.__flags__ through a metaclass property, and
            # C.foo bound to the class object.
            meta = cls.metaclass
            if isinstance(meta, _ConstClass):
                mwhere, mfound = self._method_lookup(
                    meta, attr)
                if mwhere == "method":
                    return "value", _ConstBoundDescriptor(
                        mfound, cls, token=cls.token)
                if mwhere == "namespace":
                    if isinstance(mfound, _ConstProperty):
                        if mfound.fget is None:
                            return "raise", "AttributeError"
                        if isinstance(mfound.fget,
                                      _ConstFunction):
                            kind = self._function_call_raise(
                                mfound.fget, 0, set(),
                                bound_args=1)
                            if kind is not None:
                                return "raise", kind
                            kind = self._defined_body_raise(
                                mfound.fget, [cls])
                            if kind is not None:
                                return "raise", kind
                            known, value = \
                                self._function_call_result(
                                    mfound.fget, [cls])
                            return ("value", value) if known \
                                else ("exists", None)
                        return "exists", None
                    if isinstance(mfound, _ConstInstance):
                        dwhere, dget = self._method_lookup(
                            mfound.cls, "__get__")
                        if dwhere == "method":
                            kind = self._function_call_raise(
                                dget, 2, set(), bound_args=1)
                            if kind is not None:
                                return "raise", kind
                            kind = self._defined_body_raise(
                                dget, [mfound, cls, meta])
                            if kind is not None:
                                return "raise", kind
                            known, value = \
                                self._function_call_result(
                                    dget, [mfound, cls, meta])
                            return ("value", value) if known \
                                else ("exists", None)
                        if dwhere == "unknown":
                            return "unknown", None
                    if isinstance(mfound, (_ConstFunction,
                                           _ConstDescriptor)):
                        return "value", \
                            self._descriptor_access(
                                mfound, cls)
                    return "value", mfound
                if mwhere == "unknown":
                    return "unknown", None
            if attr == "__type_params__":
                return "value", tuple(cls.type_params)
            if attr == "__bases__":
                return "value", tuple(cls.bases) \
                    if cls.bases else (object,)
            if attr == "__base__":
                return "value", cls.bases[0] \
                    if cls.bases else object
            if attr in ("__name__", "__qualname__"):
                return "value", cls.name
            # A metaclass __getattr__ synthesizes missing
            # class attributes (and may raise instead).
            kind, known, value, state = \
                self._class_protocol_call(
                    cls, "__getattr__", 1, [attr])
            if kind is not None:
                return "raise", kind
            if state in ("method", "namespace"):
                return ("value", value) if known \
                    else ("exists", None)
            if state == "unknown":
                return "unknown", None
            # Structural attributes live on type itself, not
            # in the class namespace/MRO the lookup above
            # searched: C.__flags__ / __basicsize__ / __mro__
            # / __base__ / __bases__ / __dict__ load live on
            # every class object. The twin proves which;
            # the value itself stays unproven ("exists").
            if attr in ("__flags__", "__basicsize__",
                        "__itemsize__", "__dictoffset__",
                        "__weakrefoffset__", "__mro__",
                        "__base__", "__bases__", "__dict__",
                        "__module__", "__doc__"):
                return "exists", None
            twin = self._real_class(cls)
            if twin is not None:
                try:
                    getattr(twin, attr)
                except AttributeError:
                    pass
                except Exception:
                    return "unknown", None
                else:
                    return "exists", None
            if cls.complete:
                return "raise", "AttributeError"
            return "unknown", None
        return "unknown", None

    def _init_attrs(self, node: ast.FunctionDef,
                    ) -> tuple[dict, bool]:
        """(self-attr assignments, complete?) from an
        ``__init__`` body of simple statements."""
        attrs: dict[str, Any] = {}
        complete = True
        params = self._params(node.args)
        for stmt in node.body:
            if isinstance(stmt, ast.Pass) or (
                    isinstance(stmt, ast.Expr) and isinstance(
                        stmt.value, ast.Constant)):
                continue
            if isinstance(stmt, ast.Return):
                continue
            if isinstance(stmt, ast.Assign) and all(
                    isinstance(t, ast.Attribute) and
                    isinstance(t.value, ast.Name) and
                    node.args.args and
                    t.value.id == node.args.args[0].arg
                    for t in stmt.targets):
                known, value = self._const_value(stmt.value, {})
                for target in stmt.targets:
                    attrs[target.attr] = value if known \
                        else _ConstUnknown()
                continue
            if isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Attribute) and \
                    isinstance(stmt.target.value, ast.Name) and \
                    node.args.args and \
                    stmt.target.value.id == node.args.args[0].arg:
                if stmt.value is not None:
                    known, value = self._const_value(
                        stmt.value, {})
                    attrs[stmt.target.attr] = value if known \
                        else _ConstUnknown()
                continue
            complete = False
        return attrs, complete

    def _class_instantiation(
            self, marker: _ConstClass,
            args: list[Any] | None, kwargs: dict | None,
            arg_count: int | None = None,
            kwarg_names: set[str] | None = None,
            token: int = 0,
            ) -> tuple[str | None, Any, bool]:
        """(raise kind, instance/result or None, unknown?).
        Metaclass ``__call__``, ``__new__`` and ``__init__``
        hooks are checked against their method facts before
        any twin probe; a hook that may raise or return an
        unproven value makes the result unknown, never a
        guessed live instance."""
        if arg_count is None:
            arg_count = len(args) if args is not None else None
        if kwarg_names is None:
            kwarg_names = set(kwargs) if kwargs else set()
        # Metaclass __call__ intercepts instantiation.
        meta = marker.metaclass
        if isinstance(meta, _ConstClass):
            where, call = self._method_lookup(meta, "__call__")
            if where == "method" and arg_count is not None:
                kind = self._function_call_raise(
                    call, arg_count, kwarg_names, bound_args=1)
                if kind is not None:
                    return kind, None, False
                if args is not None:
                    kind = self._defined_body_raise(
                        call, [marker, *args], kwargs)
                    if kind is not None:
                        return kind, None, False
                known, value = self._function_call_result(
                    call, [marker, *(args or [])])
                if known:
                    return None, value, False
                return None, None, True
            if where == "unknown":
                return None, None, True
        # __new__ first.
        where, new = self._method_lookup(marker, "__new__")
        new_unknown = False
        if where == "method":
            if arg_count is not None:
                kind = self._function_call_raise(
                    new, arg_count, kwarg_names, bound_args=1)
                if kind is not None:
                    return kind, None, False
            if args is not None:
                kind = self._defined_body_raise(
                    new, [marker, *args], kwargs)
                if kind is not None:
                    return kind, None, False
            if new.return_known and not isinstance(
                    new.return_value, _ConstInstance):
                # __new__ returning a non-instance: __init__
                # does not run, the value is the result.
                return None, new.return_value, False
            if not new.return_known and \
                    new.identity_arg is None:
                new_unknown = True
        elif where == "unknown":
            new_unknown = True
        # __init__ next (only on an instance result).
        where, init = self._method_lookup(marker, "__init__")
        init_complete = True
        if where == "method":
            if arg_count is not None:
                kind = self._function_call_raise(
                    init, arg_count, kwarg_names, bound_args=1)
                if kind is not None:
                    return kind, None, False
            if args is not None:
                probe_instance = _ConstInstance(
                    marker, dict(marker.init_attrs),
                    token=0, complete=marker.complete)
                kind = self._defined_body_raise(
                    init, [probe_instance, *args], kwargs)
                if kind is not None:
                    return kind, None, False
            if init.return_known and \
                    init.return_value is not None:
                return "TypeError", None, False
            init_complete = marker.init_complete
        elif where == "builtin":
            # object.__init__ / builtin base __init__: twin
            # probe with known args; any arg to a plain class
            # raises whatever its value.
            if marker.bases in ((), (object,)):
                if arg_count:
                    return "TypeError", None, False
                if kwarg_names:
                    return "TypeError", None, False
            elif args is not None and kwargs is not None:
                real = self._real_class(marker)
                if real is None:
                    return None, None, True
                try:
                    real(*[self._copy_const(arg)
                           for arg in args],
                         **{key: self._copy_const(item)
                            for key, item in kwargs.items()})
                except Exception as exc:
                    return type(exc).__name__, None, False
            elif arg_count is not None and marker.bases and \
                    all(isinstance(base, type)
                        for base in marker.bases):
                # Arity-only probe on the twin with dummies
                # cannot prove value-dependent raises; only a
                # plain-object arity reject is proven above.
                pass
        elif where == "unknown":
            return None, None, True
        if new_unknown:
            return None, None, True
        attrs: dict[str, Any] = {}
        complete = marker.complete and init_complete
        # Init attrs from this class and defined bases.
        stack = [marker]
        seen: set[int] = set()
        while stack:
            current = stack.pop()
            if id(current) in seen:
                continue
            seen.add(id(current))
            for key, value in current.init_attrs.items():
                attrs.setdefault(key, value)
            for base in current.bases:
                if isinstance(base, _ConstClass):
                    stack.append(base)
        base_value = None
        if args is not None and len(args) == 1 and \
                not kwargs and marker.bases and \
                isinstance(marker.bases[0], type) and \
                marker.bases[0] in (int, float, complex, str,
                                    bytes, bytearray, list,
                                    dict, set, frozenset,
                                    tuple, bool):
            try:
                base_value = marker.bases[0](
                    self._copy_const(args[0]))
            except Exception:
                base_value = None
        instance = _ConstInstance(
            marker, attrs, token=token, complete=complete,
            base_value=base_value)
        return None, instance, False

    def _instance_call(
            self, instance: _ConstInstance,
            args: list[Any] | None, kwargs: dict | None,
            arg_count: int | None = None,
            kwarg_names: set[str] | None = None,
            ) -> tuple[str | None, Any, bool]:
        """Calling a defined-class instance: ``__call__``
        missing/raising/arity, else its known return."""
        if arg_count is None:
            arg_count = len(args) if args is not None else None
        if kwarg_names is None:
            kwarg_names = set(kwargs) if kwargs else set()
        where, call = self._method_lookup(
            instance.cls, "__call__")
        if where == "method":
            if getattr(call, "stateful", False):
                self.opaque = True
            if arg_count is not None:
                kind = self._function_call_raise(
                    call, arg_count, kwarg_names, bound_args=1)
                if kind is not None:
                    return kind, None, False
            if args is not None:
                kind, known, value = \
                    self._function_body_probe(
                        call, [instance, *args], kwargs)
                if kind is not None:
                    return kind, None, False
                if known:
                    return None, value, False
            known, value = self._function_call_result(
                call, [instance, *(args or [])])
            return None, value if known else None, not known
        if where == "namespace":
            # __call__ = lambda s, v: ... / staticmethod /
            # a callable instance stored in the class body.
            if isinstance(call, _ConstFunction):
                bound = 0 if call.kind == "staticmethod" else 1
                if arg_count is not None:
                    kind = self._function_call_raise(
                        call, arg_count, kwarg_names,
                        bound_args=bound)
                    if kind is not None:
                        return kind, None, False
                if args is not None:
                    kind, known, value = \
                        self._function_body_probe(
                            call,
                            ([instance] if bound else [])
                            + list(args), kwargs)
                    if kind is not None:
                        return kind, None, False
                    if known:
                        return None, value, False
                known, value = self._function_call_result(
                    call, [instance, *(args or [])])
                return None, value if known else None, \
                    not known
            if isinstance(call, _ConstDescriptor):
                wrapped = call.wrapped
                if isinstance(wrapped, _ConstFunction):
                    receiver = instance.cls if \
                        call.kind == "classmethod" else None
                    if args is not None:
                        kind, known, value = \
                            self._function_body_probe(
                                wrapped,
                                ([receiver]
                                 if receiver is not None
                                 else []) + list(args), kwargs)
                        if kind is not None:
                            return kind, None, False
                        if known:
                            return None, value, False
                    return None, None, True
                if isinstance(wrapped, _ConstInstance):
                    return self._instance_call(
                        wrapped, args, kwargs,
                        arg_count=arg_count,
                        kwarg_names=kwarg_names)
                if not self._is_callable_const(wrapped):
                    return "TypeError", None, False
                return None, None, True
            if isinstance(call, _ConstInstance):
                return self._instance_call(
                    call, args, kwargs, arg_count=arg_count,
                    kwarg_names=kwarg_names)
            if isinstance(call, (_ConstUnknown, _ConstBound)):
                return None, None, True
            return "TypeError", None, False
        if where == "missing":
            return "TypeError", None, False
        if where == "builtin":
            return None, None, True
        return None, None, True

    # -- defined-instance protocol (re-Breaker10) ----------------
    def _protocol_call(self, instance: _ConstInstance,
                       dunder: str, arg_count: int = 0,
                       args: list[Any] | None = None,
                       ) -> tuple[str | None, bool, Any, str]:
        """(raise kind, return known?, return value, state) for
        invoking a dunder protocol on a defined instance.
        State: ``method``/``namespace`` (defined in the class),
        ``builtin`` (inherited from a builtin base), ``missing``
        (provably absent), ``unknown``. A defined method's
        deterministic raise / arity mismatch is the kind; a
        namespace non-callable (``__hash__ = None``) is
        TypeError. Twin dummies return None, so protocol
        raises must be proven here, never by twin probe."""
        if args is None and arg_count == 0:
            args = []
        where, found = self._method_lookup(instance.cls, dunder)
        if where == "method":
            if getattr(found, "stateful", False):
                # Counter protocol: succeeds once, may raise
                # on a later use. Dynamic, never clean.
                self.opaque = True
            kind = self._function_call_raise(
                found, arg_count, set(), bound_args=1)
            if kind is not None:
                return kind, False, None, "method"
            if args is not None:
                kind, known, value = \
                    self._function_body_probe(
                        found, [instance, *args])
                if kind is not None:
                    return kind, False, None, "method"
                if known:
                    return None, True, value, "method"
            known, value = self._function_call_result(
                found, [instance] + list(
                    args if args is not None
                    else [None] * arg_count))
            return None, known, value, "method"
        if where == "namespace":
            if isinstance(found, _ConstFunction) and \
                    found.stateful:
                self.opaque = True
            if isinstance(found, _ConstDescriptor) and \
                    isinstance(found.wrapped, _ConstFunction) \
                    and found.wrapped.stateful:
                self.opaque = True
            if isinstance(found, _ConstDescriptor):
                # __bool__ = staticmethod(fn) / classmethod(fn)
                # / staticmethod(1): unwrap, then prove like
                # the wrapped value with the right receiver.
                wrapped = found.wrapped
                receiver = instance.cls if \
                    found.kind == "classmethod" else None
                if isinstance(wrapped, _ConstFunction):
                    bound = 1 if receiver is not None else 0
                    kind = self._function_call_raise(
                        wrapped, arg_count, set(),
                        bound_args=bound)
                    if kind is not None:
                        return kind, False, None, "namespace"
                    if args is not None:
                        kind, known, value = \
                            self._function_body_probe(
                                wrapped,
                                ([receiver]
                                 if receiver is not None
                                 else []) + list(args))
                        if kind is not None:
                            return kind, False, None, \
                                "namespace"
                        if known:
                            return None, True, value, \
                                "namespace"
                    known, value = self._function_call_result(
                        wrapped,
                        ([receiver] if receiver is not None
                         else []) + list(
                            args if args is not None
                            else [None] * arg_count))
                    return None, known, value, "namespace"
                if isinstance(wrapped, _ConstInstance):
                    call_args = ([receiver]
                                 if receiver is not None else []) \
                        + list(args if args is not None
                               else [None] * arg_count)
                    kind, value, unknown = self._instance_call(
                        wrapped, call_args, {},
                        arg_count=len(call_args),
                        kwarg_names=set())
                    return kind, not unknown, value, "namespace"
                if isinstance(wrapped, _ConstBound) and \
                        wrapped.builtin is not None:
                    probe_args = (
                        [receiver] if receiver is not None
                        else []) + [None] * arg_count
                    try:
                        self._safe_builtin_call(
                            wrapped.builtin, probe_args, {})
                    except Exception as exc:
                        return (type(exc).__name__, False, None,
                                "namespace")
                    return None, False, None, "namespace"
                if not self._is_callable_const(wrapped):
                    return "TypeError", False, None, "namespace"
                return None, False, None, "unknown"
            if isinstance(found, _ConstFunction):
                bound = 0 if found.kind == "staticmethod" else 1
                kind = self._function_call_raise(
                    found, arg_count, set(), bound_args=bound)
                if kind is not None:
                    return kind, False, None, "namespace"
                if args is not None:
                    kind, known, value = \
                        self._function_body_probe(
                            found,
                            ([instance] if bound else [])
                            + list(args))
                    if kind is not None:
                        return kind, False, None, "namespace"
                    if known:
                        return None, True, value, "namespace"
                known, value = self._function_call_result(
                    found, [instance] + list(
                        args if args is not None
                        else [None] * arg_count))
                return None, known, value, "namespace"
            if isinstance(found, _ConstInstance):
                kind, value, unknown = self._instance_call(
                    found, list(args) if args is not None
                    else [None] * arg_count, {},
                    arg_count=arg_count, kwarg_names=set())
                return kind, not unknown, value, "namespace"
            if isinstance(found, (_ConstUnknown, _ConstBound)):
                return None, False, None, "unknown"
            return "TypeError", False, None, "namespace"
        if where == "builtin":
            return None, False, None, "builtin"
        if where == "missing":
            return None, False, None, "missing"
        return None, False, None, "unknown"

    def _hash_raise(self, value: Any) -> str | None:
        """Kind if hashing const ``value`` provably raises:
        ``__hash__ = None``, a raising / non-int-returning
        ``__hash__``, implicit unhashability from a defined
        ``__eq__``, an unhashable builtin base, or a tuple
        containing an unhashable element. The marker's own
        identity hash must never prove hashability."""
        if isinstance(value, _ConstInstance):
            kind, known, result, state = self._protocol_call(
                value, "__hash__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and not isinstance(result, int):
                    return "TypeError"
                return None
            if state == "unknown":
                return None
            # Implicit: defining __eq__ in a class body sets
            # __hash__ = None there unless __hash__ is also
            # defined in that same class.
            stack = [value.cls] if isinstance(
                value.cls, _ConstClass) else []
            seen: set[int] = set()
            while stack:
                current = stack.pop()
                if id(current) in seen:
                    continue
                seen.add(id(current))
                defines_eq = "__eq__" in current.method_info \
                    or "__eq__" in current.namespace
                defines_hash = "__hash__" in current.method_info \
                    or "__hash__" in current.namespace
                if defines_eq and not defines_hash:
                    return "TypeError"
                stack.extend(
                    base for base in current.bases
                    if isinstance(base, _ConstClass))
            try:
                hash(self._copy_const(value))
            except Exception as exc:
                return type(exc).__name__
            return None
        if isinstance(value, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(value, "__hash__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and not isinstance(result, int):
                    return "TypeError"
                return None
            return None
        if isinstance(value, (tuple, frozenset)):
            for item in value:
                kind = self._hash_raise(item)
                if kind is not None:
                    return kind
            return None
        try:
            hash(self._copy_const(value))
        except Exception as exc:
            return type(exc).__name__
        return None


    def _hash_value(self, value: Any) -> int | None:
        """Provable ``hash(value)`` or None: a defined
        ``__hash__`` with a known int return, a builtin-base
        instance with no defined hash/eq (hash of its base
        value), or a plain hashable const. Identity hashes
        (plain defined instances, classes, functions) are
        unproven, never guessed."""
        if isinstance(value, _ConstInstance):
            kind, known, result, state = self._protocol_call(
                value, "__hash__")
            if kind is not None:
                return None
            if state in ("method", "namespace"):
                if known and isinstance(result, int):
                    return -2 if result == -1 else result
                return None
            if state == "unknown":
                return None
            if value.base_value is not None:
                # A defined __eq__ without __hash__ in the
                # same class makes it unhashable (owned by
                # _hash_raise); the base hash otherwise.
                stack = [value.cls] if isinstance(
                    value.cls, _ConstClass) else []
                seen: set[int] = set()
                while stack:
                    current = stack.pop()
                    if id(current) in seen:
                        continue
                    seen.add(id(current))
                    if ("__eq__" in current.method_info
                            or "__eq__" in current.namespace) \
                            and "__hash__" not in \
                            current.method_info \
                            and "__hash__" not in \
                            current.namespace:
                        return None
                    stack.extend(
                        base for base in current.bases
                        if isinstance(base, _ConstClass))
                try:
                    return hash(value.base_value)
                except Exception:
                    return None
            return None
        if isinstance(value, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(value, "__hash__")
            if kind is None and state in ("method",
                                          "namespace") \
                    and known and isinstance(result, int):
                return -2 if result == -1 else result
            return None
        if isinstance(value, (tuple, frozenset)):
            element_hashes = [self._hash_value(item)
                              for item in value]
            if all(item_hash is not None
                   for item_hash in element_hashes):
                class _HashBox:
                    def __init__(self, hashed: int) -> None:
                        self._hashed = hashed
                    def __hash__(self) -> int:
                        return self._hashed
                try:
                    if isinstance(value, tuple):
                        return hash(tuple(
                            _HashBox(item_hash)  # type: ignore[arg-type]
                            for item_hash in element_hashes))
                    return hash(frozenset(
                        _HashBox(item_hash)  # type: ignore[arg-type]
                        for item_hash in element_hashes))
                except Exception:
                    return None
            if any(isinstance(item, (_ConstInstance,
                                     _ConstClass,
                                     _ConstFunction,
                                     _ConstBound,
                                     _ConstDescriptor,
                                     _ConstBoundDescriptor,
                                     _ConstProperty, _ConstGen,
                                     _ConstIter, _ConstContext,
                                     _ConstExc, _ConstDictView,
                                     _ConstGenericAlias,
                                     _ConstUnion, _ConstSuper,
                                     _ConstTypeAlias,
                                     _ConstTypeParam,
                                     _ConstCode, _ConstUnknown,
                                     _ConstMemoryView))
                   for item in value):
                return None
            try:
                return hash(value)
            except Exception:
                return None
        if isinstance(value, (bool, int, float, complex, str,
                              bytes, type(None), range, slice,
                              type)):
            try:
                return hash(value)
            except Exception:
                return None
        return None

    def _collision_eq_raise(self, existing: Any,
                            new: Any) -> str | None:
        """Kind if inserting/looking up ``new`` among
        ``existing`` set/dict entries provably raises through
        a hash-collision ``__eq__``: provably equal hashes,
        no identity shortcut, and the equality protocol
        (or its result's truth test) provably raises."""
        new_hash = self._hash_value(new)
        if new_hash is None:
            return None
        for item in existing:
            if item is new:
                continue
            if isinstance(item, _ConstInstance) and \
                    isinstance(new, _ConstInstance) and \
                    item.token == new.token and \
                    item.token != 0:
                continue  # identity shortcut
            if isinstance(item, _ConstClass) and \
                    isinstance(new, _ConstClass) and \
                    item.token == new.token and \
                    item.token != 0:
                continue
            if self._hash_value(item) != new_hash:
                continue
            kind = self._compare_raise(new, item, ast.Eq())
            if kind is not None:
                return kind
            known, result = self._compare_result(
                new, item, ast.Eq())
            if known:
                kind = self._truth_raise_value(result)
                if kind is not None:
                    return kind
        return None

    def _insertion_collision_raise(
            self, items: Any) -> str | None:
        """Kind if inserting ``items`` in order into a fresh
        set/dict provably raises (hash or collision eq)."""
        prior: list[Any] = []
        for item in items:
            kind = self._hash_raise(item)
            if kind is not None:
                return kind
            kind = self._collision_eq_raise(prior, item)
            if kind is not None:
                return kind
            prior.append(item)
        return None

    def _container_items(self, value: Any) -> list[Any] | None:
        """Items a const iterable yields for set/dict
        collision purposes, or None when unproven."""
        if isinstance(value, (list, tuple, set, frozenset)):
            return list(value)
        if isinstance(value, dict):
            return list(value)
        if isinstance(value, _ConstMappingProxy):
            return list(value.mapping)
        if isinstance(value, _ConstDictView):
            if value.kind == "values":
                return list(value.mapping.values())
            if value.kind == "items":
                return list(value.mapping.items())
            return list(value.mapping)
        if isinstance(value, _ConstIter):
            return list(value.items) \
                if value.items is not None else None
        if isinstance(value, _ConstGen):
            return list(value.items) \
                if value.items is not None else None
        if isinstance(value, range):
            return list(value) if len(value) <= 10000 else None
        if isinstance(value, (str, bytes, bytearray)):
            return list(value)
        if isinstance(value, _ConstInstance) and \
                isinstance(value.base_value,
                           (list, tuple, set, frozenset, dict)):
            return list(value.base_value)
        if isinstance(value, _ConstInstance):
            items = self._defined_iter_items(value)
            return list(items) if items is not None else None
        return None

    def _value_items(self, value: Any,
                     depth: int = 0) -> tuple | None:
        """Items a const value would yield, if provable."""
        if depth > 4:
            return None
        if isinstance(value, _ConstIter):
            return value.items
        if isinstance(value, _ConstGen):
            return () if value.closed else value.items
        if isinstance(value, _ConstMappingProxy):
            return tuple(value.mapping)
        if isinstance(value, _ConstDictView):
            if value.kind == "keys":
                return tuple(value.mapping)
            if value.kind == "values":
                return tuple(value.mapping.values())
            return tuple(value.mapping.items())
        if isinstance(value, range):
            return tuple(value) if len(value) <= 10000 else None
        if isinstance(value, (list, tuple, set, frozenset,
                              dict, str, bytes, bytearray)):
            return tuple(self._copy_const(value))
        if isinstance(value, _ConstInstance):
            return self._defined_iter_items(value, depth + 1)
        return None

    def _defined_iter_items(self, value: _ConstInstance,
                            depth: int = 0) -> tuple | None:
        """Provable items of a defined instance's iteration:
        a simple generator ``__iter__``'s yields, an
        ``__iter__`` returning a provable iterable, or a
        builtin-base value with no defined ``__iter__``."""
        if depth > 4:
            return None
        where, found = self._method_lookup(value.cls, "__iter__")
        if where == "method" and found.yields is not None:
            return found.yields
        kind, known, result, state = self._protocol_call(
            value, "__iter__")
        if kind is not None:
            return None
        if state in ("method", "namespace"):
            if known:
                if isinstance(result, _ConstInstance) and \
                        result.token == value.token and \
                        result.token != 0:
                    return None  # __iter__ returns self: __next__
                if self._is_iterator_value(result) is False:
                    return None  # TypeError at iter(): raise owns
                return self._value_items(result, depth + 1)
            return None
        if state == "unknown":
            return None
        if value.base_value is not None:
            return self._value_items(value.base_value, depth + 1)
        return None

    def _container_method_collision_raise(
            self, obj: Any, attr: str, args: list[Any],
            kwargs: dict[str, Any]) -> str | None:
        """Hash-collision ``__eq__`` raise for a set/frozenset/
        dict/dict-view method call on const operands: the
        twin simulation preserves marker identity, so its
        hash never collides and the eq never runs there."""
        existing: list[Any] | None = None
        if isinstance(obj, (set, frozenset)):
            existing = list(obj)
        elif isinstance(obj, dict):
            existing = list(obj)
        elif isinstance(obj, _ConstDictView):
            if obj.kind == "values":
                existing = list(obj.mapping.values())
            elif obj.kind == "items":
                existing = list(obj.mapping.items())
            else:
                existing = list(obj.mapping)
        elif isinstance(obj, _ConstInstance) and \
                isinstance(obj.base_value,
                           (set, frozenset, dict)):
            # A defined method override owns the call; the
            # builtin slot only runs when none is defined.
            where, _found = self._method_lookup(obj.cls, attr)
            if where in ("method", "namespace", "unknown"):
                return None
            existing = list(obj.base_value)
        if obj is dict and attr == "fromkeys" and args:
            items = self._container_items(args[0])
            if items is None:
                return None
            return self._insertion_collision_raise(items)
        if existing is None:
            return None
        if attr in ("add", "discard", "remove", "get", "pop",
                    "setdefault", "__contains__"):
            if not args:
                return None
            return self._collision_eq_raise(existing, args[0])
        if attr in ("issubset", "issuperset"):
            if len(args) != 1 or kwargs:
                return "TypeError"
            arg = args[0]
            items = self._container_items(arg)
            if items is None:
                return None
            arg_set_like = isinstance(
                arg, (set, frozenset, _ConstDictView)) or (
                    isinstance(arg, _ConstInstance) and
                    isinstance(arg.base_value,
                               (set, frozenset)))
            if attr == "issubset":
                if arg_set_like and len(existing) > len(items):
                    return None  # size decides, no eq runs
                if not arg_set_like:
                    # A non-set iterable is converted to a set
                    # first: hashing / insertion collision of
                    # its elements runs before the subset test.
                    kind = self._insertion_collision_raise(items)
                    if kind is not None:
                        return kind
                for item in existing:
                    kind = self._collision_eq_raise(items, item)
                    if kind is not None:
                        return kind
                return None
            if arg_set_like and len(existing) < len(items):
                return None  # size decides, no eq runs
            for item in items:
                kind = self._hash_raise(item)
                if kind is not None:
                    return kind
                kind = self._collision_eq_raise(existing, item)
                if kind is not None:
                    return kind
            return None
        if attr == "isdisjoint":
            # isdisjoint hashes each argument element and
            # looks it up, stopping at the first common
            # element: a raising __hash__ (keys/set/frozenset)
            # or, for an items view, a value __eq__ on the
            # matched key raises before any later element.
            if len(args) != 1 or kwargs:
                return "TypeError"
            if isinstance(obj, dict) or (
                    isinstance(obj, _ConstDictView) and
                    obj.kind == "values") or (
                    isinstance(obj, _ConstInstance) and
                    isinstance(obj.base_value, dict)):
                return None  # no isdisjoint slot; twin owns it
            arg = args[0]
            kind = self._iter_raise_value(arg)
            if kind is not None:
                return kind
            items = self._container_items(arg)
            if items is None:
                return None
            mapping = obj.mapping if isinstance(
                obj, _ConstDictView) else None
            for item in items:
                kind = self._hash_raise(item)
                if kind is not None:
                    return kind
                if mapping is not None and obj.kind == "items":
                    if not isinstance(item, tuple) or \
                            len(item) != 2:
                        continue  # never a member, no eq
                    key, value = item
                    kind = self._collision_eq_raise(
                        list(mapping), key)
                    if kind is not None:
                        return kind
                    matched: Any = None
                    matched_found = False
                    unknown_match = False
                    for map_key, map_value in mapping.items():
                        if map_key is key or (
                                isinstance(key, _ConstInstance)
                                and isinstance(
                                    map_key, _ConstInstance)
                                and key.token == map_key.token
                                and key.token != 0):
                            matched = map_value
                            matched_found = True
                            break
                        key_hash = self._hash_value(key)
                        map_hash = self._hash_value(map_key)
                        if key_hash is not None and \
                                map_hash is not None and \
                                key_hash != map_hash:
                            continue
                        known_eq, eq_result = \
                            self._compare_result(
                                key, map_key, ast.Eq())
                        if known_eq:
                            truth = self._truth_of_value(
                                eq_result)
                            if truth is True:
                                matched = map_value
                                matched_found = True
                                break
                            if truth is None:
                                unknown_match = True
                            continue
                        try:
                            outcome = self._apply_compare(
                                ast.Eq(),
                                self._copy_const(key),
                                self._copy_const(map_key))
                        except Exception:
                            outcome = None
                        if outcome is True:
                            matched = map_value
                            matched_found = True
                            break
                        if outcome is None:
                            unknown_match = True
                    if not matched_found:
                        if unknown_match:
                            return None
                        continue
                    if isinstance(matched, _ConstInstance) \
                            and isinstance(
                                value, _ConstInstance) and \
                            matched.token == value.token and \
                            matched.token != 0:
                        return None  # common element: stops
                    kind = self._compare_raise(
                        matched, value, ast.Eq())
                    if kind is not None:
                        return kind
                    known_eq, eq_result = \
                        self._compare_result(
                            matched, value, ast.Eq())
                    if known_eq:
                        truth = self._truth_of_value(eq_result)
                        if truth is True:
                            return None  # common: stops
                        if truth is None:
                            return self._truth_raise_value(
                                eq_result)
                        continue
                    try:
                        outcome = self._apply_compare(
                            ast.Eq(),
                            self._copy_const(matched),
                            self._copy_const(value))
                    except Exception:
                        return None
                    if outcome is True:
                        return None  # common: stops
                    if outcome is None:
                        return None
                    continue
                kind = self._collision_eq_raise(existing, item)
                if kind is not None:
                    return kind
                # Provably common stops the scan; provably
                # absent continues; anything else leaves
                # later elements unproven.
                common: bool | None = False
                item_hash = self._hash_value(item)
                for entry in existing:
                    if entry is item or (
                            isinstance(item, _ConstInstance)
                            and isinstance(
                                entry, _ConstInstance)
                            and item.token == entry.token
                            and item.token != 0):
                        common = True
                        break
                    entry_hash = self._hash_value(entry)
                    if item_hash is not None and \
                            entry_hash is not None and \
                            item_hash != entry_hash:
                        continue
                    known_eq, eq_result = \
                        self._compare_result(
                            item, entry, ast.Eq())
                    if known_eq:
                        truth = self._truth_of_value(eq_result)
                        if truth is True:
                            common = True
                            break
                        if truth is None:
                            common = None
                        continue
                    try:
                        outcome = self._apply_compare(
                            ast.Eq(), self._copy_const(item),
                            self._copy_const(entry))
                    except Exception:
                        outcome = None
                    if outcome is True:
                        common = True
                        break
                    if outcome is None:
                        common = None
                if common is True:
                    return None
                if common is None:
                    return None
            return None
        if attr in ("union", "intersection", "difference",
                    "symmetric_difference",
                    "update", "intersection_update",
                    "difference_update",
                    "symmetric_difference_update"):
            prior = list(existing)
            for arg in args:
                items = self._container_items(arg)
                if items is None:
                    continue
                for item in items:
                    kind = self._hash_raise(item) \
                        if attr in ("union", "update") \
                        else None
                    if kind is not None:
                        return kind
                    kind = self._collision_eq_raise(
                        existing, item)
                    if kind is not None:
                        return kind
                    if attr in ("union", "update",
                                "symmetric_difference",
                                "symmetric_difference_update"):
                        kind = self._collision_eq_raise(
                            prior, item)
                        if kind is not None:
                            return kind
                        prior.append(item)
            if attr == "update" and kwargs:
                for key in kwargs:
                    kind = self._collision_eq_raise(
                        prior, key)
                    if kind is not None:
                        return kind
                    prior.append(key)
            return None
        return None

    def _binop_collision_raise(self, op: ast.operator,
                               left: Any,
                               right: Any) -> str | None:
        """Hash-collision ``__eq__`` raise for a set/frozenset/
        dict/dict-view binary operation on const operands."""
        if not isinstance(op, (ast.BitOr, ast.BitAnd,
                               ast.Sub, ast.BitXor)):
            return None
        def items_of(value: Any) -> list[Any] | None:
            if isinstance(value, (set, frozenset, dict)):
                return list(value)
            if isinstance(value, _ConstDictView):
                return list(value.mapping)
            if isinstance(value, _ConstInstance) and \
                    isinstance(value.base_value,
                               (set, frozenset, dict)):
                where, _found = self._method_lookup(
                    value.cls,
                    {ast.BitOr: "__or__",
                     ast.BitAnd: "__and__",
                     ast.Sub: "__sub__",
                     ast.BitXor: "__xor__"}[type(op)])
                if where in ("method", "namespace",
                             "unknown"):
                    return None
                return list(value.base_value)
            return None
        left_items = items_of(left)
        right_items = items_of(right)
        if left_items is None or right_items is None:
            return None
        # dict | dict and set union insert right into a copy
        # of left; intersection/difference/symmetric
        # difference look each side up in the other. Either
        # way a provable hash collision pair compares eq.
        prior = list(left_items)
        for item in right_items:
            kind = self._collision_eq_raise(prior, item)
            if kind is not None:
                return kind
            prior.append(item)
        return None

    def _repr_element_raise(self, value: Any,
                            seen: frozenset = frozenset(),
                            ) -> str | None:
        """Kind if repr/str of a container const provably
        raises through an element's ``__repr__`` (container
        repr always uses element repr, dict keys and values
        included, nested containers recursed)."""
        if id(value) in seen:
            return None
        seen = seen | {id(value)}
        if isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                kind = self._repr_element_raise(item, seen)
                if kind is not None:
                    return kind
            return None
        if isinstance(value, dict):
            for key, item in value.items():
                kind = self._repr_element_raise(key, seen)
                if kind is not None:
                    return kind
                kind = self._repr_element_raise(item, seen)
                if kind is not None:
                    return kind
            return None
        if isinstance(value, _ConstDictView):
            for key, item in value.mapping.items():
                kind = self._repr_element_raise(key, seen)
                if kind is not None:
                    return kind
                if value.kind in ("values", "items"):
                    kind = self._repr_element_raise(
                        item, seen)
                    if kind is not None:
                        return kind
            return None
        if isinstance(value, (_ConstInstance, _ConstClass)):
            return self._format_raise_value(value, 114)
        return None

    def _index_raise_value(self, value: Any) -> str | None:
        """Kind if using const ``value`` as an index provably
        raises: raising / non-int-returning ``__index__``, or
        no index protocol at all on a complete defined
        instance."""
        if not isinstance(value, _ConstInstance):
            return None
        kind, known, result, state = self._protocol_call(
            value, "__index__")
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            if known and not isinstance(result, int):
                return "TypeError"
            return None
        if state in ("unknown", "builtin"):
            return None
        if value.base_value is not None:
            return None
        return "TypeError" if value.complete else None

    def _truth_of_value(self, value: Any) -> bool | None:
        """Provable truth of a const value, honouring defined
        ``__bool__`` / ``__len__`` facts; None = unproven
        (including a protocol that provably raises — the
        raise itself is ``_truth_raise_value``'s proof)."""
        if isinstance(value, _ConstInstance):
            kind, known, result, state = self._protocol_call(
                value, "__bool__")
            if kind is not None:
                return None
            if state in ("method", "namespace"):
                return result if known and isinstance(
                    result, bool) else None
            if state == "unknown":
                return None
            kind, known, result, state = self._protocol_call(
                value, "__len__")
            if kind is not None:
                return None
            if state in ("method", "namespace"):
                return bool(result) if known and isinstance(
                    result, int) and 0 <= result <= sys.maxsize \
                    else None
            if state == "unknown":
                return None
            if value.base_value is not None:
                return bool(value.base_value)
            return True if value.complete else None
        if isinstance(value, _ConstClass):
            # Truth of the class object goes through the
            # metaclass __bool__ / __len__, not the class body.
            kind, known, result, state = \
                self._class_protocol_call(value, "__bool__")
            if kind is not None:
                return None
            if state in ("method", "namespace"):
                return result if known and isinstance(
                    result, bool) else None
            if state == "unknown":
                return None
            kind, known, result, state = \
                self._class_protocol_call(value, "__len__")
            if kind is not None:
                return None
            if state in ("method", "namespace"):
                return bool(result) if known and isinstance(
                    result, int) and 0 <= result <= sys.maxsize \
                    else None
            if state == "unknown":
                return None
            return True
        if isinstance(value, _ConstUnknown):
            return None
        try:
            return bool(value)
        except Exception:
            return None

    def _truth_raise_value(self, value: Any) -> str | None:
        """Kind if truth-testing const ``value`` provably
        raises: raising / non-bool-returning ``__bool__``, or
        (with no ``__bool__``) raising / invalid ``__len__``."""
        if isinstance(value, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(value, "__bool__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and not isinstance(result, bool):
                    return "TypeError"
                return None
            if state == "unknown":
                return None
            kind, known, result, state = \
                self._class_protocol_call(value, "__len__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known:
                    return self._len_result_raise(result)[0]
            return None
        if not isinstance(value, _ConstInstance):
            return None
        kind, known, result, state = self._protocol_call(
            value, "__bool__")
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            if known and not isinstance(result, bool):
                return "TypeError"
            return None
        if state == "unknown":
            return None
        kind, known, result, state = self._protocol_call(
            value, "__len__")
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            if known:
                return self._len_result_raise(result)[0]
        return None

    def _truth_raise(self, node: ast.AST,
                     env: dict[str, Any]) -> str | None:
        """Kind if evaluating ``node`` in a truth context
        (``if`` / ``assert`` / ``not`` / BoolOp operand /
        guard / condition) provably raises at the truth
        test itself. A BoolOp truth-checks every operand
        that evaluation reaches, the last included when the
        BoolOp itself is the tested value."""
        if isinstance(node, ast.BoolOp):
            definite = True
            for operand in node.values:
                if definite:
                    kind = self._truth_raise(operand, env)
                    if kind is not None:
                        return kind
                truth = self._const_truth(operand, env)
                if isinstance(node.op, ast.And) \
                        and truth is False:
                    return None
                if isinstance(node.op, ast.Or) \
                        and truth is True:
                    return None
                if truth is None:
                    definite = False
            return None
        known, value = self._const_value(node, env)
        if known:
            return self._truth_raise_value(value)
        return None

    def _is_iterator_value(self, value: Any,
                           ) -> bool | None:
        """True/False/None: is const ``value`` provably an
        iterator (has ``__next__``), provably not one (a
        mere iterable container, a scalar, a descriptor),
        or unproven. ``__iter__`` must return an iterator:
        returning ``[1]`` raises TypeError at iter() time,
        and ``next([1])`` / ``next([1], 2)`` likewise."""
        if isinstance(value, (_ConstIter, _ConstGen,
                              _ConstSentinelIter)):
            return True
        if isinstance(value, _ConstInstance):
            _k, _known, _r, state = self._protocol_call(
                value, "__next__")
            if state in ("method", "namespace", "builtin"):
                return True
            if state == "missing":
                return False
            return None
        if isinstance(value, _ConstClass):
            _k, _known, _r, state = \
                self._class_protocol_call(value, "__next__")
            if state in ("method", "namespace", "builtin"):
                return True
            if state == "missing":
                return False
            return None
        if isinstance(value, _ConstSuper):
            state, _result = self._super_attr(
                value, "__next__")
            if state in ("value", "exists"):
                return True
            if state == "raise":
                return False
            return None
        if isinstance(value, _ConstUnknown):
            return None
        if isinstance(value, _ConstBound):
            return False  # a bound method is not an iterator
        if isinstance(value, (_ConstFunction, _ConstProperty,
                              _ConstDescriptor,
                              _ConstBoundDescriptor,
                              _ConstDictView, _ConstMappingProxy,
                              _ConstMemoryView, _ConstExc,
                              _ConstCode, _ConstTraceback,
                              _ConstFrame, _ConstTypeAlias,
                              _ConstTypeParam, _ConstGenericAlias,
                              _ConstUnion, _ConstContext)):
            return False
        # Plain const: an iterator type carries __next__ on
        # the type; containers/scalars/types do not.
        return hasattr(type(value), "__next__")

    def _iterator_instance(
            self, value: Any,
            ) -> tuple[str | None, Any]:
        """(raise kind, iterator instance or None) for
        ``iter(value)`` on a defined instance: the provable
        iterator object when ``__iter__`` returns a known
        defined instance (itself included), else None when
        the iterator is plain/unknown/sequence-protocol."""
        if not isinstance(value, _ConstInstance):
            return None, None
        where, found = self._method_lookup(value.cls, "__iter__")
        if where == "method" and found.yields is not None:
            return None, _ConstGen(found.yields)
        kind, known, result, state = self._protocol_call(
            value, "__iter__")
        if kind is not None:
            return kind, None
        if state in ("method", "namespace"):
            if known:
                # __iter__ must return an iterator, not a
                # mere iterable: returning [1] / (1,) / {}
                # / {1} / 'ab' / range(2) / b'ab' / a dict
                # view / a memoryview raises TypeError.
                if self._is_iterator_value(result) is False:
                    return "TypeError", None
                if isinstance(result, _ConstInstance):
                    return None, result
                if isinstance(result, _ConstGen):
                    return None, result
            return None, None
        if state == "unknown":
            return None, None
        kind, _known, _result, state = self._protocol_call(
            value, "__getitem__", 1)
        if kind is not None:
            return kind, None
        if state in ("method", "namespace", "unknown"):
            return None, None
        if value.base_value is not None:
            try:
                iter(self._copy_const(value.base_value))
            except Exception as exc:
                return type(exc).__name__, None
            return None, None
        return ("TypeError" if value.complete else None), None

    def _iter_creation_raise(self, value: Any,
                             ) -> str | None:
        """Kind if ``iter(value)`` itself provably raises:
        a defined ``__iter__`` raising / returning a
        non-iterator, no iteration protocol at all, or a
        plain non-iterable. Creation does not pull, so a
        sequence-protocol ``__getitem__`` body raise does
        not count here. enumerate/zip/map/filter validate
        their iterables the same way at creation."""
        if isinstance(value, _ConstInstance):
            where, _found = self._method_lookup(
                value.cls, "__iter__")
            if where in ("method", "namespace"):
                kind, _iterator = self._iterator_instance(
                    value)
                return kind
            if where in ("builtin", "unknown"):
                return None
            gwhere, _gfound = self._method_lookup(
                value.cls, "__getitem__")
            if gwhere in ("method", "namespace", "builtin",
                          "unknown"):
                return None
            if value.base_value is not None:
                try:
                    iter(self._copy_const(value.base_value))
                except Exception as exc:
                    return type(exc).__name__
                return None
            return "TypeError" if value.complete else None
        if isinstance(value, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(value, "__iter__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and self._is_iterator_value(
                        result) is False:
                    return "TypeError"
                return None
            if state == "unknown":
                return None
            return "TypeError"
        if isinstance(value, (_ConstUnknown, _ConstSuper)):
            return None
        try:
            iter(self._copy_const(value))
        except Exception as exc:
            return type(exc).__name__
        return None

    def _next_raise_value(self, iterator: Any) -> str | None:
        """Kind if the first pull on a defined iterator
        provably raises something other than StopIteration
        (exhaustion is live for every consumer)."""
        if not isinstance(iterator, _ConstInstance):
            return None
        kind, _known, _result, state = self._protocol_call(
            iterator, "__next__")
        if kind is not None:
            return None if kind == "StopIteration" else kind
        if state == "missing":
            return "TypeError"
        return None

    def _length_hint_raise(self, iterator: Any) -> str | None:
        """Kind if ``__length_hint__`` on a defined iterator
        provably raises / returns a non-int / negative.
        Only some consumers consult it (list/tuple/sorted/
        bytes/join/starred); set/dict/sum/for do not."""
        if not isinstance(iterator, _ConstInstance):
            return None
        kind, known, result, state = self._protocol_call(
            iterator, "__length_hint__")
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            if known:
                if not isinstance(result, int):
                    return "TypeError"
                if result < 0:
                    return "ValueError"
                if result > sys.maxsize:
                    return "OverflowError"
            return None
        if state == "unknown":
            return None
        # No __length_hint__: the hint falls back to
        # __len__; a negative / oversize int return raises
        # there (a non-int return is ignored by the hint).
        kind, known, result, state = self._protocol_call(
            iterator, "__len__")
        if kind is not None:
            return kind
        if state in ("method", "namespace") and known \
                and isinstance(result, int):
            if result < 0:
                return "ValueError"
            if result > sys.maxsize:
                return "OverflowError"
        return None

    def _iter_raise_value(self, value: Any) -> str | None:
        """Kind if iterating const ``value`` provably raises
        at the first pull: raising ``__iter__``, an
        ``__iter__`` return with no ``__next__``, a defined
        ``__next__`` raising non-StopIteration, raising
        sequence-protocol ``__getitem__``, or no iteration
        protocol at all. Also the step-budget guard: a
        defined ``__getitem__`` twin dummy returns None
        forever, so consuming it must never be simulated."""
        if isinstance(value, _ConstInstance):
            kind, iterator = self._iterator_instance(value)
            if kind is not None:
                return kind
            return self._next_raise_value(iterator)
        if isinstance(value, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(value, "__iter__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known:
                    if self._is_iterator_value(
                            result) is False:
                        return "TypeError"
                    return self._next_raise_value(result)
                return None
            if state == "unknown":
                return None
            return "TypeError"
        if isinstance(value, (_ConstGen, _ConstIter)):
            return None
        if isinstance(value, _ConstSentinelIter):
            return self._sentinel_iter_raise(value, value.env)
        try:
            iter(self._copy_const(value))
        except Exception as exc:
            return type(exc).__name__
        return None

    def _defined_iter_unknown(self, value: Any) -> bool:
        """A defined instance whose iteration items are
        unproven: simulating consumption on the twin could
        loop forever (sequence protocol), so folds refuse."""
        if not isinstance(value, _ConstInstance):
            return False
        for dunder in ("__iter__", "__getitem__"):
            where, _found = self._method_lookup(
                value.cls, dunder)
            if where in ("method", "namespace"):
                return True
        return False

    def _operand_protocol(self, value: Any, dunder: str,
                          arg_count: int = 1,
                          args: list[Any] | None = None,
                          ) -> tuple[str | None, bool, Any, str]:
        """Protocol call on an operand that may be a defined
        instance or a class object (metaclass protocol)."""
        if isinstance(value, _ConstInstance):
            return self._protocol_call(
                value, dunder, arg_count, args)
        if isinstance(value, _ConstClass):
            return self._class_protocol_call(
                value, dunder, arg_count, args)
        return None, False, None, "plain"

    def _builtin_ordering_ni(self, value: Any, other: Any,
                             dunder: str) -> bool:
        """True when the builtin ordering slot governing
        ``value`` provably returns NotImplemented for
        ``other``: the slot is object's (or type's, which
        inherits object's), or a real builtin slot probed
        directly on plain/base copies returns
        NotImplemented (dict/complex/range ordering). An
        int/str/list/set base slot returning a bool handles
        the comparison, so it is not NI."""
        if isinstance(value, _ConstInstance):
            governing = value.cls
        elif isinstance(value, _ConstClass):
            governing = value.metaclass \
                if value.metaclass is not None else type
        else:
            governing = type(value)
        owner = None
        for item in self._mro_list(governing):
            if isinstance(item, _ConstClass):
                if dunder in item.method_info or \
                        dunder in item.namespace:
                    return False  # defined slot, not builtin
                continue
            if isinstance(item, type) and \
                    dunder in vars(item):
                owner = item
                break
        if owner is None or owner is object:
            return True
        # Probe the real slot directly (bypassing any defined
        # override on the other side) on plain copies: a
        # defined instance contributes its builtin base
        # value, a class object its twin.
        def plain(item: Any) -> Any:
            if isinstance(item, _ConstInstance) and \
                    item.base_value is not None:
                return self._copy_const(item.base_value)
            return self._copy_const(item)
        try:
            result = vars(owner)[dunder](
                plain(value), plain(other))
        except Exception:
            return False
        return result is NotImplemented

    def _compare_raise(self, left: Any, right: Any,
                       op: ast.cmpop) -> str | None:
        """Kind if the comparison provably raises through a
        defined protocol: ``__contains__`` (instance or
        metaclass, or its iteration fallback), ``__eq__`` /
        ``__ne__`` direct/reflected, element ``__eq__`` in a
        list/tuple/range ``in``, unhashable ``in`` a set/dict,
        an ordering dunder, or a NotImplemented fallthrough
        with no reflected handler (TypeError for ordering)."""
        if isinstance(op, (ast.In, ast.NotIn)):
            if isinstance(right, (_ConstInstance, _ConstClass)):
                kind, known_ret, result, state = \
                    self._operand_protocol(
                        right, "__contains__", 1, [left])
                if kind is not None:
                    return kind
                if state in ("method", "namespace"):
                    if known_ret:
                        return self._truth_raise_value(result)
                    return None
                if state == "unknown":
                    return None
                if isinstance(right, _ConstClass):
                    # No metaclass __contains__: type is not
                    # iterable, so `x in C` raises TypeError
                    # (unless a metaclass __iter__ exists).
                    ikind, _ik, _ir, istate = \
                        self._class_protocol_call(
                            right, "__iter__")
                    if ikind is not None:
                        return ikind
                    if istate in ("method", "namespace",
                                  "unknown"):
                        return None
                    return "TypeError"
                return self._iter_raise_value(right)
            if isinstance(right, (list, tuple)):
                for item in right:
                    if isinstance(item, _ConstInstance) \
                            and isinstance(left, _ConstInstance) \
                            and item.token == left.token \
                            and item.token != 0:
                        return None  # identity shortcut
                    kind = self._compare_raise(
                        item, left, ast.Eq())
                    if kind is not None:
                        return kind
                    known_eq, eq_result = \
                        self._compare_result(
                            item, left, ast.Eq())
                    if known_eq:
                        kind = self._truth_raise_value(
                            eq_result)
                        if kind is not None:
                            return kind
                    try:
                        outcome = self._apply_compare(
                            ast.Eq(), self._copy_const(item),
                            self._copy_const(left))
                    except Exception:
                        outcome = None
                    if outcome is True:
                        return None  # found: later items dead
                return None
            if isinstance(right, range):
                if isinstance(left, int) and not isinstance(
                        left, bool):
                    return None  # arithmetic membership
                # Non-int membership scans elements with ==;
                # a raising __eq__ raises on the first item.
                for item in right:
                    kind = self._compare_raise(
                        item, left, ast.Eq())
                    if kind is not None:
                        return kind
                    break  # first comparison decides the scan
                return None
            if isinstance(right, (set, frozenset, dict)):
                kind = self._hash_raise(left)
                if kind is not None:
                    return kind
                return self._collision_eq_raise(
                    list(right), left)
            if isinstance(right, _ConstDictView):
                if right.kind == "values":
                    # Values membership scans with ==, like
                    # a list: identity shortcut, then eq.
                    for item in right.mapping.values():
                        if isinstance(item, _ConstInstance) \
                                and isinstance(
                                    left, _ConstInstance) and \
                                item.token == left.token and \
                                item.token != 0:
                            return None
                        kind = self._compare_raise(
                            item, left, ast.Eq())
                        if kind is not None:
                            return kind
                        try:
                            outcome = self._apply_compare(
                                ast.Eq(),
                                self._copy_const(item),
                                self._copy_const(left))
                        except Exception:
                            outcome = None
                        if outcome is True:
                            return None  # found
                    return None
                if right.kind == "items":
                    # Items membership never hashes the pair:
                    # a non-pair is simply absent; a pair
                    # looks its key up (hash + key eq), then
                    # compares values with eq (identity
                    # shortcut). A missing key is absent
                    # with no value comparison at all.
                    pair = left
                    if isinstance(pair, _ConstInstance) and \
                            isinstance(pair.base_value, tuple):
                        pair = pair.base_value
                    if not isinstance(pair, tuple) or \
                            len(pair) != 2:
                        return None
                    key, value = pair
                    kind = self._hash_raise(key)
                    if kind is not None:
                        return kind
                    kind = self._collision_eq_raise(
                        list(right.mapping), key)
                    if kind is not None:
                        return kind
                    for map_key, map_value in \
                            right.mapping.items():
                        if map_key is key or (
                                isinstance(key, _ConstInstance)
                                and isinstance(
                                    map_key, _ConstInstance)
                                and key.token == map_key.token
                                and key.token != 0):
                            matched = map_value
                            break
                        key_hash = self._hash_value(key)
                        map_hash = self._hash_value(map_key)
                        if key_hash is not None and \
                                map_hash is not None and \
                                key_hash != map_hash:
                            continue
                        known_eq, eq_result = \
                            self._compare_result(
                                key, map_key, ast.Eq())
                        if known_eq:
                            truth = self._truth_of_value(
                                eq_result)
                            if truth is True:
                                matched = map_value
                                break
                            continue
                        try:
                            outcome = self._apply_compare(
                                ast.Eq(),
                                self._copy_const(key),
                                self._copy_const(map_key))
                        except Exception:
                            outcome = None
                        if outcome is True:
                            matched = map_value
                            break
                    else:
                        return None  # missing / unproven key
                    if isinstance(matched, _ConstInstance) \
                            and isinstance(
                                value, _ConstInstance) and \
                            matched.token == value.token and \
                            matched.token != 0:
                        return None  # identity shortcut
                    return self._compare_raise(
                        matched, value, ast.Eq())
                kind = self._hash_raise(left)
                if kind is not None:
                    return kind
                return self._collision_eq_raise(
                    list(right.mapping), left)
            return None
        # Tuple/list equality compares elementwise: a defined
        # element __eq__ raises there (dict-items pairs too).
        if isinstance(op, (ast.Eq, ast.NotEq)) and \
                isinstance(left, (list, tuple)) and \
                isinstance(right, (list, tuple)) and \
                type(left) is type(right):
            if len(left) != len(right):
                return None
            for left_item, right_item in zip(left, right):
                if isinstance(left_item, _ConstInstance) and \
                        isinstance(right_item, _ConstInstance) and \
                        left_item.token == right_item.token and \
                        left_item.token != 0:
                    continue
                kind = self._compare_raise(
                    left_item, right_item, ast.Eq())
                if kind is not None:
                    return kind
                known_eq, eq_result = self._compare_result(
                    left_item, right_item, ast.Eq())
                if known_eq:
                    truth = self._truth_of_value(eq_result)
                    if truth is False:
                        return None  # mismatch decides
                    if truth is None:
                        return self._truth_raise_value(eq_result)
                    continue
                try:
                    outcome = self._apply_compare(
                        ast.Eq(), self._copy_const(left_item),
                        self._copy_const(right_item))
                except Exception:
                    return None
                if outcome is False:
                    return None
                if outcome is None:
                    return None
            return None
        # Dict equality compares values for matched keys:
        # a defined value __eq__ raises there (nested dict /
        # list values recurse). Size decides first with no
        # comparison at all; a missing key decides False;
        # identity values shortcut. A defined dict subclass
        # with no __eq__/__ne__ override uses the same slot.
        if isinstance(op, (ast.Eq, ast.NotEq)):
            def _dict_of(value: Any) -> dict | None:
                if isinstance(value, dict):
                    return value
                if isinstance(value, _ConstInstance) and \
                        isinstance(value.base_value, dict):
                    where, _found = self._method_lookup(
                        value.cls,
                        "__eq__" if isinstance(op, ast.Eq)
                        else "__ne__")
                    if where in ("method", "namespace",
                                 "unknown"):
                        return None
                    return value.base_value
                return None
            left_dict = _dict_of(left)
            right_dict = _dict_of(right)
            if left_dict is not None and \
                    right_dict is not None:
                if len(left_dict) != len(right_dict):
                    return None
                for left_key, left_value in \
                        left_dict.items():
                    kind = self._collision_eq_raise(
                        list(right_dict), left_key)
                    if kind is not None:
                        return kind
                    matched: Any = None
                    matched_found = False
                    unknown_match = False
                    for right_key, right_value in \
                            right_dict.items():
                        if right_key is left_key or (
                                isinstance(left_key,
                                           _ConstInstance)
                                and isinstance(
                                    right_key,
                                    _ConstInstance)
                                and left_key.token
                                == right_key.token
                                and left_key.token != 0):
                            matched = right_value
                            matched_found = True
                            break
                        left_hash = self._hash_value(left_key)
                        right_hash = self._hash_value(
                            right_key)
                        if left_hash is not None and \
                                right_hash is not None and \
                                left_hash != right_hash:
                            continue
                        known_eq, eq_result = \
                            self._compare_result(
                                left_key, right_key, ast.Eq())
                        if known_eq:
                            truth = self._truth_of_value(
                                eq_result)
                            if truth is True:
                                matched = right_value
                                matched_found = True
                                break
                            if truth is None:
                                unknown_match = True
                            continue
                        try:
                            outcome = self._apply_compare(
                                ast.Eq(),
                                self._copy_const(left_key),
                                self._copy_const(right_key))
                        except Exception:
                            outcome = None
                        if outcome is True:
                            matched = right_value
                            matched_found = True
                            break
                        if outcome is None:
                            unknown_match = True
                    if not matched_found:
                        # Missing key decides, or the match
                        # is unproven: either way no later
                        # value comparison is provable.
                        return None
                    if isinstance(left_value, _ConstInstance) \
                            and isinstance(
                                matched, _ConstInstance) and \
                            left_value.token == matched.token \
                            and left_value.token != 0:
                        continue  # identity shortcut
                    kind = self._compare_raise(
                        left_value, matched, ast.Eq())
                    if kind is not None:
                        return kind
                    known_eq, eq_result = \
                        self._compare_result(
                            left_value, matched, ast.Eq())
                    if known_eq:
                        truth = self._truth_of_value(eq_result)
                        if truth is False:
                            return None  # mismatch decides
                        if truth is None:
                            return self._truth_raise_value(
                                eq_result)
                        continue
                    try:
                        outcome = self._apply_compare(
                            ast.Eq(),
                            self._copy_const(left_value),
                            self._copy_const(matched))
                    except Exception:
                        return None
                    if outcome is not True:
                        return None
                return None
        # Set / frozenset / dict-view ordering and equality:
        # subset/superset tests look each element up in the
        # other side, so a hash-collision __eq__ raises there
        # (size alone decides some outcomes with no eq at all).
        def _set_like(value: Any, dunder: str) -> list | None:
            if isinstance(value, (set, frozenset)):
                return list(value)
            if isinstance(value, _ConstDictView):
                if value.kind == "values":
                    return None
                if value.kind == "items":
                    return list(value.mapping.items())
                return list(value.mapping)
            if isinstance(value, _ConstInstance) and \
                    isinstance(value.base_value,
                               (set, frozenset)):
                where, _found = self._method_lookup(
                    value.cls, dunder)
                if where in ("method", "namespace", "unknown"):
                    return None
                return list(value.base_value)
            return None
        _set_dunder = {
            ast.Eq: "__eq__", ast.NotEq: "__ne__",
            ast.Lt: "__lt__", ast.LtE: "__le__",
            ast.Gt: "__gt__", ast.GtE: "__ge__",
        }.get(type(op))
        if _set_dunder is not None:
            left_items = _set_like(left, _set_dunder)
            right_items = _set_like(right, _set_dunder)
            if left_items is not None and \
                    right_items is not None:
                if isinstance(op, ast.Lt) and \
                        len(left_items) >= len(right_items):
                    return None
                if isinstance(op, ast.LtE) and \
                        len(left_items) > len(right_items):
                    return None
                if isinstance(op, ast.Gt) and \
                        len(left_items) <= len(right_items):
                    return None
                if isinstance(op, ast.GtE) and \
                        len(left_items) < len(right_items):
                    return None
                if isinstance(op, (ast.Eq, ast.NotEq)) and \
                        len(left_items) != len(right_items):
                    return None
                if isinstance(op, (ast.Gt, ast.GtE)):
                    probe_items, lookup_items = \
                        right_items, left_items
                else:
                    probe_items, lookup_items = \
                        left_items, right_items
                for item in probe_items:
                    kind = self._collision_eq_raise(
                        lookup_items, item)
                    if kind is not None:
                        return kind
                return None
        dunders = {
            ast.Eq: ("__eq__", "__eq__"),
            ast.NotEq: ("__ne__", "__ne__"),
            ast.Lt: ("__lt__", "__gt__"),
            ast.LtE: ("__le__", "__ge__"),
            ast.Gt: ("__gt__", "__lt__"),
            ast.GtE: ("__ge__", "__le__"),
        }
        pair = dunders.get(type(op))
        if pair is None:
            return None
        primary, reflected = pair
        ordering = not isinstance(op, (ast.Eq, ast.NotEq))
        # __ne__ falls back to __eq__ (negated) when no __ne__
        # is defined; a defined __ne__ returning
        # NotImplemented also falls through to reflected/eq.
        primary_chain = [primary]
        reflected_chain = [reflected]
        if isinstance(op, ast.NotEq):
            primary_chain.append("__eq__")
            reflected_chain.append("__eq__")
        primary_ni = False
        primary_handled = False
        primary_state = "plain"
        for chain_index, dunder in enumerate(primary_chain):
            if chain_index and primary_ni:
                break  # defined __ne__ NI: no __eq__ fallback
            kind, known, result, state = \
                self._operand_protocol(
                    left, dunder, 1, [right])
            primary_state = state
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and result is NotImplemented:
                    primary_ni = True
                    continue
                if known:
                    return None  # result decides, no raise
                return None  # unproven return: may handle
            if state == "unknown":
                return None
            # missing/builtin/plain: for __ne__ the __eq__
            # fallback is next in the chain (only when no
            # __ne__ is defined; a defined __ne__ returning
            # NotImplemented skips __eq__ entirely). For
            # ordering a builtin base slot may still handle
            # (int subclass), which the twin probe owns.
            if ordering:
                if state == "builtin" and not \
                        self._builtin_ordering_ni(
                            left, right, dunder):
                    primary_handled = True
                break
            continue
        reflected_ni = False
        reflected_state = "plain"
        for chain_index, dunder in enumerate(reflected_chain):
            if chain_index and reflected_ni:
                break
            kind, known, result, state = \
                self._operand_protocol(
                    right, dunder, 1, [left])
            reflected_state = state
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and result is NotImplemented:
                    reflected_ni = True
                    continue
                return None
            if state == "unknown":
                return None
            if ordering:
                break
            continue
        if ordering and (primary_ni or reflected_ni) \
                and not primary_handled:
            # Both sides returned NotImplemented (or the
            # other side is plain/missing, or its builtin
            # slot is object's NI slot): TypeError. A real
            # builtin base slot (int subclass reflected
            # __gt__) returning a bool handles it live.
            if primary_ni and reflected_ni:
                return "TypeError"
            if primary_ni and reflected_state in (
                    "plain", "missing"):
                return "TypeError"
            if primary_ni and reflected_state == "builtin" \
                    and self._builtin_ordering_ni(
                        right, left, reflected):
                return "TypeError"
            if reflected_ni and primary_state in (
                    "plain", "missing", "builtin"):
                # primary_handled already excluded a builtin
                # primary slot that returns a bool.
                return "TypeError"
        return None

    def _compare_result(self, left: Any, right: Any,
                        op: ast.cmpop) -> tuple[bool, Any]:
        """(known?, result) when a defined comparison
        protocol's return is provable; else (False, None)
        and the twin probe decides."""
        if isinstance(op, (ast.In, ast.NotIn)):
            if isinstance(right, (_ConstInstance, _ConstClass)):
                _kind, known, result, state = \
                    self._operand_protocol(
                        right, "__contains__", 1, [left])
                if state in ("method", "namespace") and known:
                    truth = self._truth_of_value(result)
                    if truth is None:
                        return False, None
                    return True, truth if isinstance(
                        op, ast.In) else not truth
            return False, None
        dunders = {
            ast.Eq: "__eq__", ast.NotEq: "__ne__",
            ast.Lt: "__lt__", ast.LtE: "__le__",
            ast.Gt: "__gt__", ast.GtE: "__ge__",
        }
        dunder = dunders.get(type(op))
        if dunder is None or not isinstance(
                left, (_ConstInstance, _ConstClass)):
            return False, None
        _kind, known, result, state = \
            self._operand_protocol(left, dunder)
        if state in ("method", "namespace") and known \
                and result is not NotImplemented:
            return True, result
        if isinstance(op, ast.NotEq) and state not in (
                "method", "namespace", "unknown"):
            # No __ne__: result is the negation of __eq__.
            _k, known_eq, result_eq, state_eq = \
                self._operand_protocol(left, "__eq__")
            if state_eq in ("method", "namespace") and known_eq \
                    and result_eq is not NotImplemented:
                truth = self._truth_of_value(result_eq)
                return (True, not truth) if truth is not None \
                    else (False, None)
        return False, None

    def _format_raise_value(self, value: Any, conversion: int,
                            ) -> str | None:
        """Kind if formatting const ``value`` in an f-string
        provably raises: ``__format__`` / ``__str__`` /
        ``__repr__`` raising or returning a non-str, per
        conversion (``!r``/``!a`` repr, ``!s`` str, plain
        format with str fallback), or an element ``__repr__``
        inside a container const (repr/str/print of a list,
        dict, set or view reprs every element)."""
        if isinstance(value, (list, tuple, set, frozenset,
                              dict, _ConstDictView)):
            return self._repr_element_raise(value)
        if not isinstance(value, (_ConstInstance, _ConstClass)):
            return None
        if conversion in (114, 97):
            chain = ("__repr__",)
        elif conversion == 115:
            chain = ("__str__", "__repr__")
        else:
            chain = ("__format__", "__str__", "__repr__")
        for dunder in chain:
            arg_count = 1 if dunder == "__format__" else 0
            kind, known, result, state = \
                self._operand_protocol(value, dunder, arg_count)
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and not isinstance(result, str):
                    return "TypeError"
                return None
            if state == "unknown":
                return None
            # builtin/missing: fall through to the fallback
            # dunder object provides (__str__ -> __repr__).
            if dunder == "__repr__":
                # A builtin-container subclass with no defined
                # __repr__ reprs its elements: repr([C()]) and
                # repr of a list subclass holding C() alike.
                if isinstance(value, _ConstInstance) and \
                        isinstance(value.base_value,
                                   (list, tuple, set,
                                    frozenset, dict)):
                    return self._repr_element_raise(
                        value.base_value)
                return None
        return None

    def _format_spec_raise(self, value: Any, spec: Any,
                           conversion: int = -1) -> str | None:
        """Kind if ``format(value, spec)`` (or an f-string /
        ``str.format`` field with that spec) provably raises.
        A non-empty spec is not a str fallback: plain defined
        objects and class objects raise TypeError through
        ``object.__format__`` / ``type.__format__``, a builtin
        base (int/str/list subclass) applies its own
        ``__format__`` to the spec, and a defined
        ``__format__`` owns it. With a conversion the spec
        applies to the resulting str instead."""
        if not isinstance(spec, str) or not spec:
            return None
        if conversion in (114, 97, 115):
            kind = self._format_raise_value(value, conversion)
            if kind is not None:
                return kind
            return self._twin_format_raise("x", spec)
        if isinstance(value, (_ConstInstance, _ConstClass)):
            kind, known, result, state = \
                self._operand_protocol(value, "__format__", 1)
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and not isinstance(result, str):
                    return "TypeError"
                return None
            if state == "unknown":
                return None
            if isinstance(value, _ConstClass):
                return "TypeError" if value.complete else None
            if value.base_value is not None:
                return self._twin_format_raise(
                    self._copy_const(value.base_value), spec)
            return "TypeError" if value.complete else None
        if isinstance(value, _ConstUnknown):
            return None
        return self._twin_format_raise(
            self._copy_const(value), spec)

    @staticmethod
    def _twin_format_raise(probe: Any, spec: str) -> str | None:
        """``format(probe, spec)`` on a twin, refusing huge
        width/precision allocations (unproven, never a
        guessed MemoryError)."""
        import re as _re
        for digits in _re.findall(r"\d+", spec):
            if len(digits) > 6:
                return None
        try:
            format(probe, spec)
        except Exception as exc:
            return type(exc).__name__
        return None

    def _format_result(self, value: _ConstInstance,
                       conversion: int,
                       ) -> tuple[str, bool] | None:
        """(provable f-string text, from __format__?) for a
        defined instance, or None when unproven."""
        if conversion in (114, 97):
            chain = ("__repr__",)
        elif conversion == 115:
            chain = ("__str__", "__repr__")
        else:
            chain = ("__format__", "__str__", "__repr__")
        for dunder in chain:
            arg_count = 1 if dunder == "__format__" else 0
            _kind, known, result, state = \
                self._operand_protocol(value, dunder, arg_count)
            if state in ("method", "namespace"):
                if known and isinstance(result, str):
                    text = ascii(result) if conversion == 97 \
                        else result
                    return text, dunder == "__format__"
                return None
            if state == "unknown":
                return None
        return None  # object default repr is not a const

    def _binop_protocol_raise(self, op: ast.operator,
                              left: Any, right: Any,
                              ) -> str | None:
        """Kind if a defined binary-operator protocol
        provably raises (direct, else reflected when the
        direct side is plain / returns NotImplemented), or
        TypeError when every handler returns NotImplemented
        / is absent and the plain side cannot handle it."""
        pairs = {
            ast.Add: ("__add__", "__radd__"),
            ast.Sub: ("__sub__", "__rsub__"),
            ast.Mult: ("__mul__", "__rmul__"),
            ast.Div: ("__truediv__", "__rtruediv__"),
            ast.FloorDiv: ("__floordiv__", "__rfloordiv__"),
            ast.Mod: ("__mod__", "__rmod__"),
            ast.Pow: ("__pow__", "__rpow__"),
            ast.LShift: ("__lshift__", "__rlshift__"),
            ast.RShift: ("__rshift__", "__rrshift__"),
            ast.BitOr: ("__or__", "__ror__"),
            ast.BitAnd: ("__and__", "__rand__"),
            ast.BitXor: ("__xor__", "__rxor__"),
            ast.MatMult: ("__matmul__", "__rmatmul__"),
        }
        pair = pairs.get(type(op))
        if pair is None:
            return None
        # A plain left type may handle a reflected
        # NotImplemented when the right operand is an
        # instance of a builtin subclass of it (int + C(int)).
        plain_may_handle = isinstance(
            right, _ConstInstance) and \
            right.base_value is not None and \
            isinstance(left, type(right.base_value))
        primary_ni = False
        primary_state = "plain"
        primary_defined = isinstance(
            left, (_ConstInstance, _ConstClass))
        if primary_defined:
            kind, known, result, state = \
                self._operand_protocol(
                    left, pair[0], 1, [right])
            primary_state = state
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and result is NotImplemented:
                    primary_ni = True
                else:
                    return None
            elif state == "unknown":
                return None
            elif state == "builtin":
                return None  # builtin base slot: twin owns it
        reflected_ni = False
        reflected_state = "plain"
        reflected_defined = isinstance(
            right, (_ConstInstance, _ConstClass))
        if reflected_defined:
            kind, known, result, state = \
                self._operand_protocol(
                    right, pair[1], 1, [left])
            reflected_state = state
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known and result is NotImplemented:
                    reflected_ni = True
                else:
                    return None
            elif state == "unknown":
                return None
            elif state == "builtin":
                return None
        if plain_may_handle:
            return None
        if primary_ni and (reflected_ni
                           or reflected_state in (
                               "plain", "missing")):
            return "TypeError"
        if reflected_ni and primary_state in (
                "plain", "missing"):
            return "TypeError"
        return None

    def _plain_binop_raise(self, op: ast.operator,
                           left: Any, right: Any,
                           ) -> str | None:
        """TypeError if a plain container slot provably
        rejects the other operand and no defined reflected
        handler can take it: ``{1} | C()`` (set ops require
        a set-like operand, unlike ``update``), ``{} | M()``
        (dict ``|`` requires a dict, keys() protocol or
        not), ``[1] + C()`` / ``(1,) + C()`` / ``'a' + C()``
        (sequence ``+`` requires the same type), and the
        reflected forms ``C() | {1}`` / ``M() | {}``.
        A defined reflected method owns the operation
        (its raise/live facts are ``_binop_protocol_raise``);
        a builtin-base reflected slot that itself requires
        the container type rejects just the same."""
        pairs = {
            ast.Add: ("__add__", "__radd__"),
            ast.Sub: ("__sub__", "__rsub__"),
            ast.Mult: ("__mul__", "__rmul__"),
            ast.Div: ("__truediv__", "__rtruediv__"),
            ast.FloorDiv: ("__floordiv__", "__rfloordiv__"),
            ast.Mod: ("__mod__", "__rmod__"),
            ast.Pow: ("__pow__", "__rpow__"),
            ast.LShift: ("__lshift__", "__rlshift__"),
            ast.RShift: ("__rshift__", "__rrshift__"),
            ast.BitOr: ("__or__", "__ror__"),
            ast.BitAnd: ("__and__", "__rand__"),
            ast.BitXor: ("__xor__", "__rxor__"),
            ast.MatMult: ("__matmul__", "__rmatmul__"),
        }
        pair = pairs.get(type(op))
        if pair is None:
            return None
        def builtin_base_type(value: Any) -> type | None:
            if not isinstance(value, _ConstInstance) or \
                    not isinstance(value.cls, _ConstClass):
                return None
            stack = [value.cls]
            seen: set[int] = set()
            while stack:
                current = stack.pop()
                if id(current) in seen:
                    continue
                seen.add(id(current))
                for base in current.bases:
                    if isinstance(base, type) and base in (
                            list, tuple, str, bytes,
                            bytearray, dict, set, frozenset):
                        return base
                    if isinstance(base, _ConstClass):
                        stack.append(base)
            return None
        def base_of(value: Any, dunder: str) -> Any:
            """Plain container base, or None when a defined
            override / unknown owns the slot."""
            if isinstance(value, (list, tuple, str, bytes,
                                  bytearray, dict, set,
                                  frozenset)):
                return value
            if isinstance(value, _ConstMappingProxy):
                return value.mapping
            if isinstance(value, _ConstInstance):
                where, _found = self._method_lookup(
                    value.cls, dunder)
                if where in ("method", "namespace",
                             "unknown"):
                    return None
                if isinstance(value.base_value,
                              (list, tuple, str, bytes,
                               bytearray, dict, set,
                               frozenset)):
                    return value.base_value
                base_type = builtin_base_type(value)
                if base_type is not None:
                    return base_type()
            return None
        def handler_state(value: Any, dunder: str) -> str:
            if isinstance(value, (_ConstInstance,
                                  _ConstClass)):
                _k, _known, _r, state = \
                    self._operand_protocol(value, dunder)
                return state
            return "plain"
        def known_operand(value: Any) -> bool:
            if isinstance(value, _ConstUnknown):
                return False
            if isinstance(value, _ConstInstance):
                return value.complete
            if isinstance(value, _ConstClass):
                return value.complete
            return True
        def set_like(value: Any) -> bool:
            if isinstance(value, (set, frozenset)):
                return True
            if isinstance(value, _ConstDictView):
                return value.kind in ("keys", "items")
            return isinstance(value, _ConstInstance) and (
                isinstance(value.base_value,
                           (set, frozenset)) or
                builtin_base_type(value) in (set, frozenset))
        def dict_like(value: Any) -> bool:
            return isinstance(
                value, (dict, _ConstMappingProxy)) or (
                isinstance(value, _ConstInstance) and (
                    isinstance(value.base_value, dict) or
                    builtin_base_type(value) is dict))
        def seq_like(value: Any, base: Any) -> bool:
            if type(base) in (bytes, bytearray):
                return isinstance(value, (bytes, bytearray)) or (
                    isinstance(value, _ConstInstance) and (
                        isinstance(value.base_value,
                                   (bytes, bytearray)) or
                        builtin_base_type(value) in (
                            bytes, bytearray)))
            return isinstance(value, type(base)) or (
                isinstance(value, _ConstInstance) and (
                    isinstance(value.base_value, type(base)) or
                    builtin_base_type(value) is type(base)))
        left_base = base_of(left, pair[0])
        right_base = base_of(right, pair[1])
        # Left plain slot rejects right.
        if left_base is not None and known_operand(right) and \
                handler_state(right, pair[1]) not in (
                    "method", "namespace", "unknown"):
            if isinstance(left_base, (set, frozenset)) and \
                    isinstance(op, (ast.BitOr, ast.BitAnd,
                                    ast.Sub, ast.BitXor)) and \
                    not set_like(right):
                return "TypeError"
            if isinstance(left_base, dict) and \
                    isinstance(op, ast.BitOr) and \
                    not dict_like(right):
                return "TypeError"
            if isinstance(left_base, (list, tuple, str,
                                      bytes, bytearray)) and \
                    isinstance(op, ast.Add) and \
                    not seq_like(right, left_base):
                return "TypeError"
        # Right plain slot rejects left (reflected form).
        if right_base is not None and known_operand(left) and \
                handler_state(left, pair[0]) not in (
                    "method", "namespace", "unknown"):
            if isinstance(right_base, (set, frozenset)) and \
                    isinstance(op, (ast.BitOr, ast.BitAnd,
                                    ast.Sub, ast.BitXor)) and \
                    not set_like(left):
                return "TypeError"
            if isinstance(right_base, dict) and \
                    isinstance(op, ast.BitOr) and \
                    not dict_like(left):
                return "TypeError"
            if isinstance(right_base, (list, tuple, str,
                                       bytes, bytearray)) and \
                    isinstance(op, ast.Add) and \
                    not seq_like(left, right_base):
                return "TypeError"
        # Unsupported plain-container op / plain scalar op
        # with a defined operand whose handler is absent:
        # ``[1] - C()``, ``{} - C()``, ``(1,) | C()``,
        # ``1 + C()``, ``C() + 1``. The twin probe is
        # blocked by the defined-iter guard, so prove the
        # rejection here. A builtin-base operand that the
        # plain slot accepts (int subclass, sequence
        # repeat by __index__) is not rejected.
        supported = {
            list: (ast.Add, ast.Mult),
            tuple: (ast.Add, ast.Mult),
            str: (ast.Add, ast.Mult, ast.Mod),
            bytes: (ast.Add, ast.Mult, ast.Mod),
            bytearray: (ast.Add, ast.Mult, ast.Mod),
            dict: (ast.BitOr,),
            set: (ast.BitOr, ast.BitAnd, ast.Sub,
                  ast.BitXor),
            frozenset: (ast.BitOr, ast.BitAnd, ast.Sub,
                        ast.BitXor),
        }
        def defined_missing(value: Any, dunder: str) -> bool:
            return isinstance(value, _ConstInstance) and \
                value.complete and \
                handler_state(value, dunder) == "missing"
        if left_base is not None and \
                not isinstance(op, supported[type(left_base)]) and \
                defined_missing(right, pair[1]):
            return "TypeError"
        if right_base is not None and \
                not isinstance(op, supported[type(right_base)]) and \
                defined_missing(left, pair[0]):
            return "TypeError"
        def plain_scalar(value: Any) -> bool:
            return isinstance(value, (bool, int, float,
                                      complex, type(None)))
        def numeric_base(value: Any) -> bool:
            return isinstance(value, _ConstInstance) and (
                isinstance(value.base_value,
                           (bool, int, float, complex)) or
                builtin_base_type(value) in (
                    bool, int, float, complex))
        if plain_scalar(left) and \
                defined_missing(right, pair[1]) and \
                not numeric_base(right):
            return "TypeError"
        if plain_scalar(right) and \
                defined_missing(left, pair[0]) and \
                not numeric_base(left):
            return "TypeError"
        return None

    def _union_binop_raise(self, left: Any, right: Any,
                           ) -> tuple[str | None, bool]:
        """(kind, handled?) for ``X | Y`` type-union forms.
        A metaclass ``__or__`` on the left class runs first;
        a metaclass ``__ror__`` on the right class runs
        before a plain type / plain class left operand
        (its metaclass is a subclass of ``type``), but not
        before a union / generic-alias left operand, whose
        slot creates the union directly. ``handled`` means
        a defined metaclass handler decides the result, so
        the lazy-union fold must not claim it."""
        if isinstance(left, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(left, "__or__", 1)
            if kind is not None:
                return kind, True
            if state in ("method", "namespace"):
                if known and result is NotImplemented:
                    pass  # right slot creates the union
                else:
                    return None, True
            elif state == "unknown":
                return None, True
            else:
                # Plain class left: reflected metaclass
                # handler on the right runs first.
                if isinstance(right, _ConstClass):
                    kind, known, result, state = \
                        self._class_protocol_call(
                            right, "__ror__", 1)
                    if kind is not None:
                        return kind, True
                    if state in ("method", "namespace",
                                 "unknown"):
                        if known and \
                                result is NotImplemented:
                            return None, False
                        return None, True
                return None, False
            return None, False
        if isinstance(left, type) and \
                isinstance(right, _ConstClass):
            kind, known, result, state = \
                self._class_protocol_call(right, "__ror__", 1)
            if kind is not None:
                return kind, True
            if state in ("method", "namespace", "unknown"):
                if known and result is NotImplemented:
                    return None, False
                return None, True
        return None, False

    def _inplace_container_raise(
            self, op: ast.operator, left: Any, right: Any,
            ) -> tuple[str | None, bool, bool, Any, bool]:
        """(kind, handled?, result known?, result, rejected?)
        for ``left op= right`` where left is a plain (or
        builtin-base defined) list / bytearray / dict / set /
        frozenset and no defined in-place dunder owns the
        operation. The in-place slot consumes the right
        operand itself: list/bytearray ``+=`` iterates it
        (byte elements validated), ``*=`` indexes it, dict
        ``|=`` runs the mapping keys() protocol or iterable
        pairs, set in-place ops require a set-like operand
        (unlike ``update``). ``rejected`` means the slot
        returns NotImplemented for a wrong-type operand, so
        the reflected binary op may still handle it; a raise
        during list/bytearray consumption likewise falls
        back to a defined reflected op, while dict/set
        protocol raises propagate."""
        base = left
        if isinstance(left, _ConstInstance):
            if not isinstance(left.base_value, (
                    list, bytearray, dict, set, frozenset)):
                return None, False, False, None, False
            base = left.base_value
        if not isinstance(base, (list, bytearray, dict, set,
                                 frozenset)):
            return None, False, False, None, False
        reflected = {
            ast.Add: "__radd__", ast.Mult: "__rmul__",
            ast.BitOr: "__ror__", ast.BitAnd: "__rand__",
            ast.Sub: "__rsub__", ast.BitXor: "__rxor__",
        }.get(type(op))
        def reflected_defined() -> bool:
            if reflected is None or not isinstance(
                    right, (_ConstInstance, _ConstClass)):
                return False
            _k, _known, _r, state = self._operand_protocol(
                right, reflected)
            return state in ("method", "namespace", "unknown")
        if isinstance(base, (list, bytearray)) and \
                isinstance(op, ast.Add):
            kind = self._iter_raise_value(right)
            if kind is not None:
                if reflected_defined():
                    return None, False, False, None, True
                return kind, True, False, None, False
            items = self._container_items(right)
            if items is None:
                if isinstance(right, _ConstInstance) and \
                        right.complete and \
                        right.base_value is None and \
                        not self._defined_iter_unknown(right):
                    if reflected_defined():
                        return None, False, False, None, True
                    return "TypeError", True, False, None, False
                return None, True, False, None, False
            if isinstance(base, bytearray):
                kind = self._constructor_element_raise(
                    "bytearray", tuple(items))
                if kind is not None:
                    if reflected_defined():
                        return None, False, False, None, True
                    return kind, True, False, None, False
                try:
                    result = bytearray(base)
                    result += bytes(
                        self._copy_const(item)
                        if not isinstance(item, int) else item
                        for item in items)
                except Exception:
                    return None, True, False, None, False
                return None, True, True, result, False
            return None, True, True, list(base) + list(items), \
                False
        if isinstance(base, (list, bytearray)) and \
                isinstance(op, ast.Mult):
            index: int | None = None
            if isinstance(right, bool):
                index = int(right)
            elif isinstance(right, int):
                index = right
            elif isinstance(right, _ConstInstance):
                kind = self._index_raise_value(right)
                if kind is not None:
                    if reflected_defined():
                        return None, False, False, None, True
                    return kind, True, False, None, False
                _k, known, result, state = \
                    self._protocol_call(right, "__index__")
                if state in ("method", "namespace") and \
                        known and isinstance(result, int):
                    index = result
                elif isinstance(right.base_value, int):
                    index = right.base_value
            else:
                if reflected_defined():
                    return None, False, False, None, True
                return "TypeError", True, False, None, False
            if index is None:
                return None, True, False, None, False
            if index > sys.maxsize:
                return "OverflowError", True, False, \
                    None, False
            if index > 0 and len(base):
                limit = sys.maxsize // 8 if isinstance(
                    base, list) else sys.maxsize
                if len(base) > limit // index:
                    return "OverflowError", True, False, \
                        None, False
            if len(base) * max(index, 0) > 10000:
                return None, True, False, None, False
            result = type(base)(base) * index \
                if isinstance(base, bytearray) else \
                list(base) * index
            return None, True, True, result, False
        if isinstance(base, dict) and isinstance(op, ast.BitOr):
            if isinstance(right, _ConstInstance) and \
                    not isinstance(right.base_value, dict):
                kind, keys = self._dict_keys_raise_keys(right)
                if kind is not None:
                    return kind, True, False, None, False
                if keys is not None:
                    prior = list(base)
                    for key in keys:
                        kind = self._collision_eq_raise(
                            prior, key)
                        if kind is not None:
                            return kind, True, False, None, \
                                False
                        prior.append(key)
                    return None, True, False, None, False
                # No keys protocol: iterable-pairs fallback.
                kind = self._iter_raise_value(right)
                if kind is not None:
                    return kind, True, False, None, False
                items = self._container_items(right)
                if items is None:
                    if right.complete and \
                            right.base_value is None and \
                            not self._defined_iter_unknown(
                                right):
                        return "TypeError", True, False, \
                            None, False
                    return None, True, False, None, False
                kind = self._constructor_element_raise(
                    "dict", tuple(items), list(base))
                if kind is not None:
                    return kind, True, False, None, False
                return None, True, False, None, False
            items = self._container_items(right)
            if isinstance(right, dict) or (
                    isinstance(right, _ConstInstance) and
                    isinstance(right.base_value, dict)):
                mapping = right if isinstance(right, dict) \
                    else right.base_value
                prior = list(base)
                for key in mapping:
                    kind = self._collision_eq_raise(prior, key)
                    if kind is not None:
                        return kind, True, False, None, False
                    prior.append(key)
                result = dict(base)
                result.update(mapping)
                return None, True, True, result, False
            if items is None:
                return "TypeError", True, False, None, False
            kind = self._constructor_element_raise(
                "dict", tuple(items), list(base))
            if kind is not None:
                return kind, True, False, None, False
            try:
                result = dict(base)
                result.update(
                    (self._copy_const(pair[0]),
                     self._copy_const(pair[1]))
                    for pair in items)
            except Exception:
                return None, True, False, None, False
            return None, True, True, result, False
        if isinstance(base, (set, frozenset)) and isinstance(
                op, (ast.BitOr, ast.BitAnd, ast.Sub,
                     ast.BitXor)):
            set_like = isinstance(right, (set, frozenset)) or (
                isinstance(right, _ConstDictView) and
                right.kind in ("keys", "items")) or (
                isinstance(right, _ConstInstance) and
                isinstance(right.base_value,
                           (set, frozenset)))
            if not set_like:
                return None, False, False, None, True
            kind = self._binop_collision_raise(op, base, right)
            if kind is not None:
                return kind, True, False, None, False
            items = self._container_items(right)
            if items is None:
                return None, True, False, None, False
            try:
                right_set = set(
                    self._copy_container_item(item)
                    for item in items)
                left_set = set(
                    self._copy_container_item(item)
                    for item in base)
                if isinstance(op, ast.BitOr):
                    result_set = left_set | right_set
                elif isinstance(op, ast.BitAnd):
                    result_set = left_set & right_set
                elif isinstance(op, ast.Sub):
                    result_set = left_set - right_set
                else:
                    result_set = left_set ^ right_set
                # Map twin items back to const items by
                # identity of the copy is not available;
                # result contents stay unproven when any
                # element is a defined marker.
                if any(isinstance(item, _ConstInstance)
                       for item in (*base, *items)):
                    return None, True, False, None, False
                result = type(base)(result_set)
            except Exception:
                return None, True, False, None, False
            return None, True, True, result, False
        return None, False, False, None, False

    def _augassign_raise(
            self, op: ast.operator, left: Any, right: Any,
            ) -> tuple[str | None, bool, Any]:
        """(kind, result known?, result) for ``left op= right``
        on defined instances: the in-place dunder first,
        else the binary fallback pair (``__add__`` /
        ``__radd__`` ...) when the in-place slot is absent
        or returns NotImplemented."""
        iops = {
            ast.Add: "__iadd__", ast.Sub: "__isub__",
            ast.Mult: "__imul__", ast.Div: "__itruediv__",
            ast.FloorDiv: "__ifloordiv__", ast.Mod: "__imod__",
            ast.Pow: "__ipow__", ast.LShift: "__ilshift__",
            ast.RShift: "__irshift__", ast.BitOr: "__ior__",
            ast.BitAnd: "__iand__", ast.BitXor: "__ixor__",
            ast.MatMult: "__imatmul__",
        }
        iop = iops.get(type(op))
        if isinstance(left, _ConstMappingProxy):
            # mappingproxy has no in-place slots: ``d |= x``
            # raises TypeError (use ``|``); every other
            # augmented op likewise has no slot and no
            # binary fallback on the proxy itself, unless a
            # defined reflected handler on the right owns it.
            reflected = {
                ast.Add: "__radd__", ast.Mult: "__rmul__",
                ast.BitOr: "__ror__", ast.BitAnd: "__rand__",
                ast.Sub: "__rsub__", ast.BitXor: "__rxor__",
            }.get(type(op))
            if reflected is not None and isinstance(
                    right, (_ConstInstance, _ConstClass)):
                _k, _known, _r, state = \
                    self._operand_protocol(right, reflected)
                if state in ("method", "namespace", "unknown"):
                    kind = self._binop_protocol_raise(
                        op, left, right)
                    return kind, False, None
            return "TypeError", False, None
        if iop is not None and isinstance(left, _ConstInstance):
            kind, known, result, state = self._protocol_call(
                left, iop, 1, [right])
            if kind is not None:
                return kind, False, None
            if state in ("method", "namespace"):
                if known and result is not NotImplemented:
                    return None, True, result
                if not known:
                    return None, False, None
                # NotImplemented: binary fallback below.
            elif state == "unknown":
                return None, False, None
            # builtin/missing in-place slot: the container
            # in-place semantics below own it when the base
            # is a mutable container.
        kind, handled, known_result, result, rejected = \
            self._inplace_container_raise(op, left, right)
        if handled:
            return kind, known_result, result
        kind = self._binop_protocol_raise(op, left, right)
        if kind is None:
            kind = self._binop_collision_raise(op, left, right)
        if kind is None and rejected:
            # Wrong-type operand for the in-place slot: a
            # defined reflected handler may still handle it
            # (its raise/return facts ran in the binop
            # protocol check above); without one, TypeError.
            reflected = {
                ast.Add: "__radd__", ast.Mult: "__rmul__",
                ast.BitOr: "__ror__", ast.BitAnd: "__rand__",
                ast.Sub: "__rsub__", ast.BitXor: "__rxor__",
            }.get(type(op))
            if reflected is not None and isinstance(
                    right, (_ConstInstance, _ConstClass)):
                _k, _known, _r, state = \
                    self._operand_protocol(right, reflected)
                if state in ("method", "namespace", "unknown"):
                    return None, False, None
            return "TypeError", False, None
        if kind is None:
            kind = self._huge_binop_raise(op, left, right)
            if kind is not None:
                return kind, False, None
        if kind is None and not self._binop_refused(
                op, left, right) and all(
                isinstance(side, (bool, int, float, complex,
                                  str, bytes, bytearray, list,
                                  tuple, dict, set, frozenset,
                                  range, slice, type(None),
                                  _ConstInstance, _ConstClass,
                                  _ConstDictView))
                for side in (left, right)) and not (
                isinstance(left, _ConstInstance) and
                self._defined_iter_unknown(left)) and not (
                isinstance(right, _ConstInstance) and
                self._defined_iter_unknown(right)):
            # Twin probe: a plain operand with a defined
            # operand whose reflected slot is absent (or a
            # builtin-base mismatch) raises TypeError here;
            # defined protocol facts above already ran, and
            # twin dummies return None, so a live protocol
            # never raises in the twin.
            try:
                self._apply_binop(
                    op, self._copy_const(left),
                    self._copy_const(right))
            except Exception as exc:
                return type(exc).__name__, False, None
        return kind, False, None

    def _join_element_raise(
            self, receiver: Any, node: ast.Call,
            env: dict[str, Any]) -> str | None:
        """Kind if a join element provably has the wrong type:
        ``''.join([object()])``, ``b''.join(['a'])``. A defined
        str/bytes subclass instance (base_value) is fine."""
        if not node.args:
            return None
        items = self._iter_items(node.args[0], env)
        if items is None:
            known_arg, arg = self._const_value(
                node.args[0], env)
            if known_arg and isinstance(
                    arg, (list, tuple, set, frozenset)):
                items = tuple(arg)
            elif known_arg and isinstance(arg, dict):
                items = tuple(arg)
            else:
                return None
        for item in items:
            if isinstance(receiver, str):
                if isinstance(item, str):
                    continue
                if isinstance(item, _ConstInstance) and \
                        isinstance(item.base_value, str):
                    continue
                if isinstance(item, _ConstUnknown):
                    if isinstance(item.value_type, type) and \
                            not issubclass(item.value_type,
                                           str):
                        return "TypeError"
                    return None
                return "TypeError"
            # bytes / bytearray receiver: bytes-like only.
            if isinstance(item, (bytes, bytearray,
                                 _ConstMemoryView)):
                continue
            if isinstance(item, _ConstInstance) and \
                    isinstance(item.base_value,
                               (bytes, bytearray)):
                continue
            if isinstance(item, _ConstUnknown):
                if isinstance(item.value_type, type) and \
                        not issubclass(item.value_type,
                                       (bytes, bytearray)):
                    return "TypeError"
                return None
            return "TypeError"
        return None

    def _translate_raise(self, receiver: Any, node: ast.Call,
                         env: dict[str, Any]) -> str | None:
        """Kind if ``str.translate(mapping)`` provably raises
        through the mapping protocol: ``__getitem__`` raising
        a non-KeyError for a character present, or returning
        a value that is not None / int / str. KeyError means
        the character is left unchanged. A dict argument is
        probed by the twin; a defined mapping is not."""
        text = receiver
        if isinstance(receiver, _ConstInstance):
            where, _found = self._method_lookup(
                receiver.cls, "translate")
            if where in ("method", "namespace", "unknown"):
                return None
            text = receiver.base_value
        if not isinstance(text, str):
            return None
        if len(node.args) != 1 or node.keywords:
            return "TypeError"
        known_arg, arg = self._const_value(node.args[0], env)
        if not known_arg:
            return None
        if isinstance(arg, dict):
            return None  # twin probe owns plain dicts
        if not isinstance(arg, _ConstInstance):
            return "TypeError"  # not subscriptable mapping
        where, _found = self._method_lookup(arg.cls, "__getitem__")
        if where == "missing" and arg.complete and \
                not isinstance(arg.base_value, dict):
            return "TypeError"
        if where == "unknown":
            return None
        for char in dict.fromkeys(text):
            kind, known, result, state = self._protocol_call(
                arg, "__getitem__", 1)
            if kind is not None:
                return None if kind == "KeyError" else kind
            if state in ("method", "namespace"):
                if known and result is not None and not \
                        isinstance(result, (int, str)):
                    return "TypeError"
                if known and isinstance(result, int) and \
                        not isinstance(result, bool) and \
                        not 0 <= result <= 0x10FFFF:
                    return "ValueError"
                continue
            if state == "unknown":
                return None
            # builtin base mapping: twin probe on the base.
            if isinstance(arg.base_value, dict):
                if ord(char) in arg.base_value:
                    result = arg.base_value[ord(char)]
                    if result is not None and not isinstance(
                            result, (int, str)):
                        return "TypeError"
                continue
            return None
        return None

    def _unbound_container_raise(
            self, obj_type: type, attr: str,
            args: list[Any], kwargs: dict[str, Any],
            ) -> str | None:
        """Kind if ``list.__contains__([C()], 1)`` and kin
        provably raise: the unbound slot scans elements with
        ``__eq__`` exactly like the bound call (the twin's
        dummy eq returns None and masks it), validates the
        self argument's type, and set/dict contains hashes
        and collision-checks the needle."""
        if kwargs or len(args) != 2:
            return "TypeError"
        self_arg, other = args
        if isinstance(self_arg, _ConstUnknown):
            return None
        base = self_arg.base_value if isinstance(
            self_arg, _ConstInstance) else self_arg
        if not isinstance(base, obj_type):
            return "TypeError"
        if attr == "__contains__" and obj_type in (
                set, frozenset, dict):
            kind = self._hash_raise(other)
            if kind is not None:
                return kind
            return self._collision_eq_raise(
                list(base), other)
        if attr in ("__contains__", "count", "index") and \
                obj_type in (list, tuple):
            for item in base:
                if isinstance(item, _ConstInstance) and \
                        isinstance(other, _ConstInstance) and \
                        item.token == other.token and \
                        item.token != 0:
                    if attr == "count":
                        continue
                    return None  # identity match: scan stops
                kind = self._compare_raise(item, other, ast.Eq())
                if kind is not None:
                    return kind
                proto = self._compare_result(
                    item, other, ast.Eq())
                if proto[0]:
                    truth = self._truth_of_value(proto[1])
                    if truth is True and attr != "count":
                        return None
                    if truth is None:
                        return None
                    continue
                try:
                    outcome = self._apply_compare(
                        ast.Eq(), self._copy_const(item),
                        self._copy_const(other))
                except Exception:
                    return None
                if outcome is True and attr != "count":
                    return None
                if outcome is None:
                    return None
            return "ValueError" if attr == "index" else None
        if attr in ("__eq__", "__ne__", "__lt__", "__le__",
                    "__gt__", "__ge__") and obj_type in (
                        list, tuple):
            other_base = other.base_value if isinstance(
                other, _ConstInstance) else other
            if not isinstance(other_base, obj_type):
                return None  # NotImplemented, live
            for item, peer in zip(base, other_base):
                if isinstance(item, _ConstInstance) and \
                        isinstance(peer, _ConstInstance) and \
                        item.token == peer.token and \
                        item.token != 0:
                    continue
                kind = self._compare_raise(item, peer, ast.Eq())
                if kind is not None:
                    return kind
                proto = self._compare_result(
                    item, peer, ast.Eq())
                if proto[0]:
                    truth = self._truth_of_value(proto[1])
                    if truth is True:
                        continue
                    if truth is None:
                        return None
                    # First differing pair decides ordering.
                    if attr in ("__lt__", "__le__", "__gt__",
                                "__ge__"):
                        op = {"__lt__": ast.Lt(),
                              "__le__": ast.LtE(),
                              "__gt__": ast.Gt(),
                              "__ge__": ast.GtE()}[attr]
                        return self._compare_raise(
                            item, peer, op)
                    return None
                try:
                    outcome = self._apply_compare(
                        ast.Eq(), self._copy_const(item),
                        self._copy_const(peer))
                except Exception:
                    return None
                if outcome is True:
                    continue
                if outcome is None:
                    return None
                if attr in ("__lt__", "__le__", "__gt__",
                            "__ge__"):
                    op = {"__lt__": ast.Lt(),
                          "__le__": ast.LtE(),
                          "__gt__": ast.Gt(),
                          "__ge__": ast.GtE()}[attr]
                    return self._compare_raise(item, peer, op)
                return None
            return None
        return None

    def _count_index_raise(
            self, container: Any, attr: str, node: ast.Call,
            env: dict[str, Any]) -> str | None:
        """Kind if list/tuple/range ``count``/``index`` provably
        raises through element ``__eq__`` (identity shortcut
        first, scan stops at a provable match), or ``index``
        provably finds nothing. A range scans with ``==`` for
        a non-int argument (int membership is arithmetic)."""
        if attr not in {"count", "index"} or \
                not isinstance(container, (list, tuple, range)) or \
                len(node.args) != 1 or node.keywords:
            return None
        known_arg, arg = self._const_value(node.args[0], env)
        if not known_arg:
            return None
        if isinstance(container, range) and isinstance(
                arg, int) and not isinstance(arg, bool):
            if attr == "index" and arg not in container:
                return "ValueError"
            return None
        for item in container:
            if isinstance(item, _ConstInstance) and \
                    isinstance(arg, _ConstInstance) and \
                    item.token == arg.token and item.token != 0:
                return None  # identity: found, scan stops
            kind = self._compare_raise(item, arg, ast.Eq())
            if kind is not None:
                return kind
            proto = self._compare_result(item, arg, ast.Eq())
            if proto[0]:
                truth = self._truth_of_value(proto[1])
                if truth is True:
                    return None
                if truth is None:
                    return None
                continue
            try:
                outcome = self._apply_compare(
                    ast.Eq(), self._copy_const(item),
                    self._copy_const(arg))
            except Exception:
                return None
            if outcome is True:
                return None
            if outcome is None:
                return None
        return "ValueError" if attr == "index" else None

    def _print_raise(self, node: ast.Call,
                     env: dict[str, Any]) -> str | None:
        """Kind if ``print(...)`` provably raises: bad keyword
        / sep / end type, ``flush=`` truth protocol, an
        argument's ``__str__`` (``__repr__`` fallback), or
        the ``file=`` write protocol (missing / non-callable
        / raising defined ``write``)."""
        file_value = None
        file_known = False
        for keyword in node.keywords:
            if keyword.arg is not None and keyword.arg not in {
                    "sep", "end", "file", "flush"}:
                return "TypeError"
            if keyword.arg in {"sep", "end"}:
                known_kw, kw_value = self._const_value(
                    keyword.value, env)
                if known_kw and kw_value is not None and not (
                        isinstance(kw_value, str) or (
                            isinstance(kw_value, _ConstInstance)
                            and isinstance(kw_value.base_value,
                                           str))):
                    return "TypeError"
            if keyword.arg == "flush":
                known_kw, kw_value = self._const_value(
                    keyword.value, env)
                if known_kw:
                    kind = self._truth_raise_value(kw_value)
                    if kind is not None:
                        return kind
            if keyword.arg == "file":
                if self._alias_expr(env, keyword.value):
                    return "AttributeError"  # dict: no write
                file_known, file_value = self._const_value(
                    keyword.value, env)
        for arg_node in node.args:
            if isinstance(arg_node, ast.Starred):
                items = self._iter_items(arg_node.value, env)
                values = list(items) if items is not None \
                    else []
            else:
                known_arg, arg_value = self._const_value(
                    arg_node, env)
                values = [arg_value] if known_arg else []
            for value in values:
                kind = self._format_raise_value(value, 115)
                if kind is not None:
                    return kind
        if file_known and file_value is not None:
            if isinstance(file_value, _ConstInstance):
                state, result = self._instance_attr(
                    file_value, "write")
                if state == "raise":
                    return result
                if state == "value":
                    if isinstance(result, _ConstFunction):
                        return self._function_call_raise(
                            result, 1, set(), bound_args=1)
                    if isinstance(result, _ConstInstance):
                        kind, _r, _u = self._instance_call(
                            result, [""], {},
                            arg_count=1, kwarg_names=set())
                        return kind
                    if isinstance(result, _ConstBound):
                        fake = ast.Call(
                            func=ast.Name(
                                id="_write", ctx=ast.Load()),
                            args=[ast.Constant(value="")],
                            keywords=[])
                        return self._bound_call_raise(
                            result, fake, env)
                    if not self._is_callable_const(result):
                        return "TypeError"
                    return None
                return None
            if isinstance(file_value, _ConstClass):
                state, result = self._class_attr(
                    file_value, "write")
                if state == "raise":
                    return result
                return None
            if not hasattr(self._copy_const(file_value),
                           "write"):
                return "AttributeError"
        return None

    def _format_field_raise(
            self, fmt: str, args: list[Any],
            kwargs: dict[str, Any],
            mapping: Any = None) -> str | None:
        """Kind if ``fmt.format(*args, **kwargs)`` /
        ``fmt.format_map(mapping)`` provably raises through
        a field's attribute/item protocol, a missing
        arg/key, or the value's format protocol."""
        import string as _string
        try:
            parsed = list(_string.Formatter().parse(fmt))
        except ValueError:
            return "ValueError"
        auto_index = 0
        for _literal, field, spec, conversion in parsed:
            if field is None:
                continue
            # Split field into first component + .attr/[key]*
            first = field
            rest = ""
            for index, char in enumerate(field):
                if char in ".[":
                    first, rest = field[:index], field[index:]
                    break
            if mapping is not None:
                if isinstance(mapping, _ConstInstance):
                    kind, known, value, _state = \
                        self._protocol_call(
                            mapping, "__getitem__", 1)
                    if kind is not None:
                        return kind
                    if not known:
                        continue
                elif isinstance(mapping, dict):
                    if first not in mapping:
                        return "KeyError"
                    value = mapping[first]
                else:
                    continue
            elif first == "":
                if auto_index >= len(args):
                    return "IndexError"
                value = args[auto_index]
                auto_index += 1
            elif first.isdigit():
                if int(first) >= len(args):
                    return "IndexError"
                value = args[int(first)]
            else:
                if first not in kwargs:
                    return "KeyError"
                value = kwargs[first]
            # .attr / [key] components in order.
            while rest:
                if rest.startswith("."):
                    attr = rest[1:]
                    cut = len(attr)
                    for index, char in enumerate(attr):
                        if char in ".[":
                            cut = index
                            break
                    attr, rest = attr[:cut], attr[cut:]
                    kind = self._attr_load_raise(value, attr)
                    if kind is not None:
                        return kind
                    if isinstance(value, _ConstInstance):
                        state, result = self._instance_attr(
                            value, attr)
                        if state != "value":
                            value = _ConstUnknown()
                            break
                        value = result
                    elif isinstance(value, _ConstClass):
                        state, result = self._class_attr(
                            value, attr)
                        if state != "value":
                            value = _ConstUnknown()
                            break
                        value = result
                    else:
                        try:
                            value = getattr(
                                self._copy_const(value), attr)
                        except Exception as exc:
                            return type(exc).__name__
                else:  # [key]
                    close = rest.find("]")
                    if close < 0:
                        return "ValueError"
                    key_text = rest[1:close]
                    rest = rest[close + 1:]
                    key: Any = int(key_text) \
                        if key_text.isdigit() else key_text
                    if isinstance(value, _ConstInstance):
                        kind, known, result, _state = \
                            self._protocol_call(
                                value, "__getitem__", 1)
                        if kind is not None:
                            return kind
                        if not known:
                            value = _ConstUnknown()
                            break
                        value = result
                    elif isinstance(value, _ConstClass):
                        kind, known, result, _state = \
                            self._class_protocol_call(
                                value, "__getitem__", 1)
                        if kind is not None:
                            return kind
                        if not known:
                            value = _ConstUnknown()
                            break
                        value = result
                    else:
                        try:
                            value = self._copy_const(value)[key]
                        except Exception as exc:
                            return type(exc).__name__
            if spec and "{" in spec:
                kind = self._format_field_raise(
                    spec, args, kwargs, mapping)
                if kind is not None:
                    return kind
            code = {"r": 114, "s": 115, "a": 97}.get(
                conversion or "", -1)
            if spec and "{" not in spec:
                kind = self._format_spec_raise(
                    value, spec, code)
                if kind is not None:
                    return kind
            elif code != -1 or not spec:
                kind = self._format_raise_value(value, code)
                if kind is not None:
                    return kind
        return None

    def _percent_format_raise(
            self, fmt: Any, right: Any) -> str | None:
        """Kind if ``fmt % right`` provably raises: a mapping
        ``__getitem__`` protocol / missing key, not enough
        arguments, or a defined ``__str__``/``__repr__`` /
        numeric protocol on a substituted value."""
        if not isinstance(fmt, (str, bytes)):
            return None
        text = fmt.decode("latin-1") \
            if isinstance(fmt, bytes) else fmt
        import re as _re
        specs = _re.findall(
            r"%(?:\(([^)]*)\))?[#0\- +]*"
            r"(?:\*|\d+)?(?:\.(?:\*|\d+))?[hlL]?([diouxXeEfFgGcrsa%])",
            text)
        specs = [(key, code) for key, code in specs
                 if code != "%"]
        if not specs:
            return None
        if any(key for key, _code in specs):
            for key, code in specs:
                if isinstance(right, _ConstInstance):
                    kind, known, value, _state = \
                        self._protocol_call(
                            right, "__getitem__", 1)
                    if kind is not None:
                        return kind
                    if not known:
                        continue
                elif isinstance(right, dict):
                    if key not in right:
                        return "KeyError"
                    value = right[key]
                else:
                    return "TypeError"
                conv = {"s": 115, "r": 114,
                        "a": 97}.get(code)
                if conv is not None:
                    kind = self._format_raise_value(
                        value, conv)
                    if kind is not None:
                        return kind
            return None
        values = list(right) if isinstance(right, tuple) \
            else [right]
        if len(values) < len(specs):
            return "TypeError"
        for (_key, code), value in zip(specs, values):
            conv = {"s": 115, "r": 114, "a": 97}.get(code)
            if conv is not None:
                if isinstance(fmt, bytes) and code == "s" \
                        and not (isinstance(
                            value, _ConstInstance)
                            and isinstance(
                                value.base_value,
                                (bytes, bytearray))):
                    return "TypeError"
                kind = self._format_raise_value(value, conv)
                if kind is not None:
                    return kind
            elif code in "diouxXc" and isinstance(
                    value, _ConstInstance):
                kind = self._index_raise_value(value)
                if kind is not None:
                    return kind
            elif code in "eEfFgG" and isinstance(
                    value, _ConstInstance):
                kind = self._safe_protocol_raise(
                    "float", [value])
                if kind is not None:
                    return kind
        return None

    def _safe_protocol_raise(self, name: str,
                             args: list[Any]) -> str | None:
        """Exact kind for bool/len/hash/repr/str/ascii/
        format on a defined instance (twin dummies return
        None and would misname the kind as TypeError)."""
        if name == "hash" and args:
            # hash((C(),)): tuple/frozenset elements hash too.
            return self._hash_raise(args[0])
        if not args or not (
                isinstance(args[0], _ConstInstance)
                or (name in {"bool", "hash", "len", "repr",
                             "ascii", "str", "format", "abs",
                             "round", "divmod", "pow"}
                    and isinstance(args[0], _ConstClass))
                or (name in {"repr", "ascii", "str", "format"}
                    and isinstance(args[0], (list, tuple, set,
                                             frozenset, dict,
                                             _ConstDictView)))
                or (name in {"divmod", "pow"} and len(args) > 1
                    and isinstance(args[1], _ConstInstance))):
            return None
        value = args[0]
        if name in {"round", "abs"} and isinstance(
                value, (_ConstInstance, _ConstClass)):
            dunder = "__round__" if name == "round" \
                else "__abs__"
            kind, _known, _result, state = \
                self._operand_protocol(
                    value, dunder, len(args) - 1)
            if kind is not None:
                return kind
            if state in ("method", "namespace", "unknown",
                         "builtin"):
                if name == "round" and len(args) == 2 and \
                        isinstance(args[1], _ConstInstance):
                    return self._index_raise_value(args[1])
                return None
            if isinstance(value, _ConstInstance) and \
                    value.base_value is not None:
                return None
            return "TypeError" if value.complete else None
        if name in {"divmod", "pow"}:
            # Binary divmod/pow follow the operator protocol:
            # direct, else reflected, TypeError when every
            # handler returns NotImplemented / is absent and
            # the plain side cannot handle it. Ternary pow
            # calls only the direct __pow__(other, mod); the
            # reflected slot is never consulted.
            direct = "__divmod__" if name == "divmod" \
                else "__pow__"
            reflected = "__rdivmod__" if name == "divmod" \
                else "__rpow__"
            left = args[0]
            right = args[1] if len(args) > 1 else None
            extra = list(args[2:]) if name == "pow" else []
            plain_may_handle = isinstance(
                right, _ConstInstance) and \
                right.base_value is not None and \
                isinstance(left, type(right.base_value))
            primary_ni = False
            primary_state = "plain"
            if isinstance(left, (_ConstInstance, _ConstClass)):
                kind, known, result, state = \
                    self._operand_protocol(
                        left, direct, 1 + len(extra),
                        [right, *extra])
                primary_state = state
                if kind is not None:
                    return kind
                if state in ("method", "namespace"):
                    if known and result is NotImplemented:
                        primary_ni = True
                    else:
                        return None
                elif state == "unknown":
                    return None
                elif state == "builtin":
                    return None
            if extra:
                if plain_may_handle:
                    return None
                if primary_ni or primary_state == "missing" \
                        or isinstance(
                            right, (_ConstInstance,
                                    _ConstClass)):
                    return "TypeError"
                return None
            reflected_ni = False
            reflected_state = "plain"
            if isinstance(right, (_ConstInstance, _ConstClass)):
                kind, known, result, state = \
                    self._operand_protocol(
                        right, reflected, 1, [left])
                reflected_state = state
                if kind is not None:
                    return kind
                if state in ("method", "namespace"):
                    if known and result is NotImplemented:
                        reflected_ni = True
                    else:
                        return None
                elif state == "unknown":
                    return None
                elif state == "builtin":
                    return None
            if plain_may_handle:
                return None
            if primary_ni and (reflected_ni
                               or reflected_state in (
                                   "plain", "missing")):
                return "TypeError"
            if reflected_ni and primary_state in (
                    "plain", "missing"):
                return "TypeError"
            if primary_state == "missing" and \
                    reflected_state in ("plain", "missing") \
                    and isinstance(
                        left, (_ConstInstance, _ConstClass)) \
                    and left.complete and not (
                        isinstance(left, _ConstInstance)
                        and left.base_value is not None):
                return "TypeError"
            return None
        if name in {"int", "float", "complex", "bin", "hex",
                    "oct"} and isinstance(
                        value, _ConstInstance):
            dunders = {
                "int": ("__int__", "__index__",
                        "__trunc__"),
                "float": ("__float__", "__index__"),
                "complex": ("__complex__", "__float__",
                            "__index__"),
                "bin": ("__index__",),
                "hex": ("__index__",),
                "oct": ("__index__",),
            }[name]
            for dunder in dunders:
                kind, known, result, state = \
                    self._protocol_call(value, dunder)
                if kind is not None:
                    return kind
                if state in ("method", "namespace"):
                    if known and name in {"bin", "hex", "oct",
                                          "int"} and \
                            not isinstance(result, int):
                        return "TypeError"
                    if known and name == "float" and \
                            not isinstance(result, (int, float)):
                        return "TypeError"
                    if known and name == "complex" and \
                            not isinstance(
                                result, (int, float, complex)):
                        return "TypeError"
                    return None
                if state == "unknown":
                    return None
                if state == "builtin":
                    return None
            if value.base_value is not None:
                return None
            return "TypeError" if value.complete else None
        if name == "bool":
            return self._truth_raise_value(value)
        if name == "hash":
            return self._hash_raise(value)
        if name == "len":
            kind, known, result, state = \
                self._operand_protocol(value, "__len__", 0)
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known:
                    return self._len_result_raise(result)[0]
                return None
            if state == "unknown":
                return None
            if isinstance(value, _ConstClass):
                return "TypeError" if value.complete else None
            if value.base_value is not None:
                return None
            return "TypeError" if value.complete else None
        if name in {"repr", "ascii"}:
            return self._format_raise_value(value, 114)
        if name == "str":
            return self._format_raise_value(value, 115)
        if name == "format":
            spec = args[1] if len(args) > 1 else ""
            if isinstance(spec, str) and spec:
                return self._format_spec_raise(value, spec)
            if len(args) > 1 and not isinstance(spec, str):
                return "TypeError"
            return self._format_raise_value(value, -1)
        return None

    def _dict_default_result(self, mapping: dict, attr: str,
                             args: list[Any],
                             ) -> tuple[bool, Any] | None:
        """(known?, value) for ``d.get/pop/setdefault`` on a
        const dict, preserving marker identity of the stored
        value or the default; None = shape unproven."""
        if attr == "get":
            if len(args) not in (1, 2):
                return None
        elif len(args) != 2:
            return None
        key = args[0]
        if self._hash_raise(key) is not None:
            return False, None
        try:
            present = key in mapping
        except Exception:
            return False, None
        if present:
            result = mapping[key]
        elif len(args) == 2:
            result = args[1]
        else:
            result = None
        return (True, result) if self._const_storable(result) \
            else (False, None)

    def _apply_decorator(
            self, decorator: ast.AST, target: Any,
            env: dict[str, Any],
            ) -> tuple[str | None, bool, Any, bool]:
        """(raise kind, result known?, result, unknown?):
        applying one decorator to a function/class target.
        A non-callable decorator, a builtin that rejects a
        function/class (``@len``), a defined class/instance/
        function whose call provably raises, and a decorator
        returning a known non-callable all prove the
        definition's fate; anything else is unknown."""
        known, value = self._const_value(decorator, env)
        if not known:
            return None, False, None, True
        if isinstance(value, _ConstFunction):
            kind = self._function_call_raise(
                value, 1, set())
            if kind is not None:
                return kind, False, None, False
            known_result, result = \
                self._function_call_result(value, [target])
            return None, known_result, result, \
                not known_result
        if isinstance(value, _ConstBound) and \
                value.builtin in ("property", "classmethod",
                                  "staticmethod"):
            if not isinstance(target, _ConstFunction):
                return "TypeError", False, None, False
            if value.builtin == "property":
                return None, True, _ConstProperty(
                    target, token=id(decorator)), False
            wrapped = _ConstFunction(
                target.name, target.min_args, target.max_args,
                target.kwonly, target.kwonly_required,
                target.has_kwargs, target.raise_kind,
                target.return_known, target.return_value,
                target.identity_arg, value.builtin,
                id(decorator), target.param_names,
                is_async=target.is_async,
                yields=target.yields,
                return_node=target.return_node,
                posonly_count=target.posonly_count,
                stateful=target.stateful, body=target.body,
                body_super_ok=target.body_super_ok,
                refs=target.refs,
                pure_body=target.pure_body,
                defaults=target.defaults,
                kwdefaults=target.kwdefaults)
            return None, True, wrapped, False
        if isinstance(value, _ConstBound) and isinstance(
                value.obj, _ConstProperty) and value.attr in (
                    "setter", "getter", "deleter"):
            # @x.setter / @x.getter / @x.deleter: the accessor
            # replaces that slot of the property const, so a
            # later store/load/delete sees its facts.
            if not isinstance(target, _ConstFunction):
                return "TypeError", False, None, False
            prop = value.obj
            return None, True, _ConstProperty(
                target if value.attr == "getter" else prop.fget,
                target if value.attr == "setter" else prop.fset,
                target if value.attr == "deleter" else prop.fdel,
                token=id(decorator)), False
        if isinstance(value, _ConstClass):
            kind, result, unknown = \
                self._class_instantiation(
                    value, [target], {},
                    token=id(decorator))
            return kind, result is not None, result, unknown
        if isinstance(value, _ConstInstance):
            kind, result, unknown = self._instance_call(
                value, [target], {})
            return kind, result is not None or not unknown, \
                result, unknown
        if isinstance(value, _ConstBound):
            if value.builtin is not None:
                import builtins as _builtins_module
                fn = getattr(_builtins_module, value.builtin,
                             None)
                if fn is None:
                    return None, False, None, True
                try:
                    result = fn(self._copy_const(target))
                except Exception as exc:
                    return type(exc).__name__, False, None, \
                        False
                if self._const_storable(result):
                    return None, True, result, False
                return None, True, _ConstUnknown(
                    type(result)), False
            known_obj, obj = self._resolve_bound_obj(
                value, env)
            if not known_obj:
                return None, False, None, True
            if isinstance(obj, _ConstInstance):
                # Bound defined method: check its facts.
                where, method = self._method_lookup(
                    obj.cls, value.attr)
                if where == "method":
                    kind = self._function_call_raise(
                        method, 1, set(), bound_args=1)
                    if kind is not None:
                        return kind, False, None, False
                    known_result, result = \
                        self._function_call_result(
                            method, [obj, target])
                    return None, known_result, result, \
                        not known_result
                return None, False, None, True
            if isinstance(obj, _ConstClass):
                where, method = self._method_lookup(
                    obj, value.attr)
                if where == "method":
                    bound = 1 if method.kind == \
                        "classmethod" else 0
                    kind = self._function_call_raise(
                        method, 1, set(), bound_args=bound)
                    if kind is not None:
                        return kind, False, None, False
                    known_result, result = \
                        self._function_call_result(
                            method, [obj, target])
                    return None, known_result, result, \
                        not known_result
                return None, False, None, True
            try:
                method = getattr(self._copy_const(obj),
                                 value.attr)
                result = method(self._copy_const(target))
            except Exception as exc:
                return type(exc).__name__, False, None, False
            if self._const_storable(result):
                return None, True, result, False
            return None, True, _ConstUnknown(
                type(result)), False
        if isinstance(value, type):
            try:
                result = value(self._copy_const(target))
            except Exception as exc:
                return type(exc).__name__, False, None, False
            if self._const_storable(result):
                return None, True, result, False
            return None, True, _ConstUnknown(
                type(result)), False
        if not self._is_callable_const(value):
            return "TypeError", False, None, False
        return None, False, None, True

    def _apply_decorators(
            self, decorators: list[ast.expr], target: Any,
            env: dict[str, Any],
            ) -> tuple[str | None, bool, Any, bool]:
        """Decorators apply bottom-up."""
        current = target
        for decorator in reversed(decorators):
            kind, known, result, unknown = \
                self._apply_decorator(decorator, current, env)
            if kind is not None:
                return kind, False, None, False
            if unknown or not known:
                return None, False, None, True
            current = result
        return None, True, current, False

    def _fresh_real_class(self, marker: _ConstClass,
                          ) -> type | None:
        """A fresh (uncached) twin class, safe to mutate in a
        store probe; the cached twin stays untouched."""
        saved = marker.real
        marker.real = None
        try:
            return self._real_class(marker)
        finally:
            marker.real = saved

    def _twin_store_raise(self, probe: Any, attr: str,
                          delete: bool, known_value: bool,
                          value: Any) -> str | None:
        """Kind if storing/deleting ``attr`` on a fresh twin
        provably raises. With an unproven value only a
        readonly attribute proves anything: a valid value
        may exist, so the store is unproven, never guessed."""
        if delete:
            try:
                delattr(probe, attr)
            except Exception as exc:
                return type(exc).__name__
            return None
        if not known_value:
            return None
        try:
            setattr(probe, attr, self._copy_const(value))
        except Exception as exc:
            return type(exc).__name__
        return None

    def _function_store_raise(self, marker: _ConstFunction,
                              attr: str, delete: bool,
                              known_value: bool = False,
                              value: Any = None) -> str | None:
        """Attribute store/delete on a defined function:
        special attributes are type-checked or readonly
        (``__defaults__`` tuple/None, ``__kwdefaults__`` /
        ``__annotations__`` / ``__dict__`` dict,
        ``__name__`` / ``__qualname__`` str, ``__code__``
        code, ``__closure__`` / ``__globals__`` readonly);
        ``__module__`` / ``__doc__`` accept anything. A
        dummy function proves the store exactly.
        classmethod/staticmethod wrappers accept any
        attribute store."""
        if marker.kind in ("classmethod", "staticmethod"):
            # __func__ / __isabstractmethod__ are readonly on
            # the descriptor object; other attributes land
            # in its __dict__.
            if attr in ("__func__", "__isabstractmethod__"):
                return "AttributeError"
            if delete and attr not in marker.attrs:
                return "AttributeError"
            return None
        if marker.kind != "plain":
            if delete and attr not in marker.attrs:
                return "AttributeError"
            return None
        if delete and attr in marker.attrs and attr not in (
                "__defaults__", "__kwdefaults__",
                "__annotations__", "__name__", "__qualname__",
                "__dict__", "__code__", "__closure__",
                "__globals__"):
            return None  # deleting a stored custom attribute
        if attr in ("__closure__", "__globals__"):
            return "AttributeError"  # readonly
        if attr == "__code__" and not delete and known_value \
                and isinstance(value, _ConstCode):
            if value.closure_count != marker.closure_count:
                return "ValueError"
            return None
        def _dummy(*_a: Any, **_k: Any) -> None:
            return None
        if delete:
            if attr in marker.attrs:
                try:
                    setattr(_dummy, attr,
                            self._copy_const(marker.attrs[attr]))
                except Exception:
                    pass
            return self._twin_store_raise(
                _dummy, attr, True, False, None)
        if not known_value:
            return None
        return self._twin_store_raise(
            _dummy, attr, False, True, value)

    def _exc_store_raise(self, exc: _ConstExc, attr: str,
                         delete: bool,
                         known_value: bool = False,
                         value: Any = None) -> str | None:
        """Attribute store/delete on a builtin exception
        instance: chaining attributes are type-checked
        (``__cause__`` / ``__context__`` exception-or-None,
        ``__traceback__`` traceback-or-None,
        ``__suppress_context__`` bool, ``args`` iterable)
        and may not be deleted. A fresh twin proves it."""
        probe = self._copy_const(exc)
        if not isinstance(probe, BaseException):
            if attr in ("__cause__", "__context__",
                        "__traceback__", "args") and delete:
                return "TypeError"
            return None
        return self._twin_store_raise(
            probe, attr, delete, known_value, value)

    def _generic_store_raise(self, obj: Any, attr: str,
                             delete: bool,
                             known_value: bool = False,
                             value: Any = None) -> str | None:
        """Store/delete on a plain const twin. With an
        unproven value, only a store that raises for every
        representative value type proves anything (a
        no-__dict__ object, a readonly attribute); a
        value-typed special attribute (type.__name__ = 1)
        needs the real assigned value."""
        if isinstance(obj, (_ConstTypeAlias, _ConstTypeParam,
                            _ConstSuper, _ConstBoundDescriptor)):
            return "AttributeError"  # readonly objects
        if isinstance(obj, _ConstDescriptor) and attr in (
                "__func__", "__isabstractmethod__"):
            return "AttributeError"  # readonly descriptor
        if isinstance(obj, _ConstTraceback):
            if attr == "tb_next":
                if delete:
                    return "TypeError"
                if not known_value:
                    return None
                return None if value is None or isinstance(
                    value, _ConstTraceback) else "TypeError"
            if attr.startswith("__") and attr.endswith("__"):
                return None  # structural dunder: unproven
            return "AttributeError"  # readonly, no __dict__
        if isinstance(obj, _ConstFrame):
            if attr == "f_trace":
                return None  # writable / deletable
            if attr in ("f_trace_lines", "f_trace_opcodes"):
                if delete:
                    return "TypeError"
                if not known_value:
                    return None
                return None if isinstance(value, bool) \
                    else "TypeError"
            if attr == "f_lineno":
                # Only a trace function may set it.
                return "AttributeError" if delete \
                    else "ValueError"
            if attr.startswith("__") and attr.endswith("__"):
                return None  # structural dunder: unproven
            return "AttributeError"  # readonly, no __dict__
        if delete or known_value:
            return self._twin_store_raise(
                self._copy_const(obj), attr, delete,
                known_value, value)
        representatives: list[Any] = [
            None, 1, "x", (), {}, [], object(), int,
            ValueError(), (lambda: None).__code__]
        try:
            raise ValueError
        except ValueError as exc:
            representatives.append(exc.__traceback__)
        kind = None
        for representative in representatives:
            probe = self._copy_const(obj)
            try:
                setattr(probe, attr, representative)
            except Exception as exc:
                kind = type(exc).__name__
            else:
                return None
        return kind

    def _instance_store_raise(self, instance: _ConstInstance,
                              attr: str,
                              delete: bool,
                              known_value: bool = False,
                              value: Any = None) -> str | None:
        """Attribute store/delete on a defined instance:
        property/descriptor accessors, ``__setattr__`` /
        ``__delattr__`` hooks, ``__slots__`` without
        ``__dict__``, deleting a missing attribute. A defined
        ``__setattr__`` / ``__delattr__`` intercepts the store
        before any property/descriptor accessor runs."""
        hook_name = "__delattr__" if delete else "__setattr__"
        kind, _known, _result, state = self._protocol_call(
            instance, hook_name, 1 if delete else 2,
            [attr] if delete else
            ([attr, value] if known_value else None))
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            return None  # the hook decides; no deterministic raise
        where, found = self._method_lookup(instance.cls, attr)
        if where == "namespace" and isinstance(
                found, _ConstProperty):
            accessor = found.fdel if delete else found.fset
            if accessor is None:
                return "AttributeError"
            if isinstance(accessor, _ConstFunction):
                kind = self._function_call_raise(
                    accessor, 0 if delete else 1, set(),
                    bound_args=1)
                if kind is not None:
                    return kind
                if delete or known_value:
                    return self._defined_body_raise(
                        accessor,
                        [instance] if delete
                        else [instance, value])
                return None
            if not isinstance(accessor, _ConstUnknown):
                return "TypeError"
            return None
        if where == "namespace" and isinstance(
                found, _ConstInstance):
            hook_name = "__delete__" if delete else "__set__"
            hwhere, hook = self._method_lookup(
                found.cls, hook_name)
            if hwhere == "method":
                kind = self._function_call_raise(
                    hook, 1 if delete else 2, set(),
                    bound_args=1)
                if kind is not None:
                    return kind
                if delete or known_value:
                    return self._defined_body_raise(
                        hook,
                        [found, instance] if delete
                        else [found, instance, value])
                return None
            if hwhere == "unknown":
                return None
        if attr in ("__class__", "__dict__", "__cause__",
                    "__context__", "__traceback__",
                    "__suppress_context__", "args",
                    "__weakref__"):
            # Structural special attributes: __class__ /
            # __dict__ assignment is layout- and type-checked,
            # exception chaining attributes are type-checked
            # on exception instances (plain instances just
            # store them in __dict__). A fresh twin instance
            # proves the store/delete exactly; the hook and
            # descriptor checks above already ran.
            if not delete and not known_value and \
                    attr != "__class__":
                # An unproven value still cannot land on a
                # slots instance with no __dict__ and no slot
                # for the attribute.
                slot_names: tuple = ()
                has_dict = False
                stack = [instance.cls]
                seen_ids: set[int] = set()
                while stack:
                    current = stack.pop()
                    if not isinstance(current, _ConstClass) \
                            or id(current) in seen_ids:
                        continue
                    seen_ids.add(id(current))
                    if current.slots is not None:
                        slot_names += current.slots
                        if "__dict__" in current.slots:
                            has_dict = True
                    for base in current.bases:
                        if isinstance(base, _ConstClass):
                            stack.append(base)
                        elif isinstance(base, type) and \
                                base is not object:
                            has_dict = True
                if slot_names and not has_dict and \
                        attr not in slot_names:
                    return "AttributeError"
                return None
            return self._twin_store_raise(
                self._copy_const(instance), attr, delete,
                known_value, value)
        if delete:
            state, _value = self._instance_attr(instance, attr)
            if state == "raise":
                return "AttributeError"
            if attr not in instance.attrs and \
                    instance.complete and where in (
                        "method", "namespace", "builtin"):
                # Deleting a class attribute through the
                # instance raises AttributeError.
                return "AttributeError"
            return None
        slots = None
        stack = [instance.cls]
        seen: set[int] = set()
        has_dict = False
        while stack:
            current = stack.pop()
            if not isinstance(current, _ConstClass) or \
                    id(current) in seen:
                continue
            seen.add(id(current))
            if current.slots is not None:
                slots = (slots or ()) + current.slots
                if "__dict__" in current.slots:
                    has_dict = True
            for base in current.bases:
                if isinstance(base, _ConstClass):
                    stack.append(base)
                elif isinstance(base, type) and \
                        base is not object:
                    has_dict = True
        if slots is not None and not has_dict and \
                attr not in slots:
            return "AttributeError"
        return None

    def _class_store_raise(self, cls: _ConstClass, attr: str,
                           delete: bool,
                           known_value: bool = False,
                           value: Any = None) -> str | None:
        """Attribute store/delete on the class object: a
        metaclass ``__setattr__`` / ``__delattr__`` hook, a
        metaclass data descriptor, a structural special
        attribute (``__base__`` / ``__bases__`` / ``__mro__``
        / ``__dict__``
        / ``__name__`` / ``__qualname__``), or deleting an
        attribute the class does not have."""
        hook_name = "__delattr__" if delete else "__setattr__"
        kind, _known, _result, state = \
            self._class_protocol_call(
                cls, hook_name, 1 if delete else 2,
                [attr] if delete else
                ([attr, value] if known_value else None))
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            return None
        # A data descriptor on the metaclass intercepts the
        # store before the class namespace is touched.
        meta = cls.metaclass
        if isinstance(meta, _ConstClass):
            mwhere, mfound = self._method_lookup(meta, attr)
            if mwhere == "namespace" and isinstance(
                    mfound, _ConstProperty):
                accessor = mfound.fdel if delete else mfound.fset
                if accessor is None:
                    return "AttributeError"
                if isinstance(accessor, _ConstFunction):
                    kind = self._function_call_raise(
                        accessor, 0 if delete else 1, set(),
                        bound_args=1)
                    if kind is not None:
                        return kind
                    if delete or known_value:
                        return self._defined_body_raise(
                            accessor,
                            [cls] if delete else [cls, value])
                    return None
                if not isinstance(accessor, _ConstUnknown):
                    return "TypeError"
                return None
            if mwhere == "namespace" and isinstance(
                    mfound, _ConstInstance):
                dhook = "__delete__" if delete else "__set__"
                hwhere, hook = self._method_lookup(
                    mfound.cls, dhook)
                if hwhere == "method":
                    kind = self._function_call_raise(
                        hook, 1 if delete else 2, set(),
                        bound_args=1)
                    if kind is not None:
                        return kind
                    if delete or known_value:
                        return self._defined_body_raise(
                            hook,
                            [mfound, cls] if delete
                            else [mfound, cls, value])
                    return None
                if hwhere == "unknown":
                    return None
        if attr in ("__base__", "__bases__", "__mro__",
                    "__dict__", "__name__", "__qualname__",
                    "__flags__", "__basicsize__",
                    "__itemsize__", "__dictoffset__",
                    "__weakrefoffset__"):
            if attr in ("__base__", "__mro__", "__dict__",
                        "__flags__", "__basicsize__",
                        "__itemsize__", "__dictoffset__",
                        "__weakrefoffset__"):
                # Readonly layout/structural attributes:
                # store and delete both raise AttributeError
                # (after any metaclass hook/data descriptor
                # above, which intercepts first).
                return "AttributeError"
            if delete:
                return "TypeError"  # cannot delete
            if not known_value:
                return None  # a valid value may exist
            if attr in ("__name__", "__qualname__") and \
                    not isinstance(value, str):
                return "TypeError"
            if attr == "__bases__":
                if not isinstance(value, tuple) or not value:
                    return "TypeError"
                if not all(isinstance(base, (type, _ConstClass))
                           for base in value):
                    return "TypeError"
                # Layout/deallocator compatibility is proven
                # on a fresh twin class (the cached twin must
                # not be mutated by the probe).
                twin = self._fresh_real_class(cls)
                if twin is None:
                    return None
                return self._twin_store_raise(
                    twin, attr, delete, known_value, value)
            return None
        if delete:
            state_attr, _value = self._class_attr(cls, attr)
            if state_attr == "raise":
                return "AttributeError"
            if attr not in cls.namespace and \
                    attr not in cls.method_info and cls.complete:
                return "AttributeError"
        return None

    def _update_instance_attr(self, env: dict[str, Any],
                              instance: _ConstInstance,
                              attr: str, value: Any,
                              delete: bool = False) -> None:
        """Track c.x = v / del c.x across instance aliases."""
        for key in list(env):
            if key.startswith(self._CONST_PREFIX) and \
                    isinstance(env[key], _ConstInstance) and \
                    env[key].token == instance.token and \
                    instance.token != 0:
                attrs = dict(env[key].attrs)
                if delete:
                    attrs.pop(attr, None)
                else:
                    attrs[attr] = value
                env[key] = _ConstInstance(
                    env[key].cls, attrs, env[key].token,
                    env[key].complete, env[key].base_value)

    def _attr_store_update(self, env: dict[str, Any],
                           target: ast.AST, known_value: bool,
                           value: Any,
                           delete: bool = False) -> bool:
        """Track c.x = v / C.x = v / f.x = v / del c.x on a
        named defined instance/class/function, so a later
        load/call sees the stored bound callable or value.
        False when the target is not such a store."""
        if not isinstance(target, ast.Attribute):
            return False
        if isinstance(target.value, ast.Name):
            known_obj, obj = self._get_const(
                env, target.value.id)
        else:
            # C.m.__code__ = ...: the receiver folds to the
            # method marker itself.
            known_obj, obj = self._const_value(
                target.value, env)
        if not known_obj:
            return False
        return self._attr_store_update_value(
            env, obj, target.attr, known_value, value, delete)

    def _attr_store_update_value(
            self, env: dict[str, Any], obj: Any, attr: str,
            known_value: bool, value: Any,
            delete: bool = False) -> bool:
        """The store tracking itself, by object const: direct
        attribute stores and setattr()/delattr() alike, so
        setattr(f, '__code__', g.__code__) is seen by the
        next f(...) call exactly like f.__code__ = ..."""
        stored = value if known_value else _ConstUnknown()
        if isinstance(obj, _ConstInstance):
            self._update_instance_attr(
                env, obj, attr, stored, delete)
            return True
        if isinstance(obj, _ConstClass):
            if delete:
                obj.namespace.pop(attr, None)
                obj.method_info.pop(attr, None)
                obj.methods = frozenset(
                    m for m in obj.methods if m != attr)
            else:
                obj.namespace[attr] = stored
                if isinstance(stored, _ConstFunction):
                    obj.method_info[attr] = stored
                    obj.methods = obj.methods | {attr}
                else:
                    obj.method_info.pop(attr, None)
                    obj.methods = frozenset(
                        m for m in obj.methods if m != attr)
            obj.real = None
            return True
        if isinstance(obj, _ConstFunction):
            if delete:
                obj.attrs.pop(attr, None)
            else:
                obj.attrs[attr] = stored
            return True
        return False

    @classmethod
    def _set_view_released(cls, env: dict[str, Any],
                           token: int) -> None:
        """Release every alias of one memoryview object."""
        for key in list(env):
            if key.startswith(cls._CONST_PREFIX) and \
                    isinstance(env[key], _ConstMemoryView) and \
                    env[key].token == token and token != 0:
                env[key] = _ConstMemoryView(
                    env[key].obj, env[key].source, True, token)
            elif key.startswith(cls._CONST_PREFIX) and \
                    isinstance(env[key], _ConstBound) and \
                    isinstance(env[key].obj, _ConstMemoryView) \
                    and env[key].obj.token == token and \
                    token != 0:
                view = env[key].obj
                env[key] = _ConstBound(
                    _ConstMemoryView(view.obj, view.source,
                                     True, token),
                    env[key].attr, env[key].source,
                    env[key].builtin, env[key].proven)

    def _spec_text(self, node: ast.AST,
                   env: dict[str, Any],
                   ) -> tuple[bool, str, bool]:
        """(known?, text, contains-default-repr?) for a
        nested f-string format spec: ``f'{1:{C()}}'`` has a
        spec whose text is C()'s default repr, provably an
        invalid spec even though the exact text is unknown."""
        known, value = self._const_value(node, env)
        if known and isinstance(value, str):
            return True, value, False
        if not isinstance(node, ast.JoinedStr):
            return False, "", False
        parts: list[str] = []
        default_repr = False
        for part in node.values:
            if isinstance(part, ast.Constant) and isinstance(
                    part.value, str):
                parts.append(part.value)
                continue
            if not isinstance(part, ast.FormattedValue):
                return False, "", default_repr
            known_part, part_value = self._const_value(
                part.value, env)
            if not known_part:
                return False, "", default_repr
            sub_spec = ""
            if part.format_spec is not None:
                sub_known, sub_spec, sub_default = \
                    self._spec_text(part.format_spec, env)
                if not sub_known:
                    return False, "", default_repr or sub_default
            if isinstance(part_value, (_ConstInstance,
                                       _ConstClass)):
                formatted = self._format_result(
                    part_value, part.conversion)
                if formatted is None:
                    # Default repr text: <... object at 0x...>
                    # or <class '...'>, unless a defined
                    # __format__/__str__/__repr__ is unproven.
                    chain = ("__repr__",) if part.conversion \
                        in (114, 97) else (
                            "__str__", "__repr__") if \
                        part.conversion == 115 else (
                            "__format__", "__str__", "__repr__")
                    unproven = False
                    for dunder in chain:
                        _k, _kr, _r, state = \
                            self._operand_protocol(
                                part_value, dunder,
                                1 if dunder == "__format__"
                                else 0)
                        if state in ("method", "namespace",
                                     "unknown"):
                            unproven = True
                            break
                    if unproven:
                        return False, "", default_repr
                    default_repr = True
                    parts.append("<object>")
                    continue
                text, _from_format = formatted
                try:
                    parts.append(format(text, sub_spec)
                                 if sub_spec else text)
                except Exception:
                    return False, "", default_repr
                continue
            probe = self._copy_const(part_value)
            try:
                if part.conversion == 114:
                    probe = repr(probe)
                elif part.conversion == 97:
                    probe = ascii(probe)
                elif part.conversion == 115:
                    probe = str(probe)
                parts.append(format(probe, sub_spec)
                             if sub_spec else (
                                 probe if isinstance(probe, str)
                                 else str(probe)))
            except Exception:
                return False, "", default_repr
        if default_repr:
            return False, "", True
        return True, "".join(parts), False

    def _deterministic_raise(self, node: ast.AST,
                             env: dict[str, Any],
                             captured: dict[str, Any] | None = None,
                             ) -> str | None:
        """Exception name if evaluating ``node``'s own operation
        provably raises, given const operands. ``captured``
        carries operand values folded before children walked
        (a walrus in a later operand must not rewrite an
        earlier operand's value). Children themselves are
        walked by the caller first, so a kwargs read before
        the raise point still counts."""
        captured = captured or {}
        try:
            if isinstance(node, ast.Name):
                return self._undefined_name_kind(node.id, env)
            if isinstance(node, ast.BinOp):
                if "left" in captured and "right" in captured:
                    left, right = captured["left"], captured["right"]
                else:
                    known_left, left = self._const_value(
                        node.left, env)
                    known_right, right = self._const_value(
                        node.right, env)
                    if not (known_left and known_right):
                        return None
                if isinstance(node.op, (ast.BitOr, ast.BitAnd,
                                        ast.Sub, ast.BitXor)):
                    for side in (left, right):
                        if isinstance(side, (set, frozenset)):
                            for item in side:
                                kind = self._hash_raise(item)
                                if kind is not None:
                                    return kind
                    kind = self._binop_collision_raise(
                        node.op, left, right)
                    if kind is not None:
                        return kind
                if isinstance(node.op, ast.Mod):
                    percent_kind = self._percent_format_raise(
                        left, right)
                    if percent_kind is not None:
                        return percent_kind
                if isinstance(node.op, ast.BitOr) and all(
                        isinstance(part, (type,
                                          _ConstGenericAlias,
                                          _ConstUnion,
                                          _ConstTypeAlias,
                                          _ConstClass))
                        for part in (left, right)):
                    kind, _handled = \
                        self._union_binop_raise(left, right)
                    return kind  # else union creation is lazy
                proto_kind = self._binop_protocol_raise(
                    node.op, left, right)
                if proto_kind is not None:
                    return proto_kind
                plain_kind = self._plain_binop_raise(
                    node.op, left, right)
                if plain_kind is not None:
                    return plain_kind
                huge_kind = self._huge_binop_raise(
                    node.op, left, right)
                if huge_kind is not None:
                    return huge_kind
                if self._binop_refused(node.op, left, right):
                    return None
                if self._defined_iter_unknown(left) or \
                        self._defined_iter_unknown(right):
                    return None  # twin simulation may not end
                self._apply_binop(node.op, self._copy_const(left),
                                  self._copy_const(right))
                return None
            if isinstance(node, ast.UnaryOp):
                if isinstance(node.op, ast.Not):
                    return self._truth_raise(node.operand, env)
                known, value = self._const_value(node.operand, env)
                if not known:
                    return None
                if isinstance(value, _ConstInstance):
                    dunder = {ast.USub: "__neg__",
                              ast.UAdd: "__pos__",
                              ast.Invert: "__invert__"}[
                                  type(node.op)]
                    kind, _k, _r, state = self._protocol_call(
                        value, dunder)
                    if kind is not None:
                        return kind
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None
                    if value.base_value is None:
                        return "TypeError" if value.complete \
                            else None
                    value = value.base_value
                if isinstance(value, _ConstClass):
                    # -C / +C / ~C invoke the metaclass
                    # protocol; the twin's dummy hooks would
                    # mask a raising one.
                    dunder = {ast.USub: "__neg__",
                              ast.UAdd: "__pos__",
                              ast.Invert: "__invert__"}[
                                  type(node.op)]
                    kind, _k, _r, state = \
                        self._class_protocol_call(
                            value, dunder)
                    if kind is not None:
                        return kind
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None
                if isinstance(node.op, ast.USub):
                    -self._copy_const(value)
                elif isinstance(node.op, ast.UAdd):
                    +self._copy_const(value)
                elif isinstance(node.op, ast.Invert):
                    ~self._copy_const(value)
                return None
            if isinstance(node, ast.Subscript):
                if "value" in captured and "slice" in captured:
                    value, index = captured["value"], captured["slice"]
                else:
                    known_value, value = self._const_value(
                        node.value, env)
                    known_slice, index = self._const_value(
                        node.slice, env)
                    if not (known_value and known_slice):
                        return None
                if isinstance(value, _ConstInstance):
                    kind, _known, _result, state = \
                        self._protocol_call(
                            value, "__getitem__", 1, [index])
                    if kind is not None:
                        return kind
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None
                    if state == "missing" and \
                            value.base_value is None:
                        return "TypeError" \
                            if value.complete else None
                if isinstance(value, _ConstClass):
                    # Metaclass __getitem__ wins over the
                    # class's own __class_getitem__.
                    kind, _known, _result, state = \
                        self._class_protocol_call(
                            value, "__getitem__", 1, [index])
                    if kind is not None:
                        return kind
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None
                    kind, _known, _result, state = \
                        self._protocol_call(
                            _ConstInstance(
                                value, {}, token=0,
                                complete=value.complete),
                            "__class_getitem__", 1,
                            [index])
                    if kind is not None:
                        return kind
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None
                    return "TypeError" if value.complete \
                        else None
                self._copy_const(value)[index]
                return None
            if isinstance(node, ast.Attribute):
                if "value" in captured:
                    value = captured["value"]
                else:
                    known, value = self._const_value(
                        node.value, env)
                    if not known:
                        return None
                if isinstance(value, (_ConstInstance,
                                      _ConstClass, _ConstSuper,
                                      _ConstTypeAlias,
                                      _ConstTypeParam,
                                      _ConstBoundDescriptor,
                                      _ConstDescriptor,
                                      _ConstCode, _ConstFunction,
                                      _ConstProperty, _ConstIter,
                                      _ConstMemberDescriptor,
                                      _ConstGetSetDescriptor)):
                    return self._attr_load_raise(
                        value, node.attr)
                if isinstance(value, _ConstUnknown):
                    return None
                getattr(self._copy_const(value), node.attr)
                return None
            if isinstance(node, ast.Call):
                return self._deterministic_call_raise(node, env)
            if isinstance(node, ast.Await):
                known, value = self._const_value(node.value, env)
                if known and not hasattr(value, "__await__"):
                    return "TypeError"
                return None
            if isinstance(node, (ast.Starred, ast.YieldFrom)):
                known, value = self._const_value(node.value, env)
                if known:
                    return self._iter_raise_value(value)
                return None
            if isinstance(node, ast.FormattedValue):
                known, value = self._const_value(node.value, env)
                if not known:
                    return None
                spec = ""
                spec_default_repr = False
                if node.format_spec is not None:
                    known_spec, spec, spec_default_repr = \
                        self._spec_text(node.format_spec, env)
                    if not known_spec:
                        if not spec_default_repr:
                            return None
                        # Spec text contains a default object
                        # repr (<... object at 0x...>), which
                        # is an invalid format spec for every
                        # plain value and for the str fallback.
                        if isinstance(value, _ConstInstance):
                            kind = self._format_raise_value(
                                value, node.conversion)
                            if kind is not None:
                                return kind
                            _k, _known_r, _r, fstate = \
                                self._operand_protocol(
                                    value, "__format__", 1)
                            if fstate in ("method", "namespace",
                                          "unknown"):
                                return None
                            return "ValueError"
                        if isinstance(value, _ConstClass):
                            _k, _known_r, _r, fstate = \
                                self._operand_protocol(
                                    value, "__format__", 1)
                            if fstate in ("method", "namespace",
                                          "unknown"):
                                return None
                            return "ValueError"
                        probe = self._copy_const(value)
                        if node.conversion in (114, 97, 115):
                            probe = str(probe)
                        try:
                            format(probe,
                                   "<__main__.C object at 0x0>")
                        except Exception as exc:
                            return type(exc).__name__
                        return None
                if isinstance(value, (list, tuple, set,
                                      frozenset, dict,
                                      _ConstDictView)):
                    if node.conversion in (114, 97, 115) \
                            or not spec:
                        kind = self._format_raise_value(
                            value, node.conversion)
                        if kind is not None:
                            return kind
                    if spec:
                        format("x", spec)
                    return None
                if isinstance(value, (_ConstInstance,
                                      _ConstClass)):
                    if spec:
                        return self._format_spec_raise(
                            value, spec, node.conversion)
                    return self._format_raise_value(
                        value, node.conversion)
                value = self._copy_const(value)
                if node.conversion == 114:
                    value = repr(value)
                elif node.conversion == 97:
                    value = ascii(value)
                elif node.conversion == 115:
                    value = str(value)
                format(value, spec)
                return None
            if isinstance(node, ast.Compare):
                operands = [node.left, *node.comparators]
                values = []
                for operand in operands:
                    known_op, op_value = self._const_value(
                        operand, env)
                    if not known_op:
                        return None
                    values.append(op_value)
                for index, op in enumerate(node.ops):
                    kind = self._compare_raise(
                        values[index], values[index + 1], op)
                    if kind is not None:
                        return kind
                    proto = self._compare_result(
                        values[index], values[index + 1], op)
                    if proto[0]:
                        truth = self._truth_of_value(proto[1])
                    else:
                        outcome = self._apply_compare(
                            op,
                            self._copy_const(values[index]),
                            self._copy_const(values[index + 1]))
                        truth = outcome
                    if truth is not True:
                        return None  # later links conditional
                return None
            if isinstance(node, ast.BoolOp):
                definite = True
                for index, operand in enumerate(node.values):
                    if index == len(node.values) - 1:
                        break  # last operand is not truth-tested
                    if definite:
                        kind = self._truth_raise(operand, env)
                        if kind is not None:
                            return kind
                    truth = self._const_truth(operand, env)
                    if isinstance(node.op, ast.And) \
                            and truth is False:
                        return None
                    if isinstance(node.op, ast.Or) \
                            and truth is True:
                        return None
                    if truth is None:
                        definite = False
                return None
            if isinstance(node, ast.Set):
                prior_elts: list[Any] = []
                for elt in node.elts:
                    if isinstance(elt, ast.Starred):
                        kind = self._consumed_iter_raise(
                            elt.value, env, None, "set")
                        if kind is not None:
                            return kind
                        items = self._iter_items(
                            elt.value, env)
                        if items is not None:
                            for item in items:
                                kind = \
                                    self._collision_eq_raise(
                                        prior_elts, item)
                                if kind is not None:
                                    return kind
                                prior_elts.append(item)
                        continue
                    known_elt, elt_value = self._const_value(
                        elt, env)
                    if known_elt:
                        kind = self._hash_raise(elt_value)
                        if kind is not None:
                            return kind
                        kind = self._collision_eq_raise(
                            prior_elts, elt_value)
                        if kind is not None:
                            return kind
                        prior_elts.append(elt_value)
                return None
            if isinstance(node, ast.Dict):
                prior_keys2: list[Any] = []
                for key_node, value_node in zip(
                        node.keys, node.values):
                    if key_node is None:
                        known_unpack, unpack_value = \
                            self._const_value(value_node, env)
                        if known_unpack and isinstance(
                                unpack_value,
                                _ConstMappingProxy):
                            unpack_value = unpack_value.mapping
                        if known_unpack and not isinstance(
                                unpack_value, dict):
                            return "TypeError"
                        if known_unpack and isinstance(
                                unpack_value, dict):
                            for unpack_key in unpack_value:
                                kind = \
                                    self._collision_eq_raise(
                                        prior_keys2,
                                        unpack_key)
                                if kind is not None:
                                    return kind
                                prior_keys2.append(unpack_key)
                        continue
                    known_key, key_value = self._const_value(
                        key_node, env)
                    if known_key:
                        kind = self._hash_raise(key_value)
                        if kind is not None:
                            return kind
                        kind = self._collision_eq_raise(
                            prior_keys2, key_value)
                        if kind is not None:
                            return kind
                        prior_keys2.append(key_value)
                return None
        except Exception as exc:  # noqa: BLE001 - proof by probe
            return type(exc).__name__
        return None

    def _type_check_result(
            self, spec: Any, obj: Any, obj_known: bool,
            issub: bool) -> tuple[str | None, bool, Any]:
        """(raise kind, result known?, result) for
        ``isinstance(obj, spec)`` / ``issubclass(obj, spec)``
        honouring metaclass ``__instancecheck__`` /
        ``__subclasscheck__`` hooks and tuple short-circuit:
        an earlier matching element stops before a later
        raising hook is ever called."""
        if isinstance(spec, tuple):
            for part in spec:
                kind, known, result = self._type_check_result(
                    part, obj, obj_known, issub)
                if kind is not None:
                    return kind, False, None
                if known:
                    truth = self._truth_of_value(result)
                    if truth is True:
                        return None, True, result
                    if truth is False:
                        continue
                return None, False, None
            return None, True, False
        if isinstance(spec, _ConstClass):
            hook_name = "__subclasscheck__" if issub \
                else "__instancecheck__"
            kind, known, result, state = \
                self._class_protocol_call(spec, hook_name, 1)
            if kind is not None:
                return kind, False, None
            if state in ("method", "namespace"):
                if known:
                    # isinstance/issubclass bool() the hook
                    # result: a raising __bool__ raises here.
                    truth_kind = self._truth_raise_value(result)
                    if truth_kind is not None:
                        return truth_kind, False, None
                    return None, True, result
                return None, False, None
            if state == "unknown":
                return None, False, None
        if not self._is_type_arg(spec):
            return "TypeError", False, None
        if not obj_known:
            return None, False, None
        result = self._type_spec_match(spec, obj, issub)
        if result is None:
            return None, False, None
        return None, True, result

    def _attr_load_raise(self, obj: Any, attr: str,
                         ) -> str | None:
        """Kind if loading ``obj.attr`` provably raises, for
        defined instances/classes (property/descriptor/
        ``__getattr__``/``__getattribute__``/metaclass hooks)
        and plain consts (twin probe)."""
        if isinstance(obj, _ConstInstance):
            state, result = self._instance_attr(obj, attr)
            return result if state == "raise" else None
        if isinstance(obj, _ConstClass):
            state, result = self._class_attr(obj, attr)
            return result if state == "raise" else None
        if isinstance(obj, _ConstSuper):
            state, result = self._super_attr(obj, attr)
            return result if state == "raise" else None
        if isinstance(obj, _ConstTypeAlias):
            if attr == "__value__":
                return self._lazy_expr_raise(obj.value_node)
            if attr in ("__name__", "__type_params__",
                        "__module__", "__qualname__"):
                return None
            return "AttributeError"
        if isinstance(obj, _ConstTypeParam):
            if attr == "__bound__":
                return self._lazy_expr_raise(obj.bound_node)
            if attr == "__default__":
                return self._lazy_expr_raise(obj.default_node)
            if attr == "__constraints__":
                return self._lazy_expr_raise(
                    obj.constraints_node)
            if attr in ("__name__", "__covariant__",
                        "__contravariant__", "__infer_variance__",
                        "__module__"):
                return None
            return "AttributeError"
        if isinstance(obj, _ConstBoundDescriptor):
            if attr in ("__func__", "__self__", "__name__",
                        "__qualname__"):
                return None
            return "AttributeError"
        if isinstance(obj, (_ConstMemberDescriptor,
                            _ConstGetSetDescriptor)):
            if attr in ("__get__", "__set__", "__delete__",
                        "__name__", "__objclass__"):
                return None
            return "AttributeError"
        if isinstance(obj, _ConstIter):
            if obj.real_type is not None and not hasattr(
                    obj.real_type, attr):
                return "AttributeError"
            return None
        if isinstance(obj, (_ConstUnknown,
                            _ConstContext, _ConstGen)):
            return None
        try:
            getattr(self._copy_const(obj), attr)
        except Exception as exc:
            return type(exc).__name__
        return None

    def _dir_raise_value(self, obj: Any) -> str | None:
        """Kind if ``dir(obj)`` provably raises: a defined
        ``__dir__`` (on the instance's class, or the
        metaclass for a class object) raising, or returning
        a non-iterable / non-str items."""
        target = None
        if isinstance(obj, _ConstInstance):
            target = obj
        elif isinstance(obj, _ConstClass) and isinstance(
                obj.metaclass, _ConstClass):
            target = _ConstInstance(
                obj.metaclass, {}, token=0,
                complete=obj.metaclass.complete)
        if target is not None:
            kind, known, result, state = self._protocol_call(
                target, "__dir__")
            if kind is not None:
                return kind
            if state in ("method", "namespace"):
                if known:
                    if isinstance(result, (list, tuple)) and \
                            all(isinstance(item, str)
                                for item in result):
                        return None
                    if isinstance(result, (str, bytes)):
                        return None
                    return "TypeError"
                return None
            if state == "unknown":
                return None
        if isinstance(obj, (_ConstInstance, _ConstClass,
                            _ConstUnknown)):
            return None
        try:
            dir(self._copy_const(obj))
        except Exception as exc:
            return type(exc).__name__
        return None

    def _mapping_proxy_value(
            self, obj: Any) -> _ConstMappingProxy | None:
        """``vars(obj)`` / ``obj.__dict__`` as a mappingproxy
        const when ``obj`` is a defined or builtin class:
        the namespace snapshot (class vars + methods for a
        defined class; real namespace keys for a builtin,
        unproven values as unknown markers). An instance's
        ``vars()`` is its real mutable ``__dict__``, never a
        proxy, so instances return None here."""
        if isinstance(obj, _ConstClass):
            mapping: dict[Any, Any] = {}
            for source in (obj.namespace, obj.method_info):
                for key, item in source.items():
                    mapping[key] = item if \
                        self._const_storable(item) else \
                        _ConstUnknown()
            mapping.setdefault("__qualname__", obj.name)
            mapping.setdefault("__doc__", None)
            return _ConstMappingProxy(mapping)
        if isinstance(obj, type):
            mapping = {}
            for key, item in vars(obj).items():
                mapping[key] = item if \
                    self._const_storable(item) else \
                    _ConstUnknown()
            return _ConstMappingProxy(mapping)
        return None

    def _vars_raise_value(self, obj: Any) -> str | None:
        """Kind if ``vars(obj)`` provably raises: a defined
        ``__dict__`` property/descriptor raising, or no
        ``__dict__`` at all (slots-only / plain const)."""
        if isinstance(obj, _ConstInstance):
            where, found = self._method_lookup(
                obj.cls, "__dict__")
            if where == "namespace" and isinstance(
                    found, _ConstProperty):
                if found.fget is None:
                    return "AttributeError"
                if isinstance(found.fget, _ConstFunction):
                    return self._function_call_raise(
                        found.fget, 0, set(), bound_args=1)
                return None
            if where == "namespace" and isinstance(
                    found, _ConstInstance):
                kind, _known, _result, _state = \
                    self._protocol_call(found, "__get__", 2)
                if kind is not None:
                    return kind
                return None
            if "__dict__" in obj.attrs:
                return None
            slots = obj.cls.slots
            if slots is not None and "__dict__" not in slots \
                    and obj.complete:
                return "TypeError"
            return None
        if isinstance(obj, (_ConstClass, _ConstUnknown,
                            _ConstFunction)):
            return None
        try:
            vars(self._copy_const(obj))
        except Exception as exc:
            return type(exc).__name__
        return None

    def _exception_group_raise(
            self, group_type: type, node: ast.Call,
            env: dict[str, Any]) -> str | None:
        """``ExceptionGroup(msg, exceptions)`` constructor
        folds: arity/keywords, non-str message, non-sequence
        / empty / non-exception elements."""
        if node.keywords or len(node.args) != 2:
            return "TypeError"
        known_msg, msg = self._const_value(node.args[0], env)
        if known_msg and not isinstance(msg, str):
            return "TypeError"
        known_seq, seq = self._const_value(node.args[1], env)
        if not known_seq:
            items = self._iter_items(node.args[1], env)
            if items is None:
                return None
            seq = items
        if not isinstance(seq, (list, tuple, str, bytes,
                                bytearray, range)):
            return "TypeError"
        if not seq:
            return "ValueError"
        for item in seq:
            if isinstance(item, _ConstExc):
                if group_type is ExceptionGroup and \
                        item.name in {
                            "SystemExit", "KeyboardInterrupt",
                            "GeneratorExit", "BaseException"}:
                    return "ValueError"
                continue
            if isinstance(item, BaseException):
                if group_type is ExceptionGroup and not \
                        isinstance(item, Exception):
                    return "ValueError"
                continue
            if isinstance(item, _ConstInstance):
                real = self._real_class(item.cls)
                if real is not None and issubclass(
                        real, BaseException):
                    if group_type is ExceptionGroup and not \
                            issubclass(real, Exception):
                        return "ValueError"
                    continue
                if item.complete:
                    return "ValueError"
                continue
            if isinstance(item, _ConstUnknown):
                continue
            return "ValueError"
        return None

    def _unfolded_builtin_raise(
            self, name: str, node: ast.Call,
            env: dict[str, Any]) -> str | None:
        """Deterministic raise for unshadowed builtins outside
        the safe-fold set, probed on copied const args:
        ``memoryview(1)``, ``object(1)``, ``super(1)``,
        ``vars(1)``, ``compile`` syntax/mode errors, and
        ``setattr``/``delattr`` on a const object with no
        ``__dict__``. Unknown args stay unproven, except arity
        and keyword names the builtin always rejects."""
        if name == "dir":
            if len(node.args) > 1 or node.keywords:
                return "TypeError"
            if node.args:
                known, value = self._const_value(
                    node.args[0], env)
                if known:
                    return self._dir_raise_value(value)
            return None
        if name == "aiter":
            if len(node.args) != 1 or node.keywords:
                return "TypeError"
            known, value = self._const_value(node.args[0], env)
            if not known:
                return None
            if isinstance(value, _ConstInstance):
                kind, known_ret, result, state = \
                    self._protocol_call(value, "__aiter__")
                if kind is not None:
                    return kind
                if state == "method":
                    _w, method = self._method_lookup(
                        value.cls, "__aiter__")
                    if isinstance(method, _ConstFunction) \
                            and method.is_async:
                        # aiter() gets a coroutine back, which
                        # is not an async iterator.
                        return "TypeError"
                if state in ("method", "namespace"):
                    if known_ret:
                        if isinstance(result, _ConstInstance):
                            _nk, _k, _r, nstate = \
                                self._protocol_call(
                                    result, "__anext__")
                            if nstate == "missing":
                                return "TypeError"
                            return None
                        return "TypeError"
                    return None
                if state == "unknown":
                    return None
                return "TypeError" if value.complete else None
            if isinstance(value, _ConstClass):
                meta = value.metaclass
                if isinstance(meta, _ConstClass):
                    where, _found = self._method_lookup(
                        meta, "__aiter__")
                    if where in ("method", "namespace",
                                 "unknown"):
                        return None
                return "TypeError"
            try:
                aiter(self._copy_const(value))
            except Exception as exc:
                return type(exc).__name__
            return None
        if name == "anext":
            if len(node.args) not in (1, 2) or node.keywords:
                return "TypeError"
            known, value = self._const_value(node.args[0], env)
            if not known:
                return None
            if isinstance(value, _ConstInstance):
                # An async __anext__ body raise happens on
                # await, not at anext(); a plain-def __anext__
                # is called synchronously, so its raise (and
                # a non-callable slot) propagates here.
                kind, _k, _r, state = self._protocol_call(
                    value, "__anext__")
                if state == "missing":
                    return "TypeError"
                if state == "method":
                    _w, method = self._method_lookup(
                        value.cls, "__anext__")
                    if isinstance(method, _ConstFunction) \
                            and method.is_async:
                        return None
                    return kind
                if state == "namespace":
                    where, found = self._method_lookup(
                        value.cls, "__anext__")
                    if not self._is_callable_const(found):
                        return "TypeError"
                    if isinstance(found, _ConstFunction) \
                            and found.is_async:
                        return None
                    return kind
                return None
            try:
                anext(self._copy_const(value))
            except Exception as exc:
                return type(exc).__name__
            return None
        if name == "__build_class__":
            if len(node.args) < 2:
                return "TypeError"
            known_func, func_value = self._const_value(
                node.args[0], env)
            if known_func:
                if isinstance(func_value, _ConstFunction):
                    kind = self._function_call_raise(
                        func_value, 0, set())
                    if kind is not None:
                        return kind
                elif isinstance(func_value, _ConstInstance):
                    kind, _result, _unknown = \
                        self._instance_call(
                            func_value, [], {},
                            arg_count=0, kwarg_names=set())
                    if kind is not None:
                        return kind
                elif not self._is_callable_const(func_value):
                    return "TypeError"
            known_name, class_name = self._const_value(
                node.args[1], env)
            if known_name and not isinstance(class_name, str):
                return "TypeError"
            for base_node in node.args[2:]:
                known_base, base = self._const_value(
                    base_node, env)
                if known_base and not isinstance(
                        base, (type, _ConstClass,
                               _ConstGenericAlias)):
                    # A non-class base is called as a
                    # metaclass candidate and rejects.
                    return "TypeError"
            for keyword in node.keywords:
                if keyword.arg is None:
                    continue
                known_kw, kw_value = self._const_value(
                    keyword.value, env)
                if keyword.arg == "metaclass":
                    if known_kw and not isinstance(
                            kw_value, (type, _ConstClass)):
                        return "TypeError"
                else:
                    # Class keywords go to the base's
                    # __init_subclass__; object rejects them.
                    bases = []
                    for base_node in node.args[2:]:
                        known_base, base = self._const_value(
                            base_node, env)
                        bases.append(base if known_base
                                     else None)
                    if all(base is None or base is object
                           for base in bases):
                        if all(base is not None
                               for base in bases):
                            return "TypeError"
                    for base in bases:
                        if isinstance(base, _ConstClass):
                            where, hook = self._method_lookup(
                                base, "__init_subclass__")
                            if where == "method":
                                kind = \
                                    self._function_call_raise(
                                        hook, 0,
                                        {keyword.arg},
                                        bound_args=1)
                                if kind is not None:
                                    return kind
            return None
        if name == "object":
            if node.args or node.keywords:
                return "TypeError"
            return None
        if name == "memoryview":
            if len(node.args) != 1 or node.keywords:
                return "TypeError"
            known, value = self._const_value(node.args[0], env)
            if not known:
                return None
            try:
                memoryview(self._copy_const(value))
            except Exception as exc:
                return type(exc).__name__
            return None
        if name == "super":
            if node.keywords or len(node.args) > 2:
                return "TypeError"
            if not node.args:
                # Zero-arg super needs the __class__ cell a
                # method body (or a handler closing over one)
                # provides; a plain function / class body /
                # lambda / nested function has none.
                return None if self.super_ok else "RuntimeError"
            known, value = self._const_value(node.args[0], env)
            if known and isinstance(value, _ConstClass):
                real = self._real_class(value)
                if real is None:
                    return None
                value = real
            if known and not isinstance(value, type):
                return "TypeError"
            if len(node.args) == 2 and known:
                known_obj, obj = self._const_value(
                    node.args[1], env)
                if known_obj:
                    try:
                        super(value, self._copy_const(obj))
                    except Exception as exc:
                        return type(exc).__name__
            return None
        if name == "vars":
            if node.keywords or len(node.args) != 1:
                return "TypeError"
            known, value = self._const_value(node.args[0], env)
            if not known:
                return None
            return self._vars_raise_value(value)
        if name == "compile":
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if not known_args:
                # Keyword names compile always rejects.
                if any(keyword.arg is not None and keyword.arg
                       not in {"source", "filename", "mode",
                               "flags", "dont_inherit", "optimize",
                               "_feature_version"}
                       for keyword in node.keywords):
                    return "TypeError"
                return None
            for arg in args:
                if isinstance(arg, (str, bytes)) \
                        and len(arg) > 10000:
                    return None  # oversize: unproven, never hang
            try:
                compile(*[self._copy_const(arg) for arg in args],
                        **{key: self._copy_const(value)
                           for key, value in kwargs.items()})
            except Exception as exc:
                return type(exc).__name__
            return None
        # setattr / delattr
        expected = 3 if name == "setattr" else 2
        if len(node.args) != expected or node.keywords:
            return "TypeError"
        known_obj, obj = self._const_value(node.args[0], env)
        known_attr, attr = self._const_value(node.args[1], env)
        if known_attr and not isinstance(attr, str):
            return "TypeError"
        if self._alias_expr(env, node.args[0]) and known_attr:
            return "AttributeError"  # dict has no attributes
        if not (known_obj and known_attr):
            return None
        known_val, value = (self._const_value(
            node.args[2], env) if name == "setattr"
            else (False, None))
        if isinstance(obj, _ConstInstance):
            return self._instance_store_raise(
                obj, attr, name == "delattr",
                known_val, value)
        if isinstance(obj, _ConstClass):
            return self._class_store_raise(
                obj, attr, name == "delattr",
                known_val, value)
        if isinstance(obj, _ConstFunction):
            return self._function_store_raise(
                obj, attr, name == "delattr",
                known_val, value)
        if isinstance(obj, _ConstExc):
            return self._exc_store_raise(
                obj, attr, name == "delattr",
                known_val, value)
        return self._generic_store_raise(
            obj, attr, name == "delattr", known_val, value)

    def _type_call_marker(self, node: ast.Call,
                          env: dict[str, Any],
                          ) -> _ConstClass | None:
        """``type(name, bases, namespace)`` as a class const."""
        if len(node.args) != 3 or node.keywords:
            return None
        known_name, class_name = self._const_value(
            node.args[0], env)
        known_bases, bases = self._const_value(node.args[1], env)
        known_ns, namespace = self._const_value(
            node.args[2], env)
        if not (known_name and isinstance(class_name, str)
                and known_bases and isinstance(bases, tuple)
                and all(isinstance(base, (type, _ConstClass))
                        for base in bases)
                and known_ns and isinstance(namespace, dict)):
            return None
        method_info = {
            key: item for key, item in namespace.items()
            if isinstance(item, _ConstFunction)}
        methods = frozenset(method_info)
        slots = None
        raw_slots = namespace.get("__slots__")
        if isinstance(raw_slots, str):
            slots = (raw_slots,)
        elif isinstance(raw_slots, (tuple, list)) and all(
                isinstance(item, str) for item in raw_slots):
            slots = tuple(raw_slots)
        return _ConstClass(
            class_name, bases, None, dict(namespace), methods,
            token=id(node), method_info=method_info,
            complete=all(
                not isinstance(item, _ConstUnknown)
                for item in namespace.values()),
            slots=slots,
            init_complete="__init__" not in method_info)

    def _resolve_bound_obj(self, marker: _ConstBound,
                           env: dict[str, Any],
                           ) -> tuple[bool, Any]:
        """Receiver value for a bound callable at call time:
        the source name's current const when it still proves
        one (tracked mutations update it), else the snapshot
        captured at binding. An unproven marker (possible
        mutation since binding) proves nothing."""
        if not marker.proven:
            return False, None
        if marker.source is not None:
            known, value = self._get_const(env, marker.source)
            if known:
                return True, value
            if marker.source in env:
                # Rebound to an unproven value: the bound
                # receiver is the original object, whose
                # snapshot may be stale only through mutations
                # the clear-mutable rule already unproved.
                return True, marker.obj
        return True, marker.obj

    def _gen_method_raise(self, gen: _ConstGen, attr: str,
                          node: ast.Call,
                          env: dict[str, Any]) -> str | None:
        """Generator protocol raises: next/send on an exhausted
        or closed generator, send(non-None) just-started,
        throw propagating its exception, arity/type rejects."""
        if attr == "__next__":
            if node.args or node.keywords:
                return "TypeError"
            if gen.closed or gen.items == ():
                return "StopIteration"
            return None
        if attr == "close":
            if node.args or node.keywords:
                return "TypeError"
            return None
        if attr == "send":
            if len(node.args) != 1 or node.keywords:
                return "TypeError"
            known, value = self._const_value(node.args[0], env)
            if gen.closed or gen.items == ():
                return "StopIteration"
            if known and value is not None and not gen.started:
                return "TypeError"
            return None
        if attr == "throw":
            if not 1 <= len(node.args) <= 3 or node.keywords:
                return "TypeError"
            known, value = self._const_value(node.args[0], env)
            if known:
                if isinstance(value, type) and issubclass(
                        value, BaseException):
                    return value.__name__
                if isinstance(value, _ConstExc):
                    return value.name
                if isinstance(value, _ConstClass):
                    real = self._real_class(value)
                    if real is not None and issubclass(
                            real, BaseException):
                        return real.__name__
                    return None
                return "TypeError"
            return "raise"
        return None

    def _bound_call_raise(self, marker: _ConstBound,
                          node: ast.Call,
                          env: dict[str, Any]) -> str | None:
        """A bound method/builtin call probes like the direct
        call: ``f = [].append; f(1, 2)``, ``f = len; f(1)``,
        ``m = int.from_bytes; m(b'a', 'bogus')``, a bound
        defined method, and a resizing bytearray method while
        a memoryview exports it (BufferError)."""
        if marker.builtin is not None:
            fake = ast.Call(
                func=ast.Name(id=marker.builtin, ctx=ast.Load()),
                args=node.args, keywords=node.keywords)
            replay_env = dict(env)
            replay_env.pop(marker.builtin, None)
            replay_env.pop(
                self._const_key(marker.builtin), None)
            return self._deterministic_call_raise(fake, replay_env)
        known_obj, obj = self._resolve_bound_obj(marker, env)
        if not known_obj:
            return None
        if isinstance(obj, _ConstMemberDescriptor) and \
                marker.attr in ("__get__", "__set__",
                                "__delete__"):
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            count, kwarg_names = self._call_arg_shape(
                node, env)
            return self._member_descriptor_raise(
                obj, marker.attr,
                args if known_args else None,
                kwargs if known_args else None,
                count, kwarg_names)
        if isinstance(obj, _ConstGetSetDescriptor) and \
                marker.attr in ("__get__", "__set__",
                                "__delete__"):
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            count, kwarg_names = self._call_arg_shape(
                node, env)
            return self._getset_descriptor_raise(
                obj, marker.attr,
                args if known_args else None,
                kwargs if known_args else None,
                count, kwarg_names)
        if isinstance(obj, _ConstIter) and \
                marker.attr == "__setstate__":
            return self._iterator_setstate_raise(
                obj, node, env)
        if obj is object and marker.attr == "__new__":
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if not node.args:
                return "TypeError"
            if known_args and args:
                target = args[0]
                if isinstance(target, _ConstClass):
                    stack = [target]
                    seen_ids = set()
                    while stack:
                        current = stack.pop()
                        if id(current) in seen_ids:
                            continue
                        seen_ids.add(id(current))
                        for base in current.bases:
                            if isinstance(base, _ConstClass):
                                stack.append(base)
                            elif isinstance(base, type) and \
                                    base is not object:
                                return "TypeError"
                    if len(args) > 1 or kwargs:
                        where, _init = self._method_lookup(
                            target, "__init__")
                        if where in ("missing", "builtin"):
                            return "TypeError"
                    return None
                if isinstance(target, type):
                    return None if target is object \
                        else "TypeError"
                return "TypeError"
            return None
        if isinstance(obj, _ConstCode) and \
                marker.attr == "replace":
            return self._code_replace_raise(obj, node, env)
        if obj is type and marker.attr == "__call__" \
                and node.args:
            known_cls, cls_value = self._const_value(
                node.args[0], env)
            if known_cls and isinstance(cls_value, _ConstClass):
                fake = ast.Call(
                    func=ast.Name(id="__cls__", ctx=ast.Load()),
                    args=node.args[1:],
                    keywords=node.keywords)
                return self._class_call_raise(
                    cls_value, fake, env)
        if isinstance(obj, _ConstGen):
            return self._gen_method_raise(
                obj, marker.attr, node, env)
        count, kwarg_names = self._call_arg_shape(node, env)
        if isinstance(obj, _ConstInstance):
            where, method = self._method_lookup(
                obj.cls, marker.attr)
            if where == "method":
                if count is None:
                    return method.raise_kind
                kind = self._function_call_raise(
                    method, count, kwarg_names, bound_args=1)
                if kind is not None:
                    return kind
                known_args, call_args, call_kwargs = \
                    self._const_call_args_probe(node, env)
                if known_args:
                    kind, _known, _value = \
                        self._function_body_probe(
                            method, [obj, *call_args],
                            call_kwargs)
                    return kind
                return None
            if where == "missing":
                return "AttributeError"
            if where == "namespace":
                accessed = self._descriptor_access(method, obj) \
                    if isinstance(method, (_ConstFunction,
                                           _ConstDescriptor)) \
                    else method
                if isinstance(accessed, _ConstFunction) and \
                        accessed.kind == "plain":
                    accessed = _ConstBoundDescriptor(
                        accessed, obj, token=accessed.token)
                return self._call_value_raise(
                    accessed, node, env)
            # builtin base method: twin probe below
        if isinstance(obj, _ConstClass):
            where, method = self._method_lookup(obj, marker.attr)
            if where == "method":
                bound = 1 if method.kind == "classmethod" else 0
                if count is None:
                    return method.raise_kind
                kind = self._function_call_raise(
                    method, count, kwarg_names,
                    bound_args=bound)
                if kind is not None:
                    return kind
                known_args, call_args, call_kwargs = \
                    self._const_call_args_probe(node, env)
                if known_args:
                    kind, _known, _value = \
                        self._function_body_probe(
                            method,
                            ([obj] if bound else [])
                            + list(call_args), call_kwargs)
                    return kind
                return None
            if where == "missing":
                return "AttributeError"
            if where == "namespace":
                accessed = self._descriptor_access(method, obj) \
                    if isinstance(method, (_ConstFunction,
                                           _ConstDescriptor)) \
                    else method
                return self._call_value_raise(
                    accessed, node, env)
        if isinstance(obj, _ConstFunction):
            if marker.attr == "__call__":
                if count is None:
                    return obj.raise_kind
                return self._function_call_raise(
                    obj, count, kwarg_names)
            if marker.attr == "__get__":
                if kwarg_names or count is None or \
                        not 1 <= count <= 2:
                    return "TypeError"
                return None
            return None
        if isinstance(obj, (_ConstDescriptor,
                            _ConstBoundDescriptor,
                            _ConstBound)) and \
                marker.attr == "__get__":
            if kwarg_names or count is None or \
                    not 1 <= count <= 2:
                return "TypeError"
            if isinstance(obj, _ConstBound) and \
                    obj.builtin is None:
                known_args, args, _kwargs = \
                    self._const_call_args(node, env)
                if known_args and args and args[0] is None \
                        and len(args) == 1:
                    return "TypeError"
                if known_args and args and \
                        args[0] is not None and not isinstance(
                            args[0], _ConstUnknown):
                    try:
                        descriptor = getattr(
                            self._copy_const(obj.obj), obj.attr)
                        descriptor.__get__(
                            self._copy_const(args[0]))
                    except Exception as exc:
                        return type(exc).__name__
            return None
        if isinstance(obj, type) and obj in (
                list, tuple, set, frozenset, dict) and \
                marker.attr in ("__contains__", "count",
                                "index", "__eq__", "__ne__",
                                "__lt__", "__le__", "__gt__",
                                "__ge__"):
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if known_args:
                return self._unbound_container_raise(
                    obj, marker.attr, args, kwargs)
            if kwarg_names or count is not None and \
                    count != 2:
                return "TypeError"
            return None
        if isinstance(obj, _ConstProperty) and \
                marker.attr == "__get__":
            if kwarg_names or count is None or \
                    not 1 <= count <= 2:
                return "TypeError"
            known_args, args, _kwargs = \
                self._const_call_args(node, env)
            if known_args and args and args[0] is not None:
                if obj.fget is None:
                    return "AttributeError"
                if isinstance(obj.fget, _ConstFunction):
                    return self._function_call_raise(
                        obj.fget, 0, set(), bound_args=1)
            return None
        if isinstance(obj, bytearray) and marker.attr in (
                "append", "extend", "insert", "pop", "clear",
                "remove") and self._bytearray_exported(
                    env, marker.source, obj):
            return "BufferError"
        if obj is dict and marker.attr == "fromkeys" \
                and node.args:
            consumed_raise = self._consumed_iter_raise(
                node.args[0], env, None, "fromkeys")
            if consumed_raise is not None:
                return consumed_raise
        if marker.attr in {"format", "format_map"} and \
                isinstance(obj, str):
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if known_args:
                kind = self._format_field_raise(
                    obj, args, kwargs,
                    args[0] if marker.attr == "format_map"
                    and args else None)
                if kind is not None:
                    return kind
        if marker.attr == "translate":
            kind = self._translate_raise(obj, node, env)
            if kind is not None:
                return kind
        if marker.attr in {"count", "index"}:
            count_obj = obj
            if isinstance(obj, _ConstInstance) and \
                    isinstance(obj.base_value,
                               (list, tuple, range)):
                where, _found = self._method_lookup(
                    obj.cls, marker.attr)
                if where in ("method", "namespace", "unknown"):
                    count_obj = None
                else:
                    count_obj = obj.base_value
            if count_obj is not None:
                count_raise = self._count_index_raise(
                    count_obj, marker.attr, node, env)
                if count_raise is not None:
                    return count_raise
        if marker.attr == "sort" and isinstance(obj, list):
            key_raise = self._key_call_raise(
                node, env, list(obj))
            if key_raise is not None:
                return key_raise
        if marker.attr == "join" and node.args and isinstance(
                obj, (str, bytes, bytearray)):
            consumed_raise = self._consumed_iter_raise(
                node.args[0], env, None, "join")
            if consumed_raise is not None:
                return consumed_raise
            element_raise = self._join_element_raise(
                obj, node, env)
            if element_raise is not None:
                return element_raise
            known_join, join_value = self._const_value(
                node.args[0], env)
            if known_join and self._defined_iter_unknown(
                    join_value):
                return None  # twin join may never terminate
        known_args, args, kwargs = \
            self._const_call_args_probe(node, env)
        if not known_args:
            return None
        kind = self._container_method_collision_raise(
            obj, marker.attr, args, kwargs)
        if kind is not None:
            return kind
        try:
            method = getattr(self._copy_const(obj), marker.attr)
            method(*[self._copy_const(arg) for arg in args],
                   **{key: self._copy_const(item)
                      for key, item in kwargs.items()})
        except Exception as exc:
            return type(exc).__name__
        return None

    def _bytearray_exported(self, env: dict[str, Any],
                            source: str | None,
                            obj: Any = None) -> bool:
        """A live (unreleased) memoryview exports this
        bytearray: resizing it raises BufferError."""
        for key, value in env.items():
            if not key.startswith(self._CONST_PREFIX):
                continue
            if isinstance(value, _ConstMemoryView) and \
                    not value.released and (
                        (source is not None and
                         value.source == source) or
                        (obj is not None and value.obj is obj)):
                return True
            if isinstance(value, _ConstBound) and \
                    isinstance(value.obj, _ConstMemoryView) and \
                    not value.obj.released and (
                        (source is not None and
                         value.obj.source == source) or
                        (obj is not None and
                         value.obj.obj is obj)):
                return True
        return False

    def _class_call_raise(self, marker: _ConstClass,
                          node: ast.Call,
                          env: dict[str, Any]) -> str | None:
        """Instantiation raise: metaclass ``__call__`` /
        ``__new__`` / ``__init__`` hook facts, else twin
        probe for builtin-base classes."""
        known_args, args, kwargs = \
            self._const_call_args_probe(node, env)
        count, kwarg_names = self._call_arg_shape(node, env)
        kind, _result, _unknown = self._class_instantiation(
            marker, args if known_args else None,
            kwargs if known_args else None,
            arg_count=count, kwarg_names=kwarg_names,
            token=id(node))
        return kind

    def _code_replace_raise(self, code: _ConstCode,
                            node: ast.Call,
                            env: dict[str, Any]) -> str | None:
        """``fn.__code__.replace(**kw)`` validation, probed on
        a dummy code object with the same parameter shape."""
        if node.args:
            return "TypeError"
        known_args, _args, kwargs = \
            self._const_call_args_probe(node, env)
        if not known_args:
            valid = {
                "co_argcount", "co_posonlyargcount",
                "co_kwonlyargcount", "co_nlocals", "co_stacksize",
                "co_flags", "co_code", "co_consts", "co_names",
                "co_varnames", "co_filename", "co_name",
                "co_qualname", "co_firstlineno", "co_linetable",
                "co_exceptiontable", "co_freevars", "co_cellvars"}
            if any(keyword.arg is not None
                   and keyword.arg not in valid
                   for keyword in node.keywords):
                return "TypeError"
            return None
        params = [name for name in code.param_names
                  if name.isidentifier()]
        if len(params) != len(set(params)):
            params = []
        source = "def _dummy(%s):\n    return None\n" % (
            ", ".join(params))
        namespace: dict[str, Any] = {}
        try:
            exec(compile(source, "<code-probe>", "exec"),
                 namespace)
            dummy_code = namespace["_dummy"].__code__
        except Exception:
            def _fallback(*_a: Any, **_k: Any) -> None:
                return None
            dummy_code = _fallback.__code__
        try:
            dummy_code.replace(**{
                key: self._copy_const(item)
                for key, item in kwargs.items()})
        except Exception as exc:
            return type(exc).__name__
        return None

    @staticmethod
    def _never_instantiable(value: type) -> bool:
        """Type objects with no usable constructor: iterator
        and dict-view types, descriptor/method wrapper types,
        frame/traceback, and types.UnionType. Calling one
        raises TypeError for every argument shape, so the
        proof needs no const arguments. Enumerate/zip/map/
        filter, FunctionType, CodeType, MethodType,
        GenericAlias, mappingproxy, super, classmethod,
        staticmethod and property do construct and are
        probed with their real arguments instead."""
        if value.__module__ == "types" and \
                value.__name__ == "UnionType":
            return True
        if value.__module__ != "builtins":
            return False
        name = value.__name__
        return name in {
            "builtin_function_or_method", "wrapper_descriptor",
            "method_descriptor", "getset_descriptor",
            "member_descriptor", "method-wrapper", "frame",
            "traceback", "dict_keys", "dict_items",
            "dict_values", "callable_iterator",
        } or name.endswith("iterator")

    def _call_value_raise(self, value: Any, node: ast.Call,
                          env: dict[str, Any],
                          prepend: Any = None,
                          has_prepend: bool = False,
                          ) -> str | None:
        """Raise kind for calling const ``value`` with the
        call node's arguments (optionally prepending a bound
        receiver), across every callable marker kind."""
        count, kwarg_names = self._call_arg_shape(node, env)
        if isinstance(value, _ConstFunction):
            if value.kind in ("classmethod", "property") \
                    and not has_prepend:
                return "TypeError"  # descriptor not callable
            if count is None:
                return value.raise_kind
            kind = self._function_call_raise(
                value, count, kwarg_names,
                bound_args=1 if has_prepend else 0)
            if kind is not None:
                return kind
            known_args, call_args, call_kwargs = \
                self._const_call_args_probe(node, env)
            if known_args:
                return self._defined_body_raise(
                    value,
                    ([prepend] if has_prepend else [])
                    + list(call_args), call_kwargs)
            return None
        if isinstance(value, _ConstDescriptor):
            if value.kind == "classmethod":
                return "TypeError"  # not callable
            return self._call_value_raise(
                value.wrapped, node, env, prepend, has_prepend)
        if isinstance(value, _ConstBoundDescriptor):
            return self._call_value_raise(
                value.wrapped, node, env,
                value.receiver, True)
        if isinstance(value, (_ConstProperty, _ConstSuper,
                              _ConstTypeAlias, _ConstTypeParam,
                              _ConstCode, _ConstUnion,
                              _ConstMemberDescriptor,
                              _ConstGetSetDescriptor)):
            return "TypeError"
        if isinstance(value, _ConstGenericAlias):
            # list[int](...) instantiates list itself.
            return self._call_value_raise(
                value.origin, node, env, prepend, has_prepend)
        if isinstance(value, _ConstClass):
            if has_prepend:
                # Bound class called with receiver first:
                # arity includes it.
                known_args, args, kwargs = \
                    self._const_call_args_probe(node, env)
                kind, _r, _u = self._class_instantiation(
                    value,
                    [prepend, *args] if known_args else None,
                    kwargs if known_args else None,
                    arg_count=(count + 1
                               if count is not None else None),
                    kwarg_names=kwarg_names, token=id(node))
                return kind
            return self._class_call_raise(value, node, env)
        if isinstance(value, _ConstInstance):
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            call_args = ([prepend, *args] if has_prepend
                         else args)
            kind, _r, _u = self._instance_call(
                value, call_args if known_args else None,
                kwargs if known_args else None,
                arg_count=(count + (1 if has_prepend else 0)
                           if count is not None else None),
                kwarg_names=kwarg_names)
            return kind
        if isinstance(value, _ConstBound):
            if value.builtin is not None:
                known_args, args, kwargs = \
                    self._const_call_args_probe(node, env)
                if not known_args:
                    return None
                call_args = ([prepend, *args] if has_prepend
                             else args)
                try:
                    self._safe_builtin_call(
                        value.builtin, call_args, kwargs)
                except ValueError as exc:
                    if "const fold refused" in str(exc):
                        return None
                    return "ValueError"
                except Exception as exc:
                    return type(exc).__name__
                return None
            return self._bound_call_raise(value, node, env)
        if isinstance(value, type):
            if value.__module__ == "builtins" and \
                    value.__name__ in {"property", "classmethod",
                                       "staticmethod"}:
                return self._descriptor_ctor_raise(
                    value.__name__, node, env,
                    prepend=1 if has_prepend else 0)
            if self._never_instantiable(value):
                # type(fn)(), type(iter([]))(), type(len)():
                # these type objects have no constructor at
                # all, whatever the arguments.
                return "TypeError"
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if not known_args:
                return None
            call_args = [prepend, *args] if has_prepend else args
            if value.__name__ in self._SAFE_BUILTINS and \
                    value.__module__ == "builtins":
                proto = self._safe_protocol_raise(
                    value.__name__, call_args)
                if proto is not None:
                    return proto
                try:
                    self._safe_builtin_call(
                        value.__name__, call_args, kwargs)
                except ValueError as exc:
                    if "const fold refused" in str(exc):
                        return None
                    return "ValueError"
                except Exception as exc:
                    return type(exc).__name__
                return None
            try:
                value(*[self._copy_const(arg)
                        for arg in call_args],
                      **{key: self._copy_const(item)
                         for key, item in kwargs.items()})
            except Exception as exc:
                return type(exc).__name__
            return None
        if not self._is_callable_const(value):
            return "TypeError"
        known_args, args, kwargs = \
            self._const_call_args_probe(node, env)
        if not known_args:
            return None
        call_args = [prepend, *args] if has_prepend else args
        try:
            self._copy_const(value)(
                *[self._copy_const(arg) for arg in call_args],
                **{key: self._copy_const(item)
                   for key, item in kwargs.items()})
        except Exception as exc:
            return type(exc).__name__
        return None

    def _descriptor_ctor_raise(self, name: str,
                               node: ast.Call,
                               env: dict[str, Any],
                               prepend: int = 0) -> str | None:
        """``property`` / ``classmethod`` / ``staticmethod``
        construction shape: property takes at most four
        positionals (fget/fset/fdel/doc) or those names as
        keywords, never both; classmethod/staticmethod take
        exactly one positional and no keywords. Shape only:
        argument values (doc type included) are unchecked."""
        count, kwarg_names = self._call_arg_shape(node, env)
        if name == "property":
            if kwarg_names - {"fget", "fset", "fdel", "doc"}:
                return "TypeError"
            if count is not None:
                total = count + prepend
                if total > 4:
                    return "TypeError"
                names = ("fget", "fset", "fdel", "doc")
                if kwarg_names & set(names[:total]):
                    return "TypeError"
            return None
        if kwarg_names:
            return "TypeError"
        if count is not None and count + prepend != 1:
            return "TypeError"
        return None

    def _deterministic_call_raise(self, node: ast.Call,
                                  env: dict[str, Any],
                                  ) -> str | None:
        func = node.func
        # Duplicate / non-mapping / non-string-key **kwargs
        # raises TypeError at call time whatever the callee.
        seen_kwargs: set[str] = set()
        for keyword in node.keywords:
            if keyword.arg is not None:
                if keyword.arg in seen_kwargs:
                    return "TypeError"
                seen_kwargs.add(keyword.arg)
                continue
            known_kw, kw_value = self._const_value(
                keyword.value, env)
            if not known_kw:
                continue
            if not isinstance(kw_value, dict) or not all(
                    isinstance(key, str) for key in kw_value):
                return "TypeError"
            if set(kw_value) & seen_kwargs:
                return "TypeError"
            seen_kwargs.update(kw_value)
        # Calling a const non-callable: (1)(), None(), "a"(),
        # an iterator/context marker. A const type bound to a
        # name (x = int; x("x")) probes like the builtin.
        known_func, func_value = self._const_value(func, env)
        if isinstance(func, ast.Name) and func.id not in env \
                and func.id in {"memoryview", "object", "super",
                                "vars", "compile", "setattr",
                                "delattr", "dir", "aiter", "anext",
                                "__build_class__"}:
            return self._unfolded_builtin_raise(func.id, node, env)
        if known_func and isinstance(func_value, _ConstBound) \
                and not (isinstance(func, ast.Name)
                         and func.id == func_value.builtin
                         and func.id not in env):
            return self._bound_call_raise(func_value, node, env)
        if known_func and isinstance(func_value, _ConstClass):
            return self._class_call_raise(func_value, node, env)
        if known_func and isinstance(func_value, _ConstFunction):
            if func_value.kind in ("classmethod", "property"):
                return "TypeError"  # descriptor not callable
            count, kwarg_names = self._call_arg_shape(node, env)
            if count is None:
                return func_value.raise_kind
            kind = self._function_call_raise(
                func_value, count, kwarg_names)
            if kind is not None:
                return kind
            known_args, call_args, call_kwargs = \
                self._const_call_args_probe(node, env)
            if known_args:
                kind, _known, _value = \
                    self._function_body_probe(
                        func_value, call_args, call_kwargs)
                return kind
            return None
        if known_func and isinstance(func_value, _ConstInstance):
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            count, kwarg_names = self._call_arg_shape(node, env)
            kind, _result, _unknown = self._instance_call(
                func_value, args if known_args else None,
                kwargs if known_args else None,
                arg_count=count, kwarg_names=kwarg_names)
            return kind
        if known_func and isinstance(func_value, _ConstProperty):
            return "TypeError"
        if known_func and isinstance(
                func_value, (_ConstDescriptor,
                             _ConstBoundDescriptor, _ConstSuper,
                             _ConstTypeAlias, _ConstTypeParam,
                             _ConstCode)):
            return self._call_value_raise(func_value, node, env)
        if known_func and isinstance(func_value, _ConstUnknown):
            if isinstance(func_value.value_type, type) and \
                    func_value.value_type is not type:
                return "TypeError"
            return None
        if known_func and not (
                isinstance(func_value, _ConstBound)
                and func_value.builtin is not None):
            if isinstance(func_value, (_ConstIter, _ConstContext,
                                       _ConstGen,
                                       _ConstMemoryView)):
                return "TypeError"
            if func_value in (ExceptionGroup,
                              BaseExceptionGroup):
                return self._exception_group_raise(
                    func_value, node, env)
            if isinstance(func_value, type) and func_value.__name__ \
                    in self._SAFE_BUILTINS:
                if func_value.__name__ in {
                        "list", "tuple", "set", "frozenset", "dict",
                        "sorted", "sum", "min", "max", "all",
                        "any", "bytes", "bytearray"} and node.args:
                    consumed_raise = self._consumed_iter_raise(
                        node.args[0], env,
                        func_value.__name__ if func_value.__name__
                        in {"all", "any"} else None,
                        func_value.__name__)
                    if consumed_raise is not None:
                        return consumed_raise
                    first_raise = self._lazy_first_raise(
                        node.args[0], env)
                    if first_raise is not None:
                        return first_raise
                    key_raise = self._sorted_key_raise(
                        func_value.__name__, node, env)
                    if key_raise is not None:
                        return key_raise
                known_args, args, kwargs = \
                    self._const_call_args_probe(node, env)
                if not known_args:
                    return None
                proto_kind = self._safe_protocol_raise(
                    func_value.__name__, args)
                if proto_kind is not None:
                    return proto_kind
                if func_value.__name__ in {
                        "bool", "hash", "len", "repr", "ascii",
                        "str", "format"} and args and isinstance(
                            args[0], (_ConstInstance,
                                      _ConstClass)):
                    return None  # protocol proof owns it
                try:
                    self._safe_builtin_call(
                        func_value.__name__, args, kwargs)
                except ValueError as exc:
                    if "const fold refused" in str(exc):
                        return None
                    return "ValueError"
                except Exception as exc:
                    return type(exc).__name__
                return None
            if isinstance(func_value, type):
                # A folded type object (type(fn), type(it),
                # type(len), a bound builtin type name):
                # probe its real constructor.
                return self._call_value_raise(
                    func_value, node, env)
            if isinstance(func_value, (_ConstGenericAlias,
                                       _ConstUnion)):
                return self._call_value_raise(
                    func_value, node, env)
            return None if self._is_callable_const(
                func_value) else "TypeError"
        if isinstance(func, ast.Name) and func.id not in env:
            name = func.id
            # next() over a provable iterator.
            if name == "next":
                if node.keywords or not 1 <= len(node.args) <= 2:
                    return "TypeError"
                known_next_arg, next_arg = self._const_value(
                    node.args[0], env)
                if known_next_arg and \
                        self._is_iterator_value(
                            next_arg) is False:
                    # next([1]) / next([1], 2) / next(C())
                    # for a merely iterable C: TypeError,
                    # the default does not save it.
                    return "TypeError"
                items = self._iter_items(node.args[0], env)
                if items is not None:
                    if items or len(node.args) == 2:
                        return None
                    return "StopIteration"
                first_raise = self._lazy_first_raise(
                    node.args[0], env)
                if first_raise is not None:
                    return first_raise
                known_arg, arg = self._const_value(
                    node.args[0], env)
                if known_arg and isinstance(
                        arg, _ConstInstance):
                    # next() pulls __next__ directly (no
                    # __iter__ call): a raising defined
                    # __next__ propagates, StopIteration is
                    # exhaustion (default or raise proof).
                    kind, _k, _r, state = self._protocol_call(
                        arg, "__next__")
                    if kind is not None:
                        if kind == "StopIteration" and \
                                len(node.args) == 2:
                            return None
                        return kind
                    if state == "missing" and arg.complete:
                        return "TypeError"
                    return None
                if known_arg and not isinstance(
                        arg, (list, tuple, set, frozenset, dict,
                              str, bytes, bytearray, range,
                              _ConstIter, _ConstGen,
                              _ConstSentinelIter)):
                    return "TypeError"  # next(non-iterator)
                return None
            # Lazy builtin construction raises: iter(1),
            # reversed({1}), enumerate([], "x"), zip(1).
            # map/filter do not validate the function until
            # iteration, so only a non-iterable argument that
            # creation itself rejects counts there (none: map
            # and filter accept any iterable check lazily?
            # CPython validates iterables at creation).
            if name in self._LAZY_BUILTINS:
                if node.keywords:
                    return "TypeError"
                if name == "iter":
                    if len(node.args) == 1:
                        known_arg, arg = self._const_value(
                            node.args[0], env)
                        if known_arg:
                            return self._iter_creation_raise(
                                arg)
                        return None
                    if len(node.args) == 2:
                        known_fn, fn_value = self._const_value(
                            node.args[0], env)
                        if known_fn and not self._is_callable_const(fn_value):
                            return "TypeError"
                        if isinstance(node.args[0], ast.Constant):
                            return "TypeError"
                        return None
                    return "TypeError"
                if name == "reversed":
                    if len(node.args) != 1:
                        return "TypeError"
                    if isinstance(node.args[0], ast.GeneratorExp) \
                            or (isinstance(node.args[0], ast.Call)
                                and isinstance(
                                    node.args[0].func, ast.Name)
                                and node.args[0].func.id not in env
                                and node.args[0].func.id in (
                                    self._LAZY_BUILTINS
                                    - {"reversed"})):
                        return "TypeError"  # no __len__/__reversed__
                    known_arg, arg = self._const_value(
                        node.args[0], env)
                    if known_arg:
                        if isinstance(arg, _ConstInstance):
                            kind, _kr, _r, state = \
                                self._protocol_call(
                                    arg, "__reversed__")
                            if kind is not None:
                                return kind
                            if state in ("method",
                                         "namespace",
                                         "builtin",
                                         "unknown"):
                                # Creation returns the
                                # protocol result unchecked;
                                # a bad return raises only
                                # when consumed.
                                return None
                            lwhere, _lf = self._method_lookup(
                                arg.cls, "__len__")
                            gwhere, _gf = self._method_lookup(
                                arg.cls, "__getitem__")
                            if lwhere in ("method",
                                          "namespace",
                                          "builtin") and \
                                    gwhere in ("method",
                                               "namespace",
                                               "builtin"):
                                _status, seq_kind, _length = \
                                    self._reversed_sequence(arg)
                                return seq_kind
                            if arg.base_value is not None:
                                try:
                                    reversed(self._copy_const(
                                        arg.base_value))
                                except Exception as exc:
                                    return type(exc).__name__
                                return None
                            return "TypeError" \
                                if arg.complete else None
                        if isinstance(arg, _ConstClass):
                            kind, _kn, _r, state = \
                                self._class_protocol_call(
                                    arg, "__reversed__")
                            if kind is not None:
                                return kind
                            if state in ("method", "namespace",
                                         "builtin", "unknown"):
                                return None
                            _status, seq_kind, _length = \
                                self._reversed_sequence(arg)
                            return seq_kind
                        try:
                            reversed(self._copy_const(arg))
                        except Exception as exc:
                            return type(exc).__name__
                    return None
                if name == "enumerate":
                    if not 1 <= len(node.args) <= 2:
                        return "TypeError"
                    known_arg, arg = self._const_value(
                        node.args[0], env)
                    if known_arg:
                        kind = self._iter_creation_raise(arg)
                        if kind is not None:
                            return kind
                    if len(node.args) == 2:
                        known_start, start = self._const_value(
                            node.args[1], env)
                        if known_start and not isinstance(
                                start, int):
                            return "TypeError"
                    return None
                if name == "zip":
                    for arg_node in node.args:
                        known_arg, arg = self._const_value(
                            arg_node, env)
                        if known_arg:
                            kind = self._iter_creation_raise(
                                arg)
                            if kind is not None:
                                return kind
                    return None
                # map / filter: creation validates iterables.
                if len(node.args) < 2:
                    return "TypeError"
                if name == "filter" and len(node.args) != 2:
                    return "TypeError"
                for arg_node in node.args[1:]:
                    known_arg, arg = self._const_value(
                        arg_node, env)
                    if known_arg:
                        kind = self._iter_creation_raise(arg)
                        if kind is not None:
                            return kind
                return None
            if name in {"isinstance", "issubclass"}:
                if len(node.args) != 2 or node.keywords:
                    return "TypeError"
                known_types, types = self._type_ref(
                    node.args[1], env)
                if not known_types:
                    return None
                if name == "issubclass":
                    known_cls, cls = self._type_ref(
                        node.args[0], env)
                    if known_cls and not isinstance(
                            cls, (type, _ConstClass)):
                        return "TypeError"
                    kind, _known, _result = \
                        self._type_check_result(
                            types, cls, known_cls, True)
                    return kind
                known_obj, obj = self._const_value(
                    node.args[0], env)
                kind, _known, _result = self._type_check_result(
                    types, obj, known_obj, False)
                return kind
            if name == "id":
                if len(node.args) != 1 or node.keywords:
                    return "TypeError"
                return None
            if name in {"property", "classmethod",
                        "staticmethod"}:
                return self._descriptor_ctor_raise(
                    name, node, env)
            if name == "print":
                return self._print_raise(node, env)
            if name == "callable":
                if len(node.args) != 1 or node.keywords:
                    return "TypeError"
                return None
            if name in {"getattr", "hasattr"}:
                if node.keywords or len(node.args) not in (2, 3) \
                        or (name == "hasattr"
                            and len(node.args) != 2):
                    return "TypeError"
                known_attr, attr = self._const_value(
                    node.args[1], env)
                if known_attr and not isinstance(attr, str):
                    return "TypeError"
                known_obj, obj = self._const_value(
                    node.args[0], env)
                if known_obj and known_attr:
                    # A default / hasattr suppresses only
                    # AttributeError; a defined protocol
                    # raising anything else propagates.
                    kind = self._attr_load_raise(obj, attr)
                    if kind is not None and (
                            len(node.args) == 2
                            and name == "getattr"
                            or kind != "AttributeError"):
                        return kind
                return None
            if name == "type":
                if node.keywords or len(node.args) not in (1, 3):
                    return "TypeError"
                if len(node.args) == 3:
                    known_name, class_name = self._const_value(
                        node.args[0], env)
                    if known_name and not isinstance(
                            class_name, str):
                        return "TypeError"
                    known_bases, bases = self._type_ref(
                        node.args[1], env)
                    if known_bases and not (
                            isinstance(bases, tuple)
                            and self._is_type_arg(bases)):
                        return "TypeError"
                    known_ns, namespace = self._const_value(
                        node.args[2], env)
                    if known_ns and not isinstance(namespace, dict):
                        return "TypeError"
                    marker = self._type_call_marker(node, env)
                    if marker is not None:
                        # Layout/duplicate/slots creation raises
                        # probe on the twin construction itself.
                        bases = []
                        for base in marker.bases:
                            if isinstance(base, _ConstClass):
                                real_base = self._real_class(base)
                                if real_base is None:
                                    return None
                                bases.append(real_base)
                            else:
                                bases.append(base)
                        try:
                            import types as _types
                            _types.new_class(
                                marker.name, tuple(bases), {},
                                lambda ns: ns.update({
                                    key: self._copy_const(item)
                                    for key, item in
                                    marker.namespace.items()}))
                        except Exception as exc:
                            return type(exc).__name__
                return None
            if name in {"memoryview", "object", "super", "vars",
                        "compile", "setattr", "delattr", "dir",
                        "aiter", "anext", "__build_class__"}:
                return self._unfolded_builtin_raise(name, node, env)
        # Unshadowed safe builtin on const args: int("x"),
        # len(1), chr(-1), range(1, 2, 0), min([])...
        if isinstance(func, ast.Name) \
                and func.id in self._SAFE_BUILTINS \
                and func.id not in env:
            if func.id in {"list", "tuple", "set", "frozenset",
                           "dict", "sorted", "sum", "min", "max",
                           "all", "any", "bytes", "bytearray"} \
                    and node.args:
                consumed_raise = self._consumed_iter_raise(
                    node.args[0], env,
                    func.id if func.id in {"all", "any"} else None,
                    func.id)
                if consumed_raise is not None:
                    return consumed_raise
                first_raise = self._lazy_first_raise(
                    node.args[0], env)
                if first_raise is not None:
                    return first_raise
                key_raise = self._sorted_key_raise(
                    func.id, node, env)
                if key_raise is not None:
                    return key_raise
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if not known_args:
                return None
            proto_kind = self._safe_protocol_raise(func.id, args)
            if proto_kind is not None:
                return proto_kind
            if func.id in {"bool", "hash", "len", "repr",
                           "ascii", "str", "format"} and args \
                    and isinstance(args[0], (_ConstInstance,
                                            _ConstClass)):
                return None  # protocol proof owns it
            if any(isinstance(arg, (_ConstIter, _ConstContext))
                   for arg in args) and func.id in {
                       "hash", "repr", "ascii", "format", "str"}:
                return None
            try:
                self._safe_builtin_call(func.id, args, kwargs)
            except ValueError as exc:
                if "const fold refused" in str(exc):
                    return None
                return "ValueError"
            except Exception as exc:
                return type(exc).__name__
            return None
        # Method call on a const object: b"\xff".decode(),
        # "".join(1), {}.pop("k"), [].index(1), it.__next__().
        if isinstance(func, ast.Attribute):
            known, value = self._const_value(func.value, env)
            if not known:
                return None
            if isinstance(value, bytearray) and func.attr in (
                    "append", "extend", "insert", "pop",
                    "clear", "remove") and \
                    self._bytearray_exported(
                        env,
                        func.value.id if isinstance(
                            func.value, ast.Name) else None,
                        value):
                return "BufferError"
            if isinstance(value, _ConstInstance):
                where, method = self._method_lookup(
                    value.cls, func.attr)
                if where == "method":
                    count, kwarg_names = \
                        self._call_arg_shape(node, env)
                    if count is None:
                        return method.raise_kind
                    return self._function_call_raise(
                        method, count, kwarg_names,
                        bound_args=1)
                if where == "missing":
                    return "AttributeError"
                if where == "namespace":
                    accessed = self._descriptor_access(
                        method, value) if isinstance(
                            method, (_ConstFunction,
                                     _ConstDescriptor)) \
                        else method
                    if isinstance(accessed, _ConstFunction) \
                            and accessed.kind == "plain":
                        accessed = _ConstBoundDescriptor(
                            accessed, value,
                            token=accessed.token)
                    return self._call_value_raise(
                        accessed, node, env)
            if isinstance(value, _ConstClass):
                where, method = self._method_lookup(
                    value, func.attr)
                if where == "method":
                    count, kwarg_names = \
                        self._call_arg_shape(node, env)
                    bound = 1 if method.kind == \
                        "classmethod" else 0
                    if count is None:
                        return method.raise_kind
                    return self._function_call_raise(
                        method, count, kwarg_names,
                        bound_args=bound)
                if where == "missing":
                    state, accessed = self._class_attr(
                        value, func.attr)
                    if state == "raise":
                        return accessed
                    if state == "value":
                        return self._call_value_raise(
                            accessed, node, env)
                    if state == "exists":
                        # A structural type method
                        # (C.__subclasses__(), C.mro()):
                        # probe it on the twin class.
                        twin = self._real_class(value)
                        known_args, args, kwargs = \
                            self._const_call_args_probe(
                                node, env)
                        if twin is None or not known_args:
                            return None
                        try:
                            getattr(twin, func.attr)(
                                *[self._copy_const(arg)
                                  for arg in args],
                                **{key: self._copy_const(item)
                                   for key, item
                                   in kwargs.items()})
                        except Exception as exc:
                            return type(exc).__name__
                        return None
                    return None
                if where == "namespace":
                    accessed = self._descriptor_access(
                        method, value) if isinstance(
                            method, (_ConstFunction,
                                     _ConstDescriptor)) \
                        else method
                    return self._call_value_raise(
                        accessed, node, env)
            if value is type and func.attr == "__call__" \
                    and node.args:
                known_cls, cls_value = self._const_value(
                    node.args[0], env)
                if known_cls and isinstance(
                        cls_value, _ConstClass):
                    fake = ast.Call(
                        func=ast.Name(id="__cls__",
                                      ctx=ast.Load()),
                        args=node.args[1:],
                        keywords=node.keywords)
                    return self._class_call_raise(
                        cls_value, fake, env)
            if isinstance(value, _ConstCode) and \
                    func.attr == "replace":
                return self._code_replace_raise(
                    value, node, env)
            if isinstance(value, _ConstMemberDescriptor) \
                    and node.func.attr in (
                        "__get__", "__set__", "__delete__"):
                known_args, args, kwargs = \
                    self._const_call_args_probe(node, env)
                count, kwarg_names = self._call_arg_shape(
                    node, env)
                return self._member_descriptor_raise(
                    value, node.func.attr,
                    args if known_args else None,
                    kwargs if known_args else None,
                    count, kwarg_names)
            if isinstance(value, _ConstGetSetDescriptor) \
                    and node.func.attr in (
                        "__get__", "__set__", "__delete__"):
                known_args, args, kwargs = \
                    self._const_call_args_probe(node, env)
                count, kwarg_names = self._call_arg_shape(
                    node, env)
                return self._getset_descriptor_raise(
                    value, node.func.attr,
                    args if known_args else None,
                    kwargs if known_args else None,
                    count, kwarg_names)
            if isinstance(value, (_ConstSuper, _ConstTypeAlias,
                                  _ConstTypeParam,
                                  _ConstDescriptor,
                                  _ConstBoundDescriptor)):
                kind = self._attr_load_raise(value, func.attr)
                if kind is not None:
                    return kind
                state = None
                if isinstance(value, _ConstSuper):
                    state, accessed = self._super_attr(
                        value, func.attr)
                elif isinstance(value, _ConstDescriptor) and \
                        func.attr == "__func__":
                    accessed = value.wrapped
                elif isinstance(value, _ConstBoundDescriptor) \
                        and func.attr == "__func__":
                    accessed = value.wrapped
                else:
                    accessed = None
                if accessed is not None:
                    return self._call_value_raise(
                        accessed, node, env)
                return None
            if isinstance(value, _ConstIter) \
                    and func.attr == "__next__" \
                    and not node.args and not node.keywords:
                return None if value.items is None \
                    or value.items else "StopIteration"
            if isinstance(value, _ConstIter) \
                    and func.attr == "__setstate__":
                return self._iterator_setstate_raise(
                    value, node, env)
            if func.attr in {"format", "format_map"} and \
                    isinstance(value, str):
                known_args, args, kwargs = \
                    self._const_call_args_probe(node, env)
                if known_args:
                    kind = self._format_field_raise(
                        value, args, kwargs,
                        args[0] if func.attr == "format_map"
                        and args else None)
                    if kind is not None:
                        return kind
            if func.attr == "translate":
                kind = self._translate_raise(value, node, env)
                if kind is not None:
                    return kind
            if func.attr in {"count", "index"}:
                count_obj = value
                if isinstance(value, _ConstInstance) and \
                        isinstance(value.base_value,
                                   (list, tuple, range)):
                    where, _found = self._method_lookup(
                        value.cls, func.attr)
                    if where in ("method", "namespace",
                                 "unknown"):
                        count_obj = None
                    else:
                        count_obj = value.base_value
                if count_obj is not None:
                    count_raise = self._count_index_raise(
                        count_obj, func.attr, node, env)
                    if count_raise is not None:
                        return count_raise
            if func.attr == "sort" and isinstance(
                    value, list):
                key_raise = self._key_call_raise(
                    node, env, list(value))
                if key_raise is not None:
                    return key_raise
            if func.attr == "join" and node.args and isinstance(
                    value, (str, bytes, bytearray)):
                consumed_raise = self._consumed_iter_raise(
                    node.args[0], env, None, "join")
                if consumed_raise is not None:
                    return consumed_raise
                element_raise = self._join_element_raise(
                    value, node, env)
                if element_raise is not None:
                    return element_raise
                known_join, join_value = self._const_value(
                    node.args[0], env)
                if known_join and self._defined_iter_unknown(
                        join_value):
                    return None
            if func.attr == "fromkeys" and value is dict \
                    and node.args:
                consumed_raise = self._consumed_iter_raise(
                    node.args[0], env, None, "fromkeys")
                if consumed_raise is not None:
                    return consumed_raise
            known_args, args, kwargs = \
                self._const_call_args_probe(node, env)
            if not known_args:
                # Missing method raises before args evaluate;
                # the attribute walk already proved that. With
                # unknown args the call itself is unproven.
                return None
            if isinstance(value, type) and value in (
                    list, tuple, set, frozenset, dict) and \
                    func.attr in ("__contains__", "count",
                                  "index", "__eq__", "__ne__",
                                  "__lt__", "__le__", "__gt__",
                                  "__ge__"):
                return self._unbound_container_raise(
                    value, func.attr, args, kwargs)
            kind = self._container_method_collision_raise(
                value, func.attr, args, kwargs)
            if kind is not None:
                return kind
            try:
                method = getattr(self._copy_const(value), func.attr)
                method(*[self._copy_const(arg) for arg in args],
                       **{key: self._copy_const(item)
                          for key, item in kwargs.items()})
            except Exception as exc:
                return type(exc).__name__
            return None
        return None


    def _unpack_raise(self, target: ast.AST,
                      value: Any) -> str | None:
        """Exception name if unpacking const ``value`` into
        ``target`` provably raises, else None. Never
        simulates consumption on a twin: a defined
        ``__getitem__`` dummy returns None forever, so
        sequence-protocol unpack would not terminate.
        Provable items come from ``_container_items``;
        an unproven defined iterable is ``generic``
        (may raise / arity unproven), never clean."""
        if not isinstance(target, (ast.Tuple, ast.List)):
            return None
        items = self._container_items(value)
        if items is None:
            if isinstance(value, _ConstInstance):
                kind = self._iter_raise_value(value)
                if kind is not None:
                    return kind
                if value.complete and \
                        value.base_value is None and \
                        not self._defined_iter_unknown(value):
                    return "TypeError"
                return "generic"
            if isinstance(value, _ConstUnknown):
                return "generic"
            if isinstance(value, range):
                # Huge range: arity alone decides.
                starred = any(isinstance(elt, ast.Starred)
                              for elt in target.elts)
                if starred:
                    return None if len(value) >= \
                        len(target.elts) - 1 else "ValueError"
                return None if len(value) == \
                    len(target.elts) else "ValueError"
            return "TypeError"
        starred = [i for i, elt in enumerate(target.elts)
                   if isinstance(elt, ast.Starred)]
        if not starred:
            if len(items) != len(target.elts):
                return "ValueError"
            pairs = list(zip(target.elts, items))
        else:
            index = starred[0]
            head, tail = target.elts[:index], target.elts[index + 1:]
            if len(items) < len(head) + len(tail):
                return "ValueError"
            pairs = list(zip(head, items))
            pairs += list(zip(tail, items[len(items) - len(tail):]))
            pairs.append((target.elts[index].value,
                          items[len(head):len(items) - len(tail)]))
        for sub_target, item in pairs:
            kind = self._unpack_raise(sub_target, item)
            if kind is not None:
                return kind
        return None

    def _expr_may_raise(self, node: ast.AST,
                        env: dict[str, bool]) -> bool:
        """Conservative: could evaluating ``node`` raise?

        Constants, bound/builtin names, literal containers of
        safe elements, const-folded arithmetic/comparison,
        short-circuit operands that are themselves safe, a
        lambda with safe defaults and a generator expression
        with a safe outermost iterable prove no raise; calls,
        subscripts, attributes, unknown names and anything else
        may.
        """
        known, _value = self._const_value(node, env)
        if known:
            return False
        if isinstance(node, ast.Name):
            return node.id not in env and node.id not in \
                self._BUILTIN_NAMES and node.id not in \
                self._EXCEPTION_SUBCLASSES and node.id not in \
                self._BASE_ONLY_EXCEPTIONS and node.id not in \
                self.escape_names and node.id not in \
                self.termination_names and node.id not in \
                self.builtin_modules and node.id not in \
                self.sys_modules and node.id not in self.os_modules \
                and node.id not in self.suppress_names \
                and node.id not in self.nullcontext_names \
                and node.id not in self.contextlib_modules
        if isinstance(node, (ast.Tuple, ast.List)):
            return any(self._expr_may_raise(elt, env)
                       for elt in node.elts)
        if isinstance(node, ast.Set):
            return any(self._expr_may_raise(elt, env)
                       or not self._const_value(elt, env)[0]
                       for elt in node.elts)
        if isinstance(node, ast.Dict):
            return any(
                key is None or self._expr_may_raise(key, env)
                or self._expr_may_raise(value, env)
                or not self._const_value(key, env)[0]
                for key, value in zip(node.keys, node.values))
        if isinstance(node, ast.UnaryOp) \
                and isinstance(node.op, ast.Not):
            return self._expr_may_raise(node.operand, env)
        if isinstance(node, ast.BoolOp):
            return any(self._expr_may_raise(value, env)
                       for value in node.values)
        if isinstance(node, ast.IfExp):
            return self._expr_may_raise(node.test, env) or \
                self._expr_may_raise(node.body, env) or \
                self._expr_may_raise(node.orelse, env)
        if isinstance(node, ast.NamedExpr):
            return self._expr_may_raise(node.value, env)
        if isinstance(node, ast.Lambda):
            return any(self._expr_may_raise(default, env)
                       for default in (*node.args.defaults,
                                       *(d for d in
                                         node.args.kw_defaults
                                         if d is not None)))
        if isinstance(node, ast.GeneratorExp) and node.generators:
            return self._expr_may_raise(
                node.generators[0].iter, env)
        if isinstance(node, ast.JoinedStr):
            return any(not isinstance(part, ast.Constant)
                       for part in node.values)
        return True

    def _may_raise(self, stmts: list[ast.stmt],
                   env: dict[str, bool] | None = None) -> bool:
        """Conservative: could executing ``stmts`` raise?

        Only trivially-safe statements prove no raise: pass,
        break/continue, a declaration, return of a safe
        expression, assert-true, and assignment of a safe
        expression to simple names (``x = 1``, ``x = 'a'``,
        ``a, b = 1, 2``) — a handler after only those is dead.
        Scanning stops at a statement that never falls through,
        so code after ``return`` cannot resurrect a handler.
        Anything else may raise. (The try walk itself uses the
        possible-raise collector gathered while walking the
        body, which also knows exception kinds; this predicate
        remains the coarse form.)
        """
        env = {} if env is None else env
        for stmt in stmts:
            if isinstance(stmt, (ast.Pass, ast.Break, ast.Continue,
                                 ast.Global, ast.Nonlocal)):
                if isinstance(stmt, (ast.Break, ast.Continue)):
                    return False
                continue
            if isinstance(stmt, ast.Return):
                return stmt.value is not None and \
                    self._expr_may_raise(stmt.value, env)
            if isinstance(stmt, ast.Assert):
                truth = self._const_truth(stmt.test, env)
                if truth is True:
                    continue
                return True
            if isinstance(stmt, ast.Expr):
                if self._expr_may_raise(stmt.value, env):
                    return True
                continue
            if isinstance(stmt, ast.Assign):
                if self._expr_may_raise(stmt.value, env):
                    return True
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        continue
                    if isinstance(target, (ast.Tuple, ast.List)) \
                            and isinstance(stmt.value,
                                           (ast.Tuple, ast.List)) \
                            and len(target.elts) == \
                            len(stmt.value.elts) and all(
                                isinstance(elt, ast.Name)
                                for elt in target.elts):
                        continue
                    return True
                continue
            if isinstance(stmt, ast.AnnAssign):
                if stmt.value is not None and \
                        self._expr_may_raise(stmt.value, env):
                    return True
                if not isinstance(stmt.target, ast.Name):
                    return True  # complex target store may raise
                if self.scope == "class" and \
                        self._expr_may_raise(stmt.annotation, env):
                    return True
                continue
            if isinstance(stmt, ast.If):
                truth = self._const_truth(stmt.test, env)
                if self._expr_may_raise(stmt.test, env):
                    return True
                if truth is True:
                    if self._may_raise(stmt.body, env):
                        return True
                elif truth is False:
                    if self._may_raise(stmt.orelse, env):
                        return True
                elif self._may_raise(stmt.body, env) or \
                        self._may_raise(stmt.orelse, env):
                    return True
                continue
            return True
        return False


    def _match_len_raise(self, value: Any) -> str | None:
        """Kind if match sequence/mapping length evaluation
        on a defined instance provably raises: a list/tuple/
        Sequence or dict/Mapping subclass subject's
        ``__len__`` is called by MATCH_SEQUENCE /
        MATCH_MAPPING even though element/key access bypasses
        ``__getitem__``/``__contains__`` overrides."""
        if not isinstance(value, _ConstInstance):
            return None
        kind, known, result, state = self._protocol_call(
            value, "__len__")
        if kind is not None:
            return kind
        if state in ("method", "namespace"):
            if known:
                return self._len_result_raise(result)[0]
        return None

    def _match_subject_kind(self, value: Any) -> str | None:
        """'sequence' / 'mapping' if a const subject is
        eligible for that pattern kind, else None: plain
        list/tuple/dict, a defined subclass of them, or a
        defined Sequence/Mapping subclass (str/bytes/
        bytearray/set subjects never match sequence)."""
        if isinstance(value, (list, tuple)):
            return "sequence"
        if isinstance(value, dict):
            return "mapping"
        if isinstance(value, _ConstInstance) and \
                isinstance(value.cls, _ConstClass):
            for item in self._mro_list(value.cls):
                if item is list or item is tuple:
                    return "sequence"
                if item is dict:
                    return "mapping"
                if isinstance(item, type) and \
                        item.__name__ in ("Sequence",
                                          "Mapping") and \
                        item.__module__ == \
                        "collections.abc":
                    return "sequence" if \
                        item.__name__ == "Sequence" \
                        else "mapping"
                if item in (str, bytes, bytearray, set,
                            frozenset):
                    return None
        return None

    def _match_subject_items(self, value: Any,
                             kind: str) -> Any:
        """Element/key items of an eligible match subject:
        the base container for a builtin subclass (access
        bypasses overrides), the plain container itself, or
        None when extraction goes through defined protocol."""
        if kind == "sequence":
            if isinstance(value, (list, tuple)):
                return list(value)
            if isinstance(value, _ConstInstance) and \
                    isinstance(value.base_value,
                               (list, tuple)):
                return list(value.base_value)
            return None
        if isinstance(value, dict):
            return value
        if isinstance(value, _ConstInstance) and \
                isinstance(value.base_value, dict):
            return value.base_value
        return None

    def _match_effective_len(self, value: Any,
                             items: Any) -> int | None:
        """Length MATCH_SEQUENCE/MATCH_MAPPING compares: a
        defined ``__len__`` known return wins over the base
        container size."""
        if isinstance(value, _ConstInstance):
            kind, known, result, state = \
                self._protocol_call(value, "__len__")
            if kind is not None:
                return None
            if state in ("method", "namespace"):
                return result if known and isinstance(
                    result, int) and 0 <= result <= sys.maxsize \
                    else None
        return len(items) if items is not None else None

    def _pattern_matches(self, pattern: ast.AST,
                         subject: tuple[bool, Any],
                         env: dict[str, Any] | None = None,
                         ) -> bool | None:
        """True/False if ``pattern`` provably (doesn't) match a
        constant subject, else None."""
        known, value = subject
        if isinstance(pattern, ast.MatchAs):
            if pattern.pattern is None:
                return True  # wildcard / capture always matches
            return self._pattern_matches(pattern.pattern, subject, env)
        if isinstance(pattern, ast.MatchStar):
            return True
        if isinstance(pattern, ast.MatchOr):
            results = [self._pattern_matches(sub, subject, env)
                       for sub in pattern.patterns]
            if any(result is True for result in results):
                return True
            if all(result is False for result in results):
                return False
            return None
        if not known:
            return None
        if isinstance(pattern, ast.MatchValue):
            known_pat, pat_value = self._const_value(
                pattern.value, env)
            if not known_pat:
                return None
            if self._compare_raise(
                    value, pat_value, ast.Eq()) is not None:
                return None  # equality raises: no match fact
            for side in (value, pat_value):
                if isinstance(side, _ConstInstance):
                    _kind, _known, _result, state = \
                        self._protocol_call(side, "__eq__", 1)
                    if state in ("method", "namespace",
                                 "unknown"):
                        return None  # defined __eq__ decides
            try:
                outcome = self._apply_compare(
                    ast.Eq(), self._copy_const(value),
                    self._copy_const(pat_value))
            except Exception:
                return None
            return bool(outcome) if outcome is not \
                NotImplemented else None
        if isinstance(pattern, ast.MatchSingleton):
            return pattern.value is value
        if isinstance(pattern, ast.MatchSequence):
            if self._match_subject_kind(value) != "sequence":
                return False
            if self._match_len_raise(value) is not None:
                return None  # length raises: no match fact
            items = self._match_subject_items(
                value, "sequence")
            length = self._match_effective_len(value, items)
            stars = [i for i, sub in enumerate(pattern.patterns)
                     if isinstance(sub, ast.MatchStar)]
            if not stars:
                if length is not None and \
                        len(pattern.patterns) != length:
                    return False
                if items is None or length != len(items):
                    return None
                results = [self._pattern_matches(
                    sub, (True, item), env) for sub, item in zip(
                        pattern.patterns, items)]
            else:
                star = stars[0]
                head = pattern.patterns[:star]
                tail = pattern.patterns[star + 1:]
                if length is not None and \
                        length < len(head) + len(tail):
                    return False
                if items is None or length != len(items):
                    return None
                results = [self._pattern_matches(
                    sub, (True, item), env) for sub, item in zip(
                        head, items)]
                results += [self._pattern_matches(
                    sub, (True, item), env) for sub, item in zip(
                        tail, items[len(items) - len(tail):])]
            if any(result is False for result in results):
                return False
            if all(result is True for result in results):
                return True
            return None
        if isinstance(pattern, ast.MatchMapping):
            if self._match_subject_kind(value) != "mapping":
                return False
            if self._match_len_raise(value) is not None:
                return None
            mapping = self._match_subject_items(
                value, "mapping")
            if mapping is None:
                return None
            results = []
            for key_node, sub in zip(pattern.keys, pattern.patterns):
                known_key, key = self._const_value(key_node, env)
                if not known_key:
                    return None
                if self._collision_eq_raise(
                        list(mapping), key) is not None:
                    return None
                if key not in mapping:
                    return False
                results.append(self._pattern_matches(
                    sub, (True, mapping[key]), env))
            if any(result is False for result in results):
                return False
            if all(result is True for result in results):
                return True
            return None
        if isinstance(pattern, ast.MatchClass):
            values = self._class_pattern_values(
                pattern, value, env)
            if values is None:
                # Known class + const subject: no match (or an
                # arity raise, owned by _walk_Match). Unknown
                # class: unproven.
                known_cls, cls = self._type_ref(pattern.cls, env)
                if known_cls and isinstance(cls, type):
                    return False
                return None
            subs = [*pattern.patterns, *pattern.kwd_patterns]
            results = [self._pattern_matches(
                sub, (True, item), env)
                for sub, item in zip(subs, values)]
            if any(result is False for result in results):
                return False
            if all(result is True for result in results):
                return True
            return None
        return None

    def _class_pattern_values(self, pattern: ast.MatchClass,
                              value: Any,
                              env: dict[str, Any] | None,
                              ) -> list[Any] | None:
        """Sub-pattern values if a class pattern matches a
        const subject, else None: isinstance gate (case str()
        on 1 is dead, case bool() on 1 is dead, case int() on
        True matches), __match_args__ positional extraction
        (single positional on a builtin matches the subject
        itself), keyword attribute extraction (missing
        attribute = no match)."""
        known_cls, cls = self._type_ref(pattern.cls, env)
        if not known_cls or not isinstance(cls, type):
            return None
        copied = self._copy_const(value)
        try:
            if not isinstance(copied, cls):
                return None
        except Exception:
            return None
        values: list[Any] = []
        if pattern.patterns:
            match_args = getattr(cls, "__match_args__", None)
            if match_args:
                if len(pattern.patterns) > len(match_args):
                    return None
                for attr in match_args[:len(pattern.patterns)]:
                    if not hasattr(copied, attr):
                        return None
                    values.append(getattr(copied, attr))
            elif len(pattern.patterns) == 1:
                values.append(value)
            else:
                return None
        for attr in pattern.kwd_attrs:
            if not hasattr(copied, attr):
                return None
            values.append(getattr(copied, attr))
        return values

    def _match_eq_raise(self, pattern: ast.AST,
                        subject: tuple[bool, Any],
                        env: dict[str, Any]) -> str | None:
        """Kind if matching ``pattern`` against a const
        subject provably raises through equality: a value /
        literal pattern compares ``subject == pattern`` with
        no identity shortcut (case K.V with a raising
        ``__eq__``, case 1 on a defined subject, a str
        subclass subject against a literal), nested and
        or-pattern alternatives in evaluation order, an
        earlier provable match or non-match short-circuiting
        later alternatives. Singleton patterns (None / True /
        False) compare by identity and never raise here."""
        if isinstance(pattern, ast.MatchAs):
            if pattern.pattern is None:
                return None
            return self._match_eq_raise(
                pattern.pattern, subject, env)
        if isinstance(pattern, ast.MatchOr):
            for sub in pattern.patterns:
                kind = self._match_eq_raise(sub, subject, env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, subject, env) is True:
                    return None  # later alternatives dead
                if self._pattern_matches(
                        sub, subject, env) is not False:
                    return None  # may match: later unproven
            return None
        if isinstance(pattern, ast.MatchValue):
            if not subject[0]:
                return None
            known_pat, pat_value = self._const_value(
                pattern.value, env)
            if not known_pat:
                return None
            kind = self._compare_raise(
                subject[1], pat_value, ast.Eq())
            if kind is not None:
                return kind
            known_result, result = self._compare_result(
                subject[1], pat_value, ast.Eq())
            if known_result:
                return self._truth_raise_value(result)
            return None
        if isinstance(pattern, ast.MatchSequence):
            if not subject[0] or \
                    self._match_subject_kind(
                        subject[1]) != "sequence":
                return None
            value = self._match_subject_items(
                subject[1], "sequence")
            if value is None:
                return None
            length = self._match_effective_len(
                subject[1], value)
            if length != len(value):
                return None
            stars = [i for i, sub in enumerate(pattern.patterns)
                     if isinstance(sub, ast.MatchStar)]
            if not stars:
                if len(pattern.patterns) != len(value):
                    return None
                pairs = list(zip(pattern.patterns, value))
            else:
                star = stars[0]
                head = pattern.patterns[:star]
                tail = pattern.patterns[star + 1:]
                if len(value) < len(head) + len(tail):
                    return None
                pairs = list(zip(head, value)) + list(zip(
                    tail, value[len(value) - len(tail):]))
            for sub, item in pairs:
                kind = self._match_eq_raise(
                    sub, (True, item), env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, (True, item), env) is not True:
                    return None  # later elements unproven
            return None
        if isinstance(pattern, ast.MatchMapping):
            if not subject[0] or \
                    self._match_subject_kind(
                        subject[1]) != "mapping":
                return None
            mapping = self._match_subject_items(
                subject[1], "mapping")
            if mapping is None:
                return None
            for key_node, sub in zip(pattern.keys,
                                     pattern.patterns):
                known_key, key = self._const_value(
                    key_node, env)
                if not known_key:
                    return None
                hash_kind = self._hash_raise(key)
                if hash_kind is not None:
                    return hash_kind
                collision = self._collision_eq_raise(
                    list(mapping), key)
                if collision is not None:
                    return collision
                if key not in mapping:
                    return None  # no match: later keys dead
                kind = self._match_eq_raise(
                    sub, (True, mapping[key]), env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, (True, mapping[key]),
                        env) is not True:
                    return None
            return None
        if isinstance(pattern, ast.MatchClass):
            if not subject[0]:
                return None
            values = self._class_pattern_values(
                pattern, subject[1], env)
            if values is None:
                return None  # isinstance gate / arity owned
            subs = [*pattern.patterns, *pattern.kwd_patterns]
            for sub, item in zip(subs, values):
                kind = self._match_eq_raise(
                    sub, (True, item), env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, (True, item), env) is not True:
                    return None
            return None
        return None

    def _match_len_pattern_raise(
            self, pattern: ast.AST,
            subject: tuple[bool, Any],
            env: dict[str, Any]) -> str | None:
        """Kind if evaluating ``pattern`` against a const
        subject provably raises through a sequence/mapping
        subject's ``__len__``, nested sub-patterns included
        in evaluation order."""
        if isinstance(pattern, ast.MatchAs):
            if pattern.pattern is None:
                return None
            return self._match_len_pattern_raise(
                pattern.pattern, subject, env)
        if isinstance(pattern, ast.MatchOr):
            for sub in pattern.patterns:
                kind = self._match_len_pattern_raise(
                    sub, subject, env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, subject, env) is True:
                    return None
                if self._pattern_matches(
                        sub, subject, env) is not False:
                    return None
            return None
        if not subject[0]:
            return None
        if isinstance(pattern, ast.MatchSequence):
            if self._match_subject_kind(
                    subject[1]) != "sequence":
                return None
            kind = self._match_len_raise(subject[1])
            if kind is not None:
                return kind
            items = self._match_subject_items(
                subject[1], "sequence")
            if items is None:
                return None
            if self._match_effective_len(
                    subject[1], items) != len(items):
                return None
            stars = [i for i, sub in enumerate(
                pattern.patterns)
                if isinstance(sub, ast.MatchStar)]
            if not stars:
                if len(pattern.patterns) != len(items):
                    return None
                pairs = list(zip(pattern.patterns, items))
            else:
                star = stars[0]
                head = pattern.patterns[:star]
                tail = pattern.patterns[star + 1:]
                if len(items) < len(head) + len(tail):
                    return None
                pairs = list(zip(head, items)) + list(zip(
                    tail, items[len(items) - len(tail):]))
            for sub, item in pairs:
                kind = self._match_len_pattern_raise(
                    sub, (True, item), env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, (True, item), env) is not True:
                    return None
            return None
        if isinstance(pattern, ast.MatchMapping):
            if self._match_subject_kind(
                    subject[1]) != "mapping":
                return None
            kind = self._match_len_raise(subject[1])
            if kind is not None:
                return kind
            mapping = self._match_subject_items(
                subject[1], "mapping")
            if mapping is None:
                return None
            for key_node, sub in zip(pattern.keys,
                                     pattern.patterns):
                known_key, key = self._const_value(
                    key_node, env)
                if not known_key or key not in mapping:
                    return None
                kind = self._match_len_pattern_raise(
                    sub, (True, mapping[key]), env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, (True, mapping[key]),
                        env) is not True:
                    return None
            return None
        if isinstance(pattern, ast.MatchClass):
            values = self._class_pattern_values(
                pattern, subject[1], env)
            if values is None:
                return None
            subs = [*pattern.patterns,
                    *pattern.kwd_patterns]
            for sub, item in zip(subs, values):
                kind = self._match_len_pattern_raise(
                    sub, (True, item), env)
                if kind is not None:
                    return kind
                if self._pattern_matches(
                        sub, (True, item), env) is not True:
                    return None
            return None
        return None

    def _match_pattern_raise(self, pattern: ast.AST,
                             subject: tuple[bool, Any],
                             env: dict[str, Any],
                             ) -> str | None:
        """'definite:<kind>' if evaluating this case pattern
        provably raises when reached (case x() with x = 1;
        case str(a, b) on a str subject; a value/literal
        equality protocol raise), 'possible' if it may raise
        and its body is dead either way (arity-invalid class
        pattern on an unknown subject), else None."""
        len_kind = self._match_len_pattern_raise(
            pattern, subject, env)
        if len_kind is not None:
            return f"definite:{len_kind}"
        eq_kind = self._match_eq_raise(pattern, subject, env)
        if eq_kind is not None:
            return f"definite:{eq_kind}"
        if isinstance(pattern, ast.MatchAs) \
                and pattern.pattern is not None:
            return self._match_pattern_raise(
                pattern.pattern, subject, env)
        if isinstance(pattern, ast.MatchOr):
            for sub in pattern.patterns:
                if self._pattern_matches(
                        sub, subject, env) is True:
                    return None
                result = self._match_pattern_raise(
                    sub, subject, env)
                if result is not None:
                    if self._pattern_matches(
                            sub, subject, env) is False:
                        continue
                    return result
            return None
        if not isinstance(pattern, ast.MatchClass):
            return None
        known_cls, cls = self._type_ref(pattern.cls, env)
        if known_cls and not isinstance(cls, type):
            return "definite:TypeError"
        if known_cls and isinstance(cls, type) \
                and pattern.patterns:
            match_args = getattr(cls, "__match_args__", None)
            limit = len(match_args) if match_args else 1
            if len(pattern.patterns) > limit:
                if subject[0]:
                    try:
                        if isinstance(
                                self._copy_const(subject[1]), cls):
                            return "definite:TypeError"
                    except Exception:
                        pass
                    return None  # isinstance gate fails first
                return "possible"
        return None

    @staticmethod
    def _merge_branches(env: dict[str, bool],
                        branches: list[dict[str, bool]]) -> None:
        """Join conditional paths into ``env``.

        A name keeps its alias only if it aliases on every path;
        a name bound (or deleted) on only some paths is not
        definitely bound after the join, so it leaves ``env`` —
        which also un-shadows a builtin it may have shadowed.
        A name bound on every falling path enters ``env`` (with
        its const if every path bound the same const).
        """
        poisoned = {
            name[len(_KwargsWalk._POISON_PREFIX):]
            for branch in branches for name in branch
            if name.startswith(_KwargsWalk._POISON_PREFIX)}
        unbound = {
            name[len(_KwargsWalk._UNBOUND_PREFIX):]
            for branch in branches for name in branch
            if name.startswith(_KwargsWalk._UNBOUND_PREFIX)}
        for name in list(env):
            if name.startswith(_KwargsWalk._POISON_PREFIX) \
                    or name.startswith(
                        _KwargsWalk._UNBOUND_PREFIX):
                continue
            if name.startswith(_KwargsWalk._CONST_PREFIX):
                if any(name not in branch for branch in branches) \
                        or not all(_KwargsWalk._const_equal(
                            env[name], branch[name])
                            for branch in branches):
                    del env[name]
                continue
            if any(name not in branch for branch in branches):
                del env[name]
                _KwargsWalk._clear_const(env, name)
            else:
                env[name] = all(branch[name] for branch in branches)
        # A name bound on every falling path is definitely bound
        # after the join; if every path bound it to the same
        # const, that const is proven too (both if/else arms
        # assigning x = False).
        if branches:
            common = set(branches[0])
            for branch in branches[1:]:
                common &= set(branch)
            for name in common:
                if name in env or name.startswith(
                        _KwargsWalk._CONST_PREFIX) or name.startswith(
                        _KwargsWalk._UNBOUND_PREFIX) or \
                        name.startswith(
                            _KwargsWalk._POISON_PREFIX):
                    continue
                env[name] = all(branch[name] for branch in branches)
                const_key = _KwargsWalk._const_key(name)
                if all(const_key in branch for branch in branches) \
                        and all(_KwargsWalk._const_equal(
                            branches[0][const_key], branch[const_key])
                            for branch in branches):
                    env[const_key] = branches[0][const_key]
        for name in poisoned:
            # Consumed on some falling path: still poisoned,
            # unless every path rebound it to a proven const.
            if _KwargsWalk._const_key(name) not in env:
                _KwargsWalk._poison(env, name)
        for name in unbound:
            # Provably unbound only if every falling path
            # deleted / never leaked it.
            marker = _KwargsWalk._UNBOUND_PREFIX + name
            if branches and name in env and all(
                    branch.get(marker) for branch in branches):
                env[marker] = True
            else:
                env.pop(marker, None)

    @staticmethod
    def _merged_copy(pre: dict[str, bool],
                     branch: dict[str, bool]) -> dict[str, bool]:
        """Env for a path reachable from either ``pre`` or ``branch``."""
        merged: dict[str, Any] = {
            name: pre[name] and branch[name]
            for name in pre if name in branch
            and not name.startswith(_KwargsWalk._CONST_PREFIX)}
        for name in pre:
            if name.startswith(_KwargsWalk._CONST_PREFIX) \
                    and name in branch and _KwargsWalk._const_equal(
                        pre[name], branch[name]):
                merged[name] = pre[name]
            if name.startswith(_KwargsWalk._POISON_PREFIX):
                merged[name] = True
        for name in branch:
            if name.startswith(_KwargsWalk._POISON_PREFIX):
                merged[name] = True
        return merged

    @staticmethod
    def _walrus_names(node: ast.AST) -> set[str]:
        """Walrus targets binding the containing scope under ``node``.

        Nested comprehensions are transparent (their walruses bind
        the same containing scope); nested functions, lambdas,
        classes and type aliases are not.
        """
        names: set[str] = set()
        stack = [node]
        while stack:
            child = stack.pop()
            if child is not node and isinstance(child, (
                    ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                    ast.ClassDef,
                    getattr(ast, "TypeAlias", ()))):  # type: ignore[arg-type]
                continue
            if isinstance(child, ast.NamedExpr):
                names.add(child.target.id)
            stack.extend(ast.iter_child_nodes(child))
        return names

    def _bind(self, env: dict[str, bool], target: ast.AST,
              alias: bool) -> None:
        for name in self._target_names(target):
            if self._get_const(env, name)[0]:
                self._rebound_names[name] = "value"
            env[name] = alias
            self._clear_const(env, name)
            env.pop(self._UNBOUND_PREFIX + name, None)
            self.seen_bound.add(name)

    @classmethod
    def _pure_name_target(cls, target: ast.AST) -> bool:
        """Target binds only names (starred/nested unpack
        included): the store itself mutates no const object,
        so a starred list binding ``a, *b = [1, 2, 3]`` keeps
        its const value for later ``b[1]`` / ``len(b)``."""
        if isinstance(target, ast.Name):
            return True
        if isinstance(target, ast.Starred):
            return cls._pure_name_target(target.value)
        if isinstance(target, (ast.Tuple, ast.List)):
            return all(cls._pure_name_target(elt)
                       for elt in target.elts)
        return False

    def _bind_const(self, env: dict[str, Any], target: ast.AST,
                    value: Any) -> None:
        """Bind ``target`` to const ``value`` (unpacking tuples,
        lists and starred targets elementwise)."""
        if isinstance(target, ast.Name):
            old_known, old_value = self._get_const(
                env, target.id)
            if old_known and old_value is not value:
                self._rebound_names[target.id] = "value"
            env[target.id] = False
            env.pop(self._UNBOUND_PREFIX + target.id, None)
            self._set_const(env, target.id, value)
            self.seen_bound.add(target.id)
            return
        if isinstance(target, ast.Starred):
            self._bind_const(env, target.value, value)
            return
        if isinstance(target, (ast.Tuple, ast.List)):
            items = self._container_items(value)
            if items is None:
                # Never list() a twin: sequence-protocol
                # __getitem__ dummies yield None forever.
                self._bind(env, target, False)
                return
            starred = [i for i, elt in enumerate(target.elts)
                       if isinstance(elt, ast.Starred)]
            if not starred:
                if len(items) != len(target.elts):
                    self._bind(env, target, False)
                    return
                for sub, item in zip(target.elts, items):
                    self._bind_const(env, sub, item)
                return
            index = starred[0]
            head = target.elts[:index]
            tail = target.elts[index + 1:]
            if len(items) < len(head) + len(tail):
                self._bind(env, target, False)
                return
            for sub, item in zip(head, items):
                self._bind_const(env, sub, item)
            self._bind_const(
                env, target.elts[index].value,
                items[len(head):len(items) - len(tail)])
            for sub, item in zip(
                    tail, items[len(items) - len(tail):]):
                self._bind_const(env, sub, item)
            return
        self._bind(env, target, False)

    # -- main walk -----------------------------------------------
    # Exit kinds a statement/block can end with. ``fall`` means
    # control can reach the next statement; a block with no
    # ``fall`` exit makes the rest of its block dead code, so a
    # kwargs read there proves no consumption.
    def walk_block(self, stmts: list[ast.stmt],
                   env: dict[str, bool]) -> set[str]:
        exits: set[str] = {"fall"}
        for stmt in stmts:
            exits = self.walk(stmt, env)
            if "fall" not in exits:
                break  # the rest of the block is dead code
        return exits

    def walk(self, node: ast.AST,
             env: dict[str, bool]) -> set[str]:
        self._steps += 1
        if self._steps > 300000:
            self.opaque = True  # budget: unknown, never clean
            return {"fall"}
        handler = getattr(self, f"_walk_{type(node).__name__}", None)
        if handler is not None:
            result = handler(node, env)
            # None means plain fall-through; an empty set is a
            # real verdict (e.g. ``while True: pass`` never exits)
            # and must not be converted back to fall.
            return {"fall"} if result is None else result
        if isinstance(node, ast.Break):
            return {"break"}
        if isinstance(node, ast.Continue):
            return {"continue"}
        # Generic node: children evaluate left to right. A child
        # that never falls through (termination call) makes the
        # remaining children dead; a child that may terminate
        # adds its exit kind beside fall.
        captured: dict[str, Any] = {}
        if isinstance(node, ast.BinOp):
            known_left, left = self._const_value(node.left, env)
            if known_left:
                captured["left"] = left
        exits: set[str] = {"fall"}
        for child in ast.iter_child_nodes(node):
            child_exits = self.walk(child, env)
            exits = (exits - {"fall"}) | child_exits
            if "fall" not in child_exits:
                return exits
        if isinstance(node, ast.BinOp) and "left" in captured:
            known_right, right = self._const_value(node.right, env)
            if known_right:
                captured["right"] = right
        # The node's own operation may deterministically raise
        # on const operands (1 / 0, -"a", [*1], f"{1:zzz}"):
        # following code is dead, handlers match by kind.
        if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Await,
                             ast.Starred, ast.YieldFrom,
                             ast.FormattedValue, ast.Compare,
                             ast.BoolOp)):
            kind = self._deterministic_raise(node, env, captured)
            if kind is not None:
                self._record_raise(kind)
                return (exits - {"fall"}) | {f"raise:{kind}"}
        if isinstance(node, ast.Starred):
            consumed_raise = self._consumed_iter_raise(
                node.value, env, None, "starred")
            if consumed_raise is not None:
                self._record_raise(consumed_raise)
                return (exits - {"fall"}) | {
                    f"raise:{consumed_raise}"}
        if isinstance(node, ast.Set):
            kind = self._deterministic_raise(node, env)
            if kind is not None:
                self._record_raise(kind)
                return (exits - {"fall"}) | {f"raise:{kind}"}
        if isinstance(node, (ast.Starred, ast.YieldFrom)) \
                and isinstance(node.value, ast.Name) \
                and self._is_poisoned(env, node.value.id):
            self.opaque = True
        if isinstance(node, (ast.Starred, ast.YieldFrom)) \
                and isinstance(node.value, ast.Name):
            known_name, name_value = self._get_const(
                env, node.value.id)
            if known_name and isinstance(name_value, _ConstIter):
                self._advance_marker(env, node.value.id, ())
            elif known_name and isinstance(name_value, _ConstGen):
                self._set_gen_state(
                    env, name_value.token, (), True, True)
        if isinstance(node, (ast.Yield, ast.YieldFrom, ast.Await)):
            # The caller / awaited coroutine may mutate any
            # mutable const it can reach before resuming.
            self._clear_mutable_consts(env)
        if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Await,
                             ast.Yield, ast.YieldFrom)) \
                and self._expr_may_raise(node, env):
            self._record_raise("generic")
        elif isinstance(node, ast.Starred) and not isinstance(
                node.value, (ast.Tuple, ast.List, ast.Set)) \
                and not self._const_value(node.value, env)[0]:
            self._record_raise("generic")  # unpacking may raise
        elif isinstance(node, ast.Set) \
                and self._expr_may_raise(node, env):
            self._record_raise("generic")  # unhashable element
        elif isinstance(node, ast.JoinedStr) and any(
                not isinstance(part, ast.Constant)
                for part in node.values):
            self._record_raise("generic")  # formatting may raise
        return exits

    def _walk_Expr(self, node: ast.Expr,
                   env: dict[str, bool]) -> set[str]:
        return self.walk(node.value, env)

    def _walk_Return(self, node: ast.Return,
                     env: dict[str, bool]) -> set[str]:
        if node.value is None:
            return {"return"}
        exits = self.walk(node.value, env)
        if "fall" not in exits:
            return exits
        return {"return"} | (exits - {"fall"})

    def _is_exception_value(self, value: Any) -> bool:
        """True if const ``value`` is provably an exception
        instance or exception class (a valid raise cause)."""
        if isinstance(value, _ConstExc):
            return True
        if isinstance(value, type):
            return issubclass(value, BaseException)
        if isinstance(value, _ConstClass):
            real = self._real_class(value)
            return real is not None and issubclass(
                real, BaseException)
        if isinstance(value, _ConstInstance):
            if isinstance(value.cls, _ConstClass):
                real = self._real_class(value.cls)
                return real is not None and issubclass(
                    real, BaseException)
            if isinstance(value.cls, type):
                return issubclass(value.cls, BaseException)
        return False

    def _walk_Raise(self, node: ast.Raise,
                    env: dict[str, bool]) -> set[str]:
        if node.exc is None:
            self._record_raise("generic")  # bare re-raise
            return {"raise"}
        exits = self.walk(node.exc, env)
        if "fall" not in exits:
            return exits
        possible = exits - {"fall"}
        if node.cause is not None:
            cause_exits = self.walk(node.cause, env)
            possible |= cause_exits - {"fall"}
            if "fall" not in cause_exits:
                return possible
            # Cause validation: a provably non-exception,
            # non-None cause raises TypeError instead of the
            # named exception (except ValueError does not
            # catch it; except TypeError does).
            known_cause, cause_value = self._const_value(
                node.cause, env)
            if known_cause and cause_value is not None and \
                    not self._is_exception_value(cause_value):
                self._record_raise("TypeError")
                return possible | {"raise:TypeError"}
            if not known_cause:
                # An unproven cause may fail validation with
                # TypeError instead of the named exception.
                self._record_raise("generic")
        exc = node.exc
        known_exc, exc_value = self._const_value(exc, env)
        if known_exc:
            leaf = self._exception_leaf_names(exc_value)
            if leaf is not None:
                self._record_raise(leaf[0])
                return {f"raise:{leaf[0]}"} | possible
        if isinstance(exc, ast.Call):
            exc = exc.func
        name = None
        if isinstance(exc, ast.Name):
            name = exc.id
        elif isinstance(exc, ast.Attribute):
            name = exc.attr
        elif isinstance(exc, ast.Constant) or isinstance(
                exc, (ast.Tuple, ast.List, ast.Dict, ast.Set)):
            name = "TypeError"  # raising a non-exception
        if name is not None and (name in
                                 self._EXCEPTION_SUBCLASSES
                                 or name in
                                 self._BASE_ONLY_EXCEPTIONS):
            self._record_raise(name)
            return {f"raise:{name}"} | possible
        # Unknown exception type: a handler may or may not catch
        # it, so record the name for same-name matching and
        # treat propagation as generic.
        self._record_raise(name or "generic")
        return {"raise"} | possible

    def _walk_Dict(self, node: ast.Dict,
                   env: dict[str, bool]) -> set[str]:
        # Keys and values interleave: k1, v1, k2, v2, ...
        exits: set[str] = {"fall"}
        prior_keys: list[Any] = []
        for key, value in zip(node.keys, node.values):
            for child in (key, value):
                if child is None:
                    self._record_raise("generic")  # {**unpacking}
                    continue
                child_exits = self.walk(child, env)
                exits = (exits - {"fall"}) | child_exits
                if "fall" not in child_exits:
                    return exits
            if key is None:
                known_unpack, unpack_value = self._const_value(
                    value, env)
                if known_unpack and isinstance(
                        unpack_value, _ConstMappingProxy):
                    unpack_value = unpack_value.mapping
                if known_unpack and not isinstance(
                        unpack_value, dict):
                    self._record_raise("TypeError")
                    return (exits - {"fall"}) | {"raise:TypeError"}
                if known_unpack and isinstance(
                        unpack_value, dict):
                    for unpack_key in unpack_value:
                        kind = self._collision_eq_raise(
                            prior_keys, unpack_key)
                        if kind is not None:
                            self._record_raise(kind)
                            return (exits - {"fall"}) | {
                                f"raise:{kind}"}
                        prior_keys.append(unpack_key)
            elif True:
                known_key, key_value = self._const_value(key, env)
                if known_key:
                    kind = self._hash_raise(key_value)
                    if kind is None:
                        kind = self._collision_eq_raise(
                            prior_keys, key_value)
                    if kind is not None:
                        self._record_raise(kind)
                        return (exits - {"fall"}) | {
                            f"raise:{kind}"}
                    prior_keys.append(key_value)
                else:
                    self._record_raise("generic")  # unhashable key
        return exits

    def _walk_Name(self, node: ast.Name,
                   env: dict[str, bool]) -> set[str] | None:
        if not isinstance(node.ctx, ast.Load):
            return None
        undefined = self._undefined_name_kind(node.id, env)
        if undefined is not None:
            self._record_raise(undefined)
            return {f"raise:{undefined}"}
        if env.get(node.id, False):
            self.opaque = True  # escape: not a consumption pattern
        elif node.id not in env and (
                node.id in self.escape_names
                or node.id in self.builtin_modules
                or node.id in self.termination_names
                or node.id in self.hard_names
                or node.id in self.sys_modules
                or node.id in self.os_modules):
            # An unshadowed locals/eval/vars/... (or the builtins
            # module itself) can reach **kwargs without naming
            # it; a bare termination callable / sys / os handed
            # onward may end the handler at an unknown point.
            # Direct calls and alias assignments are handled by
            # their parents before reaching here.
            self.opaque = True
        elif node.id not in env and node.id not in \
                self._BUILTIN_NAMES and node.id not in \
                self._EXCEPTION_SUBCLASSES and node.id not in \
                self._BASE_ONLY_EXCEPTIONS and node.id not in \
                self.suppress_names and node.id not in \
                self.nullcontext_names and node.id not in \
                self.contextlib_modules:
            self._record_raise("generic")  # may be unbound

    def _walk_Attribute(self, node: ast.Attribute,
                        env: dict[str, bool]) -> set[str] | None:
        if self._termination_ref(node, env) is not None:
            # Bare sys.exit / os._exit reference handed onward:
            # direct calls and alias assignments are handled by
            # their parents before reaching here.
            self.opaque = True
            return None
        if isinstance(node.value, ast.Name) \
                and node.value.id not in env:
            module = node.value.id
            if module in self.builtin_modules:
                if node.attr in self.escape_names:
                    self.opaque = True  # builtins.eval and friends
                return None  # builtins.len etc. do not escape
            if module in self.sys_modules:
                if node.attr not in {
                        "argv", "path", "modules", "stdout",
                        "stderr", "stdin", "version", "platform",
                        "executable", "maxsize", "exit"}:
                    self._record_raise("generic")
                return None
            if module in self.contextlib_modules:
                return None  # contextlib.suppress etc.
            if module in self.os_modules:
                if node.attr not in {
                        "environ", "path", "name", "sep", "linesep",
                        "curdir", "pardir", "altsep", "pathsep",
                        "defpath", "devnull"}:
                    self._record_raise("generic")
                return None
        known_value, const_value = self._attr_target_consts.pop(
            id(node), (None, None))
        if known_value is None:
            known_value, const_value = self._const_value(
                node.value, env)
        exits = self.walk(node.value, env)
        if "fall" not in exits:
            return exits
        if isinstance(node.ctx, ast.Load):
            if known_value:
                if isinstance(const_value, _ConstInstance):
                    state, _result = self._instance_attr(
                        const_value, node.attr)
                    if state == "unknown":
                        # Unproven defined protocol: never
                        # census clean past it.
                        self.opaque = True
                elif isinstance(const_value, _ConstClass):
                    state, _result = self._class_attr(
                        const_value, node.attr)
                    if state == "unknown":
                        self.opaque = True
                kind = self._deterministic_raise(
                    node, env, {"value": const_value})
                if kind is not None:
                    self._record_raise(kind)
                    return (exits - {"fall"}) | {f"raise:{kind}"}
            else:
                self._record_raise("generic")  # may be absent
        elif isinstance(node.ctx, (ast.Store, ast.Del)):
            # x = 1; x.foo = 2 / del x.foo: a const object with
            # no __dict__ (int/list/dict/tuple/None/str/type...)
            # provably raises AttributeError; the **kwargs dict
            # itself likewise. Function/class objects are not
            # consts here, so their attribute stores stay live.
            kind = None
            assigned_known, assigned = \
                self._attr_target_values.pop(
                    id(node), (False, None))
            if self._alias_expr(env, node.value):
                kind = "AttributeError"
            elif known_value and isinstance(
                    const_value, _ConstInstance):
                kind = self._instance_store_raise(
                    const_value, node.attr,
                    isinstance(node.ctx, ast.Del),
                    assigned_known, assigned)
            elif known_value and isinstance(
                    const_value, _ConstClass):
                kind = self._class_store_raise(
                    const_value, node.attr,
                    isinstance(node.ctx, ast.Del),
                    assigned_known, assigned)
            elif known_value and isinstance(
                    const_value, _ConstFunction):
                kind = self._function_store_raise(
                    const_value, node.attr,
                    isinstance(node.ctx, ast.Del),
                    assigned_known, assigned)
            elif known_value and isinstance(
                    const_value, _ConstExc):
                kind = self._exc_store_raise(
                    const_value, node.attr,
                    isinstance(node.ctx, ast.Del),
                    assigned_known, assigned)
            elif known_value:
                kind = self._generic_store_raise(
                    const_value, node.attr,
                    isinstance(node.ctx, ast.Del),
                    assigned_known, assigned)
            if kind is not None:
                self._record_raise(kind)
                return (exits - {"fall"}) | {f"raise:{kind}"}
            self._record_raise("generic")  # store may raise
        return exits

    def _walk_children(self, node: ast.AST,
                       env: dict[str, bool]) -> None:
        for child in ast.iter_child_nodes(node):
            self.walk(child, env)

    # Statements with binding / control semantics.
    def _bind_reference(self, value: ast.AST,
                        targets: list[ast.AST],
                        env: dict[str, bool]) -> bool:
        """Alias assignment of a tracked reference to simple
        names: the ``**kwargs`` dict, a termination callable,
        an escape builtin, or the sys/os/builtins module.
        Returns True if handled (value not walked generically,
        so no spurious escape)."""
        if not targets or not all(isinstance(t, ast.Name)
                                  for t in targets):
            return False
        names = [t.id for t in targets]  # type: ignore[attr-defined]
        if self._alias_expr(env, value):
            self._bind_alias_expr(env, value)
            for name in names:
                env[name] = True
                self._clear_const(env, name)
                self.seen_bound.add(name)
            return True
        termination = self._termination_ref(value, env)
        if termination is not None:
            if isinstance(value, ast.NamedExpr):
                inner = [value.target]
                self._bind_reference(value.value, inner, env)
            for name in names:
                self._pop_env(env, name)
                self.seen_bound.add(name)
                if termination == "hard_exit":
                    self.hard_names.add(name)
                    self.termination_names.discard(name)
                else:
                    self.termination_names.add(name)
                    self.hard_names.discard(name)
            return True
        if isinstance(value, ast.Name) and value.id not in env:
            for module_set in (self.sys_modules, self.os_modules,
                               self.builtin_modules,
                               self.contextlib_modules):
                if value.id in module_set:
                    for name in names:
                        self._pop_env(env, name)
                        self.seen_bound.add(name)
                        module_set.add(name)
                    return True
            if value.id in self.escape_names:
                for name in names:
                    self._pop_env(env, name)
                    self.seen_bound.add(name)
                    self.escape_names.add(name)
                return True
            if value.id in self.suppress_names:
                for name in names:
                    self._pop_env(env, name)
                    self.seen_bound.add(name)
                    self.suppress_names.add(name)
                return True
            if value.id in self.nullcontext_names:
                for name in names:
                    self._pop_env(env, name)
                    self.seen_bound.add(name)
                    self.nullcontext_names.add(name)
                return True
            if value.id in self.contextlib_modules:
                for name in names:
                    self._pop_env(env, name)
                    self.seen_bound.add(name)
                    self.contextlib_modules.add(name)
                return True
        if isinstance(value, ast.Attribute) and isinstance(
                value.value, ast.Name) \
                and value.value.id in self.contextlib_modules \
                and value.value.id not in env \
                and value.attr in {"suppress", "nullcontext"}:
            target_set = self.suppress_names \
                if value.attr == "suppress" \
                else self.nullcontext_names
            for name in names:
                self._pop_env(env, name)
                self.seen_bound.add(name)
                target_set.add(name)
            return True
        if isinstance(value, ast.Attribute) and isinstance(
                value.value, ast.Name) \
                and value.value.id in self.builtin_modules \
                and value.value.id not in env \
                and value.attr in self.escape_names:
            for name in names:
                self._pop_env(env, name)
                self.seen_bound.add(name)
                self.escape_names.add(name)
            return True
        return False

    def _walk_annotation(self, node: ast.AST,
                         env: dict[str, bool]) -> set[str]:
        """An annotation that may evaluate (class scope, nested
        function signature). The handler code object's
        future-annotations flag decides: stringified
        annotations never evaluate (a read there is dead);
        evaluating annotations are real code — an undefined
        name raises NameError at definition time and a kwargs
        read there is genuine consumption. Unproven (no code
        object) keeps the opaque treatment."""
        if self.annotations_evaluate is False:
            return {"fall"}
        probe = self._probe()
        if self.annotations_evaluate is None:
            probe.known_globals = None  # may not evaluate
            probe.module_globals = None
        probe.scope = self.scope
        probe.local_names = set(self.local_names)
        probe.global_names = set(self.global_names)
        probe.seen_bound = set(self.seen_bound)
        exits = probe.walk(node, dict(env))
        if self.annotations_evaluate is True:
            self.consumed |= probe.consumed
            if probe.opaque:
                self.opaque = True
        elif probe.consumed or probe.opaque:
            self.opaque = True
        if self._expr_may_raise(node, env):
            self._record_raise("generic")
        for exit_kind in exits - {"fall"}:
            if exit_kind == "hard_exit":
                self._record_raise("hard")
            elif self._is_raise_exit(exit_kind):
                self._record_raise(
                    exit_kind.split(":", 1)[1]
                    if ":" in exit_kind else "generic")
        return exits

    def _subscript_store_update(
            self, env: dict[str, bool], target: ast.AST,
            known_value: bool, const_value: Any) -> bool:
        """Track d["a"] = False / lst[0] = 0 on a named mutable
        const: update its proven value, clear other mutable
        consts that may alias it. False when unproven."""
        if not known_value or not isinstance(target, ast.Subscript) \
                or not isinstance(target.value, ast.Name):
            return False
        known_obj, obj_value = self._get_const(env, target.value.id)
        known_slice, const_slice = self._const_value(
            target.slice, env)
        if known_obj and known_slice and isinstance(
                obj_value, _ConstMemoryView):
            # Store through a writable view updates its source
            # bytearray const when that source is tracked.
            if obj_value.source is None:
                return False
            known_src, src_value = self._get_const(
                env, obj_value.source)
            if not known_src or not isinstance(
                    src_value, bytearray):
                return False
            mutated_src = bytearray(src_value)
            try:
                memoryview(mutated_src)[const_slice] = \
                    self._copy_const(const_value)
            except Exception:
                return False
            self._clear_mutable_consts(env)
            env[obj_value.source] = False
            self._set_const(env, obj_value.source, mutated_src)
            self._note_tracked_mutation(
                env, obj_value.source, src_value, mutated_src)
            return True
        if not known_obj or not known_slice or not isinstance(
                obj_value, (dict, list, bytearray)):
            return False
        mutated = self._copy_const(obj_value)
        try:
            mutated[const_slice] = self._copy_const(const_value)
        except Exception:
            return False
        self._clear_mutable_consts(env)
        env[target.value.id] = False
        self._set_const(env, target.value.id, mutated)
        self._note_tracked_mutation(
            env, target.value.id, obj_value, mutated)
        return True

    def _capture_attr_targets(self, target: ast.AST,
                              env: dict[str, Any],
                              known_value: bool = False,
                              const_value: Any = None) -> None:
        """Record const objects (and assigned values) of
        attribute targets under ``target`` before
        binding/clearing mutable consts can erase them
        (``x = []; x.foo = 2``; special-attribute stores
        are value-typed, so the probe needs the value).
        Tuple targets map elementwise onto a tuple/list
        const value."""
        if isinstance(target, (ast.Tuple, ast.List)) and \
                known_value and isinstance(
                    const_value, (tuple, list)) and \
                len(target.elts) == len(const_value) and \
                not any(isinstance(elt, ast.Starred)
                        for elt in target.elts):
            for elt, item in zip(target.elts, const_value):
                self._capture_attr_targets(
                    elt, env, True, item)
            return
        for child in ast.walk(target):
            if isinstance(child, ast.Attribute) and isinstance(
                    child.ctx, ast.Store):
                self._attr_target_consts[id(child)] = \
                    self._const_value(child.value, env)
                self._attr_target_values[id(child)] = \
                    (known_value, const_value)

    def _capture_subscript_target(
            self, target: ast.AST,
            known_value: bool, const_value: Any) -> None:
        if isinstance(target, ast.Subscript):
            self._subscript_target_values[id(target)] = (
                known_value, const_value)

    def _walk_Assign(self, node: ast.Assign,
                     env: dict[str, bool]) -> set[str]:
        if self._bind_reference(node.value, list(node.targets),
                                env):
            return {"fall"}
        # Elementwise tuple assignment: a, b = kwargs, 1.
        # Every RHS element evaluates before any target
        # binds/unpacks, so a nested unpack arity raise
        # (``(a, (b, c)) = (1, (2,))``) happens only after
        # later RHS reads have counted.
        if len(node.targets) == 1 and isinstance(
                node.targets[0], (ast.Tuple, ast.List)) and \
                isinstance(node.value, (ast.Tuple, ast.List)) and \
                len(node.targets[0].elts) == len(node.value.elts) \
                and not any(isinstance(elt, ast.Starred)
                            for elt in node.targets[0].elts):
            exits: set[str] = {"fall"}
            entries: list[tuple[ast.AST, ast.AST, bool,
                                bool, Any]] = []
            for target, value in zip(node.targets[0].elts,
                                     node.value.elts):
                # Alias references (a, b = kwargs, 1) are
                # not walked generically; their binding is
                # deferred to the target phase below.
                probe_env = dict(env)
                if self._bind_reference(
                        value, [target], probe_env):
                    entries.append(
                        (target, value, True, False, None))
                    continue
                value_exits = self.walk(value, env)
                exits = (exits - {"fall"}) | value_exits
                if "fall" not in value_exits:
                    return exits  # later elements/targets dead
                known_value, const_value = self._const_value(
                    value, env)
                entries.append((target, value, False,
                                known_value, const_value))
            for (target, value, is_reference, known_value,
                 const_value) in entries:
                if is_reference:
                    self._bind_reference(value, [target], env)
                    continue
                self._capture_attr_targets(
                    target, env, known_value, const_value)
                self._capture_subscript_target(
                    target, known_value, const_value)
                if known_value and isinstance(
                        target, (ast.Tuple, ast.List)):
                    kind = self._unpack_raise(
                        target, const_value)
                    if kind is not None:
                        self._record_raise(kind)
                        return (exits - {"fall"}) | {
                            f"raise:{kind}"}
                if known_value and isinstance(
                        target, (ast.Name, ast.Tuple, ast.List)):
                    self._bind_const(env, target, const_value)
                else:
                    self._bind(env, target, False)
                target_exits = self.walk(target, env)
                exits = (exits - {"fall"}) | target_exits
                if "fall" not in target_exits:
                    return exits
                if not isinstance(target, ast.Name):
                    self._record_raise("generic")  # complex store
            return exits
        exits = self.walk(node.value, env)
        if "fall" not in exits:
            return exits  # targets never bind
        possible = exits - {"fall"}
        known_value, const_value = self._const_value(
            node.value, env)
        if isinstance(node.value, ast.Name) and any(
                isinstance(target, (ast.Tuple, ast.List))
                for target in node.targets):
            if self._is_poisoned(env, node.value.id):
                self.opaque = True
            known_name, name_value = self._get_const(
                env, node.value.id)
            if known_name and isinstance(name_value, _ConstIter):
                self._advance_marker(env, node.value.id, ())
        if known_value and isinstance(const_value, _ConstIter) \
                and any(isinstance(target, (ast.Tuple, ast.List))
                        for target in node.targets):
            const_value = list(const_value.items) \
                if const_value.items is not None else const_value
        if known_value:
            for target in node.targets:
                kind = self._unpack_raise(target, const_value)
                if kind is not None:
                    # a, b = [1] / a, b = 1: no target binds.
                    self._record_raise(kind)
                    return possible | {f"raise:{kind}"}
        for target in node.targets:
            if isinstance(target, (ast.Tuple, ast.List)) and not (
                    isinstance(node.value, (ast.Tuple, ast.List))
                    and len(target.elts) == len(node.value.elts)
                    and not any(isinstance(elt, ast.Starred)
                                for elt in target.elts)):
                if not known_value:
                    self._record_raise("generic")  # unpack may raise
            self._capture_attr_targets(
                target, env, known_value, const_value)
            self._capture_subscript_target(
                target, known_value, const_value)
            if known_value and isinstance(
                    target, (ast.Name, ast.Tuple, ast.List)):
                self._bind_const(env, target, const_value)
            else:
                self._bind(env, target, False)
                if not isinstance(target, ast.Name) and not (
                        isinstance(target, ast.Subscript)
                        and known_value) and not (
                        isinstance(target, ast.Attribute)
                        and isinstance(
                            self._const_value(
                                target.value, env)[1],
                            (_ConstInstance, _ConstClass,
                             _ConstFunction))):
                    # Complex store may mutate a const container.
                    self._clear_mutable_consts(env)
            target_exits = self.walk(target, env)
            possible |= target_exits - {"fall"}
            if "fall" not in target_exits:
                return possible
            if not isinstance(target, ast.Name) and \
                    not self._pure_name_target(target):
                if not self._attr_store_update(
                        env, target, known_value,
                        const_value) and \
                        not self._subscript_store_update(
                            env, target, known_value,
                            const_value):
                    self._clear_mutable_consts(env)
                self._record_raise("generic")  # complex store
        return {"fall"} | possible

    def _walk_AnnAssign(self, node: ast.AnnAssign,
                        env: dict[str, bool]) -> set[str]:
        # Evaluation order: value, target, annotation — and the
        # annotation evaluates only in class/module scope. In
        # function scope ``x: kwargs.get("secret")`` (with or
        # without a value, simple or complex target) never reads
        # the annotation at runtime.
        possible: set[str] = set()
        if node.value is not None:
            if self._bind_reference(node.value, [node.target],
                                    env):
                pass
            else:
                exits = self.walk(node.value, env)
                if "fall" not in exits:
                    return exits
                possible |= exits - {"fall"}
                known_value, const_value = self._const_value(
                    node.value, env)
                self._capture_attr_targets(
                    node.target, env, known_value, const_value)
                self._capture_subscript_target(
                    node.target, known_value, const_value)
                if known_value and isinstance(
                        node.target,
                        (ast.Name, ast.Tuple, ast.List)):
                    self._bind_const(env, node.target, const_value)
                else:
                    self._bind(env, node.target, False)
        # The target itself evaluates (subscript slice / attribute
        # object) even with no value; a simple name binds only
        # when a value is assigned. With no value there is no
        # store, so only the object/slice expressions evaluate:
        # ``x.foo: int`` and ``d["missing"]: int`` raise nothing.
        if node.value is None and isinstance(
                node.target, (ast.Attribute, ast.Subscript)):
            target_exits = self.walk(node.target.value, env)
            if "fall" in target_exits and isinstance(
                    node.target, ast.Subscript):
                slice_exits = self.walk(node.target.slice, env)
                target_exits = (target_exits - {"fall"}) | slice_exits
        else:
            target_exits = self.walk(node.target, env)
        possible |= target_exits - {"fall"}
        if "fall" not in target_exits:
            return possible
        if node.value is not None and not isinstance(
                node.target, ast.Name) and \
                not self._pure_name_target(node.target):
            known_ann, ann_value = self._const_value(
                node.value, env)
            if not self._attr_store_update(
                    env, node.target, known_ann, ann_value) \
                    and not self._subscript_store_update(
                        env, node.target, known_ann, ann_value):
                self._clear_mutable_consts(env)
            self._record_raise("generic")  # complex store
        if self.scope == "class":
            annotation_exits = self._walk_annotation(
                node.annotation, env)
            possible |= annotation_exits - {"fall"}
            if "fall" not in annotation_exits:
                return possible
        return {"fall"} | possible

    def _walk_AugAssign(self, node: ast.AugAssign,
                        env: dict[str, bool]) -> set[str]:
        target = node.target
        if isinstance(target, ast.Name) and (
                self._is_unbound(env, target.id)
                or (self.scope == "function"
                    and target.id in self.local_names
                    and target.id not in self.global_names
                    and target.id not in env
                    and target.id not in self.seen_bound)):
            # x += ... loads x before the RHS evaluates.
            self._record_raise("UnboundLocalError")
            return {"raise:UnboundLocalError"}
        if isinstance(target, ast.Name) and \
                target.id not in env:
            # global x; x += 1 loads x before the RHS: an
            # undefined global (absent from __globals__ and
            # builtins) raises NameError, exactly like a load.
            undefined = self._undefined_name_kind(target.id, env)
            if undefined is not None:
                self._record_raise(undefined)
                return {f"raise:{undefined}"}
        aug_probe: tuple[bool, Any, Any] = (False, None, None)
        if isinstance(target, ast.Subscript) and self._alias_expr(
                env, target.value):
            self._bind_alias_expr(env, target.value)
            # kwargs["x"] += 1 reads the key before the RHS.
            if isinstance(target.slice, ast.Constant) and isinstance(
                    target.slice.value, str):
                self.consumed.add(target.slice.value)
                if self.declared_keys is not None and \
                        target.slice.value not in self.declared_keys:
                    # Load of an undeclared key raises KeyError
                    # before the RHS evaluates.
                    self._record_raise("KeyError")
                    return {"raise:KeyError"}
            else:
                self.opaque = True
                slice_exits = self.walk(target.slice, env)
                if "fall" not in slice_exits:
                    return slice_exits
            self._record_raise("generic")  # load may KeyError
        elif isinstance(target, ast.Name):
            if env.get(target.id, False):
                self.opaque = True  # kwargs |= ... mutates opaquely
            elif target.id not in env and (
                    target.id in self.escape_names
                    or target.id in self.termination_names
                    or target.id in self.builtin_modules
                    or target.id in self.sys_modules
                    or target.id in self.os_modules):
                self.opaque = True  # eval += ... reads the builtin
            elif target.id not in env and target.id not in \
                    self._BUILTIN_NAMES:
                self._record_raise("generic")  # may be unbound
            if not self._get_const(env, target.id)[0]:
                self._record_raise("generic")  # operation may raise
        else:
            # Attribute/subscript target: object (and slice)
            # evaluate, then the current value loads, all before
            # the RHS. ``x = 1; x.foo += 1`` and ``d = {};
            # d["x"] += 1`` raise on that load, so an RHS read is
            # dead too. The store probe waits until after the
            # RHS (below), where runtime performs it.
            if isinstance(target, ast.Attribute):
                known_obj, obj_value = self._const_value(
                    target.value, env)
                target_exits = self.walk(target.value, env)
                if "fall" not in target_exits:
                    return target_exits
                kind = None
                if self._alias_expr(env, target.value):
                    kind = "AttributeError"  # dict has no attrs
                elif known_obj:
                    kind = self._attr_load_raise(
                        obj_value, target.attr)
                if kind is not None:
                    self._record_raise(kind)
                    return (target_exits - {"fall"}) | {
                        f"raise:{kind}"}
                aug_probe = (known_obj, obj_value, target.attr)
            elif isinstance(target, ast.Subscript):
                known_obj, obj_value = self._const_value(
                    target.value, env)
                target_exits = self.walk(target.value, env)
                if "fall" not in target_exits:
                    return target_exits
                known_slice, const_slice = self._const_value(
                    target.slice, env)
                slice_exits = self.walk(target.slice, env)
                if "fall" not in slice_exits:
                    return slice_exits
                target_exits = (target_exits - {"fall"}) | slice_exits
                kind = None
                if known_obj and isinstance(
                        obj_value, _ConstInstance):
                    kind, _k, _r, _state = \
                        self._protocol_call(
                            obj_value, "__getitem__", 1)
                elif known_obj and isinstance(
                        obj_value, _ConstClass):
                    kind, _k, _r, _state = \
                        self._class_protocol_call(
                            obj_value, "__getitem__", 1)
                elif known_obj and known_slice:
                    try:
                        self._copy_const(obj_value)[const_slice]
                    except Exception as exc:
                        kind = type(exc).__name__
                if kind is not None:
                    self._record_raise(kind)
                    return (target_exits - {"fall"}) | {
                        f"raise:{kind}"}
                aug_probe = (known_obj, obj_value, const_slice)
            else:
                target_exits = self.walk(target, env)
                if "fall" not in target_exits:
                    return target_exits
            self._record_raise("generic")  # load/store may raise
        known_old, old_value = (self._get_const(env, target.id)
                                if isinstance(target, ast.Name)
                                else (False, None))
        exits = self.walk(node.value, env)
        if "fall" not in exits:
            return exits
        possible = exits - {"fall"}
        if isinstance(target, ast.Name) and known_old and \
                isinstance(old_value, bytearray) and \
                isinstance(node.op, (ast.Add, ast.Mult)) and \
                self._bytearray_exported(
                    env, target.id, old_value):
            self._record_raise("BufferError")
            return possible | {"raise:BufferError"}
        if isinstance(target, ast.Name) and known_old:
            known_rhs, rhs_value = self._const_value(
                node.value, env)
            if known_rhs and (isinstance(
                    old_value, _ConstInstance) or isinstance(
                        rhs_value, _ConstInstance) or isinstance(
                        old_value, (list, bytearray, dict, set, _ConstMappingProxy,
                                    frozenset))):
                kind, known_result, result = \
                    self._augassign_raise(
                        node.op, old_value, rhs_value)
                if kind is not None:
                    self._record_raise(kind)
                    return possible | {f"raise:{kind}"}
                if known_result and self._const_storable(
                        result):
                    self._bind_const(env, target, result)
                else:
                    self._bind(env, target, False)
                return {"fall"} | possible
            if known_rhs:
                huge_kind = self._huge_binop_raise(
                    node.op, old_value, rhs_value)
                if huge_kind is not None:
                    self._record_raise(huge_kind)
                    return possible | {f"raise:{huge_kind}"}
            if known_rhs and not self._binop_refused(
                    node.op, old_value, rhs_value):
                kind = self._binop_collision_raise(
                    node.op, old_value, rhs_value)
                if kind is not None:
                    self._record_raise(kind)
                    return possible | {f"raise:{kind}"}
                try:
                    result = self._apply_binop(
                        node.op, self._copy_const(old_value),
                        self._copy_const(rhs_value))
                except Exception as exc:
                    kind = type(exc).__name__
                    self._record_raise(kind)
                    return possible | {f"raise:{kind}"}
                self._bind_const(env, target, result)
                return {"fall"} | possible
        if aug_probe[0] and isinstance(
                target, (ast.Attribute, ast.Subscript)):
            # Op then store, on the pre-RHS object: ``d["x"] -= 1``
            # on a str element, ``"a"[0] += "b"`` (load fine,
            # store TypeError), ``x.__name__ += "a"`` on a type.
            _known, obj_value, key = aug_probe
            known_rhs, rhs_value = self._const_value(
                node.value, env)
            if isinstance(obj_value, (_ConstInstance,
                                      _ConstClass)):
                # Defined receiver: element load, in-place /
                # fallback op, then store protocol — the twin
                # dummy would mask every one of these raises.
                element_known, element = False, None
                if isinstance(target, ast.Attribute):
                    if isinstance(obj_value, _ConstInstance):
                        state, element = self._instance_attr(
                            obj_value, key)
                    else:
                        state, element = self._class_attr(
                            obj_value, key)
                    element_known = state == "value"
                    store_kind = self._instance_store_raise(
                        obj_value, key, False) if isinstance(
                            obj_value, _ConstInstance) else \
                        self._class_store_raise(
                            obj_value, key, False)
                else:
                    if isinstance(obj_value, _ConstInstance):
                        _kind, element_known, element, _st = \
                            self._protocol_call(
                                obj_value, "__getitem__", 1)
                        store_kind, _k, _r, _st = \
                            self._protocol_call(
                                obj_value, "__setitem__", 2)
                    else:
                        _kind, element_known, element, _st = \
                            self._class_protocol_call(
                                obj_value, "__getitem__", 1)
                        store_kind, _k, _r, _st = \
                            self._class_protocol_call(
                                obj_value, "__setitem__", 2)
                if known_rhs and element_known:
                    op_kind, known_result, result = \
                        self._augassign_raise(
                            node.op, element, rhs_value)
                    if op_kind is not None:
                        self._record_raise(op_kind)
                        return possible | {f"raise:{op_kind}"}
                    if isinstance(target, ast.Attribute):
                        # The store is value-typed: c.__class__
                        # += ... / C.__name__ += 1 prove from
                        # the computed result.
                        store_kind = \
                            self._instance_store_raise(
                                obj_value, key, False,
                                known_result, result) \
                            if isinstance(
                                obj_value, _ConstInstance) \
                            else self._class_store_raise(
                                obj_value, key, False,
                                known_result, result)
                if store_kind is not None:
                    self._record_raise(store_kind)
                    return possible | {f"raise:{store_kind}"}
                self._bind(env, target, False)
                self._clear_mutable_consts(env)
                return {"fall"} | possible
            if known_rhs:
                # Defined element in a plain container:
                # d = {"a": C()}; d["a"] += 1 runs C's
                # in-place/fallback protocol, which the twin
                # dummy (returning None) would mask.
                element_known = False
                element = None
                try:
                    if isinstance(target, ast.Subscript):
                        element = obj_value[key]  # type: ignore[index]
                        element_known = True
                    elif isinstance(obj_value, (
                            _ConstFunction, _ConstClass)):
                        state_e, element = \
                            self._instance_attr(
                                obj_value, key) if isinstance(
                                    obj_value,
                                    _ConstFunction) else \
                            self._class_attr(obj_value, key)
                        element_known = state_e == "value"
                except Exception:
                    element_known = False
                if element_known and isinstance(
                        element, (_ConstInstance, _ConstClass)) \
                        or element_known and isinstance(
                            rhs_value,
                            (_ConstInstance, _ConstClass)):
                    op_kind, known_result, result = \
                        self._augassign_raise(
                            node.op, element, rhs_value)
                    if op_kind is not None:
                        self._record_raise(op_kind)
                        return possible | {f"raise:{op_kind}"}
                    # Store probe with the computed result
                    # (or a dummy when unproven: tuple/str
                    # store TypeError either way).
                    try:
                        probe = self._copy_const(obj_value)
                        store_value = result if known_result \
                            else None
                        if isinstance(target, ast.Attribute):
                            setattr(probe, key, store_value)
                        else:
                            probe[key] = store_value
                    except Exception as exc:
                        kind = type(exc).__name__
                        self._record_raise(kind)
                        return possible | {f"raise:{kind}"}
                    if known_result and isinstance(
                            target, ast.Subscript) and not \
                            self._walrus_names(node.value) and \
                            self._subscript_store_update(
                                env, target, True, result):
                        return {"fall"} | possible
                    self._bind(env, target, False)
                    self._clear_mutable_consts(env)
                    return {"fall"} | possible
                try:
                    probe = self._copy_const(obj_value)
                    element = getattr(probe, key) if isinstance(
                        target, ast.Attribute) else probe[key]
                    if self._binop_refused(
                            node.op, element, rhs_value):
                        raise ValueError("const fold refused")
                    result = self._apply_binop(
                        node.op, self._copy_const(element),
                        self._copy_const(rhs_value))
                    if isinstance(target, ast.Attribute):
                        setattr(probe, key, result)
                    else:
                        probe[key] = result
                except ValueError as exc:
                    if "const fold refused" not in str(exc):
                        self._record_raise("ValueError")
                        return possible | {"raise:ValueError"}
                except Exception as exc:
                    kind = type(exc).__name__
                    self._record_raise(kind)
                    return possible | {f"raise:{kind}"}
                else:
                    if isinstance(target, ast.Attribute) and \
                            self._attr_store_update(
                                env, target, True, result):
                        return {"fall"} | possible
                    if isinstance(target, ast.Subscript) and \
                            not self._walrus_names(node.value) and \
                            self._subscript_store_update(
                                env, target, True, result):
                        return {"fall"} | possible
        self._bind(env, target, False)
        if not isinstance(target, ast.Name):
            self._clear_mutable_consts(env)
        return exits

    def _walk_NamedExpr(self, node: ast.NamedExpr,
                        env: dict[str, bool]) -> set[str]:
        if self._alias_expr(env, node.value):
            # Parents that consume/assign the alias expression
            # handle it before here; anywhere else the dict
            # itself escapes as the walrus result.
            self._bind_alias_expr(env, node.value)
            env[node.target.id] = True
            self._clear_const(env, node.target.id)
            self.seen_bound.add(node.target.id)
            self.opaque = True
            return {"fall"}
        if self._bind_reference(node.value, [node.target], env):
            return {"fall"}
        exits = self.walk(node.value, env)
        if "fall" in exits:
            known_value, const_value = self._const_value(
                node.value, env)
            if known_value:
                self._bind_const(env, node.target, const_value)
            else:
                self._set_env(env, node.target.id, False)
                self.seen_bound.add(node.target.id)
        return exits

    def _walk_Assert(self, node: ast.Assert,
                     env: dict[str, bool]) -> set[str]:
        exits = self.walk(node.test, env)
        if "fall" not in exits:
            return exits
        possible = exits - {"fall"}
        truth_kind, truth = self._truth_after_walk(
            node.test, env)
        if truth_kind is not None:
            self._record_raise(truth_kind)
            return possible | {f"raise:{truth_kind}"}
        # The message evaluates only when the assert fails; a
        # provably-true assert never reads it.
        if node.msg is not None and truth is not True:
            pre_msg = dict(env)
            msg_exits = self.walk(node.msg, env)
            possible |= msg_exits - {"fall"}
            if "fall" not in msg_exits:
                if truth is False:
                    return possible
                # Test may pass (fall) or fail into a msg that
                # raises its own kind instead of AssertionError.
                self._merge_branches(env, [pre_msg, dict(env)])
                return {"fall"} | possible
            if truth is not False:
                # Msg evaluates only on the failing path: its
                # bindings do not prove anything after the assert.
                self._merge_branches(env, [pre_msg, dict(env)])
        if truth is True:
            return {"fall"} | possible
        self._record_raise("AssertionError")
        if truth is False:
            return {"raise:AssertionError"} | possible
        return {"fall", "raise:AssertionError"} | possible

    def _walk_If(self, node: ast.If,
                 env: dict[str, bool]) -> set[str]:
        test_exits = self.walk(node.test, env)
        if "fall" not in test_exits:
            return test_exits
        possible = test_exits - {"fall"}
        truth_kind, truth = self._truth_after_walk(
            node.test, env)
        if truth_kind is not None:
            self._record_raise(truth_kind)
            return possible | {f"raise:{truth_kind}"}
        if truth is True:
            return self.walk_block(node.body, env) | possible
        if truth is False:
            return self.walk_block(node.orelse, env) | possible
        body_env = dict(env)
        body_exits = self.walk_block(node.body, body_env)
        else_env = dict(env)
        else_exits = self.walk_block(node.orelse, else_env)
        # Only falling branches join: a branch that always
        # returns/raises contributes no env after the if.
        falling = [branch for branch, exits in
                   ((body_env, body_exits), (else_env, else_exits))
                   if "fall" in exits]
        if falling:
            self._merge_branches(env, falling)
        return body_exits | else_exits | possible

    def _body_rebinds(self, stmts: list[ast.stmt],
                      names: set[str], env: dict[str, Any]) -> bool:
        """Could executing ``stmts`` rebind or mutate ``names``?
        A const-true while test whose body rebinds the tested
        name can exit on a later test."""
        if not names:
            return False
        from types import SimpleNamespace
        if _bound_names(SimpleNamespace(body=stmts)) & names:
            return True
        mutable = {name for name in names
                   if self._is_mutable_const(
                       self._get_const(env, name)[1])}
        if mutable:
            for stmt in stmts:
                for child in ast.walk(stmt):
                    if isinstance(child, (ast.Call, ast.AugAssign,
                                          ast.Delete)):
                        return True
                    if isinstance(child, ast.Assign) and any(
                            not isinstance(target, ast.Name)
                            for target in child.targets):
                        return True
        return False

    def _loop_body_step(
            self, exits: set[str], accumulated: set[str],
            ) -> str:
        """Classify one simulated iteration: "next" (every
        path falls/continues or raises, raises accumulated),
        "terminal" (every path raises/breaks/returns, exits
        accumulated), or "unknown" (a break/return path
        mixes with fall, so later iterations are unproven).
        """
        raises = {exit_ for exit_ in exits
                  if exit_.startswith("raise:")}
        accumulated |= raises
        rest = exits - raises
        if not exits:
            accumulated.add("raise:nonterminating")
            return "terminal"
        if not rest:
            return "terminal"
        if rest <= {"fall", "continue"}:
            return "next"
        if rest == {"break"}:
            accumulated.add("fall")
            return "terminal"
        if rest == {"return"}:
            accumulated.add("return")
            return "terminal"
        return "unknown"

    def _for_simulation(
            self, node: ast.For, env: dict[str, Any],
            pre: dict[str, Any], body_env: dict[str, Any],
            iter_items: list[Any] | None,
            possible: set[str]) -> set[str] | None:
        """Sequential per-item simulation: bind each item,
        probe the body, carry the env to the next item.
        Returns definite exits (else clause walked only on
        definite completion) or None when any iteration is
        unproven. This is the second-element proof:
        ``for v in [1, 2]: if v == 2: raise`` never
        completes, however the first iteration went."""
        if iter_items is None or len(iter_items) > 128 or \
                isinstance(node, ast.AsyncFor):
            return None
        source = self._iter_source_container(node.iter, pre)
        if source is not None and self._definite_size_mutation(
                node.body, source[0], source[1], pre):
            return None  # existing RuntimeError path owns it
        if isinstance(node.iter, ast.Name):
            # Mutating the iterated binding invalidates the
            # item snapshot.
            for stmt in node.body:
                for child in ast.walk(stmt):
                    if isinstance(child, ast.Call) and any(
                            isinstance(sub, ast.Name)
                            and sub.id == node.iter.id
                            for sub in ast.walk(child)):
                        return None
                    if isinstance(child, (ast.Assign,
                                          ast.AugAssign,
                                          ast.Delete)) and any(
                            isinstance(sub, ast.Name)
                            and sub.id == node.iter.id
                            and isinstance(sub.ctx,
                                           (ast.Store, ast.Del))
                            for sub in ast.walk(child)):
                        return None
        accumulated: set[str] = set()
        sim_env = dict(pre)
        for item in iter_items:
            kind = self._unpack_raise(node.target, item)
            if kind is None:
                kind = self._attr_target_item_raise(
                    node.target, sim_env, [item])
            if kind is not None:
                self._record_raise(kind)
                return accumulated | {f"raise:{kind}"} | possible
            self._bind_const(sim_env, node.target, item)
            step = self._probe_block_env(node.body, sim_env)
            if step is None:
                return None
            exits, sim_env = step
            verdict = self._loop_body_step(exits, accumulated)
            if verdict == "unknown":
                return None
            if verdict == "terminal":
                if "fall" in accumulated:
                    self._merge_branches(
                        env, [pre, body_env, sim_env])
                return accumulated | possible
        # Definite completion: else runs with the last
        # iteration's env.
        else_env = dict(sim_env)
        else_exits = self.walk_block(node.orelse, else_env)
        self._merge_branches(env, [pre, body_env, else_env])
        if iter_items:
            # Completed loop leaves the last item bound
            # (for x in [True, False]: pass; if x: dead),
            # unless body/else rebind the target.
            target_names = set(self._target_names(node.target))
            if target_names and not self._body_rebinds(
                    node.body, target_names, pre) and not \
                    self._body_rebinds(
                        node.orelse, target_names, pre):
                self._bind_const(
                    env, node.target, iter_items[-1])
        return accumulated | else_exits | possible

    def _while_simulation(
            self, node: ast.While, env: dict[str, Any],
            pre: dict[str, Any], body_env: dict[str, Any],
            possible: set[str]) -> set[str] | None:
        """Sequential simulation while the test truth and
        body exits stay provable each iteration (counter
        loops): ``i = 0; while i < 3: i += 1; if i == 2:
        raise`` never completes. Else walked only on a
        provably false test."""
        accumulated: set[str] = set()
        sim_env = dict(pre)
        for _ in range(128):
            test_step = self._probe_block_env(
                [ast.Expr(value=node.test)], sim_env)
            if test_step is None:
                return None
            test_exits, sim_env = test_step
            kind = self._definite_raise_kind(test_exits)
            if kind is not None:
                self._record_raise(kind)
                return accumulated | {f"raise:{kind}"} | possible
            if "fall" not in test_exits:
                return None
            truth_kind, truth = self._truth_after_walk(
                node.test, sim_env)
            if truth_kind is not None:
                self._record_raise(truth_kind)
                return accumulated | {
                    f"raise:{truth_kind}"} | possible
            if truth is False:
                else_env = dict(sim_env)
                else_exits = self.walk_block(
                    node.orelse, else_env)
                self._merge_branches(
                    env, [pre, body_env, else_env])
                return accumulated | else_exits | possible
            if truth is not True:
                return None
            step = self._probe_block_env(node.body, sim_env)
            if step is None:
                return None
            exits, sim_env = step
            verdict = self._loop_body_step(exits, accumulated)
            if verdict == "unknown":
                return None
            if verdict == "terminal":
                if "fall" in accumulated:
                    self._merge_branches(
                        env, [pre, body_env, sim_env])
                return accumulated | possible
        return None

    def _walk_While(self, node: ast.While,
                    env: dict[str, bool]) -> set[str]:
        test_exits = self.walk(node.test, env)
        if "fall" not in test_exits:
            return test_exits
        possible = test_exits - {"fall"}
        truth_kind, truth = self._truth_after_walk(
            node.test, env)
        if truth_kind is not None:
            self._record_raise(truth_kind)
            return possible | {f"raise:{truth_kind}"}
        if truth is True and any(
                isinstance(child, ast.Call) and (
                    (isinstance(child.func, ast.Name)
                     and child.func.id == "next"
                     and child.func.id not in env)
                    or (isinstance(child.func, ast.Attribute)
                        and child.func.attr in {
                            "__next__", "pop", "setdefault",
                            "update", "append", "extend",
                            "remove", "discard", "add"}))
                for child in ast.walk(node.test)):
            # A stateful test (next(it)) is true only for the
            # first evaluation; later tests may fail and run
            # the else clause, so true proves nothing here.
            truth = None
        if truth is False:
            return self.walk_block(node.orelse, env) | possible
        pre = dict(env)
        body_env = dict(env)
        body_exits = self.walk_block(node.body, body_env)
        simulated = self._while_simulation(
            node, env, pre, body_env, possible)
        if simulated is not None:
            return simulated
        if truth is True and self._body_rebinds(
                node.body,
                {child.id for child in ast.walk(node.test)
                 if isinstance(child, ast.Name)}, env):
            # First iteration is definite, later tests are not:
            # else runs only if an iteration completes (fall /
            # continue) and the retest then fails; break skips
            # else; return/raise propagate with else dead.
            exits = body_exits - {"fall", "continue", "break"}
            falling = [pre, body_env]
            if body_exits & {"fall", "continue"}:
                else_env = self._merged_copy(pre, body_env)
                else_exits = self.walk_block(node.orelse, else_env)
                exits |= else_exits
                falling.append(else_env)
            if "break" in body_exits or body_exits & {
                    "fall", "continue"}:
                exits.add("fall")
                self._merge_branches(env, falling)
            return exits | possible
        if truth is True:
            # No test-false exit and the else clause never runs:
            # only break falls through; return/raise/termination
            # propagate; fall/continue just loop again. A body
            # with no exiting path at all (``while True: pass``)
            # yields an empty exit set — never fall.
            exits = body_exits - {"fall", "continue", "break"}
            if "break" in body_exits:
                exits.add("fall")
                self._merge_branches(env, [pre, body_env])
            return exits | possible
        else_env = self._merged_copy(pre, body_env)
        else_exits = self.walk_block(node.orelse, else_env)
        self._merge_branches(env, [pre, body_env, else_env])
        exits = ((body_exits - {"fall", "continue"})
                 | else_exits) - {"break", "continue"}
        if "break" in body_exits or not node.orelse or \
                "fall" in else_exits:
            # Fall-through needs a break (skips else), no
            # else clause, or an else clause that completes:
            # while cond: pass / else: raise never falls.
            exits.add("fall")
        return exits | possible

    def _iter_source_container(
            self, node: ast.AST, env: dict[str, Any],
            ) -> tuple[set[str], Any] | None:
        """(alias names, snapshot) when ``node`` iterates a
        provable dict/set directly, through a view, or through
        iter()/reversed(): mutating it during iteration raises
        RuntimeError on the next pull when its size changes."""
        source_name = None
        if isinstance(node, ast.Name):
            source_name = node.id
        elif isinstance(node, ast.Call) and isinstance(
                node.func, ast.Attribute) and node.func.attr in (
                    "keys", "values", "items") and isinstance(
                    node.func.value, ast.Name) and \
                not node.args and not node.keywords:
            source_name = node.func.value.id
        elif isinstance(node, ast.Call) and isinstance(
                node.func, ast.Name) and node.func.id not in env \
                and node.func.id in ("iter", "reversed") and \
                len(node.args) == 1 and isinstance(
                    node.args[0], ast.Name):
            source_name = node.args[0].id
        if source_name is None:
            return None
        known, value = self._get_const(env, source_name)
        if not known or not isinstance(value, (dict, set)) \
                or not value:
            return None
        aliases = {source_name}
        for key in env:
            if key.startswith(self._CONST_PREFIX) and \
                    env[key] is value:
                aliases.add(key[len(self._CONST_PREFIX):])
        return aliases, value

    def _definite_size_mutation(
            self, stmts: list[ast.stmt], aliases: set[str],
            snapshot: Any, env: dict[str, Any]) -> bool:
        """A top-level statement in ``stmts`` definitely
        changes the size of the iterated dict/set on the first
        iteration, with no break/return/raise before it that
        could leave the loop first. Simulated on a copy:
        assigning an existing key / discarding an absent item
        changes nothing and stays live."""
        mutating = {
            "add", "discard", "remove", "clear", "pop",
            "popitem", "setdefault", "update",
            "intersection_update", "difference_update",
            "symmetric_difference_update", "__setitem__",
            "__delitem__"}

        def simulate(fn) -> bool:
            probe = self._copy_const(snapshot)
            before = len(probe)
            try:
                fn(probe)
            except Exception:
                return False
            return len(probe) != before

        def call_mutation(call: ast.Call) -> bool:
            func = call.func
            attr = None
            if isinstance(func, ast.Attribute) and isinstance(
                    func.value, ast.Name) and \
                    func.value.id in aliases:
                attr = func.attr
            else:
                known_func, func_value = self._const_value(
                    func, env)
                if known_func and isinstance(
                        func_value, _ConstBound) and \
                        func_value.source in aliases:
                    attr = func_value.attr
            if attr not in mutating:
                return False
            known_args, args, kwargs = self._const_call_args(
                call, env)
            if not known_args:
                return attr in ("clear", "popitem")
            return simulate(lambda probe: getattr(
                probe, attr)(
                    *[self._copy_const(arg) for arg in args],
                    **{key: self._copy_const(item)
                       for key, item in kwargs.items()}))

        def stmt_mutation(stmt: ast.stmt) -> bool:
            targets: list[ast.AST] = []
            if isinstance(stmt, ast.Assign):
                targets = list(stmt.targets)
                if isinstance(stmt.value, ast.Call) and \
                        call_mutation(stmt.value):
                    return True
            elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
                targets = [stmt.target]
                if isinstance(stmt, ast.AnnAssign) and \
                        isinstance(stmt.value, ast.Call) and \
                        call_mutation(stmt.value):
                    return True
            elif isinstance(stmt, ast.Delete):
                targets = list(stmt.targets)
            elif isinstance(stmt, ast.Expr) and isinstance(
                    stmt.value, ast.Call):
                return call_mutation(stmt.value)
            for target in targets:
                for child in ast.walk(target):
                    if not isinstance(child, ast.Subscript) \
                            or not isinstance(
                                child.value, ast.Name) \
                            or child.value.id not in aliases:
                        continue
                    known_slice, const_slice = \
                        self._const_value(child.slice, env)
                    if not known_slice:
                        continue
                    if isinstance(stmt, ast.Delete):
                        if simulate(lambda probe: probe.__delitem__(
                                const_slice)):
                            return True
                    elif isinstance(stmt, ast.AugAssign):
                        continue  # existing key: size unchanged
                    else:
                        value_node = stmt.value  # type: ignore[attr-defined]
                        known_val, const_val = \
                            self._const_value(value_node, env)
                        if known_val and simulate(
                                lambda probe: probe.__setitem__(
                                    const_slice,
                                    self._copy_const(const_val))):
                            return True
            return False

        for stmt in stmts:
            if isinstance(stmt, (ast.Break, ast.Return,
                                 ast.Raise)):
                return False
            if stmt_mutation(stmt):
                return True
            # A compound statement before the mutation could
            # break/return/raise out of the first iteration.
            if isinstance(stmt, (ast.If, ast.Try, ast.While,
                                 ast.For, ast.AsyncFor, ast.With,
                                 ast.AsyncWith, ast.Match)) or \
                    type(stmt).__name__ in ("TryStar",):
                if any(isinstance(child, (ast.Break, ast.Return))
                       for child in ast.walk(stmt)):
                    return False
        return False

    def _attr_target_item_raise(self, target: ast.AST,
                                env: dict[str, Any],
                                items: list[Any]) -> str | None:
        """Kind if binding any item to an attribute target
        provably raises (for c.__class__ in [D, 1]: the
        second binding raises before the loop can complete,
        however the first iteration went). Tuple targets map
        elementwise."""
        if isinstance(target, (ast.Tuple, ast.List)):
            for item in items:
                if not isinstance(item, (tuple, list)) or \
                        len(item) != len(target.elts):
                    continue
                for elt, sub in zip(target.elts, item):
                    kind = self._attr_target_item_raise(
                        elt, env, [sub])
                    if kind is not None:
                        return kind
            return None
        if not isinstance(target, ast.Attribute):
            return None
        known_obj, obj = self._const_value(target.value, env)
        if not known_obj:
            return None
        for item in items:
            if isinstance(obj, _ConstInstance):
                kind = self._instance_store_raise(
                    obj, target.attr, False, True, item)
            elif isinstance(obj, _ConstClass):
                kind = self._class_store_raise(
                    obj, target.attr, False, True, item)
            elif isinstance(obj, _ConstFunction):
                kind = self._function_store_raise(
                    obj, target.attr, False, True, item)
            elif isinstance(obj, _ConstExc):
                kind = self._exc_store_raise(
                    obj, target.attr, False, True, item)
            else:
                kind = self._generic_store_raise(
                    obj, target.attr, False, True, item)
            if kind is not None:
                return kind
        return None

    def _walk_For(self, node: ast.For,
                  env: dict[str, bool]) -> set[str]:
        if isinstance(node.iter, ast.Name) and self._is_poisoned(
                env, node.iter.id):
            self.opaque = True
        iter_exits = self.walk(node.iter, env)
        if "fall" not in iter_exits:
            return iter_exits  # iterating kwargs escapes (opaque)
        possible = iter_exits - {"fall"}
        if not isinstance(node.iter, (ast.List, ast.Tuple, ast.Set,
                                      ast.Dict, ast.ListComp,
                                      ast.SetComp, ast.DictComp)) \
                and not self._const_value(node.iter, env)[0]:
            self._record_raise("generic")  # iteration may raise
        if self._is_empty_iter(node.iter, env):
            # The body never runs and the target never binds;
            # only the else clause proves anything.
            return self.walk_block(node.orelse, env) | possible
        first_raise = self._lazy_first_raise(node.iter, env)
        if first_raise is None:
            known_first, first_value = self._const_value(
                node.iter, env)
            if known_first:
                first_raise = self._iter_raise_value(
                    first_value)
        if first_raise is not None:
            # First iteration raises before the body or else
            # clause can run: map(int, ["x"]).
            self._record_raise(first_raise)
            return possible | {f"raise:{first_raise}"}
        known_iter, iter_value = self._const_value(node.iter, env)
        iter_items: list[Any] | None = None
        items = self._iter_items(node.iter, env)
        if items is not None:
            iter_items = list(items)
            if iter_items:
                kind = self._unpack_raise(
                    node.target, iter_items[0])
                if kind is not None:
                    self._record_raise(kind)
                    return possible | {f"raise:{kind}"}
        elif known_iter and not self._defined_iter_unknown(
                iter_value):
            # A const non-iterable (for _ in 1) raises TypeError.
            # A defined __iter__/__getitem__ twin is never
            # simulated: its dummy may yield forever.
            try:
                iter(self._copy_const(iter_value))
            except TypeError:
                self._record_raise("TypeError")
                return possible | {"raise:TypeError"}
        pre = dict(env)
        if isinstance(node.iter, ast.Name):
            known_name, name_value = self._get_const(
                env, node.iter.id)
            if known_name and isinstance(name_value, _ConstIter):
                # Iteration consumes it; a later next() on the
                # same binding is unknown, never a replay.
                self._advance_marker(env, node.iter.id, None)
            elif known_name and isinstance(name_value, _ConstGen):
                self._set_gen_state(
                    env, name_value.token, (), True, True)
        body_env = dict(env)
        self._capture_attr_targets(
            node.target, body_env,
            bool(iter_items),
            iter_items[0] if iter_items else None)
        if iter_items:
            self._capture_subscript_target(
                node.target, True, iter_items[0])
        if not isinstance(node.target, ast.Name):
            # for d["a"] in ...: complex store, unproven value.
            self._clear_mutable_except_target(
                body_env, node.target)
        if iter_items and all(
                self._const_equal(item, iter_items[0])
                for item in iter_items):
            self._bind_const(body_env, node.target, iter_items[0])
        else:
            self._bind(body_env, node.target, False)
        target_exits = self.walk(node.target, body_env)
        if "fall" not in target_exits:
            # Binding the first item never completes: the body
            # is dead; the else clause runs only if the iterable
            # may be empty.
            if self._is_nonempty_iter(node.iter, env):
                return target_exits | possible
            else_env = dict(env)
            else_exits = self.walk_block(node.orelse, else_env)
            self._merge_branches(env, [pre, else_env])
            return else_exits | target_exits | possible
        possible |= target_exits - {"fall"}
        body_exits = self.walk_block(node.body, body_env)
        simulated = self._for_simulation(
            node, env, pre, body_env, iter_items, possible)
        if simulated is not None:
            return simulated
        if "break" not in body_exits:
            # No break path: the loop pulls every item, so a
            # definite later-pull raise (map/genexp/reversed
            # second element) kills else and following code.
            consumed_kind = self._consumed_iter_raise(
                node.iter, pre, None)
            if consumed_kind is not None:
                self._record_raise(consumed_kind)
                return (body_exits
                        - {"fall", "continue", "break"}) | {
                            f"raise:{consumed_kind}"} | possible
        if self._nonterminating_element(node.iter, env)[0]:
            # Iteration never exhausts: only break falls
            # through (else dead), return/raise propagate,
            # fall/continue loop forever.
            exits = body_exits - {"fall", "continue", "break"}
            if "break" in body_exits:
                exits.add("fall")
                self._merge_branches(env, [pre, body_env])
            else:
                self._record_raise("nonterminating")
                exits.add("raise:nonterminating")
            return exits | possible
        source = self._iter_source_container(node.iter, env)
        if source is not None and "break" not in body_exits \
                and body_exits & {"fall", "continue"} and \
                self._definite_size_mutation(
                    node.body, source[0], source[1], env):
            # Mutating a dict/set during iteration: the next
            # pull raises RuntimeError, so the else clause and
            # following code are dead (a body read before the
            # mutation already counted, truthfully).
            self._record_raise("RuntimeError")
            return (body_exits - {"fall", "continue", "break"}) \
                | {"raise:RuntimeError"} | possible
        if iter_items and len(iter_items) > 1 and \
                "break" not in body_exits and \
                body_exits & {"fall", "continue"} and not \
                self._body_rebinds(
                    node.body,
                    {child.id for child in ast.walk(node.target)
                     if isinstance(child, ast.Name)
                     and isinstance(child.ctx, ast.Load)},
                    pre):
            later_kind = self._attr_target_item_raise(
                node.target, pre, iter_items[1:])
            if later_kind is not None:
                # A later item binding provably raises: the
                # loop never completes, else and following
                # code are dead (a first-iteration body read
                # already counted, truthfully).
                self._record_raise(later_kind)
                return (body_exits
                        - {"fall", "continue", "break"}) | {
                            f"raise:{later_kind}"} | possible
        if self._is_nonempty_iter(node.iter, env) and \
                not (body_exits & {"fall", "continue"}):
            # The body runs at least once and never completes an
            # iteration, so the else clause is dead; only break
            # falls through.
            exits = body_exits - {"fall", "continue", "break"}
            if "break" in body_exits:
                exits.add("fall")
                self._merge_branches(env, [pre, body_env])
            return exits | possible
        else_env = self._merged_copy(pre, body_env)
        else_exits = self.walk_block(node.orelse, else_env)
        self._merge_branches(env, [pre, body_env, else_env])
        if iter_items and "break" not in body_exits \
                and body_exits & {"fall", "continue"}:
            # A completed loop leaves the last item bound:
            # for x in [True, False]: pass; if x: ... is dead.
            target_names = set(self._target_names(node.target))
            last = iter_items[-1]
            mutated = self._is_mutable_const(last) and any(
                isinstance(child, (ast.Call, ast.AugAssign,
                                   ast.Delete))
                or (isinstance(child, ast.Assign) and any(
                    not isinstance(t, ast.Name)
                    for t in child.targets))
                for stmt in (*node.body, *node.orelse)
                for child in ast.walk(stmt))
            if target_names and not mutated and not \
                    self._body_rebinds(node.body, target_names,
                                       pre) and not \
                    self._body_rebinds(node.orelse, target_names,
                                       pre):
                self._bind_const(env, node.target, last)
        exits = ((body_exits - {"fall", "continue"})
                 | else_exits) - {"break", "continue"}
        if "break" in body_exits or not node.orelse or \
                "fall" in else_exits:
            # Fall-through needs a break (skips else), no
            # else clause, or an else clause that completes:
            # for i in [1, 2]: pass / else: raise (or return)
            # never falls, however the body completes.
            exits.add("fall")
        return exits | possible

    _walk_AsyncFor = _walk_For

    def _walk_With(self, node: ast.With,
                   env: dict[str, bool]) -> set[str]:
        pre_with = dict(env)
        possible: set[str] = set()
        # (kind, exceptions, pre_kinds) per entered manager,
        # outermost first. kind: suppress / nullcontext /
        # unknown. exceptions: frozenset / None / "invalid" /
        # ("partial", frozenset). pre_kinds snapshots the
        # collector at entry so a raise from before an invalid
        # suppress was entered is not rewritten to TypeError.
        managers: list[tuple[str, Any, frozenset]] = []
        collector: set[str] = set()
        self._raise_stack.append(collector)
        try:
            exits = self._filter_suppressed_exits(
                self._walk_with_inner(
                    node, env, pre_with, possible, managers,
                    collector),
                managers)
        finally:
            self._raise_stack.pop()
        # A specific kind a known suppress matches never reaches
        # an enclosing handler, provided every manager is known
        # (an unknown __exit__ could raise something new).
        for kind in collector:
            if kind == "hard":
                self._record_raise("hard")
            elif kind in ("generic", "generic_base"):
                self._record_raise(kind)
            elif managers and all(
                    manager[0] in {"suppress", "nullcontext",
                                   "defined"}
                    for manager in managers) and any(
                    manager[0] == "suppress"
                    and self._suppress_spec_matches(
                        manager[1], kind)
                    for manager in managers):
                continue
            else:
                # An invalid/partial suppress rewrites a
                # non-matching kind to TypeError at __exit__.
                rewritten = False
                for manager in reversed(managers):
                    if manager[0] == "defined":
                        exit_raise, exit_return = manager[1]
                        if exit_raise is not None and \
                                kind not in manager[2]:
                            self._record_raise(exit_raise)
                            rewritten = True
                            break
                        if exit_return[0] and exit_return[1] \
                                and kind not in manager[2]:
                            rewritten = True
                            break
                        continue
                    if manager[0] != "suppress":
                        continue
                    exceptions = manager[1]
                    if exceptions == "invalid" or (
                            isinstance(exceptions, tuple)
                            and not self._suppress_matches(
                                exceptions[1], kind)):
                        if kind not in manager[2]:
                            self._record_raise("TypeError")
                            rewritten = True
                        else:
                            self._record_raise(kind)
                            self._record_raise("TypeError")
                            rewritten = True
                        break
                if not rewritten:
                    self._record_raise(kind)
        return exits

    def _suppress_matches(self, exceptions: frozenset,
                          kind: str) -> bool:
        if "BaseException" in exceptions:
            return True
        if kind in exceptions:
            return True
        if "Exception" in exceptions and kind in \
                self._EXCEPTION_SUBCLASSES:
            return True
        return any(kind in self._EXCEPTION_SUPERCLASSES.get(
            name, set()) for name in exceptions)

    def _suppress_spec_matches(self, exceptions: Any,
                               kind: str) -> bool:
        if isinstance(exceptions, frozenset):
            return self._suppress_matches(exceptions, kind)
        if isinstance(exceptions, tuple):
            return self._suppress_matches(exceptions[1], kind)
        return False

    def _managers_may_suppress(
            self, managers: list[tuple[str, Any, frozenset]],
            raise_exits: set[str]) -> bool:
        """Could an entered manager suppress a raise exit?
        An invalid suppress never suppresses: its __exit__
        isinstance check raises TypeError instead."""
        kinds = {exit_kind.split(":", 1)[1]
                 if ":" in exit_kind else "generic"
                 for exit_kind in raise_exits}
        if not kinds:
            return False
        for manager_kind, exceptions, _pre in reversed(managers):
            if manager_kind == "nullcontext":
                continue
            if manager_kind == "defined":
                exit_raise, exit_return = exceptions
                if exit_raise is not None:
                    continue
                if exit_return[0]:
                    if exit_return[1]:
                        return True
                    continue
                return True
            if manager_kind == "unknown":
                return True
            if exceptions is None:
                return True
            if exceptions == "invalid":
                continue
            if any(kind in ("generic", "generic_base")
                   or self._suppress_spec_matches(exceptions, kind)
                   for kind in kinds):
                return True
        return False

    def _filter_suppressed_exits(
            self, exits: set[str],
            managers: list[tuple[str, Any, frozenset]],
            ) -> set[str]:
        """Drop specific raise exits a known suppress provably
        catches (all managers known), so an enclosing handler
        for that kind is dead. An invalid/partial suppress
        rewrites a non-matching kind to TypeError (unless the
        kind was already possible before it was entered).
        Generic/unknown kinds stay."""
        if not managers or not all(
                manager[0] in {"suppress", "nullcontext",
                               "defined"}
                for manager in managers):
            return exits
        result = set()
        for exit_kind in exits:
            if self._is_raise_exit(exit_kind) and ":" in exit_kind:
                kind = exit_kind.split(":", 1)[1]
                current = kind
                suppressed = False
                for manager_kind, exceptions, pre in reversed(
                        managers):
                    if manager_kind == "defined":
                        exit_raise, exit_return = exceptions
                        if exit_raise is not None:
                            if kind in pre and \
                                    current == kind:
                                break
                            current = exit_raise
                            continue
                        if exit_return[0] and exit_return[1]:
                            suppressed = True
                            break
                        continue
                    if manager_kind != "suppress":
                        continue
                    if self._suppress_spec_matches(
                            exceptions, current):
                        suppressed = True
                        break
                    if exceptions == "invalid" or isinstance(
                            exceptions, tuple):
                        if kind in pre and current == kind:
                            break  # may predate this manager
                        current = "TypeError"
                if suppressed:
                    continue
                result.add(f"raise:{current}")
                continue
            result.add(exit_kind)
        return result

    def _walk_with_inner(
            self, node: ast.With, env: dict[str, bool],
            pre_with: dict[str, bool], possible: set[str],
            managers: list[tuple[str, Any, frozenset]],
            collector: set[str] | None = None,
            ) -> set[str]:
        is_async = isinstance(node, ast.AsyncWith)
        for item in node.items:
            known_context, context_value = self._const_value(
                item.context_expr, env)
            context_exits = self.walk(item.context_expr, env)
            possible |= context_exits - {"fall"}
            if "fall" not in context_exits:
                # Earlier managers' __exit__ may suppress a raise
                # (incl. SystemExit), never a hard exit; a known
                # suppress only if it can match the kind.
                exits = set(possible)
                if managers and self._managers_may_suppress(
                        managers,
                        self._raise_kinds(context_exits)):
                    exits.add("fall")
                return exits
            manager_kind = "unknown"
            exceptions: Any = None
            enter_value: tuple[bool, Any] = (False, None)
            if known_context and isinstance(
                    context_value, _ConstContext):
                manager_kind = context_value.kind
                exceptions = context_value.exceptions
                if manager_kind == "suppress":
                    enter_value = (True, None)
                else:
                    enter_value = (True, context_value.value)
            elif known_context and isinstance(
                    context_value, (_ConstInstance,
                                    _ConstClass)):
                # Defined-class context manager: __exit__ is
                # looked up first, then __enter__; missing
                # either, or a raising enter, kills the body.
                # A raising __exit__ / suppressing return is
                # applied after the body below.
                cls_marker = context_value.cls if isinstance(
                    context_value, _ConstInstance) else \
                    context_value.metaclass
                enter_name = "__aenter__" if is_async \
                    else "__enter__"
                exit_name = "__aexit__" if is_async \
                    else "__exit__"
                if isinstance(cls_marker, _ConstClass):
                    ewhere, exit_method = self._method_lookup(
                        cls_marker, exit_name)
                    nwhere, enter_method = \
                        self._method_lookup(
                            cls_marker, enter_name)
                else:
                    ewhere = nwhere = "missing"
                    exit_method = enter_method = None
                entry_kind = None
                exit_raise = None
                exit_return: tuple[bool, Any] = (False, None)
                if ewhere == "missing" or nwhere == "missing":
                    entry_kind = "TypeError"
                elif ewhere == "method" and \
                        nwhere == "method":
                    entry_kind = self._function_call_raise(
                        enter_method, 0, set(), bound_args=1)
                    if entry_kind is None:
                        known_enter, enter_result = \
                            self._function_call_result(
                                enter_method, [context_value])
                        if known_enter:
                            enter_value = (True, enter_result)
                    exit_raise = \
                        self._function_call_raise(
                            exit_method, 3, set(),
                            bound_args=1)
                    if exit_raise is None:
                        exit_return = \
                            self._function_call_result(
                                exit_method,
                                [context_value, None, None,
                                 None])
                    manager_kind = "defined"
                    exceptions = (exit_raise, exit_return)
                else:
                    # Unknown protocol on a defined class:
                    # unproven, never clean.
                    self.opaque = True
                    manager_kind = "unknown"
                if entry_kind is not None:
                    self._record_raise(entry_kind)
                    exits = set(possible) | {
                        f"raise:{entry_kind}"}
                    if managers and \
                            self._managers_may_suppress(
                                managers,
                                {f"raise:{entry_kind}"}):
                        exits.add("fall")
                        self._merge_branches(
                            env, [pre_with, dict(env)])
                    return exits
            elif known_context:
                # A const with no __enter__ (1, None, [], "x",
                # an iterator): entering it deterministically
                # raises TypeError and the body is dead.
                self._record_raise("TypeError")
                exits = set(possible) | {"raise:TypeError"}
                if managers and self._managers_may_suppress(
                        managers, {"raise:TypeError"}):
                    exits.add("fall")
                    self._merge_branches(
                        env, [pre_with, dict(env)])
                return exits
            elif isinstance(item.context_expr, ast.Call):
                ref = self._suppress_ref(
                    item.context_expr.func, env)
                if ref is not None:
                    manager_kind = ref
                    if ref == "suppress":
                        exceptions = self._suppress_exceptions(
                            item.context_expr.args, env)
                        enter_value = (True, None)
            if is_async and manager_kind in {
                    "suppress", "nullcontext"}:
                # Sync-only managers have no __aenter__.
                self._record_raise("TypeError")
                exits = set(possible) | {"raise:TypeError"}
                if managers and self._managers_may_suppress(
                        managers, {"raise:TypeError"}):
                    exits.add("fall")
                    self._merge_branches(
                        env, [pre_with, dict(env)])
                return exits
            if manager_kind == "unknown":
                self._record_raise("generic")  # __enter__ may raise
            managers.append((manager_kind, exceptions,
                             frozenset(collector or ())))
            if item.optional_vars is not None:
                self._capture_attr_targets(
                    item.optional_vars, env,
                    enter_value[0], enter_value[1])
                self._capture_subscript_target(
                    item.optional_vars, enter_value[0],
                    enter_value[1])
                if enter_value[0]:
                    kind = self._unpack_raise(
                        item.optional_vars, enter_value[1]) \
                        if isinstance(item.optional_vars,
                                      (ast.Tuple, ast.List)) \
                        else None
                    if kind is not None:
                        self._record_raise(kind)
                        exits = set(possible) | {f"raise:{kind}"}
                        if self._managers_may_suppress(
                                managers, {f"raise:{kind}"}):
                            exits.add("fall")
                            self._merge_branches(
                                env, [pre_with, dict(env)])
                        return exits
                    self._bind_const(
                        env, item.optional_vars, enter_value[1])
                else:
                    self._bind(env, item.optional_vars, False)
                target_exits = self.walk(item.optional_vars, env)
                possible |= target_exits - {"fall"}
                if "fall" not in target_exits:
                    exits = set(possible)
                    if self._managers_may_suppress(
                            managers,
                            self._raise_kinds(target_exits)):
                        exits.add("fall")
                    return exits
        exits = self.walk_block(node.body, env) | possible
        # Defined __exit__ hooks run innermost-first: a
        # raising exit replaces every non-hard exit, a
        # truthy return suppresses a body raise, an unknown
        # return may suppress it.
        for manager_kind, exceptions, _pre in reversed(
                managers):
            if manager_kind != "defined":
                continue
            exit_raise, exit_return = exceptions
            if exit_raise is not None:
                if exits - {"hard_exit"}:
                    self._record_raise(exit_raise)
                exits = {e for e in exits
                         if e == "hard_exit"} | \
                    ({f"raise:{exit_raise}"}
                     if exits - {"hard_exit"} else set())
            elif exit_return[0] and exit_return[1]:
                if self._raise_kinds(exits):
                    exits = (exits -
                             self._raise_kinds(exits)) | {"fall"}
            elif not exit_return[0]:
                if self._raise_kinds(exits):
                    exits = exits | {"fall"}
                    self._merge_branches(
                        env, [pre_with, dict(env)])
        raise_exits = self._raise_kinds(exits)
        if raise_exits and self._managers_may_suppress(
                managers, raise_exits):
            # __exit__ may suppress the exception and fall
            # through; it can never suppress return/break/
            # continue or a hard exit. A known suppress that
            # cannot match the provable kind adds no fall:
            # ``with suppress(ValueError): 1 / 0`` never falls.
            # Bindings made before the raise may or may not
            # have happened on that path.
            exits = exits | {"fall"}
            self._merge_branches(env, [pre_with, dict(env)])
        return exits

    _walk_AsyncWith = _walk_With


    #: Known superclass -> subclasses, for handler matching.
    _EXCEPTION_SUPERCLASSES = {
        "LookupError": {"KeyError", "IndexError"},
        "ArithmeticError": {"ZeroDivisionError", "OverflowError",
                            "FloatingPointError"},
        "OSError": {"FileNotFoundError", "PermissionError",
                    "TimeoutError", "ConnectionError",
                    "IsADirectoryError", "NotADirectoryError",
                    "FileExistsError", "BlockingIOError",
                    "InterruptedError", "ChildProcessError",
                    "ProcessLookupError"},
        "ImportError": {"ModuleNotFoundError"},
        "NameError": {"UnboundLocalError"},
        "RuntimeError": {"RecursionError", "NotImplementedError"},
        "SyntaxError": {"IndentationError", "TabError"},
        "ValueError": {"UnicodeError", "UnicodeDecodeError",
                       "UnicodeEncodeError"},
        "ConnectionError": {"BrokenPipeError",
                            "ConnectionAbortedError",
                            "ConnectionRefusedError",
                            "ConnectionResetError"},
    }

    def _handler_names(self, handler_type: ast.AST | None,
                       env: dict[str, bool]) -> set[str] | None:
        """Exception names a handler provably matches, or None
        for an unknown type expression. Bare handler: empty set
        is distinguished by the caller via ``handler.type``."""
        if handler_type is None:
            return set()
        if isinstance(handler_type, ast.Name) \
                and handler_type.id not in env:
            return {handler_type.id}
        known, value = self._const_value(handler_type, env)
        if known and isinstance(value, type):
            return {value.__name__}
        if isinstance(handler_type, ast.Attribute):
            return {handler_type.attr}
        if isinstance(handler_type, ast.BinOp) and isinstance(
                handler_type.op, ast.BitOr):
            left = self._handler_names(handler_type.left, env)
            right = self._handler_names(handler_type.right, env)
            if left is None or right is None:
                return None
            return left | right
        if isinstance(handler_type, ast.Tuple):
            names: set[str] = set()
            for elt in handler_type.elts:
                sub = self._handler_names(elt, env)
                if sub is None:
                    return None
                names |= sub
            return names
        return None

    def _handler_type_invalid(self, handler_type: ast.AST,
                              env: dict[str, bool]) -> bool:
        """Provably not an exception class (or tuple of them):
        ``except 1:``, ``except (ValueError, 1):`` (the tuple
        is validated whole, even when an earlier element would
        match), ``except "x":``, a const bound to a non-type.
        Matching then raises TypeError and the handler body —
        and following code — is dead."""
        if isinstance(handler_type, ast.Tuple):
            return any(
                isinstance(elt, ast.Tuple)
                or self._handler_type_invalid(elt, env)
                for elt in handler_type.elts)
        if isinstance(handler_type, ast.BinOp) and isinstance(
                handler_type.op, ast.BitOr):
            return self._handler_type_invalid(
                handler_type.left, env) or \
                self._handler_type_invalid(handler_type.right, env)
        known, value = self._type_ref(handler_type, env)
        if known:
            return not (isinstance(value, type) and issubclass(
                value, BaseException))
        return False

    def _handler_may_catch(self, names: set[str] | None,
                           bare: bool,
                           remaining: set[str]) -> bool:
        if bare or names is None:
            return bool(remaining)
        for name in names:
            if name == "BaseException":
                return bool(remaining)
            if name == "Exception":
                if "generic" in remaining or remaining & \
                        self._EXCEPTION_SUBCLASSES:
                    return True
                continue
            if "generic" in remaining:
                return True
            if name in remaining:
                return True
            if remaining & self._EXCEPTION_SUPERCLASSES.get(
                    name, set()):
                return True
            if "generic_base" in remaining and name in \
                    self._BASE_ONLY_EXCEPTIONS:
                return True
        return False

    def _handler_remaining(self, names: set[str] | None,
                           bare: bool,
                           remaining: set[str]) -> set[str]:
        """Possible-raise kinds still uncaught after a handler."""
        if bare or (names is not None
                    and "BaseException" in names):
            return set()
        if names is None:
            return set(remaining)
        result = set(remaining)
        for name in names:
            if name == "Exception":
                result -= self._EXCEPTION_SUBCLASSES
                if "generic" in result:
                    result.discard("generic")
                    result.add("generic_base")
                continue
            result.discard(name)
            result -= self._EXCEPTION_SUPERCLASSES.get(name, set())
        return result

    def _exception_leaf_names(
            self, value: Any) -> tuple[str, frozenset] | None:
        """(primary name, all ancestor names) for a provable
        exception instance const, else None."""
        if isinstance(value, _ConstExc):
            exc_type = self._builtin_types().get(value.name)
            names = {value.name}
            if isinstance(exc_type, type):
                names.update(cls.__name__
                             for cls in exc_type.__mro__)
            return value.name, frozenset(names)
        if isinstance(value, BaseException):
            return type(value).__name__, frozenset(
                cls.__name__ for cls in type(value).__mro__)
        if isinstance(value, _ConstInstance):
            cls = value.cls
            if isinstance(cls, type) and issubclass(
                    cls, BaseException):
                return cls.__name__, frozenset(
                    item.__name__ for item in cls.__mro__)
            if isinstance(cls, _ConstClass):
                real = self._real_class(cls)
                if real is not None and issubclass(
                        real, BaseException):
                    return cls.name, frozenset(
                        {cls.name} | {
                            item.__name__
                            for item in real.__mro__})
                # Defined exception subclass of a builtin or
                # defined base, twin unproven.
                names = {cls.name}
                stack = [cls]
                seen: set[int] = set()
                is_exception = False
                while stack:
                    current = stack.pop()
                    if id(current) in seen:
                        continue
                    seen.add(id(current))
                    names.add(current.name)
                    for base in current.bases:
                        if isinstance(base, _ConstClass):
                            stack.append(base)
                        elif isinstance(base, type):
                            names.update(
                                item.__name__
                                for item in base.__mro__)
                            if issubclass(base, BaseException):
                                is_exception = True
                if is_exception:
                    return cls.name, frozenset(names)
            return None
        return None

    def _group_leaves(
            self, body: list[ast.stmt],
            env: dict[str, bool],
            ) -> list[tuple[str, frozenset]] | None:
        """Leaf exceptions of every provable group raise in a
        TryStar body, or None when any raise is not a provable
        ExceptionGroup/BaseExceptionGroup construction (the
        generic handler model then owns it). Nested scopes
        and nested try bodies are not scanned."""
        raises: list[ast.Raise] = []
        def scan(stmts: list[ast.stmt]) -> None:
            for stmt in stmts:
                if isinstance(stmt, ast.Raise):
                    raises.append(stmt)
                elif isinstance(stmt, (ast.If, ast.For,
                                       ast.While, ast.With,
                                       ast.AsyncFor,
                                       ast.AsyncWith)):
                    scan(stmt.body)
                    scan(getattr(stmt, "orelse", []))
                elif isinstance(stmt, ast.Match):
                    for case in stmt.cases:
                        scan(case.body)
        scan(body)
        if not raises:
            return None
        leaves: list[tuple[str, frozenset]] = []
        def item_leaves(node: ast.AST) -> bool:
            known, value = self._const_value(node, env)
            if known and isinstance(value, _ConstExc) and \
                    value.name in {"ExceptionGroup",
                                   "BaseExceptionGroup"}:
                if value.args is None or len(value.args) != 2:
                    return False
                seq = value.args[1]
                if not isinstance(seq, (list, tuple)):
                    return False
                for item in seq:
                    leaf = self._exception_leaf_names(item)
                    if leaf is None:
                        # Nested group instance const.
                        if isinstance(item, _ConstExc) and \
                                item.name in {
                                    "ExceptionGroup",
                                    "BaseExceptionGroup"} and \
                                item.args is not None and \
                                len(item.args) == 2 and \
                                isinstance(item.args[1],
                                           (list, tuple)):
                            for sub in item.args[1]:
                                sub_leaf = \
                                    self._exception_leaf_names(
                                        sub)
                                if sub_leaf is None:
                                    return False
                                leaves.append(sub_leaf)
                            continue
                        return False
                    leaves.append(leaf)
                return True
            if isinstance(node, ast.Call) and len(node.args) == 2 \
                    and not node.keywords:
                known_func, func_value = self._const_value(
                    node.func, env)
                is_group = func_value in (
                    ExceptionGroup, BaseExceptionGroup) or (
                        isinstance(node.func, ast.Name)
                        and node.func.id not in env
                        and node.func.id in {
                            "ExceptionGroup",
                            "BaseExceptionGroup"}) or (
                        isinstance(func_value, _ConstClass)
                        and self._real_class(func_value)
                        is not None
                        and issubclass(
                            self._real_class(func_value),  # type: ignore[arg-type]
                            BaseExceptionGroup))
                if is_group:
                    seq_node = node.args[1]
                    if isinstance(seq_node, (ast.List,
                                             ast.Tuple)):
                        return all(item_leaves(elt)
                                   for elt in seq_node.elts)
                    items = self._iter_items(seq_node, env)
                    if items is None:
                        return False
                    for item in items:
                        leaf = self._exception_leaf_names(item)
                        if leaf is None:
                            return False
                        leaves.append(leaf)
                    return True
            if known:
                leaf = self._exception_leaf_names(value)
                if leaf is not None and leaf[0] not in {
                        "ExceptionGroup", "BaseExceptionGroup"}:
                    leaves.append(leaf)
                    return True
            return False
        for raise_node in raises:
            if raise_node.exc is None:
                return None
            before = len(leaves)
            if not item_leaves(raise_node.exc):
                return None
            if len(leaves) == before:
                return None
        return leaves or None

    def _walk_Try(self, node: ast.Try,
                  env: dict[str, bool]) -> set[str]:
        pre = dict(env)
        body_env = dict(env)
        # Collect every exception kind the reachable body may
        # raise while walking it: a handler after a provably
        # safe body (``try: x = 1``) is dead, and a handler that
        # cannot catch the provable kind (``except Exception``
        # after ``sys.exit()``) is dead too.
        collector: set[str] = set()
        self._raise_stack.append(collector)
        try:
            body_exits = self.walk_block(node.body, body_env)
        finally:
            self._raise_stack.pop()
        exits: set[str] = set()
        falling: list[dict[str, bool]] = []
        all_paths = [pre, body_env]
        # Return/break/continue/hard-exit bypass else/handlers.
        exits |= body_exits & {"return", "break", "continue",
                               "hard_exit"}
        remaining = {kind for kind in collector if kind != "hard"}
        # A provable raise exit with no collector entry (should
        # not happen) still counts as possible.
        for exit_kind in self._raise_kinds(body_exits):
            remaining.add(exit_kind.split(":", 1)[1]
                          if ":" in exit_kind else "generic")
        # except* matching is leaf-wise: a handler catches the
        # leaves it matches and the remainder re-raises as a
        # group. Model the leaves directly when every raise
        # in the body is a provable group construction.
        group_leaves = None
        if isinstance(node, ast.TryStar) and remaining <= {
                "generic", "ExceptionGroup",
                "BaseExceptionGroup"}:
            group_leaves = self._group_leaves(node.body, env)
            if group_leaves is not None:
                remaining = {leaf[0] for leaf in group_leaves}
        for handler in node.handlers:
            if not remaining:
                break  # no exception can reach this handler
            handler_env = self._merged_copy(pre, body_env)
            if handler.type is not None:
                consumed_before = set(self.consumed)
                opaque_before = self.opaque
                type_exits = self.walk(handler.type, handler_env)
                if self.consumed != consumed_before or \
                        self.opaque != opaque_before:
                    # Matching depends on the evaluated type
                    # object, which analysis cannot prove.
                    self.opaque = True
                if "fall" not in type_exits:
                    exits |= type_exits
                    break  # type evaluation never completes
                exits |= type_exits - {"fall"}
                if self._handler_type_invalid(handler.type, env):
                    # Matching raises TypeError, replacing the
                    # original exception; sibling handlers do
                    # not catch it, finally still runs.
                    exits.add("raise:TypeError")
                    remaining = {"TypeError"}
                    break
            names = self._handler_names(handler.type, env)
            bare = handler.type is None
            remaining_before = set(remaining)
            if group_leaves is not None:
                def _leaf_matches(
                        leaf: tuple[str, frozenset]) -> bool:
                    if bare or names is None:
                        return True
                    return any(
                        name == "BaseException"
                        or name in leaf[1]
                        for name in names)
                may_catch = any(
                    _leaf_matches(leaf) for leaf in group_leaves)
                if names is not None and not bare:
                    group_leaves = [
                        leaf for leaf in group_leaves
                        if not _leaf_matches(leaf)]
                elif bare:
                    group_leaves = []
                remaining = {leaf[0] for leaf in group_leaves}
            else:
                may_catch = self._handler_may_catch(
                    names, bare, remaining)
                remaining = self._handler_remaining(
                    names, bare, remaining)
            if not may_catch:
                continue  # handler body is dead code
            if handler.name:
                # A body that provably raises exactly one kind
                # binds e to that exact exception type, so
                # type(e) is TypeError folds dead. except* binds
                # an ExceptionGroup.
                exc_value = None
                if isinstance(node, ast.TryStar):
                    exc_value = _ConstExc("ExceptionGroup", raised=True)
                elif len(remaining_before) == 1:
                    kind = next(iter(remaining_before))
                    if kind in self._builtin_types() and (
                            bare or (names is not None and (
                                kind in names
                                or "Exception" in names
                                or "BaseException" in names
                                or any(kind in self
                                       ._EXCEPTION_SUPERCLASSES
                                       .get(name, set())
                                       for name in names)))):
                        # Capture the provable args of the
                        # single raise that reaches here:
                        # raise ValueError(len) binds e.args
                        # to (len,), so e.args[0] folds.
                        raise_args = None
                        raises = [
                            child for child in ast.walk(
                                ast.Module(body=node.body,
                                           type_ignores=[]))
                            if isinstance(child, ast.Raise)
                            and isinstance(child.exc, ast.Call)
                            and isinstance(child.exc.func,
                                           ast.Name)
                            and child.exc.func.id == kind
                            and not child.exc.keywords]
                        if len(raises) == 1:
                            known_ra, ra, _rk = \
                                self._const_call_args(
                                    raises[0].exc, env)
                            if known_ra:
                                raise_args = tuple(ra)
                        exc_value = _ConstExc(kind, raise_args, raised=True)
                if exc_value is not None:
                    self._bind_const(
                        handler_env,
                        ast.Name(id=handler.name, ctx=ast.Store()),
                        exc_value)
                else:
                    self._set_env(handler_env, handler.name, False)
                self.seen_bound.add(handler.name)
            handler_exits = self.walk_block(handler.body,
                                            handler_env)
            if handler.name:
                # except ... as e deletes e at block exit, even
                # if e was rebound inside or bound before.
                self._mark_unbound(handler_env, handler.name)
            if group_leaves:
                # Partial except* match: completing the handler
                # re-raises the remainder (or passes it to the
                # next handler); it never falls through.
                handler_exits = handler_exits - {"fall"}
            exits |= handler_exits
            all_paths.append(handler_env)
            if "fall" in handler_exits:
                falling.append(handler_env)
        # Uncaught possible raises propagate. An except*
        # remainder re-raises as one group, not leaf kinds.
        if group_leaves:
            group_kind = "BaseExceptionGroup" if any(
                "Exception" not in leaf[1]
                for leaf in group_leaves) else "ExceptionGroup"
            exits.add(f"raise:{group_kind}")
            remaining = set()
        for kind in remaining:
            if kind in ("generic", "generic_base"):
                exits.add("raise")
            elif kind in self._EXCEPTION_SUBCLASSES or kind in \
                    self._BASE_ONLY_EXCEPTIONS:
                exits.add(f"raise:{kind}")
            else:
                exits.add("raise")
        if "fall" in body_exits:
            # Else runs only when the body completes normally —
            # never after return/raise/break/continue/termination.
            if node.orelse:
                else_env = dict(body_env)
                else_exits = self.walk_block(node.orelse, else_env)
                exits |= else_exits
                all_paths.append(else_env)
                if "fall" in else_exits:
                    falling.append(else_env)
            else:
                exits.add("fall")
                falling.append(body_env)
        if node.finalbody:
            # Finally runs on every path except a hard exit, and
            # not at all if the body can never exit or raise
            # (``try: while True: pass`` + finally is dead).
            finally_may_run = bool(
                (exits - {"hard_exit"})
                or (collector - {"hard"})
                or falling)
            if finally_may_run:
                self._merge_branches(env, all_paths)
                finally_exits = self.walk_block(node.finalbody,
                                                env)
                if "fall" not in finally_exits:
                    # Finally's exit replaces pending exits,
                    # except a hard-exit path that bypassed it.
                    exits = finally_exits | (
                        {"hard_exit"} if "hard_exit" in exits
                        or "hard" in collector else set())
                else:
                    exits |= finally_exits - {"fall"}
                    if falling:
                        self._merge_branches(
                            env, [dict(env), *falling])
            # else: finally is dead; exits stand (possibly empty)
        elif falling:
            self._merge_branches(env, falling)
        # Report uncaught kinds to an enclosing try collector.
        # A finally return/raise that replaced pending exits is
        # already reflected in ``exits``, so suppressed kinds
        # are not resurrected.
        for exit_kind in exits:
            if exit_kind == "hard_exit":
                self._record_raise("hard")
            elif exit_kind == "raise":
                self._record_raise("generic")
            elif self._is_raise_exit(exit_kind):
                self._record_raise(exit_kind.split(":", 1)[1])
        return exits

    _walk_TryStar = _walk_Try

    def _walk_Delete(self, node: ast.Delete,
                     env: dict[str, bool]) -> set[str]:
        exits: set[str] = {"fall"}
        for target in node.targets:
            target_exits = self._walk_delete_target(target, env)
            exits = (exits - {"fall"}) | target_exits
            if "fall" not in target_exits:
                return exits
        return exits

    def _walk_delete_target(self, target: ast.AST,
                            env: dict[str, bool]) -> set[str]:
        if isinstance(target, ast.Name):
            # del x unbinds a function local: a later load
            # raises (del eval does NOT restore the builtin in
            # function scope). A global/class-scope del falls
            # back to globals/builtins, so it only unshadows.
            if self._is_unbound(env, target.id):
                kind = "UnboundLocalError" if (
                    self.scope == "function"
                    and target.id in self.local_names
                    and target.id not in self.global_names) \
                    else "NameError"
                self._record_raise(kind)
                return {f"raise:{kind}"}
            was_bound = target.id in env
            self._rebound_names[target.id] = "deleted"
            never_seen = target.id not in self.seen_bound
            self.seen_bound.add(target.id)
            if self.scope == "function" \
                    and target.id in self.global_names:
                # global x; del x removes the module binding:
                # a later load raises unless a builtin shares
                # the name, and the del itself raises when the
                # module never defined it.
                if self.module_globals is not None \
                        and target.id not in self.module_globals \
                        and not was_bound:
                    self._record_raise("NameError")
                    return {"raise:NameError"}
                if self.known_globals is not None \
                        and target.id not in (
                            self.known_globals
                            - (self.module_globals or set())):
                    self._mark_unbound(env, target.id)
                else:
                    self._pop_env(env, target.id)
            elif was_bound and self.scope == "function":
                self._mark_unbound(env, target.id)
            elif was_bound and self.scope == "class" \
                    and self.known_globals is not None \
                    and target.id not in self.known_globals:
                # Class-body del with no global fallback: a
                # later class-body load provably raises.
                self._mark_unbound(env, target.id)
            else:
                self._pop_env(env, target.id)
            if not was_bound and self.scope == "function" \
                    and target.id in self.local_names \
                    and target.id not in self.global_names \
                    and never_seen:
                self._record_raise("UnboundLocalError")
                return {"raise:UnboundLocalError"}
            if not was_bound:
                self._record_raise("generic")  # may be unbound
            return {"fall"}
        if isinstance(target, (ast.Tuple, ast.List)):
            exits: set[str] = {"fall"}
            for elt in target.elts:
                elt_exits = self._walk_delete_target(elt, env)
                exits = (exits - {"fall"}) | elt_exits
                if "fall" not in elt_exits:
                    return exits
            return exits
        # del kwargs["x"] is not consumption; its slice may read.
        if isinstance(target, ast.Subscript) and self._alias_expr(
                env, target.value) and isinstance(
                target.slice, ast.Constant) and isinstance(
                target.slice.value, str) \
                and self.declared_keys is not None \
                and target.slice.value not in self.declared_keys:
            self._record_raise("KeyError")
            return {"raise:KeyError"}
        exits = self.walk(target, env)
        if "fall" in exits:
            self._record_raise("generic")  # delete may raise
            updated = False
            if isinstance(target, ast.Subscript) \
                    and isinstance(target.value, ast.Name):
                known_obj, obj_value = self._get_const(
                    env, target.value.id)
                known_slice, const_slice = self._const_value(
                    target.slice, env)
                if known_obj and known_slice and isinstance(
                        obj_value, (dict, list, bytearray)):
                    mutated = self._copy_const(obj_value)
                    try:
                        del mutated[const_slice]
                    except Exception:
                        pass
                    else:
                        self._clear_mutable_consts(env)
                        env[target.value.id] = False
                        self._set_const(
                            env, target.value.id, mutated)
                        self._note_tracked_mutation(
                            env, target.value.id, obj_value,
                            mutated)
                        updated = True
            if not updated and isinstance(
                    target, ast.Attribute):
                updated = self._attr_store_update(
                    env, target, False, None, delete=True)
            if not updated:
                self._clear_mutable_consts(env)
        return exits

    def _walk_Global(self, node: ast.Global,
                     env: dict[str, bool]) -> None:
        for name in node.names:
            # Not a local alias, and not a proven shadow either:
            # a global eval may be the builtin.
            self._pop_env(env, name)

    _walk_Nonlocal = _walk_Global

    def _walk_Import(self, node: ast.Import,
                     env: dict[str, bool]) -> None:
        self._record_raise("generic")  # import may fail
        for alias in node.names:
            bound = (alias.asname or alias.name).split(".")[0]
            top = alias.name.split(".")[0]
            # Keep tracked module names out of env so sys.exit /
            # os._exit / builtins.eval still read as tracked,
            # under any alias.
            if top == "sys":
                self.sys_modules.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif top == "os":
                self.os_modules.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif top == "builtins":
                self.builtin_modules.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif top == "contextlib":
                self.contextlib_modules.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            else:
                self._set_env(env, bound, False)
                self.seen_bound.add(bound)

    def _walk_ImportFrom(self, node: ast.ImportFrom,
                         env: dict[str, bool]) -> None:
        self._record_raise("generic")  # import may fail
        for alias in node.names:
            if alias.name == "*":
                # Unknown names may bind anything, including a
                # shadow of exit/eval/kwargs-adjacent names.
                self.opaque = True
                continue
            bound = alias.asname or alias.name
            if node.module == "builtins" \
                    and alias.name in self.escape_names:
                self.escape_names.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif node.module == "builtins" \
                    and alias.name in self._TERMINATION_BUILTINS:
                self.termination_names.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif node.module == "sys" \
                    and alias.name in self._SYS_TERMINATION:
                self.termination_names.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif node.module == "contextlib" \
                    and alias.name in {"suppress", "nullcontext"}:
                target_set = self.suppress_names \
                    if alias.name == "suppress" \
                    else self.nullcontext_names
                target_set.add(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            elif node.module == "os" \
                    and alias.name in self._OS_TERMINATION:
                self.hard_names.add(bound)
                self.termination_names.discard(bound)
                self._pop_env(env, bound)
                self.seen_bound.add(bound)
            else:
                self._set_env(env, bound, False)
                self.seen_bound.add(bound)

    def _walk_pattern(self, pattern: ast.AST,
                      env: dict[str, bool]) -> set[str]:
        """Walk the expressions a match pattern evaluates."""
        exits: set[str] = {"fall"}
        children: list[ast.AST] = []
        if isinstance(pattern, ast.MatchValue):
            children = [pattern.value]
        elif isinstance(pattern, ast.MatchMapping):
            children = list(pattern.keys)
        elif isinstance(pattern, ast.MatchClass):
            children = [pattern.cls]
        for child in children:
            child_exits = self.walk(child, env)
            exits = (exits - {"fall"}) | child_exits
            if "fall" not in child_exits:
                return exits
        subs: list[ast.AST] = []
        if isinstance(pattern, (ast.MatchMapping,
                                ast.MatchSequence, ast.MatchOr)):
            subs = list(pattern.patterns)
        elif isinstance(pattern, ast.MatchClass):
            subs = [*pattern.patterns, *pattern.kwd_patterns]
        elif isinstance(pattern, ast.MatchAs) \
                and pattern.pattern is not None:
            subs = [pattern.pattern]
        for sub in subs:
            sub_exits = self._walk_pattern(sub, env)
            exits = (exits - {"fall"}) | sub_exits
            if "fall" not in sub_exits:
                return exits
        return exits

    def _bind_pattern_consts(self, pattern: ast.AST, value: Any,
                             env: dict[str, Any]) -> None:
        if isinstance(pattern, ast.MatchAs):
            if pattern.pattern is not None:
                self._bind_pattern_consts(pattern.pattern, value, env)
            if pattern.name:
                self._bind_const(
                    env, ast.Name(id=pattern.name, ctx=ast.Store()),
                    value)
            return
        if isinstance(pattern, ast.MatchSequence) and \
                self._match_subject_items(
                    value, "sequence") is not None:
            value = self._match_subject_items(
                value, "sequence")
            stars = [i for i, sub in enumerate(pattern.patterns)
                     if isinstance(sub, ast.MatchStar)]
            if not stars:
                if len(pattern.patterns) == len(value):
                    for sub, item in zip(pattern.patterns, value):
                        self._bind_pattern_consts(sub, item, env)
                return
            index = stars[0]
            head = pattern.patterns[:index]
            tail = pattern.patterns[index + 1:]
            if len(value) < len(head) + len(tail):
                return
            for sub, item in zip(head, value):
                self._bind_pattern_consts(sub, item, env)
            star = pattern.patterns[index]
            if star.name:
                self._bind_const(
                    env, ast.Name(id=star.name, ctx=ast.Store()),
                    list(value[len(head):len(value) - len(tail)]))
            for sub, item in zip(
                    tail, value[len(value) - len(tail):]):
                self._bind_pattern_consts(sub, item, env)
            return
        if isinstance(pattern, ast.MatchMapping) and \
                self._match_subject_items(
                    value, "mapping") is not None:
            value = self._match_subject_items(
                value, "mapping")
            matched = set()
            for key_node, sub in zip(pattern.keys,
                                     pattern.patterns):
                known_key, key = self._const_value(key_node, env)
                if known_key and key in value:
                    matched.add(key)
                    self._bind_pattern_consts(sub, value[key], env)
            if pattern.rest:
                self._bind_const(
                    env, ast.Name(id=pattern.rest, ctx=ast.Store()),
                    {key: item for key, item in value.items()
                     if key not in matched})
            return
        if isinstance(pattern, ast.MatchClass):
            values = self._class_pattern_values(
                pattern, value, env)
            if values is not None:
                subs = [*pattern.patterns, *pattern.kwd_patterns]
                for sub, item in zip(subs, values):
                    self._bind_pattern_consts(sub, item, env)
            return
        if isinstance(pattern, ast.MatchOr):
            # Capture const only if every alternative that could
            # match binds it to the same const; conservative:
            # bind from the first matching alternative only when
            # the subject is const and exactly one matches.
            matching = [sub for sub in pattern.patterns
                        if self._pattern_matches(
                            sub, (True, value), env) is True]
            if len(matching) == 1:
                self._bind_pattern_consts(matching[0], value, env)
            return

    def _walk_Match(self, node: ast.Match,
                    env: dict[str, bool]) -> set[str]:
        subject_exits = self.walk(node.subject, env)
        if "fall" not in subject_exits:
            return subject_exits
        exits: set[str] = subject_exits - {"fall"}
        subject = self._const_value(node.subject, env)
        falling: list[dict[str, bool]] = []
        guaranteed = False  # an earlier case provably always hits
        for case in node.cases:
            if guaranteed:
                break  # unreachable case: proves nothing
            matches = self._pattern_matches(
                case.pattern, subject, env)
            guard_truth = None  # after captures bind, below
            pattern_raise = self._match_pattern_raise(
                case.pattern, subject, env)
            if matches is False and not (
                    pattern_raise or "").startswith("definite"):
                continue  # provably non-matching case is dead code
            if not subject[0] and isinstance(
                    case.pattern, (ast.MatchClass, ast.MatchMapping,
                                   ast.MatchSequence)):
                self._record_raise("generic")  # matching may raise
            case_env = dict(env)
            pattern_exits = self._walk_pattern(case.pattern,
                                               case_env)
            exits |= pattern_exits - {"fall"}
            if (pattern_raise or "").startswith("definite") \
                    and "fall" in pattern_exits:
                # case x() with x = 1 / arity-invalid class
                # pattern / a value-pattern equality raise:
                # matching provably raises, body and later
                # cases dead.
                raise_kind = pattern_raise.split(":", 1)[1]
                self._record_raise(raise_kind)
                exits.add(f"raise:{raise_kind}")
                guaranteed = True
                break
            if pattern_raise == "possible":
                # Body dead either way (raise or no match);
                # later cases may still run.
                self._record_raise("generic")
                continue
            if "fall" not in pattern_exits:
                # Pattern evaluation never completes on the path
                # that reaches this case; later cases/body dead
                # on that path, earlier falling paths stand.
                if falling:
                    exits.add("fall")
                    self._merge_branches(env, falling)
                return exits
            # Captures (case kwargs, {'a': kwargs}, [*kwargs],
            # {**kwargs}) rebind like assignments; a capture of
            # a const subject (or part of it) is itself const.
            for name in _match_captures(case.pattern):
                self._set_env(case_env, name, False)
                self.seen_bound.add(name)
            if subject[0]:
                self._bind_pattern_consts(
                    case.pattern, subject[1], case_env)
            if case.guard is not None:
                guard_truth = self._const_truth(
                    case.guard, case_env)
                if guard_truth is False:
                    continue  # guard provably fails: body dead
            if case.guard is not None:
                guard_exits = self.walk(case.guard, case_env)
                exits |= guard_exits - {"fall"}
                if "fall" in guard_exits and matches is True:
                    truth_kind = self._truth_raise(
                        case.guard, case_env)
                    if truth_kind is not None:
                        self._record_raise(truth_kind)
                        exits.add(f"raise:{truth_kind}")
                        guaranteed = True
                        break
                if "fall" not in guard_exits:
                    if matches is True:
                        guaranteed = True
                        break
                    continue  # body dead; later cases may run
            case_exits = self.walk_block(case.body, case_env)
            exits |= case_exits
            if "fall" in case_exits:
                falling.append(case_env)
            if matches is True and guard_truth is not False and \
                    (case.guard is None or guard_truth is True):
                guaranteed = True
        if not guaranteed:
            exits.add("fall")  # the no-case-matches path
            falling.append(dict(env))
        if falling:
            self._merge_branches(env, falling)
        return exits

    def _walk_TypeAlias(self, node: ast.AST,
                        env: dict[str, bool]) -> None:
        # ``type kwargs = int`` rebinds kwargs. The value is lazy,
        # so a read there proves no consumption — but a reference
        # to the alias or an escape builtin is opaque.
        probe = self._probe()
        probe_env = dict(env)
        self._clear_all_consts(probe_env)  # lazy value
        for param in getattr(node, "type_params", []):
            self._set_env(probe_env, param.name, False)
            for expr in (getattr(param, "bound", None),
                         getattr(param, "default_value", None)):
                if expr is not None:
                    probe.walk(expr, probe_env)
        probe.walk(node.value, probe_env)  # type: ignore[attr-defined]
        if probe.consumed or probe.opaque:
            self.opaque = True
        self._set_env(env, node.name.id, False)  # type: ignore[attr-defined]
        self._set_const(env, node.name.id, _ConstTypeAlias(  # type: ignore[attr-defined]
            node.name.id, node.value,  # type: ignore[attr-defined]
            self._type_param_markers(node), token=id(node)))
        self.seen_bound.add(node.name.id)  # type: ignore[attr-defined]

    # Nested scopes.
    def _nested_env(self, node: ast.AST, env: dict[str, bool],
                    params: set[str]) -> dict[str, bool]:
        bound = _bound_names(node) | params
        nonlocal_names = _declared_names(node, ast.Nonlocal)
        global_names = _declared_names(node, ast.Global)
        inner = dict(env)
        for name in list(inner):
            if name.startswith(self._CONST_PREFIX):
                continue
            if name in global_names or (
                    name in bound and name not in nonlocal_names):
                inner[name] = False
                self._clear_const(inner, name)
        # A nonlocal rebind of the alias escapes analysis.
        if nonlocal_names & {n for n, a in env.items() if a} and \
                nonlocal_names & _bound_names(node):
            self.opaque = True
        return inner

    @staticmethod
    def _params(args: ast.arguments) -> set[str]:
        names = {a.arg for a in (*args.posonlyargs, *args.args,
                                 *args.kwonlyargs)}
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        return names

    def _walk_signature(self, node: ast.AST,
                        env: dict[str, bool]) -> set[str]:
        """Decorators, defaults and annotations of a nested
        function/lambda, in evaluation order. Annotations may
        or may not evaluate (future-annotations), so reads there
        are opaque via ``_walk_annotation``."""
        exits: set[str] = {"fall"}
        args = node.args  # type: ignore[attr-defined]
        ordered: list[ast.AST] = list(
            getattr(node, "decorator_list", []))
        for param in (*args.posonlyargs, *args.args,
                      *args.kwonlyargs):
            if param.annotation is not None:
                ordered.append(param.annotation)
        if args.vararg is not None \
                and args.vararg.annotation is not None:
            ordered.append(args.vararg.annotation)
        if args.kwarg is not None \
                and args.kwarg.annotation is not None:
            ordered.append(args.kwarg.annotation)
        returns = getattr(node, "returns", None)
        if returns is not None:
            ordered.append(returns)
        annotations = set(map(id, ordered[len(
            getattr(node, "decorator_list", [])):]))
        ordered.extend(args.defaults)
        ordered.extend(d for d in args.kw_defaults if d is not None)
        for expr in ordered:
            if id(expr) in annotations:
                expr_exits = self._walk_annotation(expr, env)
            else:
                expr_exits = self.walk(expr, env)
            exits = (exits - {"fall"}) | expr_exits
            if "fall" not in expr_exits:
                return exits
        return exits

    def _walk_FunctionDef(self, node: ast.FunctionDef,
                          env: dict[str, bool]) -> set[str]:
        # Defaults/annotations evaluate in the type-parameter
        # scope: def f[T](x=T) is live.
        saved: dict[str, Any] = {}
        for param in getattr(node, "type_params", []) or []:
            for key in (param.name,
                        self._const_key(param.name),
                        self._UNBOUND_PREFIX + param.name):
                if key in env:
                    saved[key] = env[key]
            self._set_env(env, param.name, False)
        try:
            exits = self._walk_signature(node, env)
        finally:
            for param in getattr(node, "type_params", []) or []:
                for key in (param.name,
                            self._const_key(param.name),
                            self._UNBOUND_PREFIX + param.name):
                    if key in saved:
                        env[key] = saved[key]
                    else:
                        env.pop(key, None)
        if "fall" not in exits:
            return exits  # definition never completes/binds
        possible = exits - {"fall"}
        inner = self._nested_env(node, env, self._params(node.args))
        # The body runs later, after outer consts may rebind:
        # no const proof carries into a nested function.
        self._clear_all_consts(inner)
        for param in getattr(node, "type_params", []):
            self._set_env(inner, param.name, False)
            for expr in (getattr(param, "bound", None),
                         getattr(param, "default_value", None)):
                if expr is not None:
                    probe = self._probe()
                    probe.walk(expr, dict(env))
                    if probe.consumed or probe.opaque:
                        self.opaque = True
        # Nested reads are never proven consumption: if the body
        # still references an aliasing name, the verdict is opaque.
        probe = self._probe()
        # Zero-arg super() works only directly in a method
        # body; a nested function/lambda inside one has no
        # __class__ cell of its own.
        probe.super_ok = self.scope == "class"
        probe.local_names = _bound_names(node) | self._params(
            node.args)
        probe.global_names = _declared_names(node, ast.Global)
        probe.seen_bound = {name for name in inner
                            if not name.startswith(
                                self._CONST_PREFIX)}
        probe.walk_block(node.body, inner)
        if probe.consumed or probe.opaque:
            self.opaque = True
        # Decorator application: @1 / @len / @D() with no
        # __call__ / a decorator returning 1 provably decide
        # whether the name binds and what it binds to.
        marker = self._function_marker(node, env)
        kind, known, result, unknown = \
            self._apply_decorators(
                node.decorator_list, marker, env)
        if kind is not None:
            self._record_raise(kind)
            return possible | {f"raise:{kind}"}
        if unknown:
            self.opaque = True  # unproven decorator result
            self._set_env(env, node.name, False)
        elif known:
            env[node.name] = False
            env.pop(self._UNBOUND_PREFIX + node.name, None)
            self._set_const(env, node.name, result)
        else:
            self._set_env(env, node.name, False)
        self.seen_bound.add(node.name)
        return {"fall"} | possible

    _walk_AsyncFunctionDef = _walk_FunctionDef

    def _walk_Lambda(self, node: ast.Lambda,
                     env: dict[str, bool]) -> set[str]:
        exits = self._walk_signature(node, env)
        if "fall" not in exits:
            return exits
        possible = exits - {"fall"}
        inner = dict(env)
        self._clear_all_consts(inner)
        for name in self._params(node.args):
            self._set_env(inner, name, False)
        probe = self._probe()
        probe.super_ok = False
        probe.seen_bound = {name for name in inner
                            if not name.startswith(
                                self._CONST_PREFIX)}
        probe.walk(node.body, inner)
        if probe.consumed or probe.opaque:
            self.opaque = True
        return {"fall"} | possible

    def _class_body_namespace(
            self, node: ast.ClassDef, env: dict[str, Any],
            ) -> tuple[dict[str, Any], frozenset, bool, dict,
                       dict, tuple | None, bool]:
        """(namespace, methods, complete?, method_info,
        init_attrs, slots, init_complete?) for a class body:
        simple name assignments with const values (including
        property/descriptor/instance values), function
        definitions with their provable facts and decorator
        results, and dummy entries for other bound names
        (their presence alone proves a ``__slots__``
        conflict). An unproven value makes it incomplete."""
        namespace: dict[str, Any] = {}
        methods: set[str] = set()
        method_info: dict[str, Any] = {}
        init_attrs: dict[str, Any] = {}
        init_complete = True
        slots: tuple | None = None
        complete = True
        sim = dict(env)
        for param in getattr(node, "type_params", []) or []:
            self._set_env(sim, param.name, False)
        for stmt in node.body:
            if isinstance(stmt, ast.Assign) and all(
                    isinstance(t, ast.Name) for t in stmt.targets):
                known, value = self._const_value(stmt.value, sim)
                for target in stmt.targets:
                    name = target.id
                    if known:
                        namespace[name] = value
                        method_info.pop(name, None)
                        methods.discard(name)
                        self._bind_const(sim, target, value)
                    else:
                        complete = False
                        namespace[name] = _ConstUnknown()
                        method_info.pop(name, None)
                        methods.discard(name)
                        self._bind(sim, target, False)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Name) and \
                    stmt.value is not None:
                known, value = self._const_value(stmt.value, sim)
                if known:
                    namespace[stmt.target.id] = value
                    self._bind_const(sim, stmt.target, value)
                else:
                    complete = False
                    namespace[stmt.target.id] = _ConstUnknown()
                    self._bind(sim, stmt.target, False)
            elif isinstance(stmt, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                marker = self._function_marker(stmt, sim)
                kind, known, result, unknown = \
                    self._apply_decorators(
                        stmt.decorator_list, marker, sim)
                if kind is not None:
                    # Decorator application raises at class
                    # creation; _walk_ClassDef owns the exit
                    # through the body walk. Namespace entry
                    # is a dummy so slots conflicts still see
                    # the name.
                    namespace[stmt.name] = _ConstUnknown()
                    complete = False
                    self._bind(sim, ast.Name(
                        id=stmt.name, ctx=ast.Store()), False)
                    continue
                if unknown or not known:
                    namespace[stmt.name] = _ConstUnknown()
                    complete = False
                    self._bind(sim, ast.Name(
                        id=stmt.name, ctx=ast.Store()), False)
                    continue
                namespace[stmt.name] = result
                if isinstance(result, _ConstFunction):
                    methods.add(stmt.name)
                    method_info[stmt.name] = result
                else:
                    methods.discard(stmt.name)
                    method_info.pop(stmt.name, None)
                self._bind_const(
                    sim, ast.Name(id=stmt.name,
                                  ctx=ast.Store()), result)
                if stmt.name == "__init__":
                    init_attrs, init_complete = \
                        self._init_attrs(stmt)
            elif isinstance(stmt, ast.ClassDef):
                inner = self._class_marker(stmt, sim)
                if not isinstance(inner, _ConstUnknown) \
                        and not stmt.decorator_list:
                    namespace[stmt.name] = inner
                    self._bind_const(
                        sim, ast.Name(id=stmt.name,
                                      ctx=ast.Store()), inner)
                else:
                    namespace[stmt.name] = _ConstUnknown()
                    complete = False
                    self._bind(sim, ast.Name(
                        id=stmt.name, ctx=ast.Store()), False)
            elif isinstance(stmt, getattr(ast, "TypeAlias", ())):
                alias = _ConstTypeAlias(
                    stmt.name.id, stmt.value,
                    self._type_param_markers(stmt),
                    token=id(stmt))
                namespace[stmt.name.id] = alias
                method_info.pop(stmt.name.id, None)
                methods.discard(stmt.name.id)
                self._bind_const(sim, stmt.name, alias)
            elif isinstance(stmt, ast.Delete):
                for target in stmt.targets:
                    for name in self._target_names(target):
                        namespace.pop(name, None)
                        methods.discard(name)
                        method_info.pop(name, None)
            elif isinstance(stmt, (ast.Pass, ast.Expr)):
                continue
            elif isinstance(stmt, ast.AnnAssign):
                continue  # annotation only: no class var
            else:
                complete = False
        raw_slots = namespace.get("__slots__")
        if isinstance(raw_slots, str):
            slots = (raw_slots,)
        elif isinstance(raw_slots, (tuple, list)) and all(
                isinstance(item, str) for item in raw_slots):
            slots = tuple(raw_slots)
        elif "__slots__" in namespace:
            complete = False
        # Private name mangling: an identifier with at most
        # one trailing underscore and at least two leading
        # underscores, textually in this class body, is
        # stored as _ClassName__x. Outside loads of the
        # literal __x therefore miss (AttributeError), while
        # _ClassName__x loads hit; an external store of the
        # literal name stays literal. Slot descriptors and
        # __init__ self-assignments mangle the same way.
        def _mangle(name: str) -> str:
            if name.startswith("__") and \
                    not name.endswith("__") and len(name) > 2:
                stripped = node.name.lstrip("_")
                if stripped:
                    return f"_{stripped}{name}"
            return name
        namespace = {_mangle(key): item
                     for key, item in namespace.items()}
        method_info = {_mangle(key): item
                       for key, item in method_info.items()}
        methods = {_mangle(name) for name in methods}
        init_attrs = {_mangle(key): item
                      for key, item in init_attrs.items()}
        if slots is not None:
            slots = tuple(_mangle(name) for name in slots)
        return (namespace, frozenset(methods), complete,
                method_info, init_attrs, slots, init_complete)

    def _metaclass_new_return(
            self, metaclass: Any) -> tuple[bool, Any]:
        """(known?, value) for a defined metaclass
        ``__new__``'s provable return: class creation binds
        whatever it returns, class or not."""
        if not isinstance(metaclass, _ConstClass):
            return False, None
        where, hook = self._method_lookup(
            metaclass, "__new__")
        if where == "method" and hook.return_known:
            return True, hook.return_value
        return False, None

    def _class_creation_raise(self, node: ast.ClassDef,
                              env: dict[str, Any]) -> str | None:
        """Exception kind if creating this class provably
        raises: a non-class base, duplicate/layout bases,
        subclassing bool, a non-class metaclass, an unknown
        class keyword, metaclass conflict, ``__slots__``
        conflict, a base ``__init_subclass__`` rejecting the
        class keywords or raising, a metaclass
        ``__new__``/``__init__`` raising, or a namespace
        descriptor ``__set_name__`` raising. Twin creation
        probes the structural cases; hook facts prove the
        rest. Unknown base/metaclass stays unproven."""
        class_keywords = {
            keyword.arg for keyword in node.keywords
            if keyword.arg is not None and
            keyword.arg != "metaclass"}
        bases: list[Any] = []
        base_markers: list[Any] = []
        for base in node.bases:
            known, value = self._const_value(base, env)
            if not known:
                return None
            base_markers.append(value)
        # Actual class-keyword values for hook body probes;
        # an unproven keyword value skips the body probe
        # (its parameter must not bind a default instead).
        hook_kwargs: dict[str, Any] | None = {}
        for keyword in node.keywords:
            if keyword.arg is None or \
                    keyword.arg == "metaclass":
                continue
            known_kw, kw_value = self._const_value(
                keyword.value, env)
            if not known_kw:
                hook_kwargs = None
                break
            hook_kwargs[keyword.arg] = kw_value
        subclass_marker = _ConstClass(
            node.name, tuple(base_markers), None, {},
            frozenset(), token=0, complete=False)
        for value in base_markers:
            if isinstance(value, _ConstClass):
                # __init_subclass__ hook on the base: cls is
                # the new subclass, keywords are the class
                # keywords with their actual values.
                where, hook = self._method_lookup(
                    value, "__init_subclass__")
                if where == "method":
                    kind = self._function_call_raise(
                        hook, 0, class_keywords, bound_args=1)
                    if kind is not None:
                        return kind
                    if hook_kwargs is not None:
                        kind = self._defined_body_raise(
                            hook, [subclass_marker],
                            hook_kwargs)
                        if kind is not None:
                            return kind
                elif where == "namespace" and isinstance(
                        hook, (_ConstFunction,
                               _ConstDescriptor)):
                    fn = hook.wrapped if isinstance(
                        hook, _ConstDescriptor) else hook
                    if isinstance(fn, _ConstFunction) and \
                            hook_kwargs is not None:
                        kind = self._defined_body_raise(
                            fn, [subclass_marker],
                            hook_kwargs)
                        if kind is not None:
                            return kind
                elif where == "unknown":
                    return None
                real_base = self._real_class(value)
                if real_base is None:
                    return None
                bases.append(real_base)
            else:
                bases.append(self._copy_const(value))
        if not node.bases:
            # object.__init_subclass__ rejects class keywords.
            if class_keywords:
                return "TypeError"
        keywords: dict[str, Any] = {}
        metaclass_marker = None
        for keyword in node.keywords:
            if keyword.arg is None:
                return None  # **kwargs in class header
            known, value = self._const_value(keyword.value, env)
            if not known:
                if keyword.arg == "metaclass":
                    return None
                keywords[keyword.arg] = None
            elif isinstance(value, _ConstClass):
                if keyword.arg == "metaclass":
                    metaclass_marker = value
                    # Metaclass __new__/__init__ hooks.
                    for hook_name in ("__new__", "__init__"):
                        where, hook = self._method_lookup(
                            value, hook_name)
                        if where == "method":
                            kind = self._function_call_raise(
                                hook, 3, class_keywords,
                                bound_args=1)
                            if kind is not None:
                                return kind
                        elif where == "unknown":
                            return None
                    # A metaclass __init__ returning non-None
                    # raises TypeError at creation, unless
                    # __new__ returned a non-class (then
                    # __init__ never runs and the name binds
                    # that value instead).
                    new_known, new_value = \
                        self._metaclass_new_return(value)
                    if not (new_known and not isinstance(
                            new_value, (_ConstClass, type))):
                        where, hook = self._method_lookup(
                            value, "__init__")
                        if where == "method" and \
                                hook.return_known and \
                                hook.return_value is not None:
                            return "TypeError"
                real_meta = self._real_class(value)
                if real_meta is None:
                    return None
                keywords[keyword.arg] = real_meta
            else:
                keywords[keyword.arg] = self._copy_const(value)
        metaclass = keywords.get("metaclass")
        if metaclass is not None and not isinstance(metaclass, type):
            return "TypeError"
        if metaclass is not None and metaclass is not type \
                and len(keywords) > 1 and \
                metaclass_marker is None:
            return None  # custom metaclass may accept keywords
        (namespace, _methods, complete, _info, _init_attrs,
         _slots, _init_complete) = \
            self._class_body_namespace(node, env)
        if metaclass_marker is not None:
            new_known, new_value = \
                self._metaclass_new_return(metaclass_marker)
            if new_known and not isinstance(
                    new_value, (_ConstClass, type)):
                # Creation binds the __new__ return; no class
                # is built, so __set_name__/slots/layout
                # structural raises never happen.
                return None
        # Descriptor __set_name__ hooks in the namespace,
        # probed with the actual owner class and attribute
        # name (a hook raising only for name == "x" or an
        # owner named C still kills creation).
        owner_marker = _ConstClass(
            node.name, tuple(base_markers), metaclass_marker,
            namespace, frozenset(_methods), token=0,
            complete=complete)
        for attr_name, item in namespace.items():
            if isinstance(item, _ConstInstance):
                where, hook = self._method_lookup(
                    item.cls, "__set_name__")
                if where == "method":
                    kind = self._function_call_raise(
                        hook, 2, set(), bound_args=1)
                    if kind is not None:
                        return kind
                    kind = self._defined_body_raise(
                        hook, [item, owner_marker, attr_name])
                    if kind is not None:
                        return kind
                elif where == "namespace" and isinstance(
                        hook, (_ConstFunction,
                               _ConstDescriptor)):
                    fn = hook.wrapped if isinstance(
                        hook, _ConstDescriptor) else hook
                    if isinstance(fn, _ConstFunction):
                        bound = 0 if isinstance(
                            hook, _ConstDescriptor) and \
                            hook.kind == "staticmethod" else 1
                        kind = self._defined_body_raise(
                            fn,
                            ([item] if bound else [])
                            + [owner_marker, attr_name])
                        if kind is not None:
                            return kind
        if not complete and "__slots__" in namespace and \
                isinstance(namespace["__slots__"],
                           _ConstUnknown):
            return None
        probe_namespace = {}
        for key, item in namespace.items():
            if isinstance(item, _ConstClass):
                probe_namespace[key] = \
                    self._real_class(item) or object()
            elif isinstance(item, _ConstFunction):
                if item.kind == "classmethod":
                    probe_namespace[key] = classmethod(
                        lambda cls, *a, **k: None)
                elif item.kind == "staticmethod":
                    probe_namespace[key] = staticmethod(
                        lambda *a, **k: None)
                elif key == "__init_subclass__":
                    probe_namespace[key] = classmethod(
                        lambda cls, **k: None)
                else:
                    probe_namespace[key] = \
                        lambda self, *a, **k: None
            elif isinstance(item, _ConstProperty):
                probe_namespace[key] = property(
                    lambda self: None)
            elif isinstance(item, _ConstUnknown):
                probe_namespace[key] = object()
            else:
                probe_namespace[key] = \
                    self._copy_container_item(item) \
                    if isinstance(item, (_ConstInstance,
                                         _ConstBound)) \
                    else self._copy_const(item)
        # Twin keywords: a defined metaclass twin accepts the
        # class keywords its hooks already proved; drop them
        # so the structural probe is not rejected for a
        # keyword the real metaclass accepts.
        probe_keywords = dict(keywords)
        if metaclass_marker is not None:
            for key in list(probe_keywords):
                if key != "metaclass":
                    del probe_keywords[key]
        try:
            import types as _types
            _types.new_class(
                node.name, tuple(bases), probe_keywords,
                lambda ns: ns.update(probe_namespace))
        except Exception as exc:
            return type(exc).__name__
        return None

    def _class_marker(self, node: ast.ClassDef,
                      env: dict[str, Any]) -> Any:
        """The defined class as a const, when bases/metaclass
        are provable. Decorators are applied by the caller;
        a decorated class marker is the undecorated target.
        A metaclass ``__new__`` with a provable return binds
        that value instead of a class (``C = 1``, then
        ``C()`` is a non-callable call)."""
        bases: list[Any] = []
        complete = True
        for base in node.bases:
            known, value = self._const_value(base, env)
            if not known or not isinstance(
                    value, (type, _ConstClass,
                            _ConstGenericAlias)):
                return _ConstUnknown(type)
            if isinstance(value, _ConstClass) and \
                    not value.complete:
                complete = False
            bases.append(value)
        metaclass: Any = None
        for keyword in node.keywords:
            if keyword.arg != "metaclass":
                # Class keyword for __init_subclass__: the
                # marker still proves the class; creation
                # raise owns keyword rejection.
                continue
            known, value = self._const_value(keyword.value, env)
            if not known or not isinstance(
                    value, (type, _ConstClass)):
                return _ConstUnknown(type)
            metaclass = value
        if metaclass is None:
            # A subclass inherits its bases' metaclass:
            # class E(C) where C's metaclass is M makes E an
            # instance of M too, so M's data descriptors and
            # hooks govern E.attr exactly as C.attr.
            for base in bases:
                if isinstance(base, _ConstClass) and \
                        base.metaclass is not None:
                    metaclass = base.metaclass
                    break
        new_known, new_value = self._metaclass_new_return(
            metaclass)
        if new_known:
            return new_value
        (namespace, methods, ns_complete, method_info,
         init_attrs, slots, init_complete) = \
            self._class_body_namespace(node, env)
        namespace = {
            key: item for key, item in namespace.items()
            if self._const_storable(item)
            or isinstance(item, _ConstClass)}
        return _ConstClass(
            node.name, tuple(bases), metaclass, namespace,
            methods, token=id(node), method_info=method_info,
            complete=complete and ns_complete,
            init_attrs=init_attrs, slots=slots,
            init_complete=init_complete,
            type_params=self._type_param_markers(node))

    def _hide_class_scopes(self, inner: dict[str, Any],
                           exclude: set[str] | None = None,
                           ) -> set[str]:
        """Restore outer bindings for class-scope names in a
        scope that cannot see them (comprehension element /
        conditions / later iterables, nested class body).
        Returns the invisible name set."""
        exclude = exclude or set()
        invisible: set[str] = set()
        for bound, snapshot in reversed(self._class_frames):
            for name in bound - exclude:
                invisible.add(name)
                for key in (name, self._const_key(name),
                            self._UNBOUND_PREFIX + name):
                    if key in snapshot:
                        inner[key] = snapshot[key]
                    else:
                        inner.pop(key, None)
        return invisible

    def _walk_ClassDef(self, node: ast.ClassDef,
                       env: dict[str, bool]) -> set[str]:
        exits: set[str] = {"fall"}
        ordered: list[ast.AST] = [
            *node.decorator_list, *node.bases,
            *(keyword.value for keyword in node.keywords)]
        for expr in ordered:
            expr_exits = self.walk(expr, env)
            exits = (exits - {"fall"}) | expr_exits
            if "fall" not in expr_exits:
                return exits  # class body never runs/binds
        possible = exits - {"fall"}
        creation_kind = self._class_creation_raise(node, env)
        marker = self._class_marker(node, env) \
            if creation_kind is None else None
        # The class body executes now, in class scope (its
        # annotations evaluate, future-annotations aside);
        # methods are nested scopes. It runs before the
        # metaclass call, so a body read is live even when
        # creation then provably raises (class C(1): ...).
        # Zero-arg super() in the body itself has no
        # __class__ cell yet.
        inner = self._nested_env(node, env, set())
        for param in getattr(node, "type_params", []) or []:
            self._set_env(inner, param.name, False)
        # A nested class body cannot see the outer class
        # scope: restore outer-of-outer bindings there.
        nested_invisible: set[str] = set()
        if self._class_frames:
            nested_invisible = self._hide_class_scopes(inner)
            for param in getattr(node, "type_params", []) or []:
                self._set_env(inner, param.name, False)
        bound = _bound_names(node)
        snapshot: dict[str, Any] = {}
        for name in bound:
            for key in (name, self._const_key(name),
                        self._UNBOUND_PREFIX + name):
                if key in env:
                    snapshot[key] = env[key]
        outer_scope = self.scope
        outer_super = self.super_ok
        outer_invisible = self._class_invisible
        self.scope = "class"
        self.super_ok = False
        self._class_invisible = nested_invisible
        self._class_frames.append((bound, snapshot))
        try:
            body_exits = self.walk_block(node.body, inner)
        finally:
            self._class_frames.pop()
            self._class_invisible = outer_invisible
            self.scope = outer_scope
            self.super_ok = outer_super
        if "fall" in body_exits and creation_kind is None:
            kind, known, result, unknown = \
                self._apply_decorators(
                    node.decorator_list, marker, env)
            if kind is not None:
                self._record_raise(kind)
                body_exits = (body_exits - {"fall"}) | {
                    f"raise:{kind}"}
            else:
                env[node.name] = False
                env.pop(self._UNBOUND_PREFIX + node.name, None)
                if unknown:
                    self.opaque = True
                    self._clear_const(env, node.name)
                elif known and self._const_storable(result):
                    env[self._const_key(node.name)] = result
                else:
                    self._clear_const(env, node.name)
                self.seen_bound.add(node.name)
        elif "fall" in body_exits and creation_kind is not None:
            self._record_raise(creation_kind)
            body_exits = (body_exits - {"fall"}) | {
                f"raise:{creation_kind}"}
        # The class body executes now: only a body of plain
        # definitions/assignments proves no outer mutation.
        if not all(isinstance(stmt, (
                ast.Pass, ast.FunctionDef, ast.AsyncFunctionDef))
                or (isinstance(stmt, ast.Assign) and all(
                    isinstance(target, ast.Name)
                    for target in stmt.targets))
                or (isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name))
                or (isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Constant))
                for stmt in node.body):
            self._clear_mutable_consts(env)
        return body_exits | possible

    # Comprehensions execute immediately (except generator exps).
    def _leak_comprehension_walrus(
            self, nodes: list[ast.AST],
            inner: dict[str, bool],
            env: dict[str, bool]) -> None:
        """A walrus in a comprehension binds the containing scope.

        Only invalidation leaks: the comprehension may run zero
        times (or, for a generator, not yet), so a walrus there
        can destroy an alias but never prove a new one. Only
        evaluated parts leak — a walrus in a provably dead
        element binds nothing.
        """
        names: set[str] = set()
        for node in nodes:
            names |= self._walrus_names(node)
        for name in names:
            if name in env and not inner.get(name, False):
                env[name] = False
                self._clear_const(env, name)
                self.seen_bound.add(name)

    def _contains_unknown_call(self, node: ast.AST,
                               env: dict[str, bool]) -> bool:
        """A call that may mutate a mutable const: anything but
        a safe/lazy/next/print builtin, suppress/nullcontext,
        a pure method on a const, or a kwargs consumption."""
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            func = child.func
            if isinstance(func, ast.Name) and func.id not in env \
                    and func.id in (
                        self._SAFE_BUILTINS | self._LAZY_BUILTINS
                        | {"next", "print", "id"}):
                continue
            if self._suppress_ref(func, env) is not None:
                continue
            if self._termination_ref(func, env) is not None:
                continue
            if isinstance(func, ast.Attribute) and (
                    func.attr in self._PURE_METHODS
                    or self._alias_expr(env, func.value)):
                continue
            return True
        return False

    def _walk_comprehension(self, node: ast.AST,
                            env: dict[str, bool],
                            lazy: bool) -> set[str]:
        generators = node.generators  # type: ignore[attr-defined]
        inner = dict(env)
        # Comprehension targets never leak: a target not bound
        # in the containing scope is provably unbound after
        # (y = [x for x in [1]]; z = x raises), unless it is a
        # builtin/tracked name (restored) or a walrus target
        # (which binds the containing scope when evaluated).
        _target_names = {
            name for gen in generators
            for name in self._target_names(gen.target)}
        _outer_bound = {name for name in _target_names
                        if name in env}
        _walrus = self._walrus_names(node)
        _tracked = (self._BUILTIN_NAMES
                    | set(self._builtin_types())
                    | self.escape_names | self.termination_names
                    | self.hard_names | self.suppress_names
                    | self.nullcontext_names
                    | self.builtin_modules | self.sys_modules
                    | self.os_modules | self.contextlib_modules)

        def mark_targets() -> None:
            for name in _target_names - _outer_bound - _walrus:
                if name not in _tracked:
                    self._mark_unbound(env, name)

        if lazy:
            # Only the outermost iterable evaluates now; targets,
            # conditions, later iterables and the element are
            # lazy, so reads there are opaque, never consumption.
            # A walrus among them still rebinds the containing
            # scope once iterated, so its invalidation leaks —
            # unless the outermost iterable is provably empty,
            # in which case the lazy parts never run at all.
            first = generators[0]
            iter_exits = self.walk(first.iter, inner)
            if "fall" not in iter_exits:
                mark_targets(); return iter_exits
            possible = iter_exits - {"fall"}
            known_iter, iter_value = self._const_value(
                first.iter, env)
            if known_iter:
                try:
                    iter(self._copy_const(iter_value))
                except TypeError:
                    self._record_raise("TypeError")
                    mark_targets(); return possible | {"raise:TypeError"}
            if self._is_empty_iter(first.iter, env):
                mark_targets(); return {"fall"} | possible
            if self._contains_unknown_call(first.iter, env):
                self._clear_mutable_consts(env)
            self._bind(inner, first.target, False)
            self.walk(first.target, inner)
            probe = self._probe()
            probe_env = dict(inner)
            if self._class_frames:
                invisible = self._hide_class_scopes(
                    probe_env, _target_names)
                probe._class_frames = list(self._class_frames)
                probe._class_invisible = invisible
                # Target bindings survive the hide.
                self._bind(probe_env, first.target, False)
            self._clear_all_consts(probe_env)  # lazy parts
            lazy_nodes: list[ast.AST] = []
            for index, gen in enumerate(generators):
                if index:
                    probe.walk(gen.iter, probe_env)
                    probe._bind(probe_env, gen.target, False)
                    probe.walk(gen.target, probe_env)
                    lazy_nodes.extend([gen.iter, gen.target])
                for condition in gen.ifs:
                    probe.walk(condition, probe_env)
                    lazy_nodes.append(condition)
            for child in ast.iter_child_nodes(node):
                if not isinstance(child, ast.comprehension):
                    probe.walk(child, probe_env)
                    lazy_nodes.append(child)
            if probe.consumed or probe.opaque:
                self.opaque = True
            self._leak_comprehension_walrus(lazy_nodes, probe_env,
                                            env)
            mark_targets(); return {"fall"} | possible
        if generators and isinstance(generators[0].iter, ast.Name) \
                and self._is_poisoned(env, generators[0].iter.id):
            self.opaque = True
        if generators and isinstance(generators[0].iter, ast.Name):
            known_name, name_value = self._get_const(
                env, generators[0].iter.id)
            if known_name and isinstance(name_value, _ConstIter):
                self._advance_marker(
                    env, generators[0].iter.id, None)
            elif known_name and isinstance(name_value, _ConstGen):
                self._set_gen_state(
                    env, name_value.token, (), True, True)
        # Eager comprehension: generators run in order, and a
        # provably empty iterable or provably false condition
        # makes every later stage and the element dead code —
        # reads there prove no consumption.
        evaluated: list[ast.AST] = []
        possible: set[str] = set()
        definite_run = True  # element provably evaluates >= once
        alive = True
        nonterm_comp = False
        target_item_raise: str | None = None
        for gen in generators:
            iter_exits = self.walk(gen.iter, inner)
            evaluated.append(gen.iter)
            possible |= iter_exits - {"fall"}
            if "fall" not in iter_exits:
                self._leak_comprehension_walrus(evaluated, inner,
                                                env)
                if definite_run:
                    mark_targets(); return iter_exits | possible
                mark_targets(); return {"fall"} | possible
            if not isinstance(gen.iter, (ast.List, ast.Tuple,
                                         ast.Set, ast.Dict,
                                         ast.ListComp, ast.SetComp,
                                         ast.DictComp)) \
                    and not self._const_value(gen.iter, inner)[0]:
                self._record_raise("generic")  # iteration may raise
            if self._is_empty_iter(gen.iter, inner):
                alive = False
                break
            if self._nonterminating_element(
                    gen.iter, inner)[0]:
                nonterm_comp = True
            first_raise = self._lazy_first_raise(gen.iter, inner)
            if first_raise is None:
                known_first, first_value = self._const_value(
                    gen.iter, inner)
                if known_first:
                    first_raise = self._iter_raise_value(
                        first_value)
            if first_raise is not None:
                self._record_raise(first_raise)
                self._leak_comprehension_walrus(
                    evaluated, inner, env)
                if definite_run:
                    mark_targets(); return possible | {f"raise:{first_raise}"}
                mark_targets(); return {"fall"} | possible | {
                    f"raise:{first_raise}"}
            known_iter, iter_value = self._const_value(
                gen.iter, inner)
            iter_items = None
            gen_items = self._iter_items(gen.iter, inner)
            if gen_items is not None:
                iter_items = list(gen_items)
            elif known_iter and not self._defined_iter_unknown(
                    iter_value):
                try:
                    iter_items = list(self._copy_const(iter_value))
                except TypeError:
                    self._record_raise("TypeError")
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    if definite_run:
                        mark_targets(); return possible | {"raise:TypeError"}
                    mark_targets(); return {"fall"} | possible | {"raise:TypeError"}
            if iter_items:
                kind = self._unpack_raise(
                    gen.target, iter_items[0])
                if kind is not None:
                    self._record_raise(kind)
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    if definite_run:
                        mark_targets(); return possible | {f"raise:{kind}"}
                    mark_targets(); return {"fall"} | possible | {
                        f"raise:{kind}"}
            if not self._is_nonempty_iter(gen.iter, inner):
                definite_run = False
            if iter_items and len(iter_items) > 1 and \
                    target_item_raise is None:
                target_item_raise = \
                    self._attr_target_item_raise(
                        gen.target, inner, iter_items[1:])
            if gen is generators[0] and self._class_frames:
                # Element/conditions/later iterables cannot
                # see class scope; outermost iterable could.
                invisible = self._hide_class_scopes(
                    inner,
                    set(self._target_names(gen.target)))
                self._class_invisible = \
                    self._class_invisible | invisible
            self._capture_attr_targets(
                gen.target, inner, bool(iter_items),
                iter_items[0] if iter_items else None)
            if iter_items and all(
                    self._const_equal(item, iter_items[0])
                    for item in iter_items):
                self._bind_const(inner, gen.target, iter_items[0])
            else:
                self._bind(inner, gen.target, False)
            target_exits = self.walk(gen.target, inner)
            evaluated.append(gen.target)
            possible |= target_exits - {"fall"}
            if "fall" not in target_exits:
                self._leak_comprehension_walrus(evaluated, inner,
                                                env)
                if definite_run:
                    mark_targets(); return target_exits | possible
                mark_targets(); return {"fall"} | possible
            for condition in gen.ifs:
                condition_exits = self.walk(condition, inner)
                evaluated.append(condition)
                possible |= condition_exits - {"fall"}
                if "fall" not in condition_exits:
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    if definite_run:
                        mark_targets(); return condition_exits | possible
                    mark_targets(); return {"fall"} | possible
                truth_kind = self._truth_after_walk(
                    condition, inner)[0]
                if truth_kind is not None:
                    self._record_raise(truth_kind)
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    if definite_run:
                        mark_targets(); return possible | {
                            f"raise:{truth_kind}"}
                    mark_targets(); return {"fall"} | possible | {
                        f"raise:{truth_kind}"}
                truth = self._truth_after_walk(
                    condition, inner)[1]
                if truth is False:
                    alive = False
                    break
                if truth is not True:
                    definite_run = False
            if not alive:
                break
        if alive:
            elements = [child for child in ast.iter_child_nodes(node)
                        if not isinstance(child, ast.comprehension)]
            # DictComp key evaluates before its value.
            elements.sort(key=lambda child: 0 if isinstance(
                node, ast.DictComp) and child is node.key else 1)  # type: ignore[attr-defined]
            for child in elements:
                child_exits = self.walk(child, inner)
                evaluated.append(child)
                possible |= child_exits - {"fall"}
                if "fall" not in child_exits:
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    if definite_run:
                        mark_targets(); return child_exits | possible
                    mark_targets(); return {"fall"} | possible
                if (isinstance(node, ast.SetComp)
                        or (isinstance(node, ast.DictComp)
                            and child is node.key)):  # type: ignore[attr-defined]
                    known_elt, elt_value = self._const_value(
                        child, inner)
                    if known_elt:
                        hash_kind = self._hash_raise(elt_value)
                        if hash_kind is not None:
                            # {[] for _ in [1]} / {[]: v ...}:
                            # hash raises before any later
                            # element/value evaluates.
                            self._record_raise(hash_kind)
                            self._leak_comprehension_walrus(
                                evaluated, inner, env)
                            if definite_run:
                                mark_targets(); return possible | {
                                    f"raise:{hash_kind}"}
                            mark_targets(); return {"fall"} | possible | {
                                f"raise:{hash_kind}"}
        if alive and isinstance(
                node, (ast.SetComp, ast.DictComp)):
            comp_items = self._comp_items(node, env)
            if comp_items:
                kind = self._insertion_collision_raise(
                    comp_items)
                if kind is not None:
                    self._record_raise(kind)
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    mark_targets()
                    return possible | {f"raise:{kind}"}
        if alive and definite_run and generators:
            source = self._iter_source_container(
                generators[0].iter, env)
            if source is not None:
                if isinstance(node, ast.DictComp):
                    element_stmts = [
                        ast.Expr(value=node.key),
                        ast.Expr(value=node.value)]
                else:
                    element_stmts = [
                        ast.Expr(value=node.elt)]  # type: ignore[attr-defined]
                if self._definite_size_mutation(
                        element_stmts, source[0], source[1],
                        inner):
                    self._record_raise("RuntimeError")
                    self._leak_comprehension_walrus(
                        evaluated, inner, env)
                    mark_targets()
                    return possible | {"raise:RuntimeError"}
        if alive and definite_run and \
                target_item_raise is not None:
            # A later item binding provably raises: the
            # comprehension never completes (a first-item
            # element read already counted, truthfully).
            self._record_raise(target_item_raise)
            self._leak_comprehension_walrus(
                evaluated, inner, env)
            mark_targets()
            return possible | {f"raise:{target_item_raise}"}
        if alive:
            # Full scan: a later combination provably raises
            # (element/condition/unpack/hash with the target
            # bound to that item), so the comprehension
            # never completes even though the single walk
            # above binds an unknown target.
            scan_kind = self._comp_scan_raise(node, env)
            if scan_kind is not None:
                self._record_raise(scan_kind)
                self._leak_comprehension_walrus(
                    evaluated, inner, env)
                mark_targets()
                return possible | {f"raise:{scan_kind}"}
        self._leak_comprehension_walrus(evaluated, inner, env)
        if any(self._contains_unknown_call(part, env)
               for part in evaluated):
            # An unknown call inside the comprehension may have
            # mutated an outer mutable const.
            self._clear_mutable_consts(env)
        mark_targets()
        if nonterm_comp and alive:
            self._record_raise("nonterminating")
            return possible | {"raise:nonterminating"}
        return {"fall"} | possible

    def _walk_ListComp(self, node: ast.ListComp,
                       env: dict[str, bool]) -> set[str]:
        return self._walk_comprehension(node, env, lazy=False)

    _walk_SetComp = _walk_ListComp
    _walk_DictComp = _walk_ListComp

    def _walk_GeneratorExp(self, node: ast.GeneratorExp,
                           env: dict[str, bool]) -> set[str]:
        return self._walk_comprehension(node, env, lazy=True)

    # Expressions.
    def _walk_BoolOp(self, node: ast.BoolOp,
                     env: dict[str, bool]) -> set[str]:
        possible: set[str] = set()
        prior_const = True  # all prior operands const non-decisive
        for index, value in enumerate(node.values):
            if index == 0:
                value_exits = self.walk(value, env)
            else:
                # Later operands evaluate conditionally: a walrus
                # rebind there invalidates, a new alias is unproven.
                pre = dict(env)
                branch_env = dict(env)
                value_exits = self.walk(value, branch_env)
                self._merge_branches(env, [pre, branch_env])
            possible |= value_exits - {"fall"}
            if "fall" in value_exits \
                    and index < len(node.values) - 1 \
                    and prior_const:
                truth_kind = self._truth_raise(value, env)
                if truth_kind is not None:
                    self._record_raise(truth_kind)
                    return possible | {f"raise:{truth_kind}"}
            if "fall" not in value_exits:
                # Later operands are dead either way: reaching
                # them requires this operand to return. Fall
                # survives only via an earlier short-circuit.
                if prior_const and index == 0:
                    return value_exits | possible
                if prior_const:
                    return value_exits | possible
                return {"fall"} | possible
            truth = self._const_truth(value, env)
            if isinstance(node.op, ast.And) and truth is False:
                break
            if isinstance(node.op, ast.Or) and truth is True:
                break
            if truth is None:
                prior_const = False
        return {"fall"} | possible

    def _walk_IfExp(self, node: ast.IfExp,
                    env: dict[str, bool]) -> set[str]:
        test_exits = self.walk(node.test, env)
        if "fall" not in test_exits:
            return test_exits
        possible = test_exits - {"fall"}
        truth_kind, truth = self._truth_after_walk(
            node.test, env)
        if truth_kind is not None:
            self._record_raise(truth_kind)
            return possible | {f"raise:{truth_kind}"}
        if truth is True:
            return self.walk(node.body, env) | possible
        if truth is False:
            return self.walk(node.orelse, env) | possible
        body_env = dict(env)
        body_exits = self.walk(node.body, body_env)
        else_env = dict(env)
        else_exits = self.walk(node.orelse, else_env)
        falling = [branch for branch, exits in
                   ((body_env, body_exits), (else_env, else_exits))
                   if "fall" in exits]
        if falling:
            self._merge_branches(env, falling)
        return body_exits | else_exits | possible

    def _walk_call_args(self, node: ast.Call,
                        env: dict[str, bool]) -> set[str]:
        """Args then keywords, left to right, stopping at a
        child that never falls through."""
        exits: set[str] = {"fall"}
        for arg in node.args:
            arg_exits = self.walk(arg, env)
            exits = (exits - {"fall"}) | arg_exits
            if "fall" not in arg_exits:
                return exits
        for keyword in node.keywords:
            if keyword.arg is None and self._alias_expr(
                    env, keyword.value):
                self._bind_alias_expr(env, keyword.value)
                self.opaque = True  # f(**kwargs) forwarding
                continue
            keyword_exits = self.walk(keyword.value, env)
            exits = (exits - {"fall"}) | keyword_exits
            if "fall" not in keyword_exits:
                return exits
        return exits

    def _walk_Call(self, node: ast.Call,
                   env: dict[str, bool]) -> set[str]:
        func = node.func
        # Termination call: args evaluate first, then the
        # handler never returns (SystemExit or process exit).
        termination = self._termination_ref(func, env)
        if termination is not None:
            if isinstance(func, ast.NamedExpr):
                self._bind_reference(func.value, [func.target], env)
            arg_exits = self._walk_call_args(node, env)
            if "fall" not in arg_exits:
                return arg_exits
            if termination == "hard_exit":
                self._record_raise("hard")
            else:
                self._record_raise("SystemExit")
            return {termination} | (arg_exits - {"fall"})
        # Literal consumption: kwargs.get/pop/setdefault("x"),
        # including through a walrus alias ((p := kwargs).get).
        method = func
        while isinstance(method, ast.NamedExpr):
            self._set_env(env, method.target.id, False)
            self.seen_bound.add(method.target.id)
            method = method.value
        if isinstance(method, ast.Attribute) and self._alias_expr(
                env, method.value) and method.attr in {
                "get", "pop", "setdefault"}:
            self._bind_alias_expr(env, method.value)
            arg_exits = self._walk_call_args(node, env)
            if "fall" not in arg_exits:
                return arg_exits  # call never happens
            if node.args and isinstance(
                    node.args[0], ast.Constant) and isinstance(
                    node.args[0].value, str):
                self.consumed.add(node.args[0].value)
            else:
                self.opaque = True
            if method.attr == "pop":
                if node.args and isinstance(
                        node.args[0], ast.Constant) and isinstance(
                        node.args[0].value, str) \
                        and self.declared_keys is not None \
                        and node.args[0].value \
                        not in self.declared_keys \
                        and len(node.args) < 2 and not any(
                            keyword.arg == "default"
                            for keyword in node.keywords):
                    self._record_raise("KeyError")
                    return (arg_exits - {"fall"}) | {
                        "raise:KeyError"}
                self._record_raise("generic")  # may KeyError
            return arg_exits
        escape = None
        if isinstance(func, ast.Name) \
                and func.id in self.escape_names \
                and func.id not in env:
            escape = func.id
        elif isinstance(func, ast.Attribute) \
                and func.attr in self.escape_names \
                and isinstance(func.value, ast.Name) \
                and func.value.id in self.builtin_modules \
                and func.value.id not in env:
            escape = func.attr
        if escape is not None:
            # locals() / vars() / eval(...) and friends reach the
            # **kwargs dict without naming it: opaque, not clean.
            # vars(obj) only reads obj, so it does not escape.
            if not (escape == "vars"
                    and (node.args or node.keywords)):
                self.opaque = True
            arg_exits = self._walk_call_args(node, env)
            if "fall" in arg_exits:
                if escape == "vars" and (node.args
                                         or node.keywords):
                    # vars(obj) does not escape, but vars(1)
                    # provably raises before following code.
                    kind = self._deterministic_raise(node, env)
                    if kind is not None:
                        self._record_raise(kind)
                        return (arg_exits - {"fall"}) | {
                            f"raise:{kind}"}
                self._record_raise("generic")
            return arg_exits
        # Proven result before the call runs: a stateful or
        # mutating call (next(it), d.pop("a")) invalidates its
        # object, but its own result stays proven for a later
        # truth fold of this same node. A walrus inside could
        # rewrite an operand, so it voids the pre-proof.
        known_pre, pre_value = (False, None)
        if not self._walrus_names(node):
            known_pre, pre_value = self._const_value(node, env)
        func_exits = self.walk(func, env)
        if "fall" not in func_exits:
            return func_exits  # args are dead code
        arg_exits = self._walk_call_args(node, env)
        exits = (func_exits - {"fall"}) | arg_exits
        if "fall" not in exits:
            return exits
        kind = self._deterministic_raise(node, env)
        if kind is not None:
            self._record_raise(kind)
            return (exits - {"fall"}) | {f"raise:{kind}"}
        if known_pre:
            self._call_results[id(node)] = pre_value
        # setattr(obj, 'attr', v) / delattr(obj, 'attr') on a
        # tracked instance/class/function updates the same
        # store state as obj.attr = v, and is pure for the
        # consts it tracks.
        setattr_pure = False
        store_name = None
        store_args: list[ast.AST] = []
        if isinstance(func, ast.Name) and func.id not in env \
                and func.id in ("setattr", "delattr"):
            store_name = func.id
            store_args = list(node.args)
        elif isinstance(func, ast.Attribute) and \
                func.attr in ("__setattr__", "__delattr__") \
                and isinstance(func.value, ast.Name) and \
                func.value.id not in env and \
                func.value.id in ("object", "type"):
            store_name = "setattr" \
                if func.attr == "__setattr__" else "delattr"
            store_args = list(node.args)
        if store_name is not None and not node.keywords and \
                len(store_args) == (
                    3 if store_name == "setattr" else 2):
            known_obj, obj = self._const_value(
                store_args[0], env)
            known_attr, attr = self._const_value(
                store_args[1], env)
            if known_obj and known_attr and \
                    isinstance(attr, str):
                known_val, stored_value = (
                    self._const_value(store_args[2], env)
                    if store_name == "setattr"
                    else (False, None))
                setattr_pure = self._attr_store_update_value(
                    env, obj, attr, known_val, stored_value,
                    delete=store_name == "delattr")
        # memoryview.release() transitions every alias:
        # direct mv.release(), bound f = mv.release; f(),
        # and through an alias n = mv; n.release().
        release_view = None
        if isinstance(func, ast.Attribute) and \
                func.attr == "release" and isinstance(
                    func.value, ast.Name):
            known_view, view_value = self._get_const(
                env, func.value.id)
            if known_view and isinstance(
                    view_value, _ConstMemoryView):
                release_view = view_value
        if release_view is None:
            known_rel, rel_value = self._const_value(func, env)
            if known_rel and isinstance(
                    rel_value, _ConstBound) and \
                    rel_value.attr == "release" and \
                    isinstance(rel_value.obj, _ConstMemoryView):
                release_view = rel_value.obj
        if release_view is not None:
            self._set_view_released(env, release_view.token)
        # A call that is not proven pure may mutate a mutable
        # const passed to it, or the const object a method is
        # called on. Pure: safe/lazy/next builtins, suppress /
        # nullcontext construction, and pure methods on a const
        # object (d.get("a") mutates nothing, so the dict const
        # survives for the truth fold).
        pure = isinstance(func, ast.Name) and func.id not in env \
            and func.id in (
                self._SAFE_BUILTINS | self._LAZY_BUILTINS
                | {"next", "print", "id", "memoryview", "dir",
                   "property", "classmethod", "staticmethod"})
        # Bound callable / generator protocol transitions.
        known_func, func_value = self._const_value(func, env)
        bound_builtin = None
        if known_func and isinstance(func_value, _ConstBound):
            if func_value.builtin is not None:
                bound_builtin = func_value.builtin
                if bound_builtin in (
                        self._SAFE_BUILTINS | self._LAZY_BUILTINS
                        | {"next", "print", "id"}):
                    pure = True
            else:
                known_recv, recv = self._resolve_bound_obj(
                    func_value, env)
                if known_recv and isinstance(recv, _ConstGen):
                    pure = True
                    if func_value.attr == "close":
                        self._set_gen_state(
                            env, recv.token, (), True, True)
                    elif func_value.attr in ("__next__", "send"):
                        remaining = recv.items[1:] \
                            if recv.items else recv.items
                        self._set_gen_state(
                            env, recv.token, remaining, True,
                            recv.closed or remaining == (),
                            pulled_delta=1)
                    elif func_value.attr == "throw":
                        self._set_gen_state(
                            env, recv.token, (), True, True)
                elif known_recv and func_value.attr in \
                        self._PURE_METHODS:
                    pure = True
                elif known_recv and func_value.attr in \
                        self._MUTATING_METHODS and isinstance(
                            recv, (list, dict, set, bytearray)):
                    known_args, call_args, call_kwargs = \
                        self._const_call_args(node, env)
                    if known_args:
                        mutated = self._copy_const(recv)
                        try:
                            getattr(mutated, func_value.attr)(
                                *[self._copy_const(arg)
                                  for arg in call_args],
                                **{key: self._copy_const(item)
                                   for key, item in
                                   call_kwargs.items()})
                        except Exception:
                            pass
                        else:
                            self._clear_mutable_consts(env)
                            if func_value.source is not None:
                                env[func_value.source] = False
                                self._set_const(
                                    env, func_value.source,
                                    mutated)
                            self._note_tracked_mutation(
                                env, func_value.source, recv,
                                mutated)
                            pure = True
        # Direct generator protocol: g.close() / g.send(x) /
        # g.__next__() / g.throw(...) transition the binding.
        if isinstance(func, ast.Attribute) and isinstance(
                func.value, ast.Name) and func.attr in (
                    "__next__", "send", "throw", "close"):
            known_obj, obj_value = self._get_const(
                env, func.value.id)
            if known_obj and isinstance(obj_value, _ConstGen):
                pure = True
                if func.attr == "close":
                    self._set_gen_state(
                        env, obj_value.token, (), True, True)
                elif func.attr in ("__next__", "send"):
                    remaining = obj_value.items[1:] \
                        if obj_value.items else obj_value.items
                    self._set_gen_state(
                        env, obj_value.token, remaining, True,
                        obj_value.closed or remaining == (),
                        pulled_delta=1)
                else:
                    self._set_gen_state(
                        env, obj_value.token, (), True, True)
        # Mutating method on a named mutable const with const
        # args: track the mutated value (d.pop("a") then
        # d.get("a") is proven), clear other mutable consts
        # that may alias it.
        if isinstance(func, ast.Attribute) \
                and func.attr in self._MUTATING_METHODS \
                and isinstance(func.value, ast.Name):
            known_obj, obj_value = self._get_const(
                env, func.value.id)
            known_args, call_args, call_kwargs = \
                self._const_call_args(node, env)
            if known_obj and isinstance(
                    obj_value, (list, dict, set, bytearray)) \
                    and known_args:
                mutated = self._copy_const(obj_value)
                try:
                    getattr(mutated, func.attr)(
                        *[self._copy_const(arg)
                          for arg in call_args],
                        **{key: self._copy_const(item)
                           for key, item in call_kwargs.items()})
                except Exception:
                    pass
                else:
                    self._clear_mutable_consts(env)
                    env[func.value.id] = False
                    self._set_const(env, func.value.id, mutated)
                    self._note_tracked_mutation(
                        env, func.value.id, obj_value, mutated)
                    pure = True
        if release_view is not None:
            pure = True
        if setattr_pure:
            pure = True
        # Defined function/class/instance/method call whose
        # result/body is unproven: never census clean past
        # it. A proven return/instantiation is pure.
        if known_func and isinstance(
                func_value, _ConstFunction):
            effective = self._effective_function(func_value)
            if effective is not None and (
                    effective["return_known"] or
                    effective["identity_arg"] is not None):
                pure = True
            elif func_value.body is None:
                # Unproven body may read **kwargs through a
                # closure/global: opaque. A body-eligible
                # function loads only params/bound/builtins,
                # so it cannot consume the schema dict.
                self.opaque = True
            if func_value.pure_body:
                pure = True
            if any(self._rebound_names.get(name) == "deleted"
                   for name in func_value.refs):
                # Closure cell emptied after definition:
                # calling may raise NameError, never clean.
                self.opaque = True
                pure = False
        elif known_func and isinstance(
                func_value, _ConstClass):
            known_args2, args2, kwargs2 = \
                self._const_call_args(node, env)
            count2, kwarg_names2 = self._call_arg_shape(
                node, env)
            _kind2, _result2, unknown2 = \
                self._class_instantiation(
                    func_value,
                    args2 if known_args2 else None,
                    kwargs2 if known_args2 else None,
                    arg_count=count2,
                    kwarg_names=kwarg_names2, token=id(node))
            if unknown2:
                self.opaque = True
            else:
                pure = True
        elif known_func and isinstance(
                func_value, _ConstInstance):
            known_args2, args2, kwargs2 = \
                self._const_call_args(node, env)
            count2, kwarg_names2 = self._call_arg_shape(
                node, env)
            _kind2, _result2, unknown2 = self._instance_call(
                func_value, args2 if known_args2 else None,
                kwargs2 if known_args2 else None,
                arg_count=count2, kwarg_names=kwarg_names2)
            if unknown2:
                self.opaque = True
            else:
                pure = True
        elif known_func and isinstance(
                func_value, _ConstBound) and isinstance(
                    func_value.obj, (_ConstInstance,
                                     _ConstClass)):
            where2, method2 = self._method_lookup(
                func_value.obj.cls if isinstance(
                    func_value.obj, _ConstInstance)
                else func_value.obj, func_value.attr)
            if where2 == "method":
                if method2.return_known or \
                        method2.identity_arg is not None:
                    pure = True
                elif method2.body is None:
                    self.opaque = True
                if method2.pure_body:
                    pure = True
        if self._suppress_ref(func, env) is not None:
            pure = True
        if known_pre and isinstance(
                pre_value, (_ConstExc, _ConstUnknown)):
            # Exception/object construction on const args
            # mutates nothing and raises nothing unproven.
            pure = True
        if isinstance(func, ast.Attribute) \
                and func.attr in self._PURE_METHODS:
            known_obj, _obj = self._const_value(func.value, env)
            if known_obj:
                pure = True
        # Consuming a provable iterator invalidates its binding:
        # a second next()/list() is unknown, never a replay.
        consumer_name = func.id if isinstance(func, ast.Name) \
            and func.id not in env else bound_builtin
        consuming = consumer_name in (
            self._LAZY_BUILTINS | {"next", "list", "tuple",
                                   "set", "frozenset", "dict",
                                   "sorted", "sum", "min",
                                   "max", "all", "any"})
        if consuming:
            for arg in node.args:
                if isinstance(arg, ast.Name) and self._is_poisoned(
                        env, arg.id):
                    self.opaque = True
                if isinstance(arg, ast.Name):
                    known_arg, arg_value = self._get_const(
                        env, arg.id)
                    if known_arg and isinstance(
                            arg_value, _ConstGen):
                        if consumer_name == "next":
                            remaining = arg_value.items[1:] \
                                if arg_value.items \
                                else arg_value.items
                            self._set_gen_state(
                                env, arg_value.token, remaining,
                                True, arg_value.closed
                                or remaining == (),
                                pulled_delta=1)
                        elif consumer_name in \
                                self._LAZY_BUILTINS:
                            # iter(g) is g; a derived lazy
                            # iterator shares its state, so the
                            # generator becomes unproven-exhausted
                            # only once actually pulled — mark
                            # started, items unproven.
                            if consumer_name != "iter":
                                self._set_gen_state(
                                    env, arg_value.token, None,
                                    True, arg_value.closed)
                        elif consumer_name in {"all", "any"}:
                            self._set_gen_state(
                                env, arg_value.token, None,
                                True, arg_value.closed)
                        else:
                            self._set_gen_state(
                                env, arg_value.token, (), True,
                                True)
                    elif known_arg and isinstance(
                            arg_value, _ConstIter):
                        if consumer_name == "next":
                            self._advance_marker(
                                env, arg.id,
                                arg_value.items[1:]
                                if arg_value.items is not None
                                else None,
                                pulled_delta=1)
                        elif consumer_name in \
                                self._LAZY_BUILTINS or \
                                consumer_name in {"all", "any"}:
                            # A derived iterator shares the
                            # state; the source binding itself
                            # becomes unknown (see
                            # _advance_marker for the rest).
                            # all/any may stop early likewise.
                            self._advance_marker(env, arg.id, None)
                        else:
                            self._advance_marker(
                                env, arg.id, ())
        if isinstance(func, ast.Attribute) \
                and func.attr == "__next__" \
                and isinstance(func.value, ast.Name) \
                and self._is_poisoned(env, func.value.id):
            self.opaque = True
        if isinstance(func, ast.Attribute) \
                and func.attr == "__next__" \
                and isinstance(func.value, ast.Name):
            known_obj, obj_value = self._get_const(
                env, func.value.id)
            if known_obj and isinstance(obj_value, _ConstIter):
                self._advance_marker(
                    env, func.value.id,
                    obj_value.items[1:]
                    if obj_value.items is not None else None,
                    pulled_delta=1)
        # it.__setstate__(n) / f = it.__setstate__; f(n):
        # remaining items follow the state, or the binding
        # becomes unknown when the state/sequence is unproven.
        setstate_name = None
        if isinstance(func, ast.Attribute) \
                and func.attr == "__setstate__" \
                and isinstance(func.value, ast.Name):
            setstate_name = func.value.id
        elif isinstance(func, ast.Name):
            known_fn, fn_value = self._get_const(
                env, func.id)
            if known_fn and isinstance(fn_value, _ConstBound) \
                    and fn_value.attr == "__setstate__" \
                    and fn_value.source is not None:
                setstate_name = fn_value.source
        if setstate_name is not None:
            known_obj, obj_value = self._get_const(
                env, setstate_name)
            if known_obj and isinstance(obj_value, _ConstIter):
                remaining = None
                if len(node.args) == 1 and not node.keywords:
                    known_state, state = self._const_value(
                        node.args[0], env)
                    if known_state:
                        remaining = \
                            self._iterator_setstate_remaining(
                                obj_value, state)
                self._advance_marker(
                    env, setstate_name, remaining)
                pure = True  # tracked transition, marker kept
        if isinstance(func, ast.Attribute) \
                and func.attr == "join" and node.args and \
                isinstance(node.args[0], ast.Name):
            known_arg, arg_value = self._get_const(
                env, node.args[0].id)
            if known_arg and isinstance(arg_value, _ConstGen):
                self._set_gen_state(
                    env, arg_value.token, (), True, True)
        if isinstance(func, ast.Name) and func.id == "print" \
                and func.id not in env:
            # print does not mutate its arguments, but it can
            # raise (BrokenPipeError/OSError) writing output.
            self._record_raise("generic")
        if not pure:
            self._clear_mutable_consts(env)
            self._record_raise("generic")  # call may raise
        elif not known_pre and not (
                self._suppress_ref(func, env) is not None
                or self._const_call_args(node, env)[0]):
            self._record_raise("generic")  # call may raise
        return exits

    def _walk_Subscript(self, node: ast.Subscript,
                        env: dict[str, bool]) -> set[str]:
        if self._alias_expr(env, node.value):
            self._bind_alias_expr(env, node.value)
            if not isinstance(node.ctx, ast.Load):
                # kwargs["x"] = 1 / del kwargs["x"] write without
                # reading the key: not consumption, not an escape.
                # The slice itself may still read (kwargs[kwargs[
                # "k"]] = 1), so walk it.
                exits = self.walk(node.slice, env)
                if "fall" in exits and isinstance(
                        node.ctx, ast.Del):
                    self._record_raise("generic")
                return exits
            if isinstance(node.slice, ast.Constant) and isinstance(
                    node.slice.value, str):
                self.consumed.add(node.slice.value)
                if self.declared_keys is not None and \
                        node.slice.value not in self.declared_keys:
                    self._record_raise("KeyError")
                    return {"raise:KeyError"}
                self._record_raise("generic")  # may KeyError
                return {"fall"}
            self.opaque = True
            exits = self.walk(node.slice, env)
            if "fall" in exits:
                self._record_raise("generic")
            return exits
        known_value, const_value = self._const_value(
            node.value, env)
        value_exits = self.walk(node.value, env)
        if "fall" not in value_exits:
            return value_exits
        slice_exits = self.walk(node.slice, env)
        exits = (value_exits - {"fall"}) | slice_exits
        if "fall" in exits:
            known_slice, const_slice = self._const_value(
                node.slice, env)
            if known_value and not isinstance(
                    node.ctx, ast.Load) and isinstance(
                        const_value, (_ConstInstance,
                                      _ConstClass)):
                # Defined __setitem__/__delitem__ (or the
                # metaclass hooks for a class object) decide
                # the store whatever the slice value is; the
                # twin dummy would mask their raise.
                dunder = "__delitem__" if isinstance(
                    node.ctx, ast.Del) else "__setitem__"
                argc = 1 if isinstance(
                    node.ctx, ast.Del) else 2
                if isinstance(const_value, _ConstInstance):
                    kind, _known, _result, state = \
                        self._protocol_call(
                            const_value, dunder, argc)
                    if kind is not None:
                        self._record_raise(kind)
                        return (exits - {"fall"}) | {
                            f"raise:{kind}"}
                    if state in ("method", "namespace",
                                 "unknown"):
                        return exits
                    if state == "missing" and \
                            const_value.base_value is None:
                        if const_value.complete:
                            self._record_raise("TypeError")
                            return (exits - {"fall"}) | {
                                "raise:TypeError"}
                        return exits
                else:
                    kind, _known, _result, state = \
                        self._class_protocol_call(
                            const_value, dunder, argc)
                    if kind is not None:
                        self._record_raise(kind)
                        return (exits - {"fall"}) | {
                            f"raise:{kind}"}
                    if state in ("method", "namespace",
                                 "unknown"):
                        return exits
                    if const_value.complete:
                        self._record_raise("TypeError")
                        return (exits - {"fall"}) | {
                            "raise:TypeError"}
                    return exits
            if known_value and known_slice:
                if isinstance(node.ctx, ast.Load):
                    kind = self._deterministic_raise(
                        node, env, {"value": const_value,
                                    "slice": const_slice})
                    if kind is None and isinstance(
                            const_value, dict):
                        kind = self._collision_eq_raise(
                            list(const_value), const_slice)
                else:
                    # Store/del probe with the assigned value
                    # when captured (bytearray/memoryview stores
                    # are value-typed: x[0] = 'a' raises,
                    # x[0] = 1 is live), else a type-appropriate
                    # placeholder so only index/slice/read-only
                    # raises prove: d["new"] = 1 is fine,
                    # d["missing"] del and x[9] = 1 raise.
                    kind = None
                    if isinstance(const_value, dict):
                        kind = self._collision_eq_raise(
                            list(const_value), const_slice)
                    if kind is None and isinstance(
                            const_value, bytearray) and \
                            self._bytearray_exported(
                                env,
                                node.value.id if isinstance(
                                    node.value, ast.Name)
                                else None, const_value):
                        if isinstance(node.ctx, ast.Del):
                            kind = "BufferError"
                        elif isinstance(const_slice, slice):
                            known_assigned2, assigned2 = \
                                self._subscript_target_values.get(
                                    id(node), (False, None))
                            if known_assigned2:
                                try:
                                    old_len = len(
                                        const_value[const_slice])
                                    new_len = len(assigned2)
                                except Exception:
                                    pass
                                else:
                                    if old_len != new_len:
                                        kind = "BufferError"
                    try:
                        if kind is not None:
                            raise BufferError(kind)
                        probe = self._copy_const(const_value)
                        if isinstance(node.ctx, ast.Del):
                            del probe[const_slice]
                        else:
                            known_assigned, assigned = \
                                self._subscript_target_values.pop(
                                    id(node), (False, None))
                            if known_assigned:
                                probe[const_slice] = \
                                    self._copy_const(assigned)
                            elif isinstance(const_slice, slice):
                                length = len(probe[const_slice])
                                if isinstance(probe, list):
                                    probe[const_slice] = \
                                        [None] * length
                                elif isinstance(
                                        probe, (bytearray,
                                                memoryview)):
                                    probe[const_slice] = \
                                        bytes(length)
                                else:
                                    probe[const_slice] = None
                            elif isinstance(
                                    probe, (bytearray, memoryview)):
                                probe[const_slice] = 0
                            else:
                                probe[const_slice] = None
                    except Exception as exc:
                        kind = type(exc).__name__
                if kind is not None:
                    self._record_raise(kind)
                    return (exits - {"fall"}) | {f"raise:{kind}"}
            else:
                self._record_raise("generic")  # may raise
        return exits

    def _walk_Compare(self, node: ast.Compare,
                      env: dict[str, bool]) -> set[str]:
        # Chained comparisons short-circuit: a provably false
        # link makes later comparators dead code.
        operands = [node.left, *node.comparators]
        possible: set[str] = set()
        prior_const_true = True
        captured: list[tuple[bool, Any]] = [
            self._const_value(operands[0], env)]
        left_exits = self.walk(operands[0], env)
        if "fall" not in left_exits:
            return left_exits
        possible |= left_exits - {"fall"}
        for index, op in enumerate(node.ops):
            left, right = operands[index], operands[index + 1]
            pre_right = dict(env)
            if self._alias_expr(env, right) and isinstance(
                    op, (ast.In, ast.NotIn)):
                self._bind_alias_expr(env, right)
                if isinstance(left, ast.Constant) and isinstance(
                        left.value, str):
                    self.consumed.add(left.value)
                else:
                    self.opaque = True
                right_exits: set[str] = {"fall"}
            else:
                if index > 0:
                    # Left operand was walked as the previous
                    # comparator; do not walk it twice.
                    pass
                right_exits = self.walk(right, env)
            captured.append(self._const_value(right, env))
            possible |= right_exits - {"fall"}
            if "fall" not in right_exits:
                if prior_const_true:
                    return right_exits | possible
                return {"fall"} | possible
            if not prior_const_true:
                # This comparator evaluated only if every prior
                # link held: its bindings prove nothing after.
                self._merge_branches(env, [pre_right, dict(env)])
            # Fold this link from values captured before the
            # right operand walked (its walrus must not rewrite
            # the left operand).
            known_left, left_value = captured[index]
            known_right, right_value = captured[index + 1]
            truth = None
            if known_left and known_right:
                compare_kind = self._compare_raise(
                    left_value, right_value, op)
                if compare_kind is not None:
                    self._record_raise(compare_kind)
                    if prior_const_true:
                        return possible | {
                            f"raise:{compare_kind}"}
                    return {"fall"} | possible | {
                        f"raise:{compare_kind}"}
            if isinstance(op, (ast.Is, ast.IsNot)):
                identity = self._identity_truth(left, right, env)
                if identity is not None:
                    truth = identity if isinstance(
                        op, ast.Is) else not identity
            if truth is None and known_left and known_right:
                proto = self._compare_result(
                    left_value, right_value, op)
                if proto[0]:
                    truth = self._truth_of_value(proto[1])
                elif isinstance(op, (ast.In, ast.NotIn)) and \
                        self._defined_iter_unknown(right_value):
                    truth = None  # twin contains may not end
                else:
                    try:
                        truth = self._apply_compare(
                            op, self._copy_const(left_value),
                            self._copy_const(right_value))
                    except Exception as exc:
                        kind = type(exc).__name__
                        self._record_raise(kind)
                        if prior_const_true:
                            return possible | {f"raise:{kind}"}
                        return {"fall"} | possible | {
                            f"raise:{kind}"}
            elif self._alias_expr(env, right) and isinstance(
                    op, (ast.In, ast.NotIn)) and isinstance(
                    left, ast.Constant) and isinstance(
                    left.value, str) \
                    and self.declared_keys is not None \
                    and left.value not in self.declared_keys:
                truth = isinstance(op, ast.NotIn)
            else:
                self._record_raise("generic")
            if truth is False:
                break  # later comparators are dead
            if truth is not True:
                prior_const_true = False
        return {"fall"} | possible


def _consumed_kwargs(fn: Any, var_kw: str,
                     declared_keys: set[str] | None = None,
                     ) -> tuple[set[str], bool]:
    """(literal keys consumed, opaque?) for the ``**var_kw`` dict.

    Scope-, rebind- and dead-code-aware (see ``_KwargsWalk``):
    shadowing in a nested scope, rebinding the dict, or reading it
    in dead code proves no consumption, and any escape of the dict
    (returned, iterated, unpacked, passed whole, forwarded) is
    opaque — consumption then cannot be enumerated and the verdict
    is unknown, not clean.
    """
    source = _handler_source(fn)
    if source is None:
        return set(), True
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set(), True
    root = next((node for node in tree.body if isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef))), None)
    walk = _KwargsWalk(declared_keys=declared_keys)
    walk.known_globals, walk.module_globals = \
        _handler_globals(fn)
    code = getattr(fn, "__code__", None)
    # A method handler closes over __class__; a plain nested
    # function inside a method also captures the cell, yet
    # zero-arg super() there still raises RuntimeError, so a
    # <locals> qualname never counts.
    walk.super_ok = code is not None and \
        "__class__" in getattr(code, "co_freevars", ()) and \
        "<locals>" not in getattr(fn, "__qualname__", "")
    if code is not None:
        # CO_FUTURE_ANNOTATIONS: nested signature / class-body
        # annotations are strings and never evaluate; without
        # it an undefined annotation name raises NameError at
        # definition time, before following code can read.
        walk.annotations_evaluate = not (
            getattr(code, "co_flags", 0) & 0x1000000)
    env = {var_kw: True}
    if root is not None:
        # Other parameters shadow builtins of the same name (a
        # handler parameter called ``eval`` is not the builtin).
        for name in _KwargsWalk._params(root.args):
            if name != var_kw:
                env[name] = False
        walk.local_names = _bound_names(root) | \
            _KwargsWalk._params(root.args)
        walk.global_names = _declared_names(root, ast.Global)
        walk.seen_bound = set(env)
        walk.walk_block(root.body, env)
    elif tree.body and isinstance(tree.body[0], ast.Expr) and \
            isinstance(tree.body[0].value, ast.Lambda):
        # A lambda handler: its body executes on dispatch.
        lam = tree.body[0].value
        for name in _KwargsWalk._params(lam.args):
            if name != var_kw:
                env[name] = False
        walk.seen_bound = set(env)
        walk.walk(lam.body, env)
    else:
        return set(), True
    return walk.consumed, walk.opaque


def schema_handler_report(spec: Any) -> SchemaHandlerReport:
    """One tool: does its advertised schema match its handler?"""
    name = str(getattr(spec, "name", "<unnamed>"))
    fn = getattr(spec, "fn", None)
    parameters = getattr(spec, "parameters", None) or {}
    if not isinstance(parameters, dict):
        raise ValueError(
            f"tool {name!r}: parameters must be a dict, got "
            f"{type(parameters).__name__}")
    schema_params = {str(p) for p in parameters}
    schema_required = {
        str(p) for p, entry in parameters.items()
        if isinstance(entry, dict) and entry.get("required")}
    exempt_params, opaque_reason = _exemptions(spec)
    if fn is None or not callable(fn):
        return SchemaHandlerReport(
            name, UNKNOWN, unknown_reason="handler is not callable")
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return SchemaHandlerReport(
            name, UNKNOWN,
            unknown_reason="handler signature cannot be read")
    params = list(signature.parameters.values())
    keyword_params = {
        p.name: p for p in params if p.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY)}
    posonly = [p for p in params
               if p.kind is inspect.Parameter.POSITIONAL_ONLY]
    var_pos = next((p.name for p in params if p.kind is
                    inspect.Parameter.VAR_POSITIONAL), None)
    var_kw = next((p.name for p in params if p.kind is
                   inspect.Parameter.VAR_KEYWORD), None)
    preset = set(fn.keywords or {}) if isinstance(
        fn, functools.partial) else set()
    findings: list[SchemaHandlerFinding] = []

    def add(category: str, param: str, detail: str = "") -> None:
        findings.append(SchemaHandlerFinding(category, param, detail))

    for variadic in (var_pos, var_kw):
        if variadic and variadic in schema_params:
            add("variadic_schema", variadic,
                "schema advertises the variadic parameter itself")
    for param in posonly:
        if param.name in schema_params:
            add("rejected", param.name,
                "positional-only: dispatch passes keywords")
        elif param.default is inspect.Parameter.empty:
            add("unreachable_required", param.name,
                "positional-only required parameter")
    # An unbound function whose first parameter is self/cls can never
    # be dispatched fn(**kwargs) without that argument.
    if params and params[0].name in {"self", "cls"} and \
            inspect.isfunction(fn) and \
            params[0].kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD,
                               inspect.Parameter.POSITIONAL_ONLY) and \
            params[0].default is inspect.Parameter.empty and \
            params[0].name not in schema_params:
        add("unreachable_required", params[0].name,
            "unbound handler: dispatch supplies no self/cls")

    consumed: set[str] = set()
    opaque = False
    if var_kw:
        consumed, opaque = _consumed_kwargs(
            fn, var_kw, declared_keys=schema_params)
    for param in sorted(schema_params):
        if param in (var_pos, var_kw) or param in {
                p.name for p in posonly}:
            continue  # already categorized above
        if param in preset:
            add("rejected", param,
                "preset by functools.partial: dispatch would pass "
                "it twice")
        elif param in keyword_params:
            handler_required = keyword_params[param].default is \
                inspect.Parameter.empty
            if handler_required != (param in schema_required):
                add("required_mismatch", param,
                    "handler required" if handler_required
                    else "schema required, handler has a default")
        elif var_kw:
            if param not in consumed and not opaque:
                add("swallowed_unconsumed", param,
                    "absorbed by **kwargs, consumed nowhere")
        else:
            add("rejected", param,
                "handler has no such keyword parameter and no "
                "**kwargs")
    for param, handler_param in sorted(keyword_params.items()):
        if param in schema_params or param in preset:
            continue
        if param in {"self", "cls"} and inspect.isfunction(fn):
            continue  # unreachable_required above owns this
        required = handler_param.default is inspect.Parameter.empty
        add("undeclared_accepted", param,
            "handler requires it" if required
            else "handler accepts it, schema hides it")
    for key in sorted(consumed):
        if key not in schema_params and key not in keyword_params:
            add("undeclared_consumed", key,
                "handler reads it from **kwargs, schema hides it")

    kept: list[SchemaHandlerFinding] = []
    exempted: list[SchemaHandlerFinding] = []
    for finding in findings:
        if finding.param in exempt_params:
            exempted.append(SchemaHandlerFinding(
                finding.category, finding.param,
                exempt_params[finding.param]))
        else:
            kept.append(finding)
    stale = sorted(set(exempt_params) - {f.param for f in findings})
    if stale:
        raise ValueError(
            f"tool {name!r}: schema_handler exemptions for {stale} "
            f"match no finding — remove the stale exemption instead "
            f"of letting it mask a future regression")
    unknown_reason = ""
    opaque_exempted = False
    if opaque and opaque_reason:
        # Censused, not silent: the exemption rides ``exempted``
        # and the census counts it separately.
        opaque_exempted = True
        exempted.append(SchemaHandlerFinding(
            "opaque", var_kw or "kwargs", opaque_reason))
    elif opaque_reason:
        raise ValueError(
            f"tool {name!r}: metadata['schema_handler']"
            f"['opaque_reason'] matches no opaque verdict — remove "
            f"the stale exemption instead of letting it mask a "
            f"future regression")
    if opaque and not opaque_reason:
        unknown_reason = (
            "handler forwards or dynamically reads **kwargs: "
            "consumption cannot be enumerated")
    status = FLAGGED if kept else (UNKNOWN if unknown_reason else CLEAN)
    return SchemaHandlerReport(
        tool=name, status=status, findings=tuple(kept),
        exempted=tuple(exempted), unknown_reason=unknown_reason,
        consumed_kwargs=tuple(sorted(consumed)),
        accepts_kwargs=bool(var_kw),
        opaque_exempted=opaque_exempted)


def schema_handler_census(specs: Iterable[Any]) -> dict[str, Any]:
    """Status + per-category counts over ``specs``, with findings.

    Category counts are reported both per tool (the ratchet unit: a
    tool either has the defect or not) and per parameter (the repair
    backlog size). Findings are carried sorted so the measurement
    artifact diffs cleanly between runs.
    """
    status_counts: Counter = Counter()
    category_tools: Counter = Counter()
    category_params: Counter = Counter()
    exempted_tools = 0
    opaque_exempted_tools = 0
    opaque_exempted: list[str] = []
    findings: list[str] = []
    unknown_tools: list[str] = []
    tools = 0
    for spec in specs:
        tools += 1
        report = schema_handler_report(spec)
        status_counts[report.status] += 1
        if report.exempted:
            exempted_tools += 1
        if report.opaque_exempted:
            opaque_exempted_tools += 1
            opaque_exempted.append(report.tool)
        seen: set[str] = set()
        for finding in report.findings:
            category_params[finding.category] += 1
            if finding.category not in seen:
                category_tools[finding.category] += 1
                seen.add(finding.category)
            findings.append(
                f"{report.tool}:{finding.category}:{finding.param}")
        if report.status == UNKNOWN:
            unknown_tools.append(report.tool)
    return {
        "tools": tools,
        "status": {status: status_counts[status]
                   for status in (CLEAN, FLAGGED, UNKNOWN)},
        "category_tools": {category: category_tools[category]
                           for category in SCHEMA_HANDLER_CATEGORIES},
        "category_params": {category: category_params[category]
                            for category in SCHEMA_HANDLER_CATEGORIES},
        "exempted_tools": exempted_tools,
        "opaque_exempted_tools": opaque_exempted_tools,
        "opaque_exempted": sorted(opaque_exempted),
        "findings": sorted(findings),
        "unknown_tools": sorted(unknown_tools),
    }
