"""Tool registry: schema, dispatch, permission gating, and an audit trail.

Every tool declares the capability it needs. Every call is checked against the
caller's grant and logged — actor, argument digest, decision, outcome, duration.
That log is what makes "what did the agent do while I wasn't looking" answerable,
which is the minimum bar for leaving an autonomous system running unattended.
"""

from __future__ import annotations

import ast
import contextlib
import contextvars
import fnmatch
import functools
import hashlib
import inspect
import json
import os
import re
import sys
import threading
import time
import tokenize
import types
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..core.errors import (
    CapabilityDenied,
    ConstraintViolation,
    ToolError,
    ToolNotFound,
    ValidationError,
    classify,
)
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from ..core.ids import new_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import CapabilitySet
from ..core.result import Err, Ok, Outcome
from ..storage.hashchain import append_chained
from .lease_needs import declared_lease_needs
from .plain_word_examples import merge_examples
from .registry_failures import record_failure
from .registry_incidents import FAILURE_KINDS, Incident, IncidentsLedger
from .registry_incidents import INCIDENT_KINDS as _INCIDENT_KINDS
from .typed_encoding import _decode_typed, _encode_typed

__all__ = ["ToolRegistry", "ToolSpec", "ToolHealth", "OpResult", "current_call_frame",
           "sanitize_tool_description", "annotations_for_kind",
           "CANCELLATION_MECHANISMS", "LISTING_GROUPS"]

_log = get_logger(__name__)

#: The live tool-call frame stack (nested-call grant inheritance).
#: Each frame: {tool, actor, grant, routine_grant, depth}. A tool body
#: that calls back into the registry without explicit capabilities
#: inherits its caller's grant (nested_grant_mode="inherit", default) —
#: privilege never widens, it is exactly the caller's grant — instead
#: of silently dropping to the deny-closed default. ContextVar, so
#: parallel call_many workers each see their own stack.
_CALL_FRAMES: contextvars.ContextVar[tuple] = contextvars.ContextVar(
    "nomorals_tool_call_frames", default=())


#: Per-call context override (profile-runtime Track B — the
#: loop_ctx race): :meth:`ToolRegistry.call` sets this for the
#: duration of one tool call to a shallow copy of the shared
#: context carrying that turn's ``loop_ctx``. Tools read the
#: context through :attr:`ToolRegistry.context`, so they see the
#: per-call copy; the shared context is never mutated mid-turn,
#: and two concurrent chats can never observe each other's turn
#: context. ContextVar, so each thread (each parked job) carries
#: its own override; nested calls inherit the outer call's copy
#: unless they pass an explicit context of their own.
_CALL_CONTEXT: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "nomorals_tool_call_context", default=None)


#: Capability-less tools that may run without a grant
#: (profile-runtime Track B, item 8). Strict registration rejects
#: empty capabilities, so the only capability-less tools that can
#: exist declare ``capability="none"`` — exactly these, both
#: genuinely read-only, both annotated ``read_only`` +
#: ``idempotent``. Any other capability-less tool is deny-closed
#: at call time until it is audited and added here with its reason.
#: (No census number is quoted here: counts live in
#: ``tests/registry_census.py``, measured by the gate.)
PUBLIC_CAPABILITYLESS_ALLOWLIST: dict[str, str] = {
    # help: read-only command-catalog search (helpdesk.py); knowing
    # what exists must never need a grant.
    "help": "read-only command catalog search",
    # tools_list: read-only registry listing (helpdesk.py); the
    # ranked listing itself is the public catalog.
    "tools_list": "read-only tool catalog listing",
}


def current_call_frame() -> dict[str, Any] | None:
    """The innermost live tool-call frame, or None outside a tool."""
    frames = _CALL_FRAMES.get()
    return dict(frames[-1]) if frames else None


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



_TYPE_WORDS = {
    "str": "string", "string": "string", "int": "integer",
    "integer": "integer", "bool": "boolean", "boolean": "boolean",
    "float": "number", "number": "number", "list": "array",
    "array": "array", "dict": "object", "object": "object",
    "bytes": "string", "any": "any",
}



# Registration only (slice 33): _default_max_result_chars() already
# reads this knob at call time; 0 = no truncation (whole result).
register_cap("NM_TOOL_MAX_RESULT_CHARS", 200000, area="tools",
             what="most chars of a tool result kept before truncation (0 = unlimited)")


def _default_max_result_chars() -> int:
    """NM_TOOL_MAX_RESULT_CHARS; 0 = unlimited (no cap)."""
    try:
        return int(os.environ.get("NM_TOOL_MAX_RESULT_CHARS", "200000"))
    except ValueError:
        return 200_000


def _parse_string_spec(spec: str) -> dict[str, Any]:
    """'str — the chat id' -> {type: string, description: 'the chat id'}."""
    text = spec.strip()
    match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\b(.*)$", text, re.S)
    if not match or match.group(1).lower() not in _TYPE_WORDS:
        return {"type": "any", "description": text} if text else {"type": "any"}
    rest = match.group(2).strip()
    # drop a leading parenthetical qualifier: "(optional, 10) — …"
    rest = re.sub(r"^\([^)]*\)\s*", "", rest)
    rest = rest.lstrip("—-:| ").strip()
    entry: dict[str, Any] = {"type": _TYPE_WORDS[match.group(1).lower()]}
    if rest:
        entry["description"] = rest
    return entry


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
        # Flat contract: string-form specs ("str — the chat id",
        # "int (optional, 10) — page size") used to fall through to
        # schema() as {"type": "any"} with the description discarded —
        # ~1,600 params. Parse the leading type token, keep the rest
        # as the description. Dict specs get their type normalized too
        # (list[str] / str | None are not JSON-Schema types).
        flat_out: dict[str, Any] = {}
        for name, spec in parameters.items():
            if isinstance(spec, str):
                flat_out[name] = _parse_string_spec(spec)
            elif isinstance(spec, dict):
                entry = dict(spec)
                if "type" in entry:
                    entry["type"] = _type_name(entry["type"])
                flat_out[name] = entry
            else:
                flat_out[name] = spec
        return flat_out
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

#: Delegated parameter names registration never auto-declares: private,
#: credential, confirmation and context names stay censused for the
#: author to declare explicitly or exempt with a reason — advertising
#: them would invite the model to supply what only the host may.
_DELEGATED_NEVER_DECLARE = frozenset({
    "token", "api_key", "apikey", "secret", "password", "passwd",
    "credential", "credentials", "auth", "authorization",
    "confirm", "confirmation", "confirmed",
    "context", "ctx",
})


def _delegated_declarable(name: str) -> bool:
    """Whether a delegated parameter may be auto-declared (above)."""
    lowered = name.lower()
    if lowered.startswith("_") or lowered in _DELEGATED_NEVER_DECLARE:
        return False
    if "confirm" in lowered:
        return False
    return not lowered.endswith(
        ("_token", "_key", "_secret", "_password", "_credential"))


def _reconcile_required_parameters(
        parameters: dict[str, Any], fn: Callable[..., Any],
) -> dict[str, Any]:
    """Mark handler-required declared parameters required in schema.

    Explicit parameter declarations historically omitted ``required``
    for parameters the handler cannot be dispatched without (the
    string-spec form has no required marker at all), so the schema
    advertised them optional and dispatch raised ``TypeError`` when
    the model believed it. The handler signature is the dispatch
    truth: a declared, keyword-capable parameter with no default is
    required, whatever the declaration forgot to say.

    Reconciliation is upward only. An explicit ``required: True`` on
    a parameter the handler defaults is preserved — that is a
    semantic requirement ("choose an action") the signature cannot
    see, and the schema-handler guard keeps censusing it as a
    required mismatch for the author to argue or exempt. Unreadable
    signatures and undeclared parameters are left untouched: this
    fixes the declared surface, it does not invent one.
    """
    if not isinstance(parameters, dict) or not parameters:
        return parameters
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return parameters
    out = dict(parameters)
    for name, param in signature.parameters.items():
        if name in {"self", "cls"} or name not in out:
            continue
        if param.kind not in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY):
            continue
        if param.default is not inspect.Parameter.empty:
            continue
        entry = out[name]
        if isinstance(entry, dict):
            if not entry.get("required"):
                entry = dict(entry)
                entry["required"] = True
                out[name] = entry
        else:
            out[name] = {"type": "any", "required": True}
    return out


def _declare_delegated_parameters(
        parameters: dict[str, Any], fn: Callable[..., Any],
) -> dict[str, Any]:
    """Declare the delegated surface a ``**kwargs`` handler forwards.

    The sync-wrapper shape — ``def tool(action, **kwargs): return
    impl(action, **kwargs)`` — hid the delegate's whole parameter
    surface behind ``additionalProperties: False`` (16 tools / 171
    parameters at the PR #67 measurement). The guard can enumerate
    that surface when the delegate resolves, so registration
    declares it: type and default from the delegate signature where
    known, ``any`` for literal-only consumption. Declared parameters
    are never marked required — a delegate parameter may be
    required only for one action or one forwarding branch, and the
    schema must not demand it for the others; the description says
    when the delegate itself requires it. Explicit declarations
    always win, handler keyword parameters are left to their own
    declaration, and private/credential/confirmation/context names
    are never auto-declared (see ``_DELEGATED_NEVER_DECLARE``):
    they remain censused for the author to argue. Unresolvable
    forwarding declares nothing and stays unknown.
    """
    if not isinstance(parameters, dict):
        return parameters
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return parameters
    handler_params = set(signature.parameters)
    if not any(
            param.kind is inspect.Parameter.VAR_KEYWORD
            for param in signature.parameters.values()):
        return parameters
    # Lazy import: the guard is standalone (stdlib only) and must
    # stay importable without the registry; registration is the
    # consumer, so the dependency points this way.
    try:
        from .schema_handler_guard import NO_DEFAULT, delegated_parameter_specs
    except ImportError:
        return parameters

    specs = delegated_parameter_specs(fn)
    if not specs:
        return parameters
    out = dict(parameters)
    for name in sorted(specs):
        if name in out or name in handler_params:
            continue
        if not _delegated_declarable(name):
            continue
        meta = specs[name]
        entry: dict[str, Any] = {
            "type": _type_name(meta.get("annotation") or ""),
        }
        default = meta.get("default", NO_DEFAULT)
        if default is not NO_DEFAULT and _jsonable(default):
            entry["default"] = default
        if meta.get("delegate_required"):
            entry["description"] = (
                "Forwarded to the delegate implementation, which "
                "requires it when its action runs")
        elif meta.get("literal"):
            entry["description"] = (
                "Forwarded to the delegate implementation "
                "(consumed from **kwargs)")
        else:
            entry["description"] = (
                "Forwarded to the delegate implementation")
        out[name] = entry
    return out


@dataclass
class ToolSpec:
    """A callable an agent may invoke."""

    name: str
    fn: Callable[..., Any]
    description: str = ""
    capability: str = ""
    # Per-action capability narrowing (wave 23): a multi-action tool
    # declares its MAXIMUM capability in ``capability`` (catalog
    # visibility, unknown actions) and may narrow individual
    # ``action=`` values here — a read-shaped action of a write tool
    # must not demand the write grant, and a write action must never
    # ride a read grant. Keys are action names (lower-cased), values
    # are Capability.* strings. Unlisted actions use ``capability``.
    #
    # Max-capability rungs (2026-12-25 audit): the maximum action is
    # often gated by more than ``action=`` — a sub-verb
    # (``pay`` + ``sub=charge``), a truthy parameter
    # (``publish="youtube"``), or free text that arms a stronger
    # organ (a shopping goal). Declaring only the common rung
    # (``net.out`` / ``media.gen`` / ``agent.plan`` / ``mem.read``)
    # let the maximum action ride the lesser grant. Key grammar,
    # most specific first:
    #   ``action:sub``   action= and sub= both match
    #   ``action``       action= matches
    #   ``@param~regex`` str(kwargs[param]) matches regex (search,
    #                    case-insensitive), in declaration order
    #   ``@param``       kwargs[param] is truthy / non-blank
    #   ``*``            fallback narrowing for calls matching no
    #                    key above (param-gated tools whose common
    #                    rung is below the declared maximum)
    # A call matching nothing uses ``capability`` — the maximum —
    # so an unlisted or unknown shape fails toward the strong
    # grant, never the weak one.
    action_capabilities: dict[str, str] = field(default_factory=dict)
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
    # Result protocol (F08, as amended by CR-10): a dict carrying an
    # "ok" key speaks the legacy dict protocol BY DEFAULT ({"ok": bool,
    # "error": str, "retryable": bool}) and the registry translates it
    # into a typed Outcome at the boundary, so a domain failure is
    # never wrapped — or memoized — as a success. "dict_ok" declares
    # that explicitly; it is now redundant but kept. "raw" opts a tool
    # out explicitly: its return value is data, passed through
    # untouched, even if it happens to contain an "ok" field. "" (the
    # default) is the default-on dict_ok behaviour, not raw data.
    # OpResult returns are translated independently of this field
    # (see _translate_result): success → Ok(value), partial →
    # Err(tool.result_partial), failed/uncertain → typed Err.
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
        self.parameters = _reconcile_required_parameters(
            _declare_delegated_parameters(
                _normalize_parameters(self.parameters), self.fn),
            self.fn)
        _ac: dict[str, str] = {}
        for _action, _cap in dict(self.action_capabilities or {}).items():
            _a = str(_action or "").strip().lower()
            _c = str(_cap or "").strip()
            if not _a or not _c or _c == "owner":
                raise ValidationError(
                    f"tool {self.name!r}: action_capabilities entries "
                    f"must map a non-empty action to a real capability; "
                    f"got {_action!r}: {_cap!r}")
            if _a.startswith("@") and "~" in _a:
                _param, _, _pattern = _a[1:].partition("~")
                if not _param or not _pattern:
                    raise ValidationError(
                        f"tool {self.name!r}: action_capabilities "
                        f"param-pattern keys must be '@param~regex'; "
                        f"got {_action!r}")
                try:
                    re.compile(_pattern)
                except re.error as exc:
                    raise ValidationError(
                        f"tool {self.name!r}: action_capabilities "
                        f"key {_action!r} has an invalid regex: {exc}"
                    ) from exc
            elif _a.startswith("@") and len(_a) == 1:
                raise ValidationError(
                    f"tool {self.name!r}: action_capabilities "
                    f"param keys must be '@param'; got {_action!r}")
            _ac[_a] = _c
        # One keying dimension per tool: mixing action/action:sub
        # rungs with @param rungs makes precedence ambiguous (an
        # action rung would shadow a stronger param rung), so the
        # declaration is refused rather than guessed. The "*"
        # fallback narrowing may accompany either dimension.
        _param_keys = [k for k in _ac if k.startswith("@")]
        _action_keys = [k for k in _ac
                        if not k.startswith("@") and k != "*"]
        if _param_keys and _action_keys:
            raise ValidationError(
                f"tool {self.name!r}: action_capabilities must not "
                f"mix action/action:sub keys {_action_keys!r} with "
                f"@param keys {_param_keys!r}; declare rungs on one "
                f"dimension ('*' fallback may accompany either)")
        self.action_capabilities = _ac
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

    def capability_for(self, kwargs: dict[str, Any] | None = None) -> str:
        """The capability one call needs.

        Most specific declared rung wins: ``action:sub``, then
        ``action``, then ``@param~regex`` / ``@param`` keys in
        declaration order, then the ``*`` fallback narrowing.
        A call matching no key needs the tool's declared
        (maximum) capability — unknown shapes fail strong.
        """
        if not self.action_capabilities:
            return self.capability
        kw = kwargs or {}
        action = str(kw.get("action") or "").strip().lower()
        sub = str(kw.get("sub") or "").strip().lower()
        if action and sub:
            narrowed = self.action_capabilities.get(f"{action}:{sub}")
            if narrowed:
                return narrowed
        if action:
            narrowed = self.action_capabilities.get(action)
            if narrowed:
                return narrowed
        for key, cap in self.action_capabilities.items():
            if not key.startswith("@"):
                continue
            param, tilde, pattern = key[1:].partition("~")
            value = kw.get(param)
            if tilde:
                if value is not None and re.search(
                        pattern, str(value), re.IGNORECASE):
                    return cap
            elif value is True or (
                    value is not None
                    and str(value).strip().lower()
                    not in ("", "false", "0", "none")):
                return cap
        return self.action_capabilities.get("*") or self.capability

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
            "action_capabilities": dict(self.action_capabilities),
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


def _safe_getattr(obj: Any, name: str) -> Any:
    """``getattr(obj, name, None)`` that never raises.

    Slice 42: a module-level ``__getattr__`` (PEP 562) may raise
    something other than ``AttributeError`` — e.g.
    ``nomorals.voice.vits.moji.__getattr__("TorchMoji")`` raises
    ``ImportError`` when torch is absent. A plain
    ``getattr(mod, name, None)`` propagates that, so a derivation
    that merely *looks* at a name sank the whole needs-brain walk
    (``voice_status`` raised on every torch-less box). An attribute
    whose access raises is unresolvable, never fatal — skip it.
    """
    try:
        return getattr(obj, name, None)
    except Exception:  # noqa: BLE001 - unresolvable, never fatal
        _log.debug("getattr %r on %r raised; treating as absent",
                   name, obj, exc_info=True)
        return None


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
                    _log.debug("local import %r unresolvable",
                               mod_name, exc_info=True)
                    continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                obj = _safe_getattr(mod, alias.name)
                if obj is not None:
                    out[alias.asname or alias.name] = obj
        elif isinstance(node, ast.Import):
            for alias in node.names:
                mod = sys.modules.get(alias.name)
                if mod is None:
                    try:
                        mod = importlib.import_module(alias.name)
                    except Exception:  # noqa: BLE001 - unimportable is unresolvable, never fatal
                        _log.debug("local import %r unresolvable",
                                   alias.name, exc_info=True)
                        continue
                out[alias.asname or alias.name.split(".")[0]] = mod
    return out


#: Process-wide cache for _fn_model_backed: derivation results are
#: stable within a process, and a fresh cache per tool re-parsed the
#: same callees hundreds of times over. Keyed by (module, qualname,
#: bound-self-class, depth-remaining, constructor-injected bindings,
#: call-site literal bindings) — a verdict is only true "within N
#: hops", so a low-depth verdict must never poison a high-depth query
#: (or the other way round); a ``self.<attr>`` call is only a model
#: consult when that attribute holds a model-backed callback on this
#: path (slice 2, gap 4); and a dispatch test on a known literal
#: takes only the taken branch (slice 2, gap 5). See _fn_model_backed.
_MODEL_BACKED_CACHE: dict[
    tuple[str, str, str, int, frozenset, frozenset],
    tuple[bool, str]] = {}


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
            # Slice 42: _safe_getattr, not getattr — a lazy module
            # __getattr__ may raise ImportError for a missing
            # optional dependency (voice/vits/moji without torch).
            return _safe_getattr(base, node.attr)
        if inspect.isclass(base):
            return _safe_getattr(base, node.attr)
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


def _ordered_nodes(tree: ast.AST) -> Iterator[ast.AST]:
    """Nodes of *tree* in document order (pre-order DFS).

    ``ast.walk`` is breadth-first, which is not source order — a local
    binding collected after the call that uses it would bind the wrong
    value. The local-binding passes need document order.
    """
    stack = [tree]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(list(ast.iter_child_nodes(node))))


def _dedent_source(src: str) -> str:
    """Strip the enclosing indent from ``inspect.getsource`` output.

    ``textwrap.dedent`` is the wrong tool here: it strips the longest
    common leading-whitespace prefix across ALL lines, so a single
    line inside a triple-quoted string that sits at column 0 (e.g.
    ``/pulse status [slot]`` in ``_control_pulse``'s docstring)
    makes the common prefix empty — the ``def`` keeps its indent,
    ``ast.parse`` fails with "unexpected indent", and the walker
    silently reports the function as STANDALONE (braindispatch F5:
    the pulse kind read STANDALONE while the pulse tool derived
    NEEDS-BRAIN, from exactly this). Strip exactly the first
    non-blank line's indent from every line that carries it
    instead: in the normal case the common prefix IS the def's
    indent, so the output is byte-identical to ``dedent``'s, and a
    column-0 string-content line is left alone (it is string
    content, not code) so the parse succeeds.
    """
    lines = src.splitlines(keepends=True)
    if not lines:
        return src
    indent = ""
    for line in lines:
        stripped = line.lstrip()
        if stripped:
            indent = line[:len(line) - len(stripped)]
            break
    if not indent:
        return src
    return "".join(line[len(indent):] if line.startswith(indent)
                   else line for line in lines)


#: __init__ attribute maps, cached per class: (module, qualname) ->
#: (attr -> class for ``self.attr = Class(...)``,
#:  attr -> parameter name for ``self.attr = param``).
_INIT_ATTR_CACHE: dict[
    tuple[str, str],
    tuple[dict[str, type], dict[str, str]],
] = {}


def _init_attr_map(cls: type) -> tuple[dict[str, type], dict[str, str]]:
    """Attribute types from ``cls.__init__`` (slice 2, gap 4).

    ``self.attr = ClassName(...)`` in ``__init__`` binds the attribute
    to that class; ``self.attr = param`` binds it to the constructor
    parameter (resolved at the construction site, never guessed).
    Only ``__init__`` assignments are read — an attribute first set
    elsewhere (lazy init in a helper) is not resolved. Cached: the
    ``__init__`` source is parsed once per class.
    """
    key = (getattr(cls, "__module__", "") or "",
           getattr(cls, "__qualname__", "") or "")
    if key in _INIT_ATTR_CACHE:
        return _INIT_ATTR_CACHE[key]
    classes: dict[str, type] = {}
    params: dict[str, str] = {}
    init = getattr(cls, "__init__", None)
    if callable(init) and init is not object.__init__:
        try:
            src = inspect.getsource(init)
            tree = ast.parse(_dedent_source(src))
        except (OSError, TypeError, SyntaxError,
                tokenize.TokenError):
            tree = None
        if tree is not None:
            local_imports = _local_import_map(init, tree)
            root = next(
                (n for n in tree.body if isinstance(n, ast.FunctionDef)),
                None,
            )
            arg_names: set[str] = set()
            if root is not None:
                arg_names = {a.arg for a in root.args.args}
                arg_names |= {a.arg for a in root.args.posonlyargs}
                arg_names |= {a.arg for a in root.args.kwonlyargs}
            for node in ast.walk(tree):
                if not isinstance(node, ast.Assign):
                    continue
                if len(node.targets) != 1:
                    continue
                target = node.targets[0]
                if not isinstance(target, ast.Attribute) \
                        or not isinstance(target.value, ast.Name) \
                        or target.value.id != "self":
                    continue
                value = node.value
                if isinstance(value, ast.Call):
                    target_cls = _resolve_call_target(
                        init, value.func, local_imports, cls)
                    if inspect.isclass(target_cls):
                        classes[target.attr] = target_cls
                elif isinstance(value, ast.Name) \
                        and value.id in arg_names:
                    params[target.attr] = value.id
    result = (classes, params)
    _INIT_ATTR_CACHE[key] = result
    return result


def _nested_def_backed(fn: Any, nested: ast.FunctionDef, *,
                       depth: int,
                       cache: dict,
                       active: set,
                       self_cls: type | None,
                       local_imports: dict[str, Any],
                       ) -> tuple[bool, str]:
    """(bool, evidence) for a nested FunctionDef, in *fn*'s context.

    The nested def closes over *fn*'s names, so calls inside it resolve
    through *fn*'s globals/local imports (and *fn*'s ``self`` when the
    nested def sits inside a method). Names bound inside the nested def
    itself — its parameters, its own assignments — shadow the outer ones
    and are unresolvable here, never guessed.
    """
    hit = _direct_model_call_in_tree(nested)
    if hit is not None:
        return True, f"closure calls the model directly: {hit}"
    if depth <= 0:
        return False, "no model call in closure"
    shadowed: set[str] = {a.arg for a in nested.args.args}
    shadowed |= {a.arg for a in nested.args.kwonlyargs}
    shadowed |= {a.arg for a in nested.args.posonlyargs}
    for bind in ast.walk(nested):
        if isinstance(bind, ast.arg):
            shadowed.add(bind.arg)
        elif isinstance(bind, (ast.Assign, ast.AnnAssign,
                               ast.For, ast.AsyncFor)):
            targets = bind.targets if isinstance(bind, ast.Assign) \
                else [bind.target]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name) \
                            and isinstance(sub.ctx, ast.Store):
                        shadowed.add(sub.id)
        elif isinstance(bind, ast.NamedExpr) \
                and isinstance(bind.target, ast.Name):
            shadowed.add(bind.target.id)
    for node in ast.walk(nested):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in shadowed:
            continue
        target = _resolve_call_target(fn, func, local_imports, self_cls)
        if target is None or not callable(target):
            continue
        if not str(getattr(target, "__module__", "") or "") \
                .startswith("nomorals"):
            continue
        if inspect.isclass(target):
            continue
        backed, ev = _fn_model_backed(
            target, depth=depth - 1, cache=cache, active=active,
            known=_call_known(node, target))
        if backed:
            return True, (f"closure calls model-backed "
                          f"{getattr(target, '__qualname__', target)} "
                          f"({ev})")
    return False, "no model call in closure"


#: Factory-return analysis cache: (module, qualname, depth) -> result.
_FACTORY_CACHE: dict[tuple[str, str, int], tuple[bool, str]] = {}


def _factory_returns_model_backed(fn: Any, *, depth: int,
                                  cache: dict,
                                  active: set,
                                  self_cls: type | None = None,
                                  ) -> tuple[bool, str]:
    """(bool, evidence) — does *fn* return a model-backed closure?

    A factory that returns a model-calling closure is correctly NOT a
    model call itself (slice 1), but the closure it returns IS a model
    consult when the caller passes it onward as a callback. True when
    ANY return path yields a model-backed callable: a nested def whose
    body calls the model, a model-backed function reference, or another
    factory call that does. ``return None`` paths don't count — but one
    model-backed path is enough (fail-closed: the caller can't know
    statically which path ran).
    """
    # Floor, same disease as _function_returns: each factory hop
    # decrements depth, the cache key carries it, and a cyclic
    # factory (A returns B(), B returns A()) recurses forever
    # without one. Found by the probe after the depth-0 fix.
    if depth < 0:
        return False, "factory returns no model-backed closure"
    key = (getattr(fn, "__module__", "") or "",
           getattr(fn, "__qualname__", "") or "", depth)
    if key in _FACTORY_CACHE:
        return _FACTORY_CACHE[key]
    result: tuple[bool, str] = (False, "factory returns no model-backed closure")
    try:
        src = inspect.getsource(fn)
        tree = ast.parse(_dedent_source(src))
    except (OSError, TypeError, SyntaxError,
                tokenize.TokenError):
        _FACTORY_CACHE[key] = result
        return result
    local_imports = _local_import_map(fn, tree)
    root = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef)), None)
    nested = {
        node.name: node
        for node in _ordered_nodes(tree)
        if isinstance(node, ast.FunctionDef) and node is not root
    }
    for node in _ordered_nodes(tree):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        if isinstance(node.value, ast.Constant) \
                and node.value.value is None:
            continue
        backed, evidence = _return_value_backed(
            fn, node.value, nested, local_imports, depth, cache, active,
            self_cls)
        if backed:
            result = (True, evidence)
            break
    _FACTORY_CACHE[key] = result
    return result


def _return_value_backed(fn: Any, value: ast.AST,
                         nested: dict[str, ast.FunctionDef],
                         local_imports: dict[str, Any],
                         depth: int, cache: dict, active: set,
                         self_cls: type | None) -> tuple[bool, str]:
    """(bool, evidence) for one return value of a factory (gap 2)."""
    if isinstance(value, ast.Name):
        if value.id in nested:
            backed, evidence = _nested_def_backed(
                fn, nested[value.id], depth=depth, cache=cache,
                active=active, self_cls=self_cls,
                local_imports=local_imports)
            if backed:
                return True, f"factory returns closure {value.id} ({evidence})"
            return False, ""
        target = _resolve_value(fn, value, local_imports)
        if callable(target) and not inspect.isclass(target):
            backed, evidence = _fn_model_backed(
                target, depth=depth - 1, cache=cache, active=active)
            if backed:
                return True, (f"factory returns model-backed "
                              f"{getattr(target, '__qualname__', target)} "
                              f"({evidence})")
        return False, ""
    if isinstance(value, ast.Call):
        target = _resolve_call_target(fn, value.func, local_imports,
                                      self_cls)
        if callable(target) and not inspect.isclass(target):
            backed, evidence = _factory_returns_model_backed(
                target, depth=depth - 1, cache=cache, active=active)
            if backed:
                return True, (f"factory returns closure via "
                              f"{getattr(target, '__qualname__', target)} "
                              f"({evidence})")
        return False, ""
    if isinstance(value, ast.Attribute):
        target = _resolve_value(fn, value, local_imports)
        if callable(target) and not inspect.isclass(target):
            backed, evidence = _fn_model_backed(
                target, depth=depth - 1, cache=cache, active=active)
            if backed:
                return True, (f"factory returns model-backed attribute "
                              f"({evidence})")
        return False, ""
    if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
        for part in value.values:
            backed, evidence = _return_value_backed(
                fn, part, nested, local_imports, depth, cache, active,
                self_cls)
            if backed:
                return True, evidence
        return False, ""
    if isinstance(value, ast.IfExp):
        for part in (value.body, value.orelse):
            backed, evidence = _return_value_backed(
                fn, part, nested, local_imports, depth, cache, active,
                self_cls)
            if backed:
                return True, evidence
        return False, ""
    return False, ""


def _expr_is_model_callback(fn: Any, node: ast.AST, ctx: _FunctionContext,
                            *, depth: int, cache: dict, active: set,
                            ) -> tuple[bool, str]:
    """(bool, evidence) — is *node* a model-backed callback (gap 2)?

    Forms: a call to a factory returning a model-backed closure; a name
    bound locally to such a call or to a model-backed nested def; a
    nested def defined in *fn* that is model-backed; a Name/Attribute
    resolving to a model-backed function or method; ``self.<attr>``
    holding a constructor-injected callback (gap 4 bindings). A
    parameter name is genuinely not determinable here — never guessed.
    """
    if isinstance(node, ast.Call):
        target = _resolve_call_target(fn, node.func, ctx.local_imports,
                                      ctx.self_cls)
        if callable(target) and not inspect.isclass(target):
            backed, evidence = _factory_returns_model_backed(
                target, depth=depth - 1, cache=cache, active=active)
            if backed:
                return True, evidence
        return False, ""
    if isinstance(node, ast.Name):
        if node.id in ctx.nested_callbacks:
            return True, ctx.nested_callbacks[node.id]
        evidence = ctx.local_callback(node.id, cache=cache,
                                      active=active)
        if evidence is not None:
            return True, evidence
        target = _resolve_value(fn, node, ctx.local_imports)
        if callable(target) and not inspect.isclass(target):
            backed, ev = _fn_model_backed(
                target, depth=depth - 1, cache=cache, active=active)
            if backed:
                return True, (f"passes model-backed "
                              f"{getattr(target, '__qualname__', target)} "
                              f"({ev})")
        return False, ""
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) \
                and node.value.id == "self" and ctx.self_cls is not None:
            key = (_qualname(ctx.self_cls), node.attr)
            if key in ctx.effective_bindings:
                return True, (f"constructor-injected model-backed "
                              f"callback self.{node.attr} "
                              f"({ctx.effective_bindings[key]})")
        target = _resolve_value(fn, node, ctx.local_imports)
        if callable(target) and not inspect.isclass(target):
            backed, ev = _fn_model_backed(
                target, depth=depth - 1, cache=cache, active=active)
            if backed:
                return True, (f"passes model-backed attribute ({ev})")
        return False, ""
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        for part in node.values:
            backed, evidence = _expr_is_model_callback(
                fn, part, ctx, depth=depth, cache=cache, active=active)
            if backed:
                return True, evidence
        return False, ""
    if isinstance(node, ast.IfExp):
        for part in (node.body, node.orelse):
            backed, evidence = _expr_is_model_callback(
                fn, part, ctx, depth=depth, cache=cache, active=active)
            if backed:
                return True, evidence
        return False, ""
    return False, ""


def _qualname(cls: type) -> str:
    """Stable cache key for a class: module + qualname."""
    return (f"{getattr(cls, '__module__', '') or ''}."
            f"{getattr(cls, '__qualname__', '') or ''}")


def _property_return_type(cls: type, name: str, ctx: _FunctionContext,
                          *, depth: int, cache: dict, active: set,
                          ) -> tuple[type | None, dict]:
    """(class, bindings) a ``@property`` getter on *cls* returns.

    A property such as ``GameEngine.dm`` constructs the organ it
    returns; the getter's return type is the organ's type and its
    construction bindings are the organ's callback bindings. The
    getter's ``self`` is an instance of *cls* — not the caller's
    class — so the getter is analyzed with ``self_cls=cls``: a
    callback the getter reads off ``self`` (``self._dm_suggest``)
    resolves against *cls*'s construction bindings, which the
    caller threaded in.
    """
    prop = getattr(cls, name, None)
    getter = getattr(prop, "fget", None)
    if getter is None or not callable(getter):
        return None, {}
    return _function_returns(
        getter, depth=depth - 1, cache=cache, active=active,
        self_cls=cls, bindings_in=ctx.effective_bindings)


def _type_of_expr(fn: Any, node: ast.AST, ctx: _FunctionContext,
                  *, depth: int, cache: dict, active: set,
                  ) -> tuple[type | None, dict[tuple[str, str], str]]:
    """(class, bindings) the type of *node* in *fn* (gap 1, gap 4).

    Bindings are the constructor-injected callback bindings of the
    instance the expression yields, keyed (class qualname, attr).
    Only statically known types are returned — an unresolvable
    expression yields (None, {}) and is never guessed.
    """
    if isinstance(node, ast.Call):
        return _call_return_type(fn, node, ctx, depth=depth, cache=cache,
                                 active=active)
    if isinstance(node, ast.Name):
        return ctx.local_type(node.id, cache=cache, active=active)
    if isinstance(node, ast.Attribute):
        base_cls, base_bindings = _type_of_expr(
            fn, node.value, ctx, depth=depth, cache=cache, active=active)
        if base_cls is not None:
            classes, params = _init_attr_map(base_cls)
            if node.attr in classes:
                return classes[node.attr], base_bindings
            if node.attr in params:
                return None, {}
            prop_cls, prop_bindings = _property_return_type(
                base_cls, node.attr, ctx, depth=depth, cache=cache,
                active=active)
            if prop_cls is not None:
                return prop_cls, prop_bindings
        if isinstance(node.value, ast.Name) \
                and node.value.id == "self" and ctx.self_cls is not None:
            classes, _params = _init_attr_map(ctx.self_cls)
            if node.attr in classes:
                return classes[node.attr], ctx.effective_bindings
            # A @property that builds the organ (``GameEngine.dm``
            # constructs GameMaster with the narration callback):
            # the getter's return type is the organ's type and its
            # construction bindings are the organ's callback bindings.
            prop_cls, prop_bindings = _property_return_type(
                ctx.self_cls, node.attr, ctx, depth=depth, cache=cache,
                active=active)
            if prop_cls is not None:
                return prop_cls, prop_bindings
        return None, {}
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        for part in node.values:
            cls, bindings = _type_of_expr(
                fn, part, ctx, depth=depth, cache=cache, active=active)
            if cls is not None:
                return cls, bindings
        return None, {}
    if isinstance(node, ast.IfExp):
        for part in (node.body, node.orelse):
            cls, bindings = _type_of_expr(
                fn, part, ctx, depth=depth, cache=cache, active=active)
            if cls is not None:
                return cls, bindings
        return None, {}
    return None, {}


def _call_return_type(fn: Any, call_node: ast.Call,
                      ctx: _FunctionContext,
                      *, depth: int, cache: dict, active: set,
                      ) -> tuple[type | None, dict[tuple[str, str], str]]:
    """(class, bindings) a call returns (gap 1)."""
    target = _resolve_call_target(fn, call_node.func,
                                  ctx.local_imports, ctx.self_cls)
    if target is None:
        return None, {}
    if inspect.isclass(target):
        bindings = _construction_bindings(
            fn, call_node, target, ctx, depth=depth, cache=cache,
            active=active)
        return target, bindings
    if not callable(target):
        return None, {}
    callee = target
    callee_self = None
    if isinstance(call_node.func, ast.Attribute) \
            and isinstance(call_node.func.value, ast.Name) \
            and call_node.func.value.id == "self":
        callee_self = ctx.self_cls
    return _function_returns(
        callee, depth=depth - 1, cache=cache, active=active,
        self_cls=callee_self, bindings_in=ctx.effective_bindings)


def _function_returns(fn: Any, *, depth: int, cache: dict, active: set,
                      self_cls: type | None,
                      bindings_in: dict[tuple[str, str], str],
                      ) -> tuple[type | None, dict[tuple[str, str], str]]:
    """(class, bindings) *fn*'s return statements resolve to."""
    # Floor: the type analysis shares the walk's depth budget — each
    # hop through a call decrements it, and without a floor a cyclic
    # return type (A returns B(), B returns A()) recurses forever:
    # the cycle guard above cannot catch it because the key carries
    # the (decrementing) depth, so every round has a fresh key.
    if depth < 0:
        return None, {}
    key = (getattr(fn, "__module__", "") or "",
           getattr(fn, "__qualname__", "") or "",
           _qualname(self_cls) if self_cls is not None else "", depth)
    if key in active:
        return None, {}
    try:
        src = inspect.getsource(fn)
        tree = ast.parse(_dedent_source(src))
    except (OSError, TypeError, SyntaxError,
                tokenize.TokenError):
        return None, {}
    # The guard MUST be added before the context build: the build
    # itself re-enters _function_returns for this same function
    # (nested defs, construction bindings), and adding the key after
    # the build leaves the cycle unguarded — unbounded recursion
    # (the type analysis has no depth bound of its own). Found when
    # the depth-0 pre-pass first let the walk run at depth 0.
    active = active | {key}
    sub = _build_function_context(fn, tree, self_cls, depth, cache,
                                  active, bindings_in)
    for node in _ordered_nodes(tree):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        cls, bindings = _type_of_expr(fn, node.value, sub, depth=depth,
                                      cache=cache, active=active)
        if cls is not None:
            return cls, bindings
    return None, {}


def _construction_bindings(fn: Any, call_node: ast.Call, cls: type,
                           ctx: _FunctionContext,
                           *, depth: int, cache: dict, active: set,
                           ) -> dict[tuple[str, str], str]:
    """Callback bindings of ``cls(...)`` at *call_node* (gap 4).

    For each keyword argument that is a model-backed callback, map the
    parameter name to the ``__init__`` attribute it lands in and record
    (class qualname, attr) -> evidence. Positional arguments map by
    ``__init__`` parameter order (best effort; ``__init__`` must have
    an inspectable signature).
    """
    _classes, params = _init_attr_map(cls)
    param_to_attr = {param: attr for attr, param in params.items()}
    bindings: dict[tuple[str, str], str] = {}
    init = getattr(cls, "__init__", None)
    param_order: list[str] = []
    if callable(init):
        try:
            param_order = [p for p in inspect.signature(init).parameters
                           if p not in ("self", "cls")]
        except (TypeError, ValueError):
            param_order = []
    for index, arg in enumerate(call_node.args):
        if index >= len(param_order):
            break
        param = param_order[index]
        if param in param_to_attr:
            backed, evidence = _expr_is_model_callback(
                fn, arg, ctx, depth=depth, cache=cache, active=active)
            if backed:
                bindings[(_qualname(cls), param_to_attr[param])] = evidence
    for keyword in call_node.keywords:
        if keyword.arg is None or keyword.arg not in param_to_attr:
            continue
        backed, evidence = _expr_is_model_callback(
            fn, keyword.value, ctx, depth=depth, cache=cache,
            active=active)
        if backed:
            bindings[(_qualname(cls), param_to_attr[keyword.arg])] = evidence
    return bindings


def _parent_map(tree: ast.AST) -> dict[int, ast.AST]:
    """Child-id -> parent node, for scope checks."""
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _enclosing_def(node: ast.AST, parents: dict[int, ast.AST],
                   root: ast.AST | None) -> ast.AST | None:
    """The FunctionDef enclosing *node* (None when in the root def)."""
    current = parents.get(id(node))
    while current is not None:
        if isinstance(current, ast.FunctionDef) and current is not root:
            return current
        if isinstance(current, ast.Module):
            return None
        current = parents.get(id(current))
    return None


@dataclass
class _FunctionContext:
    """Local bindings of one analyzed function (slice 2).

    Built once per descent step, from the function's own source.
    Types and callbacks resolve LAZILY (``local_type`` /
    ``local_callback``) — evaluating every assignment up front would
    descend into every callee on every function. ``depth`` is the
    depth remaining for this analysis; memos are scoped to it.
    """
    fn: Any
    tree: ast.AST
    self_cls: type | None
    depth: int
    local_imports: dict[str, Any]
    assignments: dict[str, ast.AST]
    nested_defs: list[ast.FunctionDef]
    nested_callbacks: dict[str, str]
    bindings: dict[tuple[str, str], str]
    bound_names: set[str]
    call_funcs: set[int]
    effective_bindings: dict[tuple[str, str], str]
    _types_memo: dict[str, tuple[type | None, dict]] = field(
        default_factory=dict)
    _callbacks_memo: dict[str, str | None] = field(default_factory=dict)
    _methods_memo: dict[str, Any | None] = field(default_factory=dict)
    _resolving_types: set[str] = field(default_factory=set)
    _resolving_callbacks: set[str] = field(default_factory=set)

    def local_type(self, name: str, *, cache: dict, active: set,
                   ) -> tuple[type | None, dict]:
        """(class, bindings) local *name* holds, or (None, {})."""
        if name in self._types_memo:
            return self._types_memo[name]
        if name in self._resolving_types or name not in self.assignments:
            return None, {}
        self._resolving_types.add(name)
        try:
            result = _type_of_expr(
                self.fn, self.assignments[name], self, depth=self.depth,
                cache=cache, active=active)
        finally:
            self._resolving_types.discard(name)
        self._types_memo[name] = result
        return result

    def local_method(self, name: str, *, cache: dict, active: set,
                     ) -> Any | None:
        """A callable local *name* holds, or None (gap 4).

        ``drain = getattr(self, "_drain_dm_feed", None)`` binds the
        named method of the current class; ``fn = self._helper``
        binds the method reference itself. A local bound to anything
        else (a value, an instance, a factory call) is not a method
        — the factory-closure case is ``local_callback``'s, not this.
        """
        if name in self._methods_memo:
            return self._methods_memo[name]
        result: Any | None = None
        if name in self.assignments:
            value = self.assignments[name]
            if isinstance(value, ast.Call) \
                    and isinstance(value.func, ast.Name) \
                    and value.func.id == "getattr" \
                    and len(value.args) >= 2 \
                    and isinstance(value.args[1], ast.Constant) \
                    and isinstance(value.args[1].value, str):
                obj = value.args[0]
                if isinstance(obj, ast.Name) and obj.id == "self" \
                        and self.self_cls is not None:
                    obj_cls = self.self_cls
                else:
                    obj_cls, _b = _type_of_expr(
                        self.fn, obj, self, depth=self.depth,
                        cache=cache, active=active)
                if inspect.isclass(obj_cls):
                    result = getattr(
                        obj_cls, value.args[1].value, None)
            elif isinstance(value, (ast.Attribute, ast.Name)):
                resolved = _resolve_value(
                    self.fn, value, self.local_imports, self.self_cls)
                if callable(resolved):
                    result = resolved
        self._methods_memo[name] = result
        return result

    def local_callback(self, name: str, *, cache: dict, active: set,
                       ) -> str | None:
        """Evidence when local *name* holds a model-backed callback."""
        if name in self._callbacks_memo:
            return self._callbacks_memo[name]
        if name in self._resolving_callbacks \
                or name not in self.assignments:
            return None
        self._resolving_callbacks.add(name)
        try:
            backed, evidence = _expr_is_model_callback(
                self.fn, self.assignments[name], self, depth=self.depth,
                cache=cache, active=active)
            result = evidence if backed else None
        finally:
            self._resolving_callbacks.discard(name)
        self._callbacks_memo[name] = result
        return result


def _build_function_context(fn: Any, tree: ast.AST,
                            self_cls: type | None, depth: int,
                            cache: dict, active: set,
                            bindings_in: dict[tuple[str, str], str],
                            ) -> _FunctionContext:
    """Local bindings of *fn*: assignments, nested defs, constructions.

    Assignments are collected in document order from the root def's
    own scope only — an assignment inside a nested def belongs to
    that def, not to *fn*. Nested defs that are model-backed closures
    are recorded (gap 2). Constructions with a model-backed callback
    in a keyword/positional argument record (class, attr) bindings
    (gap 4) — the instance built here carries that callback.
    """
    local_imports = _local_import_map(fn, tree)
    root = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef)), None)
    parents = _parent_map(tree)
    assignments: dict[str, ast.AST] = {}
    nested_defs: list[ast.FunctionDef] = []
    for node in _ordered_nodes(tree):
        if isinstance(node, ast.FunctionDef) and node is not root:
            nested_defs.append(node)
        if _enclosing_def(node, parents, root) is not None:
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            assignments[node.targets[0].id] = node.value
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) \
                and isinstance(node.target, ast.Name) \
                and node.value is not None:
            assignments[node.target.id] = node.value
    bound_names: set[str] = set()
    for bind in ast.walk(tree):
        if isinstance(bind, ast.arg):
            bound_names.add(bind.arg)
        elif isinstance(bind, (ast.Assign, ast.AnnAssign,
                               ast.For, ast.AsyncFor)):
            targets = bind.targets if isinstance(bind, ast.Assign) \
                else [bind.target]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name) \
                            and isinstance(sub.ctx, ast.Store):
                        bound_names.add(sub.id)
        elif isinstance(bind, ast.NamedExpr) \
                and isinstance(bind.target, ast.Name):
            bound_names.add(bind.target.id)
    call_funcs = {id(node.func) for node in ast.walk(tree)
                  if isinstance(node, ast.Call)}
    ctx = _FunctionContext(
        fn=fn, tree=tree, self_cls=self_cls, depth=depth,
        local_imports=local_imports, assignments=assignments,
        nested_defs=nested_defs, nested_callbacks={},
        bindings={}, bound_names=bound_names, call_funcs=call_funcs,
        effective_bindings=dict(bindings_in))
    for nested in nested_defs:
        backed, evidence = _nested_def_backed(
            fn, nested, depth=depth, cache=cache, active=active,
            self_cls=self_cls, local_imports=local_imports)
        if backed:
            ctx.nested_callbacks[nested.name] = evidence
    bindings: dict[tuple[str, str], str] = {}
    for node in _ordered_nodes(tree):
        if not isinstance(node, ast.Call):
            continue
        if _enclosing_def(node, parents, root) is not None:
            continue
        cls = _resolve_call_target(fn, node.func, local_imports, self_cls)
        if inspect.isclass(cls):
            bindings.update(_construction_bindings(
                fn, node, cls, ctx, depth=depth, cache=cache,
                active=active))
    ctx.bindings = bindings
    ctx.effective_bindings = {**bindings_in, **bindings}
    return ctx


#: Parsed-AST cache for the depth-0 lookahead scan, keyed
#: (module, qualname): the scan re-reads a method's body many times
#: across binding sets, and re-parsing per call is what made the
#: lookahead (via the full walker) blow register_builtins up.
_AST_CACHE: dict[tuple[str, str], ast.Module | None] = {}


def _cached_ast(fn: Any) -> ast.Module | None:
    """The parsed AST of *fn*'s source, cached per process."""
    key = (getattr(fn, "__module__", "") or "",
           getattr(fn, "__qualname__", "") or "")
    if key not in _AST_CACHE:
        try:
            src = inspect.getsource(fn)
            _AST_CACHE[key] = ast.parse(_dedent_source(src))
        except (OSError, TypeError, SyntaxError,
                tokenize.TokenError):
            _AST_CACHE[key] = None
    return _AST_CACHE[key]


def _self_callback_reachable(fn: Any, self_cls: type,
                             bindings: dict[tuple[str, str], str],
                             budget: int,
                             _seen: frozenset | None = None,
                             ) -> tuple[bool, str]:
    """(bool, evidence) — does *fn* (a method of *self_cls*) reach a
    constructor-injected model-backed callback through its own
    self-method calls, within *budget* hops?

    The depth-0 lookahead's narrow question, answered by a scan —
    NOT by re-running the full walker (which re-parses, rebuilds a
    context and re-keys the cache per binding set, and is what blew
    register_builtins from ~39s to ~170s). Only ``self.<attr>`` calls
    whose (class, attr) is in *bindings* count; only methods of
    *self_cls* are followed; *budget* bounds the depth and *seen*
    bounds the width.
    """
    seen = frozenset() if _seen is None else _seen
    key = (getattr(fn, "__module__", "") or "",
           getattr(fn, "__qualname__", "") or "")
    if key in seen:
        return False, ""
    seen = seen | {key}
    tree = _cached_ast(fn)
    if tree is None:
        return False, ""
    # A self-method that calls the model directly counts — the full
    # walker's direct check caught this; the scan must not drop it
    # (one tool flipped True -> False without it).
    hit = _direct_model_call_in_tree(tree)
    if hit is not None:
        return True, f"direct model call: {hit}"
    cls_key = _qualname(self_cls)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Name) \
                and node.func.value.id in ("self", "cls") \
                and (cls_key, node.func.attr) in bindings:
            return True, (f"calls constructor-injected model-backed "
                          f"callback self.{node.func.attr} "
                          f"({bindings[(cls_key, node.func.attr)]})")
    if budget <= 0:
        return False, ""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) \
                or not isinstance(func.value, ast.Name) \
                or func.value.id not in ("self", "cls"):
            continue
        method = getattr(self_cls, func.attr, None)
        if callable(method) and inspect.isfunction(method):
            backed, ev = _self_callback_reachable(
                method, self_cls, bindings, budget - 1, seen)
            if backed:
                return True, (f"calls model-backed "
                              f"{self_cls.__qualname__}.{func.attr} ({ev})")
    return False, ""


def _walk_nodes(fn: Any, nodes: list[ast.stmt], ctx: _FunctionContext,
                *, depth: int, cache: dict, active: set,
                bindings: dict[tuple[str, str], str],
                known: dict[str, str] | None = None,
                lookahead: int = 2,
                ) -> tuple[bool, str]:
    """(bool, evidence) — do *nodes* of *fn* need the brain?

    The slice-1 walk, extended: the direct check and the callback
    walk run over the given statements, and the call loop resolves
    calls through return values (gap 1), factory closures (gap 2)
    and attribute-held organs (gap 4). ``bindings`` are the
    constructor-injected callback bindings visible here. ``known``
    are call-site literal bindings (gap 5): dispatch tests on those
    variables are pruned from the walked statements before the walk.
    The context stays whole-function — a branch's bindings live
    before the dispatch (``hub = MediaHub(...)`` is bound before the
    ``if action == ...`` chain), and rebuilding the context from
    branch nodes alone loses them. (A name assigned only inside a
    pruned-away branch still resolves from the whole-function
    context: a narrow over-approximation, fail-closed, documented
    in the slice-2 survey.)
    """
    known = {} if known is None else known
    if known:
        # The full-function node list is [FunctionDef] — prune the
        # def's BODY (a nested def's own body is never pruned: its
        # parameters shadow the caller's bindings, and _prune_known
        # leaves def nodes alone). Branch node lists have no def.
        kept: list[ast.stmt] = []
        rest: list[ast.stmt] = []
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                node.body = _prune_known(list(node.body), known)
                kept.append(node)
            else:
                rest.append(node)
        nodes = kept + _prune_known(rest, known) if rest else kept
    module = ast.Module(
        body=list(nodes) + [d for d in ctx.nested_defs
                            if id(d) not in {id(n) for n in nodes}],
        type_ignores=[])
    hit = _direct_model_call_in_tree(module)
    if hit is not None:
        return True, f"direct model call: {hit}"
    # Terminal evidence, depth-independent: calling a
    # constructor-injected model-backed callback (``self._x(...)``)
    # IS the model consult — no further descent is needed, so the
    # depth bound must not cut the chain exactly here (the game
    # move chain dies at ``GameMaster._ask_narration`` otherwise).
    if bindings and ctx.self_cls is not None:
        for node in ast.walk(module):
            if isinstance(node, ast.Call) \
                    and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id in ("self", "cls"):
                bkey = (_qualname(ctx.self_cls), node.func.attr)
                if bkey in bindings:
                    return True, (f"calls constructor-injected "
                                  f"model-backed callback "
                                  f"self.{node.func.attr} ({bindings[bkey]})")
    if depth <= 0:
        # Depth-0 lookahead: the call loop does not run below, but a
        # self-method call is the organ's own internal wiring, not a
        # hop across the system — follow it at depth 0 so the
        # terminal callback check composes through it (``announce``
        # -> ``narrate`` -> ``_ask_narration`` -> the callback).
        # Budget 2: the game move chain needs two levels (announce
        # is at depth 0 on the drain path); deeper same-organ chains
        # stay cut by the bound. The bindings are filtered to this
        # class before descending — the callee's pre-pass only reads
        # self.<attr> bindings for its own class, and threading the
        # whole accumulated set made every path a fresh cache key
        # (register_builtins ~30s -> ~5min).
        # Gated on bindings: both the pre-pass above and this scan
        # only match self.<attr> calls whose (class, attr) is bound,
        # so with no bindings they are vacuous — skipping them keeps
        # the depth-0 walk cheap for the (majority) binding-less
        # leaves. The direct check already ran above.
        if bindings and lookahead > 0 and ctx.self_cls is not None:
            # Narrow scan, not the full walker: the callee's own
            # self-calls are followed by _self_callback_reachable
            # (cached ASTs, class-filtered bindings, budget-bound).
            cls_key = _qualname(ctx.self_cls)
            relevant = {k: v for k, v in bindings.items()
                        if k[0] == cls_key}
            for node in ast.walk(module):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not isinstance(func, ast.Attribute) \
                        or not isinstance(func.value, ast.Name) \
                        or func.value.id not in ("self", "cls"):
                    continue
                method = getattr(ctx.self_cls, func.attr, None)
                if callable(method) and inspect.isfunction(method):
                    backed, ev = _self_callback_reachable(
                        method, ctx.self_cls, relevant, lookahead - 1)
                    if backed:
                        return True, (f"calls model-backed "
                                      f"{ctx.self_cls.__qualname__}.{func.attr} "
                                      f"({ev})")
        return False, "no model call in body"
    self_cls = ctx.self_cls
    if self_cls is not None or ctx.local_imports:
        for node in ast.walk(module):
            if isinstance(node, ast.Attribute) \
                    and id(node) not in ctx.call_funcs \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id in ("self", "cls") \
                    and self_cls is not None:
                method = getattr(self_cls, node.attr, None)
                if callable(method) and inspect.isfunction(method):
                    backed, ev = _fn_model_backed(
                        method, depth=depth - 1, cache=cache,
                        active=active, self_cls=self_cls,
                        bindings=bindings)
                    if backed:
                        return True, (f"passes model-backed "
                                      f"{self_cls.__qualname__}.{node.attr} "
                                      f"({ev})")
            elif isinstance(node, ast.Name) \
                    and id(node) not in ctx.call_funcs:
                if node.id in ctx.assignments:
                    evidence = ctx.local_callback(
                        node.id, cache=cache, active=active)
                    if evidence is not None:
                        return True, (f"passes model-backed callback "
                                      f"{node.id} ({evidence})")
                    continue
                if node.id in ctx.bound_names:
                    continue
                target = _resolve_value(
                    fn, node, ctx.local_imports, self_cls)
                if callable(target) and inspect.isfunction(target) \
                        and str(getattr(target, "__module__", "") or "") \
                        .startswith("nomorals"):
                    backed, ev = _fn_model_backed(
                        target, depth=depth - 1, cache=cache,
                        active=active, bindings=bindings)
                    if backed:
                        return True, (f"passes model-backed "
                                      f"{getattr(target, '__qualname__', target)} "
                                      f"({ev})")
    for node in _ordered_nodes(module):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        method_target = None
        method_desc = ""
        method_cls: type | None = None
        method_bindings = dict(bindings)
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name) \
                    and func.value.id in ("self", "cls") \
                    and self_cls is not None:
                bkey = (_qualname(self_cls), func.attr)
                if bkey in bindings:
                    return True, (f"calls constructor-injected "
                                  f"model-backed callback "
                                  f"self.{func.attr} ({bindings[bkey]})")
                method_target = getattr(self_cls, func.attr, None)
                if callable(method_target):
                    method_desc = f"{self_cls.__qualname__}.{func.attr}"
                    method_cls = self_cls
            if method_target is None:
                cls, inst_bindings = _type_of_expr(
                    fn, func.value, ctx, depth=depth, cache=cache,
                    active=active)
                if cls is not None:
                    method_target = getattr(cls, func.attr, None)
                    if callable(method_target):
                        method_desc = f"{cls.__qualname__}.{func.attr}"
                        method_cls = cls
                        method_bindings = {**bindings, **inst_bindings}
        if callable(method_target):
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                backed, evidence = _expr_is_model_callback(
                    fn, arg, ctx, depth=depth, cache=cache, active=active)
                if backed:
                    return True, (f"passes model-backed callback to "
                                  f"{method_desc} ({evidence})")
            backed, ev = _fn_model_backed(
                method_target, depth=depth - 1, cache=cache,
                active=active, self_cls=method_cls,
                bindings=method_bindings,
                known=_call_known(node, method_target))
            if backed:
                return True, f"calls model-backed {method_desc} ({ev})"
            continue
        target = None
        if isinstance(func, ast.Name) and func.id in ctx.assignments:
            target = ctx.local_method(func.id, cache=cache, active=active)
        if target is None:
            target = _resolve_call_target(
                fn, func, ctx.local_imports, self_cls)
        if target is None:
            continue
        if not str(getattr(target, "__module__", "") or "") \
                .startswith("nomorals"):
            continue
        if inspect.isclass(target):
            init = getattr(target, "__init__", None)
            if callable(init) and init is not object.__init__:
                backed, ev = _fn_model_backed(
                    init, depth=depth - 1, cache=cache, active=active,
                    self_cls=target, bindings=bindings,
                    known=_call_known(node, init))
                if backed:
                    return True, (f"constructs model-backed "
                                  f"{target.__qualname__} ({ev})")
        elif callable(target):
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                backed, evidence = _expr_is_model_callback(
                    fn, arg, ctx, depth=depth, cache=cache, active=active)
                if backed:
                    return True, (f"passes model-backed callback to "
                                  f"{getattr(target, '__qualname__', target)} "
                                  f"({evidence})")
            backed, ev = _fn_model_backed(
                target, depth=depth - 1, cache=cache, active=active,
                bindings=bindings, known=_call_known(node, target))
            if backed:
                return True, (f"calls model-backed "
                              f"{getattr(target, '__qualname__', target)} "
                              f"({ev})")
    return False, "no model call in body"


def _fn_model_backed(fn: Any, *, depth: int = 7,
                     cache: dict | None = None,
                     active: set | None = None,
                     self_cls: type | None = None,
                     bindings: dict[tuple[str, str], str] | None = None,
                     known: dict[str, str] | None = None,
                     lookahead: int = 2,
                     ) -> tuple[bool, str]:
    """True when *fn*'s code needs the brain, with the evidence.

    Depth 7 (slice 3 / F3, gapfix174, measured — the depth-7 diag in
    ~/workspace/braindispatch3-verify/diag_depth78.py derives the
    whole registry at 6, 7 and 8): depth 6 missed exactly one real
    chain — the ``dj`` TOOL's 7-hop path (dj -> start_live_set ->
    LiveSet.start -> _run -> _dig_crate -> MusicCreator.compose ->
    model call). Depth 7 flips ONLY ``dj`` (71 -> 72 needs-brain
    at that census, nothing lost; 74 of 910 at 95452d6) and depth 8 flips nothing more, so 7 is the exact
    bound: the tool now agrees with the ``dj`` KIND, which already
    flipped at depth 6 via the shorter handler path. Slice 2's note
    that depth 7 would also flip ``arena`` was stale — return-value
    tracking already flips ``arena`` at depth 6. The extra cold-boot
    cost of one more hop is paid once per source change (the disk
    cache in slice 3 makes warm boots import-bound only); see
    ~/workspace/braindispatch3-verify/SURVEY.md for the measured
    cold/warm numbers.

    Checks the function's own body for a direct model call, then (while
    depth remains) resolves each call it makes to the live callable and
    checks that callable's code the same way. Only ``nomorals`` code is
    descended into — a model call must pass through this codebase's own
    LLM seam, so stdlib/third-party callees cannot be model-backed by
    this rule. Results are cached per (module, qualname, bound self,
    depth, constructor-injected bindings) in the shared process cache;
    cycles return False for the cyclic edge. ``self_cls`` binds
    ``self``/``cls`` when *fn* is a method of that class, so
    ``self._phase_chat(...)`` inside an organ resolves. ``bindings``
    are the (class, attr) -> evidence bindings for instances built
    along this path (slice 2, gap 4): a call of ``self.<attr>`` that
    holds a model-backed callback is a model consult.

    Slice 2 refactored the walk into :func:`_walk_nodes` over a
    :class:`_FunctionContext` so branch analysis (gap 5) reuses it:
    the local bindings are built once per function, and types /
    callbacks resolve lazily from the function's own assignments.
    """
    cache = _MODEL_BACKED_CACHE if cache is None else cache
    active = set() if active is None else active
    bindings = {} if bindings is None else bindings
    known = {} if known is None else known
    if self_cls is None:
        self_cls = _infer_self_cls(fn)
    # The cache key includes the bound self class, the depth remaining,
    # the constructor-injected bindings visible here AND the call-site
    # literal bindings: the same method analyzes differently with self
    # unbound (``self._x`` unresolvable) than bound, a verdict is only
    # true "within N hops", a ``self.<attr>`` call is only a model
    # consult when that attribute holds a model-backed callback on
    # this path, and a dispatch test on a known literal takes only
    # the taken branch.
    key = (getattr(fn, "__module__", "") or "",
           getattr(fn, "__qualname__", "") or "",
           getattr(self_cls, "__qualname__", "") or "",
           depth, frozenset(bindings.keys()),
           frozenset(known.items()), lookahead)
    if key in cache:
        return cache[key]
    if key in active:
        return False, "cycle"
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError, tokenize.TokenError):
        return False, "source-unavailable"
    try:
        # Tool functions are usually nested inside register() — their
        # source carries the enclosing indent, which ast.parse rejects.
        tree = ast.parse(_dedent_source(src))
    except SyntaxError:
        return False, "source-unparseable"
    hit = _direct_model_call_in_tree(tree)
    if hit is not None:
        result = (True, f"direct model call: {hit}")
        cache[key] = result
        return result
    # No early return at depth <= 0: _walk_nodes runs the
    # depth-independent pre-pass (constructor-injected callback
    # call + the depth-0 self-method lookahead) at depth 0 and
    # returns False itself when nothing is found — the call loop
    # below it never runs at depth 0, so the bound still holds.
    # (Returning False here first silently killed the pre-pass:
    # the game move chain died at GameMaster._ask_narration.)
    active.add(key)
    try:
        if depth <= 0:
            # Light path: the call loop never runs at depth 0, so a
            # full context build (nested-def analysis + construction
            # bindings, each descending further) is wasted work — it
            # made register_builtins ~10x slower (27s -> 273s). The
            # depth-0 walk (pre-pass + self-method lookahead) needs
            # only self_cls and the threaded bindings.
            ctx = _FunctionContext(
                fn=fn, tree=tree, self_cls=self_cls, depth=depth,
                local_imports={}, assignments={}, nested_defs=[],
                nested_callbacks={}, bindings={}, bound_names=set(),
                call_funcs=set(), effective_bindings=dict(bindings))
        else:
            ctx = _build_function_context(fn, tree, self_cls, depth,
                                          cache, active, bindings)
        backed, evidence = _walk_nodes(
            fn, list(tree.body), ctx, depth=depth, cache=cache,
            active=active, bindings=ctx.effective_bindings,
            known=known, lookahead=lookahead)
        result = (True, evidence) if backed \
            else (False, "no model call in body")
    finally:
        active.discard(key)
    cache[key] = result
    return result


#: Sentinel branch key: the verb names a member of a runtime set
#: (``if verb in engine.games:``) — the start path for a game-name
#: verb. Which verbs those are is only knowable at runtime, so an
#: unlisted verb takes this branch (fail-closed: the start path needs
#: the brain; the usage tail does not).
_RUNTIME_SET_BRANCH = "*"


def _dispatch_values(test: ast.AST, literal_map: dict[str, set[str]],
                     ) -> tuple[set[str] | None, str | None]:
    """(values, var) a test dispatches on, or (None, None).

    ``values`` are literal strings, or ``{"*"}`` when the test is
    ``var in <runtime collection>``. Conjuncts of an ``and`` that
    don't dispatch are guards and are ignored; every ``or`` branch
    must dispatch on the same variable. A ``var in <name>`` test
    resolves the name through the function's literal map where it
    can; otherwise it is the runtime-set branch.
    """
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        values: set[str] = set()
        name: str | None = None
        for part in test.values:
            part_values, part_name = _dispatch_values(part, literal_map)
            if part_values is None:
                return None, None
            if name is None:
                name = part_name
            elif part_name != name:
                return None, None
            values |= part_values
        return values, name
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        values = set()
        name = None
        for part in test.values:
            part_values, part_name = _dispatch_values(part, literal_map)
            if part_values is None:
                continue
            if name is None:
                name = part_name
            elif part_name != name:
                return None, None
            values |= part_values
        return (values, name) if values else (None, None)
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None, None
    op = test.ops[0]
    left = test.left
    if not isinstance(left, ast.Name):
        return None, None
    if isinstance(op, ast.Eq):
        if len(test.comparators) != 1:
            return None, None
        comparator = test.comparators[0]
        if isinstance(comparator, ast.Constant) \
                and isinstance(comparator.value, str):
            return {comparator.value}, left.id
        return None, None
    if isinstance(op, ast.In):
        if len(test.comparators) != 1:
            return None, None
        comparator = test.comparators[0]
        if isinstance(comparator, (ast.Tuple, ast.List, ast.Set)):
            values = set()
            for element in comparator.elts:
                if not isinstance(element, ast.Constant) \
                        or not isinstance(element.value, str):
                    return None, None
                values.add(element.value)
            return values, left.id
        if isinstance(comparator, ast.Name):
            resolved = literal_map.get(comparator.id)
            if resolved:
                return set(resolved), left.id
        return {_RUNTIME_SET_BRANCH}, left.id
    return None, None


def _if_chain(node: ast.If, literal_map: dict[str, set[str]],
              ) -> tuple[str, dict[str, list[ast.stmt]],
                         list[ast.stmt] | None] | None:
    """(var, {value: body}, else-body) for an if/elif chain.

    Returns None when any link does not dispatch on the same
    variable as the rest.
    """
    branches: dict[str, list[ast.stmt]] = {}
    var: str | None = None
    else_body: list[ast.stmt] | None = None
    current: ast.If | None = node
    while current is not None:
        values, name = _dispatch_values(current.test, literal_map)
        if values is None:
            return None
        if var is None:
            var = name
        elif name != var:
            return None
        for value in values:
            branches.setdefault(value, []).extend(current.body)
        if len(current.orelse) == 1 \
                and isinstance(current.orelse[0], ast.If):
            current = current.orelse[0]
        else:
            else_body = current.orelse or None
            current = None
    assert var is not None
    return var, branches, else_body


def _match_values(node: ast.Match) -> tuple[dict[str, list[ast.stmt]],
                                            list[ast.stmt] | None] | None:
    """({value: body}, else-body) for a ``match var:`` statement."""
    if not isinstance(node.subject, ast.Name):
        return None, None
    branches: dict[str, list[ast.stmt]] = {}
    else_body: list[ast.stmt] | None = None
    for case in node.cases:
        values = _match_case_values(case.pattern)
        if values is None:
            else_body = case.body
        else:
            for value in values:
                branches.setdefault(value, []).extend(case.body)
    return branches, else_body


def _match_case_values(pattern: ast.AST) -> set[str] | None:
    """Literal values a match case matches, or None for a catch-all."""
    if isinstance(pattern, ast.MatchValue) \
            and isinstance(pattern.value, ast.Constant) \
            and isinstance(pattern.value.value, str):
        return {pattern.value.value}
    if isinstance(pattern, ast.MatchOr):
        values: set[str] = set()
        for part in pattern.patterns:
            part_values = _match_case_values(part)
            if part_values is None:
                return None
            values |= part_values
        return values
    return None


def _verb_branches(fn: Any) -> tuple[dict[str, list[ast.stmt]],
                                     list[ast.stmt] | None]:
    """({verb: statements}, else-statements) for a GENERIC handler.

    Reads the handler's dispatch: sequential top-level ``if``s (and
    ``if``/``elif`` chains) on one variable — each early-returning —
    plus the ``if``s inside a top-level ``try`` body (the hub shape:
    the dispatch sits inside ``try:``). A test against a runtime
    collection (``if verb in engine.games:``) is the ``"*"`` branch:
    the start path for a verb naming a runtime-set member. The else
    is the statements after the last dispatch ``if`` in the same
    block — the fall-through path (the podcast tail in hub, the
    "unknown game" return in game). The variable with the most
    distinct literal values wins; a handler with no dispatch returns
    (None, {}, None).
    """
    try:
        tree = ast.parse(_dedent_source(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError,
                tokenize.TokenError):
        return None, {}, None
    root = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef)), None)
    if root is None:
        return None, {}, None
    literal_map = _def_literal_map(root)
    blocks = [root.body]
    for stmt in root.body:
        if isinstance(stmt, (ast.Try, ast.TryStar)):
            blocks.append(stmt.body)
    per_var: dict[str, dict[str, list[ast.stmt]]] = {}
    per_var_else: dict[str, list[ast.stmt] | None] = {}
    order: list[str] = []
    for block in blocks:
        block_last: tuple[str, int] | None = None
        for index, stmt in enumerate(block):
            if isinstance(stmt, ast.If):
                found = _if_chain(stmt, literal_map)
                if found is None:
                    continue
                var, chain_branches, chain_else = found
            elif isinstance(stmt, ast.Match):
                found_match = _match_values(stmt)
                if found_match is None:
                    continue
                assert isinstance(stmt.subject, ast.Name)
                var = stmt.subject.id
                chain_branches, chain_else = found_match
            else:
                continue
            if var not in per_var:
                per_var[var] = {}
                per_var_else[var] = None
                order.append(var)
            for value, stmts in chain_branches.items():
                per_var[var].setdefault(value, []).extend(stmts)
            if chain_else is not None:
                per_var_else[var] = chain_else
            block_last = (var, index)
        if block_last is not None:
            var, index = block_last
            tail = block[index + 1:]
            if tail and per_var_else[var] is None:
                per_var_else[var] = tail
    if not order:
        return None, {}, None
    best = max(order, key=lambda v: len(per_var[v]))
    return best, per_var[best], per_var_else[best]


def _fn_model_backed_branch(fn: Any, verb: str, *, depth: int = 7,
                            cache: dict | None = None,
                            self_cls: type | None = None,
                            ) -> tuple[bool, str] | None:
    """(bool, evidence) for one sub-verb of a GENERIC handler, or None.

    None means the handler has no branch for *verb* (and no ``else``
    to fall back on) — the caller fail-closes. A verb with no branch
    but an ``else`` takes the else path, which is what the handler
    would actually run. The branch is analyzed with the handler's
    full local bindings (assignments anywhere in the function bind
    names the branch uses); the walk is the same :func:`_walk_nodes`
    the whole-handler analysis uses.
    """
    cache = _MODEL_BACKED_CACHE if cache is None else cache
    if self_cls is None:
        self_cls = _infer_self_cls(fn)
    var, branches, else_body = _verb_branches(fn)
    runtime_set = False
    if verb in branches:
        nodes = branches[verb]
        # Inside this branch the dispatch variable IS the verb, so
        # inner tests on it prune to the taken side.
        known = {var: verb} if var else {}
    elif _RUNTIME_SET_BRANCH in branches:
        # The verb names a runtime-set member (a game name): the
        # start path, fail-closed — the usage tail is the other
        # outcome and it does not need the brain.
        nodes = branches[_RUNTIME_SET_BRANCH]
        known = {}
        runtime_set = True
    elif else_body is not None:
        nodes = else_body
        known = {}
    else:
        return None
    try:
        src = inspect.getsource(fn)
        tree = ast.parse(_dedent_source(src))
    except (OSError, TypeError, SyntaxError,
                tokenize.TokenError):
        return None
    active: set = set()
    ctx = _build_function_context(fn, tree, self_cls, depth, cache,
                                  active, {})
    backed, evidence = _walk_nodes(
        fn, list(nodes), ctx, depth=depth, cache=cache, active=active,
        bindings=ctx.effective_bindings, known=known)
    if not backed and runtime_set:
        # Fail-closed by the sentinel's own semantics: the verb
        # names a member of a runtime collection the static walk
        # cannot enumerate, and the branch reaches model-backed
        # organs through runtime registries it cannot resolve
        # (for game: self.games.get(name) -> game.ai_turn with
        # GameMind, and self.seat_deciders -> the character
        # deciders registered with the model-backed suggest
        # callback). A walk that cannot clear the branch must not
        # call it standalone.
        return True, ("runtime-set branch (fail-closed): the verb "
                      "names a member of a runtime collection the "
                      "static walk cannot enumerate, and the branch "
                      "reaches model-backed organs through runtime "
                      "registries it cannot resolve")
    return backed, evidence


def _infer_self_cls(fn: Any) -> type | None:
    """The class a method was defined in, or None.

    The first qualname component names the class it was defined in.
    Tool functions are nested defs (``register.<locals>.x``) — their
    first component is a function, never a class, so no inference.
    """
    qual = getattr(fn, "__qualname__", "") or ""
    parts = qual.split(".")
    if len(parts) >= 2:
        maybe_cls = (getattr(fn, "__globals__", None) or {}).get(parts[0])
        if inspect.isclass(maybe_cls):
            return maybe_cls
    return None


#: inspect.signature results, cached: the call-site known-binding
#: computation runs on every descent, cached or not.
_SIGNATURE_CACHE: dict[str, inspect.Signature | None] = {}


def _call_known(node: ast.Call, target: Any) -> dict[str, str]:
    """{parameter: literal} the call site binds on *target* (gap 5).

    Positional arguments map by parameter order, keywords by name;
    omitted parameters take their string defaults. Only string
    constants are kept — anything else is not a known binding.
    The first parameter is skipped for a method call (``self``).
    A signature that cannot be read yields no bindings, never a guess.
    """
    qual = getattr(target, "__qualname__", "") or ""
    key = f"{getattr(target, '__module__', '') or ''}.{qual}" \
        if qual else None
    if key is not None and key in _SIGNATURE_CACHE:
        sig = _SIGNATURE_CACHE[key]
    else:
        try:
            sig = inspect.signature(target)
        except (TypeError, ValueError):
            sig = None
        if key is not None:
            _SIGNATURE_CACHE[key] = sig
    if sig is None:
        return {}
    params = list(sig.parameters.values())
    if isinstance(node.func, ast.Attribute) \
            or getattr(target, "__name__", "") == "__init__":
        # A method call (``self.m(...)``) and a construction
        # (``Cls(...)`` -> ``__init__``) both carry a leading
        # ``self`` the call site does not pass.
        params = params[1:]
    known: dict[str, str] = {}
    bound: set[str] = set()
    for index, arg in enumerate(node.args):
        if index >= len(params):
            break
        bound.add(params[index].name)
        if isinstance(arg, ast.Constant) \
                and isinstance(arg.value, str):
            known[params[index].name] = arg.value
    for keyword in node.keywords:
        if keyword.arg is None:
            continue
        bound.add(keyword.arg)
        if isinstance(keyword.value, ast.Constant) \
                and isinstance(keyword.value.value, str):
            known[keyword.arg] = keyword.value.value
    for param in params:
        # A default applies only when the parameter was NOT passed
        # at all — a call passing a variable for it does not take
        # the default, and the variable's value is unknown.
        if param.name not in bound \
                and param.default is not inspect.Parameter.empty \
                and isinstance(param.default, str):
            known[param.name] = param.default
    return known


def _known_test_outcome(test: ast.AST,
                        known: dict[str, str]) -> bool | None:
    """True/False when *test* is decided by *known*, else None.

    Only single comparisons on a known variable with literal
    comparators (``==`` / ``!=`` / ``in`` / ``not in``), composed
    with ``and`` / ``or`` / ``not``. Anything else is undecided —
    the branch is kept whole, never pruned on a guess.
    """
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        outcomes = [_known_test_outcome(part, known)
                    for part in test.values]
        if any(outcome is False for outcome in outcomes):
            return False
        if all(outcome is True for outcome in outcomes):
            return True
        return None
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        outcomes = [_known_test_outcome(part, known)
                    for part in test.values]
        if any(outcome is True for outcome in outcomes):
            return True
        if all(outcome is False for outcome in outcomes):
            return False
        return None
    if isinstance(test, ast.UnaryOp) \
            and isinstance(test.op, ast.Not):
        outcome = _known_test_outcome(test.operand, known)
        return None if outcome is None else not outcome
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None
    if not isinstance(test.left, ast.Name):
        return None
    value = known.get(test.left.id)
    if value is None:
        return None
    op = test.ops[0]
    if len(test.comparators) != 1:
        return None
    comparator = test.comparators[0]
    if isinstance(op, ast.Eq):
        if isinstance(comparator, ast.Constant) \
                and isinstance(comparator.value, str):
            return value == comparator.value
        return None
    if isinstance(op, ast.NotEq):
        if isinstance(comparator, ast.Constant) \
                and isinstance(comparator.value, str):
            return value != comparator.value
        return None
    if isinstance(op, (ast.In, ast.NotIn)):
        if not isinstance(comparator, (ast.Tuple, ast.List, ast.Set)):
            return None
        members = set()
        for element in comparator.elts:
            if not isinstance(element, ast.Constant) \
                    or not isinstance(element.value, str):
                return None
            members.add(element.value)
        return (value in members) if isinstance(op, ast.In) \
            else (value not in members)
    return None


def _known_value_of_expr(expr: ast.AST,
                         known: dict[str, str]) -> str | None:
    """Literal string value of *expr* under *known*, or None.

    A name is its known binding; a constant is itself; ``a or b``
    is the first truthy part; ``.strip()`` / ``.lower()`` / ``.upper()``
    / ``.title()`` / ``.capitalize()`` transform a known string; an
    ``if`` takes the decided side. Anything else is unknown — the
    normalizing assignment ``mode = (mode or "song").strip().lower()``
    keeps the known value; an assignment from anything else drops it.
    """
    if isinstance(expr, ast.Constant) \
            and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name):
        return known.get(expr.id)
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        for part in expr.values[:-1]:
            value = _known_value_of_expr(part, known)
            if value is None:
                return None
            if value:
                return value
        return _known_value_of_expr(expr.values[-1], known)
    if isinstance(expr, ast.Call) \
            and isinstance(expr.func, ast.Attribute) \
            and not expr.args and not expr.keywords:
        base = _known_value_of_expr(expr.func.value, known)
        if base is None:
            return None
        if expr.func.attr == "strip":
            return base.strip()
        if expr.func.attr == "lower":
            return base.lower()
        if expr.func.attr == "upper":
            return base.upper()
        if expr.func.attr == "title":
            return base.title()
        if expr.func.attr == "capitalize":
            return base.capitalize()
        return None
    if isinstance(expr, ast.IfExp):
        outcome = _known_test_outcome(expr.test, known)
        if outcome is True:
            return _known_value_of_expr(expr.body, known)
        if outcome is False:
            return _known_value_of_expr(expr.orelse, known)
        return None
    return None


def _assigned_value(stmt: ast.stmt, target: str,
                    known: dict[str, str]) -> str | None:
    """Literal string *stmt* assigns to *target*, or None."""
    value: ast.AST | None = None
    if ((isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
         and isinstance(stmt.targets[0], ast.Name)
         and stmt.targets[0].id == target)
            or (isinstance(stmt, (ast.AnnAssign, ast.NamedExpr))
                and isinstance(stmt.target, ast.Name)
                and stmt.target.id == target
                and stmt.value is not None)):
        value = stmt.value
    if value is None:
        return None
    return _known_value_of_expr(value, known)


def _all_assigned_names(nodes: list[ast.stmt]) -> set[str]:
    """Every name bound anywhere in *nodes* (own scope only).

    Nested defs/classes/lambdas are their own scopes and are not
    descended into.
    """
    names: set[str] = set()
    for stmt in nodes:
        for node in _scope_nodes(stmt):
            if isinstance(node, ast.Name) \
                    and isinstance(node.ctx, ast.Store):
                names.add(node.id)
    return names


def _prune_known(nodes: list[ast.stmt],
                 known: dict[str, str]) -> list[ast.stmt]:
    """Statements with dispatch tests on *known* variables resolved.

    An ``if`` whose test is decided by a known binding is replaced
    by the taken side's statements (pruned in turn); an ``if`` whose
    test is undecided is kept whole, its bodies pruned in turn. A
    top-level assignment to a known name re-evaluates the binding
    from its value (a normalizing assignment keeps it; anything else
    drops it). A name assigned inside a compound statement is
    dropped afterwards — the assignment may or may not have run, so
    the value is unknown. Bodies of nested defs/classes/lambdas are
    never pruned (their own parameters shadow the caller's bindings).
    Other compound statements (``try``/``with``/``for``/``while``)
    are pruned in place with a copy of the bindings.
    """
    out: list[ast.stmt] = []
    live = dict(known)
    for stmt in nodes:
        if isinstance(stmt, ast.If):
            outcome = _known_test_outcome(stmt.test, live)
            if outcome is True:
                out.extend(_prune_known(stmt.body, live))
            elif outcome is False:
                out.extend(_prune_known(stmt.orelse, live))
            else:
                out.append(_prune_if(stmt, live))
            for name in _all_assigned_names([stmt]):
                live.pop(name, None)
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            out.append(stmt)
            continue
        out.append(_prune_compound(stmt, live))
        assigned = _assigned_names(stmt)
        if isinstance(stmt, (ast.Try, ast.TryStar, ast.With,
                             ast.AsyncWith, ast.For, ast.AsyncFor,
                             ast.While)):
            for name in _all_assigned_names([stmt]):
                live.pop(name, None)
        else:
            for target in assigned:
                if target not in live:
                    continue
                new_value = _assigned_value(stmt, target, live)
                if new_value is None:
                    live.pop(target, None)
                else:
                    live[target] = new_value
    return out


def _assigned_names(stmt: ast.stmt) -> set[str]:
    """Top-level names *stmt* binds (assignments, loop targets)."""
    names: set[str] = set()
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, (ast.AnnAssign, ast.For, ast.AsyncFor,
                           ast.NamedExpr)):
        targets = [stmt.target]
    else:
        return names
    for target in targets:
        for sub in ast.walk(target):
            if isinstance(sub, ast.Name) \
                    and isinstance(sub.ctx, ast.Store):
                names.add(sub.id)
    return names


def _prune_if(stmt: ast.If, known: dict[str, str]) -> ast.If:
    """An undecided ``if`` with its bodies pruned in turn."""
    body = _prune_known(stmt.body, dict(known))
    if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
        orelse = [_prune_if(stmt.orelse[0], dict(known))]
    else:
        orelse = _prune_known(stmt.orelse, dict(known))
    return ast.If(test=stmt.test, body=body, orelse=orelse)


def _prune_compound(stmt: ast.stmt, known: dict[str, str]) -> ast.stmt:
    """A non-``if`` compound statement with its bodies pruned."""
    if isinstance(stmt, (ast.Try, ast.TryStar)):
        stmt.body = _prune_known(stmt.body, dict(known))
        stmt.orelse = _prune_known(stmt.orelse, dict(known))
        stmt.finalbody = _prune_known(stmt.finalbody, dict(known))
        for handler in stmt.handlers:
            handler.body = _prune_known(handler.body, dict(known))
        return stmt
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        stmt.body = _prune_known(stmt.body, dict(known))
        return stmt
    if isinstance(stmt, (ast.For, ast.AsyncFor)):
        stmt.body = _prune_known(stmt.body, dict(known))
        stmt.orelse = _prune_known(stmt.orelse, dict(known))
        return stmt
    if isinstance(stmt, ast.While):
        stmt.body = _prune_known(stmt.body, dict(known))
        stmt.orelse = _prune_known(stmt.orelse, dict(known))
        return stmt
    return stmt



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


def _scope_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Nodes in *node*'s own scope, in document order.

    Descends into statements and expressions, but never into a nested
    def/class/lambda — those are their own scopes with their own
    bindings.
    """
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        children = [child for child in ast.iter_child_nodes(current)
                    if not isinstance(
                        child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef, ast.Lambda))]
        stack.extend(reversed(children))


def _resolve_literal_names(value: ast.AST,
                           mapping: dict[str, set[str]]) -> set[str]:
    """Possible literal string values of *value* under *mapping*.

    A constant is itself; a name is whatever the map holds for it (an
    earlier literal assignment); an ``if``/``or`` of literals is the
    union of its branches. Anything else (a call, a lookup, an
    unbound name) resolves to nothing — never guessed.
    """
    if isinstance(value, ast.Constant) \
            and isinstance(value.value, str):
        return {value.value}
    if isinstance(value, ast.Name):
        return set(mapping.get(value.id, set()))
    if isinstance(value, ast.IfExp):
        return _resolve_literal_names(value.body, mapping) | \
            _resolve_literal_names(value.orelse, mapping)
    if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
        out: set[str] = set()
        for part in value.values:
            out |= _resolve_literal_names(part, mapping)
        return out
    return set()


def _def_literal_map(def_node: ast.FunctionDef) -> dict[str, set[str]]:
    """Name -> possible literal strings, for one def's own scope.

    Built in document order, so a reassignment wins. Parameter
    defaults seed the map (a parameter with a string default is that
    string unless reassigned); a parameter with no default is
    genuinely not determinable and stays out.
    """
    mapping: dict[str, set[str]] = {}
    args = def_node.args
    positional = list(args.posonlyargs) + list(args.args)
    defaults = list(args.defaults)
    for arg, default in zip(
            positional[len(positional) - len(defaults):], defaults,
            strict=False):
        if isinstance(default, ast.Constant) \
                and isinstance(default.value, str):
            mapping[arg.arg] = {default.value}
    for arg, default in zip(args.kwonlyargs, args.kw_defaults,
                              strict=False):
        if default is not None and isinstance(default, ast.Constant) \
                and isinstance(default.value, str):
            mapping[arg.arg] = {default.value}
    for node in _scope_nodes(def_node):
        if node is def_node:
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            mapping[node.targets[0].id] = _resolve_literal_names(
                node.value, mapping)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) \
                and isinstance(node.target, ast.Name) \
                and node.value is not None:
            mapping[node.target.id] = _resolve_literal_names(
                node.value, mapping)
    return mapping


def _tool_call_names_in_tree(tree: ast.AST) -> set[str]:
    """Literal tool names invoked by ``tools.call("name", ...)`` in *tree*.

    Includes calls through a local forwarder closure (a nested def whose
    body forwards its own parameter to ``tools.call(...)``) — the
    ``_call("vision_describe")`` shape in the vision/look handlers.
    Variable names resolve where statically determinable (slice 2,
    gap 3): a literal assignment, an ``if``/``or`` of literals, or a
    parameter default — resolved per enclosing function scope, in
    document order, so a reassignment wins. A name that is genuinely
    not determinable (a parameter with no default, a value from a
    call or a lookup) resolves to nothing — never guessed.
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
    parents = _parent_map(tree)
    maps = {id(def_node): _def_literal_map(def_node)
            for def_node in ast.walk(tree)
            if isinstance(def_node, ast.FunctionDef)}

    def enclosing_map(node: ast.AST) -> dict[str, set[str]]:
        current = parents.get(id(node))
        while current is not None:
            if isinstance(current, ast.FunctionDef):
                return maps.get(id(current), {})
            current = parents.get(id(current))
        return {}

    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        if _is_tool_call(node.func) or (
                isinstance(node.func, ast.Name)
                and node.func.id in forwarders):
            names |= _resolve_literal_names(
                node.args[0], enclosing_map(node))
    return names



#: Disk cache for the derived needs-brain flags (braindispatch F3).
#: The slice-2 walker costs ~60-100s per boot (~20k walker calls,
#: ~11k full context builds); the flags only change when the source
#: changes, so a warm boot reuses them. Correct before fast: the cache
#: is keyed by a fingerprint of every ``.py`` file under ``nomorals/``
#: (per-file content hashes, stored in the cache manifest and re-hashed
#: whenever size/mtime moved), so ANY source change — including a
#: change to the walker itself — invalidates. A stale flag is
#: impossible short of forging the cache file itself (the same trust
#: as the file's own integrity: a content change that keeps size AND
#: mtime_ns identical needs a deliberately forged mtime). Cache I/O
#: never raises: a missing/corrupt/unwritable cache just means a cold
#: derivation, never a failed boot.
_CACHE_FORMAT = 1


def _needs_brain_cache_default_path() -> Path | None:
    """Default cache file, or None when caching is disabled by env.

    ``NM_NEEDS_BRAIN_CACHE`` names an explicit path (tests use this);
    ``off`` / ``0`` / ``disabled`` / ``no`` disables the cache. The
    default lives under the app home (``$NM_HOME`` or ``~/.nomorals``),
    next to the rest of Devon's on-disk state.
    """
    raw = os.environ.get("NM_NEEDS_BRAIN_CACHE", "")
    if raw.strip().lower() in {"off", "0", "disabled", "no"}:
        return None
    if raw.strip():
        return Path(raw.strip()).expanduser()
    home = os.environ.get("NM_HOME") or "~/.nomorals"
    return Path(home).expanduser() / "cache" / (
        f"needs_brain_v{_CACHE_FORMAT}.json")


def _derivation_manifest(
        root: Path,
        stored: dict[str, Any] | None = None,
) -> dict[str, list[Any]]:
    """``{relpath: [size, mtime_ns, sha256]}`` for every ``.py`` under root.

    Files whose size+mtime match the stored manifest keep their stored
    hash (no re-read — the warm-boot fast path); everything else is
    hashed from content. A deleted file drops out of the manifest, so
    a deletion invalidates exactly like an edit.
    """
    manifest: dict[str, list[Any]] = {}
    stored = stored or {}
    for path in sorted(root.rglob("*.py")):
        try:
            st = path.stat()
        except OSError:
            continue
        rel = str(path.relative_to(root))
        old = stored.get(rel)
        if (isinstance(old, list) and len(old) == 3
                and old[0] == st.st_size and old[1] == st.st_mtime_ns):
            manifest[rel] = old
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        manifest[rel] = [st.st_size, st.st_mtime_ns, digest]
    return manifest


def _derivation_fingerprint(manifest: dict[str, list[Any]]) -> str:
    """One hash over the manifest: any source change changes it."""
    h = hashlib.sha256()
    h.update(f"needs-brain-cache-v{_CACHE_FORMAT}\n".encode())
    h.update(f"{sys.version_info[0]}.{sys.version_info[1]}\n".encode())
    for rel in sorted(manifest):
        h.update(rel.encode())
        h.update(b"\0")
        h.update(str(manifest[rel][2]).encode())
        h.update(b"\n")
    return h.hexdigest()


def _load_needs_brain_cache(path: Path | None) -> dict[str, Any] | None:
    """The stored cache dict, or None when absent/corrupt/disabled.

    Never raises — a bad cache is a cold boot, never a failed boot.
    """
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("format") != _CACHE_FORMAT:
        return None
    if not isinstance(raw.get("fingerprint"), str) \
            or not isinstance(raw.get("flags"), dict) \
            or not isinstance(raw.get("manifest"), dict):
        return None
    return raw


def _save_needs_brain_cache(path: Path | None, fingerprint: str,
                            flags: dict[str, Any],
                            manifest: dict[str, list[Any]]) -> None:
    """Atomic best-effort write (tmp + replace). Never raises."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        payload = {"format": _CACHE_FORMAT, "fingerprint": fingerprint,
                   "flags": flags, "manifest": manifest}
        tmp.write_text(json.dumps(payload, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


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
    try:
        backed, ev = _fn_model_backed(fn)
    except Exception as exc:  # noqa: BLE001 - derivation degrades, never raises
        # Slice 42: a derivation must never raise on a missing
        # optional dependency. ``voice_status`` raised ImportError
        # without torch, and the raise aborted the whole
        # derive-all pass (every tool after it alphabetically was
        # left undeclared and the disk cache was never saved).
        # The failure is logged loudly, and the verdict is
        # DEFERRED — never stored on the spec and never written
        # to the disk cache — so a later read re-derives once the
        # environment changes instead of pinning a degraded False.
        # The pinned census count stays the tripwire: a degraded
        # verdict that flips a real needs-brain tool still fails
        # test_registry_counts_hold.
        _log.warning(
            "needs-brain derivation for tool %r degraded: %s: %s",
            spec.name, type(exc).__name__, exc)
        return (False,
                f"derivation degraded: {type(exc).__name__}: {exc}",
                True)
    if backed:
        return True, ev, False
    try:
        tree = ast.parse(_dedent_source(inspect.getsource(fn)))
    except (OSError, TypeError, tokenize.TokenError):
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
            if ", " in default or "(" in default or ")" in default:
                # hijack_guard's tuple-repr defaults ("('write',)")
                # carry parens: rendered inline they close the
                # listing's own "(...):" grammar early and mint a
                # phantom ')"' parameter. Same bare-render law.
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
    * ``partial``   → ``Err`` with code ``tool.result_partial``
      (CR-10: partial is NOT success) — the caller sees the degraded
      state in the typed error; never memoized as a terminal success,
      so a retry can finish the job.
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
    def success(cls, value: Any = None) -> OpResult:
        return cls(status="success", value=value)

    @classmethod
    def partial(cls, value: Any = None, *, error: str = "",
                retryable: bool = False) -> OpResult:
        return cls(status="partial", value=value, error=error,
                   retryable=retryable)

    @classmethod
    def failed(cls, error: str, *, retryable: bool = False) -> OpResult:
        return cls(status="failed", error=error, retryable=retryable)

    @classmethod
    def uncertain(cls, error: str) -> OpResult:
        return cls(status="uncertain", error=error, retryable=False)


class ToolRegistry:
    """Registers, gates, dispatches, and audits tool calls."""

    # Configurable modes (all options built in; safe default each):
    # default_grant_mode: "context" (default: capabilities=None uses
    #   the registry context's own capabilities — Devon herself carries
    #   the owner grant, a narrowed child context its narrowed grant;
    #   a bare registry with no context/capabilities stays deny-closed)
    #   | "none" (deny-closed always) | "all" (legacy: capabilities=None
    #   grants everything) | "explicit" (capabilities=None uses
    #   default_capabilities, constructor/context-configured).
    # capability_mode: "strict" (default: reject empty/"owner" capability;
    #   "none"+read_only allowed for genuinely public tools) | "public"
    #   (same as strict but also allows "none" without read_only) |
    #   "legacy" (warn-only, allow empty capability).
    # confirm_mode: "enforce" (default: spec.confirm requires a valid
    #   token regardless of capability) | "policy-only" (rely on the
    #   policy's CONFIRMABLE set) | "off" (legacy: spec.confirm ignored,
    #   warning logged).
    # health_mode: "refuse" (default: health down -> typed Err) |
    #   "warn" (log + proceed) | "off" (ignore health).
    # lease_mode: "fail_closed" (default: declared lease_needs with no
    #   lease store -> refuse) | "fail_open" (legacy: proceed, recorded).
    # lease_require_mode: "warn" (default: destructive tool without
    #   lease_needs logs a warning at registration) | "require" (raise)
    #   | "off".
    # routine_confirm_mode: how a routine/system-actor job satisfies
    #   the confirmation gate — "scoped" (default: per-job scoped
    #   RoutineGrant) | "allowlist" | "token" (policy-issued job token
    #   per firing) | "confirm" (no exemption, old behaviour) |
    #   "unlimited". See core.policy.ROUTINE_CONFIRM_MODES.
    # nested_grant_mode: "inherit" (default: a nested call with no
    #   explicit capabilities inherits the caller's grant/actor) |
    #   "none" (old deny-closed default) | "all" (nested = full grant,
    #   explicit unlimited opt-in).
    # duplicate_mode: "warn" (default: duplicate name is recorded as a
    #   failure, logged loudly, and the first registration stands) |
    #   "refuse" (raise) | "allow" (first registration still stands
    #   and the duplicate is ledgered; replacement in EVERY mode
    #   requires an explicit override_reason — there is no silent
    #   last-wins overwrite in any mode).
    DUPLICATE_MODES = ("warn", "refuse", "allow")
    DEFAULT_GRANT_MODES = ("none", "all", "explicit", "context")
    CAPABILITY_MODES = ("strict", "public", "legacy")
    CONFIRM_MODES = ("enforce", "policy-only", "off")
    HEALTH_MODES = ("refuse", "warn", "off")
    LEASE_MODES = ("fail_closed", "fail_open")
    LEASE_REQUIRE_MODES = ("warn", "require", "off")
    ROUTINE_CONFIRM_MODES = ("scoped", "allowlist", "token", "confirm",
                             "unlimited")
    NESTED_GRANT_MODES = ("inherit", "none", "all")

    # ── per-call context (profile-runtime Track B, loop_ctx race) ──
    @property
    def context(self) -> Any:
        """The context tools see: the per-call override when one is
        live for this call (see :data:`_CALL_CONTEXT`), else the
        shared context this registry was built with. Tools read it
        through this property, so a turn's ``loop_ctx`` reaches them
        without the shared context ever being mutated."""
        override = _CALL_CONTEXT.get()
        return override if override is not None else self._context

    @context.setter
    def context(self, value: Any) -> None:
        self._context = value

    def host_identity(self) -> dict[str, Any] | None:
        """The host-verified sender for this call, or None.

        Reads the per-call ``loop_ctx`` the brain stamps from the
        gateway-verified message (platform + sender_id + person_id
        + chat_kind + owner flags). Returns None only when no host
        turn is live (operator HTTP / CLI / fixture paths keep
        their explicit caller identity). A live host turn whose
        sender is missing or non-canonical returns
        ``{"invalid": True}`` — fail closed, never fall back to a
        caller-supplied identity string.
        """
        ctx = self.context
        loop: Any = None
        if isinstance(ctx, dict):
            loop = ctx.get("loop_ctx")
            if not isinstance(loop, dict) and ctx.get("sender_id"):
                loop = ctx
        else:
            loop = getattr(ctx, "loop_ctx", None)
        if not isinstance(loop, dict) or not loop:
            return None
        platform = str(loop.get("platform") or "").strip().lower()
        sender = str(loop.get("sender_id") or "").strip()
        bad = (not platform or not sender
               or any(ord(c) < 33 or ord(c) == 127
                      for c in platform + sender)
               or ":" in platform)
        if bad:
            return {"invalid": True, "platform": platform}
        return {
            "platform": platform,
            "sender_id": sender,
            "person_id": str(loop.get("person_id") or "").strip(),
            "actor": f"{platform}:{sender}",
            "chat_kind": str(loop.get("chat_kind") or "").strip()
            .lower(),
            "chat_key": str(loop.get("chat_key") or ""),
            "owner_identity": loop.get("owner_identity") is True,
            "private_audience": loop.get("private_audience") is True,
            "message_id": str(loop.get("message_id") or "").strip(),
        }

    def bind_host_identity(
            self, claimed: Any = "", *,
            allow_devon: bool = False,
    ) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
        """Bind a caller-claimed identity to the host sender.

        Returns ``(bound, error, host)``. No host turn: the claim
        passes through unchanged (operator path, explicit).
        Host turn live: absent claim fills from the host; a claim
        matching the host actor / bare sender / person_id
        canonicalises to ``platform:sender``; anything else is
        refused by name with the claim never echoed — a confused
        or prompt-injected brain cannot act as another player,
        owner, or (unless ``allow_devon`` + owner + private
        audience) as Devon herself.
        """
        host = self.host_identity()
        claim = str(claimed or "").strip()
        if host is None:
            return claim, None, None
        if host.get("invalid"):
            return "", {"ok": False,
                        "error": "host_sender_unverified",
                        "message": "host turn has no verified "
                        "sender — identity-bound action refused, "
                        "nothing executed"}, host
        if not claim:
            return host["actor"], None, host
        if claim.casefold() == "devon":
            if (allow_devon and host["owner_identity"]
                    and host["private_audience"]):
                return "devon", None, host
            return "", {"ok": False,
                        "error": "host_sender_mismatch",
                        "message": "acting as Devon requires the "
                        "owner in a private audience — refused, "
                        "nothing executed"}, host
        aliases = {host["actor"].casefold(),
                   host["sender_id"].casefold()}
        if host["person_id"]:
            aliases.add(host["person_id"].casefold())
        if claim.casefold() in aliases:
            return host["actor"], None, host
        return "", {"ok": False,
                    "error": "host_sender_mismatch",
                    "message": "claimed identity does not match "
                    "the host-verified sender — impersonation "
                    "refused, nothing executed"}, host

    def __init__(self, context: Any = None, *, enforce: bool = True,
                 needs_brain_cache: str | Path | bool | None = None,
                 default_grant_mode: str | None = None,
                 default_capabilities: CapabilitySet | None = None,
                 capability_mode: str | None = None,
                 confirm_mode: str | None = None,
                 health_mode: str | None = None,
                 lease_mode: str | None = None,
                 lease_require_mode: str | None = None,
                 duplicate_mode: str | None = None,
                 routine_confirm_mode: str | None = None,
                 routine_allowlist: Any = None,
                 nested_grant_mode: str | None = None,
                 ) -> None:
        self.context = context
        self.enforce = enforce
        _tool_settings = getattr(getattr(context, "settings", None), "tools", None) if context is not None else None
        def _pick(explicit: str | None, settings_name: str, default: str, choices: tuple[str, ...]) -> str:
            value = explicit or getattr(_tool_settings, settings_name, None) or default
            value = str(value).strip().lower()
            if value not in choices:
                raise ValueError(f"{settings_name} must be one of {choices}; got {value!r}")
            return value
        self.default_grant_mode = _pick(default_grant_mode, "registry_default_grant", "context", self.DEFAULT_GRANT_MODES)
        self._default_capabilities = default_capabilities if default_capabilities is not None else CapabilitySet.none()
        self.capability_mode = _pick(capability_mode, "registry_capability_mode", "strict", self.CAPABILITY_MODES)
        self.confirm_mode = _pick(confirm_mode, "registry_confirm_mode", "enforce", self.CONFIRM_MODES)
        self.health_mode = _pick(health_mode, "registry_health_mode", "refuse", self.HEALTH_MODES)
        self.lease_mode = _pick(lease_mode, "registry_lease_mode", "fail_closed", self.LEASE_MODES)
        self.lease_require_mode = _pick(lease_require_mode, "registry_lease_require_mode", "warn", self.LEASE_REQUIRE_MODES)
        self.duplicate_mode = _pick(duplicate_mode, "registry_duplicate_mode", "warn", self.DUPLICATE_MODES)
        self.routine_confirm_mode = _pick(routine_confirm_mode, "registry_routine_confirm_mode", "scoped", self.ROUTINE_CONFIRM_MODES)
        self.nested_grant_mode = _pick(nested_grant_mode, "registry_nested_grant_mode", "inherit", self.NESTED_GRANT_MODES)
        _allow = routine_allowlist
        if _allow is None:
            _allow = getattr(_tool_settings, "registry_routine_allowlist", None)
        if _allow is None or _allow == "":
            from ..core.policy import DEFAULT_ROUTINE_ALLOWLIST as _DRA
            self.routine_allowlist: tuple[str, ...] = tuple(_DRA)
        elif isinstance(_allow, str):
            self.routine_allowlist = tuple(
                x.strip() for x in _allow.split(",") if x.strip())
        else:
            self.routine_allowlist = tuple(str(x) for x in _allow if str(x))
        # Capabilities outside Capability.ALL, explicitly registered as
        # extensions (CR-7 self-test: a spec's capability must be in
        # Capability.ALL or in this set). Discovered-but-unregistered
        # extension capabilities are tracked separately in
        # _discovered_extensions and reported by validate_capabilities().
        self._capability_extensions: set[str] = set()
        self._discovered_extensions: set[str] = set()
        # Disk cache for the derived needs-brain flags (braindispatch
        # F3): None = the default path ($NM_NEEDS_BRAIN_CACHE or
        # $NM_HOME/cache/needs_brain_v1.json), False = disabled, a
        # path = that file. Tests pass an explicit tmp path.
        if needs_brain_cache is False:
            self._needs_brain_cache_path: Path | None = None
            self._needs_brain_cache_disabled = True
        elif needs_brain_cache is None:
            self._needs_brain_cache_path = None
            self._needs_brain_cache_disabled = False
        else:
            self._needs_brain_cache_path = Path(needs_brain_cache)
            self._needs_brain_cache_disabled = False
        self._tools: dict[str, ToolSpec] = {}
        # Braindispatch ratchet: provenance of each needs-brain flag.
        # Derivation and the disk cache both store their verdict on
        # spec.needs_brain, which made a derived flag indistinguishable
        # from an author-declared one — the declared/derived split
        # (the ratchet's whole point) was unmeasurable after first
        # read. name -> (source, evidence); source is 'derived' or
        # 'cached'. A flag with no entry was declared at registration.
        self._needs_brain_provenance: dict[str, tuple[str, str]] = {}
        self._ledger = IncidentsLedger()
        self.calls: list[dict[str, Any]] = []
        self._call_limit = 2000
        self.stats = {"calls": 0, "denied": 0, "errors": 0, "seconds": 0.0}
        self._builtin_registered = False
        # Phase D: guards shared audit/stats state for parallel call_many.
        self._lock = threading.RLock()
        # Per-tool stats and health (introspection + routing demotion).
        self._tool_stats: dict[str, dict[str, Any]] = {}
        self._health: dict[str, ToolHealth] = {}
        self._health_probes: dict[str, tuple[Callable[[], Any], float]] = {}
        self._deprecated_warned: set[str] = set()
        # M-14 lease_needs: destructive tools without a declaration are
        # collected, not warned per tool — ~70 tools warned at every boot
        # in the 2026-12-10 log. One summary per register_builtins() run
        # (see report_lease_needs_summary) carries the same information.
        self._lease_needs_missing: dict[str, str] = {}
        self._lease_summary_reported = False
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
    # The incident vocabulary lives in registry_incidents (single
    # definition); it is re-exported here for callers that already
    # reach for ToolRegistry.INCIDENT_KINDS.
    INCIDENT_KINDS = _INCIDENT_KINDS

    @staticmethod
    def _fn_identity(fn: Callable[..., Any] | None) -> str:
        """``module.qualname`` identity of a tool function, for incidents."""
        if fn is None:
            return ""
        module = getattr(fn, "__module__", "") or ""
        qualname = getattr(fn, "__qualname__", "") or getattr(
            fn, "__name__", "") or repr(fn)
        return f"{module}.{qualname}" if module else qualname

    def _record_incident(self, kind: str, name: str, reason: str,
                         existing: str = "", incoming: str = "") -> None:
        """Ledger one registration incident (private: internal paths only).

        External callers observe incidents through incidents() /
        incident_counts(); recording is reserved for the registry's own
        registration and module-loading paths so the ledger cannot be
        written to from outside the events it describes.
        """
        try:
            self._ledger.record(kind, name, reason, existing, incoming)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    def _record_failed_module(self, module: str, error: str,
                              kind: str = "partial-module") -> None:
        """Single path for every module-load failure.

        All ``register_builtins`` / ``_load_custom_tools`` failure sites
        route through here, so the incidents ledger is the only record
        and ``failed_modules()`` is a derived legacy view of it — no
        parallel list to drift or double-count.
        """
        self._record_incident(kind, module, error)

    def incidents(self, kind: str | None = None) -> tuple[Incident, ...]:
        return self._ledger.snapshot(kind)

    def incident_counts(self) -> dict[str, int]:
        return self._ledger.counts()

    def register_capability_extension(self, capability: str) -> None:
        """Register an extension capability (outside Capability.ALL).

        For capabilities a plugin or custom tool brings with it.
        Builtin domain capabilities belong in Capability.ALL itself
        (adjudicated 2026-12-25: finance, community.miniapp and kin
        were registered there, and the alias strings network / shell
        / media / memory* were migrated to core names). Registering
        an extension makes it first-class for the self-test instead
        of a silent unknown string.
        """
        cap = (capability or "").strip()
        if not cap:
            raise ValidationError("extension capability must not be empty")
        self._capability_extensions.add(cap)

    def validate_capabilities(self) -> dict[str, Any]:
        """CR-7 self-test: every spec's capability is non-empty and in
        Capability.ALL or a registered extension.

        Returns {"ok": bool, "bad": [...], "unregistered_extensions": [...]}.
        "bad" covers empty / "owner" capabilities (never valid). A
        capability outside ALL that was never registered as an extension
        is reported under "unregistered_extensions" (not "bad") so a
        registry with extension tools is not falsely red — register the
        extension to clear it.
        """
        from ..core.policy import Capability as _Cap

        bad: list[dict[str, str]] = []
        # Derive unregistered extensions from the specs themselves,
        # not only from _discovered_extensions: specs adopted
        # wholesale (the community registry) bypass register(), so
        # discovery alone missed community.fun entirely while the
        # census counted its sibling community.miniapp. Per-action
        # narrowings are capabilities too and obey the same rule.
        unregistered: set[str] = set(self._discovered_extensions)
        for name, spec in sorted(self._tools.items()):
            cap = (spec.capability or "").strip()
            if not cap:
                bad.append({"tool": name, "capability": cap, "reason": "empty capability"})
            elif cap == "owner":
                bad.append({"tool": name, "capability": cap, "reason": '"owner" is not a real capability'})
            elif cap != "none" and cap not in _Cap.ALL:
                unregistered.add(cap)
            for _acap in dict(spec.action_capabilities or {}).values():
                _ac = str(_acap or "").strip()
                if _ac and _ac != "none" and _ac not in _Cap.ALL:
                    unregistered.add(_ac)
        return {
            "ok": not bad,
            "bad": bad,
            "unregistered_extensions": sorted(unregistered - self._capability_extensions),
            "extensions": sorted(self._capability_extensions),
            "tools": len(self._tools),
        }

    def register(
        self,
        name: str,
        fn: Callable[..., Any] | None = None,
        *,
        description: str = "",
        capability: str = "",
        action_capabilities: dict[str, str] | None = None,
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
        max_result_chars: int | None = None,
        result_protocol: str = "",
        cancellation: str = "",
        lease_needs: list[str] | tuple[str, ...] | None = None,
        # Craft-Anything: the declared effects bitmask (None = never
        # declared; the engine derives the effects instead).
        effects: int | None = None,
        # Brain seam: declared needs-brain flag (None = never declared;
        # derived at registration by derive_tool_needs_brain).
        needs_brain: bool | None = None,
        # Convenience alias for annotations={"read_only": ...} —
        # the empty-capability error has always told callers to
        # pass read_only=True, so register() must accept it
        # (wave 16: it raised TypeError instead).
        read_only: bool | None = None,
        # Author metadata (e.g. metadata["graph"] declarations the
        # graph census reads) — ToolSpec carried the field, but
        # register() never accepted it, so no author could declare.
        metadata: dict[str, Any] | None = None,
        override_reason: str | None = None,
    ) -> Callable[..., Any]:
        """Register a tool, usable directly or as a decorator."""

        def _register_locked(func: Callable[..., Any]) -> Callable[..., Any]:
            # A blank override reason is no override at all: it must
            # fall through to duplicate handling, never replace.
            _override_reason = (override_reason or "").strip() or None
            _annotations = dict(annotations or {})
            if read_only is not None:
                _annotations["read_only"] = bool(read_only)
            # Metadata is validated where the author wrote it, not
            # at census time: a malformed metadata["graph"] (typo'd
            # dimension, empty value, non-bool idempotency) or a
            # non-dict metadata is refused at registration, naming
            # the tool. Same for a non-bool idempotent annotation,
            # which the graph census would otherwise reject later.
            from .graph_declarations import validate_tool_metadata
            try:
                _metadata = validate_tool_metadata(name, metadata)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            if "idempotent" in _annotations and not isinstance(
                    _annotations["idempotent"], bool):
                raise ValidationError(
                    f"tool {name!r}: annotations['idempotent'] must "
                    f"be a bool, got {_annotations['idempotent']!r}")
            doc = (inspect.getdoc(func) or "").strip()
            first_line = doc.splitlines()[0] if doc else ""
            # CR-7: reject empty / bogus capabilities at registration.
            # capability_mode: strict (default) / public / legacy.
            _cap = (capability or "").strip()
            if _cap == "owner":
                raise ValidationError(
                    f"tool {name!r}: capability 'owner' is not a real "
                    "capability — use a Capability.* value (plus "
                    "confirm=True where destructive)")
            if not _cap:
                if self.capability_mode == "legacy":
                    _log.warning("tool %r registered with empty capability (legacy mode)", name)
                else:
                    raise ValidationError(
                        f"tool {name!r}: empty capability — declare a real "
                        "capability, or capability='none' with "
                        "read_only=True for a genuinely public tool")
            elif _cap == "none":
                _read_only = bool(_annotations.get("read_only"))
                if self.capability_mode == "strict" and not _read_only:
                    raise ValidationError(
                        f"tool {name!r}: capability='none' requires "
                        "read_only=True in annotations (genuinely public "
                        "tools only)")
            else:
                from ..core.policy import Capability as _Cap
                if _cap not in _Cap.ALL and _cap not in self._capability_extensions:
                    self._discovered_extensions.add(_cap)
            # Per-action narrowings obey the same vocabulary rule.
            for _acap in dict(action_capabilities or {}).values():
                _ac = str(_acap or "").strip()
                if _ac and _ac != "none":
                    from ..core.policy import Capability as _CapA
                    if _ac not in _CapA.ALL \
                            and _ac not in self._capability_extensions:
                        self._discovered_extensions.add(_ac)
            # Slice 42: the effective lease declaration. The
            # adjudication table may replace the caller's None with
            # a declared value below; the ToolSpec takes this local,
            # never the bare parameter (see the note in the M-14
            # block — do_register closes over it).
            _effective_lease_needs = lease_needs
            # M-14: destructive tools should declare lease_needs.
            _destructive = _cap in {"fs.delete", "exec.shell", "exec.code", "exec.install", "db.admin", "sys.shutdown", "social.dm", "social.bulk"}
            if _destructive and lease_needs is None:
                # Slice 42: the adjudication table
                # (nomorals/tools/lease_needs.py) applies first — a
                # tool adjudicated there carries a real resource
                # tuple or a declared-none () with its recorded
                # reason, so it is declared, not missing. Only a
                # tool nobody has adjudicated yet lands in the
                # missing summary.
                _adjudicated = declared_lease_needs(name)
                if _adjudicated is not None:
                    # NB: do_register closes over register()'s
                    # lease_needs parameter — assigning to the bare
                    # name here would shadow it and raise
                    # UnboundLocalError on the read above — so the
                    # effective value rides a separate local into
                    # the ToolSpec below.
                    _effective_lease_needs = _adjudicated
                elif self.lease_require_mode == "require":
                    raise ValidationError(
                        f"tool {name!r}: destructive tool must declare lease_needs")
                elif self.lease_require_mode == "warn":
                    # Recorded, not warned per tool: ~70 destructive
                    # tools would each warn at registration (the
                    # 2026-12-10 boot flood). One summary is emitted by
                    # report_lease_needs_summary() at the end of
                    # register_builtins().
                    self._lease_needs_missing[name] = _cap
                    _log.debug(
                        "tool %r is destructive (%s) but declares no lease_needs",
                        name, _cap)
            spec = ToolSpec(
                name=name,
                fn=func,
                # tool metadata reaches the model: sanitize instruction-like
                # sentences (prompt-injection surface), never breaking
                # registration
                description=sanitize_tool_description(
                    name, description or first_line or name),
                capability=capability,
                action_capabilities=dict(action_capabilities or {}),
                parameters=parameters or _infer_parameters(func),
                confirm=confirm,
                kind=kind,
                metadata=_metadata,
                version=version,
                deprecated=deprecated,
                replaced_by=replaced_by,
                title=title,
                annotations=_annotations,
                output_schema=output_schema or {},
                examples=merge_examples(name, examples),
                max_result_chars=(max_result_chars if max_result_chars is not None else _default_max_result_chars()),
                result_protocol=result_protocol,
                cancellation=cancellation,
                lease_needs=_effective_lease_needs,
                effects=effects,
                needs_brain=needs_brain,
            )
            if name in self._tools and self._tools[name].fn is func:
                self._tools[name] = spec
                return func
            if name in self._tools and _override_reason:
                self._record_incident(
                    "override", name, _override_reason,
                    existing=self._fn_identity(self._tools[name].fn),
                    incoming=self._fn_identity(func))
                self._tools[name] = spec
                return func
            if name in self._tools:
                self._record_incident(
                    "duplicate", name, "first registration stands",
                    existing=self._fn_identity(self._tools[name].fn),
                    incoming=self._fn_identity(func))
                # H-11: duplicate tool names must never silently
                # overwrite — last-wins shadowing hid real tools.
                try:
                    record_failure(
                        "tools.registry.duplicate",
                        ValueError(f"duplicate tool name {name!r}"))
                except Exception:  # noqa: BLE001 - ledger down; warning below still fires
                    _log.debug("duplicate-tool ledger record failed",
                               exc_info=True)
                _log.warning(
                    "duplicate tool name %r: first registration stands "
                    "(duplicate_mode=%s)", name, self.duplicate_mode)
                if self.duplicate_mode == "refuse":
                    raise ValidationError(
                        f"duplicate tool name {name!r}")
                # "warn" and "allow" both keep the first
                # registration: replacement requires the explicit
                # override_reason handled above, in every mode.
                return func
            self._tools[name] = spec
            return func

        def do_register(func: Callable[..., Any]) -> Callable[..., Any]:
            # Check-and-set is atomic: the name check, the mutation of
            # self._tools, and the ledger append all happen under the
            # registry RLock, so parallel duplicate registration has
            # exactly one winner and a consistent incident record.
            with self._lock:
                return _register_locked(func)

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
            flag, evidence, deferred = derive_tool_needs_brain(spec, self)
        finally:
            deriving.discard(name)
        if not deferred:
            spec.needs_brain = flag
            self._needs_brain_provenance[name] = ("derived", evidence)
        return flag

    def needs_brain_provenance(self, name: str) -> tuple[str, str]:
        """Where *name*'s needs-brain flag came from: (source, evidence).

        Source is ``declared`` (author stated it at registration),
        ``derived`` (the §4 walker decided, evidence is its chain),
        ``cached`` (a fingerprint-matched disk cache supplied a
        previously derived verdict), or ``undeclared`` (never declared
        and not yet derived — honest unknown, not False).
        """
        spec = self._tools.get(name)
        if spec is None:
            return ("undeclared", "no such tool")
        entry = self._needs_brain_provenance.get(name)
        if entry is not None:
            return entry
        if spec.needs_brain is not None:
            return ("declared", "declared at registration")
        return ("undeclared", "never declared, not yet derived")

    def needs_brain_split(self) -> dict[str, int]:
        """Declared/derived/undeclared counts over the live registry.

        The braindispatch ratchet reads this: declared-True may only
        grow by authors stating the flag, derived-True may only
        shrink as declarations replace derivation, and the total
        needs-brain census never rises on derivation alone. Cached
        verdicts count as derived — the cache only ever stores
        derived flags (see derive_all_needs_brain).
        """
        split = {"declared_true": 0, "declared_false": 0,
                 "derived_true": 0, "derived_false": 0,
                 "undeclared": 0}
        for name, spec in self._tools.items():
            source, _evidence = self.needs_brain_provenance(name)
            if source == "undeclared":
                split["undeclared"] += 1
            elif source == "declared":
                key = "declared_true" if spec.needs_brain \
                    else "declared_false"
                split[key] += 1
            else:
                key = "derived_true" if spec.needs_brain \
                    else "derived_false"
                split[key] += 1
        return split

    def _apply_needs_brain_cache(self) -> dict[str, bool]:
        """Apply stored needs-brain flags when the source-tree fingerprint matches.

        Returns ``{name: flag}`` for the tools the cache covered. Never
        raises — an absent, corrupt, disabled, or stale cache is a miss
        (``{}``), never a failed boot. Tools the cache does not cover
        keep ``needs_brain=None``: they derive lazily on first read
        (:meth:`derived_needs_brain`) instead of paying the full AST
        walk up front. A cold boot used to derive all ~1,000 flags here
        before Devon could say ready (see docs/BOOT_HANG_DIAGNOSIS.md);
        that eager pass is gone — this apply step is the only
        needs-brain work registration does now.
        """
        if getattr(self, "_needs_brain_cache_disabled", False):
            return {}
        cache_path = getattr(self, "_needs_brain_cache_path", None)
        if cache_path is None:
            cache_path = _needs_brain_cache_default_path()
            self._needs_brain_cache_path = cache_path
        stored = _load_needs_brain_cache(cache_path)
        if stored is None:
            return {}
        root = Path(__file__).resolve().parent.parent
        manifest = _derivation_manifest(root, stored.get("manifest"))
        if _derivation_fingerprint(manifest) != stored.get("fingerprint"):
            return {}
        covered: dict[str, bool] = {}
        flags = stored["flags"]
        for name, spec in self._tools.items():
            if spec.needs_brain is not None:
                continue
            entry = flags.get(name)
            if not isinstance(entry, dict):
                continue
            fn = getattr(spec, "fn", None)
            if fn is None:
                continue
            if getattr(fn, "__module__", "") != entry.get("module"):
                continue
            if getattr(fn, "__qualname__", "") != entry.get("qualname"):
                continue
            spec.needs_brain = bool(entry.get("flag"))
            self._needs_brain_provenance[name] = (
                "cached", "fingerprint-matched derivation cache")
            covered[name] = spec.needs_brain
        return covered

    def known_needs_brain(self, name: str) -> bool | None:
        """The needs-brain flag for *name* when already known, else None.

        Never derives: status surfaces and listings use this so
        rendering them cannot trigger the full derivation walk.
        ``None`` means "not derived yet" — honest unknown, not False.
        """
        spec = self._tools.get(name)
        if spec is None:
            return None
        return spec.needs_brain

    def warm_needs_brain_cache(self) -> dict[str, bool]:
        """Derive any uncovered needs-brain flags and save the disk cache.

        The post-boot warm-up (run_chat_bot starts this in a daemon
        thread after ready): a cold boot must not pay the full AST walk
        before Devon is up, but the next boot should find the flags
        cached. When the cache already covers every tool this is a
        no-op; when caching is disabled it returns {} without deriving.
        Never raises.
        """
        try:
            if getattr(self, "_needs_brain_cache_disabled", False):
                return {}
            pending = [n for n, s in self._tools.items()
                       if s.needs_brain is None]
            if not pending:
                return {n: self.derived_needs_brain(n)
                        for n in sorted(self._tools)}
            return self.derive_all_needs_brain()
        except Exception:  # noqa: BLE001 - warm-up must never break the boot
            _log.debug("needs-brain cache warm-up failed", exc_info=True)
            return {}

    def derive_all_needs_brain(self) -> dict[str, bool]:
        """Derive the needs-brain flag for every tool in the registry.

        Runs explicitly (tests, warm-up, ``nm tools``) — NOT at boot:
        registration applies the disk cache only (see
        :meth:`_apply_needs_brain_cache`) and leaves uncovered tools
        to lazy derivation, so a cold boot no longer pays the full
        AST walk before ready. Idempotent: declared or already-derived
        flags are returned untouched. On a cache miss the flags are
        derived as before and the cache is saved for the next boot.
        Cache I/O never raises.
        """
        self._apply_needs_brain_cache()
        pending = [n for n, s in self._tools.items()
                   if s.needs_brain is None]
        result = {name: self.derived_needs_brain(name)
                  for name in sorted(self._tools)}
        if not pending or getattr(self, "_needs_brain_cache_disabled",
                                  False):
            # Warm path: the cache already held everything, or
            # caching is off — nothing new to save.
            return result
        cache_path = getattr(self, "_needs_brain_cache_path", None)
        if cache_path is None:
            cache_path = _needs_brain_cache_default_path()
            self._needs_brain_cache_path = cache_path
        if cache_path is not None:
            try:
                root = Path(__file__).resolve().parent.parent
                stored = _load_needs_brain_cache(cache_path)
                manifest = _derivation_manifest(
                    root, stored.get("manifest") if stored else None)
                fingerprint = _derivation_fingerprint(manifest)
                flags: dict[str, Any] = {}
                for name, spec in self._tools.items():
                    if spec.needs_brain is None:
                        continue
                    if name not in self._needs_brain_provenance:
                        # Declared flags are read from code at every
                        # registration; caching them would re-label an
                        # author declaration as a derived verdict.
                        continue
                    fn = getattr(spec, "fn", None)
                    if fn is None:
                        continue
                    module = getattr(fn, "__module__", "") or ""
                    if not module.startswith("nomorals"):
                        continue
                    flags[name] = {
                        "flag": bool(spec.needs_brain),
                        "module": module,
                        "qualname": getattr(fn, "__qualname__", "") or "",
                    }
                _save_needs_brain_cache(cache_path, fingerprint, flags,
                                        manifest)
            except Exception:  # noqa: BLE001 - cache save never breaks boot
                _log.debug("needs-brain cache save failed",
                           exc_info=True)
        return result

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

    def report_lease_needs_summary(self) -> dict[str, str]:
        """Emit ONE warning for destructive tools without lease_needs.

        Returns the recorded ``{tool: capability}`` map (also covering
        specs adopted wholesale, e.g. the community registry, which
        bypass do_register). Idempotent per registry: the summary is
        emitted once, however many times registration runs.
        """
        if self._lease_summary_reported:
            return dict(self._lease_needs_missing)
        self._lease_summary_reported = True
        missing = dict(self._lease_needs_missing)
        for _name, _spec in self._tools.items():
            if _name in missing or _spec.lease_needs is not None:
                continue
            _cap = str(getattr(_spec, "capability", "") or "")
            if _cap in {"fs.delete", "exec.shell", "exec.code",
                        "exec.install", "db.admin", "sys.shutdown",
                        "social.dm", "social.bulk"}:
                missing[_name] = _cap
        self._lease_needs_missing = missing
        if missing:
            _shown = sorted(missing)[:10]
            _more = len(missing) - len(_shown)
            _log.warning(
                "%d destructive tools declare no lease_needs "
                "(lease fencing is off for them; M-14): %s%s",
                len(missing), ", ".join(_shown),
                f" (+{_more} more)" if _more else "")
        return missing

    def register_builtins(self) -> ToolRegistry:
        """Wire up the standard tool set. Imports are deferred per tool."""
        if self._builtin_registered:
            return self
        _reg_t0 = time.monotonic()

        # Modules that failed to import/register are ledgered as
        # incidents via _record_failed_module() and surfaced through
        # the derived failed_modules() view, `nm tools`, and
        # `nm doctor` — a broken tool must never vanish invisibly.

        # Import and register each tool module SEPARATELY.  A single batched
        # `from . import (…)` made every builtin sink whenever ANY one tool's
        # optional dependency was missing; per-module import + register keeps
        # the rest of the registry alive (the honest degradation is "this
        # tool is unavailable", never "no tools at all").
        import importlib as _importlib

        for _name in (
            "a2a_client", "archive", "attacker", "audio", "browser",
            "braineval",
            "godtier",  # god-tier scorecard studio: completeness census + work queue
            "failure_digest",  # failure-learning studio: ranked evolution targets
            "verification",  # verification studio: verified/unverified capability matrix
            "deep_eval",  # deep eval studio: department quality bars beyond braineval
            "department_learning",  # wave-4: per-department learning ledger + evolution targets
            # wave-5 department surfaces: health/metrics/learning/QA
            "execbox", "compat", "builders_proxy", "exporter",
            "archives", "museum", "organs_bus", "self_improvement",
            "bench",
            # wave-6 department surfaces
            "property_department", "triage_department", "location_department",
            "relay_department", "console_department", "matching_department",
            "family_department", "studio_department", "legal_department",
            "api_department",
            # wave-7 department surfaces
            "codews_department", "preferences_department",
            "learning_department", "power_department",
            "anime_department", "craftlibs_department",
            "marketing_department", "hardware_department",
            # wave-8 department surfaces
            "music_sources_department", "impossible_department",
            "plugins_department", "stream_department",
            "webgames_department", "context_department",
            "community_department", "autonomy_department",
            "scheduler_department", "agency_department",
            # wave-9 department surfaces
            "partner_department", "missions_department",
            "training_department", "learn_department", "research_department",
            "storage_department", "commerce_department", "travel_department",
            "immune_department", "health_department", "triggers_department",
            "mesh_department", "cmdline_department", "profile_runtime_department",
            # wave-10 department surfaces
            "sync_department", "backup_department",
            "system_profile_department", "skills_department",
            "ta_department", "builders_department",
            # wave-11 department surfaces
            "finance_department", "music_department", "audio_department",
            "media_edit_department", "craft_department",
            "cognition_department", "integrations_department",
            "workspace_department", "browser_department",
            # wave-12 department surfaces
            "native_department", "retrieval_surface",
            "careers_surface", "reviews_surface",
            "accounts",
            # wave-13 department surfaces
            "books_department", "assets_department",
            "meta_department", "hub_department",
            # wave-14 department surfaces (C dept tools.py surfaces
            # already ride existing wrappers — not double-registered)
            "tier0_rollback", "museum_failures", "tui",
            "hijack_guard",  # wave-14H owner-sovereignty guard tool
            "backup", "build_app", "captcha", "cloudcam",  # cipher: agents.cipher (superset+vault) registers it; tools.cipher was shadowing it
            "camwall", "facemcap", "facemesh", "code_executor", "compress",
            "connectors", "code_indexer", "code_graph", "codecard",
            "computer", "control",
            "database", "deals", "decoder", "deliver_report",  # decoder_agent: agents.decoder (superset) registers it
            "commerce", "filesend",
            "filesystem", "fleet", "finance", "flight_track", "giftcard", "git", "hashcrack", "imagedb",
            "i18n",  # catalog translations, plurals, formatting rung
            "location",  # consent-gated location primitives
            "travel",  # price watchers, itineraries, visa, airports, clients
            "lint",
            "edit_loop",
            "errorsys",  # system health / error budgets / incident history
            "redteam",  # defensive self-attack suite as a brain tool
            "error_scan",
            "ruff_ratchet", "secret_scan", "landability",  # Wave 8 gates
            "ci_contract",  # thin-caller CI contract checker (was test-only)
            "map", "places", "macros", "mcp_client", "media", "media_edit", "media_gen", "media_director", "media_pipeline", "animato", "shorts", "trendclip", "metadata",
            "board",  # whiteboard organ (Excalidraw/Tldraw)
            "bgremove",  # one-shot background removal (Remove.bg core)
            "shop_design",  # product shots, flyers, promo calendar, photo library (business-operator Devon)
            "music", "studio", "songrecon", "audio_standalone", "media_edit_standalone",
            "visuals_standalone", "voice_standalone",
            "network", "osint", "osint_people", "parsers",
            "prompt_compiler", "llm_control",
            "skill_compiler",
            "proxy", "proxy_rotation", "proxylab", "pytest_runner", "robot",
            "kinect",  # Azure Kinect probe — first-class hardware surface
            "hardware",  # the whole box: Kinect + robots + serial + host (slice 5)
            "mesh",  # device mesh nodes + task queue
            "hub_server",  # device hub server (not the MediaHub)
            "native_kernels",  # C++ kernels + fallback (tool name "native")
            "offline",  # offline queue / sync / capability matrix
            "devon_os",  # L6 kernel, services, health, snapshots (tool "devon_os")
            "host_access",  # host OS: processes, host services, clipboard, notify, volume, brightness, display, settings, camera, mic (tool "host_access")
            "power",  # battery/thermal-aware scheduler (revived)
            "installed_apps",  # installed-app inventory + access (system profile)
            "sandbox_code", "scriptgen",
            "trace_view",
            "sceneintel", "scene_spawn", "scene_project", "directed", "seer", "shell", "show", "vtuber", "side_chats", "smarthome", "system_profile", "ssh_socks", "traindata", "trainruns", "translate", "vision", "visuals", "voice_live", "voicestudio", "web", "weather",
            "faith",  # prayer times computed locally + quran lookup (Wave-1 parity)
            "streaming",  # film/show/drama discovery + lawful sources, provenance-named (Wave-1 parity)
            "temp_comms",  # disposable tempmail inbox + public tempnumber SMS (Wave-1 parity)
            "sports",  # football/cricket live scores, fixtures, tables (Wave-1 parity)
            "card_arena",  # native anime card game: packs/collection/trades/profile (Wave-1 shoob parity)
            "composition",  # deterministic planner over graph declarations, receipts (Wave-1 composition MVP)
            "planetary_observatory",  # Earth-systems: seismic/air/climate/species/sky (universal expansion)
            "route_place_chem",  # routing/places depth + chemistry/constants (universal expansion)
            "partial_parity",  # surface15 + formats13 partial rows, native (Wave-1 partial parity)
            "living_world",  # Wave-4 persistent simulated world: ticks/entities/events/snapshot
            "creativity_chain",  # invention/living generation/conversion/measured novel chains, deterministic local
            "commerce_builder",  # Wave-4 commerce/builder: catalog/cart/checkout-plan/receipt/storefront plan, no real money
            "anticipatory_presence",  # Wave-3 signals/proposals/host consent receipts (never self-authorizes)
            "ocean_food",  # ocean/tides/ephemeris + recipe/nutrition/meal-plan (universal expansion)
            "calendar_query",  # personal Google Calendar brain tool personal_calendar (6b slice 3)
            # places brain door (6b): module already in the list above
            # (map/places/macros line) — not double-registered.
            "personal_query",  # read-only personal_health + personal_finance brain doors over the HTTP composition
            "federated_search",  # federated search + retrieval spine brain tools
            "plain_word",  # universal plain-word intent compiler over registry/graph, surface parity
            "search_everything",  # federated search Devon plain-word surface, provenance per hit
            "scene_kernel",  # world-rendering scene kernel: entities/lighting/camera/physics/render-plan/validate receipts
            "expansion_planner",  # universal expansion planner: originate departments beyond existing, waves/primitives/coverage receipts
            "agent_society",  # agent-society team OS: roster/claim/heartbeat/handover/debate/roles/vote/decision-log/escalate receipts (distinct from team_os)
            "self_evolving_dev",  # gap discovery/experiments/proposals/evaluator/learned memory, manual merge only
            "septorch",  # Septorch WhatsApp economy game: NGN wallet/bank/safe, markets 5x, nuke/insurance/bunker/ICU, land
            "devon_canary",  # Hack-mas judge-sabotage canary: tamper catch, vault self-repair, reexecute, chained receipts + latency
            "hot_patch",  # Devon hot-patch support AI: ticket->diagnose->gate (high-radius never)->test/shadow/canary->live reload no restart->health->promote/auto-rollback->tag user
            "devon_agent",  # Devon herself personal agent: chat, owner memory, daily life, GitHub via Sprites connector, living on Sprite
            "verification_fabric",  # contract/property/fuzz/mutation proof harness over registry tools
            "team_os",  # agent society: claims/heartbeat/roles/debate/merge-train/successor lanes
            "webgames",  # autonomous web-game farming — Life Sim runner (craft-webgames round)
            "webnav",  # non-visual DOM driver (browser-nav slice C)
            "security",
            "wisdom", "social", "whatsapp",
            "services",  # 28 service connectors bridged to the spine
            "integrations",  # integrations index + honest backend state
            "software",  # software alternatives (AlternativeTo catalogue)
            "compute",  # computational answers (WolframAlpha + CAS ladder)
            "breach",  # breach exposure (Pwned Passwords + HIBP watcher)
            "scam",  # general scam assessment (scam_assess over nomorals.scam)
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
            "datasci",  # data-science workspace — pandas load/describe/query/plot, Devon's analysis hands
            "fetch_media",  # paste-link media fetch — video/audio/image/gif over the per-service resolvers (Cobalt core)
            "watchtower",  # outward outage watch — baseline deviation over probes + feeds (Downdetector core)
            "watch_offers",  # streaming availability — title → offers, reconciled (JustWatch core)
            "pagewise",  # page surgery over PDFs — merge/select/rotate/stamp/compress/repair/protect/unlock/archive/scan/sign (Smallpdf + ILovePDF core)
            "documents",  # universal document engine — read/convert/summarize/compare/citations/contract/versions (slice 12)
            "learning",  # free-learning collection — vetted courses/textbooks/audiobooks/ebooks/movies/lessons, live search second (OpenCulture core)
            "optimize",  # image optimisation — codec ladder with measured trials + recommendation (Squoosh core)
            "price_history",  # retail price history — watches, journalled points, drop/stock alerts, chart (CamelCamelCamel core)
            "snapshot",  # page snapshots — rendered DOM + assets + screenshot, hashes as provenance (Archive.ph core)
            "radio",  # live radio stations by place — seeded index, health-checked streams, bounded live samples (Radio.Garden core)
            "focus_mix",  # focus mixes for deep work — MusicForProgramming series + library assembly + focus sessions
            "commitments_standalone",  # obligation layer — ledger + household composition (census #20)
            "decisions_standalone",  # decision journal + RFC + what-if (census #20)
            "focus_standalone",  # focus sessions — start/pause/resume/stop/interrupt/status (census #20)
            "planning_standalone",  # unified planning — graph/route/eta/congestion/whatif/logistics/alerts (census #20)
            "union_catalog",  # union catalogue over many libraries — one record per work, merged with provenance (Anna's Archive core)
            "research",
            "memory",  # spine-native granular memory tools (remember/recall/forget/...)
            "core_surfaces",  # core config truth + context engine + organs meta (read-only)
            "representation",  # "what did you tell X for me?" over the representation ledger
            "group_health",  # churn / growth / topic clusters for WhatsApp group health
            "fedban",  # federation ban status: per-group enforcement state, auto-fed state (slice 3)
            "group_cleanup",  # Telegram member cleanup: scan / rmdeleted / rminactive
            "group_heist",  # crew heists, solo bank robbery, bunkers (§5b heists)
            "photo_editor",  # Studio photo editor — PSD documents, ladder edits, Studio page (PhotoCraft port)
            "artist",  # artist IDE — scene-before-generation over her own image/video rungs (ArtCraft port)
            "recruitment",  # per-vacancy recruitment jobs + tiering + /status board (B42)
            "studio_extensions",  # Studio extensions — themes, plug-ins, resource packs (craft-extensions port)
            "ticket_relay",  # Discord tickets ↔ GitHub issues (ticket-relay port)
            "sync",  # multi-device replication + __sync_tick__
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
            "craft",  # the craft cooperative board + run (compose, mission, open contracts) — craft-webgames round
            "builders",  # scaffold-template pipeline (build_app already covers AppBuilder) — craft-webgames round
            "codews",  # the CodeWorkspace object: status/branches/commit/patch/test/build — craft-webgames round
            "craftfonts",  # reusable OFL fonts for the Crafting Apps — craft-fonts catalog (default / Latin / Simplified Chinese tables), checkout loading, install into the font store, embed bundles (Craft-Fonts port)
            "inddutils",  # InDesign (.indd) to IDML conversion with measured fidelity — binary container, database, object cursor, document model, IDML writer, paired-file differ with value coverage % as headline (Indd-Utils port)
            "mocap",  # cross-engine mocap state — one shared store every engine reads/writes (ownership, staleness flags, subscriber polls), engine router, BVH read/write for game engines, Kinect bridge (artcraftx cross-engine pattern, pattern only)
            "workspace",
            "trading",
            "ta",  # TA brain tools: backtest/indicators/risk/lessons/meta/evidence/status
            "anime",  # anime/manga lookup over AniList + MAL (anime organ)
            "characters",
            "shows",  # podcast/radio shows — composer + store + scheduler (shows organ, not the media show)
            "publicface",  # owner-approved publishing gate
            "pulses",  # pulse timezone anchor — confirm/drift/adopt
            "stream",  # live SSE stream — status/dashboard/events/watch
            "games",
            "economy",  # game + group economy/shop/quests/gems (dead-things revival C-1)
            "gameplayer",
            "goalclass",  # user goal classes (careers/finance/...) — L4, over goals
            "autonomy", "registry_inspect",  # Devon inspects her own registry/policy
            "scheduling",  # Devon schedules/inspects her own jobs + reminders
            "impossible",  # Impossible-class reader: brain-wieldable digest/Library/physics
            "learn",  # tutoring + mock exams + flashcards + mastery + WAEC/JAMB + genetics (learn/chat control)
            "legacy",  # digital will — show/create/seal/reveal/checkin/watch (legacy/control)
            "helpdesk",  # help + tools_list: the core tools the ranked listing promises
            "plugin_control",  # plugin system brain tool (plugins.bridge)
            "skill_package",  # executable skill packages (skills.service)
            "models_provision",  # Devon provisions herself
            "health_standalone",  # health organ brain tool (census #15)
            "household_standalone",  # shared household layer, owner-context
            "identity_standalone",  # iddocs brain tool + expiry tick
            "life_standalone",  # life archive brain tool
            "people_standalone",  # people spine brain tool
            "preferences_standalone",  # learned taste brain tool
            "profile_standalone",  # switchable per-person profile (Track B)
            "agent_society",  # agent-society team OS: roster/claim/heartbeat/handover/debate/roles/vote/decision-log/escalate receipts (distinct from team_os)
            "self_evolving_dev",  # gap discovery/experiments/proposals/evaluator/learned memory, manual merge only
            "code_review",  # deterministic reviewer port: selection/grouping/rules/anchoring receipts, measured before gating
            "composition",  # deterministic planner over graph declarations, receipts (Wave-1 composition MVP)
            "parity_missing",  # pakidev missing slices: url plans/snapinfo/fdroid/shoob-native (live-list recovery)
            "parity_probes",  # quality/reliability/speed parity probes (Wave-1)
            "expansion_planner",  # universal expansion planner: originate departments beyond existing, waves/primitives/coverage receipts
            "memory_recall",  # funes memory port: supersession graph, scope, recall receipts
            "scene_kernel",  # world-rendering scene kernel: entities/lighting/camera/physics/render-plan/validate receipts
            "space_observatory",  # ISS/launches/NEO/space-weather/exoplanets (universal expansion)
            "universal_devon",  # Universal God Devon verification: tool-birth/coverage/ultra-light/critical-thinker receipts
            "plain_word_census",  # declared-vs-reachable plain-word census over registry/graph
            "world_render",  # world-rendering kernel: scene/physics/material/light/camera contracts, deterministic JSON/ASCII/SVG renders
            # the agent bridge registers last: agent modules own the real
            # implementations. Duplicate registration is first-wins, so
            # ordering alone would let a thin tools/ wrapper shadow the
            # agent implementation — the bridge therefore registers
            # through an override proxy (tools/agents.py) that replaces
            # an existing same-name wrapper with a ledgered
            # override_reason. No overlap exists today (the measurement
            # gate pins incidents empty); a future overlap surfaces as
            # an override incident instead of silently shadowing.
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
                self._record_failed_module(
                    _name, f"{type(exc).__name__}: {exc}")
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
            self._record_failed_module(
                "books", f"{type(exc).__name__}: {exc}")
        # The multi-language code runner (nomorals/execbox.py) is an
        # out-of-package module like books: loaded by dotted name so
        # the registry never statically imports it. Its register()
        # attaches the single `run_code` tool — without this load the
        # tool was dead (nothing ever called execbox.register), which
        # broke `nm exec` and dev_answer's run_code call.
        try:
            _execbox = _importlib.import_module("nomorals.execbox")
            _execbox.register(self)
        except Exception as exc:  # noqa: BLE001
            _log.warning("tool module 'execbox' failed to register: "
                         "%s: %s", type(exc).__name__, exc)
            self._record_failed_module(
                "execbox", f"{type(exc).__name__}: {exc}")
        # Triggers + saved-search organs (L5): Devon's automations
        # and persistent match alerts as brain tools, dotted-name
        # loaded like books for the same layering reason.
        for _organ in ("nomorals.triggers.tools",
                       "nomorals.triggers.saved_search"):
            try:
                _importlib.import_module(_organ).register(self)
            except Exception as exc:  # noqa: BLE001
                _log.warning("tool module %r failed to register: %s: %s",
                             _organ, type(exc).__name__, exc)
                self._record_failed_module(
                    _organ, f"{type(exc).__name__}: {exc}")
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
            self._record_failed_module(
                "archives", f"{type(exc).__name__}: {exc}")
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
            self._record_failed_module(
                "files", f"{type(exc).__name__}: {exc}")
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
            self._record_failed_module(
                "matching", f"{type(exc).__name__}: {exc}")
        # Per-module import+register: one media module failing to
        # import must not deregister its siblings (the old single
        # try-block meant one bad import killed all 17).
        for _mod_name in (
                "nomorals.media",  # media_hub orchestrator (was dead)
                "nomorals.media.music", "nomorals.media.playback",
                "nomorals.media.library", "nomorals.media.video",
                "nomorals.media.ace_step", "nomorals.media.vocals",
                "nomorals.media.distribute",
                "nomorals.media.musicgen_chain",
                "nomorals.media.global_rhythm",
                "nomorals.media.explore.tool",
                "nomorals.media.sonic_bible",
                "nomorals.media.music_critique",
                "nomorals.media.lora_global",
                "nomorals.media.trellis", "nomorals.media.unirig",
                "nomorals.media.blender_live",
                "nomorals.media.tonal_g2p",
                # Previously defined-but-never-registered (dead tools):
                "nomorals.media.afrobeats",
                "nomorals.media.deliverables",
                "nomorals.media.model_license",
                "nomorals.media.taste_model",
                # Slice 11: motion_studio's direct brain tool (the
                # media-standalone round left the studio unwired).
                "nomorals.media.motion_studio",
        ):
            try:
                _mod = _importlib.import_module(_mod_name)
                _mod.register(self)
            except Exception as exc:  # noqa: BLE001 — module-level opt-out
                _log.warning("media tool module %r failed to register: %s: %s",
                             _mod_name, type(exc).__name__, exc)
                self._record_failed_module(
                    _mod_name, f"{type(exc).__name__}: {exc}")
        # Legal (nomorals/legal/) is the same shape as matching — an
        # out-of-package organ loaded by dotted name. Its register()
        # attaches the `legal` brain tool (contract / portfolio /
        # regulatory / aid / research / citations / status / caps
        # over the /legal controls) plus the two routine tick tools
        # the daily legal jobs fire.
        # Travel's white-label clients + group trips (nomorals/travel/)
        # are the same shape as books/archives/files/matching — an
        # out-of-package organ loaded by dotted name so the registry
        # (L4) never statically imports it (L5).  Both register()
        # functions existed but were never loaded: the travelclient
        # tool was dead (and would have crashed on load — it passed
        # a Capability() instance and a `capabilities=` kwarg the
        # registry never accepted), and the gtrip tool was a stub
        # that called control_gtrip with no chat, which refuses
        # everything outside a group.  Both are fixed and loaded
        # here: travelclient covers every verb its description
        # promises; gtrip takes group=<platform:chat_id>.
        for _travel_mod in ("nomorals.travel.whitelabel",
                            "nomorals.travel.groups"):
            try:
                _mod = _importlib.import_module(_travel_mod)
                _mod.register(self)
            except Exception as exc:  # noqa: BLE001
                _log.warning("tool module %r failed to register: %s: %s",
                             _travel_mod, type(exc).__name__, exc)
                self._record_failed_module(
                    _travel_mod, f"{type(exc).__name__}: {exc}")
        try:
            _legal = _importlib.import_module("nomorals.legal.tools")
            _legal.register(self)
        except Exception as exc:  # noqa: BLE001
            _log.warning("tool module 'legal' failed to register: %s: %s",
                         type(exc).__name__, exc)
            self._record_failed_module(
                "legal", f"{type(exc).__name__}: {exc}")

        # Marketing + property (census #14): same out-of-package shape.
        # marketing.register attaches the `marketing` brain tool plus the
        # three __marketing_*_tick__ handlers its boot jobs dispatch to;
        # property.register attaches the `property` tool (scamcheck /
        # passport / truecost / value / valuepick / status) Devon could
        # not run herself before (legacy per-module hooks were rejected
        # by this registry and never called).
        for _mod_name in ("marketing", "property"):
            try:
                _mod = _importlib.import_module(f"nomorals.{_mod_name}.tools")
                _mod.register(self)
            except Exception as exc:  # noqa: BLE001
                _log.warning("tool module %r failed to register: %s: %s",
                             _mod_name, type(exc).__name__, exc)
                self._record_failed_module(
                    _mod_name, f"{type(exc).__name__}: {exc}")

        # The universal music system (nomorals.music): search, download,
        # variants, lyrics, lyric video — one register() over the whole
        # package, same deferred-import shape as the media block above.
        try:
            from ..music import tools as _music_tools
            try:
                _music_tools.register(self)
            except Exception as exc:  # noqa: BLE001 — module-level opt-out
                _log.warning("music tool module failed to register: %s: %s",
                             type(exc).__name__, exc)
                self._record_failed_module(
                    "nomorals.music.tools", f"{type(exc).__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            _log.warning("music tool package failed to import: %s: %s",
                         type(exc).__name__, exc)
            self._record_failed_module(
                "music", f"{type(exc).__name__}: {exc}")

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
                if _name in self._tools:
                    self._record_incident(
                        "adoption-skip", _name,
                        "main registry already carries name",
                        existing=self._fn_identity(self._tools[_name].fn),
                        incoming=self._fn_identity(_spec.fn))
                else:
                    self._tools[_name] = _spec
        except Exception as exc:  # noqa: BLE001 — community tools never sink builtins
            _log.warning("community tool registry failed to build: %s: %s",
                         type(exc).__name__, exc)
            self._record_failed_module(
                "community", f"{type(exc).__name__}: {exc}",
                kind="community-skip")

        try:
            self._load_custom_tools()
        except Exception as exc:  # noqa: BLE001 — a bad custom tool never sinks builtins
            _log.warning("custom tool loading failed: %s: %s",
                         type(exc).__name__, exc)
            self._record_failed_module(
                "custom", f"{type(exc).__name__}: {exc}",
                kind="custom-collision")

        # Discovery tools the brain is TOLD to use (ranked-listing core
        # set, footer, unknown-tool error) — they did not exist.
        self._register_discovery_tools()

        # Brain seam: apply the stored needs-brain flags when the
        # disk cache matches the live tree — and ONLY that. The full
        # derivation walk used to run here, eagerly, for every tool
        # (~1,000 AST walks, ~70% of cold-boot CPU), and a cold boot
        # sat silent at "config loaded" for minutes. Uncovered tools
        # now derive lazily on first brain use (derived_needs_brain),
        # and the post-boot warm-up (warm_needs_brain_cache, started
        # by run_chat_bot after ready) fills the cache for next boot.
        # Never raises: a derivation failure leaves the flag undeclared
        # for lazy derivation on first read.
        try:
            _covered = self._apply_needs_brain_cache()
        except Exception as exc:  # noqa: BLE001 - registry must never sink on derivation
            _log.warning("needs-brain cache apply failed: %s: %s",
                         type(exc).__name__, exc)
            _covered = {}
        _deferred = sum(1 for s in self._tools.values()
                        if s.needs_brain is None)
        _log.info("tool registry ready: %d tools (%d failed modules), "
                  "needs-brain flags %d cached / %d deferred to first "
                  "use, %.1fs",
                  len(self._tools), len(self.failed_modules()),
                  len(_covered), _deferred,
                  time.monotonic() - _reg_t0)

        # One summary line for the destructive tools without
        # lease_needs, instead of one warning per tool at registration.
        self.report_lease_needs_summary()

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
                self._record_failed_module(
                    f"custom.{info.name}",
                    f"{type(exc).__name__}: {exc}")


    def catalog(self, query: str = "", *, limit: int = 0) -> list[dict[str, Any]]:
        """Searchable tool catalog: name, capability, one-line description.

        ``limit=0`` is unlimited. Query matches name/capability/description.
        """
        needle = (query or "").strip().lower()
        out = []
        for name in sorted(self._tools):
            spec = self._tools[name]
            if needle and needle not in (
                    f"{name} {spec.capability} {spec.description}").lower():
                continue
            out.append({"name": name, "capability": spec.capability,
                        "description": (spec.description or "").split("\n")[0][:200]})
            if limit and len(out) >= limit:
                break
        return out

    def _register_discovery_tools(self) -> None:
        if "tools_list" not in self._tools:
            @self.register(
                "tools_list",
                description=("List/search every tool you can call. "
                             "query filters by name/capability/description; "
                             "limit=0 means all. Use before guessing a tool name."),
                capability="fs.read",
                parameters={
                    "query": {"type": "string", "description": "filter text (empty = all)"},
                    "limit": {"type": "integer", "description": "max rows, 0 = unlimited"},
                },
            )
            def tools_list(query: str = "", limit: int = 0) -> dict[str, Any]:
                rows = self.catalog(query, limit=limit)
                return {"count": len(rows), "tools": rows}

        if "help" not in self._tools:
            @self.register(
                "help",
                description=("Help: with no topic, how to discover tools; "
                             "with a tool name, its full schema/description."),
                capability="fs.read",
                parameters={
                    "topic": {"type": "string",
                              "description": "tool name, or empty for discovery help"},
                },
            )
            def help_tool(topic: str = "") -> dict[str, Any]:
                topic = (topic or "").strip()
                if not topic:
                    return {"tools": len(self._tools),
                            "discover": "tools_list(query=...) searches the catalog; "
                                        "help(topic=<tool>) shows one tool in full."}
                spec = self._tools.get(topic)
                if spec is None:
                    near = [r["name"] for r in self.catalog(topic, limit=10)]
                    return {"error": f"no tool named {topic!r}", "near": near}
                return {"tool": spec.schema()}

    def record_failed_module(self, module: str, error: str) -> None:
        """Record one module-load failure from a composing loader.

        The public door for loaders that live outside this module
        (``tools.agents.register``): the failure lands in the same
        incidents ledger ``register_builtins`` writes, so
        ``failed_modules()`` / ``_failed_modules`` / ``nm doctor``
        all see it. Before this existed, agents appended to a
        ``_failed_modules`` list attribute the ledger refactor had
        removed — ``getattr`` returned ``None`` and every agent
        module failure silently vanished from the registry surface.
        """
        self._record_failed_module(str(module), str(error))

    @property
    def _failed_modules(self) -> list[dict[str, str]]:
        """Legacy list view of :meth:`failed_modules`.

        The incidents ledger replaced the old parallel list; this
        property keeps every reader of the old attribute (tests,
        composing loaders) reading the one derived view instead of
        raising ``AttributeError`` or drifting from the ledger.
        Assignment records the assigned entries into the ledger
        (assigning ``[]`` is a no-op: the ledger is append-only,
        and a fresh registry already reads empty).
        """
        return self.failed_modules()

    @_failed_modules.setter
    def _failed_modules(self, entries: Any) -> None:
        for entry in entries or []:
            if isinstance(entry, dict):
                self._record_failed_module(
                    str(entry.get("module") or "unknown"),
                    str(entry.get("error") or "failed to register"))

    def failed_modules(self) -> list[dict[str, str]]:
        """Modules that failed to register during ``register_builtins()``.

        Each entry is ``{"module": name, "error": "ExcType: message"}``.
        Empty when everything registered cleanly.  Surfaced by `nm tools`
        and `nm doctor` so a broken tool never vanishes invisibly.

        Derived from the incidents ledger (failure kinds only, in
        first-occurrence order): the ledger is the single record, so
        this legacy view can neither drift from it nor double-count a
        failure that was also ledgered as an incident. A module that
        fails the same way repeatedly appears once; its occurrence
        count lives on the incident.
        """
        return [
            {"module": incident.name, "error": incident.reason}
            for incident in self._ledger.snapshot()
            if incident.kind in FAILURE_KINDS
        ]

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
            if capabilities is not None and spec.capability \
                    and spec.capability != "none" \
                    and not capabilities.grants(spec.capability):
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
            # Slice 43: capability "none" is public — schemas(),
            # the call gate and explain_call all exempt it, and
            # this listing must agree, or a public tool reads as
            # "rejected unless authority" to a caller with no
            # grants. Only a real capability can reject here.
            elif (spec.capability and spec.capability != "none"
                    and capabilities is not None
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
                                thread_name_prefix="tool-health", work_kind="unknown") as pool:  # arbitrary tool probes
            results = list(pool.map(self.check_health, names))
        return {name: entry for name, entry in zip(names, results, strict=False)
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

    # ── routine / system-actor grants ────────────────────────────────────
    def _resolve_grant(self, capabilities: CapabilitySet | None) -> CapabilitySet:
        """The one grant resolution every dispatch path shares.

        Explicit ``capabilities`` always win. Otherwise
        ``default_grant_mode`` decides: "context" (default) uses the
        registry context's own grant — the owner context Devon runs
        under carries ``CapabilitySet.all()`` (AgentContext's default),
        a narrowed child context exactly its narrowed grant, and a
        bare registry / context with no capabilities stays
        deny-closed at none(); "all" is the legacy opt-in; "explicit"
        the constructor-configured default; "none" deny-closed always.
        The actor *label* never mints a grant by itself — authority
        lives in the context/capabilities, so a caller cannot widen
        itself by passing actor="owner". ``_call_inner`` (after nested
        inheritance) and ``explain_call`` both resolve here, so the
        simulator can never report a denial the real call would not
        make (wave 16: explain_call hardcoded none() and disagreed
        with the owner-context call path).
        """
        if capabilities is not None:
            return capabilities
        if self.default_grant_mode == "all":
            return CapabilitySet.all()
        if self.default_grant_mode == "explicit":
            return self._default_capabilities
        if self.default_grant_mode == "context":
            ctx_caps = (getattr(self.context, "capabilities", None)
                        if self.context is not None else None)
            return (ctx_caps if isinstance(ctx_caps, CapabilitySet)
                    else CapabilitySet.none())
        return CapabilitySet.none()

    def _policy_or_ephemeral(self) -> Any:
        policy = getattr(self.context, "policy", None) if self.context else None
        if policy is not None:
            return policy
        from ..core.policy import Policy

        return Policy(audit_mode="memory",
                      routine_confirm_mode=self.routine_confirm_mode,
                      routine_allowlist=self.routine_allowlist)

    @staticmethod
    def _path_args(kwargs: dict[str, Any]) -> list[str]:
        out = []
        for key, value in (kwargs or {}).items():
            if isinstance(value, str) and value and any(
                    tok in key.lower() for tok in
                    ("path", "file", "dir", "folder", "target")):
                out.append(value)
        return out

    def routine_grant_for(self, job: str, tool: str, *,
                          args: dict[str, Any] | None = None,
                          mode: str | None = None,
                          path_scope: Any = (),
                          ttl_s: float | None = None,
                          max_uses: int | None = None,
                          ) -> tuple[Any, str | None, str]:
        """Build the routine authority for one system-actor firing.

        Returns ``(routine_grant, confirmation_token, effective_mode)``.
        In ``token`` mode the token is a policy-issued, single-use,
        args-bound confirmation minted for this firing; in every other
        mode the grant itself is the authority and the token is None.
        ``mode`` is the per-job override (payload ``routine_mode``);
        None uses the registry's configured mode. TTL / max-uses are
        None = unlimited unless the job/policy sets them.
        """
        spec = self._tools.get(tool)
        capability = (spec.capability_for(args)
                      if spec is not None else "")
        effective = str(mode or self.routine_confirm_mode).strip().lower()
        if effective not in self.ROUTINE_CONFIRM_MODES:
            effective = self.routine_confirm_mode
        policy = self._policy_or_ephemeral()
        grant = policy.mint_routine_grant(
            job=job, tool=tool, capability=capability,
            path_scope=tuple(path_scope or ()), ttl_s=ttl_s,
            max_uses=max_uses)
        token = None
        if effective == "token" and capability:
            from ..core.oversight import args_digest

            token = policy.mint_job_token(
                capability, args_digest=args_digest(args or {}))
        return grant, token, effective

    def _routine_peek(self, spec: ToolSpec, kwargs: dict[str, Any],
                      routine_grant: Any, *,
                      mode: str | None = None) -> tuple[bool, str, str]:
        """Dry-run routine verdict (no use consumed; policy.check is
        the single consuming evaluation)."""
        if routine_grant is None:
            return False, (mode or self.routine_confirm_mode), ""
        from ..core.oversight import is_oversight_target

        policy = self._policy_or_ephemeral()
        ctx = {
            "tool": spec.name,
            "routine_mode": mode or self.routine_confirm_mode,
            "routine_allowlist": self.routine_allowlist,
            "paths": self._path_args(kwargs),
            "oversight": is_oversight_target(
                spec.name, spec.capability_for(kwargs), kwargs),
            "spec_confirm": bool(spec.confirm),
        }
        return policy._routine_exemption(
            spec.capability_for(kwargs), ctx, routine_grant, dry_run=True)

    # ── dispatch ─────────────────────────────────────────────────────────────
    def _call_inner(
        self,
        name: str,
        /,
        *args: Any,
        actor: str = "system",
        capabilities: CapabilitySet | None = None,
        confirmation: str | None = None,
        routine_grant: Any = None,
        routine_mode: str | None = None,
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
        # Per-action narrowing: every gate below (confirm, policy,
        # grant, audit) judges THIS call's capability, not the
        # tool's maximum — read actions of a write tool run under a
        # read grant; write actions still demand the write grant.
        eff_cap = spec.capability_for(kwargs)
        if spec.deprecated and name not in self._deprecated_warned:
            with self._lock:
                self._deprecated_warned.add(name)
            _log.warning(
                "tool %r is deprecated%s", name,
                f"; use {spec.replaced_by!r} instead" if spec.replaced_by
                else "")

        started = time.perf_counter()
        # Nested-call grant inheritance: a tool body calling back in
        # with no explicit capabilities inherits its caller's grant +
        # actor + routine grant (mode "inherit", default) — never wider
        # than the caller. "none" restores the old deny-closed drop;
        # "all" is the explicit unlimited opt-in.
        _frames = _CALL_FRAMES.get()
        _parent = _frames[-1] if _frames else None
        if _parent is not None and self.nested_grant_mode != "none":
            if capabilities is None:
                capabilities = (CapabilitySet.all()
                                if self.nested_grant_mode == "all"
                                else _parent.get("grant"))
            if actor == "system" and _parent.get("actor"):
                actor = str(_parent["actor"])
            if routine_grant is None:
                routine_grant = _parent.get("routine_grant")
        # CR-7: grant resolution is _resolve_grant (shared with
        # explain_call) — capabilities=None means the context's own
        # grant, so Devon under the owner context is never denied
        # herself, while a bare registry stays deny-closed. Nested
        # inheritance above runs first (unchanged).
        grant = self._resolve_grant(capabilities)
        policy = getattr(self.context, "policy", None) if self.context else None
        # M-14: health is enforced, not advisory (health_mode:
        # refuse/warn/off). A tool whose last health record is "down"
        # is refused with a typed Err by default.
        if self.health_mode != "off":
            _health = self._health.get(name)
            if _health is not None and getattr(_health, "status", "") == "down":
                _msg = f"tool {name!r} is down (health: {_health.last_error or 'probe failing'}); refusing to call it"
                if self.health_mode == "refuse":
                    self._audit(name, actor, eff_cap, "deny", kwargs, 0.0, error=_msg)
                    self._bump_stats(denied=1)
                    return Err(ToolError(_msg, code="tool.health_down"))
                _log.warning("%s; proceeding (health_mode=warn)", _msg)
        # CR-11: spec.confirm is enforced regardless of capability
        # (confirm_mode: enforce/policy-only/off). A "biometric" spec
        # needs a token minted through the biometric path — tokens are
        # capability+args bound (see Policy._consume_confirmation);
        # request_approval() is the biometric minting entry point.
        if spec.confirm and self.confirm_mode == "enforce":
            from ..core.oversight import args_digest as _args_digest
            from ..core.policy import Capability as _Cap2
            _digest = _args_digest(kwargs)
            _routine_ok, _routine_mode, _routine_reason = \
                self._routine_peek(spec, kwargs, routine_grant,
                                   mode=routine_mode)
            _ok_token = False
            if policy is not None and eff_cap in _Cap2.CONFIRMABLE:
                # Policy.check above already consumed (and validated) the
                # token for CONFIRMABLE capabilities — consuming it again
                # would falsely deny a valid single-use token. The
                # spec.confirm gate matters exactly for the other
                # capabilities, where the policy would not have asked.
                _ok_token = True
            elif policy is not None:
                _ok_token = policy._consume_confirmation(
                    confirmation or "", eff_cap,
                    args_digest=_digest)
            elif confirmation:
                # No policy to validate against: a presented token cannot
                # be verified, so fail closed (deny) rather than trusting
                # an unverifiable string.
                _ok_token = False
            if not _ok_token and _routine_ok:
                _ok_token = True
            if not _ok_token:
                _msg = (f"tool {name!r} requires a valid confirmation token"
                        + (" (biometric)" if spec.confirm == "biometric" else "")
                        + " before it may run"
                        + (f" ({_routine_reason})" if _routine_reason else ""))
                self._audit(name, actor, eff_cap, "deny", kwargs, 0.0, error=_msg)
                self._bump_stats(denied=1)
                return Err(CapabilityDenied(_msg, capability=eff_cap, actor=actor))
        elif spec.confirm and self.confirm_mode == "off":
            _log.warning("tool %r has confirm=%r but confirm_mode=off; running without confirmation", name, spec.confirm)

        if self.enforce and (not eff_cap
                             or eff_cap == "none"):
            # Deny-closed for capability-less tools (profile-runtime
            # Track B, item 8): the grant checks below only fire
            # when a real capability is declared, so a tool with an
            # empty / "none" capability used to run ungated for ANY
            # actor — including the scheduler's none() grant and an
            # outsider's narrowed grant. Only the audited public
            # allowlist runs grant-free; everything else is denied
            # with a named reason (add it to
            # PUBLIC_CAPABILITYLESS_ALLOWLIST with its audit reason,
            # or declare a real capability).
            _action_public = (
                eff_cap == "none" and bool(spec.action_capabilities)
                and str(kwargs.get("action") or "").strip().lower()
                in spec.action_capabilities)
            if name not in PUBLIC_CAPABILITYLESS_ALLOWLIST \
                    and not _action_public:
                self._audit(name, actor, eff_cap, "deny", kwargs,
                            0.0, error="capability-less tool not allowlisted")
                self._bump_stats(denied=1)
                return Err(CapabilityDenied(
                    f"tool {name!r} declares no capability and is not "
                    f"on the public allowlist — declare a real "
                    f"capability or add it to "
                    f"PUBLIC_CAPABILITYLESS_ALLOWLIST with its reason",
                    capability=eff_cap, actor=actor))
        if self.enforce and eff_cap and eff_cap != "none" and policy is not None:
            # Argument-bound enforcement: the policy sees the exact
            # arguments, not just the capability string, so a
            # confirmation for one target cannot be redirected to
            # another, and writes to the oversight machinery itself
            # (policy / social gate / audit / vault) require a token
            # bound to those exact arguments. See core/oversight.py.
            from ..core.oversight import args_digest, is_oversight_target

            digest = args_digest(kwargs)
            decision = policy.check(
                eff_cap, actor=actor, grant=grant,
                confirmation=confirmation,
                routine_grant=routine_grant,
                context={
                    "tool": name,
                    "args_digest": digest,
                    "oversight": is_oversight_target(
                        name, eff_cap, kwargs),
                    "routine_mode": routine_mode or self.routine_confirm_mode,
                    "routine_allowlist": self.routine_allowlist,
                    "paths": self._path_args(kwargs),
                    "spec_confirm": bool(spec.confirm),
                    "parent_tool": (_parent or {}).get("tool", ""),
                    "call_depth": len(_frames),
                },
            )
            if not decision.allowed:
                self._audit(name, actor, eff_cap, "deny", kwargs, 0.0, error=decision.reason)
                self._bump_stats(denied=1)
                return Err(CapabilityDenied(decision.reason, capability=eff_cap, actor=actor))
        elif self.enforce and eff_cap and eff_cap != "none" and not grant.grants(eff_cap):
            self._audit(name, actor, eff_cap, "deny", kwargs, 0.0, error="not granted")
            self._bump_stats(denied=1)
            return Err(
                CapabilityDenied(
                    f"actor {actor!r} lacks {eff_cap!r}",
                    capability=eff_cap, actor=actor,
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
            self._audit(name, actor, eff_cap, "deny", kwargs,
                        0.0, error=contention)
            self._bump_stats(denied=1)
            return Err(ToolError(contention))
        _frame_token = _CALL_FRAMES.set(_frames + ({
            "tool": name, "actor": actor, "grant": grant,
            "routine_grant": routine_grant, "depth": len(_frames),
        },))
        try:
            try:
                result = self._invoke_tool_fn(spec, name, actor, kwargs)
            except Exception as exc:  # noqa: BLE001 - tool failures are results
                elapsed = time.perf_counter() - started
                error = classify(exc)
                self._audit(name, actor, eff_cap, "allow", kwargs, elapsed, error=error.message)
                self._bump_stats(errors=1, calls=1, seconds=elapsed)
                _log.debug("tool %s failed: %s", name, error.message)
                self._record_failure_ledger(name, error.message, str(exc))
                return Err(error)

            elapsed = time.perf_counter() - started
            outcome = self._translate_result(spec, result)
            if outcome.ok:
                self._audit(name, actor, eff_cap, "allow", kwargs,
                            elapsed, ok=True)
                self._bump_stats(calls=1, seconds=elapsed)
            else:
                # A domain failure reported in-band (typed result or the
                # legacy dict protocol) is a failure for events, stats,
                # and the failure ledger exactly like a raised one — F08:
                # it must not flow down the successful-call path.
                error = outcome.error
                self._audit(name, actor, eff_cap, "allow", kwargs,
                            elapsed, error=error.message)
                self._bump_stats(errors=1, calls=1, seconds=elapsed)
                _log.debug("tool %s reported failure: %s", name, error.message)
                self._record_failure_ledger(name, error.message, error.message)
            return outcome
        finally:
            _CALL_FRAMES.reset(_frame_token)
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
                # M-14: lease_mode fail_closed (default) refuses a call
                # that declares lease_needs when the lease store is
                # unavailable; fail_open (legacy) proceeds, recorded.
                if self.lease_mode == "fail_closed":
                    return [], (
                        f"tool {spec.name!r} declares lease_needs "
                        f"{list(spec.lease_needs)} but no lease store is "
                        "available — refusing to run unfenced")
                record_failure(
                    "tools.registry.ToolRegistry._acquire_declared_leases",
                    RuntimeError("lease store unavailable; proceeding unfenced (lease_mode=fail_open)"))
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
        except Exception as exc:  # noqa: BLE001 - fail closed by default, recorded
            record_failure(
                "tools.registry.ToolRegistry._acquire_declared_leases",
                exc)
            if self.lease_mode == "fail_closed":
                return [], (
                    f"tool {spec.name!r} lease acquisition failed "
                    f"({exc}); refusing to run unfenced")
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
        """Join dispatch success and domain success (F08, as amended
        by CR-10).

        A tool returning an :class:`OpResult` states its domain
        outcome in the type: ``success`` → ``Ok(value)``;
        ``partial`` → ``Err`` with code ``tool.result_partial``
        (partial is NOT success — never Ok, never memoized as a
        terminal success); ``failed`` / ``uncertain`` → typed
        ``Err``. A dict carrying an ``ok`` key speaks the legacy
        dict protocol BY DEFAULT and its ``{"ok": False, ...}``
        becomes a typed error here instead of a wrapped success;
        ``result_protocol="dict_ok"`` declares that explicitly (now
        redundant but kept) and ``result_protocol="raw"`` is the
        only opt-out — only a ``raw`` tool's dict passes through
        untouched as data.
        """
        if isinstance(result, OpResult):
            if result.status == "success":
                return Ok(_maybe_truncate(result.value,
                                          spec.max_result_chars))
            if result.status == "partial":
                # CR-10: partial is NOT success — Err/uncertain, never
                # Ok, never memoised as a terminal success.
                return Err(ToolError(
                    result.error or "the operation only partially completed",
                    code="tool.result_partial", retryable=bool(result.retryable)))
            if result.status == "uncertain":
                return Err(ToolError(
                    result.error or "the operation's outcome is uncertain",
                    code="tool.result_uncertain", retryable=False))
            return Err(ToolError(
                result.error or "the tool reported failure",
                retryable=bool(result.retryable)))
        # CR-10: dict_ok is the default for a dict carrying an "ok"
        # key (result_protocol="dict_ok" is now redundant but kept);
        # result_protocol="raw" opts a tool out explicitly.
        if (spec.result_protocol != "raw" and isinstance(result, dict)
                and result.get("ok") is False):
            # Wave 28: carry the domain refusal reason — tools
            # that speak {"ok": False, "reason": ...} (niche
            # adopt/dismiss) lost it to the generic line.
            return Err(ToolError(
                str(result.get("error") or result.get("reason")
                    or result.get("text")
                    or "the tool reported failure"),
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
            # Dual-write: SQL consumers (FailureAnalyzer, skill
            # evolution, usefulness recurrence) query the failures
            # table directly, while seam consumers read the rowstore.
            # Writing only one side made real failures invisible to
            # the other (wave-11 spine fix; same id both sides).
            _row = {"id": f"tool-{int(time.time_ns())}",
                    "source": "tool", "summary": summary,
                    "error": error,
                    "family": self._failure_family(detail or message),
                    "lesson": "", "ts": time.time(),
                    "fingerprint": fingerprint, "skill": tool}
            if table is not None:
                table.put(dict(_row))
            db.execute(
                "INSERT INTO failures (id, source, summary, error, family, "
                "lesson, ts, fingerprint, skill) VALUES (?,?,?,?,?,?,?,?,?)",
                (_row["id"], "tool", summary, error, _row["family"],
                 "", _row["ts"], fingerprint, tool))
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
        deadline = time.monotonic() + max(0.05, float(self._idempotency_wait_s))
        while True:
            with self._idempotency_cond:
                while slot in self._idempotency_inflight:
                    remaining = deadline - time.monotonic()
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
                if time.monotonic() >= deadline:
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
        routine_grant: Any = None,
        routine_mode: str | None = None,
        context: Any = None,
        **kwargs: Any,
    ) -> Outcome[Any]:
        """Check the capability, run the tool, and audit the call.

        ``context`` is the per-call context (profile-runtime Track B):
        when given, tools reading ``registry.context`` see this
        object for the duration of the call instead of the shared
        one — the turn's ``loop_ctx`` rides a per-call copy, never a
        mutation of the shared context. Nested calls inherit the
        outer call's context unless they pass their own.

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
        if context is None:
            return self._call_impl(
                name, *args, actor=actor, capabilities=capabilities,
                confirmation=confirmation,
                idempotency_key=idempotency_key,
                routine_grant=routine_grant, routine_mode=routine_mode,
                **kwargs)
        _token = _CALL_CONTEXT.set(context)
        try:
            return self._call_impl(
                name, *args, actor=actor, capabilities=capabilities,
                confirmation=confirmation,
                idempotency_key=idempotency_key,
                routine_grant=routine_grant, routine_mode=routine_mode,
                **kwargs)
        finally:
            _CALL_CONTEXT.reset(_token)

    def _call_impl(
        self,
        name: str,
        /,
        *args: Any,
        actor: str = "system",
        capabilities: CapabilitySet | None = None,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
        routine_grant: Any = None,
        routine_mode: str | None = None,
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
                confirmation=confirmation, routine_grant=routine_grant,
                routine_mode=routine_mode, **kwargs)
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
                confirmation=confirmation, routine_grant=routine_grant,
                routine_mode=routine_mode, **kwargs)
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
        # (CR-10 defence in depth: a plain partial never reaches
        # here as Ok — _translate_result already turned it into
        # Err(tool.result_partial), so `outcome.ok` is False and the
        # record is skipped on that conjunct alone. This OpResult
        # check fires only for a nested return — OpResult.success
        # wrapping a non-success OpResult, a malformed shape no
        # production tool returns — and keeps that nested partial
        # from being memoized as a terminal success. Proven by the
        # slice-102 probe: nested success(partial) re-executes on a
        # second call instead of replaying; removing this check
        # would memoize it. Leave it in place.)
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

    # ── parallel tool batches (wave 3: kill the serial batch) ─────────
    def _batch_width(self) -> int:
        """Profile-sized default batch width (runtune envelope/tune).

        Explicit env NM_TOOL_BATCH_WORKERS wins (0 = unlimited);
        otherwise the sizing envelope when present, else build_tune
        threads scaled for IO-bound tool calls.  Floor 4 on every
        profile — small machines schedule narrower, never serially,
        and lose no capability.
        """
        for env_name in ("NM_TOOL_BATCH_WIDTH",
                         "NM_TOOL_BATCH_WORKERS"):
            env = os.environ.get(env_name, "").strip()
            if env:
                try:
                    return max(0, int(env))
                except ValueError:
                    _log.warning(
                        "%s=%r is not an integer; ignoring it for "
                        "batch width", env_name, env)
        settings = getattr(self.context, "settings", None) \
            if self.context is not None else None
        tune = None
        extras = getattr(self.context, "extras", None) \
            if self.context is not None else None
        if isinstance(extras, dict):
            tune = extras.get("tune")
        if tune is None and settings is not None:
            try:
                from ..core.runtune import build_tune
                tune = build_tune(settings)
            except Exception:  # noqa: BLE001 - sizing never gates work
                _log.debug("build_tune failed; batch width falls "
                           "back to profile sizing", exc_info=True)
                tune = None
        sizing = getattr(tune, "sizing", None)
        exact = getattr(sizing, "tool_batch_width", None)
        if isinstance(exact, (int, float)) and exact > 0:
            return max(1, int(exact))
        # Defensive sizing-envelope consumption (live CPU/RAM/GPU/
        # battery signals): method/attr/dict shapes, getattr only.
        for name in ("sizing_envelope", "envelope", "lane_widths",
                     "concurrency_envelope", "widths", "sizing"):
            val = getattr(tune, name, None) if tune is not None else None
            if val is None:
                continue
            try:
                cand = val() if callable(val) else val
            except Exception:  # noqa: BLE001 - envelope probe is best-effort
                _log.debug("sizing envelope %r raised; trying the "
                           "next shape", name, exc_info=True)
                continue
            if isinstance(cand, dict):
                scale = cand.get("scale", cand.get("pressure_scale"))
                for key in ("tool_batch_width", "tool_batch",
                            "tool_batches", "tools", "tool_call",
                            "batch"):
                    width = cand.get(key)
                    if isinstance(width, dict):
                        width = (width.get("width")
                                 or width.get("max_concurrent")
                                 or width.get("concurrency"))
                    if isinstance(width, (int, float)) and width > 0:
                        width = int(width)
                        if isinstance(scale, (int, float)) \
                                and 0 < scale < 1:
                            width = max(4, round(width * float(scale)))
                        return max(2, min(128, width))
        threads = int(getattr(tune, "threads", 0) or 0)
        kind = str(getattr(getattr(tune, "profile", None), "kind", "")
                   or "").lower()
        if not threads:
            try:
                from ..core.profile import resolve_profile
                prof = resolve_profile(
                    os.environ.get("NM_PROFILE", "").strip())
                kind = str(getattr(prof, "kind", "") or "").lower()
                threads = max(2, int(getattr(prof, "cpu", 0) or 0) * 2)
            except Exception:  # noqa: BLE001 - sizing never gates work
                _log.debug("resolve_profile failed; batch width "
                           "falls back to 8 threads", exc_info=True)
                threads = 8
        # Fallback mirrors runtune SizingEnvelope bases.
        base = {"embedded": 2, "termux": 3, "mobile": 3, "vps": 8,
                "pc": 12, "workstation": 24, "laptop": 12}.get(kind, 0)
        width = base if base else max(2, threads)
        return max(2, min(128, width))

    def _batch_conflicts(
            self, name: str, merged: dict[str, Any],
            ) -> tuple[bool, frozenset[str]]:
        """(is_write, resource keys) for one batch call.

        Read-only calls (declared annotations) parallelise freely
        except against a write to a resource they name — a read after
        a write to the same path in one batch must still see the
        write.  Writes serialise per named resource (path/url/session/
        account/... args, declared leases); a write naming no resource
        serialises against other writes of the same tool.  Shared
        single-use authority (confirmation token, routine grant,
        idempotency key) serialises exactly, so capability/audit/
        idempotency semantics are identical to the serial path.
        """
        spec = self._tools.get(name)
        annotations = spec.resolved_annotations() if spec else {}
        is_write = not bool(annotations.get("read_only"))
        keys: set[str] = set()
        resource_args = (
            "path", "file", "filepath", "file_path", "directory", "dir",
            "folder", "url", "session", "account", "chat_id", "chat_key",
            "group_id", "user_id", "target", "destination", "repo",
            "workspace", "db", "database", "table", "key", "id",
        )
        for arg, value in merged.items():
            if arg in ("actor", "capabilities", "confirmation",
                       "idempotency_key", "routine_grant",
                       "routine_mode", "context"):
                continue
            low = arg.lower()
            if any(tok == low or tok in low for tok in resource_args) \
                    and isinstance(value, (str, int)) and str(value):
                norm = str(value).strip()
                if "/" in norm or norm.startswith("~"):
                    norm = os.path.normpath(os.path.expanduser(norm))
                keys.add(f"res:{norm}")
        if spec is not None and spec.lease_needs:
            keys.update(f"lease:{n}" for n in spec.lease_needs)
        if merged.get("idempotency_key"):
            keys.add(f"idem:{name}:{merged['idempotency_key']}")
            is_write = True
        if merged.get("confirmation"):
            keys.add(f"confirm:{merged['confirmation']}")
            is_write = True
        if merged.get("routine_grant") is not None:
            keys.add(f"routine:{id(merged['routine_grant'])}")
            is_write = True
        if is_write and not keys:
            keys.add(f"tool:{name}")
        return is_write, frozenset(keys)

    def call_many(self, calls: list[tuple[str, dict[str, Any]]],
                  *, max_workers: int | None = None,
                  priority: Any = None, owner: bool = False,
                  **common: Any) -> list[Outcome[Any]]:
        """Run several tool calls, parallel by default, order preserved.

        Wave 3: the old default was serial (``max_workers=1``) — every
        batch queued behind its slowest call.  Now:

        * ``max_workers=None`` (default) — profile-sized width from
          runtune (see :meth:`_batch_width`); ``0`` = unlimited width
          (every independent call at once); explicit ``>1`` = that
          width; explicit ``1`` = the exact old serial behaviour,
          budget truncation included.  Caller override always wins.
        * Independent/read-only calls run concurrently; writes
          serialise per resource key (same path/url/session/lease),
          and a read naming a resource waits for an earlier write to
          it — batch order semantics per resource are preserved.
        * Every call still goes through :meth:`call` — capability,
          confirmation, audit and idempotency semantics are identical,
          on pool threads carrying the caller's contextvars.
        * Failure isolation: one call raising does not cancel its
          siblings; the first exception (by call order) re-raises
          after the batch settles, as the serial path would raise it.
        * Budget: checked before dispatching further calls once work
          has completed; undispatched calls return a typed budget
          Err in place (results stay aligned with calls).
        """
        if max_workers is not None and int(max_workers) == 1 \
                or len(calls) <= 1:
            # Exact serial path (explicit override / single call).
            # M-14: budget is checked after EACH call in the tool loop,
            # not only at entry — a budget object on the context
            # (check() raising, or spent/check() returning False) stops
            # the loop with the results so far plus a typed Err.
            out: list[Outcome[Any]] = []
            for name, kwargs in calls:
                out.append(self.call(name, **{**common, **kwargs}))
                _budget = getattr(self.context, "budget", None) if self.context else None
                _check = getattr(_budget, "check", None) if _budget is not None else None
                if _check is not None:
                    try:
                        _ok = _check()
                        if _ok is False:
                            raise ToolError("budget exhausted")
                    except Exception as _exc:  # noqa: BLE001 - budget failure stops the loop
                        out.append(Err(ToolError(f"budget check failed after {name!r}: {_exc}")))
                        break
            return out

        if max_workers is None:
            width = self._batch_width()
        elif int(max_workers) == 0:
            width = 0  # explicit unlimited
        else:
            width = int(max_workers)
        if width <= 0:
            width = len(calls)
        width = max(1, min(width, len(calls)))

        from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
        lane_priority = INTERACTIVE if owner or str(
            priority or "").strip().lower() in (
                "owner", "interactive", "urgent", "high") else STANDARD

        # Conflict keys per call (read/write resource sets).  A call is
        # dispatchable when no running call conflicts and no earlier
        # pending call conflicts (per-resource FIFO: a later write
        # never overtakes an earlier write/read of the same resource).
        meta = [self._batch_conflicts(name, {**common, **kwargs})
                for name, kwargs in calls]

        def conflicts(a: int, b: int) -> bool:
            a_write, a_keys = meta[a]
            b_write, b_keys = meta[b]
            return bool(a_keys & b_keys) and (a_write or b_write)

        # Pool threads do not inherit the caller's contextvars, so a
        # bare ``self.call`` on a worker thread runs with an EMPTY
        # context: correlation ids (request/run/mission) vanish from
        # the tool.call events those calls emit, and replay cannot
        # join them to their turn.  Capture one context copy per call
        # HERE, on the submitting thread (each copy is entered by
        # exactly one worker), mirroring core/jobs.py's submit.
        captured = [contextvars.copy_context() for _ in calls]

        def _one(idx: int) -> Outcome[Any]:
            name, kwargs = calls[idx]
            return captured[idx].run(
                self.call, name, **{**common, **kwargs})

        results: list[Outcome[Any] | None] = [None] * len(calls)
        errors: dict[int, BaseException] = {}
        pending: list[int] = list(range(len(calls)))
        running: dict[Any, int] = {}
        budget_error: str | None = None
        completed = 0

        def _budget_ok() -> bool:
            nonlocal budget_error
            if budget_error is not None:
                return False
            budget = getattr(self.context, "budget", None) \
                if self.context else None
            check = getattr(budget, "check", None) \
                if budget is not None else None
            if check is None:
                return True
            try:
                if check() is False:
                    raise ToolError("budget exhausted")
            except Exception as exc:  # noqa: BLE001
                budget_error = f"budget check failed: {exc}"
                return False
            return True

        executor = PriorityLaneExecutor(
            workers=width, interactive_reserve=0,
            thread_name_prefix="tool-call", work_kind="unknown")  # arbitrary tool calls; per-tool kinds are the follow-up
        try:
            while pending or running:
                # Dispatch every ready call up to the width.
                if budget_error is None and completed and pending:
                    _budget_ok()
                dispatched = True
                while dispatched and len(running) < width \
                        and budget_error is None:
                    dispatched = False
                    for idx in list(pending):
                        if len(running) >= width:
                            break
                        earlier = [j for j in pending if j < idx]
                        if any(conflicts(idx, j) for j in earlier):
                            continue
                        if any(conflicts(idx, j)
                               for j in running.values()):
                            continue
                        pending.remove(idx)
                        fut = executor.submit(
                            _one, idx, priority=lane_priority)
                        running[fut] = idx
                        dispatched = True
                if not running:
                    break
                done = [f for f in list(running) if f.done()]
                if not done:
                    # Wait for the first completion (poll futures;
                    # lanes futures are concurrent.futures.Future).
                    from concurrent.futures import FIRST_COMPLETED
                    from concurrent.futures import wait as _wait
                    done_set, _ = _wait(list(running),
                                        return_when=FIRST_COMPLETED)
                    done = list(done_set)
                for fut in done:
                    idx = running.pop(fut)
                    completed += 1
                    try:
                        results[idx] = fut.result()
                    except Exception as exc:  # noqa: BLE001 - isolation:
                        # one call's failure never cancels siblings;
                        # KeyboardInterrupt/SystemExit propagate.
                        errors[idx] = exc
        finally:
            executor.shutdown(wait=True)
        if budget_error is not None:
            for idx in pending:
                results[idx] = Err(ToolError(budget_error))
        if errors:
            raise errors[min(errors)]
        return [r for r in results if r is not None]


    # ── grant inspector / simulator / dashboard ──────────────────────────
    def least_privilege(self, name: str,
                        action: str = "") -> dict[str, Any]:
        """The minimal grant that runs ``name`` — exactly its declared
        capability, nothing more — plus what confirmation it needs."""
        from ..core.policy import Capability as _Cap

        spec = self._tools.get(name)
        if spec is None:
            return {"ok": False, "error": _unknown_tool_message(name, self._tools)}
        cap = spec.capability_for({"action": action}) or ""
        return {
            "ok": True, "tool": name, "capability": cap,
            "action_capabilities": dict(spec.action_capabilities),
            "minimal_grant": [cap] if cap and cap != "none" else [],
            "confirm": spec.confirm,
            "confirmable": cap in _Cap.CONFIRMABLE,
            "biometric": cap in _Cap.BIOMETRIC or spec.confirm == "biometric",
            "routine_eligible": name.startswith("__") and name.endswith("__"),
            "recommendation": (
                f"grant exactly {cap!r} to the actor/job that runs "
                f"{name!r}; anything wider is excess privilege"
                if cap and cap != "none" else
                f"{name!r} is a public/read-only tool; no grant needed"),
        }

    def explain_call(self, name: str, *, actor: str = "system",
                     capabilities: CapabilitySet | None = None,
                     args: dict[str, Any] | None = None,
                     routine_job: str = "",
                     routine_mode: str | None = None,
                     confirmation: str | None = None) -> dict[str, Any]:
        """Explain-why-denied / capability simulator (dry-run).

        Runs the exact gate stack — health, spec.confirm, policy rules,
        grant, confirmable/biometric, routine exemption, oversight —
        WITHOUT executing the tool, consuming a token, or writing an
        audit record. Returns the verdict, every gate, the minimal
        grant, excess privilege in the presented grant, and copyable
        commands to inspect/fix it.
        """
        from ..core.oversight import args_digest, is_oversight_target
        from ..core.policy import Capability as _Cap
        from ..core.policy import RoutineGrant

        spec = self._tools.get(name)
        if spec is None:
            return {"ok": False, "tool": name,
                    "error": _unknown_tool_message(name, self._tools),
                    "would_allow": False}
        kwargs = dict(args or {})
        eff_cap = spec.capability_for(kwargs)
        grant = self._resolve_grant(capabilities)
        mode = str(routine_mode or self.routine_confirm_mode).lower()
        # The policy first: the dry-run grant must share the policy's
        # injected clock (slice 69 gave RoutineGrant a clock field and
        # mint_routine_grant passes it; this simulator minted directly
        # and got the SystemClock default instead).
        policy = self._policy_or_ephemeral()
        routine_grant = None
        if routine_job:
            routine_grant = RoutineGrant(
                job=routine_job, tool=name, capability=eff_cap,
                clock=policy.clock)
        gates: list[dict[str, Any]] = []
        health = self._health.get(name)
        health_down = bool(health is not None
                           and getattr(health, "status", "") == "down")
        gates.append({"gate": "health", "pass": not (
            health_down and self.health_mode == "refuse"),
            "detail": (f"down: {health.last_error}" if health_down
                       else "not down")})
        granted = (not eff_cap or eff_cap == "none"
                   or grant.grants(eff_cap))
        gates.append({"gate": "capability grant", "pass": bool(granted),
                      "detail": (f"actor holds {eff_cap!r}"
                                 if granted else
                                 f"actor lacks {eff_cap!r}; "
                                 f"grant={grant.as_list()}")})
        decision = None
        if eff_cap and eff_cap != "none":
            decision = policy.check(
                eff_cap, actor=actor, grant=grant,
                confirmation=confirmation, routine_grant=routine_grant,
                dry_run=True,
                context={
                    "tool": name, "args_digest": args_digest(kwargs),
                    "oversight": is_oversight_target(
                        name, eff_cap, kwargs),
                    "routine_mode": mode,
                    "routine_allowlist": self.routine_allowlist,
                    "paths": self._path_args(kwargs),
                    "spec_confirm": bool(spec.confirm),
                })
            gates.append({"gate": "policy (rules + confirmable/biometric "
                                  "+ routine)",
                          "pass": bool(decision.allowed),
                          "detail": decision.reason,
                          "needs_confirmation": decision.needs_confirmation,
                          "needs_biometric": decision.needs_biometric,
                          "routine_exempt": decision.routine_exempt})
        if spec.confirm and self.confirm_mode == "enforce":
            rok, rmode, rreason = self._routine_peek(
                spec, kwargs, routine_grant, mode=mode)
            token_ok = bool(confirmation) and policy._peek_confirmation(
                confirmation, eff_cap,
                args_digest=args_digest(kwargs))
            gates.append({"gate": "spec.confirm", "pass": bool(
                rok or token_ok or eff_cap in _Cap.CONFIRMABLE
                and decision is not None and decision.allowed),
                "detail": (rreason or
                           f"confirm={spec.confirm!r}; token "
                           f"{'valid' if token_ok else 'absent/invalid'}")})
        would_allow = all(g["pass"] for g in gates)
        excess = [c for c in grant.as_list()
                  if c != eff_cap and c != "*"]
        if "*" in grant.patterns:
            excess = ["* (full grant)"]
        return {
            "ok": True, "tool": name, "actor": actor,
            "capability": eff_cap, "confirm": spec.confirm,
            "would_allow": would_allow,
            "verdict": ("WOULD ALLOW" if would_allow else "WOULD DENY"),
            "reason": (decision.reason if decision is not None else
                       "public tool" if would_allow else "gate failed"),
            "needs_confirmation": bool(
                decision.needs_confirmation) if decision is not None else False,
            "needs_biometric": bool(
                decision.needs_biometric) if decision is not None else False,
            "routine_mode": mode,
            "routine_exempt": bool(
                decision.routine_exempt) if decision is not None else False,
            "gates": gates,
            "least_privilege": self.least_privilege(name),
            "excess_privilege": excess,
            "commands": [
                f"/registry explain {name}",
                f"/registry simulate {name} routine",
                f"nm tools --explain {name}",
                "nm tools --dashboard",
            ],
        }

    # simulate is the same dry-run under its other name
    def simulate(self, name: str, **kwargs: Any) -> dict[str, Any]:
        """Capability simulator: alias of :meth:`explain_call`."""
        return self.explain_call(name, **kwargs)

    def audit_dashboard(self, *, limit: int = 20) -> dict[str, Any]:
        """Policy/registry audit dashboard: usage, denials, health,
        confirmable + routine-eligible tools, modes, recent denials
        with their explain commands. Read-only."""
        from ..core.policy import Capability as _Cap

        with self._lock:
            calls = list(self.calls)
            stats = {k: dict(v) for k, v in self._tool_stats.items()}
        denied = [c for c in calls if c.get("decision") == "deny"]
        by_tool: dict[str, int] = {}
        for c in denied:
            by_tool[c.get("tool", "")] = by_tool.get(c.get("tool", ""), 0) + 1
        top_used = sorted(stats.items(),
                          key=lambda kv: -kv[1].get("calls", 0))[:limit]
        policy = getattr(self.context, "policy", None) if self.context else None
        return {
            "ok": True,
            "tools": len(self._tools),
            "modes": {
                "routine_confirm_mode": self.routine_confirm_mode,
                "routine_allowlist": list(self.routine_allowlist),
                "nested_grant_mode": self.nested_grant_mode,
                "confirm_mode": self.confirm_mode,
                "default_grant_mode": self.default_grant_mode,
            },
            "stats": dict(self.stats),
            "policy": policy.describe() if policy is not None else None,
            "health": self.health_report(),
            "confirmable_tools": sorted(
                n for n, sp in self._tools.items()
                if sp.capability in _Cap.CONFIRMABLE or sp.confirm),
            "routine_ticks": sorted(
                n for n in self._tools
                if n.startswith("__") and n.endswith("__")),
            "top_used": [{"tool": k, **v} for k, v in top_used],
            "denied_by_tool": dict(sorted(
                by_tool.items(), key=lambda kv: -kv[1])),
            "recent_denials": [
                {**c, "explain": f"/registry explain {c.get('tool', '')}"}
                for c in denied[-limit:]],
            "failed_modules": self.failed_modules(),
            "commands": ["/registry", "/registry audit",
                         "nm tools --dashboard", "nm tools --audit"],
        }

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
        routine: dict[str, Any] | None = None,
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
            "routine": routine or {},
            "parent_tool": (current_call_frame() or {}).get("tool", ""),
            "call_depth": len(_CALL_FRAMES.get()),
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
                # The journal row is hash-chained (nomorals/storage/
                # hashchain.py): each row commits to the previous row's
                # hash. On an unmigrated table append_chained degrades
                # to a plain insert; the in-memory entry carries the
                # link when one was made.
                stored = append_chained(
                    db,
                    "tool_calls",
                    {
                        "id": entry["id"], "actor": actor, "tool": name,
                        "capability": capability, "decision": decision,
                        "args_digest": entry["args_digest"], "status": entry["status"],
                        "duration_ms": entry["duration_ms"], "error": error,
                        "created_at": entry["ts"],
                    },
                )
                if "prev" in stored:
                    with self._lock:
                        entry["prev"] = stored["prev"]
                        entry["hash"] = stored["hash"]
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
        # Variadic and positional-only parameters are not keyword
        # surface: dispatch is fn(**kwargs), so advertising *args /
        # **kwargs as required "args"/"kwargs" parameters (or a
        # positional-only name dispatch rejects as a keyword) makes
        # the schema lie. The schema-handler guard censuses the
        # declared-parameter version of the same defect.
        if param.kind in (inspect.Parameter.VAR_POSITIONAL,
                          inspect.Parameter.VAR_KEYWORD,
                          inspect.Parameter.POSITIONAL_ONLY):
            continue
        entry: dict[str, Any] = {"type": _type_name(hints.get(name, ""))}
        if param.default is inspect.Parameter.empty:
            entry["required"] = True
        else:
            entry["default"] = param.default if _jsonable(param.default) else str(param.default)
        out[name] = entry
    return out


#: Python type names -> JSON Schema type names. ``_type_name`` maps the
#: exact simple names below, and collapses generic/union hints to their
#: base type (``list[str]`` -> ``array``, ``dict[str, Any]`` -> ``object``,
#: ``Optional[str]`` / ``str | None`` -> ``string``) — JSON Schema has no
#: generics/unions here. Anything else passes through unchanged.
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
        name = hint.lower().strip()
    else:
        name = getattr(hint, "__name__", str(hint)).lower()
    # list[str] -> array, dict[str, Any] -> object, str | None -> string,
    # Optional[str] -> string: JSON Schema has no generics/unions here.
    name = re.sub(r"^(?:typing\.)?optional\[(.+)\]$", r"\1", name)
    name = name.split("|")[0].strip()
    name = name.split("[")[0].strip()
    return _TYPE_ALIASES.get(name, _TYPE_WORDS.get(name, name))


def _jsonable(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool, type(None)))
