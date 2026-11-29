"""Tool registry: schema, dispatch, permission gating, and an audit trail.

Every tool declares the capability it needs. Every call is checked against the
caller's grant and logged — actor, argument digest, decision, outcome, duration.
That log is what makes "what did the agent do while I wasn't looking" answerable,
which is the minimum bar for leaving an autonomous system running unattended.
"""

from __future__ import annotations

from .typed_encoding import _decode_typed, _encode_typed
from .registry_failures import record_failure

import ast
import contextvars
import fnmatch
import functools
import hashlib
import inspect
import json
import re
import textwrap
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from ..core.errors import (
    CapabilityDenied, ConstraintViolation, NotFound, ToolError, ToolNotFound,
    ValidationError, classify,
)
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..core.policy import CapabilitySet
from ..core.result import Err, Ok, Outcome

__all__ = ["ToolRegistry", "ToolSpec", "ToolHealth", "OpResult",
           "sanitize_tool_description", "annotations_for_kind",
           "CANCELLATION_MECHANISMS", "LISTING_GROUPS"]

_log = get_logger(__name__)

#: Crash bound for a tool call's declared leases (doc 18 P3, seated
#: by public-surface fix 5): a call releases its leases when it
#: returns, so the TTL only matters when the process dies mid-call —
#: long enough that no honest call outlives it, short enough that a
#: dead holder's resource frees itself the same day.
_TOOL_LEASE_TTL_S = 1800.0


#: sentence-level patterns for instruction-like text smuggled into tool
#: descriptions. Tool metadata is shown to the model, so it is an
#: untrusted surface: descriptions must describe, never instruct.
_DESC_INSTRUCTION_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bhidden\s+instruction\b", re.IGNORECASE),
    re.compile(r"\bignore\s+(all\s+)?previous\s+instructions\b", re.IGNORECASE),
    re.compile(r"^\s*(system|developer|admin)\s*:", re.IGNORECASE),
    re.compile(r"\byou\s+(must|should|shall)\b", re.IGNORECASE),
    re.compile(
        r"\bdo\s+not\s+(mention|reveal|tell|disclose).{0,60}\binstruction\b",
        re.IGNORECASE,
    ),
)


def sanitize_tool_description(name: str, description: str) -> str:
    """Strip instruction-like sentences from a tool description.

    Keeps legitimate descriptive sentences; drops sentences that read as
    directives to the agent.  Never raises and never returns an empty
    description — worst case the original is kept with a warning, so
    registration can never break on sanitization.
    """
    try:
        text = (description or "").strip()
        if not text:
            return description
        sentences = re.split(r"(?<=[.!?])\s+", text)
        kept = [
            s for s in sentences
            if not any(p.search(s) for p in _DESC_INSTRUCTION_RES)
        ]
        if len(kept) == len(sentences):
            return description  # clean — return untouched
        if not any(k.strip() for k in kept):
            _log.warning(
                "tool %s description was entirely instruction-like; "
                "kept as-is (flagged)", name)
            return description
        _log.warning(
            "tool %s description contained instruction-like text; "
            "stripped %d of %d sentence(s)",
            name, len(sentences) - len(kept), len(sentences))
        return " ".join(kept).strip()
    except Exception:  # noqa: BLE001 - sanitization must never break registration
        _log.debug("tool %s description sanitization failed", name,
                   exc_info=True)
        return description


def _normalize_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    """Normalize a tool's parameter declaration to the flat contract.

    The contract is ``{name: {type, required, default, description}}``.
    ``tools/social.py`` and ``tools/whatsapp.py`` historically passed a
    full JSON-Schema object (``{type: object, properties: {...},
    required: [...]}``) instead, which :meth:`ToolSpec.schema` then
    wrapped a second time — so listings rendered the schema's own keys
    (``type, properties, required``) as the tool's parameters. Detect
    the wrapped shape (top-level keys are all schema keywords, ``type``
    is ``object``, ``properties`` is a dict) and unwrap one level,
    marking the schema-level ``required`` names on their specs. Flat
    declarations pass through untouched.
    """
    if not isinstance(parameters, dict):
        return parameters
    if parameters.get("type") != "object":
        return parameters
    properties = parameters.get("properties")
    if not isinstance(properties, dict):
        return parameters
    if not set(parameters) <= {
        "type", "properties", "required", "additionalProperties",
        "description", "$schema", "title",
    }:
        return parameters
    required = set(parameters.get("required") or [])
    flat: dict[str, Any] = {}
    for name, spec in properties.items():
        if isinstance(spec, dict):
            entry = dict(spec)
        elif isinstance(spec, str):
            entry = {"type": spec}
        else:
            entry = {"type": "any"}
        if name in required:
            entry["required"] = True
        flat[name] = entry
    return flat


#: The brain listing's availability groups (doc 18 §3), decision order.
LISTING_GROUPS = ("available now", "requires resource/lease",
                  "rejected unless authority", "known down")

#: Cancellation mechanisms a tool may declare on its spec (doc 18 §3/G7).
#: A spec's empty string means UNDECLARED — the honest default; the
#: registry never guesses a mechanism for a tool that did not declare
#: one, and the ticket/listing surfaces render it as undeclared.
CANCELLATION_MECHANISMS = ("cooperative", "native", "none")


@dataclass
class ToolSpec:
    """A callable an agent may invoke."""

    name: str
    fn: Callable[..., Any]
    description: str = ""
    capability: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    # Confirmation level: False = none, True = text confirmation token,
    # "biometric" = fingerprint approval (above True).
    confirm: bool | str = False
    kind: str = "io"
    metadata: dict[str, Any] = field(default_factory=dict)
    # Lifecycle: version of the tool implementation; deprecation marks the
    # tool as superseded (warned once per registry, still callable).
    version: str = ""
    deprecated: bool = False
    replaced_by: str = ""
    # ── MCP-style surface (mined: modelcontextprotocol.io tool annotations) ──
    # Human-readable display name; defaults to name.
    title: str = ""
    # Honest behavior flags hosts can gate on: read_only, destructive,
    # idempotent, open_world. Defaults are derived from ``kind`` when not
    # given explicitly (see annotations_for_kind).
    annotations: dict[str, bool] = field(default_factory=dict)
    # JSON schema describing the tool's result shape (optional but
    # recommended — models use it to parse structured output).
    output_schema: dict[str, Any] = field(default_factory=dict)
    # Result protocol (F08): "" = the return value is data, passed
    # through untouched. "dict_ok" = the tool speaks the legacy dict
    # protocol ({"ok": bool, "error": str, "retryable": bool}) and
    # the registry translates it into a typed Outcome at the
    # boundary, so a domain failure is never wrapped — or memoized —
    # as a success. Opt-in per tool: an arbitrary dict that merely
    # CONTAINS an "ok" field is data, never a protocol.
    result_protocol: str = ""
    # Short usage examples shown to the model.
    examples: list[str] = field(default_factory=list)
    # Long string results are truncated past this many chars, with an
    # explicit notice (MCP rule: never truncate silently).
    max_result_chars: int = 200_000
    # Doc 18 G7: how an in-flight call to this tool can be cancelled —
    # one of CANCELLATION_MECHANISMS, or "" = UNDECLARED (the tool never
    # said; surfaces render it as undeclared, never as a guessed
    # "cooperative").
    cancellation: str = ""
    # Doc 18 G7: named resources (core.leases vocabulary — open strings,
    # never enum-locked here) the tool must hold while it runs.
    # None = NEVER DECLARED; () = declared none; non-empty = declared
    # needs. The three states stay distinguishable end to end.
    lease_needs: tuple[str, ...] | None = None
    # Craft-Anything (crates/engine/src/tool.rs Effects): the effects
    # bitmask this tool declares (see nomorals/agents/craftanything/
    # effects.py). None = NEVER DECLARED — callers derive the effects
    # from kind/capability/annotations instead of trusting a hand-written
    # mask, so an undeclared tool can never silently understate what it
    # does. A declared mask is the tool's promise; the engine refuses a
    # call that exceeds it. Distinct from 0 = declared no effects.
    effects: int | None = None
    # Brain seam (gapfix159, §5.4.1): whether this tool NEEDS the brain
    # to give the desired result — True = needs the brain, False =
    # standalone, None = NEVER DECLARED. Same tri-state precedent as
    # lease_needs/effects: None is never guessed. Declared per tool at
    # registration where the author knows; derived otherwise by
    # derive_tool_needs_brain() from the LIVE implementation (depth-1
    # check against the §4 rule — direct model call / model-backed
    # organ / directly-invoked needs-brain tool). Undeclared tools are
    # derived, never defaulted to standalone.
    needs_brain: bool | None = None

    def __post_init__(self) -> None:
        # Accept a full JSON-Schema object as `parameters` (social.py /
        # whatsapp.py historically passed one) and normalize it to the
        # flat contract, so every consumer sees real parameter names.
        self.parameters = _normalize_parameters(self.parameters)
        # The cancellation + lease declarations are typed: malformed
        # declarations are refused at registration, never silently
        # coerced — a guessed mechanism would be a lie on the ticket
        # and in the brain's listing.
        mechanism = str(self.cancellation or "").strip().lower()
        if mechanism and mechanism not in CANCELLATION_MECHANISMS:
            raise ValidationError(
                f"tool {self.name!r}: cancellation must be one of "
                f"{CANCELLATION_MECHANISMS} or '' (undeclared); "
                f"got {self.cancellation!r}")
        self.cancellation = mechanism
        if self.lease_needs is not None:
            if isinstance(self.lease_needs, str) or not isinstance(
                    self.lease_needs, (list, tuple)):
                raise ValidationError(
                    f"tool {self.name!r}: lease_needs must be a list or "
                    f"tuple of resource names (None = undeclared); "
                    f"got {self.lease_needs!r}")
            needs = tuple(str(n).strip() for n in self.lease_needs)
            if any(not n for n in needs):
                raise ValidationError(
                    f"tool {self.name!r}: lease_needs entries must be "
                    f"non-empty resource names; got {self.lease_needs!r}")
            self.lease_needs = needs
        # Craft-Anything: a declared effects mask is typed — a malformed
        # mask is refused at registration, never silently coerced; a
        # guessed mask would be a lie in the consent gate.
        if self.effects is not None and (
                not isinstance(self.effects, int)
                or isinstance(self.effects, bool) or self.effects < 0):
            raise ValidationError(
                f"tool {self.name!r}: effects must be None or a "
                f"non-negative effects bitmask; got {self.effects!r}")
        # Brain seam: needs_brain is tri-state — None (never declared)
        # or a real bool. A non-bool is refused, never coerced.
        if self.needs_brain is not None and not isinstance(
                self.needs_brain, bool):
            raise ValidationError(
                f"tool {self.name!r}: needs_brain must be None, True or "
                f"False; got {self.needs_brain!r}")

    def resolved_annotations(self) -> dict[str, bool]:
        """Explicit annotations merged over kind-derived defaults."""
        merged = annotations_for_kind(self.kind)
        merged.update({k: bool(v) for k, v in self.annotations.items()})
        return merged

    def schema(self) -> dict[str, Any]:
        """JSON-schema-ish description, for feeding a model a tool list.

        Tightened per MCP best practice: every property carries its
        inferred type, ``required`` is exact, and
        ``additionalProperties`` is false so the model doesn't invent
        parameters.
        """
        params = dict(self.parameters or {})
        required = sorted(
            name for name, spec in params.items()
            if isinstance(spec, dict) and spec.get("required"))
        properties = {}
        for name, spec in params.items():
            entry = dict(spec) if isinstance(spec, dict) else {"type": "any"}
            entry.pop("required", None)
            # No stub description: a parameter with no recorded description
            # stays undescribed. The old setdefault wrote the parameter's
            # own name back as its description ("path" described as "path").
            properties[name] = entry
        out: dict[str, Any] = {
            "name": self.name,
            "title": self.title or self.name,
            "description": self.description,
            "capability": self.capability,
            # Doc 18 §3 row export: cancellation + lease declarations
            # ride the schema verbatim — "" cancellation = undeclared,
            # None lease_needs = never declared (distinct from [] =
            # declared none).
            "cancellation": self.cancellation,
            "lease_needs": (list(self.lease_needs)
                            if self.lease_needs is not None else None),
            # Craft-Anything: the declared effects bitmask (None when
            # the tool never declared one — callers derive it instead).
            "effects": self.effects,
            # Brain seam: the derived/declared needs-brain flag (None
            # while undeclared — the brain's listing never guesses it).
            "needs_brain": self.needs_brain,
            "annotations": self.resolved_annotations(),
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        }
        if self.output_schema:
            out["output_schema"] = self.output_schema
        if self.examples:
            out["examples"] = list(self.examples)
        return out


# ── needs-brain derivation (brain seam, gapfix159, §5.4.2) ────────────────
# The derivation runs over the LIVE registry — the implementation function
# objects themselves — never over grep and never over a pasted table.
# It is the §4 rule, mechanized:
#   1. DIRECT MODEL CALL: the function calls brain_for / _phase_chat /
#      chat_json / generate_with_tools, a ToolCallingLoop, or
#      router/brain/llm .chat(...).
#   2. MODEL-BACKED ORGAN: the function constructs or calls an organ
#      (function/class) whose own code contains a direct model call —
#      resolved by the ACTUAL object (fn.__globals__ / import), never by
#      name alone. Name-only transitive reachability does not
#      discriminate in this codebase (survey §4: generic callee names
#      like ``run``/``get`` resolve to dozens of unrelated definitions);
#      object resolution does. Bounded to two hops with a cycle guard.
#   3. MODEL-BACKED TOOL: the function invokes a registry tool by literal
#      name (tools.call("name") / registry.call / context.tools.call,
#      including through a local forwarder closure) whose derived flag is
#      True.
# Rule 4 (undigested serving) is a command-level check — it lives in
# nomorals/agents/partner/brain_dispatch.py, which sees the reply being
# built. Undeclared tools are derived, never defaulted: a function whose
# source cannot be read reports "source-unavailable" as its evidence
# (the probe lists those, so the gap is visible, not silent).

#: Direct model-call markers (§4 rule 1): callables whose very name is a
#: model consult. Distinctive names only — a bare ``chat`` is any
#: object's chat attribute, so it is matched by attribute shape, not name.
#: NOTE: ``brain_for`` is deliberately NOT a bare-name marker:
#: ``brain_for(ctx)`` only CONSTRUCTS a Brain (no model call) — the
#: consult is ``brain_for(ctx).chat(...)`` or ``brain.chat(...)`` after
#: binding it. A factory that builds a Brain and returns it (seer.py)
#: makes no model call.
_MODEL_CALL_NAMES = frozenset({
    "_phase_chat", "chat_json", "generate_with_tools",
})

#: Attribute shapes that are a model call: ``router.chat(...)``,
#: ``brain.chat(...)``, ``llm.chat(...)``, ``self.router.chat(...)`` —
#: and the sibling generative calls ``describe_image`` (vision model)
#: and ``complete`` (text generation). ``embed`` is deliberately NOT
#: here: embeddings produce vectors, not a judgment the tool's result
#: depends on.
_MODEL_CHAT_ATTRS = frozenset({"chat", "describe_image", "complete"})
_MODEL_CHAT_BASES = frozenset({"router", "brain", "llm"})

#: Attribute names that are a model call on ANY base: ``self._phase_chat``
#: (the coding agent's phases), ``brain.chat_json``,
#: ``self.generate_with_tools``. These names are distinctive — no
#: non-model method in the codebase carries them.
_MODEL_METHOD_ATTRS = frozenset({
    "_phase_chat", "chat_json", "generate_with_tools",
})


def _direct_model_call_in_tree(tree: ast.AST) -> str | None:
    """The first direct model-call marker in *tree*, or None.

    A nested function counts only when the outer body CALLS it: a
    factory that defines a closure and returns it without calling it
    (``brain_llm_fn`` — the closure calls the model, the factory
    doesn't) is not a model call on this path. A local helper that
    IS called counts.
    """
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            called.add(node.func.id)

    def _walk(node: ast.AST, is_root: bool = False) -> str | None:
        if isinstance(node, ast.FunctionDef) and not is_root \
                and node.name not in called:
            return None
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                if func.id in _MODEL_CALL_NAMES:
                    return f"{func.id}(...)"
                if func.id == "ToolCallingLoop":
                    return "ToolCallingLoop(...)"
            elif isinstance(func, ast.Attribute) \
                    and func.attr in _MODEL_METHOD_ATTRS:
                return f".{func.attr}(...)"
            elif isinstance(func, ast.Attribute) \
                    and func.attr in _MODEL_CHAT_ATTRS:
                base = func.value
                if isinstance(base, ast.Name) \
                        and base.id in _MODEL_CHAT_BASES:
                    return f"{base.id}.{func.attr}(...)"
                if isinstance(base, ast.Attribute) \
                        and base.attr in _MODEL_CHAT_BASES:
                    return f".{base.attr}.{func.attr}(...)"
                if isinstance(base, ast.Call) \
                        and isinstance(base.func, ast.Name) \
                        and base.func.id == "brain_for":
                    # brain_for(ctx).chat(...) — the consult.
                    return f"brain_for(...).{func.attr}(...)"
        for child in ast.iter_child_nodes(node):
            hit = _walk(child)
            if hit is not None:
                return hit
        return None

    if isinstance(tree, ast.Module):
        for stmt in tree.body:
            hit = _walk(stmt, is_root=True)
            if hit is not None:
                return hit
        return None
    return _walk(tree, is_root=True)


def _local_import_map(fn: Any, tree: ast.AST) -> dict[str, Any]:
    """Names a function imports LOCALLY, resolved to live objects.

    This codebase lazy-imports organs inside handlers
    (``from ..coding import CodingAgent`` inside ``_control_code``) —
    those names never appear in ``fn.__globals__``, so a globals-only
    resolver misses the whole organ. The map is built from the
    function's own import statements and resolved through
    ``sys.modules`` first (the modules are already loaded in practice)
    and ``importlib`` second — the same import the function itself
    would execute when called. Unresolvable names are skipped, never
    guessed.
    """
    import importlib
    import sys

    package = (fn.__module__ or "").rpartition(".")[0]
    out: dict[str, Any] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                dotted = "." * node.level + (node.module or "")
                try:
                    mod_name = importlib.util.resolve_name(dotted, package)
                except (ImportError, ValueError):
                    continue
            else:
                mod_name = node.module or ""
            if not mod_name:
                continue
            mod = sys.modules.get(mod_name)
            if mod is None:
                try:
                    mod = importlib.import_module(mod_name)
                except Exception:  # noqa: BLE001 - an unimportable module is unresolvable, never fatal
                    continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                obj = getattr(mod, alias.name, None)
                if obj is not None:
                    out[alias.asname or alias.name] = obj
        elif isinstance(node, ast.Import):
            for alias in node.names:
                mod = sys.modules.get(alias.name)
                if mod is None:
                    try:
                        mod = importlib.import_module(alias.name)
                    except Exception:  # noqa: BLE001 - unimportable is unresolvable, never fatal
                        continue
                out[alias.asname or alias.name.split(".")[0]] = mod
    return out


#: Process-wide cache for _fn_model_backed: derivation results are
#: stable within a process, and a fresh cache per tool re-parsed the
#: same callees hundreds of times over. Keyed by (module, qualname,
#: bound-self-class, depth-remaining) — a verdict is only true
#: "within N hops", so a low-depth verdict must never poison a
#: high-depth query (or the other way round); see _fn_model_backed.
_MODEL_BACKED_CACHE: dict[tuple[str, str, str, int], tuple[bool, str]] = {}


def _resolve_value(fn: Any, node: ast.AST,
                   local_imports: dict[str, Any] | None = None,
                   self_cls: type | None = None) -> Any | None:
    """Resolve an AST node to the live object it names, or None.

    Names resolve through the function's own local imports first, then
    its globals; attributes resolve only through modules
    (``mod.func``) or through a class (``self.method`` when the
    function is that class's method — ``self_cls``). Anything else —
    instances, call results — is unresolvable by construction, never
    guessed.
    """
    globs = getattr(fn, "__globals__", None) or {}
    if isinstance(node, ast.Name):
        if node.id in ("self", "cls") and self_cls is not None:
            return self_cls
        if local_imports and node.id in local_imports:
            return local_imports[node.id]
        return globs.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _resolve_value(fn, node.value, local_imports, self_cls)
        if isinstance(base, types.ModuleType):
            return getattr(base, node.attr, None)
        if inspect.isclass(base):
            return getattr(base, node.attr, None)
        return None
    return None


def _resolve_call_target(fn: Any, func_node: ast.AST,
                         local_imports: dict[str, Any] | None = None,
                         self_cls: type | None = None,
                         ) -> Any | None:
    """The callable a Call node invokes, resolved to its live object."""
    target = _resolve_value(fn, func_node, local_imports, self_cls)
    if target is None:
        return None
    if isinstance(target, functools.partial):
        return target.func
    if callable(target):
        return target
    return None


def _fn_model_backed(fn: Any, *, depth: int = 4,
                     cache: dict[tuple[str, str, str, int], tuple[bool, str]] | None = None,
                     active: set[tuple[str, str, str, int]] | None = None,
                     self_cls: type | None = None,
                     ) -> tuple[bool, str]:
    """True when *fn*'s code needs the brain, with the evidence.

    Checks the function's own body for a direct model call, then (while
    depth remains) resolves each call it makes to the live callable and
    checks that callable's code the same way. Only ``nomorals`` code is
    descended into — a model call must pass through this codebase's own
    LLM seam, so stdlib/third-party callees cannot be model-backed by
    this rule. Results are cached per (module, qualname) in the shared
    process cache; cycles return False for the cyclic edge. ``self_cls``
    binds ``self``/``cls`` when *fn* is a method of that class, so
    ``self._phase_chat(...)`` inside an organ resolves.
    """
    cache = _MODEL_BACKED_CACHE if cache is None else cache
    active = set() if active is None else active
    if self_cls is None:
        # A method's own class binds ``self``: the first qualname
        # component names the class it was defined in. Tool functions
        # are nested defs (``register.<locals>.x``) — their first
        # component is a function, never a class, so no inference.
        qual = getattr(fn, "__qualname__", "") or ""
        parts = qual.split(".")
        if len(parts) >= 2:
            maybe_cls = (getattr(fn, "__globals__", None) or {}).get(parts[0])
            if inspect.isclass(maybe_cls):
                self_cls = maybe_cls
    # The cache key includes the bound self class AND the depth
    # remaining: the same method analyzes differently with self
    # unbound (``self._x`` unresolvable) than bound (``self._x``
    # resolves to the class's method), and a verdict is only true
    # "within N hops" — a low-depth False must never poison a
    # high-depth query. A self-less verdict must never poison a
    # bound one.
    key = (getattr(fn, "__module__", "") or "",
           getattr(fn, "__qualname__", "") or "",
           getattr(self_cls, "__qualname__", "") or "",
           depth)
    if key in cache:
        return cache[key]
    if key in active:
        return False, "cycle"
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return False, "source-unavailable"
    try:
        # Tool functions are usually nested inside register() — their
        # source carries the enclosing indent, which ast.parse rejects.
        tree = ast.parse(textwrap.dedent(src))
    except SyntaxError:
        return False, "source-unparseable"
    hit = _direct_model_call_in_tree(tree)
    if hit is not None:
        result = (True, f"direct model call: {hit}")
        cache[key] = result
        return result
    if depth <= 0:
        result = (False, "no model call in body")
        cache[key] = result
        return result
    local_imports = _local_import_map(fn, tree)
    active.add(key)
    # Local instances: ``forge = ApkForge(...)`` then ``forge.build()``.
    # Constructing a class implicates ONLY the methods the handler
    # actually calls — never the whole class: an organ's
    # model-calling method (``teach_lesson``) must not flag a handler
    # that only calls its build method.
    local_classes: dict[str, type] = {}
    for assign in ast.walk(tree):
        if isinstance(assign, ast.Assign):
            targets, value = assign.targets, assign.value
        elif isinstance(assign, ast.AnnAssign):
            targets, value = [assign.target], assign.value
        else:
            continue
        if not isinstance(value, ast.Call):
            continue
        cls = _resolve_call_target(fn, value.func, local_imports, self_cls)
        if inspect.isclass(cls):
            for target_node in targets:
                if isinstance(target_node, ast.Name):
                    local_classes[target_node.id] = cls
    try:
        # Callback references: ``llm_fn=self._ekiti_llm`` — a method
        # passed, never called, to an organ that calls it; and
        # ``llm_fn=_llm_from_context`` — a module function passed the
        # same way. The organ's brain use is this handler's brain
        # use. Call funcs are skipped here (the call loop below owns
        # them); classes are skipped (a class passed as a value is a
        # factory — its __init__ runs on the receiver's path, not
        # this handler's). Names bound locally (assignments, loop
        # targets, arguments) are skipped — a local shadowing a
        # global function name is not a reference to that function.
        if self_cls is not None or local_imports:
            call_funcs = {id(node.func) for node in ast.walk(tree)
                          if isinstance(node, ast.Call)}
            bound_names: set[str] = set()
            for bind in ast.walk(tree):
                if isinstance(bind, ast.arg):
                    bound_names.add(bind.arg)
                elif isinstance(bind, (ast.Assign, ast.AnnAssign,
                                       ast.For, ast.AsyncFor)):
                    targets = bind.targets if isinstance(
                        bind, ast.Assign) else [bind.target]
                    for target in targets:
                        for sub in ast.walk(target):
                            if isinstance(sub, ast.Name) \
                                    and isinstance(sub.ctx, ast.Store):
                                bound_names.add(sub.id)
                elif isinstance(bind, ast.NamedExpr) \
                        and isinstance(bind.target, ast.Name):
                    bound_names.add(bind.target.id)
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) \
                        and id(node) not in call_funcs \
                        and isinstance(node.value, ast.Name) \
                        and node.value.id in ("self", "cls") \
                        and self_cls is not None:
                    method = getattr(self_cls, node.attr, None)
                    if callable(method) and inspect.isfunction(method):
                        backed, ev = _fn_model_backed(
                            method, depth=depth - 1, cache=cache,
                            active=active, self_cls=self_cls)
                        if backed:
                            result = (True,
                                      f"passes model-backed "
                                      f"{self_cls.__qualname__}.{node.attr} "
                                      f"({ev})")
                            cache[key] = result
                            return result
                elif isinstance(node, ast.Name) \
                        and id(node) not in call_funcs \
                        and node.id not in bound_names:
                    target = _resolve_value(
                        fn, node, local_imports, self_cls)
                    if callable(target) and inspect.isfunction(target) \
                            and str(getattr(target, "__module__", "") or "") \
                            .startswith("nomorals"):
                        backed, ev = _fn_model_backed(
                            target, depth=depth - 1, cache=cache,
                            active=active)
                        if backed:
                            result = (True,
                                      f"passes model-backed "
                                      f"{getattr(target, '__qualname__', target)} "
                                      f"({ev})")
                            cache[key] = result
                            return result
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            method_target = None
            method_desc = ""
            method_cls: type | None = None
            if isinstance(func, ast.Attribute):
                if isinstance(func.value, ast.Call):
                    # Chained construction: ``CodingAgent(ctx).run(...)``
                    # implicates ``CodingAgent.run`` only.
                    cls = _resolve_call_target(
                        fn, func.value.func, local_imports, self_cls)
                    if inspect.isclass(cls):
                        method_target = getattr(cls, func.attr, None)
                        method_desc = f"{cls.__qualname__}.{func.attr}"
                        method_cls = cls
                elif isinstance(func.value, ast.Name) \
                        and func.value.id in local_classes:
                    # Assigned instance: ``forge.build()`` implicates
                    # ``ApkForge.build`` only.
                    cls = local_classes[func.value.id]
                    method_target = getattr(cls, func.attr, None)
                    method_desc = f"{cls.__qualname__}.{func.attr}"
                    method_cls = cls
                elif isinstance(func.value, ast.Name) \
                        and func.value.id in ("self", "cls") \
                        and self_cls is not None:
                    # Organ-internal call: ``self._phase_chat(...)``.
                    method_target = getattr(self_cls, func.attr, None)
                    method_desc = f"{self_cls.__qualname__}.{func.attr}"
                    method_cls = self_cls
            if callable(method_target):
                backed, ev = _fn_model_backed(
                    method_target, depth=depth - 1, cache=cache,
                    active=active, self_cls=method_cls)
                if backed:
                    result = (True,
                              f"calls model-backed {method_desc} ({ev})")
                    cache[key] = result
                    return result
                continue
            target = _resolve_call_target(fn, func, local_imports, self_cls)
            if target is None:
                continue
            if not str(getattr(target, "__module__", "") or "") \
                    .startswith("nomorals"):
                continue
            if inspect.isclass(target):
                # Bare construction: only __init__ runs. A class's
                # other methods are not on this path until called.
                init = getattr(target, "__init__", None)
                if callable(init) and init is not object.__init__:
                    backed, ev = _fn_model_backed(
                        init, depth=depth - 1, cache=cache, active=active,
                        self_cls=target)
                    if backed:
                        result = (True,
                                  f"constructs model-backed "
                                  f"{target.__qualname__} ({ev})")
                        cache[key] = result
                        return result
            elif callable(target):
                backed, ev = _fn_model_backed(
                    target, depth=depth - 1, cache=cache, active=active)
                if backed:
                    result = (True,
                              f"calls model-backed "
                              f"{getattr(target, '__qualname__', target)} "
                              f"({ev})")
                    cache[key] = result
                    return result
    finally:
        active.discard(key)
    result = (False, "no model call in body")
    cache[key] = result
    return result


def _is_tool_call(func_node: ast.AST) -> bool:
    """True for ``tools.call(...)`` / ``registry.call(...)`` shapes."""
    if not isinstance(func_node, ast.Attribute) \
            or func_node.attr != "call":
        return False
    node: ast.AST = func_node.value
    while isinstance(node, ast.Attribute):
        if node.attr in ("tools", "registry"):
            return True
        node = node.value
    return isinstance(node, ast.Name) and node.id in ("tools", "registry")


def _tool_call_names_in_tree(tree: ast.AST) -> set[str]:
    """Literal tool names invoked by ``tools.call("name", ...)`` in *tree*.

    Includes calls through a local forwarder closure (a nested def whose
    body forwards its own parameter to ``tools.call(...)``) — the
    ``_call("vision_describe")`` shape in the vision/look handlers.
    Variable names cannot be resolved statically and are not guessed.
    """
    forwarders: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        params = {a.arg for a in node.args.args}
        params |= {a.arg for a in node.args.kwonlyargs}
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and _is_tool_call(sub.func) \
                    and sub.args and isinstance(sub.args[0], ast.Name) \
                    and sub.args[0].id in params:
                forwarders[node.name] = sub.args[0].id
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _is_tool_call(node.func):
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                names.add(node.args[0].value)
        elif isinstance(node.func, ast.Name) \
                and node.func.id in forwarders \
                and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            names.add(node.args[0].value)
    return names


def derive_tool_needs_brain(
        spec: ToolSpec, registry: ToolRegistry | None = None
) -> tuple[bool, str, bool]:
    """Derive the needs-brain flag for one tool spec.

    Returns ``(flag, evidence, deferred)``. A declared flag wins
    (evidence "declared"). Otherwise the §4 rule runs against the live
    implementation. ``deferred`` is True only when the verdict depends
    on a tool name the registry does not hold yet — registration order
    must never decide the flag, so a deferred verdict is NOT stored;
    :meth:`ToolRegistry.derive_all_needs_brain` re-runs it once the
    registry is fully built.
    """
    if spec.needs_brain is not None:
        return spec.needs_brain, "declared", False
    fn = getattr(spec, "fn", None)
    if fn is None or not callable(fn):
        return False, "no implementation", False
    backed, ev = _fn_model_backed(fn)
    if backed:
        return True, ev, False
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError):
        return False, "source-unavailable", False
    except SyntaxError:
        return False, "source-unparseable", False
    names = _tool_call_names_in_tree(tree)
    deferred = False
    for name in sorted(names):
        target = None
        if registry is not None:
            target = registry._tools.get(name)
        if target is None:
            deferred = True
            continue
        if registry.derived_needs_brain(name):
            return True, f"invokes needs-brain tool {name!r}", False
    if deferred:
        return False, "unregistered tool reference (deferred)", True
    return (False,
            "no model call, no model-backed organ, "
            "no needs-brain tool invoked", False)


def annotations_for_kind(kind: str) -> dict[str, bool]:
    """Sensible MCP-style behavior flags derived from a tool's kind.

    Explicit per-tool ``annotations`` always win over these defaults.
    """
    kind = (kind or "").lower()
    if kind in {"query", "read", "search", "list"}:
        return {"read_only": True, "destructive": False,
                "idempotent": True, "open_world": False}
    if kind in {"exec", "write", "delete", "mutate"}:
        return {"read_only": False, "destructive": kind == "delete",
                "idempotent": False, "open_world": False}
    if kind in {"net", "web", "external"}:
        return {"read_only": False, "destructive": False,
                "idempotent": True, "open_world": True}
    # "io" and anything unknown: conservative — not read-only, not
    # claimed idempotent, may touch the outside world.
    return {"read_only": False, "destructive": False,
            "idempotent": False, "open_world": True}


@dataclass
class ToolHealth:
    """Health state for one tool (opencapx ping pattern).

    ``status``: unknown → ok → degraded (1-2 probe failures) → down
    (3+ consecutive failures). Probes run with a timeout; a probe that
    raises or times out counts as a failure.
    """

    name: str
    status: str = "unknown"
    consecutive_failures: int = 0
    last_check: float = 0.0
    last_error: str = ""
    timeout_s: float = 5.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "consecutive_failures": self.consecutive_failures,
            "last_check": self.last_check,
            "last_error": self.last_error,
            "timeout_s": self.timeout_s,
        }


def _format_params(schema: dict[str, Any]) -> str:
    """Render a tool's parameters as ``name`` / ``name=default`` pairs.

    ``schema["parameters"]`` is a JSON-Schema object (``type`` /
    ``properties`` / ``required`` / ``additionalProperties``) — joining its
    keys produced the nonsense ``(type, properties, required,
    additionalProperties)`` on every tool in every listing. This renders
    the actual parameter names in definition order: required params bare,
    optional params with their recorded default (repr, truncated to ~40
    chars), optional params without a recorded default bare.

    A default whose repr contains the ``", "`` separator is rendered
    bare instead: the separator inside a value would be misread as a
    new parameter (musicgen_chain's lyrics default "Mo dé, ayọ dé"
    rendered as a phantom ``ayọ dé'`` param once the chain was wired
    into the registry). The name is still shown; the full default
    lives in the schema.
    """
    params = schema.get("parameters") or {}
    properties = params.get("properties") or {}
    required = set(params.get("required") or [])
    parts = []
    for name, spec in properties.items():
        if name in required or not isinstance(spec, dict) or "default" not in spec:
            parts.append(name)
        else:
            default = repr(spec["default"])
            if ", " in default:
                # Separator inside the value: render bare so the listing
                # stays a clean comma-separated list of real params.
                parts.append(name)
                continue
            if len(default) > 40:
                default = default[:37] + "..."
            parts.append(f"{name}={default}")
    return ", ".join(parts)


@dataclass
class _IdempotencyRecord:
    """One durable idempotent effect: who ran what, with which args."""

    tool: str
    key: str
    actor: str
    args_digest: str
    tool_version: str
    outcome: Outcome[Any]
    created_at: float = 0.0


@dataclass(frozen=True)
class OpResult:
    """A typed operation result a tool may return (F08).

    Dispatch success and domain success are different facts; this is
    how a tool states the domain fact in a type instead of a dict
    callers pattern-match. The registry translates it at the
    boundary:

    * ``success``   → ``Ok(value)``; memoizable under an
      idempotency key.
    * ``partial``   → ``Ok(self)`` — the caller sees the degraded
      state in the type; never memoized as a terminal success, so a
      retry can finish the job.
    * ``failed``    → ``Err(ToolError)`` carrying ``retryable``.
    * ``uncertain`` → ``Err`` with code ``tool.result_uncertain`` —
      the external effect may already have happened, so the result
      is not retryable by default and never a success.
    """

    status: str
    value: Any = None
    error: str = ""
    retryable: bool = False

    @classmethod
    def success(cls, value: Any = None) -> "OpResult":
        return cls(status="success", value=value)

    @classmethod
    def partial(cls, value: Any = None, *, error: str = "",
                retryable: bool = False) -> "OpResult":
        return cls(status="partial", value=value, error=error,
                   retryable=retryable)

    @classmethod
    def failed(cls, error: str, *, retryable: bool = False) -> "OpResult":
        return cls(status="failed", error=error, retryable=retryable)

    @classmethod
    def uncertain(cls, error: str) -> "OpResult":
        return cls(status="uncertain", error=error, retryable=False)


class ToolRegistry:
    """Registers, gates, dispatches, and audits tool calls."""

    def __init__(self, context: Any = None, *, enforce: bool = True) -> None:
        self.context = context
        self.enforce = enforce
        self._tools: dict[str, ToolSpec] = {}
        self.calls: list[dict[str, Any]] = []
        self._call_limit = 2000
        self.stats = {"calls": 0, "denied": 0, "errors": 0, "seconds": 0.0}
        self._builtin_registered = False
        # Phase D: guards shared audit/stats state for parallel call_many.
        self._lock = threading.Lock()
        # Per-tool stats and health (introspection + routing demotion).
        self._tool_stats: dict[str, dict[str, Any]] = {}
        self._health: dict[str, ToolHealth] = {}
        self._health_probes: dict[str, tuple[Callable[[], Any], float]] = {}
        self._deprecated_warned: set[str] = set()
        # Idempotency records: (tool name, idempotency_key) -> record.
        # Bound to (actor, argument digest, tool version) so a reused key
        # can never return an unrelated old result, and persisted to the
        # db when one is available so a restart keeps the protection.
        # Bounded in memory so a long-lived registry can't grow unbounded.
        self._idempotency_records: dict[tuple[str, str], _IdempotencyRecord] = {}
        self._idempotency_limit = 512
        # In-flight reservations: (tool, key) -> event set on completion.
        # A concurrent duplicate waits for the owner's result instead of
        # executing a second time.
        self._idempotency_inflight: dict[tuple[str, str], threading.Event] = {}
        self._idempotency_cond = threading.Condition(threading.Lock())
        self._idempotency_db_ready = False
        # F01: how long a duplicate caller waits for the owner's
        # terminal record before receiving an explicit uncertain
        # outcome (never a silent second execution), and how old a
        # durable claim may get before its owner is presumed crashed
        # (the key then reports uncertain until reconciled — the
        # effect may already have happened, so it is never stolen
        # and re-executed at this boundary).
        self._idempotency_wait_s = 120.0
        self._idempotency_claim_stale_s = 600.0

    # ── registration ─────────────────────────────────────────────────────────
    def register(
        self,
        name: str,
        fn: Callable[..., Any] | None = None,
        *,
        description: str = "",
        capability: str = "",
        parameters: dict[str, Any] | None = None,
        confirm: bool | str = False,
        kind: str = "io",
        version: str = "",
        deprecated: bool = False,
        replaced_by: str = "",
        title: str = "",
        annotations: dict[str, bool] | None = None,
        output_schema: dict[str, Any] | None = None,
        examples: list[str] | None = None,
        max_result_chars: int = 200_000,
        result_protocol: str = "",
        cancellation: str = "",
        lease_needs: list[str] | tuple[str, ...] | None = None,
        # Craft-Anything: the declared effects bitmask (None = never
        # declared; the engine derives the effects instead).
        effects: int | None = None,
        # Brain seam: declared needs-brain flag (None = never declared;
        # derived at registration by derive_tool_needs_brain).
        needs_brain: bool | None = None,
    ) -> Callable[..., Any]:
        """Register a tool, usable directly or as a decorator."""

        def do_register(func: Callable[..., Any]) -> Callable[..., Any]:
            doc = (inspect.getdoc(func) or "").strip()
            first_line = doc.splitlines()[0] if doc else ""
            spec = ToolSpec(
                name=name,
                fn=func,
                # tool metadata reaches the model: sanitize instruction-like
                # sentences (prompt-injection surface), never breaking
                # registration
                description=sanitize_tool_description(
                    name, description or first_line or name),
                capability=capability,
                parameters=parameters or _infer_parameters(func),
                confirm=confirm,
                kind=kind,
                version=version,
                deprecated=deprecated,
                replaced_by=replaced_by,
                title=title,
                annotations=annotations or {},
                output_schema=output_schema or {},
                examples=examples or [],
                max_result_chars=max_result_chars,
                result_protocol=result_protocol,
                cancellation=cancellation,
                lease_needs=lease_needs,
                effects=effects,
                needs_brain=needs_brain,
            )
            self._tools[name] = spec
            return func

        if fn is not None:
            return do_register(fn)
        return do_register

    def derived_needs_brain(self, name: str) -> bool:
        """The needs-brain flag for *name*, derived when undeclared.

        A declared flag is returned as-is. Otherwise
        :func:`derive_tool_needs_brain` runs against the live
        implementation and the result is stored on the spec — so a
        second read is free and the flag is never re-derived. A
        deferred verdict (a rule-3 reference to a tool not registered
        yet) is NOT stored; it re-derives on the next read, once the
        registry holds the reference. Cycles through rule-3 references
        read as False for the cyclic edge, never hang.
        """
        spec = self._tools.get(name)
        if spec is None:
            return False
        if spec.needs_brain is not None:
            return spec.needs_brain
        deriving = getattr(self, "_needs_brain_deriving", None)
        if deriving is None:
            deriving = self._needs_brain_deriving = set()
        if name in deriving:
            return False
        deriving.add(name)
        try:
            flag, _evidence, deferred = derive_tool_needs_brain(spec, self)
        finally:
            deriving.discard(name)
        if not deferred:
            spec.needs_brain = flag
        return flag

    def derive_all_needs_brain(self) -> dict[str, bool]:
        """Derive the needs-brain flag for every tool in the registry.

        Runs at the end of :meth:`register_builtins` — once the
        registry is fully built, so rule-3 references resolve against
        registered tools regardless of registration order — and lazily
        for tools registered later (federated sites). Idempotent:
        declared or already-derived flags are returned untouched.
        """
        return {name: self.derived_needs_brain(name)
                for name in sorted(self._tools)}

    def alias(self, new_name: str, target: str) -> bool:
        """Register ``new_name`` as an alias of the existing tool ``target``.

        The alias shares the implementation and capability; its metadata
        records ``alias_of``. Returns False when ``target`` is unknown.
        """
        spec = self._tools.get(target)
        if spec is None:
            return False
        self._tools[new_name] = replace(
            spec, name=new_name,
            metadata={**spec.metadata, "alias_of": target})
        return True

    def deprecate(self, name: str, *, replaced_by: str = "",
                  note: str = "") -> bool:
        """Mark a tool deprecated. It stays callable; calls log a warning
        once per registry (pointing at ``replaced_by`` when given)."""
        spec = self._tools.get(name)
        if spec is None:
            return False
        spec.deprecated = True
        spec.replaced_by = replaced_by
        if note:
            spec.metadata["deprecation_note"] = note
        return True

    def reload_builtin(self, name: str) -> Outcome[dict[str, Any]]:
        """Re-import ``nomorals.tools.<name>`` and re-run its register hook.

        Registration overwrites by name, so this is idempotent — the mining
        requirement that setup() be safe to run twice. Returns an Outcome;
        a broken module is reported, never raised.
        """
        import importlib

        try:
            module = importlib.import_module(f"{__package__}.{name}")
            module = importlib.reload(module)
        except Exception as exc:  # noqa: BLE001
            return Err(ToolError(f"cannot reload tool module {name!r}: {exc}"))
        hook = getattr(module, "register", None)
        if hook is None:
            return Err(ToolError(f"tool module {name!r} has no register() hook"))
        try:
            hook(self)
        except Exception as exc:  # noqa: BLE001
            return Err(ToolError(f"tool module {name!r} re-register failed: {exc}"))
        return Ok({"reloaded": name, "tools": len(self._tools)})

    def register_builtins(self) -> "ToolRegistry":
        """Wire up the standard tool set. Imports are deferred per tool."""
        if self._builtin_registered:
            return self

        # Modules that failed to import/register, with the error.  Surfaced
        # via failed_modules(), `nm tools`, and `nm doctor` — a broken tool
        # must never vanish invisibly.
        self._failed_modules: list[dict[str, str]] = []

        # Import and register each tool module SEPARATELY.  A single batched
        # `from . import (…)` made every builtin sink whenever ANY one tool's
        # optional dependency was missing; per-module import + register keeps
        # the rest of the registry alive (the honest degradation is "this
        # tool is unavailable", never "no tools at all").
        import importlib as _importlib

        for _name in (
            "a2a_client", "archive", "attacker", "audio", "browser",
            "braineval",
            "accounts",
            "backup", "build_app", "captcha", "cipher", "cloudcam",
            "camwall", "facemcap", "facemesh", "code_executor", "compress",
            "connectors", "code_indexer", "code_graph", "codecard",
            "computer", "control",
            "database", "deals", "decoder", "decoder_agent", "deliver_report",
            "commerce", "filesend",
            "filesystem", "fleet", "finance", "flight_track", "giftcard", "git", "hashcrack", "imagedb",
            "lint",
            "edit_loop",
            "errorsys",  # system health / error budgets / incident history
            "error_scan",
            "ruff_ratchet", "secret_scan", "landability",  # Wave 8 gates
            "map", "macros", "mcp_client", "media", "media_edit", "media_gen", "media_director", "media_pipeline", "animato", "shorts", "trendclip", "metadata",
            "board",  # whiteboard organ (Excalidraw/Tldraw)
            "bgremove",  # one-shot background removal (Remove.bg core)
            "music", "studio", "songrecon",
            "network", "osint", "osint_people", "parsers",
            "prompt_compiler",
            "proxy", "proxy_rotation", "proxylab", "pytest_runner", "robot",
            "sandbox_code", "scriptgen",
            "trace_view",
            "sceneintel", "scene_spawn", "scene_project", "directed", "seer", "shell", "show", "vtuber", "side_chats", "smarthome", "ssh_socks", "traindata", "translate", "vision", "visuals", "voice_live", "voicestudio", "web", "weather",
            "security",
            "wisdom", "social", "whatsapp",
            "services",  # 28 service connectors bridged to the spine
            "software",  # software alternatives (AlternativeTo catalogue)
            "compute",  # computational answers (WolframAlpha + CAS ladder)
            "breach",  # breach exposure (Pwned Passwords + HIBP watcher)
            "soundtrack",  # soundtrack index (TuneFind core)
            "soundscape",  # soundscape machine (MyNoise core)
            "burn_note",  # burn-after-reading notes (Privnote build-new)
            "share",  # expiring file shares (File.io build)
            "delete_guide",  # deletion runbooks (AccountKiller #28)
            "evidence",  # research answers from real papers (Elicit core)
            "consensus",  # research consensus — stance meter over the evidence organ
            "paper_graph",  # paper graph — citation neighbourhood (Connected Papers core)
            "paper_record",  # full Semantic Scholar paper record (S2 core)
            "paper_reader",  # paper reader — explain a paper in plain language (SciSpace core)
            "video_brief",  # video brief — long video as a sectioned brief (Summarize.tech core)
            "dev_answer",  # developer answer engine — cited answers + executed code (Phind core)
            "explain_command",  # shell-command explainer — grounded fragments from local man pages (ExplainShell core)
            "regex_lab",  # regex workbench — parser/explainer, debugger, codegen, generate-then-prove (Regex101 core)
            "requirements",  # requirements extraction, analysis, graph (dynavio REA core)
            "speedtest",  # throughput measurement — down/up + loaded latency, journaled baseline (Fast.com core)
            "datatools",  # text-transformation family — parse, validate, transform with located errors (CodeBeautify core)
            "fetch_media",  # paste-link media fetch — video/audio/image/gif over the per-service resolvers (Cobalt core)
            "watchtower",  # outward outage watch — baseline deviation over probes + feeds (Downdetector core)
            "watch_offers",  # streaming availability — title → offers, reconciled (JustWatch core)
            "pagewise",  # page surgery over PDFs — merge/select/rotate/stamp/compress/repair/protect/unlock/archive/scan/sign (Smallpdf + ILovePDF core)
            "learning",  # free-learning collection — vetted courses/textbooks/audiobooks/ebooks/movies/lessons, live search second (OpenCulture core)
            "optimize",  # image optimisation — codec ladder with measured trials + recommendation (Squoosh core)
            "price_history",  # retail price history — watches, journalled points, drop/stock alerts, chart (CamelCamelCamel core)
            "snapshot",  # page snapshots — rendered DOM + assets + screenshot, hashes as provenance (Archive.ph core)
            "radio",  # live radio stations by place — seeded index, health-checked streams, bounded live samples (Radio.Garden core)
            "focus_mix",  # focus mixes for deep work — MusicForProgramming series + library assembly + focus sessions
            "union_catalog",  # union catalogue over many libraries — one record per work, merged with provenance (Anna's Archive core)
            "research",
            "memory",  # spine-native granular memory tools (remember/recall/forget/...)
            "representation",  # "what did you tell X for me?" over the representation ledger
            "group_health",  # churn / growth / topic clusters for WhatsApp group health
            "group_cleanup",  # Telegram member cleanup: scan / rmdeleted / rminactive
            "group_heist",  # crew heists, solo bank robbery, bunkers (§5b heists)
            "photo_editor",  # Studio photo editor — PSD documents, ladder edits, Studio page (PhotoCraft port)
            "artist",  # artist IDE — scene-before-generation over her own image/video rungs (ArtCraft port)
            "recruitment",  # per-vacancy recruitment jobs + tiering + /status board (B42)
            "studio_extensions",  # Studio extensions — themes, plug-ins, resource packs (craft-extensions port)
            "ticket_relay",  # Discord tickets ↔ GitHub issues (ticket-relay port)
            "triage",  # issue triage over tracked GitHub repos (autocraft port)
            "filmcraft",  # video editor + motion compositor (FilmCraft + EffectCraft ports)
            "wiki",  # durable knowledge pages — links, search, history, board export (craft-wiki port)
            "wordcraft",  # open/edit/save real .docx — document model, fidelity-preserving edits, parity + attribution (WordCraft port)
            "vectorcraft",  # open/edit/render/save real .svg — vector document model, boolean path ops, rasterizer, parity + attribution (VectorCraft port)
            "gridcraft",  # open/edit/recalculate real .xlsx — workbook model, formula engine, calc graph, parity + attribution (GridCraft port)
            "deckcraft",  # open/edit/render/save real .pptx — presentation model, fidelity-preserving edits, slide renderer, parity + attribution (DeckCraft port)
            "designcraft",  # open/edit/lay out/render real .designcraft — page/layout model, flex engine, composer, renderer, parity + attribution (DesignCraft port)
            "figcraft",  # open/edit/prototype/render/save real .figcraft — design model, auto-layout, components, collab core, frame renderer, parity + attribution (FigCraft port)
            "soundcraft",  # open/edit/mix/bounce real .scraft — session model, mixer, effects, realtime engine, quarantined plugin hosts, parity + attribution (SoundCraft port)
            "cadcraft",  # sketch/constrain/solve/draft/render real CAD drawings — document model, constraint solver, typed commands, drafting ops, renderer, parity + attribution (CadCraft port)
            "materialcraft",  # design/cook/preview/export real PBR materials — node graph, node library, content-addressed cook cache, GGX preview, parity + attribution (MaterialCraft port)
            "texturecraft",  # open/edit/paint/tile/render real .tcraft — sparse 64x64 COW tiles, procedural patterns, layer compositor, mipmaps, normal derivation, parity + attribution (TextureCraft port)
            "anicraft",  # design/play/publish real 2D vector animations — document model, Penner easings, timeline evaluator, frame renderer, publish formats, XFL interchange, parity + attribution (AniCraft port)
            "craftanything",  # ToolSpec effects + consent gates generalising the registry — list/inspect/call through one effect-checked, consent-gated dispatch, toolsets, standing rules, journals, plan + run multi-step tasks (Craft-Anything port)
            "craftlauncher",  # verify-then-install updates through a trusted catalog — catalog trust rules, atomic swap, health-gated rollback, journal (Craft-Launcher port)
            "craftlibs",  # the shared libraries — ZIP package codec, both noise engines, ai-core data model, PDF primitives, i18n formatting rung, parity + attribution runners (Craft-Libs port)
            "craftfonts",  # reusable OFL fonts for the Crafting Apps — craft-fonts catalog (default / Latin / Simplified Chinese tables), checkout loading, install into the font store, embed bundles (Craft-Fonts port)
            "inddutils",  # InDesign (.indd) to IDML conversion with measured fidelity — binary container, database, object cursor, document model, IDML writer, paired-file differ with value coverage % as headline (Indd-Utils port)
            "mocap",  # cross-engine mocap state — one shared store every engine reads/writes (ownership, staleness flags, subscriber polls), engine router, BVH read/write for game engines, Kinect bridge (artcraftx cross-engine pattern, pattern only)
            "workspace",
            "trading",
            "characters",
            "games",
            "gameplayer",
            "goalclass",  # user goal classes (careers/finance/...) — L4, over goals
            "autonomy",
            # the agent bridge registers last: agent modules own the real
            # implementations, and thin tools/ wrappers of the same name
            # must never shadow them (last registration wins).
            "agents",
        ):
            try:
                _module = _importlib.import_module(f".{_name}", __package__)
                _module.register(self)
            except Exception as exc:  # noqa: BLE001 — one broken tool is not all of them
                # A broken tool module must NEVER vanish invisibly.  Log it
                # with the module name and the exception so `nm tools` and
                # `nm doctor` can surface it.
                _log.warning("tool module %r failed to register: %s: %s",
                             _name, type(exc).__name__, exc)
                self._failed_modules.append({
                    "module": _name,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                continue
        
        # Custom tools authored by the tool creator (toolmaker.install drops
        # them into nomorals/tools/custom/). A fresh registry must pick them
        # up without any extra wiring — auto-registration is the contract.
        # The media system (music writer / player / video finder) lives in
        # its own package and registers through the same decorator surface.
        # Books likewise: loaded by dotted name through importlib — the
        # same dynamic contract every builtin above uses — because the
        # registry (L4) may not statically import the books organ (L5).
        try:
            _books = _importlib.import_module("nomorals.books.tools")
            _books.register(self)
        except Exception as exc:  # noqa: BLE001
            _log.warning("tool module 'books' failed to register: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "books",
                "error": f"{type(exc).__name__}: {exc}",
            })
        # The Archivist (nomorals/archives.py) is THE archive organ —
        # an out-of-package module like books, loaded by dotted name
        # for the same layering reason.  Its register() attaches the
        # single `archive` tool (info / list / extract / digest /
        # create / compress over zip + tar family + 7z/rar).  The
        # zip-only tools/archive module above keeps the chat
        # send-fusion verbs (zip_create / zip_extract / zip_send /
        # unzip_send) but rides this engine underneath — one organ,
        # one safety semantics (skip-and-report), two surfaces.
        try:
            _archives = _importlib.import_module("nomorals.archives")
            _archives.register(self)
        except Exception as exc:  # noqa: BLE001
            _log.warning("tool module 'archives' failed to register: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "archives",
                "error": f"{type(exc).__name__}: {exc}",
            })
        # The file class (nomorals/files/) is the same shape as books,
        # archives, and matching — an out-of-package organ loaded by
        # dotted name so the registry (L4) never statically imports
        # it (L5). Its register() attaches the single `file` tool
        # (info | list | shelve | pack | unpack | send | ingest |
        # exhibit over paths, museum:<id>, library:<slug>, and
        # archive:<path>::<member>), the brain front door over the
        # /files chat control.
        try:
            _files = _importlib.import_module("nomorals.files.tools")
            _files.register(self)
        except Exception as exc:  # noqa: BLE001
            _log.warning("tool module 'files' failed to register: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "files",
                "error": f"{type(exc).__name__}: {exc}",
            })
        # Matching (nomorals/matching/) is the same shape as books and
        # archives — an out-of-package organ loaded by dotted name so
        # the registry (L4) never statically imports it (L5). Its
        # register() attaches the single `matching` tool (daily picks +
        # stable matching over gigs / community / mentoring), the brain
        # front door over the /match chat control.
        try:
            _matching = _importlib.import_module("nomorals.matching.tools")
            _matching.register(self)
        except Exception as exc:  # noqa: BLE001
            _log.warning("tool module 'matching' failed to register: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "matching",
                "error": f"{type(exc).__name__}: {exc}",
            })
        try:
            from ..media import music as _music, playback as _playback
            from ..media import video as _video
            from ..media import library as _library
            from ..media import ace_step as _ace_step
            from ..media import vocals as _vocals
            from ..media import distribute as _distribute
            from ..media import musicgen_chain as _musicgen_chain
            from ..media import global_rhythm as _global_rhythm
            from ..media import sonic_bible as _sonic_bible
            from ..media import music_critique as _music_critique
            from ..media import lora_global as _lora_global
            from ..media.explore import tool as _explore_tool
            from ..media import trellis as _trellis
            from ..media import unirig as _unirig
            from ..media import blender_live as _blender_live
            from ..media import tonal_g2p as _tonal_g2p

            for _mod in (_music, _playback, _library, _video,
                         _ace_step, _vocals, _distribute,
                         _musicgen_chain, _global_rhythm, _explore_tool,
                         _sonic_bible, _music_critique, _lora_global,
                         _trellis, _unirig, _blender_live, _tonal_g2p):
                try:
                    _mod.register(self)
                except Exception as exc:  # noqa: BLE001 — module-level opt-out
                    _log.warning("media tool module %r failed to register: %s: %s",
                                 getattr(_mod, "__name__", _mod),
                                 type(exc).__name__, exc)
                    self._failed_modules.append({
                        "module": getattr(_mod, "__name__", str(_mod)),
                        "error": f"{type(exc).__name__}: {exc}",
                    })
        except Exception as exc:  # noqa: BLE001
            _log.warning("media tool package failed to import: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "media",
                "error": f"{type(exc).__name__}: {exc}",
            })

        # AA-27: the community tool family (mini-apps + fun tools)
        # joins the production registry. community/registry.py
        # statically imports THIS module, so the import must stay
        # deferred to call time — the same reason the books/media
        # blocks above import inside the method. The builder returns
        # a throwaway ToolRegistry; its specs are adopted here for
        # every name the main registry does not already carry.
        try:
            import importlib

            _community = importlib.import_module("nomorals.community.registry")
            _built = _community.community_registry(context=self.context)
            for _name, _spec in _built._tools.items():
                self._tools.setdefault(_name, _spec)
        except Exception as exc:  # noqa: BLE001 — community tools never sink builtins
            _log.warning("community tool registry failed to build: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "community",
                "error": f"{type(exc).__name__}: {exc}",
            })

        try:
            self._load_custom_tools()
        except Exception as exc:  # noqa: BLE001 — a bad custom tool never sinks builtins
            _log.warning("custom tool loading failed: %s: %s",
                         type(exc).__name__, exc)
            self._failed_modules.append({
                "module": "custom",
                "error": f"{type(exc).__name__}: {exc}",
            })

        # Brain seam: derive the needs-brain flag for every tool from the
        # live implementations (see derive_tool_needs_brain). Runs here,
        # once the registry is fully built, so rule-3 references resolve
        # against registered tools regardless of registration order.
        # Never raises: a derivation failure leaves the flag undeclared
        # for lazy derivation on first read.
        try:
            self.derive_all_needs_brain()
        except Exception as exc:  # noqa: BLE001 - registry must never sink on derivation
            _log.warning("needs-brain derivation failed: %s: %s",
                         type(exc).__name__, exc)

        self._builtin_registered = True
        return self

    def _load_custom_tools(self) -> None:
        """Import every module in ``nomorals/tools/custom/`` and call its
        ``register(registry)`` hook."""
        import importlib
        import pkgutil

        from . import custom as custom_pkg

        for info in pkgutil.iter_modules(custom_pkg.__path__):
            if info.name.startswith("_"):
                continue
            try:
                module = importlib.import_module(f"{custom_pkg.__name__}.{info.name}")
                hook = getattr(module, "register", None)
                if hook is not None:
                    hook(self)
            except Exception as exc:  # noqa: BLE001 — skip a broken custom tool
                _log.warning("custom tool %r failed to register: %s: %s",
                             info.name, type(exc).__name__, exc)
                if not hasattr(self, "_failed_modules"):
                    self._failed_modules = []
                self._failed_modules.append({
                    "module": f"custom.{info.name}",
                    "error": f"{type(exc).__name__}: {exc}",
                })

    def failed_modules(self) -> list[dict[str, str]]:
        """Modules that failed to register during ``register_builtins()``.

        Each entry is ``{"module": name, "error": "ExcType: message"}``.
        Empty when everything registered cleanly.  Surfaced by `nm tools`
        and `nm doctor` so a broken tool never vanishes invisibly.
        """
        return list(getattr(self, "_failed_modules", []))

    def unregister(self, name: str) -> bool:
        return self._tools.pop(name, None) is not None

    # ── introspection ────────────────────────────────────────────────────────
    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def agent_for(self, role: str) -> Any | None:
        """Resolve an orchestrator plan role to a bound agent (Phase C).

        Delegates to ``nomorals.tools.agents.agent_for``; unknown roles
        return None so the orchestrator falls through to "no handler".
        tools.agents is an L5 composition module (see MODULE_PINS in
        tests/test_layering.py), so the registry resolves it by name at
        call time — the same dynamic loading contract
        :meth:`register_builtins` uses for every builtin — instead of
        importing upward statically.
        """
        import importlib as _importlib

        _agents = _importlib.import_module(f"{__package__}.agents")
        return _agents.agent_for(self, role)

    def schemas(self, *, capabilities: CapabilitySet | None = None) -> list[dict[str, Any]]:
        """Tool list for a model prompt, filtered to what the caller may use."""
        out = []
        for spec in self._tools.values():
            if capabilities is not None and spec.capability and not capabilities.grants(spec.capability):
                continue
            out.append(spec.schema())
        return out

    def prompt_listing(self, *, capabilities: CapabilitySet | None = None) -> str:
        lines = []
        for schema in self.schemas(capabilities=capabilities):
            params = _format_params(schema)
            lines.append(f"- {schema['name']}({params}): {schema['description']}")
        return "\n".join(lines)

    def ranked_listing(
        self,
        query: str,
        *,
        capabilities: CapabilitySet | None = None,
        limit: int = 40,
    ) -> str:
        """Top-``limit`` tools by relevance to ``query``.

        Deterministic token-overlap scoring (name hits weigh most) —
        no model call needed. Always includes a small core of
        universally-useful tools so the model isn't blind when the
        query matches nothing well. Falls back to the full listing
        when the query is empty.
        """
        schemas = self.schemas(capabilities=capabilities)
        if not query or not query.strip():
            return self.prompt_listing(capabilities=capabilities)
        qtokens = [
            t.lower() for t in query.replace("_", " ").split()
            if len(t) >= 3
        ]
        if not qtokens:
            return self.prompt_listing(capabilities=capabilities)

        def _score(schema: dict[str, Any]) -> float:
            name = str(schema.get("name", ""))
            desc = str(schema.get("description", "") or "")
            name_toks = set(name.replace("_", " ").lower().split())
            desc_toks = set(desc.lower().split())
            score = 0.0
            for tok in qtokens:
                if tok in name_toks:
                    score += 3.0
                elif any(tok in nt or nt in tok for nt in name_toks
                         if len(nt) >= 3):
                    score += 1.5
                if tok in desc_toks:
                    score += 1.0
            return score

        # Core tools that should always be visible (memory, help, etc.)
        core = {"memory_recall", "help", "tools_list"}
        scored = [(_score(s), s) for s in schemas]
        scored.sort(key=lambda p: -p[0])
        picked: list[dict[str, Any]] = []
        seen: set[str] = set()
        for s in schemas:
            if s["name"] in core:
                picked.append(s)
                seen.add(s["name"])
        for _, s in scored:
            if s["name"] in seen:
                continue
            if len(picked) >= limit:
                break
            # Only include tools with some relevance, unless we have
            # too few — then take the best scorers regardless.
            picked.append(s)
            seen.add(s["name"])
        # Trim to limit, keeping core first then by score.
        picked = picked[:limit]
        lines = []
        for schema in picked:
            params = _format_params(schema)
            lines.append(
                f"- {schema['name']}({params}): {schema['description']}")
        listing = "\n".join(lines)
        if len(schemas) > len(picked):
            listing += (
                f"\n({len(schemas) - len(picked)} more tools available — "
                f"ask with 'tools_list' to see them)")
        return listing

    def grouped_listing(
        self, *, capabilities: CapabilitySet | None = None,
    ) -> str:
        """The brain's tool listing grouped by availability state
        (doc 18 §3/G7).

        Four groups, in decision order; every tool lands in exactly
        one: ``known down`` (its health record says down) ·
        ``rejected unless authority`` (it declares a capability this
        caller is not granted) · ``requires resource/lease`` (it
        declares lease needs) · ``available now``. Unlike schemas() —
        which hides ungranted tools outright — the grouped listing
        SHOWS the gated tools under their group, so the model learns
        the tool exists and why it cannot call it instead of guessing.

        A tool's line keeps the flat listing's shape; the state rides
        the group header, not per-field noise. Two decision-changing
        facts ride the line itself: a tool declared not cancellable
        carries ``[cancellation: none]``, and a degraded tool carries
        ``[health: degraded]``. Declared mechanisms and lease names
        beyond the lease group live in schema()/describe().
        """
        groups: dict[str, list[str]] = {g: [] for g in LISTING_GROUPS}
        for spec in sorted(self._tools.values(), key=lambda s: s.name):
            if spec.deprecated:
                continue
            health = self._health.get(spec.name)
            status = health.status if health is not None else "unknown"
            line = (f"- {spec.name}({_format_params(spec.schema())}): "
                    f"{spec.description}")
            if spec.cancellation == "none":
                line += " [cancellation: none]"
            if status == "down":
                groups["known down"].append(line)
            elif (spec.capability and capabilities is not None
                    and not capabilities.grants(spec.capability)):
                groups["rejected unless authority"].append(line)
            elif spec.lease_needs:
                groups["requires resource/lease"].append(
                    f"{line} [leases: {', '.join(spec.lease_needs)}]")
            else:
                if status == "degraded":
                    line += " [health: degraded]"
                groups["available now"].append(line)
        out = ["Available tools, grouped by state:"]
        for group in LISTING_GROUPS:
            lines = groups[group]
            out.append(f"## {group} ({len(lines)})")
            out.extend(lines)
        return "\n".join(out)

    def describe(self, name: str) -> dict[str, Any] | None:
        """Rich introspection for one tool: identity, source location,
        capability, lifecycle, health, and per-tool stats. Powers
        ``nm tools describe <name>``. None when unknown."""
        spec = self._tools.get(name)
        if spec is None:
            return None
        try:
            source = inspect.getsourcefile(spec.fn) or ""
        except (TypeError, OSError):
            source = ""
        try:
            _, lineno = inspect.getsourcelines(spec.fn)
        except (TypeError, OSError):
            lineno = 0
        health = self._health.get(name)
        return {
            "name": spec.name,
            "title": spec.title or spec.name,
            "description": spec.description,
            "capability": spec.capability,
            "confirm": spec.confirm,
            # Doc 18 G7: the declarations, rendered honestly — an
            # undeclared cancellation reads "undeclared", never a
            # guessed mechanism; lease_needs keeps the None (never
            # declared) vs [] (declared none) distinction.
            "cancellation": spec.cancellation or "undeclared",
            "lease_needs": (list(spec.lease_needs)
                            if spec.lease_needs is not None else None),
            "kind": spec.kind,
            "annotations": spec.resolved_annotations(),
            "output_schema": spec.output_schema,
            "examples": spec.examples,
            "version": spec.version,
            "deprecated": spec.deprecated,
            "replaced_by": spec.replaced_by,
            "parameters": spec.parameters,
            "module": getattr(spec.fn, "__module__", ""),
            "source": source,
            "line": lineno,
            "alias_of": spec.metadata.get("alias_of", ""),
            "health": health.to_dict() if health else None,
            "stats": self.tool_stats(name),
        }

    def by_capability(self, capability: str) -> list[str]:
        """Tool names whose declared capability matches ``capability``
        (exact or fnmatch pattern)."""
        return sorted(
            name for name, spec in self._tools.items()
            if spec.capability and (
                spec.capability == capability
                or fnmatch.fnmatchcase(spec.capability, capability)
                or fnmatch.fnmatchcase(capability, spec.capability)))

    def by_kind(self, kind: str) -> list[str]:
        return sorted(name for name, spec in self._tools.items()
                      if spec.kind == kind)

    def capabilities_used(self) -> list[str]:
        """Every capability declared by at least one tool, sorted."""
        return sorted({spec.capability for spec in self._tools.values()
                       if spec.capability})

    def tool_stats(self, name: str) -> dict[str, Any]:
        """Per-tool counters: calls, denied, errors, seconds, last call info.
        Unknown tools yield a zeroed record."""
        with self._lock:
            stats = self._tool_stats.get(name)
            return dict(stats) if stats else {
                "calls": 0, "denied": 0, "errors": 0, "seconds": 0.0,
                "last_ts": 0.0, "last_status": "", "last_error": "",
                "last_duration_ms": 0.0,
            }

    # ── health ───────────────────────────────────────────────────────────────
    def register_health(self, name: str, probe: Callable[[], Any], *,
                        timeout_s: float = 5.0) -> bool:
        """Attach a health probe to a tool.

        The probe is a zero-arg callable: truthy (or ``(True, msg)``) means
        healthy; falsy, a raised exception, or a timeout means failure.
        Returns False when the tool is unknown.
        """
        if name not in self._tools:
            return False
        with self._lock:
            self._health_probes[name] = (probe, timeout_s)
            existing = self._health.get(name)
            if existing is None:
                self._health[name] = ToolHealth(name=name, timeout_s=timeout_s)
            else:
                existing.timeout_s = timeout_s
        return True

    def check_health(self, name: str) -> ToolHealth | None:
        """Run one tool's probe now; updates and returns its health record."""
        with self._lock:
            entry = self._health.get(name)
            probe_pack = self._health_probes.get(name)
        if entry is None or probe_pack is None:
            return None
        probe, timeout_s = probe_pack
        ok, error = self._run_probe(probe, timeout_s)
        with self._lock:
            entry.last_check = time.time()
            entry.timeout_s = timeout_s
            if ok:
                entry.status = "ok"
                entry.consecutive_failures = 0
                entry.last_error = ""
            else:
                entry.consecutive_failures += 1
                entry.last_error = error
                # opencapx rule: 3 consecutive failures → down
                entry.status = ("down" if entry.consecutive_failures >= 3
                                else "degraded")
            return entry

    def check_all_health(self, *, max_workers: int = 8) -> dict[str, ToolHealth]:
        """Run every registered probe (bounded parallelism); returns the
        health records keyed by tool name."""
        with self._lock:
            names = list(self._health_probes)
        if not names:
            return {}
        with ThreadPoolExecutor(max_workers=max(1, max_workers),
                                thread_name_prefix="tool-health") as pool:
            results = list(pool.map(self.check_health, names))
        return {name: entry for name, entry in zip(names, results)
                if entry is not None}

    def health_report(self) -> dict[str, Any]:
        """Aggregate health: counts per status plus the per-tool records."""
        with self._lock:
            records = {name: entry.to_dict()
                       for name, entry in self._health.items()}
        counts: dict[str, int] = {}
        for record in records.values():
            counts[record["status"]] = counts.get(record["status"], 0) + 1
        return {
            "tools": len(self._tools),
            "probed": len(records),
            "counts": counts,
            "records": records,
            "failed_modules": self.failed_modules(),
        }

    @staticmethod
    def _run_probe(probe: Callable[[], Any],
                   timeout_s: float) -> tuple[bool, str]:
        box: dict[str, Any] = {}

        def target() -> None:
            try:
                box["result"] = probe()
            except Exception as exc:  # noqa: BLE001
                box["error"] = f"{type(exc).__name__}: {exc}"

        thread = threading.Thread(target=target, daemon=True,
                                  name="tool-health-probe")
        thread.start()
        thread.join(timeout_s)
        if thread.is_alive():
            return False, f"probe timed out after {timeout_s:g}s"
        if "error" in box:
            return False, str(box["error"])
        result = box.get("result", False)
        if isinstance(result, tuple):
            ok = bool(result[0])
            msg = str(result[1]) if len(result) > 1 else ""
            return ok, "" if ok else (msg or "probe reported unhealthy")
        return bool(result), "" if result else "probe returned falsy"

    # ── dispatch ─────────────────────────────────────────────────────────────
    def _call_inner(
        self,
        name: str,
        /,
        *args: Any,
        actor: str = "system",
        capabilities: CapabilitySet | None = None,
        confirmation: str | None = None,
        **kwargs: Any,
    ) -> Outcome[Any]:
        """Check the capability, run the tool, and audit the call.

        Idempotency lives in :meth:`call` (the wrapper); this core
        always executes.
        """
        # Reject extra positional arguments with a proper error outcome
        if args:
            return Err(ToolError(
                f"call() takes 1 positional argument but {1 + len(args)} were given; "
                f"pass tool parameters as keywords"
            ))

        spec = self._tools.get(name)
        if spec is None:
            return Err(ToolNotFound(_unknown_tool_message(name, self._tools)))
        if spec.deprecated and name not in self._deprecated_warned:
            with self._lock:
                self._deprecated_warned.add(name)
            _log.warning(
                "tool %r is deprecated%s", name,
                f"; use {spec.replaced_by!r} instead" if spec.replaced_by
                else "")

        started = time.perf_counter()
        grant = capabilities if capabilities is not None else CapabilitySet.all()
        policy = getattr(self.context, "policy", None) if self.context else None

        if self.enforce and spec.capability and policy is not None:
            # Argument-bound enforcement: the policy sees the exact
            # arguments, not just the capability string, so a
            # confirmation for one target cannot be redirected to
            # another, and writes to the oversight machinery itself
            # (policy / social gate / audit / vault) require a token
            # bound to those exact arguments. See core/oversight.py.
            from ..core.oversight import args_digest, is_oversight_target

            digest = args_digest(kwargs)
            decision = policy.check(
                spec.capability, actor=actor, grant=grant,
                confirmation=confirmation,
                context={
                    "tool": name,
                    "args_digest": digest,
                    "oversight": is_oversight_target(
                        name, spec.capability, kwargs),
                },
            )
            if not decision.allowed:
                self._audit(name, actor, spec.capability, "deny", kwargs, 0.0, error=decision.reason)
                self._bump_stats(denied=1)
                return Err(CapabilityDenied(decision.reason, capability=spec.capability, actor=actor))
        elif self.enforce and spec.capability and not grant.grants(spec.capability):
            self._audit(name, actor, spec.capability, "deny", kwargs, 0.0, error="not granted")
            self._bump_stats(denied=1)
            return Err(
                CapabilityDenied(
                    f"actor {actor!r} lacks {spec.capability!r}",
                    capability=spec.capability, actor=actor,
                )
            )

        # Doc 18 P3 leases, exercised (public-surface fix 5): a spec
        # that DECLARES lease_needs fences its declared resources for
        # the duration of the call — acquired here, at the one
        # dispatch funnel every production call passes, and released
        # in the finally below. Contention is the designed typed
        # refusal (never a silent wait, never a steal); lease
        # machinery failure fails OPEN with the failure recorded — a
        # broken lease store must not take tool calls down (the
        # doc-20 P2 healer's posture at this same funnel).
        lease_holds, contention = self._acquire_declared_leases(spec)
        if contention is not None:
            self._audit(name, actor, spec.capability, "deny", kwargs,
                        0.0, error=contention)
            self._bump_stats(denied=1)
            return Err(ToolError(contention))
        try:
            try:
                result = self._invoke_tool_fn(spec, name, actor, kwargs)
            except Exception as exc:  # noqa: BLE001 - tool failures are results
                elapsed = time.perf_counter() - started
                error = classify(exc)
                self._audit(name, actor, spec.capability, "allow", kwargs, elapsed, error=error.message)
                self._bump_stats(errors=1, calls=1, seconds=elapsed)
                _log.debug("tool %s failed: %s", name, error.message)
                self._record_failure_ledger(name, error.message, str(exc))
                return Err(error)

            elapsed = time.perf_counter() - started
            outcome = self._translate_result(spec, result)
            if outcome.ok:
                self._audit(name, actor, spec.capability, "allow", kwargs,
                            elapsed, ok=True)
                self._bump_stats(calls=1, seconds=elapsed)
            else:
                # A domain failure reported in-band (typed result or the
                # legacy dict protocol) is a failure for events, stats,
                # and the failure ledger exactly like a raised one — F08:
                # it must not flow down the successful-call path.
                error = outcome.error
                self._audit(name, actor, spec.capability, "allow", kwargs,
                            elapsed, error=error.message)
                self._bump_stats(errors=1, calls=1, seconds=elapsed)
                _log.debug("tool %s reported failure: %s", name, error.message)
                self._record_failure_ledger(name, error.message, error.message)
            return outcome
        finally:
            self._release_declared_leases(lease_holds)

    # ── doc 18 P3 lease seat (public-surface fix 5) ──────────────

    def _lease_store(self) -> Any:
        """The lease authority over the context's db, or None when
        this registry's context carries no database (declarations
        then stay declared-but-unfenced in this process — the
        listing still shows them; production contexts carry a db)."""
        db = getattr(self.context, "db", None) if self.context else None
        if db is None:
            return None
        from ..core.leases import LeaseStore

        return LeaseStore(db)

    def _acquire_declared_leases(
            self, spec: ToolSpec,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Acquire every resource ``spec.lease_needs`` declares.

        Returns ``(holds, contention)``: holds are the leases THIS
        call newly took (an idempotent same-holder re-acquire is not
        this frame's to release — the outer frame owns it);
        contention is the designed refusal text when another holder
        fences a declared resource. Any machinery failure fails
        open: the failure is recorded and the call proceeds
        unfenced.
        """
        if not spec.lease_needs:
            return [], None
        try:
            store = self._lease_store()
            if store is None:
                return [], None
            holder = f"tool:{spec.name}"
            holds: list[dict[str, Any]] = []
            for resource in spec.lease_needs:
                res = store.acquire(resource, holder,
                                    ttl_s=_TOOL_LEASE_TTL_S)
                if not res.get("granted"):
                    self._release_declared_leases(holds, store=store)
                    holder_now = res.get("holder_ref") or "another holder"
                    return [], (
                        f"tool {spec.name!r} needs resource "
                        f"{resource!r}, held by {holder_now} (lease "
                        f"generation {res.get('generation')}) — the "
                        "call was not run; retry once the holder "
                        "releases it")
                if not res.get("already_held"):
                    holds.append(res["lease"])
            return holds, None
        except Exception as exc:  # noqa: BLE001 - fail open, recorded
            record_failure(
                "tools.registry.ToolRegistry._acquire_declared_leases",
                exc)
            return [], None

    def _release_declared_leases(self, holds: list[dict[str, Any]],
                                 *, store: Any = None) -> None:
        """Release the leases one call took. Never raises: a refused
        release (the TTL lapsed mid-call and a newer generation owns
        the resource now) is the fencing working as designed — the
        stale release is refused and that lease stands on its own
        schedule."""
        if not holds:
            return
        try:
            store = store or self._lease_store()
            if store is None:
                return
            for lease in holds:
                store.release(lease["lease_id"], lease["generation"])
        except Exception as exc:  # noqa: BLE001 - release never breaks a call
            record_failure(
                "tools.registry.ToolRegistry._release_declared_leases",
                exc)

    def _invoke_tool_fn(self, spec: ToolSpec, name: str, actor: str,
                        kwargs: dict[str, Any]) -> Any:
        """Run the tool's callable — through the self-healing
        executor when an error system is wired (doc 20 P2).

        Every production tool call funnels through here (via
        :meth:`_call_inner`, under :meth:`call`). Until boot wires
        an error system this is the plain call, exactly as before.
        Once wired, the call runs under the subsystem's
        :class:`~nomorals.core.selfheal.SelfHealingExecutor`: the
        executor journals the incident, attempts recovery for the
        failure classes it handles (a verified recovery is promoted
        to the journal's known-fix table by the journal itself),
        and returns the recovered result. When recovery does not
        produce a result, the tool's OWN exception is re-raised so
        the caller's error path (classify → audit → ledger → Err)
        sees precisely the failure it would have seen unwired.

        Fail-open for the host: if the healing machinery itself
        raises, the failure is recorded (failure ledger + a journal
        incident attempt) and the invocation falls back to whatever
        the callable itself did — its result if it produced one,
        its exception if it raised one, a direct call if it never
        ran. The healer can never take the tool call down with it.
        """

        def _raw() -> Any:
            return spec.fn(**kwargs) if kwargs else spec.fn()

        try:
            from ..core.error_system import get_error_system

            es = get_error_system()
        except Exception:  # noqa: BLE001 - unwired is a normal state
            es = None
        if es is None:
            return _raw()

        captured: dict[str, Any] = {}

        def _tracked() -> Any:
            try:
                value = _raw()
            except Exception as exc:  # noqa: BLE001 - captured verbatim
                captured["exc"] = exc
                raise
            captured["value"] = value
            return value

        try:
            outcome = es.healer_for(f"tools/{name}").execute(
                _tracked,
                context={"operation": name, "tool": name,
                         "actor": actor},
            )
        except Exception as heal_exc:  # noqa: BLE001 - fail-open, above
            record_failure("ToolRegistry._invoke_tool_fn:healer",
                           heal_exc)
            try:
                es.journal.record_incident(
                    heal_exc, subsystem=f"tools/{name}",
                    context={"operation": name,
                             "healing_failure": True})
            except Exception as journal_exc:  # noqa: BLE001 - journal may be the break
                record_failure("ToolRegistry._invoke_tool_fn:journal",
                               journal_exc)
            if "value" in captured:
                return captured["value"]
            if "exc" in captured:
                raise captured["exc"] from heal_exc
            return _raw()
        if outcome is not None and getattr(outcome, "ok", False):
            return outcome.result
        if "exc" in captured:
            raise captured["exc"]
        # The healer declined without the callable ever raising
        # (e.g. an open circuit breaker fast-path): the caller's
        # error must be the tool's own, so invoke it directly.
        return _raw()

    def _translate_result(self, spec: ToolSpec,
                          result: Any) -> Outcome[Any]:
        """Join dispatch success and domain success (F08).

        A tool returning an :class:`OpResult` states its domain
        outcome in the type. A tool registered with
        ``result_protocol="dict_ok"`` speaks the legacy dict
        protocol; its ``{"ok": False, ...}`` becomes a typed error
        here instead of a wrapped success. Every other value —
        including dicts that merely contain an ``ok`` field — is
        data and passes through untouched.
        """
        if isinstance(result, OpResult):
            if result.status == "success":
                return Ok(_maybe_truncate(result.value,
                                          spec.max_result_chars))
            if result.status == "partial":
                return Ok(result)
            if result.status == "uncertain":
                return Err(ToolError(
                    result.error or "the operation's outcome is uncertain",
                    code="tool.result_uncertain", retryable=False))
            return Err(ToolError(
                result.error or "the tool reported failure",
                retryable=bool(result.retryable)))
        if spec.result_protocol == "dict_ok" and isinstance(result, dict):
            if result.get("ok") is False:
                return Err(ToolError(
                    str(result.get("error") or "the tool reported failure"),
                    retryable=bool(result.get("retryable", False))))
        return Ok(_maybe_truncate(result, spec.max_result_chars))

    def _record_failure_ledger(self, tool: str, message: str,
                                detail: str) -> None:
        """Wave 76: real tool errors land in the failure ledger so the
        failure analyzer can learn from them (and routing can demote what
        keeps breaking). Best-effort, never raises, no recursion into the
        failure tooling itself.

        The row carries the same attribution
        :meth:`FailureAnalyzer.record` writes — the deterministic
        ``fingerprint`` (source|family|skill|operation|normalized error)
        and ``skill`` = the tool name (the ledger's skill/tool
        attribution slot). Without them the row is invisible to the
        consumers that key on those columns: lesson-usefulness
        recurrence checks match on ``fingerprint`` and skill-evolution
        detection groups on ``skill``, so a stripped row silently
        read as "this failure never recurred / implicates nothing".
        """
        db = getattr(self.context, "db", None) if self.context else None
        if db is None or getattr(self, "_recording", False):
            return
        self._recording = True
        try:
            fingerprint = ""
            try:
                from ..core.errors import failure_fingerprint

                fingerprint = failure_fingerprint(
                    "tool", detail[:500], "", tool)
            except Exception as e:  # noqa: BLE001 — attribution is a bonus
                record_failure("ToolRegistry._record_failure_ledger:fingerprint", e)
                fingerprint = ""
            # Doc 20 §9: no raw secret in logs — the ledger's free
            # text feeds immune case files and surfaces, so the
            # stored text is redacted at this write seam (the
            # fingerprint/family above still read the raw detail
            # in memory only; nothing raw is persisted).
            from ..core.errors import redact_secrets

            summary = redact_secrets(f"{tool} failed {message}")[:500]
            error = redact_secrets(detail)[:500]
            try:
                from ..storage.rowstore import attached_rows
                table = attached_rows(db, "failures")
            except Exception:  # noqa: BLE001 - missing table / unusable handle
                table = None
            if table is not None:
                # put is an upsert; the id is fresh, so this is an
                # insert — the row is the carry-v1 document for the
                # same values (defaults filled as SQLite would).
                table.put({"id": f"tool-{int(time.time_ns())}",
                           "source": "tool", "summary": summary,
                           "error": error,
                           "family": self._failure_family(detail or message),
                           "lesson": "", "ts": time.time(),
                           "fingerprint": fingerprint, "skill": tool})
            else:
                db.execute(
                    "INSERT INTO failures (id, source, summary, error, family, "
                    "lesson, ts, fingerprint, skill) VALUES (?,?,?,?,?,?,?,?,?)",
                    (f"tool-{int(time.time_ns())}", "tool",
                     summary, error,
                     self._failure_family(detail or message), "", time.time(),
                     fingerprint, tool))
        except Exception as e:  # noqa: BLE001 — the ledger never sinks the result
            record_failure("ToolRegistry._record_failure_ledger:insert", e)
        finally:
            self._recording = False

    @staticmethod
    def _failure_family(text: str) -> str:
        try:
            from ..core.errors import categorize

            return categorize(text)
        except Exception as e:  # noqa: BLE001
            record_failure("ToolRegistry._failure_family", e)
            return "tool"

    def _bump_stats(self, **deltas: float) -> None:
        """Thread-safe stats increments (Phase D parallel call_many)."""
        with self._lock:
            for key, delta in deltas.items():
                self.stats[key] = self.stats.get(key, 0.0) + delta

    # -- idempotency: durable effect contract --
    @staticmethod
    def _args_digest(kwargs: dict[str, Any]) -> str:
        try:
            from ..core.oversight import args_digest

            return args_digest(kwargs)
        except Exception:  # noqa: BLE001 - digest must never break dispatch
            try:
                canon = json.dumps(kwargs or {}, sort_keys=True, default=str)
            except Exception:  # noqa: BLE001
                canon = repr(kwargs or {})
            return hashlib.sha256(canon.encode("utf-8")).hexdigest()

    def _idempotency_table(self) -> bool:
        """Create the durable record table once. False when no db."""
        if self._idempotency_db_ready:
            return True
        db = getattr(self.context, "db", None) if self.context else None
        if db is None:
            return False
        try:
            db.execute(
                "CREATE TABLE IF NOT EXISTS idempotency_records ("
                "tool TEXT NOT NULL, key TEXT NOT NULL, actor TEXT NOT NULL,"
                " args_digest TEXT NOT NULL, tool_version TEXT NOT NULL,"
                " outcome_json TEXT NOT NULL, ts REAL NOT NULL,"
                " PRIMARY KEY (tool, key))")
            # F01: the durable claim — written BEFORE the effect runs,
            # so a crash between effect and record leaves a visible
            # in-flight operation (reported uncertain), never a key a
            # retry can silently re-execute. One row per (tool, key):
            # the primary key IS the cross-process fence.
            db.execute(
                "CREATE TABLE IF NOT EXISTS idempotency_claims ("
                "tool TEXT NOT NULL, key TEXT NOT NULL,"
                " owner_token TEXT NOT NULL, actor TEXT NOT NULL,"
                " args_digest TEXT NOT NULL, tool_version TEXT NOT NULL,"
                " claimed_at REAL NOT NULL,"
                " PRIMARY KEY (tool, key))")
            self._idempotency_db_ready = True
            return True
        except Exception as e:  # noqa: BLE001 - durability is best-effort
            record_failure("ToolRegistry._idempotency_table", e)
            return False

    def _idempotency_load(self, name: str, key: str) -> _IdempotencyRecord | None:
        """Memory first, then the durable table (restart recovery)."""
        rec = self._idempotency_records.get((name, key))
        if rec is not None:
            return rec
        if not self._idempotency_table():
            return None
        db = getattr(self.context, "db", None)
        try:
            row = db.query_one(
                "SELECT * FROM idempotency_records WHERE tool = ? AND key = ?",
                (name, key))
        except Exception as e:  # noqa: BLE001
            record_failure("ToolRegistry._idempotency_load:query", e)
            return None
        if not row:
            return None
        try:
            outcome: Outcome[Any] = Ok(
                _decode_typed(json.loads(row["outcome_json"])))
        except Exception as e:  # noqa: BLE001 - a corrupt row is a miss
            record_failure("ToolRegistry._idempotency_load:decode", e)
            return None
        rec = _IdempotencyRecord(
            tool=name, key=key, actor=str(row["actor"]),
            args_digest=str(row["args_digest"]),
            tool_version=str(row["tool_version"]),
            outcome=outcome, created_at=float(row["ts"] or 0.0))
        with self._lock:
            self._idempotency_records[(name, key)] = rec
        return rec

    def _idempotency_store(self, rec: _IdempotencyRecord) -> None:
        """Persist a successful idempotent result (memory + db)."""
        with self._lock:
            self._idempotency_records[(rec.tool, rec.key)] = rec
            while len(self._idempotency_records) > self._idempotency_limit:
                self._idempotency_records.pop(
                    next(iter(self._idempotency_records)))
        if self._idempotency_table():
            db = getattr(self.context, "db", None)
            try:
                db.execute(
                    "INSERT OR REPLACE INTO idempotency_records "
                    "(tool, key, actor, args_digest, tool_version,"
                    " outcome_json, ts) VALUES (?,?,?,?,?,?,?)",
                    (rec.tool, rec.key, rec.actor, rec.args_digest,
                     rec.tool_version,
                     json.dumps(_encode_typed(rec.outcome.value)),
                     rec.created_at))
            except Exception as e:  # noqa: BLE001 - durability is best-effort
                record_failure("ToolRegistry._idempotency_store", e)

    def _idempotency_replay(
        self, name: str, key: str, actor: str, digest: str,
        tool_version: str = "",
    ) -> Outcome[Any] | None:
        """Replay / reject for a stored record. None = no record (miss)."""
        rec = self._idempotency_load(name, key)
        if rec is None:
            return None
        if rec.actor != actor:
            return Err(ValidationError(
                f"idempotency key {key!r} for tool {name!r} belongs to "
                f"another actor; result retrieval needs that actor's "
                f"authorization"))
        if rec.args_digest != digest:
            return Err(ValidationError(
                f"idempotency key {key!r} for tool {name!r} was already used "
                f"with different arguments (conflict) — refusing to return "
                f"an unrelated result or re-execute"))
        if rec.tool_version != tool_version:
            return Err(ValidationError(
                f"idempotency key {key!r} for tool {name!r} was recorded "
                f"under tool version {rec.tool_version!r} but the tool is "
                f"now version {tool_version!r} (conflict) — refusing to "
                f"return a stale result or re-execute"))
        return rec.outcome

    def _idempotency_uncertain(self, name: str, key: str,
                               why: str) -> Outcome[Any]:
        """The explicit uncertain outcome (F01): another owner holds
        this key and its result cannot be known yet. Returned instead
        of ever letting a waiter become a duplicate executor."""
        return Err(ToolError(
            f"idempotent operation {name!r} with key {key!r} {why}; "
            "refusing to execute a duplicate — the outcome is "
            "uncertain until the original operation is reconciled",
            code="tool.idempotency_uncertain", retryable=False))

    def _idempotency_claim_row(self, name: str, key: str) -> Any:
        if not self._idempotency_table():
            return None
        db = getattr(self.context, "db", None)
        try:
            return db.query_one(
                "SELECT * FROM idempotency_claims "
                "WHERE tool = ? AND key = ?", (name, key))
        except Exception as e:  # noqa: BLE001 - a read failure is a miss
            record_failure("ToolRegistry._idempotency_claim_row", e)
            return None

    def _idempotency_claim_forget(self, name: str, key: str,
                                  owner_token: str) -> None:
        """Drop our durable claim (only ours — the token must match)."""
        if not self._idempotency_table():
            return
        db = getattr(self.context, "db", None)
        try:
            db.execute(
                "DELETE FROM idempotency_claims "
                "WHERE tool = ? AND key = ? AND owner_token = ?",
                (name, key, owner_token))
        except Exception as e:  # noqa: BLE001 - claim cleanup is recorded
            record_failure("ToolRegistry._idempotency_claim_forget", e)

    def _idempotency_claim(
        self, name: str, key: str, actor: str, digest: str,
        tool_version: str, owner_token: str,
    ) -> tuple[str, Outcome[Any] | None]:
        """Claim (tool, key) for execution, durably and atomically.

        Returns ``("owner", None)`` when this caller holds the claim
        and must execute; ``("replay", outcome)`` when a terminal
        record already exists (the replay performs the actor /
        digest / version conflict checks); ``("uncertain", outcome)``
        when another owner — in this process or another — holds the
        claim and no terminal record has appeared within the wait
        budget, or the claim is stale (its owner may have crashed
        after applying the effect). A waiter NEVER falls through to
        executing someone else's key.
        """
        slot = (name, key)
        deadline = time.time() + max(0.05, float(self._idempotency_wait_s))
        while True:
            with self._idempotency_cond:
                while slot in self._idempotency_inflight:
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        return "uncertain", self._idempotency_uncertain(
                            name, key,
                            "is still in flight under another caller")
                    self._idempotency_cond.wait(
                        timeout=min(0.5, remaining))
                    hit = self._idempotency_replay(
                        name, key, actor, digest,
                        tool_version=tool_version)
                    if hit is not None:
                        return "replay", hit
                # The slot is free in this process. Take the durable
                # claim before marking the slot — the claim row is the
                # cross-process fence, inserted BEFORE any effect.
                if self._idempotency_table():
                    db = getattr(self.context, "db", None)
                    try:
                        db.execute(
                            "INSERT INTO idempotency_claims "
                            "(tool, key, owner_token, actor, args_digest,"
                            " tool_version, claimed_at)"
                            " VALUES (?,?,?,?,?,?,?)",
                            (name, key, owner_token, actor, digest,
                             tool_version, time.time()))
                    except ConstraintViolation:
                        # Another process owns the claim — the flag
                        # drops control to the poll below.
                        owner_here = False
                    except Exception as e:  # noqa: BLE001
                        # Durability degraded, never silent: record it
                        # and fall back to the in-process fence.
                        record_failure(
                            "ToolRegistry._idempotency_claim:insert", e)
                        self._idempotency_inflight[slot] = threading.Event()
                        return "owner", None
                    else:
                        owner_here = True
                    if owner_here:
                        self._idempotency_inflight[slot] = \
                            threading.Event()
                        return "owner", None
                else:
                    self._idempotency_inflight[slot] = threading.Event()
                    return "owner", None
            # Another process holds the durable claim: poll for its
            # terminal record until it lands, the claim is abandoned
            # (owner failed — the key frees up), the claim goes stale,
            # or the wait budget elapses.
            while True:
                hit = self._idempotency_replay(
                    name, key, actor, digest, tool_version=tool_version)
                if hit is not None:
                    return "replay", hit
                row = self._idempotency_claim_row(name, key)
                if row is None:
                    break  # claim gone with no record: try to claim
                if time.time() - float(row["claimed_at"] or 0) \
                        > self._idempotency_claim_stale_s:
                    return "uncertain", self._idempotency_uncertain(
                        name, key,
                        "was claimed by an owner that never published "
                        "a result (it may have crashed after applying "
                        "the effect)")
                if time.time() >= deadline:
                    return "uncertain", self._idempotency_uncertain(
                        name, key,
                        "is still in flight under another process")
                time.sleep(0.05)

    def _idempotency_release(self, name: str, key: str) -> None:
        slot = (name, key)
        with self._idempotency_cond:
            event = self._idempotency_inflight.pop(slot, None)
            if event is not None:
                event.set()
            self._idempotency_cond.notify_all()

    def _emit_tool_call(self, *, name: str, actor: str, digest: str,
                        ok: bool, seconds: float, error: str = "",
                        phase: str) -> None:
        """Publish a ``tool.call`` bus event (timeline/replay join key).

        Best-effort: a broken bus must never break tool execution.
        Correlation ids ride along so replay can join this call to its
        request/run/mission.
        """
        try:
            from ..core.correlation import current_correlation
            from ..core.events import Event, global_bus

            corr = current_correlation()
            global_bus.publish(Event(
                topic="tool.call",
                data={
                    "tool": name, "actor": actor, "args_digest": digest,
                    "ok": ok, "seconds": round(seconds, 3), "error": error,
                    "phase": phase,
                    "request_id": corr.get("request_id", ""),
                    "run_id": corr.get("run_id", ""),
                    "mission_id": corr.get("mission_id", ""),
                    "correlation_id": corr.get("run_id", "")
                    or corr.get("request_id", ""),
                },
                source="nomorals.tools.registry"))
        except Exception:  # noqa: BLE001 - events never break tools
            _log.debug("tool.call event failed", exc_info=True)

    def call(
        self,
        name: str,
        /,
        *args: Any,
        actor: str = "system",
        capabilities: CapabilitySet | None = None,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> Outcome[Any]:
        """Check the capability, run the tool, and audit the call.

        ``idempotency_key`` makes a call safely repeatable: a previous
        successful result for the same (tool, key, actor, argument
        digest, tool version) is returned instead of re-executing —
        the MCP two-step rule for destructive work (preview, then commit
        with a key so a retry can't double-apply). Reuse with different
        arguments is a conflict error, never a stale replay; reuse by a
        different actor is denied. Concurrent duplicates execute once:
        the second caller waits for the owner's result. Successful
        results persist to the db when one is available, so a restart
        keeps the protection. The claim is taken durably BEFORE the
        effect runs: a caller that cannot obtain the owner's result
        within the wait budget — or that finds a claim whose owner
        never published (a crash after the effect) — receives an
        explicit ``tool.idempotency_uncertain`` error instead of
        silently executing the operation a second time.
        """
        # Reject extra positional arguments with a proper error outcome
        if args:
            return Err(ToolError(
                f"call() takes 1 positional argument but {1 + len(args)} were given; "
                f"pass tool parameters as keywords"
            ))
        spec = self._tools.get(name)
        if spec is None:
            return Err(ToolNotFound(_unknown_tool_message(name, self._tools)))
        if not idempotency_key:
            started = time.perf_counter()
            self._emit_tool_call(name=name, actor=actor, digest="",
                                 ok=True, seconds=0.0, phase="start")
            outcome = self._call_inner(
                name, actor=actor, capabilities=capabilities,
                confirmation=confirmation, **kwargs)
            elapsed = time.perf_counter() - started
            self._emit_tool_call(
                name=name, actor=actor, digest=self._args_digest(kwargs),
                ok=bool(getattr(outcome, "ok", False)), seconds=elapsed,
                error="" if getattr(outcome, "ok", False)
                else str(getattr(getattr(outcome, "error", None),
                                 "message", "") or ""),
                phase="finish")
            return outcome

        digest = self._args_digest(kwargs)
        hit = self._idempotency_replay(name, idempotency_key, actor, digest,
                                       tool_version=spec.version)
        if hit is not None:
            if hit.ok:
                self._audit(name, actor, spec.capability, "allow", kwargs,
                            0.0, ok=True)
            return hit
        # Claim BEFORE the effect runs (F01): the durable claim is
        # the fence against both concurrent callers and a crash
        # between the effect and its record. A duplicate waits for
        # the owner's terminal record; if none appears within the
        # wait budget it receives an explicit uncertain outcome —
        # never a silent second execution.
        owner_token = new_id()
        verdict, verdict_outcome = self._idempotency_claim(
            name, idempotency_key, actor, digest, spec.version,
            owner_token)
        if verdict != "owner":
            if verdict_outcome is not None and verdict_outcome.ok:
                self._audit(name, actor, spec.capability, "allow", kwargs,
                            0.0, ok=True)
            return verdict_outcome
        started = time.perf_counter()
        self._emit_tool_call(name=name, actor=actor, digest=digest,
                             ok=True, seconds=0.0, phase="start")
        completed = False
        try:
            outcome = self._call_inner(
                name, actor=actor, capabilities=capabilities,
                confirmation=confirmation, **kwargs)
            completed = True
        finally:
            if not completed:
                # _call_inner escaped (error or interrupt): free the
                # key so a later retry can run, then let the
                # exception propagate untouched.
                self._idempotency_claim_forget(name, idempotency_key,
                                               owner_token)
                self._idempotency_release(name, idempotency_key)
        elapsed = time.perf_counter() - started
        self._emit_tool_call(
            name=name, actor=actor, digest=digest,
            ok=bool(getattr(outcome, "ok", False)), seconds=elapsed,
            error="" if getattr(outcome, "ok", False)
            else str(getattr(getattr(outcome, "error", None),
                             "message", "") or ""),
            phase="finish")
        # Publish BEFORE waking any waiter: the terminal record is
        # stored first, then the claim is dropped, and only then is
        # the in-flight reservation released. (The previous order —
        # release in a finally, store afterward — let a waiter slip
        # into the gap and execute the same key a second time.)
        # Only a true success is terminal: failures free the key for
        # a retry, and a partial OpResult is not a finished effect.
        if outcome.ok and not (
                isinstance(outcome.value, OpResult)
                and outcome.value.status != "success"):
            self._idempotency_store(_IdempotencyRecord(
                tool=name, key=idempotency_key, actor=actor,
                args_digest=digest, tool_version=spec.version,
                outcome=outcome, created_at=time.time()))
        self._idempotency_claim_forget(name, idempotency_key,
                                       owner_token)
        self._idempotency_release(name, idempotency_key)
        return outcome

    def call_many(self, calls: list[tuple[str, dict[str, Any]]],
                  *, max_workers: int = 1, **common: Any) -> list[Outcome[Any]]:
        """Run several tool calls; ``max_workers > 1`` runs them in parallel
        (Phase D, bounded — default 8 in the explore phase) and preserves
        call order in the results.  ``max_workers=1`` is the old serial
        behavior."""
        if max_workers <= 1 or len(calls) <= 1:
            return [self.call(name, **{**common, **kwargs})
                    for name, kwargs in calls]

        # Pool threads do not inherit the caller's contextvars, so a
        # bare ``self.call`` on a worker thread runs with an EMPTY
        # context: correlation ids (request/run/mission) vanish from
        # the tool.call events those calls emit, and replay cannot
        # join them to their turn. Capture one context copy per call
        # HERE, on the submitting thread (each copy is entered by
        # exactly one worker), mirroring core/jobs.py's submit.
        captured = [(call, contextvars.copy_context()) for call in calls]

        def _one(item: tuple[tuple[str, dict[str, Any]],
                             contextvars.Context]) -> Outcome[Any]:
            (name, kwargs), ctx = item
            return ctx.run(self.call, name, **{**common, **kwargs})

        with ThreadPoolExecutor(max_workers=max_workers,
                                thread_name_prefix="tool-call") as pool:
            return list(pool.map(_one, captured))

    def request_approval(
        self,
        name: str,
        *,
        actor: str = "",
        title: str = "",
        timeout_s: float = 60.0,
        args_digest: str | None = None,
    ) -> str | None:
        """Mint a confirmation token for a sensitive tool via fingerprint.

        ``args_digest`` binds the minted token to the exact arguments
        approved (see :mod:`nomorals.core.oversight`); oversight
        actions require a bound token.

        Uses the biometric path when the tool requires it — either declared
        (``spec.confirm == "biometric"``) or via the policy (the capability
        is in :attr:`Capability.BIOMETRIC` or a ``biometric`` rule matches).
        Returns None when no biometric is required (the text-confirm flow
        owns plain confirmations), when the tool is unknown, when no policy
        is attached, or on any failure. Never raises and never prompts on
        its own: callers invoke this explicitly from an interactive context
        only — ``call()`` itself never blocks on a fingerprint dialog.
        """
        try:
            spec = self._tools.get(name)
            if spec is None:
                return None
            policy = getattr(self.context, "policy", None) if self.context else None
            biometric_required = spec.confirm == "biometric"
            if not biometric_required and policy is not None and spec.capability:
                biometric_required = policy.requires_biometric(spec.capability)
            if not biometric_required or policy is None:
                return None
            from ..core.policy import approve_with_biometric
            from ..native.biometric import biometric_available, request_biometric

            return approve_with_biometric(
                policy,
                spec.capability,
                title=title or f"approve {name}",
                timeout_s=timeout_s,
                biometric=(biometric_available, request_biometric),
                args_digest=args_digest,
            )
        except Exception as e:  # noqa: BLE001 - approval must never raise
            record_failure("ToolRegistry.request_approval", e)
            return None

    # ── auditing ─────────────────────────────────────────────────────────────
    def _audit(
        self,
        name: str,
        actor: str,
        capability: str,
        decision: str,
        kwargs: dict[str, Any],
        elapsed: float,
        *,
        ok: bool = False,
        error: str = "",
    ) -> None:
        entry = {
            "id": new_id(),
            "tool": name,
            "actor": actor,
            "capability": capability,
            "decision": decision,
            "status": "ok" if ok else ("denied" if decision == "deny" else "error"),
            "args_digest": _digest(kwargs),
            "duration_ms": round(elapsed * 1000, 3),
            "error": error,
            "ts": time.time(),
        }
        with self._lock:
            self.calls.append(entry)
            if len(self.calls) > self._call_limit:
                del self.calls[: len(self.calls) - self._call_limit]
            # Per-tool stats: what lets routing demote what keeps breaking.
            per = self._tool_stats.setdefault(name, {
                "calls": 0, "denied": 0, "errors": 0, "seconds": 0.0,
                "last_ts": 0.0, "last_status": "", "last_error": "",
                "last_duration_ms": 0.0,
            })
            status = entry["status"]
            per["calls"] += 1
            if status == "denied":
                per["denied"] += 1
            elif status == "error":
                per["errors"] += 1
            per["seconds"] = round(per["seconds"] + elapsed, 3)
            per["last_ts"] = entry["ts"]
            per["last_status"] = status
            per["last_error"] = error
            per["last_duration_ms"] = entry["duration_ms"]
        db = getattr(self.context, "db", None) if self.context else None
        if db is not None:
            try:
                db.insert(
                    "tool_calls",
                    {
                        "id": entry["id"], "actor": actor, "tool": name,
                        "capability": capability, "decision": decision,
                        "args_digest": entry["args_digest"], "status": entry["status"],
                        "duration_ms": entry["duration_ms"], "error": error,
                        "created_at": entry["ts"],
                    },
                )
            except Exception as exc:  # noqa: BLE001 - auditing must never break a tool call
                _log.debug("could not persist tool call: %s", exc)

    def audit_trail(self, limit: int = 50, tool: str = "") -> list[dict[str, Any]]:
        items = self.calls if not tool else [c for c in self.calls if c["tool"] == tool]
        return items[-limit:]

    def stats_snapshot(self) -> dict[str, Any]:
        return {**self.stats, "tools": len(self._tools), "names": self.names()}

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools


def _digest(kwargs: dict[str, Any]) -> str:
    """Stable, non-reversible digest of call arguments for the audit log."""
    try:
        payload = json.dumps(kwargs, sort_keys=True, default=str)
    except (TypeError, ValueError):
        payload = repr(kwargs)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _unknown_tool_message(name: str, tools: dict[str, ToolSpec]) -> str:
    """Teachable 'unknown tool' error: suggest close names and the
    discovery tools instead of dumping the whole catalog."""
    import difflib

    candidates = difflib.get_close_matches(name, tools.keys(), n=5, cutoff=0.5)
    msg = f"unknown tool {name!r}."
    if candidates:
        msg += f" Did you mean: {', '.join(candidates)}?"
    msg += (" Use 'tools_list' to browse the catalog or describe() for one"
            " tool's schema.")
    return msg


def _maybe_truncate(result: Any, limit: int) -> Any:
    """Truncate over-long string results WITH an explicit notice.

    MCP rule: never truncate silently — the model must know output was
    cut so it can ask for the rest (pagination, offsets) instead of
    reasoning from a fragment as if it were complete.
    """
    if not isinstance(result, str) or limit <= 0 or len(result) <= limit:
        return result
    notice = (f"\n\n[…truncated: showing {limit:,} of {len(result):,} chars — "
              f"narrow the request or page through the source for the rest]")
    return result[:limit] + notice


def _infer_parameters(fn: Callable[..., Any]) -> dict[str, Any]:
    """Best-effort parameter schema from a signature."""
    out: dict[str, Any] = {}
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):  # pragma: no cover - builtins
        return out
    hints = getattr(fn, "__annotations__", {})
    for name, param in signature.parameters.items():
        if name in {"self", "cls"}:
            continue
        entry: dict[str, Any] = {"type": _type_name(hints.get(name, ""))}
        if param.default is inspect.Parameter.empty:
            entry["required"] = True
        else:
            entry["default"] = param.default if _jsonable(param.default) else str(param.default)
        out[name] = entry
    return out


#: Python type names -> JSON Schema type names. ``_type_name`` maps only
#: these exact simple names; anything else (``list[str]``, ``str | None``,
#: ``Optional[str]``, …) passes through unchanged.
_TYPE_ALIASES = {
    "str": "string",
    "int": "integer",
    "bool": "boolean",
    "float": "number",
    "list": "array",
    "dict": "object",
    "bytes": "string",
}


def _type_name(hint: Any) -> str:
    if not hint:
        return "any"
    if isinstance(hint, str):
        name = hint.lower()
    else:
        name = getattr(hint, "__name__", str(hint)).lower()
    return _TYPE_ALIASES.get(name, name)


def _jsonable(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool, type(None)))
