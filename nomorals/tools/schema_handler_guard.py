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
a ratchet ceiling, never a guessed pass. The delegated surface is
also exported (:func:`delegated_parameter_specs`) so registration
can declare it instead of only censusing its absence; what cannot
be declared safely (private, credential-shaped, confirmation, or
context parameters) stays censused for the author to argue. An
author may exempt a
parameter (or the opaque verdict) only with a recorded reason in
``metadata["schema_handler"]``; exemptions are censused, not silent.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import inspect
import textwrap
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

__all__ = [
    "SCHEMA_HANDLER_CATEGORIES",
    "SchemaHandlerFinding",
    "SchemaHandlerReport",
    "delegated_parameter_specs",
    "schema_handler_census",
    "schema_handler_report",
]

#: Sentinel for "the delegate declares no default" in the metadata
#: :func:`delegated_parameter_specs` returns. Distinct from a real
#: default of ``None``.
NO_DEFAULT = object()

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
    # Literal consumption by a resolvable delegate the handler
    # forwards **kwargs to, absent from the schema. Split from the
    # direct category: the repair owner is the department dispatch
    # surface, and revealing it must not silently re-baseline the
    # direct ratchet.
    "undeclared_delegated",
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


def _resolve_callable(fn: Any, node: ast.expr) -> Any | None:
    """Resolve a call target in ``fn``'s globals/closure, or None.

    One-hop forwarding is the sync-wrapper shape — ``def tool(action,
    **kwargs): return asyncio.run(impl(action, **kwargs))`` — where
    the delegate's own literal consumption IS enumerable. Only a
    plain name or attribute chain resolvable from the handler's
    globals/closure is followed; anything computed stays opaque.
    """
    if isinstance(node, ast.Name):
        closure = {}
        code = getattr(fn, "__code__", None)
        cells = getattr(fn, "__closure__", None) or ()
        for var, cell in zip(
                getattr(code, "co_freevars", ()), cells,
                strict=False):
            with contextlib.suppress(ValueError):
                closure[var] = cell.cell_contents
        target = closure.get(
            node.id, getattr(fn, "__globals__", {}).get(node.id))
        return target if callable(target) else None
    if isinstance(node, ast.Attribute):
        base = _resolve_callable(fn, node.value)             if isinstance(node.value, ast.Name) else None
        if base is None:
            base = getattr(fn, "__globals__", {}).get(
                node.value.id) if isinstance(
                    node.value, ast.Name) else None
        target = getattr(base, node.attr, None)             if base is not None else None
        return target if callable(target) else None
    return None


def _merge_delegated_meta(
        meta: dict[str, dict[str, Any]], name: str,
        entry: dict[str, Any]) -> None:
    """Merge one delegated-parameter observation into ``meta``.

    The same name can arrive from several forwarding branches (or
    from a delegate signature and literal consumption). Conflicting
    defaults or annotations degrade to "unknown" (no default, no
    hint) rather than picking a winner: a declaration built on this
    metadata must never advertise a default only one branch honours.
    ``delegate_required`` survives only when every signature
    observation requires it and no literal observation (which cannot
    prove requirement) is mixed in.
    """
    existing = meta.get(name)
    if existing is None:
        meta[name] = dict(entry)
        return
    if existing["default"] is not NO_DEFAULT and \
            entry["default"] is not NO_DEFAULT and \
            existing["default"] != entry["default"]:
        existing["default"] = NO_DEFAULT
        existing["default_conflict"] = True
    elif existing["default"] is NO_DEFAULT and \
            not existing.get("default_conflict"):
        existing["default"] = entry["default"]
    if existing["annotation"] and entry["annotation"] and \
            str(existing["annotation"]) != str(entry["annotation"]):
        existing["annotation"] = ""
    elif not existing["annotation"]:
        existing["annotation"] = entry["annotation"]
    existing["delegate_required"] = bool(
        existing["delegate_required"] and entry["delegate_required"])
    existing["literal"] = bool(existing["literal"] or entry["literal"])


def _consumed_kwargs(
        fn: Any, var_kw: str, _depth: int = 0,
        _seen: frozenset = frozenset(),
) -> tuple[set[str], set[str], bool, dict[str, dict[str, Any]]]:
    """(direct, delegated, opaque?, delegated metadata) for kwargs.

    Tracks simple aliases (``params = kwargs``) and one-hop
    forwarding to a resolvable delegate, whose keyword parameters
    and literal ``**kwargs`` consumption are enumerated recursively
    (bounded depth, cycle-safe). Opaque means the dict escapes
    literal analysis: forwarded to an unresolvable callable, passed
    whole, iterated, or read with a non-literal key — consumption
    then cannot be enumerated and the verdict is unknown, not clean.
    Delegated metadata carries each delegated name's annotation,
    default (or ``NO_DEFAULT``), whether the delegate signature
    requires it, and whether it was seen only as literal
    consumption, so a caller can declare the delegated surface
    truthfully instead of merely censusing its absence.
    """
    source = _handler_source(fn)
    if source is None:
        return set(), set(), True, {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set(), set(), True, {}
    aliases = {var_kw}
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(
                    node.value, ast.Name) and node.value.id in aliases:
                for target in node.targets:
                    if isinstance(target, ast.Name) and \
                            target.id not in aliases:
                        aliases.add(target.id)
                        changed = True
    consumed: set[str] = set()
    delegated: set[str] = set()
    delegated_meta: dict[str, dict[str, Any]] = {}
    opaque = False
    for node in ast.walk(tree):
        # f(**kwargs) forwarding: follow a resolvable delegate.
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg is None and isinstance(
                        keyword.value, ast.Name) and \
                        keyword.value.id in aliases:
                    delegate = _resolve_callable(fn, node.func)
                    followed = False
                    if delegate is not None and _depth < 3 and \
                            id(delegate) not in _seen and \
                            id(delegate) != id(fn):
                        try:
                            delegate_params = list(
                                inspect.signature(
                                    delegate).parameters.values())
                        except (TypeError, ValueError):
                            delegate_params = None
                        if delegate_params is not None:
                            followed = True
                            delegate_var_kw = None
                            # Parameters the forwarding call already
                            # supplies (positionally or by explicit
                            # keyword) are not consumed from **kwargs.
                            supplied = {
                                kw.arg for kw in node.keywords
                                if kw.arg}
                            positional = [
                                param.name
                                for param in delegate_params
                                if param.kind in (
                                    inspect.Parameter.POSITIONAL_ONLY,
                                    inspect.Parameter
                                    .POSITIONAL_OR_KEYWORD)]
                            supplied.update(
                                positional[:len(node.args)])
                            for param in delegate_params:
                                if param.kind in (
                                        inspect.Parameter
                                        .POSITIONAL_OR_KEYWORD,
                                        inspect.Parameter.KEYWORD_ONLY) \
                                        and param.name not in supplied:
                                    delegated.add(param.name)
                                    _merge_delegated_meta(
                                        delegated_meta, param.name, {
                                            "annotation": (
                                                param.annotation
                                                if param.annotation is not
                                                inspect.Parameter.empty
                                                else ""),
                                            "default": (
                                                param.default
                                                if param.default is not
                                                inspect.Parameter.empty
                                                else NO_DEFAULT),
                                            "delegate_required": (
                                                param.default is
                                                inspect.Parameter.empty),
                                            "literal": False,
                                        })
                                elif param.kind is inspect.Parameter \
                                        .VAR_KEYWORD:
                                    delegate_var_kw = param.name
                            if delegate_var_kw:
                                sub_direct, sub_delegated, \
                                    sub_opaque, sub_meta = \
                                    _consumed_kwargs(
                                        delegate, delegate_var_kw,
                                        _depth + 1,
                                        _seen | {id(fn)})
                                delegated.update(sub_direct)
                                delegated.update(sub_delegated)
                                for sub_name in sub_direct:
                                    _merge_delegated_meta(
                                        delegated_meta, sub_name, {
                                            "annotation": "",
                                            "default": NO_DEFAULT,
                                            "delegate_required": False,
                                            "literal": True,
                                        })
                                for sub_name, sub_entry in \
                                        sub_meta.items():
                                    _merge_delegated_meta(
                                        delegated_meta, sub_name,
                                        sub_entry)
                                opaque = opaque or sub_opaque
                    if not followed:
                        opaque = True
            # kwargs passed whole as an argument.
            for arg in node.args:
                if isinstance(arg, ast.Name) and arg.id in aliases:
                    opaque = True
        # kwargs.get("x") / .pop("x") / dynamic key.
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Attribute) and isinstance(
                node.func.value, ast.Name) and \
                node.func.value.id in aliases:
            method = node.func.attr
            if method in {"get", "pop", "setdefault"}:
                if node.args and isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str):
                    consumed.add(node.args[0].value)
                else:
                    opaque = True
            elif method in {"items", "keys", "values", "copy",
                            "update", "clear"}:
                opaque = True
        # return/yield kwargs whole: the dict escapes to the caller.
        if isinstance(node, (ast.Return, ast.Yield)) and \
                isinstance(node.value, ast.Name) and \
                node.value.id in aliases:
            opaque = True
        # kwargs["x"] / kwargs[dynamic]
        if isinstance(node, ast.Subscript) and isinstance(
                node.value, ast.Name) and node.value.id in aliases:
            if isinstance(node.slice, ast.Constant) and isinstance(
                    node.slice.value, str):
                consumed.add(node.slice.value)
            else:
                opaque = True
        # "x" in kwargs
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and \
                isinstance(node.ops[0], (ast.In, ast.NotIn)) and \
                isinstance(node.comparators[0], ast.Name) and \
                node.comparators[0].id in aliases:
            if isinstance(node.left, ast.Constant) and isinstance(
                    node.left.value, str):
                consumed.add(node.left.value)
            else:
                opaque = True
    return consumed, delegated, opaque, delegated_meta


@functools.lru_cache(maxsize=4096)
def _delegated_parameter_specs_cached(
        fn: Any) -> tuple[tuple[str, tuple[tuple[str, Any], ...]], ...]:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return ()
    var_kw = next(
        (p.name for p in signature.parameters.values()
         if p.kind is inspect.Parameter.VAR_KEYWORD), None)
    if not var_kw:
        return ()
    _direct, _delegated, _opaque, meta = _consumed_kwargs(fn, var_kw)
    return tuple(
        (name, tuple(sorted(entry.items())))
        for name, entry in sorted(meta.items()))


def delegated_parameter_specs(fn: Any) -> dict[str, dict[str, Any]]:
    """Delegated parameter surface of a ``**kwargs`` handler.

    For a handler that forwards ``**kwargs`` to a resolvable
    delegate, returns ``{name: {annotation, default,
    delegate_required, literal}}`` for every parameter the delegate
    consumes from the forwarded dict — its unsupplied keyword
    parameters plus literal consumption of its own ``**kwargs``,
    recursively. ``default`` is ``NO_DEFAULT`` when the delegate
    declares none (or branches conflict). An unresolvable or dynamic
    forward contributes nothing: that surface stays unknown, never
    guessed. Cached per handler object; registration and the census
    share the derivation.
    """
    if fn is None or not callable(fn):
        return {}
    try:
        cached = _delegated_parameter_specs_cached(fn)
    except TypeError:
        # Unhashable callable object: derive uncached.
        try:
            signature = inspect.signature(fn)
        except (TypeError, ValueError):
            return {}
        var_kw = next(
            (p.name for p in signature.parameters.values()
             if p.kind is inspect.Parameter.VAR_KEYWORD), None)
        if not var_kw:
            return {}
        return _consumed_kwargs(fn, var_kw)[3]
    return {name: dict(entry) for name, entry in cached}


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
    delegated: set[str] = set()
    opaque = False
    if var_kw:
        consumed, delegated, opaque, _meta = _consumed_kwargs(fn, var_kw)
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
            if param not in consumed and param not in delegated \
                    and not opaque:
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
    for key in sorted(delegated - consumed):
        if key not in schema_params and key not in keyword_params:
            add("undeclared_delegated", key,
                "delegate reads it from forwarded **kwargs, "
                "schema hides it")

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
    if opaque and not opaque_reason:
        unknown_reason = (
            "handler forwards or dynamically reads **kwargs: "
            "consumption cannot be enumerated")
    status = FLAGGED if kept else (UNKNOWN if unknown_reason else CLEAN)
    return SchemaHandlerReport(
        tool=name, status=status, findings=tuple(kept),
        exempted=tuple(exempted), unknown_reason=unknown_reason,
        consumed_kwargs=tuple(sorted(consumed | delegated)),
        accepts_kwargs=bool(var_kw))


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
    findings: list[str] = []
    unknown_tools: list[str] = []
    tools = 0
    for spec in specs:
        tools += 1
        report = schema_handler_report(spec)
        status_counts[report.status] += 1
        if report.exempted:
            exempted_tools += 1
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
        "findings": sorted(findings),
        "unknown_tools": sorted(unknown_tools),
    }
